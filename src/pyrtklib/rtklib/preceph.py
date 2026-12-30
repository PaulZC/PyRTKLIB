"""
preceph.py

Python port of preceph.c (rtklibexplorer RTKLIB 2.5.1): precise ephemeris
and clock functions (SP3 reading, peph2pos, pephclk, satellite antenna
offset) and DCB/BIA/BSX code bias reading (readdcb, code2bias).

Copyright (C) 2007-2020 T.Takasu, rtklibexplorer contributors (BSD-2-Clause).
Python port for PyRTKLIB.
"""

import functools
import math

from pyrtklib.rtklib.rtklib_h import *  # pylint: disable=wildcard-import,unused-wildcard-import
from pyrtklib.rtklib.rtkcmn import (
    _fgets_lines,
    code2idx,
    cross3,
    dot3,
    expath,
    f32,
    gpst2utc,
    norm,
    normv3,
    obs2code,
    readpcv,
    sat2freq,
    satid2no,
    satno,
    satsys_,
    searchpcv,
    str2num,
    str2time,
    sunmoonpos,
    timeadd,
    timediff,
    trace,
    utc2gpst,
)

NMAX = 10
MAXDTE = 900.0
EXTERR_CLK = 0.4e-3
EXTERR_EPH = 5e-7
MAX_BIAS_SYS = 6


def SQR(x):
    """
    Square of a value.

    :param x: input value
    :return: ``x * x``
    :rtype: float
    """
    return x * x


# code bias index table (all zero until readdcb() initialises it, as the
# static table in C)
code_bias_ix = [[0] * MAXCODE for _ in range(MAX_BIAS_SYS)]


def init_bias_ix():
    """Initialize the code bias lookup table."""
    for i in range(MAX_BIAS_SYS):
        for j in range(MAXCODE):
            code_bias_ix[i][j] = -1
    t = code_bias_ix
    t[0][CODE_L1W] = 0
    t[0][CODE_L1C] = 1
    t[0][CODE_L1L] = 2
    t[0][CODE_L1X] = 3
    t[0][CODE_L2W] = 0
    t[0][CODE_L2L] = 1
    t[0][CODE_L2S] = 2
    t[0][CODE_L2X] = 3
    t[1][CODE_L1P] = 0
    t[1][CODE_L1C] = 1
    t[1][CODE_L2P] = 0
    t[1][CODE_L2C] = 1
    t[2][CODE_L1C] = 0
    t[2][CODE_L1X] = 1
    t[2][CODE_L5Q] = 0
    t[2][CODE_L5I] = 1
    t[2][CODE_L5X] = 2
    t[2][CODE_L7Q] = 0
    t[2][CODE_L7I] = 1
    t[2][CODE_L7X] = 2
    t[3][CODE_L2I] = 0
    t[3][CODE_L6I] = 0


def code2sys(code: str) -> int:
    """
    Satellite code to satellite system.

    :param str code: system letter in the SP3 file
    :return: satellite system (``SYS_???``)
    :rtype: int
    """
    return {
        "G": SYS_GPS,
        " ": SYS_GPS,
        "R": SYS_GLO,
        "E": SYS_GAL,
        "J": SYS_QZS,
        "C": SYS_CMP,
        "I": SYS_IRN,
        "L": SYS_LEO,
    }.get(code, SYS_NONE)


def _ch(b: str, i: int) -> str:
    return b[i] if i < len(b) else "\0"


