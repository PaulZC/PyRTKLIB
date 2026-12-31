"""
rt17.py

Python port of rcv/rt17.c (rtklibexplorer RTKLIB 2.5.1): Trimble RT17/RT27
dependent functions.

Packets: RAWDATA 0x57 (record types 0 = RT17 observations, 7 = type 29
enhanced position), RETSVDATA 0x55 (GPS ephemeris, ION/UTC), GENOUT 0x40
(GSOF records 1, 3, 15, 16, 26, 41).  Galileo, GLONASS, QZSS and BeiDou
ephemerides are "not yet implemented" in the C source and return 0 here too.

Options (raw.opt): -EPHALL, -WEEK=n

Without -WEEK=n, an ephemeris or a GSOF time record, the GPS week of the first
observations is taken from the computer clock, as in C.

Copyright (C) 2014, 2016 Daniel A. Cook, 2020 T.Takasu (BSD-2-Clause).
Python port for PyRTKLIB.
"""

import struct

from pyrtklib.rtklib.rcv import fgetc, scan_int
from pyrtklib.rtklib.rtkcmn import (
    f32,
    gpst2time,
    satno,
    satno2id,
    time2gpst,
    time2str,
    timeget,
    tracet,
)
from pyrtklib.rtklib import rtkcmn as _cmn
from pyrtklib.rtklib.rtklib_h import *  # pylint: disable=wildcard-import,unused-wildcard-import

STX = 2
ETX = 3
GENOUT = 0x40
RETSVDATA = 0x55
RAWDATA = 0x57
MBUFF_LENGTH = 8192
PBUFF_LENGTH = 4 + 255 + 2

M_CONCISE = 1 << 0
M_ENHANCED = 1 << 1
M_WEEK_OPTION = 1 << 0
M_WEEK_EPH = 1 << 1
M_WEEK_TIME = 1 << 2
M_WEEK_SCAN = 1 << 3

_u2 = struct.Struct(">H").unpack_from
_i2 = struct.Struct(">h").unpack_from
_u4 = struct.Struct(">I").unpack_from
_i4 = struct.Struct(">i").unpack_from
_r4 = struct.Struct(">f").unpack_from
_r8 = struct.Struct(">d").unpack_from


def U1(b, p):
    """
    Get an unsigned 8-bit integer from a buffer.

    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: int
    """
    return b[p]  # noqa: E704


def U2(b, p):
    """
    Get an unsigned 16-bit integer from a buffer.

    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: int
    """
    return _u2(b, p)[0]  # noqa: E704


def I2(b, p):
    """
    Get a signed 16-bit integer from a buffer.

    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: int
    """
    return _i2(b, p)[0]  # noqa: E704


def U4(b, p):
    """
    Get an unsigned 32-bit integer from a buffer.

    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: int
    """
    return _u4(b, p)[0]  # noqa: E704


def I4(b, p):
    """
    Get a signed 32-bit integer from a buffer.

    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: int
    """
    return _i4(b, p)[0]  # noqa: E704


def R4(b, p):
    """
    Get a single precision number from a buffer.

    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: float
    """
    return _r4(b, p)[0]  # noqa: E704


def R8(b, p):
    """
    Get a double precision number from a buffer.

    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: float
    """
    return _r8(b, p)[0]  # noqa: E704


GSOFTable = {
    1: "Position Time",
    2: "Latitude Longitude Height",
    3: "ECEF Position",
    4: "Local Datum LLH Position",
    5: "Local Zone ENU Position",
    6: "ECEF Delta",
    7: "Tangent Plane Delta",
    8: "Velocity Data",
    9: "DOP Information",
    10: "Clock Information",
    11: "Position VCV Information",
    12: "Position Sigma Information",
    13: "SV Brief Information",
    14: "SV Detailed Information",
    15: "Receiver Serial Number",
    16: "Current Time UTC",
    26: "Position Time UTC",
    27: "Attitude Information",
    33: "All SV Brief Information",
    34: "All SV Detailed Information",
    35: "Received Base Information",
    37: "Battery and Memory Information",
    40: "L-Band Status Information",
    41: "Base Position and Quality Indicator",
}
RawdataTable = {
    0: "Real-time GPS Survey Data, type 17",
    1: "Position Record, type 11",
    2: "Event Mark",
    6: "Real-time GNSS Survey Data, type 27",
    7: "Enhanced Position Record, type 29",
}
RetsvdataTable = {
    0: "SV Flags",
    1: "GPS Ephemeris",
    2: "GPS Almanac",
    3: "ION / UTC Data",
    4: "Disable Satellite, depreciated",
    5: "Enable Satellite, depreciated",
    7: "Extended GPS Almanac",
    8: "GLONASS Almanac",
    9: "GLONASS Ephemeris",
    11: "Galileo Ephemeris",
    12: "Galileo Almanac",
    14: "QZSS Ephemeris",
    16: "QZSS Almanac",
    20: "SV Flags",
    21: "BeiDou Ephemeris",
    22: "BeiDou Almanac",
}


