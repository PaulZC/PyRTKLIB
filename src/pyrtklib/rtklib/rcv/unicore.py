"""
unicore.py

Python port of rcv/unicore.c (rtklibexplorer RTKLIB 2.5.1): Unicore
UM980/981/982 binary decoder.

Messages: OBSVMB (12), GPSEPHB (106), GLOEPHB (107), BDSEPHB (108),
GALEPHB (109), QZSSEPHB (110), IRNSSEPHB (112).

Options (raw.opt): -EPHALL -GL1L -GL2S -GL2L -GL2P -RL2C -EL6B -JL1L -JL1Z -CL1P
-CL7D -GALINAV -GALFNAV -RCVSTDS -GLOBIAS=bias

Copyright (C) 2024 Avinab Malla (BSD-2-Clause). Python port for PyRTKLIB.
"""

import math

from pyrtklib.rtklib.rcv import fgetc, fread, scan_float
from pyrtklib.rtklib.rcv._common import R4, R8, U1, U2, U4, i32, u32
from pyrtklib.rtklib.rtkcmn import (
    adjgpsweek,
    bdt2gpst,
    bdt2time,
    code2idx,
    f32,
    gpst2time,
    rtk_crc32,
    sat2freq,
    satno,
    time2gpst,
    time2str,
    timediff,
    trace,
)
from pyrtklib.rtklib.rtklib_h import *  # pylint: disable=wildcard-import,unused-wildcard-import

SYNC1 = 0xAA
SYNC2 = 0x44
SYNC3 = 0xB5
HLEN = 24

ID_OBSVM = 12
ID_GPSEPH = 106
ID_GLOEPH = 107
ID_BDSEPH = 108
ID_GALEPH = 109
ID_QZSSEPH = 110
ID_IRNSSEPH = 112
ID_BD3EPH = 2999

OFF_FRQNO = -7

_NF = NFREQ + NEXOBS


def sync_unicore(buff, data: int) -> bool:
    """
    Sync header.

    :param bytearray buff: data buffer
    :param int data: data byte (0-255)
    :return: True if the start of a message was found
    :rtype: bool
    """
    buff[0] = buff[1]
    buff[1] = buff[2]
    buff[2] = data
    return buff[0] == SYNC1 and buff[1] == SYNC2 and buff[2] == SYNC3


_URA_EPH = (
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
    0.0,
)


def uraindex(value: float) -> int:
    """
    URA value (m) to URA index.

    :param float value: value
    :return: URA index
    :rtype: int
    """
    for i in range(15):
        if _URA_EPH[i] >= value:
            return i
    return 15


def obsindex(obs, time, sat: int) -> int:
    """
    Get the observation data index of a satellite, adding a record if it is new.

    :param obs_t obs: observation data
    :param gtime_t time: time
    :param int sat: satellite number
    :return: index (-1: buffer full)
    :rtype: int
    """
    if obs.n >= MAXOBS:
        return -1
    for i in range(obs.n):
        if obs.data[i].sat == sat:
            return i
    i = obs.n
    d = obs.data[i]
    d.time = time
    d.sat = sat
    for j in range(_NF):
        d.L[j] = d.P[j] = 0.0
        d.D[j] = d.SNR[j] = 0.0
        d.Lstd[j] = d.Pstd[j] = 0.0
        d.LLI[j] = 0
        d.code[j] = CODE_NONE
    obs.n += 1
    return i


def adjweek(time, tow: float):
    """
    Adjust weekly rollover of GPS time.

    :param gtime_t time: time
    :param float tow: time of week (s)
    :return: time with the week adjusted
    :rtype: gtime_t
    """
    tow_p, week = time2gpst(time)
    if tow < tow_p - 302400.0:
        tow += 604800.0
    elif tow > tow_p + 302400.0:
        tow -= 604800.0
    return gpst2time(week, tow)


