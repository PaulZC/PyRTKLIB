"""
swiftnav.py

Python port of rcv/swiftnav.c (rtklibexplorer RTKLIB 2.5.1): Swift Navigation
Binary Protocol (SBP) decoder.

Messages: MSG_OBS (0x004A), GPS ephemerides (0x0081, 0x0086, 0x008A),
BDS (0x0089), QZSS (0x008E), Galileo (0x008D, 0x0095), GLONASS (0x0088,
0x008B), GPS iono (0x0090) and SBAS raw (0x7777).  input_sbpjsonf() decodes
the JSON log format (one SBP message per line, base64 payload).

Options (raw.opt): EPHALL OBSALL ANT_AUX CONVBASE

Faithful notes: the band code map keeps the C table (34 entries, the rest
zero); a band code >= 64 or < -1 reads outside that table in C (undefined),
here it is treated as an unused code.

Copyright (C) 2017 (BSD-2-Clause, RTKLIB). Python port for PyRTKLIB.
"""

import math

from pyrtklib.rtklib.rcv import fgetc, fread
from pyrtklib.rtklib.rcv._common import I2, I4, R4, R8, U1, U2, U4, i16, i32, u32
from pyrtklib.rtklib.rtkcmn import (
    _cint,
    adjgpsweek,
    f32,
    gpst2time,
    satno,
    satsys,
    time2gpst,
    timeadd,
    timediff,
    timeget,
    trace,
    utc2gpst,
)
from pyrtklib.rtklib.rtklib_h import *  # pylint: disable=wildcard-import,unused-wildcard-import

SBP_SYNC1 = 0x55
ID_MSGOBS = 0x004A
ID_MSGEPHGPS_DEP_E = 0x0081
ID_MSGEPHGPS_DEP_F = 0x0086
ID_MSGEPHGPS = 0x008A
ID_MSGEPHBDS = 0x0089
ID_MSGEPHQZSS = 0x008E
ID_MSGEPHGAL_DEP_A = 0x0095
ID_MSGEPHGAL = 0x008D
ID_MSGEPHGLO_DEP_A = 0x0083
ID_MSGEPHGLO_DEP_B = 0x0085
ID_MSGEPHGLO_DEP_C = 0x0087
ID_MSGEPHGLO_DEP_D = 0x0088
ID_MSGEPHGLO = 0x008B
ID_MSGIONGPS = 0x0090
ID_MSG_SBAS_RAW = 0x7777

SEC_DAY = 86400.0
BDS_WEEK_TO_GPS_WEEK = 1356
BDS_SECOND_TO_GPS_SECOND = 14

# Swift signal codes (code_t of swiftnav.c)
CODE_INVALID = -1
CODE_AUX_GPS = 59
CODE_AUX_SBAS = 60
CODE_AUX_GAL = 61
CODE_AUX_QZS = 62
CODE_AUX_BDS = 63
CODE_COUNT = 64

# rtklib_bandcode_map[]: (code, sys, freq), indexed exactly as the C table
_MAP = [
    (CODE_L1C, SYS_GPS, 0),
    (CODE_L2S, SYS_GPS, 1),
    (CODE_L1C, SYS_SBS, 0),
    (CODE_L1C, SYS_GLO, 0),
    (CODE_L2C, SYS_GLO, 1),
    (CODE_L1P, SYS_GPS, 0),
    (CODE_L2P, SYS_GPS, 1),
    (CODE_L2L, SYS_GPS, 1),
    (CODE_L2X, SYS_GPS, 1),
    (CODE_L5I, SYS_GPS, 3),
    (CODE_L5Q, SYS_GPS, 3),
    (CODE_L5X, SYS_GPS, 3),
    (CODE_L2I, SYS_CMP, 0),
    (CODE_L7I, SYS_CMP, 1),
    (CODE_L1B, SYS_GAL, 0),
    (CODE_L1C, SYS_GAL, 0),
    (CODE_L1X, SYS_GAL, 0),
    (CODE_L6B, SYS_GAL, 4),
    (CODE_L6C, SYS_GAL, 4),
    (CODE_L6X, SYS_GAL, 4),
    (CODE_L7I, SYS_GAL, 2),
    (CODE_L7Q, SYS_GAL, 2),
    (CODE_L7X, SYS_GAL, 2),
    (CODE_L8X, SYS_GAL, 3),
    (CODE_L5I, SYS_GAL, 3),
    (CODE_L5Q, SYS_GAL, 3),
    (CODE_L5X, SYS_GAL, 3),
    (CODE_L1C, SYS_QZS, 0),
    (CODE_L2S, SYS_QZS, 1),
    (CODE_L2L, SYS_QZS, 1),
    (CODE_L2X, SYS_QZS, 1),
    (CODE_L5I, SYS_QZS, 3),
    (CODE_L5Q, SYS_QZS, 3),
    (CODE_L5X, SYS_QZS, 3),
]
_MAP += [(0, 0, 0)] * (CODE_COUNT - len(_MAP))


def _sys_of(c: int) -> int:
    return _MAP[c][1] if 0 <= c < CODE_COUNT else 0


def IS_GPS(c):
    """
    Test for a GPS signal code.

    :param int c: SBP signal code
    :return: True if the code belongs to the system
    :rtype: bool
    """
    return _sys_of(c) == SYS_GPS  # noqa: E704


