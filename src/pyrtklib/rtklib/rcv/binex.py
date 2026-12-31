"""
binex.py

Python port of rcv/binex.c (rtklibexplorer RTKLIB 2.5.1): BINEX dependent
functions (big-endian, regular CRC, forward records, sync 0xE2).

Records: 0x00 site metadata, 0x01-01..07,14 decoded ephemerides,
0x7f-05 Trimble NetR8 observations (others recognised, not decoded).

Options (raw.opt): -EPHALL -GLss -RLss -ELss -JLss -CLss -GALINAV -GALFNAV

Copyright (C) 2013-2020 T.Takasu (BSD-2-Clause). Python port for PyRTKLIB.
"""

import math
import struct

from pyrtklib.rtklib.rcv import fgetc, fread
from pyrtklib.rtklib.rcv._common import i32
from pyrtklib.rtklib.rtkcmn import (
    _cint,
    code2freq,
    code2idx,
    epoch2time,
    f32,
    getbits,
    getbitu,
    getcodepri,
    gpst2time,
    pos2ecef,
    rtk_crc16,
    satno,
    satsys,
    time2epoch,
    time2gpst,
    time2str,
    timeadd,
    timediff,
    trace,
    utc2gpst,
)
from pyrtklib.rtklib.rtklib_h import *  # pylint: disable=wildcard-import,unused-wildcard-import

BNXSYNC1 = 0xC2
BNXSYNC2 = 0xE2
BNXSYNC3 = 0xC8
BNXSYNC4 = 0xE8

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
_GPST0 = [1980, 1, 6, 0, 0, 0]


def U1(b, p):
    """
    Get an unsigned 8-bit integer from a buffer.

    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: int
    """
    return b[p]


def I1(b, p):
    """
    Get a signed 8-bit integer from a buffer.

    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: int
    """
    v = b[p]
    return v - 256 if v & 0x80 else v


def U2(b, p):
    """
    Get an unsigned 16-bit integer from a buffer.

    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: int
    """
    return struct.unpack_from(">H", b, p)[0]


def U4(b, p):
    """
    Get an unsigned 32-bit integer from a buffer.

    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: int
    """
    return struct.unpack_from(">I", b, p)[0]


def I4(b, p):
    """
    Get a signed 32-bit integer from a buffer.

    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: int
    """
    return struct.unpack_from(">i", b, p)[0]


def R4(b, p):
    """
    Get a single precision number from a buffer.

    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: float
    """
    return struct.unpack_from(">f", b, p)[0]


def R8(b, p):
    """
    Get a double precision number from a buffer.

    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: float
    """
    return struct.unpack_from(">d", b, p)[0]


def getbnxi(b, p):
    """
    Get a BINEX variable length integer.

    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: (number of bytes, value)
    :rtype: tuple
    """
    val = 0
    for i in range(3):
        val = ((val << 7) + (b[p + i] & 0x7F)) & 0xFFFFFFFF
        if not b[p + i] & 0x80:
            return i + 1, val
    val = ((val << 8) + b[p + 3]) & 0xFFFFFFFF
    return 4, val


def csum8(b, p, len_):
    """
    Checksum 8 parity.

    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :param int len_: length
    :return: checksum
    :rtype: int
    """
    cs = 0
    for i in range(len_):
        cs ^= b[p + i]
    return cs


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


def adjday(time, tod: float):
    """
    Adjust daily rollover of time.

    :param gtime_t time: time
    :param float tod: time of day (s)
    :return: time with the day adjusted
    :rtype: gtime_t
    """
    ep = time2epoch(time)
    tod_p = ep[3] * 3600.0 + ep[4] * 60.0 + ep[5]
    if tod < tod_p - 43200.0:
        tod += 86400.0
    elif tod > tod_p + 43200.0:
        tod -= 86400.0
    ep[3] = ep[4] = ep[5] = 0.0
    return timeadd(epoch2time(ep), tod)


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


def sisaindex(value: float) -> int:
    """
    Galileo SISA value (m) to SISA index.

    :param float value: value
    :return: SISA index
    :rtype: int
    """
    if value < 0.5:
        return _cint(value / 0.01)
    if value < 1.0:
        return i32(_cint((value - 0.5) / 0.02) + 50)
    if value < 2.0:
        return i32(_cint((value - 1.0) / 0.04) + 75)
    if value <= 6.0:
        return i32(_cint((value - 2.0) / 0.16) + 100)
    return 255


def _sva_gal(ura: float) -> int:
    return i32(_cint(-ura) - 1) if ura < 0.0 else sisaindex(ura)


def _cstr(b, p, n):
    s = bytes(b[p : p + n])
    k = s.find(b"\0")
    if k >= 0:
        s = s[:k]
    return s.decode("latin-1")


def _add(raw, s):
    if raw.outtype:
        raw.msgtype += s


