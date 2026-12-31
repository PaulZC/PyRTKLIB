"""
ephemeris.py

Python port of ephemeris.c (rtklibexplorer RTKLIB 2.5.1): satellite
position and clock from broadcast ephemerides (GPS, Galileo, QZSS, BeiDou,
NavIC, GLONASS, SBAS).

Precise ephemeris (EPHOPT_PREC, via preceph.py), SBAS and SSR corrections
are included. SSR corrections are only available once RTCM 3 SSR decoding
(rtcm3.py) is ported.

Copyright (C) 2010-2020 T.Takasu, rtklibexplorer contributors (BSD-2-Clause).
Python port for PyRTKLIB.
"""

import math

from pyrtklib.rtklib.rtklib_h import *  # pylint: disable=wildcard-import,unused-wildcard-import
from pyrtklib.rtklib.rtkcmn import (
    SQR,
    cross3,
    dot3,
    norm,
    normv3,
    satsys,
    satsys_,
    timeadd,
    timediff,
    time2str,
    trace,
)

RE_GLO = 6378136.0
MU_GPS = 3.9860050e14
MU_GLO = 3.9860044e14
MU_GAL = 3.986004418e14
MU_CMP = 3.986004418e14
J2_GLO = 1.0826257e-3
OMGE_GLO = 7.292115e-5
OMGE_GAL = 7.2921151467e-5
OMGE_CMP = 7.292115e-5
SIN_5 = -0.0871557427476582
COS_5 = 0.9961946980917456
ERREPH_GLO = 5.0
TSTEP = 60.0
RTOL_KEPLER = 1e-13
STD_BRDCCLK = 30.0
STD_GAL_NAPA = 500.0
MAX_ITER_KEPLER = 30
DEFURASSR = 0.15
MAXECORSSR = 10.0
MAXCCORSSR = 1e-6 * CLIGHT
MAXAGESSR = 90.0
MAXAGESSR_HRCLK = 10.0

# GPS,GLO,GAL,QZS,BDS,IRN,SBS
eph_sel = [0, 0, 0, 0, 0, 0, 0]

_URA_VALUE = [
    2.4,
    3.4,
    4.85,
    6.85,
    9.65,
    13.65,
    24.0,
    48.0,
    96.0,
    192.0,
    384.0,
    768.0,
    1536.0,
    3072.0,
    6144.0,
]


def var_uraeph(sys: int, ura: int) -> float:
    """
    Variance by URA ephemeris.

    :param int sys: satellite system (``SYS_???``)
    :param int ura: user range accuracy index
    :return: variance (m^2)
    :rtype: float
    """
    if sys == SYS_GAL:
        if ura <= 49:
            return SQR(ura * 0.01)
        if ura <= 74:
            return SQR(0.5 + (ura - 50) * 0.02)
        if ura <= 99:
            return SQR(1.0 + (ura - 75) * 0.04)
        if ura <= 125:
            return SQR(2.0 + (ura - 100) * 0.16)
        return SQR(STD_GAL_NAPA)
    return SQR(6144.0) if ura < 0 or ura > 14 else SQR(_URA_VALUE[ura])


def eph2clk(time: gtime_t, eph: eph_t) -> float:
    """
    Broadcast ephemeris to satellite clock bias (s).

    :param gtime_t time: time by satellite clock (GPST)
    :param eph_t eph: broadcast ephemeris
    :return: satellite clock bias (s) without relativity correction
    :rtype: float
    """
    t = ts = timediff(time, eph.toc)
    for _ in range(2):
        t = ts - (eph.f0 + eph.f1 * t + eph.f2 * t * t)
    return eph.f0 + eph.f1 * t + eph.f2 * t * t


