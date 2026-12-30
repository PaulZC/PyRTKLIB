"""
rtksvr.py : rtk server functions

Python port of RTKLIB src/rtksvr.c (rtklibexplorer 2.5.1).
Copyright (C) 2007-2020 by T.TAKASU, All rights reserved. (BSD-2-Clause)
See LICENSE.md.

The RTK server reads rover / base / correction streams in a thread,
decodes RTCM 2/3 or receiver raw data, runs rtkpos() for every rover epoch
and writes solutions to two solution streams, as rtksvrthread() in C.
It is the engine of RTKNAVI and rtkrcv.

Streams: 0: rover, 1: base, 2: correction, 3: solution 1, 4: solution 2,
5: log rover, 6: log base, 7: log correction.
"""

import copy
import threading
import time as _time

from pyrtklib.rtklib import stream as S
from pyrtklib.rtklib.pntpos import pntpos
from pyrtklib.rtklib.rtcm import init_rtcm, input_rtcm3, rtcm_t
from pyrtklib.rtklib.rtkcmn import (
    ecef2enu,
    ecef2pos,
    gpst2utc,
    norm,
    sat2freq,
    satno,
    satsys,
    searchpcv,
    sortobs,
    tickget,
    time2gpst,
    time2str,
    timeadd,
    timediff,
    timeget,
    timeset,
    trace,
    tracet,
    utc2gpst,
)
from pyrtklib.rtklib.rtklib_h import (
    CLIGHT,
    COMMENTH,
    DTTOL,
    EPHOPT_SSRAPC,
    EPHOPT_SSRCOM,
    MAXOBS,
    MAXOBSBUF,
    MAXPRNGLO,
    MAXSAT,
    MAXSBSMSG,
    MAXSOLBUF,
    MAXSTRRTK,
    NFREQ,
    NSATSBS,
    PATCH_LEVEL,
    POSOPT_RTCM,
    POSOPT_SINGLE,
    R2D,
    RE_WGS84,
    SOLF_GSIF,
    SOLF_NMEA,
    SOLF_STAT,
    SOLQ_NONE,
    SOLQ_SINGLE,
    STR_FILE,
    STR_MODE_R,
    STR_MODE_W,
    STRFMT_RNXCLK,
    STRFMT_RTCM2,
    STRFMT_RTCM3,
    STRFMT_SP3,
    SYS_GAL,
    SYS_GLO,
    VER_RTKLIB,
    eph_t,
    geph_t,
    gtime_t,
    nav_t,
    obs_t,
    pcvs_t,
    prcopt_default,
    seph_t,
    sol_t,
    solopt_default,
)
from pyrtklib.rtklib.rtkpos import rtk_t, rtkfree, rtkinit, rtkoutstat, rtkpos
from pyrtklib.rtklib.solution import outprcopts, outsolexs, outsolheads, outsols

MIN_INT_RESET = 30000


def _b(s):
    return s.encode("latin-1") if isinstance(s, str) else bytes(s)


def writesolhead(stream, solopt, prcopt):
    """
    Write solution header to output stream.

    :param stream_t stream: stream
    :param solopt_t solopt: solution options
    :param prcopt_t prcopt: processing options
    """
    if solopt.posf in (SOLF_NMEA, SOLF_STAT, SOLF_GSIF):
        return
    if solopt.outhead:
        if not solopt.prog:
            S.strwrite(
                stream,
                _b(
                    "%s program   : RTKLIB ver.%s %s\n"
                    % (COMMENTH, VER_RTKLIB, PATCH_LEVEL)
                ),
            )
        else:
            S.strwrite(stream, _b("%s program   : %s\n" % (COMMENTH, solopt.prog)))
    if solopt.outopt:
        S.strwrite(stream, _b(outprcopts(prcopt)))
    if solopt.outhead or solopt.outopt:
        S.strwrite(stream, _b("%s\n" % COMMENTH))
    S.strwrite(stream, _b(outsolheads(solopt)))


class rtksvr_t:
    """RTK server type."""

    def __init__(self):
        self.state = 0
        self.cycle = 0
        self.nmeacycle = 0
        self.nmeareq = 0
        self.nmeapos = [0.0] * 3
        self.buffsize = 0
        self.format = [0] * 3
        self.solopt = [solopt_default(), solopt_default()]
        self.navsel = 0
        self.nsbs = 0
        self.nsol = 0
        self.rtk = rtk_t()
        self.buff = [bytearray(), bytearray(), bytearray()]
        self.sbuf = [bytearray(), bytearray()]
        self.pbuf = [bytearray(), bytearray(), bytearray()]
        self.solbuf = []
        self.nmsg = [[0] * 10 for _ in range(3)]
        self.raw = [None, None, None]
        self.rtcm = [rtcm_t(), rtcm_t(), rtcm_t()]
        self.ftime = [gtime_t() for _ in range(3)]
        self.files = ["", "", ""]
        self.obs = [[obs_t(0) for _ in range(MAXOBSBUF)] for _ in range(3)]
        self.nav = nav_t()
        self.sbsmsg = []
        self.stream = [S.stream_t() for _ in range(MAXSTRRTK)]
        self.moni = None
        self.tick = 0
        self.thread = None
        self.cputime = 0
        self.prcout = 0
        self.nave = 0
        self.rb_ave = [0.0] * 3
        self.cmds_periodic = ["", "", ""]
        self.cmd_reset = ""
        self.bl_reset = 10.0
        self.pcvsr = pcvs_t()
        self.lock = threading.RLock()

    # C-style counters
    @property
    def nb(self):
        """
        Numbers of bytes in the input buffers.

        :return: number of bytes per stream
        :rtype: int
        """
        return [len(b) for b in self.buff]

    @property
    def npb(self):
        """
        Numbers of bytes in the input peek buffers.

        :return: number of bytes per stream
        :rtype: int
        """
        return [len(b) for b in self.pbuf]

    @property
    def nsb(self):
        """
        Numbers of bytes in the solution buffers.

        :return: number of bytes per solution
        :rtype: int
        """
        return [len(b) for b in self.sbuf]


