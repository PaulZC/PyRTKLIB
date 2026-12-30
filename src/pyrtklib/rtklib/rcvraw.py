"""
rcvraw.py

Python port of rcvraw.c (rtklibexplorer RTKLIB 2.5.1): receiver raw data
functions - navigation message decoders shared by the receiver formats
(GPS/QZSS LNAV subframes, GLONASS strings, Galileo I/NAV and F/NAV, BeiDou
D1/D2, NavIC) and the raw data control struct with the input dispatchers.

Receiver-dependent decoders live in ``pyrtklib.rtklib.rcv`` (one module per
``rcv/*.c`` file) and are imported lazily by ``input_raw``/``input_rawf``.

Copyright (C) 2009-2020 T.Takasu, rtklibexplorer contributors (BSD-2-Clause).
Python port for PyRTKLIB.
"""

import importlib
import math

from pyrtklib.rtklib.rtkcmn import (
    adjgpsweek,
    bdt2gpst,
    bdt2time,
    getbits,
    getbitu,
    gpst2time,
    gpst2utc,
    gst2time,
    satno,
    time2gpst,
    timediff,
    trace,
    utc2gpst,
)
from pyrtklib.rtklib.rtklib_h import *  # pylint: disable=wildcard-import,unused-wildcard-import

P2_8 = 0.00390625
P2_15 = 3.051757812500000e-05
P2_28 = 3.725290298461914e-09
P2_34 = 5.820766091346740e-11
P2_41 = 4.547473508864641e-13
P2_46 = 1.421085471520200e-14
P2_51 = 4.440892098500626e-16
P2_59 = 1.734723475976810e-18
P2_66 = 1.355252715606881e-20
P2_68 = 3.388131789017201e-21
P2P11 = 2048.0
P2P12 = 4096.0
P2P14 = 16384.0
P2P15 = 32768.0
P2P16 = 65536.0


def i32(x: int) -> int:
    """
    Wrap an integer to a signed 32-bit integer.

    :param int x: input value
    :return: wrapped value
    :rtype: int
    """
    x &= 0xFFFFFFFF
    return x - 0x100000000 if x & 0x80000000 else x


def u32(x: int) -> int:
    """
    Wrap an integer to an unsigned 32-bit integer.

    :param int x: input value
    :return: wrapped value
    :rtype: int
    """
    return x & 0xFFFFFFFF


def getbitu2(buff, p1, l1, p2, l2) -> int:
    """
    Get two components of an unsigned bit field.

    :param bytes buff: data buffer
    :param int p1: start bit of the first component
    :param int l1: length of the first component (bits)
    :param int p2: start bit of the second component
    :param int l2: length of the second component (bits)
    :return: unsigned value
    :rtype: int
    """
    return u32((getbitu(buff, p1, l1) << l2) + getbitu(buff, p2, l2))


def getbits2(buff, p1, l1, p2, l2) -> int:
    """
    Get two components of a signed bit field.

    :param bytes buff: data buffer
    :param int p1: start bit of the first component
    :param int l1: length of the first component (bits)
    :param int p2: start bit of the second component
    :param int l2: length of the second component (bits)
    :return: signed value
    :rtype: int
    """
    if getbitu(buff, p1, 1):
        return i32((getbits(buff, p1, l1) << l2) + getbitu(buff, p2, l2))
    return i32(getbitu2(buff, p1, l1, p2, l2))


def getbitu3(buff, p1, l1, p2, l2, p3, l3) -> int:
    """
    Get three components of an unsigned bit field.

    :param bytearray buff: data buffer
    :param int p1: start bit of the first component
    :param int l1: length of the first component (bits)
    :param int p2: start bit of the second component
    :param int l2: length of the second component (bits)
    :param int p3: start bit of the third component
    :param int l3: length of the third component (bits)
    :return: unsigned value
    :rtype: int
    """
    return u32(
        (getbitu(buff, p1, l1) << (l2 + l3))
        + (getbitu(buff, p2, l2) << l3)
        + getbitu(buff, p3, l3)
    )


def getbits3(buff, p1, l1, p2, l2, p3, l3) -> int:
    """
    Get three components of a signed bit field.

    :param bytearray buff: data buffer
    :param int p1: start bit of the first component
    :param int l1: length of the first component (bits)
    :param int p2: start bit of the second component
    :param int l2: length of the second component (bits)
    :param int p3: start bit of the third component
    :param int l3: length of the third component (bits)
    :return: signed value
    :rtype: int
    """
    if getbitu(buff, p1, 1):
        return i32(
            (getbits(buff, p1, l1) << (l2 + l3))
            + (getbitu(buff, p2, l2) << l3)
            + getbitu(buff, p3, l3)
        )
    return i32(getbitu3(buff, p1, l1, p2, l2, p3, l3))


def merge_two_u(a: int, b: int, n: int) -> int:
    """
    Merge two components into an unsigned value.

    :param int a: upper component
    :param int b: lower component
    :param int n: number of bits of the lower component
    :return: unsigned value
    :rtype: int
    """
    return u32((a << n) + b)


def merge_two_s(a: int, b: int, n: int) -> int:
    """
    Merge two components into a signed value.

    :param int a: upper component
    :param int b: lower component
    :param int n: number of bits of the lower component
    :return: signed value
    :rtype: int
    """
    return i32((a << n) + b)


def getbitg(buff, pos: int, len_: int) -> float:
    """
    Get a sign-magnitude bit field.

    :param bytearray buff: data buffer
    :param int pos: bit position from the start of the data
    :param int len_: length
    :return: signed value
    :rtype: float
    """
    value = float(getbitu(buff, pos + 1, len_ - 1))
    return -value if getbitu(buff, pos, 1) else value


def _assign(dst, src):
    """*dst=*src for slot / dict based structs"""
    if hasattr(src, "__slots__"):
        for k in src.__slots__:
            setattr(dst, k, getattr(src, k))
    else:
        dst.__dict__.update(src.__dict__)


def _eph0():
    e = eph_t(0, 0, 0)
    return e


# NavIC/IRNSS -----------------------------------------------------------------
def decode_irn_eph(buff, eph) -> int:
    """
    Decode NavIC/IRNSS ephemeris.

    :param bytearray buff: data buffer
    :param eph_t eph: broadcast ephemeris
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_irn_eph:\n")
    e = _eph0()
    i = 8  # subframe 1
    tow1 = getbitu(buff, i, 17) * 12.0
    i += 17 + 2
    id1 = getbitu(buff, i, 2)
    i += 2 + 1
    week = getbitu(buff, i, 10)
    i += 10
    e.f0 = getbits(buff, i, 22) * P2_31
    i += 22
    e.f1 = getbits(buff, i, 16) * P2_43
    i += 16
    e.f2 = getbits(buff, i, 8) * P2_55
    i += 8
    e.sva = getbitu(buff, i, 4)
    i += 4
    toc = getbitu(buff, i, 16) * 16.0
    i += 16
    e.tgd[0] = getbits(buff, i, 8) * P2_31
    i += 8
    e.deln = getbits(buff, i, 22) * P2_41 * SC2RAD
    i += 22
    e.iode = getbitu(buff, i, 8)
    i += 8 + 10
    e.svh = getbitu(buff, i, 2)
    i += 2
    e.cuc = getbits(buff, i, 15) * P2_28
    i += 15
    e.cus = getbits(buff, i, 15) * P2_28
    i += 15
    e.cic = getbits(buff, i, 15) * P2_28
    i += 15
    e.cis = getbits(buff, i, 15) * P2_28
    i += 15
    e.crc = getbits(buff, i, 15) * 0.0625
    i += 15
    e.crs = getbits(buff, i, 15) * 0.0625
    i += 15
    e.idot = getbits(buff, i, 14) * P2_43 * SC2RAD

    i = 8 * 37 + 8  # subframe 2
    tow2 = getbitu(buff, i, 17) * 12.0
    i += 17 + 2
    id2 = getbitu(buff, i, 2)
    i += 2 + 1
    e.M0 = getbits(buff, i, 32) * P2_31 * SC2RAD
    i += 32
    e.toes = getbitu(buff, i, 16) * 16.0
    i += 16
    e.e = getbitu(buff, i, 32) * P2_33
    i += 32
    sqrtA = getbitu(buff, i, 32) * P2_19
    i += 32
    e.OMG0 = getbits(buff, i, 32) * P2_31 * SC2RAD
    i += 32
    e.omg = getbits(buff, i, 32) * P2_31 * SC2RAD
    i += 32
    e.OMGd = getbits(buff, i, 22) * P2_41 * SC2RAD
    i += 22
    e.i0 = getbits(buff, i, 32) * P2_31 * SC2RAD

    if id1 != 0 or id2 != 1 or tow1 + 12.0 != tow2 or toc != e.toes:
        return 0
    e.A = sqrtA * sqrtA
    e.iodc = e.iode
    week = adjgpsweek(week)
    e.week = week
    e.toe = gpst2time(e.week, e.toes)
    e.toc = e.toe.copy()
    if tow1 < e.toes - 302400.0:
        week += 1
    elif tow1 > e.toes + 302400.0:
        week -= 1
    e.ttr = gpst2time(week, tow1)
    _assign(eph, e)
    return 1


def decode_irn_ion(buff, ion) -> int:
    """
    Decode NavIC/IRNSS iono parameters.

    :param bytearray buff: data buffer
    :param list ion: ionosphere parameters
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_irn_ion:\n")
    id3 = getbitu(buff, 8 * 37 * 2 + 30, 6)
    id4 = getbitu(buff, 8 * 37 * 3 + 30, 6)
    if id3 == 11:
        i = 8 * 37 * 2 + 174
    elif id4 == 11:
        i = 8 * 37 * 3 + 174
    else:
        return 0
    sc = (P2_30, P2_27, P2_24, P2_24, P2P11, P2P14, P2P16, P2P16)
    for k in range(8):
        ion[k] = getbits(buff, i, 8) * sc[k]
        i += 8
    return 1