class rt17_t:
    """RT17 information struct type."""

    def __init__(self):
        self.MessageBuffer = bytearray(MBUFF_LENGTH)
        self.PacketBuffer = bytearray(PBUFF_LENGTH)
        self.Tow = 0.0
        self.Flags = 0
        self.MessageBytes = 0
        self.MessageLength = 0
        self.PacketBytes = 0
        self.PacketLength = 0
        self.Page = 0
        self.Reply = 0
        self.Week = 0


def free_rt17(raw):
    """
    Free the RT17 dependent private storage.

    :param raw_t raw: receiver raw data control struct
    """
    if raw.format != STRFMT_RT17:
        return
    raw.rcv_data = None


def init_rt17(raw) -> int:
    """
    Initialize the RT17 dependent private storage.

    :param raw_t raw: receiver raw data control struct
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    if raw.format != STRFMT_RT17:
        return 0
    raw.rcv_data = rt17_t()
    return 1


def input_rt17(raw, data: int) -> int:
    """
    Input RT17 raw message from stream (one byte).

    :param raw_t raw: receiver raw data control struct
    :param int data: data byte (0-255)
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    rt17 = raw.rcv_data
    pb = rt17.PacketBuffer
    if rt17.PacketBytes == 0:
        if SyncPacket(rt17, data):
            rt17.PacketLength = 4 + pb[3] + 2
            rt17.PacketBytes = 4
        return 0
    pb[rt17.PacketBytes] = data
    rt17.PacketBytes += 1
    if rt17.PacketBytes < rt17.PacketLength:
        return 0
    if pb[rt17.PacketLength - 1] != ETX:
        tracet(
            2,
            "RT17: Prospective packet did not end with an ETX character. "
            "Some data lost.\n",
        )
        ClearPacketBuffer(rt17)
        return 0
    if not CheckPacketChecksum(pb):
        tracet(2, "RT17: Packet checksum failure. Packet discarded.\n")
        ClearPacketBuffer(rt17)
        return 0
    if raw.outtype:
        raw.msgtype = "RT17 0x%02X (%4u)" % (pb[2], rt17.PacketLength)
    if pb[2] == RETSVDATA:
        ret = DecodeRetsvdata(raw)
        ClearPacketBuffer(rt17)
        return ret
    if pb[2] in (RAWDATA, GENOUT):
        name = "RAWDATA" if pb[2] == RAWDATA else "GENOUT"
        if pb[2] == RAWDATA:
            Page, Pages, Reply = pb[5] >> 4, pb[5] & 15, pb[6]
            first = 1
        else:
            Reply, Page, Pages = pb[4], pb[5], pb[6]
            first = 0
        if rt17.MessageBytes == 0:
            if Page != first:
                if first:
                    tracet(
                        2,
                        "RT17: First RAWDATA packet is not page #1. Packet discarded.\n",
                    )
                else:
                    tracet(
                        3,
                        "RT17: First GENOUT packet is not page #0. Packet discarded.\n",
                    )
                ClearPacketBuffer(rt17)
                return 0
            rt17.Reply = Reply
        elif Reply != rt17.Reply or Page != ((rt17.Page + 1) & 0xFFFFFFFF):
            tracet(
                2,
                "RT17: %s packet sequence number mismatch or page out of order. "
                "%u %s packets discarded.\n" % (name, Page, name),
            )
            ClearMessageBuffer(rt17)
            ClearPacketBuffer(rt17)
            return 0
        if rt17.MessageBytes + rt17.PacketBytes > MBUFF_LENGTH:
            tracet(
                2,
                "RT17: Buffer would overflow. %u %s packets discarded.\n"
                % (Page, name),
            )
            ClearMessageBuffer(rt17)
            ClearPacketBuffer(rt17)
            return 0
        mb = rt17.MessageBuffer
        mb[rt17.MessageBytes : rt17.MessageBytes + rt17.PacketBytes] = pb[
            : rt17.PacketBytes
        ]
        rt17.MessageBytes += rt17.PacketBytes
        rt17.MessageLength += rt17.PacketLength
        ClearPacketBuffer(rt17)
        if Page == Pages:
            ret = DecodeRawdata(raw) if name == "RAWDATA" else DecodeGSOF(raw)
            ClearMessageBuffer(rt17)
            return ret
        rt17.Page = Page
        return 0
    tracet(2, "RT17: Packet is not GENOUT, RAWDATA or RETSVDATA. Packet discarded.\n")
    ClearPacketBuffer(rt17)
    return 0