def rtksvrlock(svr):
    """
    Lock the RTK server.

    Use it in pairs with rtksvrunlock().

    :param rtksvr_t svr: RTK server
    """
    svr.lock.acquire()


def rtksvrunlock(svr):
    """
    Unlock the RTK server.

    :param svr: server control struct
    """
    svr.lock.release()


def saveoutbuf(svr, buff, index):
    """
    Save output data to the solution buffer.

    :param svr: server control struct
    :param bytes buff: data buffer
    :param int index: index of the solution (0 or 1)
    """
    n = min(len(buff), svr.buffsize - len(svr.sbuf[index]))
    if n > 0:
        svr.sbuf[index] += buff[:n]


def writesol(svr, index):
    """
    Write the solution to an output stream.

    :param rtksvr_t svr: server control struct
    :param int index: index of the solution epoch
    """
    tracet(4, "writesol: index=%d\n" % index)
    for i in range(2):
        if svr.solopt[i].posf == SOLF_STAT:
            with svr.lock:
                buff = _b(rtkoutstat(svr.rtk, svr.solopt[i].sstat))
        else:
            buff = _b(outsols(svr.rtk.sol, svr.rtk.rb, svr.solopt[i]))
        S.strwrite(svr.stream[i + 3], buff)
        with svr.lock:
            saveoutbuf(svr, buff, i)
        buff = _b(outsolexs(svr.rtk.sol, svr.rtk.ssat, svr.solopt[i]))
        S.strwrite(svr.stream[i + 3], buff)
        with svr.lock:
            saveoutbuf(svr, buff, i)
    if svr.moni:
        S.strwrite(svr.moni, _b(outsols(svr.rtk.sol, svr.rtk.rb, solopt_default())))
    if svr.nsol < MAXSOLBUF:
        with svr.lock:
            svr.solbuf.append(svr.rtk.sol.copy())
            svr.nsol = len(svr.solbuf)


def _rawnav(svr, j):
    """navigation data of input j (raw or rtcm, as the C raw_t/rtcm_t arrays)"""
    if svr.format[j] in (STRFMT_RTCM2, STRFMT_RTCM3) or svr.raw[j] is None:
        return svr.rtcm[j].nav
    return svr.raw[j].nav


def update_glofcn(svr):
    """
    Update GLONASS frequency channel number in raw data struct.

    :param rtksvr_t svr: server control struct
    """
    for i in range(MAXPRNGLO):
        sat = satno(SYS_GLO, i + 1)
        frq = -999
        for j in range(3):
            if svr.raw[j] is None:
                continue
            g = svr.raw[j].nav.geph
            if i < len(g) and g[i].sat == sat:
                frq = g[i].frq
        if frq < -7 or frq > 6:
            continue
        for j in range(3):
            if svr.raw[j] is None:
                continue
            g = svr.raw[j].nav.geph
            if i >= len(g) or g[i].sat == sat:
                continue
            g[i].sat = sat
            g[i].frq = frq


def update_obs(svr, obs, index, iobs):
    """
    Update observation data.

    :param rtksvr_t svr: server control struct
    :param obs_t obs: observation data
    :param int index: index of the input stream
    :param int iobs: index in the observation data buffer
    """
    if iobs < MAXOBSBUF:
        out = svr.obs[index][iobs]
        data = []
        for i in range(obs.n):
            d = obs.data[i]
            sat = d.sat
            if (
                svr.rtk.opt.exsats[sat - 1] == 1
                or not satsys(sat)[0] & svr.rtk.opt.navsys
            ):
                continue
            dd = d.copy()
            dd.rcv = index + 1
            data.append(dd)
        out.data = data
        out.n = len(data)
        sortobs(out)
    svr.nmsg[index][0] += 1