def IS_QZSS(c):
    """
    Test for a QZSS signal code.

    :param int c: SBP signal code
    :return: True if the code belongs to the system
    :rtype: bool
    """
    return _sys_of(c) == SYS_QZS  # noqa: E704


def IS_BDS(c):
    """
    Test for a BeiDou signal code.

    :param int c: SBP signal code
    :return: True if the code belongs to the system
    :rtype: bool
    """
    return _sys_of(c) == SYS_CMP  # noqa: E704


def IS_GLO(c):
    """
    Test for a GLONASS signal code.

    :param int c: SBP signal code
    :return: True if the code belongs to the system
    :rtype: bool
    """
    return _sys_of(c) == SYS_GLO  # noqa: E704


def IS_GAL(c):
    """
    Test for a Galileo signal code.

    :param int c: SBP signal code
    :return: True if the code belongs to the system
    :rtype: bool
    """
    return _sys_of(c) == SYS_GAL  # noqa: E704


def IS_SBAS(c):
    """
    Test for an SBAS signal code.

    :param int c: SBP signal code
    :return: True if the code belongs to the system
    :rtype: bool
    """
    return _sys_of(c) == SYS_SBS  # noqa: E704


def _crc_table():
    t = []
    for i in range(256):
        c = i << 8
        for _ in range(8):
            c = ((c << 1) ^ 0x1021) if c & 0x8000 else (c << 1)
        t.append(c & 0xFFFF)
    return t


CRC_16CCIT_LookUp = _crc_table()

rtcm_phase_lock_table = [
    0,
    32,
    64,
    128,
    256,
    512,
    1024,
    2048,
    4096,
    8192,
    16384,
    32768,
    65536,
    131072,
    262144,
    524288,
]

_B64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
decoding_table = [0] * 256
for _i, _c in enumerate(_B64):
    decoding_table[ord(_c)] = _i

_puPayloadTmp = bytearray(256)


def _floor(x: float) -> float:
    return float(math.floor(x)) if math.isfinite(x) else x


def Base64_Decode(buf, beg: int, n: int, out, outlen: int):
    """
    Decode base64 characters into a buffer.

    :param bytes buf: text buffer
    :param int beg: offset of the first character
    :param int n: number of characters
    :param out: output buffer
    :param int outlen: maximum number of output bytes
    :return: (status (0: ok, -1: error), number of output bytes)
    :rtype: tuple
    """
    if n % 4 != 0:
        return -1, outlen
    # (C: an empty payload indexes _pcData[0xFFFFFFFF] and crashes; here the
    # bytes before the payload are read, which gives an empty message)
    output_length = n // 4 * 3
    if buf[beg + n - 1] == ord("="):
        output_length -= 1
    if buf[beg + n - 2] == ord("="):
        output_length -= 1
    output_length &= 0xFFFFFFFF
    if output_length > outlen:
        return -1, outlen
    i = j = 0
    while i < n:
        v = []
        for _ in range(4):
            c = buf[beg + i]
            v.append(0 if c == ord("=") else decoding_table[c])
            i += 1
        t = (v[0] << 18) + (v[1] << 12) + (v[2] << 6) + v[3]
        for s in (16, 8, 0):
            if j < output_length:
                out[j] = (t >> s) & 0xFF
                j += 1
    return 0, output_length


_URA_EPH = [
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
]


def uraindex(value: float) -> int:
    """
    URA value (m) to URA index.

    :param float value: value
    :return: URA index
    :rtype: int
    """
    i = 0
    while i < 15:
        if _URA_EPH[i] >= value:
            break
        i += 1
    return i


def sisa_index(value: float) -> int:
    """
    Galileo SISA value (m) to SISA index.

    :param float value: value
    :return: SISA index
    :rtype: int
    """
    if value < 0.0 or value > 6.0:
        return 255
    if value <= 0.5:
        return _cint(value / 0.01)
    if value <= 1.0:
        return _cint((value - 0.5) / 0.02) + 50
    if value <= 2.0:
        return _cint((value - 1.0) / 0.04) + 75
    return _cint(_cint(value - 2.0) / 0.16 + 100)


def sbp_checksum(buff, p: int, n: int) -> int:
    """
    SBP checksum calculation.

    :param bytearray buff: data buffer
    :param int p: offset of the field in the buffer
    :param int n: number of bytes
    :return: checksum
    :rtype: int
    """
    crc = 0
    for i in range(n):
        crc = (
            (crc << 8) ^ CRC_16CCIT_LookUp[((crc >> 8) ^ buff[p + i]) & 0xFF]
        ) & 0xFFFF
    return crc


def aux_antenna(code: int) -> int:
    """
    Test for a signal code of the auxiliary antenna.

    :param int code: SBP signal code
    :return: 1 for the auxiliary antenna, otherwise 0
    :rtype: int
    """
    return (
        1
        if code
        in (CODE_AUX_GPS, CODE_AUX_GAL, CODE_AUX_SBAS, CODE_AUX_BDS, CODE_AUX_QZS)
        else 0
    )


