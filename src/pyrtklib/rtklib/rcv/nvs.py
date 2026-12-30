"""
nvs.py

Python port of rcv/nvs.c (rtklibexplorer RTKLIB 2.5.1): NVS NV08C BINR
receiver dependent functions.

Messages: F5 raw data, F7 ephemerides, E5 bit information (SBAS), 4A GPS
ionosphere, 4B time scales.  gen_nvs() builds CFG-PVTRATE, CFG-RAWRATE,
CFG-SMOOTH and CFG-BINR command messages.

Options (raw.opt): -EPHALL -TADJ=tint (adjust time tags to multiples of tint
seconds; the C code never applies it because of a typing error)

Copyright (C) 2012-2016 M.BAVARO, 2014-2020 T.Takasu (BSD-2-Clause).
Python port for PyRTKLIB.
"""

import math

from pyrtklib.rtklib.rcv import fgetc, scan_float
from pyrtklib.rtklib.rcv._common import I1, I2, I4, R4, R8, U1, U2, U4, cdiv
from pyrtklib.rtklib.rtkcmn import (
    _cint,
    adjgpsweek,
    epoch2time,
    f32,
    gpst2time,
    satno,
    time2epoch,
    time2gpst,
    time2str,
    timeadd,
    timediff,
    trace,
    utc2gpst,
)
from pyrtklib.rtklib.rtklib_h import *  # pylint: disable=wildcard-import,unused-wildcard-import

NVSSYNC = 0x10
NVSENDMSG = 0x03
NVSCFG = 0x06
ID_XF5RAW = 0xF5
ID_X4AIONO = 0x4A
ID_X4BTIME = 0x4B
ID_XF7EPH = 0xF7
ID_XE5BIT = 0xE5
ID_XD7ADVANCED = 0xD7
ID_X02RATEPVT = 0x02
ID_XF4RATERAW = 0xF4
ID_XD7SMOOTH = 0xD7
ID_XD5BIT = 0xD5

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


def _floor(x: float) -> float:
    return float(math.floor(x)) if math.isfinite(x) else x


