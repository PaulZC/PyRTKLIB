"""
rtcm3e.py

Python port of rtcm3e.c (rtklibexplorer RTKLIB 2.5.1): RTCM ver.3 message
encoder functions.

Supported messages (as in the C source): 1001-1013, 1019, 1020, 1033, 1041,
1042, 1044, 1045, 1046, 63 (draft), SSR 1057-1068 / 1240-1270 (draft),
MSM 1071-1137 (MSM1-7 for GPS, GLONASS, Galileo, SBAS, QZSS, BeiDou, NavIC),
1230 and the IGS SSR 4076 subtypes.

The entry point is ``encode_rtcm3(rtcm, type, subtype, sync)``; message
framing (preamble, length and CRC-24Q) is done by ``rtcm.gen_rtcm3``.

Copyright (C) 2012-2020 T.Takasu, rtklibexplorer contributors (BSD-2-Clause).
Python port for PyRTKLIB.
"""

import math

from pyrtklib.rtklib.rtkcmn import (
    code2freq,
    code2obs,
    epoch2time,
    gpst2bdt,
    gpst2utc,
    satsys,
    setbits,
    setbitu,
    time2bdt,
    time2epoch,
    time2gpst,
    time2str,
    timeadd,
    timediff,
    trace,
)
from pyrtklib.rtklib.rtklib_h import *  # pylint: disable=wildcard-import,unused-wildcard-import
from pyrtklib.rtklib.rtcm3 import (
    msm_sig_bds,
    msm_sig_gal,
    msm_sig_glo,
    msm_sig_gps,
    msm_sig_irn,
    msm_sig_qzs,
    msm_sig_sbs,
)

# constants and macros --------------------------------------------------------
PRUNIT_GPS = 299792.458  # rtcm 3 unit of gps pseudorange (m)
PRUNIT_GLO = 599584.916  # rtcm 3 unit of glo pseudorange (m)
RANGE_MS = CLIGHT * 0.001  # range in 1 ms
P2_10 = 0.0009765625
P2_28 = 3.725290298461914e-09
P2_34 = 5.820766091346740e-11
P2_41 = 4.547473508864641e-13
P2_46 = 1.421085471520200e-14
P2_59 = 1.734723475976810e-18
P2_66 = 1.355252715606880e-20

RTCMSATS = 31  # max sats in 1001-1004 and 1009-1012 headers


def ROUND(x: float) -> int:
    """
    Round to the nearest integer (halves up).

    :param float x: input value
    :return: rounded value
    :rtype: int
    """
    return int(math.floor(x + 0.5))


def ROUND_U(x: float) -> int:
    """
    Round to the nearest unsigned 32-bit integer (halves up).

    :param float x: input value
    :return: rounded value
    :rtype: int
    """
    return int(math.floor(x + 0.5)) & 0xFFFFFFFF


def _cmod(a: int, b: int) -> int:
    """C integer remainder (sign follows the dividend)"""
    return int(math.fmod(a, b))


# SSR update intervals --------------------------------------------------------
ssrudint = [1, 2, 5, 10, 15, 30, 60, 120, 240, 300, 600, 900, 1800, 3600, 7200, 10800]


def setbitg(buff, pos: int, len_: int, value: int):
    """
    Set a sign-magnitude bit field.

    :param bytearray buff: data buffer
    :param int pos: bit position from the start of the data
    :param int len_: length
    :param int value: value
    """
    setbitu(buff, pos, 1, 1 if value < 0 else 0)
    setbitu(buff, pos + 1, len_ - 1, -value if value < 0 else value)


def set38bits(buff, pos: int, value: float):
    """
    Set a signed 38-bit field.

    :param bytes buff: data buffer
    :param int pos: bit position from the start of the data
    :param float value: value
    """
    word_h = int(math.floor(value / 64.0))
    word_l = int(value - word_h * 64.0) & 0xFFFFFFFF
    setbits(buff, pos, 32, word_h)
    setbitu(buff, pos + 32, 6, word_l)


def locktime(time, lltime, j: int, LLI: int) -> int:
    """
    Lock time of a signal.

    :param gtime_t time: time
    :param list lltime: last lock times of the satellite
    :param int j: index
    :param int LLI: loss of lock indicator
    :return: lock time (s)
    :rtype: int
    """
    if not lltime[j].time or (LLI & 1):
        lltime[j] = time
    return int(timediff(time, lltime[j]))


def locktime_d(time, lltime, j: int, LLI: int) -> float:
    """
    Lock time of a signal in double precision.

    :param gtime_t time: time
    :param list lltime: last lock times of the satellite
    :param int j: index
    :param int LLI: loss of lock indicator
    :return: lock time (s)
    :rtype: float
    """
    if not lltime[j].time or (LLI & 1):
        lltime[j] = time
    return timediff(time, lltime[j])


def fcn_glo(sat: int, rtcm) -> int:
    """
    GLONASS frequency channel number as coded in RTCM.

    :param int sat: satellite number
    :param rtcm_t rtcm: RTCM control struct
    :return: frequency channel number + 7 (-1: error)
    :rtype: int
    """
    sys, prn = satsys(sat)
    if sys != SYS_GLO:
        return -1
    if rtcm.nav.geph[prn - 1].sat == sat:
        return rtcm.nav.geph[prn - 1].frq + 7
    if rtcm.nav.glo_fcn[prn - 1] > 0:  # fcn+8 (0: no data)
        return rtcm.nav.glo_fcn[prn - 1] - 8 + 7
    return -1


def _cdiv(a: int, b: int) -> int:
    """C integer division (truncation toward zero)"""
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b >= 0) else -q


def to_lock(lock: int) -> int:
    """
    Lock time to lock time indicator.

    :param int lock: lock time (s)
    :return: lock time indicator
    :rtype: int
    """
    if lock < 0:
        return 0
    if lock < 24:
        return lock
    if lock < 72:
        return (lock + 24) // 2
    if lock < 168:
        return (lock + 120) // 4
    if lock < 360:
        return (lock + 408) // 8
    if lock < 744:
        return (lock + 1176) // 16
    if lock < 937:
        return (lock + 3096) // 32
    return 127


_MSM_LOCK = (
    0.032,
    0.064,
    0.128,
    0.256,
    0.512,
    1.024,
    2.048,
    4.096,
    8.192,
    16.384,
    32.768,
    65.536,
    131.072,
    262.144,
    524.288,
)


def to_msm_lock(lock: float) -> int:
    """
    Lock time to MSM lock time indicator.

    :param float lock: lock time (s)
    :return: lock time indicator
    :rtype: int
    """
    for k, th in enumerate(_MSM_LOCK):
        if lock < th:
            return k
    return 15


_MSM_LOCK_EX = (
    (0.128, 64, 2),
    (0.256, 256, 4),
    (0.512, 768, 8),
    (1.024, 2048, 16),
    (2.048, 5120, 32),
    (4.096, 12288, 64),
    (8.192, 28672, 128),
    (16.384, 65536, 256),
    (32.768, 147456, 512),
    (65.536, 327680, 1024),
    (131.072, 720896, 2048),
    (262.144, 1572864, 4096),
    (524.288, 3407872, 8192),
    (1048.576, 7340032, 16384),
    (2097.152, 15728640, 32768),
    (4194.304, 33554432, 65536),
    (8388.608, 71303168, 131072),
    (16777.216, 150994944, 262144),
    (33554.432, 318767104, 524288),
    (67108.864, 671088640, 1048576),
)


def to_msm_lock_ex(lock: float) -> int:
    """
    Lock time to MSM lock time indicator with extended resolution.

    :param float lock: lock time (s)
    :return: lock time indicator
    :rtype: int
    """
    lock_ms = int(lock * 1000.0)
    if lock < 0.0:
        return 0
    if lock < 0.064:
        return lock_ms
    for th, off, div in _MSM_LOCK_EX:
        if lock < th:
            return _cdiv(lock_ms + off, div)
    return 704


def to_code1_gps(code: int) -> int:
    """
    L1 code indicator of a GPS signal.

    :param int code: observation code (``CODE_???``)
    :return: code indicator
    :rtype: int
    """
    if code in (CODE_L1P, CODE_L1W, CODE_L1Y, CODE_L1N):
        return 1  # L1 P(Y) direct
    return 0


def to_code2_gps(code: int) -> int:
    """
    L2 code indicator of a GPS signal.

    :param int code: observation code (``CODE_???``)
    :return: code indicator
    :rtype: int
    """
    if code in (CODE_L2P, CODE_L2Y):
        return 1  # L2 P(Y) direct
    if code == CODE_L2D:
        return 2  # L2 P(Y) cross-correlated
    if code in (CODE_L2W, CODE_L2N):
        return 3  # L2 correlated P/Y
    return 0


def to_code1_glo(code: int) -> int:
    """
    L1 code indicator of a GLONASS signal.

    :param int code: observation code (``CODE_???``)
    :return: code indicator
    :rtype: int
    """
    return 1 if code == CODE_L1P else 0


def to_code2_glo(code: int) -> int:
    """
    L2 code indicator of a GLONASS signal.

    :param int code: observation code (``CODE_???``)
    :return: code indicator
    :rtype: int
    """
    return 1 if code == CODE_L2P else 0


def cp_pr(cp: float, pr_cyc: float) -> float:
    """
    Difference of carrier phase and pseudorange.

    :param float cp: carrier phase (cycle)
    :param float pr_cyc: pseudorange (cycle)
    :return: difference (cycle)
    :rtype: float
    """
    return math.fmod(cp - pr_cyc + 750.0, 1500.0) - 750.0


def _gen_obs(rtcm, data, lam1, lam2, prunit, glo):
    """common part of gen_obs_gps/gen_obs_glo. returns dict of fields"""
    pr1 = amb = 0
    pr1c = 0.0
    ppr1 = -524288  # 0xFFF80000 invalid values
    pr21 = -8192  # 0xFFFFE000
    ppr2 = -524288
    if data.P[0] != 0.0 and (glo or data.code[0]):
        amb = int(math.floor(data.P[0] / prunit))
        pr1 = ROUND((data.P[0] - amb * prunit) / 0.02)
        pr1c = pr1 * 0.02 + amb * prunit
    if (
        data.P[0] != 0.0
        and data.L[0] != 0.0
        and data.code[0]
        and (not glo or lam1 > 0.0)
    ):
        ppr = cp_pr(data.L[0], pr1c / lam1)
        ppr1 = ROUND(ppr * lam1 / 0.0005)
    if (
        data.P[0] != 0.0
        and data.P[1] != 0.0
        and data.code[0]
        and data.code[1]
        and abs(data.P[1] - pr1c) <= 163.82
    ):
        pr21 = ROUND((data.P[1] - pr1c) / 0.02)
    if (
        data.P[0] != 0.0
        and data.L[1] != 0.0
        and data.code[0]
        and data.code[1]
        and (not glo or lam2 > 0.0)
    ):
        ppr = cp_pr(data.L[1], pr1c / lam2)
        ppr2 = ROUND(ppr * lam2 / 0.0005)
    ll = rtcm.lltime[data.sat - 1]
    lt1 = locktime(data.time, ll, 0, data.LLI[0])
    lt2 = locktime(data.time, ll, 1, data.LLI[1])
    if glo:
        code1, code2 = to_code1_glo(data.code[0]), to_code2_glo(data.code[1])
    else:
        code1, code2 = to_code1_gps(data.code[0]), to_code2_gps(data.code[1])
    return {
        "code1": code1,
        "pr1": pr1,
        "ppr1": ppr1,
        "lock1": to_lock(lt1),
        "amb": amb,
        "cnr1": ROUND(data.SNR[0] / 0.25),
        "code2": code2,
        "pr21": pr21,
        "ppr2": ppr2,
        "lock2": to_lock(lt2),
        "cnr2": ROUND(data.SNR[1] / 0.25),
    }