def readsp3h(lines, pos: list) -> tuple:
    """
    Read the SP3 header.

    :param list lines: text lines
    :param list pos: index of the current line, as a one-element list
    :return: (number of satellites, time, type, accuracy bases, time system)
    :rtype: tuple
    """
    i = 0
    k = 0
    ns = 0
    nl = 5
    time = gtime_t()
    typ = " "
    sats = []
    bfact = [0.0, 0.0]
    tsys = ""
    while pos[0] < len(lines):
        buff = lines[pos[0]][:1023]
        pos[0] += 1
        if _ch(buff, 0) == "#" and _ch(buff, 1) in "cd" and _ch(buff, 1) != "\0":
            typ = _ch(buff, 2)
            t = str2time(buff, 3, 28)
            if t is None:
                return 0, time, typ, bfact, tsys
            time = t
        elif buff[:2] == "+ ":
            if i == 2:
                ns = int(str2num(buff, 3, 3))
                if ns > 85:
                    nl = ns // 17 + (1 if ns % 17 else 0)
            j = 0
            while j < 17 and k < ns:
                sys = code2sys(_ch(buff, 9 + 3 * j))
                prn = int(str2num(buff, 10 + 3 * j, 2))
                if k < MAXSAT:
                    sats.append(satno(sys, prn))
                    k += 1
                j += 1
        elif i == 2 * nl + 2:
            tsys = buff[9:12]
        elif i == 2 * nl + 4:
            bfact[0] = str2num(buff, 3, 10)
            bfact[1] = str2num(buff, 14, 12)
        elif i == 2 * nl + 7:
            break
        i += 1
    return ns, time, typ, bfact, tsys


def addpeph(nav, peph) -> int:
    """
    Add precise ephemeris.

    :param nav_t nav: navigation data
    :param peph_t peph: precise ephemeris
    :return: always 1
    :rtype: int
    """
    del nav.peph[nav.ne :]
    nav.peph.append(peph)
    nav.ne += 1
    nav.nemax = nav.ne
    return 1


def readsp3b(lines, pos, typ, ns, bfact, tsys, index, opt, nav):
    """
    Read SP3 body.

    :param list lines: text lines
    :param list pos: index of the current line, as a one-element list
    :param typ: file type ("P": position, "V": velocity)
    :param int ns: number of satellites
    :param list bfact: bases of the position and clock accuracy
    :param list tsys: time system
    :param int index: file index
    :param int opt: 1: only observed and unpredicted, 2: only predicted
    :param nav_t nav: navigation data
    """
    n = ns * (1 if typ == "P" else 2)
    trace(3, "readsp3b: type=%s ns=%d index=%d opt=%d\n" % (typ, ns, index, opt))
    while pos[0] < len(lines):
        buff = lines[pos[0]][:1023]
        pos[0] += 1
        if buff.startswith("EOF"):
            break
        if buff[:2] == "/*":
            continue
        time = str2time(buff, 3, 28) if _ch(buff, 0) == "*" else None
        if time is None:
            trace(2, "sp3 invalid epoch %31.31s\n" % buff)
            continue
        if tsys == "UTC":
            time = utc2gpst(time)
        peph = peph_t()
        peph.time = time
        peph.index = index
        pred_o = pred_c = v = 0
        i = 0
        while i < n and pos[0] < len(lines):
            buff = lines[pos[0]][:1023]
            pos[0] += 1
            i += 1
            if len(buff) < 4 or buff[0] not in "PV":
                continue
            sys = SYS_GPS if buff[1] == " " else code2sys(buff[1])
            prn = int(str2num(buff, 2, 2))
            if sys == SYS_SBS:
                prn += 100
            elif sys == SYS_QZS:
                prn += 192
            sat = satno(sys, prn)
            if not sat:
                continue
            if buff[0] == "P":
                pred_c = 1 if len(buff) >= 76 and buff[75] == "P" else 0
                pred_o = 1 if len(buff) >= 80 and buff[79] == "P" else 0
            for j in range(4):
                if j < 3 and (opt & 1) and pred_o:
                    continue
                if j < 3 and (opt & 2) and not pred_o:
                    continue
                if j == 3 and (opt & 1) and pred_c:
                    continue
                if j == 3 and (opt & 2) and not pred_c:
                    continue
                val = str2num(buff, 4 + j * 14, 14)
                std = str2num(buff, 61 + j * 3, 2 if j < 3 else 3)
                base = bfact[0 if j < 3 else 1]
                if buff[0] == "P":
                    if val != 0.0 and abs(val - 999999.999999) >= 1e-6:
                        peph.pos[sat - 1][j] = val * (1000.0 if j < 3 else 1e-6)
                        v = 1
                    if base > 0.0 and std > 0.0:
                        peph.std[sat - 1][j] = f32(
                            math.pow(base, std) * (1e-3 if j < 3 else 1e-12)
                        )
                elif v:
                    if val != 0.0 and abs(val - 999999.999999) >= 1e-6:
                        peph.vel[sat - 1][j] = val * (0.1 if j < 3 else 1e-10)
                    if base > 0.0 and std > 0.0:
                        peph.vst[sat - 1][j] = f32(
                            math.pow(base, std) * (1e-7 if j < 3 else 1e-16)
                        )
        if v:
            addpeph(nav, peph)