def decode_xf5raw(raw) -> int:
    """
    Decode NVS xf5-raw: raw measurement data.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 2
    tadj = 0.0
    toff = 0.0
    n = 0
    trace(4, "decode_xf5raw: len=%d\n" % raw.len)
    # time tag adjustment option (-TADJ=tint). The C code searches "-tadj" but
    # parses "-TADJ=", so the option never works there; fixed here, as in the
    # RTKCONV App engine.
    tadj = scan_float(raw.opt, "-TADJ=", 0.0)
    dTowUTC = R8(b, p)
    week = U2(b, p + 8)
    gpsutcTimescale = R8(b, p + 10)
    if week >= 4096:
        trace(2, "nvs xf5raw obs week error: week=%d\n" % week)
        return -1
    week = adjgpsweek(week)
    if (raw.len - 31) % 30:
        trace(2, "nvs xf5raw len=%d seems not be correct\n" % raw.len)
        return -1
    nsat = cdiv(raw.len - 31, 30)
    dTowGPS = dTowUTC + gpsutcTimescale
    dTowInt = _cint(10.0 * _floor((dTowGPS / 10.0) + 0.5))
    dTowFrac = dTowGPS - float(dTowInt)
    time = gpst2time(week, dTowInt * 0.001)
    if tadj > 0.0:
        tn = time2gpst(time)[0] / tadj
        toff = (tn - math.floor(tn + 0.5)) * tadj
        time = timeadd(time, -toff)
    if raw.time.time and abs(timediff(time, raw.time)) > 86400.0:
        trace(2, "nvs xf5raw time tag jump warning: time=%s\n" % time2str(time, 3))
    if abs(timediff(time, raw.time)) <= 1e-3:
        trace(2, "nvs xf5raw time tag duplicated: time=%s\n" % time2str(time, 3))
        return 0
    p += 27
    i = 0
    while i < nsat and n < MAXOBS:
        q = p
        i += 1
        p += 30
        d = raw.obs.data[n]
        d.time = time
        s = U1(b, q)
        sys = (
            SYS_GLO
            if s == 1
            else (SYS_GPS if s == 2 else (SYS_SBS if s == 4 else SYS_NONE))
        )
        prn = U1(b, q + 1)
        if sys == SYS_SBS:
            prn += 120
        sat = satno(sys, prn)
        if not sat:
            trace(2, "nvs xf5raw satellite number error: sys=%d prn=%d\n" % (sys, prn))
            continue
        carrNo = U1(b, q + 2)
        L1 = R8(b, q + 4)
        P1 = R8(b, q + 12)
        D1 = R8(b, q + 20)
        if L1 < -1e10 or L1 > 1e10 or P1 < -1e10 or P1 > 1e10 or D1 < -1e5 or D1 > 1e5:
            trace(
                2,
                "nvs xf5raw obs range error: sat=%2d L1=%12.5e P1=%12.5e D1=%12.5e\n"
                % (sat, L1, P1, D1),
            )
            continue
        d.SNR[0] = float(I1(b, q + 3))
        if sys == SYS_GLO:
            d.L[0] = L1 - toff * (FREQ1_GLO + DFRQ1_GLO * carrNo)
        else:
            d.L[0] = L1 - toff * FREQL1
        d.P[0] = (P1 - dTowFrac) * CLIGHT * 0.001 - toff * CLIGHT
        d.D[0] = f32(D1)
        flag = U1(b, q + 28)
        d.LLI[0] = 1 if (flag & 0x08) and not (raw.halfc[sat - 1][0] & 0x08) else 0
        raw.halfc[sat - 1][0] = flag
        d.code[0] = CODE_L1C
        d.sat = sat
        for j in range(1, NFREQ + NEXOBS):
            d.L[j] = d.P[j] = 0.0
            d.D[j] = d.SNR[j] = 0.0
            d.LLI[j] = 0
            d.code[j] = CODE_NONE
        n += 1
    raw.time = time
    raw.obs.n = n
    return 1


def decode_gpsephem(sat, raw) -> int:
    """
    Decode NVS GPS ephemeris.

    :param int sat: satellite number
    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    t = 2
    eph = eph_t()
    trace(4, "decode_ephem: sat=%2d\n" % sat)
    eph.crs = R4(b, t + 2)
    eph.deln = R4(b, t + 6) * 1e3
    eph.M0 = R8(b, t + 10)
    eph.cuc = R4(b, t + 18)
    eph.e = R8(b, t + 22)
    eph.cus = R4(b, t + 30)
    a = R8(b, t + 34)
    eph.A = a * a
    eph.toes = R8(b, t + 42) * 1e-3
    eph.cic = R4(b, t + 50)
    eph.OMG0 = R8(b, t + 54)
    eph.cis = R4(b, t + 62)
    eph.i0 = R8(b, t + 66)
    eph.crc = R4(b, t + 74)
    eph.omg = R8(b, t + 78)
    eph.OMGd = R8(b, t + 86) * 1e3
    eph.idot = R8(b, t + 94) * 1e3
    eph.tgd[0] = R4(b, t + 102) * 1e-3
    toc = R8(b, t + 106) * 1e-3
    eph.f2 = R4(b, t + 114) * 1e3
    eph.f1 = R4(b, t + 118)
    eph.f0 = R4(b, t + 122) * 1e-3
    eph.sva = uraindex(float(I2(b, t + 126)))
    eph.iode = I2(b, t + 128)
    eph.iodc = I2(b, t + 130)
    eph.code = I2(b, t + 132)
    eph.flag = I2(b, t + 134)
    week = U2(b, t + 136)
    eph.fit = 0.0
    if week >= 4096:
        trace(2, "nvs gps ephemeris week error: sat=%2d week=%d\n" % (sat, week))
        return -1
    eph.week = adjgpsweek(week)
    eph.toe = gpst2time(eph.week, eph.toes)
    eph.toc = gpst2time(eph.week, toc)
    eph.ttr = raw.time
    if "-EPHALL" not in raw.opt:
        if eph.iode == raw.nav.eph[sat - 1].iode:
            return 0
    eph.sat = sat
    raw.nav.eph[sat - 1] = eph
    raw.ephsat = sat
    raw.ephset = 0
    return 2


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


