"""
rtcm2.py

Python port of rtcm2.c (rtklibexplorer RTKLIB 2.5.1): RTCM ver.2 message
decoder, plus the RTCM 2 parts of rtcm.c (input_rtcm2, input_rtcm2f,
gen_rtcm2), which are also exported from rtcm.py.

Supported messages: 1, 3, 9, 14, 16, 17, 18, 19, 22 (23, 24, 31, 32, 34, 36,
37 and 59 are recognised and ignored, as in C).

Notes (as in C): set rtcm.time to the approximate time (within 1/2 hour)
before the first call; with no time the computer clock is used.  DGPS
corrections (types 1/9) are stored only if rtcm.dgps is a list of MAXSAT
dgps_t.

Copyright (C) 2009-2014 T.Takasu (BSD-2-Clause). Python port for PyRTKLIB.
"""

import math

from pyrtklib.rtklib.rtkcmn import (
    adjgpsweek,
    decode_word,
    getbits,
    getbitu,
    gpst2time,
    satno,
    time2gpst,
    timeadd,
    timediff,
    timeget,
    trace,
    utc2gpst,
)
from pyrtklib.rtklib.rtklib_h import (
    CLIGHT,
    CODE_L1C,
    CODE_L1P,
    CODE_L2C,
    CODE_L2P,
    FREQL1,
    FREQL2,
    LLI_SLIP,
    MAXOBS,
    NFREQ,
    P2_5,
    P2_19,
    P2_29,
    P2_31,
    P2_33,
    P2_43,
    P2_55,
    SC2RAD,
    SYS_GLO,
    SYS_GPS,
    eph_t,
)

RTCM2PREAMB = 0x66


def _floor(x: float) -> float:
    return float(math.floor(x)) if math.isfinite(x) else x


def adjhour(rtcm, zcnt: float):
    """
    Adjust hourly rollover of RTCM 2 time.

    :param rtcm_t rtcm: RTCM control struct
    :param float zcnt: modified Z-count (x0.6 s)
    """
    if rtcm.time.time == 0:
        rtcm.time = utc2gpst(timeget())
    tow, week = time2gpst(rtcm.time)
    hour = _floor(tow / 3600.0)
    sec = tow - hour * 3600.0
    if zcnt < sec - 1800.0:
        zcnt += 3600.0
    elif zcnt > sec + 1800.0:
        zcnt -= 3600.0
    rtcm.time = gpst2time(week, hour * 3600 + zcnt)


def obsindex(obs, time, sat: int) -> int:
    """
    Get the observation data index of a satellite, adding a record if it is new.

    :param obs_t obs: observation data
    :param gtime_t time: time
    :param int sat: satellite number
    :return: index (-1: buffer full)
    :rtype: int
    """
    for i in range(obs.n):
        if obs.data[i].sat == sat:
            return i
    i = obs.n
    if i >= MAXOBS:
        return -1
    d = obs.data[i]
    d.time = time.copy()
    d.sat = sat
    for j in range(NFREQ):
        d.L[j] = d.P[j] = 0.0
        d.D[j] = d.SNR[j] = 0.0
        d.LLI[j] = d.code[j] = 0
    obs.n += 1
    return i


def decode_type1(rtcm) -> int:
    """
    Decode type 1/9: differential GPS correction/partial correction set.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (7: DGPS corrections)
    :rtype: int
    """
    b = rtcm.buff
    i = 48
    trace(4, "decode_type1: len=%d\n" % rtcm.len)
    while i + 40 <= rtcm.len * 8:
        fact = getbitu(b, i, 1)
        udre = getbitu(b, i + 1, 2)
        prn = getbitu(b, i + 3, 5)
        prc = float(getbits(b, i + 8, 16))
        rrc = float(getbits(b, i + 24, 8))
        iod = getbits(b, i + 32, 8)
        i += 40
        if prn == 0:
            prn = 32
        if prc == 0x80000000 or rrc == 0xFFFF8000:
            trace(2, "rtcm2 1 prc/rrc indicates satellite problem: prn=%d\n" % prn)
            continue
        if rtcm.dgps:
            sat = satno(SYS_GPS, prn)
            d = rtcm.dgps[sat - 1]
            d.t0 = rtcm.time.copy()
            d.prc = prc * (0.32 if fact else 0.02)
            d.rrc = rrc * (0.032 if fact else 0.002)
            d.iod = iod
            d.udre = udre
    return 7


