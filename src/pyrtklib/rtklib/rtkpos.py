"""
rtkpos.py

Python port of rtkpos.c (rtklibexplorer RTKLIB 2.5.1): precise relative
positioning (DGPS/RTK, static/kinematic/moving-base/fixed), extended Kalman
filter, ambiguity resolution by LAMBDA with partial fixing, fix-and-hold,
and solution status output.

The state vector x, covariance P and the fixed states xa/Pa are numpy
float64 arrays stored column-major (P[i+j*nx]) exactly as in the C code.

Copyright (C) 2007-2020 T.Takasu, rtklibexplorer contributors (BSD-2-Clause).
Python port for PyRTKLIB.
"""

# pylint: disable=global-statement

import math

import numpy as np

from pyrtklib.rtklib.rtklib_h import *  # pylint: disable=wildcard-import,unused-wildcard-import
from pyrtklib.rtklib.rtkcmn import (
    antmodel,
    code2obs,
    covecef,
    ecef2enu,
    ecef2pos,
    eye,
    f32,
    filter as kfilter,
    geodist,
    gpst2utc,
    ionmapf,
    mat,
    matinv,
    matmul,
    norm,
    reppath,
    sat2freq,
    satazel,
    satexclude,
    satno2id,
    satsys_,
    seliflc,
    testsnr,
    time2gpst,
    time2str,
    timediff,
    timeget,
    trace,
    tropmapf,
    tropmodel,
    utc2gpst,
)
from pyrtklib.rtklib.ephemeris import satposs
from pyrtklib.rtklib.pntpos import pntpos
from pyrtklib.rtklib.lambda_ import lambda_

STD_PREC_VAR_THRESH = 0


def SQR(x):
    """
    Square of a value.

    :param float x: input value
    :return: ``x * x``
    :rtype: float
    """
    return x * x


def SQRT(x):
    """
    Square root that accepts negative values.

    :param float x: input value
    :return: square root, 0.0 if x is not positive or is NaN
    :rtype: float
    """
    return 0.0 if (x <= 0.0 or math.isnan(x)) else math.sqrt(x)


def ROUND(x):
    """
    Round to the nearest integer (halves up).

    :param x: input value
    :return: rounded value
    :rtype: int
    """
    return int(math.floor(x + 0.5))


VAR_POS = SQR(30.0)
VAR_POS_FIX = SQR(1e-4)
VAR_VEL = SQR(10.0)
VAR_ACC = SQR(10.0)
VAR_GRA = SQR(0.001)
INIT_ZWD = 0.15
GAP_RESION = 120
TTOL_MOVEB = 1.0 + 2 * DTTOL


def NF(opt):
    """
    Number of frequencies used by the filter.

    :param prcopt_t opt: processing options
    :return: number of frequencies
    :rtype: int
    """
    return 1 if opt.ionoopt == IONOOPT_IFLC else opt.nf


def NP(opt):
    """
    Number of position states.

    :param prcopt_t opt: processing options
    :return: number of states
    :rtype: int
    """
    return 3 if opt.dynamics == 0 else 9


def NI(opt):
    """
    Number of ionospheric states.

    :param prcopt_t opt: processing options
    :return: number of states
    :rtype: int
    """
    return 0 if opt.ionoopt != IONOOPT_EST else MAXSAT


def NT(opt):
    """
    Number of tropospheric states.

    :param prcopt_t opt: processing options
    :return: number of states
    :rtype: int
    """
    return 0 if opt.tropopt < TROPOPT_EST else (2 if opt.tropopt < TROPOPT_ESTG else 6)


def NL(opt):
    """
    Number of GLONASS receiver hardware bias states.

    :param prcopt_t opt: processing options
    :return: number of states
    :rtype: int
    """
    return 0 if opt.glomodear != GLO_ARMODE_AUTOCAL else NFREQGLO


def NB(opt):
    """
    Number of phase bias states.

    :param prcopt_t opt: processing options
    :return: number of states
    :rtype: int
    """
    return 0 if opt.mode <= PMODE_DGPS else MAXSAT * NF(opt)


def NR(opt):
    """
    Number of states without the phase biases.

    :param prcopt_t opt: processing options
    :return: number of states
    :rtype: int
    """
    return NP(opt) + NI(opt) + NT(opt) + NL(opt)


def NX(opt):
    """
    Number of all states.

    :param prcopt_t opt: processing options
    :return: number of states
    :rtype: int
    """
    return NR(opt) + NB(opt)


def II(s, opt):
    """
    State index of the ionosphere state of a satellite.

    :param s: satellite number
    :param opt: processing options
    :return: state index
    :rtype: int
    """
    return NP(opt) + s - 1


def IT(r, opt):
    """
    State index of the tropospheric states.

    :param list r: receiver index (0: rover, 1: base)
    :param opt: processing options
    :return: state index
    :rtype: int
    """
    return NP(opt) + NI(opt) + NT(opt) // 2 * r


def IL(f, opt):
    """
    State index of the GLONASS receiver hardware bias.

    :param int f: frequency index
    :param opt: processing options
    :return: state index
    :rtype: int
    """
    return NP(opt) + NI(opt) + NT(opt) + f


def IB(s, f, opt):
    """
    State index of the phase bias of a satellite.

    :param int s: satellite number
    :param int f: frequency index
    :param prcopt_t opt: processing options
    :return: state index
    :rtype: int
    """
    return NR(opt) + MAXSAT * f + s - 1


ar_poly_coeffs = (
    (-1.94058448e-01, -7.79023476e00, 1.24231120e02, -4.03126050e02, 3.50413202e02),
    (6.42237302e-01, -8.39813962e00, 2.92107285e01, -2.37577308e01, -1.14307128e00),
    (-2.22600390e-02, 3.23169103e-01, -1.39837429e00, 2.19282996e00, -5.34583971e-02),
)

# global variables -------------------------------------------------------------
statlevel = 0
fp_stat = None
file_stat = ""
time_stat = gtime_t()