def gen_obs_gps(rtcm, data) -> dict:
    """
    Generate the observation fields of a GPS satellite.

    :param rtcm_t rtcm: RTCM control struct
    :param obsd_t data: observation record
    :return: field values, by name
    :rtype: dict
    """
    return _gen_obs(rtcm, data, CLIGHT / FREQL1, CLIGHT / FREQL2, PRUNIT_GPS, False)


def gen_obs_glo(rtcm, data, fcn: int) -> dict:
    """
    Generate the observation fields of a GLONASS satellite.

    :param rtcm_t rtcm: RTCM control struct
    :param obsd_t data: observation record
    :param int fcn: GLONASS frequency channel number
    :return: field values, by name
    :rtype: dict
    """
    lam1 = lam2 = 0.0
    if fcn >= 0:  # fcn+7
        lam1 = CLIGHT / (FREQ1_GLO + DFRQ1_GLO * (fcn - 7))
        lam2 = CLIGHT / (FREQ2_GLO + DFRQ2_GLO * (fcn - 7))
    return _gen_obs(rtcm, data, lam1, lam2, PRUNIT_GLO, True)


def encode_head(type_: int, rtcm, sys: int, sync: int, nsat: int) -> int:
    """
    Encode RTCM header.

    :param int type_: message type
    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :param int nsat: number of satellites
    :return: next bit position
    :rtype: int
    """
    i = 24
    b = rtcm.buff
    setbitu(b, i, 12, type_)
    i += 12  # message no
    setbitu(b, i, 12, rtcm.staid)
    i += 12  # ref station id
    if sys == SYS_GLO:
        tow, _ = time2gpst(timeadd(gpst2utc(rtcm.time), 10800.0))
        epoch = ROUND(math.fmod(tow, 86400.0) / 0.001)
        setbitu(b, i, 27, epoch)
        i += 27  # glonass epoch time
    else:
        tow, _ = time2gpst(rtcm.time)
        epoch = ROUND(tow / 0.001)
        setbitu(b, i, 30, epoch)
        i += 30  # gps epoch time
    setbitu(b, i, 1, sync)
    i += 1  # synchronous gnss flag
    setbitu(b, i, 5, nsat)
    i += 5  # no of satellites
    setbitu(b, i, 1, 0)
    i += 1  # smoothing indicator
    setbitu(b, i, 3, 0)
    i += 3  # smoothing interval
    return i


# GPS observables 1001-1004: fields after prn (name, bits, signed)
_GPS_FIELDS = {
    1001: (("code1", 1, 0), ("pr1", 24, 0), ("ppr1", 20, 1), ("lock1", 7, 0)),
    1002: (
        ("code1", 1, 0),
        ("pr1", 24, 0),
        ("ppr1", 20, 1),
        ("lock1", 7, 0),
        ("amb", 8, 0),
        ("cnr1", 8, 0),
    ),
    1003: (
        ("code1", 1, 0),
        ("pr1", 24, 0),
        ("ppr1", 20, 1),
        ("lock1", 7, 0),
        ("code2", 2, 0),
        ("pr21", 14, 1),
        ("ppr2", 20, 1),
        ("lock2", 7, 0),
    ),
    1004: (
        ("code1", 1, 0),
        ("pr1", 24, 0),
        ("ppr1", 20, 1),
        ("lock1", 7, 0),
        ("amb", 8, 0),
        ("cnr1", 8, 0),
        ("code2", 2, 0),
        ("pr21", 14, 1),
        ("ppr2", 20, 1),
        ("lock2", 7, 0),
        ("cnr2", 8, 0),
    ),
}
_GLO_FIELDS = {
    1009: (
        ("code1", 1, 0),
        ("fcn", 5, 0),
        ("pr1", 25, 0),
        ("ppr1", 20, 1),
        ("lock1", 7, 0),
    ),
    1010: (
        ("code1", 1, 0),
        ("fcn", 5, 0),
        ("pr1", 25, 0),
        ("ppr1", 20, 1),
        ("lock1", 7, 0),
        ("amb", 7, 0),
        ("cnr1", 8, 0),
    ),
    1011: (
        ("code1", 1, 0),
        ("fcn", 5, 0),
        ("pr1", 25, 0),
        ("ppr1", 20, 1),
        ("lock1", 7, 0),
        ("code2", 2, 0),
        ("pr21", 14, 1),
        ("ppr2", 20, 1),
        ("lock2", 7, 0),
    ),
    1012: (
        ("code1", 1, 0),
        ("fcn", 5, 0),
        ("pr1", 25, 0),
        ("ppr1", 20, 1),
        ("lock1", 7, 0),
        ("amb", 7, 0),
        ("cnr1", 8, 0),
        ("code2", 2, 0),
        ("pr21", 14, 1),
        ("ppr2", 20, 1),
        ("lock2", 7, 0),
        ("cnr2", 8, 0),
    ),
}


def _put_fields(b, i, f, fields):
    for name, n, signed in fields:
        if signed:
            setbits(b, i, n, f[name])
        else:
            setbitu(b, i, n, f[name])
        i += n
    return i


def _encode_gps_obs(rtcm, type_: int, sync: int) -> int:
    """encode type 1001-1004: GPS RTK observables"""
    trace(3, "encode_type%d: sync=%d\n" % (type_, sync))
    obs = rtcm.obs
    nsat = 0
    for j in range(obs.n):
        if nsat >= RTCMSATS:
            break
        if not satsys(obs.data[j].sat)[0] & (SYS_GPS | SYS_SBS):
            continue
        nsat += 1
    i = encode_head(type_, rtcm, SYS_GPS, sync, nsat)
    nsat = 0
    for j in range(obs.n):
        if nsat >= RTCMSATS:
            break
        sys, prn = satsys(obs.data[j].sat)
        if not sys & (SYS_GPS | SYS_SBS):
            continue
        nsat += 1
        if sys == SYS_SBS:
            prn -= 80  # 40-58: sbas 120-138
        f = gen_obs_gps(rtcm, obs.data[j])
        setbitu(rtcm.buff, i, 6, prn)
        i += 6
        i = _put_fields(rtcm.buff, i, f, _GPS_FIELDS[type_])
    rtcm.nbit = i
    return 1


def encode_type1001(rtcm, sync):
    """
    Encode type 1001: basic L1-only GPS RTK observables.

    :param rtcm_t rtcm: RTCM control struct
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    return _encode_gps_obs(rtcm, 1001, sync)


def encode_type1002(rtcm, sync):
    """
    Encode type 1002: extended L1-only GPS RTK observables.

    :param rtcm_t rtcm: RTCM control struct
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    return _encode_gps_obs(rtcm, 1002, sync)


def encode_type1003(rtcm, sync):
    """
    Encode type 1003: basic L1&L2 GPS RTK observables.

    :param rtcm_t rtcm: RTCM control struct
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    return _encode_gps_obs(rtcm, 1003, sync)


def encode_type1004(rtcm, sync):
    """
    Encode type 1004: extended L1&L2 GPS RTK observables.

    :param rtcm_t rtcm: RTCM control struct
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    return _encode_gps_obs(rtcm, 1004, sync)


def _encode_sta(rtcm, type_: int, sync: int) -> int:
    """encode type 1005/1006: stationary RTK reference station ARP"""
    trace(3, "encode_type%d: sync=%d\n" % (type_, sync))
    p = rtcm.sta.pos
    b = rtcm.buff
    i = 24
    hgt = 0
    if type_ == 1006:
        if 0.0 <= rtcm.sta.hgt <= 6.5535:
            hgt = ROUND(rtcm.sta.hgt / 0.0001)
        else:
            trace(2, "antenna height error: h=%.4f\n" % rtcm.sta.hgt)
    setbitu(b, i, 12, type_)
    i += 12  # message no
    setbitu(b, i, 12, rtcm.staid)
    i += 12  # ref station id
    setbitu(b, i, 6, 0)
    i += 6  # itrf realization year
    setbitu(b, i, 1, 1)
    i += 1  # gps indicator
    setbitu(b, i, 1, 1)
    i += 1  # glonass indicator
    setbitu(b, i, 1, 0)
    i += 1  # galileo indicator
    setbitu(b, i, 1, 0)
    i += 1  # ref station indicator
    set38bits(b, i, p[0] / 0.0001)
    i += 38  # antenna ref point ecef-x
    setbitu(b, i, 1, 1)
    i += 1  # oscillator indicator
    setbitu(b, i, 1, 0)
    i += 1  # reserved
    set38bits(b, i, p[1] / 0.0001)
    i += 38  # antenna ref point ecef-y
    setbitu(b, i, 2, 0)
    i += 2  # quarter cycle indicator
    set38bits(b, i, p[2] / 0.0001)
    i += 38  # antenna ref point ecef-z
    if type_ == 1006:
        setbitu(b, i, 16, hgt)
        i += 16  # antenna height
    rtcm.nbit = i
    return 1


def encode_type1005(rtcm, sync):
    """
    Encode type 1005: stationary RTK reference station ARP.

    :param rtcm_t rtcm: RTCM control struct
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    return _encode_sta(rtcm, 1005, sync)


def encode_type1006(rtcm, sync):
    """
    Encode type 1006: stationary RTK reference station ARP with height.

    :param rtcm_t rtcm: RTCM control struct
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    return _encode_sta(rtcm, 1006, sync)


def _put_str(b, i, s: str) -> int:
    s = s.encode("latin-1", "replace")[:31]
    setbitu(b, i, 8, len(s))
    i += 8
    for c in s:
        setbitu(b, i, 8, c)
        i += 8
    return i


def encode_type1007(rtcm, sync):
    """
    Encode type 1007: antenna descriptor.

    :param rtcm_t rtcm: RTCM control struct
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "encode_type1007: sync=%d\n" % sync)
    b = rtcm.buff
    i = 24
    setbitu(b, i, 12, 1007)
    i += 12
    setbitu(b, i, 12, rtcm.staid)
    i += 12
    i = _put_str(b, i, rtcm.sta.antdes)
    setbitu(b, i, 8, rtcm.sta.antsetup)
    i += 8
    rtcm.nbit = i
    return 1


def encode_type1008(rtcm, sync):
    """
    Encode type 1008: antenna descriptor & serial number.

    :param rtcm_t rtcm: RTCM control struct
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "encode_type1008: sync=%d\n" % sync)
    b = rtcm.buff
    i = 24
    setbitu(b, i, 12, 1008)
    i += 12
    setbitu(b, i, 12, rtcm.staid)
    i += 12
    i = _put_str(b, i, rtcm.sta.antdes)
    setbitu(b, i, 8, rtcm.sta.antsetup)
    i += 8
    i = _put_str(b, i, rtcm.sta.antsno)
    rtcm.nbit = i
    return 1


def _encode_glo_obs(rtcm, type_: int, sync: int) -> int:
    """encode type 1009-1012: GLONASS RTK observables"""
    if type_ != 1009:
        trace(3, "encode_type%d: sync=%d\n" % (type_, sync))
    obs = rtcm.obs
    nsat = 0
    for j in range(obs.n):
        if nsat >= RTCMSATS:
            break
        sat = obs.data[j].sat
        if satsys(sat)[0] != SYS_GLO:
            continue
        if fcn_glo(sat, rtcm) < 0:
            continue
        nsat += 1
    i = encode_head(type_, rtcm, SYS_GLO, sync, nsat)
    nsat = 0
    for j in range(obs.n):
        if nsat >= RTCMSATS:
            break
        sat = obs.data[j].sat
        sys, prn = satsys(sat)
        if sys != SYS_GLO:
            continue
        fcn = fcn_glo(sat, rtcm)
        if fcn < 0:
            continue
        nsat += 1
        f = gen_obs_glo(rtcm, obs.data[j], fcn)
        f["fcn"] = fcn
        setbitu(rtcm.buff, i, 6, prn)
        i += 6
        i = _put_fields(rtcm.buff, i, f, _GLO_FIELDS[type_])
    rtcm.nbit = i
    return 1


