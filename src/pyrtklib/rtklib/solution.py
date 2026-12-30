"""solution.py : solution functions (port of RTKLIB solution.c).

Reads solution files (position, NMEA, solution status) and writes
solutions (lat/lon/height, x/y/z-ecef, e/n/u-baseline, NMEA) and headers.
Output functions return str (the C ``*s`` variants fill a byte buffer).

Copyright (C) 2007-2020 T.Takasu, rtklibexplorer contributors (BSD-2-Clause).
Python port for PyRTKLIB.
"""

import math
import re

from pyrtklib.rtklib.rtklib_h import (
    MAXSAT,
    D2R,
    R2D,
    PI,
    SYS_GPS,
    SYS_SBS,
    SYS_GLO,
    SYS_GAL,
    SYS_CMP,
    SYS_QZS,
    SYS_IRN,
    SOLQ_NONE,
    SOLQ_FIX,
    SOLQ_FLOAT,
    SOLQ_SBAS,
    SOLQ_DGPS,
    SOLQ_SINGLE,
    SOLQ_PPP,
    SOLQ_DR,
    MAXSOLQ,
    SOLF_LLH,
    SOLF_XYZ,
    SOLF_ENU,
    SOLF_NMEA,
    SOLF_STAT,
    SOLF_GSIF,
    TIMES_GPST,
    TIMES_UTC,
    TIMES_JST,
    COMMENTH,
    MSG_DISCONN,
    MAXSOLLEN,
    PMODE_SINGLE,
    PMODE_DGPS,
    PMODE_KINEMA,
    PMODE_FIXED,
    PMODE_MOVEB,
    sol_t,
    solopt_t,
    solstat_t,
    gtime_t,
)
from pyrtklib.rtklib.rtkcmn import (
    trace,
    f32,
    utc2gpst,
    epoch2time,
    time2epoch,
    timeadd,
    timediff,
    gpst2time,
    time2gpst,
    gpst2utc,
    time2str,
    pos2ecef,
    ecef2pos,
    ecef2enu,
    enu2ecef,
    covenu,
    covecef,
    deg2dms,
    dms2deg,
    norm,
    satsys,
    satid2no,
    screent,
    dops,
)

NMEA_TID = "GP"
MAXFIELD = 64
MAXNMEA = 256
KNOT2M = 0.514444444

nmea_sys = [SYS_GPS | SYS_SBS, SYS_GLO, SYS_GAL, SYS_CMP, SYS_QZS, SYS_IRN, 0]
nmea_tid = ["GP", "GL", "GA", "GB", "GQ", "GI", ""]
nmea_sid = [1, 2, 3, 4, 5, 6, 0]
nmea_solq = [
    SOLQ_NONE,
    SOLQ_SINGLE,
    SOLQ_DGPS,
    SOLQ_PPP,
    SOLQ_FIX,
    SOLQ_FLOAT,
    SOLQ_DR,
    SOLQ_NONE,
    SOLQ_NONE,
    SOLQ_NONE,
]


def SQR(x):
    """
    Square of a value with the sign of the value kept.

    :param float x: input value
    :return: ``x * x``, negative for negative x
    :rtype: float
    """
    return -x * x if x < 0.0 else x * x


def SQRT(x):
    """
    Square root that accepts negative values.

    :param float x: input value
    :return: square root, 0.0 if x is not positive or is NaN
    :rtype: float
    """
    return 0.0 if (x < 0.0 or math.isnan(x)) else math.sqrt(x)


_FLT_RE = re.compile(
    r"\s*([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?|[+-]?(?:inf|nan)\w*)", re.I
)
_INT_RE = re.compile(r"\s*([+-]?\d+)")


def atof(s):
    """
    Convert text to a number, as the C atof().

    :param str s: text
    :return: number (0.0: error)
    :rtype: float
    """
    m = _FLT_RE.match(s)
    if not m:
        return 0.0
    try:
        return float(m.group(1))
    except ValueError:
        return 0.0


def atoi(s):
    """
    Convert text to an integer, as the C atoi().

    :param s: text
    :return: integer (0: error)
    :rtype: int
    """
    m = _INT_RE.match(s)
    return int(m.group(1)) if m else 0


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


def tonum(buff, sep):
    """
    Separate fields into numbers.

    :param str buff: text
    :param str sep: field separator
    :return: numbers
    :rtype: list
    """
    v = []
    p = 0
    ln = len(sep)
    while len(v) < MAXFIELD:
        q = buff.find(sep, p) if ln else -1
        fld = buff[p:q] if q >= 0 else buff[p:]
        if fld:
            v.append(atof(fld))
        if q < 0:
            break
        p = q + ln
    return v


def sqvar(covar):
    """
    Square root of a covariance with its sign kept.

    :param float covar: covariance
    :return: signed square root
    :rtype: float
    """
    return -math.sqrt(-covar) if covar < 0.0 else math.sqrt(covar)


def dmm2deg(dmm):
    """
    Convert ddmm.mm in NMEA format to deg.

    :param float dmm: angle in ddmm.mm format
    :return: angle (deg)
    :rtype: float
    """
    return math.floor(dmm / 100.0) + math.fmod(dmm, 100.0) / 60.0


def septime(t):
    """
    Split a time in hhmmss.ss format.

    :param float t: time as a number
    :return: (hours or first field, minutes, seconds)
    :rtype: tuple
    """
    t1 = math.floor(t / 10000.0)
    t -= t1 * 10000.0
    t2 = math.floor(t / 100.0)
    t3 = t - t2 * 100.0
    return t1, t2, t3


def soltocov(sol):
    """
    Solution to covariance.

    :param sol_t sol: solution
    :return: covariance matrix (3 x 3)
    :rtype: list
    """
    P = [0.0] * 9
    P[0] = sol.qr[0]
    P[4] = sol.qr[1]
    P[8] = sol.qr[2]
    P[1] = P[3] = sol.qr[3]
    P[5] = P[7] = sol.qr[4]
    P[2] = P[6] = sol.qr[5]
    return P


def covtosol(P, sol):
    """
    Covariance to solution.

    :param list P: covariance matrix
    :param sol_t sol: solution
    """
    sol.qr[0] = f32(P[0])
    sol.qr[1] = f32(P[4])
    sol.qr[2] = f32(P[8])
    sol.qr[3] = f32(P[1])
    sol.qr[4] = f32(P[5])
    sol.qr[5] = f32(P[2])


def soltocov_vel(sol):
    """
    Solution to velocity covariance.

    :param sol_t sol: solution
    :return: covariance matrix (3 x 3)
    :rtype: list
    """
    P = [0.0] * 9
    P[0] = sol.qv[0]
    P[4] = sol.qv[1]
    P[8] = sol.qv[2]
    P[1] = P[3] = sol.qv[3]
    P[5] = P[7] = sol.qv[4]
    P[2] = P[6] = sol.qv[5]
    return P


def covtosol_vel(P, sol):
    """
    Velocity covariance to solution.

    :param list P: covariance matrix
    :param sol_t sol: solution
    """
    sol.qv[0] = f32(P[0])
    sol.qv[1] = f32(P[4])
    sol.qv[2] = f32(P[8])
    sol.qv[3] = f32(P[1])
    sol.qv[4] = f32(P[5])
    sol.qv[5] = f32(P[2])


def _ch(s, default):
    return s[0] if s else "\0" if s == "" else default


def decode_nmearmc(val, sol):
    """
    Decode NMEA RMC (Recommended Minimum Specific GNSS Data) sentence.

    :param list val: field values
    :param sol_t sol: solution
    :return: status (0: error, 2: position without height)
    :rtype: int
    """
    tod = lat = lon = vel = dir_ = date = ang = 0.0
    act, ns, ew, mew, mode = " ", "N", "E", "E", "A"
    trace(4, "decode_nmearmc: n=%d\n" % len(val))
    for i, v in enumerate(val):
        c = v[0] if v else "\0"
        if i == 0:
            tod = atof(v)
        elif i == 1:
            act = c
        elif i == 2:
            lat = atof(v)
        elif i == 3:
            ns = c
        elif i == 4:
            lon = atof(v)
        elif i == 5:
            ew = c
        elif i == 6:
            vel = atof(v)
        elif i == 7:
            dir_ = atof(v)
        elif i == 8:
            date = atof(v)
        elif i == 9:
            ang = atof(v)
        elif i == 10:
            mew = c
        elif i == 11:
            mode = c
    if act not in "AV" or ns not in "NS" or ew not in "EW" or "\0" in (act, ns, ew):
        trace(3, "invalid nmea rmc format\n")
        return 0
    pos = [
        (-1.0 if ns == "S" else 1.0) * dmm2deg(lat) * D2R,
        (-1.0 if ew == "W" else 1.0) * dmm2deg(lon) * D2R,
        0.0,
    ]
    ep = [0.0] * 6
    ep[2], ep[1], ep[0] = septime(date)
    ep[3], ep[4], ep[5] = septime(tod)
    ep[0] += 2000.0 if ep[0] < 80.0 else 1900.0
    sol.time = utc2gpst(epoch2time(ep))
    sol.rr[0:3] = pos2ecef(pos)
    sol.stat = SOLQ_DGPS if mode == "D" else SOLQ_SINGLE
    sol.ns = 0
    sol.type = 0
    trace(
        5,
        "decode_nmearmc: %s rr=%.3f %.3f %.3f stat=%d ns=%d "
        "vel=%.2f dir=%.0f ang=%.0f mew=%c mode=%c\n"
        % (
            time2str(sol.time, 0),
            sol.rr[0],
            sol.rr[1],
            sol.rr[2],
            sol.stat,
            sol.ns,
            vel,
            dir_,
            ang,
            mew,
            mode,
        ),
    )
    return 2


