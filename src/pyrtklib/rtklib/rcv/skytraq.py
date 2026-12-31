"""
skytraq.py

Python port of rcv/skytraq.c (rtklibexplorer RTKLIB 2.5.1): SkyTraq
receiver dependent functions.

Messages: 0xDC epoch, 0xDD raw, 0xE5 extended raw, 0xE0 GPS/QZS subframe,
0xE1 GLONASS string, 0x5C GLONASS ephemeris (fcn), 0xE2/0xE3 BeiDou D1/D2
subframes, 0xE6 general subframe (Galileo I/NAV), 0x83/0x84 ack/nack.
gen_stq() builds the RESTART/CFG-SERI/CFG-FMT/CFG-RATE/CFG-BIN/GET-GLOEPH
command messages.

Options (raw.opt): -EPHALL -INVCP

Copyright (C) 2009-2020 T.Takasu (BSD-2-Clause). Python port for PyRTKLIB.
"""

import math
import struct

from pyrtklib.rtklib.rcv import fgetc, fread
from pyrtklib.rtklib.rcv.septentrio import oget, oset, raw_lockt, raw_lockt_set
from pyrtklib.rtklib.rcvraw import (
    decode_bds_d1,
    decode_bds_d2,
    decode_frame,
    decode_gal_inav,
    decode_glostr,
)
from pyrtklib.rtklib.rtkcmn import (
    adjgpsweek,
    code2idx,
    getbitu,
    gpst2time,
    rtk_crc24q,
    satno,
    satsys,
    setbitu,
    time2gpst,
    timediff,
    trace,
    traceb,
)
from pyrtklib.rtklib.rtklib_h import *  # pylint: disable=wildcard-import,unused-wildcard-import

STQSYNC1 = 0xA0
STQSYNC2 = 0xA1
ID_STQTIME = 0xDC
ID_STQRAW = 0xDD
ID_STQSVCH = 0xDE
ID_STQSTAT = 0xDF
ID_STQGPS = 0xE0
ID_STQGLO = 0xE1
ID_STQBDSD1 = 0xE2
ID_STQBDSD2 = 0xE3
ID_STQRAWX = 0xE5
ID_STQGENE = 0xE6
ID_STQGLOE = 0x5C
ID_STQACK = 0x83
ID_STQNACK = 0x84
ID_RESTART = 0x01
ID_CFGSERI = 0x05
ID_CFGFMT = 0x09
ID_CFGRATE = 0x12
ID_CFGBIN = 0x1E
ID_GETGLOEPH = 0x5B

_NF = NFREQ + NEXOBS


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


def _floor(x: float) -> float:
    return float(math.floor(x)) if math.isfinite(x) else x


def checksum(buff, len_: int) -> int:
    """
    Checksum.

    :param bytearray buff: data buffer
    :param int len_: length
    :return: checksum
    :rtype: int
    """
    cs = 0
    for i in range(4, len_ - 3):
        cs ^= buff[i]
    return cs


def adj_utcweek(time, utc):
    """
    Convert the 8-bit week of the UTC parameters to the full week.

    :param gtime_t time: time
    :param list utc: UTC parameters
    """
    if utc[3] >= 256.0:
        return
    _tow, week = time2gpst(time)
    utc[3] += week // 256 * 256
    if utc[3] < week - 128:
        utc[3] += 256.0
    elif utc[3] > week + 128:
        utc[3] -= 256.0


def sky_sys(gnssid: int) -> int:
    """
    GNSSId to system.

    :param int gnssid: GNSS identifier of the receiver protocol
    :return: satellite system (``SYS_???``, 0: unknown)
    :rtype: int
    """
    return {
        0: SYS_GPS,
        1: SYS_SBS,
        2: SYS_GLO,
        3: SYS_GAL,
        4: SYS_QZS,
        5: SYS_CMP,
        6: SYS_IRN,
    }.get(gnssid, 0)


