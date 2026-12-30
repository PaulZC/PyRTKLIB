"""postpos.py : post-processing positioning (port of RTKLIB postpos.c).

postpos() is the engine behind rnx2rtkp and RTKPOST: it reads RINEX obs/nav,
precise ephemeris/clock, SBAS, IONEX, DCB and ERP files, runs rtkpos() forward,
backward or combined, and writes the solution file(s).

Copyright (C) 2007-2020 T.Takasu, rtklibexplorer contributors (BSD-2-Clause).
Python port for PyRTKLIB.
"""

import math
import sys

from pyrtklib.rtklib.rtklib_h import *  # pylint: disable=wildcard-import,unused-wildcard-import
from pyrtklib.rtklib import rtkcmn
from pyrtklib.rtklib.rtkcmn import (
    trace,
    traceopen,
    traceclose,
    tracelevel,
    timediff,
    timeadd,
    time2gpst,
    gpst2time,
    gpst2utc,
    time2str,
    ecef2pos,
    ecef2enu,
    enu2ecef,
    deg2dms,
    norm,
    satsys,
    satno2id,
    screent,
    getbitu,
    reppath,
    reppaths,
    createdir,
    readpcv,
    searchpcv,
    readblq,
    readerp,
    getstapos,
    sortobs,
    uniqnav,
    timeget,
    sat2freq,
    smoother,
    f32,
)
from pyrtklib.rtklib.rinex import readrnxt, readrnxc
from pyrtklib.rtklib.preceph import readsp3, readdcb
from pyrtklib.rtklib.ionex import readtec
from pyrtklib.rtklib.sbas import sbsreadmsg, sbsupdatecorr
from pyrtklib.rtklib.geoid import opengeoid, closegeoid
from pyrtklib.rtklib.solution import outsol, outsolhead, outprcopt
from pyrtklib.rtklib.pntpos import pntpos
from pyrtklib.rtklib.rtkpos import rtkinit, rtkfree, rtkpos, rtkopenstat, rtkclosestat

MAXPRCDAYS = 100
MAXINFILE = 1000
MAXINVALIDTM = 100


def SQRT(x):
    """
    Square root that accepts negative values.

    :param float x: input value
    :return: square root, 0.0 if x is not positive or is NaN
    :rtype: float
    """
    return 0.0 if (x <= 0.0 or math.isnan(x)) else math.sqrt(x)


class _State:
    """module statics of postpos.c"""

    def __init__(self):
        self.pcvss = pcvs_t()
        self.pcvsr = pcvs_t()
        self.obss = obs_t()
        self.navs = nav_t()
        self.sbss = sbs_t()
        self.stas = [sta_t() for _ in range(MAXRCV)]
        self.nepoch = 0
        self.nitm = 0
        self.iobsu = 0
        self.iobsr = 0
        self.isbs = 0
        self.iitm = 0
        self.reverse = 0
        self.aborts = 0
        self.solf = []
        self.solb = []
        self.rbf = []
        self.rbb = []
        self.isolf = 0
        self.isolb = 0
        self.proc_rov = ""
        self.proc_base = ""
        self.rtcm_file = ""
        self.rtcm_path = ""
        self.invalidtm = []
        self.rtcm = None
        self.fp_rtcm = None


S = _State()


def checkbrk(msg):
    """
    Show a message and test for abort.

    :param str msg: message text
    :return: abort status (1: abort, 0: continue)
    :rtype: int
    """
    if not msg:
        return rtkcmn.showmsg("")
    if S.proc_rov and S.proc_base:
        msg += " (%s-%s)" % (S.proc_rov, S.proc_base)
    elif S.proc_rov:
        msg += " (%s)" % S.proc_rov
    elif S.proc_base:
        msg += " (%s)" % S.proc_base
    return rtkcmn.showmsg(msg)


def opt2sep(opt):
    """
    Field separator of the solution options.

    :param solopt_t opt: solution options
    :return: field separator
    :rtype: str
    """
    if not opt.sep:
        return " "
    if opt.sep == "\\t":
        return "\t"
    return opt.sep


def _w(fp, s):
    fp.write(s.encode("latin-1") if "b" in getattr(fp, "mode", "") else s)


def outrpos(fp, r, opt):
    """
    Output reference position.

    :param file fp: file object
    :param list r: reference position (ECEF) (m)
    :param solopt_t opt: solution options
    """
    trace(3, "outrpos :\n")
    sep = opt2sep(opt)
    if opt.posf in (SOLF_LLH, SOLF_ENU):
        pos = ecef2pos(r)
        if opt.degf:
            dms1 = deg2dms(pos[0] * R2D, 5)
            dms2 = deg2dms(pos[1] * R2D, 5)
            _w(
                fp,
                "%3.0f%s%02.0f%s%08.5f%s%4.0f%s%02.0f%s%08.5f%s%10.4f"
                % (
                    dms1[0],
                    sep,
                    dms1[1],
                    sep,
                    dms1[2],
                    sep,
                    dms2[0],
                    sep,
                    dms2[1],
                    sep,
                    dms2[2],
                    sep,
                    pos[2],
                ),
            )
        else:
            _w(
                fp,
                "%13.9f%s%14.9f%s%10.4f"
                % (pos[0] * R2D, sep, pos[1] * R2D, sep, pos[2]),
            )
    elif opt.posf == SOLF_XYZ:
        _w(fp, "%14.4f%s%14.4f%s%14.4f" % (r[0], sep, r[1], sep, r[2]))