def rtkopenstat(file: str, level: int) -> int:
    """
    Open the solution status file and set the output level.

    :param str file: RTK status file
    :param int level: solution status level (0: off)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    global statlevel, fp_stat, file_stat, time_stat
    time = utc2gpst(timeget())
    trace(3, "rtkopenstat: file=%s level=%d\n" % (file, level))
    if level <= 0:
        return 0
    _, path = reppath(file, time, "", "")
    try:
        fp_stat = open(  # pylint: disable=consider-using-with
            path, "w", encoding="latin-1"
        )
    except OSError:
        trace(1, "rtkopenstat: file open error path=%s\n" % path)
        return 0
    file_stat = file
    time_stat = time
    statlevel = level
    return 1


def rtkclosestat():
    """Close solution status file."""
    global statlevel, fp_stat, file_stat
    trace(3, "rtkclosestat:\n")
    if fp_stat:
        fp_stat.close()
    fp_stat = None
    file_stat = ""
    statlevel = 0


def rtkoutstat(rtk, level: int) -> str:
    """
    Write the solution status to a string.

    :param rtk_t rtk: RTK control struct
    :param int level: solution status level (0: off)
    :return: solution status records
    :rtype: str
    """
    if level <= 0 or rtk.sol.stat == SOLQ_NONE:
        return ""
    out = []
    nf = NF(rtk.opt)
    est = rtk.opt.mode >= PMODE_DGPS
    nfreq = nf if est else 1
    tow, week = time2gpst(rtk.sol.time)
    if rtk.opt.mode >= PMODE_PPP_KINEMA:
        from pyrtklib.rtklib.ppp import (
            pppoutstat,
        )

        return pppoutstat(rtk, level)
    st = rtk.sol.stat
    if est:
        xa = [rtk.xa[i] if i < rtk.na else 0.0 for i in range(3)]
        out.append(
            "$POS,%d,%.3f,%d,%.4f,%.4f,%.4f,%.4f,%.4f,%.4f\n"
            % (week, tow, st, rtk.x[0], rtk.x[1], rtk.x[2], xa[0], xa[1], xa[2])
        )
    else:
        out.append(
            "$POS,%d,%.3f,%d,%.4f,%.4f,%.4f,%.4f,%.4f,%.4f\n"
            % (
                week,
                tow,
                st,
                rtk.sol.rr[0],
                rtk.sol.rr[1],
                rtk.sol.rr[2],
                0.0,
                0.0,
                0.0,
            )
        )
    if est and rtk.opt.dynamics:
        pos = ecef2pos(rtk.sol.rr)
        vel = ecef2enu(pos, rtk.x[3:6])
        acc = ecef2enu(pos, rtk.x[6:9])
        vela = ecef2enu(pos, rtk.xa[3:6]) if rtk.na >= 6 else [0.0] * 3
        acca = ecef2enu(pos, rtk.xa[6:9]) if rtk.na >= 9 else [0.0] * 3
        out.append(
            "$VELACC,%d,%.3f,%d,%.4f,%.4f,%.4f,%.5f,%.5f,%.5f,%.4f,%.4f,%.4f,"
            "%.5f,%.5f,%.5f\n"
            % (
                week,
                tow,
                st,
                vel[0],
                vel[1],
                vel[2],
                acc[0],
                acc[1],
                acc[2],
                vela[0],
                vela[1],
                vela[2],
                acca[0],
                acca[1],
                acca[2],
            )
        )
    else:
        pos = ecef2pos(rtk.sol.rr)
        vel = ecef2enu(pos, rtk.sol.rr[3:6])
        out.append(
            "$VELACC,%d,%.3f,%d,%.4f,%.4f,%.4f,%.5f,%.5f,%.5f,%.4f,%.4f,%.4f,"
            "%.5f,%.5f,%.5f\n"
            % (
                week,
                tow,
                st,
                vel[0],
                vel[1],
                vel[2],
                0.0,
                0.0,
                0.0,
                0.0,
                0.0,
                0.0,
                0.0,
                0.0,
                0.0,
            )
        )
    d = rtk.sol.dtr
    out.append(
        "$CLK,%d,%.3f,%d,%d,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f\n"
        % (
            week,
            tow,
            st,
            1,
            d[0] * 1e9,
            d[1] * 1e9,
            d[2] * 1e9,
            d[3] * 1e9,
            d[4] * 1e9,
            d[5] * 1e9,
        )
    )
    if est and rtk.opt.ionoopt == IONOOPT_EST:
        for i in range(MAXSAT):
            ssat = rtk.ssat[i]
            if not ssat.vs:
                continue
            j = II(i + 1, rtk.opt)
            xa0 = rtk.xa[j] if j < rtk.na else 0.0
            out.append(
                "$ION,%d,%.3f,%d,%s,%.1f,%.1f,%.4f,%.4f\n"
                % (
                    week,
                    tow,
                    st,
                    satno2id(i + 1),
                    ssat.azel[0] * R2D,
                    ssat.azel[1] * R2D,
                    rtk.x[j],
                    xa0,
                )
            )
    if est and rtk.opt.tropopt >= TROPOPT_EST:
        for i in range(2):
            j = IT(i, rtk.opt)
            xa0 = rtk.xa[j] if j < rtk.na else 0.0
            out.append(
                "$TROP,%d,%.3f,%d,%d,%.4f,%.4f\n"
                % (week, tow, st, i + 1, rtk.x[j], xa0)
            )
    if est and rtk.opt.glomodear == GLO_ARMODE_AUTOCAL:
        for i in range(nfreq):
            j = IL(i, rtk.opt)
            xa0 = rtk.xa[j] if j < rtk.na else 0.0
            out.append(
                "$HWBIAS,%d,%.3f,%d,%d,%.4f,%.4f\n"
                % (week, tow, st, i + 1, rtk.x[j], xa0)
            )
    if level <= 1:
        return "".join(out)
    for i in range(MAXSAT):
        ssat = rtk.ssat[i]
        if not ssat.vs:
            continue
        sid = satno2id(i + 1)
        for j in range(nfreq):
            k = IB(i + 1, j, rtk.opt)
            out.append(
                "$SAT,%d,%.3f,%s,%d,%.1f,%.1f,%.4f,%.4f,%d,%.0f,%d,%d,%d,%u,%u,%u,"
                "%.2f,%.6f,%.5f\n"
                % (
                    week,
                    tow,
                    sid,
                    j + 1,
                    ssat.azel[0] * R2D,
                    ssat.azel[1] * R2D,
                    ssat.resp[j],
                    ssat.resc[j],
                    ssat.vsat[j],
                    ssat.snr_rover[j],
                    ssat.fix[j],
                    ssat.slip[j] & (LLI_SLIP | LLI_HALFC),
                    ssat.lock[j],
                    ssat.outc[j],
                    ssat.slipc[j],
                    ssat.rejc[j],
                    rtk.x[k] if k < rtk.nx else 0,
                    rtk.P[k + k * rtk.nx] if k < rtk.nx else 0,
                    ssat.icbias[j],
                )
            )
    return "".join(out)


def swapsolstat():
    """Swap solution status file."""
    global fp_stat, time_stat
    time = utc2gpst(timeget())
    if int(time2gpst(time)[0] / INT_SWAP_STAT) == int(
        time2gpst(time_stat)[0] / INT_SWAP_STAT
    ):
        return
    time_stat = time
    stat, path = reppath(file_stat, time, "", "")
    if not stat:
        return
    if fp_stat:
        fp_stat.close()
    try:
        fp_stat = open(  # pylint: disable=consider-using-with
            path, "w", encoding="latin-1"
        )
    except OSError:
        fp_stat = None
        trace(2, "swapsolstat: file open error path=%s\n" % path)


def outsolstat(rtk, nav):  # pylint: disable=unused-argument
    """
    Output solution status.

    :param rtk_t rtk: RTK control struct
    :param nav_t nav: navigation data
    """
    if statlevel <= 0 or not fp_stat or not rtk.sol.stat:
        return
    swapsolstat()
    if fp_stat:
        fp_stat.write(rtkoutstat(rtk, statlevel))


def errmsg(rtk, msg: str):
    """
    Save an error message in the RTK control struct.

    :param rtk_t rtk: RTK control struct
    :param str msg: message text
    """
    tstr = time2str(rtk.sol.time, 2)
    buff = "%s: " % tstr[11:] + msg
    n = min(len(buff), MAXERRMSG - rtk.neb)
    rtk.errbuf += buff[:n]
    rtk.neb += n
    trace(2, buff)


def sdobs(obs, i: int, j: int, k: int) -> float:
    """
    Single-differenced observable.

    :param list obs: observation data records
    :param int i: index of the rover observation
    :param int j: index of the base station observation
    :param int k: frequency index (+ NFREQ for pseudorange)
    :return: single difference (0.0: no observation)
    :rtype: float
    """
    pi = obs[i].L[k] if k < NFREQ else obs[i].P[k - NFREQ]
    pj = obs[j].L[k] if k < NFREQ else obs[j].P[k - NFREQ]
    return 0.0 if pi == 0.0 or pj == 0.0 else pi - pj


def gfobs(obs, i: int, j: int, k: int, nav) -> float:
    """
    Single-differenced geometry-free linear combination of phase.

    :param list obs: observation data records
    :param int i: index of the rover observation
    :param int j: index of the base station observation
    :param int k: index of the second frequency
    :param nav_t nav: navigation data
    :return: geometry-free combination (m) (0.0: no observation)
    :rtype: float
    """
    freq1 = sat2freq(obs[i].sat, obs[i].code[0], nav)
    freq2 = sat2freq(obs[i].sat, obs[i].code[k], nav)
    L1 = sdobs(obs, i, j, 0)
    L2 = sdobs(obs, i, j, k)
    if freq1 == 0.0 or freq2 == 0.0 or L1 == 0.0 or L2 == 0.0:
        return 0.0
    return L1 * CLIGHT / freq1 - L2 * CLIGHT / freq2


_EFACT = {
    SYS_GPS: EFACT_GPS,
    SYS_GLO: EFACT_GLO,
    SYS_GAL: EFACT_GAL,
    SYS_SBS: EFACT_SBS,
    SYS_QZS: EFACT_QZS,
    SYS_CMP: EFACT_CMP,
    SYS_IRN: EFACT_IRN,
}


def varerr(  # pylint: disable=unused-argument
    sat, sys, el, snr_rover, snr_base, bl, dt, f, opt, obs
) -> float:
    """
    Single-differenced measurement error variance.

    :param int sat: satellite number
    :param int sys: satellite system (``SYS_???``)
    :param float el: elevation angle (rad)
    :param float snr_rover: SNR of the rover (dBHz)
    :param float snr_base: SNR of the base station (dBHz)
    :param float bl: baseline length (m)
    :param float dt: time difference (s)
    :param int f: frequency index
    :param prcopt_t opt: processing options
    :param obsd_t obs: observation data record
    :return: variance (m^2)
    :rtype: float
    """
    snr_max = opt.err[5]
    sinel = math.sin(el)
    nf = NF(opt)
    frq = f % nf
    code = 0 if f < nf else 1
    if code:
        fact = opt.eratio[frq]
    else:
        fact = opt.eratio[frq] / opt.eratio[0]
    fact *= _EFACT.get(sys, EFACT_GPS)
    a = fact * opt.err[1]
    b = fact * opt.err[2]
    c = opt.err[3] * bl / 1e4
    d = CLIGHT * opt.sclkstab * dt
    var = 2.0 * (a * a + b * b / sinel / sinel + c * c) + d * d
    if opt.err[6] > 0:
        e = fact * opt.err[6]
        var += (
            e
            * e
            * (
                math.pow(10, 0.1 * max(snr_max - snr_rover, 0))
                + math.pow(10, 0.1 * max(snr_max - snr_base, 0))
            )
        )
    if opt.err[7] > 0.0:
        if code:
            var += SQR(opt.err[7] * obs.Pstd[frq])
        else:
            var += SQR(opt.err[7] * obs.Lstd[frq] * 0.2)
    var *= SQR(3.0) if opt.ionoopt == IONOOPT_IFLC else 1.0
    return var


def baseline(ru, rb, dr) -> float:
    """
    Baseline length.

    :param numpy.ndarray ru: rover position (ECEF) (m)
    :param list rb: base position (ECEF) (m)
    :param list dr: baseline vector (m), output
    :return: baseline length (m)
    :rtype: float
    """
    for i in range(3):
        dr[i] = ru[i] - rb[i]
    return norm(dr, 3)


def initx(rtk, xi: float, var: float, i: int):
    """
    Initialize state and covariance.

    :param rtk_t rtk: RTK control struct
    :param float xi: initial value
    :param float var: initial variance
    :param int i: state index
    """
    nx = rtk.nx
    rtk.x[i] = xi
    rtk.P[i::nx] = 0.0
    rtk.P[i * nx : (i + 1) * nx] = 0.0
    rtk.P[i + i * nx] = var


def selsat(obs, azel, nu: int, nr: int, opt, sat, iu, ir) -> int:
    """
    Select common satellites between rover and reference station.

    :param list obs: observation data records
    :param list azel: azimuth/elevation angle {az,el} (rad)
    :param int nu: number of rover observations
    :param int nr: number of base station observations
    :param prcopt_t opt: processing options
    :param list sat: common satellite numbers, output
    :param list iu: indices of the rover observations
    :param list ir: indices of the base station observations
    :return: number of common satellites
    :rtype: int
    """
    trace(3, "selsat  : nu=%d nr=%d\n" % (nu, nr))
    k = 0
    i = 0
    j = nu
    while i < nu and j < nu + nr:
        if obs[i].sat < obs[j].sat:
            j -= 1
        elif obs[i].sat > obs[j].sat:
            i -= 1
        elif azel[1 + j * 2] >= opt.elmin:
            sat[k] = obs[i].sat
            iu[k] = i
            ir[k] = j
            k += 1
        i += 1
        j += 1
    return k


def udpos(rtk, tt: float):
    """
    Temporal update of position/velocity/acceleration.

    :param rtk_t rtk: RTK control struct
    :param float tt: time difference between epochs (s)
    """
    trace(3, "udpos   : tt=%.3f\n" % tt)
    nxx = rtk.nx
    if rtk.opt.mode == PMODE_FIXED:
        for i in range(3):
            initx(rtk, rtk.opt.ru[i], VAR_POS_FIX, i)
        return
    if norm(rtk.x, 3) <= RE_WGS84 / 2:
        for i in range(3):
            initx(rtk, rtk.sol.rr[i], VAR_POS, i)
        if rtk.opt.dynamics:
            for i in range(3, 6):
                initx(rtk, rtk.sol.rr[i], VAR_VEL, i)
            for i in range(6, 9):
                initx(rtk, 1e-6, VAR_ACC, i)
    if rtk.opt.mode in (PMODE_STATIC, PMODE_STATIC_START):
        return
    if not rtk.opt.dynamics:
        for i in range(3):
            initx(rtk, rtk.sol.rr[i], VAR_POS, i)
        return
    var = 0.0
    for i in range(3):
        var += rtk.P[i + i * nxx]
    var /= 3.0
    if var > VAR_POS:
        for i in range(3):
            initx(rtk, rtk.sol.rr[i], VAR_POS, i)
        for i in range(3, 6):
            initx(rtk, rtk.sol.rr[i], VAR_VEL, i)
        for i in range(6, 9):
            initx(rtk, 1e-6, VAR_ACC, i)
        trace(2, "reset rtk position due to large variance: var=%.3f\n" % var)
        return
    diag = rtk.P[:: nxx + 1][:nxx]
    ix = [i for i in range(nxx) if i < 9 or (rtk.x[i] != 0.0 and diag[i] > 0.0)]
    nx = len(ix)
    F = eye(nx)
    for i in range(6):
        F[i + (i + 3) * nx] = tt
    if var < rtk.opt.thresar[1]:
        for i in range(3):
            F[i + (i + 6) * nx] = (1 if tt >= 0 else -1) * SQR(tt) / 2.0
    else:
        trace(3, "pos var too high for accel term: %.4f\n" % var)
    ixa = np.array(ix)
    Pm = rtk.P.reshape(nxx, nxx)  # Pm[col][row]
    x = [rtk.x[i] for i in ix]
    P = Pm[np.ix_(ixa, ixa)].reshape(-1)
    xp = mat(nx, 1)
    FP = np.zeros(nx * nx)
    matmul("NN", nx, 1, nx, F, x, xp)
    matmul("NN", nx, nx, nx, F, P, FP)
    matmul("NT", nx, nx, nx, FP, F, P)
    for a, i in enumerate(ix):
        rtk.x[i] = xp[a]
    Pm[np.ix_(ixa, ixa)] = np.asarray(P).reshape(nx, nx)
    Q = [0.0] * 9
    Q[0] = Q[4] = SQR(rtk.opt.prn[3]) * abs(tt)
    Q[8] = SQR(rtk.opt.prn[4]) * abs(tt)
    pos = ecef2pos(rtk.x)
    Qv = covecef(pos, Q)
    for i in range(3):
        for j in range(3):
            rtk.P[i + 6 + (j + 6) * nxx] += Qv[i + j * 3]


def udion(rtk, tt: float, bl: float, sat, ns: int):
    """
    Temporal update of ionospheric parameters.

    :param rtk_t rtk: RTK control struct
    :param float tt: time difference between epochs (s)
    :param float bl: baseline length (m)
    :param int sat: satellite number
    :param int ns: number of satellites
    """
    trace(3, "udion   : tt=%.3f bl=%.0f ns=%d\n" % (tt, bl, ns))
    for i in range(1, MAXSAT + 1):
        j = II(i, rtk.opt)
        if (
            rtk.x[j] != 0.0
            and rtk.ssat[i - 1].outc[0] > GAP_RESION
            and rtk.ssat[i - 1].outc[1] > GAP_RESION
        ):
            rtk.x[j] = 0.0
    for i in range(ns):
        j = II(sat[i], rtk.opt)
        if rtk.x[j] == 0.0:
            initx(rtk, 1e-6, SQR(rtk.opt.std[1] * bl / 1e4), j)
        else:
            el = rtk.ssat[sat[i] - 1].azel[1]
            fact = math.cos(el)
            rtk.P[j + j * rtk.nx] += SQR(rtk.opt.prn[1] * bl / 1e4 * fact) * abs(tt)


def udtrop(rtk, tt: float, bl: float):  # pylint: disable=unused-argument
    """
    Temporal update of tropospheric parameters.

    :param rtk_t rtk: RTK control struct
    :param float tt: time difference between epochs (s)
    :param float bl: baseline length (m)
    """
    trace(3, "udtrop  : tt=%.3f\n" % tt)
    for i in range(2):
        j = IT(i, rtk.opt)
        if rtk.x[j] == 0.0:
            initx(rtk, INIT_ZWD, SQR(rtk.opt.std[2]), j)
            if rtk.opt.tropopt >= TROPOPT_ESTG:
                for _ in range(2):
                    j += 1
                    initx(rtk, 1e-6, VAR_GRA, j)
        else:
            rtk.P[j + j * rtk.nx] += SQR(rtk.opt.prn[2]) * abs(tt)
            if rtk.opt.tropopt >= TROPOPT_ESTG:
                for _ in range(2):
                    j += 1
                    rtk.P[j * (1 + rtk.nx)] += SQR(rtk.opt.prn[2] * 0.3) * abs(tt)


def udrcvbias(rtk, tt: float):
    """
    Temporal update of receiver h/w biases.

    :param rtk_t rtk: RTK control struct
    :param float tt: time difference between epochs (s)
    """
    trace(3, "udrcvbias: tt=%.3f\n" % tt)
    for i in range(NFREQGLO):
        j = IL(i, rtk.opt)
        if rtk.x[j] == 0.0:
            initx(rtk, rtk.opt.thresar[2] + 1e-6, rtk.opt.thresar[3], j)
        elif rtk.nfix >= rtk.opt.minfix:
            initx(rtk, rtk.xa[j], rtk.Pa[j + j * rtk.na], j)
        else:
            rtk.P[j + j * rtk.nx] += SQR(rtk.opt.thresar[4]) * abs(tt)


def detslp_code(rtk, obs, i: int, rcv: int):
    """
    Detect a cycle slip by a change of the observation code.

    :param rtk_t rtk: RTK control struct
    :param list obs: observation data records
    :param int i: index
    :param int rcv: receiver number (1: rover, 2: base)
    """
    sat = obs[i].sat
    nf = min(rtk.opt.nf, NFREQ)
    for f in range(nf):
        code = obs[i].code[f]
        if code == CODE_NONE:
            continue
        ccode = rtk.ssat[sat - 1].code[f][rcv - 1]
        if code != ccode:
            rtk.ssat[sat - 1].code[f][rcv - 1] = code
            if ccode != CODE_NONE:
                rtk.ssat[sat - 1].slip[f] |= LLI_SLIP
                errmsg(
                    rtk,
                    "slip detected, code change (sat=%3d rcv=%d F=%d code=%2d %2s to "
                    "%2d %2s)\n"
                    % (sat, rcv, f, ccode, code2obs(ccode), code, code2obs(code)),
                )


def _getb2(b: int, pos: int) -> int:
    return (b >> (6 - pos)) & 3


def _setb2(b: int, pos: int, v: int) -> int:
    sh = 6 - pos
    return (b & ~(3 << sh) & 0xFF) | ((v & 3) << sh)


def detslp_ll(rtk, obs, i: int, rcv: int):
    """
    Detect cycle slip by LLI.

    :param rtk_t rtk: RTK control struct
    :param list obs: observation data records
    :param int i: index of the observation
    :param int rcv: receiver number (1: rover, 2: base)
    """
    sat = obs[i].sat
    ss = rtk.ssat[sat - 1]
    for f in range(rtk.opt.nf):
        if (obs[i].L[f] == 0.0 and obs[i].LLI[f] == 0) or abs(
            timediff(obs[i].time, ss.pt[rcv - 1][f])
        ) < DTTOL:
            continue
        LLI = _getb2(ss.slip[f], 0 if rcv == 1 else 2)
        if rtk.tt >= 0.0:
            if obs[i].LLI[f] & LLI_SLIP:
                errmsg(
                    rtk,
                    "slip detected forward (sat=%2d rcv=%d F=%d LLI=%x)\n"
                    % (sat, rcv, f + 1, obs[i].LLI[f]),
                )
            slip = obs[i].LLI[f]
        else:
            if LLI & LLI_SLIP:
                errmsg(
                    rtk,
                    "slip detected backward (sat=%2d rcv=%d F=%d LLI=%x)\n"
                    % (sat, rcv, f + 1, LLI),
                )
            slip = LLI
        if ((LLI & LLI_HALFC) and not obs[i].LLI[f] & LLI_HALFC) or (
            not (LLI & LLI_HALFC) and (obs[i].LLI[f] & LLI_HALFC)
        ):
            errmsg(
                rtk,
                "slip detected half-cyc (sat=%2d rcv=%d F=%d LLI=%x->%x)\n"
                % (sat, rcv, f + 1, LLI, obs[i].LLI[f]),
            )
            slip |= LLI_SLIP
        ss.slip[f] = _setb2(ss.slip[f], 0 if rcv == 1 else 2, obs[i].LLI[f])
        ss.slip[f] = (ss.slip[f] | slip) & 0xFF
        ss.half[f] = 0 if (obs[i].LLI[f] & LLI_HALFC) else 1


def detslp_gf(rtk, obs, i: int, j: int, nav):
    """
    Detect cycle slip by geometry free phase jump.

    :param rtk_t rtk: RTK control struct
    :param list obs: observation data records
    :param int i: index of the rover observation
    :param int j: index of the base station observation
    :param nav_t nav: navigation data
    """
    sat = obs[i].sat
    ss = rtk.ssat[sat - 1]
    if rtk.opt.thresslip == 0:
        return
    for k in range(rtk.opt.nf):
        if ss.slip[k] & LLI_SLIP:
            return
    for k in range(1, rtk.opt.nf):
        gf1 = gfobs(obs, i, j, k, nav)
        if gf1 == 0.0:
            continue
        gf0 = ss.gf[k - 1]
        ss.gf[k - 1] = gf1
        if gf0 != 0.0 and abs(gf1 - gf0) > rtk.opt.thresslip:
            ss.slip[0] |= LLI_SLIP
            ss.slip[k] |= LLI_SLIP
            errmsg(
                rtk,
                "slip detected GF jump (sat=%2d L1-L%d dGF=%.3f)\n"
                % (sat, k + 1, gf0 - gf1),
            )


def detslp_dop(rtk, obs, ix, ns: int, rcv: int, nav):  # pylint: disable=unused-argument
    """
    Detect cycle slip by doppler and phase difference.

    :param rtk_t rtk: RTK control struct
    :param list obs: observation data records
    :param list ix: index pairs of single-differenced satellites
    :param int ns: number of satellites
    :param int rcv: receiver number (1: rover, 2: base)
    :param nav_t nav: navigation data
    """
    nf = rtk.opt.nf
    if rtk.opt.thresdop <= 0:
        return
    ndop = 0
    mean_dop = 0.0
    dopdif = [[0.0] * NFREQ for _ in range(ns)]
    tt = [[0.0] * NFREQ for _ in range(ns)]
    for i in range(ns):
        ii = ix[i]
        sat = obs[ii].sat
        ss = rtk.ssat[sat - 1]
        for f in range(nf):
            if obs[ii].L[f] == 0.0 or obs[ii].D[f] == 0.0 or ss.ph[rcv - 1][f] == 0.0:
                continue
            tt[i][f] = timediff(obs[ii].time, ss.pt[rcv - 1][f])
            if abs(tt[i][f]) < DTTOL:
                continue
            dph = (obs[ii].L[f] - ss.ph[rcv - 1][f]) / tt[i][f]
            dpt = -obs[ii].D[f]
            dopdif[i][f] = dph - dpt
            if abs(dopdif[i][f]) < 3 * rtk.opt.thresdop:
                mean_dop += dopdif[i][f]
                ndop += 1
    if ndop == 0:
        return
    mean_dop = mean_dop / ndop
    for i in range(ns):
        sat = obs[ix[i]].sat
        for f in range(nf):
            if dopdif[i][f] == 0.0:
                continue
            if abs(dopdif[i][f] - mean_dop) > rtk.opt.thresdop:
                rtk.ssat[sat - 1].slip[f] |= LLI_SLIP
                errmsg(
                    rtk,
                    "slip detected doppler (sat=%2d rcv=%d dL%d=%.3f off=%.3f tt=%.2f)\n"
                    % (sat, rcv, f + 1, dopdif[i][f] - mean_dop, mean_dop, tt[i][f]),
                )


def udbias(rtk, tt: float, obs, sat, iu, ir, ns: int, nav):
    """
    Temporal update of phase biases.

    :param rtk_t rtk: RTK control struct
    :param float tt: time difference between epochs (s)
    :param list obs: observation data records
    :param list sat: satellite numbers
    :param list iu: indices of the rover observations
    :param list ir: indices of the base station observations
    :param int ns: number of satellites
    :param nav_t nav: navigation data
    """
    trace(3, "udbias  : tt=%.3f ns=%d\n" % (tt, ns))
    opt = rtk.opt
    nf = NF(opt)
    for i in range(ns):
        for k in range(opt.nf):
            rtk.ssat[sat[i] - 1].slip[k] &= 0xFC
    detslp_dop(rtk, obs, iu, ns, 1, nav)
    detslp_dop(rtk, obs, ir, ns, 2, nav)
    for i in range(ns):
        detslp_code(rtk, obs, iu[i], 1)
        detslp_code(rtk, obs, ir[i], 2)
        detslp_ll(rtk, obs, iu[i], 1)
        detslp_ll(rtk, obs, ir[i], 2)
        detslp_gf(rtk, obs, iu[i], ir[i], nav)
        for k in range(nf):
            rtk.ssat[sat[i] - 1].half[k] = (
                0
                if ((obs[iu[i]].LLI[k] & LLI_HALFC) or (obs[ir[i]].LLI[k] & LLI_HALFC))
                else 1
            )
    x = rtk.x
    for k in range(nf):
        for i in range(1, MAXSAT + 1):
            ss = rtk.ssat[i - 1]
            ss.outc[k] += 1
            reset = ss.outc[k] > opt.maxout
            ib = IB(i, k, opt)
            if opt.modear == ARMODE_INST and x[ib] != 0.0:
                initx(rtk, 0.0, 0.0, ib)
            elif reset and x[ib] != 0.0:
                initx(rtk, 0.0, 0.0, ib)
                trace(
                    3,
                    "udbias : obs outage counter overflow (sat=%3d L%d n=%d)\n"
                    % (i, k + 1, ss.outc[k]),
                )
                ss.outc[k] = 0
            if opt.modear != ARMODE_INST and reset:
                ss.lock[k] = -opt.minlock
        for i in range(ns):
            j = IB(sat[i], k, opt)
            rtk.P[j + j * rtk.nx] += opt.prn[0] * opt.prn[0] * abs(tt)
            ss = rtk.ssat[sat[i] - 1]
            slip = ss.slip[k]
            rejc = ss.rejc[k]
            if opt.ionoopt == IONOOPT_IFLC:
                f2 = seliflc(opt.nf, ss.sys)
                slip |= ss.slip[f2]
            if opt.modear == ARMODE_INST or (not (slip & LLI_SLIP) and rejc < 2):
                continue
            x[j] = 0.0
            ss.rejc[k] = 0
            ss.lock[k] = -opt.minlock
            if ss.sys != SYS_GLO:
                ss.icbias[k] = 0
        bias = [0.0] * ns
        j = 0
        offset = 0.0
        for i in range(ns):
            if opt.ionoopt != IONOOPT_IFLC:
                cp = sdobs(obs, iu[i], ir[i], k)
                pr = sdobs(obs, iu[i], ir[i], k + NFREQ)
                freqi = sat2freq(sat[i], obs[iu[i]].code[k], nav)
                if cp == 0.0 or pr == 0.0 or freqi == 0.0:
                    continue
                bias[i] = cp - pr * freqi / CLIGHT
            else:
                f2 = seliflc(opt.nf, rtk.ssat[sat[i] - 1].sys)
                cp1 = sdobs(obs, iu[i], ir[i], 0)
                cp2 = sdobs(obs, iu[i], ir[i], f2)
                pr1 = sdobs(obs, iu[i], ir[i], NFREQ)
                pr2 = sdobs(obs, iu[i], ir[i], NFREQ + f2)
                freq1 = sat2freq(sat[i], obs[iu[i]].code[0], nav)
                freq2 = sat2freq(sat[i], obs[iu[i]].code[f2], nav)
                if (
                    cp1 == 0.0
                    or cp2 == 0.0
                    or pr1 == 0.0
                    or pr2 == 0.0
                    or freq1 <= 0.0
                    or freq2 <= 0.0
                ):
                    continue
                C1 = SQR(freq1) / (SQR(freq1) - SQR(freq2))
                C2 = -SQR(freq2) / (SQR(freq1) - SQR(freq2))
                bias[i] = (C1 * cp1 * CLIGHT / freq1 + C2 * cp2 * CLIGHT / freq2) - (
                    C1 * pr1 + C2 * pr2
                )
            ib = IB(sat[i], k, opt)
            if x[ib] != 0.0:
                offset += bias[i] - x[ib]
                j += 1
        if j > 0:
            for i in range(1, MAXSAT + 1):
                ib = IB(i, k, opt)
                if x[ib] != 0.0:
                    x[ib] += offset / j
        for i in range(ns):
            ib = IB(sat[i], k, opt)
            if bias[i] == 0.0 or x[ib] != 0.0:
                continue
            initx(rtk, bias[i], SQR(opt.std[0]), ib)
            trace(3, "     sat=%3d, F=%d: init phase=%.3f\n" % (sat[i], k + 1, bias[i]))
            if opt.modear != ARMODE_INST:
                rtk.ssat[sat[i] - 1].lock[k] = -opt.minlock


def udstate(rtk, obs, sat, iu, ir, ns: int, nav):
    """
    Temporal update of states.

    :param rtk_t rtk: RTK control struct
    :param list obs: observation data records
    :param list sat: satellite numbers
    :param list iu: indices of the rover observations
    :param list ir: indices of the base station observations
    :param int ns: number of satellites
    :param nav_t nav: navigation data
    """
    trace(3, "udstate : ns=%d\n" % ns)
    tt = rtk.tt
    udpos(rtk, tt)
    if rtk.opt.ionoopt == IONOOPT_EST or rtk.opt.tropopt >= TROPOPT_EST:
        dr = [0.0] * 3
        bl = baseline(rtk.x, rtk.rb, dr)
        if rtk.opt.ionoopt == IONOOPT_EST:
            udion(rtk, tt, bl, sat, ns)
        if rtk.opt.tropopt >= TROPOPT_EST:
            udtrop(rtk, tt, bl)
    if rtk.opt.glomodear == GLO_ARMODE_AUTOCAL and (rtk.opt.navsys & SYS_GLO):
        udrcvbias(rtk, tt)
    if rtk.opt.mode > PMODE_DGPS:
        udbias(rtk, tt, obs, sat, iu, ir, ns, nav)


def zdres_sat(base, r, obs, nav, azel, dant, opt, y, yo, freq, fo):
    """
    Undifferenced phase and code residuals of one satellite.

    :param int base: receiver (0: rover, 1: base station)
    :param float r: geometric distance with corrections (m)
    :param obsd_t obs: observation data record
    :param nav_t nav: navigation data
    :param list azel: azimuth/elevation angle {az,el} (rad)
    :param list dant: antenna phase center corrections (m)
    :param prcopt_t opt: processing options
    :param list y: residuals (m), output from index yo
    :param int yo: offset in y
    :param list freq: carrier frequencies (Hz), output from index fo
    :param int fo: offset in freq
    """
    nf = NF(opt)
    if opt.ionoopt == IONOOPT_IFLC:
        freq1 = sat2freq(obs.sat, obs.code[0], nav)
        f2 = seliflc(opt.nf, satsys_(obs.sat))
        freq2 = sat2freq(obs.sat, obs.code[f2], nav)
        if freq1 == 0.0 or freq2 == 0.0:
            return
        if testsnr(base, 0, azel[1], obs.SNR[0], opt.snrmask) or testsnr(
            base, f2, azel[1], obs.SNR[f2], opt.snrmask
        ):
            return
        C1 = SQR(freq1) / (SQR(freq1) - SQR(freq2))
        C2 = -SQR(freq2) / (SQR(freq1) - SQR(freq2))
        dant_if = C1 * dant[0] + C2 * dant[f2]
        if obs.L[0] != 0.0 and obs.L[f2] != 0.0:
            y[yo] = (
                C1 * obs.L[0] * CLIGHT / freq1
                + C2 * obs.L[f2] * CLIGHT / freq2
                - r
                - dant_if
            )
        if obs.P[0] != 0.0 and obs.P[f2] != 0.0:
            y[yo + nf] = C1 * obs.P[0] + C2 * obs.P[f2] - r - dant_if
        freq[fo] = 1.0
    else:
        for i in range(nf):
            freq[fo + i] = sat2freq(obs.sat, obs.code[i], nav)
            if freq[fo + i] == 0.0:
                continue
            if testsnr(base, i, azel[1], obs.SNR[i], opt.snrmask):
                continue
            if obs.L[i] != 0.0:
                y[yo + i] = obs.L[i] * CLIGHT / freq[fo + i] - r - dant[i]
            if obs.P[i] != 0.0:
                y[yo + i + nf] = obs.P[i] - r - dant[i]


def zdres(
    base,
    obs,
    n,
    rs,
    dts,
    var,
    svh,
    nav,
    rr,
    opt,
    y,
    e,
    azel,
    freq,
    oo=0,
    ro=0,
    do=0,
    vo=0,
    yo=0,
    eo=0,
    ao=0,
    fo=0,
) -> int:
    """
    Undifferenced phase and code residuals of one receiver.

    The inputs start at obs[oo], rs[ro], dts[do], var[vo] and svh[vo]. The outputs start
    at y[yo], e[eo], azel[ao] and freq[fo].

    :param int base: receiver (0: rover, 1: base station)
    :param list obs: observation data records
    :param int n: number of items
    :param list rs: satellite positions and velocities (ECEF) (m, m/s)
    :param list dts: satellite clock bias and drift {bias,drift} (s, s/s)
    :param list var: variances (m^2)
    :param list svh: satellite health flags
    :param nav_t nav: navigation data
    :param rr: receiver position (ECEF) (m)
    :type rr: list or numpy.ndarray
    :param prcopt_t opt: processing options
    :param list y: residuals (m), output
    :param list e: line of sight vectors, output
    :param list azel: azimuth/elevation angles (rad), output
    :param list freq: carrier frequencies (Hz), output
    :param int oo: offset in obs
    :param int ro: offset in rs
    :param int do: offset in dts
    :param int vo: offset in var and svh
    :param int yo: offset in y
    :param int eo: offset in e
    :param int ao: offset in azel
    :param int fo: offset in freq
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    nf = NF(opt)
    trace(3, "zdres   : n=%d rr=%.2f %.2f %.2f\n" % (n, rr[0], rr[1], rr[2]))
    for i in range(n * nf * 2):
        y[yo + i] = 0.0
    if norm(rr, 3) <= RE_WGS84 / 2:
        return 0
    rr_ = [rr[0], rr[1], rr[2]]
    if opt.tidecorr:
        from pyrtklib.rtklib.tides import (
            tidedisp,
        )

        disp = [0.0] * 3
        tidedisp(
            gpst2utc(obs[oo].time), rr_, opt.tidecorr, nav.erp, opt.odisp[base], disp
        )
        for i in range(3):
            rr_[i] += disp[i]
    pos = ecef2pos(rr_)
    zazel = [0.0, 90.0 * D2R]
    dant = [0.0] * NFREQ
    ei = [0.0] * 3
    ae = [0.0, 0.0]
    for i in range(n):
        o = obs[oo + i]
        r = geodist(rs[ro + i * 6 : ro + i * 6 + 3], rr_, ei)
        e[eo + i * 3 : eo + i * 3 + 3] = ei
        if r <= 0.0:
            continue
        el = satazel(pos, ei, ae)
        azel[ao + i * 2] = ae[0]
        azel[ao + i * 2 + 1] = ae[1]
        if el < opt.elmin:
            continue
        if satexclude(o.sat, var[vo + i], svh[vo + i], opt):
            continue
        r += -CLIGHT * dts[do + i * 2]
        zhd = tropmodel(obs[oo].time, pos, zazel, 0.0)
        mapfh = tropmapf(o.time, pos, ae)[0]
        r += mapfh * zhd
        antmodel(opt.pcvr[base], opt.antdel[base], ae, opt.posopt[1], dant)
        zdres_sat(base, r, o, nav, ae, dant, opt, y, yo + i * nf * 2, freq, fo + i * nf)
    return 1