def sky_sig(sys: int, signal_type: int) -> int:
    """
    SkyTraq signal type to observation code.

    :param int sys: satellite system (``SYS_???``)
    :param int signal_type: signal type of the receiver protocol
    :return: observation code (``CODE_???``)
    :rtype: int
    """
    if sys == SYS_GPS:
        return {1: CODE_L1X, 2: CODE_L2X, 4: CODE_L5X}.get(signal_type, CODE_L1C)
    if sys == SYS_SBS:
        return CODE_L1C
    if sys == SYS_GLO:
        return {2: CODE_L2C, 4: CODE_L3X}.get(signal_type, CODE_L1C)
    if sys == SYS_GAL:
        return {4: CODE_L5X, 5: CODE_L7X, 6: CODE_L6X}.get(signal_type, CODE_L1C)
    if sys == SYS_QZS:
        return {1: CODE_L1X, 2: CODE_L2X, 4: CODE_L5X, 6: CODE_L6X}.get(
            signal_type, CODE_L1C
        )
    if sys == SYS_CMP:
        return {1: CODE_L1X, 4: CODE_L5X, 5: CODE_L7I, 7: CODE_L6I}.get(
            signal_type, CODE_L2I
        )
    trace(2, "stq rawx gnss type error: type=%d\n" % sys)
    return CODE_NONE


def decode_stqtime(raw) -> int:
    """
    Decode skytraq measurement epoch (0xDC).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 4
    trace(4, "decode_stqtime: len=%d\n" % raw.len)
    raw.iod = U1(b, p + 1)
    week = adjgpsweek(U2(b, p + 2))
    tow = U4(b, p + 4) * 0.001
    raw.time = gpst2time(week, tow)
    if raw.outtype:
        raw.msgtype = "SKYTRAQ EPOCH (%4d): iod=%d week=%d tow=%.3f" % (
            raw.len,
            raw.iod,
            week,
            tow,
        )
    return 0


def _clear(d, start):
    for j in range(start, _NF):
        d.L[j] = d.P[j] = 0.0
        d.D[j] = d.SNR[j] = 0.0
        d.LLI[j] = 0
        d.code[j] = CODE_NONE


def decode_stqraw(raw) -> int:
    """
    Decode skytraq raw measurement (0xDD).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 4
    n = 0
    trace(4, "decode_stqraw: len=%d\n" % raw.len)
    if raw.outtype:
        raw.msgtype = "SKYTRAQ RAW   (%4d): nsat=%d" % (raw.len, U1(b, p + 2))
    iod = U1(b, p + 1)
    if iod != raw.iod:
        trace(2, "stq raw iod error: iod=%d %d\n" % (iod, raw.iod))
        return -1
    nsat = U1(b, p + 2)
    if raw.len < 8 + 23 * nsat:
        trace(2, "stq raw length error: len=%d nsat=%d\n" % (raw.len, nsat))
        return -1
    p += 3
    for _ in range(min(nsat, MAXOBS)):
        q = p
        p += 23
        prn = U1(b, q)
        if MINPRNGPS <= prn <= MAXPRNGPS:
            sys = SYS_GPS
        elif MINPRNGLO <= prn - 64 <= MAXPRNGLO:
            sys = SYS_GLO
            prn -= 64
        elif MINPRNQZS <= prn <= MAXPRNQZS:
            sys = SYS_QZS
        elif MINPRNCMP <= prn - 200 <= MAXPRNCMP:
            sys = SYS_CMP
            prn -= 200
        else:
            trace(2, "stq raw satellite number error: prn=%d\n" % prn)
            continue
        sat = satno(sys, prn)
        if not sat:
            trace(2, "stq raw satellite number error: sys=%d prn=%d\n" % (sys, prn))
            continue
        ind = U1(b, q + 22)
        pr1 = R8(b, q + 2) if ind & 1 else 0.0
        cp1 = R8(b, q + 10) if ind & 4 else 0.0
        cp1 -= _floor((cp1 + 1e9) / 2e9) * 2e9
        d = raw.obs.data[n]
        d.P[0] = pr1
        d.L[0] = cp1
        d.D[0] = R4(b, q + 18) if ind & 2 else 0.0
        d.SNR[0] = float(U1(b, q + 1))
        d.LLI[0] = 0
        d.code[0] = CODE_L2I if sys == SYS_CMP else CODE_L1C
        raw.lockt[sat - 1][0] = 1.0 if ind & 8 else 0.0
        if d.L[0] != 0.0:
            d.LLI[0] = int(raw.lockt[sat - 1][0]) & 0xFF
            raw.lockt[sat - 1][0] = 0.0
        if "-INVCP" in raw.opt:
            d.L[0] *= -1.0
        d.time = raw.time
        d.sat = sat
        _clear(d, 1)
        n += 1
    raw.obs.n = n
    return 1 if n > 0 else 0