def decode_nmeazda(val, sol):
    """
    Decode NMEA ZDA (Time and Date) sentence.

    :param list val: field values
    :param sol_t sol: solution
    :return: status (0: error, 2: time)
    :rtype: int
    """
    tod = 0.0
    ep = [0.0] * 6
    trace(4, "decode_nmeazda: n=%d\n" % len(val))
    for i, v in enumerate(val):
        if i == 0:
            tod = atof(v)
        elif i == 1:
            ep[2] = atof(v)
        elif i == 2:
            ep[1] = atof(v)
        elif i == 3:
            ep[0] = atof(v)
    ep[3], ep[4], ep[5] = septime(tod)
    sol.time = utc2gpst(epoch2time(ep))
    sol.ns = 0
    trace(5, "decode_nmeazda: %s\n" % time2str(sol.time, 0))
    return 2


def decode_nmeagga(val, sol):
    """
    Decode NMEA GGA (Global Positioning System Fix Data) sentence.

    :param list val: field values
    :param sol_t sol: solution
    :return: status (0: error, 1: solution)
    :rtype: int
    """
    tod = lat = lon = hdop = alt = msl = age = 0.0
    ns, ew, ua, um = "N", "E", " ", " "
    solq = nrcv = 0
    trace(4, "decode_nmeagga: n=%d\n" % len(val))
    for i, v in enumerate(val):
        c = v[0] if v else "\0"
        if i == 0:
            tod = atof(v)
        elif i == 1:
            lat = atof(v)
        elif i == 2:
            ns = c
        elif i == 3:
            lon = atof(v)
        elif i == 4:
            ew = c
        elif i == 5:
            solq = atoi(v)
        elif i == 6:
            nrcv = atoi(v)
        elif i == 7:
            hdop = atof(v)
        elif i == 8:
            alt = atof(v)
        elif i == 9:
            ua = c
        elif i == 10:
            msl = atof(v)
        elif i == 11:
            um = c
        elif i == 12:
            age = atof(v)
    if ns not in ("N", "S") or ew not in ("E", "W"):
        trace(3, "invalid nmea gga format\n")
        return 0
    if sol.time.time == 0:
        trace(3, "no date info for nmea gga\n")
        return 0
    pos = [
        (1.0 if ns == "N" else -1.0) * dmm2deg(lat) * D2R,
        (1.0 if ew == "E" else -1.0) * dmm2deg(lon) * D2R,
        alt + msl,
    ]
    ep = time2epoch(sol.time)
    ep[3], ep[4], ep[5] = septime(tod)
    time = utc2gpst(epoch2time(ep))
    tt = timediff(time, sol.time)
    if tt < -43200.0:
        sol.time = timeadd(time, 86400.0)
    elif tt > 43200.0:
        sol.time = timeadd(time, -86400.0)
    else:
        sol.time = time
    sol.rr[0:3] = pos2ecef(pos)
    sol.stat = nmea_solq[solq] if 0 <= solq <= 8 else SOLQ_NONE
    sol.ns = nrcv & 0xFF
    sol.age = f32(age)
    sol.type = 0
    trace(
        5,
        "decode_nmeagga: %s rr=%.3f %.3f %.3f stat=%d ns=%d hdop=%.1f ua=%c um=%c\n"
        % (
            time2str(sol.time, 0),
            sol.rr[0],
            sol.rr[1],
            sol.rr[2],
            sol.stat,
            sol.ns,
            hdop,
            ua,
            um,
        ),
    )
    return 1


def test_nmea(buff):
    """
    Test NMEA sentence header.

    :param str buff: text line
    :return: 1 for an NMEA sentence, otherwise 0
    :rtype: int
    """
    if len(buff) < 6 or buff[0] != "$":
        return 0
    return (
        1 if buff[1:3] in ("GP", "GA", "GL", "GN", "GB", "GQ", "GI", "BD", "QZ") else 0
    )


def test_solstat(buff):
    """
    Test solution status message header.

    :param str buff: text line
    :return: 1 for a solution status record, otherwise 0
    :rtype: int
    """
    if len(buff) < 7 or buff[0] != "$":
        return 0
    b = buff[1:]
    for h in ("POS", "VELACC", "CLK", "ION", "TROP", "HWBIAS", "TRPG", "AMB", "SAT"):
        if b.startswith(h):
            return 1
    return 0


def decode_nmea(buff, sol):
    """
    Decode NMEA sentence.

    :param str buff: text line
    :param sol_t sol: solution
    :return: status (0: error, 1: solution, 2: other data)
    :rtype: int
    """
    trace(4, "decode_nmea: buff=%s\n" % buff)
    val = []
    p = 0
    while p < len(buff) and len(val) < MAXFIELD:
        q = buff.find(",", p)
        if q < 0:
            q = buff.find("*", p)
        if q < 0:
            break
        val.append(buff[p:q])
        p = q + 1
    if len(val) < 1:
        return 0
    head = val[0][3:]
    if head == "RMC":
        return decode_nmearmc(val[1:], sol)
    if head == "ZDA":
        return decode_nmeazda(val[1:], sol)
    if head == "GGA":
        return decode_nmeagga(val[1:], sol)
    return 0


_F = r"\s*([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)"


def decode_soltime(buff, opt):
    """
    Decode the time of a solution record.

    :param str buff: text line
    :param solopt_t opt: solution options
    :return: (rest of the text (None: error), time)
    :rtype: tuple
    """
    trace(4, "decode_soltime:\n")
    if opt.posf == SOLF_STAT:
        return buff, None
    sep = opt2sep(opt)
    if opt.posf == SOLF_GSIF:
        m = re.match(_F + _F + _F + _F + ":" + _F + ":" + _F, buff)
        if not m:
            return None, None
        v = [float(x) for x in m.groups()]
        time = timeadd(epoch2time(v), -12.0 * 3600.0)
        return _after_time(buff, sep), time
    m = re.match(_F + "/" + _F + "/" + _F + _F + ":" + _F + ":" + _F, buff)
    if m:
        v = [float(x) for x in m.groups()]
        if v[0] < 100.0:
            v[0] += 2000.0 if v[0] < 80.0 else 1900.0
        time = epoch2time(v)
        if opt.times == TIMES_UTC:
            time = utc2gpst(time)
        elif opt.times == TIMES_JST:
            time = utc2gpst(timeadd(time, -9 * 3600.0))
        return _after_time(buff, sep), time
    v = []
    p = 0
    ln = len(sep)
    while len(v) < 2:
        q = buff.find(sep, p)
        if q < 0:
            return None, None
        mm = re.match(_F, buff[p:q])
        if mm:
            v.append(float(mm.group(1)))
        p = q + ln
    if 0.0 <= v[0] <= 3000.0 and 0.0 <= v[1] < 604800.0:
        return buff[p:], gpst2time(int(v[0]), v[1])
    return None, None


def _after_time(buff, sep):
    p = buff.find(":")
    if p < 0:
        return None
    p = buff.find(":", p + 1)
    if p < 0:
        return None
    p += 1
    while p < len(buff) and (buff[p].isdigit() or buff[p] == "."):
        p += 1
    q = buff.find(sep, p)
    return buff[q + len(sep) :] if q >= 0 else None


def _u8(v):
    return int(v) & 0xFF