def encode_type1009(rtcm, sync):
    """
    Encode type 1009: basic L1-only GLONASS RTK observables.

    :param rtcm_t rtcm: RTCM control struct
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    return _encode_glo_obs(rtcm, 1009, sync)


def encode_type1010(rtcm, sync):
    """
    Encode type 1010: extended L1-only GLONASS RTK observables.

    :param rtcm_t rtcm: RTCM control struct
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    return _encode_glo_obs(rtcm, 1010, sync)


def encode_type1011(rtcm, sync):
    """
    Encode type 1011: basic L1&L2 GLONASS RTK observables.

    :param rtcm_t rtcm: RTCM control struct
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    return _encode_glo_obs(rtcm, 1011, sync)


def encode_type1012(rtcm, sync):
    """
    Encode type 1012: extended L1&L2 GLONASS RTK observables.

    :param rtcm_t rtcm: RTCM control struct
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    return _encode_glo_obs(rtcm, 1012, sync)


def encode_type1013(rtcm, sync):
    """
    Encode type 1013: system parameters.

    :param rtcm_t rtcm: RTCM control struct
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "encode_type1013: sync=%d\n" % sync)
    b = rtcm.buff
    i = 24
    ep = [2000, 1, 1, 12, 0, 0]
    utc = gpst2utc(rtcm.time)
    leaps = int(timediff(rtcm.time, utc))
    mjd = 51544.5 + (timediff(utc, epoch2time(ep))) / 86400.0
    mjdi = int(math.floor(mjd))
    x = (mjd - mjdi) * 86400.0
    tod = int(math.floor(x + 0.5)) if x >= 0 else -int(math.floor(-x + 0.5))
    setbitu(b, i, 12, 1013)
    i += 12  # message no
    setbitu(b, i, 12, 0)
    i += 12  # ref station id
    setbitu(b, i, 16, int(mjd) & 0xFFFFFFFF)
    i += 16  # MJD
    setbitu(b, i, 17, tod & 0xFFFFFFFF)
    i += 17  # time of day
    setbitu(b, i, 5, rtcm.nmsg)
    i += 5  # number of messages
    setbitu(b, i, 8, leaps)
    i += 8  # leap seconds
    for n in range(rtcm.nmsg):
        setbitu(b, i, 12, rtcm.msgs[n])
        i += 12  # message ID
        setbitu(b, i, 1, 1)
        i += 1  # synchronous
        t = rtcm.tint[n] * 10.0
        setbitu(
            b, i, 16, int(math.floor(t + 0.5)) if t >= 0 else -int(math.floor(-t + 0.5))
        )
        i += 16  # interval
    rtcm.nbit = i
    return 1


def _eph_ints(eph, sc):
    """common quantised Kepler elements. sc: scale dict"""
    v = {}
    v["sqrtA"] = ROUND_U(math.sqrt(eph.A) / P2_19)
    v["e"] = ROUND_U(eph.e / P2_33)
    v["i0"] = ROUND(eph.i0 / P2_31 / SC2RAD)
    v["OMG0"] = ROUND(eph.OMG0 / P2_31 / SC2RAD)
    v["omg"] = ROUND(eph.omg / P2_31 / SC2RAD)
    v["M0"] = ROUND(eph.M0 / P2_31 / SC2RAD)
    v["deln"] = ROUND(eph.deln / sc["deln"] / SC2RAD)
    v["idot"] = ROUND(eph.idot / P2_43 / SC2RAD)
    v["OMGd"] = ROUND(eph.OMGd / sc["OMGd"] / SC2RAD)
    v["crs"] = ROUND(eph.crs / sc["cr"])
    v["crc"] = ROUND(eph.crc / sc["cr"])
    v["cus"] = ROUND(eph.cus / sc["cu"])
    v["cuc"] = ROUND(eph.cuc / sc["cu"])
    v["cis"] = ROUND(eph.cis / sc["cu"])
    v["cic"] = ROUND(eph.cic / sc["cu"])
    v["af0"] = ROUND(eph.f0 / sc["af0"])
    v["af1"] = ROUND(eph.f1 / sc["af1"])
    v["af2"] = ROUND(eph.f2 / sc["af2"])
    return v


def _put_list(b, i, v, fields):
    for name, n, signed in fields:
        if signed:
            setbits(b, i, n, v[name])
        else:
            setbitu(b, i, n, v[name])
        i += n
    return i


_SC_GPS = {
    "deln": P2_43,
    "OMGd": P2_43,
    "cr": P2_5,
    "cu": P2_29,
    "af0": P2_31,
    "af1": P2_43,
    "af2": P2_55,
}


def encode_type1019(rtcm, sync):
    """
    Encode type 1019: GPS ephemeris.

    :param rtcm_t rtcm: RTCM control struct
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "encode_type1019: sync=%d\n" % sync)
    sys, prn = satsys(rtcm.ephsat)
    if sys != SYS_GPS:
        return 0
    eph = rtcm.nav.eph[rtcm.ephsat - 1]
    if eph.sat != rtcm.ephsat:
        return 0
    v = _eph_ints(eph, _SC_GPS)
    v["week"] = _cmod(eph.week, 1024)
    v["toe"] = ROUND(eph.toes / 16.0)
    v["toc"] = ROUND(time2gpst(eph.toc)[0] / 16.0)
    v["tgd"] = ROUND(eph.tgd[0] / P2_31)
    v.update(
        prn=prn,
        sva=eph.sva,
        code=eph.code,
        iode=eph.iode,
        iodc=eph.iodc,
        svh=eph.svh,
        flag=eph.flag,
        fit=1 if eph.fit > 4 else 0,
        mt=1019,
    )
    i = _put_list(
        rtcm.buff,
        24,
        v,
        (
            ("mt", 12, 0),
            ("prn", 6, 0),
            ("week", 10, 0),
            ("sva", 4, 0),
            ("code", 2, 0),
            ("idot", 14, 1),
            ("iode", 8, 0),
            ("toc", 16, 0),
            ("af2", 8, 1),
            ("af1", 16, 1),
            ("af0", 22, 1),
            ("iodc", 10, 0),
            ("crs", 16, 1),
            ("deln", 16, 1),
            ("M0", 32, 1),
            ("cuc", 16, 1),
            ("e", 32, 0),
            ("cus", 16, 1),
            ("sqrtA", 32, 0),
            ("toe", 16, 0),
            ("cic", 16, 1),
            ("OMG0", 32, 1),
            ("cis", 16, 1),
            ("i0", 32, 1),
            ("crc", 16, 1),
            ("omg", 32, 1),
            ("OMGd", 24, 1),
            ("tgd", 8, 1),
            ("svh", 6, 0),
            ("flag", 1, 0),
            ("fit", 1, 0),
        ),
    )
    rtcm.nbit = i
    return 1


def encode_type1020(rtcm, sync):
    """
    Encode type 1020: GLONASS ephemeris.

    :param rtcm_t rtcm: RTCM control struct
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "encode_type1020: sync=%d\n" % sync)
    sys, prn = satsys(rtcm.ephsat)
    if sys != SYS_GLO:
        return 0
    geph = rtcm.nav.geph[prn - 1]
    if geph.sat != rtcm.ephsat:
        return 0
    fcn = geph.frq + 7

    # time of frame within day (utc(su) + 3 hr)
    time = timeadd(gpst2utc(geph.tof), 10800.0)
    ep = time2epoch(time)
    tk_h = int(ep[3])
    tk_m = int(ep[4])
    tk_s = ROUND(ep[5] / 30.0)

    # number of days since jan 1 in leap year
    ep[0] = math.floor(ep[0] / 4.0) * 4.0
    ep[1] = ep[2] = 1.0
    ep[3] = ep[4] = ep[5] = 0.0
    NT = int(math.floor(timediff(time, epoch2time(ep)) / 86400.0 + 1.0))

    # index of time interval within day (utc(su) + 3 hr)
    time = timeadd(gpst2utc(geph.toe), 10800.0)
    ep = time2epoch(time)
    tb = ROUND((ep[3] * 3600.0 + ep[4] * 60.0 + ep[5]) / 900.0)

    pos = [ROUND(geph.pos[j] / P2_11 / 1e3) for j in range(3)]
    vel = [ROUND(geph.vel[j] / P2_20 / 1e3) for j in range(3)]
    acc = [ROUND(geph.acc[j] / P2_30 / 1e3) for j in range(3)]
    gamn = ROUND(geph.gamn / P2_40)
    taun = ROUND(geph.taun / P2_30)
    dtaun = ROUND(geph.dtaun / P2_30)
    Bn = (geph.svh >> 0) & 1
    Cn = (geph.svh >> 1) & 1
    Cn_a = (geph.svh >> 2) & 1
    ln = (geph.svh >> 2) & 1
    M = (geph.flags >> 7) & 3
    P4 = (geph.flags >> 6) & 1
    P3 = (geph.flags >> 5) & 1
    P2 = (geph.flags >> 4) & 1
    P1 = (geph.flags >> 2) & 3
    P = geph.flags & 3

    b = rtcm.buff
    i = 24
    for n, val in (
        (12, 1020),
        (6, prn),
        (5, fcn),
        (1, Cn),
        (1, Cn_a),
        (2, P1),
        (5, tk_h),
        (6, tk_m),
        (1, tk_s),
        (1, Bn),
        (1, P2),
        (7, tb),
    ):
        setbitu(b, i, n, val)
        i += n
    for j in range(3):
        setbitg(b, i, 24, vel[j])
        i += 24
        setbitg(b, i, 27, pos[j])
        i += 27
        setbitg(b, i, 5, acc[j])
        i += 5
    setbitu(b, i, 1, P3)
    i += 1
    setbitg(b, i, 11, gamn)
    i += 11
    setbitu(b, i, 2, P)
    i += 2
    setbitu(b, i, 1, ln)
    i += 1
    setbitg(b, i, 22, taun)
    i += 22
    setbitg(b, i, 5, dtaun)
    i += 5
    for n, val in (
        (5, geph.age),
        (1, P4),
        (4, geph.sva),
        (11, NT),
        (2, M),
        (1, 0),
        (11, 0),
        (32, 0),
        (5, 0),
        (22, 0),
        (1, 0),
        (7, 0),
    ):
        setbitu(b, i, n, val)
        i += n
    rtcm.nbit = i
    return 1


def encode_type1033(rtcm, sync):
    """
    Encode type 1033: receiver and antenna descriptor.

    :param rtcm_t rtcm: RTCM control struct
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "encode_type1033: sync=%d\n" % sync)
    b = rtcm.buff
    i = 24
    setbitu(b, i, 12, 1033)
    i += 12
    setbitu(b, i, 12, rtcm.staid)
    i += 12
    i = _put_str(b, i, rtcm.sta.antdes)
    setbitu(b, i, 8, rtcm.sta.antsetup)
    i += 8
    i = _put_str(b, i, rtcm.sta.antsno)
    i = _put_str(b, i, rtcm.sta.rectype)
    i = _put_str(b, i, rtcm.sta.recver)
    i = _put_str(b, i, rtcm.sta.recsno)
    rtcm.nbit = i
    return 1