def decode_irn_utc(buff, utc) -> int:
    """
    Decode NavIC/IRNSS UTC parameters.

    :param bytearray buff: data buffer
    :param list utc: UTC parameters
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_irn_utc:\n")
    id3 = getbitu(buff, 8 * 37 * 2 + 30, 6)
    id4 = getbitu(buff, 8 * 37 * 3 + 30, 6)
    if id3 in (9, 26):
        i = 8 * 37 * 2 + 36
    elif id4 in (9, 26):
        i = 8 * 37 * 3 + 36
    else:
        return 0
    utc[0] = getbits(buff, i, 16) * P2_35
    i += 16  # A0
    utc[1] = getbits(buff, i, 13) * P2_51
    i += 13  # A1
    utc[8] = getbits(buff, i, 7) * P2_68
    i += 7  # A2
    utc[4] = float(getbits(buff, i, 8))
    i += 8  # dt_LS
    utc[2] = getbitu(buff, i, 16) * 16.0
    i += 16  # tot
    utc[3] = float(getbitu(buff, i, 10))
    i += 10  # WNt
    utc[5] = float(getbitu(buff, i, 10))
    i += 10  # WN_LSF
    utc[6] = float(getbitu(buff, i, 4))
    i += 4  # DN
    utc[7] = float(getbits(buff, i, 8))  # dt_LSF
    return 1


def decode_irn_nav(buff, eph, ion, utc) -> int:
    """
    Decode NavIC/IRNSS navigation data (eph/ion/UTC: None = not output).

    :param bytearray buff: subframe data (CRC checked), 37 bytes for each of the
        subframes 1-4
    :param eph: NavIC/IRNSS ephemeris (None: not output)
    :type eph: eph_t or None
    :param ion: NavIC/IRNSS iono parameters (None: not output)
    :type ion: list or None
    :param utc: NavIC/IRNSS UTC parameters (None: not output)
    :type utc: list or None
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_irn_nav:\n")
    if eph is not None and not decode_irn_eph(buff, eph):
        return 0
    if ion is not None and not decode_irn_ion(buff, ion):
        return 0
    if utc is not None and not decode_irn_utc(buff, utc):
        return 0
    return 1


# Galileo ---------------------------------------------------------------------
def decode_gal_inav_eph(buff, eph) -> int:
    """
    Decode Galileo I/NAV ephemeris.

    :param bytearray buff: data buffer
    :param eph_t eph: broadcast ephemeris
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_gal_inav_eph:\n")
    e = _eph0()
    type_ = [0] * 6
    iod_nav = [0] * 4
    i = 128  # word type 1
    type_[0] = getbitu(buff, i, 6)
    i += 6
    iod_nav[0] = getbitu(buff, i, 10)
    i += 10
    e.toes = getbitu(buff, i, 14) * 60.0
    i += 14
    e.M0 = getbits(buff, i, 32) * P2_31 * SC2RAD
    i += 32
    e.e = getbitu(buff, i, 32) * P2_33
    i += 32
    sqrtA = getbitu(buff, i, 32) * P2_19

    i = 128 * 2  # word type 2
    type_[1] = getbitu(buff, i, 6)
    i += 6
    iod_nav[1] = getbitu(buff, i, 10)
    i += 10
    e.OMG0 = getbits(buff, i, 32) * P2_31 * SC2RAD
    i += 32
    e.i0 = getbits(buff, i, 32) * P2_31 * SC2RAD
    i += 32
    e.omg = getbits(buff, i, 32) * P2_31 * SC2RAD
    i += 32
    e.idot = getbits(buff, i, 14) * P2_43 * SC2RAD

    i = 128 * 3  # word type 3
    type_[2] = getbitu(buff, i, 6)
    i += 6
    iod_nav[2] = getbitu(buff, i, 10)
    i += 10
    e.OMGd = getbits(buff, i, 24) * P2_43 * SC2RAD
    i += 24
    e.deln = getbits(buff, i, 16) * P2_43 * SC2RAD
    i += 16
    e.cuc = getbits(buff, i, 16) * P2_29
    i += 16
    e.cus = getbits(buff, i, 16) * P2_29
    i += 16
    e.crc = getbits(buff, i, 16) * P2_5
    i += 16
    e.crs = getbits(buff, i, 16) * P2_5
    i += 16
    e.sva = getbitu(buff, i, 8)

    i = 128 * 4  # word type 4
    type_[3] = getbitu(buff, i, 6)
    i += 6
    iod_nav[3] = getbitu(buff, i, 10)
    i += 10
    svid = getbitu(buff, i, 6)
    i += 6
    e.cic = getbits(buff, i, 16) * P2_29
    i += 16
    e.cis = getbits(buff, i, 16) * P2_29
    i += 16
    toc = getbitu(buff, i, 14) * 60.0
    i += 14
    e.f0 = getbits(buff, i, 31) * P2_34
    i += 31
    e.f1 = getbits(buff, i, 21) * P2_46
    i += 21
    e.f2 = getbits(buff, i, 6) * P2_59

    i = 128 * 5  # word type 5
    type_[4] = getbitu(buff, i, 6)
    i += 6 + 11 + 11 + 14 + 5
    e.tgd[0] = getbits(buff, i, 10) * P2_32
    i += 10  # BGD E5a/E1
    e.tgd[1] = getbits(buff, i, 10) * P2_32
    i += 10  # BGD E5b/E1
    e5b_hs = getbitu(buff, i, 2)
    i += 2
    e1b_hs = getbitu(buff, i, 2)
    i += 2
    e5b_dvs = getbitu(buff, i, 1)
    i += 1
    e1b_dvs = getbitu(buff, i, 1)
    i += 1
    week = getbitu(buff, i, 12)
    i += 12  # gst-week
    tow = getbitu(buff, i, 20)

    if type_[:5] != [1, 2, 3, 4, 5]:
        trace(3, "decode_gal_inav error: type=%d %d %d %d %d\n" % tuple(type_[:5]))
        return 0
    if iod_nav[0] != iod_nav[1] or iod_nav[0] != iod_nav[2] or iod_nav[0] != iod_nav[3]:
        trace(3, "decode_gal_inav error: iod_nav=%d %d %d %d\n" % tuple(iod_nav))
        return 0
    e.sat = satno(SYS_GAL, svid)
    if not e.sat:
        trace(2, "decode_gal_inav svid error: svid=%d\n" % svid)
        return 0
    e.A = sqrtA * sqrtA
    e.iode = e.iodc = iod_nav[0]
    e.svh = (e5b_hs << 7) | (e5b_dvs << 6) | (e1b_hs << 1) | e1b_dvs
    e.ttr = gst2time(week, tow)
    tt = timediff(gst2time(week, e.toes), e.ttr)
    if tt > 302400.0:
        week -= 1  # week consistent with toe
    elif tt < -302400.0:
        week += 1
    e.toe = gst2time(week, e.toes)
    e.toc = gst2time(week, toc)
    e.week = week + 1024  # gal-week = gst-week + 1024
    e.code = 1 << 9  # I/NAV: af0-2,Toc,SISA for E5b-E1
    _assign(eph, e)
    return 1


def _gal_ion(buff, i, ion):
    ion[0] = getbitu(buff, i, 11) * 0.25
    i += 11
    ion[1] = getbits(buff, i, 11) * P2_8
    i += 11
    ion[2] = getbits(buff, i, 14) * P2_15
    i += 14
    ion[3] = float(getbitu(buff, i, 5))


def _gal_utc(buff, i, utc):
    utc[0] = getbits(buff, i, 32) * P2_30
    i += 32  # A0
    utc[1] = getbits(buff, i, 24) * P2_50
    i += 24  # A1
    utc[4] = float(getbits(buff, i, 8))
    i += 8  # dt_LS
    utc[2] = getbitu(buff, i, 8) * 3600.0
    i += 8  # tot
    utc[3] = float(getbitu(buff, i, 8))
    i += 8  # WNt
    utc[5] = float(getbitu(buff, i, 8))
    i += 8  # WN_LSF
    utc[6] = float(getbitu(buff, i, 3))
    i += 3  # DN
    utc[7] = float(getbits(buff, i, 8))  # dt_LSF


def decode_gal_inav_ion(buff, ion) -> int:
    """
    Decode Galileo I/NAV iono parameters.

    :param bytearray buff: data buffer
    :param list ion: ionosphere parameters
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_gal_inav_ion:\n")
    i = 128 * 5
    if getbitu(buff, i, 6) != 5:
        return 0
    _gal_ion(buff, i + 6, ion)
    return 1