def decode_type3(rtcm) -> int:
    """
    Decode type 3: reference station parameter.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (-1: error message, 5: station parameters)
    :rtype: int
    """
    b = rtcm.buff
    i = 48
    trace(4, "decode_type3: len=%d\n" % rtcm.len)
    if i + 96 <= rtcm.len * 8:
        rtcm.sta.pos[0] = getbits(b, i, 32) * 0.01
        rtcm.sta.pos[1] = getbits(b, i + 32, 32) * 0.01
        rtcm.sta.pos[2] = getbits(b, i + 64, 32) * 0.01
    else:
        trace(2, "rtcm2 3 length error: len=%d\n" % rtcm.len)
        return -1
    return 5


def decode_type14(rtcm) -> int:
    """
    Decode type 14: GPS time of week.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (-1: error message, 6: time parameter)
    :rtype: int
    """
    b = rtcm.buff
    i = 48
    trace(4, "decode_type14: len=%d\n" % rtcm.len)
    zcnt = float(getbitu(b, 24, 13))
    if i + 24 <= rtcm.len * 8:
        week = getbitu(b, i, 10)
        hour = getbitu(b, i + 10, 8)
        leaps = getbitu(b, i + 18, 6)
    else:
        trace(2, "rtcm2 14 length error: len=%d\n" % rtcm.len)
        return -1
    week = adjgpsweek(week)
    rtcm.time = gpst2time(week, hour * 3600.0 + zcnt * 0.6)
    rtcm.nav.utc_gps[4] = float(leaps)
    return 6


def decode_type16(rtcm) -> int:
    """
    Decode type 16: GPS special message.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (9: special message)
    :rtype: int
    """
    b = rtcm.buff
    i = 48
    n = 0
    trace(4, "decode_type16: len=%d\n" % rtcm.len)
    chars = []
    while i + 8 <= rtcm.len * 8 and n < 90:
        chars.append(getbitu(b, i, 8))
        n += 1
        i += 8
    if 0 in chars:
        chars = chars[: chars.index(0)]
    rtcm.msg = bytes(chars).decode("latin-1")
    trace(3, "rtcm2 16 message: %s\n" % rtcm.msg)
    return 9


def decode_type17(rtcm) -> int:
    """
    Decode type 17: GPS ephemeris.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (-1: error message, 2: ephemeris)
    :rtype: int
    """
    b = rtcm.buff
    eph = eph_t()
    i = 48
    trace(4, "decode_type17: len=%d\n" % rtcm.len)
    if i + 480 <= rtcm.len * 8:

        def u(n):
            nonlocal i
            v = getbitu(b, i, n)
            i += n
            return v

        def s(n):
            nonlocal i
            v = getbits(b, i, n)
            i += n
            return v

        week = u(10)
        eph.idot = s(14) * P2_43 * SC2RAD
        eph.iode = u(8)
        toc = u(16) * 16.0
        eph.f1 = s(16) * P2_43
        eph.f2 = s(8) * P2_55
        eph.crs = s(16) * P2_5
        eph.deln = s(16) * P2_43 * SC2RAD
        eph.cuc = s(16) * P2_29
        eph.e = u(32) * P2_33
        eph.cus = float(s(16))
        sqrtA = u(32) * P2_19
        eph.toes = float(u(16))
        eph.OMG0 = s(32) * P2_31 * SC2RAD
        eph.cic = s(16) * P2_29
        eph.i0 = s(32) * P2_31 * SC2RAD
        eph.cis = s(16) * P2_29
        eph.omg = s(32) * P2_31 * SC2RAD
        eph.crc = s(16) * P2_5
        eph.OMGd = s(24) * P2_43 * SC2RAD
        eph.M0 = s(32) * P2_31 * SC2RAD
        eph.iodc = u(10)
        eph.f0 = s(22) * P2_31
        prn = u(5)
        i += 3
        eph.tgd[0] = s(8) * P2_31
        eph.code = u(2)
        eph.sva = u(4)
        eph.svh = u(6)
        eph.flag = u(1)
    else:
        trace(2, "rtcm2 17 length error: len=%d\n" % rtcm.len)
        return -1
    if prn == 0:
        prn = 32
    sat = satno(SYS_GPS, prn)
    eph.sat = sat
    eph.week = adjgpsweek(week)
    eph.toe = gpst2time(eph.week, eph.toes)
    eph.toc = gpst2time(eph.week, toc)
    eph.ttr = rtcm.time.copy()
    eph.A = sqrtA * sqrtA
    rtcm.nav.eph[sat - 1] = eph
    rtcm.ephset = 0
    rtcm.ephsat = sat
    return 2