def checkpri(opt: str, sys: int, code: int, idx: int) -> int:
    """
    Check the code priority and get the frequency index.

    :param str opt: receiver or file dependent options
    :param int sys: satellite system (``SYS_???``)
    :param int code: observation code (``CODE_???``)
    :param int idx: frequency index
    :return: frequency index (-1: not used)
    :rtype: int
    """
    nex = NEXOBS
    if sys == SYS_GPS:
        if "-GL1L" in opt and idx == 0:
            return 0 if code == CODE_L1L else -1
        if "-GL2S" in opt and idx == 1:
            return 1 if code == CODE_L2S else -1  # fixed (C bug), as in the RTKCONV App
        if "-GL2L" in opt and idx == 1:
            return 1 if code == CODE_L2L else -1
        if "-GL2P" in opt and idx == 1:
            return 1 if code == CODE_L2W else -1  # fixed (C bug), as in the RTKCONV App
        if code == CODE_L1L:
            return -1 if nex < 1 else NFREQ
        if code == CODE_L2S:
            return -1 if nex < 2 else NFREQ + 1
        if code == CODE_L2L:
            return -1 if nex < 3 else NFREQ + 2
    elif sys == SYS_GLO:
        if "-RL2C" in opt and idx == 1:
            return 1 if code == CODE_L2C else -1
        if code == CODE_L2C:
            return -1 if nex < 1 else NFREQ
    elif sys == SYS_GAL:
        if "-EL6B" in opt and idx == 3:
            return 3 if code == CODE_L6B else -1
        if code == CODE_L6B:
            return -1 if nex < 2 else NFREQ
    elif sys == SYS_QZS:
        if "-JL1L" in opt and idx == 0:
            return 0 if code == CODE_L1L else -1
        if "-JL1Z" in opt and idx == 0:
            return 0 if code == CODE_L1Z else -1
        if code == CODE_L1L:
            return -1 if nex < 1 else NFREQ
        if code == CODE_L1Z:
            return -1 if nex < 2 else NFREQ + 1
    elif sys == SYS_CMP:
        if "-CL1P" in opt and idx == 0:
            return 0 if code == CODE_L1P else -1
        if (
            "-CL7D" in opt and idx == 1
        ):  # B2b is labelled L7P here; fixed, as in the App
            return 1 if code in (CODE_L7D, CODE_L7P) else -1
        if code == CODE_L1P:
            return -1 if nex < 1 else NFREQ
        if code == CODE_L7D:
            return -1 if nex < 2 else NFREQ + 1
    return idx if idx < NFREQ else -1


_SIG2CODE = {
    SYS_GPS: {
        0: CODE_L1C,
        3: CODE_L1L,
        11: CODE_L1S,
        6: CODE_L5I,
        14: CODE_L5Q,
        17: CODE_L2L,
    },
    SYS_GLO: {0: CODE_L1C, 5: CODE_L2C, 6: CODE_L3I, 7: CODE_L3Q},
    SYS_GAL: {
        1: CODE_L1B,
        2: CODE_L1C,
        12: CODE_L5Q,
        17: CODE_L7Q,
        18: CODE_L6B,
        22: CODE_L6C,
    },
    SYS_QZS: {
        0: CODE_L1C,
        1: CODE_L1E,
        3: CODE_L1L,
        4: CODE_L1Z,
        6: CODE_L5I,
        11: CODE_L1S,
        14: CODE_L5Q,
        17: CODE_L2L,
        21: CODE_L6Z,
        27: CODE_L6E,
    },
    SYS_CMP: {
        0: CODE_L2I,
        4: CODE_L2Q,
        8: CODE_L1P,
        23: CODE_L1D,
        5: CODE_L7Q,
        17: CODE_L7I,
        12: CODE_L5P,
        28: CODE_L5D,
        6: CODE_L6Q,
        21: CODE_L6I,
        13: CODE_L7P,
    },
    SYS_IRN: {6: CODE_L5A, 14: CODE_L5C},
    SYS_SBS: {0: CODE_L1C, 6: CODE_L5I},
}


def sig2code(sys: int, sigtype: int, l2c: int) -> int:
    """
    Signal type to obs code.

    :param int sys: satellite system (``SYS_???``)
    :param int sigtype: signal type
    :param int l2c: L2C code flag (1: L2C(M), 0: L2W)
    :return: observation code (``CODE_???``, 0: error)
    :rtype: int
    """
    if sys in (SYS_GPS, SYS_QZS) and sigtype == 9:
        return CODE_L2S if l2c == 1 else CODE_L2W
    return _SIG2CODE.get(sys, {}).get(sigtype, 0)


