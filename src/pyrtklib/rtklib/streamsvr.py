"""
streamsvr.py : stream server functions

Python port of RTKLIB src/streamsvr.c (rtklibexplorer 2.5.1).
Copyright (C) 2010-2020 by T.TAKASU, All rights reserved. (BSD-2-Clause)
See LICENSE.md.

The server runs in a Python thread: it reads the input stream, writes the
data (optionally converted to RTCM 3 by a strconv_t) to every output
stream, relays data back from one output stream, sends periodic commands
and NMEA GGA requests, exactly as strsvrthread() in C.
"""

import math
import threading
import time as _time

from pyrtklib.rtklib import stream as S
from pyrtklib.rtklib.rtcm import init_rtcm, input_rtcm3, rtcm_t
from pyrtklib.rtklib.rtkcmn import (
    satno,
    satsys,
    tickget,
    time2gpst,
    timeget,
    tracet,
    utc2gpst,
)
from pyrtklib.rtklib.rtklib_h import (
    DTTOL,
    MAXPRNCMP,
    MAXPRNGAL,
    MAXPRNGLO,
    MAXPRNGPS,
    MAXPRNIRN,
    MAXPRNQZS,
    MAXSAT,
    MINPRNCMP,
    MINPRNGAL,
    MINPRNGLO,
    MINPRNGPS,
    MINPRNIRN,
    MINPRNQZS,
    NEXOBS,
    NFREQ,
    SOLQ_SINGLE,
    STR_FILE,
    STR_MODE_R,
    STR_MODE_RW,
    STR_MODE_W,
    STR_NONE,
    STRFMT_RTCM2,
    STRFMT_RTCM3,
    SYS_CMP,
    SYS_GAL,
    SYS_GLO,
    SYS_GPS,
    SYS_IRN,
    SYS_QZS,
    SYS_SBS,
    sol_t,
)


def is_obsmsg(msg):
    """
    Test observation data message.

    :param int msg: message type
    :return: True for an observation data message
    :rtype: bool
    """
    return (
        1001 <= msg <= 1004
        or 1009 <= msg <= 1012
        or 1071 <= msg <= 1077
        or 1081 <= msg <= 1087
        or 1091 <= msg <= 1097
        or 1101 <= msg <= 1107
        or 1111 <= msg <= 1117
        or 1121 <= msg <= 1127
        or 1131 <= msg <= 1137
    )


def is_navmsg(msg):
    """
    Test navigation data message.

    :param int msg: message type
    :return: True for a navigation data message
    :rtype: bool
    """
    return msg in (1019, 1020, 1044, 1045, 1046, 1042, 63, 1041)


def is_stamsg(msg):
    """
    Test station info message.

    :param int msg: message type
    :return: True for a station information message
    :rtype: bool
    """
    return msg in (1005, 1006, 1007, 1008, 1013, 1033, 1230)


def is_tint(time, tint):
    """
    Test time interval.

    :param gtime_t time: time
    :param float tint: time interval (s) (0: all)
    :return: 1 if the time is on the interval, otherwise 0
    :rtype: int
    """
    if tint <= 0.0:
        return 1
    return math.fmod(time2gpst(time)[0] + DTTOL, tint) <= 2.0 * DTTOL


def _input_rtcm2(rtcm, data):
    from pyrtklib.rtklib.rtcm import (
        input_rtcm2,
    )

    return input_rtcm2(rtcm, data)


def _gen(rtcm, otype, msg, sync):
    from pyrtklib.rtklib import rtcm as R

    if otype == STRFMT_RTCM2:
        return R.gen_rtcm2(rtcm, msg, sync) if hasattr(R, "gen_rtcm2") else 0
    if otype == STRFMT_RTCM3:
        return R.gen_rtcm3(rtcm, msg, 0, sync) if hasattr(R, "gen_rtcm3") else 0
    return 0


class strconv_t:
    """Stream converter type."""

    def __init__(self):
        self.itype = self.otype = 0
        self.tick = [0] * 32
        self.ephsat = [0] * 32
        self.stasel = 0
        self.rtcm = rtcm_t()
        self.raw = None
        self.out = rtcm_t()


