"""
crescent.py

Python port of rcv/crescent.c (rtklibexplorer RTKLIB 2.5.1): Hemisphere
Crescent/Eclipse receiver dependent functions.

Messages: bin 1 (position), 65 (GLONASS ephemeris), 66 (GLONASS L1/L2 raw),
76 (dual-frequency raw), 80 (WAAS), 94 (ion/utc), 95 (ephemeris), 96 (raw).

Options (raw.opt): -EPHALL -TTCORR -ENAGLO

Copyright (C) 2007-2020 T.Takasu (BSD-2-Clause). Python port for PyRTKLIB.
"""

import math

from pyrtklib.rtklib.rcv import fgetc, fread
from pyrtklib.rtklib.rcv._common import I2, I4, R4, R8, U1, U2, U4, cdiv, i32
from pyrtklib.rtklib.rcvraw import decode_frame, decode_glostr
from pyrtklib.rtklib.rtkcmn import (
    f32,
    getbitu,
    gpst2time,
    sat2freq,
    satno,
    time2gpst,
    time2str,
    timediff,
    trace,
)
from pyrtklib.rtklib.rtklib_h import *  # pylint: disable=wildcard-import,unused-wildcard-import

CRESSYNC = b"$BIN"
ID_CRESPOS = 1
ID_CRESGLOEPH = 65
ID_CRESGLORAW = 66
ID_CRESRAW2 = 76
ID_CRESWAAS = 80
ID_CRESIONUTC = 94
ID_CRESEPH = 95
ID_CRESRAW = 96
SNR2CN0_L1 = 30.0
SNR2CN0_L2 = 30.0


def _floor(x: float) -> float:
    """C floor() (NaN/inf pass through)"""
    return float(math.floor(x)) if math.isfinite(x) else x


def chksum(buff, len_: int) -> bool:
    """
    Checksum.

    :param bytearray buff: data buffer
    :param int len_: length
    :return: True if the checksum is correct
    :rtype: bool
    """
    s = 0
    for i in range(8, len_ - 4):
        s = (s + buff[i]) & 0xFFFF
    trace(
        4,
        "checksum=%02X%02X %02X%02X:%02X%02X\n"
        % (
            s >> 8,
            s & 0xFF,
            buff[len_ - 3],
            buff[len_ - 4],
            buff[len_ - 2],
            buff[len_ - 1],
        ),
    )
    return (
        (s >> 8) == buff[len_ - 3]
        and (s & 0xFF) == buff[len_ - 4]
        and buff[len_ - 2] == 0x0D
        and buff[len_ - 1] == 0x0A
    )