def decode_gloephem(sat, raw) -> int:  # pylint: disable=unused-argument
    """
    Decode NVS GLONASS ephemeris.

    :param int sat: satellite number
    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 2
    geph = geph_t()
    if raw.len < 93:
        trace(2, "nvs NE length error: len=%d\n" % raw.len)
        return -1
    prn = I1(b, p + 1)
    geph.frq = I1(b, p + 2)
    geph.pos[0] = R8(b, p + 3)
    geph.pos[1] = R8(b, p + 11)
    geph.pos[2] = R8(b, p + 19)
    geph.vel[0] = R8(b, p + 27) * 1e3
    geph.vel[1] = R8(b, p + 35) * 1e3
    geph.vel[2] = R8(b, p + 43) * 1e3
    geph.acc[0] = R8(b, p + 51) * 1e6
    geph.acc[1] = R8(b, p + 59) * 1e6
    geph.acc[2] = R8(b, p + 67) * 1e6
    tb = _cint(R8(b, p + 75) * 1e-3)
    tk = tb
    geph.gamn = R4(b, p + 83)
    geph.taun = R4(b, p + 87) * 1e-3
    geph.age = I2(b, p + 91)
    geph.sat = satno(SYS_GLO, prn)
    if not geph.sat:
        trace(2, "nvs NE satellite error: prn=%d\n" % prn)
        return -1
    if raw.time.time == 0:
        return 0
    geph.iode = cdiv(tb, 900) & 0x7F
    geph.toe = utc2gpst(adjday(raw.time, tb - 10800.0))
    geph.tof = utc2gpst(adjday(raw.time, tk - 10800.0))
    raw.nav.geph[prn - 1] = geph
    raw.ephsat = geph.sat
    raw.ephset = 0
    return 2


def decode_xf7eph(raw) -> int:
    """
    Decode NVS ephemeris in clear.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    trace(4, "decode_xf7eph: len=%d\n" % raw.len)
    if raw.len < 93:
        trace(2, "nvs xf7eph length error: len=%d\n" % raw.len)
        return -1
    s = U1(b, 2)
    sys = SYS_GPS if s == 1 else (SYS_GLO if s == 2 else SYS_NONE)
    prn = U1(b, 3)
    sat = satno(SYS_GPS if sys == 1 else SYS_GLO, prn)
    if not sat:
        trace(2, "nvs xf7eph satellite number error: prn=%d\n" % prn)
        return -1
    if sys == SYS_GPS:
        return decode_gpsephem(sat, raw)
    if sys == SYS_GLO:
        return decode_gloephem(sat, raw)
    return 0


def decode_xe5bit(raw) -> int:
    """
    Decode NVS rxm-sfrb: subframe buffer.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    from pyrtklib.rtklib.sbas import (
        sbsdecodemsg,
    )

    b = raw.buff
    p = 2
    trace(4, "decode_xe5bit: len=%d\n" % raw.len)
    uiDataBlocks = U1(b, p)
    if uiDataBlocks >= 16:
        trace(2, "nvs xf5bit message error: data blocks %u\n" % uiDataBlocks)
        return -1
    iBlkStartIdx = 1
    for _ in range(uiDataBlocks):
        iExpLen = iBlkStartIdx + 10
        if raw.len < iExpLen:
            trace(2, "nvs xf5bit message too short (expected at least %d)\n" % iExpLen)
            return -1
        uiDataType = U1(b, p + iBlkStartIdx + 1)
        if uiDataType == 1:
            iBlkStartIdx += 19
        elif uiDataType == 2:
            iBlkStartIdx += 47
        elif uiDataType == 4:
            prn = U1(b, p + iBlkStartIdx + 2) + 120
            words = [0] * 10
            iBlkStartIdx += 7
            for k in range(10):
                words[k] = U4(b, p + iBlkStartIdx)
                iBlkStartIdx += 4
            words[7] >>= 6
            return 3 if sbsdecodemsg(raw.time, prn, words, raw.sbsmsg) else 0
        else:
            trace(2, "nvs xf5bit SNS type unknown (got %d)\n" % uiDataType)
            return -1
    return 0


def decode_x4aiono(raw) -> int:
    """
    Decode NVS x4aiono.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    trace(4, "decode_x4aiono: len=%d\n" % raw.len)
    for i in range(8):
        raw.nav.ion_gps[i] = R4(b, 2 + 4 * i)
    return 9


def decode_x4btime(raw) -> int:
    """
    Decode NVS x4btime.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 2
    trace(4, "decode_x4btime: len=%d\n" % raw.len)
    raw.nav.utc_gps[1] = R8(b, p)
    raw.nav.utc_gps[0] = R8(b, p + 8)
    raw.nav.utc_gps[2] = float(I4(b, p + 16))
    raw.nav.utc_gps[3] = float(I2(b, p + 20))
    raw.nav.utc_gps[4] = float(I1(b, p + 22))
    return 9


_DECODE = {
    ID_XF5RAW: decode_xf5raw,
    ID_XF7EPH: decode_xf7eph,
    ID_XE5BIT: decode_xe5bit,
    ID_X4AIONO: decode_x4aiono,
    ID_X4BTIME: decode_x4btime,
}


def decode_nvs(raw) -> int:
    """
    Decode NVS raw message.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    type_ = U1(raw.buff, 1)
    trace(3, "decode_nvs: type=%02x len=%d\n" % (type_, raw.len))
    raw.msgtype = "NVS: type=%2d len=%3d" % (type_, raw.len)
    fn = _DECODE.get(type_)
    return fn(raw) if fn else 0