def input_rt17f(raw, fp) -> int:
    """
    Input RT17 raw message from file (fp: rtcm.CFile).

    :param raw_t raw: receiver raw data control struct
    :param CFile fp: file object
    :return: status (-2: end of file, -1: error message, 0: no message, 1: observation
        data, 2: ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC
        parameters)
    :rtype: int
    """
    for _ in range(4096):
        data = fgetc(fp)
        if data < 0:
            return -2
        ret = input_rt17(raw, data)
        if ret:
            return ret
    return 0


def CheckPacketChecksum(pb) -> bool:
    """
    Check the packet checksum.

    :param bytearray pb: packet buffer
    :return: True if the checksum is correct
    :rtype: bool
    """
    n = pb[3] + 3
    return (sum(pb[1 : 1 + n]) & 0xFF) == pb[1 + n]


def ClearMessageBuffer(rt17):
    """
    Clear the raw data stream buffer.

    :param rt17_t rt17: RT17 decoder memory
    """
    rt17.MessageBuffer[0:4] = bytes(4)
    rt17.MessageLength = rt17.MessageBytes = 0
    rt17.Reply = 0


def ClearPacketBuffer(rt17):
    """
    Clear the packet buffer.

    :param rt17_t rt17: RT17 decoder memory
    """
    rt17.PacketBuffer[0:4] = bytes(4)
    rt17.PacketLength = rt17.PacketBytes = 0


def DecodeBeidouEphemeris(raw) -> int:  # pylint: disable=unused-argument
    """
    Decode a BeiDou ephemeris (not implemented in RTKLIB).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    tracet(3, "DecodeBeidouEphemeris(); not yet implemented.\n")
    return 0


def DecodeGalileoEphemeris(raw) -> int:  # pylint: disable=unused-argument
    """
    Decode a Galileo ephemeris (not implemented in RTKLIB).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    tracet(3, "DecodeGalileoEphemeris(); not yet implemented.\n")
    return 0


def DecodeGLONASSEphemeris(raw) -> int:  # pylint: disable=unused-argument
    """
    Decode a GLONASS ephemeris (not implemented in RTKLIB).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    tracet(3, "DecodeGLONASSEphemeris(); not yet implemented.\n")
    return 0


def DecodeQZSSEphemeris(raw) -> int:  # pylint: disable=unused-argument
    """
    Decode a QZSS ephemeris (not implemented in RTKLIB).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    tracet(3, "DecodeQZSSEphemeris(); not yet implemented.\n")
    return 0


def _fit(Flags: int, iodc: int) -> float:
    if not Flags & (1 << 10):
        return 4.0
    if 240 <= iodc <= 247:
        return 8.0
    if 248 <= iodc <= 255 or iodc == 496:
        return 14.0
    if 497 <= iodc <= 503:
        return 26.0
    if 504 <= iodc <= 510:
        return 50.0
    if iodc == 511 or 752 <= iodc <= 756:
        return 74.0
    if 757 <= iodc <= 763:
        return 98.0
    if 764 <= iodc <= 767 or 1008 <= iodc <= 1010:
        return 122.0
    if 1011 <= iodc <= 1020:
        return 146.0
    return 6.0


