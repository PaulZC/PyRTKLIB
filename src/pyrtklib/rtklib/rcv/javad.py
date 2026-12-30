"""
javad.py

Python port of rcv/javad.c (rtklibexplorer RTKLIB 2.5.1): JAVAD GREIS
receiver dependent functions.

Messages: ~~ :: RD SI NN GE NE EN WE QE CN IE UO IO GD QD gd qd lD WD TC,
``R* r* *R *r P* p* *P *p D* *d E* *E F*`` (almanac and other UTC messages are
recognised but not decoded, as in the C code).

Options (raw.opt): -EPHALL -GL1W -GL1X -GL2X -RL1P -RL2C -JL1Z -JL1X -NOET
-GALINAV -GALFNAV

Copyright (C) 2011-2020 T.Takasu (BSD-2-Clause). Python port for PyRTKLIB.
"""

import struct

from pyrtklib.rtklib.rcv import fgetc, fread
from pyrtklib.rtklib.rcv._common import I1, I2, I4, U1, U2, U4, cdiv, fdiv, i32
from pyrtklib.rtklib.rcvraw import decode_frame, decode_glostr
from pyrtklib.rtklib.rtkcmn import (
    adjgpsweek,
    bdt2time,
    code2freq,
    code2idx,
    epoch2time,
    f32,
    getbitu,
    gpst2time,
    gpst2utc,
    satno,
    satsys,
    setbitu,
    time2epoch,
    time2gpst,
    time2str,
    timeadd,
    timediff,
    trace,
    utc2gpst,
)
from pyrtklib.rtklib.rtklib_h import *  # pylint: disable=wildcard-import,unused-wildcard-import

PREAMB_CNAV = 0x8B
_NF = NFREQ + NEXOBS


def ISTXT(c: int) -> bool:
    """
    Test for a text character of a message ID.

    :param int c: character code
    :return: True if the character is valid
    :rtype: bool
    """
    return 0x30 <= c <= 0x7E


def ISHEX(c: int) -> bool:
    """
    Test for an upper case hexadecimal digit.

    :param int c: character code
    :return: True if the character is a digit
    :rtype: bool
    """
    return 0x30 <= c <= 0x39 or 0x41 <= c <= 0x46


def ROT_LEFT(v: int) -> int:
    """
    Rotate a byte left by two bits.

    :param int v: value
    :return: rotated value
    :rtype: int
    """
    return ((v << 2) | (v >> 6)) & 0xFF


def R4(b, p) -> float:
    """
    Get a single precision number from a buffer, with a quiet NaN read as 0.0.

    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: float
    """
    if U4(b, p) == 0x7FC00000:
        return 0.0
    return struct.unpack_from("<f", b, p)[0]


def R8(b, p) -> float:
    """
    Get a double precision number from a buffer, with a quiet NaN read as 0.0.

    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: float
    """
    if U4(b, p + 4) == 0x7FF80000 and U4(b, p) == 0:
        return 0.0
    return struct.unpack_from("<d", b, p)[0]


def decodelen(buff, p: int) -> int:
    """
    Decode message length.

    :param bytearray buff: data buffer
    :param int p: offset of the field in the buffer
    :return: message body length (0: error)
    :rtype: int
    """
    if not ISHEX(buff[p]) or not ISHEX(buff[p + 1]) or not ISHEX(buff[p + 2]):
        return 0
    return int(bytes(buff[p : p + 3]).decode("ascii"), 16)


def is_meas(sig: str) -> bool:
    """
    Test measurement data.

    :param str sig: signal character of the message ID
    :return: True for a measurement signal
    :rtype: bool
    """
    return sig in ("c", "C", "1", "2", "3", "5", "l")


_CODES = (  # c/C 1 2 3 5 l
    (CODE_L1C, CODE_L1W, CODE_L2W, CODE_L2X, CODE_L5X, CODE_L1X),  # GPS
    (CODE_L1C, CODE_L1Z, CODE_L6X, CODE_L2X, CODE_L5X, CODE_L1X),  # QZS
    (CODE_L1C, 0, 0, 0, CODE_L5X, 0),  # SBS
    (CODE_L1X, CODE_L8X, CODE_L7X, CODE_L6X, CODE_L5X, 0),  # GAL
    (CODE_L1C, CODE_L1P, CODE_L2P, CODE_L2C, CODE_L3X, 0),  # GLO
    (CODE_L2I, 0, CODE_L7I, CODE_L6I, CODE_L5X, CODE_L1X),  # BDS
    (0, 0, 0, 0, CODE_L5X, 0),  # IRN
)
_SIGI = {"c": 0, "C": 0, "1": 1, "2": 2, "3": 3, "5": 4, "l": 5}
_SYSJ = {
    SYS_GPS: 0,
    SYS_QZS: 1,
    SYS_SBS: 2,
    SYS_GAL: 3,
    SYS_GLO: 4,
    SYS_CMP: 5,
    SYS_IRN: 6,
}


def sig2idx(sys: int, sig: str):
    """
    Convert a signal character to frequency index and code.

    :param int sys: satellite system (``SYS_???``)
    :param str sig: signal character
    :return: (frequency index (-1: not used), observation code)
    :rtype: tuple
    """
    i = _SIGI.get(sig)
    j = _SYSJ.get(sys)
    if i is None or j is None:
        return -1, 0
    code = _CODES[j][i]
    if not code:
        return -1, code
    idx = code2idx(sys, code)
    return (idx if idx < NFREQ else -1), code


def checkpri(sys: int, code: int, opt: str, idx: int) -> int:
    """
    Check the code priority and get the frequency index.

    :param int sys: satellite system (``SYS_???``)
    :param int code: observation code (``CODE_???``)
    :param str opt: receiver or file dependent options
    :param int idx: frequency index
    :return: frequency index (-1: not used)
    :rtype: int
    """
    nex = NEXOBS
    if sys == SYS_GPS:
        if "-GL1W" in opt and idx == 0:
            return 0 if code == CODE_L1W else -1
        if "-GL1X" in opt and idx == 0:
            return 0 if code == CODE_L1X else -1
        if "-GL2X" in opt and idx == 1:
            return 1 if code == CODE_L2X else -1
        if code == CODE_L1W:
            return -1 if nex < 1 else NFREQ
        if code == CODE_L2X:
            return -1 if nex < 2 else NFREQ + 1
        if code == CODE_L1X:
            return -1 if nex < 3 else NFREQ + 2
    elif sys == SYS_GLO:
        if "-RL1P" in opt and idx == 0:
            return 0 if code == CODE_L1P else -1
        if "-RL2C" in opt and idx == 1:
            return 1 if code == CODE_L2C else -1
        if code == CODE_L1P:
            return -1 if nex < 1 else NFREQ
        if code == CODE_L2C:
            return -1 if nex < 2 else NFREQ + 1
    elif sys == SYS_QZS:
        if "-JL1Z" in opt and idx == 0:
            return 0 if code == CODE_L1Z else -1
        if "-JL1X" in opt and idx == 0:
            return 0 if code == CODE_L1X else -1
        if code == CODE_L1Z:
            return -1 if nex < 1 else NFREQ
        if code == CODE_L1X:
            return -1 if nex < 2 else NFREQ + 1
    return idx