def decode_gal_inav_utc(buff, utc) -> int:
    """
    Decode Galileo I/NAV UTC parameters.

    :param bytearray buff: data buffer
    :param list utc: UTC parameters
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_gal_inav_utc:\n")
    i = 128 * 6
    if getbitu(buff, i, 6) != 6:
        return 0
    _gal_utc(buff, i + 6, utc)
    return 1


def decode_gal_inav(buff, eph, ion, utc) -> int:
    """
    Decode Galileo I/NAV navigation data.

    :param bytearray buff: I/NAV data (CRC checked), 16 bytes for each of the word types
        0-6
    :param eph_t eph: Galileo I/NAV ephemeris (None: not output)
    :param list ion: Galileo I/NAV iono parameters (None: not output)
    :param list utc: Galileo I/NAV UTC parameters (None: not output)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_gal_inav:\n")
    if eph is not None and not decode_gal_inav_eph(buff, eph):
        return 0
    if ion is not None and not decode_gal_inav_ion(buff, ion):
        return 0
    if utc is not None and not decode_gal_inav_utc(buff, utc):
        return 0
    return 1


def decode_gal_fnav_eph(buff, eph) -> int:
    """
    Decode Galileo F/NAV ephemeris.

    :param bytes buff: data buffer
    :param eph_t eph: broadcast ephemeris
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_gal_fnav_eph:\n")
    e = _eph0()
    tow = [0.0] * 4
    week = [0] * 3
    type_ = [0] * 4
    iod_nav = [0] * 4
    i = 0  # page type 1
    type_[0] = getbitu(buff, i, 6)
    i += 6
    svid = getbitu(buff, i, 6)
    i += 6
    iod_nav[0] = getbitu(buff, i, 10)
    i += 10
    toc = getbitu(buff, i, 14) * 60.0
    i += 14
    e.f0 = getbits(buff, i, 31) * P2_34
    i += 31
    e.f1 = getbits(buff, i, 21) * P2_46
    i += 21
    e.f2 = getbits(buff, i, 6) * P2_59
    i += 6
    e.sva = getbitu(buff, i, 8)
    i += 8 + 11 + 11 + 14 + 5
    e.tgd[0] = getbits(buff, i, 10) * P2_32
    i += 10  # BGD E5a/E1
    e5a_hs = getbitu(buff, i, 2)
    i += 2
    week[0] = getbitu(buff, i, 12)
    i += 12  # gst-week
    tow[0] = getbitu(buff, i, 20)
    i += 20
    e5a_dvs = getbitu(buff, i, 1)

    i = 31 * 8  # page type 2
    type_[1] = getbitu(buff, i, 6)
    i += 6
    iod_nav[1] = getbitu(buff, i, 10)
    i += 10
    e.M0 = getbits(buff, i, 32) * P2_31 * SC2RAD
    i += 32
    e.OMGd = getbits(buff, i, 24) * P2_43 * SC2RAD
    i += 24
    e.e = getbitu(buff, i, 32) * P2_33
    i += 32
    sqrtA = getbitu(buff, i, 32) * P2_19
    i += 32
    e.OMG0 = getbits(buff, i, 32) * P2_31 * SC2RAD
    i += 32
    e.idot = getbits(buff, i, 14) * P2_43 * SC2RAD
    i += 14
    week[1] = getbitu(buff, i, 12)
    i += 12
    tow[1] = getbitu(buff, i, 20)

    i = 62 * 8  # page type 3
    type_[2] = getbitu(buff, i, 6)
    i += 6
    iod_nav[2] = getbitu(buff, i, 10)
    i += 10
    e.i0 = getbits(buff, i, 32) * P2_31 * SC2RAD
    i += 32
    e.omg = getbits(buff, i, 32) * P2_31 * SC2RAD
    i += 32
    e.deln = getbits(buff, i, 16) * P2_43 * SC2RAD
    i += 16
    e.cuc = getbits(buff, i, 16) * P2_29
    i += 16
    e.cus = getbits(buff, i, 16) * P2_29
    i += 16
    e.crc = getbits(buff, i, 16) * P2_5
    i += 16
    e.crs = getbits(buff, i, 16) * P2_5
    i += 16
    e.toes = getbitu(buff, i, 14) * 60.0
    i += 14
    week[2] = getbitu(buff, i, 12)
    i += 12
    tow[2] = getbitu(buff, i, 20)

    i = 93 * 8  # page type 4
    type_[3] = getbitu(buff, i, 6)
    i += 6
    iod_nav[3] = getbitu(buff, i, 10)
    i += 10
    e.cic = getbits(buff, i, 16) * P2_29
    i += 16
    e.cis = getbits(buff, i, 16) * P2_29

    if type_ != [1, 2, 3, 4]:
        trace(3, "decode_gal_fnav error: svid=%d type=%d %d %d %d\n" % (svid, *type_))
        return 0
    if iod_nav[0] != iod_nav[1] or iod_nav[0] != iod_nav[2] or iod_nav[0] != iod_nav[3]:
        trace(
            3, "decode_gal_fnav error: svid=%d iod_nav=%d %d %d %d\n" % (svid, *iod_nav)
        )
        return 0
    e.sat = satno(SYS_GAL, svid)
    if not e.sat:
        trace(2, "decode_gal_fnav svid error: svid=%d\n" % svid)
        return 0
    e.A = sqrtA * sqrtA
    e.tgd[1] = 0.0  # BGD E5b/E1
    e.iode = e.iodc = iod_nav[0]
    e.svh = (e5a_hs << 4) | (e5a_dvs << 3)
    e.ttr = gst2time(week[0], tow[0])
    tt = timediff(gst2time(week[0], e.toes), e.ttr)
    if tt > 302400.0:
        week[0] -= 1
    elif tt < -302400.0:
        week[0] += 1
    e.toe = gst2time(week[0], e.toes)
    e.toc = gst2time(week[0], toc)
    e.week = week[0] + 1024
    e.code = 1 << 8  # F/NAV: af0-af2,Toc,SISA for E5a,E1
    _assign(eph, e)
    return 1


def decode_gal_fnav_ion(buff, ion) -> int:
    """
    Decode Galileo F/NAV iono parameters.

    :param bytes buff: data buffer
    :param list ion: ionosphere parameters
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_gal_fnav_ion:\n")
    if getbitu(buff, 0, 6) != 1:
        return 0
    _gal_ion(buff, 6 + 6 + 10 + 14 + 31 + 21 + 6 + 8, ion)
    return 1


def decode_gal_fnav_utc(buff, utc) -> int:
    """
    Decode Galileo F/NAV UTC parameters.

    :param bytes buff: data buffer
    :param list utc: UTC parameters
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_gal_fnav_utc:\n")
    i = 93 * 8
    if getbitu(buff, i, 6) != 4:
        return 0
    _gal_utc(buff, i + 6 + 10 + 16 + 16, utc)
    return 1


def decode_gal_fnav(buff, eph, ion, utc) -> int:
    """
    Decode Galileo F/NAV navigation data.

    :param bytes buff: F/NAV data (CRC checked), 31 bytes for each of the page types 1-6
    :param eph_t eph: Galileo F/NAV ephemeris (None: not output)
    :param list ion: Galileo F/NAV iono parameters (None: not output)
    :param list utc: Galileo F/NAV UTC parameters (None: not output)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_gal_fnav:\n")
    if eph is not None and not decode_gal_fnav_eph(buff, eph):
        return 0
    if ion is not None and not decode_gal_fnav_ion(buff, ion):
        return 0
    if utc is not None and not decode_gal_fnav_utc(buff, utc):
        return 0
    return 1