def decode_solxyz(buff, opt, sol):
    """
    Decode x/y/z-ECEF.

    :param str buff: text line
    :param solopt_t opt: solution options
    :param sol_t sol: solution
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_solxyz:\n")
    val = tonum(buff, opt2sep(opt))
    n = len(val)
    if n < 3:
        return 0
    P = [0.0] * 9
    i = 0
    for j in range(3):
        sol.rr[j] = val[i]
        i += 1
    if i < n:
        sol.stat = _u8(val[i])
        i += 1
    if i < n:
        sol.ns = _u8(val[i])
        i += 1
    if i + 3 <= n:
        P[0] = SQR(val[i])
        P[4] = SQR(val[i + 1])
        P[8] = SQR(val[i + 2])
        i += 3
        if i + 3 <= n:
            P[1] = P[3] = SQR(val[i])
            P[5] = P[7] = SQR(val[i + 1])
            P[2] = P[6] = SQR(val[i + 2])
            i += 3
        covtosol(P, sol)
    if i < n:
        sol.age = f32(val[i])
        i += 1
    if i < n:
        sol.ratio = f32(val[i])
        i += 1
    if i + 3 <= n:
        for j in range(3):
            sol.rr[j + 3] = val[i]
            i += 1
    if i + 3 <= n:
        P = [0.0] * 9
        P[0] = SQR(val[i])
        P[4] = SQR(val[i + 1])
        P[8] = SQR(val[i + 2])
        i += 3
        if i + 3 < n:
            P[1] = P[3] = SQR(val[i])
            P[5] = P[7] = SQR(val[i + 1])
            P[2] = P[6] = SQR(val[i + 2])
            i += 3
        covtosol_vel(P, sol)
    sol.type = 0
    if MAXSOLQ < sol.stat:
        sol.stat = SOLQ_NONE
    return 1


def decode_solllh(buff, opt, sol):
    """
    Decode lat/lon/height.

    :param str buff: text line
    :param solopt_t opt: solution options
    :param sol_t sol: solution
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_solllh:\n")
    val = tonum(buff, opt2sep(opt))
    n = len(val)
    Q = [0.0] * 9
    i = 0
    if not opt.degf:
        if n < 3:
            return 0
        pos = [val[0] * D2R, val[1] * D2R, val[2]]
        i = 3
    else:
        if n < 7:
            return 0
        pos = [dms2deg(val[0:3]) * D2R, dms2deg(val[3:6]) * D2R, val[6]]
        i = 7
    sol.rr[0:3] = pos2ecef(pos)
    if i < n:
        sol.stat = _u8(val[i])
        i += 1
    if i < n:
        sol.ns = _u8(val[i])
        i += 1
    if i + 3 <= n:
        Q[4] = SQR(val[i])
        Q[0] = SQR(val[i + 1])
        Q[8] = SQR(val[i + 2])
        i += 3
        if i + 3 < n:
            Q[1] = Q[3] = SQR(val[i])
            Q[2] = Q[6] = SQR(val[i + 1])
            Q[5] = Q[7] = SQR(val[i + 2])
            i += 3
        covtosol(covecef(pos, Q), sol)
    if i < n:
        sol.age = f32(val[i])
        i += 1
    if i < n:
        sol.ratio = f32(val[i])
        i += 1
    if i + 3 <= n:
        vel = [val[i + 1], val[i], val[i + 2]]
        i += 3
        sol.rr[3:6] = enu2ecef(pos, vel)
    if i + 3 <= n:
        Q = [0.0] * 9
        Q[4] = SQR(val[i])
        Q[0] = SQR(val[i + 1])
        Q[8] = SQR(val[i + 2])
        i += 3
        if i + 3 <= n:
            Q[1] = Q[3] = SQR(val[i])
            Q[2] = Q[6] = SQR(val[i + 1])
            Q[5] = Q[7] = SQR(val[i + 2])
            i += 3
        covtosol_vel(covecef(pos, Q), sol)
    sol.type = 0
    if MAXSOLQ < sol.stat:
        sol.stat = SOLQ_NONE
    return 1


def decode_solenu(buff, opt, sol):
    """
    Decode e/n/u-baseline.

    :param str buff: text line
    :param solopt_t opt: solution options
    :param sol_t sol: solution
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_solenu:\n")
    val = tonum(buff, opt2sep(opt))
    n = len(val)
    if n < 3:
        return 0
    Q = [0.0] * 9
    i = 0
    for j in range(3):
        sol.rr[j] = val[i]
        i += 1
    if i < n:
        sol.stat = _u8(val[i])
        i += 1
    if i < n:
        sol.ns = _u8(val[i])
        i += 1
    if i + 3 <= n:
        Q[0] = SQR(val[i])
        Q[4] = SQR(val[i + 1])
        Q[8] = SQR(val[i + 2])
        i += 3
        if i + 3 <= n:
            Q[1] = Q[3] = SQR(val[i])
            Q[5] = Q[7] = SQR(val[i + 1])
            Q[2] = Q[6] = SQR(val[i + 2])
            i += 3
        covtosol(Q, sol)
    if i < n:
        sol.age = f32(val[i])
        i += 1
    if i < n:
        sol.ratio = f32(val[i])
        i += 1
    if i + 3 <= n:
        for j in range(3):
            sol.rr[j + 3] = val[i]
            i += 1
    if i + 3 <= n:
        Q = [0.0] * 9
        Q[0] = val[i] * val[i]
        Q[4] = val[i + 1] * val[i + 1]
        Q[8] = val[i + 2] * val[i + 2]
        i += 3
        if i + 3 <= n:
            Q[1] = Q[3] = SQR(val[i])
            Q[5] = Q[7] = SQR(val[i + 1])
            Q[2] = Q[6] = SQR(val[i + 2])
            i += 3
        covtosol_vel(Q, sol)
    sol.type = 1
    if MAXSOLQ < sol.stat:
        sol.stat = SOLQ_NONE
    return 1


def _sscanf(buff, prefix, kinds):
    """minimal sscanf: prefix literal then comma-separated %d/%lf fields"""
    if not buff.startswith(prefix):
        return []
    out = []
    p = len(prefix)
    for i, k in enumerate(kinds):
        if i > 0:
            if p >= len(buff) or buff[p] != ",":
                break
            p += 1
        m = (_INT_RE if k == "d" else _FLT_RE).match(buff, p)
        if not m:
            break
        out.append(int(m.group(1)) if k == "d" else float(m.group(1)))
        p = m.end()
    return out


def decode_solsss(buff, sol):
    """
    Decode solution status.

    :param str buff: text line
    :param sol_t sol: solution
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_solsss:\n")
    v = _sscanf(buff, "$POS,", "dfdffffff")
    if len(v) < 6:
        return 0
    week, tow, solq = v[0], v[1], v[2]
    pos = v[3:6]
    std = (v[6:9] + [0.0, 0.0, 0.0])[:3]
    if week <= 0 or norm(pos, 3) <= 0.0 or solq == SOLQ_NONE:
        return 0
    sol.time = gpst2time(week, tow)
    for i in range(6):
        sol.rr[i] = pos[i] if i < 3 else 0.0
        sol.qr[i] = f32(SQR(std[i])) if i < 3 else 0.0
        sol.dtr[i] = 0.0
    sol.ns = 0
    sol.age = sol.ratio = sol.thres = 0.0
    sol.type = 0
    sol.stat = solq
    return 1


def decode_solgsi(buff, opt, sol):  # pylint: disable=unused-argument
    """
    Decode GSI F solution.

    :param str buff: text line
    :param solopt_t opt: solution options
    :param sol_t sol: solution
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_solgsi:\n")
    val = tonum(buff, " ")
    if len(val) < 3:
        return 0
    for j in range(3):
        sol.rr[j] = val[j]
    sol.stat = SOLQ_FIX
    return 1


def decode_solpos(buff, opt, sol):
    """
    Decode solution position.

    :param str buff: text line
    :param solopt_t opt: solution options
    :param sol_t sol: solution
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_solpos: buff=%s\n" % buff)
    s0 = sol_t()
    sol.__dict__.update(s0.__dict__)
    p, time = decode_soltime(buff, opt)
    if p is None:
        return 0
    if time is not None:
        sol.time = time
    if opt.posf == SOLF_XYZ:
        return decode_solxyz(p, opt, sol)
    if opt.posf == SOLF_LLH:
        return decode_solllh(p, opt, sol)
    if opt.posf == SOLF_ENU:
        return decode_solenu(p, opt, sol)
    if opt.posf == SOLF_GSIF:
        return decode_solgsi(p, opt, sol)
    return 0


def decode_refpos(buff, opt, rb):
    """
    Decode reference position.

    :param str buff: text line
    :param solopt_t opt: solution options
    :param list rb: base position (ECEF) (m)
    """
    trace(3, "decode_refpos: buff=%s\n" % buff)
    val = tonum(buff, opt2sep(opt))
    n = len(val)
    if n < 3:
        return
    if opt.posf == SOLF_XYZ:
        for i in range(3):
            rb[i] = val[i]
    elif opt.degf == 0:
        rb[0:3] = pos2ecef([val[0] * D2R, val[1] * D2R, val[2]])
    elif opt.degf == 1 and n >= 7:
        rb[0:3] = pos2ecef([dms2deg(val[0:3]) * D2R, dms2deg(val[3:6]) * D2R, val[6]])