def outheader(fp, file, n, popt, sopt):
    """
    Output header.

    :param file fp: file object
    :param list file: input file paths
    :param int n: number of items
    :param prcopt_t popt: processing options
    :param solopt_t sopt: solution options
    """
    s1 = ["GPST", "UTC", "JST"]
    trace(3, "outheader: n=%d\n" % n)
    if sopt.posf in (SOLF_NMEA, SOLF_STAT):
        return
    if sopt.outhead:
        if not sopt.prog:
            _w(
                fp,
                "%s program   : RTKLIB ver.%s %s\n"
                % (COMMENTH, VER_RTKLIB, PATCH_LEVEL),
            )
        else:
            _w(fp, "%s program   : %s\n" % (COMMENTH, sopt.prog))
        for i in range(n):
            _w(fp, "%s inp file  : %s\n" % (COMMENTH, file[i]))
        data = S.obss.data
        nobs = S.obss.n
        i = 0
        while i < nobs and data[i].rcv != 1:
            i += 1
        j = nobs - 1
        while j >= 0 and data[j].rcv != 1:
            j -= 1
        if j < i:
            _w(fp, "\n%s no rover obs data\n" % COMMENTH)
            return
        ts = data[i].time
        te = data[j].time
        t1, w1 = time2gpst(ts)
        t2, w2 = time2gpst(te)
        if sopt.times >= 1:
            ts = gpst2utc(ts)
            te = gpst2utc(te)
        if sopt.times == 2:
            ts = timeadd(ts, 9 * 3600.0)
            te = timeadd(te, 9 * 3600.0)
        s2 = time2str(ts, 1)
        s3 = time2str(te, 1)
        _w(
            fp,
            "%s obs start : %s %s (week%04d %8.1fs)\n"
            % (COMMENTH, s2, s1[sopt.times], w1, t1),
        )
        _w(
            fp,
            "%s obs end   : %s %s (week%04d %8.1fs)\n"
            % (COMMENTH, s3, s1[sopt.times], w2, t2),
        )
    if sopt.outopt:
        outprcopt(fp, popt)
    if PMODE_DGPS <= popt.mode <= PMODE_FIXED and popt.mode != PMODE_MOVEB:
        _w(fp, "%s ref pos   : " % COMMENTH)
        outrpos(fp, popt.rb, sopt)
        _w(fp, "\n")
    if sopt.outhead or sopt.outopt:
        _w(fp, "%s\n" % COMMENTH)
    outsolhead(fp, sopt)


def nextobsf(obs, i, rcv):
    """
    Search the next observation epoch forward.

    :param obs_t obs: observation data
    :param int i: index
    :param int rcv: receiver number (1: rover, 2: base)
    :return: (number of observations, index of the epoch)
    :rtype: tuple
    """
    data = obs.data
    while i < obs.n:
        if data[i].rcv == rcv:
            break
        i += 1
    n = 0
    while i + n < obs.n:
        if data[i + n].rcv != rcv:
            break
        if timediff(data[i + n].time, data[i].time) > DTTOL:
            break
        n += 1
    return n, i


def nextobsb(obs, i, rcv):
    """
    Search the next observation epoch backward.

    :param obs_t obs: observation data
    :param int i: index
    :param int rcv: receiver number (1: rover, 2: base)
    :return: (number of observations, index of the epoch)
    :rtype: tuple
    """
    data = obs.data
    while i >= 0:
        if data[i].rcv == rcv:
            break
        i -= 1
    n = 0
    while i - n >= 0:
        if data[i - n].rcv != rcv:
            break
        if timediff(data[i - n].time, data[i].time) < -DTTOL:
            break
        n += 1
    return n, i


def update_rtcm_ssr(time):
    """
    Update the SSR corrections from the RTCM file up to a time.

    :param gtime_t time: time
    """
    from pyrtklib.rtklib.rtcm import (
        input_rtcm3f,
        CFile,
    )

    _, path = reppath(S.rtcm_file, time, "", "")
    if path != S.rtcm_path:
        S.rtcm_path = path
        if S.fp_rtcm:
            S.fp_rtcm.close()
        try:
            S.fp_rtcm = CFile(open(path, "rb"))  # pylint: disable=consider-using-with
        except OSError:
            S.fp_rtcm = None
        if S.fp_rtcm:
            S.rtcm.time = time
            input_rtcm3f(S.rtcm, S.fp_rtcm)
            trace(2, "rtcm file open: %s\n" % path)
    if not S.fp_rtcm:
        return
    while timediff(S.rtcm.time, time) < 1e-3:
        if input_rtcm3f(S.rtcm, S.fp_rtcm) < -1:
            break
        for i in range(MAXSAT):
            ssr = S.rtcm.ssr[i]
            if (
                not ssr.update
                or ssr.iod[0] != ssr.iod[1]
                or timediff(time, ssr.t0[0]) < -1e-3
            ):
                continue
            S.navs.ssr[i] = ssr.copy() if hasattr(ssr, "copy") else ssr
            ssr.update = 0


def inputobs(obs, solq, popt):
    """
    Input the next epoch of observation data, navigation messages and SBAS corrections.

    :param list obs: observations of the epoch, output
    :param int solq: solution quality of the previous epoch
    :param prcopt_t popt: processing options
    :return: number of observations (-1: end of data)
    :rtype: int
    """
    trace(
        3,
        "\ninfunc  : dir=%d iobsu=%d iobsr=%d isbs=%d\n"
        % (S.reverse, S.iobsu, S.iobsr, S.isbs),
    )
    obss = S.obss
    data = obss.data
    if 0 <= S.iobsu < obss.n:
        time = data[S.iobsu].time
        rtkcmn.settime(time)
        if checkbrk("processing : %s Q=%d" % (time2str(time, 0), solq)):
            S.aborts = 1
            rtkcmn.showmsg("aborted")
            return -1
    del obs[:]
    if not S.reverse:
        nu, S.iobsu = nextobsf(obss, S.iobsu, 1)
        if nu <= 0:
            return -1
        for i in range(nu):
            if len(obs) >= MAXOBS * 2:
                break
            obs.append(data[S.iobsu + i].copy())
        if S.iobsr < obss.n:
            if popt.intpref:
                nr, S.iobsr = nextobsf(obss, S.iobsr, 2)
                while nr > 0:
                    if timediff(data[S.iobsr].time, data[S.iobsu].time) > -DTTOL:
                        break
                    S.iobsr += nr
                    nr, S.iobsr = nextobsf(obss, S.iobsr, 2)
            else:
                dt = abs(timediff(data[S.iobsr].time, data[S.iobsu].time))
                i = S.iobsr
                nr, i = nextobsf(obss, i, 2)
                while nr > 0:
                    dt_next = abs(timediff(data[i].time, data[S.iobsu].time))
                    if dt_next > dt:
                        break
                    dt = dt_next
                    S.iobsr = i
                    i += nr
                    nr, i = nextobsf(obss, i, 2)
            nr, S.iobsr = nextobsf(obss, S.iobsr, 2)
            for i in range(nr):
                if len(obs) >= MAXOBS * 2:
                    break
                obs.append(data[S.iobsr + i].copy())
        S.iobsu += nu
        sbss = S.sbss
        while S.isbs < sbss.n:
            m = sbss.msgs[S.isbs]
            time = gpst2time(m.week, m.tow)
            if getbitu(m.msg, 8, 6) != 9:
                sbsupdatecorr(m, S.navs)
            if timediff(time, obs[0].time) > -1.0 - DTTOL:
                break
            S.isbs += 1
        if S.rtcm_file:
            update_rtcm_ssr(obs[0].time)
    else:
        nu, S.iobsu = nextobsb(obss, S.iobsu, 1)
        if nu <= 0:
            return -1
        for i in range(nu):
            if len(obs) >= MAXOBS * 2:
                break
            obs.append(data[S.iobsu - nu + 1 + i].copy())
        if S.iobsr >= 0:
            if popt.intpref:
                nr, S.iobsr = nextobsb(obss, S.iobsr, 2)
                while nr > 0:
                    if timediff(data[S.iobsr].time, data[S.iobsu].time) < DTTOL:
                        break
                    S.iobsr -= nr
                    nr, S.iobsr = nextobsb(obss, S.iobsr, 2)
            else:
                dt = abs(timediff(data[S.iobsr].time, data[S.iobsu].time))
                i = S.iobsr
                nr, i = nextobsb(obss, i, 2)
                while nr > 0:
                    dt_next = abs(timediff(data[i].time, data[S.iobsu].time))
                    if dt_next > dt:
                        break
                    dt = dt_next
                    S.iobsr = i
                    i -= nr
                    nr, i = nextobsb(obss, i, 2)
            nr, S.iobsr = nextobsb(obss, S.iobsr, 2)
            for i in range(nr):
                if len(obs) >= MAXOBS * 2:
                    break
                obs.append(data[S.iobsr - nr + 1 + i].copy())
        S.iobsu -= nu
        sbss = S.sbss
        while S.isbs >= 0 and sbss.n > 0:
            m = sbss.msgs[S.isbs]
            time = gpst2time(m.week, m.tow)
            if getbitu(m.msg, 8, 6) != 9:
                sbsupdatecorr(m, S.navs)
            if timediff(time, obs[0].time) < 1.0 + DTTOL:
                break
            S.isbs -= 1
    return len(obs)