def validobs(i: int, j: int, f: int, nf: int, y) -> bool:
    """
    Test valid observation data.

    :param int i: index of the rover observation
    :param int j: index of the base station observation
    :param int f: frequency index (+ nf for pseudorange)
    :param int nf: number of frequencies
    :param list y: undifferenced residuals (m)
    :return: True if the observation is valid
    :rtype: bool
    """
    return y[f + i * nf * 2] != 0.0 and y[f + j * nf * 2] != 0.0


def ddcov(nb, n: int, Ri, Rj, nv: int, R):
    """
    Double-differenced measurement error covariance.

    :param list nb: numbers of double differences per group
    :param int n: number of groups
    :param list Ri: variances of the reference satellites (m^2)
    :param list Rj: variances of the other satellites (m^2)
    :param int nv: number of measurements
    :param numpy.ndarray R: measurement error covariance matrix
    """
    R[: nv * nv] = 0.0
    k = 0
    for b in range(n):
        for i in range(nb[b]):
            for j in range(nb[b]):
                R[k + i + (k + j) * nv] = Ri[k + i] + (Rj[k + i] if i == j else 0.0)
        k += nb[b]


def constbl(rtk, x, P, v, H, Ri, Rj, index: int) -> int:
    """
    Baseline length constraint.

    :param rtk_t rtk: RTK control struct
    :param list x: states
    :param list P: covariance matrix
    :param list v: innovations, output
    :param list H: design matrix (transposed, column-major)
    :param list Ri: variances of the reference satellites (m^2)
    :param list Rj: variances of the other satellites (m^2)
    :param int index: index of the measurement
    :return: always 1
    :rtype: int
    """
    thres = 0.1
    b = [x[i] - rtk.rb[i] for i in range(3)]
    bb = norm(b, 3)
    var = 0.0
    if P is not None:
        for i in range(3):
            var += P[i + i * rtk.nx]
        var /= 3.0
    if var > SQR(thres * bb):
        trace(3, "constbl : pos variance large (bb=%.3f var=%.3f)\n" % (bb, var))
    v[index] = rtk.opt.baseline[0] - bb
    if H is not None:
        for i in range(3):
            H[i + index * rtk.nx] = b[i] / bb
    Ri[index] = 0.0
    Rj[index] = SQR(rtk.opt.baseline[1])
    return 1