def DecodeGPSEphemeris(raw) -> int:
    """
    Decode a GPS ephemeris.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    rt17 = raw.rcv_data
    p = rt17.PacketBuffer
    eph = eph_t()
    tracet(3, "RT17: DecodeGPSEphemeris(); Length=%d\n" % rt17.PacketLength)
    if rt17.PacketLength < 182:
        tracet(
            2,
            "RT17: RETSVDATA packet length %d < 182 bytes. GPS ephemeris packet "
            "discarded.\n" % rt17.PacketLength,
        )
        return -1
    prn = U1(p, 5)
    sat = satno(SYS_GPS, prn)
    if not sat:
        tracet(2, "RT17: GPS ephemeris satellite number error, PRN=%d.\n" % prn)
        return -1
    eph.week = U2(p, 6)
    eph.iodc = U2(p, 8)
    eph.iode = U1(p, 11)
    tow = I4(p, 12)
    toc = I4(p, 16)
    toe = U4(p, 20)
    eph.tgd[0] = R8(p, 24)
    eph.f2 = R8(p, 32)
    eph.f1 = R8(p, 40)
    eph.f0 = R8(p, 48)
    eph.crs = R8(p, 56)
    eph.deln = R8(p, 64)
    eph.M0 = R8(p, 72)
    eph.cuc = R8(p, 80)
    eph.e = R8(p, 88)
    eph.cus = R8(p, 96)
    sqrtA = R8(p, 104)
    eph.cic = R8(p, 112)
    eph.OMG0 = R8(p, 120)
    eph.cis = R8(p, 128)
    eph.i0 = R8(p, 136)
    eph.crc = R8(p, 144)
    eph.omg = R8(p, 152)
    eph.OMGd = R8(p, 160)
    eph.idot = R8(p, 168)
    Flags = U4(p, 176)
    eph.deln *= SC2RAD
    eph.i0 *= SC2RAD
    eph.idot *= SC2RAD
    eph.M0 *= SC2RAD
    eph.omg *= SC2RAD
    eph.OMG0 *= SC2RAD
    eph.OMGd *= SC2RAD
    eph.cic *= SC2RAD
    eph.cis *= SC2RAD
    eph.cuc *= SC2RAD
    eph.cus *= SC2RAD
    eph.fit = _fit(Flags, eph.iodc)
    eph.flag = Flags & 1
    eph.code = (Flags >> 1) & 3
    eph.svh = (Flags >> 4) & 127
    eph.sva = (Flags >> 11) & 15
    eph.A = sqrtA * sqrtA
    eph.toes = float(toe)
    eph.toc = gpst2time(eph.week, toc)
    eph.toe = gpst2time(eph.week, toe)
    eph.ttr = gpst2time(eph.week, tow)
    tracet(
        3,
        "RT17: DecodeGPSEphemeris(); SAT=%d, IODC=%d, IODE=%d, WEEK=%d.\n"
        % (sat, eph.iodc, eph.iode, eph.week),
    )
    if rt17.Week and rt17.Week != eph.week:
        tracet(
            2,
            "RT17: Currently set or assumed GPS week does not match received "
            "ephemeris week.\n",
        )
        tracet(
            2,
            "RT17: Set or assumed GPS week: %d  Received ephemeris week: %d\n"
            % (rt17.Week, eph.week),
        )
    if not rt17.Flags & M_WEEK_OPTION:
        if not rt17.Week or (rt17.Flags & M_WEEK_TIME) or eph.week > rt17.Week:
            if not rt17.Week:
                tracet(
                    2,
                    "RT17: Initial GPS WEEK number unknown; WEEK number %d assumed "
                    "for now.\n" % eph.week,
                )
            else:
                tracet(
                    2,
                    "RT17: Changing assumed week number from %d to %d.\n"
                    % (rt17.Week, eph.week),
                )
            rt17.Flags &= ~M_WEEK_TIME & 0xFFFFFFFF
            rt17.Flags |= M_WEEK_EPH
            rt17.Week = eph.week
    if "-EPHALL" not in raw.opt:
        if eph.iode == raw.nav.eph[sat - 1].iode:
            return 0
    eph.sat = sat
    raw.nav.eph[sat - 1] = eph
    raw.ephsat = sat
    return 2


def DecodeGSOF(raw) -> int:
    """
    Decode a General Serial Output Format (GSOF) message.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    rt17 = raw.rcv_data
    ret = 0
    UnwrapGenout(rt17)
    b = rt17.MessageBuffer
    p = 0
    InputLength = rt17.MessageLength
    while InputLength:
        if p + 1 >= MBUFF_LENGTH:
            break  # (C: reads past the message buffer, undefined)
        RecordType = b[p]
        RecordLength = b[p + 1]
        tracet(
            3,
            "RT17: Trimble packet type=0x40 (GENOUT), GSOF record type=%d (%s), "
            "Length=%d.\n"
            % (RecordType, GSOFTable.get(RecordType, "Unknown"), RecordLength),
        )
        f = {
            1: DecodeGSOF1,
            3: DecodeGSOF3,
            15: DecodeGSOF15,
            16: DecodeGSOF16,
            26: DecodeGSOF26,
            41: DecodeGSOF41,
        }.get(RecordType)
        if f:
            ret = f(raw, b, p)
        else:
            tracet(3, "RT17: GSOF message not processed.\n")
        RecordLength = (RecordLength + 2) & 0xFF
        p += RecordLength
        InputLength -= RecordLength
        if RecordLength == 0 or InputLength < 0:
            break  # (C: endless loop / reads past the message, undefined)
    return ret