def outinvalidtm(fptm, opt, tm):
    """
    Output to file message of invalid time mark.

    :param file fptm: time mark output file object (None: none)
    :param solopt_t opt: solution options
    :param gtime_t tm: time mark
    """
    time = tm
    timeu = 0 if opt.timeu < 0 else (20 if opt.timeu > 20 else opt.timeu)
    if opt.times >= TIMES_UTC:
        time = gpst2utc(time)
    if opt.times == TIMES_JST:
        time = timeadd(time, 9 * 3600.0)
    if opt.timef:
        s = time2str(time, timeu)
    else:
        gpst, week = time2gpst(time)
        if 604800 - gpst < 0.5 / math.pow(10.0, timeu):
            week += 1
            gpst = 0.0
        s = "%4d   %*.*f" % (week, 6 + (0 if timeu <= 0 else timeu + 1), timeu, gpst)
    s += "   Q=0, Time mark is not valid\n"
    _w(fptm, s)


def fillsoltm(solold, solnew, tm):
    """
    Interpolate the solution at a time mark.

    :param sol_t solold: solution before the time mark
    :param sol_t solnew: solution after the time mark
    :param gtime_t tm: time mark
    :return: solution at the time mark
    :rtype: sol_t
    """
    sol = solold.copy()
    if solold.stat == 0 or solnew.stat == 0:
        sol.stat = 0
    else:
        sol.stat = max(solold.stat, solnew.stat)
    sol.ns = min(solold.ns, solnew.ns)
    sol.ratio = min(solold.ratio, solnew.ratio)
    t1 = solold.time
    t2 = solnew.time
    sol.time = tm
    for i in range(6):
        dt = timediff(tm, t1)
        dr = solnew.rr[i] - solold.rr[i]
        # pylint: disable-next=arguments-out-of-order
        sol.rr[i] = solold.rr[i] + dt / timediff(t2, t1) * dr
    return sol