def decode_sol(buff, opt, sol, rb):
    """
    Decode solution.

    :param str buff: text line
    :param solopt_t opt: solution options
    :param sol_t sol: solution
    :param list rb: base position (ECEF) (m)
    :return: status (0: error, 1: solution, 2: other data)
    :rtype: int
    """
    trace(4, "decode_sol: buff=%s\n" % buff)
    if test_nmea(buff):
        return decode_nmea(buff, sol)
    if test_solstat(buff):
        return decode_solsss(buff, sol)
    if buff.startswith(COMMENTH):
        if "ref pos" not in buff and "slave pos" not in buff:
            return 0
        p = buff.find(":")
        if p < 0:
            return 0
        decode_refpos(buff[p + 1 :], opt, rb)
        return 0
    return decode_solpos(buff, opt, sol)


def decode_solopt(buff, opt):
    """
    Decode solution options.

    :param str buff: text line
    :param solopt_t opt: solution options
    """
    trace(4, "decode_solhead: buff=%s\n" % buff)
    if not buff.startswith(COMMENTH) and not buff.startswith("+"):
        return
    if "GPST" in buff:
        opt.times = TIMES_GPST
    elif "UTC" in buff:
        opt.times = TIMES_UTC
    elif "JST" in buff:
        opt.times = TIMES_JST
    for key, posf, degf, off in (
        ("x-ecef(m)", SOLF_XYZ, 0, 9),
        ("latitude(d'\")", SOLF_LLH, 1, 14),
        ("latitude(deg)", SOLF_LLH, 0, 13),
        ("e-baseline(m)", SOLF_ENU, 0, 13),
    ):
        p = buff.find(key)
        if p >= 0:
            opt.posf = posf
            opt.degf = degf
            opt.sep = buff[p + off : p + off + 1]
            return
    if "+SITE/INF" in buff:
        opt.times = TIMES_GPST
        opt.posf = SOLF_GSIF
        opt.degf = 0
        opt.sep = " "


def readsolopt(fp, opt):
    """
    Read solution option.

    :param file fp: file object
    :param solopt_t opt: solution options
    """
    trace(3, "readsolopt:\n")
    for _ in range(100):
        line = fp.readline(MAXSOLLEN)
        if not line:
            break
        decode_solopt(line.decode("latin-1"), opt)


def inputsol(data, ts, te, tint, qflag, opt, solbuf):
    """
    Input one byte of a solution stream.

    :param int data: byte value
    :param gtime_t ts: start time (ts.time==0: from start)
    :param gtime_t te: end time (te.time==0: to end)
    :param float tint: time interval (0: all)
    :param int qflag: quality flag (0: all)
    :param solopt_t opt: solution options
    :param solbuf_t solbuf: solution buffer
    :return: status (1: solution received, 0: no solution, -1: disconnect received)
    :rtype: int
    """
    trace(4, "inputsol: data=0x%02x\n" % data)
    printable = 0x20 <= data < 0x7F
    if data == ord("$") or (not printable and data not in (0x0D, 0x0A)):
        solbuf.nb = 0
        solbuf.buff = bytearray()
    if data not in (0x0D, 0x0A):
        solbuf.buff.append(data)
        solbuf.nb += 1
    if data != 0x0A and solbuf.nb < MAXSOLLEN:
        return 0
    line = bytes(solbuf.buff).split(b"\0")[0].decode("latin-1")
    solbuf.nb = 0
    solbuf.buff = bytearray()
    if line.startswith(MSG_DISCONN[:-2]):
        trace(3, "disconnect received\n")
        return -1
    sol = sol_t()
    sol.time = solbuf.time
    stat = decode_sol(line, opt, sol, solbuf.rb)
    if stat > 0:
        solbuf.time = sol.time
        if stat != 1:
            return 0
    if (
        stat != 1
        or not screent(sol.time, ts, te, tint)
        or (qflag and sol.stat != qflag)
    ):
        return 0
    return addsol(solbuf, sol)


def readsoldata(fp, ts, te, tint, qflag, opt, solbuf):
    """
    Read solution data.

    :param file fp: file object
    :param gtime_t ts: start time (time.time == 0: no limit)
    :param gtime_t te: end time (time.time == 0: no limit)
    :param float tint: time interval (s) (0: all)
    :param int qflag: quality flag (0: all)
    :param solopt_t opt: solution options
    :param solbuf_t solbuf: solution buffer
    :return: status (1: ok, 0: no data)
    :rtype: int
    """
    trace(3, "readsoldata:\n")
    for c in fp.read():
        inputsol(c, ts, te, tint, qflag, opt, solbuf)
    return 1 if solbuf.n > 0 else 0


def sort_solbuf(solbuf):
    """
    Sort solution data.

    :param solbuf_t solbuf: solution buffer
    :return: status (1: ok, 0: no data)
    :rtype: int
    """
    trace(4, "sort_solbuf: n=%d\n" % solbuf.n)
    if solbuf.n <= 0:
        return 0
    del solbuf.data[solbuf.n :]
    solbuf.data.sort(key=lambda s: s.time.time + s.time.sec)
    solbuf.nmax = solbuf.n
    solbuf.start = 0
    solbuf.end = solbuf.n - 1
    return 1


def readsolt(files, nfile, ts, te, tint, qflag, mean, solbuf):
    """
    Read solution files in a time window.

    :param list files: solution files
    :param int nfile: number of files
    :param gtime_t ts: start time (time.time == 0: no limit)
    :param gtime_t te: end time (time.time == 0: no limit)
    :param float tint: time interval (s) (0: all)
    :param int qflag: quality flag (0: all)
    :param int mean: calculate the mean when true
    :param solbuf_t solbuf: solution buffer, output
    :return: status (1: ok, 0: no data or error)
    :rtype: int
    """
    trace(3, "readsolt: nfile=%d\n" % nfile)
    opt = solopt_t()
    initsolbuf(solbuf, 0, 0)
    for i in range(nfile):
        try:
            fp = open(files[i], "rb")
        except OSError:
            trace(2, "readsolt: file open error %s\n" % files[i])
            continue
        with fp:
            readsolopt(fp, opt)
            fp.seek(0)
            if not readsoldata(fp, ts, te, tint, qflag, opt, solbuf):
                trace(2, "readsolt: no solution in %s\n" % files[i])
    if solbuf.n <= 1:
        return 1
    if mean:
        rr = [0.0] * 3
        for i in range(3):
            for j in range(solbuf.n):
                rr[i] += solbuf.data[j].rr[i]
            rr[i] /= solbuf.n
        last = solbuf.data[solbuf.n - 1]
        last.rr[0:3] = rr
        solbuf.data = [last]
        solbuf.nmax = solbuf.n = 1
        solbuf.start = 0
        solbuf.end = 1
        return 1
    return sort_solbuf(solbuf)


def readsol(files, nfile, sol):
    """
    Read solution files.

    :param list files: file paths
    :param int nfile: number of files
    :param sol_t sol: solution
    :return: status (1: ok, 0: no data or error)
    :rtype: int
    """
    trace(3, "readsol: nfile=%d\n" % nfile)
    return readsolt(files, nfile, gtime_t(), gtime_t(), 0.0, 0, 0, sol)