_SATSYS = (SYS_GPS, SYS_GLO, SYS_SBS, SYS_GAL, SYS_CMP, SYS_QZS, SYS_IRN)


def decode_track_stat(stat: int):
    """
    Decode the receiver tracking status word.

    :param int stat: tracking status word
    :return: (frequency index (-1: error), system, code, phase lock, code lock)
    :rtype: tuple
    """
    plock = (stat >> 10) & 1
    clock = (stat >> 12) & 1
    satsys_ = (stat >> 16) & 7
    sigtype = (stat >> 21) & 0x1F
    l2c = (stat >> 26) & 0x01
    if satsys_ > 6:
        trace(2, "unicore unknown system: sys=%d\n" % satsys_)
        return -1, 0, CODE_NONE, plock, clock
    sys = _SATSYS[satsys_]
    code = sig2code(sys, sigtype, l2c)
    idx = -1
    if not code or (idx := code2idx(sys, code)) < 0:
        trace(2, "unicore signal type error: sys=%d sigtype=%d\n" % (sys, sigtype))
        return -1, sys, code, plock, clock
    return idx, sys, code, plock, clock


def _msgtype_add(raw, s):
    if raw.outtype:
        raw.msgtype += s


def _toe_week(raw, eph):
    _tow, week = time2gpst(raw.time)
    eph.week = week
    eph.toe = gpst2time(eph.week, eph.toes)
    tt = timediff(eph.toe, raw.time)
    if tt < -302400.0:
        eph.week += 1
    elif tt > 302400.0:
        eph.week -= 1
    eph.toe = gpst2time(eph.week, eph.toes)


def _keplers(b, p, eph):
    """toes, A, deln, M0, e, omg, cuc, cus, crc, crs, cic, cis, i0, idot, OMG0, OMGd"""
    (
        eph.toes,
        eph.A,
        eph.deln,
        eph.M0,
        eph.e,
        eph.omg,
        eph.cuc,
        eph.cus,
        eph.crc,
        eph.crs,
        eph.cic,
        eph.cis,
        eph.i0,
        eph.idot,
        eph.OMG0,
        eph.OMGd,
    ) = [R8(b, p + 8 * k) for k in range(16)]
    return p + 128


def _decode_gpsqzs(raw, sys, name) -> int:
    b = raw.buff
    p = HLEN
    eph = eph_t()
    if raw.len < HLEN + 224:
        trace(2, "unicore %s length error: len=%d\n" % (name, raw.len))
        return -1
    prn = i32(U4(b, p))
    if sys == SYS_QZS:
        prn = i32(prn + MINPRNQZS - 1)
    p += 4 + 8 + 4
    eph.iode = i32(U4(b, p))
    p += 4 + 4
    eph.week = i32(U4(b, p))
    p += 4 + 4
    p = _keplers(b, p, eph)
    eph.iodc = i32(U4(b, p))
    p += 4
    tocs = R8(b, p)
    p += 8
    eph.tgd[0] = R8(b, p)
    eph.f0 = R8(b, p + 8)
    eph.f1 = R8(b, p + 16)
    eph.f2 = R8(b, p + 24)
    p += 32 + 4 + 8
    eph.sva = uraindex(R8(b, p))
    sat = satno(sys, prn)
    if not sat:
        if sys == SYS_GPS:
            trace(2, "unicore gpsephb satellite error: prn=%d\n" % prn)
        else:
            trace(2, "unicore qzsseph satellite error: prn=%d\n" % prn)
        return -1
    _msgtype_add(raw, " prn=%d" % prn)
    eph.sat = sat
    eph.code = 0
    eph.iodc = eph.iode
    _toe_week(raw, eph)
    eph.toc = adjweek(raw.time, tocs)
    eph.ttr = raw.time
    if "-EPHALL" not in raw.opt:
        o = raw.nav.eph[sat - 1]
        if (
            abs(timediff(o.toe, eph.toe)) < 1e-9
            and abs(timediff(o.toc, eph.toc)) < 1e-9
        ):
            return 0
    raw.nav.eph[sat - 1] = eph
    raw.ephsat = sat
    raw.ephset = 0
    return 2