def update_eph(svr, nav, ephsat, ephset, index):
    """
    Update ephemeris.

    :param rtksvr_t svr: server control struct
    :param nav_t nav: navigation data
    :param int ephsat: satellite number of the new ephemeris
    :param int ephset: ephemeris set (0: first, 1: second)
    :param int index: index of the input stream
    """
    sys, prn = satsys(ephsat)
    if sys != SYS_GLO:
        if not svr.navsel or svr.navsel == index + 1:
            k = ephsat - 1 + MAXSAT * ephset
            eph1 = nav.eph[k]
            eph2 = svr.nav.eph[k]
            eph3 = svr.nav.eph[ephsat - 1 + MAXSAT * (2 + ephset)]
            if (
                eph2.ttr.time == 0
                or eph1.iode not in (eph3.iode, eph2.iode)
                or (
                    timediff(eph1.toe, eph3.toe) != 0.0
                    and timediff(eph1.toe, eph2.toe) != 0.0
                )
                or (
                    timediff(eph1.toc, eph3.toc) != 0.0
                    and timediff(eph1.toc, eph2.toc) != 0.0
                )
            ):
                svr.nav.eph[ephsat - 1 + MAXSAT * (2 + ephset)] = eph2.copy()
                svr.nav.eph[k] = eph1.copy()
                trace(
                    4,
                    "update_eph: sat=%d iode %d->%d\n" % (ephsat, eph2.iode, eph1.iode),
                )
        svr.nmsg[index][1] += 1
    else:
        if not svr.navsel or svr.navsel == index + 1:
            geph1 = nav.geph[prn - 1]
            geph2 = svr.nav.geph[prn - 1]
            geph3 = svr.nav.geph[prn - 1 + MAXPRNGLO]
            if geph2.tof.time == 0 or (geph1.iode not in (geph3.iode, geph2.iode)):
                svr.nav.geph[prn - 1 + MAXPRNGLO] = geph2.copy()
                svr.nav.geph[prn - 1] = geph1.copy()
                update_glofcn(svr)
        svr.nmsg[index][6] += 1


def update_sbs(svr, sbsmsg, index):
    """
    Update SBAS message.

    :param rtksvr_t svr: server control struct
    :param sbsmsg_t sbsmsg: SBAS message
    :param int index: index of the input stream
    """
    from pyrtklib.rtklib.sbas import (
        sbsupdatecorr,
    )

    sbssat = svr.rtk.opt.sbassatsel
    if sbsmsg is not None and sbssat in (sbsmsg.prn, 0):
        sbsmsg.rcv = index + 1
        svr.sbsmsg.append(copy.deepcopy(sbsmsg))
        if len(svr.sbsmsg) > MAXSBSMSG:
            del svr.sbsmsg[0]
        svr.nsbs = len(svr.sbsmsg)
        sbsupdatecorr(sbsmsg, svr.nav)
    svr.nmsg[index][3] += 1


_IONUTC = (
    "utc_gps",
    "utc_glo",
    "utc_gal",
    "utc_qzs",
    "utc_cmp",
    "utc_irn",
    "utc_sbs",
    "ion_gps",
    "ion_gal",
    "ion_qzs",
    "ion_cmp",
    "ion_irn",
)


def update_ionutc(svr, nav, index):
    """
    Update ion/UTC parameters.

    :param rtksvr_t svr: server control struct
    :param nav_t nav: navigation data
    :param int index: index of the input stream
    """
    if svr.navsel in (0, index + 1):
        for k in _IONUTC:
            setattr(svr.nav, k, list(getattr(nav, k)))
    svr.nmsg[index][2] += 1


def update_antpos(svr, index):
    """
    Update the antenna position from station messages.

    :param svr: server control struct
    :param int index: index of the input stream
    """
    if svr.format[index] in (STRFMT_RTCM2, STRFMT_RTCM3) or svr.raw[index] is None:
        sta = svr.rtcm[index].sta
    else:
        sta = svr.raw[index].sta
    opt = svr.rtk.opt
    if index == 1 and opt.refpos == POSOPT_RTCM and norm(sta.pos, 3) > RE_WGS84 / 2:
        for i in range(3):
            svr.rtk.rb[i] = sta.pos[i]
        tracet(
            2,
            "updated antenna index=%d position to %.4f %.4f %.4f\n"
            % (index, svr.rtk.rb[0], svr.rtk.rb[1], svr.rtk.rb[2]),
        )
    if index == 0 and opt.rovpos == POSOPT_RTCM and norm(sta.pos, 3) > RE_WGS84 / 2:
        for i in range(3):
            opt.ru[i] = sta.pos[i]
    if index < len(opt.anttype) and opt.anttype[index] == "*":
        if sta.antdes and opt.pcvr[index].type != sta.antdes:
            pcv = searchpcv(0, sta.antdes, utc2gpst(timeget()), svr.pcvsr)
            if not pcv:
                tracet(2, "antenna index=%d no '%s'\n" % (index, sta.antdes))
            else:
                tracet(2, "updated antenna index=%d to '%s'\n" % (index, sta.antdes))
                opt.pcvr[index] = pcv
        if sta.deltype == 1:
            if norm(sta.pos, 3) > 0.0:
                d = ecef2enu(ecef2pos(sta.pos), sta.del_)
                opt.antdel[index] = [d[0], d[1], d[2] + sta.hgt]
        else:
            opt.antdel[index] = [sta.del_[0], sta.del_[1], sta.del_[2] + sta.hgt]
    svr.nmsg[index][4] += 1