def flushobuf(raw) -> int:
    """
    Flush observation data buffer.

    :param raw_t raw: receiver raw data control struct
    :return: 1 if observation data is ready, otherwise 0
    :rtype: int
    """
    trace(3, "flushobuf: n=%d\n" % raw.obuf.n)
    n = 0
    i = 0
    while i < raw.obuf.n and i < MAXOBS:
        d = raw.obuf.data[i]
        i += 1
        if not satsys(d.sat)[0]:
            continue
        if d.time.time == 0:
            continue
        raw.obs.data[n] = d.copy()
        n += 1
    raw.obs.n = n
    for d in raw.obuf.data[:MAXOBS]:
        d.time = gtime_t()
        for j in range(NFREQ + NEXOBS):
            d.L[j] = d.P[j] = 0.0
            d.D[j] = d.SNR[j] = 0.0
            d.LLI[j] = 0
            d.code[j] = CODE_NONE
    for i in range(MAXSAT):
        raw.prCA[i] = raw.dpCA[i] = 0.0
    return 1 if n > 0 else 0


def clearbuff(raw):
    """
    Clear buffer.

    :param raw_t raw: receiver raw data control struct
    """
    raw.buff[0] = 0
    raw.len = raw.nbyte = 0


def calculate_loss_of_lock(dt: float, prev: int, curr: int) -> int:
    """
    Loss of lock indicator from the lock times.

    :param float dt: time difference (ms)
    :param int prev: previous lock time (ms)
    :param int curr: current lock time (ms)
    :return: loss of lock indicator (0 or 1)
    :rtype: int
    """
    if prev > curr:
        return 1
    if prev == curr <= dt:
        return 1
    if prev == curr and dt < prev:
        return 0
    if prev < curr and dt >= u32(2 * curr - prev):
        return 1
    if prev < curr < dt < u32(2 * curr - prev):
        return 1
    if prev < curr and dt <= curr:
        return 0
    return 1