def decode_bnx_00(raw, b, p0, len_) -> int:
    """
    Decode BINEX message 0x00: site metadata.

    :param raw_t raw: receiver raw data control struct
    :param bytearray b: data buffer
    :param int p0: offset of the message body
    :param int len_: length
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    p = p0
    ret = 0
    minute = U4(b, p)
    qsec = U1(b, p + 4)
    src = U1(b, p + 5)
    p += 6
    raw.time = timeadd(epoch2time(_GPST0), minute * 60.0 + qsec * 0.25)
    _add(raw, " time=%s src=%u" % (time2str(raw.time, 0), src))
    while p - p0 < len_:
        k, fid = getbnxi(b, p)
        p += k
        if p - p0 >= len_:
            break
        if fid <= 0x0C or 0x0F <= fid <= 0x1C or 0x20 <= fid <= 0x22 or fid == 0x7F:
            k, flen = getbnxi(b, p)
            p += k
            s = _cstr(b, p, min(flen, MAXANT - 1))
            p += flen
            _add(raw, " [%02x]%s" % (fid, s))
            if fid == 0x08:
                raw.sta.name = s
            elif fid == 0x09:
                raw.sta.markerno = s
            elif fid == 0x17:
                raw.sta.antdes = s
            elif fid == 0x18:
                raw.sta.antsno = s
            elif fid == 0x19:
                raw.sta.rectype = s
            elif fid == 0x1A:
                raw.sta.recsno = s
            elif fid == 0x1B:
                raw.sta.recver = s
            ret = 5
        elif fid in (0x1D, 0x1E, 0x1F):
            if fid in (0x1D, 0x1E):
                k, flen = getbnxi(b, p)
                p += k
                p += flen
            x = [R8(b, p), R8(b, p + 8), R8(b, p + 16)]
            p += 24
            _add(raw, " [%02x]%.3f/%.3f/%.3f" % (fid, x[0], x[1], x[2]))
            if fid == 0x1D:
                raw.sta.pos[0:3] = x
            elif fid == 0x1E:
                x[0] *= D2R
                x[1] *= D2R
                raw.sta.pos[0:3] = pos2ecef(x)
            else:
                raw.sta.deltype = 0
                raw.sta.del_[0] = x[1]
                raw.sta.del_[1] = x[2]
                raw.sta.del_[2] = x[0]
            ret = 5
        else:
            trace(2, "BINEX 0x00: unsupported field fid=0x%02x\n" % fid)
            break
    return ret


def _kepler_gps(b, p, eph):
    """deln M0 e sqrtA cic crc cis crs cuc cus OMG0 omg i0 OMGd idot (from deln)"""
    eph.deln = R4(b, p) * SC2RAD
    eph.M0 = R8(b, p + 4)
    eph.e = R8(b, p + 12)
    sqrtA = R8(b, p + 20)
    eph.cic = R4(b, p + 28)
    eph.crc = R4(b, p + 32)
    eph.cis = R4(b, p + 36)
    eph.crs = R4(b, p + 40)
    eph.cuc = R4(b, p + 44)
    eph.cus = R4(b, p + 48)
    eph.OMG0 = R8(b, p + 52)
    eph.omg = R8(b, p + 60)
    eph.i0 = R8(b, p + 68)
    eph.OMGd = R4(b, p + 76) * SC2RAD
    eph.idot = R4(b, p + 80) * SC2RAD
    return sqrtA, p + 84


def _gpsqzs_body(b, p, eph, plus1):
    prn = U1(b, p) + plus1
    eph.week = U2(b, p + 1)
    tow = float(I4(b, p + 3))
    eph.toes = float(I4(b, p + 7))
    eph.tgd[0] = R4(b, p + 11)
    eph.iodc = I4(b, p + 15)
    eph.f2 = R4(b, p + 19)
    eph.f1 = R4(b, p + 23)
    eph.f0 = R4(b, p + 27)
    eph.iode = I4(b, p + 31)
    sqrtA, p = _kepler_gps(b, p + 35, eph)
    ura = R4(b, p) * 0.1
    eph.svh = U2(b, p + 4)
    flag = U2(b, p + 6)
    return prn, tow, sqrtA, ura, flag


def decode_bnx_01_01(raw, b, p, len_) -> int:
    """
    Decode BINEX message 0x01-01: decoded GPS ephemeris.

    :param raw_t raw: receiver raw data control struct
    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :param int len_: length
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    eph = eph_t()
    trace(4, "BINEX 0x01-01: len=%d\n" % len_)
    if len_ < 127:
        trace(2, "BINEX 0x01-01: length error len=%d\n" % len_)
        return -1
    prn, tow, sqrtA, ura, flag = _gpsqzs_body(b, p, eph, 1)
    sat = satno(SYS_GPS, prn)
    if not sat:
        trace(2, "BINEX 0x01-01: satellite error prn=%d\n" % prn)
        return -1
    eph.sat = sat
    eph.A = sqrtA * sqrtA
    eph.toe = gpst2time(eph.week, eph.toes)
    eph.toc = gpst2time(eph.week, eph.toes)
    eph.ttr = adjweek(eph.toe, tow)
    eph.fit = float(flag & 0xFF)
    eph.flag = (flag >> 8) & 0x01
    eph.code = (flag >> 9) & 0x03
    eph.sva = uraindex(ura)
    if "-EPHALL" not in raw.opt:
        o = raw.nav.eph[eph.sat - 1]
        if o.iode == eph.iode and o.iodc == eph.iodc:
            return 0
    raw.nav.eph[sat - 1] = eph
    raw.ephsat = sat
    raw.ephset = 0
    return 2


