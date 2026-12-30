"""
pntpos.py

Python port of pntpos.c (rtklibexplorer RTKLIB 2.5.1): standard
single-point positioning with pseudorange (and Doppler for velocity).

Copyright (C) 2007-2020 T.Takasu, rtklibexplorer contributors (BSD-2-Clause).
Python port for PyRTKLIB.
"""

import copy
import math

from pyrtklib.rtklib.rtklib_h import *  # pylint: disable=wildcard-import,unused-wildcard-import
from pyrtklib.rtklib.rtkcmn import (
    SQR,
    chisqr,
    dops,
    dot,
    dot3,
    ecef2pos,
    f32,
    geodist,
    ionmodel,
    lsq,
    matmul,
    norm,
    sat2freq,
    satazel,
    satexclude,
    satsys_,
    seliflc,
    testsnr,
    timeadd,
    time2str,
    trace,
    tropmodel,
    xyz2enu,
)
from pyrtklib.rtklib.ephemeris import getseleph, satposs
from pyrtklib.rtklib.preceph import code2bias

NX = 4 + 5  # QZSDT
MAXITR = 10
ERR_ION = 5.0
ERR_TROP = 3.0
ERR_SAAS = 0.3
ERR_BRDCI = 0.5
ERR_CBIAS = 0.3
REL_HUMI = 0.7
MIN_EL = 5.0 * D2R
MAX_GDOP = 30

_EFACT = {
    SYS_GPS: EFACT_GPS,
    SYS_GLO: EFACT_GLO,
    SYS_SBS: EFACT_SBS,
    SYS_CMP: EFACT_CMP,
    SYS_QZS: EFACT_QZS,
    SYS_IRN: EFACT_IRN,
}


def varerr(opt, obs, el: float, sys: int) -> float:
    """
    Pseudorange measurement error variance.

    :param prcopt_t opt: processing options
    :param obsd_t obs: observation data record
    :param float el: elevation angle (rad)
    :param int sys: satellite system (``SYS_???``)
    :return: variance (m^2)
    :rtype: float
    """
    fact = 1.0 * _EFACT.get(sys, EFACT_GPS)
    el = max(el, MIN_EL)
    varr = SQR(opt.err[1]) + SQR(opt.err[2]) / math.sin(el)
    if opt.err[6] > 0.0:
        varr += SQR(opt.err[6]) * math.pow(10, 0.1 * max(opt.err[5] - obs.SNR[0], 0))
    varr *= SQR(opt.eratio[0])
    if opt.err[7] > 0.0:
        varr += SQR(opt.err[7] * obs.Pstd[0])
    if opt.ionoopt == IONOOPT_IFLC:
        varr *= SQR(3.0)
    return SQR(fact) * varr


def gettgd(sat: int, nav, type_: int) -> float:
    """
    Group delay parameter.

    :param int sat: satellite number
    :param nav_t nav: navigation data
    :param int type_: index in eph.tgd
    :return: group delay (m)
    :rtype: float
    """
    sys = satsys_(sat)
    if sys == SYS_GLO:
        for i in range(nav.ng):
            if nav.geph[i].sat == sat:
                return -nav.geph[i].dtaun * CLIGHT
        return 0.0
    for i in range(nav.n):
        if nav.eph[i].sat == sat:
            return nav.eph[i].tgd[type_] * CLIGHT
    return 0.0


def snrmask(obs, azel, opt) -> int:
    """
    Test the SNR mask.

    :param obsd_t obs: observation data record
    :param list azel: azimuth/elevation angle {az,el} (rad)
    :param prcopt_t opt: processing options
    :return: 0 if the observation is masked, otherwise 1
    :rtype: int
    """
    if testsnr(0, 0, azel[1], obs.SNR[0], opt.snrmask):
        return 0
    if opt.ionoopt == IONOOPT_IFLC:
        f2 = seliflc(opt.nf, satsys_(obs.sat))
        if testsnr(0, f2, azel[1], obs.SNR[f2], opt.snrmask):
            return 0
    return 1