def addsol(solbuf, sol):
    """
    Add solution data to solution buffer.

    :param solbuf_t solbuf: solution buffer
    :param sol_t sol: solution data
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "addsol:\n")
    if solbuf.cyclic:
        if solbuf.nmax <= 1:
            return 0
        solbuf.data[solbuf.end] = sol
        solbuf.end += 1
        if solbuf.end >= solbuf.nmax:
            solbuf.end = 0
        if solbuf.start == solbuf.end:
            solbuf.start += 1
            if solbuf.start >= solbuf.nmax:
                solbuf.start = 0
        else:
            solbuf.n += 1
        return 1
    solbuf.data.append(sol)
    solbuf.n += 1
    if solbuf.n > solbuf.nmax:
        solbuf.nmax = 8192 if solbuf.nmax == 0 else solbuf.nmax * 2
    return 1


def getsol(solbuf, index):
    """
    Get solution data from solution buffer.

    :param solbuf_t solbuf: solution buffer
    :param int index: index of solution (0...)
    :return: solution data pointer (None: no solution, out of range)
    :rtype: sol_t or None
    """
    trace(4, "getsol: index=%d\n" % index)
    if index < 0 or solbuf.n <= index:
        return None
    index = solbuf.start + index
    if index >= solbuf.nmax:
        index -= solbuf.nmax
    return solbuf.data[index]


def initsolbuf(solbuf, cyclic, nmax):
    """
    Initialize solution buffer.

    :param solbuf_t solbuf: solution buffer
    :param int cyclic: solution data buffer type (0: linear, 1: cyclic)
    :param int nmax: initial number of solution data
    """
    trace(3, "initsolbuf: cyclic=%d nmax=%d\n" % (cyclic, nmax))
    solbuf.n = solbuf.nmax = solbuf.start = solbuf.end = solbuf.nb = 0
    solbuf.cyclic = cyclic
    solbuf.data = []
    solbuf.buff = bytearray()
    solbuf.rb = [0.0] * 3
    if cyclic:
        nmax = max(nmax, 2)
        solbuf.data = [sol_t() for _ in range(nmax)]
        solbuf.nmax = nmax


def freesolbuf(solbuf):
    """
    Free solution.

    :param solbuf_t solbuf: solution buffer
    """
    trace(3, "freesolbuf: n=%d\n" % solbuf.n)
    solbuf.data = []
    solbuf.n = solbuf.nmax = solbuf.start = solbuf.end = solbuf.nb = 0
    solbuf.rb = [0.0] * 3


def freesolstatbuf(solstatbuf):
    """
    Free the solution status buffer.

    :param solstatbuf_t solstatbuf: solution status buffer
    """
    trace(3, "freesolstatbuf: n=%d\n" % solstatbuf.n)
    solstatbuf.n = solstatbuf.nmax = 0
    solstatbuf.data = []


def sort_solstat(statbuf):
    """
    Sort solution data.

    :param solstatbuf_t statbuf: solution status buffer
    :return: status (1: ok, 0: no data)
    :rtype: int
    """
    trace(4, "sort_solstat: n=%d\n" % statbuf.n)
    if statbuf.n <= 0:
        return 0
    statbuf.data.sort(key=lambda s: (s.time.time + s.time.sec, s.sat, s.frq))
    statbuf.nmax = statbuf.n
    return 1


_SAT_RE = re.compile(
    r"\$SAT"
    + r"\s*([+-]?\d+)"
    + _F
    + r"\s*(\S{1,7})"
    + r"\s*([+-]?\d+)"
    + _F * 4
    + r"\s*([+-]?\d+)"
    + _F
    + (r"\s*([+-]?\d+)") * 5
    + r"(?:\s*([+-]?\d+))?"
)


def decode_solstat(buff):
    """
    Decode a satellite record of a solution status file.

    :param str buff: text line
    :return: solution status, or None on error
    :rtype: solstat_t or None
    """
    trace(4, "decode_solstat: buff=%s\n" % buff)
    if not buff.startswith("$SAT"):
        return None
    m = _SAT_RE.match(buff.replace(",", " "))
    if not m:
        trace(2, "invalid format of solution status: %s\n" % buff)
        return None
    g = m.groups()
    week, tow, id_, frq = int(g[0]), float(g[1]), g[2], int(g[3])
    az, el, resp, resc = (float(x) for x in g[4:8])
    vsat, snr, fix, slip, lock, outc, slipc = (
        int(g[8]),
        float(g[9]),
        int(g[10]),
        int(g[11]),
        int(g[12]),
        int(g[13]),
        int(g[14]),
    )
    rejc = int(g[15]) if g[15] is not None else 0
    sat = satid2no(id_)
    if sat <= 0:
        trace(2, "invalid satellite in solution status: %s\n" % id_)
        return None
    st = solstat_t()
    st.time = gpst2time(week, tow)
    st.sat = sat & 0xFF
    st.frq = frq & 0xFF
    st.az = f32(az * D2R)
    st.el = f32(el * D2R)
    st.resp = f32(resp)
    st.resc = f32(resc)
    st.flag = ((vsat << 5) + (slip << 3) + fix) & 0xFF
    st.snr = f32(snr)
    st.lock = lock & 0xFFFF
    st.outc = outc & 0xFFFF
    st.slipc = slipc & 0xFFFF
    st.rejc = rejc & 0xFFFF
    return st


def addsolstat(statbuf, stat):
    """
    Add solution status data.

    :param solstatbuf_t statbuf: solution status buffer
    :param solstat_t stat: solution status record
    """
    statbuf.data.append(stat)
    statbuf.n = len(statbuf.data)


def readsolstatdata(fp, ts, te, tint, statbuf):
    """
    Read solution status data.

    :param file fp: file object
    :param gtime_t ts: start time (time.time == 0: no limit)
    :param gtime_t te: end time (time.time == 0: no limit)
    :param float tint: time interval (s) (0: all)
    :param solstatbuf_t statbuf: solution status buffer
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "readsolstatdata:\n")
    while True:
        buff = fp.readline(MAXSOLLEN)
        if not buff:
            break
        stat = decode_solstat(buff)
        if stat is None:
            continue
        if screent(stat.time, ts, te, tint):
            addsolstat(statbuf, stat)
    return 1 if statbuf.n > 0 else 0


def readsolstatt(files, nfile, ts, te, tint, statbuf):
    """
    Read solution status.

    :param list files: solution status files
    :param int nfile: number of files
    :param gtime_t ts: start time (time.time == 0: no limit)
    :param gtime_t te: end time (time.time == 0: no limit)
    :param float tint: time interval (s) (0: all)
    :param solstatbuf_t statbuf: solution status buffer, output
    :return: status (1: ok, 0: no data or error)
    :rtype: int
    """
    trace(3, "readsolstatt: nfile=%d\n" % nfile)
    statbuf.n = statbuf.nmax = 0
    statbuf.data = []
    for i in range(nfile):
        path = files[i] if files[i].endswith(".stat") else files[i] + ".stat"
        try:
            fp = open(path, "r", encoding="latin-1")
        except OSError:
            trace(2, "readsolstatt: file open error %s\n" % path)
            continue
        with fp:
            if not readsolstatdata(fp, ts, te, tint, statbuf):
                trace(2, "readsolstatt: no solution in %s\n" % path)
    return sort_solstat(statbuf)


def readsolstat(files, nfile, statbuf):
    """
    Read solution status files.

    :param list files: file paths
    :param int nfile: number of files
    :param solstatbuf_t statbuf: solution status buffer
    :return: status (1: ok, 0: no data)
    :rtype: int
    """
    trace(3, "readsolstat: nfile=%d\n" % nfile)
    return readsolstatt(files, nfile, gtime_t(), gtime_t(), 0.0, statbuf)


# output -----------------------------------------------------------------------


def outecef(s, sol, opt):
    """
    Output solution as the form of x/y/z-ECEF.

    :param str s: time text
    :param sol_t sol: solution
    :param solopt_t opt: solution options
    :return: solution text
    :rtype: str
    """
    sep = opt2sep(opt)
    trace(4, "outecef:\n")
    out = (
        "%s%s%14.4f%s%14.4f%s%14.4f%s%3d%s%3d%s%8.4f%s%8.4f%s%8.4f%s"
        "%8.4f%s%8.4f%s%8.4f%s%6.2f%s%6.1f"
    ) % (
        s,
        sep,
        sol.rr[0],
        sep,
        sol.rr[1],
        sep,
        sol.rr[2],
        sep,
        sol.stat,
        sep,
        sol.ns,
        sep,
        SQRT(sol.qr[0]),
        sep,
        SQRT(sol.qr[1]),
        sep,
        SQRT(sol.qr[2]),
        sep,
        sqvar(sol.qr[3]),
        sep,
        sqvar(sol.qr[4]),
        sep,
        sqvar(sol.qr[5]),
        sep,
        sol.age,
        sep,
        sol.ratio,
    )
    if opt.outvel:
        out += (
            "%s%10.5f%s%10.5f%s%10.5f%s%9.5f%s%8.5f%s%8.5f%s%8.5f%s" "%8.5f%s%8.5f"
        ) % (
            sep,
            sol.rr[3],
            sep,
            sol.rr[4],
            sep,
            sol.rr[5],
            sep,
            SQRT(sol.qv[0]),
            sep,
            SQRT(sol.qv[1]),
            sep,
            SQRT(sol.qv[2]),
            sep,
            sqvar(sol.qv[3]),
            sep,
            sqvar(sol.qv[4]),
            sep,
            sqvar(sol.qv[5]),
        )
    return out + "\r\n"