def DecodeGSOF1(raw, b, p) -> int:
    """
    Decode a Position Time GSOF message.

    :param raw_t raw: receiver raw data control struct
    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    if b[p + 1] < 6:
        tracet(
            2,
            "RT17: GSOF Position Time message record length %d < 6 bytes. Record "
            "discarded.\n" % b[p + 1],
        )
    else:
        SetWeek(raw, I2(b, p + 6), I4(b, p + 2) * 0.001)
    return 0


def DecodeGSOF3(raw, b, p) -> int:
    """
    Decode an ECEF Position GSOF message.

    :param raw_t raw: receiver raw data control struct
    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    sta = raw.sta
    if b[p + 1] < 24:
        tracet(
            2,
            "RT17: GSOF ECEF Position record length %d < 24 bytes. Record "
            "discarded.\n" % b[p + 1],
        )
    else:
        sta.pos[0] = R8(b, p + 2)
        sta.pos[1] = R8(b, p + 10)
        sta.pos[2] = R8(b, p + 18)
        sta.del_[0] = sta.del_[1] = sta.del_[2] = 0.0
        sta.hgt = 0.0
        sta.deltype = 0
    return 5


def DecodeGSOF15(raw, b, p) -> int:
    """
    Decode a Receiver Serial Number GSOF message.

    :param raw_t raw: receiver raw data control struct
    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    if b[p + 1] < 15:
        tracet(
            2,
            "RT17: GSOF Receiver Serial Number record length %d < 15 bytes. Record "
            "discarded.\n" % b[p + 1],
        )
    else:
        raw.sta.recsno = "%u" % U4(b, p + 2)
    return 0


def DecodeGSOF16(raw, b, p) -> int:
    """
    Decode a Current Time GSOF message.

    :param raw_t raw: receiver raw data control struct
    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    if b[p + 1] < 9:
        tracet(
            2,
            "RT17: GSOF Current Time message record length %d < 9 bytes. Record "
            "discarded.\n" % b[p + 1],
        )
    elif b[p + 10] & 1:
        SetWeek(raw, I2(b, p + 6), I4(b, p + 2) * 0.001)
    return 0


def DecodeGSOF26(raw, b, p) -> int:
    """
    Decode a Position Time UTC GSOF message.

    :param raw_t raw: receiver raw data control struct
    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    if b[p + 1] < 6:
        tracet(
            2,
            "RT17: GSOF Position Time UTC message record length %d < 6 bytes. "
            "Record discarded.\n" % b[p + 1],
        )
    else:
        SetWeek(raw, I2(b, p + 6), I4(b, p + 2) * 0.001)
    return 0


def DecodeGSOF41(raw, b, p) -> int:
    """
    Decode a Base Position and Quality Indicator GSOF message.

    :param raw_t raw: receiver raw data control struct
    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    if b[p + 1] < 6:
        tracet(
            2,
            "RT17: GSOF Base Position and Quality Indicator message record length "
            "%d < 6 bytes. Record discarded.\n" % b[p + 1],
        )
    else:
        SetWeek(raw, I2(b, p + 6), I4(b, p + 2) * 0.001)
    return 0