def decode_stqrawx(raw) -> int:
    """
    Decode skytraq extended raw measurement data v.1 (0xE5).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 4
    n = 0
    trace(4, "decode_stqraw: len=%d\n" % raw.len)
    if raw.outtype:
        raw.msgtype = "SKYTRAQ RAWX  (%4d): nsat=%2d" % (raw.len, U1(b, p + 13))
    raw.iod = U1(b, p + 2)
    week = adjgpsweek(U2(b, p + 3))
    tow = U4(b, p + 5) * 0.001
    raw.time = gpst2time(week, tow)
    nsat = U1(b, p + 13)
    if raw.len < 19 + 31 * nsat:
        trace(2, "stq raw length error: len=%d nsat=%d\n" % (raw.len, nsat))
        return -1
    p += 14
    data = raw.obs.data
    for _ in range(min(nsat, MAXOBS)):
        q = p
        p += 31
        sys = sky_sys(U1(b, q) & 0xF)
        sig = sky_sig(sys, (U1(b, q) >> 4) & 0xF)
        idx = code2idx(sys, sig)
        prn = U1(b, q + 1)
        sat = satno(sys, prn)
        if not sat:
            trace(2, "stq raw satellite number error: sys=%d prn=%d\n" % (sys, prn))
            continue
        if sys == SYS_GLO:
            raw.nav.geph[prn - 1].frq = (U1(b, q + 2) & 0xF) - 7
        ind = U2(b, q + 27) & 0xFF  # (uint8_t)
        pr1 = R8(b, q + 4) if ind & 1 else 0.0
        cp1 = R8(b, q + 12) if ind & 4 else 0.0
        cp1 -= _floor((cp1 + 1e9) / 2e9) * 2e9
        j = 0
        while j < n:
            if data[j].sat == sat:
                break
            j += 1
        if j >= n:
            d = data[n]
            d.time = raw.time
            d.sat = sat
            d.rcv = 0
            _clear(d, 0)
            n += 1
        d = data[j]
        oset(d, "P", idx, pr1)
        oset(d, "L", idx, cp1)
        oset(d, "D", idx, R4(b, q + 20) if ind & 2 else 0.0)
        oset(d, "SNR", idx, float(U1(b, q + 3)))
        oset(d, "LLI", idx, 0)
        oset(d, "code", idx, sig)
        raw_lockt_set(raw, sat - 1, idx, 1.0 if ind & 8 else 0.0)
        if oget(d, "L", idx) != 0.0:
            oset(d, "LLI", idx, int(raw_lockt(raw, sat - 1, idx)) & 0xFF)
            raw_lockt_set(raw, sat - 1, idx, 0.0)
        if n < len(data):
            dn = data[n]
            if "-INVCP" in raw.opt:
                oset(dn, "L", idx, oget(dn, "L", idx) * -1.0)
            dn.time = raw.time
            dn.sat = sat
    raw.obs.n = n
    return 1 if n > 0 else 0


def decode_stqgene(raw) -> int:
    """
    Decode Galileo ephemeris (0xE6).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 4
    eph = eph_t()
    ion = [0.0] * 4
    utc = [0.0] * 8
    trace(4, "decode_stqgene: len=%d\n" % raw.len)
    if raw.len < 44:
        trace(2, "stq gene string length error: len=%d\n" % raw.len)
        return -1
    prn = U1(b, p + 3)
    sys = sky_sys(U1(b, p + 2) & 0xF)
    sat = satno(sys, prn)
    if not sat:
        trace(2, "stq raw satellite number error: sys=%d prn=%d\n" % (sys, prn))
        return 0
    if sys != SYS_GAL:
        trace(2, "stq sys not supported: sys=%d\n" % sys)
        return 0
    if raw.outtype:
        raw.msgtype = "SKYTRAQ GENE (%4d): prn=%2d" % (raw.len, prn)
    buff = bytearray(32)
    for i in range(8):
        setbitu(buff, 32 * i, 32, U4(b, p + 5 + 4 * i))
    part1 = getbitu(buff, 0, 1)
    page1 = getbitu(buff, 1, 1)
    part2 = getbitu(buff, 128, 1)
    page2 = getbitu(buff, 129, 1)
    if part1 != 0 or part2 != 1:
        trace(3, "ubx rxmsfrbx enav page even/odd error: sat=%d\n" % sat)
        return -1
    if page1 == 1 or page2 == 1:
        return 0
    crc_buff = bytearray(26)
    j = 4
    for i in range(15):
        setbitu(crc_buff, j, 8, getbitu(buff, i * 8, 8))
        j += 8
    j = 118
    for i in range(11):
        setbitu(crc_buff, j, 8, getbitu(buff, i * 8 + 128, 8))
        j += 8
    if rtk_crc24q(crc_buff, 25) != getbitu(buff, 128 + 82, 24):
        trace(2, "ubx rxmsfrbx enav crc error: sat=%d\n" % sat)
        return -1
    type_ = getbitu(buff, 2, 6)
    if type_ > 6:
        return 0
    sf = raw.subfrm[sat - 1]
    j = 2
    for i in range(14):
        sf[type_ * 16 + i] = getbitu(buff, j, 8)
        j += 8
    j = 130
    for i in range(14, 16):
        sf[type_ * 16 + i] = getbitu(buff, j, 8)
        j += 8
    if type_ != 5:
        return 0
    if not decode_gal_inav(sf, eph, ion, utc):
        return 0
    if eph.sat != sat:
        trace(2, "skytraq enav satellite error: sat=%d %d\n" % (sat, eph.sat))
        return -1
    eph.code |= 1 << 0
    adj_utcweek(raw.time, utc)
    raw.nav.ion_gal[0:4] = ion
    raw.nav.utc_gal[0:8] = utc
    if "-EPHALL" not in raw.opt:
        o = raw.nav.eph[sat - 1]
        if (
            eph.iode == o.iode
            and timediff(eph.toe, o.toe) == 0.0
            and timediff(eph.toc, o.toc) == 0.0
        ):
            return 0
    raw.nav.eph[sat - 1] = eph
    raw.ephsat = sat
    raw.ephset = 0
    return 2