def checksum(buff, len_: int) -> bool:
    """
    Checksum.

    :param bytearray buff: data buffer
    :param int len_: length
    :return: True if the checksum is correct
    :rtype: bool
    """
    cs = 0
    for i in range(len_ - 1):
        cs = ROT_LEFT(cs) ^ buff[i]
    cs = ROT_LEFT(cs)
    return cs == buff[len_ - 1]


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


def settag(data, time) -> int:
    """
    Set time tag.

    :param obsd_t data: observation record
    :param gtime_t time: time
    :return: 1 if the time was set or matches, otherwise 0
    :rtype: int
    """
    if data.time.time != 0 and abs(timediff(data.time, time)) > 5e-4:
        trace(
            2,
            "time inconsistent: time=%s %s sat=%2d\n"
            % (time2str(data.time, 4), time2str(time, 4), data.sat),
        )
        return 0
    data.time = time
    return 1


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
        for j in range(_NF):
            d.L[j] = d.P[j] = 0.0
            d.D[j] = d.SNR[j] = 0.0
            d.LLI[j] = 0
            d.code[j] = CODE_NONE
    for i in range(MAXSAT):
        raw.prCA[i] = raw.dpCA[i] = 0.0
    return 1 if n > 0 else 0


def _add(raw, s):
    if raw.outtype:
        raw.msgtype += s


def decode_RT(raw) -> int:
    """
    Decode [~~] receiver time.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    if not checksum(raw.buff, raw.len):
        trace(2, "javad RT error: len=%d\n" % raw.len)
        return -1
    if raw.len < 10:
        trace(2, "javad RT length error: len=%d\n" % raw.len)
        return -1
    raw.tod = i32(U4(raw.buff, 5))
    if raw.time.time == 0:
        return 0
    time = raw.time
    if raw.tbase >= 1:
        time = gpst2utc(time)
    time = adjday(time, raw.tod * 0.001)
    if raw.tbase >= 1:
        time = utc2gpst(time)
    raw.time = time
    trace(3, "decode_RT: time=%s\n" % time2str(time, 3))
    _add(raw, " %s" % time2str(time, 3))
    return flushobuf(raw)


def decode_ET(raw) -> int:
    """
    Decode [::] epoch time.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    if not checksum(raw.buff, raw.len):
        trace(2, "javad ET checksum error: len=%d\n" % raw.len)
        return -1
    if raw.len < 10:
        trace(2, "javad ET length error: len=%d\n" % raw.len)
        return -1
    if raw.tod != i32(U4(raw.buff, 5)):
        trace(2, "javad ET inconsistent tod: tod=%d %d\n" % (raw.tod, U4(raw.buff, 5)))
        return -1
    raw.tod = -1
    return flushobuf(raw)


def decode_RD(raw) -> int:
    """
    Decode [RD] receiver date.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 5
    if not checksum(b, raw.len):
        trace(2, "javad RD checksum error: len=%d\n" % raw.len)
        return -1
    if raw.len < 11:
        trace(2, "javad RD length error: len=%d\n" % raw.len)
        return -1
    ep = [float(U2(b, p)), float(U1(b, p + 2)), float(U1(b, p + 3)), 0.0, 0.0, 0.0]
    raw.tbase = U1(b, p + 4)
    _add(raw, " %04.0f/%02.0f/%02.0f base=%d" % (ep[0], ep[1], ep[2], raw.tbase))
    if raw.tod < 0:
        trace(2, "javad RD lack of preceding RT\n")
        return 0
    raw.time = timeadd(epoch2time(ep), raw.tod * 0.001)
    if raw.tbase >= 1:
        raw.time = utc2gpst(raw.time)
    trace(3, "decode_RD: time=%s\n" % time2str(raw.time, 3))
    return 0


def decode_SI(raw) -> int:
    """
    Decode [SI] satellite indices.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 5
    if not checksum(b, raw.len):
        trace(2, "javad SI checksum error: len=%d\n" % raw.len)
        return -1
    raw.obuf.n = raw.len - 6
    i = 0
    while i < raw.obuf.n and i < MAXOBS:
        usi = U1(b, p)
        p += 1
        if usi <= 0:
            sat = 0
        elif usi <= 37:
            sat = satno(SYS_GPS, usi)
        elif usi <= 70:
            sat = 255
        elif usi <= 119:
            sat = satno(SYS_GAL, usi - 70)
        elif usi <= 142:
            sat = satno(SYS_SBS, usi)
        elif usi <= 192:
            sat = 0
        elif usi <= 197:
            sat = satno(SYS_QZS, usi)
        elif usi <= 210:
            sat = 0
        elif usi <= 240:
            sat = satno(SYS_CMP, usi - 210)
        elif usi <= 247:
            sat = satno(SYS_IRN, usi - 240)
        else:
            sat = 0
        raw.obuf.data[i].time = raw.time
        raw.obuf.data[i].sat = sat
        if sat == 255:
            raw.freqn[i] = usi - 45
        i += 1
    trace(4, "decode_SI: nsat=raw->obuf.n\n")
    _add(raw, " nsat=%2d" % raw.obuf.n)
    return 0