def DecodeIONAndUTCData(raw) -> int:
    """
    Decode ion/UTC parameters.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    rt17 = raw.rcv_data
    p = rt17.PacketBuffer
    nav = raw.nav
    tracet(3, "RT17: DecodeIONAndUTCData, Length=%d.\n" % rt17.PacketLength)
    if rt17.PacketLength < 129:
        tracet(
            2,
            "RT17: RETSVDATA packet length %d < 129 bytes. GPS ION / UTC data "
            "packet discarded.\n" % rt17.PacketLength,
        )
        return -1
    week = GetWeek(raw, 0.0)
    for k in range(8):
        nav.ion_gps[k] = R8(p, 6 + 8 * k)
    nav.utc_gps[0] = R8(p, 70)
    nav.utc_gps[1] = R8(p, 78)
    nav.utc_gps[2] = R8(p, 86)
    nav.utc_gps[3] = float(week)
    nav.utc_gps[4] = R8(p, 94)
    return 9


def DecodeRawdata(raw) -> int:
    """
    Decode a RAWDATA packet sequence.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    rt17 = raw.rcv_data
    RecordType = rt17.MessageBuffer[4]
    tracet(
        3,
        "RT17: Trimble packet type=0x57 (RAWDATA), Recordtype=%d (%s), Length=%d.\n"
        % (RecordType, RawdataTable.get(RecordType, "Unknown"), rt17.MessageLength),
    )
    rif = UnwrapRawdata(rt17)
    if RecordType == 0:
        return DecodeType17(raw, rif)
    if RecordType == 7:
        return DecodeType29(raw)
    tracet(3, "RT17: Packet not processed.\n")
    return 0