def strconvnew(itype, otype, msgs, staid, stasel, opt):
    """
    Generate a stream converter.

    :param int itype: input stream type (``STRFMT_???``)
    :param int otype: output stream type (``STRFMT_???``)
    :param str msgs: output message type and interval (, separated)
    :param int staid: station ID
    :param bool stasel: station info selection (0: remote, 1: local)
    :param str opt: receiver or RTCM options
    :return: stream converter, or None if there is no message
    :rtype: strconv_t or None
    """
    conv = strconv_t()
    conv.out.nmsg = 0
    for p in msgs.split(","):
        p = p.strip()
        if not p:
            continue
        tint = 0.0
        try:
            if "(" in p:
                msg = int(p[: p.index("(")])
                tint = float(p[p.index("(") + 1 :].rstrip(")"))
            else:
                msg = int(p)
        except ValueError:
            continue
        conv.out.msgs[conv.out.nmsg] = msg
        conv.out.tint[conv.out.nmsg] = tint
        conv.tick[conv.out.nmsg] = tickget()
        conv.ephsat[conv.out.nmsg] = 0
        conv.out.nmsg += 1
        if conv.out.nmsg >= 32:
            break
    if conv.out.nmsg <= 0:
        return None
    conv.itype = itype
    conv.otype = otype
    conv.stasel = stasel
    init_rtcm(conv.rtcm)
    init_rtcm(conv.out)
    if itype not in (STRFMT_RTCM2, STRFMT_RTCM3):
        try:
            from pyrtklib.rtklib.rcvraw import (
                init_raw,
                raw_t,
            )
        except ImportError:
            return None
        conv.raw = raw_t()
        if not init_raw(conv.raw, itype):
            return None
        conv.raw.opt = "-EPHALL %s" % opt
    if stasel:
        conv.out.staid = staid
    conv.rtcm.opt = "-EPHALL %s" % opt
    return conv


def strconvfree(conv):  # pylint: disable=unused-argument
    """
    Free stream converter.

    :param strconv_t conv: stream converter
    """
    return


def _copy_ephs(out, src, ret):
    sat, set_ = src.ephsat, src.ephset
    sys, prn = satsys(sat)
    if sys == SYS_GLO:
        out.nav.geph[prn - 1] = src.nav.geph[prn - 1].copy()
        out.ephsat, out.ephset = sat, set_
    elif sys in (SYS_GPS, SYS_GAL, SYS_QZS, SYS_CMP, SYS_IRN):
        out.nav.eph[sat - 1 + MAXSAT * set_] = src.nav.eph[
            sat - 1 + MAXSAT * set_
        ].copy()
        out.ephsat, out.ephset = sat, set_
    del ret


def _copy_obs(out, src):
    for i in range(src.obs.n):
        out.obs.data[i] = src.obs.data[i].copy()
        sys, prn = satsys(src.obs.data[i].sat)
        if sys == SYS_GLO and src.nav.glo_fcn[prn - 1]:
            out.nav.glo_fcn[prn - 1] = src.nav.glo_fcn[prn - 1]
    out.obs.n = src.obs.n


def raw2rtcm(out, raw, ret):
    """
    Copy received data from receiver raw to RTCM.

    :param rtcm_t out: output buffer
    :param raw_t raw: receiver raw data control struct
    :param int ret: decoder status
    """
    out.time = raw.time
    if ret == 1:
        for i in range(raw.obs.n):
            out.time = raw.obs.data[i].time
            out.obs.data[i] = raw.obs.data[i].copy()
            sys, prn = satsys(raw.obs.data[i].sat)
            if sys == SYS_GLO and raw.nav.glo_fcn[prn - 1]:
                out.nav.glo_fcn[prn - 1] = raw.nav.glo_fcn[prn - 1]
        out.obs.n = raw.obs.n
    elif ret == 2:
        _copy_ephs(out, raw, ret)
    elif ret == 5:
        out.sta = raw.sta.copy()
    elif ret == 9:
        for k in (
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
        ):
            setattr(out.nav, k, list(getattr(raw.nav, k)))