def decode_msgobs(raw) -> int:
    """
    Decode an SBP observation message.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 6
    code = sys = freq = 0
    trace(4, "decode)msgobs: len=%d\n" % raw.len)
    tow = float(U4(b, p))
    dResTow = I4(b, p + 4)
    week = i16(U2(b, p + 8))
    week = i16(adjgpsweek(week))
    num_obs = int((raw.len - 19) / 17) & 0xFF
    time = gpst2time(week, tow * 0.001 + dResTow * 1e-9)
    delta_time = abs(timediff(time, raw.time))
    if delta_time > 1e-6:
        n = 0
        iDidFlush = flushobuf(raw)
    else:
        n = raw.obuf.n
        iDidFlush = 0
    p += 11
    i = 0
    while i < num_obs and i < MAXOBS:
        pseudorange = U4(b, p) * 0.02
        carr_phase = float(I4(b, p + 4))
        carr_phase += b[p + 8] / 256.0
        freq_doppler = float(I2(b, p + 9))
        freq_doppler += b[p + 11] / 256.0
        cn0_int = b[p + 12]
        lock_info = b[p + 13] & 0xF
        flags = b[p + 14]
        sat_id = b[p + 15]
        band_code = b[p + 16] - 256 if b[p + 16] > 127 else b[p + 16]
        i += 1
        p += 17
        if (flags & 0x80) and "OBSALL" not in raw.opt:
            continue
        if "ANT_AUX" in raw.opt:
            if not aux_antenna(band_code):
                continue
        else:
            if aux_antenna(band_code):
                continue
        if band_code != CODE_INVALID and band_code < CODE_COUNT:
            code, sys, freq = _MAP[band_code] if band_code >= 0 else (0, 0, 0)
        sat = satno(sys, sat_id)
        if sat == 0:
            continue
        iSatFound = 0
        ii = 0
        while ii < n:
            if raw.obuf.data[ii].sat == sat:
                iSatFound = 1
                break
            ii += 1
        d = raw.obuf.data[ii]
        d.time = time.copy()
        d.sat = sat & 0xFF
        if freq < NFREQ + NEXOBS:
            d.P[freq] = pseudorange if flags & 0x1 else 0.0
            d.L[freq] = carr_phase if flags & 0x2 else 0.0
            d.D[freq] = f32(freq_doppler) if flags & 0x8 else 0.0
            d.SNR[freq] = cn0_int * 0.25
            d.code[freq] = code
            if flags & 0x2:
                prev_lockt = rtcm_phase_lock_table[raw.halfc[sat - 1][freq]]
                curr_lockt = rtcm_phase_lock_table[lock_info]
                slip = calculate_loss_of_lock(
                    delta_time * 1000.0, prev_lockt, curr_lockt
                )
                if not flags & 0x4:
                    slip |= 0x2
                d.LLI[freq] = (d.LLI[freq] | slip) & 0xFF
                raw.halfc[sat - 1][freq] = lock_info
        if not iSatFound:
            n += 1
    raw.time = time
    raw.obuf.n = n
    return iDidFlush


def _ttr(raw):
    return timeget() if timediff(raw.time, gtime_t()) == 0 else raw.time.copy()


def decode_gpsnav_common_dep1(b, q: int, eph):
    """
    Common part of GPS eph decoding (navigation data).

    :param bytearray b: data buffer
    :param int q: offset
    :param eph_t eph: broadcast ephemeris
    """
    eph.toes = float(U4(b, q + 4))
    uWeekE = U2(b, q + 8)
    eph.sva = uraindex(R8(b, q + 10))
    eph.fit = float(U4(b, q + 18) // 3600)
    eph.svh = U1(b, q + 23)
    eph.tgd[0] = R8(b, q + 24)
    eph.crs = R8(b, q + 32)
    eph.crc = R8(b, q + 40)
    eph.cuc = R8(b, q + 48)
    eph.cus = R8(b, q + 56)
    eph.cic = R8(b, q + 64)
    eph.cis = R8(b, q + 72)
    eph.deln = R8(b, q + 80)
    eph.M0 = R8(b, q + 88)
    eph.e = R8(b, q + 96)
    a = R8(b, q + 104)
    eph.A = a * a
    eph.OMG0 = R8(b, q + 112)
    eph.OMGd = R8(b, q + 120)
    eph.omg = R8(b, q + 128)
    eph.i0 = R8(b, q + 136)
    eph.idot = R8(b, q + 144)
    eph.f0 = R8(b, q + 152)
    eph.f1 = R8(b, q + 160)
    eph.f2 = R8(b, q + 168)
    dToc = float(U4(b, q + 176))
    uWeekC = U2(b, q + 180)
    eph.iode = U1(b, q + 182)
    eph.iodc = U2(b, q + 183)
    eph.week = adjgpsweek(uWeekE)
    eph.toe = gpst2time(eph.week, eph.toes)
    eph.toc = gpst2time(uWeekC, dToc)


def decode_gpsnav_common(b, q: int, eph):
    """
    Common part of GPS eph decoding (navigation data).

    :param bytearray b: data buffer
    :param int q: offset
    :param eph_t eph: broadcast ephemeris
    """
    eph.toes = float(U4(b, q + 4))
    uWeekE = U2(b, q + 8)
    eph.sva = uraindex(R4(b, q + 10))
    eph.fit = float(U4(b, q + 14) // 3600)
    eph.flag = 1
    eph.svh = U1(b, q + 19)
    eph.tgd[0] = R4(b, q + 20)
    eph.crs = R4(b, q + 24)
    eph.crc = R4(b, q + 28)
    eph.cuc = R4(b, q + 32)
    eph.cus = R4(b, q + 36)
    eph.cic = R4(b, q + 40)
    eph.cis = R4(b, q + 44)
    eph.deln = R8(b, q + 48)
    eph.M0 = R8(b, q + 56)
    eph.e = R8(b, q + 64)
    a = R8(b, q + 72)
    eph.A = a * a
    eph.OMG0 = R8(b, q + 80)
    eph.OMGd = R8(b, q + 88)
    eph.omg = R8(b, q + 96)
    eph.i0 = R8(b, q + 104)
    eph.idot = R8(b, q + 112)
    eph.f0 = R4(b, q + 120)
    eph.f1 = R4(b, q + 124)
    eph.f2 = R4(b, q + 128)
    dToc = float(U4(b, q + 132))
    uWeekC = U2(b, q + 136)
    eph.iode = U1(b, q + 138)
    eph.iodc = U2(b, q + 139)
    eph.week = adjgpsweek(uWeekE)
    eph.code = 2
    eph.toe = gpst2time(eph.week, eph.toes)
    eph.toc = gpst2time(uWeekC, dToc)


def _bdsgal_common(b, q: int, eph, gal: bool):
    if gal:
        eph.toes = float(U4(b, q + 4))
    else:
        eph.toes = float(u32(U4(b, q + 4) - BDS_SECOND_TO_GPS_SECOND))
    uWeekE = U2(b, q + 8)
    eph.sva = sisa_index(R4(b, q + 10)) if gal else uraindex(R4(b, q + 10))
    eph.fit = 0.0 if U4(b, q + 14) else 4.0
    eph.flag = U1(b, q + 18)
    eph.tgd[0] = R4(b, q + 20)
    eph.tgd[1] = R4(b, q + 24)
    eph.crs = R4(b, q + 28)
    eph.crc = R4(b, q + 32)
    eph.cuc = R4(b, q + 36)
    eph.cus = R4(b, q + 40)
    eph.cic = R4(b, q + 44)
    eph.cis = R4(b, q + 48)
    eph.deln = R8(b, q + 52)
    eph.M0 = R8(b, q + 60)
    eph.e = R8(b, q + 68)
    a = R8(b, q + 76)
    eph.A = a * a
    eph.OMG0 = R8(b, q + 84)
    eph.OMGd = R8(b, q + 92)
    eph.omg = R8(b, q + 100)
    eph.i0 = R8(b, q + 108)
    eph.idot = R8(b, q + 116)
    eph.f0 = R8(b, q + 124)
    if gal:
        eph.f1 = R8(b, q + 132)
        eph.f2 = R4(b, q + 140)
        dToc = float(U4(b, q + 144))
        uWeekC = U2(b, q + 148)
        eph.iode = U2(b, q + 150)
        eph.iodc = U2(b, q + 152)
        eph.week = adjgpsweek(uWeekE)
    else:
        eph.f1 = R4(b, q + 132)
        eph.f2 = R4(b, q + 136)
        dToc = float(U4(b, q + 140))
        uWeekC = U2(b, q + 144)
        eph.iode = U1(b, q + 146)
        eph.iodc = U2(b, q + 147)
        eph.week = adjgpsweek(uWeekE) - BDS_WEEK_TO_GPS_WEEK
    eph.toe = gpst2time(eph.week, eph.toes)
    eph.toc = gpst2time(uWeekC, dToc)


def decode_bdsnav_common(b, q, eph):
    """
    Common part of BDS eph decoding (navigation data).

    :param bytearray b: data buffer
    :param int q: offset
    :param eph_t eph: broadcast ephemeris
    """
    _bdsgal_common(b, q, eph, False)


def decode_galnav_common(b, q, eph):
    """
    Common part of GAL eph decoding (navigation data).

    :param bytearray b: data buffer
    :param int q: offset
    :param eph_t eph: broadcast ephemeris
    """
    _bdsgal_common(b, q, eph, True)


def _unchanged(raw, eph, sat) -> bool:
    if "EPHALL" in raw.opt:
        return False
    old = raw.nav.eph[sat - 1]
    return eph.iode == old.iode and eph.iodc == old.iodc


def _store(raw, eph, sat, ephset=False) -> int:
    eph.sat = sat
    raw.nav.eph[sat - 1] = eph
    raw.ephsat = sat
    if ephset:
        raw.ephset = 0
    return 2


def decode_gpsnav_dep_e(raw) -> int:
    """
    Decode deprecated SBP nav message for GPS (navigation data).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    q = 6
    eph = eph_t()
    trace(4, "decode_gpsnav_dep_e: len=%d\n" % raw.len)
    if raw.len < 193:
        trace(2, "decode_gpsnav_dep_e: frame length error: len=%d\n" % raw.len)
        return -1
    prn = (U2(b, q) + 1) & 0xFF
    if prn < MINPRNGPS or prn > MAXPRNGPS:
        trace(2, "decode_gpsnav_dep_e: prn error: sat=%d\n" % prn)
        return -1
    sat = satno(SYS_GPS, prn) & 0xFF
    if sat == 0:
        return -1
    eph.code = U1(b, q + 2)
    decode_gpsnav_common_dep1(b, q, eph)
    eph.ttr = _ttr(raw)
    if _unchanged(raw, eph, sat):
        old = raw.nav.eph[sat - 1]
        trace(
            3,
            "decode_gpsnav_dep_e: eph.iode %d raw->nav.eph[sat - 1].iode %d\n"
            % (eph.iode, old.iode),
        )
        trace(
            3,
            "%decode_gpsnav_dep_e: eph.iodc %d raw->nav.eph[sat - 1].iodc %d\n"
            % (eph.iode, old.iode, 0),
        )
        return 0
    return _store(raw, eph, sat, True)