def encode_type1041(rtcm, sync):
    """
    Encode type 1041: NavIC/IRNSS ephemeris.

    :param rtcm_t rtcm: RTCM control struct
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "encode_type1041: sync=%d\n" % sync)
    sys, prn = satsys(rtcm.ephsat)
    if sys != SYS_IRN:
        return 0
    eph = rtcm.nav.eph[rtcm.ephsat - 1]
    if eph.sat != rtcm.ephsat:
        return 0
    v = _eph_ints(
        eph,
        {
            "deln": P2_41,
            "OMGd": P2_41,
            "cr": 0.0625,
            "cu": P2_28,
            "af0": P2_31,
            "af1": P2_43,
            "af2": P2_55,
        },
    )
    v["week"] = _cmod(eph.week, 1024)
    v["toe"] = ROUND(eph.toes / 16.0)
    v["toc"] = ROUND(time2gpst(eph.toc)[0] / 16.0)
    v["tgd"] = ROUND(eph.tgd[0] / P2_31)
    v.update(prn=prn, sva=eph.sva, iode=eph.iode, svh=eph.svh, mt=1041)
    b = rtcm.buff
    i = _put_list(
        b,
        24,
        v,
        (
            ("mt", 12, 0),
            ("prn", 6, 0),
            ("week", 10, 0),
            ("af0", 22, 1),
            ("af1", 16, 1),
            ("af2", 8, 1),
            ("sva", 4, 0),
            ("toc", 16, 0),
            ("tgd", 8, 1),
            ("deln", 22, 1),
        ),
    )
    setbitu(b, i, 8, eph.iode)
    i += 8 + 10  # IODEC
    i = _put_list(
        b,
        i,
        v,
        (
            ("svh", 2, 0),
            ("cuc", 15, 1),
            ("cus", 15, 1),
            ("cic", 15, 1),
            ("cis", 15, 1),
            ("crc", 15, 1),
            ("crs", 15, 1),
            ("idot", 14, 1),
            ("M0", 32, 1),
            ("toe", 16, 0),
            ("e", 32, 0),
            ("sqrtA", 32, 0),
            ("OMG0", 32, 1),
            ("omg", 32, 1),
            ("OMGd", 22, 1),
        ),
    )
    setbits(b, i, 32, v["i0"])
    i += 32 + 4
    rtcm.nbit = i
    return 1


def encode_type1044(rtcm, sync):
    """
    Encode type 1044: QZSS ephemeris.

    :param rtcm_t rtcm: RTCM control struct
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "encode_type1044: sync=%d\n" % sync)
    sys, prn = satsys(rtcm.ephsat)
    if sys != SYS_QZS:
        return 0
    eph = rtcm.nav.eph[rtcm.ephsat - 1]
    if eph.sat != rtcm.ephsat:
        return 0
    v = _eph_ints(eph, _SC_GPS)
    v["week"] = _cmod(eph.week, 1024)
    v["toe"] = ROUND(eph.toes / 16.0)
    v["toc"] = ROUND(time2gpst(eph.toc)[0] / 16.0)
    v["tgd"] = ROUND(eph.tgd[0] / P2_31)
    v.update(
        prn=prn - 192,
        sva=eph.sva,
        code=eph.code,
        iode=eph.iode,
        iodc=eph.iodc,
        svh=eph.svh,
        fit=1 if eph.fit > 2 else 0,
        mt=1044,
    )
    i = _put_list(
        rtcm.buff,
        24,
        v,
        (
            ("mt", 12, 0),
            ("prn", 4, 0),
            ("toc", 16, 0),
            ("af2", 8, 1),
            ("af1", 16, 1),
            ("af0", 22, 1),
            ("iode", 8, 0),
            ("crs", 16, 1),
            ("deln", 16, 1),
            ("M0", 32, 1),
            ("cuc", 16, 1),
            ("e", 32, 0),
            ("cus", 16, 1),
            ("sqrtA", 32, 0),
            ("toe", 16, 0),
            ("cic", 16, 1),
            ("OMG0", 32, 1),
            ("cis", 16, 1),
            ("i0", 32, 1),
            ("crc", 16, 1),
            ("omg", 32, 1),
            ("OMGd", 24, 1),
            ("idot", 14, 1),
            ("code", 2, 0),
            ("week", 10, 0),
            ("sva", 4, 0),
            ("svh", 6, 0),
            ("tgd", 8, 1),
            ("iodc", 10, 0),
            ("fit", 1, 0),
        ),
    )
    rtcm.nbit = i
    return 1


_SC_GAL = {
    "deln": P2_43,
    "OMGd": P2_43,
    "cr": P2_5,
    "cu": P2_29,
    "af0": P2_34,
    "af1": P2_46,
    "af2": P2_59,
}
_GAL_COMMON = (
    ("mt", 12, 0),
    ("prn", 6, 0),
    ("week", 12, 0),
    ("iode", 10, 0),
    ("sva", 8, 0),
    ("idot", 14, 1),
    ("toc", 14, 0),
    ("af2", 6, 1),
    ("af1", 21, 1),
    ("af0", 31, 1),
    ("crs", 16, 1),
    ("deln", 16, 1),
    ("M0", 32, 1),
    ("cuc", 16, 1),
    ("e", 32, 0),
    ("cus", 16, 1),
    ("sqrtA", 32, 0),
    ("toe", 14, 0),
    ("cic", 16, 1),
    ("OMG0", 32, 1),
    ("cis", 16, 1),
    ("i0", 32, 1),
    ("crc", 16, 1),
    ("omg", 32, 1),
    ("OMGd", 24, 1),
    ("bgd1", 10, 1),
)


def _gal_eph(rtcm, mt, off):
    sys, prn = satsys(rtcm.ephsat)
    if sys != SYS_GAL:
        return None
    eph = rtcm.nav.eph[rtcm.ephsat - 1 + off]
    if eph.sat != rtcm.ephsat:
        return None
    v = _eph_ints(eph, _SC_GAL)
    v["week"] = _cmod(eph.week - 1024, 4096)  # gst-week = gal-week - 1024
    v["toe"] = ROUND(eph.toes / 60.0)
    v["toc"] = ROUND(time2gpst(eph.toc)[0] / 60.0)
    v["bgd1"] = ROUND(eph.tgd[0] / P2_32)  # E5a/E1
    v["bgd2"] = ROUND(eph.tgd[1] / P2_32)  # E5b/E1
    v.update(prn=prn, iode=eph.iode, sva=eph.sva, mt=mt)
    return eph, v


def encode_type1045(rtcm, sync):
    """
    Encode type 1045: Galileo F/NAV satellite ephemeris.

    :param rtcm_t rtcm: RTCM control struct
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "encode_type1045: sync=%d\n" % sync)
    r = _gal_eph(rtcm, 1045, MAXSAT)
    if r is None:
        return 0
    eph, v = r
    v["oshs"] = (eph.svh >> 4) & 3  # E5a SVH
    v["osdvs"] = (eph.svh >> 3) & 1  # E5a DVS
    v["rsv"] = 0
    i = _put_list(
        rtcm.buff, 24, v, _GAL_COMMON + (("oshs", 2, 0), ("osdvs", 1, 0), ("rsv", 7, 0))
    )
    rtcm.nbit = i
    return 1


def encode_type1046(rtcm, sync):
    """
    Encode type 1046: Galileo I/NAV satellite ephemeris.

    :param rtcm_t rtcm: RTCM control struct
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "encode_type1046: sync=%d\n" % sync)
    r = _gal_eph(rtcm, 1046, 0)
    if r is None:
        return 0
    eph, v = r
    v["oshs1"] = (eph.svh >> 7) & 3  # E5b SVH
    v["osdvs1"] = (eph.svh >> 6) & 1  # E5b DVS
    v["oshs2"] = (eph.svh >> 1) & 3  # E1 SVH
    v["osdvs2"] = (eph.svh >> 0) & 1  # E1 DVS
    i = _put_list(
        rtcm.buff,
        24,
        v,
        _GAL_COMMON
        + (
            ("bgd2", 10, 1),
            ("oshs1", 2, 0),
            ("osdvs1", 1, 0),
            ("oshs2", 2, 0),
            ("osdvs2", 1, 0),
        ),
    )
    rtcm.nbit = i
    return 1


def _encode_bds_eph(rtcm, mt, sync):
    """encode type 1042 / 63: BeiDou ephemerides"""
    trace(3, "encode_type%d: sync=%d\n" % (mt, sync))
    sys, prn = satsys(rtcm.ephsat)
    if sys != SYS_CMP:
        return 0
    eph = rtcm.nav.eph[rtcm.ephsat - 1]
    if eph.sat != rtcm.ephsat:
        return 0
    v = _eph_ints(
        eph,
        {
            "deln": P2_43,
            "OMGd": P2_43,
            "cr": P2_6,
            "cu": P2_31,
            "af0": P2_33,
            "af1": P2_50,
            "af2": P2_66,
        },
    )
    v["week"] = _cmod(eph.week, 8192)
    v["toe"] = ROUND(eph.toes / 8.0)
    v["toc"] = ROUND(time2bdt(gpst2bdt(eph.toc))[0] / 8.0)  # gpst -> bdt
    v["tgd1"] = ROUND(eph.tgd[0] / 1e-10)
    v["tgd2"] = ROUND(eph.tgd[1] / 1e-10)
    v.update(prn=prn, sva=eph.sva, iode=eph.iode, iodc=eph.iodc, svh=eph.svh, mt=mt)
    i = _put_list(
        rtcm.buff,
        24,
        v,
        (
            ("mt", 12, 0),
            ("prn", 6, 0),
            ("week", 13, 0),
            ("sva", 4, 0),
            ("idot", 14, 1),
            ("iode", 5, 0),
            ("toc", 17, 0),
            ("af2", 11, 1),
            ("af1", 22, 1),
            ("af0", 24, 1),
            ("iodc", 5, 0),
            ("crs", 18, 1),
            ("deln", 16, 1),
            ("M0", 32, 1),
            ("cuc", 18, 1),
            ("e", 32, 0),
            ("cus", 18, 1),
            ("sqrtA", 32, 0),
            ("toe", 17, 0),
            ("cic", 18, 1),
            ("OMG0", 32, 1),
            ("cis", 18, 1),
            ("i0", 32, 1),
            ("crc", 18, 1),
            ("omg", 32, 1),
            ("OMGd", 24, 1),
            ("tgd1", 10, 1),
            ("tgd2", 10, 1),
            ("svh", 1, 0),
        ),
    )
    rtcm.nbit = i
    return 1


def encode_type1042(rtcm, sync):
    """
    Encode type 1042: BeiDou ephemeris.

    :param rtcm_t rtcm: RTCM control struct
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    return _encode_bds_eph(rtcm, 1042, sync)


def encode_type63(rtcm, sync):
    """
    Encode type 63: BeiDou ephemeris (RTCM draft).

    :param rtcm_t rtcm: RTCM control struct
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    return _encode_bds_eph(rtcm, 63, sync)


# SSR -------------------------------------------------------------------------
def encode_ssr_head(
    type_, rtcm, sys, subtype, nsat, sync, iod, udint, refd, provid, solid
) -> int:
    """
    Encode SSR header.

    :param int type_: message type
    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :param int subtype: message subtype (IGS SSR 4076, 0: none)
    :param int nsat: number of satellites
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :param int iod: issue of data SSR
    :param float udint: update interval index
    :param int refd: satellite reference datum (0: ITRF, 1: regional)
    :param int provid: provider ID
    :param int solid: solution ID
    :return: next bit position (0: error)
    :rtype: int
    """
    trace(
        4,
        "encode_ssr_head: type=%d sys=%d subtype=%d nsat=%d sync=%d "
        "iod=%d udint=%.0f\n" % (type_, sys, subtype, nsat, sync, iod, udint),
    )
    b = rtcm.buff
    i = 24
    if subtype == 0:  # RTCM SSR
        ns = 4 if sys == SYS_QZS else 6
        base = {
            SYS_GPS: (1265, 1056),
            SYS_GLO: (1266, 1062),
            SYS_GAL: (1267, 1239),
            SYS_QZS: (1268, 1245),
            SYS_CMP: (1269, 1257),
            SYS_SBS: (1270, 1251),
        }.get(sys)
        if base is None:
            return 0
        msgno = base[0] if type_ == 7 else base[1] + type_
        setbitu(b, i, 12, msgno)
        i += 12  # message type
        if sys == SYS_GLO:
            tow, _ = time2gpst(timeadd(gpst2utc(rtcm.time), 10800.0))
            epoch = _cmod(ROUND(tow), 86400)
            setbitu(b, i, 17, epoch)
            i += 17  # GLONASS epoch time
        else:
            tow, _ = time2gpst(rtcm.time)
            epoch = _cmod(ROUND(tow), 604800)
            setbitu(b, i, 20, epoch)
            i += 20  # GPS epoch time
    else:  # IGS SSR
        ns = 6
        tow, _ = time2gpst(rtcm.time)
        epoch = _cmod(ROUND(tow), 604800)
        setbitu(b, i, 12, 4076)
        i += 12  # message type
        setbitu(b, i, 3, 1)
        i += 3  # version
        setbitu(b, i, 8, subtype)
        i += 8  # subtype
        setbitu(b, i, 20, epoch)
        i += 20  # SSR epoch time
    udi = 0
    while udi < 15:
        if ssrudint[udi] >= udint:
            break
        udi += 1
    setbitu(b, i, 4, udi)
    i += 4  # update interval
    setbitu(b, i, 1, sync)
    i += 1  # multiple message indicator
    if subtype == 0 and type_ in (1, 4):
        setbitu(b, i, 1, refd)
        i += 1  # satellite ref datum
    setbitu(b, i, 4, iod)
    i += 4  # IOD SSR
    setbitu(b, i, 16, provid)
    i += 16  # provider ID
    setbitu(b, i, 4, solid)
    i += 4  # solution ID
    if subtype > 0 and type_ in (1, 4):
        setbitu(b, i, 1, refd)
        i += 1  # global/regional CRS indicator
    if type_ == 7:
        setbitu(b, i, 1, 0)
        i += 1  # dispersive bias consistency ind
        setbitu(b, i, 1, 0)
        i += 1  # MW consistency indicator
    setbitu(b, i, ns, nsat)
    i += ns  # no of satellites
    return i