# BeiDou ----------------------------------------------------------------------
def _bds_finish(e, toc_bds, sow1, flag):
    e.iode = int(toc_bds / 720.0) % 240  # per BeiDou ICD
    e.ttr = bdt2gpst(bdt2time(e.week, sow1))  # bdt -> gpst
    if e.toes > sow1 + 302400.0:
        e.week += 1
    elif e.toes < sow1 - 302400.0:
        e.week -= 1
    e.toe = bdt2gpst(bdt2time(e.week, e.toes))
    e.toc = bdt2gpst(bdt2time(e.week, toc_bds))
    e.code = 0  # data source = unknown
    e.flag = flag  # nav type


def decode_bds_d1_eph(buff, eph) -> int:
    """
    Decode BDS D1 ephemeris.

    :param bytearray buff: data buffer
    :param eph_t eph: broadcast ephemeris
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    e = _eph0()
    i = 0  # subframe 1
    frn1 = getbitu(buff, i + 15, 3)
    sow1 = getbitu2(buff, i + 18, 8, i + 30, 12)
    e.svh = getbitu(buff, i + 42, 1)  # SatH1
    e.iodc = getbitu(buff, i + 43, 5)  # AODC
    e.sva = getbitu(buff, i + 48, 4)
    e.week = getbitu(buff, i + 60, 13)  # week in BDT
    toc_bds = getbitu2(buff, i + 73, 9, i + 90, 8) * 8.0
    e.tgd[0] = getbits(buff, i + 98, 10) * 0.1 * 1e-9
    e.tgd[1] = getbits2(buff, i + 108, 4, i + 120, 6) * 0.1 * 1e-9
    e.f2 = getbits(buff, i + 214, 11) * P2_66
    e.f0 = getbits2(buff, i + 225, 7, i + 240, 17) * P2_33
    e.f1 = getbits2(buff, i + 257, 5, i + 270, 17) * P2_50

    i = 8 * 38  # subframe 2
    frn2 = getbitu(buff, i + 15, 3)
    sow2 = getbitu2(buff, i + 18, 8, i + 30, 12)
    e.deln = getbits2(buff, i + 42, 10, i + 60, 6) * P2_43 * SC2RAD
    e.cuc = getbits2(buff, i + 66, 16, i + 90, 2) * P2_31
    e.M0 = getbits2(buff, i + 92, 20, i + 120, 12) * P2_31 * SC2RAD
    e.e = getbitu2(buff, i + 132, 10, i + 150, 22) * P2_33
    e.cus = getbits(buff, i + 180, 18) * P2_31
    e.crc = getbits2(buff, i + 198, 4, i + 210, 14) * P2_6
    e.crs = getbits2(buff, i + 224, 8, i + 240, 10) * P2_6
    sqrtA = getbitu2(buff, i + 250, 12, i + 270, 20) * P2_19
    toe1 = getbitu(buff, i + 290, 2)  # TOE 2-MSB
    e.A = sqrtA * sqrtA

    i = 8 * 38 * 2  # subframe 3
    frn3 = getbitu(buff, i + 15, 3)
    sow3 = getbitu2(buff, i + 18, 8, i + 30, 12)
    toe2 = getbitu2(buff, i + 42, 10, i + 60, 5)  # TOE 5-LSB
    e.i0 = getbits2(buff, i + 65, 17, i + 90, 15) * P2_31 * SC2RAD
    e.cic = getbits2(buff, i + 105, 7, i + 120, 11) * P2_31
    e.OMGd = getbits2(buff, i + 131, 11, i + 150, 13) * P2_43 * SC2RAD
    e.cis = getbits2(buff, i + 163, 9, i + 180, 9) * P2_31
    e.idot = getbits2(buff, i + 189, 13, i + 210, 1) * P2_43 * SC2RAD
    e.OMG0 = getbits2(buff, i + 211, 21, i + 240, 11) * P2_31 * SC2RAD
    e.omg = getbits2(buff, i + 251, 11, i + 270, 21) * P2_31 * SC2RAD
    e.toes = merge_two_u(toe1, toe2, 15) * 8.0

    if frn1 != 1 or frn2 != 2 or frn3 != 3:
        trace(3, "decode_bds_d1_eph error: frn=%d %d %d\n" % (frn1, frn2, frn3))
        return 0
    if sow2 != u32(sow1 + 6) or sow3 != u32(sow2 + 6):
        trace(3, "decode_bds_d1_eph error: sow=%d %d %d\n" % (sow1, sow2, sow3))
        return 0
    if toc_bds != e.toes:
        trace(3, "decode_bds_d1_eph error: toe=%.0f toc=%.0f\n" % (e.toes, toc_bds))
        return 0
    _bds_finish(e, toc_bds, sow1, 1)  # nav type = IGSO/MEO
    _assign(eph, e)
    return 1


def decode_bds_d1_ion(buff, ion) -> int:
    """
    Decode BDS D1 iono parameters.

    :param bytearray buff: data buffer
    :param list ion: ionosphere parameters
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_bds_d1_ion:\n")
    i = 0
    if getbitu(buff, i + 15, 3) != 1:
        return 0
    ion[0] = getbits(buff, i + 126, 8) * P2_30
    ion[1] = getbits(buff, i + 134, 8) * P2_27
    ion[2] = getbits(buff, i + 150, 8) * P2_24
    ion[3] = getbits(buff, i + 158, 8) * P2_24
    ion[4] = getbits2(buff, i + 166, 6, i + 180, 2) * P2P11
    ion[5] = getbits(buff, i + 182, 8) * P2P14
    ion[6] = getbits(buff, i + 190, 8) * P2P16
    ion[7] = getbits2(buff, i + 198, 4, i + 210, 4) * P2P16
    return 1


def _bds_utc(buff, i, utc, sow_signed, wn_pos):
    utc[4] = float(getbits2(buff, i + 50, 2, i + 60, 6))  # dt_LS
    utc[7] = float(getbits(buff, i + 66, 8))  # dt_LSF
    utc[5] = float(getbitu(buff, i + 74, 8))  # WN_LSF
    utc[0] = getbits2(buff, i + 90, 22, i + 120, 10) * P2_30  # A0
    utc[1] = getbits2(buff, i + 130, 12, i + 150, 12) * P2_50  # A1
    utc[6] = float(getbitu(buff, i + 162, 8))  # DN
    if sow_signed:
        utc[2] = float(getbits2(buff, i + 18, 8, i + 30, 12))  # SOW
    else:
        utc[2] = float(getbitu2(buff, i + 18, 8, i + 30, 12))  # SOW
    utc[3] = float(getbitu(buff, wn_pos, 13))  # WN


def decode_bds_d1_utc(buff, utc) -> int:
    """
    Decode BDS D1 UTC parameters.

    :param bytearray buff: data buffer
    :param list utc: UTC parameters
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_bds_d1_utc:\n")
    i = 8 * 38 * 4  # subframe 5
    if getbitu(buff, 15, 3) != 1:
        return 0
    if getbitu(buff, i + 15, 3) != 5 or getbitu(buff, i + 43, 7) != 10:
        return 0
    _bds_utc(buff, i, utc, False, 60)
    return 1


def decode_bds_d1(buff, eph, ion, utc) -> int:
    """
    Decode BDS D1 navigation data (IGSO/MEO).

    :param bytearray buff: subframe data (parity checked), 38 bytes for each of the
        subframes 1-5
    :param eph: BDS D1 ephemeris (None: not output)
    :type eph: eph_t or None
    :param ion: BDS D1 iono parameters (None: not output)
    :type ion: list or None
    :param utc: BDS D1 UTC parameters (None: not output)
    :type utc: list or None
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_bds_d1:\n")
    if eph is not None and not decode_bds_d1_eph(buff, eph):
        return 0
    if ion is not None and not decode_bds_d1_ion(buff, ion):
        return 0
    if utc is not None and not decode_bds_d1_utc(buff, utc):
        return 0
    return 1