def decode_gpsephb(raw) -> int:
    """
    Decode GPSEPHB: GPS ephemeris.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    return _decode_gpsqzs(raw, SYS_GPS, "gpsephb")


def decode_qzssephb(raw) -> int:
    """
    Decode QZSSEPHB: QZSS ephemeris.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    return _decode_gpsqzs(raw, SYS_QZS, "qzssephemrisb")


def decode_gloephb(raw) -> int:
    """
    Decode GLOEPHB: GLONASS ephemeris.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = HLEN
    geph = geph_t()
    if raw.len < HLEN + 144:
        trace(2, "unicore gloephb length error: len=%d\n" % raw.len)
        return -1
    prn = U2(b, p) - 37
    p += 2
    sat = satno(SYS_GLO, prn)
    if not sat:
        trace(2, "unicore gloephb prn error: prn=%d\n" % prn)
        return -1
    _msgtype_add(raw, " prn=%d" % prn)
    geph.frq = U2(b, p) + OFF_FRQNO
    p += 2 + 2
    week = U2(b, p)
    p += 2
    tow = math.floor(U4(b, p) / 1000.0 + 0.5)
    p += 4
    toff = float(U4(b, p))
    p += 4 + 4
    geph.iode = U4(b, p) & 0x7F
    p += 4
    geph.svh = 0 if U4(b, p) < 4 else 1
    p += 4
    v = [R8(b, p + 8 * k) for k in range(12)]
    geph.pos[0:3] = v[0:3]
    geph.vel[0:3] = v[3:6]
    geph.acc[0:3] = v[6:9]
    geph.taun, geph.dtaun, geph.gamn = v[9], v[10], v[11]
    p += 96
    tof = U4(b, p) - toff
    p += 4 + 4 + 4
    geph.age = i32(U4(b, p))
    geph.toe = gpst2time(week, tow)
    tof += math.floor(tow / 86400.0) * 86400
    if tof < tow - 43200.0:
        tof += 86400.0
    elif tof > tow + 43200.0:
        tof -= 86400.0
    geph.tof = gpst2time(week, tof)
    if "-EPHALL" not in raw.opt:
        o = raw.nav.geph[prn - 1]
        if abs(timediff(geph.toe, o.toe)) < 1.0 and geph.svh == o.svh:
            return 0
    geph.sat = sat
    raw.nav.geph[prn - 1] = geph
    raw.ephsat = sat
    raw.ephset = 0
    return 2


def decode_galephb(raw) -> int:
    """
    Decode GALEPHB: Galileo ephemeris.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = HLEN
    eph = eph_t()
    sel_eph = 3
    if "-GALINAV" in raw.opt:
        sel_eph = 1
    if "-GALFNAV" in raw.opt:
        sel_eph = 2
    if raw.len < HLEN + 220:
        trace(2, "unicore galephb length error: len=%d\n" % raw.len)
        return -1
    prn = i32(U4(b, p))
    rcv_fnav = U4(b, p + 4) & 1
    p += 12
    svh_e1b = U1(b, p) & 3
    svh_e5a = U1(b, p + 1) & 3
    svh_e5b = U1(b, p + 2) & 3
    dvs_e1b = U1(b, p + 3) & 1
    dvs_e5a = U1(b, p + 4) & 1
    dvs_e5b = U1(b, p + 5) & 1
    eph.sva = U1(b, p + 6)
    p += 8
    eph.iode = i32(U4(b, p))
    eph.toes = float(U4(b, p + 4))
    p += 8
    v = [R8(b, p + 8 * k) for k in range(15)]
    sqrtA = v[0]
    (
        eph.deln,
        eph.M0,
        eph.e,
        eph.omg,
        eph.cuc,
        eph.cus,
        eph.crc,
        eph.crs,
        eph.cic,
        eph.cis,
        eph.i0,
        eph.idot,
        eph.OMG0,
        eph.OMGd,
    ) = v[1:15]
    p += 120
    toc_fnav = i32(U4(b, p))
    af0_fnav, af1_fnav, af2_fnav = R8(b, p + 4), R8(b, p + 12), R8(b, p + 20)
    p += 28
    toc_inav = i32(U4(b, p))
    af0_inav, af1_inav, af2_inav = R8(b, p + 4), R8(b, p + 12), R8(b, p + 20)
    p += 28
    eph.tgd[0] = R8(b, p)
    eph.tgd[1] = R8(b, p + 8)
    sat = satno(SYS_GAL, prn)
    if not sat:
        trace(2, "unicore galephb satellite error: prn=%d\n" % prn)
        return -1
    _msgtype_add(raw, " prn=%d" % prn)
    set_ = 1 if rcv_fnav else 0
    if not (sel_eph & 1) and set_ == 0:
        return 0
    if not (sel_eph & 2) and set_ == 1:
        return 0
    eph.sat = sat
    eph.A = sqrtA * sqrtA
    eph.f0 = af0_fnav if set_ else af0_inav
    eph.f1 = af1_fnav if set_ else af1_inav
    eph.f2 = af2_fnav if set_ else af2_inav
    eph.svh = (
        (svh_e5b << 7)
        | (dvs_e5b << 6)
        | (svh_e5a << 4)
        | (dvs_e5a << 3)
        | (svh_e1b << 1)
        | dvs_e1b
    )
    eph.code = ((1 << 1) + (1 << 8)) if set_ else ((1 << 0) + (1 << 2) + (1 << 9))
    eph.iodc = eph.iode
    _toe_week(raw, eph)
    eph.toc = adjweek(raw.time, float(toc_fnav if set_ else toc_inav))
    eph.ttr = raw.time
    if "-EPHALL" not in raw.opt:
        o = raw.nav.eph[sat - 1 + MAXSAT * set_]
        if (
            eph.iode == o.iode
            and abs(timediff(eph.toe, o.toe)) < 1e-9
            and abs(timediff(eph.toc, o.toc)) < 1e-9
        ):
            return 0
    raw.nav.eph[sat - 1 + MAXSAT * set_] = eph
    raw.ephsat = sat
    raw.ephset = set_
    return 2