def decode_NN(raw) -> int:
    """
    Decode [NN] GLONASS satellite system numbers.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 5
    if not checksum(b, raw.len):
        trace(2, "javad NN checksum error: len=%d\n" % raw.len)
        return -1
    index = []
    i = 0
    while i < raw.obuf.n and i < MAXOBS:
        if raw.obuf.data[i].sat == 255:
            index.append(i)
        i += 1
    ns = raw.len - 6
    for i in range(min(ns, len(index))):
        slot = U1(b, p)
        p += 1
        raw.obuf.data[index[i]].sat = satno(SYS_GLO, slot)
    _add(raw, " nsat=%2d" % ns)
    return 0


def _unsupported(name):
    def f(raw):  # pylint: disable=unused-argument
        trace(3, "javad %s unsupported\n" % name)
        return 0

    return f


def decode_eph(raw, sys) -> int:
    """
    Decode GPS/Galileo/QZSS/BeiDou ephemeris.

    :param raw_t raw: receiver raw data control struct
    :param int sys: satellite system (``SYS_???``)
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 5
    eph = eph_t()
    set_ = 0
    eph_sel = 3
    trace(3, "decode_eph: sys=%2d prn=%3d\n" % (sys, U1(b, p)))
    if "-GALINAV" in raw.opt:
        eph_sel = 1
    if "-GALFNAV" in raw.opt:
        eph_sel = 2
    prn = U1(b, p)
    tow = i32(U4(b, p + 1))
    flag = U1(b, p + 5)
    eph.iodc = I2(b, p + 6)
    toc = float(I4(b, p + 8))
    eph.sva = I1(b, p + 12)
    eph.svh = U1(b, p + 13)
    week = I2(b, p + 14)
    eph.tgd[0] = R4(b, p + 16)
    eph.f2 = R4(b, p + 20)
    eph.f1 = R4(b, p + 24)
    eph.f0 = R4(b, p + 28)
    eph.toes = float(I4(b, p + 32))
    eph.iode = I2(b, p + 36)
    p += 38
    sqrtA = R8(b, p)
    eph.e = R8(b, p + 8)
    eph.M0 = R8(b, p + 16) * SC2RAD
    eph.OMG0 = R8(b, p + 24) * SC2RAD
    eph.i0 = R8(b, p + 32) * SC2RAD
    eph.omg = R8(b, p + 40) * SC2RAD
    p += 48
    eph.deln = R4(b, p) * SC2RAD
    eph.OMGd = R4(b, p + 4) * SC2RAD
    eph.idot = R4(b, p + 8) * SC2RAD
    eph.crc = R4(b, p + 12)
    eph.crs = R4(b, p + 16)
    eph.cuc = R4(b, p + 20)
    eph.cus = R4(b, p + 24)
    eph.cic = R4(b, p + 28)
    eph.cis = R4(b, p + 32)
    p += 36
    eph.A = sqrtA * sqrtA
    _add(
        raw,
        " prn=%3d iode=%3d iodc=%3d toes=%6.0f" % (prn, eph.iode, eph.iodc, eph.toes),
    )
    if sys in (SYS_GPS, SYS_QZS, SYS_IRN):
        sat = satno(sys, prn)
        if not sat:
            trace(2, "javad ephemeris satellite error: sys=%d prn=%d\n" % (sys, prn))
            return -1
        eph.flag = (flag >> 1) & 1
        eph.code = (flag >> 2) & 3
        eph.fit = float(flag & 1)
        eph.week = adjgpsweek(week)
        eph.toe = gpst2time(eph.week, eph.toes)
        tt = timediff(eph.toe, raw.time)
        if tt < -302400.0:
            eph.week += 1
        elif tt > 302400.0:
            eph.week -= 1
        eph.toe = gpst2time(eph.week, eph.toes)
        eph.toc = gpst2time(eph.week, toc)
        eph.ttr = adjweek(eph.toe, tow)
    elif sys == SYS_GAL:
        sat = satno(sys, prn)
        if not sat:
            trace(2, "javad ephemeris satellite error: sys=%d prn=%d\n" % (sys, prn))
            return -1
        eph.tgd[0] = R4(b, p)
        eph.tgd[1] = R4(b, p + 4)
        navtype = U1(b, p + 8 + 13)
        set_ = 1 if navtype == 1 else 0
        if not (eph_sel & 1) and set_ == 0:
            return 0
        if not (eph_sel & 2) and set_ == 1:
            return 0
        eph.code = ((1 << 1) + (1 << 8)) if set_ else ((1 << 0) + (1 << 2) + (1 << 9))
        eph.week = week + 1024
        eph.toe = gpst2time(eph.week, eph.toes)
        tt = timediff(eph.toe, raw.time)
        if tt < -302400.0:
            eph.week += 1
        elif tt > 302400.0:
            eph.week -= 1
        eph.toe = gpst2time(eph.week, eph.toes)
        eph.toc = gpst2time(eph.week, toc)
        eph.ttr = adjweek(eph.toe, tow)
    elif sys == SYS_CMP:
        sat = satno(sys, prn)
        if not sat:
            trace(2, "javad ephemeris satellite error: sys=%d prn=%d\n" % (sys, prn))
            return -1
        eph.tgd[1] = R4(b, p)
        sigtype = U1(b, p + 4)
        eph.code = (
            1 if sigtype == 0 else (3 if sigtype == 1 else (5 if sigtype == 2 else 0))
        )
        eph.week = week
        eph.toe = bdt2time(week, eph.toes)
        eph.toc = bdt2time(week, toc)
        eph.ttr = adjweek(eph.toe, tow)
    else:
        return 0
    if "-EPHALL" not in raw.opt:
        o = raw.nav.eph[sat - 1 + MAXSAT * set_]
        if (
            timediff(o.toe, eph.toe) == 0.0
            and o.iode == eph.iode
            and o.iodc == eph.iodc
        ):
            return 0
    eph.sat = sat
    raw.nav.eph[sat - 1] = eph  # (sic) C stores all sets at sat-1
    raw.ephsat = sat
    raw.ephset = set_
    return 2


def _ephmsg(name, minlen, sys, errname=None):
    def f(raw):
        if not checksum(raw.buff, raw.len):
            trace(2, "javad %s checksum error: len=%d\n" % (name, raw.len))
            return -1
        if raw.len < minlen:
            trace(2, "javad %s length error: len=%d\n" % (errname or name, raw.len))
            return -1
        return decode_eph(raw, sys)

    return f


decode_GE = _ephmsg("GE", 128, SYS_GPS)
decode_EN = _ephmsg("EN", 150, SYS_GAL)
decode_QE = _ephmsg("QE", 128, SYS_QZS)
decode_CN = _ephmsg("CN", 133, SYS_CMP, "QE")
decode_IE = _ephmsg("IE", 129, SYS_IRN)