def decode_crespos(raw) -> int:
    """
    Decode bin 1 position/velocity.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 8
    trace(4, "decode_crespos: len=%d\n" % raw.len)
    if raw.len != 64:
        trace(2, "crescent bin 1 message length error: len=%d\n" % raw.len)
        return -1
    ns = U1(b, p + 1)
    week = U2(b, p + 2)
    tow = R8(b, p + 4)
    pos = [R8(b, p + 12), R8(b, p + 20), R4(b, p + 28)]
    std = R4(b, p + 44)
    mode = U2(b, p + 48)
    try:
        tstr = time2str(gpst2time(week, tow), 3)
    except (ValueError, OverflowError, IndexError):
        tstr = ""
    trace(
        3,
        "$BIN1 %s %13.9f %14.9f %10.4f %4d %3d %.3f\n"
        % (
            tstr,
            pos[0],
            pos[1],
            pos[2],
            1 if mode == 6 else (2 if mode > 4 else (5 if mode > 1 else 0)),
            ns,
            std,
        ),
    )
    return 0


def _lli(sc, lockt) -> int:
    return 1 if ((sc & 0xFF) - (int(lockt) & 0xFF)) > 0 else 0


def _clear(d, j):
    d.L[j] = d.P[j] = 0.0
    d.D[j] = d.SNR[j] = 0.0
    d.LLI[j] = 0
    d.code[j] = CODE_NONE


def decode_cresraw(raw) -> int:
    """
    Decode bin 96 raw phase and code.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 8
    freq = FREQL1
    toff = 0.0
    lli = 0
    trace(4, "decode_cresraw: len=%d\n" % raw.len)
    if raw.len != 312:
        trace(2, "crescent bin 96 message length error: len=%d\n" % raw.len)
        return -1
    week = U2(b, p + 2)
    tow = R8(b, p + 4)
    tows = _floor(tow * 1000.0 + 0.5) / 1000.0
    time = gpst2time(week, tows)
    if "-TTCORR" in raw.opt:
        toff = CLIGHT * (tows - tow)
    n = 0
    p += 12
    for _ in range(12):
        if n >= MAXOBS:
            break
        q = p
        p += 24
        word1 = U4(b, q)
        word2 = I4(b, q + 4)
        prn = word1 & 0xFF
        if prn == 0:
            continue
        sat = satno(SYS_GPS if prn <= MAXPRNGPS else SYS_SBS, prn)
        if not sat:
            trace(2, "creasent bin 96 satellite number error: prn=%d\n" % prn)
            continue
        pr = R8(b, q + 8) - toff
        cp = R8(b, q + 16) - toff
        if not word2 & 1:
            cp = 0.0
        sn = (word1 >> 8) & 0xFF
        snr = 0.0 if sn == 0 else 10.0 * math.log10(0.8192 * sn) + SNR2CN0_L1
        sc = word1 >> 24
        if raw.time.time != 0:
            lli = _lli(sc, raw.lockt[sat - 1][0])
        raw.lockt[sat - 1][0] = float(sc & 0xFF)
        dop = cdiv(word2, 16) / 4096.0
        d = raw.obs.data[n]
        d.time = time
        d.sat = sat
        d.P[0] = pr
        d.L[0] = cp * freq / CLIGHT
        d.D[0] = -f32(dop * freq / CLIGHT)
        d.SNR[0] = f32(snr)
        d.LLI[0] = lli & 0xFF
        d.code[0] = CODE_L1C
        for j in range(1, NFREQ):
            _clear(d, j)
        n += 1
    raw.time = time
    raw.obs.n = n
    return 1


def _dualfreq(b, p, i, lockt, sat, raw, l2):
    """L1/L2 Obs (12 bytes) at p+12*i -> (pr, cp, dop, snr, lli)"""
    word1 = U4(b, p + 12 * i)
    word2 = U4(b, p + 4 + 12 * i)
    word3 = U4(b, p + 8 + 12 * i)
    sn = word1 & 0xFFF
    snr = (
        0.0
        if sn == 0
        else 10.0 * math.log10((0.1164 if l2 else 0.1024) * sn)
        + (SNR2CN0_L2 if l2 else SNR2CN0_L1)
    )
    sc = word1 >> 24
    k = 1 if l2 else 0
    cond = (raw.time.time == 0) if l2 else (raw.time.time != 0)
    lli = _lli(sc, lockt[sat - 1][k]) if cond else 0
    lli |= 2 if (word1 >> 12) & 7 else 0
    lockt[sat - 1][k] = float(sc & 0xFF)
    dop = ((word2 >> 1) & 0x7FFFFF) / 512.0
    if (word2 >> 24) & 1:
        dop = -dop
    return word2, word3, snr, lli, dop


def _carrier(pr, freq, word2, word3):
    cp = _floor(pr * freq / CLIGHT / 8192.0) * 8192.0
    cp += ((word2 & 0xFE000000) + ((word3 & 0xFFFF0000) >> 7)) / 524288.0
    if cp - pr * freq / CLIGHT < -4096.0:
        cp += 8192.0
    elif cp - pr * freq / CLIGHT > 4096.0:
        cp -= 8192.0
    return cp


def _store2(raw, n, time, sat, i, pr, cp, dop, snr, lli, freq, toff):
    d = raw.obs.data[n]
    d.time = time
    d.sat = sat
    for j in range(NFREQ):
        if j == 0 or (j == 1 and i < 12):
            d.P[j] = 0.0 if pr[j] == 0.0 else pr[j] - toff
            d.L[j] = 0.0 if cp[j] == 0.0 else cp[j] - toff * freq[j] / CLIGHT
            d.D[j] = -f32(dop[j])
            d.SNR[j] = f32(snr[j])
            d.LLI[j] = lli[j] & 0xFF
            d.code[j] = CODE_L1C if j == 0 else CODE_L2P
        else:
            _clear(d, j)