def prectrop(time, pos, r: int, azel, opt, x, dtdx, do: int) -> float:
    """
    Precise tropospheric model.

    :param gtime_t time: time
    :param list pos: geodetic position {lat,lon,h} (rad,m)
    :param int r: receiver index (0: rover, 1: base)
    :param list azel: azimuth/elevation angle {az,el} (rad)
    :param prcopt_t opt: processing options
    :param list x: states
    :param list dtdx: partial derivatives output
    :param int do: offset in dtdx
    :return: delay (m)
    :rtype: float
    """
    i = IT(r, opt)
    m_w = tropmapf(time, pos, azel)[1]
    if opt.tropopt >= TROPOPT_ESTG and azel[1] > 0.0:
        cotz = 1.0 / math.tan(azel[1])
        grad_n = m_w * cotz * math.cos(azel[0])
        grad_e = m_w * cotz * math.sin(azel[0])
        m_w += grad_n * x[i + 1] + grad_e * x[i + 2]
        dtdx[do + 1] = grad_n * x[i]
        dtdx[do + 2] = grad_e * x[i]
    else:
        dtdx[do + 1] = dtdx[do + 2] = 0.0
    dtdx[do] = m_w
    return m_w * x[i]


_TESTSYS = {
    SYS_GPS: 0,
    SYS_SBS: 0,
    SYS_GLO: 1,
    SYS_GAL: 2,
    SYS_CMP: 3,
    SYS_QZS: 4,
    SYS_IRN: 5,
}