def update_ssr(svr, index):
    """
    Update SSR corrections.

    :param rtksvr_t svr: server control struct
    :param int index: index of the input stream
    """
    rssr = getattr(svr.rtcm[index], "ssr", None)
    if rssr:
        for i in range(MAXSAT):
            sat = i + 1
            s = rssr[i]
            if not s.update:
                continue
            s.update = 0
            if s.iod[0] != s.iod[1]:
                continue
            ssr_iode = s.iode
            iode = -1
            if ssr_iode < 0:
                continue
            sys, prn = satsys(sat)
            if sys != SYS_GLO:
                eph = svr.nav.eph[i]
                if eph.sat == sat and ssr_iode == eph.iode:
                    iode = eph.iode
                else:
                    eph = svr.nav.eph[i + 2 * MAXSAT]
                    if eph.sat == sat and ssr_iode == eph.iode:
                        iode = eph.iode
            else:
                geph = svr.nav.geph[prn - 1]
                if geph.sat == sat and ssr_iode == geph.iode:
                    iode = geph.iode
                else:
                    geph = svr.nav.geph[prn - 1 + MAXPRNGLO]
                    if geph.sat == sat and ssr_iode == geph.iode:
                        iode = geph.iode
            if iode != -1:
                svr.nav.ssr[i] = copy.deepcopy(s)
    svr.nmsg[index][7] += 1
    if hasattr(svr.rtcm[index].nav, "vtec"):
        svr.nav.vtec = svr.rtcm[index].nav.vtec


def update_svr(svr, ret, obs, nav, ephsat, ephset, sbsmsg, index, iobs):
    """
    Update the RTK server with a decoded message.

    :param rtksvr_t svr: server control struct
    :param int ret: decoder status
    :param obs_t obs: observation data
    :param nav_t nav: navigation data
    :param int ephsat: satellite number of the new ephemeris
    :param int ephset: ephemeris set (0: first, 1: second)
    :param sbsmsg_t sbsmsg: SBAS message
    :param int index: index of the input stream
    :param int iobs: index in the observation data buffer
    """
    tracet(
        4,
        "updatesvr: ret=%d ephsat=%d ephset=%d index=%d\n"
        % (ret, ephsat, ephset, index),
    )
    if ret == 1:
        update_obs(svr, obs, index, iobs)
    elif ret == 2:
        update_eph(svr, nav, ephsat, ephset, index)
    elif ret == 3:
        update_sbs(svr, sbsmsg, index)
    elif ret == 9:
        update_ionutc(svr, nav, index)
    elif ret == 5:
        update_antpos(svr, index)
    elif ret == 7:
        svr.nmsg[index][5] += 1
    elif ret == 10:
        update_ssr(svr, index)
    elif ret == -1:
        svr.nmsg[index][9] += 1


def decoderaw(svr, index):
    """
    Decode receiver raw or RTCM data.

    :param rtksvr_t svr: server control struct
    :param int index: index of the input stream
    :return: number of decoded observation epochs
    :rtype: int
    """
    tracet(4, "decoderaw: index=%d\n" % index)
    fobs = 0
    with svr.lock:
        buff = svr.buff[index]
        fmt = svr.format[index]
        i = 0
        while i < len(buff):
            sbsmsg = None
            if fmt == STRFMT_RTCM2:
                from pyrtklib.rtklib.rtcm import (
                    input_rtcm2,
                )

                r = svr.rtcm[index]
                ret = input_rtcm2(r, buff[i])
                obs, nav, ephsat, ephset = r.obs, r.nav, r.ephsat, r.ephset
            elif fmt == STRFMT_RTCM3:
                r = svr.rtcm[index]
                ret = input_rtcm3(r, buff[i])
                if r.nbyte_invalid != 0:
                    i -= r.nbyte_invalid - 1
                    i = max(i, 0)
                    r.nbyte_invalid = 0
                obs, nav, ephsat, ephset = r.obs, r.nav, r.ephsat, r.ephset
            else:
                from pyrtklib.rtklib.rcvraw import (
                    input_raw,
                )

                r = svr.raw[index]
                ret = input_raw(r, fmt, buff[i])
                obs, nav, ephsat, ephset = r.obs, r.nav, r.ephsat, r.ephset
                sbsmsg = r.sbsmsg
            if ret > 0:
                update_svr(svr, ret, obs, nav, ephsat, ephset, sbsmsg, index, fobs)
            if ret == 1:
                if fobs < MAXOBSBUF:
                    fobs += 1
                else:
                    svr.prcout += 1
            i += 1
        svr.buff[index] = bytearray()
    return fobs


def decodefile(svr, index):
    """
    Decode download file.

    :param rtksvr_t svr: server control struct
    :param int index: index of the input stream
    """
    from pyrtklib.rtklib.preceph import (
        readsp3,
    )
    from pyrtklib.rtklib.rinex import (
        readrnxc,
    )

    with svr.lock:
        b = svr.buff[index]
        if len(b) <= 2 or b[-2:] != b"\r\n":
            return
        file = b[:-2].decode("latin-1")
        svr.buff[index] = bytearray()
    nav = nav_t()
    if svr.format[index] == STRFMT_SP3:
        readsp3(file, nav, 0)
        if nav.ne <= 0:
            tracet(1, "sp3 file read error: %s\n" % file)
            return
        with svr.lock:
            svr.nav.peph = nav.peph
            svr.nav.ne = nav.ne
            svr.nav.nemax = nav.nemax
            svr.ftime[index] = utc2gpst(timeget())
            svr.files[index] = file
    elif svr.format[index] == STRFMT_RNXCLK:
        if readrnxc(file, nav) <= 0:
            tracet(1, "rinex clock file read error: %s\n" % file)
            return
        with svr.lock:
            svr.nav.pclk = nav.pclk
            svr.nav.nc = nav.nc
            svr.nav.ncmax = nav.ncmax
            svr.ftime[index] = utc2gpst(timeget())
            svr.files[index] = file


