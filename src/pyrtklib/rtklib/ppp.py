"""ppp.py : precise point positioning (port of RTKLIB ppp.c and ppp_ar.c).

rtk.x / rtk.P / rtk.xa / rtk.Pa are numpy arrays (P column-major, nx*nx).

Copyright (C) 2010-2020 T.Takasu, rtklibexplorer contributors (BSD-2-Clause).
Python port for PyRTKLIB.
"""

import math
import re

import numpy as np

from pyrtklib.rtklib.rtklib_h import *  # pylint: disable=wildcard-import,unused-wildcard-import
from pyrtklib.rtklib.rtkcmn import (
    trace,
    f32,
    time2gpst,
    time2str,
    satno2id,
    ecef2pos,
    ecef2enu,
    xyz2enu,
    norm,
    normv3,
    dot3,
    cross3,
    sunmoonpos,
    gpst2utc,
    covecef,
    matmul,
    sat2freq,
    testsnr,
    seliflc,
    satsys,
    satexclude,
    geodist,
    satazel,
    antmodel,
    antmodel_s,
    tropmodel,
    tropmapf,
    ionmodel,
    ionmapf,
    filter as kfilter,
)
from pyrtklib.rtklib.preceph import code2bias
from pyrtklib.rtklib.ephemeris import satposs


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


MAX_ITER = 8
MAX_STD_FIX = 0.15
MIN_NSAT_SOL = 4
THRES_REJECT = 4.0
THRES_MW_JUMP = 10.0
VAR_POS = SQR(60.0)
VAR_VEL = SQR(10.0)
VAR_ACC = SQR(10.0)
VAR_CLK = SQR(60.0)
VAR_ZTD = SQR(0.6)
VAR_GRA = SQR(0.01)
VAR_DCB = SQR(30.0)
VAR_BIAS = SQR(60.0)
VAR_IONO = SQR(60.0)
VAR_GLO_IFB = SQR(0.6)
ERR_SAAS = 0.3
ERR_BRDCI = 0.5
ERR_CBIAS = 0.3
REL_HUMI = 0.7
GAP_RESION = 120
EFACT_GPS_L5 = 10.0
MUDOT_GPS = 0.00836 * D2R
MUDOT_GLO = 0.00888 * D2R
EPS0_GPS = 13.5 * D2R
EPS0_GLO = 14.2 * D2R
T_POSTSHADOW = 1800.0
QZS_EC_BETA = 20.0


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
    return 9 if opt.dynamics else 3


def NC(opt):  # pylint: disable=unused-argument
    """
    Number of receiver clock states.

    :param prcopt_t opt: processing options
    :return: number of states
    :rtype: int
    """
    return NSYS


def NT(opt):
    """
    Number of tropospheric states.

    :param prcopt_t opt: processing options
    :return: number of states
    :rtype: int
    """
    return 0 if opt.tropopt < TROPOPT_EST else (1 if opt.tropopt == TROPOPT_EST else 3)


def NI(opt):
    """
    Number of ionospheric states.

    :param prcopt_t opt: processing options
    :return: number of states
    :rtype: int
    """
    return MAXSAT if opt.ionoopt == IONOOPT_EST else 0


def ND(opt):
    """
    Number of receiver DCB states.

    :param prcopt_t opt: processing options
    :return: number of states
    :rtype: int
    """
    return 1 if opt.nf >= 3 else 0


def NR(opt):
    """
    Number of states without the phase biases.

    :param prcopt_t opt: processing options
    :return: number of states
    :rtype: int
    """
    return NP(opt) + NC(opt) + NT(opt) + NI(opt) + ND(opt)


def NB(opt):
    """
    Number of phase bias states.

    :param prcopt_t opt: processing options
    :return: number of states
    :rtype: int
    """
    return NF(opt) * MAXSAT


def NX(opt):
    """
    Number of all states.

    :param prcopt_t opt: processing options
    :return: number of states
    :rtype: int
    """
    return NR(opt) + NB(opt)


def IC(s, opt):
    """
    State index of a receiver clock.

    :param int s: satellite system index
    :param prcopt_t opt: processing options
    :return: state index
    :rtype: int
    """
    return NP(opt) + s


def IT(opt):
    """
    State index of the tropospheric states.

    :param opt: processing options
    :return: state index
    :rtype: int
    """
    return NP(opt) + NC(opt)


def II(s, opt):
    """
    State index of the ionosphere state of a satellite.

    :param s: satellite number
    :param opt: processing options
    :return: state index
    :rtype: int
    """
    return NP(opt) + NC(opt) + NT(opt) + s - 1


def ID(opt):
    """
    State index of the receiver DCB.

    :param opt: processing options
    :return: state index
    :rtype: int
    """
    return NP(opt) + NC(opt) + NT(opt) + NI(opt)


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


def STD(rtk, i):
    """
    Standard deviation of state.

    :param rtk_t rtk: RTK control struct
    :param int i: state index
    :return: standard deviation
    :rtype: float
    """
    if rtk.sol.stat == SOLQ_FIX:
        return SQRT(rtk.Pa[i + i * rtk.nx])
    return SQRT(rtk.P[i + i * rtk.nx])