def _pad32(lst):
    return lst + [0] * (32 - len(lst))


# RTCM SSR signal and tracking mode IDs
codes_gps = _pad32(
    [
        CODE_L1C,
        CODE_L1P,
        CODE_L1W,
        0,
        0,
        CODE_L2C,
        CODE_L2D,
        CODE_L2S,
        CODE_L2L,
        CODE_L2X,
        CODE_L2P,
        CODE_L2W,
        CODE_L2Y,
        CODE_L2M,
        CODE_L5I,
        CODE_L5Q,
        CODE_L5X,
        CODE_L1S,
        CODE_L1L,
        CODE_L1X,
    ]
)
codes_glo = _pad32(
    [
        CODE_L1C,
        CODE_L1P,
        CODE_L2C,
        CODE_L2P,
        CODE_L4A,
        CODE_L4B,
        CODE_L4X,
        CODE_L6A,
        CODE_L6B,
        CODE_L6X,
        CODE_L3I,
        CODE_L3Q,
        CODE_L3X,
    ]
)
codes_gal = _pad32(
    [
        CODE_L1A,
        CODE_L1B,
        CODE_L1C,
        CODE_L1X,
        CODE_L1Z,
        CODE_L5I,
        CODE_L5Q,
        CODE_L5X,
        CODE_L7I,
        CODE_L7Q,
        CODE_L7X,
        CODE_L8I,
        CODE_L8Q,
        CODE_L8X,
        CODE_L6A,
        CODE_L6B,
        CODE_L6C,
        CODE_L6X,
        CODE_L6Z,
    ]
)
codes_qzs = _pad32(
    [
        CODE_L1C,
        CODE_L1S,
        CODE_L1L,
        CODE_L2S,
        CODE_L2L,
        CODE_L2X,
        CODE_L5I,
        CODE_L5Q,
        CODE_L5X,
        CODE_L6S,
        CODE_L6L,
        CODE_L6X,
        CODE_L1X,
        CODE_L1Z,
        CODE_L5D,
        CODE_L5P,
        CODE_L5Z,
        CODE_L6E,
        CODE_L6Z,
    ]
)
codes_bds = _pad32(
    [
        CODE_L2I,
        CODE_L2Q,
        CODE_L2X,
        CODE_L6I,
        CODE_L6Q,
        CODE_L6X,
        CODE_L7I,
        CODE_L7Q,
        CODE_L7X,
        CODE_L1D,
        CODE_L1P,
        CODE_L1X,
        CODE_L5D,
        CODE_L5P,
        CODE_L5X,
        CODE_L1A,
        0,
        0,
        CODE_L6A,
    ]
)
codes_sbs = _pad32([CODE_L1C, CODE_L5I, CODE_L5Q])
# IGS SSR signal and tracking mode IDs
codes_igs_gps = _pad32(
    [
        CODE_L1C,
        CODE_L1P,
        CODE_L1W,
        CODE_L1S,
        CODE_L1L,
        CODE_L2C,
        CODE_L2D,
        CODE_L2S,
        CODE_L2L,
        0,
        CODE_L2P,
        CODE_L2W,
        0,
        0,
        CODE_L5I,
        CODE_L5Q,
    ]
)
codes_igs_glo = _pad32(
    [
        CODE_L1C,
        CODE_L1P,
        CODE_L2C,
        CODE_L2P,
        CODE_L4A,
        CODE_L4B,
        CODE_L6A,
        CODE_L6B,
        CODE_L3I,
        CODE_L3Q,
    ]
)
codes_igs_gal = _pad32(
    [
        CODE_L1A,
        CODE_L1B,
        CODE_L1C,
        0,
        0,
        CODE_L5I,
        CODE_L5Q,
        0,
        CODE_L7I,
        CODE_L7Q,
        0,
        0,
        0,
        0,
        CODE_L6A,
        CODE_L6B,
        CODE_L6C,
    ]
)
codes_igs_qzs = _pad32(
    [
        CODE_L1C,
        CODE_L1S,
        CODE_L1L,
        CODE_L2S,
        CODE_L2L,
        0,
        CODE_L5I,
        CODE_L5Q,
        0,
        CODE_L6S,
        CODE_L6L,
        0,
        0,
        0,
        0,
        0,
        0,
        CODE_L6E,
    ]
)
codes_igs_bds = _pad32(
    [
        CODE_L2I,
        CODE_L2Q,
        0,
        CODE_L6I,
        CODE_L6Q,
        0,
        CODE_L7I,
        CODE_L7Q,
        0,
        CODE_L1D,
        CODE_L1P,
        0,
        CODE_L5D,
        CODE_L5P,
        0,
        CODE_L1A,
        0,
        0,
        CODE_L6A,
    ]
)
codes_igs_sbs = _pad32([CODE_L1C, CODE_L5I, CODE_L5Q])

_SSR_NP = {
    SYS_GPS: (6, 0),
    SYS_GLO: (5, 0),
    SYS_GAL: (6, 0),
    SYS_QZS: (4, 192),
    SYS_CMP: (6, 0),
    SYS_SBS: (6, 120),
}
_SSR_NIJ = {
    SYS_GPS: (8, 0),
    SYS_GLO: (8, 0),
    SYS_GAL: (10, 0),
    SYS_QZS: (8, 0),
    SYS_CMP: (10, 24),
    SYS_SBS: (9, 24),
}
_SSR_CODES = {
    SYS_GPS: codes_gps,
    SYS_GLO: codes_glo,
    SYS_GAL: codes_gal,
    SYS_QZS: codes_qzs,
    SYS_CMP: codes_bds,
    SYS_SBS: codes_sbs,
}
_SSR_CODES_IGS = {
    SYS_GPS: codes_igs_gps,
    SYS_GLO: codes_igs_glo,
    SYS_GAL: codes_igs_gal,
    SYS_QZS: codes_igs_qzs,
    SYS_CMP: codes_igs_bds,
    SYS_SBS: codes_igs_sbs,
}


def _ssr_np(sys, subtype):
    """(np, offp) or None"""
    if sys not in _SSR_NP:
        return None
    np_, offp = _SSR_NP[sys]
    if subtype > 0:  # IGS SSR
        np_ = 6
        if sys == SYS_SBS:
            offp = 119
    return np_, offp


def _ssr_sats(rtcm, sys, k):
    """satellites with SSR updates for sys: (list of (j,prn), udint, iod, refd)"""
    sats = []
    udint = 0.0
    iod = refd = 0
    for j in range(MAXSAT):
        s, prn = satsys(j + 1)
        if s != sys or not rtcm.ssr[j].update:
            continue
        sats.append((j, prn))
        udint = rtcm.ssr[j].udi[k]
        iod = rtcm.ssr[j].iod[k]
        refd = rtcm.ssr[j].refd
    return sats, udint, iod, refd


def _encode_ssr_orbclk(rtcm, sys, subtype, sync, typ):
    """encode SSR 1 (orbit) or SSR 4 (combined orbit and clock)"""
    trace(3, "encode_ssr%d: sys=%d subtype=%d sync=%d\n" % (typ, sys, subtype, sync))
    r = _ssr_np(sys, subtype)
    if r is None:
        return 0
    np_, offp = r
    ni, nj = _SSR_NIJ[sys]
    if subtype > 0:
        ni, nj = 8, 0
    sats, udint, iod, refd = _ssr_sats(rtcm, sys, 0)
    i = encode_ssr_head(
        typ, rtcm, sys, subtype, len(sats), sync, iod, udint, refd, 0, 0
    )
    b = rtcm.buff
    for j, prn in sats:
        ssr = rtcm.ssr[j]
        iode = ssr.iode  # SBAS/BDS: toe/t0 modulo
        iodcrc = ssr.iodcrc  # SBAS/BDS: IOD CRC
        if subtype > 0:
            iode &= 0xFF
        deph = [
            ROUND(ssr.deph[0] / 1e-4),
            ROUND(ssr.deph[1] / 4e-4),
            ROUND(ssr.deph[2] / 4e-4),
        ]
        ddeph = [
            ROUND(ssr.ddeph[0] / 1e-6),
            ROUND(ssr.ddeph[1] / 4e-6),
            ROUND(ssr.ddeph[2] / 4e-6),
        ]
        setbitu(b, i, np_, prn - offp)
        i += np_  # satellite ID
        setbitu(b, i, ni, iode)
        i += ni  # IODE
        setbitu(b, i, nj, iodcrc)
        i += nj  # IODCRC
        setbits(b, i, 22, deph[0])
        i += 22  # delta radial
        setbits(b, i, 20, deph[1])
        i += 20  # delta along-track
        setbits(b, i, 20, deph[2])
        i += 20  # delta cross-track
        setbits(b, i, 21, ddeph[0])
        i += 21  # dot delta radial
        setbits(b, i, 19, ddeph[1])
        i += 19  # dot delta along-track
        setbits(b, i, 19, ddeph[2])
        i += 19  # dot delta cross-track
        if typ == 4:
            i = _put_dclk(b, i, ssr)
    rtcm.nbit = i
    return 1


def _put_dclk(b, i, ssr):
    dclk = [
        ROUND(ssr.dclk[0] / 1e-4),
        ROUND(ssr.dclk[1] / 1e-6),
        ROUND(ssr.dclk[2] / 2e-8),
    ]
    setbits(b, i, 22, dclk[0])
    i += 22  # delta clock C0
    setbits(b, i, 21, dclk[1])
    i += 21  # delta clock C1
    setbits(b, i, 27, dclk[2])
    i += 27  # delta clock C2
    return i


def encode_ssr1(rtcm, sys, subtype, sync):
    """
    Encode SSR 1: orbit corrections.

    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :param int subtype: message subtype (IGS SSR 4076, 0: none)
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    return _encode_ssr_orbclk(rtcm, sys, subtype, sync, 1)


def encode_ssr4(rtcm, sys, subtype, sync):
    """
    Encode SSR 4: combined orbit and clock corrections.

    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :param int subtype: message subtype (IGS SSR 4076, 0: none)
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    return _encode_ssr_orbclk(rtcm, sys, subtype, sync, 4)