def corr_phase_bias_ssr(obs, n, nav):
    """
    Carrier-phase bias correction by SSR.

    :param list obs: observation data records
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


_PRI_PROC = [6, 1, 2, 3, 4, 5, 1, 6]


def procpos(fp, fptm, popt, sopt, rtk, mode):
    """
    Process positioning.

    :param fp: file object
    :type fp: file or None
    :param fptm: time mark output file object (None: none)
    :type fptm: file or None
    :param prcopt_t popt: processing options
    :param solopt_t sopt: solution options
    :param rtk_t rtk: RTK control struct
    :param int mode: solution mode (0: forward or backward, 1: combined)
    """
    time = gtime_t()
    sol = sol_t()
    oldsol = sol_t()
    rb = [0.0] * 3
    pri = _PRI_PROC
    trace(3, "procpos : mode=%d\n" % mode)
    solstatic = sopt.solstatic and popt.mode in (
        PMODE_STATIC,
        PMODE_STATIC_START,
        PMODE_PPP_STATIC,
    )
    S.rtcm_path = ""
    obs_buf = []
    while True:
        nobs = inputobs(obs_buf, rtk.sol.stat, popt)
        if nobs < 0:
            break
        obs = [
            o
            for o in obs_buf[:nobs]
            if (satsys(o.sat)[0] & popt.navsys) and popt.exsats[o.sat - 1] != 1
        ]
        n = len(obs)
        if n <= 0:
            continue
        if "-ENA_FCB" not in popt.pppopt:
            corr_phase_bias_ssr(obs, n, S.navs)
        if not rtkpos(rtk, obs, n, S.navs):
            if rtk.sol.eventime.time != 0:
                if mode == SOLMODE_SINGLE_DIR:
                    if fptm:
                        outinvalidtm(fptm, sopt, rtk.sol.eventime)
                elif not S.reverse and S.nitm < MAXINVALIDTM:
                    S.invalidtm.append(rtk.sol.eventime)
                    S.nitm += 1
            continue
        if mode == SOLMODE_SINGLE_DIR:
            if not solstatic:
                outsol(fp, rtk.sol, rtk.rb, sopt)
            elif time.time == 0 or pri[rtk.sol.stat] <= pri[sol.stat]:
                sol = rtk.sol.copy()
                rb = [rtk.rb[i] for i in range(3)]
                if time.time == 0 or timediff(rtk.sol.time, time) < 0.0:
                    time = rtk.sol.time
            if rtk.sol.eventime.time != 0:
                newsol = fillsoltm(oldsol, rtk.sol, rtk.sol.eventime)
                if not solstatic and mode == SOLMODE_SINGLE_DIR:
                    if fptm:
                        outsol(fptm, newsol, rb, sopt)
            oldsol = rtk.sol.copy()
        elif not S.reverse:
            if S.isolf >= S.nepoch:
                return
            S.solf.append(rtk.sol.copy())
            S.rbf.append([rtk.rb[i] for i in range(3)])
            S.isolf += 1
        else:
            if S.isolb >= S.nepoch:
                return
            S.solb.append(rtk.sol.copy())
            S.rbb.append([rtk.rb[i] for i in range(3)])
            S.isolb += 1
    if mode == SOLMODE_SINGLE_DIR and solstatic and time.time != 0:
        sol.time = time
        outsol(fp, sol, rb, sopt)


def valcomb(solf, solb, rbf, rbb, popt):
    """
    Validation of combined solutions.

    :param sol_t solf: forward solution
    :param sol_t solb: backward solution
    :param list rbf: base position of the forward solution (ECEF) (m)
    :param list rbb: base position of the backward solution (ECEF) (m)
    :param prcopt_t popt: processing options
    :return: 1 if the solutions agree, otherwise 0
    :rtype: int
    """
    trace(4, "valcomb :\n")
    dr = [0.0] * 3
    var = [0.0] * 3
    for i in range(3):
        dr[i] = solf.rr[i] - solb.rr[i]
        if popt.mode == PMODE_MOVEB:
            dr[i] -= rbf[i] - rbb[i]
        var[i] = float(solf.qr[i]) + float(solb.qr[i])
    for i in range(3):
        if dr[i] * dr[i] <= 16.0 * var[i]:
            continue
        tstr = time2str(solf.time, 2)
        trace(
            2,
            "degrade fix to float: %s dr=%.3f %.3f %.3f std=%.3f %.3f %.3f\n"
            % (
                tstr[11:],
                dr[0],
                dr[1],
                dr[2],
                SQRT(var[0]),
                SQRT(var[1]),
                SQRT(var[2]),
            ),
        )
        return 0
    return 1


def _qmat(q):
    Q = [0.0] * 9
    for k in range(3):
        Q[k + k * 3] = q[k]
    Q[1] = Q[3] = q[3]
    Q[5] = Q[7] = q[4]
    Q[2] = Q[6] = q[5]
    return Q


def combres(fp, fptm, popt, sopt):
    """
    Combine forward/backward solutions and save results.

    :param file fp: file object
    :param file fptm: time mark output file object (None: none)
    :param prcopt_t popt: processing options
    :param solopt_t sopt: solution options
    """
    time = gtime_t()
    sol = sol_t()
    oldsol = sol_t()
    rbs = [0.0] * 3
    rb = [0.0] * 3
    pri = [7, 1, 2, 3, 4, 5, 1, 6]
    trace(3, "combres : isolf=%d isolb=%d\n" % (S.isolf, S.isolb))
    solstatic = sopt.solstatic and popt.mode in (
        PMODE_STATIC,
        PMODE_STATIC_START,
        PMODE_PPP_STATIC,
    )
    solf, solb, rbf, rbb = S.solf, S.solb, S.rbf, S.rbb
    sols = sol_t()
    i = 0
    j = S.isolb - 1
    while i < S.isolf and j >= 0:
        tt = timediff(solf[i].time, solb[j].time)
        skip = False
        if tt < -DTTOL:
            sols = solf[i].copy()
            rbs = list(rbf[i])
            j += 1
        elif tt > DTTOL:
            sols = solb[j].copy()
            rbs = list(rbb[j])
            i -= 1
        elif pri[solf[i].stat] < pri[solb[j].stat]:
            sols = solf[i].copy()
            rbs = list(rbf[i])
        elif pri[solf[i].stat] > pri[solb[j].stat]:
            sols = solb[j].copy()
            rbs = list(rbb[j])
        else:
            sols = solf[i].copy()
            sols.time = timeadd(sols.time, -tt / 2.0)
            if popt.mode in (PMODE_KINEMA, PMODE_MOVEB) and sols.stat == SOLQ_FIX:
                if not valcomb(solf[i], solb[j], rbf[i], rbb[j], popt):
                    sols.stat = SOLQ_FLOAT
            Qf = _qmat(solf[i].qr)
            Qb = _qmat(solb[j].qr)
            Qs = [0.0] * 9
            if popt.mode == PMODE_MOVEB:
                rr_f = [solf[i].rr[k] - rbf[i][k] for k in range(3)]
                rr_b = [solb[j].rr[k] - rbb[j][k] for k in range(3)]
                rr_s = [0.0] * 3
                if smoother(rr_f, Qf, rr_b, Qb, 3, rr_s, Qs):
                    skip = True
                else:
                    for k in range(3):
                        sols.rr[k] = rbs[k] + rr_s[k]
            else:
                rr_s = [0.0] * 3
                if smoother(solf[i].rr[0:3], Qf, solb[j].rr[0:3], Qb, 3, rr_s, Qs):
                    skip = True
                else:
                    sols.rr[0:3] = rr_s
            if not skip:
                sols.qr[0] = f32(Qs[0])
                sols.qr[1] = f32(Qs[4])
                sols.qr[2] = f32(Qs[8])
                sols.qr[3] = f32(Qs[1])
                sols.qr[4] = f32(Qs[5])
                sols.qr[5] = f32(Qs[2])
                if popt.dynamics:
                    Qf = _qmat(solf[i].qv)
                    Qb = _qmat(solb[j].qv)
                    rv = [0.0] * 3
                    if smoother(solf[i].rr[3:6], Qf, solb[j].rr[3:6], Qb, 3, rv, Qs):
                        skip = True
                    else:
                        sols.rr[3:6] = rv
                        sols.qv[0] = f32(Qs[0])
                        sols.qv[1] = f32(Qs[4])
                        sols.qv[2] = f32(Qs[8])
                        sols.qv[3] = f32(Qs[1])
                        sols.qv[4] = f32(Qs[5])
                        sols.qv[5] = f32(Qs[2])
        if not skip:
            if not solstatic:
                outsol(fp, sols, rbs, sopt)
            elif time.time == 0 or pri[sols.stat] <= pri[sol.stat]:
                sol = sols.copy()
                rb = list(rbs)
                if time.time == 0 or timediff(sols.time, time) < 0.0:
                    time = sols.time
            if S.iitm < S.nitm and timediff(S.invalidtm[S.iitm], sols.time) < 0.0:
                outinvalidtm(fptm, sopt, S.invalidtm[S.iitm])
                S.iitm += 1
            if sols.eventime.time != 0:
                newsol = fillsoltm(oldsol, sols, sols.eventime)
                if not solstatic:
                    outsol(fptm, newsol, rb, sopt)
            oldsol = sols.copy()
        i += 1
        j -= 1
    if solstatic and time.time != 0:
        sol.time = time
        outsol(fp, sol, rb, sopt)


def _excluded(f):
    return "%r" in f or "%b" in f


def readpreceph(infile, n, prcopt, nav, sbs):
    """
    Read precise ephemeris, SBAS data and TEC grids, and open the RTCM file.

    :param list infile: input file path
    :param int n: number of items
    :param prcopt_t prcopt: processing options
    :param nav_t nav: navigation data
    :param sbs_t sbs: SBAS messages
    """
    from pyrtklib.rtklib.rtcm import (
        init_rtcm,
        rtcm_t,
    )

    trace(2, "readpreceph: n=%d\n" % n)
    nav.peph = []
    nav.ne = nav.nemax = 0
    nav.pclk = []
    nav.nc = nav.ncmax = 0
    sbs.msgs = []
    sbs.n = sbs.nmax = 0
    for i in range(n):
        if _excluded(infile[i]):
            continue
        readsp3(infile[i], nav, 0)
    for i in range(n):
        if _excluded(infile[i]):
            continue
        readrnxc(infile[i], nav)
    for i in range(n):
        if _excluded(infile[i]):
            continue
        sbsreadmsg(infile[i], prcopt.sbassatsel, sbs)
    S.rtcm_file = S.rtcm_path = ""
    S.fp_rtcm = None
    for i in range(n):
        k = infile[i].rfind(".")
        if k >= 0 and infile[i][k:] in (".rtcm3", ".RTCM3"):
            S.rtcm_file = infile[i]
            S.rtcm = rtcm_t()
            init_rtcm(S.rtcm)
            break


def freepreceph(nav, sbs):
    """
    Free prec ephemeris and SBAS data.

    :param nav_t nav: navigation data
    :param sbs_t sbs: SBAS messages
    """
    trace(3, "freepreceph:\n")
    nav.peph = []
    nav.ne = nav.nemax = 0
    nav.pclk = []
    nav.nc = nav.ncmax = 0
    sbs.msgs = []
    sbs.n = sbs.nmax = 0
    nav.tec = []
    nav.nt = nav.ntmax = 0
    if S.fp_rtcm:
        S.fp_rtcm.close()
        S.fp_rtcm = None


def readobsnav(ts, te, ti, infile, index, n, prcopt, obs, nav, sta):
    """
    Read observation and navigation data.

    :param gtime_t ts: start time (time.time == 0: no limit)
    :param gtime_t te: end time (time.time == 0: no limit)
    :param float ti: time interval (s)
    :param list infile: input file path
    :param list index: input file indices
    :param int n: number of items
    :param prcopt_t prcopt: processing options
    :param obs_t obs: observation data
    :param nav_t nav: navigation data
    :param list sta: station parameters (0: rover, 1: base)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "readobsnav: ts=%s n=%d\n" % (time2str(ts, 0), n))
    obs.data = []
    obs.n = obs.nmax = 0
    nav.eph = []
    nav.n = nav.nmax = 0
    nav.geph = []
    nav.ng = nav.ngmax = 0
    nav.seph = []
    nav.ns = nav.nsmax = 0
    S.nepoch = 0
    ind = 0
    nobs = 0
    rcv = 1
    for i in range(n):
        if checkbrk(""):
            return 0
        if index[i] != ind:
            if obs.n > nobs:
                rcv += 1
            ind = index[i]
            nobs = obs.n
        tsw, tew = ts, te
        if rcv > 1:
            if tsw.time >= 60:
                tsw = timeadd(tsw, -60)
            if tew.time > 0:
                tew = timeadd(tew, 60)
        if (
            readrnxt(
                infile[i],
                rcv,
                tsw,
                tew,
                ti,
                prcopt.rnxopt[0 if rcv <= 1 else 1],
                obs,
                nav,
                sta[rcv - 1] if rcv <= 2 else None,
            )
            < 0
        ):
            checkbrk("error : insufficient memory")
            trace(1, "insufficient memory\n")
            return 0
    if obs.n <= 0:
        checkbrk("error : no obs data")
        trace(1, "\n")
        return 0
    if nav.n <= 0 and nav.ng <= 0 and nav.ns <= 0 and prcopt.sateph != EPHOPT_PREC:
        checkbrk("error : no nav data")
        trace(1, "\n")
        return 0
    S.nepoch = sortobs(obs)
    uniqnav(nav)
    if ts.time == 0 or te.time == 0:
        i = 0
        while i < obs.n and obs.data[i].rcv != 1:
            i += 1
        j = obs.n - 1
        while j >= 0 and obs.data[j].rcv != 1:
            j -= 1
        if i < j:
            if ts.time == 0:
                ts = obs.data[i].time
            if te.time == 0:
                te = obs.data[j].time
            rtkcmn.settspan(ts, te)
    return 1