def outpos(s, sol, opt):
    """
    Output solution as the form of lat/lon/height.

    :param str s: time text
    :param sol_t sol: solution
    :param solopt_t opt: solution options
    :return: solution text
    :rtype: str
    """
    from pyrtklib.rtklib.geoid import geoidh

    sep = opt2sep(opt)
    trace(4, "outpos  :\n")
    pos = ecef2pos(sol.rr)
    P = soltocov(sol)
    Q = covenu(pos, P)
    if opt.height == 1:
        pos[2] -= geoidh(pos)
    if opt.degf:
        dms1 = deg2dms(pos[0] * R2D, 5)
        dms2 = deg2dms(pos[1] * R2D, 5)
        out = "%s%s%4.0f%s%02.0f%s%08.5f%s%4.0f%s%02.0f%s%08.5f" % (
            s,
            sep,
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
        )
    else:
        out = "%s%s%14.9f%s%14.9f" % (s, sep, pos[0] * R2D, sep, pos[1] * R2D)
    out += (
        "%s%10.4f%s%3d%s%3d%s%8.4f%s%8.4f%s%8.4f%s%8.4f%s%8.4f%s%8.4f" "%s%6.2f%s%6.1f"
    ) % (
        sep,
        pos[2],
        sep,
        sol.stat,
        sep,
        sol.ns,
        sep,
        SQRT(Q[4]),
        sep,
        SQRT(Q[0]),
        sep,
        SQRT(Q[8]),
        sep,
        sqvar(Q[1]),
        sep,
        sqvar(Q[2]),
        sep,
        sqvar(Q[5]),
        sep,
        sol.age,
        sep,
        sol.ratio,
    )
    if opt.outvel:
        P = soltocov_vel(sol)
        vel = ecef2enu(pos, sol.rr[3:6])
        Q = covenu(pos, P)
        out += (
            "%s%10.5f%s%10.5f%s%10.5f%s%9.5f%s%8.5f%s%8.5f%s%8.5f%s" "%8.5f%s%8.5f"
        ) % (
            sep,
            vel[1],
            sep,
            vel[0],
            sep,
            vel[2],
            sep,
            SQRT(Q[4]),
            sep,
            SQRT(Q[0]),
            sep,
            SQRT(Q[8]),
            sep,
            sqvar(Q[1]),
            sep,
            sqvar(Q[2]),
            sep,
            sqvar(Q[5]),
        )
    return out + "\r\n"


def outenu(s, sol, rb, opt):
    """
    Output solution as the form of e/n/u-baseline.

    :param str s: time text
    :param sol_t sol: solution
    :param list rb: base position (ECEF) (m)
    :param solopt_t opt: solution options
    :return: solution text
    :rtype: str
    """
    sep = opt2sep(opt)
    trace(4, "outenu  :\n")
    rr = [sol.rr[i] - rb[i] for i in range(3)]
    pos = ecef2pos(rb)
    P = soltocov(sol)
    Q = covenu(pos, P)
    enu = ecef2enu(pos, rr)
    return (
        "%s%s%14.4f%s%14.4f%s%14.4f%s%3d%s%3d%s%8.4f%s%8.4f%s%8.4f%s"
        "%8.4f%s%8.4f%s%8.4f%s%6.2f%s%6.1f\r\n"
    ) % (
        s,
        sep,
        enu[0],
        sep,
        enu[1],
        sep,
        enu[2],
        sep,
        sol.stat,
        sep,
        sol.ns,
        sep,
        SQRT(Q[0]),
        sep,
        SQRT(Q[4]),
        sep,
        SQRT(Q[8]),
        sep,
        sqvar(Q[1]),
        sep,
        sqvar(Q[5]),
        sep,
        sqvar(Q[2]),
        sep,
        sol.age,
        sep,
        sol.ratio,
    )


def _csum(s):
    sm = 0
    for c in s:
        sm ^= ord(c)
    return sm


_rmc_state = {"dirp": 0.0}


def _utc_ep(sol):
    time = gpst2utc(sol.time)
    if time.sec >= 0.995:
        time = gtime_t(time.time + 1, 0.0)
    return time2epoch(time)


def outnmea_rmc(sol):
    """
    Output solution in the form of NMEA RMC sentence.

    :param sol_t sol: solution
    :return: NMEA sentence
    :rtype: str
    """
    emag, mode, status = "E", "A", "V"
    amag = 0.0
    trace(3, "outnmea_rmc:\n")
    if sol.stat <= SOLQ_NONE:
        out = "$%sRMC,,,,,,,,,,,,," % NMEA_TID
        return out + "*%02X%c%c" % (_csum(out[1:]), 0x0D, 0x0A)
    ep = _utc_ep(sol)
    pos = ecef2pos(sol.rr)
    enuv = ecef2enu(pos, sol.rr[3:6])
    vel = norm(enuv, 3)
    if vel >= 1.0:
        dir_ = math.atan2(enuv[0], enuv[1]) * R2D
        if dir_ < 0.0:
            dir_ += 360.0
        _rmc_state["dirp"] = dir_
    else:
        dir_ = _rmc_state["dirp"]
    if sol.stat in (SOLQ_DGPS, SOLQ_SBAS):
        mode = "D"
    elif sol.stat in (SOLQ_FLOAT, SOLQ_FIX):
        mode = "R"
    elif sol.stat == SOLQ_PPP:
        mode = "P"
    dms1 = deg2dms(abs(pos[0]) * R2D, 7)
    dms2 = deg2dms(abs(pos[1]) * R2D, 7)
    out = (
        "$%sRMC,%02.0f%02.0f%05.2f,A,%02.0f%010.7f,%s,%03.0f%010.7f,"
        "%s,%4.2f,%4.2f,%02.0f%02.0f%02d,%.1f,%s,%s,%s"
    ) % (
        NMEA_TID,
        ep[3],
        ep[4],
        ep[5],
        dms1[0],
        dms1[1] + dms1[2] / 60.0,
        "N" if pos[0] >= 0 else "S",
        dms2[0],
        dms2[1] + dms2[2] / 60.0,
        "E" if pos[1] >= 0 else "W",
        vel / KNOT2M,
        dir_,
        ep[2],
        ep[1],
        int(ep[0]) % 100,
        amag,
        emag,
        mode,
        status,
    )
    return out + "*%02X\r\n" % _csum(out[1:])


def outnmea_gga(sol):
    """
    Output solution in the form of NMEA GGA sentence.

    :param sol_t sol: solution
    :return: NMEA sentence
    :rtype: str
    """
    from pyrtklib.rtklib.geoid import geoidh

    dop = 1.0
    trace(3, "outnmea_gga:\n")
    if sol.stat <= SOLQ_NONE:
        out = "$%sGGA,,,,,,,,,,,,,," % NMEA_TID
        return out + "*%02X%c%c" % (_csum(out[1:]), 0x0D, 0x0A)
    solq = 0
    while solq < 8:
        if nmea_solq[solq] == sol.stat:
            break
        solq += 1
    if solq >= 8:
        solq = 0
    ep = _utc_ep(sol)
    pos = ecef2pos(sol.rr)
    h = geoidh(pos)
    dms1 = deg2dms(abs(pos[0]) * R2D, 7)
    dms2 = deg2dms(abs(pos[1]) * R2D, 7)
    out = (
        "$%sGGA,%02.0f%02.0f%05.2f,%02.0f%010.7f,%s,%03.0f%010.7f,%s,"
        "%d,%02d,%.1f,%.3f,M,%.3f,M,%.1f,%04d"
    ) % (
        NMEA_TID,
        ep[3],
        ep[4],
        ep[5],
        dms1[0],
        dms1[1] + dms1[2] / 60.0,
        "N" if pos[0] >= 0 else "S",
        dms2[0],
        dms2[1] + dms2[2] / 60.0,
        "E" if pos[1] >= 0 else "W",
        solq,
        sol.ns,
        dop,
        pos[2] - h,
        h,
        sol.age,
        sol.refstationid,
    )
    return out + "*%02X\r\n" % _csum(out[1:])


def outnmea_gst(sol):
    """
    Output the solution in the form of an NMEA GST sentence.

    :param sol_t sol: solution
    :return: NMEA sentence
    :rtype: str
    """
    trace(3, "outnmea_gst:\n")
    if sol.stat <= SOLQ_NONE:
        return ""
    ep = _utc_ep(sol)
    rms = 0.0
    pos = ecef2pos(sol.rr)
    Q = covenu(pos, soltocov(sol))
    lat_std, lon_std, height_std = SQRT(Q[4]), SQRT(Q[0]), SQRT(Q[8])
    if Q[0] == 0:
        angle, smajor, sminor = 0.0, SQRT(Q[4]), 0.0
    elif Q[4] == 0:
        angle, smajor, sminor = PI / 2, SQRT(Q[0]), 0.0
    elif abs(Q[0] - Q[4]) < 1e-6:
        angle, smajor, sminor = 0.0, SQRT(Q[4]), SQRT(Q[0])
    else:
        tau = (Q[4] - Q[0]) / Q[1] / 2
        t = math.copysign(1, tau) / (abs(tau) + SQRT(1 + tau * tau))
        c = 1 / SQRT(1 + t * t)
        s = t * c
        l1 = Q[0] - t * Q[1]
        l2 = Q[4] + t * Q[1]
        if abs(l1) > abs(l2):
            angle, smajor, sminor = math.atan2(c, -s), SQRT(l1), SQRT(l2)
        else:
            angle, smajor, sminor = math.atan2(s, c), SQRT(l2), SQRT(l1)
    out = "$%sGST,%02.0f%02.0f%05.2f,%.3f,%.4f,%.4f,%.3f,%.4f,%.4f,%.4f" % (
        NMEA_TID,
        ep[3],
        ep[4],
        ep[5],
        rms,
        smajor,
        sminor,
        angle * R2D,
        lat_std,
        lon_std,
        height_std,
    )
    return out + "*%02X\r\n" % _csum(out[1:])