def encode_ssr2(rtcm, sys, subtype, sync):
    """
    Encode SSR 2: clock corrections.

    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :param int subtype: message subtype (IGS SSR 4076, 0: none)
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "encode_ssr2: sys=%d subtype=%d sync=%d\n" % (sys, subtype, sync))
    r = _ssr_np(sys, subtype)
    if r is None:
        return 0
    np_, offp = r
    sats, udint, iod, _ = _ssr_sats(rtcm, sys, 1)
    i = encode_ssr_head(2, rtcm, sys, subtype, len(sats), sync, iod, udint, 0, 0, 0)
    b = rtcm.buff
    for j, prn in sats:
        setbitu(b, i, np_, prn - offp)
        i += np_  # satellite ID
        i = _put_dclk(b, i, rtcm.ssr[j])
    rtcm.nbit = i
    return 1


def _ssr_codes(sys, subtype):
    if subtype > 0:
        if sys not in _SSR_CODES_IGS:
            return None
        offp = {SYS_QZS: 192, SYS_SBS: 119}.get(sys, 0)
        return 6, offp, _SSR_CODES_IGS[sys]
    if sys not in _SSR_CODES:
        return None
    np_, offp = _SSR_NP[sys]
    return np_, offp, _SSR_CODES[sys]


def encode_ssr3(rtcm, sys, subtype, sync):
    """
    Encode SSR 3: satellite code biases.

    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :param int subtype: message subtype (IGS SSR 4076, 0: none)
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "encode_ssr3: sys=%d subtype=%d sync=%d\n" % (sys, subtype, sync))
    r = _ssr_codes(sys, subtype)
    if r is None:
        return 0
    np_, offp, codes = r
    sats, udint, iod, _ = _ssr_sats(rtcm, sys, 4)
    i = encode_ssr_head(3, rtcm, sys, subtype, len(sats), sync, iod, udint, 0, 0, 0)
    b = rtcm.buff
    for j, prn in sats:
        code = []
        bias = []
        for k in range(32):
            if not codes[k] or rtcm.ssr[j].cbias[codes[k] - 1] == 0.0:
                continue
            code.append(k)
            bias.append(ROUND(rtcm.ssr[j].cbias[codes[k] - 1] / 0.01))
        setbitu(b, i, np_, prn - offp)
        i += np_  # satellite ID
        setbitu(b, i, 5, len(code))
        i += 5  # number of code biases
        for k, c in enumerate(code):
            setbitu(b, i, 5, c)
            i += 5  # signal indicator
            setbits(b, i, 14, bias[k])
            i += 14  # code bias
    rtcm.nbit = i
    return 1


def encode_ssr5(rtcm, sys, subtype, sync):
    """
    Encode SSR 5: URA.

    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :param int subtype: message subtype (IGS SSR 4076, 0: none)
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "encode_ssr5: sys=%d subtype=%d sync=%d\n" % (sys, subtype, sync))
    r = _ssr_np(sys, subtype)
    if r is None:
        return 0
    np_, offp = r
    sats, udint, iod, _ = _ssr_sats(rtcm, sys, 3)
    i = encode_ssr_head(5, rtcm, sys, subtype, len(sats), sync, iod, udint, 0, 0, 0)
    b = rtcm.buff
    for j, prn in sats:
        setbitu(b, i, np_, prn - offp)
        i += np_  # satellite id
        setbitu(b, i, 6, rtcm.ssr[j].ura)
        i += 6  # ssr ura
    rtcm.nbit = i
    return 1


def encode_ssr6(rtcm, sys, subtype, sync):
    """
    Encode SSR 6: high rate clock correction.

    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :param int subtype: message subtype (IGS SSR 4076, 0: none)
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "encode_ssr6: sys=%d subtype=%d sync=%d\n" % (sys, subtype, sync))
    r = _ssr_np(sys, subtype)
    if r is None:
        return 0
    np_, offp = r
    sats, udint, iod, _ = _ssr_sats(rtcm, sys, 2)
    i = encode_ssr_head(6, rtcm, sys, subtype, len(sats), sync, iod, udint, 0, 0, 0)
    b = rtcm.buff
    for j, prn in sats:
        hrclk = ROUND(rtcm.ssr[j].hrclk / 1e-4)
        setbitu(b, i, np_, prn - offp)
        i += np_  # satellite ID
        setbits(b, i, 22, hrclk)
        i += 22  # high rate clock corr
    rtcm.nbit = i
    return 1