def decode_bds_d2_eph(buff, eph) -> int:
    """
    Decode BDS D2 ephemeris.

    :param bytearray buff: data buffer
    :param eph_t eph: broadcast ephemeris
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_bds_d1_eph:\n")
    e = _eph0()
    i = 0  # page 1
    pgn1 = getbitu(buff, i + 42, 4)
    sow1 = getbitu2(buff, i + 18, 8, i + 30, 12)
    e.svh = getbitu(buff, i + 46, 1)  # SatH1
    e.iodc = getbitu(buff, i + 47, 5)  # AODC
    e.sva = getbitu(buff, i + 60, 4)
    e.week = getbitu(buff, i + 64, 13)  # week in BDT
    toc_bds = getbitu2(buff, i + 77, 5, i + 90, 12) * 8.0
    e.tgd[0] = getbits(buff, i + 102, 10) * 0.1 * 1e-9
    e.tgd[1] = getbits(buff, i + 120, 10) * 0.1 * 1e-9

    i = 8 * 38 * 2  # page 3
    pgn3 = getbitu(buff, i + 42, 4)
    sow3 = getbitu2(buff, i + 18, 8, i + 30, 12)
    e.f0 = getbits2(buff, i + 100, 12, i + 120, 12) * P2_33
    f1p3 = getbits(buff, i + 132, 4)

    i = 8 * 38 * 3  # page 4
    pgn4 = getbitu(buff, i + 42, 4)
    sow4 = getbitu2(buff, i + 18, 8, i + 30, 12)
    f1p4 = getbitu2(buff, i + 46, 6, i + 60, 12)
    e.f2 = getbits2(buff, i + 72, 10, i + 90, 1) * P2_66
    e.deln = getbits(buff, i + 96, 16) * P2_43 * SC2RAD
    cucp4 = getbits(buff, i + 120, 14)

    i = 8 * 38 * 4  # page 5
    pgn5 = getbitu(buff, i + 42, 4)
    sow5 = getbitu2(buff, i + 18, 8, i + 30, 12)
    cucp5 = getbitu(buff, i + 46, 4)
    e.M0 = getbits3(buff, i + 50, 2, i + 60, 22, i + 90, 8) * P2_31 * SC2RAD
    e.cus = getbits2(buff, i + 98, 14, i + 120, 4) * P2_31
    ep5 = getbits(buff, i + 124, 10)

    i = 8 * 38 * 5  # page 6
    pgn6 = getbitu(buff, i + 42, 4)
    sow6 = getbitu2(buff, i + 18, 8, i + 30, 12)
    ep6 = getbitu2(buff, i + 46, 6, i + 60, 16)
    sqrtA = getbitu3(buff, i + 76, 6, i + 90, 22, i + 120, 4) * P2_19
    cicp6 = getbits(buff, i + 124, 10)
    e.A = sqrtA * sqrtA

    i = 8 * 38 * 6  # page 7
    pgn7 = getbitu(buff, i + 42, 4)
    sow7 = getbitu2(buff, i + 18, 8, i + 30, 12)
    cicp7 = getbitu2(buff, i + 46, 6, i + 60, 2)
    e.cis = getbits(buff, i + 62, 18) * P2_31
    e.toes = getbitu2(buff, i + 80, 2, i + 90, 15) * 8.0
    i0p7 = getbits2(buff, i + 105, 7, i + 120, 14)

    i = 8 * 38 * 7  # page 8
    pgn8 = getbitu(buff, i + 42, 4)
    sow8 = getbitu2(buff, i + 18, 8, i + 30, 12)
    i0p8 = getbitu2(buff, i + 46, 6, i + 60, 5)
    e.crc = getbits2(buff, i + 65, 17, i + 90, 1) * P2_6
    e.crs = getbits(buff, i + 91, 18) * P2_6
    OMGdp8 = getbits2(buff, i + 109, 3, i + 120, 16)

    i = 8 * 38 * 8  # page 9
    pgn9 = getbitu(buff, i + 42, 4)
    sow9 = getbitu2(buff, i + 18, 8, i + 30, 12)
    OMGdp9 = getbitu(buff, i + 46, 5)
    e.OMG0 = getbits3(buff, i + 51, 1, i + 60, 22, i + 90, 9) * P2_31 * SC2RAD
    omgp9 = getbits2(buff, i + 99, 13, i + 120, 14)

    i = 8 * 38 * 9  # page 10
    pgn10 = getbitu(buff, i + 42, 4)
    sow10 = getbitu2(buff, i + 18, 8, i + 30, 12)
    omgp10 = getbitu(buff, i + 46, 5)
    e.idot = getbits2(buff, i + 51, 1, i + 60, 13) * P2_43 * SC2RAD

    pgn = (pgn1, pgn3, pgn4, pgn5, pgn6, pgn7, pgn8, pgn9, pgn10)
    if pgn != (1, 3, 4, 5, 6, 7, 8, 9, 10):
        trace(3, "decode_bds_d2 error: pgn=%d %d %d %d %d %d %d %d %d\n" % pgn)
        return 0
    sow = (sow1, sow3, sow4, sow5, sow6, sow7, sow8, sow9, sow10)
    if (
        sow3 != u32(sow1 + 6)
        or sow4 != u32(sow3 + 3)
        or sow5 != u32(sow4 + 3)
        or sow6 != u32(sow5 + 3)
        or sow7 != u32(sow6 + 3)
        or sow8 != u32(sow7 + 3)
        or sow9 != u32(sow8 + 3)
        or sow10 != u32(sow9 + 3)
    ):
        trace(3, "decode_bds_d2 error: sow=%d %d %d %d %d %d %d %d %d\n" % sow)
        return 0
    if toc_bds != e.toes:
        trace(3, "decode_bds_d2 error: toe=%.0f toc=%.0f\n" % (e.toes, toc_bds))
        return 0
    e.f1 = merge_two_s(f1p3, f1p4, 18) * P2_50
    e.cuc = merge_two_s(cucp4, cucp5, 4) * P2_31
    e.e = merge_two_s(ep5, ep6, 22) * P2_33
    e.cic = merge_two_s(cicp6, cicp7, 8) * P2_31
    e.i0 = merge_two_s(i0p7, i0p8, 11) * P2_31 * SC2RAD
    e.OMGd = merge_two_s(OMGdp8, OMGdp9, 5) * P2_43 * SC2RAD
    e.omg = merge_two_s(omgp9, omgp10, 5) * P2_31 * SC2RAD
    _bds_finish(e, toc_bds, sow1, 2)  # nav type = GEO
    _assign(eph, e)
    return 1


def decode_bds_d2_utc(buff, utc) -> int:
    """
    Decode BDS D2 UTC parameters.

    :param bytes buff: data buffer
    :param list utc: UTC parameters
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_bds_d2_utc:\n")
    i = 8 * 38 * 10  # subframe 5 page 102
    if getbitu(buff, 15, 3) != 1 or getbitu(buff, 42, 4) != 1:
        return 0
    if getbitu(buff, i + 15, 3) != 5 or getbitu(buff, i + 43, 7) != 102:
        return 0
    _bds_utc(buff, i, utc, True, 64)
    return 1


def decode_bds_d2(buff, eph, utc) -> int:
    """
    Decode BDS D2 navigation data (GEO).

    :param bytes buff: subframe data (parity checked), 38 bytes for each of the pages
        1-10 of subframe 1 and page 102 of subframe 5
    :param eph: BDS D2 ephemeris (None: not output)
    :type eph: eph_t or None
    :param utc: BDS D2 UTC parameters (None: not output)
    :type utc: list or None
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_bds_d2:\n")
    if eph is not None and not decode_bds_d2_eph(buff, eph):
        return 0
    if utc is not None and not decode_bds_d2_utc(buff, utc):
        return 0
    return 1


# GLONASS ---------------------------------------------------------------------
_MASK_HAMMING = (
    (0x55, 0x55, 0x5A, 0xAA, 0xAA, 0xAA, 0xB5, 0x55, 0x6A, 0xD8, 0x08),
    (0x66, 0x66, 0x6C, 0xCC, 0xCC, 0xCC, 0xD9, 0x99, 0xB3, 0x68, 0x10),
    (0x87, 0x87, 0x8F, 0x0F, 0x0F, 0x0F, 0x1E, 0x1E, 0x3C, 0x70, 0x20),
    (0x07, 0xF8, 0x0F, 0xF0, 0x0F, 0xF0, 0x1F, 0xE0, 0x3F, 0x80, 0x40),
    (0xF8, 0x00, 0x0F, 0xFF, 0xF0, 0x00, 0x1F, 0xFF, 0xC0, 0x00, 0x80),
    (0x00, 0x00, 0x0F, 0xFF, 0xFF, 0xFF, 0xE0, 0x00, 0x00, 0x01, 0x00),
    (0xFF, 0xFF, 0xF0, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x02, 0x00),
    (0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xF8),
)


def test_glostr(buff) -> int:
    """
    Test hamming code of GLONASS navigation string.

    :param bytearray buff: navigation string with hamming code, 11 bytes from string bit
        85 (0 padded)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    n = 0
    cs = 0
    for i in range(8):
        cs = 0
        for j in range(11):
            cs ^= bin(buff[j] & _MASK_HAMMING[i][j]).count("1") & 1
        if cs:
            n += 1
    return 1 if (n == 0 or (n == 2 and cs)) else 0