def eph2pos(time: gtime_t, eph: eph_t, rs, dts, var, k: int = 0):
    """
    Broadcast ephemeris to satellite position and clock bias.

    The outputs are rs[k:k+3], dts[0] and var[0].

    :param gtime_t time: time (GPST)
    :param eph_t eph: broadcast ephemeris
    :param list rs: satellite position (ECEF) (m), output from index k
    :param list dts: satellite clock bias (s), output, as a one-element list
    :param list var: variance (m^2), output, as a one-element list
    :param int k: start index in rs
    """
    if eph.A <= 0.0:
        rs[k] = rs[k + 1] = rs[k + 2] = dts[0] = var[0] = 0.0
        return
    tk = timediff(time, eph.toe)
    sys, prn = satsys(eph.sat)
    if sys == SYS_GAL:
        mu, omge = MU_GAL, OMGE_GAL
    elif sys == SYS_CMP:
        mu, omge = MU_CMP, OMGE_CMP
    else:
        mu, omge = MU_GPS, OMGE
    M = eph.M0 + (math.sqrt(mu / (eph.A * eph.A * eph.A)) + eph.deln) * tk

    E = M
    Ek = 0.0
    n = 0
    e = eph.e
    while abs(E - Ek) > RTOL_KEPLER and n < MAX_ITER_KEPLER:
        Ek = E
        E -= (E - e * math.sin(E) - M) / (1.0 - e * math.cos(E))
        n += 1
    if n >= MAX_ITER_KEPLER:
        trace(2, f"eph2pos: kepler iteration overflow sat={eph.sat:2d}\n")
    sinE = math.sin(E)
    cosE = math.cos(E)

    u = math.atan2(math.sqrt(1.0 - e * e) * sinE, cosE - e) + eph.omg
    r = eph.A * (1.0 - e * cosE)
    i = eph.i0 + eph.idot * tk
    sin2u = math.sin(2.0 * u)
    cos2u = math.cos(2.0 * u)
    u += eph.cus * sin2u + eph.cuc * cos2u
    r += eph.crs * sin2u + eph.crc * cos2u
    i += eph.cis * sin2u + eph.cic * cos2u
    x = r * math.cos(u)
    y = r * math.sin(u)
    cosi = math.cos(i)

    if sys == SYS_CMP and (prn <= 5 or prn >= 59):  # beidou geo
        O = eph.OMG0 + eph.OMGd * tk - omge * eph.toes
        sinO = math.sin(O)
        cosO = math.cos(O)
        xg = x * cosO - y * cosi * sinO
        yg = x * sinO + y * cosi * cosO
        zg = y * math.sin(i)
        sino = math.sin(omge * tk)
        coso = math.cos(omge * tk)
        rs[k] = xg * coso + yg * sino * COS_5 + zg * sino * SIN_5
        rs[k + 1] = -xg * sino + yg * coso * COS_5 + zg * coso * SIN_5
        rs[k + 2] = -yg * SIN_5 + zg * COS_5
    else:
        O = eph.OMG0 + (eph.OMGd - omge) * tk - omge * eph.toes
        sinO = math.sin(O)
        cosO = math.cos(O)
        rs[k] = x * cosO - y * cosi * sinO
        rs[k + 1] = x * sinO + y * cosi * cosO
        rs[k + 2] = y * math.sin(i)
    tk = timediff(time, eph.toc)
    d = eph.f0 + eph.f1 * tk + eph.f2 * tk * tk
    # relativity correction
    d -= 2.0 * math.sqrt(mu * eph.A) * e * sinE / SQR(CLIGHT)
    dts[0] = d
    var[0] = var_uraeph(sys, eph.sva)


def _deq(x, acc):
    r2 = dot3(x, x)
    r3 = r2 * math.sqrt(r2)
    omg2 = SQR(OMGE_GLO)
    if r2 <= 0.0:
        return [0.0] * 6
    a = 1.5 * J2_GLO * MU_GLO * SQR(RE_GLO) / r2 / r3
    b = 5.0 * x[2] * x[2] / r2
    c = -MU_GLO / r3 - a * (1.0 - b)
    return [
        x[3],
        x[4],
        x[5],
        (c + omg2) * x[0] + 2.0 * OMGE_GLO * x[4] + acc[0],
        (c + omg2) * x[1] - 2.0 * OMGE_GLO * x[3] + acc[1],
        (c - 2.0 * a) * x[2] + acc[2],
    ]


def _glorbit(t: float, x, acc):
    k1 = _deq(x, acc)
    w = [x[i] + k1[i] * t / 2.0 for i in range(6)]
    k2 = _deq(w, acc)
    w = [x[i] + k2[i] * t / 2.0 for i in range(6)]
    k3 = _deq(w, acc)
    w = [x[i] + k3[i] * t for i in range(6)]
    k4 = _deq(w, acc)
    for i in range(6):
        x[i] += (k1[i] + 2.0 * k2[i] + 2.0 * k3[i] + k4[i]) * t / 6.0