def decode_bdsephb(raw) -> int:
    """
    Decode BDSEPHB: BeiDou ephemeris.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = HLEN
    eph = eph_t()
    if raw.len < HLEN + 232:
        trace(2, "unicore bdsephb length error: len=%d\n" % raw.len)
        return -1
    prn = i32(U4(b, p))
    p += 12
    eph.svh = i32(U4(b, p - 0))
    p += 4
    eph.iode = i32(U4(b, p))
    p += 8
    eph.week = i32(u32(U4(b, p) - 1356))
    p += 8
    p = _keplers(b, p, eph)
    eph.iodc = i32(U4(b, p))
    p += 4
    toc = R8(b, p)
    eph.tgd[0] = R8(b, p + 8)
    eph.tgd[1] = R8(b, p + 16)
    eph.f0 = R8(b, p + 24)
    eph.f1 = R8(b, p + 32)
    eph.f2 = R8(b, p + 40)
    p += 48 + 4 + 8
    ura = R8(b, p)
    sat = satno(SYS_CMP, prn)
    if not sat:
        trace(2, "unicore bdsephb satellite error: prn=%d\n" % prn)
        return -1
    _msgtype_add(raw, " prn=%d" % prn)
    eph.sat = sat
    eph.sva = uraindex(ura)
    eph.toe = bdt2gpst(bdt2time(eph.week, eph.toes))
    eph.toc = bdt2gpst(bdt2time(eph.week, toc))
    eph.ttr = raw.time
    if "-EPHALL" not in raw.opt:
        o = raw.nav.eph[sat - 1]
        if (
            abs(timediff(o.toe, eph.toe)) < 1e-9
            and abs(timediff(o.toc, eph.toc)) < 1e-9
        ):
            return 0
    raw.nav.eph[sat - 1] = eph
    raw.ephsat = sat
    raw.ephset = 0
    return 2


def decode_irnssephb(raw) -> int:
    """
    Decode IRNSSEPHB: NavIC/IRNSS ephemeris.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = HLEN
    eph = eph_t()
    if raw.len < HLEN + 224:
        trace(2, "unicore irnssephb length error: len=%d\n" % raw.len)
        return -1
    prn = i32(U4(b, p))
    p += 12
    l5_health = U4(b, p) & 1
    eph.iode = i32(U4(b, p + 4))
    s_health = i32(U4(b, p + 8))
    eph.week = i32(U4(b, p + 12))
    p += 20
    p = _keplers(b, p, eph)
    p += 4
    toc = R8(b, p)
    eph.tgd[0] = R8(b, p + 8)
    eph.f0 = R8(b, p + 16)
    eph.f1 = R8(b, p + 24)
    eph.f2 = R8(b, p + 32)
    p += 40 + 4 + 8
    eph.sva = uraindex(R8(b, p))
    if toc != eph.toes:
        trace(2, "unicore irnssephb toe and toc unmatch prn=%d\n" % prn)
        return -1
    sat = satno(SYS_IRN, prn)
    if not sat:
        trace(2, "unicore irnssephb satellite error: prn=%d\n" % prn)
        return 0
    _msgtype_add(raw, " prn=%d" % prn)
    eph.sat = sat
    eph.svh = i32((l5_health << 1) | s_health)
    eph.iodc = eph.iode
    eph.toe = gpst2time(eph.week, eph.toes)
    eph.toc = gpst2time(eph.week, toc)
    eph.ttr = raw.time
    eph.tgd[1] = 0.0
    if "-EPHALL" not in raw.opt:
        o = raw.nav.eph[sat - 1]
        if abs(timediff(o.toe, eph.toe)) < 1e-9 and o.iode == eph.iode:
            return 0
    raw.nav.eph[sat - 1] = eph
    raw.ephsat = sat
    raw.ephset = 0
    return 2