def _cmppeph(q1, q2) -> int:
    tt = timediff(q1.time, q2.time)
    return -1 if tt < -1e-9 else (1 if tt > 1e-9 else q1.index - q2.index)


def combpeph(nav, opt: int):
    """
    Combine precise ephemeris.

    :param nav_t nav: navigation data
    :param int opt: options (bit 2: do not combine the ephemerides)
    """
    trace(3, "combpeph: ne=%d\n" % nav.ne)
    pe = sorted(nav.peph[: nav.ne], key=functools.cmp_to_key(_cmppeph))
    nav.peph = pe
    if opt & 4:
        return
    i = 0
    for j in range(1, nav.ne):
        if abs(timediff(pe[i].time, pe[j].time)) < 1e-9:
            for k in range(MAXSAT):
                if norm(pe[j].pos[k], 4) <= 0.0:
                    continue
                pe[i].pos[k] = list(pe[j].pos[k])
                pe[i].std[k] = list(pe[j].std[k])
                pe[i].vel[k] = list(pe[j].vel[k])
                pe[i].vst[k] = list(pe[j].vst[k])
        else:
            i += 1
            if i < j:
                pe[i] = pe[j]
    nav.ne = i + 1
    del nav.peph[nav.ne :]
    trace(4, "combpeph: ne=%d\n" % nav.ne)


def readsp3(file: str, nav, opt: int):
    """
    Read SP3 precise ephemeris files (wild-card expanded).

    :param str file: SP3-c precise ephemeris file (wild-card ``*`` is expanded)
    :param nav_t nav: navigation data
    :param int opt: options (1: only observed + 2: only predicted + 4: not combined)
    """
    trace(3, "readpephs: file=%s\n" % file)
    j = 0
    for f in expath(file, MAXEXFILE):
        k = f.rfind(".")
        if k < 0:
            continue
        ext = f[k:]
        if not any(e in ext for e in (".sp3", ".SP3", ".eph", ".EPH")):
            continue
        try:
            lines = _fgets_lines(f)
        except OSError:
            trace(2, "sp3 file open error %s\n" % f)
            continue
        pos = [0]
        ns, _, typ, bfact, tsys = readsp3h(lines, pos)
        readsp3b(lines, pos, typ, ns, bfact, tsys, j, opt, nav)
        j += 1
    if nav.ne > 0:
        combpeph(nav, opt)


def readsap(file: str, time, nav) -> int:
    """
    Read satellite antenna parameters.

    :param str file: antenna parameter file
    :param gtime_t time: time
    :param nav_t nav: navigation data
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    pcvs = pcvs_t()
    if not readpcv(file, pcvs):
        return 0
    for i in range(MAXSAT):
        pcv = searchpcv(i + 1, "", time, pcvs)
        nav.pcvs[i] = pcv.copy() if pcv else pcv_t()
    return 1


def _new_cbias():
    return [[[0.0] * MAX_CODE_BIASES for _ in range(NFREQ)] for _ in range(MAXSAT)]


def readdcbf(file: str, nav, sta) -> int:
    """
    Read DCB parameters from DCB file.

    :param str file: file path
    :param nav_t nav: navigation data
    :param sta_t sta: station parameters
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "readdcbf: file=%s\n" % file)
    try:
        lines = _fgets_lines(file)
    except OSError:
        trace(2, "dcb parameters file open error: %s\n" % file)
        return 0
    typ = 0
    for buff in lines:
        buff = buff[:255]
        if "DIFFERENTIAL (P1-C1) CODE BIASES" in buff:
            typ = 1
        elif "DIFFERENTIAL (P2-C2) CODE BIASES" in buff:
            typ = 2
        w = buff.split()
        if not typ or not w:
            continue
        str1 = w[0][:31]
        cbias = str2num(buff, 26, 9)
        if cbias == 0.0:
            continue
        if sta is not None and str1 in ("G", "R"):
            pass  # receiver DCBs are not used in RTKLIB
        else:
            sat = satid2no(str1)
            if sat:
                nav.cbias[sat - 1][typ - 1][0] = -cbias * 1e-9 * CLIGHT
    return 1