def decode_bnx_01_02(raw, b, p, len_) -> int:
    """
    Decode BINEX message 0x01-02: decoded GLONASS ephemeris.

    :param raw_t raw: receiver raw data control struct
    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :param int len_: length
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    geph = geph_t()
    trace(4, "BINEX 0x01-02: len=%d\n" % len_)
    if len_ < 119:
        trace(2, "BINEX 0x01-02: length error len=%d\n" % len_)
        return -1
    prn = U1(b, p) + 1
    tod = float(U4(b, p + 3))
    geph.taun = -R8(b, p + 7)
    geph.gamn = R8(b, p + 15)
    tof = float(U4(b, p + 23))
    v = [R8(b, p + 27 + 8 * k) * 1e3 for k in range(9)]
    geph.pos[0], geph.vel[0], geph.acc[0] = v[0], v[1], v[2]
    geph.pos[1], geph.vel[1], geph.acc[1] = v[3], v[4], v[5]
    geph.pos[2], geph.vel[2], geph.acc[2] = v[6], v[7], v[8]
    p += 27 + 72
    geph.svh = U1(b, p) & 0x7
    geph.frq = I1(b, p + 1)
    geph.age = U1(b, p + 2)
    geph.dtaun = R8(b, p + 12)
    sat = satno(SYS_GLO, prn)
    if not sat:
        trace(2, "BINEX 0x01-02: satellite error prn=%d\n" % prn)
        return -1
    if raw.time.time == 0:
        return 0
    geph.sat = sat
    geph.toe = utc2gpst(adjday(raw.time, tod - 10800.0))
    geph.tof = utc2gpst(adjday(raw.time, tof - 10800.0))
    geph.iode = _cint(math.fmod(tod, 86400.0) / 900.0 + 0.5)
    if "-EPHALL" not in raw.opt:
        o = raw.nav.geph[prn - MINPRNGLO]
        if abs(timediff(geph.toe, o.toe)) < 1.0 and geph.svh == o.svh:
            return 0
    raw.nav.geph[prn - 1] = geph
    raw.ephsat = sat
    raw.ephset = 0
    return 2


def decode_bnx_01_03(raw, b, p, len_) -> int:
    """
    Decode BINEX message 0x01-03: decoded SBAS ephemeris.

    :param raw_t raw: receiver raw data control struct
    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :param int len_: length
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    seph = seph_t()
    trace(4, "BINEX 0x01-03: len=%d\n" % len_)
    if len_ < 98:
        trace(2, "BINEX 0x01-03 length error: len=%d\n" % len_)
        return -1
    prn = U1(b, p)
    week = U2(b, p + 1)
    tow = float(U4(b, p + 3))
    seph.af0 = R8(b, p + 7)
    tof = float(U4(b, p + 19))
    v = [R8(b, p + 23 + 8 * k) * 1e3 for k in range(9)]
    seph.pos[0], seph.vel[0], seph.acc[0] = v[0], v[1], v[2]
    seph.pos[1], seph.vel[1], seph.acc[1] = v[3], v[4], v[5]
    seph.pos[2], seph.vel[2], seph.acc[2] = v[6], v[7], v[8]
    p += 23 + 72
    seph.svh = U1(b, p)
    seph.sva = U1(b, p + 1)
    sat = satno(SYS_SBS, prn)
    if not sat:
        trace(2, "BINEX 0x01-03 satellite error: prn=%d\n" % prn)
        return -1
    seph.sat = sat
    seph.t0 = gpst2time(week, tow)
    seph.tof = adjweek(seph.t0, tof)
    if "-EPHALL" not in raw.opt:
        o = raw.nav.seph[prn - MINPRNSBS]
        if abs(timediff(seph.t0, o.t0)) < 1.0 and seph.sva == o.sva:
            return 0
    raw.nav.seph[prn - MINPRNSBS] = seph
    raw.ephsat = sat
    raw.ephset = 0
    return 2


def _gal_common(raw, eph, prn, tow, sqrtA, ura, toc_s, name) -> int:
    eph_sel = 3
    # eph_sel bit 0 = I/NAV, bit 1 = F/NAV. The C code has the two options
    # swapped; fixed here, as in the RTKCONV App.
    if "-GALFNAV" in raw.opt:
        eph_sel = 2
    if "-GALINAV" in raw.opt:
        eph_sel = 1
    sat = satno(SYS_GAL, prn)
    if not sat:
        trace(2, "BINEX %s: satellite error prn=%d\n" % (name, prn))
        return -1
    set_ = 1 if eph.code & (1 << 8) else 0
    if not (eph_sel & 1) and set_ == 0:
        return 0
    if not (eph_sel & 2) and set_ == 1:
        return 0
    eph.sat = sat
    eph.A = sqrtA * sqrtA
    eph.iodc = eph.iode
    eph.toe = gpst2time(eph.week, eph.toes)
    eph.toc = gpst2time(eph.week, toc_s)
    eph.ttr = adjweek(eph.toe, tow)
    eph.sva = _sva_gal(ura)
    if "-EPHALL" not in raw.opt:
        o = raw.nav.eph[sat - 1 + MAXSAT * set_]
        if (
            o.iode == eph.iode
            and abs(timediff(o.toe, eph.toe)) < 1.0
            and abs(timediff(o.toc, eph.toc)) < 1.0
        ):
            return 0
    raw.nav.eph[sat - 1 + MAXSAT * set_] = eph
    raw.ephsat = sat
    raw.ephset = set_
    return 2