def geph2clk(time: gtime_t, geph: geph_t) -> float:
    """
    GLONASS ephemeris to satellite clock bias (s).

    :param gtime_t time: time by satellite clock (GPST)
    :param geph_t geph: GLONASS ephemeris
    :return: satellite clock bias (s)
    :rtype: float
    """
    t = ts = timediff(time, geph.toe)
    for _ in range(2):
        t = ts - (-geph.taun + geph.gamn * t)
    return -geph.taun + geph.gamn * t


def geph2pos(time: gtime_t, geph: geph_t, rs, dts, var, k: int = 0):
    """
    GLONASS ephemeris to satellite position and clock bias.

    :param gtime_t time: time (GPST)
    :param geph_t geph: GLONASS ephemeris
    :param list rs: satellite position {x,y,z} (ECEF) (m), output
    :param list dts: satellite clock bias (s), output
    :param list var: satellite position and clock variance (m^2), output
    :param int k: start index in rs
    """
    t = timediff(time, geph.toe)
    dts[0] = -geph.taun + geph.gamn * t
    x = list(geph.pos) + list(geph.vel)
    tt = -TSTEP if t < 0.0 else TSTEP
    while abs(t) > 1e-9:
        if abs(t) < TSTEP:
            tt = t
        _glorbit(tt, x, geph.acc)
        t -= tt
    rs[k] = x[0]
    rs[k + 1] = x[1]
    rs[k + 2] = x[2]
    var[0] = SQR(ERREPH_GLO)


def seph2clk(time: gtime_t, seph: seph_t) -> float:
    """
    SBAS ephemeris to satellite clock bias (s).

    :param gtime_t time: time by satellite clock (GPST)
    :param seph_t seph: SBAS ephemeris
    :return: satellite clock bias (s)
    :rtype: float
    """
    ts = timediff(time, seph.t0)
    t = ts
    for _ in range(2):
        t = ts - (seph.af0 + seph.af1 * t)
    return seph.af0 + seph.af1 * t


def seph2pos(time: gtime_t, seph: seph_t, rs, dts, var, k: int = 0):
    """
    SBAS ephemeris to satellite position and clock bias.

    :param gtime_t time: time (GPST)
    :param seph_t seph: SBAS ephemeris
    :param list rs: satellite position {x,y,z} (ECEF) (m), output
    :param list dts: satellite clock bias (s), output
    :param list var: satellite position and clock variance (m^2), output
    :param int k: start index in rs
    """
    t = timediff(time, seph.t0)
    for i in range(3):
        rs[k + i] = seph.pos[i] + seph.vel[i] * t + seph.acc[i] * t * t / 2.0
    dts[0] = seph.af0 + seph.af1 * t
    var[0] = var_uraeph(SYS_SBS, seph.sva)


def seleph(time: gtime_t, sat: int, iode: int, nav):
    """
    Select the broadcast ephemeris of a satellite.

    :param gtime_t time: time
    :param int sat: satellite number
    :param int iode: issue of data ephemeris (-1: select the closest in time)
    :param nav_t nav: navigation data
    :return: ephemeris, or None if there is none
    :rtype: eph_t or None
    """
    sys = satsys_(sat)
    if sys == SYS_GPS:
        tmax = MAXDTOE + 1.0
    elif sys == SYS_GAL:
        tmax = MAXDTOE_GAL
    elif sys == SYS_QZS:
        tmax = MAXDTOE_QZS + 1.0
    elif sys == SYS_CMP:
        tmax = MAXDTOE_CMP + 1.0
    elif sys == SYS_IRN:
        tmax = MAXDTOE_IRN + 1.0
    else:
        tmax = MAXDTOE + 1.0
    tmin = tmax + 1.0
    j = -1
    ephs = nav.eph
    for i in range(nav.n):
        ei = ephs[i]
        if ei.sat != sat:
            continue
        if iode >= 0 and ei.iode != iode:
            continue
        if sys == SYS_GAL:
            sel = getseleph(SYS_GAL)
            if sel == 1 and not ei.code & (1 << 9):
                continue
            if sel == 2 and not ei.code & (1 << 8):
                continue
            if timediff(ei.toe, time) >= 0.0:
                continue
        t = abs(timediff(ei.toe, time))
        if t > tmax:
            continue
        if iode >= 0:
            return ei
        if t <= tmin:
            j = i
            tmin = t
    if iode >= 0 or j < 0:
        trace(
            2,
            f"no broadcast ephemeris: {time2str(time, 0)} sat={sat:2d} iode={iode:3d}\n",
        )
        return None
    return ephs[j]