def sys2ix(sys: int) -> int:
    """
    Satellite system to index.

    :param int sys: satellite system (``SYS_???``)
    :return: index of the system in the DCB table
    :rtype: int
    """
    return {
        SYS_GPS: 0,
        SYS_SBS: 0,
        SYS_GLO: 1,
        SYS_GAL: 2,
        SYS_CMP: 3,
        SYS_QZS: 4,
        SYS_IRN: 5,
    }.get(sys, -1)


def code2bias(nav, sys: int, sat: int, code: int, mode: int) -> float:
    """
    Code bias of a signal.

    :param nav_t nav: navigation data
    :param int sys: satellite system (``SYS_???``)
    :param int sat: satellite number
    :param int code: observation code (``CODE_???``)
    :param int mode: 0: DCB (relative to the reference code), 1: OSB (absolute)
    :return: code bias (m)
    :rtype: float
    """
    if code <= CODE_NONE or nav is None:
        return 0.0
    if callable(nav.cbias):
        return nav.cbias(sys, sat, code, mode)
    if nav.cbias is None:
        return 0.0
    bias = 0.0
    sys_ix = sys2ix(sys)
    frq_ix = code2idx(sys, code)
    if 0 <= sys_ix < MAX_BIAS_SYS and frq_ix >= 0 and sat <= MAXSAT:
        code_ix = code_bias_ix[sys_ix][code]
        if code_ix < 0:
            return 0.0
        bias = nav.cbias[sat - 1][frq_ix][code_ix]
        if mode == 0:
            bias -= nav.cbias[sat - 1][frq_ix][0]
    return bias


def readbiaf(file: str, nav) -> int:
    """
    Read DCB parameters from BIA or BSX file.

    :param str file: file path
    :param nav_t nav: navigation data
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "readbiaf: file=%s\n" % file)
    try:
        lines = _fgets_lines(file)
    except OSError:
        trace(2, "BIA/BSX parameters file open error: %s\n" % file)
        return 0
    for buff in lines:
        buff = buff[:255]
        if len(buff) < 91:
            continue
        bias = buff[1:4]
        prn = buff[11:14]
        obs1 = buff[25:28]
        obs2 = buff[29:32]
        if obs1[:1] != "C":
            continue
        cbias = str2num(buff, 70, 21)
        if cbias == 0.0:
            continue
        sat = satid2no(prn)
        sys = satsys_(sat)
        sys_ix = sys2ix(sys)
        if sys_ix < 0 or sys_ix >= MAX_BIAS_SYS:
            continue
        code1 = obs2code(obs1[1:])
        if not code1:
            continue
        frq_ix = code2idx(sys, code1)
        if frq_ix < 0:
            continue
        bix1 = code_bias_ix[sys_ix][code1]
        if bix1 < 0:
            continue
        if bias == "OSB":
            nav.cbias[sat - 1][frq_ix][bix1] = cbias * 1e-9 * CLIGHT
        elif bias == "DSB":
            if obs1[1:2] != obs2[1:2]:
                continue
            code2 = obs2code(obs2[1:])
            if not code2:
                continue
            bix2 = code_bias_ix[sys_ix][code2]
            if bix2 < 0:
                continue
            if bix1 == 0:
                nav.cbias[sat - 1][frq_ix][bix2] = -cbias * 1e-9 * CLIGHT
            elif bix2 == 0:
                nav.cbias[sat - 1][frq_ix][bix1] = cbias * 1e-9 * CLIGHT
    return 1


def readdcb(file: str, nav, sta=None) -> int:
    """
    Read DCB/BIA/BSX code bias files.

    :param str file: DCB parameters file (wild-card ``*`` expanded)
    :param nav_t nav: navigation data
    :param sta: station info data to import receiver DCB (None: no use)
    :type sta: list or None
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "readdcb : file=%s\n" % file)
    init_bias_ix()
    nav.cbias = _new_cbias()
    ok = 0
    for f in expath(file, MAXEXFILE):
        if any(e in f for e in (".BIA", ".bia", ".BSX", ".bsx")):
            ok = readbiaf(f, nav)
        elif ".DCB" in f or ".dcb" in f:
            ok = readdcbf(f, nav, sta)
    return ok