def test_sys(sys: int, m: int) -> bool:
    """
    Test satellite system (m=0: GPS/SBS, 1: GLO, 2: GAL, 3: BDS, 4: QZS, 5: IRN).

    :param int sys: satellite system (``SYS_???``)
    :param int m: system index (0: GPS/SBAS, 1: GLONASS, 2: Galileo, 3: BeiDou, 4: QZSS,
        5: NavIC)
    :return: True if the system matches
    :rtype: bool
    """
    return _TESTSYS.get(sys, -1) == m


def ddres(rtk, obs, dt, x, P, sat, y, e, azel, freq, iu, ir, ns, v, H, R, vflg) -> int:
    """
    Double-differenced residuals and partial derivatives.

    :param rtk_t rtk: RTK control struct
    :param list obs: observation data records
    :param float dt: time difference (s)
    :param numpy.ndarray x: states
    :param numpy.ndarray P: covariance matrix
    :param list sat: satellite numbers
    :param list y: undifferenced residuals (m)
    :param list e: line of sight vectors
    :param list azel: azimuth/elevation angle {az,el} (rad)
    :param list freq: carrier frequency (Hz)
    :param list iu: indices of the rover observations
    :param list ir: indices of the base station observations
    :param int ns: number of satellites
    :param list v: double-differenced residuals (m), output
    :param H: design matrix (transposed, column-major)
    :type H: numpy.ndarray or None
    :param numpy.ndarray R: measurement error covariance matrix
    :param list vflg: flags of the valid double differences
    :return: number of double-differenced residuals
    :rtype: int
    """
    opt = rtk.opt
    nf = NF(opt)
    nx = rtk.nx
    trace(3, "ddres   : dt=%.4f ns=%d\n" % (dt, ns))
    dr = [0.0] * 3
    bl = baseline(x, rtk.rb, dr)
    posu = ecef2pos(x)
    posr = ecef2pos(rtk.rb)
    Ri = [0.0] * (ns * nf * 2 + 2)
    Rj = [0.0] * (ns * nf * 2 + 2)
    im = [0.0] * ns
    tropu = [0.0] * ns
    tropr = [0.0] * ns
    dtdxu = [0.0] * (ns * 3)
    dtdxr = [0.0] * (ns * 3)
    nb = [0] * (NFREQ * NSYS * 2 + 2)
    b = 0
    nv = 0
    for i in range(MAXSAT):
        ss = rtk.ssat[i]
        for j in range(NFREQ):
            ss.resp[j] = ss.resc[j] = 0.0
    for i in range(ns):
        if opt.ionoopt == IONOOPT_EST:
            im[i] = (
                ionmapf(posu, azel[iu[i] * 2 : iu[i] * 2 + 2])
                + ionmapf(posr, azel[ir[i] * 2 : ir[i] * 2 + 2])
            ) / 2.0
        if opt.tropopt >= TROPOPT_EST:
            tropu[i] = prectrop(
                rtk.sol.time,
                posu,
                0,
                azel[iu[i] * 2 : iu[i] * 2 + 2],
                opt,
                x,
                dtdxu,
                i * 3,
            )
            tropr[i] = prectrop(
                rtk.sol.time,
                posr,
                1,
                azel[ir[i] * 2 : ir[i] * 2 + 2],
                opt,
                x,
                dtdxr,
                i * 3,
            )
    std0sq = SQR(rtk.opt.std[0])
    for m in range(6):
        for f in range(0 if opt.mode > PMODE_DGPS else nf, nf * 2):
            frq = f % nf
            code = 0 if f < nf else 1
            i = -1
            for j in range(ns):
                sysi = rtk.ssat[sat[j] - 1].sys
                if not test_sys(sysi, m) or sysi == SYS_SBS:
                    continue
                if not validobs(iu[j], ir[j], f, nf, y):
                    continue
                if i >= 0 and rtk.ssat[sat[j] - 1].slip[frq] & LLI_SLIP:
                    continue
                if i < 0 or azel[1 + iu[j] * 2] >= azel[1 + iu[i] * 2]:
                    i = j
            if i < 0:
                continue
            for j in range(ns):
                if i == j:
                    continue
                sysi = rtk.ssat[sat[i] - 1].sys
                sysj = rtk.ssat[sat[j] - 1].sys
                freqi = freq[frq + iu[i] * nf]
                freqj = freq[frq + iu[j] * nf]
                if freqi <= 0.0 or freqj <= 0.0:
                    continue
                if not test_sys(sysj, m):
                    continue
                if not validobs(iu[j], ir[j], f, nf, y):
                    continue
                hb = nv * nx
                if H is not None:
                    H[hb : hb + nx] = 0.0
                v[nv] = (y[f + iu[i] * nf * 2] - y[f + ir[i] * nf * 2]) - (
                    y[f + iu[j] * nf * 2] - y[f + ir[j] * nf * 2]
                )
                if H is not None:
                    for k in range(3):
                        H[hb + k] = -e[k + iu[i] * 3] + e[k + iu[j] * 3]
                if opt.ionoopt == IONOOPT_EST:
                    didxi = (-1.0 if code else 1.0) * im[i] * SQR(FREQL1 / freqi)
                    didxj = (-1.0 if code else 1.0) * im[j] * SQR(FREQL1 / freqj)
                    v[nv] -= didxi * x[II(sat[i], opt)] - didxj * x[II(sat[j], opt)]
                    if H is not None:
                        H[hb + II(sat[i], opt)] = didxi
                        H[hb + II(sat[j], opt)] = -didxj
                if opt.tropopt >= TROPOPT_EST:
                    v[nv] -= (tropu[i] - tropu[j]) - (tropr[i] - tropr[j])
                    for k in range(1 if opt.tropopt < TROPOPT_ESTG else 3):
                        if H is None:
                            continue
                        H[hb + IT(0, opt) + k] = dtdxu[k + i * 3] - dtdxu[k + j * 3]
                        H[hb + IT(1, opt) + k] = -(dtdxr[k + i * 3] - dtdxr[k + j * 3])
                if opt.mode > PMODE_DGPS and not code:
                    ii = IB(sat[i], frq, opt)
                    jj = IB(sat[j], frq, opt)
                    if opt.ionoopt != IONOOPT_IFLC:
                        v[nv] -= CLIGHT / freqi * x[ii] - CLIGHT / freqj * x[jj]
                        if H is not None:
                            H[hb + ii] = CLIGHT / freqi
                            H[hb + jj] = -CLIGHT / freqj
                    else:
                        v[nv] -= x[ii] - x[jj]
                        if H is not None:
                            H[hb + ii] = 1.0
                            H[hb + jj] = -1.0
                if sysi == SYS_GLO and sysj == SYS_GLO:
                    if rtk.opt.glomodear == GLO_ARMODE_AUTOCAL and frq < NFREQGLO:
                        df = (freqi - freqj) / (DFRQ1_GLO if f == 0 else DFRQ2_GLO)
                        v[nv] -= df * x[IL(frq, opt)]
                        if H is not None:
                            H[hb + IL(frq, opt)] = df
                    elif rtk.opt.glomodear == GLO_ARMODE_FIXHOLD and frq < NFREQGLO:
                        icb = (
                            rtk.ssat[sat[i] - 1].icbias[frq] * CLIGHT / freqi
                            - rtk.ssat[sat[j] - 1].icbias[frq] * CLIGHT / freqj
                        )
                        v[nv] -= icb
                if sysj == SYS_SBS and sysi == SYS_GPS:
                    if rtk.opt.glomodear == GLO_ARMODE_FIXHOLD and frq < NFREQ:
                        icb = (
                            rtk.ssat[sat[i] - 1].icbias[frq] * CLIGHT / freqi
                            - rtk.ssat[sat[j] - 1].icbias[frq] * CLIGHT / freqj
                        )
                        v[nv] -= icb
                if code:
                    rtk.ssat[sat[j] - 1].resp[frq] = v[nv]
                else:
                    rtk.ssat[sat[j] - 1].resc[frq] = v[nv]
                threshadj = 1
                if opt.mode > PMODE_DGPS:
                    ii = IB(sat[i], frq, opt)
                    jj = IB(sat[j], frq, opt)
                    if std0sq in (P[ii + nx * ii], P[jj + nx * jj]):
                        threshadj = 10
                if abs(v[nv]) > opt.maxinno[code] * threshadj:
                    rtk.ssat[sat[j] - 1].vsat[frq] = 0
                    rtk.ssat[sat[j] - 1].rejc[frq] += 1
                    errmsg(
                        rtk,
                        "outlier rejected (sat=%3d-%3d %s%d v=%.3f)\n"
                        % (sat[i], sat[j], "P" if code else "L", frq + 1, v[nv]),
                    )
                    continue
                ssi = rtk.ssat[sat[i] - 1]
                ssj = rtk.ssat[sat[j] - 1]
                Ri[nv] = varerr(
                    sat[i],
                    sysi,
                    azel[1 + iu[i] * 2],
                    ssi.snr_rover[frq],
                    ssi.snr_base[frq],
                    bl,
                    dt,
                    f,
                    opt,
                    obs[iu[i]],
                )
                Rj[nv] = varerr(
                    sat[j],
                    sysj,
                    azel[1 + iu[j] * 2],
                    ssj.snr_rover[frq],
                    ssj.snr_base[frq],
                    bl,
                    dt,
                    f,
                    opt,
                    obs[iu[j]],
                )
                if not code and (obs[iu[i]].LLI[frq] & LLI_HALFC):
                    Ri[nv] += 0.01
                if not code and (obs[iu[j]].LLI[frq] & LLI_HALFC):
                    Rj[nv] += 0.01
                if opt.mode > PMODE_DGPS:
                    if not code:
                        ssi.vsat[frq] = ssj.vsat[frq] = 1
                else:
                    ssi.vsat[frq] = ssj.vsat[frq] = 1
                vflg[nv] = (
                    (sat[i] << 16) | (sat[j] << 8) | ((1 if code else 0) << 4) | frq
                )
                nv += 1
                nb[b] += 1
            b += 1
    if rtk.opt.baseline[0] > 0.0 and constbl(rtk, x, P, v, H, Ri, Rj, nv):
        vflg[nv] = 3 << 4
        nv += 1
        nb[b] += 1
        b += 1
    ddcov(nb, b, Ri, Rj, nv, R)
    return nv