def decode_obsvmb(raw) -> int:
    """
    Decode OBSVMB: observation data.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = HLEN
    glo_bias = scan_float(raw.opt, "-GLOBIAS=", 0.0)
    rcvstds = "-RCVSTDS" in raw.opt
    nobs = i32(U4(b, p))
    if nobs == 0:
        return 0
    if raw.len < HLEN + 4 + i32(nobs * 40):
        trace(2, "unicore obsvmb length error: len=%d nobs=%d\n" % (raw.len, nobs))
        return -1
    _msgtype_add(raw, " nobs=%d" % nobs)
    p += 4
    for _ in range(max(nobs, 0)):
        q = p
        p += 40
        idx, sys, code, plock, clock = decode_track_stat(U4(b, q + 36))
        if idx < 0:
            continue
        prn = U2(b, q + 2)
        if sys == SYS_GLO:
            prn -= 37
        if sys == SYS_SBS and MINPRNQZS_S <= prn <= MAXPRNQZS_S and code == CODE_L1C:
            sys = SYS_QZS
            prn += 10
            code = CODE_L1Z
        sat = satno(sys, prn)
        if not sat:
            trace(
                3, "unicore obsvm satellite number error: sys=%d,prn=%d\n" % (sys, prn)
            )
            continue
        idx = checkpri(raw.opt, sys, code, idx)
        if idx < 0:
            continue
        gfrq = U2(b, q) + 1
        psr = R8(b, q + 4)
        adr = R8(b, q + 12)
        dop = R4(b, q + 24)
        snr = U2(b, q + 28) / 100.0
        lockt = R4(b, q + 32)
        if sys == SYS_GLO:
            freq = sat2freq(sat, code & 0xFF, raw.nav)
            adr -= glo_bias * freq / CLIGHT
            if not raw.nav.glo_fcn[prn - 1]:
                raw.nav.glo_fcn[prn - 1] = gfrq
        if raw.tobs[sat - 1][idx].time != 0:
            tt = timediff(raw.time, raw.tobs[sat - 1][idx])
            lli = LLI_SLIP if lockt - raw.lockt[sat - 1][idx] + 0.05 <= tt else 0
        else:
            lli = 0
        raw.tobs[sat - 1][idx] = raw.time
        raw.lockt[sat - 1][idx] = lockt
        raw.halfc[sat - 1][idx] = 0
        if not clock:
            psr = 0.0
        if not plock:
            adr = dop = 0.0
        if abs(timediff(raw.obs.data[0].time, raw.time)) > 1e-9:
            raw.obs.n = 0
        index = obsindex(raw.obs, raw.time, sat)
        if index >= 0:
            d = raw.obs.data[index]
            d.L[idx] = -adr
            d.P[idx] = psr
            d.D[idx] = f32(dop)
            d.SNR[idx] = f32(snr)
            d.LLI[idx] = lli & 0xFF
            d.code[idx] = code & 0xFF
            if rcvstds:
                d.Pstd[idx] = f32(U2(b, q + 20) * 0.01)
                d.Lstd[idx] = f32(U2(b, q + 22) * 0.0001)
    return 1


_DECODE = {
    ID_OBSVM: decode_obsvmb,
    ID_GPSEPH: decode_gpsephb,
    ID_GLOEPH: decode_gloephb,
    ID_GALEPH: decode_galephb,
    ID_BDSEPH: decode_bdsephb,
    ID_QZSSEPH: decode_qzssephb,
    ID_IRNSSEPH: decode_irnssephb,
}


def decode_unicore(raw) -> int:
    """
    Decode Unicore message.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    type_ = U2(b, 4)
    trace(3, "decode_unicore: type=%3d len=%d\n" % (type_, raw.len))
    if rtk_crc32(b, raw.len) != U4(b, raw.len):
        trace(2, "unicore crc error: type=%3d len=%d\n" % (type_, raw.len))
        return -1
    stat = U1(b, 9)
    week = U2(b, 10)
    if stat == 201 or week == 0:
        trace(3, "unicore time error: type=%3d stat=%d week=%d\n" % (type_, stat, week))
        return 0
    week = adjgpsweek(week)
    tow = U4(b, 12) * 0.001
    raw.time = gpst2time(week, tow)
    if raw.outtype:
        raw.msgtype = "UNICORE %4d (%4d): %s" % (
            type_,
            raw.len,
            time2str(gpst2time(week, tow), 2),
        )
    fn = _DECODE.get(type_)
    return fn(raw) if fn else 0