def decode_NE(raw) -> int:
    """
    Decode [NE] GLONASS ephemeris.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 5
    geph = geph_t()
    if not checksum(b, raw.len):
        trace(2, "javad NE checksum error: len=%d\n" % raw.len)
        return -1
    if raw.len >= 85:
        prn = U1(b, p)
        geph.frq = I1(b, p + 1)
        tk = I4(b, p + 4)
        tb = I4(b, p + 8)
        geph.svh = U1(b, p + 12) & 1
        geph.age = U1(b, p + 13)
        p += 15
        geph.pos[0] = R8(b, p) * 1e3
        geph.pos[1] = R8(b, p + 8) * 1e3
        geph.pos[2] = R8(b, p + 16) * 1e3
        p += 24
        geph.vel[0] = R4(b, p) * 1e3
        geph.vel[1] = R4(b, p + 4) * 1e3
        geph.vel[2] = R4(b, p + 8) * 1e3
        geph.acc[0] = R4(b, p + 12) * 1e3
        geph.acc[1] = R4(b, p + 16) * 1e3
        geph.acc[2] = R4(b, p + 20) * 1e3
        p += 24 + 8
        geph.taun = R4(b, p)
        geph.gamn = R4(b, p + 4)
        p += 8
    else:
        trace(2, "javad NE length error: len=%d\n" % raw.len)
        return -1
    if raw.len >= 93:
        geph.dtaun = R4(b, p)
        geph.sva = U1(b, p + 4)
    _add(raw, " prn=%2d frq=%2d tk=%6d tb=%4d" % (prn, geph.frq, tk, tb))
    geph.sat = satno(SYS_GLO, prn)
    if not geph.sat:
        trace(2, "javad NE satellite error: prn=%d\n" % prn)
        return 0
    if raw.time.time == 0:
        return 0
    geph.iode = cdiv(tb, 900) & 0x7F
    geph.toe = utc2gpst(adjday(raw.time, tb - 10800.0))
    geph.tof = utc2gpst(adjday(raw.time, tk - 10800.0))
    tt = timediff(raw.time, geph.toe)
    if abs(tt) > 3600.0:
        trace(3, "javad NE illegal toe: prn=%2d tt=%6.0f\n" % (prn, tt))
        return 0
    o = raw.nav.geph[prn - 1]
    if o.toe.time and geph.frq != o.frq:
        trace(
            2,
            "javad NE glonass fcn changed: prn=%2d fcn=%2d->%2d\n"
            % (prn, o.frq, geph.frq),
        )
        return -1
    if "-EPHALL" not in raw.opt:
        if abs(timediff(geph.toe, o.toe)) < 1.0 and geph.svh == o.svh:
            return 0
    raw.nav.geph[prn - 1] = geph
    raw.ephsat = geph.sat
    return 2


def decode_WE(raw) -> int:
    """
    Decode [WE] SBAS ephemeris.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 5
    seph = seph_t()
    if not checksum(b, raw.len):
        trace(2, "javad WE checksum error: len=%d\n" % raw.len)
        return -1
    if raw.len < 44:
        trace(2, "javad WE length error: len=%d\n" % raw.len)
        return -1
    prn = U1(b, p)
    seph.sva = U1(b, p + 3)
    tod = U4(b, p + 4)
    p += 8
    for i in range(3):
        seph.pos[i] = R8(b, p)
        p += 8
    for i in range(3):
        seph.vel[i] = R4(b, p)
        p += 4
    for i in range(3):
        seph.acc[i] = R4(b, p)
        p += 4
    seph.af0 = R4(b, p)
    seph.af1 = R4(b, p + 4)
    tow = U4(b, p + 8)
    week = U2(b, p + 12)
    _add(raw, " prn=%3d tod=%6u" % (prn, tod))
    seph.sat = satno(SYS_SBS, prn)
    if not seph.sat:
        trace(2, "javad WE satellite error: prn=%d\n" % prn)
        return -1
    seph.tof = gpst2time(adjgpsweek(week), float(tow))
    seph.t0 = adjday(seph.tof, float(tod))
    if "-EPHALL" not in raw.opt:
        o = raw.nav.seph[prn - MINPRNSBS]
        if abs(timediff(seph.t0, o.t0)) < 1.0 and seph.sva == o.sva:
            return 0
    raw.nav.seph[prn - MINPRNSBS] = seph
    raw.ephsat = seph.sat
    return 2


def decode_UO(raw) -> int:
    """
    Decode [UO] GPS UTC time parameters.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 5
    if not checksum(b, raw.len):
        trace(2, "javad UO checksum error: len=%d\n" % raw.len)
        return -1
    if raw.len < 29:
        trace(2, "javad UO length error: len=%d\n" % raw.len)
        return -1
    raw.nav.utc_gps[0] = R8(b, p)
    raw.nav.utc_gps[1] = R4(b, p + 8)
    raw.nav.utc_gps[2] = float(U4(b, p + 12))
    raw.nav.utc_gps[3] = float(adjgpsweek(U2(b, p + 16)))
    raw.nav.utc_gps[4] = float(I1(b, p + 18))
    return 9


def decode_IO(raw) -> int:
    """
    Decode [IO] ionospheric parameters.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    if not checksum(b, raw.len):
        trace(2, "javad IO checksum error: len=%d\n" % raw.len)
        return -1
    if raw.len < 44:
        trace(2, "javad IO length error: len=%d\n" % raw.len)
        return -1
    p = 5 + 6
    for i in range(8):
        raw.nav.ion_gps[i] = R4(b, p)
        p += 4
    return 9


def decode_L1eph(sat, raw) -> int:
    """
    Decode L1 ephemeris.

    :param int sat: satellite number
    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    eph = eph_t()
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


def adj_utcweek(time, utc):
    """
    Convert the 8-bit week of the UTC parameters to the full week.

    :param gtime_t time: time
    :param list utc: UTC parameters
    """
    _tow, week = time2gpst(time)
    utc[3] += cdiv(week, 256) * 256
    if utc[3] < week - 127:
        utc[3] += 256.0
    elif utc[3] > week + 127:
        utc[3] -= 256.0
    utc[5] += utc[3] / 256 * 256
    if utc[5] < utc[3] - 127:
        utc[5] += 256.0
    elif utc[5] > utc[3] + 127:
        utc[5] -= 256.0


def decode_L1ionutc(sat, raw) -> int:
    """
    Decode L1 ION/UTC parameters.

    :param int sat: satellite number
    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    ion = [0.0] * 8
    utc = [0.0] * 8
    sys = satsys(sat)[0]
    if not decode_frame(raw.subfrm[sat - 1], sys, None, None, ion, utc):
        return 0
    adj_utcweek(raw.time, utc)
    if sys == SYS_QZS:
        raw.nav.ion_qzs[0:8] = ion
        raw.nav.utc_qzs[0:8] = utc
    else:
        raw.nav.ion_gps[0:8] = ion
        raw.nav.utc_gps[0:8] = utc
    return 9


def decode_L1nav(buff, p, len_, sat, raw) -> int:
    """
    Decode L1 NAV data.

    :param bytearray buff: data buffer
    :param int p: offset of the field in the buffer
    :param int len_: length
    :param int sat: satellite number
    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    sys = satsys(sat)[0]
    if sys not in (SYS_GPS, SYS_QZS):
        trace(2, "navigation subframe system error: sat=%d\n" % sat)
        return -1
    if len_ < 10:
        trace(2, "navigation subframe length error: len=%d\n" % len_)
        return -1
    subfrm = bytearray(30)
    for i in range(10):
        setbitu(subfrm, 24 * i, 24, U4(buff, p + 4 * i) >> 6)
    id_ = getbitu(subfrm, 43, 3)
    if id_ < 1 or id_ > 5:
        trace(2, "navigation subframe format error: sat=%d id=%d\n" % (sat, id_))
        return -1
    raw.subfrm[sat - 1][(id_ - 1) * 30 : id_ * 30] = subfrm
    if id_ == 3:
        return decode_L1eph(sat, raw)
    if id_ in (4, 5):
        return decode_L1ionutc(sat, raw)
    return 0


def _decode_cnav(buff, p, len_, sat, name) -> int:
    trace(3, "decode_%snav len=%2d sat=%2d L5 CNAV\n" % (name[:2], len_, sat))
    msg = bytearray(1024)
    for i in range(len_):
        for j in range(4):
            msg[3 - j + i * 4] = buff[p + j + i * 4]
    preamb = getbitu(msg, 0, 8)
    prn = getbitu(msg, 8, 6)
    msgid = getbitu(msg, 14, 6)
    tow = getbitu(msg, 20, 17)
    alert = getbitu(msg, 37, 1)
    if preamb != PREAMB_CNAV:
        trace(
            2,
            "javad *d sat=%2d %s CNAV preamble error preamb=%02X\n"
            % (preamb, name[:2], 0),
        )
        return -1
    trace(
        3,
        "%sCNAV: sat=%2d prn=%2d msgid=%2d tow=%6d alert=%d\n"
        % (name[:2], sat, prn, msgid, tow, alert),
    )
    return 0


def decode_nD(raw, sys) -> int:
    """
    Decode [``*D``] raw navigation data.

    :param raw_t raw: receiver raw data control struct
    :param int sys: satellite system (``SYS_???``)
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 5
    stat = 0
    if not checksum(b, raw.len):
        trace(2, "javad nD checksum error: sys=%d len=%d\n" % (sys, raw.len))
        return -1
    siz = U1(b, p)
    p += 1
    if siz == 0:  # C: division by zero
        return -1
    n = cdiv(raw.len - 7, siz)
    if n <= 0:
        trace(2, "javad nD length error: sys=%d len=%d\n" % (sys, raw.len))
        return -1
    for _ in range(n):
        trace(3, "decode_*D: sys=%2d prn=%3d\n" % (sys, U1(b, p)))
        prn = U1(b, p)
        sat = satno(sys, prn)
        if sat:
            stat = decode_L1nav(b, p + 2, 0, sat, raw)
        else:
            trace(2, "javad nD satellite error: sys=%d prn=%d\n" % (sys, prn))
        p += siz
    return stat