def selgeph(time: gtime_t, sat: int, iode: int, nav):
    """
    Select GLONASS ephemeris.

    :param gtime_t time: time
    :param int sat: satellite number
    :param int iode: issue of data ephemeris (-1: select the closest in time)
    :param nav_t nav: navigation data
    :return: ephemeris, or None if there is none
    :rtype: geph_t or None
    """
    tmax = MAXDTOE_GLO
    tmin = tmax + 1.0
    j = -1
    for i in range(nav.ng):
        g = nav.geph[i]
        if g.sat != sat:
            continue
        if iode >= 0 and g.iode != iode:
            continue
        t = abs(timediff(g.toe, time))
        if t > tmax:
            continue
        if iode >= 0:
            return g
        if t <= tmin:
            j = i
            tmin = t
    if iode >= 0 or j < 0:
        return None
    return nav.geph[j]


def selseph(time: gtime_t, sat: int, nav):
    """
    Select SBAS ephemeris.

    :param gtime_t time: time
    :param int sat: satellite number
    :param nav_t nav: navigation data
    :return: ephemeris, or None if there is none
    :rtype: seph_t or None
    """
    tmax = MAXDTOE_SBS
    tmin = tmax + 1.0
    j = -1
    for i in range(nav.ns):
        s = nav.seph[i]
        if s.sat != sat:
            continue
        t = abs(timediff(s.t0, time))
        if t > tmax:
            continue
        if t <= tmin:
            j = i
            tmin = t
    return None if j < 0 else nav.seph[j]


def ephclk(time: gtime_t, teph: gtime_t, sat: int, nav):
    """
    Satellite clock bias with the broadcast ephemeris.

    :param gtime_t time: time
    :param gtime_t teph: time to select the ephemeris
    :param int sat: satellite number
    :param nav_t nav: navigation data
    :return: (status (1: ok, 0: error), clock bias (s))
    :rtype: tuple
    """
    sys = satsys_(sat)
    if sys in (SYS_GPS, SYS_GAL, SYS_QZS, SYS_CMP, SYS_IRN):
        eph = seleph(teph, sat, -1, nav)
        if eph is None:
            return 0, 0.0
        return 1, eph2clk(time, eph)
    if sys == SYS_GLO:
        geph = selgeph(teph, sat, -1, nav)
        if geph is None:
            return 0, 0.0
        if abs(geph.taun) > 1:
            return 0, 0.0
        return 1, geph2clk(time, geph)
    if sys == SYS_SBS:
        seph = selseph(teph, sat, nav)
        if seph is None:
            return 0, 0.0
        return 1, seph2clk(time, seph)
    return 0, 0.0