def corr_phase_bias(obs, n, nav):
    """
    Carrier-phase bias (fcb) correction.

    :param obsd_t obs: observation data record
    :param int n: number of items
    :param nav_t nav: navigation data
    """
    for i in range(n):
        for j in range(NFREQ):
            if obs[i].L[j] == 0.0:
                continue
            code = obs[i].code[j]
            freq = sat2freq(obs[i].sat, code, nav)
            if freq == 0.0:
                continue
            obs[i].L[j] -= nav.ssr[obs[i].sat - 1].pbias[code - 1] * freq / CLIGHT


def periodic_cmd(cycle, cmd, stream):
    """
    Periodic command.

    :param int cycle: cycle count or time (ms)
    :param str cmd: commands
    :param stream_t stream: stream
    """
    for msg in cmd.replace("\r", "\n").split("\n"):
        period = 0
        r = msg.rfind("#")
        if r >= 0:
            try:
                period = int(msg[r + 1 :].split()[0])
            except (ValueError, IndexError):
                period = 0
            msg = msg[:r].rstrip(" ")
        if period <= 0:
            period = 1000
        if msg and cycle % period == 0:
            S.strsendcmd(stream, msg)


def baseline_len(rtk):
    """
    Baseline length.

    :param rtk_t rtk: RTK control struct
    :return: baseline length (m)
    :rtype: float
    """
    if norm(rtk.sol.rr, 3) <= RE_WGS84 / 2 or norm(rtk.rb, 3) <= RE_WGS84 / 2:
        return 0.0
    return norm([rtk.sol.rr[i] - rtk.rb[i] for i in range(3)], 3) * 0.001


def send_nmea(svr, tickreset):
    """
    Send NMEA request to base/nrtk input stream.

    :param rtksvr_t svr: server control struct
    :param int tickreset: tick of the last baseline reset (ms)
    """
    sol_nmea = sol_t()
    if svr.stream[1].state != 1:
        return
    if svr.nmeareq == 1:
        sol_nmea.stat = SOLQ_SINGLE
        sol_nmea.time = utc2gpst(timeget())
        sol_nmea.ns = 10
        sol_nmea.rr[0:3] = svr.nmeapos[0:3]
    elif svr.nmeareq in (2, 3):
        if svr.nmeareq == 3:
            bl = baseline_len(svr.rtk)
            tick = tickget()
            if (  # pylint: disable=protected-access
                bl >= svr.bl_reset and S._tdiff(tick, tickreset[0]) > MIN_INT_RESET
            ):
                S.strsendcmd(svr.stream[1], svr.cmd_reset)
                tickreset[0] = tick
        if norm(svr.rtk.sol.rr, 3) <= RE_WGS84 / 2:
            return
        sol_nmea.stat = svr.rtk.sol.stat
        sol_nmea.time = utc2gpst(timeget())
        sol_nmea.ns = svr.rtk.sol.ns
        sol_nmea.age = svr.rtk.sol.age
        sol_nmea.refstationid = getattr(svr.rtk.sol, "refstationid", 0)
        sol_nmea.rr[0:3] = svr.rtk.sol.rr[0:3]
        if svr.nmeareq == 3:
            vel = norm(svr.rtk.sol.rr[3:6], 3)
            if vel > 10.0:
                for i in range(3):
                    sol_nmea.rr[i] += svr.rtk.sol.rr[i + 3] / vel * svr.bl_reset * 0.8
    else:
        return
    S.strsendnmea(svr.stream[1], sol_nmea)