def decode_nd(raw, sys) -> int:
    """
    Decode [``*d``] raw navigation data.

    :param raw_t raw: receiver raw data control struct
    :param int sys: satellite system (``SYS_???``)
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 5
    if not checksum(b, raw.len):
        trace(2, "javad nd checksum error: sys=%d len=%d\n" % (sys, raw.len))
        return -1
    trace(3, "decode_*d: sys=%2d prn=%3d\n" % (sys, U1(b, p)))
    prn = U1(b, p)
    time = i32(U4(b, p + 1))
    type_ = U1(b, p + 5)
    len_ = U1(b, p + 6)
    p += 7
    if raw.len != 13 + len_ * 4:
        trace(2, "javad nd length error: sys=%d len=%d\n" % (sys, raw.len))
        return -1
    _add(raw, " prn=%3d time=%7d type=%d" % (prn, time, type_))
    sat = satno(sys, prn)
    if not sat:
        trace(2, "javad nd satellite error: sys=%d prn=%d\n" % (sys, prn))
        return 0
    trace(4, "sat=%2d time=%7d type=%d len=%3d\n" % (sat, time, type_, len_))
    if type_ == 0:
        return decode_L1nav(b, p, len_, sat, raw)
    if type_ == 1:
        return _decode_cnav(b, p, len_, sat, "L2")
    if type_ == 2:
        return _decode_cnav(b, p, len_, sat, "L5")
    if type_ == 3:
        trace(3, "javad *d len=%2d sat=%2d L1C CNAV2 unsupported\n" % (len_, sat))
        return 0
    return 0


def decode_lD(raw) -> int:
    """
    Decode [lD] GLONASS raw navigation data.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 5
    geph = geph_t()
    if not checksum(b, raw.len):
        trace(2, "javad lD checksum error: len=%d\n" % raw.len)
        return -1
    trace(3, "decode_lD: prn=%3d\n" % U1(b, p))
    prn = U1(b, p)
    frq = I1(b, p + 1)
    time = i32(U4(b, p + 2))
    type_ = U1(b, p + 6)
    len_ = U1(b, p + 7)
    p += 8
    if raw.len != 14 + len_ * 4:
        trace(2, "javad lD length error: len=%d\n" % raw.len)
        return -1
    _add(raw, " prn=%2d frq=%2d time=%7d type=%d" % (prn, frq, time, type_))
    sat = satno(SYS_GLO, prn)
    if not sat:
        trace(2, "javad lD satellite error: prn=%d\n" % prn)
        return 0
    if type_ != 0:
        trace(3, "javad lD type unsupported: type=%d\n" % type_)
        return 0
    id_ = (U4(b, p) >> 20) & 0xF
    if id_ < 1:
        return 0
    sf = raw.subfrm[sat - 1]
    base = (id_ - 1) * 10
    tmp = bytearray(sf[base : base + 10])
    for i in range(4):
        setbitu(
            tmp, i * 25, 25 if i < 3 else 2, U4(b, p + 4 * i) >> (0 if i < 3 else 23)
        )
    sf[base : base + 10] = tmp
    if id_ != 4:
        return 0
    geph.tof = raw.time
    if not decode_glostr(sf, geph, None) or geph.sat != sat:
        return -1
    geph.frq = frq
    if "-EPHALL" not in raw.opt:
        if geph.iode == raw.nav.geph[prn - 1].iode:
            return 0
    raw.nav.geph[prn - 1] = geph
    raw.ephsat = sat
    return 2


def decode_WD(raw) -> int:
    """
    Decode [WD] SBAS raw navigation data.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 5
    if not checksum(b, raw.len):
        trace(2, "javad WD checksum error: len=%d\n" % raw.len)
        return -1
    if raw.len < 45:
        trace(2, "javad WD length error: len=%d\n" % raw.len)
        return -1
    trace(3, "decode_WD: prn=%3d\n" % U1(b, p))
    prn = U1(b, p)
    tow = i32(U4(b, p + 1))
    p += 7
    _add(raw, " prn=%3d tow=%6d" % (prn, tow))
    if (prn < MINPRNSBS or MAXPRNSBS < prn) and (prn < MINPRNQZS or MAXPRNQZS < prn):
        trace(2, "javad WD satellite error: prn=%d\n" % prn)
        return 0
    if MINPRNQZS <= prn <= MAXPRNQZS:
        prn -= 10
    raw.sbsmsg.prn = prn
    raw.sbsmsg.tow = tow
    if raw.time.time == 0:
        raw.sbsmsg.week = 0
    else:
        tow_p, week = time2gpst(raw.time)
        tow_p = int(tow_p)
        if tow < tow_p - 302400.0:
            week += 1
        elif tow > tow_p + 302400.0:
            week -= 1
        raw.sbsmsg.week = week
    for i in range(29):
        raw.sbsmsg.msg[i] = b[p + i]
    raw.sbsmsg.msg[28] &= 0xC0
    return 3


def _meas_pre(raw, sig, name, size, lname=None) -> int:
    """common checks: 1 ok, 0 skip, -1 error"""
    if not is_meas(sig) or raw.tod < 0 or raw.obuf.n == 0:
        return 0
    if not checksum(raw.buff, raw.len):
        trace(2, "javad %s checksum error: len=%d\n" % (name, raw.len))
        return -1
    if raw.len != raw.obuf.n * size + 6:
        trace(
            2,
            "javad %s length error: n=%d len=%d\n"
            % (lname or name, raw.obuf.n, raw.len),
        )
        return -1
    return 1


def _sat_ok(sat) -> int:
    return satsys(sat)[0] if 0 <= sat else 0


def _nobs(raw):
    return min(raw.obuf.n, MAXOBS)


def decode_Rx(raw, sig) -> int:
    """
    Decode [``R*``] pseudoranges.

    :param raw_t raw: receiver raw data control struct
    :param str sig: signal character of the message ID
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 5
    r = _meas_pre(raw, sig, "R%s" % sig, 8)
    if r <= 0:
        return r
    for i in range(_nobs(raw)):
        pr = R8(b, p)
        p += 8
        if pr == 0.0:
            continue
        d = raw.obuf.data[i]
        sat = d.sat
        sys = _sat_ok(sat)
        if not sys:
            continue
        prm = pr * CLIGHT
        if sig == "C":
            raw.prCA[sat - 1] = prm
        idx, code = sig2idx(sys, sig)
        if idx < 0:
            continue
        idx = checkpri(sys, code, raw.opt, idx)
        if idx >= 0:
            if not settag(d, raw.time):
                continue
            d.P[idx] = prm
            d.code[idx] = code
    return 0