def ephpos(time, teph, sat, nav, iode, rs, dts, var, svh, k=0, kd=0, kv=0):
    """
    Satellite position and clock by broadcast ephemeris.

    The outputs are rs[k:k+6], dts[kd:kd+2], var[kv] and svh[kv].

    :param gtime_t time: time
    :param gtime_t teph: time to select the ephemeris
    :param int sat: satellite number
    :param nav_t nav: navigation data
    :param int iode: issue of data ephemeris (-1: select the closest in time)
    :param list rs: satellite position and velocity (ECEF) (m, m/s), output
    :param list dts: satellite clock bias and drift {bias,drift} (s, s/s)
    :param list var: variances (m^2)
    :param list svh: satellite health flags
    :param int k: start index in rs
    :param int kd: offset in dts
    :param int kv: offset in var and svh
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    tt = 1e-3
    sys = satsys_(sat)
    svh[kv] = -1
    rst = [0.0] * 3
    dtst = [0.0]
    d0 = [0.0]
    v0 = [0.0]
    if sys in (SYS_GPS, SYS_GAL, SYS_QZS, SYS_CMP, SYS_IRN):
        eph = seleph(teph, sat, iode, nav)
        if eph is None:
            return 0
        eph2pos(time, eph, rs, d0, v0, k)
        time = timeadd(time, tt)
        eph2pos(time, eph, rst, dtst, v0)
        svh[kv] = eph.svh
    elif sys == SYS_GLO:
        geph = selgeph(teph, sat, iode, nav)
        if geph is None:
            return 0
        geph2pos(time, geph, rs, d0, v0, k)
        time = timeadd(time, tt)
        geph2pos(time, geph, rst, dtst, v0)
        svh[kv] = geph.svh
    elif sys == SYS_SBS:
        seph = selseph(teph, sat, nav)
        if seph is None:
            return 0
        seph2pos(time, seph, rs, d0, v0, k)
        time = timeadd(time, tt)
        seph2pos(time, seph, rst, dtst, v0)
        svh[kv] = seph.svh
    else:
        return 0
    var[kv] = v0[0]
    dts[kd] = d0[0]
    for i in range(3):
        rs[k + i + 3] = (rst[i] - rs[k + i]) / tt
    dts[kd + 1] = (dtst[0] - dts[kd]) / tt
    return 1


def var_urassr(ura: int) -> float:
    """
    Variance by URA SSR (ref [10] table 3.3-1 DF389).

    :param int ura: user range accuracy index
    :return: variance (m^2)
    :rtype: float
    """
    if ura <= 0:
        return SQR(DEFURASSR)
    if ura >= 63:
        return SQR(5.4665)
    std = (math.pow(3.0, (ura >> 3) & 7) * (1.0 + (ura & 7) / 4.0) - 1.0) * 1e-3
    return SQR(std)


def alm2pos(time, alm, rs) -> float:
    """
    Almanac to satellite position.

    :param gtime_t time: time (GPST)
    :param list alm: almanac
    :param list rs: satellite position (ECEF) {x,y,z} (m), output
    :return: satellite clock bias (s)
    :rtype: float
    """
    tk = timediff(time, alm.toa)
    if alm.A <= 0.0:
        rs[0] = rs[1] = rs[2] = 0.0
        return 0.0
    mu = MU_GAL if satsys_(alm.sat) == SYS_GAL else MU_GPS
    M = alm.M0 + math.sqrt(mu / (alm.A * alm.A * alm.A)) * tk
    E = M
    Ek = 0.0
    n = 0
    while abs(E - Ek) > RTOL_KEPLER and n < MAX_ITER_KEPLER:
        Ek = E
        E -= (E - alm.e * math.sin(E) - M) / (1.0 - alm.e * math.cos(E))
        n += 1
    sinE = math.sin(E)
    cosE = math.cos(E)
    u = math.atan2(math.sqrt(1.0 - alm.e * alm.e) * sinE, cosE - alm.e) + alm.omg
    r = alm.A * (1.0 - alm.e * cosE)
    i = alm.i0
    O = alm.OMG0 + (alm.OMGd - OMGE) * tk - OMGE * alm.toas
    x = r * math.cos(u)
    y = r * math.sin(u)
    sinO = math.sin(O)
    cosO = math.cos(O)
    cosi = math.cos(i)
    rs[0] = x * cosO - y * cosi * sinO
    rs[1] = x * sinO + y * cosi * cosO
    rs[2] = y * math.sin(i)
    return alm.f0 + alm.f1 * tk


def satpos_sbas(time, teph, sat, nav, rs, dts, var, svh) -> int:
    """
    Satellite position and clock with SBAS correction.

    :param gtime_t time: time
    :param gtime_t teph: time to select the ephemeris
    :param int sat: satellite number
    :param nav_t nav: navigation data
    :param list rs: satellite positions and velocities (ECEF) (m, m/s)
    :param list dts: satellite clock bias and drift {bias,drift} (s, s/s)
    :param list var: variances (m^2)
    :param list svh: satellite health flags
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    from pyrtklib.rtklib.sbas import (
        sbssatcorr,
    )

    sbs = None
    for i in range(nav.sbssat.nsat):
        if nav.sbssat.sat[i].sat == sat:
            sbs = nav.sbssat.sat[i]
            break
    if sbs is None:
        trace(2, "no sbas, use brdcast: sat=%2d\n" % sat)
        return ephpos(time, teph, sat, nav, -1, rs, dts, var, svh)
    if not ephpos(time, teph, sat, nav, sbs.lcorr.iode, rs, dts, var, svh):
        return 0
    if sbssatcorr(time, sat, nav, rs, dts, var):
        return 1
    svh[0] = -1
    return 0