def _nmea_prn(sat):
    sys, prn = satsys(sat)
    if sys == SYS_SBS:
        prn -= 87
    elif sys == SYS_GLO:
        prn += 64
    elif sys == SYS_QZS:
        prn -= 192
    return prn


def outnmea_gsa(sol, ssat):
    """
    Output solution in the form of NMEA GSA sentences.

    :param sol_t sol: solution
    :param list ssat: satellite status
    :return: NMEA sentences
    :rtype: str
    """
    trace(3, "outnmea_gsa:\n")
    azel = []
    mask = nsys = 0
    nsat = 0
    for i in range(MAXSAT):
        if not ssat[i].vs:
            continue
        sys = satsys(i + 1)[0]
        if not sys & mask:
            nsys += 1
        mask |= sys
        azel += [ssat[i].azel[0], ssat[i].azel[1]]
        nsat += 1
    dop = dops(nsat, azel, 0.0)
    out = ""
    for i in range(len(nmea_sys) - 1):
        sats = []
        for j in range(MAXSAT):
            if len(sats) >= 12:
                break
            if not satsys(j + 1)[0] & nmea_sys[i]:
                continue
            if ssat[j].vs:
                sats.append(j + 1)
        if sats:
            s = "$%sGSA,A,%d" % (
                "GN" if nsys > 1 else nmea_tid[i],
                3 if sol.stat else 1,
            )
            for j in range(12):
                s += ",%02d" % _nmea_prn(sats[j]) if j < len(sats) else ","
            s += ",%3.1f,%3.1f,%3.1f,%d" % (dop[1], dop[2], dop[3], nmea_sid[i])
            out += s + "*%02X\r\n" % _csum(s[1:])
    return out


def outnmea_gsv(sol, ssat):  # pylint: disable=unused-argument
    """
    Output solution in the form of NMEA GSV sentences.

    :param sol_t sol: solution
    :param list ssat: satellite status
    :return: NMEA sentences
    :rtype: str
    """
    trace(3, "outnmea_gsv:\n")
    out = ""
    for i in range(len(nmea_sys) - 1):
        sats = []
        for j in range(MAXSAT):
            if len(sats) >= 36:
                break
            if not satsys(j + 1)[0] & nmea_sys[i]:
                continue
            if ssat[j].azel[1] > 0.0:
                sats.append(j + 1)
        nsat = len(sats)
        nmsg = (nsat + 3) // 4
        n = 0
        for j in range(nmsg):
            s = "$%sGSV,%d,%d,%02d" % (nmea_tid[i], nmsg, j + 1, nsat)
            for _ in range(4):
                if n < nsat:
                    prn = _nmea_prn(sats[n])
                    az = ssat[sats[n] - 1].azel[0] * R2D
                    if az < 0.0:
                        az += 360.0
                    el = ssat[sats[n] - 1].azel[1] * R2D
                    snr = ssat[sats[n] - 1].snr_rover[0]
                    s += ",%02d,%02.0f,%03.0f,%02.0f" % (prn, el, az, snr)
                else:
                    s += ",,,,"
                n += 1
            s += ",0"
            out += s + "*%02X\r\n" % _csum(s[1:])
    return out


def outprcopts(opt):
    """
    Processing options as solution header text.

    :param prcopt_t opt: processing options
    :return: header text
    :rtype: str
    """
    sys = [SYS_GPS, SYS_GLO, SYS_GAL, SYS_QZS, SYS_CMP, SYS_IRN, SYS_SBS, 0]
    s1 = [
        "Single",
        "DGPS",
        "Kinematic",
        "Static",
        "Static-Start",
        "Moving-Base",
        "Fixed",
        "PPP Kinematic",
        "PPP Static",
        "PPP Fixed",
        "",
        "",
        "",
    ]
    s2 = [
        "L1",
        "L1+L2/E5b",
        "L1+L2/E5b+L5",
        "L1+L2/E5b+L5+L6",
        "L1+2+3+4+5",
        "L1+2+3+4+5+6",
        "",
        "",
        "",
    ]
    s3 = [
        "Forward",
        "Backward",
        "Combined-Phase Reset",
        "Combined-No Phase Reset",
        "",
        "",
    ]
    s4 = [
        "OFF",
        "Broadcast",
        "SBAS",
        "Iono-Free LC",
        "Estimate TEC",
        "IONEX TEC",
        "QZSS Broadcast",
        "",
        "",
        "",
        "",
    ]
    s5 = [
        "OFF",
        "Saastamoinen",
        "SBAS",
        "Estimate ZTD",
        "Estimate ZTD+Grad",
        "",
        "",
        "",
    ]
    s6 = [
        "Broadcast",
        "Precise",
        "Broadcast+SBAS",
        "Broadcast+SSR APC",
        "Broadcast+SSR CoM",
        "Precise (CoM)",
        "",
        "",
    ]
    s7 = ["GPS", "GLONASS", "Galileo", "QZSS", "BDS", "NavIC", "SBAS", "", "", ""]
    s8 = ["OFF", "Continuous", "Instantaneous", "Fix and Hold", "", "", ""]
    s9 = ["OFF", "ON", "AutoCal", "Fix and Hold", ""]
    trace(3, "outprcopts:\n")
    p = "%s pos mode  : %s\r\n" % (COMMENTH, s1[opt.mode])
    if PMODE_DGPS <= opt.mode:
        p += "%s freqs     : %s\r\n" % (COMMENTH, s2[opt.nf - 1])
    if opt.mode > PMODE_SINGLE:
        p += "%s solution  : %s\r\n" % (COMMENTH, s3[opt.soltype])
    p += "%s elev mask : %.1f deg\r\n" % (COMMENTH, opt.elmin * R2D)
    if opt.mode > PMODE_SINGLE:
        p += "%s dynamics  : %s\r\n" % (COMMENTH, "on" if opt.dynamics else "off")
    p += "%s tidecorr  :" % COMMENTH
    if opt.tidecorr & 1:
        p += " solid"
    if opt.tidecorr & 2:
        p += " otl"
    if opt.tidecorr & 4:
        p += " spole"
    p += "\r\n"
    p += "%s ionos opt : %s\r\n" % (COMMENTH, s4[opt.ionoopt])
    p += "%s tropo opt : %s\r\n" % (COMMENTH, s5[opt.tropopt])
    p += "%s ephemeris : %s\r\n" % (COMMENTH, s6[opt.sateph])
    p += "%s navi sys  :" % COMMENTH
    for i in range(len(sys) - 1):
        if opt.navsys & sys[i]:
            p += " %s" % s7[i]
    p += "\r\n"
    if PMODE_KINEMA <= opt.mode <= PMODE_FIXED:
        p += "%s amb res   : %s\r\n" % (COMMENTH, s8[opt.modear])
        if opt.navsys & SYS_GLO:
            p += "%s amb glo   : %s\r\n" % (COMMENTH, s9[opt.glomodear])
        if opt.navsys & SYS_CMP:
            p += "%s amb bds   : %s\r\n" % (COMMENTH, "on" if opt.bdsmodear else "off")
        if opt.thresar[0] > 0.0:
            p += "%s val thres : %.1f\r\n" % (COMMENTH, opt.thresar[0])
    if opt.mode == PMODE_MOVEB and opt.baseline[0] > 0.0:
        p += "%s baseline  : %.4f %.4f m\r\n" % (
            COMMENTH,
            opt.baseline[0],
            opt.baseline[1],
        )
    for i in range(2):
        if opt.mode == PMODE_SINGLE or (i >= 1 and opt.mode > PMODE_FIXED):
            continue
        p += "%s antenna%d  : %-21s (%7.4f %7.4f %7.4f)\r\n" % (
            COMMENTH,
            i + 1,
            opt.anttype[i],
            opt.antdel[i][0],
            opt.antdel[i][1],
            opt.antdel[i][2],
        )
    return p