def decode_rx(raw, sig) -> int:
    """
    Decode [``r*``] short pseudoranges.

    :param raw_t raw: receiver raw data control struct
    :param str sig: signal character of the message ID
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 5
    r = _meas_pre(raw, sig, "r%s" % sig, 4)
    if r <= 0:
        return r
    for i in range(_nobs(raw)):
        pr = I4(b, p)
        p += 4
        d = raw.obuf.data[i]
        sat = d.sat
        sys = _sat_ok(sat)
        if not sys:
            continue
        if pr == 0x7FFFFFFF:
            trace(3, "javad r%s value missing: sat=%2d\n" % (sig, sat))
            continue
        if sys == SYS_SBS:
            prm = (pr * 1e-11 + 0.125) * CLIGHT
        elif sys == SYS_QZS:
            prm = (pr * 2e-11 + 0.125) * CLIGHT
        elif sys == SYS_CMP:
            prm = (pr * 2e-11 + 0.105) * CLIGHT
        elif sys == SYS_GAL:
            prm = (pr * 2e-11 + 0.085) * CLIGHT
        elif sys == SYS_IRN:
            prm = (pr * 2e-11 + 0.105) * CLIGHT
        else:
            prm = (pr * 1e-11 + 0.075) * CLIGHT
        if sig == "c":
            raw.prCA[sat - 1] = prm
        idx, code = sig2idx(sys, sig)
        if idx < 0:
            continue
        idx = checkpri(sys, code, raw.opt, idx)
        if idx >= 0:
            if not settag(d, raw.time):
                continue
            d.P[idx] = prm
            d.code[idx] = code
    return 0


def decode_xR(raw, sig) -> int:
    """
    Decode [``*R``] relative pseudoranges.

    :param raw_t raw: receiver raw data control struct
    :param str sig: signal character of the message ID
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 5
    r = _meas_pre(raw, sig, "%sR" % sig, 4)
    if r <= 0:
        return r
    for i in range(_nobs(raw)):
        pr = R4(b, p)
        p += 4
        if pr == 0.0:
            continue
        d = raw.obuf.data[i]
        sat = d.sat
        sys = _sat_ok(sat)
        if not sys or raw.prCA[sat - 1] == 0.0:
            continue
        idx, code = sig2idx(sys, sig)
        if idx < 0:
            continue
        idx = checkpri(sys, code, raw.opt, idx)
        if idx >= 0:
            if not settag(d, raw.time):
                continue
            d.P[idx] = pr * CLIGHT + raw.prCA[sat - 1]
            d.code[idx] = code
    return 0


def decode_xr(raw, sig) -> int:
    """
    Decode [``*r``] short relative pseudoranges.

    :param raw_t raw: receiver raw data control struct
    :param str sig: signal character of the message ID
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 5
    r = _meas_pre(raw, sig, "%sr" % sig, 2, "%sR" % sig)
    if r <= 0:
        return r
    for i in range(_nobs(raw)):
        pr = I2(b, p)
        p += 2
        if pr == 0x7FFF:
            continue
        d = raw.obuf.data[i]
        sat = d.sat
        sys = _sat_ok(sat)
        if not sys or raw.prCA[sat - 1] == 0.0:
            continue
        prm = (pr * 1e-11 + 2e-7) * CLIGHT + raw.prCA[sat - 1]
        idx, code = sig2idx(sys, sig)
        if idx < 0:
            continue
        idx = checkpri(sys, code, raw.opt, idx)
        if idx >= 0:
            if not settag(d, raw.time):
                continue
            d.P[idx] = prm
            d.code[idx] = code
    return 0


def decode_Px(raw, sig) -> int:
    """
    Decode [``P*``] carrier phases.

    :param raw_t raw: receiver raw data control struct
    :param str sig: signal character of the message ID
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 5
    r = _meas_pre(raw, sig, "P%s" % sig, 8)
    if r <= 0:
        return r
    for i in range(_nobs(raw)):
        cp = R8(b, p)
        p += 8
        if cp == 0.0:
            continue
        d = raw.obuf.data[i]
        sys = _sat_ok(d.sat)
        if not sys:
            continue
        idx, code = sig2idx(sys, sig)
        if idx < 0:
            continue
        idx = checkpri(sys, code, raw.opt, idx)
        if idx >= 0:
            if not settag(d, raw.time):
                continue
            d.L[idx] = cp
            d.code[idx] = code
    return 0


def decode_px(raw, sig) -> int:
    """
    Decode [``p*``] short carrier phases.

    :param raw_t raw: receiver raw data control struct
    :param str sig: signal character of the message ID
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 5
    r = _meas_pre(raw, sig, "p%s" % sig, 4)
    if r <= 0:
        return r
    for i in range(_nobs(raw)):
        cp = U4(b, p)
        p += 4
        if cp == 0xFFFFFFFF:
            continue
        d = raw.obuf.data[i]
        sys = _sat_ok(d.sat)
        if not sys:
            continue
        idx, code = sig2idx(sys, sig)
        if idx < 0:
            continue
        idx = checkpri(sys, code, raw.opt, idx)
        if idx >= 0:
            if not settag(d, raw.time):
                continue
            d.L[idx] = cp / 1024.0
            d.code[idx] = code
    return 0


def decode_xP(raw, sig) -> int:
    """
    Decode [``*P``] short relative carrier phases.

    :param raw_t raw: receiver raw data control struct
    :param str sig: signal character of the message ID
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 5
    r = _meas_pre(raw, sig, "%sP" % sig, 4)
    if r <= 0:
        return r
    for i in range(_nobs(raw)):
        rcp = R4(b, p)
        p += 4
        if rcp == 0.0:
            continue
        d = raw.obuf.data[i]
        sat = d.sat
        sys = _sat_ok(sat)
        if not sys or raw.prCA[sat - 1] == 0.0:
            continue
        idx, code = sig2idx(sys, sig)
        if idx < 0:
            continue
        idx = checkpri(sys, code, raw.opt, idx)
        if idx >= 0:
            if not settag(d, raw.time):
                continue
            freq = code2freq(sys, code, raw.freqn[i])
            d.L[idx] = (rcp + raw.prCA[sat - 1] / CLIGHT) * freq
            d.code[idx] = code
    return 0