def intpres(time, obs, oo: int, n: int, nav, rtk, y, yo: int) -> float:
    """
    Time-interpolation of the base station residuals.

    :param gtime_t time: time
    :param obs_t obs: observation data
    :param int oo: offset in obs
    :param int n: number of items
    :param nav_t nav: navigation data
    :param rtk_t rtk: RTK control struct
    :param y: undifferenced residuals (m)
    :param int yo: offset in y
    :return: time difference to the base station data (s)
    :rtype: float
    """
    tt = timediff(time, obs[oo].time)
    if rtk.intpres_nb == 0 or rtk.epoch == 0 or abs(tt) < DTTOL:
        rtk.intpres_nb = n
        for i in range(n):
            rtk.intpres_obsb[i] = obs[oo + i].copy()
        return tt
    ttb = timediff(time, rtk.intpres_obsb[0].time)
    opt = rtk.opt
    if abs(ttb) > opt.maxtdiff * 2.0 or ttb == tt:
        return tt
    nb_ = rtk.intpres_nb
    rs = [0.0] * (MAXOBS * 6)
    dts = [0.0] * (MAXOBS * 2)
    var = [0.0] * MAXOBS
    svh = [0] * (MAXOBS * 2)
    satposs(time, rtk.intpres_obsb, nb_, nav, opt.sateph, rs, dts, var, svh)
    nf = NF(opt)
    yb = [0.0] * (MAXOBS * NFREQ * 2)
    e = [0.0] * (MAXOBS * 3)
    azel = [0.0] * (MAXOBS * 2)
    freq = [0.0] * (MAXOBS * NFREQ)
    if not zdres(
        1, rtk.intpres_obsb, nb_, rs, dts, var, svh, nav, rtk.rb, opt, yb, e, azel, freq
    ):
        return tt
    for i in range(n):
        j = 0
        while j < nb_:
            if rtk.intpres_obsb[j].sat == obs[oo + i].sat:
                break
            j += 1
        if j >= nb_:
            continue
        for k in range(nf * 2):
            p = yo + i * nf * 2 + k
            q = j * nf * 2 + k
            if (
                y[p] == 0.0
                or yb[q] == 0.0
                or (obs[oo + i].LLI[k % nf] & LLI_SLIP)
                or (rtk.intpres_obsb[j].LLI[k % nf] & LLI_SLIP)
            ):
                y[p] = 0.0
            else:
                y[p] = (ttb * y[p] - tt * yb[q]) / (ttb - tt)
    return ttb if abs(ttb) < abs(tt) else tt


def ddidx(rtk, ix, gps: int, glo: int, sbs: int) -> int:
    """
    Index for single to double-difference transformation matrix (D').

    :param rtk_t rtk: RTK control struct
    :param list ix: index pairs of single-differenced satellites
    :param int gps: use GPS ambiguities (0: off, 1: on)
    :param int glo: use GLONASS ambiguities (0: off, 1: on)
    :param int sbs: use SBAS ambiguities (0: off, 1: on)
    :return: number of ambiguities
    :rtype: int
    """
    na = rtk.na
    nf = NF(rtk.opt)
    nb = 0
    trace(
        3,
        "ddidx: gps=%d/%d glo=%d/%d sbs=%d\n"
        % (gps, rtk.opt.gpsmodear, glo, rtk.opt.glomodear, sbs),
    )
    for i in range(MAXSAT):
        for j in range(NFREQ):
            rtk.ssat[i].fix[j] = 0
    x = rtk.x
    for m in range(6):
        nofix = (
            (m == 0 and gps == 0)
            or (m == 1 and glo == 0)
            or (m == 3 and rtk.opt.bdsmodear == 0)
        )
        k = na
        for f in range(nf):
            i = k
            while i < k + MAXSAT:
                ss = rtk.ssat[i - k]
                if x[i] == 0.0 or not test_sys(ss.sys, m) or not ss.vsat[f]:
                    i += 1
                    continue
                if (
                    ss.lock[f] >= 0
                    and not (ss.slip[f] & LLI_HALFC)
                    and ss.azel[1] >= rtk.opt.elmaskar
                    and not nofix
                ):
                    ss.fix[f] = 2
                    break
                ss.fix[f] = 1
                i += 1
            if i >= k + MAXSAT or rtk.ssat[i - k].fix[f] != 2:
                k += MAXSAT
                continue
            n = 0
            for j in range(k, k + MAXSAT):
                ss = rtk.ssat[j - k]
                if i == j or x[j] == 0.0 or not test_sys(ss.sys, m) or not ss.vsat[f]:
                    continue
                if sbs == 0 and satsys_(j - k + 1) == SYS_SBS:
                    continue
                if (
                    ss.lock[f] >= 0
                    and not (ss.slip[f] & LLI_HALFC)
                    and ss.vsat[f]
                    and ss.azel[1] >= rtk.opt.elmaskar
                    and not nofix
                ):
                    ix[nb * 2] = i
                    ix[nb * 2 + 1] = j
                    nb += 1
                    ss.fix[f] = 2
                    n += 1
                else:
                    ss.fix[f] = 1
            if n == 0:
                rtk.ssat[i - k].fix[f] = 1
            k += MAXSAT
    return nb


def restamb(rtk, bias, nb: int, xa):  # pylint: disable=unused-argument
    """
    Translate double diff fixed phase-bias values to single diff fix phase-bias values.

    :param rtk_t rtk: RTK control struct
    :param list bias: fixed ambiguities
    :param int nb: number of ambiguities
    :param numpy.ndarray xa: fixed states
    """
    nf = NF(rtk.opt)
    xa[: rtk.nx] = rtk.x[: rtk.nx]
    xa[: rtk.na] = rtk.xa[: rtk.na]
    nv = 0
    for m in range(6):
        for f in range(nf):
            index = []
            for i in range(MAXSAT):
                if not test_sys(rtk.ssat[i].sys, m) or rtk.ssat[i].fix[f] != 2:
                    continue
                index.append(IB(i + 1, f, rtk.opt))
            if len(index) < 2:
                continue
            xa[index[0]] = rtk.x[index[0]]
            for i in range(1, len(index)):
                xa[index[i]] = xa[index[0]] - bias[nv]
                nv += 1


def holdamb(rtk, xa):
    """
    Hold integer ambiguity.

    :param rtk_t rtk: RTK control struct
    :param numpy.ndarray xa: fixed states
    """
    trace(3, "holdamb :\n")
    nf = NF(rtk.opt)
    nb = rtk.nx - rtk.na
    nx = rtk.nx
    v = [0.0] * nb
    H = np.zeros(nb * nx)
    nv = 0
    for m in range(6):
        for f in range(nf):
            index = []
            for i in range(MAXSAT):
                ss = rtk.ssat[i]
                if (
                    not test_sys(ss.sys, m)
                    or ss.fix[f] != 2
                    or ss.azel[1] < rtk.opt.elmaskhold
                ):
                    continue
                index.append(IB(i + 1, f, rtk.opt))
                ss.fix[f] = 3
            for i in range(1, len(index)):
                v[nv] = (xa[index[0]] - xa[index[i]]) - (
                    rtk.x[index[0]] - rtk.x[index[i]]
                )
                H[index[0] + nv * nx] = 1.0
                H[index[i] + nv * nx] = -1.0
                nv += 1
    if rtk.opt.modear == ARMODE_FIXHOLD and nv < rtk.opt.minholdsats:
        trace(3, "holdamb: not enough sats to hold ambiguity\n")
        return
    rtk.holdamb = 1
    R = [0.0] * (nv * nv)
    for i in range(nv):
        R[i + i * nv] = rtk.opt.varholdamb
    info = kfilter(rtk.x, rtk.P, H, v, R, nx, nv)
    if info:
        errmsg(rtk, "filter error (info=%d)\n" % info)
    if rtk.opt.glomodear != GLO_ARMODE_FIXHOLD:
        return
    for f in range(nf):
        i = -1
        for j in range(MAXSAT):
            ss = rtk.ssat[j]
            if test_sys(ss.sys, 1) and ss.vsat[f] and ss.lock[f] >= 0:
                if i < 0:
                    i = j
                else:
                    dd = rtk.x[IB(j + 1, f, rtk.opt)] - rtk.x[IB(i + 1, f, rtk.opt)]
                    dd = rtk.opt.gainholdamb * (dd - ROUND(dd))
                    rtk.x[IB(j + 1, f, rtk.opt)] -= dd
                    ss.icbias[f] += dd
    for f in range(nf):
        i = -1
        for j in range(MAXSAT):
            ss = rtk.ssat[j]
            if test_sys(ss.sys, 0) and ss.vsat[f] and ss.lock[f] >= 0:
                if i < 0:
                    i = j
                else:
                    if ss.sys != SYS_SBS:
                        continue
                    dd = rtk.x[IB(j + 1, f, rtk.opt)] - rtk.x[IB(i + 1, f, rtk.opt)]
                    dd = rtk.opt.gainholdamb * (dd - ROUND(dd))
                    rtk.x[IB(j + 1, f, rtk.opt)] -= dd
                    ss.icbias[f] += dd