def decode_bnx_01_04(raw, b, p, len_) -> int:
    """
    Decode BINEX message 0x01-04: decoded Galileo ephemeris.

    :param raw_t raw: receiver raw data control struct
    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :param int len_: length
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    eph = eph_t()
    trace(4, "BINEX 0x01-04: len=%d\n" % len_)
    if len_ < 127:
        trace(2, "BINEX 0x01-04: length error len=%d\n" % len_)
        return -1
    prn = U1(b, p) + 1
    eph.week = U2(b, p + 1)
    tow = float(I4(b, p + 3))
    eph.toes = float(I4(b, p + 7))
    eph.tgd[0] = R4(b, p + 11)
    eph.tgd[1] = R4(b, p + 15)
    eph.iode = I4(b, p + 19)
    eph.f2 = R4(b, p + 23)
    eph.f1 = R4(b, p + 27)
    eph.f0 = R4(b, p + 31)
    sqrtA, p = _kepler_gps(b, p + 35, eph)
    ura = R4(b, p)
    eph.svh = U2(b, p + 4)
    eph.code = U2(b, p + 6)
    return _gal_common(raw, eph, prn, tow, sqrtA, ura, eph.toes, "0x01-04")


def decode_bnx_01_14(raw, b, p, len_) -> int:
    """
    Decode BINEX message 0x01-14: upgraded decoded Galileo ephemeris.

    :param raw_t raw: receiver raw data control struct
    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :param int len_: length
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    eph = eph_t()
    trace(4, "BINEX 0x01-14: len=%d\n" % len_)
    if len_ < 135:
        trace(2, "BINEX 0x01-14: length error len=%d\n" % len_)
        return -1
    prn = U1(b, p) + 1
    eph.week = U2(b, p + 1)
    tow = float(I4(b, p + 3))
    tocs = I4(b, p + 7)
    eph.toes = float(I4(b, p + 11))
    eph.tgd[0] = R4(b, p + 15)
    eph.tgd[1] = R4(b, p + 19)
    eph.iode = I4(b, p + 23)
    eph.f2 = R4(b, p + 27)
    eph.f1 = R4(b, p + 31)
    eph.f0 = R8(b, p + 35)
    sqrtA, p = _kepler_gps(b, p + 43, eph)
    ura = R4(b, p)
    eph.svh = U2(b, p + 4)
    eph.code = U2(b, p + 6)
    return _gal_common(raw, eph, prn, tow, sqrtA, ura, float(tocs), "0x01-14")


def bds_tgd(tgd: int) -> float:
    """
    BDS signed 10 bit Tgd -> sec.

    :param int tgd: group delay value
    :return: group delay (s)
    :rtype: float
    """
    tgd &= 0x3FF
    return -1e-10 * ((~tgd) & 0x1FF) if tgd & 0x200 else 1e-10 * (tgd & 0x1FF)