def save_subfrm_gps(sat, raw) -> int:
    """
    Save gps/QZSS subframe.

    :param int sat: satellite number
    :param raw_t raw: receiver raw data control struct
    :return: subframe ID (0: error)
    :rtype: int
    """
    b = raw.buff
    p = 7
    trace(4, "save_subfrm_gps: sat=%2d\n" % sat)
    if b[p] != 0x8B:
        trace(2, "stq subframe preamble error: 0x%02X\n" % b[p])
        return 0
    id_ = (b[p + 5] >> 2) & 0x7
    if id_ < 1 or 5 < id_:
        trace(2, "stq subframe id error: id=%d\n" % id_)
        return 0
    raw.subfrm[sat - 1][(id_ - 1) * 30 : id_ * 30] = b[p : p + 30]
    return id_


def decode_ephem(sat, raw) -> int:
    """
    Decode ephemeris.

    :param int sat: satellite number
    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    eph = eph_t()
    trace(4, "decode_ephem: sat=%2d\n" % sat)
    sys = satsys(sat)[0]
    if not decode_frame(raw.subfrm[sat - 1], sys, eph, None, None, None):
        return 0
    if "-EPHALL" not in raw.opt:
        o = raw.nav.eph[sat - 1]
        if eph.iode == o.iode and eph.iodc == o.iodc:
            return 0
    eph.sat = sat
    raw.nav.eph[sat - 1] = eph
    raw.ephsat = sat
    raw.ephset = 0
    return 2


def decode_alm1(sat, raw) -> int:
    """
    Decode almanac and ion/UTC.

    :param int sat: satellite number
    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    sys = satsys(sat)[0]
    trace(4, "decode_alm1 : sat=%2d\n" % sat)
    if sys == SYS_GPS:
        decode_frame(
            raw.subfrm[sat - 1],
            sys,
            None,
            raw.nav.alm,
            raw.nav.ion_gps,
            raw.nav.utc_gps,
        )
        adj_utcweek(raw.time, raw.nav.utc_gps)
    elif sys == SYS_QZS:
        decode_frame(
            raw.subfrm[sat - 1],
            sys,
            None,
            raw.nav.alm,
            raw.nav.ion_qzs,
            raw.nav.utc_qzs,
        )
        adj_utcweek(raw.time, raw.nav.utc_qzs)
    return 9