def input_nvs(raw, data: int) -> int:
    """
    Input NVS raw message from stream.

    :param raw_t raw: receiver raw data control struct
    :param int data: stream data (1 byte)
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    trace(5, "input_nvs: data=%02x\n" % data)
    if raw.nbyte == 0 and data == NVSSYNC:
        raw.buff[0] = data
        raw.nbyte = 1
        return 0
    if raw.nbyte == 1 and data not in (NVSSYNC, NVSENDMSG):
        raw.buff[1] = data
        raw.nbyte = 2
        raw.flag = 0
        return 0
    if data == NVSSYNC:
        raw.flag = (raw.flag + 1) % 2
    if data != NVSSYNC or raw.flag:
        raw.buff[raw.nbyte] = data
        raw.nbyte += 1
    if data == NVSENDMSG and raw.flag:
        raw.len = raw.nbyte
        raw.nbyte = 0
        return decode_nvs(raw)
    if raw.nbyte == MAXRAWLEN:
        trace(2, "nvs message size error: len=%d\n" % raw.nbyte)
        raw.nbyte = 0
        return -1
    return 0


def input_nvsf(raw, fp) -> int:
    """
    Input NVS raw message from file (fp: rtcm.CFile).

    :param raw_t raw: receiver raw data control struct
    :param CFile fp: file pointer
    :return: status (-2: end of file, -1: error message, 0: no message, 1: observation
        data, 2: ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC
        parameters)
    :rtype: int
    """
    trace(4, "input_nvsf:\n")
    odd = 0
    i = 0
    while True:
        data = fgetc(fp)
        if data < 0:
            return -2
        if data == NVSSYNC:
            raw.buff[0] = data
            data = fgetc(fp)
            if data < 0:
                return -2
            if data not in (NVSSYNC, NVSENDMSG):
                raw.buff[1] = data
                break
        if i >= 4096:
            return 0
        i += 1
    raw.nbyte = 2
    i = 0
    while True:
        data = fgetc(fp)
        if data < 0:
            return -2
        if data == NVSSYNC:
            odd = (odd + 1) % 2
        if data != NVSSYNC or odd:
            if raw.nbyte < len(raw.buff):
                raw.buff[raw.nbyte] = data
            raw.nbyte += 1
        if data == NVSENDMSG and odd:
            break
        if i >= 4096:
            return 0
        i += 1
    raw.len = raw.nbyte
    if raw.len > MAXRAWLEN:
        trace(2, "nvs length error: len=%d\n" % raw.len)
        return -1
    return decode_nvs(raw)


def _atoi(s: str) -> int:
    s = s.lstrip(" \t\n\v\f\r")
    k = 0
    if k < len(s) and s[k] in "+-":
        k += 1
    while k < len(s) and "0" <= s[k] <= "9":
        k += 1
    try:
        return int(s[:k])
    except ValueError:
        return 0


def _scan_hex2(s: str):
    """sscanf(s,"%2x",&v): (return value, v) -- glibc semantics (verified)"""
    t = s.lstrip(" \t\n\v\f\r")
    if not t:
        return -1, 0
    w, k, neg = 2, 0, False
    if t[0] in "+-":
        neg, k, w = t[0] == "-", 1, 1
    hx = "0123456789abcdefABCDEF"
    d = ""
    if w >= 2 and t[k : k + 1] == "0" and t[k + 1 : k + 2] in ("x", "X"):
        return 1, 0
    while w > 0 and k < len(t) and t[k] in hx:
        d += t[k]
        k += 1
        w -= 1
    if not d:
        return 0, 0
    v = int(d, 16)
    return 1, (-v if neg else v) & 0xFFFFFFFF


def gen_nvs(msg: str) -> bytes:
    """
    Generate an NVS binary message from a message string.

    :param str msg: message string
    :return: message bytes (b"" on error)
    :rtype: bytes
    """
    trace(4, "gen_nvs: msg=%s\n" % msg)
    args = [a for a in msg.split(" ") if a][:32]
    narg = len(args)
    if narg < 1:
        return b""
    q = bytearray([NVSSYNC])
    if args[0] == "CFG-PVTRATE":
        q += bytes([ID_XD7ADVANCED, ID_X02RATEPVT])
        if narg > 1:
            q.append(_atoi(args[1]) & 0xFF)
    elif args[0] == "CFG-RAWRATE":
        q.append(ID_XF4RATERAW)
        if narg > 1:
            r = _atoi(args[1])
            q.append({2: 5, 5: 2, 10: 1}.get(r, 10))
    elif args[0] == "CFG-SMOOTH":
        q += bytes([ID_XD7SMOOTH, 0x03, 0x01, 0x00])
    elif args[0] == "CFG-BINR":
        byte = 0
        for n in range(1, narg):
            c, v = _scan_hex2(args[n])
            if c == 1:
                byte = v
            if c:  # EOF (-1) appends the previous (in C uninitialised) value
                q.append(byte & 0xFF)
    else:
        return b""
    q += bytes([0x10, 0x03])
    return bytes(q)