def prange(obs, nav, opt):
    """
    Iono-free or pseudo iono-free pseudorange with code bias correction.

    :param obsd_t obs: observation data record
    :param nav_t nav: navigation data
    :param prcopt_t opt: processing options
    :return: (pseudorange (m), variance (m^2))
    :rtype: tuple
    """
    sat = obs.sat
    sys = satsys_(sat)
    P1 = obs.P[0]
    f2 = seliflc(opt.nf, sys)
    P2 = obs.P[f2]
    if P1 == 0.0 or (opt.ionoopt == IONOOPT_IFLC and P2 == 0.0):
        return 0.0, 0.0
    P1 -= code2bias(nav, sys, sat, obs.code[0], 0)
    if sys != SYS_GAL or f2 != 1:
        P2 -= code2bias(nav, sys, sat, obs.code[f2], 0)

    if opt.ionoopt == IONOOPT_IFLC:
        if sys in (SYS_GPS, SYS_QZS):
            gamma = SQR(FREQL1 / FREQL2) if f2 == 1 else SQR(FREQL1 / FREQL5)
            return (P2 - gamma * P1) / (1.0 - gamma), 0.0
        if sys == SYS_GLO:
            gamma = (
                SQR(FREQ1_GLO / FREQ2_GLO) if f2 == 1 else SQR(FREQ1_GLO / FREQ3_GLO)
            )
            return (P2 - gamma * P1) / (1.0 - gamma), 0.0
        if sys == SYS_GAL:
            gamma = SQR(FREQL1 / FREQE5b) if f2 == 1 else SQR(FREQL1 / FREQL5)
            if f2 == 1 and getseleph(SYS_GAL):
                P2 -= gettgd(sat, nav, 0) - gettgd(sat, nav, 1)
            return (P2 - gamma * P1) / (1.0 - gamma), 0.0
        if sys == SYS_CMP:
            gamma = SQR((FREQ1_CMP if obs.code[0] == CODE_L2I else FREQL1) / FREQ2_CMP)
            if obs.code[0] == CODE_L2I:
                b1 = gettgd(sat, nav, 0)
            elif obs.code[0] == CODE_L1P:
                b1 = gettgd(sat, nav, 2)
            else:
                b1 = gettgd(sat, nav, 2) + gettgd(sat, nav, 4)
            b2 = gettgd(sat, nav, 1)
            return ((P2 - gamma * P1) - (b2 - gamma * b1)) / (1.0 - gamma), 0.0
        if sys == SYS_IRN:
            gamma = SQR(FREQL5 / FREQs)
            return (P2 - gamma * P1) / (1.0 - gamma), 0.0
        return P1, 0.0

    var = SQR(ERR_CBIAS)
    if sys in (SYS_GPS, SYS_QZS):
        return P1 - gettgd(sat, nav, 0), var
    if sys == SYS_GLO:
        gamma = SQR(FREQ1_GLO / FREQ2_GLO)
        b1 = gettgd(sat, nav, 0)
        return P1 - b1 / (gamma - 1.0), var
    if sys == SYS_GAL:
        b1 = gettgd(sat, nav, 0) if getseleph(SYS_GAL) else gettgd(sat, nav, 1)
        return P1 - b1, var
    if sys == SYS_CMP:
        if obs.code[0] == CODE_L2I:
            b1 = gettgd(sat, nav, 0)
        elif obs.code[0] == CODE_L1P:
            b1 = gettgd(sat, nav, 2)
        else:
            b1 = gettgd(sat, nav, 2) + gettgd(sat, nav, 4)
        return P1 - b1, var
    if sys == SYS_IRN:
        gamma = SQR(FREQs / FREQL5)
        return P1 - gamma * gettgd(sat, nav, 0), var
    return P1, var