def DecodeRetsvdata(raw) -> int:
    """
    Decode an SVDATA packet.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    rt17 = raw.rcv_data
    Subtype = rt17.PacketBuffer[4]
    tracet(
        3,
        "RT17: Trimble packet type=0x55 (RETSVDATA), Subtype=%d (%s), Length=%d.\n"
        % (Subtype, RetsvdataTable.get(Subtype, "Unknown"), rt17.PacketLength),
    )
    f = {
        1: DecodeGPSEphemeris,
        3: DecodeIONAndUTCData,
        9: DecodeGLONASSEphemeris,
        11: DecodeGalileoEphemeris,
        14: DecodeQZSSEphemeris,
        21: DecodeBeidouEphemeris,
    }.get(Subtype)
    if f is None:
        tracet(3, "RT17: Packet not processed.\n")
        return 0
    return f(raw)


def traceobs(level: int, obs, n: int):
    """
    Trace observation data.

    :param int level: trace level
    :param list obs: observation records
    :param int n: number of items
    """
    if (  # pylint: disable=protected-access
        not _cmn._trace_fp or level > _cmn._trace_level
    ):
        return
    s = ""
    for i in range(n):
        o = obs[i]
        s += (
            " (%2d) %s %-3s rcv%d %13.3f %13.3f %13.3f %13.3f %d %d %d %d "
            "%3.4f %3.3f %3.1f %3.1f\n"
            % (
                i + 1,
                time2str(o.time, 3),
                satno2id(o.sat),
                o.rcv,
                o.L[0],
                o.L[1],
                o.P[0],
                o.P[1],
                o.LLI[0],
                o.LLI[1],
                o.code[0],
                o.code[1],
                o.Lstd[0],
                o.Pstd[0],
                o.SNR[0],
                o.SNR[1],
            )
        )
    with _cmn._trace_lock:  # pylint: disable=protected-access
        _cmn._trace_fp.write(s)  # pylint: disable=protected-access


def DecodeType17(raw, rif: int) -> int:
    """
    Decode real-time survey data (record type 17).

    :param raw_t raw: receiver raw data control struct
    :param int rif: record interpretation flags
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    rt17 = raw.rcv_data
    b = rt17.MessageBuffer
    p = 0
    tow = R8(b, p) * 0.001
    p += 8
    p += 8  # clock offset (applied only in RTK_DISABLED code)
    Week = GetWeek(raw, tow)
    Time = gpst2time(Week, tow)
    nsat = U1(b, p)
    p += 1
    n = 0
    i = 0
    while i < nsat and i < MAXOBS:
        i += 1
        obs = obsd_t()
        raw.obs.data[n] = obs
        obs.time = Time.copy()
        if rif & M_CONCISE:
            prn = U1(b, p)
            Flags1 = U1(b, p + 1)
            Flags2 = U1(b, p + 2)
            p += 6
            if Flags1 & (1 << 6):
                obs.SNR[0] = U1(b, p) * 0.25
                p += 1
                obs.P[0] = R8(b, p)
                p += 8
                if Flags1 & (1 << 4):
                    obs.L[0] = -R8(b, p)
                p += 8
                obs.D[0] = R4(b, p)
                p += 4
            if Flags1 & 1:
                obs.SNR[1] = U1(b, p) * 0.25
                p += 1
                if Flags1 & (1 << 5):
                    obs.L[1] = -R8(b, p)
                p += 8
                if Flags1 & (1 << 5):
                    obs.P[1] = obs.P[0] + R4(b, p)
                p += 4
            if rif & M_ENHANCED:
                p += 3
        else:
            prn = U1(b, p)
            Flags1 = U1(b, p + 1)
            Flags2 = U1(b, p + 2)
            FlagStatus = U1(b, p + 3)
            p += 8
            if not FlagStatus & 1:
                return 0
            if Flags1 & (1 << 6):
                obs.SNR[0] = f32(R8(b, p))
                p += 8
                obs.P[0] = R8(b, p)
                p += 8
                if Flags1 & (1 << 4):
                    obs.L[0] = -R8(b, p)
                p += 8
                obs.D[0] = f32(R8(b, p))
                p += 8
                p += 8
            if Flags1 & 1:
                obs.SNR[1] = f32(R8(b, p))
                p += 8
                if Flags1 & (1 << 5):
                    obs.L[1] = -R8(b, p)
                p += 8
                if Flags1 & (1 << 5):
                    obs.P[1] = obs.P[0] + R8(b, p)
                p += 8
            if rif & M_ENHANCED:
                p += 4
                obs.D[1] = f32(R8(b, p))
                p += 8
        obs.code[0] = (
            CODE_NONE if obs.P[0] == 0.0 else (CODE_L1P if Flags2 & 1 else CODE_L1C)
        )
        obs.code[1] = (
            CODE_NONE
            if obs.P[1] == 0.0
            else (CODE_L2W if Flags2 & 4 else CODE_L2P if Flags2 & 2 else CODE_L2C)
        )
        if Flags1 & 2:
            obs.LLI[0] |= 1
        if Flags1 & 4:
            obs.LLI[1] |= 1
        if (Flags2 & 4) and obs.P[1] != 0.0:
            obs.LLI[1] |= 4
        obs.sat = satno(SYS_GPS, prn)
        if not obs.sat:
            tracet(2, "RT17: Satellite number error, PRN=%d.\n" % prn)
            continue
        n += 1
    raw.time = Time
    raw.obs.n = n
    if n > 0:
        tracet(2, "RT17: Observations output:\n")
        traceobs(2, raw.obs.data, raw.obs.n)
    return 1 if n > 0 else 0