def decode_bnx_01_05(raw, b, p, len_) -> int:
    """
    Decode BINEX message 0x01-05: decoded BeiDou-2/Compass ephemeris.

    :param raw_t raw: receiver raw data control struct
    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :param int len_: length
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    eph = eph_t()
    trace(4, "BINEX 0x01-05: len=%d\n" % len_)
    if len_ < 117:
        trace(2, "BINEX 0x01-05: length error len=%d\n" % len_)
        return -1
    prn = U1(b, p)
    eph.week = U2(b, p + 1)
    tow = float(I4(b, p + 3))
    eph.toes = float(I4(b, p + 11))
    eph.f2 = R4(b, p + 15)
    eph.f1 = R4(b, p + 19)
    eph.f0 = R4(b, p + 23)
    sqrtA, p = _kepler_gps(b, p + 27, eph)
    flag1 = U2(b, p)
    flag2 = I4(b, p + 2)
    sat = satno(SYS_CMP, prn)
    if not sat:
        trace(2, "BINEX 0x01-05: satellite error prn=%d\n" % prn)
        return -1
    eph.sat = sat
    eph.A = sqrtA * sqrtA
    eph.toe = gpst2time(eph.week + 1356, eph.toes + 14.0)
    eph.toc = gpst2time(eph.week + 1356, eph.toes + 14.0)
    eph.ttr = adjweek(eph.toe, tow + 14.0)
    eph.iodc = (flag1 >> 1) & 0x1F
    eph.iode = (flag1 >> 6) & 0x1F
    eph.svh = flag1 & 0x01
    eph.sva = flag2 & 0x0F
    eph.tgd[0] = bds_tgd(flag2 >> 4)
    eph.tgd[1] = bds_tgd(flag2 >> 14)
    eph.flag = (flag1 >> 11) & 0x07
    eph.code = (flag2 >> 25) & 0x7F
    if "-EPHALL" not in raw.opt:
        if abs(timediff(raw.nav.eph[sat - 1].toe, eph.toe)) < 1.0:
            return 0
    raw.nav.eph[sat - 1] = eph
    raw.ephsat = sat
    raw.ephset = 0
    return 2


def decode_bnx_01_06(raw, b, p, len_) -> int:
    """
    Decode BINEX message 0x01-06: decoded QZSS ephemeris.

    :param raw_t raw: receiver raw data control struct
    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :param int len_: length
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    eph = eph_t()
    trace(4, "BINEX 0x01-06: len=%d\n" % len_)
    if len_ < 127:
        trace(2, "BINEX 0x01-06: length error len=%d\n" % len_)
        return -1
    prn, tow, sqrtA, ura, flag = _gpsqzs_body(b, p, eph, 0)
    sat = satno(SYS_QZS, prn)
    if not sat:
        trace(2, "BINEX 0x01-06: satellite error prn=%d\n" % prn)
        return -1
    eph.sat = sat
    eph.A = sqrtA * sqrtA
    eph.toe = gpst2time(eph.week, eph.toes)
    eph.toc = gpst2time(eph.week, eph.toes)
    eph.ttr = adjweek(eph.toe, tow)
    eph.fit = 0.0 if flag & 0x01 else 2.0
    eph.sva = uraindex(ura)
    eph.code = 2
    if "-EPHALL" not in raw.opt:
        o = raw.nav.eph[sat - 1]
        if o.iode == eph.iode and o.iodc == eph.iodc:
            return 0
    raw.nav.eph[sat - 1] = eph
    raw.ephsat = sat
    raw.ephset = 0
    return 2


def decode_bnx_01_07(raw, b, p, len_) -> int:
    """
    Decode BINEX message 0x01-07: decoded IRNSS ephemeris.

    :param raw_t raw: receiver raw data control struct
    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :param int len_: length
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    eph = eph_t()
    trace(4, "BINEX 0x01-07: len=%d\n" % len_)
    if len_ < 114:
        trace(2, "BINEX 0x01-07: length error len=%d\n" % len_)
        return -1
    prn = U1(b, p)
    eph.week = U2(b, p + 1) + 1024
    tow = float(I4(b, p + 3))
    toc = float(I4(b, p + 7))
    eph.toes = float(I4(b, p + 11))
    eph.f2 = R4(b, p + 15)
    eph.f1 = R4(b, p + 19)
    eph.f0 = R4(b, p + 23)
    sqrtA, p = _kepler_gps(b, p + 27, eph)
    flag = U1(b, p)
    iodec = U2(b, p + 1)
    sat = satno(SYS_IRN, prn)
    if not sat:
        trace(2, "BINEX 0x01-07: satellite error prn=%d\n" % prn)
        return -1
    eph.sat = sat
    eph.A = sqrtA * sqrtA
    eph.toe = gpst2time(eph.week, eph.toes)
    eph.toc = adjweek(eph.toe, toc)
    eph.ttr = adjweek(eph.toe, tow)
    eph.sva = flag & 0x0F
    eph.svh = (2 if flag & 0x10 else 0) + (1 if flag & 0x20 else 0)
    eph.iode = eph.iodc = iodec & 0xFF
    t = (iodec >> 8) & 0xFF
    eph.tgd[0] = (t - 256 if t & 0x80 else t) * P2_31
    if "-EPHALL" not in raw.opt:
        o = raw.nav.eph[sat - 1]
        if (
            o.iode == eph.iode
            and abs(timediff(o.toe, eph.toe)) < 1.0
            and abs(timediff(o.toc, eph.toc)) < 1.0
        ):
            return 0
    raw.nav.eph[sat - 1] = eph
    raw.ephsat = sat
    raw.ephset = 0
    return 2


def decode_bnx_01(raw, b, p, len_) -> int:
    """
    Decode BINEX message 0x01: GNSS navigation information.

    :param raw_t raw: receiver raw data control struct
    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :param int len_: length
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    srec = U1(b, p)
    prn = U1(b, p + 1)
    if raw.outtype:
        prn = prn + 1 if srec in (0x01, 0x02, 0x04) else (0 if srec == 0x00 else prn)
        raw.msgtype += " subrec=%02X prn=%d" % (srec, prn)
    fn = {
        0x01: decode_bnx_01_01,
        0x02: decode_bnx_01_02,
        0x03: decode_bnx_01_03,
        0x04: decode_bnx_01_04,
        0x05: decode_bnx_01_05,
        0x06: decode_bnx_01_06,
        0x07: decode_bnx_01_07,
        0x14: decode_bnx_01_14,
    }.get(srec)
    if srec == 0x00:
        trace(2, "BINEX 0x01-00: unsupported message\n")
        return 0
    return fn(raw, b, p + 1, len_ - 1) if fn else 0