def encode_ssr7(rtcm, sys, subtype, sync):
    """
    Encode SSR 7: satellite phase biases.

    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :param int subtype: message subtype (IGS SSR 4076, 0: none)
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "encode_ssr7: sys=%d subtype=%d sync=%d\n" % (sys, subtype, sync))
    r = _ssr_codes(sys, subtype)
    if r is None:
        return 0
    np_, offp, codes = r
    sats, udint, iod, _ = _ssr_sats(rtcm, sys, 5)
    i = encode_ssr_head(7, rtcm, sys, subtype, len(sats), sync, iod, udint, 0, 0, 0)
    b = rtcm.buff
    for j, prn in sats:
        ssr = rtcm.ssr[j]
        code = []
        pbias = []
        for k in range(32):
            if not codes[k] or ssr.pbias[codes[k] - 1] == 0.0:
                continue
            code.append(k)
            pbias.append(ROUND(ssr.pbias[codes[k] - 1] / 0.0001))
        yaw_ang = ROUND(ssr.yaw_ang / 180.0 * 256.0)
        yaw_rate = ROUND(ssr.yaw_rate / 180.0 * 8192.0)
        setbitu(b, i, np_, prn - offp)
        i += np_  # satellite ID
        setbitu(b, i, 5, len(code))
        i += 5  # number of code biases
        setbitu(b, i, 9, yaw_ang)
        i += 9  # yaw angle
        setbits(b, i, 8, yaw_rate)
        i += 8  # yaw rate
        for k, c in enumerate(code):
            setbitu(b, i, 5, c)
            i += 5  # signal indicator
            setbitu(b, i, 1, 0)
            i += 1  # integer-indicator
            setbitu(b, i, 2, 0)
            i += 2  # WL integer-indicator
            setbitu(b, i, 4, 0)
            i += 4  # discont counter
            setbits(b, i, 20, pbias[k])
            i += 20  # phase bias
    rtcm.nbit = i
    return 1


# MSM -------------------------------------------------------------------------
def to_satid(sys: int, sat: int) -> int:
    """
    Satellite number to MSM satellite ID.

    :param int sys: satellite system (``SYS_???``)
    :param int sat: satellite number
    :return: satellite ID (0: error)
    :rtype: int
    """
    s, prn = satsys(sat)
    if s != sys:
        return 0
    if sys == SYS_QZS:
        prn -= MINPRNQZS - 1
    elif sys == SYS_SBS:
        prn -= MINPRNSBS - 1
    return prn


_MSM_SIGTAB = {
    SYS_GPS: msm_sig_gps,
    SYS_GLO: msm_sig_glo,
    SYS_GAL: msm_sig_gal,
    SYS_QZS: msm_sig_qzs,
    SYS_SBS: msm_sig_sbs,
    SYS_CMP: msm_sig_bds,
    SYS_IRN: msm_sig_irn,
}
_GPS_SIGCONV = {
    CODE_L1Y: CODE_L1P,
    CODE_L1M: CODE_L1P,
    CODE_L1N: CODE_L1P,
    CODE_L2D: CODE_L2P,
    CODE_L2Y: CODE_L2P,
    CODE_L2M: CODE_L2P,
    CODE_L2N: CODE_L2P,
}


def to_sigid(sys: int, code: int) -> int:
    """
    Observation code to MSM signal ID.

    :param int sys: satellite system (``SYS_???``)
    :param int code: observation code (``CODE_???``)
    :return: signal ID (0: error)
    :rtype: int
    """
    if sys == SYS_GPS:
        code = _GPS_SIGCONV.get(code, code)
    sig = code2obs(code)
    if not sig:
        return 0
    msm_sig = _MSM_SIGTAB.get(sys)
    if msm_sig is None:
        return 0
    for i in range(32):
        if sig == msm_sig[i]:
            return i + 1
    return 0


def gen_msm_index(rtcm, sys, sat_ind, sig_ind, cell_ind):
    """
    Generate the MSM satellite, signal and cell indices.

    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :param list sat_ind: satellite indices
    :param list sig_ind: signal indices
    :param list cell_ind: cell indices
    :return: (number of satellites, number of signals, number of cells)
    :rtype: tuple
    """
    nsat = nsig = ncell = 0
    obs = rtcm.obs
    for i in range(obs.n):
        sat = to_satid(sys, obs.data[i].sat)
        if not sat:
            continue
        for j in range(NFREQ + NEXOBS):
            sig = to_sigid(sys, obs.data[i].code[j])
            if not sig:
                continue
            sat_ind[sat - 1] = sig_ind[sig - 1] = 1
    for i in range(64):
        if sat_ind[i]:
            nsat += 1
            sat_ind[i] = nsat
    for i in range(32):
        if sig_ind[i]:
            nsig += 1
            sig_ind[i] = nsig
    for i in range(obs.n):
        sat = to_satid(sys, obs.data[i].sat)
        if not sat:
            continue
        for j in range(NFREQ + NEXOBS):
            sig = to_sigid(sys, obs.data[i].code[j])
            if not sig:
                continue
            cell = sig_ind[sig - 1] - 1 + (sat_ind[sat - 1] - 1) * nsig
            cell_ind[cell] = 1
    for i in range(nsat * nsig):
        if cell_ind[i] and ncell < 64:
            ncell += 1
            cell_ind[i] = ncell
    return nsat, nsig, ncell


def gen_msm_sat(rtcm, sys, sat_ind, rrng, rrate, info):
    """
    Generate MSM satellite data fields.

    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :param list sat_ind: satellite indices
    :param list rrng: rough ranges (m)
    :param list rrate: rough phase-range rates (m/s)
    :param info: extended satellite information
    :type info: list or None
    """
    for i in range(64):
        rrng[i] = rrate[i] = 0.0
    for data in rtcm.obs.data[: rtcm.obs.n]:
        fcn = fcn_glo(data.sat, rtcm)  # fcn+7
        sat = to_satid(sys, data.sat)
        if not sat:
            continue
        for j in range(NFREQ + NEXOBS):
            sig = to_sigid(sys, data.code[j])
            if not sig:
                continue
            k = sat_ind[sat - 1] - 1
            freq = code2freq(sys, data.code[j], fcn - 7)
            # rough range (ms) and rough phase-range-rate (m/s)
            if rrng[k] == 0.0 and data.P[j] != 0.0:
                rrng[k] = ROUND(data.P[j] / RANGE_MS / P2_10) * RANGE_MS * P2_10
            if rrate[k] == 0.0 and data.D[j] != 0.0 and freq > 0.0:
                rrate[k] = ROUND(-data.D[j] * CLIGHT / freq) * 1.0
            # extended satellite info
            if info is not None:
                info[k] = 0 if sys != SYS_GLO else (15 if fcn < 0 else fcn)


def gen_msm_sig(
    rtcm,
    sys,
    nsig,
    ncell,
    sat_ind,
    sig_ind,
    cell_ind,
    rrng,
    rrate,
    psrng,
    phrng,
    rate,
    lock,
    half,
    cnr,
):
    """
    Generate MSM signal data fields.

    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :param int nsig: number of signals
    :param int ncell: number of cells
    :param list sat_ind: satellite indices
    :param list sig_ind: signal indices
    :param list cell_ind: cell indices
    :param list rrng: rough ranges (m)
    :param list rrate: rough phase-range rates (m/s)
    :param list psrng: fine pseudoranges (m)
    :param list phrng: fine phase ranges (m)
    :param rate: fine phase-range rates (m/s)
    :type rate: list or None
    :param list lock: lock times
    :param list half: half-cycle ambiguity indicators
    :param list cnr: carrier-to-noise ratios (dBHz)
    """
    for i in range(ncell):
        if psrng is not None:
            psrng[i] = 0.0
        if phrng is not None:
            phrng[i] = 0.0
        if rate is not None:
            rate[i] = 0.0
    for data in rtcm.obs.data[: rtcm.obs.n]:
        fcn = fcn_glo(data.sat, rtcm)  # fcn+7
        sat = to_satid(sys, data.sat)
        if not sat:
            continue
        cp = rtcm.cp[data.sat - 1]
        for j in range(NFREQ + NEXOBS):
            sig = to_sigid(sys, data.code[j])
            if not sig:
                continue
            k = sat_ind[sat - 1] - 1
            cell = cell_ind[sig_ind[sig - 1] - 1 + k * nsig]
            if cell >= 64:
                continue
            freq = code2freq(sys, data.code[j], fcn - 7)
            lam = 0.0 if freq == 0.0 else CLIGHT / freq
            psrng_s = 0.0 if data.P[j] == 0.0 else data.P[j] - rrng[k]
            phrng_s = (
                0.0 if data.L[j] == 0.0 or lam <= 0.0 else data.L[j] * lam - rrng[k]
            )
            rate_s = (
                0.0 if data.D[j] == 0.0 or lam <= 0.0 else -data.D[j] * lam - rrate[k]
            )
            # subtract phase - psudorange integer cycle offset
            LLI = data.LLI[j]
            if phrng_s != 0.0:  # only if the signal has a carrier phase
                if (LLI & 1) or abs(phrng_s - cp[j]) > 1171.0:
                    cp[j] = ROUND(phrng_s / lam) * lam
                    LLI |= 1
                phrng_s -= cp[j]
            lt = locktime_d(data.time, rtcm.lltime[data.sat - 1], j, LLI)
            if psrng is not None and psrng_s != 0.0:
                psrng[cell - 1] = psrng_s
            if phrng is not None and phrng_s != 0.0:
                phrng[cell - 1] = phrng_s
            if rate is not None and rate_s != 0.0:
                rate[cell - 1] = rate_s
            if lock is not None:
                lock[cell - 1] = lt
            if half is not None:
                half[cell - 1] = 1 if (data.LLI[j] & 2) else 0
            if cnr is not None:
                cnr[cell - 1] = data.SNR[j]


_MSM_BASE = {
    SYS_GPS: 1070,
    SYS_GLO: 1080,
    SYS_GAL: 1090,
    SYS_QZS: 1110,
    SYS_SBS: 1100,
    SYS_CMP: 1120,
    SYS_IRN: 1130,
}


def encode_msm_head(type_, rtcm, sys, sync, a):
    """
    Encode the header of an MSM message.

    :param int type_: message type
    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :param dict a: field arrays, by name, output
    :return: (next bit position (0: error), number of satellites, number of cells)
    :rtype: tuple
    """
    if sys not in _MSM_BASE:
        return 0, 0, 0
    type_ += _MSM_BASE[sys]
    sat_ind = [0] * 64
    sig_ind = [0] * 32
    cell_ind = [0] * (32 * 64)
    nsat, nsig, ncell = gen_msm_index(rtcm, sys, sat_ind, sig_ind, cell_ind)

    if sys == SYS_GLO:
        # GLONASS time (dow + tod-ms)
        tow, _ = time2gpst(timeadd(gpst2utc(rtcm.time), 10800.0))
        dow = int(tow / 86400.0) & 0xFFFFFFFF
        epoch = ((dow << 27) + ROUND_U(math.fmod(tow, 86400.0) * 1e3)) & 0xFFFFFFFF
    elif sys == SYS_CMP:
        # BDS time (tow-ms)
        epoch = ROUND_U(time2gpst(gpst2bdt(rtcm.time))[0] * 1e3)
    else:
        # GPS, QZSS, Galileo and IRNSS time (tow-ms)
        epoch = ROUND_U(time2gpst(rtcm.time)[0] * 1e3)
    b = rtcm.buff
    i = 24
    setbitu(b, i, 12, type_)
    i += 12  # message number
    setbitu(b, i, 12, rtcm.staid)
    i += 12  # reference station id
    setbitu(b, i, 30, epoch)
    i += 30  # epoch time
    setbitu(b, i, 1, sync)
    i += 1  # multiple message bit
    setbitu(b, i, 3, rtcm.seqno)
    i += 3  # issue of data station
    setbitu(b, i, 7, 0)
    i += 7  # reserved
    setbitu(b, i, 2, 0)
    i += 2  # clock streering indicator
    setbitu(b, i, 2, 0)
    i += 2  # external clock indicator
    setbitu(b, i, 1, 0)
    i += 1  # smoothing indicator
    setbitu(b, i, 3, 0)
    i += 3  # smoothing interval
    for j in range(64):  # satellite mask
        setbitu(b, i, 1, 1 if sat_ind[j] else 0)
        i += 1
    for j in range(32):  # signal mask
        setbitu(b, i, 1, 1 if sig_ind[j] else 0)
        i += 1
    j = 0
    while j < nsat * nsig and j < 64:  # cell mask
        setbitu(b, i, 1, 1 if cell_ind[j] else 0)
        i += 1
        j += 1
    gen_msm_sat(rtcm, sys, sat_ind, a["rrng"], a["rrate"], a.get("info"))
    gen_msm_sig(
        rtcm,
        sys,
        nsig,
        ncell,
        sat_ind,
        sig_ind,
        cell_ind,
        a["rrng"],
        a["rrate"],
        a.get("psrng"),
        a.get("phrng"),
        a.get("rate"),
        a.get("lock"),
        a.get("half"),
        a.get("cnr"),
    )
    return i, nsat, ncell


def _overflow(rtcm, what, fmt, val):
    trace(2, ("msm %s overflow %s " + fmt + "\n") % (what, time2str(rtcm.time, 0), val))


def encode_msm_int_rrng(rtcm, i, rrng, nsat):
    """
    Encode rough range integer ms.

    :param rtcm_t rtcm: RTCM control struct
    :param int i: index
    :param list rrng: rough ranges (m)
    :param int nsat: number of satellites
    :return: next bit position
    :rtype: int
    """
    for j in range(nsat):
        if rrng[j] == 0.0:
            int_ms = 255
        elif rrng[j] < 0.0 or rrng[j] > RANGE_MS * 255.0:
            _overflow(rtcm, "rough range", "rrng=%.3f", rrng[j])
            int_ms = 255
        else:
            int_ms = ROUND_U(rrng[j] / RANGE_MS / P2_10) >> 10
        setbitu(rtcm.buff, i, 8, int_ms)
        i += 8
    return i


def encode_msm_mod_rrng(rtcm, i, rrng, nsat):
    """
    Encode rough range modulo 1 ms.

    :param rtcm_t rtcm: RTCM control struct
    :param int i: index
    :param list rrng: rough ranges (m)
    :param int nsat: number of satellites
    :return: next bit position
    :rtype: int
    """
    for j in range(nsat):
        if rrng[j] <= 0.0 or rrng[j] > RANGE_MS * 255.0:
            mod_ms = 0
        else:
            mod_ms = ROUND_U(rrng[j] / RANGE_MS / P2_10) & 0x3FF
        setbitu(rtcm.buff, i, 10, mod_ms)
        i += 10
    return i


def encode_msm_info(rtcm, i, info, nsat):
    """
    Encode extended satellite info.

    :param rtcm_t rtcm: RTCM control struct
    :param int i: index
    :param list info: extended satellite information
    :param int nsat: number of satellites
    :return: next bit position
    :rtype: int
    """
    for j in range(nsat):
        setbitu(rtcm.buff, i, 4, info[j])
        i += 4
    return i


def encode_msm_rrate(rtcm, i, rrate, nsat):
    """
    Encode rough phase-range-rate.

    :param rtcm_t rtcm: RTCM control struct
    :param int i: index
    :param list rrate: rough phase-range rates (m/s)
    :param int nsat: number of satellites
    :return: next bit position
    :rtype: int
    """
    for j in range(nsat):
        if abs(rrate[j]) > 8191.0:
            _overflow(rtcm, "rough phase-range-rate", "rrate=%.4f", rrate[j])
            val = -8192
        else:
            val = ROUND(rrate[j] / 1.0)
        setbits(rtcm.buff, i, 14, val)
        i += 14
    return i


def _enc_fine(rtcm, i, x, ncell, nbit, inval, lim, res, what, fmt, signed=True):
    for j in range(ncell):
        if x[j] == 0.0:
            val = inval
        elif abs(x[j]) > lim:
            _overflow(rtcm, what, fmt, x[j])
            val = inval
        else:
            val = ROUND(x[j] / res)
        if signed:
            setbits(rtcm.buff, i, nbit, val)
        else:
            setbitu(rtcm.buff, i, nbit, val)
        i += nbit
    return i


def encode_msm_psrng(rtcm, i, psrng, ncell):
    """
    Encode fine pseudorange.

    :param rtcm_t rtcm: RTCM control struct
    :param int i: index
    :param list psrng: fine pseudoranges (m)
    :param int ncell: number of cells
    :return: next bit position
    :rtype: int
    """
    return _enc_fine(
        rtcm,
        i,
        psrng,
        ncell,
        15,
        -16384,
        292.7,
        RANGE_MS * P2_24,
        "fine pseudorange",
        "psrng=%.3f",
    )


def encode_msm_psrng_ex(rtcm, i, psrng, ncell):
    """
    Encode fine pseudorange with extended resolution.

    :param rtcm_t rtcm: RTCM control struct
    :param int i: index
    :param list psrng: fine pseudoranges (m)
    :param int ncell: number of cells
    :return: next bit position
    :rtype: int
    """
    return _enc_fine(
        rtcm,
        i,
        psrng,
        ncell,
        20,
        -524288,
        292.7,
        RANGE_MS * P2_29,
        "fine pseudorange ext",
        "psrng=%.3f",
    )


def encode_msm_phrng(rtcm, i, phrng, ncell):
    """
    Encode fine phase-range.

    :param rtcm_t rtcm: RTCM control struct
    :param int i: index
    :param list phrng: fine phase ranges (m)
    :param int ncell: number of cells
    :return: next bit position
    :rtype: int
    """
    return _enc_fine(
        rtcm,
        i,
        phrng,
        ncell,
        22,
        -2097152,
        1171.0,
        RANGE_MS * P2_29,
        "fine phase-range",
        "phrng=%.3f",
    )


def encode_msm_phrng_ex(rtcm, i, phrng, ncell):
    """
    Encode fine phase-range with extended resolution.

    :param rtcm_t rtcm: RTCM control struct
    :param int i: index
    :param list phrng: fine phase ranges (m)
    :param int ncell: number of cells
    :return: next bit position
    :rtype: int
    """
    return _enc_fine(
        rtcm,
        i,
        phrng,
        ncell,
        24,
        -8388608,
        1171.0,
        RANGE_MS * P2_31,
        "fine phase-range ext",
        "phrng=%.3f",
    )


def encode_msm_rate(rtcm, i, rate, ncell):
    """
    Encode fine phase-range-rate.

    :param rtcm_t rtcm: RTCM control struct
    :param int i: index
    :param list rate: fine phase-range rates (m/s)
    :param int ncell: number of cells
    :return: next bit position
    :rtype: int
    """
    return _enc_fine(
        rtcm,
        i,
        rate,
        ncell,
        15,
        -16384,
        1.6384,
        0.0001,
        "fine phase-range-rate",
        "rate=%.3f",
        signed=False,
    )


def encode_msm_lock(rtcm, i, lock, ncell):
    """
    Encode lock-time indicator.

    :param rtcm_t rtcm: RTCM control struct
    :param int i: index
    :param list lock: lock times
    :param int ncell: number of cells
    :return: next bit position
    :rtype: int
    """
    for j in range(ncell):
        setbitu(rtcm.buff, i, 4, to_msm_lock(lock[j]))
        i += 4
    return i


def encode_msm_lock_ex(rtcm, i, lock, ncell):
    """
    Encode lock-time indicator with extended range and resolution.

    :param rtcm_t rtcm: RTCM control struct
    :param int i: index
    :param list lock: lock times
    :param int ncell: number of cells
    :return: next bit position
    :rtype: int
    """
    for j in range(ncell):
        setbitu(rtcm.buff, i, 10, to_msm_lock_ex(lock[j]))
        i += 10
    return i


def encode_msm_half_amb(rtcm, i, half, ncell):
    """
    Encode half-cycle-ambiguity indicator.

    :param rtcm_t rtcm: RTCM control struct
    :param int i: index
    :param list half: half-cycle ambiguity indicators
    :param int ncell: number of cells
    :return: next bit position
    :rtype: int
    """
    for j in range(ncell):
        setbitu(rtcm.buff, i, 1, half[j])
        i += 1
    return i


def encode_msm_cnr(rtcm, i, cnr, ncell):
    """
    Encode signal CNR.

    :param rtcm_t rtcm: RTCM control struct
    :param int i: index
    :param list cnr: carrier-to-noise ratios (dBHz)
    :param int ncell: number of cells
    :return: next bit position
    :rtype: int
    """
    for j in range(ncell):
        setbitu(rtcm.buff, i, 6, ROUND(cnr[j] / 1.0))
        i += 6
    return i


def encode_msm_cnr_ex(rtcm, i, cnr, ncell):
    """
    Encode signal CNR with extended resolution.

    :param rtcm_t rtcm: RTCM control struct
    :param int i: index
    :param list cnr: carrier-to-noise ratios (dBHz)
    :param int ncell: number of cells
    :return: next bit position
    :rtype: int
    """
    for j in range(ncell):
        setbitu(rtcm.buff, i, 10, ROUND(cnr[j] / 0.0625))
        i += 10
    return i


# fields used by MSM1..7 (in the order of the message body)
_MSM_ARRAYS = {
    1: ("psrng",),
    2: ("phrng", "lock", "half"),
    3: ("psrng", "phrng", "lock", "half"),
    4: ("psrng", "phrng", "lock", "half", "cnr"),
    5: ("info", "psrng", "phrng", "rate", "lock", "half", "cnr"),
    6: ("psrng", "phrng", "lock", "half", "cnr"),
    7: ("info", "psrng", "phrng", "rate", "lock", "half", "cnr"),
}
_MSM_SATF = {
    1: (encode_msm_mod_rrng,),
    2: (encode_msm_mod_rrng,),
    3: (encode_msm_mod_rrng,),
    4: (encode_msm_int_rrng, encode_msm_mod_rrng),
    5: (encode_msm_int_rrng, "info", encode_msm_mod_rrng, encode_msm_rrate),
    6: (encode_msm_int_rrng, encode_msm_mod_rrng),
    7: (encode_msm_int_rrng, "info", encode_msm_mod_rrng, encode_msm_rrate),
}
_MSM_SIGF = {
    1: (("psrng", encode_msm_psrng),),
    2: (
        ("phrng", encode_msm_phrng),
        ("lock", encode_msm_lock),
        ("half", encode_msm_half_amb),
    ),
    3: (
        ("psrng", encode_msm_psrng),
        ("phrng", encode_msm_phrng),
        ("lock", encode_msm_lock),
        ("half", encode_msm_half_amb),
    ),
    4: (
        ("psrng", encode_msm_psrng),
        ("phrng", encode_msm_phrng),
        ("lock", encode_msm_lock),
        ("half", encode_msm_half_amb),
        ("cnr", encode_msm_cnr),
    ),
    5: (
        ("psrng", encode_msm_psrng),
        ("phrng", encode_msm_phrng),
        ("lock", encode_msm_lock),
        ("half", encode_msm_half_amb),
        ("cnr", encode_msm_cnr),
        ("rate", encode_msm_rate),
    ),
    6: (
        ("psrng", encode_msm_psrng_ex),
        ("phrng", encode_msm_phrng_ex),
        ("lock", encode_msm_lock_ex),
        ("half", encode_msm_half_amb),
        ("cnr", encode_msm_cnr_ex),
    ),
    7: (
        ("psrng", encode_msm_psrng_ex),
        ("phrng", encode_msm_phrng_ex),
        ("lock", encode_msm_lock_ex),
        ("half", encode_msm_half_amb),
        ("cnr", encode_msm_cnr_ex),
        ("rate", encode_msm_rate),
    ),
}


def encode_msm(rtcm, n: int, sys: int, sync: int) -> int:
    """
    Encode MSM n (1-7).

    :param rtcm_t rtcm: RTCM control struct
    :param int n: MSM number (1-7)
    :param int sys: satellite system (``SYS_???``)
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "encode_msm%d: sys=%d sync=%d\n" % (n, sys, sync))
    a = {"rrng": [0.0] * 64, "rrate": [0.0] * 64}
    for name in _MSM_ARRAYS[n]:
        a[name] = [0] * 64 if name in ("info", "half") else [0.0] * 64
    i, nsat, ncell = encode_msm_head(n, rtcm, sys, sync, a)
    if not i:
        return 0
    for f in _MSM_SATF[n]:
        if f == "info":
            i = encode_msm_info(rtcm, i, a["info"], nsat)
        elif f is encode_msm_rrate:
            i = f(rtcm, i, a["rrate"], nsat)
        else:
            i = f(rtcm, i, a["rrng"], nsat)
    for name, f in _MSM_SIGF[n]:
        i = f(rtcm, i, a[name], ncell)
    rtcm.nbit = i
    return 1