def _head1819(rtcm, name: str):
    b = rtcm.buff
    i = 48
    if i + 24 <= rtcm.len * 8:
        freq = getbitu(b, i, 2)
        usec = float(getbitu(b, i + 4, 20))
    else:
        trace(2, "rtcm2 %s length error: len=%d\n" % (name, rtcm.len))
        return None
    if freq & 0x1:
        trace(2, "rtcm2 %s not supported frequency: freq=%d\n" % (name, freq))
        return None
    return freq >> 1, usec


def decode_type18(rtcm) -> int:
    """
    Decode type 18: RTK uncorrected carrier-phase.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (-1: error message, 0: more messages follow for the epoch, 1:
        observation data)
    :rtype: int
    """
    b = rtcm.buff
    sync = 1
    if rtcm.obsflag:
        rtcm.obs.n = rtcm.obsflag = 0
    trace(4, "decode_type18: len=%d\n" % rtcm.len)
    h = _head1819(rtcm, "18")
    if h is None:
        return -1
    freq, usec = h
    i = 72
    rtime = timeadd(rtcm.time, usec * 1e-6)
    while i + 48 <= rtcm.len * 8:
        sync = getbitu(b, i, 1)
        code = getbitu(b, i + 1, 1)
        sys = getbitu(b, i + 2, 1)
        prn = getbitu(b, i + 3, 5)
        loss = getbitu(b, i + 11, 5)
        cp = float(getbits(b, i + 16, 32))
        i += 48
        if prn == 0:
            prn = 32
        sat = satno(SYS_GLO if sys else SYS_GPS, prn)
        if not sat:
            trace(2, "rtcm2 18 satellite number error: sys=%d prn=%d\n" % (sys, prn))
            continue
        time = utc2gpst(rtime) if sys else rtime
        tt = timediff(time, rtcm.obs.data[0].time)
        if abs(tt) > 1e-9:
            rtcm.obs.n = rtcm.obsflag = 0
        index = obsindex(rtcm.obs, time, sat)
        if index >= 0:
            d = rtcm.obs.data[index]
            d.L[freq] = -cp / 256.0
            d.LLI[freq] = LLI_SLIP if rtcm.loss[sat - 1][freq] != loss else 0
            d.code[freq] = (
                (CODE_L1P if code else CODE_L1C)
                if not freq
                else (CODE_L2P if code else CODE_L2C)
            )
            rtcm.loss[sat - 1][freq] = loss
    rtcm.obsflag = 0 if sync else 1
    return 0 if sync else 1