def interppol(x, y, n: int) -> float:
    """
    Polynomial interpolation by Neville's algorithm.

    :param list x: x values
    :param list y: y values (overwritten)
    :param int n: number of items
    :return: interpolated value at x = 0
    :rtype: float
    """
    for j in range(1, n):
        for i in range(n - j):
            y[i] = (x[i + j] * y[i] - x[i] * y[i + 1]) / (x[i + j] - x[i])
    return y[0]


def pephpos(time, sat: int, nav, rs, dts, vare=None, varc=None) -> int:
    """
    Satellite position and clock by precise ephemeris.

    :param gtime_t time: time
    :param int sat: satellite number
    :param nav_t nav: navigation data
    :param list rs: satellite positions and velocities (ECEF) (m, m/s)
    :param list dts: satellite clock bias and drift {bias,drift} (s, s/s)
    :param vare: position variance output (m^2), as a one-element list (None: no output)
    :type vare: list or None
    :param varc: clock variance output (m^2), as a one-element list
    :type varc: list or None
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    rs[0] = rs[1] = rs[2] = dts[0] = 0.0
    pe = nav.peph
    if (
        nav.ne < NMAX + 1
        or timediff(time, pe[0].time) < -MAXDTE
        or timediff(time, pe[nav.ne - 1].time) > MAXDTE
    ):
        trace(3, "no prec ephem sat=%2d\n" % sat)
        return 0
    i, j = 0, nav.ne - 1
    while i < j:
        k = (i + j) // 2
        if timediff(pe[k].time, time) < 0.0:
            i = k + 1
        else:
            j = k
    index = 0 if i <= 0 else i - 1
    i = index - (NMAX + 1) // 2
    if i < 0:
        i = 0
    elif i + NMAX >= nav.ne:
        i = nav.ne - NMAX - 1
    t = [0.0] * (NMAX + 1)
    p = [[0.0] * (NMAX + 1) for _ in range(3)]
    for j in range(NMAX + 1):
        t[j] = timediff(pe[i + j].time, time)
        if norm(pe[i + j].pos[sat - 1], 3) <= 0.0:
            trace(3, "prec ephem outage sat=%2d\n" % sat)
            return 0
    for j in range(NMAX + 1):
        pos = pe[i + j].pos[sat - 1]
        sinl = math.sin(OMGE * t[j])
        cosl = math.cos(OMGE * t[j])
        p[0][j] = cosl * pos[0] - sinl * pos[1]
        p[1][j] = sinl * pos[0] + cosl * pos[1]
        p[2][j] = pos[2]
    for i in range(3):
        rs[i] = interppol(t, p[i], NMAX + 1)
    std = 0.0
    if vare is not None:
        s = [pe[index].std[sat - 1][i] for i in range(3)]
        std = norm(s, 3)
        if t[0] > 0.0:
            std += EXTERR_EPH * SQR(t[0]) / 2.0
        elif t[NMAX] < 0.0:
            std += EXTERR_EPH * SQR(t[NMAX]) / 2.0
        vare[0] = SQR(std)
    t0 = timediff(time, pe[index].time)
    t1 = timediff(time, pe[index + 1].time)
    c0 = pe[index].pos[sat - 1][3]
    c1 = pe[index + 1].pos[sat - 1][3]
    if t0 <= 0.0:
        dts[0] = c0
        if c0 != 0.0:
            std = pe[index].std[sat - 1][3] * CLIGHT - EXTERR_CLK * t0
    elif t1 >= 0.0:
        dts[0] = c1
        if c1 != 0.0:
            std = pe[index + 1].std[sat - 1][3] * CLIGHT + EXTERR_CLK * t1
    elif c0 != 0.0 and c1 != 0.0:
        dts[0] = (c1 * t0 - c0 * t1) / (t0 - t1)
        ii = 0 if t0 < -t1 else 1
        tt = (t0, t1)[ii]
        std = pe[index + ii].std[sat - 1][3] * CLIGHT + EXTERR_CLK * abs(tt)
    else:
        dts[0] = 0.0
    if varc is not None:
        varc[0] = SQR(std)
    return 1


def pephclk1(time, sat: int, nav, dts, varc=None) -> int:
    """
    Satellite clock by precise clock.

    :param gtime_t time: time
    :param int sat: satellite number
    :param nav_t nav: navigation data
    :param list dts: satellite clock bias and drift {bias,drift} (s, s/s)
    :param varc: clock variance output (m^2), as a one-element list
    :type varc: list or None
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    pc = nav.pclk
    if (
        nav.nc < 2
        or timediff(time, pc[0].time) < -MAXDTE
        or timediff(time, pc[nav.nc - 1].time) > MAXDTE
    ):
        trace(3, "no prec clock sat=%2d\n" % sat)
        return 0
    i, j = 0, nav.nc - 1
    while i < j:
        k = (i + j) // 2
        if timediff(pc[k].time, time) < 0.0:
            i = k + 1
        else:
            j = k
    index = 0 if i <= 0 else i - 1
    t0 = timediff(time, pc[index].time)
    t1 = timediff(time, pc[index + 1].time)
    c0 = pc[index].clk[sat - 1][0]
    c1 = pc[index + 1].clk[sat - 1][0]
    if t0 <= 0.0:
        dts[0] = c0
        if c0 == 0.0:
            return 0
        std = pc[index].std[sat - 1][0] * CLIGHT - EXTERR_CLK * t0
    elif t1 >= 0.0:
        dts[0] = c1
        if c1 == 0.0:
            return 0
        std = pc[index + 1].std[sat - 1][0] * CLIGHT + EXTERR_CLK * t1
    elif c0 != 0.0 and c1 != 0.0:
        dts[0] = (c1 * t0 - c0 * t1) / (t0 - t1)
        ii = 0 if t0 < -t1 else 1
        std = pc[index + ii].std[sat - 1][0] * CLIGHT + EXTERR_CLK * abs((t0, t1)[ii])
    else:
        trace(3, "prec clock outage sat=%2d\n" % sat)
        return 0
    if varc is not None:
        varc[0] = SQR(std)
    return 1