def _nav_head(
    raw,
    name: str,
    minlen: int,
    exact: bool,
    sys: int,
    lo: int,
    hi: int,
    is_sys,
    letter: str,
    cant: str,
):
    """common header checks of the SBP nav decoders: (sat, eph) or (rc, None)"""
    b = raw.buff
    trace(4, "%s: len=%d\n" % (name, raw.len))
    if (raw.len != minlen) if exact else (raw.len < minlen):
        trace(2, "%s: frame length error: len=%d\n" % (name, raw.len))
        return -1, None
    prn = b[6]
    if prn < lo or prn > hi:
        trace(2, "%s: prn error: sat=%d\n" % (name, prn))
        return -1, None
    sat = satno(sys, prn) & 0xFF
    if sat == 0:
        if cant:
            trace(2, "%s: can't work out %s sat for PRN %02d\n" % (name, cant, prn))
        return -1, None
    eph = eph_t()
    eph.code = b[7]
    if not is_sys(eph.code):
        trace(
            2, "%s: unrecognised code %d for %s%02d\n" % (name, eph.code, letter, prn)
        )
        return -1, None
    return sat, eph


def decode_gpsnav_dep_f(raw) -> int:
    """
    Decode SBP nav message for GPS (navigation data).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    sat, eph = _nav_head(
        raw,
        "decode_gpsnav_dep_f",
        191,
        False,
        SYS_GPS,
        MINPRNGPS,
        MAXPRNGPS,
        IS_GPS,
        "G",
        "",
    )
    if eph is None:
        return sat
    decode_gpsnav_common_dep1(raw.buff, 4, eph)
    eph.ttr = _ttr(raw)
    if _unchanged(raw, eph, sat):
        return 0
    trace(3, "decode_gpsnav_dep_f: decoded eph for G%02d\n" % raw.buff[6])
    return _store(raw, eph, sat)


def _gpsqzs(raw, name, sys, lo, hi, is_sys, letter, cant, ok_letter) -> int:
    sat, eph = _nav_head(raw, name, 147, False, sys, lo, hi, is_sys, letter, cant)
    if eph is None:
        return sat
    decode_gpsnav_common(raw.buff, 4, eph)
    eph.ttr = _ttr(raw)
    if _unchanged(raw, eph, sat):
        old = raw.nav.eph[sat - 1]
        trace(3, "eph.iode %d raw->nav.eph[sat - 1].iode %d\n" % (eph.iode, old.iode))
        trace(3, "eph.iodc %d raw->nav.eph[sat - 1].iodc %d\n" % (eph.iode, old.iode))
        return 0
    trace(3, "%s: decoded eph for %s%02d\n" % (name, ok_letter, raw.buff[6]))
    return _store(raw, eph, sat)


def decode_gpsnav(raw) -> int:
    """
    Decode SBP nav message for GPS (navigation data).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    return _gpsqzs(
        raw, "decode_gpsnav", SYS_GPS, MINPRNGPS, MAXPRNGPS, IS_GPS, "G", "GPS", "G"
    )