def decode_alm2(sat, raw) -> int:
    """
    Decode almanac.

    :param int sat: satellite number
    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    sys = satsys(sat)[0]
    trace(4, "decode_alm2 : sat=%2d\n" % sat)
    if sys == SYS_GPS:
        decode_frame(raw.subfrm[sat - 1], sys, None, raw.nav.alm, None, None)
    elif sys == SYS_QZS:
        decode_frame(
            raw.subfrm[sat - 1],
            sys,
            None,
            raw.nav.alm,
            raw.nav.ion_qzs,
            raw.nav.utc_qzs,
        )
        adj_utcweek(raw.time, raw.nav.utc_qzs)
    return 0


def decode_stqgps(raw) -> int:
    """
    Decode gps/QZSS subframe (0xE0).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 4
    trace(4, "decode_stqgps: len=%d\n" % raw.len)
    if raw.len < 40:
        trace(2, "stq gps/qzss subframe length error: len=%d\n" % raw.len)
        return -1
    if raw.outtype:
        raw.msgtype = "SKYTRAQ GPSSF (%4d): prn=%2d id=%d" % (
            raw.len,
            U1(b, p + 1),
            (b[p + 8] >> 2) & 0x7,
        )
    prn = U1(b, p + 1)
    sat = satno(SYS_QZS if MINPRNQZS <= prn <= MAXPRNQZS else SYS_GPS, prn)
    if not sat:
        trace(2, "stq gps/qzss subframe satellite number error: prn=%d\n" % prn)
        return -1
    id_ = save_subfrm_gps(sat, raw)
    if id_ == 3:
        return decode_ephem(sat, raw)
    if id_ == 4:
        return decode_alm1(sat, raw)
    if id_ == 5:
        return decode_alm2(sat, raw)
    return 0


def decode_stqglo(raw) -> int:
    """
    Decode GLONASS string (0xE1).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 4
    geph = geph_t()
    trace(4, "decode_stqglo: len=%d\n" % raw.len)
    if raw.len < 19:
        trace(2, "stq glo string length error: len=%d\n" % raw.len)
        return -1
    if raw.outtype:
        raw.msgtype = "SKYTRAQ GLSTR (%4d): prn=%2d no=%d" % (
            raw.len,
            U1(b, p + 1) - 64,
            U1(b, p + 2),
        )
    prn = U1(b, p + 1) - 64
    sat = satno(SYS_GLO, prn)
    if not sat:
        trace(2, "stq glo string satellite number error: prn=%d\n" % prn)
        return -1
    m = U1(b, p + 2)
    if m < 1 or 4 < m:
        return 0
    sf = raw.subfrm[sat - 1]
    tmp = bytearray(sf[(m - 1) * 10 : (m - 1) * 10 + 11])
    setbitu(tmp, 1, 4, m)
    for i in range(9):
        setbitu(tmp, 5 + i * 8, 8, b[p + 3 + i])
    sf[(m - 1) * 10 : (m - 1) * 10 + 11] = tmp
    if m != 4:
        return 0
    geph.tof = raw.time
    if not decode_glostr(sf, geph, None) or geph.sat != sat:
        return 0
    if "-EPHALL" not in raw.opt:
        if geph.iode == raw.nav.geph[prn - 1].iode:
            return 0
    geph.frq = raw.nav.geph[prn - 1].frq
    raw.nav.geph[prn - 1] = geph
    raw.ephsat = sat
    raw.ephset = 0
    return 2


def decode_stqgloe(raw) -> int:
    """
    Decode GLONASS string (requested) (0x5C).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 4
    trace(4, "decode_stqgloe: len=%d\n" % raw.len)
    if raw.len < 50:
        trace(2, "stq glo string length error: len=%d\n" % raw.len)
        return -1
    prn = U1(b, p + 1)
    sat = satno(SYS_GLO, prn)
    if not sat:
        trace(2, "stq gloe string satellite number error: prn=%d\n" % prn)
        return -1
    raw.nav.geph[prn - 1].frq = I1(b, p + 2)
    return 0


def _bds_words(b, p, sf, base):
    j = 0
    word = (getbitu(b[p:], j, 26) << 4) & 0xFFFFFFFF
    j += 26
    tmp = bytearray(sf[base : base + 38])
    setbitu(tmp, 0, 30, word)
    for i in range(1, 10):
        word = (getbitu(b[p:], j, 22) << 8) & 0xFFFFFFFF
        j += 22
        setbitu(tmp, i * 30, 30, word)
    sf[base : base + 38] = tmp