def rtksvrthread(svr):
    """
    RTK server thread.

    :param svr: server control struct
    """
    tracet(3, "rtksvrthread:\n")
    sol = sol_t()
    svr.state = 1
    svr.tick = tickget()
    ticknmea = tick1hz = (svr.tick - 1000) & 0xFFFFFFFF
    tickreset = [(svr.tick - MIN_INT_RESET) & 0xFFFFFFFF]
    cycle = 0
    td = S._tdiff  # pylint: disable=protected-access
    while svr.state:
        tick = tickget()
        for i in range(3):
            room = svr.buffsize - len(svr.buff[i])
            if room <= 0:
                continue
            data = S.strread(svr.stream[i], room)
            if not data:
                continue
            S.strwrite(svr.stream[i + 5], data)
            with svr.lock:
                svr.buff[i] += data
                n = min(len(data), svr.buffsize - len(svr.pbuf[i]))
                if n > 0:
                    svr.pbuf[i] += data[:n]
        fobs = [0, 0, 0]
        for i in range(3):
            if svr.format[i] in (STRFMT_SP3, STRFMT_RNXCLK):
                decodefile(svr, i)
            else:
                fobs[i] = decoderaw(svr, i)
        if fobs[1] > 0 and svr.rtk.opt.refpos == POSOPT_SINGLE:
            if svr.rtk.opt.maxaveep <= 0 or svr.nave < svr.rtk.opt.maxaveep:
                stat, _ = pntpos(
                    svr.obs[1][0].data, svr.obs[1][0].n, svr.nav, svr.rtk.opt, sol
                )
                if stat:
                    svr.nave += 1
                    for i in range(3):
                        svr.rb_ave[i] += (sol.rr[i] - svr.rb_ave[i]) / svr.nave
            for i in range(3):
                svr.rtk.opt.rb[i] = svr.rb_ave[i]
        for i in range(fobs[0]):
            data = [d.copy() for d in svr.obs[0][i].data[: svr.obs[0][i].n]][
                : MAXOBS * 2
            ]
            # pair with the base epoch closest in time decoded this cycle
            k = 0
            for j in range(1, fobs[1]):
                if svr.obs[0][i].n <= 0:
                    break
                time = svr.obs[0][i].data[0].time
                if svr.obs[1][j].n > 0 and (
                    svr.obs[1][k].n == 0
                    or abs(timediff(svr.obs[1][j].data[0].time, time))
                    < abs(timediff(svr.obs[1][k].data[0].time, time))
                ):
                    k = j
            data += [d.copy() for d in svr.obs[1][k].data[: svr.obs[1][k].n]][
                : MAXOBS * 2 - len(data)
            ]
            if "-DIS_FCB" not in svr.rtk.opt.pppopt:
                corr_phase_bias(data, len(data), svr.nav)
            with svr.lock:
                rtkpos(svr.rtk, data, len(data), svr.nav)
                if svr.rtcm[1].staid > 0:
                    svr.rtk.sol.refstationid = svr.rtcm[1].staid
            if svr.rtk.sol.stat != SOLQ_NONE:
                tt = td(tickget(), tick) / 1000.0 + DTTOL
                timeset(gpst2utc(timeadd(svr.rtk.sol.time, tt)))
                writesol(svr, i)
            if td(tickget(), tick) >= svr.cycle:
                svr.prcout += fobs[0] - i - 1
        # keep the newest base epoch in obs[1][0] for cycles without base data
        if fobs[1] > 1:
            with svr.lock:
                last = svr.obs[1][fobs[1] - 1]
                svr.obs[1][0].data[: last.n] = [d.copy() for d in last.data[: last.n]]
                svr.obs[1][0].n = last.n
        if svr.rtk.sol.stat == SOLQ_NONE and td(tick, tick1hz) >= 1000:
            writesol(svr, 0)
            tick1hz = tick
        for i in range(3):
            periodic_cmd(cycle * svr.cycle, svr.cmds_periodic[i], svr.stream[i])
        if 0 < svr.nmeacycle <= td(tick, ticknmea):
            send_nmea(svr, tickreset)
            ticknmea = tick
        cputime = td(tickget(), tick)
        if cputime > 0:
            svr.cputime = cputime
        if svr.cycle - cputime > 0:
            _time.sleep((svr.cycle - cputime) / 1000.0)
        cycle += 1
    for i in range(MAXSTRRTK):
        S.strclose(svr.stream[i])
    for i in range(3):
        svr.buff[i] = bytearray()
        svr.pbuf[i] = bytearray()
    for i in range(2):
        svr.sbuf[i] = bytearray()


def rtksvrinit(svr):
    """
    Initialize the RTK server.

    :param rtksvr_t svr: RTK server
    :return: status (0: error, 1: ok)
    :rtype: int
    """
    tracet(3, "rtksvrinit:\n")
    svr.__init__()  # pylint: disable=unnecessary-dunder-call
    rtkinit(svr.rtk, prcopt_default())
    nav = svr.nav
    nav.eph = [eph_t(0, -1, -1) for _ in range(MAXSAT * 4)]
    nav.n = nav.nmax = MAXSAT * 4
    nav.seph = [seph_t() for _ in range(NSATSBS * 2)]
    nav.ns = nav.nsmax = NSATSBS * 2
    nav.geph = [geph_t(0, -1) for _ in range(MAXPRNGLO * 2)]
    nav.ng = nav.ngmax = MAXPRNGLO * 2
    for i in range(MAXSAT):
        nav.ssr[i].iode = -1
    return 1


def rtksvrfree(svr):
    """
    Free RTK server.

    :param rtksvr_t svr: RTK server
    """
    rtkfree(svr.rtk)