def freeobsnav(obs, nav):
    """
    Free obs and nav data.

    :param obs_t obs: observation data
    :param nav_t nav: navigation data
    """
    trace(3, "freeobsnav:\n")
    obs.data = []
    obs.n = obs.nmax = 0
    nav.eph = []
    nav.n = nav.nmax = 0
    nav.geph = []
    nav.ng = nav.ngmax = 0
    nav.seph = []
    nav.ns = nav.nsmax = 0


def avepos(ra, rcv, obs, nav, opt):
    """
    Average of single position.

    :param list ra: average position (ECEF) (m), output
    :param int rcv: receiver number (1: rover, 2: base)
    :param obs_t obs: observation data
    :param nav_t nav: navigation data
    :param prcopt_t opt: processing options
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    ts = gtime_t()
    sol = sol_t()  # C reuses one sol: pntpos starts from the previous fix
    n = 0
    trace(3, "avepos: rcv=%d obs.n=%d\n" % (rcv, obs.n))
    for i in range(3):
        ra[i] = 0.0
    iobs = 0
    while True:
        m, iobs = nextobsf(obs, iobs, rcv)
        if m <= 0:
            break
        data = []
        for i in range(min(m, MAXOBS)):
            d = obs.data[iobs + i]
            if (satsys(d.sat)[0] & opt.navsys) and opt.exsats[d.sat - 1] != 1:
                data.append(d)
        iobs += m
        if not data or not screent(data[0].time, ts, ts, 1.0):
            continue
        stat, _ = pntpos(data, len(data), nav, opt, sol)
        if not stat:
            continue
        for i in range(3):
            ra[i] += sol.rr[i]
        n += 1
    if n <= 0:
        trace(1, "no average of base station position\n")
        return 0
    for i in range(3):
        ra[i] /= n
    return 1


def antpos(opt, rcvno, obs, nav, stas, posfile):
    """
    Antenna phase center position.

    :param prcopt_t opt: processing options
    :param int rcvno: receiver number (1: rover, 2: base)
    :param obs_t obs: observation data
    :param nav_t nav: navigation data
    :param list stas: stations
    :param str posfile: station position file path
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    rr = opt.ru if rcvno == 1 else opt.rb
    postype = opt.rovpos if rcvno == 1 else opt.refpos
    st = stas[0 if rcvno == 1 else 1]
    trace(3, "antpos  : rcvno=%d\n" % rcvno)
    if postype == POSOPT_SINGLE:
        if not avepos(rr, rcvno, obs, nav, opt):
            rtkcmn.showmsg("error : station pos computation")
            return 0
    elif postype == POSOPT_FILE:
        if not getstapos(posfile, st.name, rr):
            rtkcmn.showmsg("error : no position of %s in %s" % (st.name, posfile))
            return 0
    elif postype == POSOPT_RINEX:
        if norm(st.pos, 3) <= 0.0:
            rtkcmn.showmsg("error : no position in rinex header")
            trace(1, "no position in rinex header\n")
            return 0
        dr = [0.0] * 3
        # C reads opt->anttype[rcvno] (index 1 or 2); index 2 is beyond the array
        at = opt.anttype[rcvno] if rcvno < len(opt.anttype) else ""
        if at == "*":
            if st.deltype == 0:
                dl = list(st.del_[0:3])
                dl[2] += st.hgt
                pos = ecef2pos(st.pos)
                dr = enu2ecef(pos, dl)
            else:
                dr = list(st.del_[0:3])
        for i in range(3):
            rr[i] = st.pos[i] + dr[i]
    return 1