def ionocorr(time, nav, sat, pos, azel, ionoopt):
    """
    Ionospheric correction.

    :param gtime_t time: time
    :param nav_t nav: navigation data
    :param int sat: satellite number
    :param list pos: receiver position {lat,lon,h} (rad, m)
    :param list azel: azimuth/elevation angle {az,el} (rad)
    :param int ionoopt: ionospheric correction option (``IONOOPT_???``)
    :return: (status (1: ok, 0: error), delay (m), variance (m^2))
    :rtype: tuple
    """
    err = 0
    trace(
        4,
        "ionocorr: time=%s opt=%d sat=%2d pos=%.3f %.3f azel=%.3f %.3f\n"
        % (
            time2str(time, 3),
            ionoopt,
            sat,
            pos[0] * R2D,
            pos[1] * R2D,
            azel[0] * R2D,
            azel[1] * R2D,
        ),
    )
    if ionoopt == IONOOPT_SBAS:
        from pyrtklib.rtklib.sbas import (
            sbsioncorr,
        )

        ion, var = [0.0], [0.0]
        if sbsioncorr(time, nav, pos, azel, ion, var):
            return 1, ion[0], var[0]
        err = 1
    if ionoopt == IONOOPT_TEC:
        from pyrtklib.rtklib.ionex import (
            iontec,
        )

        ion, var = [0.0], [0.0]
        if iontec(time, nav, pos, azel, 1, ion, var):
            return 1, ion[0], var[0]
        err = 1
    if ionoopt == IONOOPT_QZS and norm(nav.ion_qzs, 8) > 0.0:
        ion = ionmodel(time, nav.ion_qzs, pos, azel)
        return 1, ion, SQR(ion * ERR_BRDCI)
    if ionoopt == IONOOPT_BRDC or err == 1:
        ion = ionmodel(time, nav.ion_gps, pos, azel)
        return 1, ion, SQR(ion * ERR_BRDCI)
    return 1, 0.0, (SQR(ERR_ION) if ionoopt == IONOOPT_OFF else 0.0)


def tropcorr(time, nav, pos, azel, tropopt):  # pylint: disable=unused-argument
    """
    Tropospheric correction.

    :param gtime_t time: time
    :param nav_t nav: navigation data
    :param list pos: receiver position {lat,lon,h} (rad, m)
    :param list azel: azimuth/elevation angle {az,el} (rad)
    :param int tropopt: tropospheric correction option (``TROPOPT_???``)
    :return: (status (1: ok, 0: error), delay (m), variance (m^2))
    :rtype: tuple
    """
    trace(
        4,
        "tropcorr: time=%s opt=%d pos=%.3f %.3f azel=%.3f %.3f\n"
        % (
            time2str(time, 3),
            tropopt,
            pos[0] * R2D,
            pos[1] * R2D,
            azel[0] * R2D,
            azel[1] * R2D,
        ),
    )
    if tropopt in (TROPOPT_SAAS, TROPOPT_EST, TROPOPT_ESTG):
        trp = tropmodel(time, pos, azel, REL_HUMI)
        return 1, trp, SQR(ERR_SAAS / (math.sin(azel[1]) + 0.1))
    if tropopt == TROPOPT_SBAS:
        from pyrtklib.rtklib.sbas import (
            sbstropcorr,
        )

        var = [0.0]
        trp = sbstropcorr(time, pos, azel, var)
        return 1, trp, var[0]
    return 1, 0.0, (SQR(ERR_TROP) if tropopt == TROPOPT_OFF else 0.0)