def DecodeType29(raw) -> int:
    """
    Decode enhanced position data (record type 29).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.rcv_data.MessageBuffer
    if b[0] < 7:
        tracet(
            2,
            "RT17: Enhanced Position record block #1 length %d < 7 bytes. Record "
            "discarded.\n" % b[0],
        )
    else:
        SetWeek(raw, I2(b, 1), I4(b, 3) * 0.001)
    return 0


def GetWeek(raw, Tow: float) -> int:
    """
    Get the GPS week number for a time of week.

    :param raw_t raw: receiver raw data control struct
    :param float Tow: time of week (ms)
    :return: GPS week number
    :rtype: int
    """
    rt17 = raw.rcv_data
    if rt17.Flags & M_WEEK_OPTION:
        if (Tow and rt17.Tow) and Tow < rt17.Tow:
            tracet(
                2,
                "RT17: GPS WEEK rolled over from %d to %d.\n"
                % (rt17.Week, rt17.Week + 1),
            )
            rt17.Week += 1
        if Tow != 0.0:
            rt17.Tow = Tow
    elif not rt17.Flags & M_WEEK_SCAN:
        k = raw.opt.find("-WEEK=")
        rt17.Flags |= M_WEEK_SCAN
        if k >= 0:
            Week = scan_int(raw.opt[k:], "-WEEK=", 0)
            Week = max(min(Week, (1 << 63) - 1), -(1 << 63))
            Week = ((Week + (1 << 31)) & 0xFFFFFFFF) - (1 << 31)
            if Week <= 0:
                tracet(0, "RT17: Invalid -WEEK=n receiver option value.\n")
            else:
                rt17.Week = Week
                rt17.Flags |= M_WEEK_OPTION
                tracet(
                    2, "RT17: Initial GPS WEEK explicitly set to %d by user.\n" % Week
                )
    Week = rt17.Week
    if not Week and not rt17.Flags & (M_WEEK_OPTION | M_WEEK_EPH):
        if raw.time.time == 0 and raw.time.sec == 0.0:
            raw.time = timeget()
        Week = time2gpst(raw.time)[1]
        if Tow != 0.0:
            raw.time = gpst2time(Week, Tow)
        rt17.Week = Week
        rt17.Flags |= M_WEEK_TIME
        tracet(
            2,
            "RT17: Initial GPS WEEK number unknown; WEEK number %d assumed for "
            "now.\n" % Week,
        )
    return Week


def SetWeek(raw, Week: int, Tow: float):
    """
    Set the GPS week number.

    :param raw_t raw: receiver raw data control struct
    :param int Week: GPS week number
    :param float Tow: time of week (ms)
    """
    rt17 = raw.rcv_data
    if not rt17.Flags & M_WEEK_OPTION:
        if rt17.Week:
            if Week != rt17.Week:
                if Week == rt17.Week + 1:
                    tracet(
                        2,
                        "RT17: GPS WEEK rolled over from %d to %d.\n"
                        % (rt17.Week, Week),
                    )
                else:
                    tracet(
                        2, "RT17: GPS WEEK changed from %d to %d.\n" % (rt17.Week, Week)
                    )
        else:
            tracet(2, "RT17: GPS WEEK initially set to %d.\n" % Week)
        rt17.Week = Week
    if Week and Tow != 0.0:
        raw.time = gpst2time(Week, Tow)


def SyncPacket(rt17, data: int) -> bool:
    """
    Synchronize the raw data stream to the start of an RT17 packet.

    :param rt17_t rt17: RT17 decoder memory
    :param int data: data byte (0-255)
    :return: True if the start of a packet was found
    :rtype: bool
    """
    pb = rt17.PacketBuffer
    pb[0] = pb[1]
    pb[1] = pb[2]
    pb[2] = pb[3]
    pb[3] = data
    t = pb[2]
    return pb[0] == STX and data != 0 and t in (GENOUT, RAWDATA, RETSVDATA)


def UnwrapGenout(rt17):
    """
    Reassemble GENOUT packets by removing the packet headers.

    :param rt17_t rt17: RT17 decoder memory
    """
    b = rt17.MessageBuffer
    pi = po = 0
    total = rt17.MessageLength
    out = 0
    while total > 0:
        inl = b[pi + 3] + 6
        outl = b[pi + 3] - 3
        if outl < 0:
            break  # (C: memmove of ~4 GB, crashes)
        b[po : po + outl] = b[pi + 7 : pi + 7 + outl]
        pi += inl
        po += outl
        out += outl
        total -= inl
    rt17.MessageBytes = rt17.MessageLength = out


def UnwrapRawdata(rt17) -> int:
    """
    Reassemble RAWDATA packets by removing the packet headers.

    :param rt17_t rt17: RT17 decoder memory
    :return: record interpretation flags
    :rtype: int
    """
    b = rt17.MessageBuffer
    pi = po = 0
    total = rt17.MessageLength
    out = 0
    rif = b[7]
    while total > 0:
        if b[pi + 7] != rif:
            tracet(
                2,
                "RT17: Inconsistent Record Interpretation Flags within a single "
                "RAWDATA message.\n",
            )
        inl = b[pi + 3] + 6
        outl = b[pi + 3] - 4
        if outl < 0:
            break  # (C: memmove of ~4 GB, crashes)
        b[po : po + outl] = b[pi + 8 : pi + 8 + outl]
        pi += inl
        po += outl
        out += outl
        total -= inl
    rt17.MessageBytes = rt17.MessageLength = out
    return rif