def openses(popt, sopt, fopt, nav, pcvs, pcvr):  # pylint: disable=unused-argument
    """
    Open processing session.

    :param prcopt_t popt: processing options
    :param solopt_t sopt: solution options
    :param filopt_t fopt: file options
    :param nav_t nav: navigation data
    :param pcvs_t pcvs: antenna parameters
    :param pcvs_t pcvr: receiver antenna parameters
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "openses :\n")
    if fopt.satantp and not readpcv(fopt.satantp, pcvs):
        rtkcmn.showmsg("error : no sat ant pcv in %s" % fopt.satantp)
        trace(1, "sat antenna pcv read error: %s\n" % fopt.satantp)
        return 0
    if fopt.rcvantp and not readpcv(fopt.rcvantp, pcvr):
        rtkcmn.showmsg("error : no rec ant pcv in %s" % fopt.rcvantp)
        trace(1, "rec antenna pcv read error: %s\n" % fopt.rcvantp)
        return 0
    if sopt.geoid > 0 and fopt.geoid:
        if not opengeoid(sopt.geoid, fopt.geoid):
            rtkcmn.showmsg("error : no geoid data %s" % fopt.geoid)
            trace(2, "no geoid data %s\n" % fopt.geoid)
    return 1


def closeses(nav, pcvs, pcvr):
    """
    Close processing session.

    :param nav_t nav: navigation data
    :param pcvs_t pcvs: antenna parameters
    :param pcvs_t pcvr: receiver antenna parameters
    """
    trace(3, "closeses:\n")
    pcvs.pcv = []
    pcvs.n = pcvs.nmax = 0
    pcvr.pcv = []
    pcvr.n = pcvr.nmax = 0
    closegeoid()
    nav.erp = erp_t()
    rtkclosestat()
    traceclose()


def setpcv(time, popt, nav, pcvs, pcvr, sta):
    """
    Set antenna parameters.

    :param gtime_t time: time
    :param prcopt_t popt: processing options
    :param nav_t nav: navigation data
    :param pcvs_t pcvs: antenna parameters
    :param pcvs_t pcvr: receiver antenna parameters
    :param list sta: station parameters (0: rover, 1: base)
    """
    mode = PMODE_DGPS <= popt.mode <= PMODE_FIXED
    for i in range(MAXSAT):
        nav.pcvs[i] = pcv_t()
        if not satsys(i + 1)[0] & popt.navsys:
            continue
        pcv = searchpcv(i + 1, "", time, pcvs)
        if not pcv:
            trace(4, "no satellite antenna pcv: %s\n" % satno2id(i + 1))
            continue
        nav.pcvs[i] = pcv
    for i in range(2 if mode else 1):
        popt.pcvr[i] = pcv_t()
        if popt.anttype[i] == "*":
            popt.anttype[i] = sta[i].antdes
            sdel = sta[i].del_
            if sta[i].deltype == 1:
                if norm(sta[i].pos, 3) > 0.0:
                    pos = ecef2pos(sta[i].pos)
                    d = ecef2enu(pos, sdel)
                    for j in range(3):
                        popt.antdel[i][j] = d[j]
            else:
                sd = S.stas[i].del_
                for j in range(3):
                    popt.antdel[i][j] = sd[j]
        pcv = searchpcv(0, popt.anttype[i], time, pcvr)
        if not pcv:
            trace(2, "no receiver antenna pcv: %s\n" % popt.anttype[i])
            popt.anttype[i] = ""
            continue
        popt.anttype[i] = pcv.type
        popt.pcvr[i] = pcv


def readotl(popt, file, sta):
    """
    Read ocean tide loading parameters.

    :param prcopt_t popt: processing options
    :param str file: file path
    :param sta_t sta: station parameters
    """
    mode = PMODE_DGPS <= popt.mode <= PMODE_FIXED
    for i in range(2 if mode else 1):
        readblq(file, sta[i].name, popt.odisp[i])


def outhead(outfile, infile, n, popt, sopt):
    """
    Write the header to the output file.

    :param str outfile: output file path
    :param list infile: input file path
    :param int n: number of items
    :param prcopt_t popt: processing options
    :param solopt_t sopt: solution options
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "outhead: outfile=%s n=%d\n" % (outfile, n))
    if outfile:
        createdir(outfile)
        try:
            fp = open(outfile, "wb")  # pylint: disable=consider-using-with
        except OSError:
            rtkcmn.showmsg("error : open output file %s" % outfile)
            return 0
    else:
        fp = sys.stdout
    outheader(fp, infile, n, popt, sopt)
    if outfile:
        fp.close()
    return 1


def openfile(outfile):
    """
    Open the output file to append.

    :param str outfile: output file path
    :return: output file object, or None on error
    :rtype: file or None
    """
    trace(3, "openfile: outfile=%s\n" % outfile)
    if not outfile:
        return sys.stdout
    try:
        return open(outfile, "ab")
    except OSError:
        return None