def decode_glostr_eph(buff, geph) -> int:
    """
    Decode GLONASS ephemeris (geph.tof: frame time within 1/2 day).

    :param bytearray buff: data buffer
    :param geph_t geph: GLONASS broadcast ephemeris
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_glostr_eph:\n")
    g = geph_t(0, 0)
    i = 1
    # frame 1
    frn1 = getbitu(buff, i, 4)
    i += 4 + 2
    P1 = getbitu(buff, i, 2)
    i += 2
    tk_h = getbitu(buff, i, 5)
    i += 5
    tk_m = getbitu(buff, i, 6)
    i += 6
    tk_s = getbitu(buff, i, 1) * 30
    i += 1
    g.vel[0] = getbitg(buff, i, 24) * P2_20 * 1e3
    i += 24
    g.acc[0] = getbitg(buff, i, 5) * P2_30 * 1e3
    i += 5
    g.pos[0] = getbitg(buff, i, 27) * P2_11 * 1e3
    i += 27 + 4
    # frame 2
    frn2 = getbitu(buff, i, 4)
    i += 4
    Bn = getbitu(buff, i, 1)
    i += 1 + 2  # MSB of Bn
    P2 = getbitu(buff, i, 1)
    i += 1
    tb = getbitu(buff, i, 7)
    i += 7 + 5
    g.vel[1] = getbitg(buff, i, 24) * P2_20 * 1e3
    i += 24
    g.acc[1] = getbitg(buff, i, 5) * P2_30 * 1e3
    i += 5
    g.pos[1] = getbitg(buff, i, 27) * P2_11 * 1e3
    i += 27 + 4
    # frame 3
    frn3 = getbitu(buff, i, 4)
    i += 4
    P3 = getbitu(buff, i, 1)
    i += 1
    g.gamn = getbitg(buff, i, 11) * P2_40
    i += 11 + 1
    P = getbitu(buff, i, 2)
    i += 2
    ln = getbitu(buff, i, 1)
    i += 1
    g.vel[2] = getbitg(buff, i, 24) * P2_20 * 1e3
    i += 24
    g.acc[2] = getbitg(buff, i, 5) * P2_30 * 1e3
    i += 5
    g.pos[2] = getbitg(buff, i, 27) * P2_11 * 1e3
    i += 27 + 4
    # frame 4
    frn4 = getbitu(buff, i, 4)
    i += 4
    g.taun = getbitg(buff, i, 22) * P2_30
    i += 22
    g.dtaun = getbitg(buff, i, 5) * P2_30
    i += 5
    g.age = getbitu(buff, i, 5)
    i += 5 + 14
    P4 = getbitu(buff, i, 1)
    i += 1
    g.sva = getbitu(buff, i, 4)
    i += 4 + 3
    _NT = getbitu(buff, i, 11)
    i += 11
    slot = getbitu(buff, i, 5)
    i += 5
    M = getbitu(buff, i, 2)

    if frn1 != 1 or frn2 != 2 or frn3 != 3 or frn4 != 4:
        trace(3, "decode_glostr error: frn=%d %d %d %d\n" % (frn1, frn2, frn3, frn4))
        return 0
    g.sat = satno(SYS_GLO, slot)
    if not g.sat:
        trace(2, "decode_glostr error: slot=%d\n" % slot)
        return 0
    g.frq = 0  # set default
    g.iode = tb
    g.svh = (ln << 3) | Bn  # extended SVH
    g.flags = (M << 7) | (P4 << 6) | (P3 << 5) | (P2 << 4) | (P1 << 2) | P
    tow, week = time2gpst(gpst2utc(geph.tof))
    tod = math.fmod(tow, 86400.0)
    tow -= tod
    tof = tk_h * 3600.0 + tk_m * 60.0 + tk_s - 10800.0  # lt->utc
    if tof < tod - 43200.0:
        tof += 86400.0
    elif tof > tod + 43200.0:
        tof -= 86400.0
    g.tof = utc2gpst(gpst2time(week, tow + tof))
    toe = tb * 900.0 - 10800.0  # lt->utc
    if toe < tod - 43200.0:
        toe += 86400.0
    elif toe > tod + 43200.0:
        toe -= 86400.0
    g.toe = utc2gpst(gpst2time(week, tow + toe))  # utc->gpst
    _assign(geph, g)
    return 1


def decode_glostr_utc(buff, utc) -> int:
    """
    Decode GLONASS UTC parameters.

    :param bytearray buff: data buffer
    :param list utc: UTC parameters
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_glostr_utc:\n")
    i = 1 + 80 * 4  # frame 5
    if getbitu(buff, i, 4) != 5:
        return 0
    i += 4 + 11
    utc[0] = getbits(buff, i, 32) * P2_31
    i += 32 + 1 + 6  # tau_C
    utc[1] = getbits(buff, i, 22) * P2_30  # tau_GPS
    for k in range(2, 8):
        utc[k] = 0.0
    return 1


def decode_glostr(buff, geph, utc) -> int:
    """
    Decode GLONASS navigation data strings.

    :param bytearray buff: navigation strings 1-5 without hamming code and time mark, 10
        bytes each
    :param geph: GLONASS ephemeris (None: not output)
    :type geph: geph_t or None
    :param utc: GLONASS UTC parameters (None: not output)
    :type utc: list or None
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_glostr:\n")
    if geph is not None and not decode_glostr_eph(buff, geph):
        return 0
    if utc is not None and not decode_glostr_utc(buff, utc):
        return 0
    return 1


# GPS/QZSS --------------------------------------------------------------------
def decode_frame_eph(buff, sys, eph) -> int:
    """
    Decode GPS/QZSS ephemeris.

    :param bytearray buff: data buffer
    :param int sys: satellite system (``SYS_???``)
    :param eph_t eph: broadcast ephemeris
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_frame_eph: sys=%d\n" % sys)
    e = _eph0()
    i = 24  # subframe 1
    tow1 = getbitu(buff, i, 17) * 6.0
    i += 17 + 2
    id1 = getbitu(buff, i, 3)
    i += 3 + 2
    week = getbitu(buff, i, 10)
    i += 10
    e.code = getbitu(buff, i, 2)
    i += 2
    e.sva = getbitu(buff, i, 4)
    i += 4  # ura index
    e.svh = getbitu(buff, i, 6)
    i += 6
    iodc0 = getbitu(buff, i, 2)
    i += 2
    e.flag = getbitu(buff, i, 1)
    i += 1 + 87
    tgd = getbits(buff, i, 8)
    i += 8
    iodc1 = getbitu(buff, i, 8)
    i += 8
    toc = getbitu(buff, i, 16) * 16.0
    i += 16
    e.f2 = getbits(buff, i, 8) * P2_55
    i += 8
    e.f1 = getbits(buff, i, 16) * P2_43
    i += 16
    e.f0 = getbits(buff, i, 22) * P2_31

    i = 240 + 24  # subframe 2
    _tow2 = getbitu(buff, i, 17) * 6.0
    i += 17 + 2
    id2 = getbitu(buff, i, 3)
    i += 3 + 2
    e.iode = getbitu(buff, i, 8)
    i += 8
    e.crs = getbits(buff, i, 16) * P2_5
    i += 16
    e.deln = getbits(buff, i, 16) * P2_43 * SC2RAD
    i += 16
    e.M0 = getbits(buff, i, 32) * P2_31 * SC2RAD
    i += 32
    e.cuc = getbits(buff, i, 16) * P2_29
    i += 16
    e.e = getbitu(buff, i, 32) * P2_33
    i += 32
    e.cus = getbits(buff, i, 16) * P2_29
    i += 16
    sqrtA = getbitu(buff, i, 32) * P2_19
    i += 32
    e.toes = getbitu(buff, i, 16) * 16.0
    i += 16
    if sys == SYS_GPS:
        e.fit = 6.0 if getbitu(buff, i, 1) else 4.0  # 0:4hr,1:>4hr
    elif sys == SYS_QZS:
        e.fit = 4.0 if getbitu(buff, i, 1) else 2.0  # 0:2hr,1:>2hr

    i = 240 * 2 + 24  # subframe 3
    _tow3 = getbitu(buff, i, 17) * 6.0
    i += 17 + 2
    id3 = getbitu(buff, i, 3)
    i += 3 + 2
    e.cic = getbits(buff, i, 16) * P2_29
    i += 16
    e.OMG0 = getbits(buff, i, 32) * P2_31 * SC2RAD
    i += 32
    e.cis = getbits(buff, i, 16) * P2_29
    i += 16
    e.i0 = getbits(buff, i, 32) * P2_31 * SC2RAD
    i += 32
    e.crc = getbits(buff, i, 16) * P2_5
    i += 16
    e.omg = getbits(buff, i, 32) * P2_31 * SC2RAD
    i += 32
    e.OMGd = getbits(buff, i, 24) * P2_43 * SC2RAD
    i += 24
    iode = getbitu(buff, i, 8)
    i += 8
    e.idot = getbits(buff, i, 14) * P2_43 * SC2RAD

    e.A = sqrtA * sqrtA
    e.iodc = (iodc0 << 8) + iodc1
    e.tgd[0] = 0.0 if tgd == -128 else tgd * P2_31  # ref [4]

    if id1 != 1 or id2 != 2 or id3 != 3:
        trace(3, "decode_frame_eph error: id=%d %d %d\n" % (id1, id2, id3))
        return 0
    if iode != e.iode or iode != (e.iodc & 0xFF):
        trace(
            3, "decode_frame_eph error: iode=%d %d iodc=%d\n" % (e.iode, iode, e.iodc)
        )
        return 0
    e.week = adjgpsweek(week)
    e.ttr = gpst2time(e.week, tow1)
    if e.toes < tow1 - 302400.0:
        e.week += 1
    elif e.toes > tow1 + 302400.0:
        e.week -= 1
    e.toe = gpst2time(e.week, e.toes)
    e.toc = gpst2time(e.week, toc)
    _assign(eph, e)
    return 1