def rtcm2rtcm(out, rtcm, ret, stasel):
    """
    Copy received data from receiver RTCM to RTCM.

    :param rtcm_t out: output buffer
    :param rtcm_t rtcm: RTCM control struct
    :param int ret: decoder status
    :param bool stasel: station info selection (0: remote, 1: local)
    """
    out.time = rtcm.time
    if not stasel:
        out.staid = rtcm.staid
    if ret == 1:
        _copy_obs(out, rtcm)
    elif ret == 2:
        _copy_ephs(out, rtcm, ret)
    elif ret == 5:
        if not stasel:
            out.sta = rtcm.sta.copy()


_MSMSYS = (
    (1071, SYS_GPS),
    (1081, SYS_GLO),
    (1091, SYS_GAL),
    (1101, SYS_SBS),
    (1111, SYS_QZS),
    (1121, SYS_CMP),
    (1131, SYS_IRN),
)


def write_rtcm3_msm(stream, out, msg, sync):
    """
    Write rtcm3 MSM to stream.

    :param stream_t stream: stream
    :param rtcm_t out: output buffer
    :param int msg: message type
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    """
    sys = next((s for m0, s in _MSMSYS if m0 <= msg <= m0 + 6), None)
    if sys is None:
        return
    data = out.obs.data
    nobs = out.obs.n
    mask = set()
    nsat = 0
    for i in range(min(nobs, len(data))):
        if satsys(data[i].sat)[0] != sys:
            continue
        nsat += 1
        for j in range(NFREQ + NEXOBS):
            code = data[i].code[j]
            if code and code not in mask:
                mask.add(code)
    nsig = len(mask)
    if nsig > 64:
        return
    if nsig > 0:
        ns = 64 // nsig
        nmsg = (nsat - 1) // ns + 1
    else:
        ns, nmsg = 0, 1
    j = 0
    sel_all = list(data[:nobs])
    for i in range(nmsg):
        buff = []
        while len(buff) < ns and j < nobs:
            if satsys(sel_all[j].sat)[0] == sys:
                buff.append(sel_all[j])
            j += 1
        out.obs.data = buff
        out.obs.n = len(buff)
        if _gen(out, STRFMT_RTCM3, msg, 1 if i < nmsg - 1 else sync):
            S.strwrite(stream, bytes(out.buff[: out.nbyte]))
    out.obs.data = data
    out.obs.n = nobs


def write_obs(time, stream, conv):
    """
    Write obs data messages.

    :param gtime_t time: time
    :param stream_t stream: stream
    :param strconv_t conv: stream converter
    """
    j = 0
    for i in range(conv.out.nmsg):
        if not is_obsmsg(conv.out.msgs[i]) or not is_tint(time, conv.out.tint[i]):
            continue
        j = i
    for i in range(conv.out.nmsg):
        m = conv.out.msgs[i]
        if not is_obsmsg(m) or not is_tint(time, conv.out.tint[i]):
            continue
        if conv.otype == STRFMT_RTCM2:
            if not _gen(conv.out, STRFMT_RTCM2, m, int(i != j)):
                continue
            S.strwrite(stream, bytes(conv.out.buff[: conv.out.nbyte]))
        elif conv.otype == STRFMT_RTCM3:
            if m <= 1012:
                if not _gen(conv.out, STRFMT_RTCM3, m, int(i != j)):
                    continue
                S.strwrite(stream, bytes(conv.out.buff[: conv.out.nbyte]))
            else:
                write_rtcm3_msm(stream, conv.out, m, int(i != j))


def write_nav(time, stream, conv):  # pylint: disable=unused-argument
    """
    Write nav data messages.

    :param gtime_t time: time
    :param stream_t stream: stream
    :param strconv_t conv: stream converter
    """
    for i in range(conv.out.nmsg):
        m = conv.out.msgs[i]
        if not is_navmsg(m) or conv.out.tint[i] > 0.0:
            continue
        if not _gen(conv.out, conv.otype, m, 0):
            continue
        S.strwrite(stream, bytes(conv.out.buff[: conv.out.nbyte]))