def namefiletm(outfile):
    """
    Name of the time mark output file.

    :param str outfile: output file path
    :return: file path
    :rtype: str
    """
    i = len(outfile)
    while i > 0:
        if i < len(outfile) and outfile[i] == ".":
            break
        i -= 1
    if i == 0:
        i = len(outfile)
    return outfile[:i] + "_events.pos"


def _close(fp):
    if fp is not None and fp is not sys.stdout:
        fp.close()


def execses(ts, te, ti, popt, sopt, fopt, flag, infile, index, n, outfile):
    """
    Execute processing session.

    :param gtime_t ts: start time (time.time == 0: no limit)
    :param gtime_t te: end time (time.time == 0: no limit)
    :param float ti: time interval (s)
    :param prcopt_t popt: processing options
    :param solopt_t sopt: solution options
    :param filopt_t fopt: file options
    :param int flag: write the trace and header (0: no, 1: yes)
    :param list infile: input file path
    :param list index: input file indices
    :param int n: number of items
    :param str outfile: output file path
    :return: 0: ok, 1: aborted
    :rtype: int
    """
    popt_ = popt.copy()
    navs = S.navs
    trace(3, "execses : n=%d outfile=%s\n" % (n, outfile))
    if flag and sopt.trace > 0:
        tracefile = outfile + ".trace" if outfile else fopt.trace
        traceclose()
        traceopen(tracefile)
        tracelevel(sopt.trace)
    if fopt.iono:
        k = fopt.iono.rfind(".")
        if k >= 0:
            ext = fopt.iono[k:]
            if len(ext) == 4 and (ext[3] in "iI" or ext in (".INX", ".inx")):
                _, path = reppath(fopt.iono, ts, "", "")
                readtec(path, navs, 1)
    if fopt.eop:
        navs.erp = erp_t()
        _, path = reppath(fopt.eop, ts, "", "")
        if readerp(path, navs.erp) == 0:
            rtkcmn.showmsg("error : no erp data %s" % path)
            trace(2, "no erp data %s\n" % path)
    if not readobsnav(ts, te, ti, infile, index, n, popt_, S.obss, navs, S.stas):
        freeobsnav(S.obss, navs)
        return 0
    navs.cbias = None
    dcb_ok = 0
    for i in range(n):
        dcb_ok = readdcb(infile[i], navs, S.stas)
        if dcb_ok:
            break
    if not dcb_ok and fopt.dcb:
        _, path = reppath(fopt.dcb, ts, "", "")
        dcb_ok = readdcb(path, navs, S.stas)
    if popt_.mode != PMODE_SINGLE:
        setpcv(
            S.obss.data[0].time if S.obss.n > 0 else timeget(),
            popt_,
            navs,
            S.pcvss,
            S.pcvsr,
            S.stas,
        )
    if popt_.mode > PMODE_SINGLE and fopt.blq:
        readotl(popt_, fopt.blq, S.stas)
    if popt_.mode == PMODE_FIXED:
        if not antpos(popt_, 1, S.obss, navs, S.stas, fopt.stapos) or not antpos(
            popt_, 2, S.obss, navs, S.stas, fopt.stapos
        ):
            freeobsnav(S.obss, navs)
            return 0
    elif PMODE_DGPS <= popt_.mode <= PMODE_STATIC_START:
        if not antpos(popt_, 2, S.obss, navs, S.stas, fopt.stapos):
            freeobsnav(S.obss, navs)
            return 0
    if flag and sopt.sstat > 0:
        rtkclosestat()
        rtkopenstat(outfile + ".stat", sopt.sstat)
    if flag and not outhead(outfile, infile, n, popt_, sopt):
        freeobsnav(S.obss, navs)
        return 0
    outfiletm = namefiletm(outfile)
    outhead(outfiletm, infile, n, popt_, sopt)
    S.iobsu = S.iobsr = S.isbs = S.reverse = S.aborts = 0
    rtk = rtk_t()
    if popt_.mode == PMODE_SINGLE or popt_.soltype == SOLTYPE_FORWARD:
        fp = openfile(outfile)
        if fp:
            fptm = openfile(outfiletm)
            if fptm:
                rtkinit(rtk, popt_)
                procpos(fp, fptm, popt_, sopt, rtk, SOLMODE_SINGLE_DIR)
                rtkfree(rtk)
                _close(fptm)
            _close(fp)
    elif popt_.soltype == SOLTYPE_BACKWARD:
        fp = openfile(outfile)
        if fp:
            fptm = openfile(outfiletm)
            if fptm:
                S.reverse = 1
                S.iobsu = S.iobsr = S.obss.n - 1
                S.isbs = S.sbss.n - 1
                rtkinit(rtk, popt_)
                procpos(fp, fptm, popt_, sopt, rtk, SOLMODE_SINGLE_DIR)
                rtkfree(rtk)
                _close(fptm)
            _close(fp)
    else:
        S.solf, S.solb, S.rbf, S.rbb = [], [], [], []
        S.isolf = S.isolb = 0
        rtkinit(rtk, popt_)
        procpos(None, None, popt_, sopt, rtk, SOLMODE_COMBINED)
        S.reverse = 1
        S.iobsu = S.iobsr = S.obss.n - 1
        S.isbs = S.sbss.n - 1
        if popt_.soltype != SOLTYPE_COMBINED_NORESET:
            rtkfree(rtk)
            rtk = rtk_t()
            rtkinit(rtk, popt_)
        procpos(None, None, popt_, sopt, rtk, SOLMODE_COMBINED)
        rtkfree(rtk)
        if not S.aborts:
            fp = openfile(outfile)
            if fp:
                fptm = openfile(outfiletm)
                if fptm:
                    combres(fp, fptm, popt_, sopt)
                    _close(fptm)
                _close(fp)
        S.solf, S.solb, S.rbf, S.rbb = [], [], [], []
    freeobsnav(S.obss, navs)
    return 1 if S.aborts else 0