def rescode(it, obs, n, rs, dts, vare, svh, nav, x, opt, v, H, var, azel, vsat, resp):
    """
    Pseudorange residuals.

    :param int it: iteration number
    :param list obs: observation data records
    :param int n: number of items
    :param list rs: satellite positions and velocities (ECEF) (m, m/s)
    :param list dts: satellite clock bias and drift {bias,drift} (s, s/s)
    :param list vare: variances of satellite position and clock (m^2)
    :param list svh: satellite health flags
    :param nav_t nav: navigation data
    :param list x: states {x,y,z,clock biases} (m)
    :param prcopt_t opt: processing options
    :param list v: residuals (m), output
    :param list H: design matrix (transposed, column-major)
    :param list var: variances (m^2)
    :param list azel: azimuth/elevation angle {az,el} (rad)
    :param list vsat: valid satellite flags
    :param list resp: pseudorange residuals (m)
    :return: (number of measurements, number of valid satellites)
    :rtype: tuple
    """
    dion = dtrp = vion = vtrp = 0.0
    mask = [0] * (NX - 3)
    rr = x[0:3]
    dtr = x[3]
    pos = ecef2pos(rr)
    nv = 0
    ns = 0
    e = [0.0] * 3
    i = 0
    while i < n and i < MAXOBS:
        vsat[i] = 0
        azel[i * 2] = azel[1 + i * 2] = resp[i] = 0.0
        o = obs[i]
        time = o.time
        sat = o.sat
        sys = satsys_(sat)
        if not sys:
            i += 1
            continue
        if i < n - 1 and i < MAXOBS - 1 and sat == obs[i + 1].sat:
            trace(2, f"duplicated obs data {time2str(time, 3)} sat={sat}\n")
            i += 2
            continue
        if satexclude(sat, vare[i], svh[i], opt):
            i += 1
            continue
        r = geodist(rs[i * 6 : i * 6 + 3], rr, e)
        if r <= 0.0:
            i += 1
            continue
        ae = [0.0, 0.0]
        el = satazel(pos, e, ae)
        azel[i * 2] = ae[0]
        azel[1 + i * 2] = ae[1]
        if el < opt.elmin:
            i += 1
            continue
        if it > 0:
            if not snrmask(o, ae, opt):
                i += 1
                continue
            stat, dion, vion = ionocorr(time, nav, sat, pos, ae, opt.ionoopt)
            if not stat:
                i += 1
                continue
            freq = sat2freq(sat, o.code[0], nav)
            if freq == 0.0:
                i += 1
                continue
            dion *= SQR(FREQL1 / freq)
            vion *= SQR(SQR(FREQL1 / freq))
            stat, dtrp, vtrp = tropcorr(time, nav, pos, ae, opt.tropopt)
            if not stat:
                i += 1
                continue
        P, vmeas = prange(o, nav, opt)
        if P == 0.0:
            i += 1
            continue
        v[nv] = P - (r + dtr - CLIGHT * dts[i * 2] + dion + dtrp)
        for j in range(NX):
            H[j + nv * NX] = -e[j] if j < 3 else (1.0 if j == 3 else 0.0)
        if sys == SYS_GLO:
            v[nv] -= x[4]
            H[4 + nv * NX] = 1.0
            mask[1] = 1
        elif sys == SYS_GAL:
            v[nv] -= x[5]
            H[5 + nv * NX] = 1.0
            mask[2] = 1
        elif sys == SYS_CMP:
            v[nv] -= x[6]
            H[6 + nv * NX] = 1.0
            mask[3] = 1
        elif sys == SYS_IRN:
            v[nv] -= x[7]
            H[7 + nv * NX] = 1.0
            mask[4] = 1
        elif sys == SYS_QZS:
            v[nv] -= x[8]
            H[8 + nv * NX] = 1.0
            mask[5] = 1
        else:
            mask[0] = 1
        vsat[i] = 1
        resp[i] = v[nv]
        ns += 1
        var[nv] = vare[i] + vmeas + vion + vtrp
        var[nv] += varerr(opt, o, azel[1 + i * 2], sys)
        nv += 1
        i += 1
    for i in range(NX - 3):
        if mask[i]:
            continue
        v[nv] = 0.0
        for j in range(NX):
            H[j + nv * NX] = 1.0 if j == i + 3 else 0.0
        var[nv] = 0.01
        nv += 1
    return nv, ns


def valsol(azel, vsat, n, opt, v, nv, nx):
    """
    Validate the solution.

    :param list azel: azimuth/elevation angle {az,el} (rad)
    :param list vsat: valid satellite flags
    :param int n: number of items
    :param prcopt_t opt: processing options
    :param list v: residuals (m)
    :param int nv: number of measurements
    :param int nx: number of estimated states
    :return: (status (1: ok, 0: error), error message)
    :rtype: tuple
    """
    msg = ""
    vv = dot(v, v, nv)
    if nv > nx and vv > chisqr[nv - nx - 1]:
        msg = (
            f"Warning: large chi-square error nv={nv} vv={vv:.1f} "
            f"cs={chisqr[nv - nx - 1]:.1f}"
        )
    azels = []
    ns = 0
    for i in range(n):
        if not vsat[i]:
            continue
        azels += [azel[i * 2], azel[1 + i * 2]]
        ns += 1
    dop = dops(ns, azels, opt.elmin)
    if dop[0] <= 0.0 or dop[0] > MAX_GDOP:
        return 0, f"gdop error nv={nv} gdop={dop[0]:.1f}"
    return 1, msg