_NAVSYS = {
    1019: (SYS_GPS, 0, MINPRNGPS, MAXPRNGPS),
    1020: (SYS_GLO, 0, MINPRNGLO, MAXPRNGLO),
    1044: (SYS_QZS, 0, MINPRNQZS, MAXPRNQZS),
    1045: (SYS_GAL, 1, MINPRNGAL, MAXPRNGAL),
    1046: (SYS_GAL, 0, MINPRNGAL, MAXPRNGAL),
    63: (SYS_CMP, 0, MINPRNCMP, MAXPRNCMP),
    1042: (SYS_CMP, 0, MINPRNCMP, MAXPRNCMP),
    1041: (SYS_IRN, 0, MINPRNIRN, MAXPRNIRN),
}


def nextsat(nav, sat, msg):
    """
    Next ephemeris satellite.

    :param nav_t nav: navigation data
    :param int sat: satellite number
    :param int msg: message type
    :return: satellite number (0: none)
    :rtype: int
    """
    if msg not in _NAVSYS:
        return 0
    sys, set_, p1, p2 = _NAVSYS[msg]
    s0, p0 = satsys(sat)
    if s0 != sys:
        return satno(sys, p1)
    p = p1 if p0 >= p2 else p0 + 1
    while p != p0:
        s = satno(sys, p)
        if sys == SYS_GLO:
            if nav.geph[p - 1].sat == s:
                return s
        elif nav.eph[s - 1 + MAXSAT * set_].sat == s:
            return s
        p = p1 if p >= p2 else p + 1
    return 0


def write_nav_cycle(stream, conv):
    """
    Write cyclic nav data messages.

    :param stream_t stream: stream
    :param strconv_t conv: stream converter
    """
    tick = tickget()
    for i in range(conv.out.nmsg):
        m = conv.out.msgs[i]
        if not is_navmsg(m) or conv.out.tint[i] <= 0.0:
            continue
        tint = int(conv.out.tint[i] * 1000.0)
        if S._tdiff(tick, conv.tick[i]) < tint:  # pylint: disable=protected-access
            continue
        conv.tick[i] = tick
        sat = nextsat(conv.out.nav, conv.ephsat[i], m)
        if not sat:
            continue
        conv.out.ephsat = conv.ephsat[i] = sat
        if not _gen(conv.out, conv.otype, m, 0):
            continue
        S.strwrite(stream, bytes(conv.out.buff[: conv.out.nbyte]))


def write_sta_cycle(stream, conv):
    """
    Write cyclic station info messages.

    :param stream_t stream: stream
    :param strconv_t conv: stream converter
    """
    tick = tickget()
    for i in range(conv.out.nmsg):
        m = conv.out.msgs[i]
        if not is_stamsg(m):
            continue
        tint = 30000 if conv.out.tint[i] == 0.0 else int(conv.out.tint[i] * 1000.0)
        if S._tdiff(tick, conv.tick[i]) < tint:  # pylint: disable=protected-access
            continue
        conv.tick[i] = tick
        if not _gen(conv.out, conv.otype, m, 0):
            continue
        S.strwrite(stream, bytes(conv.out.buff[: conv.out.nbyte]))


def strconv(stream, conv, buff):
    """
    Convert input data and write it to the output stream.

    :param stream_t stream: stream
    :param strconv_t conv: stream converter
    :param bytes buff: data buffer
    """
    for b in buff:
        if conv.itype == STRFMT_RTCM2:
            ret = _input_rtcm2(conv.rtcm, b)
            rtcm2rtcm(conv.out, conv.rtcm, ret, conv.stasel)
        elif conv.itype == STRFMT_RTCM3:
            ret = input_rtcm3(conv.rtcm, b)
            rtcm2rtcm(conv.out, conv.rtcm, ret, conv.stasel)
        else:
            from pyrtklib.rtklib.rcvraw import (
                input_raw,
            )

            ret = input_raw(conv.raw, conv.itype, b)
            raw2rtcm(conv.out, conv.raw, ret)
        if ret == 1:
            write_obs(conv.out.time, stream, conv)
        elif ret == 2:
            write_nav(conv.out.time, stream, conv)
    write_nav_cycle(stream, conv)
    write_sta_cycle(stream, conv)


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