def rtksvrstart(
    svr,
    cycle,
    buffsize,
    strs,
    paths,
    formats,
    navsel,
    cmds,
    cmds_periodic,
    rcvopts,
    nmeacycle,
    nmeareq,
    nmeapos,
    prcopt,
    solopt,
    moni,
    errmsg=None,
):
    """
    Start the RTK server.

    :param rtksvr_t svr: RTK server
    :param int cycle: server cycle (ms)
    :param int buffsize: input buffer size (bytes)
    :param list strs: stream types (``STR_???``) of input rover, base and correction,
        output solution 1 and 2, and log rover, base and correction
    :param list paths: stream paths, in the order of strs
    :param list formats: formats of the input streams (``STRFMT_???``)
    :param int navsel: navigation message select (0: rover, 1: base, 2: ephem, 3: all)
    :param list cmds: start commands of the input streams
    :param list cmds_periodic: periodic commands of the input streams
    :param list rcvopts: receiver options of the input streams
    :param int nmeacycle: NMEA request cycle (ms) (0: no request)
    :param int nmeareq: NMEA request type (0: no, 1: base pos, 2: single sol, 3: reset
        and single)
    :param list nmeapos: transmitted NMEA position (ECEF) (m)
    :param prcopt_t prcopt: RTK processing options
    :param solopt_t solopt: solution options of solution 1 and 2
    :param stream_t moni: monitor stream (None: not used)
    :param errmsg: error message, output
    :type errmsg: list or None
    :return: status (1: ok 0: error)
    :rtype: int
    """
    tracet(
        3,
        "rtksvrstart: cycle=%d buffsize=%d navsel=%d nmeacycle=%d nmeareq=%d\n"
        % (cycle, buffsize, navsel, nmeacycle, nmeareq),
    )

    def err(m):
        if errmsg is not None:
            errmsg[:] = [m]
        return 0

    if svr.state:
        return err("server already started")
    S.strinitcom()
    svr.cycle = max(cycle, 1)
    svr.nmeacycle = nmeacycle if nmeacycle > 1000 else 1000
    svr.nmeareq = nmeareq
    svr.nmeapos = list(nmeapos[0:3])
    svr.buffsize = max(buffsize, 4096)
    svr.format = list(formats[0:3])
    svr.navsel = navsel
    svr.nsbs = 0
    svr.nsol = 0
    svr.solbuf = []
    svr.prcout = 0
    rtkfree(svr.rtk)
    rtkinit(svr.rtk, prcopt)
    if prcopt.initrst:
        svr.nave = 0
        svr.rb_ave = [0.0] * 3
    for i in range(3):
        svr.buff[i] = bytearray()
        svr.pbuf[i] = bytearray()
        svr.nmsg[i] = [0] * 10
        for j in range(MAXOBSBUF):
            svr.obs[i][j].n = 0
        svr.cmds_periodic[i] = (
            cmds_periodic[i] if cmds_periodic and cmds_periodic[i] else ""
        )
        if formats[i] not in (STRFMT_RTCM2, STRFMT_RTCM3, STRFMT_SP3, STRFMT_RNXCLK):
            try:
                from pyrtklib.rtklib.rcvraw import (
                    init_raw,
                    raw_t,
                )
            except ImportError:
                return err("receiver format %d not supported" % formats[i])
            svr.raw[i] = raw_t()
            init_raw(svr.raw[i], formats[i])
            svr.raw[i].opt = rcvopts[i] if rcvopts else ""
        else:
            svr.raw[i] = None
        svr.rtcm[i] = rtcm_t()
        init_rtcm(svr.rtcm[i])
        svr.rtcm[i].opt = rcvopts[i] if rcvopts else ""
        svr.rtcm[i].dgps = svr.nav.dgps
    for i in range(2):
        svr.sbuf[i] = bytearray()
        svr.solopt[i] = solopt[i].copy()
    if prcopt.refpos != POSOPT_SINGLE:
        for i in range(6):
            svr.rtk.rb[i] = prcopt.rb[i] if i < 3 else 0.0
    svr.moni = moni
    for i in range(8):
        rw = STR_MODE_R if i < 3 else STR_MODE_W
        if strs[i] != STR_FILE:
            rw |= STR_MODE_W
        if not S.stropen(svr.stream[i], strs[i], rw, paths[i]):
            for k in range(i - 1, -1, -1):
                S.strclose(svr.stream[k])
            return err("str%d open error path=%s" % (i + 1, paths[i]))
        if i < 3:
            t = utc2gpst(timeget())
            ti = S.strgettime(svr.stream[i]) if strs[i] == STR_FILE else t
            svr.rtcm[i].time = ti
            if svr.raw[i] is not None:
                svr.raw[i].time = ti
    from pyrtklib.rtklib.ephemeris import (
        setseleph,
    )

    setseleph(SYS_GAL, 1 if svr.rtk.opt.sateph in (EPHOPT_SSRAPC, EPHOPT_SSRCOM) else 0)
    S.strsync(svr.stream[0], svr.stream[1])
    S.strsync(svr.stream[0], svr.stream[2])
    for i in range(3):
        if not cmds or not cmds[i]:
            continue
        S.strwrite(svr.stream[i], b"")
        _time.sleep(0.1)
        S.strsendcmd(svr.stream[i], cmds[i])
    for i in range(3, 5):
        writesolhead(svr.stream[i], svr.solopt[i - 3], prcopt)
    svr.state = 1
    svr.thread = threading.Thread(target=rtksvrthread, args=(svr,), daemon=True)
    svr.thread.start()
    return 1


def rtksvrstop(svr, cmds):
    """
    Stop the RTK server.

    :param rtksvr_t svr: RTK server
    :param list cmds: stop commands of the input streams (None: no command)
    """
    tracet(3, "rtksvrstop:\n")
    with svr.lock:
        for i in range(3):
            if cmds and cmds[i]:
                S.strsendcmd(svr.stream[i], cmds[i])
    svr.state = 0
    if svr.thread:
        svr.thread.join(10.0)