def resamb_LAMBDA(rtk, bias, xa, gps: int, glo: int, sbs: int) -> int:
    """
    Resolve integer ambiguity by LAMBDA.

    :param rtk_t rtk: RTK control struct
    :param list bias: fixed ambiguities
    :param numpy.ndarray xa: fixed states
    :param int gps: use GPS ambiguities (0: off, 1: on)
    :param int glo: use GLONASS ambiguities (0: off, 1: on)
    :param int sbs: output SBAS messages (0: off, 1: on)
    :return: number of fixed ambiguities (<=0: not fixed)
    :rtype: int
    """
    opt = rtk.opt
    nx = rtk.nx
    na = rtk.na
    trace(3, "resamb_LAMBDA : nx=%d\n" % nx)
    rtk.sol.ratio = 0.0
    rtk.nb_ar = 0
    ix = [0] * (nx * 2)
    nb = ddidx(rtk, ix, gps, glo, sbs)
    if nb < rtk.opt.minfixsats - 1:
        errmsg(rtk, "not enough valid double-differences\n")
        return -1
    rtk.nb_ar = nb
    ia = np.array(ix[0 : nb * 2 : 2])
    ib = np.array(ix[1 : nb * 2 : 2])
    Pm = rtk.P.reshape(nx, nx)  # Pm[col][row]
    y = [rtk.x[ix[i * 2]] - rtk.x[ix[i * 2 + 1]] for i in range(nb)]
    # DP[i+j*nb] = P[ia[i],na+j] - P[ib[i],na+j]  (rows of P)
    DPm = Pm[na:, :][:, ia] - Pm[na:, :][:, ib]  # [j][i]
    # Qb[i+j*nb] = DP[i, ia[j]-na] - DP[i, ib[j]-na]
    Qbm = DPm[ia - na, :] - DPm[ib - na, :]  # [j][i]
    Qb = Qbm.reshape(-1).tolist()
    # Qab[i+j*na] = P[i, ia[j]] - P[i, ib[j]]
    Qabm = Pm[ia, :na] - Pm[ib, :na]  # [j][i]
    Qab = Qabm.reshape(-1)
    b = [0.0] * (nb * 2)
    s = [0.0, 0.0]
    info = lambda_(nb, 2, y, Qb, b, s)
    if not info:
        rtk.sol.ratio = f32(s[1] / s[0]) if s[0] > 0 else 0.0
        if rtk.sol.ratio > 999.9:
            rtk.sol.ratio = f32(999.9)
        if opt.thresar[5] != opt.thresar[6]:
            nb1 = nb if nb < 50 else 50
            coeff = [0.0] * 3
            for i in range(3):
                coeff[i] = ar_poly_coeffs[i][0]
                for j in range(1, 5):
                    coeff[i] = coeff[i] * opt.thresar[0] + ar_poly_coeffs[i][j]
            rtk.sol.thres = f32(coeff[0])
            for i in range(1, 3):
                rtk.sol.thres = f32(rtk.sol.thres * 1.0 / (nb1 + 1.0) + coeff[i])
            rtk.sol.thres = f32(min(max(rtk.sol.thres, opt.thresar[5]), opt.thresar[6]))
        else:
            rtk.sol.thres = f32(opt.thresar[0])
        if s[0] <= 0.0 or s[1] / s[0] >= rtk.sol.thres:
            rtk.xa[:na] = rtk.x[:na]
            Pam = rtk.Pa.reshape(na, na)
            Pam[:, :] = Pm[:na, :na]
            for i in range(nb):
                bias[i] = b[i]
                y[i] -= b[i]
            if not matinv(Qb, nb):
                db = [0.0] * nb
                QQ = np.zeros(na * nb)
                matmul("NN", nb, 1, nb, Qb, y, db)
                matmul("NN", na, 1, nb, Qab, db, rtk.xa, -1)
                matmul("NN", na, nb, nb, Qab, Qb, QQ)
                matmul("NT", na, na, nb, QQ, Qab, rtk.Pa, -1)
                trace(
                    3,
                    "resamb : validation ok (nb=%d ratio=%.2f thresh=%.2f s=%.2f/%.2f)\n"
                    % (
                        nb,
                        0.0 if s[0] == 0.0 else s[1] / s[0],
                        rtk.sol.thres,
                        s[0],
                        s[1],
                    ),
                )
                restamb(rtk, bias, nb, xa)
            else:
                nb = 0
        else:
            errmsg(
                rtk,
                "ambiguity validation failed (nb=%d ratio=%.2f thresh=%.2f s=%.2f/%.2f)\n"
                % (nb, s[1] / s[0], rtk.sol.thres, s[0], s[1]),
            )
            nb = 0
    else:
        errmsg(rtk, "lambda error (info=%d)\n" % info)
        nb = 0
    return nb


def manage_amb_LAMBDA(rtk, bias, xa, sat, nf: int, ns: int) -> int:
    """
    Resolve integer ambiguities by LAMBDA with partial fixing and several attempts.

    :param rtk_t rtk: RTK control struct
    :param list bias: fixed ambiguities
    :param numpy.ndarray xa: fixed states
    :param list sat: satellite numbers
    :param int nf: number of frequencies
    :param int ns: number of satellites
    :return: number of fixed ambiguities (0: not fixed)
    :rtype: int
    """
    posvar = 0.0
    for i in range(3):
        posvar = f32(posvar + rtk.P[i + i * rtk.nx])
    posvar = f32(posvar / 3.0)
    trace(3, "posvar=%.6f\n" % posvar)
    if (
        rtk.opt.mode <= PMODE_DGPS
        or rtk.opt.modear == ARMODE_OFF
        or rtk.opt.thresar[0] < 1.0
        or posvar > rtk.opt.thresar[1]
    ):
        trace(3, "Skip AR\n")
        rtk.sol.ratio = 0.0
        rtk.sol.prev_ratio1 = rtk.sol.prev_ratio2 = 0.0
        rtk.nb_ar = 0
        return 0
    lockc = [0] * NFREQ
    excsat = 0
    if rtk.sol.prev_ratio2 < rtk.sol.thres and rtk.nb_ar >= rtk.opt.mindropsats:
        i = 0
        if rtk.excsat != 0:
            while i < ns:
                if rtk.excsat == sat[i]:
                    i += 1
                    break
                i += 1
            if i >= ns:
                i = 0
        while i < ns:
            for f in range(nf):
                ss = rtk.ssat[sat[i] - 1]
                if ss.vsat[f] and ss.lock[f] >= 0 and ss.azel[1] >= rtk.opt.elmin:
                    excsat = sat[i]
                    break
            if excsat:
                break
            i += 1
        if excsat:
            for f in range(nf):
                lockc[f] = rtk.ssat[excsat - 1].lock[f]
                rtk.ssat[excsat - 1].lock[f] = -rtk.nb_ar
            trace(3, "AR: exclude sat %d\n" % excsat)
        rtk.excsat = excsat
    gps1 = 1
    glo1 = (
        1
        if (
            (rtk.opt.navsys & SYS_GLO)
            and rtk.opt.glomodear != GLO_ARMODE_OFF
            and (rtk.opt.glomodear != GLO_ARMODE_FIXHOLD or rtk.holdamb)
        )
        else 0
    )
    sbas1 = (
        glo1 if (rtk.opt.navsys & SYS_GLO) else (1 if (rtk.opt.navsys & SYS_SBS) else 0)
    )
    nb = resamb_LAMBDA(rtk, bias, xa, gps1, glo1, sbas1)
    ratio1 = rtk.sol.ratio
    if rtk.opt.arfilter:
        rerun = 0
        if (
            nb >= 0
            and rtk.sol.prev_ratio2 >= rtk.sol.thres
            and (
                (rtk.sol.ratio < rtk.sol.thres)
                or (
                    rtk.sol.ratio < rtk.opt.thresar[0] * 1.1
                    and rtk.sol.ratio < rtk.sol.prev_ratio1 / 2.0
                )
            )
        ):
            trace(3, "low ratio: check for new sat\n")
            dly = 2
            for i in range(ns):
                for f in range(nf):
                    ss = rtk.ssat[sat[i] - 1]
                    if ss.fix[f] != 2:
                        continue
                    if ss.lock[f] == 0:
                        ss.lock[f] = -rtk.opt.minlock - dly
                        dly += 2
                        rerun = 1
        if rerun:
            trace(3, "rerun AR with new sats removed\n")
            nb = resamb_LAMBDA(rtk, bias, xa, gps1, glo1, sbas1)
    rtk.sol.prev_ratio1 = ratio1
    if (
        (rtk.opt.navsys & SYS_GLO)
        and rtk.opt.glomodear == GLO_ARMODE_FIXHOLD
        and rtk.sol.ratio < rtk.sol.thres
    ):
        glo2 = sbas2 = 0
        gps2 = 0 if (rtk.opt.gpsmodear == 0 and rtk.sol.ratio >= rtk.sol.thres) else 1
        if glo1 != glo2 or gps1 != gps2:
            nb = resamb_LAMBDA(rtk, bias, xa, gps2, glo2, sbas2)
    if (
        excsat
        and rtk.sol.ratio < rtk.sol.thres
        and rtk.sol.ratio < (1.5 * rtk.sol.prev_ratio2)
    ):
        for f in range(nf):
            rtk.ssat[excsat - 1].lock[f] = lockc[f]
        trace(3, "AR: restore sat %d\n" % excsat)
    rtk.sol.prev_ratio1 = ratio1 if ratio1 > 0 else rtk.sol.ratio
    rtk.sol.prev_ratio2 = rtk.sol.ratio
    return nb


def valpos(rtk, v, R, vflg, nv: int, thres: float) -> int:
    """
    Validate the solution.

    :param rtk_t rtk: RTK control struct
    :param list v: residuals (m)
    :param numpy.ndarray R: measurement error covariance matrix
    :param list vflg: flags of the valid double differences
    :param int nv: number of measurements
    :param float thres: threshold
    :return: always 1
    :rtype: int
    """
    fact = thres * thres
    for i in range(nv):
        if v[i] * v[i] <= fact * R[i + i * nv]:
            continue
        sat1 = (vflg[i] >> 16) & 0xFF
        sat2 = (vflg[i] >> 8) & 0xFF
        typ = (vflg[i] >> 4) & 0xF
        freq = vflg[i] & 0xF
        stype = "L" if typ == 0 else ("P" if typ == 1 else "C")
        errmsg(
            rtk,
            "large residual (sat=%2d-%2d %s%d v=%6.3f sig=%.3f)\n"
            % (sat1, sat2, stype, freq + 1, v[i], SQRT(R[i + i * nv])),
        )
    return 1