def _raw_header(raw):
    b = raw.buff
    tow = R8(b, 8)
    week = U2(b, 16)
    tows = _floor(tow * 1000.0 + 0.5) / 1000.0
    time = gpst2time(week, tows)
    toff = CLIGHT * (tows - tow) if "-TTCORR" in raw.opt else 0.0
    n = raw.obs.n if abs(timediff(time, raw.time)) < 1e-9 else 0
    return time, toff, n


def decode_cresraw2(raw) -> int:
    """
    Decode bin 76 dual-freq raw phase and code.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    cp = [0.0, 0.0]
    pr = [0.0, 0.0]
    dop = [0.0, 0.0]
    snr = [0.0, 0.0]
    lli = [0, 0]
    freq = [FREQL1, FREQL2]
    trace(4, "decode_cresraw2: len=%d\n" % raw.len)
    if raw.len != 460:
        trace(2, "crescent bin 76 message length error: len=%d\n" % raw.len)
        return -1
    time, toff, n = _raw_header(raw)
    p = 8 + 16
    for i in range(15):
        if n >= MAXOBS:
            break
        word1 = U4(b, p + 324 + 4 * i)
        prn = word1 & 0xFF
        if prn == 0:
            continue
        sat = satno(SYS_GPS if prn <= MAXPRNGPS else SYS_SBS, prn)
        if not sat:
            trace(2, "creasent bin 76 satellite number error: prn=%d\n" % prn)
            continue
        pr1 = (word1 >> 13) * 256.0
        word2, word3, snr[0], lli[0], dop[0] = _dualfreq(
            b, p + 144, i, raw.lockt, sat, raw, False
        )
        pr[0] = pr1 + (word3 & 0xFFFF) / 256.0
        cp[0] = _carrier(pr[0], freq[0], word2, word3)
        if i < 12:
            word2, word3, snr[1], lli[1], dop[1] = _dualfreq(
                b, p, i, raw.lockt, sat, raw, True
            )
            pr[1] = (word3 & 0xFFFF) / 256.0
            if pr[1] != 0.0:
                pr[1] += pr1
                if pr[1] - pr[0] < -128.0:
                    pr[1] += 256.0
                elif pr[1] - pr[0] > 128.0:
                    pr[1] -= 256.0
                cp[1] = _carrier(pr[1], freq[1], word2, word3)
            else:
                cp[1] = 0.0
        _store2(raw, n, time, sat, i, pr, cp, dop, snr, lli, freq, toff)
        n += 1
    raw.time = time
    raw.obs.n = n
    if "-ENAGLO" in raw.opt:
        return 0
    return 1


def decode_creseph(raw) -> int:
    """
    Decode bin 95 ephemeris.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 8
    eph = eph_t()
    trace(4, "decode_creseph: len=%d\n" % raw.len)
    if raw.len != 140:
        trace(2, "crescent bin 95 message length error: len=%d\n" % raw.len)
        return -1
    prn = U2(b, p)
    sat = satno(SYS_GPS, prn)
    if not sat:
        trace(2, "crescent bin 95 satellite number error: prn=%d\n" % prn)
        return -1
    buff = bytearray(90)
    for i in range(3):
        for j in range(10):
            word = U4(b, p + 8 + i * 40 + j * 4) >> 6
            for k in range(3):
                buff[i * 30 + j * 3 + k] = (word >> (8 * (2 - k))) & 0xFF
    if not decode_frame(buff, SYS_GPS, eph, None, None, None):
        trace(2, "crescent bin 95 navigation frame error: prn=%d\n" % prn)
        return -1
    if "-EPHALL" not in raw.opt:
        if eph.iode == raw.nav.eph[sat - 1].iode:
            return 0
    eph.sat = sat
    raw.nav.eph[sat - 1] = eph
    raw.ephsat = sat
    raw.ephset = 0
    return 2