def rtksvropenstr(svr, index, str_, path, solopt, prcopt):
    """
    Open an output or log stream (stream index 3-7).

    :param rtksvr_t svr: RTK server
    :param int index: output/log stream index (3: solution 1, 4: solution 2, 5: log
        rover, 6: log base station, 7: log correction)
    :param int str_: output/log stream types (``STR_???``)
    :param str path: output/log stream path
    :param solopt_t solopt: solution options
    :param prcopt_t prcopt: processing options
    :return: status (1: ok 0: error)
    :rtype: int
    """
    if index < 3 or index > 7 or not svr.state:
        return 0
    with svr.lock:
        if svr.stream[index].state > 0:
            return 0
        if not S.stropen(svr.stream[index], str_, STR_MODE_W, path):
            return 0
        if index <= 4:
            svr.solopt[index - 3] = solopt.copy()
            writesolhead(svr.stream[index], svr.solopt[index - 3], prcopt)
    return 1


def rtksvrclosestr(svr, index):
    """
    Close an output or log stream.

    :param rtksvr_t svr: RTK server
    :param int index: output/log stream index (3: solution 1, 4: solution 2, 5: log
        rover, 6: log base station, 7: log correction)
    """
    if index < 3 or index > 7 or not svr.state:
        return
    with svr.lock:
        S.strclose(svr.stream[index])


def rtksvrostat(svr, rcv):
    """
    Get the observation status.

    :param rtksvr_t svr: RTK server
    :param int rcv: receiver (0: rover, 1: base, 2: ephem)
    :return: (number of satellites, time, satellite numbers, azimuths, elevations, SNR
        values, valid satellite flags)
    :rtype: tuple
    """
    if not svr.state:
        return 0, gtime_t(), [], [], [], [], []
    with svr.lock:
        o = svr.obs[rcv][0]
        ns = o.n
        t = o.data[0].time if ns > 0 else gtime_t()
        sat, az, el, snr, vsat = [], [], [], [], []
        for i in range(ns):
            s = o.data[i].sat
            ss = svr.rtk.ssat[s - 1]
            sat.append(s)
            az.append(ss.azel[0])
            el.append(ss.azel[1])
            snr.append([int(o.data[i].SNR[j] + 0.5) for j in range(NFREQ)])
            if svr.rtk.sol.stat in (SOLQ_NONE, SOLQ_SINGLE):
                vsat.append([ss.vs] * NFREQ)
            else:
                vsat.append([ss.vsat[j] for j in range(NFREQ)])
    return ns, t, sat, az, el, snr, vsat


def rtksvrsstat(svr):
    """
    Get the stream status.

    :param rtksvr_t svr: RTK server
    :return: (status of each stream, message)
    :rtype: tuple
    """
    sstat = []
    msg = ""
    with svr.lock:
        for i in range(MAXSTRRTK):
            m = []
            sstat.append(S.strstat(svr.stream[i], m))
            if m and m[0]:
                msg += "(%d) %s " % (i + 1, m[0])
    return sstat, msg


def rtksvrmark(svr, name, comment):
    """
    Mark the current position.

    :param rtksvr_t svr: RTK server
    :param str name: marker name
    :param str comment: comment string
    :return: status (1: ok 0: error)
    :rtype: int
    """
    if not svr.state:
        return 0
    with svr.lock:
        sol = svr.rtk.sol
        tstr = time2str(sol.time, 3)
        tow, week = time2gpst(sol.time)
        pos = ecef2pos(sol.rr)
        for i in range(2):
            if svr.solopt[i].posf == SOLF_STAT:
                buff = "$MARK,%d,%.3f,%d,%.4f,%.4f,%.4f,%s,%s\r\n" % (
                    week,
                    tow,
                    sol.stat,
                    sol.rr[0],
                    sol.rr[1],
                    sol.rr[2],
                    name,
                    comment,
                )
            elif svr.solopt[i].posf == SOLF_NMEA:
                buff = "$GPTXT,01,01,02,MARK:%s,%s,%.9f,%.9f,%.4f,%d,%s" % (
                    name,
                    tstr,
                    pos[0] * R2D,
                    pos[1] * R2D,
                    pos[2],
                    sol.stat,
                    comment,
                )
                s = 0
                for c in buff[1:]:
                    s ^= ord(c)
                buff += "*%02X\r\n" % s
            else:
                buff = "%s MARK: %s,%s,%.9f,%.9f,%.4f,%d,%s\r\n" % (
                    COMMENTH,
                    name,
                    tstr,
                    pos[0] * R2D,
                    pos[1] * R2D,
                    pos[2],
                    sol.stat,
                    comment,
                )
            S.strwrite(svr.stream[i + 3], _b(buff))
            saveoutbuf(svr, _b(buff), i)
        if svr.moni:
            S.strwrite(
                svr.moni,
                _b(
                    "%s MARK: %s,%s,%.9f,%.9f,%.4f,%d,%s\r\n"
                    % (
                        COMMENTH,
                        name,
                        tstr,
                        pos[0] * R2D,
                        pos[1] * R2D,
                        pos[2],
                        sol.stat,
                        comment,
                    )
                ),
            )
    return 1


__all__ = [
    "rtksvr_t",
    "rtksvrinit",
    "rtksvrfree",
    "rtksvrstart",
    "rtksvrstop",
    "rtksvropenstr",
    "rtksvrclosestr",
    "rtksvrostat",
    "rtksvrsstat",
    "rtksvrmark",
    "rtksvrlock",
    "rtksvrunlock",
    "STR_MODE_W",
]