_CODES = {
    SYS_GPS: (
        CODE_L1C,
        CODE_L1C,
        CODE_L1P,
        CODE_L1W,
        CODE_L1Y,
        CODE_L1M,
        CODE_L1X,
        CODE_L1N,
        CODE_NONE,
        CODE_NONE,
        CODE_L2W,
        CODE_L2C,
        CODE_L2D,
        CODE_L2S,
        CODE_L2L,
        CODE_L2X,
        CODE_L2P,
        CODE_L2W,
        CODE_L2Y,
        CODE_L2M,
        CODE_L2N,
        CODE_NONE,
        CODE_NONE,
        CODE_L5X,
        CODE_L5I,
        CODE_L5Q,
        CODE_L5X,
    ),
    SYS_GLO: (
        CODE_L1C,
        CODE_L1C,
        CODE_L1P,
        CODE_NONE,
        CODE_NONE,
        CODE_NONE,
        CODE_NONE,
        CODE_NONE,
        CODE_NONE,
        CODE_NONE,
        CODE_L2C,
        CODE_L2C,
        CODE_L2P,
        CODE_L3X,
        CODE_L3I,
        CODE_L3Q,
        CODE_L3X,
    ),
    SYS_GAL: (
        CODE_L1C,
        CODE_L1A,
        CODE_L1B,
        CODE_L1C,
        CODE_L1X,
        CODE_L1Z,
        CODE_L5X,
        CODE_L5I,
        CODE_L5Q,
        CODE_L5X,
        CODE_L7X,
        CODE_L7I,
        CODE_L7Q,
        CODE_L7X,
        CODE_L8X,
        CODE_L8I,
        CODE_L8Q,
        CODE_L8X,
        CODE_L6X,
        CODE_L6A,
        CODE_L6B,
        CODE_L6C,
        CODE_L6X,
        CODE_L6Z,
    ),
    SYS_SBS: (
        CODE_L1C,
        CODE_L1C,
        CODE_NONE,
        CODE_NONE,
        CODE_NONE,
        CODE_NONE,
        CODE_L5X,
        CODE_L5I,
        CODE_L5Q,
        CODE_L5X,
    ),
    SYS_CMP: (
        CODE_L2X,
        CODE_L2I,
        CODE_L2Q,
        CODE_L2X,
        CODE_L7X,
        CODE_L7I,
        CODE_L7Q,
        CODE_L7X,
        CODE_L6X,
        CODE_L6I,
        CODE_L6Q,
        CODE_L6X,
        CODE_L1X,
        CODE_L1D,
        CODE_L1P,
        CODE_L1X,
        CODE_L5X,
        CODE_L5D,
        CODE_L5P,
        CODE_L5X,
        CODE_L7Z,
        CODE_L7D,
        CODE_L7P,
        CODE_L7Z,
    ),
    SYS_QZS: (
        CODE_L1C,
        CODE_L1C,
        CODE_L1S,
        CODE_L1L,
        CODE_L1X,
        CODE_NONE,
        CODE_NONE,
        CODE_L2X,
        CODE_L2S,
        CODE_L2L,
        CODE_L2X,
        CODE_NONE,
        CODE_NONE,
        CODE_L5X,
        CODE_L5I,
        CODE_L5Q,
        CODE_L5X,
        CODE_NONE,
        CODE_NONE,
        CODE_L6X,
        CODE_L6S,
        CODE_L6L,
        CODE_L6X,
        CODE_NONE,
        CODE_NONE,
        CODE_NONE,
        CODE_NONE,
        CODE_NONE,
        CODE_NONE,
        CODE_NONE,
        CODE_L1Z,
    ),
    SYS_IRN: (
        CODE_L5X,
        CODE_L5A,
        CODE_L5B,
        CODE_L5C,
        CODE_L5X,
        CODE_L9X,
        CODE_L9A,
        CODE_L9B,
        CODE_L9C,
        CODE_L9X,
    ),
}


def _code(codes, k):
    return codes[k] if k < len(codes) else CODE_NONE