def decode_qzssnav(raw) -> int:
    """
    Decode SBP nav message for QZSS (navigation data).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    return _gpsqzs(
        raw, "decode_qzssnav", SYS_QZS, MINPRNQZS, MAXPRNQZS, IS_QZSS, "G", "QZSS", "J"
    )


def decode_bdsnav(raw) -> int:
    """
    Decode SBP nav message for BDS (navigation data).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    sat, eph = _nav_head(
        raw,
        "decode_bdsnav",
        155,
        False,
        SYS_CMP,
        MINPRNCMP,
        MAXPRNCMP,
        IS_BDS,
        "C",
        "Beidou",
    )
    if eph is None:
        return sat
    decode_bdsnav_common(raw.buff, 4, eph)
    eph.ttr = raw.time.copy()
    if _unchanged(raw, eph, sat):
        return 0
    trace(3, "decode_bdsnav: decoded eph for C%02d\n" % raw.buff[6])
    return _store(raw, eph, sat)


def decode_galnav_dep_a(raw) -> int:
    """
    Decode SBP nav message for GAL (navigation data).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    sat, eph = _nav_head(
        raw,
        "decode_galnav_dep_a",
        160,
        True,
        SYS_GAL,
        MINPRNGAL,
        MAXPRNGAL,
        IS_GAL,
        "E",
        "Galileo",
    )
    if eph is None:
        return sat
    decode_galnav_common(raw.buff, 4, eph)
    eph.ttr = raw.time.copy()
    if _unchanged(raw, eph, sat):
        return 0
    trace(3, "decode_galnav_dep_a: decoded eph for E%02d\n" % raw.buff[6])
    return _store(raw, eph, sat)


def decode_galnav(raw) -> int:
    """
    Decode SBP nav message for GAL (navigation data).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    sat, eph = _nav_head(
        raw,
        "decode_galnav",
        161,
        True,
        SYS_GAL,
        MINPRNGAL,
        MAXPRNGAL,
        IS_GAL,
        "E",
        "Galileo",
    )
    if eph is None:
        return sat
    decode_galnav_common(raw.buff, 4, eph)
    eph.ttr = raw.time.copy()
    if _unchanged(raw, eph, sat):
        return 0
    source = raw.buff[6 + 156]  # (sic) beyond the 153-byte payload
    eph.code = 0x2 if source == 1 else 0x5
    trace(3, "decode_galnav: decoded eph for E%02d\n" % raw.buff[6])
    return _store(raw, eph, sat)


def _glonav(raw, name: str, minlen: int, dep: bool) -> int:
    b = raw.buff
    q = 6
    geph = geph_t()
    trace(4, "%s: len=%d\n" % (name, raw.len))
    if raw.len < minlen:
        trace(2, "%s: frame length error: len=%d\n" % (name, raw.len))
        return -1
    prn = b[q]
    if prn < MINPRNGLO or prn > MAXPRNGLO:
        trace(2, "%s: prn error: prn=%d\n" % (name, prn))
        return -1
    sat = satno(SYS_GLO, prn) & 0xFF
    if sat == 0:
        return -1
    geph.sat = sat
    code = b[q + 1]
    if not IS_GLO(code):
        trace(2, "%s: code error: code=%d\n" % (name, code))
    dSeconds = float(U4(b, q + 2))
    uWeekE = U2(b, q + 6)
    geph.toe = gpst2time(uWeekE, dSeconds)
    dSeconds = dSeconds - _floor(dSeconds / SEC_DAY) * SEC_DAY
    dSeconds = _floor((dSeconds + 900) / 1800) * 1800
    geph.tof = utc2gpst(gpst2time(uWeekE, dSeconds))
    if dep:
        geph.iode = b[q + 119]
        geph.sva = _cint(R8(b, q + 8))
        geph.age = i32(U4(b, q + 16))
        geph.svh = b[q + 21]
        geph.gamn = R8(b, q + 22)
        geph.taun = R8(b, q + 30)
        geph.dtaun = R8(b, q + 38)
        for k in range(3):
            geph.pos[k] = R8(b, q + 46 + 8 * k)
            geph.vel[k] = R8(b, q + 70 + 8 * k)
            geph.acc[k] = R8(b, q + 94 + 8 * k)
        geph.frq = b[q + 118] - 8
    else:
        geph.iode = b[q + 91]
        geph.sva = _cint(R4(b, q + 8))
        geph.age = i32(U4(b, q + 12))
        geph.svh = b[q + 17]
        geph.gamn = R4(b, q + 18)
        geph.taun = R4(b, q + 22)
        geph.dtaun = R4(b, q + 26)
        for k in range(3):
            geph.pos[k] = R8(b, q + 30 + 8 * k)
            geph.vel[k] = R8(b, q + 54 + 8 * k)
            geph.acc[k] = R4(b, q + 78 + 4 * k)
        geph.frq = b[q + 90] - 8
    if "EPHALL" not in raw.opt:
        if geph.iode == raw.nav.geph[prn - 1].iode:
            return 0
    trace(3, "%s: decoded eph for R%02d\n" % (name, prn))
    raw.nav.geph[prn - 1] = geph
    raw.ephsat = sat
    return 2