def relpos(rtk, obs, nu: int, nr: int, nav) -> int:
    """
    Relative positioning.

    :param rtk_t rtk: RTK control struct
    :param list obs: observation data records
    :param int nu: number of rover observations
    :param int nr: number of base station observations
    :param nav_t nav: navigation data
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    opt = rtk.opt
    time = obs[0].time
    n = nu + nr
    stat = SOLQ_DGPS if rtk.opt.mode <= PMODE_DGPS else SOLQ_FLOAT
    nf = 1 if opt.ionoopt == IONOOPT_IFLC else opt.nf
    trace(3, "relpos  : nu=%d nr=%d\n" % (nu, nr))
    rs = [0.0] * (6 * n)
    dts = [0.0] * (2 * n)
    var = [0.0] * n
    y = [0.0] * (nf * 2 * n)
    e = [0.0] * (3 * n)
    azel = [0.0] * (2 * n)
    freq = [0.0] * (nf * n)
    svh = [0] * (MAXOBS * 2)
    sat = [0] * MAXSAT
    iu = [0] * MAXSAT
    ir = [0] * MAXSAT
    vflg = [0] * (MAXOBS * NFREQ * 2 + 1)
    for i in range(MAXSAT):
        ss = rtk.ssat[i]
        ss.sys = satsys_(i + 1)
        for j in range(NFREQ):
            ss.vsat[j] = 0
            ss.snr_rover[j] = 0
            ss.snr_base[j] = 0
    satposs(time, obs, n, nav, opt.sateph, rs, dts, var, svh)
    if not zdres(
        1,
        obs,
        nr,
        rs,
        dts,
        var,
        svh,
        nav,
        rtk.rb,
        opt,
        y,
        e,
        azel,
        freq,
        oo=nu,
        ro=nu * 6,
        do=nu * 2,
        vo=nu,
        yo=nu * nf * 2,
        eo=nu * 3,
        ao=nu * 2,
        fo=nu * nf,
    ):
        errmsg(rtk, "initial base station position error\n")
        return 0
    if opt.intpref:
        dt = intpres(time, obs, nu, nr, nav, rtk, y, nu * nf * 2)
    else:
        dt = timediff(time, obs[nu].time)
    if opt.mode != PMODE_MOVEB:
        rtk.sol.age = f32(dt)
        if abs(rtk.sol.age) > opt.maxtdiff:
            errmsg(rtk, "age of differential error (age=%.1f)\n" % rtk.sol.age)
            return 1
    ns = selsat(obs, azel, nu, nr, opt, sat, iu, ir)
    if ns <= 0:
        errmsg(rtk, "no common satellite\n")
        return 0
    udstate(rtk, obs, sat, iu, ir, ns, nav)
    for i in range(ns):
        for j in range(nf):
            rtk.ssat[sat[i] - 1].snr_rover[j] = obs[iu[i]].SNR[j]
            rtk.ssat[sat[i] - 1].snr_base[j] = obs[ir[i]].SNR[j]
    nx = rtk.nx
    xp = rtk.x.copy()
    Pp = rtk.P.copy()
    xa = np.zeros(nx)
    ny = ns * nf * 2 + 2
    v = [0.0] * ny
    H = np.zeros(nx * ny)
    R = np.zeros(ny * ny)
    bias = [0.0] * nx
    nv = 0
    for i in range(opt.niter):
        if not zdres(0, obs, nu, rs, dts, var, svh, nav, xp, opt, y, e, azel, freq):
            errmsg(rtk, "rover initial position error\n")
            stat = SOLQ_NONE
            break
        nv = ddres(
            rtk, obs, dt, xp, Pp, sat, y, e, azel, freq, iu, ir, ns, v, H, R, vflg
        )
        if nv < 4:
            errmsg(rtk, "not enough double-differenced residual, n=%d\n" % nv)
            stat = SOLQ_NONE
            break
        Rl = R[: nv * nv]
        info = kfilter(xp, Pp, H, v, Rl, nx, nv)
        if info:
            errmsg(rtk, "filter error (info=%d)\n" % info)
            stat = SOLQ_NONE
            break
    if stat != SOLQ_NONE and zdres(
        0, obs, nu, rs, dts, var, svh, nav, xp, opt, y, e, azel, freq
    ):
        nv = ddres(
            rtk, obs, dt, xp, Pp, sat, y, e, azel, freq, iu, ir, ns, v, None, R, vflg
        )
        if valpos(rtk, v, R, vflg, nv, 4.0):
            rtk.x[:] = xp
            rtk.P[:] = Pp
            rtk.sol.ns = 0
            for i in range(ns):
                for f in range(nf):
                    if not rtk.ssat[sat[i] - 1].vsat[f]:
                        continue
                    rtk.ssat[sat[i] - 1].outc[f] = 0
                    if f == 0:
                        rtk.sol.ns += 1
            if rtk.sol.ns < 4:
                stat = SOLQ_DGPS
                # count satellites in accepted L1 code DDs, not AR phase flags
                valid = set()
                for i in range(nv):
                    if (vflg[i] & 0xFF) == 0x10:  # type 1: code, frequency index 0
                        valid.update(((vflg[i] >> 16) & 0xFF, (vflg[i] >> 8) & 0xFF))
                rtk.sol.ns = len(valid)
        else:
            stat = SOLQ_NONE
    if stat == SOLQ_FLOAT:
        if manage_amb_LAMBDA(rtk, bias, xa, sat, nf, ns) > 1:
            if zdres(0, obs, nu, rs, dts, var, svh, nav, xa, opt, y, e, azel, freq):
                nv = ddres(
                    rtk,
                    obs,
                    dt,
                    xa,
                    Pp,
                    sat,
                    y,
                    e,
                    azel,
                    freq,
                    iu,
                    ir,
                    ns,
                    v,
                    None,
                    R,
                    vflg,
                )
                if valpos(rtk, v, R, vflg, nv, 4.0):
                    rtk.nfix += 1
                    if rtk.nfix >= rtk.opt.minfix:
                        if rtk.opt.modear == ARMODE_FIXHOLD:
                            holdamb(rtk, xa)
                        if rtk.opt.mode == PMODE_STATIC_START:
                            rtk.opt.mode = PMODE_KINEMA
                            trace(
                                3, "Fix and hold complete: switch to kinematic mode\n"
                            )
                    stat = SOLQ_FIX
    if stat == SOLQ_FIX:
        na = rtk.na
        for i in range(3):
            rtk.sol.rr[i] = float(rtk.xa[i])
            rtk.sol.qr[i] = f32(rtk.Pa[i + i * na])
        rtk.sol.qr[3] = f32(rtk.Pa[1])
        rtk.sol.qr[4] = f32(rtk.Pa[1 + 2 * na])
        rtk.sol.qr[5] = f32(rtk.Pa[2])
        if rtk.opt.dynamics:
            for i in range(3, 6):
                rtk.sol.rr[i] = float(rtk.xa[i])
                rtk.sol.qv[i - 3] = f32(rtk.Pa[i + i * na])
            rtk.sol.qv[3] = f32(rtk.Pa[4 + 3 * na])
            rtk.sol.qv[4] = f32(rtk.Pa[5 + 4 * na])
            rtk.sol.qv[5] = f32(rtk.Pa[5 + 3 * na])
    elif stat != SOLQ_NONE:  # float or DGPS solution
        for i in range(3):
            rtk.sol.rr[i] = float(rtk.x[i])
            rtk.sol.qr[i] = f32(rtk.P[i + i * nx])
        rtk.sol.qr[3] = f32(rtk.P[1])
        rtk.sol.qr[4] = f32(rtk.P[1 + 2 * nx])
        rtk.sol.qr[5] = f32(rtk.P[2])
        if rtk.opt.dynamics:
            for i in range(3, 6):
                rtk.sol.rr[i] = float(rtk.x[i])
                rtk.sol.qv[i - 3] = f32(rtk.P[i + i * nx])
            rtk.sol.qv[3] = f32(rtk.P[4 + 3 * nx])
            rtk.sol.qv[4] = f32(rtk.P[5 + 4 * nx])
            rtk.sol.qv[5] = f32(rtk.P[5 + 3 * nx])
    if stat != SOLQ_FIX:
        rtk.nfix = 0
    for i in range(n):
        for j in range(nf):
            if obs[i].L[j] == 0.0:
                continue
            ss = rtk.ssat[obs[i].sat - 1]
            ss.pt[obs[i].rcv - 1][j] = obs[i].time
            ss.ph[obs[i].rcv - 1][j] = obs[i].L[j]
    for i in range(MAXSAT):
        ss = rtk.ssat[i]
        for j in range(nf):
            if ss.slip[j] & LLI_SLIP:
                ss.slipc[j] += 1
            if not ss.vsat[j]:
                continue
            if ss.lock[j] < 0 or (rtk.nfix > 0 and ss.fix[j] >= 2):
                ss.lock[j] += 1
    if stat != SOLQ_NONE:
        rtk.sol.stat = stat
    return 1 if stat != SOLQ_NONE else 0


def rtkinit(rtk, opt):
    """
    Initialize the RTK control struct.

    :param rtk_t rtk: RTK control/result struct
    :param prcopt_t opt: positioning options (see rtklib.h)
    """
    from pyrtklib.rtklib.ppp import pppnx

    trace(3, "rtkinit :\n")
    rtk.sol = sol_t()
    rtk.rb = [0.0] * 6
    rtk.nx = NX(opt) if opt.mode <= PMODE_FIXED else pppnx(opt)
    rtk.na = NR(opt) if opt.mode <= PMODE_FIXED else pppnx(opt)
    rtk.tt = 0.0
    rtk.epoch = 0
    rtk.x = np.zeros(rtk.nx)
    rtk.P = np.zeros(rtk.nx * rtk.nx)
    rtk.xa = np.zeros(rtk.na)
    rtk.Pa = np.zeros(rtk.na * rtk.na)
    rtk.nfix = rtk.neb = 0
    rtk.ambc = [ambc_t() for _ in range(MAXSAT)]
    rtk.ssat = [ssat_t() for _ in range(MAXSAT)]
    rtk.holdamb = 0
    rtk.excsat = 0
    rtk.nb_ar = 0
    rtk.errbuf = ""
    rtk.opt = opt.copy()
    rtk.initial_mode = rtk.opt.mode
    rtk.sol.thres = f32(opt.thresar[0])
    rtk.intpres_nb = 0
    rtk.intpres_obsb = [obsd_t() for _ in range(MAXOBS)]


def rtkfree(rtk):
    """
    Free RTK control.

    :param rtk_t rtk: RTK control/result struct
    """
    rtk.nx = rtk.na = 0
    rtk.x = rtk.P = rtk.xa = rtk.Pa = None


def rtkpos(rtk, obs, n: int, nav) -> int:
    """
    Precise positioning for one epoch of observation data.

    :param rtk_t rtk: RTK control/result struct, updated
    :param list obs: observation data records of an epoch, sorted by receiver (rcv=1:
        rover, 2: base) and satellite
    :param int n: number of observation data
    :param nav_t nav: navigation messages
    :return: status (0: no solution, 1: valid solution)
    :rtype: int
    """
    opt = rtk.opt
    trace(3, "rtkpos  : time=%s n=%d\n" % (time2str(obs[0].time, 3), n))
    if (
        opt.refpos <= POSOPT_RINEX
        and opt.mode != PMODE_SINGLE
        and opt.mode != PMODE_MOVEB
    ):
        for i in range(6):
            rtk.rb[i] = opt.rb[i] if i < 3 else 0.0
    nu = 0
    while nu < n and obs[nu].rcv == 1:
        nu += 1
    nr = 0
    while nu + nr < n and obs[nu + nr].rcv == 2:
        nr += 1
    time = rtk.sol.time
    if rtk.P[0] == 0 or rtk.P[0] > STD_PREC_VAR_THRESH:
        stat, msg = pntpos(obs, nu, nav, rtk.opt, rtk.sol, None, rtk.ssat)
        if not stat:
            errmsg(rtk, "point pos error (%s)\n" % msg)
            if not rtk.opt.dynamics:
                outsolstat(rtk, nav)
                return 0
    else:
        rtk.sol.time = obs[0].time
    if time.time != 0:
        rtk.tt = timediff(rtk.sol.time, time)
    if abs(rtk.tt) > 300 and rtk.initial_mode == PMODE_STATIC_START:
        rtk.opt.mode = PMODE_STATIC_START
        for i in range(3):
            initx(rtk, rtk.sol.rr[i], VAR_POS, i)
        if rtk.opt.dynamics:
            for i in range(3, 6):
                initx(rtk, 1e-6, VAR_VEL, i)
            for i in range(6, 9):
                initx(rtk, 1e-6, VAR_ACC, i)
    if opt.mode == PMODE_SINGLE:
        outsolstat(rtk, nav)
        return 1
    if not opt.outsingle:
        rtk.sol.stat = SOLQ_NONE
    if opt.mode >= PMODE_PPP_KINEMA:
        from pyrtklib.rtklib.ppp import pppos

        pppos(rtk, obs, nu, nav)
        outsolstat(rtk, nav)
        return 1
    if nr == 0:
        errmsg(rtk, "no base station observation data for rtk\n")
        outsolstat(rtk, nav)
        return 1
    if opt.mode == PMODE_MOVEB:
        solb = sol_t()
        if rtk.P[0] == 0 or rtk.P[0] > STD_PREC_VAR_THRESH:
            stat, msg = pntpos(obs[nu:], nr, nav, rtk.opt, solb, None, None)
            if not stat:
                errmsg(rtk, "base station position error (%s)\n" % msg)
                return 0
            if abs(rtk.rb[0]) < 0.1:
                for i in range(3):
                    rtk.rb[i] = solb.rr[i]
            else:
                for i in range(3):
                    rtk.rb[i] = 0.95 * rtk.rb[i] + 0.05 * solb.rr[i]
                    rtk.rb[i + 3] = 0
        else:
            solb.time = obs[nu].time
        rtk.sol.age = f32(timediff(rtk.sol.time, solb.time))
        if abs(rtk.sol.age) > min(TTOL_MOVEB, opt.maxtdiff):
            errmsg(rtk, "time sync error for moving-base (age=%.1f)\n" % rtk.sol.age)
            return 0
    relpos(rtk, obs, nu, nr, nav)
    rtk.epoch += 1
    outsolstat(rtk, nav)
    return 1