def decode_cresionutc(raw) -> int:
    """
    Decode bin 94 ion/UTC parameters.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 8
    trace(4, "decode_cresionutc: len=%d\n" % raw.len)
    if raw.len != 108:
        trace(2, "crescent bin 94 message length error: len=%d\n" % raw.len)
        return -1
    for i in range(8):
        raw.nav.ion_gps[i] = R8(b, p + i * 8)
    raw.nav.utc_gps[0] = R8(b, p + 64)
    raw.nav.utc_gps[1] = R8(b, p + 72)
    raw.nav.utc_gps[2] = float(U4(b, p + 80))
    raw.nav.utc_gps[3] = float(U2(b, p + 84))
    raw.nav.utc_gps[4] = float(I2(b, p + 90))
    return 9


def decode_creswaas(raw) -> int:
    """
    Decode bin 80 waas messages.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 8
    trace(4, "decode_creswaas: len=%d\n" % raw.len)
    if raw.len != 52:
        trace(2, "creasent bin 80 message length error: len=%d\n" % raw.len)
        return -1
    prn = U2(b, p)
    if prn < MINPRNSBS or MAXPRNSBS < prn:
        trace(2, "creasent bin 80 satellite number error: prn=%d\n" % prn)
        return -1
    raw.sbsmsg.prn = prn
    raw.sbsmsg.tow = i32(U4(b, p + 4))
    tow, raw.sbsmsg.week = time2gpst(raw.time)
    if raw.sbsmsg.tow < tow - 302400.0:
        raw.sbsmsg.week += 1
    elif raw.sbsmsg.tow > tow + 302400.0:
        raw.sbsmsg.week -= 1
    k = 0
    for i in range(8):
        if k >= 29:
            break
        word = U4(b, p + 8 + i * 4)
        for j in range(4):
            if k >= 29:
                break
            raw.sbsmsg.msg[k] = (word >> ((3 - j) * 8)) & 0xFF
            k += 1
    raw.sbsmsg.msg[28] &= 0xC0
    return 3


def decode_cresgloraw(raw) -> int:
    """
    Decode bin 66 GLONASS L1/L2 code and carrier phase.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    cp = [0.0, 0.0]
    pr = [0.0, 0.0]
    dop = [0.0, 0.0]
    snr = [0.0, 0.0]
    lli = [0, 0]
    freq = [0.0, 0.0]
    trace(4, "decode_cregloraw: len=%d\n" % raw.len)
    if "-ENAGLO" not in raw.opt:
        return 0
    if raw.len != 364:
        trace(2, "crescent bin 66 message length error: len=%d\n" % raw.len)
        return -1
    time, toff, n = _raw_header(raw)
    p = 8 + 16
    for i in range(12):
        if n >= MAXOBS:
            break
        word1 = U4(b, p + 288 + 4 * i)
        prn = word1 & 0xFF
        if prn == 0:
            continue
        sat = satno(SYS_GLO, prn)
        if not sat:
            trace(2, "creasent bin 66 satellite number error: prn=%d\n" % prn)
            continue
        pr1 = (word1 >> 13) * 256.0
        freq[0] = sat2freq(sat, CODE_L1C, raw.nav)
        freq[1] = sat2freq(sat, CODE_L2C, raw.nav)
        word2, word3, snr[0], lli[0], dop[0] = _dualfreq(
            b, p, i, raw.lockt, sat, raw, False
        )
        pr[0] = pr1 + (word3 & 0xFFFF) / 256.0
        cp[0] = _carrier(pr[0], freq[0], word2, word3)
        word2, word3, snr[1], lli[1], dop[1] = _dualfreq(
            b, p + 144, i, raw.lockt, sat, raw, True
        )
        pr[1] = (word3 & 0xFFFF) / 256.0
        if pr[1] != 0.0:
            pr[1] += pr1
            if pr[1] - pr[0] < -128.0:
                pr[1] += 256.0
            elif pr[1] - pr[0] > 128.0:
                pr[1] -= 256.0
            cp[1] = _carrier(pr[1], freq[1], word2, word3)
        _store2(raw, n, time, sat, i, pr, cp, dop, snr, lli, freq, toff)
        n += 1
    raw.time = time
    raw.obs.n = n
    return 1


def decode_cresgloeph(raw) -> int:
    """
    Decode bin 65 GLONASS ephemeris.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 8
    geph = geph_t()
    trace(4, "decode_cregloeph: len=%d\n" % raw.len)
    if "-ENAGLO" not in raw.opt:
        return 0
    prn = U1(b, p)
    frq = U1(b, p + 1) - 8
    p += 8
    sat = satno(SYS_GLO, prn)
    if not sat:
        trace(2, "creasent bin 65 satellite number error: prn=%d\n" % prn)
        return -1
    sf = raw.subfrm[sat - 1]
    st = bytearray(12)
    for i in range(5):
        for j in range(3):
            for k in range(3, -1, -1):
                st[k + j * 4] = U1(b, p)
                p += 1
        no = getbitu(st, 1, 4)
        if no != i + 1:
            trace(
                2,
                "creasent bin 65 string no error: sat=%2d no=%d %d\n"
                % (sat, i + 1, no),
            )
            return -1
        sf[10 * i : 10 * i + 10] = st[:10]
    geph.tof = raw.time
    if not decode_glostr(sf, geph, None) or geph.sat != sat:
        return -1
    geph.frq = frq
    if "-EPHALL" not in raw.opt:
        if geph.iode == raw.nav.geph[prn - 1].iode:
            return 0
    raw.nav.geph[prn - 1] = geph
    raw.ephsat = sat
    raw.ephset = 0
    return 2