_CLKIDX = {SYS_GLO: 4, SYS_GAL: 5, SYS_CMP: 6, SYS_IRN: 7, SYS_QZS: 8}


def rcvclk(obs, n, vsat, x) -> float:
    """
    Receiver clock bias for the solution time.

    x[3] is constrained to 0 if no satellite uses it, such as with GLONASS only. The
    clock bias is then in the time system offset of the used satellites.

    :param list obs: observation data records
    :param int n: number of items
    :param list vsat: valid satellite flags
    :param list x: states {x,y,z,clock biases} (m)
    :return: clock bias (m)
    :rtype: float
    """
    k = 0
    for i in range(min(n, MAXOBS)):
        if not vsat[i]:
            continue
        k = _CLKIDX.get(satsys_(obs[i].sat), 0)
        if not k:
            return x[3]
    return x[3] + x[k] if k else x[3]


def estpos(obs, n, rs, dts, vare, svh, nav, opt, sol, azel, vsat, resp):
    """
    Estimate the receiver position.

    :param list obs: observation data records
    :param int n: number of items
    :param list rs: satellite positions and velocities (ECEF) (m, m/s)
    :param list dts: satellite clock bias and drift {bias,drift} (s, s/s)
    :param list vare: variances of satellite position and clock (m^2)
    :param list svh: satellite health flags
    :param nav_t nav: navigation data
    :param prcopt_t opt: processing options
    :param sol_t sol: solution
    :param list azel: azimuth/elevation angle {az,el} (rad)
    :param list vsat: valid satellite flags
    :param list resp: pseudorange residuals (m)
    :return: (status (1: ok, 0: error), error message)
    :rtype: tuple
    """
    x = [0.0] * NX
    dx = [0.0] * NX
    Q = [0.0] * (NX * NX)
    m = n + NX - 3
    v = [0.0] * m
    H = [0.0] * (NX * m)
    var = [0.0] * m
    msg = ""
    for i in range(3):
        x[i] = sol.rr[i]
    for i in range(MAXITR):
        nv, ns = rescode(
            i, obs, n, rs, dts, vare, svh, nav, x, opt, v, H, var, azel, vsat, resp
        )
        if nv < NX:
            return 0, f"lack of valid sats ns={nv}"
        for j in range(nv):
            sig = math.sqrt(var[j])
            v[j] /= sig
            for k in range(NX):
                H[k + j * NX] /= sig
        info = lsq(H, v, NX, nv, dx, Q)
        if info:
            return 0, f"lsq error info={info}"
        for j in range(NX):
            x[j] += dx[j]
        if norm(dx, NX) < 1e-4:
            sol.type = 0
            sol.time = timeadd(obs[0].time, -rcvclk(obs, n, vsat, x) / CLIGHT)
            sol.dtr[0] = x[3] / CLIGHT
            sol.dtr[1] = x[4] / CLIGHT
            sol.dtr[2] = x[5] / CLIGHT
            sol.dtr[3] = x[6] / CLIGHT
            sol.dtr[4] = x[7] / CLIGHT
            sol.dtr[5] = x[8] / CLIGHT
            for j in range(6):
                sol.rr[j] = x[j] if j < 3 else 0.0
            for j in range(3):
                sol.qr[j] = f32(Q[j + j * NX])
            sol.qr[3] = f32(Q[1])
            sol.qr[4] = f32(Q[2 + NX])
            sol.qr[5] = f32(Q[2])
            sol.ns = ns & 0xFF
            sol.age = sol.ratio = 0.0
            stat, msg = valsol(azel, vsat, n, opt, v, nv, NX)
            if stat:
                sol.stat = SOLQ_SBAS if opt.sateph == EPHOPT_SBAS else SOLQ_SINGLE
            return stat, msg
    return 0, f"iteration divergent i={MAXITR}"