def decode_alm_sat(buff, type_, alm):
    """
    Decode GPS/QZSS satellite almanac (type=0: GPS, 1: QZS-QZO, 2: QZS-GEO).

    :param bytes buff: data buffer
    :param int type_: type
    :param alm_t alm: almanac
    """
    trace(4, "decode_alm_sat:\n")
    i = 50
    e_ref = 0.0 if type_ == 0 else (0.06 if type_ == 1 else 0.0)
    i_ref = 0.3 if type_ == 0 else (0.25 if type_ == 1 else 0.0)
    alm.e = getbits(buff, i, 16) * P2_21 + e_ref
    i += 16
    alm.toas = getbitu(buff, i, 8) * 4096.0
    i += 8
    deltai = getbits(buff, i, 16) * P2_19
    i += 16
    alm.OMGd = getbits(buff, i, 16) * P2_38 * SC2RAD
    i += 16
    alm.svh = getbitu(buff, i, 8)
    i += 8
    sqrtA = getbitu(buff, i, 24) * P2_11
    i += 24
    alm.OMG0 = getbits(buff, i, 24) * P2_23 * SC2RAD
    i += 24
    alm.omg = getbits(buff, i, 24) * P2_23 * SC2RAD
    i += 24
    alm.M0 = getbits(buff, i, 24) * P2_23 * SC2RAD
    i += 24
    f0 = getbits(buff, i, 8)
    i += 8
    alm.f1 = getbits(buff, i, 11) * P2_38
    i += 11
    alm.f0 = getbitu(buff, i, 3) * P2_17 + f0 * P2_20
    alm.A = sqrtA * sqrtA
    alm.i0 = (i_ref + deltai) * SC2RAD
    alm.week = 0
    alm.toa = gtime_t()


def decode_alm_gps(buff, frm, alm) -> int:
    """
    Decode GPS almanac/health.

    :param bytes buff: data buffer
    :param int frm: subframe number
    :param list alm: almanac data
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_alm_gps:\n")
    svid = getbitu(buff, 50, 6)
    if (frm == 5 and 1 <= svid <= 24) or (frm == 4 and 25 <= svid <= 32):
        sat = satno(SYS_GPS, svid)
        if not sat:
            return 0
        alm[sat - 1].sat = sat
        decode_alm_sat(buff, 0, alm[sat])  # as the C code (alm+sat)
        return 1
    if frm == 5 and svid == 51:  # subframe 5 page 25
        i = 56
        toas = getbitu(buff, i, 8) * 4096
        i += 8
        week = getbitu(buff, i, 8)
        i += 8
        for j in range(24):
            sat = satno(SYS_GPS, j + 1)
            if sat:
                alm[sat - 1].svh = getbitu(buff, i, 6)
            i += 6
        for j in range(32):
            sat = satno(SYS_GPS, j + 1)
            if not sat or alm[sat - 1].sat != sat or alm[sat - 1].toas != toas:
                continue
            alm[sat - 1].week = adjgpsweek(week)
            alm[sat - 1].toa = gpst2time(alm[sat - 1].week, toas)
        return 1
    if frm == 4 and svid == 63:  # subframe 4 page 25
        i = 186
        for j in range(8):
            sat = satno(SYS_GPS, j + 25)
            if sat:
                alm[sat - 1].svh = getbitu(buff, i, 6)
            i += 6
        return 1
    return 0


def decode_alm_qzs(buff, alm) -> int:
    """
    Decode QZSS almanac/health.

    :param bytes buff: data buffer
    :param list alm: almanac data
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_alm_qzs:\n")
    svid = getbitu(buff, 50, 6)
    if 1 <= svid <= 9:
        sat = satno(SYS_QZS, 192 + svid)
        if not sat:
            return 0
        alm[sat - 1].sat = sat
        decode_alm_sat(buff, 1 if svid <= 6 else 2, alm[sat])
        return 1
    if svid == 51:
        i = 56
        toas = getbitu(buff, i, 8) * 4096
        i += 8
        week = getbitu(buff, i, 8)
        i += 8
        for j in range(10):
            sat = satno(SYS_QZS, 193 + j)
            if sat:
                alm[sat - 1].svh = getbitu(buff, i, 6)
            i += 6
        for j in range(10):
            sat = satno(SYS_QZS, 193 + j)
            if not sat or alm[sat - 1].sat != sat or alm[sat - 1].toas != toas:
                continue
            alm[sat - 1].week = adjgpsweek(week)
            alm[sat - 1].toa = gpst2time(alm[sat - 1].week, toas)
        return 1
    return 0


def decode_frame_alm(buff, alm) -> int:
    """
    Decode GPS/QZSS almanac/health.

    :param bytearray buff: data buffer
    :param list alm: almanac data
    :return: status (1: ok, 0: error or no almanac)
    :rtype: int
    """
    trace(4, "decode_frame_alm:\n")
    ret = 0
    mv = memoryview(bytes(buff))
    for frm in (4, 5):  # subframe 4/5
        b = mv[90 + (frm - 4) * 30 :]
        if getbitu(b, 43, 3) != frm:
            continue
        dataid = getbitu(b, 48, 2)
        if dataid == 1:  # GPS
            ret |= decode_alm_gps(b, frm, alm)
        elif dataid == 3:  # QZSS
            ret |= decode_alm_qzs(b, alm)
    return ret


def _frame_sub45(buff):
    """subframe 4/5 with svid=56 (page 18): memoryview or None"""
    mv = memoryview(bytes(buff))
    for frm in (4, 5):
        b = mv[90 + (frm - 4) * 30 :]
        if frm == 5 and getbitu(b, 48, 2) == 1:
            continue
        if getbitu(b, 43, 3) != frm or getbitu(b, 50, 6) != 56:
            continue
        return b
    return None


def decode_frame_ion(buff, ion) -> int:
    """
    Decode GPS/QZSS iono parameters.

    :param bytearray buff: data buffer
    :param list ion: ionosphere parameters
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_frame_ion:\n")
    b = _frame_sub45(buff)
    if b is None:
        return 0
    i = 56
    sc = (P2_30, P2_27, P2_24, P2_24, P2P11, P2P14, P2P16, P2P16)
    for k in range(8):
        ion[k] = getbits(b, i, 8) * sc[k]
        i += 8
    return 1


def decode_frame_utc(buff, utc) -> int:
    """
    Decode GPS/QZSS UTC parameters.

    :param bytearray buff: data buffer
    :param list utc: UTC parameters
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_frame_utc:\n")
    b = _frame_sub45(buff)
    if b is None:
        return 0
    i = 120
    utc[1] = getbits(b, i, 24) * P2_50
    i += 24  # A1 (s)
    utc[0] = getbits(b, i, 32) * P2_30
    i += 32  # A0 (s)
    utc[2] = getbitu(b, i, 8) * P2P12
    i += 8  # tot (s)
    utc[3] = float(getbitu(b, i, 8))
    i += 8  # WNt
    utc[4] = float(getbits(b, i, 8))
    i += 8  # dt_LS
    utc[5] = float(getbitu(b, i, 8))
    i += 8  # WN_LSF
    utc[6] = float(getbitu(b, i, 8))
    i += 8  # DN
    utc[7] = float(getbits(b, i, 8))  # dt_LSF
    return 1