def decode_stqbds(raw) -> int:
    """
    Decode BeiDou subframe (0xE2,0xE3).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 4
    eph = eph_t()
    trace(4, "decode_stqbds: len=%d\n" % raw.len)
    if raw.len < 38:
        trace(2, "stq bds subframe length error: len=%d\n" % raw.len)
        return -1
    if raw.outtype:
        raw.msgtype = "SKYTRAQ BDSSF (%4d): prn=%2d id=%d" % (
            raw.len,
            U1(b, p + 1) - 200,
            U1(b, p + 2),
        )
    prn = U1(b, p + 1) - 200
    sat = satno(SYS_CMP, prn)
    if not sat:
        trace(2, "stq bds subframe satellite number error: prn=%d\n" % prn)
        return -1
    id_ = U1(b, p + 2)
    if id_ < 1 or 5 < id_:
        trace(2, "stq bds subframe id error: prn=%2d\n" % prn)
        return -1
    sf = raw.subfrm[sat - 1]
    if prn > 5:
        _bds_words(b, p + 3, sf, (id_ - 1) * 38)
        if id_ != 3:
            return 0
        if not decode_bds_d1(sf, eph, None, None):
            return 0
    else:
        if id_ != 1:
            return 0
        pgn = getbitu(b[p + 3 :], 26 + 12, 4)
        if pgn < 1 or 10 < pgn:
            trace(
                2, "stq bds subframe page number error: prn=%2d pgn=%d\n" % (prn, pgn)
            )
            return -1
        _bds_words(b, p + 3, sf, (pgn - 1) * 38)
        if pgn != 10:
            return 0
        if not decode_bds_d2(sf, eph, None):
            return 0
    if "-EPHALL" not in raw.opt:
        if timediff(eph.toe, raw.nav.eph[sat - 1].toe) == 0.0:
            return 0
    eph.sat = sat
    raw.nav.eph[sat - 1] = eph
    raw.ephsat = sat
    raw.ephset = 0
    return 2


def decode_stqack(raw) -> int:
    """
    Decode ack to request msg (0x83).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    trace(4, "decode_stqack: len=%d\n" % raw.len)
    if raw.len < 9:
        trace(2, "stq ack length error: len=%d\n" % raw.len)
        return -1
    if raw.outtype:
        raw.msgtype = "SKYTRAQ ACK   (%4d): msg=0x%02X" % (raw.len, raw.buff[5])
    return 0


def decode_stqnack(raw) -> int:
    """
    Decode nack to request msg (0x84).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    trace(4, "decode_stqnack: len=%d\n" % raw.len)
    if raw.len < 9:
        trace(2, "stq nack length error: len=%d\n" % raw.len)
        return -1
    if raw.outtype:
        raw.msgtype = "SKYTRAQ NACK  (%4d): msg=0x%02X" % (raw.len, raw.buff[5])
    return 0


_DECODE = {
    ID_STQTIME: decode_stqtime,
    ID_STQRAW: decode_stqraw,
    ID_STQRAWX: decode_stqrawx,
    ID_STQGPS: decode_stqgps,
    ID_STQGLO: decode_stqglo,
    ID_STQGLOE: decode_stqgloe,
    ID_STQGENE: decode_stqgene,
    ID_STQBDSD1: decode_stqbds,
    ID_STQBDSD2: decode_stqbds,
    ID_STQACK: decode_stqack,
    ID_STQNACK: decode_stqnack,
}


def decode_stq(raw) -> int:
    """
    Decode skytraq message.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    type_ = b[4]
    p = raw.len - 3
    trace(3, "decode_stq: type=%02x len=%d\n" % (type_, raw.len))
    cs = checksum(b, raw.len)
    if cs != b[p] or b[p + 1] != 0x0D or b[p + 2] != 0x0A:
        trace(
            2,
            "stq checksum error: type=%02X cs=%02X tail=%02X%02X%02X\n"
            % (type_, cs, b[p], b[p + 1], b[p + 2]),
        )
        return -1
    if raw.outtype:
        raw.msgtype = "SKYTRAQ 0x%02X  (%4d):" % (type_, raw.len)
    fn = _DECODE.get(type_)
    return fn(raw) if fn else 0


def sync_stq(buff, data: int) -> bool:
    """
    Sync code.

    :param bytearray buff: data buffer
    :param int data: data byte (0-255)
    :return: True if the start of a message was found
    :rtype: bool
    """
    buff[0] = buff[1]
    buff[1] = data
    return buff[0] == STQSYNC1 and buff[1] == STQSYNC2