def decode_type19(rtcm) -> int:
    """
    Decode type 19: RTK uncorrected pseudorange.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (-1: error message, 0: more messages follow for the epoch, 1:
        observation data)
    :rtype: int
    """
    b = rtcm.buff
    sync = 1
    trace(4, "decode_type19: len=%d\n" % rtcm.len)
    if rtcm.obsflag:
        rtcm.obs.n = rtcm.obsflag = 0
    h = _head1819(rtcm, "19")
    if h is None:
        return -1
    freq, usec = h
    i = 72
    while i + 48 <= rtcm.len * 8:
        sync = getbitu(b, i, 1)
        code = getbitu(b, i + 1, 1)
        sys = getbitu(b, i + 2, 1)
        prn = getbitu(b, i + 3, 5)
        pr = float(getbitu(b, i + 16, 32))
        i += 48
        if prn == 0:
            prn = 32
        sat = satno(SYS_GLO if sys else SYS_GPS, prn)
        if not sat:
            trace(2, "rtcm2 19 satellite number error: sys=%d prn=%d\n" % (sys, prn))
            continue
        time = timeadd(rtcm.time, usec * 1e-6)
        if sys:
            time = utc2gpst(time)
        tt = timediff(time, rtcm.obs.data[0].time)
        if abs(tt) > 1e-9:
            rtcm.obs.n = rtcm.obsflag = 0
        index = obsindex(rtcm.obs, time, sat)
        if index >= 0:
            d = rtcm.obs.data[index]
            P = pr * 0.02
            d.P[freq] = P
            lcode = d.code[freq]
            pcode = (
                (CODE_L1P if code else CODE_L1C)
                if not freq
                else (CODE_L2P if code else CODE_L2C)
            )
            d.code[freq] = pcode
            if lcode > 0:
                if pcode != lcode:
                    trace(
                        2, "rtcm2 19 code mismatch Lcode=%d Pcode=%d\n" % (lcode, pcode)
                    )
                L = d.L[freq]
                lam = CLIGHT / FREQL2 if freq else CLIGHT / FREQL1
                n = _floor((P / lam - L) / 8388608.0 + 0.5)
                d.L[freq] = n * 8388608.0 + L
    rtcm.obsflag = 0 if sync else 1
    return 0 if sync else 1


def decode_type22(rtcm) -> int:
    """
    Decode type 22: extended reference station parameter.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (-1: error message, 5: station parameters)
    :rtype: int
    """
    b = rtcm.buff
    dl = [[0.0] * 3 for _ in range(2)]
    hgt = 0.0
    i = 48
    trace(4, "decode_type22: len=%d\n" % rtcm.len)
    if i + 24 <= rtcm.len * 8:
        for j in range(3):
            dl[0][j] = getbits(b, i, 8) / 25600.0
            i += 8
    else:
        trace(2, "rtcm2 22 length error: len=%d\n" % rtcm.len)
        return -1
    if i + 24 <= rtcm.len * 8:
        i += 5
        noh = getbits(b, i, 1)
        i += 1
        hgt = 0.0 if noh else getbitu(b, i, 18) / 25600.0
        i += 18
    if i + 24 <= rtcm.len * 8:
        for j in range(3):
            dl[1][j] = getbits(b, i, 8) / 1600.0
            i += 8
    rtcm.sta.deltype = 1
    for j in range(3):
        rtcm.sta.del_[j] = dl[0][j]
    rtcm.sta.hgt = hgt
    return 5


def _not_supported(rtcm) -> int:  # pylint: disable=unused-argument
    return 0


_DECODE = {
    1: decode_type1,
    3: decode_type3,
    9: decode_type1,
    14: decode_type14,
    16: decode_type16,
    17: decode_type17,
    18: decode_type18,
    19: decode_type19,
    22: decode_type22,
    23: _not_supported,
    24: _not_supported,
    31: _not_supported,
    32: _not_supported,
    34: _not_supported,
    36: _not_supported,
    37: _not_supported,
    59: _not_supported,
}