def decode_frame(buff, sys, eph, alm, ion, utc) -> int:
    """
    Decode GPS/QZSS navigation data (subframes 1-5 w/o parity, 150 bytes).

    :param bytearray buff: navigation data without parity bits, 30 bytes for each of the
        subframes 1-5
    :param int sys: SYS_GPS or SYS_QZSS
    :param eph: GPS/QZSS ephemeris (None: not output)
    :type eph: eph_t or None
    :param alm: almanac/health by satellite number - 1 (None: not output)
    :type alm: list or None
    :param ion: GPS/QZSS iono parameters (None: not output)
    :type ion: list or None
    :param utc: GPST/QZSS UTC parameters (None: not output)
    :type utc: list or None
    :return: status (1: ok, 0: error or no data)
    :rtype: int
    """
    trace(4, "decode_frame:\n")
    if eph is not None and not decode_frame_eph(buff, sys, eph):
        return 0
    if alm is not None and not decode_frame_alm(buff, alm):
        return 0
    if ion is not None and not decode_frame_ion(buff, ion):
        return 0
    if utc is not None and not decode_frame_utc(buff, utc):
        return 0
    return 1


# raw data control ------------------------------------------------------------
class raw_t:
    """Receiver raw data control type."""

    def __init__(self):
        self.time = gtime_t()
        self.tobs = []
        self.obs = obs_t(0)
        self.obuf = obs_t(0)
        self.nav = nav_t()
        self.sta = sta_t()
        self.ephsat = 0
        self.ephset = 0
        self.sbsmsg = sbsmsg_t()
        self.msgtype = ""
        self.subfrm = []
        self.lockt = []
        self.lockflag = []
        self.prCA = [0.0] * MAXSAT
        self.dpCA = [0.0] * MAXSAT
        self.halfc = []
        self.freqn = [0] * MAXOBS
        self.nbyte = 0
        self.len = 0
        self.iod = 0
        self.tod = -1
        self.tbase = 0
        self.flag = 0
        self.outtype = 0
        self.buff = bytearray(MAXRAWLEN)
        self.opt = ""
        self.format = -1
        self.rcvtype = 0
        self.rcv_data = None


# format -> (module, input function, file input function, init, free)
_RCV = {
    STRFMT_OEM4: ("novatel", "input_oem4", "input_oem4f"),
    STRFMT_UBX: ("ublox", "input_ubx", "input_ubxf"),
    STRFMT_SBP: ("swiftnav", "input_sbp", "input_sbpf"),
    STRFMT_CRES: ("crescent", "input_cres", "input_cresf"),
    STRFMT_STQ: ("skytraq", "input_stq", "input_stqf"),
    STRFMT_JAVAD: ("javad", "input_javad", "input_javadf"),
    STRFMT_NVS: ("nvs", "input_nvs", "input_nvsf"),
    STRFMT_BINEX: ("binex", "input_bnx", "input_bnxf"),
    STRFMT_RT17: ("rt17", "input_rt17", "input_rt17f"),
    STRFMT_SEPT: ("septentrio", "input_sbf", "input_sbff"),
    STRFMT_UNICORE: ("unicore", "input_unicore", "input_unicoref"),
}
_INIT = {
    STRFMT_RT17: ("rt17", "init_rt17", "free_rt17"),
    STRFMT_SEPT: ("septentrio", "init_sbf", "free_sbf"),
}
_mods = {}


def _rcvmod(name: str):
    m = _mods.get(name)
    if m is None:
        try:
            m = importlib.import_module("pyrtklib.rtklib.rcv." + name)
        except ImportError:
            m = False
        _mods[name] = m
    return m or None


def supported(format_: int) -> bool:
    """
    Test for a decoder of a receiver format.

    :param int format_: format (``STRFMT_???``)
    :return: True if the decoder is available
    :rtype: bool
    """
    r = _RCV.get(format_)
    return bool(r and _rcvmod(r[0]) is not None)


def init_raw(raw: raw_t, format_: int) -> int:
    """
    Initialize receiver raw data control struct.

    :param raw_t raw: receiver raw data control struct
    :param int format_: stream format (``STRFMT_???``)
    :return: status (1: ok, 0: memory allocation error)
    :rtype: int
    """
    trace(3, "init_raw: format=%d\n" % format_)
    nf = NFREQ + NEXOBS
    raw.time = gtime_t()
    raw.ephset = raw.ephsat = 0
    raw.sbsmsg = sbsmsg_t()
    raw.msgtype = ""
    raw.subfrm = [bytearray(380) for _ in range(MAXSAT)]
    raw.tobs = [[gtime_t() for _ in range(nf)] for _ in range(MAXSAT)]
    raw.lockt = [[0.0] * nf for _ in range(MAXSAT)]
    raw.halfc = [[0] * nf for _ in range(MAXSAT)]
    raw.lockflag = [[0] * nf for _ in range(MAXSAT)]
    raw.prCA = [0.0] * MAXSAT
    raw.dpCA = [0.0] * MAXSAT
    raw.freqn = [0] * MAXOBS
    raw.nbyte = raw.len = 0
    raw.iod = raw.flag = raw.tbase = raw.outtype = 0
    raw.tod = -1
    raw.buff = bytearray(MAXRAWLEN)
    raw.opt = ""
    raw.format = -1
    raw.rcvtype = 0
    raw.rcv_data = None

    raw.obs = obs_t(MAXOBS)
    raw.obuf = obs_t(MAXOBS)
    # C reallocates only the nav arrays: the other nav fields (GLONASS FCN,
    # ion/utc parameters, leap seconds, ...) keep their values when a raw_t
    # is re-initialized, as convrnx does between the scan and output passes
    if getattr(raw, "nav", None) is None:
        raw.nav = nav_t()
    raw.nav.eph = [eph_t(0, -1, -1) for _ in range(MAXSAT * 2)]
    raw.nav.n = raw.nav.nmax = MAXSAT * 2
    alm = []
    for _ in range(MAXSAT + 1):  # +1: the C decoders write alm[sat]
        a = alm_t()
        a.svh = -1
        alm.append(a)
    raw.nav.alm = alm
    raw.nav.na = raw.nav.namax = MAXSAT
    raw.nav.seph = [seph_t() for _ in range(NSATSBS * 2)]
    raw.nav.ns = raw.nav.nsmax = NSATSBS * 2
    if getattr(raw, "sta", None) is None:
        raw.sta = sta_t()
    sta = raw.sta  # C clears these station fields only
    sta.name = sta.markerno = sta.markertype = ""
    sta.observer = sta.agency = ""
    sta.antdes = sta.antsno = ""
    sta.rectype = sta.recver = sta.recsno = ""
    sta.antsetup = sta.itrf = sta.deltype = 0
    sta.pos = [0.0] * 3
    sta.del_ = [0.0] * 3
    sta.hgt = 0.0
    raw.nav.geph = [geph_t(0, -1) for _ in range(MAXPRNGLO)]
    raw.nav.ng = raw.nav.ngmax = MAXPRNGLO

    raw.format = format_
    ret = 1
    if format_ in _INIT:
        m = _rcvmod(_INIT[format_][0])
        ret = getattr(m, _INIT[format_][1])(raw) if m else 0
    if not ret:
        free_raw(raw)
        return 0
    return 1


def free_raw(raw: raw_t):
    """
    Free observation and ephemeris buffer.

    :param raw_t raw: receiver raw data control struct
    """
    trace(3, "free_raw:\n")
    raw.obs = obs_t(0)
    raw.obuf = obs_t(0)
    raw.nav.eph = []
    raw.nav.n = raw.nav.nmax = 0
    raw.nav.alm = []
    raw.nav.na = raw.nav.namax = 0
    raw.nav.geph = []
    raw.nav.ng = raw.nav.ngmax = 0
    raw.nav.seph = []
    raw.nav.ns = raw.nav.nsmax = 0
    if raw.format in _INIT:
        m = _rcvmod(_INIT[raw.format][0])
        if m:
            getattr(m, _INIT[raw.format][2])(raw)
    raw.rcv_data = None


def input_raw(raw: raw_t, format_: int, data: int) -> int:
    """
    Input receiver raw data from stream (one byte).

    :param raw_t raw: receiver raw data control struct
    :param int format_: receiver raw data format (``STRFMT_???``)
    :param int data: stream data (1 byte)
    :return: status (-1: error message, 0: no message, 1: input observation data, 2:
        input ephemeris, 3: input SBAS message, 9: input ion/UTC parameter)
    :rtype: int
    """
    r = _RCV.get(format_)
    if r is None:
        return 0
    m = _rcvmod(r[0])
    if m is None:
        return 0
    return getattr(m, r[1])(raw, data)


def input_rawf(raw: raw_t, format_: int, fp) -> int:
    """
    Input receiver raw data from file (fp: rtcm.CFile).

    :param raw_t raw: receiver raw data control struct
    :param int format_: receiver raw data format (``STRFMT_???``)
    :param CFile fp: file pointer
    :return: status (-2: end of file or format error, -1 and above: same as input_raw())
    :rtype: int
    """
    trace(4, "input_rawf: format=%d\n" % format_)
    r = _RCV.get(format_)
    if r is None:
        return -2
    m = _rcvmod(r[0])
    if m is None:
        return -2
    return getattr(m, r[2])(raw, fp)