def outsolheads(opt):
    """
    Solution header text.

    :param solopt_t opt: solution options
    :return: header text
    :rtype: str
    """
    s1 = ["WGS84", "Tokyo"]
    s2 = ["ellipsoidal", "geodetic"]
    s3 = ["GPST", "UTC ", "JST "]
    sep = opt2sep(opt)
    leg1 = "Q=1:fix,2:float,3:sbas,4:dgps,5:single,6:ppp"
    leg2 = "ns=# of satellites"
    timeu = 0 if opt.timeu < 0 else (20 if opt.timeu > 20 else opt.timeu)
    trace(3, "outsolheads:\n")
    if opt.posf in (SOLF_NMEA, SOLF_STAT, SOLF_GSIF):
        return ""
    p = ""
    if opt.outhead:
        p += "%s (" % COMMENTH
        if opt.posf == SOLF_XYZ:
            p += "x/y/z-ecef=WGS84"
        elif opt.posf == SOLF_ENU:
            p += "e/n/u-baseline=WGS84"
        else:
            p += "lat/lon/height=%s/%s" % (s1[opt.datum], s2[opt.height])
        p += ",%s,%s)\r\n" % (leg1, leg2)
    p += "%s  %-*s%s" % (
        COMMENTH,
        (16 if opt.timef else 8) + timeu + 1,
        s3[opt.times],
        sep,
    )
    if opt.posf == SOLF_LLH:
        if opt.degf:
            p += (
                "%16s%s%16s%s%10s%s%3s%s%3s%s%8s%s%8s%s%8s%s%8s%s%8s%s" "%8s%s%6s%s%6s"
            ) % (
                "latitude(d'\")",
                sep,
                "longitude(d'\")",
                sep,
                "height(m)",
                sep,
                "Q",
                sep,
                "ns",
                sep,
                "sdn(m)",
                sep,
                "sde(m)",
                sep,
                "sdu(m)",
                sep,
                "sdne(m)",
                sep,
                "sdeu(m)",
                sep,
                "sdue(m)",
                sep,
                "age(s)",
                sep,
                "ratio",
            )
        else:
            p += (
                "%14s%s%14s%s%10s%s%3s%s%3s%s%8s%s%8s%s%8s%s%8s%s%8s%s" "%8s%s%6s%s%6s"
            ) % (
                "latitude(deg)",
                sep,
                "longitude(deg)",
                sep,
                "height(m)",
                sep,
                "Q",
                sep,
                "ns",
                sep,
                "sdn(m)",
                sep,
                "sde(m)",
                sep,
                "sdu(m)",
                sep,
                "sdne(m)",
                sep,
                "sdeu(m)",
                sep,
                "sdun(m)",
                sep,
                "age(s)",
                sep,
                "ratio",
            )
        if opt.outvel:
            p += "%s%10s%s%10s%s%10s%s%9s%s%8s%s%8s%s%8s%s%8s%s%8s" % (
                sep,
                "vn(m/s)",
                sep,
                "ve(m/s)",
                sep,
                "vu(m/s)",
                sep,
                "sdvn",
                sep,
                "sdve",
                sep,
                "sdvu",
                sep,
                "sdvne",
                sep,
                "sdveu",
                sep,
                "sdvun",
            )
    elif opt.posf == SOLF_XYZ:
        p += (
            "%14s%s%14s%s%14s%s%3s%s%3s%s%8s%s%8s%s%8s%s%8s%s%8s%s%8s" "%s%6s%s%6s"
        ) % (
            "x-ecef(m)",
            sep,
            "y-ecef(m)",
            sep,
            "z-ecef(m)",
            sep,
            "Q",
            sep,
            "ns",
            sep,
            "sdx(m)",
            sep,
            "sdy(m)",
            sep,
            "sdz(m)",
            sep,
            "sdxy(m)",
            sep,
            "sdyz(m)",
            sep,
            "sdzx(m)",
            sep,
            "age(s)",
            sep,
            "ratio",
        )
        if opt.outvel:
            p += "%s%10s%s%10s%s%10s%s%9s%s%8s%s%8s%s%8s%s%8s%s%8s" % (
                sep,
                "vx(m/s)",
                sep,
                "vy(m/s)",
                sep,
                "vz(m/s)",
                sep,
                "sdvx",
                sep,
                "sdvy",
                sep,
                "sdvz",
                sep,
                "sdvxy",
                sep,
                "sdvyz",
                sep,
                "sdvzx",
            )
    elif opt.posf == SOLF_ENU:
        p += (
            "%14s%s%14s%s%14s%s%3s%s%3s%s%8s%s%8s%s%8s%s%8s%s%8s%s%8s" "%s%6s%s%6s"
        ) % (
            "e-baseline(m)",
            sep,
            "n-baseline(m)",
            sep,
            "u-baseline(m)",
            sep,
            "Q",
            sep,
            "ns",
            sep,
            "sde(m)",
            sep,
            "sdn(m)",
            sep,
            "sdu(m)",
            sep,
            "sden(m)",
            sep,
            "sdnu(m)",
            sep,
            "sdue(m)",
            sep,
            "age(s)",
            sep,
            "ratio",
        )
        if opt.outvel:
            p += "%s%10s%s%10s%s%10s%s%9s%s%8s%s%8s%s%8s%s%8s%s%8s" % (
                sep,
                "ve(m/s)",
                sep,
                "vn(m/s)",
                sep,
                "vu(m/s)",
                sep,
                "sdve",
                sep,
                "sdvn",
                sep,
                "sdvu",
                sep,
                "sdven",
                sep,
                "sdvnu",
                sep,
                "sdvue",
            )
    return p + "\r\n"


def sol_std(sol):
    """
    Std-dev of solution.

    :param sol_t sol: solution
    :return: standard deviation (m)
    :rtype: float
    """
    if sol.qr[0] > sol.qr[1] and sol.qr[0] > sol.qr[2]:
        return SQRT(sol.qr[0])
    if sol.qr[1] > sol.qr[2]:
        return SQRT(sol.qr[1])
    return SQRT(sol.qr[2])


def outsols(sol, rb, opt):
    """
    Solution record text.

    :param sol_t sol: solution
    :param list rb: base station position {x,y,z} (ECEF) (m)
    :param solopt_t opt: solution options
    :return: solution text
    :rtype: str
    """
    ts = gtime_t()
    sep = opt2sep(opt)
    trace(4, "outsols :\n")
    if 0.0 < opt.maxsolstd < sol_std(sol):
        return ""
    if opt.posf == SOLF_NMEA:
        if opt.nmeaintv[0] < 0.0:
            return ""
        if not screent(sol.time, ts, ts, opt.nmeaintv[0]):
            return ""
    if sol.stat <= SOLQ_NONE or (opt.posf == SOLF_ENU and norm(rb, 3) <= 0.0):
        return ""
    timeu = 0 if opt.timeu < 0 else (20 if opt.timeu > 20 else opt.timeu)
    time = sol.time
    if opt.times >= TIMES_UTC:
        time = gpst2utc(time)
    if opt.times == TIMES_JST:
        time = timeadd(time, 9 * 3600.0)
    if opt.timef:
        s = time2str(time, timeu)
    else:
        gpst, week = time2gpst(time)
        if 86400 * 7 - gpst < 0.5 / math.pow(10.0, timeu):
            week += 1
            gpst = 0.0
        s = "%4d%.16s%*.*f" % (
            week,
            sep,
            6 + (0 if timeu <= 0 else timeu + 1),
            timeu,
            gpst,
        )
    if opt.posf == SOLF_LLH:
        return outpos(s, sol, opt)
    if opt.posf == SOLF_XYZ:
        return outecef(s, sol, opt)
    if opt.posf == SOLF_ENU:
        return outenu(s, sol, rb, opt)
    if opt.posf == SOLF_NMEA:
        return outnmea_rmc(sol) + outnmea_gga(sol) + outnmea_gst(sol)
    return ""


def outsolexs(sol, ssat, opt):
    """
    Output solution extended.

    :param sol_t sol: solution
    :param list ssat: satellite status
    :param solopt_t opt: solution options
    :return: solution text
    :rtype: str
    """
    ts = gtime_t()
    trace(3, "outsolexs:\n")
    if 0.0 < opt.maxsolstd < sol_std(sol):
        return ""
    if opt.posf == SOLF_NMEA:
        if opt.nmeaintv[1] < 0.0:
            return ""
        if not screent(sol.time, ts, ts, opt.nmeaintv[1]):
            return ""
        return outnmea_gsa(sol, ssat) + outnmea_gsv(sol, ssat)
    return ""


def _write(fp, s):
    if s:
        if hasattr(fp, "mode") and "b" in getattr(fp, "mode", ""):
            fp.write(s.encode("latin-1"))
        else:
            fp.write(s)


def outprcopt(fp, opt):
    """
    Output processing option.

    :param file fp: output file pointer
    :param prcopt_t opt: processing options
    """
    trace(3, "outprcopt:\n")
    _write(fp, outprcopts(opt))


def outsolhead(fp, opt):
    """
    Output solution header.

    :param file fp: output file pointer
    :param solopt_t opt: solution options
    """
    trace(3, "outsolhead:\n")
    _write(fp, outsolheads(opt))


def outsol(fp, sol, rb, opt):
    """
    Output solution body.

    :param file fp: output file pointer
    :param sol_t sol: solution
    :param list rb: base station position {x,y,z} (ECEF) (m)
    :param solopt_t opt: solution options
    """
    trace(4, "outsol  :\n")
    _write(fp, outsols(sol, rb, opt))


def outsolex(fp, sol, ssat, opt):
    """
    Output solution extended.

    :param file fp: output file pointer
    :param sol_t sol: solution
    :param list ssat: satellite status
    :param solopt_t opt: solution options
    """
    trace(3, "outsolex:\n")
    _write(fp, outsolexs(sol, ssat, opt))