def decode_bnx_7f_05_obs(raw, b, p, sat, nobs, data):
    """
    Decode the observations of one satellite in BINEX record 0x7f-05.

    :param raw_t raw: receiver raw data control struct
    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :param int sat: satellite number
    :param int nobs: number of observations
    :param obsd_t data: observation record, output
    :return: offset after the observations, or None on error
    :rtype: int or None
    """
    sys, prn = satsys(sat)
    codes = _CODES.get(sys)
    if codes is None:
        return None
    rng = [0.0] * 8
    phase = [0.0] * 8
    cnr = [0.0] * 8
    dopp = [0.0] * 8
    code = [0] * 8
    slip = [0] * 8
    slipcnt = [0] * 8
    mask = [0] * 8
    idx = [0] * 8
    pri = [0] * 8
    fcn = -10
    trace(5, "decode_bnx_7f_05_obs: sat=%2d nobs=%2d\n" % (sat, nobs))
    for i in range(nobs):
        flag = getbitu(b[p : p + 1], 0, 1)
        slip[i] = getbitu(b[p : p + 1], 2, 1)
        code[i] = getbitu(b[p : p + 1], 3, 5)
        p += 1
        flags = bytearray(4)
        j = 0
        while flag and j < 4:
            flag = U1(b, p)
            p += 1
            flags[flag & 0x03] = flag & 0x7F
            flag &= 0x80
            j += 1
        if flags[2]:
            fcn = getbits(flags[2:3], 2, 4)
            if sys == SYS_GLO and not raw.nav.glo_fcn[prn - 1]:
                raw.nav.glo_fcn[prn - 1] = fcn + 8
        acc = 0.0001 if flags[0] & 0x20 else 0.00002
        cnr[i] = U1(b, p) * 0.4
        p += 1
        if i == 0:
            cnr[i] += getbits(b[p : p + 1], 0, 2) * 0.1
            rng[i] = (
                getbitu(b[p : p + 5], 2, 32) * 0.064
                + getbitu(b[p : p + 5], 34, 6) * 0.001
            )
            p += 5
        elif flags[0] & 0x40:
            cnr[i] += getbits(b[p : p + 1], 0, 2) * 0.1
            rng[i] = rng[0] + getbits(b[p : p + 3], 4, 20) * 0.001
            p += 3
        else:
            rng[i] = rng[0] + getbits(b[p : p + 2], 0, 16) * 0.001
            p += 2
        if flags[0] & 0x40:
            phase[i] = rng[i] + getbits(b[p : p + 3], 0, 24) * acc
            p += 3
        else:
            cnr[i] += getbits(b[p : p + 1], 0, 2) * 0.1
            phase[i] = rng[i] + getbits(b[p : p + 3], 2, 22) * acc
            p += 3
        if flags[0] & 0x04:
            dopp[i] = getbits(b[p : p + 3], 0, 24) / 256.0
            p += 3
        if flags[0] & 0x08:
            if flags[0] & 0x10:
                slipcnt[i] = U2(b, p)
                p += 2
            else:
                slipcnt[i] = U1(b, p)
                p += 1
        trace(
            5,
            "(%d) CODE=%2d S=%d F=%02X %02X %02X %02X\n"
            % (i + 1, code[i], slip[i], flags[0], flags[1], flags[2], flags[3]),
        )
        trace(
            5,
            "(%d) P=%13.3f L=%13.3f D=%7.1f SNR=%4.1f SCNT=%2d\n"
            % (i + 1, rng[i], phase[i], dopp[i], cnr[i], slipcnt[i]),
        )
    data.time = raw.time
    data.sat = sat
    for i in range(nobs):
        c = _code(codes, code[i])
        idx[i] = code2idx(sys, c)
        pri[i] = getcodepri(sys, c, raw.opt)

    def _set(i, k):
        if k < 0:
            data.P[i] = data.L[i] = 0.0
            data.D[i] = data.SNR[i] = 0.0
            data.LLI[i] = 0
            data.code[i] = CODE_NONE
        else:
            c = _code(codes, code[k])
            freq = code2freq(sys, c, fcn)
            data.P[i] = rng[k]
            data.L[i] = phase[k] * freq / CLIGHT
            data.D[i] = f32(dopp[k])
            data.SNR[i] = f32(cnr[k])
            data.code[i] = c
            data.LLI[i] = 1 if slip[k] else 0
            mask[k] = 1

    for i in range(NFREQ):
        k = -1
        for j in range(nobs):
            if idx[j] == i and (k < 0 or pri[j] > pri[k]):
                k = j
        _set(i, k)
    for i in range(NFREQ, NFREQ + NEXOBS):
        k = 0
        while k < nobs and mask[k]:
            k += 1
        _set(i, -1 if k >= nobs else k)
    return p


def decode_bnx_7f_05(raw, b, p0, len_) -> int:
    """
    Decode BINEX message 0x7f-05: Trimble NetR8.

    :param raw_t raw: receiver raw data control struct
    :param bytearray b: data buffer
    :param int p0: offset of the message body
    :param int len_: length
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    data = obsd_t()
    p = p0
    trace(4, "decode_bnx_7f_05\n")
    raw.obs.n = 0
    flag = U1(b, p)
    p += 1
    nsat = (flag & 0x3F) + 1
    if flag & 0x80:
        p += 3
    if flag & 0x40:
        nsys = getbitu(b[p : p + 1], 0, 4)
        p += 1
        p += 4 * nsys
    for _ in range(nsat):
        prn = U1(b, p)
        p += 1
        nobs = getbitu(b[p : p + 1], 1, 3)
        sys = getbitu(b[p : p + 1], 4, 4)
        p += 1
        trace(5, "BINEX 0x7F-05 PRN=%3d SYS=%d NOBS=%d\n" % (prn, sys, nobs))
        ssys = {
            0: SYS_GPS,
            1: SYS_GLO,
            2: SYS_SBS,
            3: SYS_GAL,
            4: SYS_CMP,
            5: SYS_QZS,
            6: SYS_IRN,
        }.get(sys)
        sat = satno(ssys, prn) if ssys else 0
        p = decode_bnx_7f_05_obs(raw, b, p, sat, nobs, data)
        if p is None:
            return -1
        if p - p0 > len_:
            trace(2, "BINEX 0x7F-05 length error: nsat=%2d len=%d\n" % (nsat, len_))
            return -1
        if data.sat and raw.obs.n < MAXOBS:
            raw.obs.data[raw.obs.n] = data.copy()
            raw.obs.n += 1
    _add(raw, " nsat=%2d" % nsat)
    return 1 if raw.obs.n > 0 else 0


def decode_bnx_7f(raw, b, p, len_) -> int:
    """
    Decode BINEX message 0x7f: GNSS data prototyping.

    :param raw_t raw: receiver raw data control struct
    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :param int len_: length
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    srec = U1(b, p)
    minute = U4(b, p + 1)
    msec = U2(b, p + 5)
    raw.time = timeadd(epoch2time(_GPST0), minute * 60.0 + msec * 0.001)
    _add(raw, " subrec=%02X time%s" % (srec, time2str(raw.time, 3)))
    if srec == 0x05:
        return decode_bnx_7f_05(raw, b, p + 7, len_ - 7)
    if srec <= 0x04:
        trace(2, "BINEX 0x7f-%02d: unsupported message\n" % srec)
    return 0