class strsvr_t:
    """Stream server type."""

    def __init__(self):
        self.state = 0
        self.cycle = 0
        self.buffsize = 0
        self.nmeacycle = 0
        self.relayback = 0
        self.nstr = 0
        self.npb = 0
        self.cmds_periodic = [""] * 16
        self.nmeapos = [0.0] * 3
        self.buff = b""
        self.pbuf = bytearray()
        self.tick = 0
        self.stream = [S.stream_t() for _ in range(16)]
        self.strlog = [S.stream_t() for _ in range(16)]
        self.conv = [None] * 16
        self.thread = None
        self.lock = threading.Lock()


def strsvrthread(svr):
    """
    Stream server thread.

    :param strsvr_t svr: server control struct
    """
    sol_nmea = sol_t()
    svr.tick = tickget()
    tick_nmea = (svr.tick - 1000) & 0xFFFFFFFF
    cyc = 0
    while svr.state:
        tick = tickget()
        while svr.state:
            data = S.strread(svr.stream[0], svr.buffsize)
            if not data:
                break
            for i in range(1, svr.nstr):
                if svr.conv[i - 1]:
                    strconv(svr.stream[i], svr.conv[i - 1], data)
                else:
                    S.strwrite(svr.stream[i], data)
            S.strwrite(svr.strlog[0], data)
            with svr.lock:
                room = svr.buffsize - len(svr.pbuf)
                if room > 0:
                    svr.pbuf += data[:room]
                svr.npb = len(svr.pbuf)
        for i in range(1, svr.nstr):
            while S.strstat(svr.stream[i]) >= 2:
                data = S.strread(svr.stream[i], 1024)
                if not data:
                    break
                if i == svr.relayback:
                    S.strwrite(svr.stream[0], data)
                S.strwrite(svr.strlog[i], data)
        for i in range(svr.nstr):
            periodic_cmd(cyc * svr.cycle, svr.cmds_periodic[i], svr.stream[i])
        if (  # pylint: disable=protected-access
            0 < svr.nmeacycle <= S._tdiff(tick, tick_nmea)
        ):
            sol_nmea.stat = SOLQ_SINGLE
            sol_nmea.ns = 10
            sol_nmea.time = utc2gpst(timeget())
            sol_nmea.rr[0:3] = svr.nmeapos[0:3]
            S.strsendnmea(svr.stream[0], sol_nmea)
            tick_nmea = tick
        dt = svr.cycle - S._tdiff(tickget(), tick)  # pylint: disable=protected-access
        if dt > 0:
            _time.sleep(dt / 1000.0)
        cyc += 1
    for i in range(svr.nstr):
        S.strclose(svr.stream[i])
    for i in range(svr.nstr):
        S.strclose(svr.strlog[i])
    svr.npb = 0
    svr.pbuf = bytearray()


def strsvrinit(svr, nout):
    """
    Initialize the stream server.

    :param strsvr_t svr: stream server struct
    :param int nout: number of output streams
    """
    tracet(3, "strsvrinit: nout=%d\n" % nout)
    svr.__init__()  # pylint: disable=unnecessary-dunder-call
    svr.nstr = min(nout + 1, 16)