def pephclk(time, sat: int, nav, dts, varc=None) -> int:
    """
    Satellite clock by precise clock, or by precise ephemeris if there is none.

    :param gtime_t time: time
    :param int sat: satellite number
    :param nav_t nav: navigation data
    :param list dts: satellite clock bias and drift {bias,drift} (s, s/s)
    :param varc: clock variance output (m^2), as a one-element list
    :type varc: list or None
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    if pephclk1(time, sat, nav, dts, varc):
        return 1
    rs = [0.0] * 3
    dts2 = [0.0]
    if not pephpos(time, sat, nav, rs, dts2, None, varc):
        return 0
    if dts2[0] == 0.0:
        return 0
    dts[0] = dts2[0]
    return 1


def satantoff(time, rs, sat: int, nav, dant):
    """
    Satellite antenna phase center offset.

    :param gtime_t time: time (GPST)
    :param list rs: satellite position and velocity (ECEF) {x,y,z,vx,vy,vz} (m, m/s)
    :param int sat: satellite number
    :param nav_t nav: navigation data
    :param list dant: satellite antenna phase center offset (ECEF) {dx,dy,dz} (m)
        (iono-free LC value), output
    """
    pcv = nav.pcvs[sat - 1]
    dant[0] = dant[1] = dant[2] = 0.0
    erpv = [0.0] * 5
    rsun = [0.0] * 3
    sunmoonpos(gpst2utc(time), erpv, rsun, None)
    ez = [0.0] * 3
    es = [0.0] * 3
    ey = [0.0] * 3
    if not normv3([-rs[0], -rs[1], -rs[2]], ez):
        return
    if not normv3([rsun[i] - rs[i] for i in range(3)], es):
        return
    r = cross3(ez, es)
    if not normv3(r, ey):
        return
    ex = cross3(ey, ez)
    sys = satsys_(sat)
    if sys in (SYS_GPS, SYS_QZS):
        freq = (FREQL1, FREQL2)
    elif sys == SYS_GLO:
        freq = (sat2freq(sat, CODE_L1C, nav), sat2freq(sat, CODE_L2C, nav))
    elif sys == SYS_GAL:
        freq = (FREQL1, FREQE5b)
    elif sys == SYS_CMP:
        freq = (FREQ1_CMP, FREQ2_CMP)
    elif sys == SYS_IRN:
        freq = (FREQL5, FREQs)
    else:
        return
    C1 = SQR(freq[0]) / (SQR(freq[0]) - SQR(freq[1]))
    C2 = -SQR(freq[1]) / (SQR(freq[0]) - SQR(freq[1]))
    for i in range(3):
        dant1 = pcv.off[0][0] * ex[i] + pcv.off[0][1] * ey[i] + pcv.off[0][2] * ez[i]
        dant2 = pcv.off[1][0] * ex[i] + pcv.off[1][1] * ey[i] + pcv.off[1][2] * ez[i]
        dant[i] = C1 * dant1 + C2 * dant2


def peph2pos(time, sat: int, nav, opt: int, rs, dts, var=None) -> int:
    """
    Satellite position, velocity and clock by precise ephemeris and clock.

    :param gtime_t time: time (GPST)
    :param int sat: satellite number
    :param nav_t nav: navigation data
    :param int opt: satellite position option (0: center of mass, 1: antenna phase
        center)
    :param list rs: sat position and velocity (ECEF) {x,y,z,vx,vy,vz} (m, m/s), output
    :param list dts: sat clock {bias,drift} (s, s/s), output
    :param var: variance output (m^2), as a one-element list
    :type var: list or None
    :return: status (1: ok, 0: error or data outage)
    :rtype: int
    """
    tt = 1e-3
    if sat <= 0 or MAXSAT < sat:
        return 0
    rss = [0.0] * 3
    rst = [0.0] * 3
    dtss = [0.0]
    dtst = [0.0]
    dant = [0.0] * 3
    vare = [0.0]
    varc = [0.0]
    if not pephpos(time, sat, nav, rss, dtss, vare, varc):
        return 0
    pephclk1(time, sat, nav, dtss, varc)
    time_tt = timeadd(time, tt)
    if not pephpos(time_tt, sat, nav, rst, dtst, None, None):
        return 0
    pephclk1(time_tt, sat, nav, dtst, None)
    if opt:
        satantoff(time, rss, sat, nav, dant)
    for i in range(3):
        rs[i] = rss[i] + dant[i]
        rs[i + 3] = (rst[i] - rss[i]) / tt
    if dtss[0] != 0.0:
        dts[0] = dtss[0] - 2.0 * dot3(rs, rs[3:6]) / CLIGHT / CLIGHT
        dts[1] = (dtst[0] - dtss[0]) / tt
    else:
        dts[0] = dts[1] = 0.0
    if var is not None:
        var[0] = vare[0] + varc[0]
    return 1