def satpos_ssr(time, teph, sat, nav, opt, rs, dts, var, svh) -> int:
    """
    Satellite position and clock with SSR correction.

    :param gtime_t time: time
    :param gtime_t teph: time to select the ephemeris
    :param int sat: satellite number
    :param nav_t nav: navigation data
    :param int opt: satellite position option (0: center of mass, 1: antenna phase
        center)
    :param list rs: satellite positions and velocities (ECEF) (m, m/s)
    :param list dts: satellite clock bias and drift {bias,drift} (s, s/s)
    :param list var: variances (m^2)
    :param list svh: satellite health flags
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    from pyrtklib.rtklib.preceph import (
        satantoff,
    )

    ssr = nav.ssr[sat - 1]
    if not ssr.t0[0].time:
        trace(2, "no ssr orbit correction: sat=%2d\n" % sat)
        return 0
    if not ssr.t0[1].time:
        trace(2, "no ssr clock correction: sat=%2d\n" % sat)
        return 0
    if ssr.iod[0] != ssr.iod[1]:
        svh[0] = -1
        return 0
    t1 = timediff(time, ssr.t0[0])
    t2 = timediff(time, ssr.t0[1])
    t3 = timediff(time, ssr.t0[2])
    if abs(t1) > MAXAGESSR or abs(t2) > MAXAGESSR:
        svh[0] = -1
        return 0
    if ssr.udi[0] >= 1.0:
        t1 -= ssr.udi[0] / 2.0
    if ssr.udi[1] >= 1.0:
        t2 -= ssr.udi[1] / 2.0
    deph = [ssr.deph[i] + ssr.ddeph[i] * t1 for i in range(3)]
    dclk = ssr.dclk[0] + ssr.dclk[1] * t2 + ssr.dclk[2] * t2 * t2
    if ssr.iod[0] == ssr.iod[2] and ssr.t0[2].time and abs(t3) < MAXAGESSR_HRCLK:
        dclk += ssr.hrclk
    if norm(deph, 3) > MAXECORSSR or abs(dclk) > MAXCCORSSR:
        svh[0] = -1
        return 0
    if not ephpos(time, teph, sat, nav, ssr.iode, rs, dts, var, svh):
        return 0
    sys = satsys_(sat)
    if sys in (SYS_GPS, SYS_GAL, SYS_QZS, SYS_CMP):
        eph = seleph(teph, sat, ssr.iode, nav)
        if eph is None:
            return 0
        tk = timediff(time, eph.toc)
        dts[0] = eph.f0 + eph.f1 * tk + eph.f2 * tk * tk
        dts[1] = eph.f1 + 2.0 * eph.f2 * tk
        dts[0] -= 2.0 * dot3(rs, rs[3:6]) / CLIGHT / CLIGHT
    ea = [0.0] * 3
    ec = [0.0] * 3
    if not normv3(rs[3:6], ea):
        return 0
    rc = cross3(rs, rs[3:6])
    if not normv3(rc, ec):
        svh[0] = -1
        return 0
    er = cross3(ea, ec)
    dant = [0.0] * 3
    if opt:
        satantoff(time, rs, sat, nav, dant)
    for i in range(3):
        rs[i] += -(er[i] * deph[0] + ea[i] * deph[1] + ec[i] * deph[2]) + dant[i]
    dts[0] += dclk / CLIGHT
    var[0] = var_urassr(ssr.ura)
    return 1


def satpos(time, teph, sat, ephopt, nav, rs, dts, var, svh, k=0, kd=0, kv=0):
    """
    Satellite position, velocity and clock.

    The outputs are rs[k:k+6], dts[kd:kd+2], var[kv] and svh[kv].

    :param gtime_t time: time (GPST)
    :param gtime_t teph: time to select ephemeris (GPST)
    :param int sat: satellite number
    :param int ephopt: ephemeris option (``EPHOPT_???``)
    :param nav_t nav: navigation data
    :param list rs: sat position and velocity (ECEF) {x,y,z,vx,vy,vz} (m, m/s), output
    :param list dts: sat clock {bias,drift} (s, s/s), output
    :param list var: sat position and clock error variance (m^2), output
    :param list svh: sat health flag (-1: correction not available), output
    :param int k: start index in rs
    :param int kd: offset in dts
    :param int kv: offset in var and svh
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    svh[kv] = 0
    if ephopt == EPHOPT_BRDC:
        return ephpos(time, teph, sat, nav, -1, rs, dts, var, svh, k, kd, kv)
    if ephopt in (EPHOPT_SBAS, EPHOPT_SSRAPC, EPHOPT_SSRCOM, EPHOPT_PREC):
        from pyrtklib.rtklib.preceph import (
            peph2pos,
        )

        r = rs[k : k + 6]
        d = dts[kd : kd + 2]
        v = [var[kv]]
        h = [svh[kv]]
        if ephopt == EPHOPT_SBAS:
            stat = satpos_sbas(time, teph, sat, nav, r, d, v, h)
        elif ephopt == EPHOPT_SSRAPC:
            stat = satpos_ssr(time, teph, sat, nav, 0, r, d, v, h)
        elif ephopt == EPHOPT_SSRCOM:
            stat = satpos_ssr(time, teph, sat, nav, 1, r, d, v, h)
        else:
            stat = peph2pos(time, sat, nav, 1, r, d, v)
            if not stat:
                h[0] = -1
        rs[k : k + 6] = r
        dts[kd : kd + 2] = d
        var[kv] = v[0]
        svh[kv] = h[0]
        return stat
    svh[kv] = -1
    return 0