def strsvrstart(svr, opts, strs, paths, logs, conv, cmds, cmds_periodic, nmeapos):
    """
    Start the stream server.

    Each list has one item per stream (0: input, 1-: outputs).

    :param strsvr_t svr: stream server struct
    :param list opts: {inactive timeout (ms), reconnect interval (ms), rate averaging
        time (ms), buffer size (bytes), server cycle (ms), NMEA cycle (ms), file swap
        margin (s), relay back stream}
    :param list strs: stream types (0: input, 1-: outputs)
    :param list paths: stream paths
    :param list logs: log file paths
    :param list conv: converters of the output streams (None: no conversion)
    :param list cmds: start-up commands
    :param list cmds_periodic: periodic commands
    :param list nmeapos: NMEA request position (ECEF) (m) (None: no)
    :return: status (0: error, 1: ok)
    :rtype: int
    """
    tracet(3, "strsvrstart:\n")
    if svr.state:
        return 0
    S.strinitcom()
    stropt = [opts[0], opts[1], opts[2], opts[3], opts[6]]
    S.strsetopt(stropt)
    svr.cycle = opts[4]
    svr.buffsize = max(opts[3], 4096)
    svr.nmeacycle = 1000 if 0 < opts[5] < 1000 else opts[5]
    svr.relayback = opts[7]
    svr.nmeapos = list(nmeapos[0:3]) if nmeapos else [0.0] * 3
    for i in range(svr.nstr):
        svr.cmds_periodic[i] = (
            cmds_periodic[i] if cmds_periodic and cmds_periodic[i] else ""
        )
    for i in range(svr.nstr - 1):
        svr.conv[i] = conv[i] if conv else None
    svr.pbuf = bytearray()
    file1 = paths[0].split("::")[0]
    for i in range(svr.nstr):
        file2 = paths[i].split("::")[0]
        if i > 0 and file1 and file1 == file2:
            svr.stream[i].msg.s = "output path error: %-512.512s" % file2
            for k in range(i - 1, -1, -1):
                S.strclose(svr.stream[k])
            return 0
        rw = (
            (STR_MODE_R if i == 0 else STR_MODE_W)
            if strs[i] == STR_FILE
            else STR_MODE_RW
        )
        if S.stropen(svr.stream[i], strs[i], rw, paths[i]):
            continue
        for k in range(i - 1, -1, -1):
            S.strclose(svr.stream[k])
        return 0
    for i in range(svr.nstr):
        if strs[i] in (STR_NONE, STR_FILE) or not logs or not logs[i]:
            continue
        S.stropen(svr.strlog[i], STR_FILE, STR_MODE_W, logs[i])
    for i in range(svr.nstr):
        if not cmds or not cmds[i]:
            continue
        S.strwrite(svr.stream[i], b"")
        _time.sleep(0.1)
        S.strsendcmd(svr.stream[i], cmds[i])
    svr.state = 1
    svr.thread = threading.Thread(target=strsvrthread, args=(svr,), daemon=True)
    svr.thread.start()
    return 1


def strsvrstop(svr, cmds):
    """
    Stop the stream server.

    :param strsvr_t svr: stream server struct
    :param list cmds: stop commands of the streams (None: no command)
    """
    tracet(3, "strsvrstop:\n")
    for i in range(svr.nstr):
        if cmds and cmds[i]:
            S.strsendcmd(svr.stream[i], cmds[i])
    svr.state = 0
    if svr.thread:
        svr.thread.join(10.0)


def strsvrstat(svr):
    """
    Get the stream server status.

    :param strsvr_t svr: stream server struct
    :return: (stream status, log status, bytes, bit rates (bps), message)
    :rtype: tuple
    """
    stat, log_stat, byte, bps = [], [], [], []
    msg = ""
    for i in range(svr.nstr):
        inb, inr, outb, outr = S.strsum(svr.stream[i])
        if i == 0:
            byte.append(inb)
            bps.append(inr)
        else:
            byte.append(outb)
            bps.append(outr)
        m = []
        stat.append(S.strstat(svr.stream[i], m))
        if m and m[0]:
            msg += "(%d) %s " % (i, m[0])
        log_stat.append(S.strstat(svr.strlog[i]))
    return stat, log_stat, byte, bps, msg


def strsvrpeek(svr, nmax):
    """
    Peek the input data of the stream server.

    :param strsvr_t svr: stream server struct
    :param int nmax: buffer size (bytes)
    :return: input data
    :rtype: bytes
    """
    if not svr.state:
        return b""
    with svr.lock:
        data = bytes(svr.pbuf[:nmax])
        del svr.pbuf[:nmax]
        svr.npb = len(svr.pbuf)
    return data


__all__ = [
    "strconv_t",
    "strconvnew",
    "strconvfree",
    "strsvr_t",
    "strsvrinit",
    "strsvrstart",
    "strsvrstop",
    "strsvrstat",
    "strsvrpeek",
    "STR_MODE_W",
]