def decode_glonav_dep_d(raw) -> int:
    """
    Decode SBP nav message for Glonass (navigation data).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    return _glonav(raw, "decode_glonav_dep_d", 128, True)


def decode_glonav(raw) -> int:
    """
    Decode SBP nav message for Glonass (navigation data).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    return _glonav(raw, "decode_glonav", 100, False)


def decode_gpsion(raw) -> int:
    """
    Decode an SBP GPS ionosphere message.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    q = 6
    trace(4, "decode_gpsion: len=%d\n" % raw.len)
    if raw.len < 72:
        trace(2, "decode_gpsion: frame length error: len=%d\n" % raw.len)
        return -1
    for k, o in enumerate((6, 14, 18, 22, 30, 38, 46, 54)):  # (sic) overlapping
        raw.nav.ion_gps[k] = R8(b, q + o)
    return 9


def decode_snav(raw) -> int:
    """
    Decode SBAS navigation data.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    q = 6
    uSbasPream = (0x53, 0x9A, 0xC6)
    week = time2gpst(timeadd(raw.time, -1.0))[1]
    trace(4, "MSG_SBAS_RAW: len=%d\n" % raw.len)
    if raw.len < 42:
        trace(2, "MSG_SBAS_RAW frame length error: len=%d\n" % raw.len)
        return -1
    sat = b[q]
    if sat < MINPRNSBS or sat > MAXPRNSBS:
        trace(2, "MSG_SBAS_RAW PRN error: sat=%d\n" % sat)
        return -1
    code = b[q + 1]
    if not IS_SBAS(code):
        trace(2, "MSG_SBAS_RAW PRN error: code=%d\n" % code)
        return -1
    tow_ms = U4(b, q + 2)
    raw.sbsmsg.prn = sat
    raw.sbsmsg.week = week
    raw.sbsmsg.tow = i32(u32(tow_ms // 1000 - 1))
    t = raw.sbsmsg.tow
    raw.sbsmsg.msg[0] = uSbasPream[t % 3 if t >= 0 else 0]  # (C: t<0 reads [-1])
    sbas_msg = b[q + 6]
    for k in range(27):
        raw.sbsmsg.msg[1 + k] = ((sbas_msg << 2) | ((b[q + 7 + k] >> 6) & 0x03)) & 0xFF
        sbas_msg = b[q + 7 + k]
    raw.sbsmsg.msg[28] = (sbas_msg << 2) & 0xFF
    return 3


_DECODERS = {
    ID_MSGOBS: decode_msgobs,
    ID_MSGEPHGPS_DEP_E: decode_gpsnav_dep_e,
    ID_MSGEPHGPS_DEP_F: decode_gpsnav_dep_f,
    ID_MSGEPHGPS: decode_gpsnav,
    ID_MSGEPHBDS: decode_bdsnav,
    ID_MSGEPHQZSS: decode_qzssnav,
    ID_MSGEPHGAL: decode_galnav,
    ID_MSGEPHGAL_DEP_A: decode_galnav_dep_a,
    ID_MSGEPHGLO_DEP_D: decode_glonav_dep_d,
    ID_MSGEPHGLO: decode_glonav,
    ID_MSGIONGPS: decode_gpsion,
    ID_MSG_SBAS_RAW: decode_snav,
}


def decode_sbp(raw) -> int:
    """
    Decode an SBP message.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    type_ = U2(b, 1)
    sender = U2(b, 3)
    conv = "CONVBASE" in raw.opt
    if sender == 0 and not conv:
        return 0
    if sender != 0 and conv:
        return 0
    trace(3, "decode_sbp: type=%04x len=%d\n" % (type_, raw.len))
    crc = U2(b, raw.len - 2)
    if sbp_checksum(b, 1, raw.len - 3) != crc:
        trace(2, "SBP checksum error: type=%04x len=%d\n" % (type_, raw.len))
        return -1
    if raw.outtype:
        raw.msgtype = "SBP 0x%04X (%4d):" % (type_, raw.len)
    f = _DECODERS.get(type_)
    if f is None:
        trace(3, "decode_sbp: unused frame type=%04x len=%d\n" % (type_, raw.len))
        return 0
    return f(raw)


def sync_sbp(buff, data: int) -> bool:
    """
    Sync to the beginning of a block.

    :param bytearray buff: data buffer
    :param int data: data byte (0-255)
    :return: True if the start of a message was found
    :rtype: bool
    """
    buff[0] = data
    return buff[0] == SBP_SYNC1


def input_sbp(raw, data: int) -> int:
    """
    Input SBP raw message from stream (one byte).

    :param raw_t raw: receiver raw data control struct
    :param int data: stream data (1byte)
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    trace(5, "input_sbp: data=%02x\n" % data)
    if raw.nbyte == 0:
        if sync_sbp(raw.buff, data):
            raw.nbyte = 1
        return 0
    raw.buff[raw.nbyte] = data
    raw.nbyte += 1
    if raw.nbyte < 6:
        return 0
    raw.len = 8 + raw.buff[5]
    if raw.len > MAXRAWLEN:
        trace(2, "sbp length error: len=%d\n" % raw.len)
        raw.nbyte = 0
        return -1
    if raw.nbyte < raw.len:
        return 0
    raw.nbyte = 0
    return decode_sbp(raw)


def startfile(raw):
    """
    Start input file.

    :param raw_t raw: receiver raw data control struct
    """
    raw.tod = -1
    raw.obuf.n = 0
    raw.buff[0] = 0


def endfile(raw) -> int:
    """
    End input file.

    :param raw_t raw: receiver raw data control struct
    :return: 1 if observation data is ready, -2 at the end of the file
    :rtype: int
    """
    if not flushobuf(raw):
        return -2
    raw.obuf.n = 0
    return 1


def _fread_into(raw, fp, off: int, n: int) -> bool:
    b = fread(fp, n)
    raw.buff[off : off + len(b)] = b
    return len(b) == n


def input_sbpf(raw, fp) -> int:
    """
    Input SBP raw message from file (fp: rtcm.CFile).

    :param raw_t raw: receiver raw data control struct
    :param CFile fp: file pointer
    :return: status (-2: end of file, -1: error message, 0: no message, 1: observation
        data, 2: ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC
        parameters)
    :rtype: int
    """
    trace(4, "input_sbpf:\n")
    if raw.flag:
        startfile(raw)
        raw.flag = 0
    if raw.nbyte == 0:
        i = 0
        while True:
            data = fgetc(fp)
            if data < 0:
                return endfile(raw)
            if sync_sbp(raw.buff, data):
                break
            if i >= MAXRAWLEN:
                return 0
            i += 1
    if not _fread_into(raw, fp, 1, 5):
        return endfile(raw)
    raw.nbyte = 6
    raw.len = 8 + raw.buff[5]
    if raw.len > MAXRAWLEN:
        trace(2, "sbp length error: len=%d\n" % raw.len)
        raw.nbyte = 0
        return -1
    if not _fread_into(raw, fp, 6, raw.len - 6):
        return endfile(raw)
    stat = decode_sbp(raw)
    clearbuff(raw)
    return stat


def _cstrlen(b, p: int) -> int:
    e = b.find(0, p)
    return (e if e >= 0 else len(b)) - p


def _strstr(b, s: bytes) -> int:
    k = b.find(s, 0, _cstrlen(b, 0))
    return k


def _scan_u(b, p: int):
    """sscanf(p,"%u"): (ret, value)"""
    n = len(b)
    while p < n and b[p] in b" \t\n\v\f\r":
        p += 1
    if p >= n or b[p] == 0:
        return -1, 0
    neg = False
    if b[p] in b"+-":
        neg = b[p] == ord("-")
        p += 1
    d = p
    while p < n and 48 <= b[p] <= 57:
        p += 1
    if p == d:
        return 0, 0
    v = int(bytes(b[d:p]))
    v = min(v, 0xFFFFFFFFFFFFFFFF)
    if neg:
        v = -v
    return 1, v & 0xFFFFFFFF


def input_sbpjsonf(raw, fp) -> int:
    """
    Input an SBP JSON log line from a file.

    :param raw_t raw: receiver raw data control struct
    :param file fp: file pointer
    :return: status (-2: end of file, -1: error message, 0: no message, 1: observation
        data, 2: ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC
        parameters)
    :rtype: int
    """
    trace(4, "input_sbpjsonf:\n")
    if raw.flag:
        startfile(raw)
        raw.flag = 0
    b = raw.buff
    b[:] = bytes(MAXRAWLEN)
    # fgets(buff,MAXRAWLEN,fp)
    if fp.pos >= len(fp.data):
        return endfile(raw)
    e = fp.data.find(b"\n", fp.pos, fp.pos + MAXRAWLEN - 1)
    end = e + 1 if e >= 0 else min(len(fp.data), fp.pos + MAXRAWLEN - 1)
    line = fp.data[fp.pos : end]
    fp.pos = end
    b[0 : len(line)] = line
    vals = []
    for key in (b'"msg_type":', b'"sender":', b'"crc":'):
        k = _strstr(b, key)
        if k < 0:
            return 0
        r, v = _scan_u(b, k + len(key))
        if r == 0:
            return 0
        vals.append(v)
    uMsgType, uSender, uMsgCrc = vals  # pylint: disable=unbalanced-tuple-unpacking
    k = _strstr(b, b'"payload":')
    if k < 0:
        return 0
    k += len(b'"payload":')
    lim = k + _cstrlen(b, k)
    q = b.find(b'"', k, lim)
    if q < 0:
        return 0  # (C: NULL+1, undefined)
    beg = q + 1
    lim = beg + _cstrlen(b, beg)
    q = b.find(b'"', beg, lim)
    if q < 0:
        return 0  # (C: NULL-1, undefined)
    endp = q - 1
    size = endp - beg + 1
    b[endp + 1] = 0
    _puPayloadTmp[:] = bytes(256)
    _, uLength = Base64_Decode(b, beg, size, _puPayloadTmp, 256)
    b[0] = 0x55
    b[1] = uMsgType & 0xFF
    b[2] = (uMsgType >> 8) & 0xFF
    b[3] = uSender & 0xFF
    b[4] = (uSender >> 8) & 0xFF
    b[5] = uLength & 0xFF
    b[6 : 6 + uLength] = _puPayloadTmp[:uLength]
    b[6 + uLength] = uMsgCrc & 0xFF
    b[7 + uLength] = (uMsgCrc >> 8) & 0xFF
    raw.len = 8 + uLength
    stat = decode_sbp(raw)
    clearbuff(raw)
    return stat