def decode_rtcm2(rtcm) -> int:
    """
    Decode RTCM ver.2 message.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 7: DGPS corrections, 9: special message, 10:
        SSR message)
    :rtype: int
    """
    b = rtcm.buff
    type_ = getbitu(b, 8, 6)
    trace(3, "decode_rtcm2: type=%2d len=%3d\n" % (type_, rtcm.len))
    zcnt = getbitu(b, 24, 13) * 0.6
    if zcnt >= 3600.0:
        trace(2, "rtcm2 modified z-count error: zcnt=%.1f\n" % zcnt)
        return -1
    adjhour(rtcm, zcnt)
    staid = getbitu(b, 14, 10)
    seqno = getbitu(b, 37, 3)
    stah = getbitu(b, 45, 3)
    if seqno - rtcm.seqno != 1 and seqno - rtcm.seqno != -7:
        trace(2, "rtcm2 message outage: seqno=%d->%d\n" % (rtcm.seqno, seqno))
    rtcm.seqno = seqno
    rtcm.stah = stah
    if rtcm.outtype:
        rtcm.msgtype = "RTCM %2d (%4d) zcnt=%7.1f staid=%3d seqno=%d" % (
            type_,
            rtcm.len,
            zcnt,
            staid,
            seqno,
        )
    if type_ in (3, 22, 23, 24):
        if rtcm.staid not in (0, staid):
            trace(2, "rtcm2 station id changed: %d->%d\n" % (rtcm.staid, staid))
        rtcm.staid = staid
    if rtcm.staid not in (0, staid):
        trace(2, "rtcm2 station id invalid: %d %d\n" % (staid, rtcm.staid))
        return -1
    f = _DECODE.get(type_)
    ret = f(rtcm) if f else 0
    if ret >= 0:
        if 1 <= type_ <= 99:
            rtcm.nmsg2[type_] += 1
        else:
            rtcm.nmsg2[0] += 1
    return ret


def input_rtcm2(rtcm, data: int) -> int:
    """
    Input RTCM 2 message from stream (one byte).

    :param rtcm_t rtcm: RTCM control struct
    :param int data: data byte (0-255)
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station position/antenna parameters, 6: time parameter, 7: DGPS
        corrections, 9: special message)
    :rtype: int
    """
    trace(5, "input_rtcm2: data=%02x\n" % data)
    if (data & 0xC0) != 0x40:
        return 0
    for i in range(6):
        rtcm.word = ((rtcm.word << 1) + (data & 1)) & 0xFFFFFFFF
        data >>= 1
        if rtcm.nbyte == 0:
            preamb = (rtcm.word >> 22) & 0xFF
            if rtcm.word & 0x40000000:
                preamb ^= 0xFF
            if preamb != RTCM2PREAMB:
                continue
            if not decode_word(rtcm.word, rtcm.buff, 0):
                continue
            rtcm.nbyte = 3
            rtcm.nbit = 0
            continue
        rtcm.nbit += 1
        if rtcm.nbit < 30:
            continue
        rtcm.nbit = 0
        if not decode_word(rtcm.word, rtcm.buff, rtcm.nbyte):
            trace(2, "rtcm2 partity error: i=%d word=%08x\n" % (i, rtcm.word))
            rtcm.nbyte = 0
            rtcm.word &= 0x3
            continue
        rtcm.nbyte += 3
        if rtcm.nbyte == 6:
            rtcm.len = (rtcm.buff[5] >> 3) * 3 + 6
        if rtcm.nbyte < rtcm.len:
            continue
        rtcm.nbyte = 0
        rtcm.word &= 0x3
        return decode_rtcm2(rtcm)
    return 0


def input_rtcm2f(rtcm, fp) -> int:
    """
    Input RTCM 2 message from file (fp: rtcm.CFile).

    :param rtcm_t rtcm: RTCM control struct
    :param CFile fp: file object
    :return: status (-2: end of file, -1 and above: same as input_rtcm2())
    :rtype: int
    """
    trace(4, "input_rtcm2f: data=%02x\n" % 0)
    data = fp.data
    for _ in range(4096):
        if fp.pos >= len(data):
            return -2
        c = data[fp.pos]
        fp.pos += 1
        ret = input_rtcm2(rtcm, c)
        if ret:
            return ret
    return 0


def gen_rtcm2(rtcm, type_: int, sync: int) -> int:
    """
    Generate an RTCM 2 message (not implemented in RTKLIB).

    :param rtcm_t rtcm: RTCM control struct
    :param int type_: type
    :param int sync: synchronous GNSS flag (1: more messages follow for the same epoch)
    :return: always 0
    :rtype: int
    """
    trace(4, "gen_rtcm2: type=%d sync=%d\n" % (type_, sync))
    rtcm.nbit = rtcm.len = rtcm.nbyte = 0
    return 0