def input_unicore(raw, data: int) -> int:
    """
    Input Unicore raw data from stream.

    :param raw_t raw: receiver raw data control struct
    :param int data: stream data (1 byte)
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    trace(5, "input_unicore: data=%02x\n" % data)
    if raw.nbyte == 0:
        if sync_unicore(raw.buff, data):
            raw.nbyte = 3
        return 0
    raw.buff[raw.nbyte] = data
    raw.nbyte += 1
    if raw.nbyte == 8:
        raw.len = U2(raw.buff, 6) + HLEN
        if raw.len > MAXRAWLEN - 4:
            trace(2, "unicore length error: len=%d\n" % raw.len)
            raw.nbyte = 0
            return -1
    if raw.nbyte < 8 or raw.nbyte < raw.len + 4:
        return 0
    raw.nbyte = 0
    return decode_unicore(raw)


def input_unicoref(raw, fp) -> int:
    """
    Input Unicore raw data from file (fp: rtcm.CFile).

    :param raw_t raw: receiver raw data control struct
    :param CFile fp: file pointer
    :return: status (-2: end of file, -1: error message, 0: no message, 1: observation
        data, 2: ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC
        parameters)
    :rtype: int
    """
    trace(4, "input_unicoref:\n")
    if raw.nbyte == 0:
        i = 0
        while True:
            data = fgetc(fp)
            if data < 0:
                return -2
            if sync_unicore(raw.buff, data):
                break
            if i >= 4096:
                return 0
            i += 1
    b = fread(fp, 7)
    if len(b) < 7:
        return -2
    raw.buff[3:10] = b
    raw.nbyte = 10
    raw.len = U2(raw.buff, 6) + HLEN
    if raw.len > MAXRAWLEN - 4:
        trace(2, "unicore length error: len=%d\n" % raw.len)
        raw.nbyte = 0
        return -1
    n = raw.len - 6
    b = fread(fp, n)
    if len(b) < n:
        return -2
    raw.buff[10 : 10 + n] = b
    raw.nbyte = 0
    return decode_unicore(raw)