def raim_fde(obs, n, rs, dts, vare, svh, nav, opt, sol, azel, vsat, resp):
    """
    RAIM FDE (failure detection and exclusion).

    :param obsd_t obs: observation data record
    :param int n: number of items
    :param list rs: satellite positions and velocities (ECEF) (m, m/s)
    :param list dts: satellite clock bias and drift {bias,drift} (s, s/s)
    :param list vare: variances of satellite position and clock (m^2)
    :param list svh: satellite health flags
    :param nav_t nav: navigation data
    :param prcopt_t opt: processing options
    :param sol_t sol: solution
    :param list azel: azimuth/elevation angle {az,el} (rad)
    :param list vsat: valid satellite flags
    :param list resp: pseudorange residuals (m)
    :return: (status (1: ok, 0: error), error message)
    :rtype: tuple
    """
    stat = 0
    rms = 100.0
    msg = ""
    for i in range(n):
        idx = [j for j in range(n) if j != i]
        obs_e = [obs[j] for j in idx]
        rs_e = [rs[6 * j + k] for j in idx for k in range(6)]
        dts_e = [dts[2 * j + k] for j in idx for k in range(2)]
        vare_e = [vare[j] for j in idx]
        svh_e = [svh[j] for j in idx]
        azel_e = [0.0] * (2 * n)
        vsat_e = [0] * n
        resp_e = [0.0] * n
        sol_e = sol_t()
        st, msg_e = estpos(
            obs_e,
            n - 1,
            rs_e,
            dts_e,
            vare_e,
            svh_e,
            nav,
            opt,
            sol_e,
            azel_e,
            vsat_e,
            resp_e,
        )
        if not st:
            continue
        nvsat = 0
        rms_e = 0.0
        for j in range(n - 1):
            if not vsat_e[j]:
                continue
            rms_e += SQR(resp_e[j])
            nvsat += 1
        if nvsat < 5:
            continue
        rms_e = math.sqrt(rms_e / nvsat)
        if rms_e > rms:
            continue
        for k, j in enumerate(idx):
            azel[2 * j] = azel_e[2 * k]
            azel[2 * j + 1] = azel_e[2 * k + 1]
            vsat[j] = vsat_e[k]
            resp[j] = resp_e[k]
        stat = 1
        sol_e.eventime = sol.eventime
        sol.__dict__.update(copy.deepcopy(sol_e.__dict__))
        rms = rms_e
        vsat[i] = 0
        msg = msg_e
    return stat, msg


def resdop(obs, n, rs, dts, nav, rr, x, azel, vsat, err, v, H) -> int:
    """
    Range rate residuals.

    :param list obs: observation data records
    :param int n: number of items
    :param list rs: satellite positions and velocities (ECEF) (m, m/s)
    :param list dts: satellite clock bias and drift {bias,drift} (s, s/s)
    :param nav_t nav: navigation data
    :param list rr: receiver position (ECEF) (m)
    :param list x: states {vx,vy,vz,clock drift} (m/s)
    :param list azel: azimuth/elevation angle {az,el} (rad)
    :param list vsat: valid satellite flags
    :param float err: Doppler error (Hz)
    :param list v: residuals (m/s), output
    :param list H: design matrix (transposed, column-major)
    :return: number of measurements
    :rtype: int
    """
    pos = ecef2pos(rr)
    E = xyz2enu(pos)
    nv = 0
    e = [0.0] * 3
    for i in range(min(n, MAXOBS)):
        freq = sat2freq(obs[i].sat, obs[i].code[0], nav)
        if (
            obs[i].D[0] == 0.0
            or freq == 0.0
            or not vsat[i]
            or norm(rs[3 + i * 6 : 6 + i * 6], 3) <= 0.0
        ):
            continue
        cosel = math.cos(azel[1 + i * 2])
        a = [
            math.sin(azel[i * 2]) * cosel,
            math.cos(azel[i * 2]) * cosel,
            math.sin(azel[1 + i * 2]),
        ]
        matmul("TN", 3, 1, 3, E, a, e)
        vs = [rs[j + 3 + i * 6] - x[j] for j in range(3)]
        # range rate with earth rotation correction (derivative of geodist())
        rate = dot3(vs, e) + OMGE / CLIGHT * (
            rs[3 + i * 6] * rr[1]
            + rs[i * 6] * x[1]
            - rs[4 + i * 6] * rr[0]
            - rs[1 + i * 6] * x[0]
        )
        sig = 1.0 if err <= 0.0 else err * CLIGHT / freq
        v[nv] = (
            -obs[i].D[0] * CLIGHT / freq - (rate + x[3] - CLIGHT * dts[1 + i * 2])
        ) / sig
        for j in range(4):
            H[j + nv * 4] = (-e[j] if j < 3 else 1.0) / sig
        nv += 1
    return nv