def decode_xp(raw, sig) -> int:
    """
    Decode [``*p``] short relative carrier phases.

    :param raw_t raw: receiver raw data control struct
    :param str sig: signal character of the message ID
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 5
    r = _meas_pre(raw, sig, "%sp" % sig, 4)
    if r <= 0:
        return r
    for i in range(_nobs(raw)):
        rcp = I4(b, p)
        p += 4
        if rcp == 0x7FFFFFFF:
            continue
        d = raw.obuf.data[i]
        sat = d.sat
        sys = _sat_ok(sat)
        if not sys or raw.prCA[sat - 1] == 0.0:
            continue
        idx, code = sig2idx(sys, sig)
        if idx < 0:
            continue
        idx = checkpri(sys, code, raw.opt, idx)
        if idx >= 0:
            if not settag(d, raw.time):
                continue
            freq = code2freq(sys, code & 0xFF, raw.freqn[i])
            d.L[idx] = (rcp * P2_40 + raw.prCA[sat - 1] / CLIGHT) * freq
            d.code[idx] = code
    return 0


def decode_Dx(raw, sig) -> int:
    """
    Decode [``D*``] doppler.

    :param raw_t raw: receiver raw data control struct
    :param str sig: signal character of the message ID
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 5
    r = _meas_pre(raw, sig, "D%s" % sig, 4)
    if r <= 0:
        return r
    for i in range(_nobs(raw)):
        dp = I4(b, p)
        p += 4
        if dp == 0x7FFFFFFF:
            continue
        d = raw.obuf.data[i]
        sat = d.sat
        sys = _sat_ok(sat)
        if not sys:
            continue
        dop = i32(-dp) * 1e-4
        if sig == "C":
            raw.dpCA[sat - 1] = dop
        idx, code = sig2idx(sys, sig)
        if idx < 0:
            continue
        idx = checkpri(sys, code, raw.opt, idx)
        if idx >= 0:
            if not settag(d, raw.time):
                continue
            d.D[idx] = f32(dop)
    return 0


def decode_xd(raw, sig) -> int:
    """
    Decode [``*d``] short relative doppler.

    :param raw_t raw: receiver raw data control struct
    :param str sig: signal character of the message ID
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 5
    r = _meas_pre(raw, sig, "%sd" % sig, 2)
    if r <= 0:
        return r
    for i in range(_nobs(raw)):
        rdp = I2(b, p)
        p += 2
        if rdp == 0x7FFF:
            continue
        d = raw.obuf.data[i]
        sat = d.sat
        sys = _sat_ok(sat)
        if not sys or raw.dpCA[sat - 1] == 0.0:
            continue
        idx, code = sig2idx(sys, sig)
        if idx < 0:
            continue
        idx = checkpri(sys, code, raw.opt, idx)
        if idx >= 0:
            if not settag(d, raw.time):
                continue
            f1 = code2freq(sys, CODE_L1X, raw.freqn[i])
            fn = code2freq(sys, code, raw.freqn[i])
            dop = fdiv((-rdp + raw.dpCA[sat - 1] * 1e4) * fn, f1) * 1e-4
            d.D[idx] = f32(dop)
    return 0


def _decode_cnr(raw, sig, name, scale) -> int:
    b = raw.buff
    p = 5
    r = _meas_pre(raw, sig, name, 1)
    if r <= 0:
        return r
    for i in range(_nobs(raw)):
        cnr = U1(b, p)
        p += 1
        if cnr == 255:
            continue
        d = raw.obuf.data[i]
        sys = _sat_ok(d.sat)
        if not sys:
            continue
        idx, code = sig2idx(sys, sig)
        if idx < 0:
            continue
        idx = checkpri(sys, code, raw.opt, idx)
        if idx >= 0:
            if not settag(d, raw.time):
                continue
            d.SNR[idx] = f32(cnr * scale)
    return 0


def decode_Ex(raw, sig) -> int:
    """
    Decode [``E*``] carrier to noise ratio.

    :param raw_t raw: receiver raw data control struct
    :param str sig: signal character of the message ID
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    return _decode_cnr(raw, sig, "E%s" % sig, 1.0)


def decode_xE(raw, sig) -> int:
    """
    Decode [``*E``] carrier to noise ratio x 4.

    :param raw_t raw: receiver raw data control struct
    :param str sig: signal character of the message ID
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    return _decode_cnr(raw, sig, "%sE" % sig, 0.25)


def decode_Fx(raw, sig) -> int:
    """
    Decode [``F*``] signal lock loop flags.

    :param raw_t raw: receiver raw data control struct
    :param str sig: signal character of the message ID
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 5
    r = _meas_pre(raw, sig, "F%s" % sig, 2)
    if r <= 0:
        return r
    for i in range(_nobs(raw)):
        flags = U2(b, p)
        p += 1  # (sic)
        if flags == 0xFFFF:
            continue
        d = raw.obuf.data[i]
        sys = _sat_ok(d.sat)
        if not sys:
            continue
        idx, code = sig2idx(sys, sig)
        if idx < 0:
            continue
        idx = checkpri(sys, code, raw.opt, idx)
        if idx >= 0:
            if not settag(d, raw.time):
                continue
    return 0


def _lockt_loc(raw, sat):  # pylint: disable=unused-argument
    """C raw_t memory behind &raw->lockt[sat-1][0] (sat may be out of range)"""
    off = (sat - 1) * _NF * 8
    nlk = MAXSAT * _NF * 8
    if 0 <= off < nlk:
        return ("lockt", off)
    nfl = MAXSAT * _NF
    base = nlk + nfl
    base += (-base) % 8
    if nlk <= off < nlk + nfl:
        return ("lockflag", off - nlk)
    if base <= off < base + MAXSAT * 16:
        k = (off - base) // 8
        return ("prCA", k) if k < MAXSAT else ("dpCA", k - MAXSAT)
    if -MAXSAT * 380 <= off < 0:
        return ("subfrm", MAXSAT * 380 + off)
    return (None, 0)