def input_stq(raw, data: int) -> int:
    """
    Input SkyTraq raw message from stream.

    :param raw_t raw: receiver raw data control struct
    :param int data: stream data (1 byte)
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    trace(5, "input_stq: data=%02x\n" % data)
    if raw.nbyte == 0:
        if not sync_stq(raw.buff, data):
            return 0
        raw.nbyte = 2
        return 0
    raw.buff[raw.nbyte] = data
    raw.nbyte += 1
    if raw.nbyte == 4:
        raw.len = U2(raw.buff, 2) + 7
        if raw.len > MAXRAWLEN:
            trace(2, "stq message length error: len=%d\n" % raw.len)
            raw.nbyte = 0
            return -1
    if raw.nbyte < 4 or raw.nbyte < raw.len:
        return 0
    raw.nbyte = 0
    return decode_stq(raw)


def input_stqf(raw, fp) -> int:
    """
    Input SkyTraq raw message from file (fp: rtcm.CFile).

    :param raw_t raw: receiver raw data control struct
    :param CFile fp: file pointer
    :return: status (-2: end of file, -1: error message, 0: no message, 1: observation
        data, 2: ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC
        parameters)
    :rtype: int
    """
    trace(4, "input_stqf:\n")
    if raw.nbyte == 0:
        i = 0
        while True:
            data = fgetc(fp)
            if data < 0:
                return -2
            if sync_stq(raw.buff, data):
                break
            if i >= 4096:
                return 0
            i += 1
    b = fread(fp, 2)
    if len(b) < 2:
        return -2
    raw.buff[2:4] = b
    raw.nbyte = 4
    raw.len = U2(raw.buff, 2) + 7
    if raw.len > MAXRAWLEN:
        trace(2, "stq message length error: len=%d\n" % raw.len)
        raw.nbyte = 0
        return -1
    n = raw.len - 4
    b = fread(fp, n)
    if len(b) < n:
        return -2
    raw.buff[4 : 4 + n] = b
    raw.nbyte = 0
    return decode_stq(raw)


def _atoi(s: str) -> int:
    """C atoi()"""
    s = s.lstrip(" \t\n\v\f\r")
    k = 0
    if k < len(s) and s[k] in "+-":
        k += 1
    while k < len(s) and s[k].isdigit() and s[k].isascii():
        k += 1
    try:
        return int(s[:k])
    except ValueError:
        return 0


_HZ = ("1Hz", "2Hz", "4Hz", "5Hz", "10Hz", "20Hz")


def gen_stq(msg: str) -> bytes:
    """
    Generate a SkyTraq binary message from a message string.

    :param str msg: message string
    :return: message bytes (b"" on error)
    :rtype: bytes
    """
    trace(4, "gen_stq: msg=%s\n" % msg)
    args = [a for a in msg.split(" ") if a][:32]
    narg = len(args)
    if narg < 1:
        return b""
    q = bytearray([STQSYNC1, STQSYNC2])

    def arg(i):
        return _atoi(args[i]) & 0xFF

    def rate(q):
        if narg > 2:
            if args[1] in _HZ:
                q.append(_HZ.index(args[1]))
            else:
                q.append(arg(1))
        else:
            q.append(0)

    if args[0] == "RESTART":
        q += bytes([0, 15, ID_RESTART])
        q.append(arg(1) if narg > 2 else 0)
        q += bytes(14)
    elif args[0] == "CFG-SERI":
        q += bytes([0, 4, ID_CFGSERI])
        for i in range(1, 4):
            q.append(arg(i) if narg > i + 1 else 0)
    elif args[0] == "CFG-FMT":
        q += bytes([0, 3, ID_CFGFMT])
        for i in range(1, 3):
            q.append(arg(i) if narg > i + 1 else 0)
    elif args[0] == "CFG-RATE":
        q += bytes([0, 8, ID_CFGRATE])
        rate(q)
        for i in range(2, 8):
            q.append(arg(i) if narg > i + 1 else 0)
    elif args[0] == "CFG-BIN":
        q += bytes([0, 9, ID_CFGBIN])
        rate(q)
        for i in range(2, 9):
            q.append(arg(i) if narg > i + 1 else 0)
    elif args[0] == "GET-GLOEPH":
        q += bytes([0, 2, ID_GETGLOEPH])
        q.append(arg(1) if narg >= 2 else 0)
    else:
        return b""
    n = len(q)
    q.append(checksum(q + bytes(3), n + 3))
    q += b"\r\n"
    trace(4, "gen_stq: buff=\n")
    traceb(4, q, n + 3)
    return bytes(q)