def pppoutstat(rtk, level):
    """
    Write the PPP solution status to a string.

    :param rtk_t rtk: RTK control struct
    :param int level: solution status level (0: off)
    :return: solution status records
    :rtype: str
    """
    if not rtk.sol.stat:
        return ""
    trace(3, "pppoutstat:\n")
    tow, week = time2gpst(rtk.sol.time)
    x = rtk.xa if rtk.sol.stat == SOLQ_FIX else rtk.x
    opt = rtk.opt
    p = "$POS,%d,%.3f,%d,%.4f,%.4f,%.4f,%.4f,%.4f,%.4f\n" % (
        week,
        tow,
        rtk.sol.stat,
        x[0],
        x[1],
        x[2],
        STD(rtk, 0),
        STD(rtk, 1),
        STD(rtk, 2),
    )
    if opt.dynamics:
        pos = ecef2pos(rtk.sol.rr)
        vel = ecef2enu(pos, rtk.x[3:6])
        acc = ecef2enu(pos, rtk.x[6:9])
        p += (
            "$VELACC,%d,%.3f,%d,%.4f,%.4f,%.4f,%.5f,%.5f,%.5f,%.4f,%.4f,"
            "%.4f,%.5f,%.5f,%.5f\n"
        ) % (
            week,
            tow,
            rtk.sol.stat,
            vel[0],
            vel[1],
            vel[2],
            acc[0],
            acc[1],
            acc[2],
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
        )
    i = IC(0, opt)
    p += "$CLK,%d,%.3f,%d,%d,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f\n" % (
        week,
        tow,
        rtk.sol.stat,
        1,
        x[i] * 1e9 / CLIGHT,
        x[i + 1] * 1e9 / CLIGHT,
        x[i + 2] * 1e9 / CLIGHT,
        x[i + 3] * 1e9 / CLIGHT,
        STD(rtk, i) * 1e9 / CLIGHT,
        STD(rtk, i + 1) * 1e9 / CLIGHT,
        STD(rtk, i + 2) * 1e9 / CLIGHT,
        STD(rtk, i + 2) * 1e9 / CLIGHT,
    )
    if opt.tropopt in (TROPOPT_EST, TROPOPT_ESTG):
        i = IT(opt)
        p += "$TROP,%d,%.3f,%d,%d,%.4f,%.4f\n" % (
            week,
            tow,
            rtk.sol.stat,
            1,
            x[i],
            STD(rtk, i),
        )
    if opt.tropopt == TROPOPT_ESTG:
        i = IT(opt)
        p += "$TRPG,%d,%.3f,%d,%d,%.5f,%.5f,%.5f,%.5f\n" % (
            week,
            tow,
            rtk.sol.stat,
            1,
            x[i + 1],
            x[i + 2],
            STD(rtk, i + 1),
            STD(rtk, i + 2),
        )
    if opt.ionoopt == IONOOPT_EST:
        for i in range(MAXSAT):
            ssat = rtk.ssat[i]
            if not ssat.vs:
                continue
            j = II(i + 1, opt)
            if rtk.x[j] == 0.0:
                continue
            p += "$ION,%d,%.3f,%d,%s,%.1f,%.1f,%.4f,%.4f\n" % (
                week,
                tow,
                rtk.sol.stat,
                satno2id(i + 1),
                ssat.azel[0] * R2D,
                ssat.azel[1] * R2D,
                x[j],
                STD(rtk, j),
            )
    if level <= 1:
        return p
    for i in range(MAXSAT):
        ssat = rtk.ssat[i]
        if not ssat.vs:
            continue
        id_ = satno2id(i + 1)
        for j in range(NF(opt)):
            k = IB(i + 1, j, opt)
            p += (
                "$SAT,%d,%.3f,%s,%d,%.1f,%.1f,%.4f,%.4f,%d,%.0f,%d,%d,%d,%u,%u,%u,"
                "%.2f,%.6f,%.5f\n"
            ) % (
                week,
                tow,
                id_,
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
    return p


def testeclipse(obs, n, nav, rs):
    """
    Exclude measurements of eclipsing satellites (block IIA).

    :param obsd_t obs: observation data record
    :param int n: number of items
    :param nav_t nav: navigation data
    :param list rs: satellite positions (set to 0 for excluded satellites)
    """
    erpv = [0.0] * 5
    trace(3, "testeclipse:\n")
    rsun = [0.0] * 3
    sunmoonpos(gpst2utc(obs[0].time), erpv, rsun, None)
    esun = [0.0] * 3
    normv3(rsun, esun)
    for i in range(n):
        type_ = nav.pcvs[obs[i].sat - 1].type
        r = norm(rs[i * 6 : i * 6 + 3], 3)
        if r <= 0.0:
            continue
        if type_ and "BLOCK IIA" not in type_:
            continue
        cosa = dot3(rs[i * 6 : i * 6 + 3], esun) / r
        cosa = -1.0 if cosa < -1.0 else (1.0 if cosa > 1.0 else cosa)
        ang = math.acos(cosa)
        if ang < PI / 2.0 or r * math.sin(ang) > RE_WGS84:
            continue
        trace(
            3,
            "eclipsing sat excluded %s sat=%2d\n"
            % (time2str(obs[0].time, 0), obs[i].sat),
        )
        for j in range(3):
            rs[j + i * 6] = 0.0


def yaw_nominal(beta, mu):
    """
    Nominal yaw-angle.

    :param float beta: sun elevation angle above the orbital plane (rad)
    :param float mu: orbit angle from midnight (rad)
    :return: yaw angle (rad)
    :rtype: float
    """
    if abs(beta) < 1e-12 and abs(mu) < 1e-12:
        return PI
    return math.atan2(-math.tan(beta), math.sin(mu)) + PI


def yaw_angle(sat, type_, opt, beta, mu):  # pylint: disable=unused-argument
    """
    Yaw angle of a satellite.

    :param int sat: satellite number
    :param str type_: satellite type
    :param int opt: yaw angle model
    :param float beta: sun elevation angle above the orbital plane (rad)
    :param float mu: orbit angle from midnight (rad)
    :return: (status (1: ok), yaw angle (rad))
    :rtype: tuple
    """
    return 1, yaw_nominal(beta, mu)


def sat_yaw(time, sat, type_, opt, rs):
    """
    Satellite attitude from the yaw angle model.

    :param gtime_t time: time
    :param int sat: satellite number
    :param str type_: satellite type
    :param int opt: yaw angle model
    :param list rs: satellite positions and velocities (ECEF) (m, m/s)
    :return: (status (1: ok, 0: error), body x unit vector, body y unit vector)
    :rtype: tuple
    """
    erpv = [0.0] * 5
    rsun = [0.0] * 3
    sunmoonpos(gpst2utc(time), erpv, rsun, None)
    ri = [rs[k] for k in range(6)]
    ri[3] -= OMGE * ri[1]
    ri[4] += OMGE * ri[0]
    n = cross3(ri[0:3], ri[3:6])
    p = cross3(rsun, n)
    es, esun, en, ep = [0.0] * 3, [0.0] * 3, [0.0] * 3, [0.0] * 3
    if (
        not normv3(rs[0:3], es)
        or not normv3(rsun, esun)
        or not normv3(n, en)
        or not normv3(p, ep)
    ):
        return 0, None, None
    beta = PI / 2.0 - math.acos(min(max(dot3(esun, en), -1.0), 1.0))
    E = math.acos(min(max(dot3(es, ep), -1.0), 1.0))
    mu = PI / 2.0 + (-E if dot3(es, esun) <= 0 else E)
    if mu < -PI / 2.0:
        mu += 2.0 * PI
    elif mu >= PI / 2.0:
        mu -= 2.0 * PI
    stat, yaw = yaw_angle(sat, type_, opt, beta, mu)
    if not stat:
        return 0, None, None
    ex = cross3(en, es)
    cosy = math.cos(yaw)
    siny = math.sin(yaw)
    exs = [-siny * en[i] + cosy * ex[i] for i in range(3)]
    eys = [-cosy * en[i] - siny * ex[i] for i in range(3)]
    return 1, exs, eys


def model_phw(time, sat, type_, opt, rs, rr, phw):
    """
    Phase windup model.

    :param gtime_t time: time
    :param int sat: satellite number
    :param str type_: satellite type
    :param int opt: yaw angle model
    :param list rs: satellite positions and velocities (ECEF) (m, m/s)
    :param list rr: receiver position (ECEF) (m)
    :param float phw: previous phase windup (cycle)
    :return: (status (1: ok, 0: error), phase windup (cycle))
    :rtype: tuple
    """
    if opt <= 0:
        return 1, phw
    stat, exs, eys = sat_yaw(time, sat, type_, opt, rs)
    if not stat:
        return 0, phw
    r = [rr[i] - rs[i] for i in range(3)]
    ek = [0.0] * 3
    if not normv3(r, ek):
        return 0, phw
    pos = ecef2pos(rr)
    E = xyz2enu(pos)
    exr = [E[1], E[4], E[7]]
    eyr = [-E[0], -E[3], -E[6]]
    eks = cross3(ek, eys)
    ekr = cross3(ek, eyr)
    ds = [0.0] * 3
    dr = [0.0] * 3
    for i in range(3):
        ds[i] = exs[i] - ek[i] * dot3(ek, exs) - eks[i]
        dr[i] = exr[i] - ek[i] * dot3(ek, exr) + ekr[i]
    cosp = dot3(ds, dr) / norm(ds, 3) / norm(dr, 3)
    if cosp < -1.0:
        cosp = -1.0
    elif cosp > 1.0:
        cosp = 1.0
    ph = math.acos(cosp) / 2.0 / PI
    drs = cross3(ds, dr)
    if dot3(ek, drs) < 0.0:
        ph = -ph
    return 1, ph + math.floor(phw - ph + 0.5)


def varerr(sat, sys, el, snr_rover, f, opt, obs):  # pylint: disable=unused-argument
    """
    Measurement error variance.

    :param int sat: satellite number
    :param int sys: satellite system (``SYS_???``)
    :param float el: elevation angle (rad)
    :param float snr_rover: SNR of the rover (dBHz)
    :param int f: frequency index
    :param prcopt_t opt: processing options
    :param obsd_t obs: observation data record
    :return: variance (m^2)
    :rtype: float
    """
    snr_max = opt.err[5]
    fact = 1.0
    sinel = math.sin(el)
    frq = f // 2
    code = f % 2
    if code:
        fact = opt.eratio[frq]
    if fact <= 0.0:
        fact = opt.eratio[0]
    fact *= {
        SYS_GPS: EFACT_GPS,
        SYS_GLO: EFACT_GLO,
        SYS_GAL: EFACT_GAL,
        SYS_SBS: EFACT_SBS,
        SYS_QZS: EFACT_QZS,
        SYS_CMP: EFACT_CMP,
        SYS_IRN: EFACT_IRN,
    }.get(sys, EFACT_GPS)
    if sys in (SYS_GPS, SYS_QZS):
        if frq == 2:
            fact *= EFACT_GPS_L5
    a = fact * opt.err[1]
    b = fact * opt.err[2]
    var = a * a + b * b / sinel / sinel
    if opt.err[6] > 0:
        e = fact * opt.err[6]
        var += e * e * math.pow(10, 0.1 * max(snr_max - snr_rover, 0))
    if opt.err[7] > 0.0:
        if code:
            var += SQR(opt.err[7] * obs.Pstd[frq])
        else:
            var += SQR(opt.err[7] * obs.Lstd[frq] * 0.2)
    var *= SQR(3.0) if opt.ionoopt == IONOOPT_IFLC else 1.0
    return var


def initx(rtk, xi, var, i):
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


def gfmeas(obs, nav, f2):
    """
    Geometry-free phase measurement.

    :param obsd_t obs: observation data record
    :param nav_t nav: navigation data
    :param int f2: index of the second frequency
    :return: phase difference (m) (0.0: no measurement)
    :rtype: float
    """
    freq1 = sat2freq(obs.sat, obs.code[0], nav)
    freq2 = sat2freq(obs.sat, obs.code[f2], nav)
    if freq1 == 0.0 or freq2 == 0.0 or obs.L[0] == 0.0 or obs.L[f2] == 0.0:
        return 0.0
    return (obs.L[0] / freq1 - obs.L[f2] / freq2) * CLIGHT


def mwmeas(obs, nav, f2):
    """
    Melbourne-Wubbena linear combination.

    :param obsd_t obs: observation data record
    :param nav_t nav: navigation data
    :param int f2: index of the second frequency
    :return: linear combination (m) (0.0: no measurement)
    :rtype: float
    """
    freq1 = sat2freq(obs.sat, obs.code[0], nav)
    freq2 = sat2freq(obs.sat, obs.code[f2], nav)
    if (
        freq1 == 0.0
        or freq2 == 0.0
        or obs.L[0] == 0.0
        or obs.L[f2] == 0.0
        or obs.P[0] == 0.0
        or obs.P[f2] == 0.0
    ):
        return 0.0
    return (obs.L[0] - obs.L[f2]) * CLIGHT / (freq1 - freq2) - (
        freq1 * obs.P[0] + freq2 * obs.P[f2]
    ) / (freq1 + freq2)


def _ssr_cbias(nav, sat, code):
    return nav.ssr[sat - 1].cbias[code - 1]


def corr_meas(obs, nav, azel, opt, dantr, dants, phw):
    """
    Measurements corrected for antenna phase centers and phase windup.

    :param obsd_t obs: observation data record
    :param nav_t nav: navigation data
    :param list azel: azimuth/elevation angle {az,el} (rad)
    :param prcopt_t opt: processing options
    :param list dantr: receiver antenna corrections (m)
    :param list dants: satellite antenna corrections (m)
    :param float phw: previous phase windup (cycle)
    :return: (phase (m), pseudorange (m), iono-free phase (m), iono-free pseudorange
        (m))
    :rtype: tuple
    """
    freq = [0.0] * NFREQ
    L = [0.0] * NFREQ
    P = [0.0] * NFREQ
    sys = satsys(obs.sat)[0]
    for i in range(opt.nf):
        L[i] = P[i] = 0.0
        freq[i] = sat2freq(obs.sat, obs.code[i], nav)
        if freq[i] == 0.0 or obs.L[i] == 0.0 or obs.P[i] == 0.0:
            continue
        if testsnr(0, 0, azel[1], obs.SNR[i], opt.snrmask):
            continue
        L[i] = (
            obs.L[i] * CLIGHT / freq[i] - dants[i] - dantr[i] - phw * CLIGHT / freq[i]
        )
        P[i] = obs.P[i] - dants[i] - dantr[i]
        P_nobias = P[i]
        if opt.sateph in (EPHOPT_SSRAPC, EPHOPT_SSRCOM):
            P[i] -= _ssr_cbias(nav, obs.sat, obs.code[i])
        else:
            P[i] -= code2bias(nav, sys, obs.sat, obs.code[i], 1)
        trace(
            4,
            "sys=%d sat=%d frq=%d, P: %.3f->%.3f, dt=%.3f\n"
            % (sys, obs.sat, i, P_nobias, P[i], (P[i] - P_nobias) / (1e-9 * CLIGHT)),
        )
    Lc = Pc = 0.0
    frq2 = seliflc(opt.nf, satsys(obs.sat)[0])
    if freq[0] == 0.0 or freq[frq2] == 0.0:
        return L, P, Lc, Pc
    C1 = SQR(freq[0]) / (SQR(freq[0]) - SQR(freq[frq2]))
    C2 = -SQR(freq[frq2]) / (SQR(freq[0]) - SQR(freq[frq2]))
    if L[0] != 0.0 and L[frq2] != 0.0:
        Lc = C1 * L[0] + C2 * L[frq2]
    if P[0] != 0.0 and P[frq2] != 0.0:
        Pc = C1 * P[0] + C2 * P[frq2]
    trace(4, "corr_meas: sat=%d f2=%d, Lc=%.3f Pc=%.3f\n" % (obs.sat, frq2, Lc, Pc))
    return L, P, Lc, Pc


def detslp_ll(rtk, obs, n):
    """
    Detect cycle slip by LLI.

    :param rtk_t rtk: RTK control struct
    :param list obs: observation data records
    :param int n: number of items
    """
    nf = min(rtk.opt.nf, NFREQ)
    trace(3, "detslp_ll: n=%d\n" % n)
    for i in range(min(n, MAXOBS)):
        for j in range(nf):
            if obs[i].L[j] == 0.0 or not obs[i].LLI[j] & (LLI_SLIP | LLI_HALFC):
                continue
            trace(3, "detslp_ll: slip detected sat=%2d f=%d\n" % (obs[i].sat, j + 1))
            rtk.ssat[obs[i].sat - 1].slip[j] = LLI_SLIP


def detslp_gf(rtk, obs, n, nav):
    """
    Detect cycle slip by geometry free phase jump.

    :param rtk_t rtk: RTK control struct
    :param list obs: observation data records
    :param int n: number of items
    :param nav_t nav: navigation data
    """
    trace(4, "detslp_gf: n=%d\n" % n)
    if rtk.opt.thresslip == 0:
        return
    for i in range(min(n, MAXOBS)):
        sat = obs[i].sat
        ss = rtk.ssat[sat - 1]
        for k in range(1, rtk.opt.nf):
            if ss.slip[k] & LLI_SLIP:
                continue
            gf1 = gfmeas(obs[i], nav, k)
            if gf1 == 0.0:
                continue
            gf0 = ss.gf[k - 1]
            ss.gf[k - 1] = gf1
            if gf0 != 0.0 and abs(gf1 - gf0) > rtk.opt.thresslip:
                ss.slip[0] |= LLI_SLIP
                ss.slip[k] |= LLI_SLIP
                trace(
                    3,
                    "slip detected GF jump (sat=%2d L1-L%d dGF=%.3f)\n"
                    % (sat, k + 1, gf0 - gf1),
                )


def detslp_mw(rtk, obs, n, nav):
    """
    Detect slip by Melbourne-Wubbena linear combination jump.

    :param rtk_t rtk: RTK control struct
    :param list obs: observation data records
    :param int n: number of items
    :param nav_t nav: navigation data
    """
    trace(4, "detslp_mw: n=%d\n" % n)
    for i in range(min(n, MAXOBS)):
        sat = obs[i].sat
        ss = rtk.ssat[sat - 1]
        for k in range(1, rtk.opt.nf):
            if ss.slip[k] & LLI_SLIP:
                continue
            mw1 = mwmeas(obs[i], nav, k)
            if mw1 == 0.0:
                continue
            mw0 = ss.mw[k - 1]
            ss.mw[k - 1] = mw1
            if mw0 != 0.0 and abs(mw1 - mw0) > THRES_MW_JUMP:
                ss.slip[0] |= LLI_SLIP
                ss.slip[k] |= LLI_SLIP
                trace(
                    3,
                    "slip detected MW jump (sat=%2d L1-L%d dMW=%.3f)\n"
                    % (sat, k + 1, mw0 - mw1),
                )


def udpos_ppp(rtk):
    """
    Temporal update of position.

    :param rtk_t rtk: RTK control struct
    """
    trace(3, "udpos_ppp:\n")
    opt = rtk.opt
    if opt.mode == PMODE_PPP_FIXED:
        for i in range(3):
            initx(rtk, opt.ru[i], 1e-8, i)
        return
    if norm(rtk.x, 3) <= 0.0:
        for i in range(3):
            initx(rtk, rtk.sol.rr[i], VAR_POS, i)
        if opt.dynamics:
            for i in range(3, 6):
                initx(rtk, rtk.sol.rr[i], VAR_VEL, i)
            for i in range(6, 9):
                initx(rtk, 1e-6, VAR_ACC, i)
    if opt.mode == PMODE_PPP_STATIC:
        for i in range(3):
            rtk.P[i * (1 + rtk.nx)] += SQR(opt.prn[5]) * abs(rtk.tt)
        return
    if not opt.dynamics:
        for i in range(3):
            initx(rtk, rtk.sol.rr[i], VAR_POS, i)
        return
    var = 0.0
    for i in range(3):
        var += rtk.P[i + i * rtk.nx]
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
    NXF = rtk.nx
    diag = rtk.P[:: NXF + 1]
    ix = [i for i in range(NXF) if i < 9 or (rtk.x[i] != 0.0 and diag[i] > 0.0)]
    nx = len(ix)
    F = np.eye(nx).reshape(-1)  # column-major identity
    for i in range(6):
        F[i + (i + 3) * nx] = rtk.tt
    if var < opt.thresar[1]:
        for i in range(3):
            F[i + (i + 6) * nx] = SQR(rtk.tt) / 2.0
    else:
        trace(3, "pos var too high for accel term: %.4f,%.4f\n" % (var, opt.thresar[1]))
    ixa = np.array(ix, dtype=int)
    Pfull = rtk.P.reshape(NXF, NXF)  # [col][row]
    x = rtk.x[ixa].copy()
    P = Pfull[np.ix_(ixa, ixa)].reshape(-1).copy()
    xp = np.zeros(nx)
    FP = np.zeros(nx * nx)
    matmul("NN", nx, 1, nx, F, x, xp)
    matmul("NN", nx, nx, nx, F, P, FP)
    matmul("NT", nx, nx, nx, FP, F, P)
    rtk.x[ixa] = xp
    Pfull[np.ix_(ixa, ixa)] = P.reshape(nx, nx)
    Q = [0.0] * 9
    Q[0] = Q[4] = SQR(opt.prn[3]) * abs(rtk.tt)
    Q[8] = SQR(opt.prn[4]) * abs(rtk.tt)
    pos = ecef2pos(rtk.x[0:3])
    Qv = covecef(pos, Q)
    for i in range(3):
        for j in range(3):
            rtk.P[i + 6 + (j + 6) * rtk.nx] += Qv[i + j * 3]


def udclk_ppp(rtk):
    """
    Temporal update of clock.

    :param rtk_t rtk: RTK control struct
    """
    trace(3, "udclk_ppp:\n")
    for i in range(NSYS):
        if rtk.opt.sateph == EPHOPT_PREC:
            dtr = rtk.sol.dtr[0]
        else:
            dtr = rtk.sol.dtr[0] if i == 0 else rtk.sol.dtr[0] + rtk.sol.dtr[i]
        initx(rtk, CLIGHT * dtr, VAR_CLK, IC(i, rtk.opt))


def udtrop_ppp(rtk):
    """
    Temporal update of tropospheric parameters.

    :param rtk_t rtk: RTK control struct
    """
    from pyrtklib.rtklib.sbas import (
        sbstropcorr,
    )

    azel = [0.0, PI / 2.0]
    i = IT(rtk.opt)
    trace(3, "udtrop_ppp:\n")
    if rtk.x[i] == 0.0:
        pos = ecef2pos(rtk.sol.rr)
        var = [0.0]
        ztd = sbstropcorr(rtk.sol.time, pos, azel, var)
        initx(rtk, ztd, var[0], i)
        if rtk.opt.tropopt >= TROPOPT_ESTG:
            for j in range(i + 1, i + 3):
                initx(rtk, 1e-6, VAR_GRA, j)
    else:
        rtk.P[i + i * rtk.nx] += SQR(rtk.opt.prn[2]) * abs(rtk.tt)
        if rtk.opt.tropopt >= TROPOPT_ESTG:
            for j in range(i + 1, i + 3):
                rtk.P[j + j * rtk.nx] += SQR(rtk.opt.prn[2] * 0.1) * abs(rtk.tt)


def udiono_ppp(rtk, obs, n, nav):
    """
    Temporal update of ionospheric parameters.

    :param rtk_t rtk: RTK control struct
    :param obsd_t obs: observation data record
    :param int n: number of items
    :param nav_t nav: navigation data
    """
    opt = rtk.opt
    var = VAR_IONO
    gap_resion = GAP_RESION
    trace(3, "udiono_ppp:\n")
    m = re.search(r"-GAP_RESION=\s*([+-]?\d+)", opt.pppopt)
    if m:
        gap_resion = int(m.group(1))
    for i in range(MAXSAT):
        j = II(i + 1, opt)
        if rtk.x[j] != 0.0 and rtk.ssat[i].outc[0] > gap_resion:
            rtk.x[j] = 0.0
    for i in range(n):
        sat = obs[i].sat
        j = II(sat, opt)
        if rtk.x[j] == 0.0:
            pos = ecef2pos(rtk.sol.rr)
            azel = rtk.ssat[sat - 1].azel
            f2 = seliflc(opt.nf, satsys(sat)[0])
            if testsnr(0, 0, azel[1], obs[i].SNR[0], opt.snrmask):
                continue
            freq1 = sat2freq(sat, obs[i].code[0], nav)
            freq2 = sat2freq(sat, obs[i].code[f2], nav)
            if freq1 == 0.0:
                continue
            if (
                obs[i].P[0] == 0.0
                or obs[i].P[f2] == 0.0
                or freq2 == 0.0
                or testsnr(0, f2, azel[1], obs[i].SNR[f2], opt.snrmask)
            ):
                continue
            sys = satsys(sat)[0]
            P0_corr = obs[i].P[0]
            Pf_corr = obs[i].P[f2]
            if opt.sateph in (EPHOPT_SSRAPC, EPHOPT_SSRCOM):
                P0_corr -= _ssr_cbias(nav, obs[i].sat, obs[i].code[0])
                Pf_corr -= _ssr_cbias(nav, obs[i].sat, obs[i].code[f2])
            else:
                P0_corr -= code2bias(nav, sys, sat, obs[i].code[0], 1)
                Pf_corr -= code2bias(nav, sys, sat, obs[i].code[f2], 1)
            ion = (P0_corr - Pf_corr) / (SQR(FREQL1 / freq1) - SQR(FREQL1 / freq2))
            trace(
                3,
                "P1=%.3f P2=%.3f frq1=%.1f frq2=%.1f\n"
                % (obs[i].P[0], obs[i].P[f2], freq1, freq2),
            )
            var = VAR_IONO
            ion /= ionmapf(pos, azel)
            initx(rtk, ion, var, j)
            trace(3, "ion init: sat=%d ion=%.4f var=%.1f\n" % (sat, ion, var))
        else:
            sinel = math.sin(max(rtk.ssat[sat - 1].azel[1], 5.0 * D2R))
            rtk.P[j + j * rtk.nx] += SQR(opt.prn[1] / sinel) * abs(rtk.tt)


def uddcb_ppp(rtk):
    """
    Temporal update of L5-receiver-DCB parameters.

    :param rtk_t rtk: RTK control struct
    """
    i = ID(rtk.opt)
    trace(3, "uddcb_ppp:\n")
    if rtk.x[i] == 0.0:
        initx(rtk, 1e-6, VAR_DCB, i)


def udbias_ppp(rtk, obs, n, nav):
    """
    Temporal update of phase biases.

    :param rtk_t rtk: RTK control struct
    :param list obs: observation data records
    :param int n: number of items
    :param nav_t nav: navigation data
    """
    opt = rtk.opt
    dantr = [0.0] * NFREQ
    dants = [0.0] * NFREQ
    bias = [0.0] * MAXOBS
    slip = [0] * MAXOBS
    clk_jump = 0
    trace(3, "udbias  : n=%d\n" % n)
    if opt.posopt[5]:
        clk_jump = 1 if ROUND(time2gpst(obs[0].time)[0] * 10) % 864000 == 0 else 0
    for i in range(MAXSAT):
        for j in range(opt.nf):
            rtk.ssat[i].slip[j] = 0
    detslp_ll(rtk, obs, n)
    detslp_gf(rtk, obs, n, nav)
    detslp_mw(rtk, obs, n, nav)
    for f in range(NF(opt)):
        offset = 0.0
        for i in range(MAXSAT):
            rtk.ssat[i].outc[f] = (rtk.ssat[i].outc[f] + 1) & 0xFFFFFFFF
            if (
                rtk.ssat[i].outc[f] > (opt.maxout & 0xFFFFFFFF)
                or opt.modear == ARMODE_INST
                or clk_jump
            ):
                initx(rtk, 0.0, 0.0, IB(i + 1, f, opt))
        k = 0
        for i in range(min(n, MAXOBS)):
            sat = obs[i].sat
            j = IB(sat, f, opt)
            L, P, Lc, Pc = corr_meas(
                obs[i], nav, rtk.ssat[sat - 1].azel, opt, dantr, dants, 0.0
            )
            bias[i] = 0.0
            if opt.ionoopt == IONOOPT_IFLC:
                bias[i] = Lc - Pc
                f2 = seliflc(opt.nf, rtk.ssat[sat - 1].sys)
                slip[i] = (
                    1
                    if (rtk.ssat[sat - 1].slip[0] or rtk.ssat[sat - 1].slip[f2])
                    else 0
                )
            elif L[f] != 0.0 and P[f] != 0.0:
                freq1 = sat2freq(sat, obs[i].code[0], nav)
                freq2 = sat2freq(sat, obs[i].code[f], nav)
                slip[i] = rtk.ssat[sat - 1].slip[f]
                if (
                    f == 0
                    or obs[i].P[0] == 0.0
                    or obs[i].P[f] == 0.0
                    or freq1 == 0.0
                    or freq2 == 0.0
                ):
                    ion = 0
                else:
                    ion = (obs[i].P[0] - obs[i].P[f]) / (1.0 - SQR(freq1 / freq2))
                bias[i] = L[f] - P[f] + 2.0 * ion * SQR(freq1 / freq2)
            if rtk.x[j] == 0.0 or slip[i] or bias[i] == 0.0:
                continue
            offset += bias[i] - rtk.x[j]
            k += 1
        if k >= 2 and abs(offset / k) > 0.0005 * CLIGHT:
            for i in range(MAXSAT):
                j = IB(i + 1, f, opt)
                if rtk.x[j] != 0.0:
                    rtk.x[j] += offset / k
            trace(
                2,
                "phase-code jump corrected: %s n=%2d dt=%12.9fs\n"
                % (time2str(rtk.sol.time, 0), k, offset / k / CLIGHT),
            )
        for i in range(min(n, MAXOBS)):
            sat = obs[i].sat
            j = IB(sat, f, opt)
            rtk.P[j + j * rtk.nx] += SQR(opt.prn[0]) * abs(rtk.tt)
            if bias[i] == 0.0 or (rtk.x[j] != 0.0 and not slip[i]):
                continue
            initx(rtk, bias[i], VAR_BIAS, IB(sat, f, opt))
            trace(3, "init bias: sat=%d frq=%d\n" % (sat, f))
            for kk in range(MAXSAT):
                rtk.ambc[sat - 1].flags[kk] = 0
            trace(3, "udbias_ppp: sat=%2d bias=%.3f\n" % (sat, bias[i]))


def udstate_ppp(rtk, obs, n, nav):
    """
    Temporal update of states.

    :param rtk_t rtk: RTK control struct
    :param list obs: observation data records
    :param int n: number of items
    :param nav_t nav: navigation data
    """
    trace(3, "udstate_ppp: n=%d\n" % n)
    udpos_ppp(rtk)
    udclk_ppp(rtk)
    if rtk.opt.tropopt in (TROPOPT_EST, TROPOPT_ESTG):
        udtrop_ppp(rtk)
    if rtk.opt.ionoopt == IONOOPT_EST:
        udiono_ppp(rtk, obs, n, nav)
    if rtk.opt.nf >= 3:
        uddcb_ppp(rtk)
    udbias_ppp(rtk, obs, n, nav)


def satantpcv(rs, rr, pcv, dant):
    """
    Satellite antenna phase center variation.

    :param list rs: satellite positions and velocities (ECEF) (m, m/s)
    :param list rr: receiver position (ECEF) (m)
    :param pcv_t pcv: antenna parameters
    :param list dant: antenna phase center corrections (m)
    """
    ru = [rr[i] - rs[i] for i in range(3)]
    rz = [-rs[i] for i in range(3)]
    eu, ez = [0.0] * 3, [0.0] * 3
    if not normv3(ru, eu) or not normv3(rz, ez):
        return
    cosa = dot3(eu, ez)
    cosa = -1.0 if cosa < -1.0 else (1.0 if cosa > 1.0 else cosa)
    nadir = math.acos(cosa)
    antmodel_s(pcv, nadir, dant)


def trop_model_prec(time, pos, azel, x, dtdx):
    """
    Precise tropospheric model.

    :param gtime_t time: time
    :param list pos: geodetic position {lat,lon,h} (rad,m)
    :param list azel: azimuth/elevation angle {az,el} (rad)
    :param list x: zenith delay and gradients
    :param list dtdx: partial derivatives output
    :return: (delay (m), variance (m^2))
    :rtype: tuple
    """
    zazel = [0.0, PI / 2.0]
    zhd = tropmodel(time, pos, zazel, 0.0)
    m_h, m_w = tropmapf(time, pos, azel)
    if azel[1] > 0.0:
        cotz = 1.0 / math.tan(azel[1])
        grad_n = m_w * cotz * math.cos(azel[0])
        grad_e = m_w * cotz * math.sin(azel[0])
        m_w += grad_n * x[1] + grad_e * x[2]
        dtdx[1] = grad_n * (x[0] - zhd)
        dtdx[2] = grad_e * (x[0] - zhd)
    dtdx[0] = m_w
    return m_h * zhd + m_w * (x[0] - zhd), SQR(0.01)


def model_trop(time, pos, azel, opt, x, dtdx, nav):  # pylint: disable=unused-argument
    """
    Tropospheric model.

    :param gtime_t time: time
    :param list pos: geodetic position {lat,lon,h} (rad,m)
    :param list azel: azimuth/elevation angle {az,el} (rad)
    :param prcopt_t opt: processing options
    :param numpy.ndarray x: states
    :param list dtdx: partial derivatives output
    :param nav_t nav: navigation data
    :return: (status (1: ok, 0: error), delay (m), variance (m^2))
    :rtype: tuple
    """
    if opt.tropopt == TROPOPT_SAAS:
        return 1, tropmodel(time, pos, azel, REL_HUMI), SQR(ERR_SAAS)
    if opt.tropopt == TROPOPT_SBAS:
        from pyrtklib.rtklib.sbas import (
            sbstropcorr,
        )

        var = [0.0]
        d = sbstropcorr(time, pos, azel, var)
        return 1, d, var[0]
    if opt.tropopt in (TROPOPT_EST, TROPOPT_ESTG):
        trp = [0.0] * 3
        nn = 1 if opt.tropopt == TROPOPT_EST else 3
        it = IT(opt)
        for k in range(nn):
            trp[k] = x[it + k]
        d, var = trop_model_prec(time, pos, azel, trp, dtdx)
        return 1, d, var
    return 0, 0.0, 0.0


def model_iono(time, pos, azel, opt, sat, x, nav):
    """
    Ionospheric model.

    :param gtime_t time: time
    :param list pos: geodetic position {lat,lon,h} (rad,m)
    :param list azel: azimuth/elevation angle {az,el} (rad)
    :param prcopt_t opt: processing options
    :param int sat: satellite number
    :param numpy.ndarray x: states
    :param nav_t nav: navigation data
    :return: (status (1: ok, 0: error), delay (m), variance (m^2))
    :rtype: tuple
    """
    if opt.ionoopt == IONOOPT_SBAS:
        from pyrtklib.rtklib.sbas import (
            sbsioncorr,
        )

        d, v = [0.0], [0.0]
        s = sbsioncorr(time, nav, pos, azel, d, v)
        return s, d[0], v[0]
    if opt.ionoopt == IONOOPT_TEC:
        from pyrtklib.rtklib.ionex import (
            iontec,
        )

        d, v = [0.0], [0.0]
        s = iontec(time, nav, pos, azel, 1, d, v)
        return s, d[0], v[0]
    if opt.ionoopt == IONOOPT_BRDC:
        dion = ionmodel(time, nav.ion_gps, pos, azel)
        return 1, dion, SQR(dion * ERR_BRDCI)
    if opt.ionoopt == IONOOPT_EST:
        return 1, x[II(sat, opt)] * ionmapf(pos, azel), 0.0
    if opt.ionoopt == IONOOPT_IFLC:
        return 1, 0.0, 0.0
    return 0, 0.0, 0.0


def ppp_res(post, obs, n, rs, dts, var_rs, svh, dr, exc, nav, x, rtk, v, H, R, azel):
    """
    Phase and code residuals.

    :param int post: 0: before the measurement update, otherwise the iteration number
        after it
    :param list obs: observation data records
    :param int n: number of items
    :param list rs: satellite positions and velocities (ECEF) (m, m/s)
    :param list dts: satellite clock bias and drift {bias,drift} (s, s/s)
    :param list var_rs: satellite position and clock variances (m^2)
    :param list svh: satellite health flags
    :param list dr: displacement or difference vector (m)
    :param list exc: excluded satellite flags
    :param nav_t nav: navigation data
    :param numpy.ndarray x: states
    :param rtk_t rtk: RTK control struct
    :param v: residuals (m), output
    :type v: numpy.ndarray or None
    :param H: design matrix (transposed, column-major)
    :type H: numpy.ndarray or None
    :param R: measurement error covariance matrix
    :type R: numpy.ndarray or None
    :param list azel: azimuth/elevation angle {az,el} (rad)
    :return: number of residuals if post is 0, otherwise status (1: ok, 0: a satellite
        was rejected)
    :rtype: int
    """
    opt = rtk.opt
    nx = rtk.nx
    var = []
    dtdx = [0.0] * 3
    dantr = [0.0] * NFREQ
    dants = [0.0] * NFREQ
    ve = []
    obsi = []
    frqi = []
    nv = 0
    stat = 1
    dtrp = dion = vart = vari = 0.0
    tstr = time2str(obs[0].time, 2)
    for i in range(MAXSAT):
        for j in range(opt.nf):
            rtk.ssat[i].vsat[j] = 0
    rr = [x[i] + dr[i] for i in range(3)]
    pos = ecef2pos(rr)
    nfo = NF(opt)
    for i in range(min(n, MAXOBS)):
        sat = obs[i].sat
        e = [0.0] * 3
        rsi = rs[i * 6 : i * 6 + 6]
        ae = [0.0, 0.0]
        r = geodist(rsi, rr, e)
        if r <= 0.0 or satazel(pos, e, ae) < opt.elmin:
            azel[i * 2 : i * 2 + 2] = ae
            exc[i] = 1
            continue
        azel[i * 2 : i * 2 + 2] = ae
        sys = satsys(sat)[0]
        if (
            not sys
            or not rtk.ssat[sat - 1].vs
            or satexclude(sat, var_rs[i], svh[i], opt)
            or exc[i]
        ):
            exc[i] = 1
            continue
        st1, dtrp, vart = model_trop(obs[i].time, pos, ae, opt, x, dtdx, nav)
        if not st1:
            continue
        st2, dion, vari = model_iono(obs[i].time, pos, ae, opt, sat, x, nav)
        if not st2:
            continue
        if opt.posopt[0]:
            satantpcv(rsi, rr, nav.pcvs[sat - 1], dants)
        antmodel(opt.pcvr[0], opt.antdel[0], ae, opt.posopt[1], dantr)
        stp, phw = model_phw(
            rtk.sol.time,
            sat,
            nav.pcvs[sat - 1].type,
            2 if opt.posopt[2] else 0,
            rsi,
            rr,
            rtk.ssat[sat - 1].phw,
        )
        rtk.ssat[sat - 1].phw = phw
        if not stp:
            continue
        L, P, Lc, Pc = corr_meas(
            obs[i], nav, ae, opt, dantr, dants, rtk.ssat[sat - 1].phw
        )
        for j in range(2 * nfo):
            C = 0.0
            dcb = bias = 0.0
            code = j % 2
            frq = j // 2
            if opt.ionoopt == IONOOPT_IFLC:
                y = Lc if code == 0 else Pc
                if y == 0.0:
                    continue
            else:
                y = L[frq] if code == 0 else P[frq]
                if y == 0.0:
                    continue
                freq = sat2freq(sat, obs[i].code[frq], nav)
                if freq == 0.0:
                    continue
                C = SQR(FREQL1 / freq) * (-1.0 if code == 0 else 1.0)
            if H is not None:
                H[nx * nv : nx * nv + nx] = 0.0
                for k in range(3):
                    H[k + nx * nv] = -e[k]
            if sys == SYS_GLO:
                k = 1
            elif sys == SYS_GAL:
                k = 2
            elif sys == SYS_CMP:
                k = 3
            elif sys == SYS_IRN:
                k = 4
            else:
                k = 0
            cdtr = x[IC(k, opt)]
            if H is not None:
                H[IC(k, opt) + nx * nv] = 1.0
                if opt.tropopt in (TROPOPT_EST, TROPOPT_ESTG):
                    for k in range(3 if opt.tropopt >= TROPOPT_ESTG else 1):
                        H[IT(opt) + k + nx * nv] = dtdx[k]
            if opt.ionoopt == IONOOPT_EST:
                if rtk.x[II(sat, opt)] == 0.0:
                    continue
                if H is not None:
                    H[II(sat, opt) + nx * nv] = C * ionmapf(pos, ae)
            if frq == 2 and code == 1:
                dcb += rtk.x[ID(opt)]
                if H is not None:
                    H[ID(opt) + nx * nv] = 1.0
            if code == 0:
                bias = x[IB(sat, frq, opt)]
                if bias == 0.0:
                    continue
                if H is not None:
                    H[IB(sat, frq, opt) + nx * nv] = 1.0
            res = y - (r + cdtr - CLIGHT * dts[i * 2] + dtrp + C * dion + dcb + bias)
            if v is not None:
                v[nv] = res
            if code == 0:
                rtk.ssat[sat - 1].resc[frq] = res
            else:
                rtk.ssat[sat - 1].resp[frq] = res
            vv = varerr(
                sat, sys, ae[1], rtk.ssat[sat - 1].snr_rover[frq], j, opt, obs[i]
            )
            vv += vart + SQR(C) * vari + var_rs[i]
            if sys == SYS_GLO and code == 1:
                vv += VAR_GLO_IFB
            if len(var) > nv:
                var[nv] = vv
            else:
                var.append(vv)
            trace(
                3,
                "%s post=%2d sat=%2d %s%d res=%9.4f sig=%9.4f el=%4.1f\n"
                % (
                    tstr,
                    post,
                    sat,
                    "P" if code else "L",
                    frq + 1,
                    res,
                    math.sqrt(vv),
                    ae[1] * R2D,
                ),
            )
            maxinno = (1000 if post == -1 else 1) * opt.maxinno[code]
            if post <= 0 < opt.maxinno[code] and abs(res) > maxinno:
                trace(
                    2,
                    "outlier (%d) rejected %s sat=%2d %s%d res=%9.4f el=%4.1f\n"
                    % (
                        post,
                        tstr,
                        sat,
                        "P" if code else "L",
                        frq + 1,
                        res,
                        ae[1] * R2D,
                    ),
                )
                exc[i] = 1
                rtk.ssat[sat - 1].rejc[frq] += 1
                continue
            if post > 0 and abs(res) > math.sqrt(vv) * THRES_REJECT:
                obsi.append(i)
                frqi.append(j)
                ve.append(res)
            if code == 0:
                rtk.ssat[sat - 1].vsat[frq] = 1
            nv += 1
    if post > 0 and ve:
        vmax = ve[0]
        maxobs = obsi[0]
        maxfrq = frqi[0]
        for j in range(1, len(ve)):
            if abs(vmax) >= abs(ve[j]):
                continue
            vmax, maxobs, maxfrq = ve[j], obsi[j], frqi[j]
        sat = obs[maxobs].sat
        trace(
            2,
            "outlier (%d) rejected %s sat=%2d %s%d res=%9.4f el=%4.1f\n"
            % (
                post,
                tstr,
                sat,
                "P" if maxfrq % 2 else "L",
                maxfrq // 2 + 1,
                vmax,
                azel[1 + maxobs * 2] * R2D,
            ),
        )
        exc[maxobs] = 1
        rtk.ssat[sat - 1].rejc[maxfrq % 2] += 1
        stat = 0
    if R is not None:
        R[: nv * nv] = 0.0
        for i in range(nv):
            R[i + i * nv] = var[i]
    return stat if post > 0 else nv


def pppnx(opt):
    """
    Number of estimated states for PPP.

    :param prcopt_t opt: processing options
    :return: number of states
    :rtype: int
    """
    return NX(opt)


def update_stat(rtk, obs, n, stat):
    """
    Update solution status.

    :param rtk_t rtk: RTK control struct
    :param list obs: observation data records
    :param int n: number of items
    :param int stat: status
    """
    opt = rtk.opt
    rtk.sol.ns = 0
    for i in range(min(n, MAXOBS)):
        for j in range(opt.nf):
            ss = rtk.ssat[obs[i].sat - 1]
            if not ss.vsat[j]:
                continue
            ss.lock[j] += 1
            ss.outc[j] = 0
            if j == 0:
                rtk.sol.ns += 1
    rtk.sol.stat = SOLQ_NONE if rtk.sol.ns < MIN_NSAT_SOL else stat
    if rtk.sol.stat == SOLQ_FIX:
        for i in range(3):
            rtk.sol.rr[i] = float(rtk.xa[i])
            rtk.sol.qr[i] = f32(rtk.Pa[i + i * rtk.na])
        rtk.sol.qr[3] = f32(rtk.Pa[1])
        rtk.sol.qr[4] = f32(rtk.Pa[1 + 2 * rtk.na])
        rtk.sol.qr[5] = f32(rtk.Pa[2])
    else:
        for i in range(3):
            rtk.sol.rr[i] = float(rtk.x[i])
            rtk.sol.qr[i] = f32(rtk.P[i + i * rtk.nx])
        rtk.sol.qr[3] = f32(rtk.P[1])
        rtk.sol.qr[4] = f32(rtk.P[2 + rtk.nx])
        rtk.sol.qr[5] = f32(rtk.P[2])
        if opt.dynamics:
            for i in range(3, 6):
                rtk.sol.rr[i] = float(rtk.x[i])
                rtk.sol.qv[i - 3] = f32(rtk.P[i + i * rtk.nx])
            rtk.sol.qv[3] = f32(rtk.P[4 + 3 * rtk.nx])
            rtk.sol.qv[4] = f32(rtk.P[5 + 4 * rtk.nx])
            rtk.sol.qv[5] = f32(rtk.P[5 + 3 * rtk.nx])
    rtk.sol.dtr[0] = rtk.x[IC(0, opt)] / CLIGHT
    rtk.sol.dtr[1] = (rtk.x[IC(1, opt)] - rtk.x[IC(0, opt)]) / CLIGHT
    rtk.sol.dtr[2] = (rtk.x[IC(2, opt)] - rtk.x[IC(0, opt)]) / CLIGHT
    rtk.sol.dtr[3] = (rtk.x[IC(3, opt)] - rtk.x[IC(0, opt)]) / CLIGHT
    for i in range(min(n, MAXOBS)):
        for j in range(opt.nf):
            rtk.ssat[obs[i].sat - 1].snr_rover[j] = obs[i].SNR[j]
            rtk.ssat[obs[i].sat - 1].snr_base[j] = 0
    for i in range(MAXSAT):
        for j in range(opt.nf):
            if rtk.ssat[i].slip[j] & (LLI_SLIP | LLI_HALFC):
                rtk.ssat[i].slipc[j] += 1
            if rtk.ssat[i].fix[j] == 2 and stat != SOLQ_FIX:
                rtk.ssat[i].fix[j] = 1


def test_hold_amb(rtk):
    """
    Test hold ambiguity.

    :param rtk_t rtk: RTK control struct
    :return: 1 if the ambiguities can be held, otherwise 0
    :rtype: int
    """
    stat = 0
    if rtk.opt.modear != ARMODE_FIXHOLD:
        return 0
    for i in range(MAXSAT):
        if rtk.ssat[i].fix[0] != 2 and rtk.ssat[i].fix[1] != 2:
            continue
        for j in range(MAXSAT):
            if rtk.ssat[j].fix[0] != 2 and rtk.ssat[j].fix[1] != 2:
                continue
            if not rtk.ambc[j].flags[i] or not rtk.ambc[i].flags[j]:
                stat = 1
            rtk.ambc[j].flags[i] = rtk.ambc[i].flags[j] = 1
    if stat:
        rtk.nfix = 0
        return 0
    rtk.nfix += 1
    return 1 if rtk.nfix >= rtk.opt.minfix else 0


def ppp_ar(rtk, obs, n, exc, nav, azel, x, P):  # pylint: disable=unused-argument
    """
    Ambiguity resolution in PPP (not implemented in RTKLIB 2.5.1).

    :param rtk_t rtk: RTK control struct
    :param list obs: observation data records
    :param int n: number of items
    :param list exc: excluded satellite flags
    :param nav_t nav: navigation data
    :param list azel: azimuth/elevation angle {az,el} (rad)
    :param numpy.ndarray x: states
    :param numpy.ndarray P: covariance matrix
    :return: always 0
    :rtype: int
    """
    return 0


def pppos(rtk, obs, n, nav):
    """
    Precise point positioning for one epoch.

    :param rtk_t rtk: RTK control struct
    :param list obs: observation data records
    :param int n: number of items
    :param nav_t nav: navigation data
    """
    from pyrtklib.rtklib.tides import (
        tidedisp,
    )

    opt = rtk.opt
    dr = [0.0] * 3
    svh = [0] * max(n, 1)
    exc = [0] * MAXOBS
    stat = SOLQ_SINGLE
    tstr = time2str(obs[0].time, 2)
    trace(3, "pppos   : time=%s nx=%d n=%d\n" % (tstr, rtk.nx, n))
    rs = [0.0] * (6 * n)
    dts = [0.0] * (2 * n)
    var = [0.0] * n
    azel = [0.0] * (2 * n)
    for i in range(MAXSAT):
        for j in range(opt.nf):
            rtk.ssat[i].fix[j] = 0
    for i in range(min(n, MAXOBS)):
        for j in range(opt.nf):
            rtk.ssat[obs[i].sat - 1].snr_rover[j] = obs[i].SNR[j]
            rtk.ssat[obs[i].sat - 1].snr_base[j] = 0
    udstate_ppp(rtk, obs, n, nav)
    satposs(obs[0].time, obs, n, nav, opt.sateph, rs, dts, var, svh)
    if opt.posopt[3]:
        testeclipse(obs, n, nav, rs)
    if opt.tidecorr:
        tidedisp(
            gpst2utc(obs[0].time), rtk.x[0:3], opt.tidecorr, nav.erp, opt.odisp[0], dr
        )
    nvmax = n * opt.nf * 2 + MAXSAT + 3
    nx = rtk.nx
    v = np.zeros(nvmax)
    H = np.zeros(nx * nvmax)
    R = np.zeros(nvmax * nvmax)
    xp = rtk.x.copy()
    Pp = np.zeros(nx * nx)
    i = 0
    while i < MAX_ITER:
        xp[:] = rtk.x
        Pp[:] = rtk.P
        nv = ppp_res(
            -1 if i == 0 else 0,
            obs,
            n,
            rs,
            dts,
            var,
            svh,
            dr,
            exc,
            nav,
            xp,
            rtk,
            v,
            H,
            R,
            azel,
        )
        if not nv:
            trace(2, "%s ppp (%d) no valid obs data\n" % (tstr, i + 1))
            break
        info = kfilter(xp, Pp, H, v, R[: nv * nv], nx, nv)
        if info:
            trace(2, "%s ppp (%d) filter error info=%d\n" % (tstr, i + 1, info))
            break
        if ppp_res(
            i + 1,
            obs,
            n,
            rs,
            dts,
            var,
            svh,
            dr,
            exc,
            nav,
            xp,
            rtk,
            None,
            None,
            None,
            azel,
        ):
            rtk.x[:] = xp
            rtk.P[:] = Pp
            stat = SOLQ_PPP
            break
        i += 1
    if i >= MAX_ITER:
        trace(2, "%s ppp (%d) iteration overflows\n" % (tstr, i))
    if stat == SOLQ_PPP:
        if ppp_ar(rtk, obs, n, exc, nav, azel, xp, Pp) and ppp_res(
            9, obs, n, rs, dts, var, svh, dr, exc, nav, xp, rtk, None, None, None, azel
        ):
            rtk.xa[:] = xp
            rtk.Pa[:] = Pp
            std = [math.sqrt(Pp[k + k * nx]) for k in range(3)]
            if norm(std, 3) < MAX_STD_FIX:
                stat = SOLQ_FIX
        else:
            rtk.nfix = 0
        update_stat(rtk, obs, n, stat)
        if stat == SOLQ_FIX and test_hold_amb(rtk):
            rtk.x[:] = xp
            rtk.P[:] = Pp
            trace(2, "%s hold ambiguity\n" % tstr)
            rtk.nfix = 0