def encode_msm1(rtcm, sys, sync):
    """
    Encode MSM 1: compact pseudorange.

    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    return encode_msm(rtcm, 1, sys, sync)


def encode_msm2(rtcm, sys, sync):
    """
    Encode MSM 2: compact phaserange.

    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    return encode_msm(rtcm, 2, sys, sync)


def encode_msm3(rtcm, sys, sync):
    """
    Encode MSM 3: compact pseudorange and phaserange.

    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    return encode_msm(rtcm, 3, sys, sync)


def encode_msm4(rtcm, sys, sync):
    """
    Encode MSM 4: full pseudorange and phaserange plus CNR.

    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    return encode_msm(rtcm, 4, sys, sync)


def encode_msm5(rtcm, sys, sync):
    """
    Encode MSM 5: full pseudorange, phaserange, phaserangerate and CNR.

    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    return encode_msm(rtcm, 5, sys, sync)


def encode_msm6(rtcm, sys, sync):
    """
    Encode MSM 6: full pseudorange and phaserange plus CNR (high-res).

    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    return encode_msm(rtcm, 6, sys, sync)


def encode_msm7(rtcm, sys, sync):
    """
    Encode MSM 7: full pseudorange, phaserange, phaserangerate and CNR (h-res).

    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    return encode_msm(rtcm, 7, sys, sync)


def encode_type1230(rtcm, sync):
    """
    Encode type 1230: GLONASS L1 and L2 code-phase biases.

    :param rtcm_t rtcm: RTCM control struct
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "encode_type1230: sync=%d\n" % sync)
    align = rtcm.sta.glo_cp_align
    bias = []
    for j in range(4):
        v = ROUND(rtcm.sta.glo_cp_bias[j] / 0.02)
        if v <= -32768 or v > 32767:
            v = -32768  # invalid value
        bias.append(v)
    b = rtcm.buff
    i = 24
    setbitu(b, i, 12, 1230)
    i += 12  # message no
    setbitu(b, i, 12, rtcm.staid)
    i += 12  # station ID
    setbitu(b, i, 1, align)
    i += 1  # GLO code-phase bias ind
    setbitu(b, i, 3, 0)
    i += 3  # reserved
    setbitu(b, i, 4, 15)
    i += 4  # GLO FDMA signals mask
    for j in range(4):
        setbits(b, i, 16, bias[j])
        i += 16  # GLO C1/P1/C2/P2 bias
    rtcm.nbit = i
    return 1


def encode_type4073(_rtcm, subtype, _sync):
    """
    Encode type 4073: proprietary message Mitsubishi Electric.

    :param rtcm_t _rtcm: RTCM control struct (unused)
    :param int subtype: message subtype (IGS SSR 4076, 0: none)
    :param int _sync: synchronous GNSS flag (unused)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(2, "rtcm3 4073: unsupported message subtype=%d\n" % subtype)
    return 0


_SSR_FN = {
    1: encode_ssr1,
    2: encode_ssr2,
    3: encode_ssr3,
    4: encode_ssr4,
    5: encode_ssr5,
    6: encode_ssr6,
    7: encode_ssr7,
}
# IGS SSR subtype last digit -> SSR type
_IGS_SUB = {1: 1, 2: 2, 3: 4, 4: 6, 5: 3, 6: 7, 7: 5}
_IGS_SYS = {
    20: SYS_GPS,
    40: SYS_GLO,
    60: SYS_GAL,
    80: SYS_QZS,
    100: SYS_CMP,
    120: SYS_SBS,
}


def encode_type4076(rtcm, subtype, sync):
    """
    Encode type 4076: proprietary message IGS.

    :param rtcm_t rtcm: RTCM control struct
    :param int subtype: message subtype (IGS SSR 4076, 0: none)
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    sys = _IGS_SYS.get(subtype - subtype % 20 if subtype % 20 else -1)
    k = subtype % 20
    if sys is not None and k in _IGS_SUB:
        return _SSR_FN[_IGS_SUB[k]](rtcm, sys, subtype, sync)
    trace(2, "rtcm3 4076: unsupported message subtype=%d\n" % subtype)
    return 0


_MSM_SYS = {
    107: SYS_GPS,
    108: SYS_GLO,
    109: SYS_GAL,
    110: SYS_SBS,
    111: SYS_QZS,
    112: SYS_CMP,
    113: SYS_IRN,
}

_SSR_RTCM = {}
for _sys, _base in ((SYS_GPS, 1057), (SYS_GLO, 1063)):
    for _k in range(6):
        _SSR_RTCM[_base + _k] = (_sys, _k + 1)
for _sys, _base in ((SYS_GAL, 1240), (SYS_QZS, 1246), (SYS_SBS, 1252), (SYS_CMP, 1258)):
    for _k in range(6):
        _SSR_RTCM[_base + _k] = (_sys, _k + 1)
for _k, _sys in enumerate((SYS_GPS, SYS_GLO, SYS_GAL, SYS_QZS, SYS_SBS, SYS_CMP)):
    _SSR_RTCM[1265 + _k] = (_sys, 7)

_SIMPLE = {
    1001: encode_type1001,
    1002: encode_type1002,
    1003: encode_type1003,
    1004: encode_type1004,
    1005: encode_type1005,
    1006: encode_type1006,
    1007: encode_type1007,
    1008: encode_type1008,
    1009: encode_type1009,
    1010: encode_type1010,
    1011: encode_type1011,
    1012: encode_type1012,
    1013: encode_type1013,
    1019: encode_type1019,
    1020: encode_type1020,
    1033: encode_type1033,
    1041: encode_type1041,
    1042: encode_type1042,
    1044: encode_type1044,
    1045: encode_type1045,
    1046: encode_type1046,
    63: encode_type63,
    1230: encode_type1230,
}


def encode_rtcm3(rtcm, type_: int, subtype: int, sync: int) -> int:
    """
    Encode the body of an RTCM 3 message in rtcm.buff.

    :param rtcm_t rtcm: RTCM control struct
    :param int type_: type
    :param int subtype: message subtype (IGS SSR 4076, 0: none)
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "encode_rtcm3: type=%d subtype=%d sync=%d\n" % (type_, subtype, sync))
    ret = 0
    if type_ in _SIMPLE:
        ret = _SIMPLE[type_](rtcm, sync)
    elif type_ in _SSR_RTCM:
        sys, k = _SSR_RTCM[type_]
        ret = _SSR_FN[k](rtcm, sys, 0, sync)
    elif type_ // 10 in _MSM_SYS and 1 <= type_ % 10 <= 7:
        ret = encode_msm(rtcm, type_ % 10, _MSM_SYS[type_ // 10], sync)
    elif type_ == 4073:
        ret = encode_type4073(rtcm, subtype, sync)
    elif type_ == 4076:
        ret = encode_type4076(rtcm, subtype, sync)
    if ret > 0:
        if 1001 <= type_ <= 1299:
            rtcm.nmsg3[type_ - 1000] += 1  # 1-299
        elif 4070 <= type_ <= 4099:
            rtcm.nmsg3[type_ - 3770] += 1  # 300-329
        else:
            rtcm.nmsg3[0] += 1  # other
    return ret