def satposs(teph: gtime_t, obs, n: int, nav, ephopt: int, rs, dts, var, svh):
    """
    Satellite positions, velocities and clocks for all observations of an epoch.

    The outputs are lists of ``6 * n`` (rs), ``2 * n`` (dts), n (var) and n (svh) items.

    :param gtime_t teph: time to select ephemeris (GPST)
    :param list obs: observation data records (the first n are used)
    :param int n: number of observations
    :param nav_t nav: navigation data
    :param int ephopt: ephemeris option (``EPHOPT_???``)
    :param list rs: satellite positions and velocities (ECEF), output
    :param list dts: satellite clocks, output
    :param list var: sat position and clock error variances (m^2), output
    :param list svh: sat health flag (-1: correction not available), output
    """
    from pyrtklib.rtklib.preceph import (
        pephclk,
    )

    for i in range(min(n, 2 * MAXOBS)):
        for j in range(6):
            rs[j + i * 6] = 0.0
        dts[i * 2] = dts[1 + i * 2] = 0.0
        var[i] = 0.0
        svh[i] = 0
        o = obs[i]
        pr = 0.0
        for j in range(NFREQ):
            pr = o.P[j]
            if pr != 0.0:
                break
        else:
            trace(2, f"no pseudorange {time2str(o.time, 3)} sat={o.sat:2d}\n")
            continue
        t = timeadd(o.time, -pr / CLIGHT)
        if ephopt == EPHOPT_PREC:
            dtl = [0.0]
            if not pephclk(t, o.sat, nav, dtl, None):
                trace(3, f"no precise clock {time2str(t, 3)} sat={o.sat:2d}\n")
                continue
            dt = dtl[0]
        else:
            stat, dt = ephclk(t, teph, o.sat, nav)
            if not stat:
                trace(3, f"no broadcast clock {time2str(t, 3)} sat={o.sat:2d}\n")
                continue
        t = timeadd(t, -dt)
        if not satpos(t, teph, o.sat, ephopt, nav, rs, dts, var, svh, i * 6, i * 2, i):
            trace(3, f"no ephemeris {time2str(t, 3)} sat={o.sat:2d}\n")
            continue
        if dts[i * 2] == 0.0:
            stat, d = ephclk(t, teph, o.sat, nav)
            if not stat:
                continue
            dts[i * 2] = d
            dts[1 + i * 2] = 0.0
            var[i] = SQR(STD_BRDCCLK)


def setseleph(sys: int, sel: int):
    """
    Set selected satellite ephemeris.

    :param int sys: satellite system (``SYS_???``)
    :param int sel: ephemeris selection (GPS, QZSS: 0: LNAV, 1: CNAV; Galileo: 0: I/NAV,
        1: F/NAV)
    """
    idx = {
        SYS_GPS: 0,
        SYS_GLO: 1,
        SYS_GAL: 2,
        SYS_QZS: 3,
        SYS_CMP: 4,
        SYS_IRN: 5,
        SYS_SBS: 6,
    }.get(sys)
    if idx is not None:
        eph_sel[idx] = sel


def getseleph(sys: int) -> int:
    """
    Get the selected satellite ephemeris.

    :param int sys: satellite system (``SYS_???``)
    :return: selected ephemeris (see setseleph())
    :rtype: int
    """
    idx = {
        SYS_GPS: 0,
        SYS_GLO: 1,
        SYS_GAL: 2,
        SYS_QZS: 3,
        SYS_CMP: 4,
        SYS_IRN: 5,
        SYS_SBS: 6,
    }.get(sys)
    return 0 if idx is None else eph_sel[idx]