def decode_bnx(raw) -> int:
    """
    Decode BINEX message.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    rec = b[1]
    len_h, len_ = getbnxi(b, 2)
    trace(5, "decode_bnx: rec=%02x len=%d\n" % (rec, len_))
    if raw.len - 1 < 128:
        cs1 = U1(b, raw.len)
        cs2 = csum8(b, 1, raw.len - 1)
    else:
        cs1 = U2(b, raw.len)
        cs2 = rtk_crc16(b[1:], raw.len - 1)
    if cs1 != cs2:
        trace(2, "BINEX 0x%02X parity error CS=%X %X\n" % (rec, cs1, cs2))
        return -1
    if raw.outtype:
        raw.msgtype = "BINEX 0x%02X (%4d)" % (rec, raw.len)
    p = 2 + len_h
    if rec == 0x00:
        return decode_bnx_00(raw, b, p, len_)
    if rec == 0x01:
        return decode_bnx_01(raw, b, p, len_)
    if rec == 0x7F:
        return decode_bnx_7f(raw, b, p, len_)
    if rec in (0x02, 0x03, 0x7D, 0x7E):
        trace(2, "BINEX 0x%02x: unsupported message\n" % rec)
    return 0


def sync_bnx(buff, data: int) -> bool:
    """
    Synchronize BINEX message.

    :param bytearray buff: data buffer
    :param int data: data byte (0-255)
    :return: True if the start of a message was found
    :rtype: bool
    """
    buff[0] = buff[1]
    buff[1] = data
    return buff[0] == BNXSYNC2 and buff[1] in (0x00, 0x01, 0x02, 0x03, 0x7D, 0x7E, 0x7F)


def input_bnx(raw, data: int) -> int:
    """
    Input BINEX message from stream.

    :param raw_t raw: receiver raw data control struct
    :param int data: stream data (1 byte)
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    trace(5, "input_bnx: data=%02x\n" % data)
    if raw.nbyte == 0:
        if not sync_bnx(raw.buff, data):
            return 0
        raw.nbyte = 2
        return 0
    raw.buff[raw.nbyte] = data
    raw.nbyte += 1
    if raw.nbyte < 4:
        return 0
    len_h, len_ = getbnxi(raw.buff, 2)
    raw.len = i32(len_ + len_h + 2)
    if raw.len - 1 > 4096:
        trace(2, "BINEX length error: len=%d\n" % (raw.len - 1))
        raw.nbyte = 0
        return -1
    len_c = 1 if raw.len - 1 < 128 else 2
    if raw.nbyte < raw.len + len_c:
        return 0
    raw.nbyte = 0
    return decode_bnx(raw)


def input_bnxf(raw, fp) -> int:
    """
    Input BINEX message from file (fp: rtcm.CFile).

    :param raw_t raw: receiver raw data control struct
    :param CFile fp: file pointer
    :return: status (-2: end of file, -1: error message, 0: no message, 1: observation
        data, 2: ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC
        parameters)
    :rtype: int
    """
    trace(4, "input_bnxf\n")
    if raw.nbyte == 0:
        i = 0
        while True:
            data = fgetc(fp)
            if data < 0:
                return -2
            if sync_bnx(raw.buff, data):
                break
            if i >= 4096:
                return 0
            i += 1
    b = fread(fp, 4)
    raw.buff[2 : 2 + len(b)] = b
    if len(b) < 4:
        return -2
    len_h, len_ = getbnxi(raw.buff, 2)
    raw.len = i32(len_ + len_h + 2)
    if raw.len - 1 > 4096:
        trace(2, "BINEX length error: len=%d\n" % (raw.len - 1))
        raw.nbyte = 0
        return -1
    len_c = 1 if raw.len - 1 < 128 else 2
    n = raw.len + len_c - 6
    if n < 0:  # C: (size_t) of a negative count reads to end of file
        b = fread(fp, len(fp.data))
        raw.buff[6 : 6 + len(b)] = b
        return -2
    b = fread(fp, n)
    raw.buff[6 : 6 + len(b)] = b
    if len(b) < n:
        return -2
    raw.nbyte = 0
    return decode_bnx(raw)