def execses_r(ts, te, ti, popt, sopt, fopt, flag, infile, index, n, outfile, rov):
    """
    Execute processing session for each rover.

    :param gtime_t ts: start time (time.time == 0: no limit)
    :param gtime_t te: end time (time.time == 0: no limit)
    :param float ti: time interval (s)
    :param prcopt_t popt: processing options
    :param solopt_t sopt: solution options
    :param filopt_t fopt: file options
    :param int flag: write the trace and header (0: no, 1: yes)
    :param list infile: input file path
    :param list index: input file indices
    :param int n: number of items
    :param str outfile: output file path
    :param str rov: rover IDs (separated by spaces)
    :return: 0: ok, 1: aborted
    :rtype: int
    """
    t0 = gtime_t()
    stat = 0
    trace(3, "execses_r: n=%d outfile=%s\n" % (n, outfile))
    if any("%r" in infile[i] for i in range(n)):
        for p in rov.split(" "):
            if p:
                S.proc_rov = p
                s = time2str(ts, 0) if ts.time else ""
                if checkbrk("reading    : %s" % s):
                    stat = 1
                    break
                ifile = [reppath(infile[i], t0, p, "")[1] for i in range(n)]
                ofile = reppath(outfile, t0, p, "")[1]
                stat = execses(
                    ts, te, ti, popt, sopt, fopt, flag, ifile, index, n, ofile
                )
            if stat == 1:
                break
    else:
        stat = execses(ts, te, ti, popt, sopt, fopt, flag, infile, index, n, outfile)
    return stat


def execses_b(ts, te, ti, popt, sopt, fopt, flag, infile, index, n, outfile, rov, base):
    """
    Execute processing session for each base station.

    :param gtime_t ts: start time (time.time == 0: no limit)
    :param gtime_t te: end time (time.time == 0: no limit)
    :param float ti: time interval (s)
    :param prcopt_t popt: processing options
    :param solopt_t sopt: solution options
    :param filopt_t fopt: file options
    :param int flag: write the trace and header (0: no, 1: yes)
    :param list infile: input file path
    :param list index: input file indices
    :param int n: number of items
    :param str outfile: output file path
    :param str rov: rover IDs (separated by spaces)
    :param str base: base station
    :return: 0: ok, 1: aborted
    :rtype: int
    """
    t0 = gtime_t()
    stat = 0
    trace(3, "execses_b: n=%d outfile=%s\n" % (n, outfile))
    readpreceph(infile, n, popt, S.navs, S.sbss)
    if any("%b" in infile[i] for i in range(n)):
        for p in base.split(" "):
            if p:
                S.proc_base = p
                s = time2str(ts, 0) if ts.time else ""
                if checkbrk("reading    : %s" % s):
                    stat = 1
                    break
                ifile = [reppath(infile[i], t0, "", p)[1] for i in range(n)]
                ofile = reppath(outfile, t0, "", p)[1]
                stat = execses_r(
                    ts, te, ti, popt, sopt, fopt, flag, ifile, index, n, ofile, rov
                )
            if stat == 1:
                break
    else:
        stat = execses_r(
            ts, te, ti, popt, sopt, fopt, flag, infile, index, n, outfile, rov
        )
    freepreceph(S.navs, S.sbss)
    return stat


def postpos(ts, te, ti, tu, popt, sopt, fopt, infile, n, outfile, rov="", base=""):
    """
    Post-processing positioning.

    :param gtime_t ts: processing start time (ts.time==0: no limit) :
    :param gtime_t te: end time (time.time == 0: no limit)
    :param float ti: processing interval (s) (0: all)
    :param float tu: processing unit time (s) (0: all)
    :param prcopt_t popt: processing options
    :param solopt_t sopt: solution options
    :param filopt_t fopt: file options
    :param list infile: input files (see below)
    :param int n: number of input files
    :param str outfile: output file ("":stdout, see below)
    :param str rov: rover ID list (separated by " ")
    :param str base: base station ID list (separated by " ")
    :return: status (0: ok,0>:error, 1: aborted)
    :rtype: int
    """
    stat = 0
    flag = 1
    trace(3, "postpos : ti=%.0f tu=%.0f n=%d outfile=%s\n" % (ti, tu, n, outfile))
    S.__init__()  # pylint: disable=unnecessary-dunder-call
    if not openses(popt, sopt, fopt, S.navs, S.pcvss, S.pcvsr):
        return -1
    if ts.time != 0 and te.time != 0 and tu >= 0.0:
        if timediff(te, ts) < 0.0:
            rtkcmn.showmsg("error : no period")
            closeses(S.navs, S.pcvss, S.pcvsr)
            return 0
        if tu == 0.0 or tu > 86400.0 * MAXPRCDAYS:
            tu = 86400.0 * MAXPRCDAYS
        rtkcmn.settspan(ts, te)
        tunit = tu if tu < 86400.0 else 86400.0
        tow, week = time2gpst(ts)
        tss = tunit * int(math.floor(tow / tunit))
        i = 0
        while True:
            tts = gpst2time(week, tss + i * tu)
            tte = timeadd(tts, tu - DTTOL)
            if timediff(tts, te) > 0.0:
                break
            if timediff(tts, ts) < 0.0:
                tts = ts
            if timediff(tte, te) > 0.0:
                tte = te
            S.proc_rov = ""
            S.proc_base = ""
            if checkbrk("reading    : %s" % time2str(tts, 0)):
                stat = 1
                break
            ifile = []
            index = []
            for j in range(n):
                k = infile[j].rfind(".")
                ext = infile[j][k:] if k >= 0 else None
                if ext in (".rtcm3", ".RTCM3"):
                    ifile.append(infile[j])
                else:
                    ttte = tte
                    if ext in (".sp3", ".SP3", ".eph", ".EPH"):
                        ttte = timeadd(ttte, 3600.0)
                    elif "brdc" in infile[j]:
                        ttte = timeadd(ttte, 7200.0)
                    ifile += reppaths(
                        infile[j], MAXINFILE - len(ifile), tts, ttte, "", ""
                    )
                while len(index) < len(ifile):
                    index.append(j)
                if len(ifile) >= MAXINFILE:
                    trace(2, "too many input files. truncated\n")
                    break
            st, ofile = reppath(outfile, tts, "", "")
            if not st and i > 0:
                flag = 0
            stat = execses_b(
                tts,
                tte,
                ti,
                popt,
                sopt,
                fopt,
                flag,
                ifile,
                index,
                len(ifile),
                ofile,
                rov,
                base,
            )
            if stat == 1:
                break
            i += 1
    elif ts.time != 0:
        ifile = [reppath(infile[i], ts, "", "")[1] for i in range(min(n, MAXINFILE))]
        index = list(range(len(ifile)))
        ofile = reppath(outfile, ts, "", "")[1]
        stat = execses_b(
            ts, te, ti, popt, sopt, fopt, 1, ifile, index, n, ofile, rov, base
        )
    else:
        index = list(range(n))
        stat = execses_b(
            ts, te, ti, popt, sopt, fopt, 1, list(infile), index, n, outfile, rov, base
        )
    closeses(S.navs, S.pcvss, S.pcvsr)
    return stat