def estvel(obs, n, rs, dts, nav, opt, sol, azel, vsat):
    """
    Estimate receiver velocity.

    :param list obs: observation data records
    :param int n: number of items
    :param list rs: satellite positions and velocities (ECEF) (m, m/s)
    :param list dts: satellite clock bias and drift {bias,drift} (s, s/s)
    :param nav_t nav: navigation data
    :param prcopt_t opt: processing options
    :param sol_t sol: solution
    :param list azel: azimuth/elevation angle {az,el} (rad)
    :param list vsat: valid satellite flags
    """
    x = [0.0] * 4
    dx = [0.0] * 4
    Q = [0.0] * 16
    err = opt.err[4]
    v = [0.0] * n
    H = [0.0] * (4 * n)
    for _ in range(MAXITR):
        nv = resdop(obs, n, rs, dts, nav, sol.rr, x, azel, vsat, err, v, H)
        if nv < 4:
            break
        if lsq(H, v, 4, nv, dx, Q):
            break
        for j in range(4):
            x[j] += dx[j]
        if norm(dx, 4) < 1e-6:
            sol.rr[3:6] = x[0:3]
            sol.qv[0] = f32(Q[0])
            sol.qv[1] = f32(Q[5])
            sol.qv[2] = f32(Q[10])
            sol.qv[3] = f32(Q[1])
            sol.qv[4] = f32(Q[6])
            sol.qv[5] = f32(Q[2])
            break


def pntpos(obs, n: int, nav, opt, sol, azel=None, ssat=None):
    """
    Single-point positioning.

    :param list obs: observation data records (the first n are used)
    :param int n: number of observation data
    :param nav_t nav: navigation data
    :param prcopt_t opt: processing options
    :param sol_t sol: solution (sol.rr is the initial position), output
    :param azel: azimuth/elevation angle (rad) (None: no output)
    :type azel: list or None
    :param ssat: satellite status (None: no output)
    :type ssat: list or None
    :return: (status (1: ok, 0: error), error message)
    :rtype: tuple
    """
    opt_ = copy.copy(opt)
    sol.stat = SOLQ_NONE
    if n <= 0:
        return 0, "no observation data"
    sol.time = obs[0].time
    sol.eventime = obs[0].eventime
    rs = [0.0] * (6 * n)
    dts = [0.0] * (2 * n)
    var = [0.0] * n
    azel_ = [0.0] * (2 * n)
    resp = [0.0] * n
    vsat = [0] * max(n, MAXOBS)
    svh = [0] * max(n, MAXOBS)

    if opt_.mode != PMODE_SINGLE:
        opt_.ionoopt = IONOOPT_BRDC
        opt_.tropopt = TROPOPT_SAAS
    satposs(sol.time, obs, n, nav, opt_.sateph, rs, dts, var, svh)
    stat, msg = estpos(obs, n, rs, dts, var, svh, nav, opt_, sol, azel_, vsat, resp)
    if not stat and n >= 6 and opt.posopt[4]:
        stat, msg = raim_fde(
            obs, n, rs, dts, var, svh, nav, opt_, sol, azel_, vsat, resp
        )
    if stat:
        estvel(obs, n, rs, dts, nav, opt_, sol, azel_, vsat)
    if azel is not None:
        azel[0 : 2 * n] = azel_
    if ssat is not None:
        for s in ssat[:MAXSAT]:
            s.vs = 0
            s.azel[0] = s.azel[1] = 0.0
            s.resp[0] = s.resc[0] = 0.0
        for i in range(n):
            s = ssat[obs[i].sat - 1]
            s.azel[0] = azel_[i * 2]
            s.azel[1] = azel_[1 + i * 2]
            if not vsat[i]:
                continue
            s.vs = 1
            s.resp[0] = resp[i]
    return stat, msg