_DECODE = {
    ID_CRESPOS: decode_crespos,
    ID_CRESRAW: decode_cresraw,
    ID_CRESRAW2: decode_cresraw2,
    ID_CRESEPH: decode_creseph,
    ID_CRESWAAS: decode_creswaas,
    ID_CRESIONUTC: decode_cresionutc,
    ID_CRESGLORAW: decode_cresgloraw,
    ID_CRESGLOEPH: decode_cresgloeph,
}


def decode_cres(raw) -> int:
    """
    Decode Crescent raw message.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    type_ = U2(raw.buff, 4)
    trace(3, "decode_cres: type=%2d len=%d\n" % (type_, raw.len))
    if not chksum(raw.buff, raw.len):
        trace(2, "crescent checksum error: type=%2d len=%d\n" % (type_, raw.len))
        return -1
    if raw.outtype:
        raw.msgtype = "HEMIS %2d (%4d):" % (type_, raw.len)
    fn = _DECODE.get(type_)
    return fn(raw) if fn else 0


def sync_cres(buff, data: int) -> bool:
    """
    Synchronize the buffer to a message header.

    :param bytearray buff: data buffer
    :param int data: data byte (0-255)
    :return: True if the start of a message was found
    :rtype: bool
    """
    buff[0] = buff[1]
    buff[1] = buff[2]
    buff[2] = buff[3]
    buff[3] = data
    return bytes(buff[0:4]) == CRESSYNC


def input_cres(raw, data: int) -> int:
    """
    Input Hemisphere Crescent raw message from stream.

    :param raw_t raw: receiver raw data control struct
    :param int data: stream data (1 byte)
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    trace(5, "input_cres: data=%02x\n" % data)
    if raw.nbyte == 0:
        if not sync_cres(raw.buff, data):
            return 0
        raw.nbyte = 4
        return 0
    raw.buff[raw.nbyte] = data
    raw.nbyte += 1
    if raw.nbyte == 8:
        raw.len = U2(raw.buff, 6) + 12
        if raw.len > MAXRAWLEN:
            trace(2, "cresent length error: len=%d\n" % raw.len)
            raw.nbyte = 0
            return -1
    if raw.nbyte < 8 or raw.nbyte < raw.len:
        return 0
    raw.nbyte = 0
    return decode_cres(raw)


def input_cresf(raw, fp) -> int:
    """
    Input Hemisphere Crescent raw message from file (fp: rtcm.CFile).

    :param raw_t raw: receiver raw data control struct
    :param CFile fp: file pointer
    :return: status (-2: end of file, -1: error message, 0: no message, 1: observation
        data, 2: ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC
        parameters)
    :rtype: int
    """
    trace(4, "input_cresf:\n")
    if raw.nbyte == 0:
        i = 0
        while True:
            data = fgetc(fp)
            if data < 0:
                return -2
            if sync_cres(raw.buff, data):
                break
            if i >= 4096:
                return 0
            i += 1
    b = fread(fp, 4)
    if len(b) < 4:
        return -2
    raw.buff[4:8] = b
    raw.nbyte = 8
    raw.len = U2(raw.buff, 6) + 12
    if raw.len > MAXRAWLEN:
        trace(2, "crescent length error: len=%d\n" % raw.len)
        raw.nbyte = 0
        return -1
    n = raw.len - 8
    b = fread(fp, n)
    if len(b) < n:
        return -2
    raw.buff[8 : 8 + n] = b
    raw.nbyte = 0
    return decode_cres(raw)