def _lockt_get(raw, sat) -> float:
    kind, k = _lockt_loc(raw, sat)
    if kind == "lockt":
        return raw.lockt[sat - 1][0]
    if kind in ("prCA", "dpCA"):
        return getattr(raw, kind)[k]
    if kind == "lockflag":
        b = bytes(raw.lockflag[(k + j) // _NF][(k + j) % _NF] & 0xFF for j in range(8))
        return struct.unpack("<d", b)[0]
    if kind == "subfrm":
        b = bytes(raw.subfrm[(k + j) // 380][(k + j) % 380] for j in range(8))
        return struct.unpack("<d", b)[0]
    return 0.0


def _lockt_set(raw, sat, v: float):
    kind, k = _lockt_loc(raw, sat)
    if kind == "lockt":
        raw.lockt[sat - 1][0] = v
    elif kind in ("prCA", "dpCA"):
        getattr(raw, kind)[k] = v
    elif kind == "lockflag":
        for j, c in enumerate(struct.pack("<d", v)):
            raw.lockflag[(k + j) // _NF][(k + j) % _NF] = c
    elif kind == "subfrm":
        for j, c in enumerate(struct.pack("<d", v)):
            raw.subfrm[(k + j) // 380][(k + j) % 380] = c


def decode_TC(raw) -> int:
    """
    Decode [TC] CA/L1 continuous tracking time.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 5
    if raw.obuf.n == 0:
        return 0
    if not checksum(b, raw.len):
        trace(2, "javad TC checksum error: len=%d\n" % raw.len)
        return -1
    if raw.len != raw.obuf.n * 2 + 6:
        trace(2, "javad TC length error: n=%d len=%d\n" % (raw.obuf.n, raw.len))
        return -1
    for i in range(_nobs(raw)):
        tt = U2(b, p)
        p += 2
        if tt == 0xFFFF:
            continue
        d = raw.obuf.data[i]
        if not settag(d, raw.time):
            continue
        sat = d.sat
        tt_p = int(_lockt_get(raw, sat)) & 0xFFFF
        trace(4, "%s: sat=%2d tt=%6d->%6d\n" % (time2str(raw.time, 3), sat, tt_p, tt))
        if tt == 0 or tt < tt_p:
            trace(
                3,
                "decode_TC: loss-of-lock detected: t=%s sat=%2d tt=%6d->%6d\n"
                % (time2str(raw.time, 3), sat, tt_p, tt),
            )
            d.LLI[0] |= 1
        _lockt_set(raw, sat, float(tt))
    return 0


_DECODE = {
    "RD": decode_RD,
    "SI": decode_SI,
    "NN": decode_NN,
    "GA": _unsupported("GA"),
    "NA": _unsupported("NA"),
    "EA": _unsupported("EA"),
    "WA": _unsupported("WA"),
    "QA": _unsupported("QA"),
    "CA": _unsupported("CA"),
    "IA": _unsupported("IA"),
    "GE": decode_GE,
    "NE": decode_NE,
    "EN": decode_EN,
    "WE": decode_WE,
    "QE": decode_QE,
    "CN": decode_CN,
    "IE": decode_IE,
    "UO": decode_UO,
    "NU": _unsupported("NU"),
    "EU": _unsupported("EU"),
    "WU": _unsupported("WU"),
    "QU": _unsupported("QU"),
    "IO": decode_IO,
    "GD": lambda raw: decode_nD(raw, SYS_GPS),
    "QD": lambda raw: decode_nD(raw, SYS_QZS),
    "gd": lambda raw: decode_nd(raw, SYS_GPS),
    "qd": lambda raw: decode_nd(raw, SYS_QZS),
    "ED": _unsupported("ED"),
    "cd": _unsupported("cd"),
    "id": _unsupported("id"),
    "LD": _unsupported("LD"),
    "lD": decode_lD,
    "WD": decode_WD,
    "TC": decode_TC,
}


def decode_javad(raw) -> int:
    """
    Decode JAVAD raw message.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    c0 = chr(b[0])
    c1 = chr(b[1])
    t = c0 + c1
    trace(3, "decode_javad: type=%s len=%3d\n" % (t, raw.len))
    if raw.outtype:
        raw.msgtype = "JAVAD %2.2s (%4d)" % (
            bytes(b[0:2]).split(b"\0")[0].decode("latin-1"),
            raw.len,
        )
    if t == "~~":
        return decode_RT(raw)
    if "-NOET" in raw.opt:
        if t == "::":
            return decode_ET(raw)
    fn = _DECODE.get(t)
    if fn:
        return fn(raw)
    if c0 == "R":
        return decode_Rx(raw, c1)
    if c0 == "r":
        return decode_rx(raw, c1)
    if c1 == "R":
        return decode_xR(raw, c0)
    if c1 == "r":
        return decode_xr(raw, c0)
    if c0 == "P":
        return decode_Px(raw, c1)
    if c0 == "p":
        return decode_px(raw, c1)
    if c1 == "P":
        return decode_xP(raw, c0)
    if c1 == "p":
        return decode_xp(raw, c0)
    if c0 == "D":
        return decode_Dx(raw, c1)
    if c1 == "d":
        return decode_xd(raw, c0)
    if c0 == "E":
        return decode_Ex(raw, c1)
    if c1 == "E":
        return decode_xE(raw, c0)
    if c0 == "F":
        return decode_Fx(raw, c1)
    return 0


def sync_javad(buff, data: int) -> bool:
    """
    Sync JAVAD message.

    :param bytearray buff: data buffer
    :param int data: data byte (0-255)
    :return: True if the start of a message was found
    :rtype: bool
    """
    p = buff[0]
    buff[0] = buff[1]
    buff[1] = buff[2]
    buff[2] = buff[3]
    buff[3] = buff[4]
    buff[4] = data
    return (
        p in (0x0D, 0x0A)
        and ISTXT(buff[0])
        and ISTXT(buff[1])
        and ISHEX(buff[2])
        and ISHEX(buff[3])
        and ISHEX(buff[4])
    )


def clearbuff(raw):
    """
    Clear buffer.

    :param raw_t raw: receiver raw data control struct
    """
    for i in range(5):
        raw.buff[i] = 0
    raw.len = raw.nbyte = 0


def input_javad(raw, data: int) -> int:
    """
    Input JAVAD raw message from stream.

    :param raw_t raw: receiver raw data control struct
    :param int data: stream data (1 byte)
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    trace(5, "input_javad: data=%02x\n" % data)
    if raw.nbyte == 0:
        if not sync_javad(raw.buff, data):
            return 0
        len_ = decodelen(raw.buff, 2)
        if not len_ or len_ > MAXRAWLEN - 5:
            trace(2, "javad message length error: len=%d\n" % len_)
            clearbuff(raw)
            return -1
        raw.len = len_ + 5
        raw.nbyte = 5
        return 0
    raw.buff[raw.nbyte] = data
    raw.nbyte += 1
    if raw.nbyte < raw.len:
        return 0
    stat = decode_javad(raw)
    clearbuff(raw)
    return stat


def startfile(raw):
    """
    Start input file.

    :param raw_t raw: receiver raw data control struct
    """
    raw.tod = -1
    raw.obuf.n = 0
    raw.buff[4] = 0x0A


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


def input_javadf(raw, fp) -> int:
    """
    Input JAVAD raw message from file (fp: rtcm.CFile).

    :param raw_t raw: receiver raw data control struct
    :param CFile fp: file pointer
    :return: status (-2: end of file, -1: error message, 0: no message, 1: observation
        data, 2: ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC
        parameters)
    :rtype: int
    """
    trace(4, "input_javadf:\n")
    if raw.flag:
        startfile(raw)
        raw.flag = 0
    if raw.nbyte == 0:
        i = 0
        while True:
            data = fgetc(fp)
            if data < 0:
                return endfile(raw)
            if sync_javad(raw.buff, data):
                break
            if i >= 4096:
                return 0
            i += 1
    len_ = decodelen(raw.buff, 2)
    if not len_ or len_ > MAXRAWLEN - 5:
        trace(
            2,
            "javad message length error: len=%3.3s\n"
            % bytes(raw.buff[2:5]).decode("latin-1"),
        )
        clearbuff(raw)
        return -1
    raw.len = len_ + 5
    raw.nbyte = 5
    n = raw.len - 5
    b = fread(fp, n)
    if len(b) < n:
        raw.buff[5 : 5 + len(b)] = b
        return endfile(raw)
    raw.buff[5 : 5 + n] = b
    stat = decode_javad(raw)
    clearbuff(raw)
    return stat
