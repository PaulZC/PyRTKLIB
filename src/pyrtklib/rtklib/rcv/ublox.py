"""
ublox.py

Python port of rcv/ublox.c (rtklibexplorer RTKLIB 2.5.1): u-blox receiver
dependent functions.

Supported messages: UBX-RXM-RAW, UBX-RXM-RAWX, UBX-RXM-SFRB, UBX-RXM-SFRBX,
UBX-NAV-SOL, UBX-NAV-TIMEGPS, UBX-TIM-TM2 and the unofficial UBX-TRK-MEAS,
UBX-TRK-D5, UBX-TRK-SFRBX.  Options (raw.opt): -EPHALL -INVCP -TADJ=tint
-STD_SLIP=std -MAX_STD_CP=std -MULTICODE -RCVSTDS -GALINAV -GALFNAV
-TRKM_ADJ=fw.  ``gen_ubx`` generates CFG-??? command messages.

Copyright (C) 2007-2020 T.Takasu, rtklibexplorer contributors (BSD-2-Clause).
Python port for PyRTKLIB.
"""

import math
import struct

from pyrtklib.rtklib.rcv import fgetc, fread, scan_float, scan_int
from pyrtklib.rtklib.rcvraw import (
    decode_bds_d1,
    decode_bds_d2,
    decode_frame,
    decode_gal_fnav,
    decode_gal_inav,
    decode_glostr,
    test_glostr,
)
from pyrtklib.rtklib.rtkcmn import (
    code2freq,
    code2idx,
    f32,
    getbitu,
    gpst2time,
    gpst2utc,
    rtk_crc24q,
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
from pyrtklib.rtklib.sbas import sbsdecodemsg

UBXSYNC1 = 0xB5
UBXSYNC2 = 0x62
UBXCFG = 0x06
PREAMB_CNAV = 0x8B

ID_NAVSOL = 0x0106
ID_NAVTIME = 0x0120
ID_RXMRAW = 0x0210
ID_RXMSFRB = 0x0211
ID_RXMSFRBX = 0x0213
ID_RXMRAWX = 0x0215
ID_TRKD5 = 0x030A
ID_TRKMEAS = 0x0310
ID_TRKSFRBX = 0x030F
ID_TIMTM2 = 0x0D03

FU1, FU2, FU4, FU8, FI1, FI2, FI4, FR4, FR8, FS32 = 1, 2, 3, 4, 5, 6, 7, 8, 9, 10

P2_10 = 0.0009765625
MAX_CPSTD_VALID_GEN8 = 5
MAX_CPSTD_VALID_GEN9 = 14
CPSTD_SLIP = 15

_NF = NFREQ + NEXOBS


def ROUND(x):
    """
    Round to the nearest integer (halves up).

    :param float x: input value
    :return: rounded value
    :rtype: int
    """
    return int(math.floor(x + 0.5))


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
    return v - 256 if v > 127 else v


def U2(b, p):
    """
    Get an unsigned 16-bit integer from a buffer.

    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: int
    """
    return b[p] | (b[p + 1] << 8)


def U4(b, p):
    """
    Get an unsigned 32-bit integer from a buffer.

    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: int
    """
    return struct.unpack_from("<I", b, p)[0]


def I4(b, p):
    """
    Get a signed 32-bit integer from a buffer.

    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: int
    """
    return struct.unpack_from("<i", b, p)[0]


def R4(b, p):
    """
    Get a single precision number from a buffer.

    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: float
    """
    return struct.unpack_from("<f", b, p)[0]


def R8(b, p):
    """
    Get a double precision number from a buffer.

    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: float
    """
    return struct.unpack_from("<d", b, p)[0]


def I8(b, p):
    """
    Get a signed 64-bit integer from a buffer.

    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: float
    """
    return I4(b, p + 4) * 4294967296.0 + U4(b, p)


def checksum(buff, len_: int) -> bool:
    """
    Checksum.

    :param bytearray buff: data buffer
    :param int len_: length
    :return: True if the checksum is correct
    :rtype: bool
    """
    cka = ckb = 0
    for i in range(2, len_ - 2):
        cka = (cka + buff[i]) & 0xFF
        ckb = (ckb + cka) & 0xFF
    return cka == buff[len_ - 2] and ckb == buff[len_ - 1]


def setcs(buff, len_: int):
    """
    Set the checksum of a UBX message.

    :param bytearray buff: data buffer
    :param int len_: length
    """
    cka = ckb = 0
    for i in range(2, len_ - 2):
        cka = (cka + buff[i]) & 0xFF
        ckb = (ckb + cka) & 0xFF
    buff[len_ - 2] = cka
    buff[len_ - 1] = ckb


_UBX_SYS = {
    0: SYS_GPS,
    1: SYS_SBS,
    2: SYS_GAL,
    3: SYS_CMP,
    5: SYS_QZS,
    6: SYS_GLO,
    7: SYS_IRN,
}


def ubx_sys(gnssid: int) -> int:
    """
    UBX GNSS ID to satellite system.

    :param int gnssid: GNSS identifier of the receiver protocol
    :return: satellite system (``SYS_???``, 0: unknown)
    :rtype: int
    """
    return _UBX_SYS.get(gnssid, 0)


_UBX_SIG = {
    SYS_GPS: {0: CODE_L1C, 3: CODE_L2L, 4: CODE_L2S, 6: CODE_L5I, 7: CODE_L5Q},
    SYS_GLO: {0: CODE_L1C, 2: CODE_L2C},
    SYS_GAL: {
        0: CODE_L1C,
        1: CODE_L1B,
        3: CODE_L5I,
        4: CODE_L5Q,
        5: CODE_L7I,
        6: CODE_L7Q,
        8: CODE_L6B,
        9: CODE_L6C,
        10: CODE_L6A,
    },
    SYS_QZS: {
        0: CODE_L1C,
        1: CODE_L1Z,
        4: CODE_L2S,
        5: CODE_L2L,
        8: CODE_L5I,
        9: CODE_L5Q,
        12: CODE_L1E,
    },
    SYS_CMP: {
        0: CODE_L2I,
        1: CODE_L2I,
        2: CODE_L7I,
        3: CODE_L7I,
        4: CODE_L6I,
        5: CODE_L1P,
        6: CODE_L1D,
        7: CODE_L5P,
        8: CODE_L5D,
        10: CODE_L6I,
    },
    SYS_IRN: {0: CODE_L5A},
    SYS_SBS: {0: CODE_L1C},
}
_UBX_SIG_COMB = {
    SYS_GPS: {0: CODE_L1C, 3: CODE_L2X, 4: CODE_L2X, 6: CODE_L5X, 7: CODE_L5X},
    SYS_GLO: {0: CODE_L1C, 2: CODE_L2C},
    SYS_GAL: {
        0: CODE_L1X,
        1: CODE_L1X,
        3: CODE_L5X,
        4: CODE_L5X,
        5: CODE_L7X,
        6: CODE_L7X,
        8: CODE_L6X,
        9: CODE_L6X,
        10: CODE_L6X,
    },
    SYS_QZS: {
        0: CODE_L1C,
        1: CODE_L1C,
        4: CODE_L2X,
        5: CODE_L2X,
        8: CODE_L5X,
        9: CODE_L5X,
    },
    SYS_CMP: {
        0: CODE_L2I,
        1: CODE_L2I,
        2: CODE_L7I,
        3: CODE_L7I,
        4: CODE_L6I,
        5: CODE_L1X,
        6: CODE_L1X,
        7: CODE_L5X,
        8: CODE_L5X,
        10: CODE_L6I,
    },
    SYS_IRN: {0: CODE_L5A},
    SYS_SBS: {0: CODE_L1C},
}


def ubx_sig(sys: int, sigid: int) -> int:
    """
    UBX signal ID to observation code.

    :param int sys: satellite system (``SYS_???``)
    :param int sigid: signal identifier of the receiver protocol
    :return: observation code (``CODE_???``)
    :rtype: int
    """
    return _UBX_SIG.get(sys, {}).get(sigid, CODE_NONE)


def ubx_sig_combined(sys: int, sigid: int) -> int:
    """
    UBX signal ID to observation code, with the codes of a signal combined.

    :param int sys: satellite system (``SYS_???``)
    :param int sigid: signal identifier of the receiver protocol
    :return: observation code (``CODE_???``)
    :rtype: int
    """
    return _UBX_SIG_COMB.get(sys, {}).get(sigid, CODE_NONE)


def sig_idx(sys: int, code: int) -> int:
    """
    Frequency index of an observation code.

    :param int sys: satellite system (``SYS_???``)
    :param int code: observation code (``CODE_???``)
    :return: frequency index (-1: not used)
    :rtype: int
    """
    idx = code2idx(sys, code)
    nex = NEXOBS
    if sys == SYS_GPS:
        if code == CODE_L2S:
            return -1 if nex < 1 else NFREQ  # L2CM
    elif sys == SYS_GAL:
        if code == CODE_L1B:
            return -1 if nex < 1 else NFREQ  # E1B
        if code == CODE_L7I:
            return -1 if nex < 2 else NFREQ + 1  # E5bI
    elif sys == SYS_QZS:
        if code == CODE_L2S:
            return -1 if nex < 1 else NFREQ  # L2CM
        if code == CODE_L1Z:
            return -1 if nex < 2 else NFREQ + 1  # L1S
    return idx if idx < NFREQ else -1


def _clear_obs(d, start: int, std: bool = True):
    for j in range(start, _NF):
        d.L[j] = d.P[j] = 0.0
        d.D[j] = d.SNR[j] = 0.0
        if std:
            d.Lstd[j] = d.Pstd[j] = 0.0
        d.LLI[j] = 0
        d.code[j] = CODE_NONE


def decode_rxmraw(raw) -> int:
    """
    Decode UBX-RXM-RAW: raw measurement data.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 6
    trace(4, "decode_rxmraw: len=%d\n" % raw.len)
    if raw.outtype:
        raw.msgtype = "UBX RXM-RAW   (%4d): nsat=%d" % (raw.len, U1(b, p + 6))
    tadj = scan_float(raw.opt, "-TADJ=", 0.0)
    toff = 0.0
    nsat = U1(b, p + 6)
    if raw.len < 12 + 24 * nsat:
        trace(2, "ubx rxmraw length error: len=%d nsat=%d\n" % (raw.len, nsat))
        return -1
    tow = U4(b, p)
    week = U2(b, p + 4)
    time = gpst2time(week, tow * 0.001)
    if week == 0:
        trace(3, "ubx rxmraw week=0 error: len=%d nsat=%d\n" % (raw.len, nsat))
        return 0
    if tadj > 0.0:
        tn = time2gpst(time)[0] / tadj
        toff = (tn - math.floor(tn + 0.5)) * tadj
        time = timeadd(time, -toff)
    tt = timediff(time, raw.time)
    n = 0
    p += 8
    i = 0
    while i < nsat and i < MAXOBS:
        d = raw.obs.data[n]
        d.time = time
        d.L[0] = R8(b, p) - toff * FREQL1
        d.P[0] = R8(b, p + 8) - toff * CLIGHT
        d.D[0] = R4(b, p + 16)
        prn = U1(b, p + 20)
        d.SNR[0] = float(I1(b, p + 22))
        d.LLI[0] = U1(b, p + 23)
        d.code[0] = CODE_L1C
        if "-INVCP" in raw.opt:
            d.L[0] = -d.L[0]
        sat = satno(SYS_SBS if MINPRNSBS <= prn else SYS_GPS, prn)
        i += 1
        p += 24
        if not sat:
            trace(2, "ubx rxmraw sat number error: prn=%d\n" % prn)
            continue
        d.sat = sat
        if d.LLI[0] & 1:
            raw.lockt[sat - 1][0] = 0.0
        elif tt < 1.0 or 10.0 < tt:
            raw.lockt[sat - 1][0] = 0.0
        else:
            raw.lockt[sat - 1][0] += tt
        _clear_obs(d, 1)
        n += 1
    raw.time = time
    raw.obs.n = n
    return 1


def decode_rxmrawx(raw) -> int:
    """
    Decode UBX-RXM-RAWX: multi-GNSS raw measurement data.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 6
    trace(4, "decode_rxmrawx: len=%d\n" % raw.len)
    if raw.len < 24:
        trace(2, "ubx rxmrawx length error: len=%d\n" % raw.len)
        return -1
    tow = R8(b, p)  # rcvTow (s)
    week = U2(b, p + 8)  # week
    nmeas = U1(b, p + 11)  # numMeas
    ver = U1(b, p + 13)  # version
    if raw.len < 24 + 32 * nmeas:
        trace(2, "ubx rxmrawx length error: len=%d nmeas=%d\n" % (raw.len, nmeas))
        return -1
    if week == 0:
        trace(3, "ubx rxmrawx week=0 error: len=%d nmeas=%d\n" % (raw.len, nmeas))
        return 0
    time = gpst2time(week, tow)
    if raw.outtype:
        raw.msgtype = "UBX RXM-RAWX  (%4d): time=%s nmeas=%d ver=%d" % (
            raw.len,
            time2str(time, 2),
            nmeas,
            ver,
        )
    tadj = scan_float(raw.opt, "-TADJ=", 0.0)
    toff = 0.0
    cpstd_valid = MAX_CPSTD_VALID_GEN9 if raw.rcvtype == 1 else MAX_CPSTD_VALID_GEN8
    cpstd_valid = scan_int(raw.opt, "-MAX_STD_CP=", cpstd_valid)
    cpstd_slip = scan_int(raw.opt, "-STD_SLIP=", CPSTD_SLIP)
    multicode = "-MULTICODE" in raw.opt
    rcvstds = "-RCVSTDS" in raw.opt
    if tadj > 0.0:
        tn = time2gpst(time)[0] / tadj
        toff = (tn - math.floor(tn + 0.5)) * tadj
        time = timeadd(time, -toff)
    data = raw.obs.data
    n = 0
    p += 16
    i = 0
    while i < nmeas and n < MAXOBS:
        q = p
        i += 1
        p += 32
        P = R8(b, q)  # prMes (m)
        L = R8(b, q + 8)  # cpMes (cyc)
        D = R4(b, q + 16)  # doMes (hz)
        gnss = U1(b, q + 20)
        svid = U1(b, q + 21)
        sigid = U1(b, q + 22)
        frqid = U1(b, q + 23)  # freqId (fcn + 7)
        lockt = U2(b, q + 24)  # locktime (ms)
        cn0 = U1(b, q + 26)  # cn0 (dBHz)
        prstd = U1(b, q + 27) & 15
        cpstd = U1(b, q + 28) & 15
        tstat = U1(b, q + 30)  # trkStat
        if not tstat & 1:
            P = 0.0
        if not (tstat & 2) or L == -0.5 or cpstd > cpstd_valid:
            L = 0.0  # invalid phase
        if sigid > 1:
            raw.rcvtype = 1  # flag as Gen9 receiver
        sys = ubx_sys(gnss)
        if not sys:
            trace(2, "ubx rxmrawx: system error gnss=%d\n" % gnss)
            continue
        prn = svid + (192 if sys == SYS_QZS else 0)
        sat = satno(sys, prn)
        if not sat:
            if sys == SYS_GLO and prn == 255:
                continue
            trace(2, "ubx rxmrawx sat number error: sys=%2d prn=%2d\n" % (sys, prn))
            continue
        if sys == SYS_GLO and not raw.nav.glo_fcn[prn - 1]:
            raw.nav.glo_fcn[prn - 1] = frqid - 7 + 8
        if ver >= 1:
            code = ubx_sig(sys, sigid) if multicode else ubx_sig_combined(sys, sigid)
        else:
            code = (
                CODE_L2I
                if sys == SYS_CMP
                else (CODE_L1X if sys == SYS_GAL else CODE_L1C)
            )
        idx = sig_idx(sys, code)
        if idx < 0:
            trace(2, "ubx rxmrawx signal error: sat=%2d sigid=%d\n" % (sat, sigid))
            continue
        if toff != 0.0:
            P -= toff * CLIGHT if P != 0.0 else 0.0
            L -= toff * code2freq(sys, code, frqid - 7) if L != 0.0 else 0.0
        # half-cycle shift correction for BDS GEO
        if sys == SYS_CMP and (prn <= 5 or prn >= 59) and L != 0.0:
            L += 0.5
        if sys == SYS_SBS:
            halfv = 1 if lockt > 8000 else 0
        else:
            halfv = 1 if tstat & 4 else 0
        halfc = 1 if tstat & 8 else 0
        slip = (
            1
            if (
                lockt == 0
                or lockt * 1e-3 < raw.lockt[sat - 1][idx]
                or halfc != raw.halfc[sat - 1][idx]
            )
            else 0
        )
        if cpstd >= cpstd_slip:
            slip = LLI_SLIP
        if slip:
            raw.lockflag[sat - 1][idx] = slip
        raw.lockt[sat - 1][idx] = lockt * 1e-3
        LLI = LLI_HALFC if (not halfv and L != 0.0) else 0
        LLI |= LLI_HALFA if halfc else 0
        LLI |= LLI_SLIP if halfc != raw.halfc[sat - 1][idx] else 0
        raw.halfc[sat - 1][idx] = halfc
        if L != 0.0:
            LLI |= LLI_SLIP if raw.lockflag[sat - 1][idx] > 0.0 else 0
        j = 0
        while j < n:
            if data[j].sat == sat:
                break
            j += 1
        if j >= n:
            d = data[n]
            d.time = time
            d.sat = sat
            d.rcv = 0
            _clear_obs(d, 0)
            n += 1
        d = data[j]
        d.L[idx] = L
        d.P[idx] = P
        d.Lstd[idx] = f32(cpstd * 0.004) if rcvstds else 0.0
        d.Pstd[idx] = f32(0.01 * math.pow(2, prstd)) if rcvstds else 0.0
        d.D[idx] = D
        d.SNR[idx] = float(cn0)
        d.LLI[idx] = LLI & 0xFF
        d.code[idx] = code
        if L != 0.0:
            raw.lockflag[sat - 1][idx] = 0
    raw.time = time
    raw.obs.n = n
    return 1


def decode_navsol(raw) -> int:
    """
    Decode UBX-NAV-SOL: navigation solution.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 6
    trace(4, "decode_navsol: len=%d\n" % raw.len)
    if raw.outtype:
        raw.msgtype = "UBX NAV-SOL   (%4d):" % raw.len
    itow = U4(b, p)
    ftow = I4(b, p + 4)
    week = U2(b, p + 8)
    if (U1(b, p + 11) & 0x0C) == 0x0C:
        raw.time = gpst2time(
            week, (itow - (1 << 32) if itow >= 1 << 31 else itow) * 1e-3 + ftow * 1e-9
        )
    return 0


def decode_navtime(raw) -> int:
    """
    Decode UBX-NAV-TIMEGPS: GPS time solution.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 6
    trace(4, "decode_navtime: len=%d\n" % raw.len)
    if raw.outtype:
        raw.msgtype = "UBX NAV-TIME  (%4d):" % raw.len
    itow = U4(b, p)
    ftow = I4(b, p + 4)
    week = U2(b, p + 8)
    if (U1(b, p + 11) & 0x03) == 0x03:
        raw.time = gpst2time(
            week, (itow - (1 << 32) if itow >= 1 << 31 else itow) * 1e-3 + ftow * 1e-9
        )
    return 0


_P_ADJ_FW2 = (0, 0, 0, 0, 1, 3, 2, 0, -4, -3, -9, -8, -7, -4, 0)
_P_ADJ_FW3 = (11, 13, 13, 14, 14, 13, 12, 10, 8, 6, 5, 5, 5, 7, 0)


def decode_trkmeas(raw) -> int:
    """
    Decode UBX-TRK-MEAS: trace measurement data (unofficial).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    trace(4, "decode_trkmeas: len=%d\n" % raw.len)
    if raw.outtype:
        raw.msgtype = "UBX TRK-MEAS  (%4d):" % raw.len
    if not raw.time.time:
        return 0
    fw = scan_int(raw.opt, "-TRKM_ADJ=", 0)
    nch = U1(b, 6 + 2)
    if raw.len < 112 + nch * 56:
        trace(2, "decode_trkmeas: length error len=%d nch=%2d\n" % (raw.len, nch))
        return -1
    tr = -1.0
    for i in range(nch):
        p = 110 + i * 56
        if U1(b, p + 1) < 4 or ubx_sys(U1(b, p + 4)) != SYS_GPS:
            continue
        t = I8(b, p + 24) * P2_32 / 1000.0
        tr = max(tr, t)
    if tr < 0.0:
        return 0
    tr = ROUND((tr + 0.08) / 0.1) * 0.1
    t, week = time2gpst(raw.time)
    if tr < t - 302400.0:
        week += 1
    elif tr > t + 302400.0:
        week -= 1
    time = gpst2time(week, tr)
    utc_gpst = timediff(gpst2utc(time), time)
    rcvstds = "-RCVSTDS" in raw.opt
    n = 0
    for i in range(nch):
        p = 110 + i * 56
        qi = U1(b, p + 1)
        if qi < 4 or 7 < qi:
            continue
        sys = ubx_sys(U1(b, p + 4))
        if not sys:
            trace(2, "ubx trkmeas: system error\n")
            continue
        prn = U1(b, p + 5) + (192 if sys == SYS_QZS else 0)
        sat = satno(sys, prn)
        if not sat:
            trace(2, "ubx trkmeas sat number error: sys=%2d prn=%2d\n" % (sys, prn))
            continue
        ts = I8(b, p + 24) * P2_32 / 1000.0
        if sys == SYS_CMP:
            ts += 14.0  # bdt  -> gpst
        elif sys == SYS_GLO:
            ts -= 10800.0 + utc_gpst  # glot -> gpst
        tau = tr - ts
        if tau < -302400.0:
            tau += 604800.0
        elif tau > 302400.0:
            tau -= 604800.0
        frq = U1(b, p + 7) - 7
        flag = U1(b, p + 8)
        lock2 = U1(b, p + 17)
        snr = U2(b, p + 20) / 256.0
        adr = I8(b, p + 32) * P2_32 + (0.5 if flag & 0x40 else 0.0)
        dop = I4(b, p + 40) * P2_10 * 10.0
        if lock2 == 0 or lock2 < raw.lockt[sat - 1][0]:
            raw.lockt[sat - 1][1] = 1.0
        raw.lockt[sat - 1][0] = float(lock2)
        if not flag & 0x20:
            continue
        d = raw.obs.data[n]
        d.time = time
        d.sat = sat
        d.P[0] = tau * CLIGHT
        d.L[0] = -adr
        d.D[0] = f32(dop)
        d.SNR[0] = f32(snr)
        d.code[0] = CODE_L2I if sys == SYS_CMP else CODE_L1C
        d.Lstd[0] = f32((8 - qi) * 0.004) if rcvstds else 0.0
        d.LLI[0] = 1 if raw.lockt[sat - 1][1] > 0.0 else 0
        if sys == SYS_SBS:
            d.LLI[0] |= 0 if lock2 > 142 else 2
        else:
            d.LLI[0] |= 0 if flag & 0x80 else 2
        raw.lockt[sat - 1][1] = 0.0
        if sys == SYS_GLO and -7 <= frq <= 7:
            if fw == 2:
                d.P[0] += float(_P_ADJ_FW2[frq + 7])
            if fw == 3:
                d.P[0] += float(_P_ADJ_FW3[frq + 7])
        _clear_obs(d, 1)
        n += 1
    if n <= 0:
        return 0
    raw.time = time
    raw.obs.n = n
    return 1


def decode_trkd5(raw) -> int:
    """
    Decode UBX-TRKD5: trace measurement data (unofficial).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    trace(4, "decode_trkd5: len=%d\n" % raw.len)
    if raw.outtype:
        raw.msgtype = "UBX TRK-D5    (%4d):" % raw.len
    if not raw.time.time:
        return 0
    utc_gpst = timediff(gpst2utc(raw.time), raw.time)
    type_ = U1(b, 6)
    if type_ == 3:
        off, len_ = 86, 56
    elif type_ == 6:
        off, len_ = 86, 64  # u-blox 7
    else:
        off, len_ = 78, 56
    tr = -1.0
    p = off
    while p < raw.len - 2:
        qi = U1(b, p + 41) & 7
        if not (qi < 4 or 7 < qi):
            t = I8(b, p) * P2_32 / 1000.0
            if ubx_sys(U1(b, p + 56)) == SYS_GLO:
                t -= 10800.0 + utc_gpst
            if t > tr:
                tr = t
                break
        p += len_
    if tr < 0.0:
        return 0
    tr = ROUND((tr + 0.08) / 0.1) * 0.1
    t, week = time2gpst(raw.time)
    if tr < t - 302400.0:
        week += 1
    elif tr > t + 302400.0:
        week -= 1
    time = gpst2time(week, tr)
    trace(4, "time=%s\n" % time2str(time, 0))
    n = 0
    p = off - len_
    while True:
        p += len_
        if not p < raw.len - 2:
            break
        qi = U1(b, p + 41) & 7
        if qi < 4 or 7 < qi:
            continue
        if type_ == 6:
            sys = ubx_sys(U1(b, p + 56))
            if not sys:
                trace(2, "ubx trkd5: system error\n")
                continue
            prn = U1(b, p + 57) + (192 if sys == SYS_QZS else 0)
        else:
            prn = U1(b, p + 34)
            sys = SYS_GPS if prn < MINPRNSBS else SYS_SBS
        sat = satno(sys, prn)
        if not sat:
            trace(2, "ubx trkd5 sat number error: sys=%2d prn=%2d\n" % (sys, prn))
            continue
        ts = I8(b, p) * P2_32 / 1000.0
        if sys == SYS_GLO:
            ts -= 10800.0 + utc_gpst
        tau = tr - ts
        if tau < -302400.0:
            tau += 604800.0
        elif tau > 302400.0:
            tau -= 604800.0
        flag = U1(b, p + 54)
        adr = 0.0 if qi < 6 else I8(b, p + 8) * P2_32 + (0.5 if flag & 0x01 else 0.0)
        dop = I4(b, p + 16) * P2_10 / 4.0
        snr = U2(b, p + 32) / 256.0
        if snr <= 10.0:
            raw.lockt[sat - 1][1] = 1.0
        if not flag & 0x08:
            continue
        d = raw.obs.data[n]
        d.time = time
        d.sat = sat
        d.P[0] = tau * CLIGHT
        d.L[0] = -adr
        d.D[0] = f32(dop)
        d.SNR[0] = f32(snr)
        d.code[0] = CODE_L2I if sys == SYS_CMP else CODE_L1C
        d.LLI[0] = 1 if raw.lockt[sat - 1][1] > 0.0 else 0
        raw.lockt[sat - 1][1] = 0.0
        _clear_obs(d, 1, std=False)
        n += 1
    if n <= 0:
        return 0
    raw.time = time
    raw.obs.n = n
    return 1


def adj_utcweek(time, utc):
    """
    Convert the 8-bit week of the UTC parameters to the full week.

    :param gtime_t time: time
    :param list utc: UTC parameters
    """
    _, week = time2gpst(time)
    utc[3] += week // 256 * 256
    if utc[3] < week - 127:
        utc[3] += 256.0
    elif utc[3] > week + 127:
        utc[3] -= 256.0
    utc[5] += utc[3] / 256 * 256
    if utc[5] < utc[3] - 127:
        utc[5] += 256.0
    elif utc[5] > utc[3] + 127:
        utc[5] -= 256.0


def decode_eph(raw, sat) -> int:
    """
    Decode GPS/QZSS ephemeris.

    :param raw_t raw: receiver raw data control struct
    :param int sat: satellite number
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    eph = eph_t(0, 0, 0)
    sys = satsys(sat)[0]
    if not decode_frame(raw.subfrm[sat - 1], sys, eph, None, None, None):
        return 0
    if "-EPHALL" not in raw.opt:
        e0 = raw.nav.eph[sat - 1]
        if (
            eph.iode == e0.iode
            and eph.iodc == e0.iodc
            and timediff(eph.toe, e0.toe) == 0.0
            and timediff(eph.toc, e0.toc) == 0.0
        ):
            return 0
    eph.sat = sat
    raw.nav.eph[sat - 1] = eph
    raw.ephsat = sat
    raw.ephset = 0
    return 2


def decode_ionutc(raw, sat) -> int:
    """
    Decode GPS/QZSS ION/UTC parameters.

    :param raw_t raw: receiver raw data control struct
    :param int sat: satellite number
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
        raw.nav.ion_qzs[:8] = ion
        raw.nav.utc_qzs[:8] = utc
    else:
        raw.nav.ion_gps[:8] = ion
        raw.nav.utc_gps[:8] = utc
    return 9


def decode_nav(raw, sat, off) -> int:
    """
    Decode GPS/QZSS navigation data.

    :param raw_t raw: receiver raw data control struct
    :param int sat: satellite number
    :param int off: offset of the subframe data in the message
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 6 + off
    if raw.len < 48 + off:
        trace(2, "ubx rxmsfrbx nav length error: sat=%d len=%d\n" % (sat, raw.len))
        return -1
    if (U4(b, p) >> 24) == PREAMB_CNAV:
        trace(3, "ubx rxmsfrbx nav unsupported sat=%d len=%d\n" % (sat, raw.len))
        return 0
    buff = bytearray(30)
    for i in range(10):  # 24 x 10 bits w/o parity
        setbitu(buff, 24 * i, 24, U4(b, p) >> 6)
        p += 4
    id_ = getbitu(buff, 43, 3)
    if id_ < 1 or id_ > 5:
        trace(2, "ubx rxmsfrbx nav subframe id error: sat=%d id=%d\n" % (sat, id_))
        return -1
    sf = raw.subfrm[sat - 1]
    sf[(id_ - 1) * 30 : id_ * 30] = buff
    if id_ == 3:
        return decode_eph(raw, sat)
    if id_ in (4, 5):
        ret = decode_ionutc(raw, sat)
        sf[(id_ - 1) * 30 : id_ * 30] = bytes(30)
        return ret
    return 0


def decode_inav(raw, sat, off) -> int:
    """
    Decode Galileo I/NAV navigation data.

    :param raw_t raw: receiver raw data control struct
    :param int sat: satellite number
    :param int off: offset
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    if "-GALFNAV" in raw.opt:
        return 0
    eph = eph_t(0, 0, 0)
    ion = [0.0] * 4
    utc = [0.0] * 8
    b = raw.buff
    p = 6 + off
    if raw.len < 40 + off:
        trace(2, "ubx rxmsfrbx inav length error: sat=%d len=%d\n" % (sat, raw.len))
        return -1
    if raw.len < 36 + off:
        return 0  # E5b I/NAV
    buff = bytearray(32)
    for i in range(8):
        setbitu(buff, 32 * i, 32, U4(b, p))
        p += 4
    part1 = getbitu(buff, 0, 1)
    page1 = getbitu(buff, 1, 1)
    part2 = getbitu(buff, 128, 1)
    page2 = getbitu(buff, 129, 1)
    if part1 != 0 or part2 != 1:
        trace(3, "ubx rxmsfrbx inav page even/odd error: sat=%d\n" % sat)
        return -1
    if page1 == 1 or page2 == 1:
        return 0  # alert page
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
        trace(2, "ubx rxmsfrbx inav crc error: sat=%d\n" % sat)
        return -1
    type_ = getbitu(buff, 2, 6)  # word type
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
        trace(2, "ubx rxmsfrbx inav satellite error: sat=%d %d\n" % (sat, eph.sat))
        return -1
    eph.code |= 1 << 0  # data source: E1
    adj_utcweek(raw.time, utc)
    raw.nav.ion_gal[:4] = ion
    raw.nav.utc_gal[:8] = utc
    if "-EPHALL" not in raw.opt:
        e0 = raw.nav.eph[sat - 1]
        if (
            eph.iode == e0.iode
            and timediff(eph.toe, e0.toe) == 0.0
            and timediff(eph.toc, e0.toc) == 0.0
        ):
            return 0
    raw.nav.eph[sat - 1] = eph
    raw.ephsat = sat
    raw.ephset = 0  # 0:I/NAV
    return 2


def decode_fnav(raw, sat, off) -> int:
    """
    Decode Galileo F/NAV navigation data.

    :param raw_t raw: receiver raw data control struct
    :param int sat: satellite number
    :param int off: offset
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    if "-GALINAV" in raw.opt:
        return 0
    if raw.len < 40 + off:
        trace(2, "ubx rxmsfrbx fnav length error: sat=%d len=%d\n" % (sat, raw.len))
        return -1
    buff = bytearray(32)
    for i in range(8):
        setbitu(buff, 32 * i, 32, U4(raw.buff, 6 + off + 4 * i))
    type_ = getbitu(buff, 0, 6)  # page type
    if type_ == 63:
        return 0  # dummy page
    if type_ < 1 or type_ > 6:
        trace(2, "ubx rxmsfrbx fnav page type error: sat=%d type=%d\n" % (sat, type_))
        return -1
    sf = raw.subfrm[sat - 1]
    k = 128 + (type_ - 1) * 31
    sf[k : k + 31] = buff[:31]
    if type_ != 4:
        return 0
    eph = eph_t(0, 0, 0)
    ion = [0.0] * 4
    utc = [0.0] * 8
    if not decode_gal_fnav(memoryview(sf)[128:], eph, ion, utc):
        return 0
    if eph.sat != sat:
        trace(2, "ubx rxmsfrbx fnav satellite error: sat=%d %d\n" % (sat, eph.sat))
        return -1
    eph.code |= (1 << 1) | (1 << 8)  # data source: E5a
    adj_utcweek(raw.time, utc)
    raw.nav.ion_gal[:4] = ion
    raw.nav.utc_gal[:8] = utc
    if "-EPHALL" not in raw.opt:
        e0 = raw.nav.eph[sat - 1 + MAXSAT]
        if (
            eph.iode == e0.iode
            and abs(timediff(eph.toe, e0.toe)) < 1e-9
            and abs(timediff(eph.toc, e0.toc)) < 1e-9
        ):
            return 0
    raw.nav.eph[sat - 1 + MAXSAT] = eph
    raw.ephsat = sat
    raw.ephset = 1  # 1:F/NAV
    return 2


def decode_cnav(raw, sat, off) -> int:
    """
    Decode BDS navigation data.

    :param raw_t raw: receiver raw data control struct
    :param int sat: satellite number
    :param int off: offset
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    eph = eph_t(0, 0, 0)
    ion = [0.0] * 8
    utc = [0.0] * 8
    b = raw.buff
    p = 6 + off
    if raw.len < 48 + off:
        trace(2, "ubx rxmsfrbx cnav length error: sat=%d len=%d\n" % (sat, raw.len))
        return -1
    buff = bytearray(38)
    for i in range(10):
        setbitu(buff, 30 * i, 30, U4(b, p))
        p += 4
    id_ = getbitu(buff, 15, 3)  # subframe ID
    if id_ < 1 or 5 < id_:
        trace(2, "ubx rxmsfrbx cnav subframe id error: sat=%2d\n" % sat)
        return -1
    prn = satsys(sat)[1]
    sf = raw.subfrm[sat - 1]
    if 6 <= prn <= 58:  # IGSO/MEO
        sf[(id_ - 1) * 38 : id_ * 38] = buff
        if id_ == 3:
            if not decode_bds_d1(sf, eph, None, None):
                return 0
        elif id_ == 5:
            if not decode_bds_d1(sf, None, ion, utc):
                return 0
            raw.nav.ion_cmp[:8] = ion
            raw.nav.utc_cmp[:8] = utc
            return 9
        else:
            return 0
    else:  # GEO
        if id_ == 1:
            pgn = getbitu(buff, 42, 4)  # page number
            if pgn < 1 or pgn > 10:
                return 0
            sf[(pgn - 1) * 38 : pgn * 38] = buff
            if pgn != 10:
                return 0
            if not decode_bds_d2(sf, eph, None):
                return 0
        elif id_ == 5:
            pgn = getbitu(buff, 43, 7)
            if pgn != 102:
                return 0
            # C quirk: subfrm rows are 380 bytes, so page 102 (bytes 380-417)
            # spills into the next satellite's row; emulate that layout
            if sat < MAXSAT:
                raw.subfrm[sat][0:38] = buff
                sf2 = bytes(sf[:380]) + bytes(raw.subfrm[sat][:38])
            else:
                sf[10 * 38 : 11 * 38] = buff
                sf2 = sf
            if not decode_bds_d2(sf2, None, utc):
                return 0
            raw.nav.utc_cmp[:8] = utc
            return 9
        else:
            return 0
    if "-EPHALL" not in raw.opt:
        if timediff(eph.toe, raw.nav.eph[sat - 1].toe) == 0.0:
            return 0
    eph.sat = sat
    raw.nav.eph[sat - 1] = eph
    raw.ephsat = sat
    raw.ephset = 0
    return 2


def decode_gnav(raw, sat, off, frq) -> int:
    """
    Decode GLONASS navigation data.

    :param raw_t raw: receiver raw data control struct
    :param int sat: satellite number
    :param int off: offset
    :param int frq: frequency number
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    geph = geph_t(0, 0)
    utc_glo = [0.0] * 8
    prn = satsys(sat)[1]
    b = raw.buff
    p = 6 + off
    if raw.len < 24 + off:
        trace(2, "ubx rxmsfrbx gnav length error: len=%d\n" % raw.len)
        return -1
    buff = bytearray(64)
    k = 0
    for _ in range(4):
        for j in range(4):
            buff[k] = b[p + 3 - j]
            k += 1
        p += 4
    if not test_glostr(buff):
        trace(2, "ubx rxmsfrbx gnav hamming error: sat=%2d\n" % sat)
        return -1
    m = getbitu(buff, 1, 4)
    if m < 1 or 15 < m:
        trace(2, "ubx rxmsfrbx gnav string no error: sat=%2d\n" % sat)
        return -1
    sf = raw.subfrm[sat - 1]
    # flush frame buffer if frame-ID changed
    if sf[150] != buff[12] or sf[151] != buff[13]:
        sf[0:40] = bytes(40)
        sf[150:152] = buff[12:14]  # save frame-id
    sf[(m - 1) * 10 : m * 10] = buff[:10]
    if m == 4:
        geph.tof = raw.time
        if not decode_glostr(sf, geph, None) or geph.sat != sat:
            return 0
        geph.frq = frq - 7
        if "-EPHALL" not in raw.opt:
            if geph.iode == raw.nav.geph[prn - 1].iode:
                return 0
        raw.nav.geph[prn - 1] = geph
        raw.ephsat = sat
        raw.ephset = 0
        return 2
    if m == 5:
        if not decode_glostr(sf, None, utc_glo):
            return 0
        raw.nav.utc_glo[:8] = utc_glo
        return 9
    return 0


def decode_snav(raw, prn, off) -> int:
    """
    Decode SBAS navigation data.

    :param raw_t raw: receiver raw data control struct
    :param int prn: satellite PRN or slot number
    :param int off: offset
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 6 + off
    if raw.len < 40 + off:
        trace(2, "ubx rxmsfrbx snav length error: len=%d\n" % raw.len)
        return -1
    tow, week = time2gpst(timeadd(raw.time, -1.0))
    raw.sbsmsg.prn = prn
    raw.sbsmsg.tow = int(tow)
    raw.sbsmsg.week = week
    buff = bytearray(32)
    for i in range(8):
        setbitu(buff, 32 * i, 32, U4(b, p))
        p += 4
    raw.sbsmsg.msg[0:29] = buff[:29]
    raw.sbsmsg.msg[28] &= 0xC0
    return 3


def decode_rxmsfrbx(raw) -> int:
    """
    Decode UBX-RXM-SFRBX: raw subframe data.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 6
    trace(4, "decode_rxmsfrbx: len=%d\n" % raw.len)
    if raw.outtype:
        raw.msgtype = "UBX RXM-SFRBX (%4d): sys=%d prn=%3d sigid=%d" % (
            raw.len,
            U1(b, p),
            U1(b, p + 1),
            U1(b, p + 2),
        )
    sys = ubx_sys(U1(b, p))
    if not sys:
        trace(2, "ubx rxmsfrbx sys id error: sys=%d\n" % U1(b, p))
        return -1
    prn = U1(b, p + 1) + (192 if sys == SYS_QZS else 0)
    sat = satno(sys, prn)
    if not sat:
        if sys == SYS_GLO and prn == 255:
            return 0
        trace(2, "ubx rxmsfrbx sat number error: sys=%d prn=%d\n" % (sys, prn))
        return -1
    if sys == SYS_QZS and raw.len == 52:  # QZSS L1S
        sys = SYS_SBS
        prn -= 10
    if sys in (SYS_GPS, SYS_QZS):
        return decode_nav(raw, sat, 8)
    if sys == SYS_GAL:
        if U1(b, p + 2) == 8:
            trace(
                3,
                "ubx rxmsfrbx Galileo E6 CNAV unsupported: sys=%d prn=%3d sigid=%d\n"
                % (U1(b, p), U1(b, p + 1), U1(b, p + 2)),
            )
            return 0
        if U1(b, p + 2) == 3:
            return decode_fnav(raw, sat, 8)  # E5a F/NAV
        return decode_inav(raw, sat, 8)
    if sys == SYS_CMP:
        if U1(b, p + 2) in (6, 8):
            trace(
                3,
                "ubx rxmsfrbx BDS B-CNAV%d unsupported: sys=%d prn=%3d sigid=%d\n"
                % (1 if U1(b, p + 2) == 6 else 2, U1(b, p), U1(b, p + 1), U1(b, p + 2)),
            )
            return 0
        return decode_cnav(raw, sat, 8)
    if sys == SYS_GLO:
        return decode_gnav(raw, sat, 8, U1(b, p + 3))
    if sys == SYS_SBS:
        return decode_snav(raw, prn, 8)
    return 0


def decode_trksfrbx(raw) -> int:
    """
    Decode UBX-TRK-SFRBX: subframe buffer extension (unofficial).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 6
    if raw.outtype:
        raw.msgtype = "UBX TRK-SFRBX (%4d): sys=%d prn=%3d" % (
            raw.len,
            U1(b, p + 1),
            U1(b, p + 2),
        )
    sys = ubx_sys(U1(b, p + 1))
    if not sys:
        trace(2, "ubx trksfrbx sys id error: sys=%d\n" % U1(b, p + 1))
        return -1
    prn = U1(b, p + 2) + (192 if sys == SYS_QZS else 0)
    sat = satno(sys, prn)
    if not sat:
        trace(2, "ubx trksfrbx sat number error: sys=%d prn=%d\n" % (sys, prn))
        return -1
    if sys in (SYS_GPS, SYS_QZS):
        return decode_nav(raw, sat, 13)
    if sys == SYS_GAL:
        return decode_inav(raw, sat, 13)
    if sys == SYS_CMP:
        return decode_cnav(raw, sat, 13)
    if sys == SYS_GLO:
        return decode_gnav(raw, sat, 13, U1(b, p + 4))
    if sys == SYS_SBS:
        return decode_snav(raw, sat, 13)
    return 0


def decode_rxmsfrb(raw) -> int:
    """
    Decode UBX-RXM-SFRB: subframe buffer (GPS/SBAS).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 6
    if raw.outtype:
        raw.msgtype = "UBX RXM-SFRB  (%4d): prn=%2d" % (raw.len, U1(b, p + 1))
    if raw.len < 42:
        trace(2, "ubx rxmsfrb length error: len=%d\n" % raw.len)
        return -1
    prn = U1(b, p + 1)
    sys = SYS_SBS if prn >= MINPRNSBS else SYS_GPS
    sat = satno(sys, prn)
    if not sat:
        trace(2, "ubx rxmsfrb satellite error: prn=%d\n" % prn)
        return -1
    if sys == SYS_GPS:
        buff = bytearray(30)
        p += 2
        for i in range(10):
            setbitu(buff, 24 * i, 24, U4(b, p))
            p += 4
        id_ = getbitu(buff, 43, 3)
        if 1 <= id_ <= 5:
            raw.subfrm[sat - 1][(id_ - 1) * 30 : id_ * 30] = buff
            if id_ == 3:
                return decode_eph(raw, sat)
            if id_ == 4:
                return decode_ionutc(raw, sat)
    else:
        p += 2
        words = [U4(b, p + 4 * i) for i in range(10)]
        if not sbsdecodemsg(raw.time, prn, words, raw.sbsmsg):
            return 0
        return 3
    return 0


def decode_timtm2(raw) -> int:
    """
    Decode UBX-TIM-TM2: time mark data.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 6
    trace(4, "decode_timtm2: len=%d\n" % raw.len)
    if raw.outtype:
        raw.msgtype = "UBX TIM-TM2 (%4d)" % raw.len
    flags = b[p + 1]
    count = U2(b, p + 2)
    wnR = U2(b, p + 4)
    wnF = U2(b, p + 6)
    towMsR = U4(b, p + 8)
    towSubMsR = U4(b, p + 12)
    towMsF = U4(b, p + 16)
    towSubMsF = U4(b, p + 20)
    newFallingEdge = (flags >> 2) & 0x01
    timeBase = (flags >> 3) & 0x03
    time = (flags >> 6) & 0x01
    if newFallingEdge:
        eventime = gpst2time(wnF, towMsF * 1e-3 + towSubMsF * 1e-9)
        if timeBase == 2:  # UTC -> GPS
            eventime = utc2gpst(eventime)
        raw.obs.flag = 5  # event flag
        raw.obs.data[0].eventime = eventime
        raw.obs.rcvcount = count
        raw.obs.tmcount += 1
        raw.obs.data[0].timevalid = time
    else:
        raw.obs.flag = 0
    tr = time2epoch(gpst2time(wnR, towMsR * 1e-3 + towSubMsR * 1e-9))
    tf = time2epoch(gpst2time(wnF, towMsF * 1e-3 + towSubMsF * 1e-9))
    trace(3, "time mark rise: %f:%f:%.3f\n" % (tr[3], tr[4], tr[5]))
    trace(3, "time mark fall: %f:%f:%.3f\n" % (tf[3], tf[4], tf[5]))
    return 0


_DECODE = {
    ID_RXMRAW: decode_rxmraw,
    ID_RXMRAWX: decode_rxmrawx,
    ID_RXMSFRB: decode_rxmsfrb,
    ID_RXMSFRBX: decode_rxmsfrbx,
    ID_NAVSOL: decode_navsol,
    ID_NAVTIME: decode_navtime,
    ID_TRKMEAS: decode_trkmeas,
    ID_TRKD5: decode_trkd5,
    ID_TRKSFRBX: decode_trksfrbx,
    ID_TIMTM2: decode_timtm2,
}


def decode_ubx(raw) -> int:
    """
    Decode u-blox raw message.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    type_ = (raw.buff[2] << 8) + raw.buff[3]
    trace(3, "decode_ubx: type=%04x len=%d\n" % (type_, raw.len))
    if not checksum(raw.buff, raw.len):
        trace(2, "ubx checksum error: type=%04x len=%d\n" % (type_, raw.len))
        return -1
    fn = _DECODE.get(type_)
    if fn is not None:
        return fn(raw)
    if raw.outtype:
        raw.msgtype = "UBX 0x%02X 0x%02X (%4d)" % (type_ >> 8, type_ & 0xFF, raw.len)
    return 0


def sync_ubx(buff, data: int) -> bool:
    """
    Sync code.

    :param bytearray buff: data buffer
    :param int data: data byte (0-255)
    :return: True if the start of a message was found
    :rtype: bool
    """
    buff[0] = buff[1]
    buff[1] = data
    return buff[0] == UBXSYNC1 and buff[1] == UBXSYNC2


def input_ubx(raw, data: int) -> int:
    """
    Input u-blox raw message from stream (one byte).

    :param raw_t raw: receiver raw data control struct
    :param int data: stream data (1 byte)
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    if raw.nbyte == 0:
        if sync_ubx(raw.buff, data):
            raw.nbyte = 2
        return 0
    raw.buff[raw.nbyte] = data
    raw.nbyte += 1
    if raw.nbyte == 6:
        raw.len = U2(raw.buff, 4) + 8
        if raw.len > MAXRAWLEN:
            trace(2, "ubx length error: len=%d\n" % raw.len)
            raw.nbyte = 0
            return -1
    if raw.nbyte < 6 or raw.nbyte < raw.len:
        return 0
    raw.nbyte = 0
    return decode_ubx(raw)


def input_ubxf(raw, fp) -> int:
    """
    Input u-blox raw message from file (fp: rtcm.CFile).

    :param raw_t raw: receiver raw data control struct
    :param CFile fp: file pointer
    :return: status (-2: end of file, -1: error message, 0: no message, 1: observation
        data, 2: ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC
        parameters)
    :rtype: int
    """
    trace(4, "input_ubxf:\n")
    if raw.nbyte == 0:
        i = 0
        while True:
            data = fgetc(fp)
            if data < 0:
                return -2
            if sync_ubx(raw.buff, data):
                break
            if i >= 4096:
                return 0
            i += 1
    b = fread(fp, 4)
    if len(b) < 4:
        return -2
    raw.buff[2:6] = b
    raw.nbyte = 6
    raw.len = U2(raw.buff, 4) + 8
    if raw.len > MAXRAWLEN:
        trace(2, "ubx length error: len=%d\n" % raw.len)
        raw.nbyte = 0
        return -1
    b = fread(fp, raw.len - 6)
    if len(b) < raw.len - 6:
        return -2
    raw.buff[6 : raw.len] = b
    raw.nbyte = 0
    return decode_ubx(raw)


# command generation ----------------------------------------------------------
def _stoi(s: str) -> int:
    """convert string to integer (0xXXXX hex or decimal, as C atoi)"""
    if s.startswith("0x"):
        k = 2
        while k < len(s) and s[k] in "0123456789abcdefABCDEF":
            k += 1
        if k > 2:
            return int(s[2:k], 16)
    return _atoi(s)


def _atoi(s: str) -> int:
    s = s.lstrip()
    k = 0
    if k < len(s) and s[k] in "+-":
        k += 1
    while k < len(s) and s[k].isdigit():
        k += 1
    try:
        return int(s[:k])
    except ValueError:
        return 0


def _atof(s: str) -> float:
    import re

    m = re.match(r"\s*[+-]?(\d+\.?\d*([eE][+-]?\d+)?|\.\d+([eE][+-]?\d+)?)", s)
    return float(m.group(0)) if m else 0.0


_CMD = [
    "PRT",
    "USB",
    "MSG",
    "NMEA",
    "RATE",
    "CFG",
    "TP",
    "NAV2",
    "DAT",
    "INF",
    "RST",
    "RXM",
    "ANT",
    "FXN",
    "SBAS",
    "LIC",
    "TM",
    "TM2",
    "TMODE",
    "EKF",
    "GNSS",
    "ITFM",
    "LOGFILTER",
    "NAV5",
    "NAVX5",
    "ODO",
    "PM2",
    "PWR",
    "RINV",
    "SMGR",
    "TMODE2",
    "TMODE3",
    "TPS",
    "TXSLOT",
    "VALDEL",
    "VALGET",
    "VALSET",
]
_ID = [
    0x00,
    0x1B,
    0x01,
    0x17,
    0x08,
    0x09,
    0x07,
    0x1A,
    0x06,
    0x02,
    0x04,
    0x11,
    0x13,
    0x0E,
    0x16,
    0x80,
    0x10,
    0x19,
    0x1D,
    0x12,
    0x3E,
    0x39,
    0x47,
    0x24,
    0x23,
    0x1E,
    0x3B,
    0x57,
    0x34,
    0x62,
    0x36,
    0x71,
    0x31,
    0x53,
    0x8C,
    0x8B,
    0x8A,
]
_PRM = [
    [FU1, FU1, FU2, FU4, FU4, FU2, FU2, FU2, FU2],  # PRT
    [FU2, FU2, FU2, FU2, FU2, FU2, FS32, FS32, FS32],  # USB
    [FU1, FU1, FU1, FU1, FU1, FU1, FU1, FU1],  # MSG
    [FU1, FU1, FU1, FU1],  # NMEA
    [FU2, FU2, FU2],  # RATE
    [FU4, FU4, FU4, FU1],  # CFG
    [FU4, FU4, FI1, FU1, FU2, FI2, FI2, FI4],  # TP
    [
        FU1,
        FU1,
        FU2,
        FU1,
        FU1,
        FU1,
        FU1,
        FI4,
        FU1,
        FU1,
        FU1,
        FU1,
        FU1,
        FU1,
        FU2,
        FU2,
        FU2,
        FU2,
        FU2,
        FU1,
        FU1,
        FU2,
        FU4,
        FU4,
    ],  # NAV2
    [FR8, FR8, FR4, FR4, FR4, FR4, FR4, FR4, FR4],  # DAT
    [FU1, FU1, FU1, FU1, FU1, FU1, FU1, FU1, FU1, FU1],  # INF
    [FU2, FU1, FU1],  # RST
    [FU1, FU1],  # RXM
    [FU2, FU2],  # ANT
    [FU4, FU4, FU4, FU4, FU4, FU4, FU4, FU4],  # FXN
    [FU1, FU1, FU1, FU1, FU4],  # SBAS
    [FU2, FU2, FU2, FU2, FU2, FU2],  # LIC
    [FU4, FU4, FU4],  # TM
    [FU1, FU1, FU2, FU4, FU4],  # TM2
    [FU4, FI4, FI4, FI4, FU4, FU4, FU4],  # TMODE
    [FU1, FU1, FU1, FU1, FU4, FU2, FU2, FU1, FU1, FU2],  # EKF
    [FU1, FU1, FU1, FU1, FU1, FU1, FU1, FU1, FU4],  # GNSS
    [FU4, FU4],  # ITFM
    [FU1, FU1, FU2, FU2, FU2, FU4],  # LOGFILTER
    [
        FU2,
        FU1,
        FU1,
        FI4,
        FU4,
        FI1,
        FU1,
        FU2,
        FU2,
        FU2,
        FU2,
        FU1,
        FU1,
        FU1,
        FU1,
        FU1,
        FU1,
        FU2,
        FU1,
        FU1,
        FU1,
        FU1,
        FU1,
        FU1,
    ],  # NAV5
    [
        FU2,
        FU2,
        FU4,
        FU1,
        FU1,
        FU1,
        FU1,
        FU1,
        FU1,
        FU1,
        FU1,
        FU1,
        FU1,
        FU2,
        FU1,
        FU1,
        FU1,
        FU1,
        FU1,
        FU1,
        FU1,
        FU1,
        FU1,
        FU1,
        FU2,
    ],  # NAVX5
    [FU1, FU1, FU1, FU1, FU1, FU1, FU1, FU1, FU1],  # ODO
    [FU1, FU1, FU1, FU1, FU4, FU4, FU4, FU4, FU2, FU2],  # PM2
    [FU1, FU1, FU1, FU1, FU4],  # PWR
    [FU1, FU1],  # RINV
    [FU1, FU1, FU2, FU2, FU1, FU1, FU2, FU2, FU2, FU2, FU4],  # SMGR
    [FU1, FU1, FU2, FI4, FI4, FI4, FU4, FU4, FU4],  # TMODE2
    [FU1, FU1, FU2, FI4, FI4, FI4, FU4, FU4, FU4],  # TMODE3
    [FU1, FU1, FU1, FU1, FI2, FI2, FU4, FU4, FU4, FU4, FI4, FU4],  # TPS
    [FU1, FU1, FU1, FU1, FU4, FU4, FU4, FU4, FU4],  # TXSLOT
    [FU1, FU1, FU1, FU1],  # VALDEL
    [FU1, FU1, FU2],  # VALGET
    [FU1, FU1, FU1, FU1],  # VALSET
]


def _put(out: bytearray, t: int, s, isstr=False):
    """append one field of type t (s: argument string or None for 0)"""
    if t == FU2:
        out += struct.pack("<H", (_stoi(s) if s is not None else 0) & 0xFFFF)
    elif t == FU4:
        out += struct.pack("<I", (_stoi(s) if s is not None else 0) & 0xFFFFFFFF)
    elif t == FI1:
        out += struct.pack("<B", (_stoi(s) if s is not None else 0) & 0xFF)
    elif t == FI2:
        out += struct.pack("<H", (_stoi(s) if s is not None else 0) & 0xFFFF)
    elif t == FI4:
        out += struct.pack("<I", (_stoi(s) if s is not None else 0) & 0xFFFFFFFF)
    elif t == FR4:
        out += struct.pack("<f", _atof(s) if s is not None else 0.0)
    elif t == FR8:
        out += struct.pack("<d", _atof(s) if s is not None else 0.0)
    elif t == FS32:
        out += ("%-32.32s" % (s if s is not None else "")).encode("latin-1", "replace")
    else:  # FU1 and default
        out += struct.pack("<B", (_stoi(s) if s is not None else 0) & 0xFF)
    del isstr


def _put_val(out: bytearray, t: int, s: str):
    """VALSET value (atoi/atof as the C code)"""
    if t == FU2:
        out += struct.pack("<H", _atoi(s) & 0xFFFF)
    elif t == FU4:
        out += struct.pack("<I", _atoi(s) & 0xFFFFFFFF)
    elif t == FI1:
        out += struct.pack("<B", _atoi(s) & 0xFF)
    elif t == FI2:
        out += struct.pack("<H", _atoi(s) & 0xFFFF)
    elif t == FI4:
        out += struct.pack("<I", _atoi(s) & 0xFFFFFFFF)
    elif t == FR4:
        out += struct.pack("<f", _atof(s))
    elif t == FR8:
        out += struct.pack("<d", _atof(s))
    elif t == FS32:
        out += ("%-32.32s" % s).encode("latin-1", "replace")
    else:
        out += struct.pack("<B", _atoi(s) & 0xFF)


def gen_ubx(msg: str) -> bytes:
    """
    Generate a u-blox binary message from a message string.

    :param str msg: message string, such as "CFG-RATE 1000 1 1" or "CFG-MSG 2 21 0 1 0 0
        0 0"
    :return: message bytes (b"" on error)
    :rtype: bytes
    """
    from pyrtklib.rtklib.rcv._ublox_tables import (
        VCMD,
        VID,
        VPRM,
    )

    trace(4, "gen_ubxf: msg=%s\n" % msg)
    args = [a for a in msg[:1023].split(" ") if a][:32]
    narg = len(args)
    if narg < 1 or not args[0].startswith("CFG-"):
        return b""
    if args[0][4:] not in _CMD:
        return b""
    i = _CMD.index(args[0][4:])
    out = bytearray([UBXSYNC1, UBXSYNC2, UBXCFG, _ID[i], 0, 0])
    isvalset = i == 36
    if isvalset:
        if narg == 7:
            narg -= 2  # adjusting for key value addition
        else:
            return b""
    prm = _PRM[i] + [0] * (32 - len(_PRM[i]))
    j = 1
    while (j - 1 < 32 and prm[j - 1]) or j < narg:
        t = prm[j - 1] if j - 1 < 32 else 0
        _put(out, t, args[j] if j < narg else None)
        j += 1
    if isvalset:
        _venum = {
            "FU1": FU1,
            "FU2": FU2,
            "FU4": FU4,
            "FU8": FU8,
            "FI1": FI1,
            "FI2": FI2,
            "FI4": FI4,
            "FR4": FR4,
            "FR8": FR8,
            "FS32": FS32,
        }
        if not args[j].startswith("CFG-"):
            return b""
        key = args[j][4:]
        if key not in VCMD:
            return b""
        k = VCMD.index(key)
        out += struct.pack("<I", VID[k] & 0xFFFFFFFF)
        t = _venum[VPRM[k]]
        _put_val(out, FU1 if t == FU8 else t, args[j + 1])
    n = len(out) + 2
    out[4:6] = struct.pack("<H", (n - 8) & 0xFFFF)
    out += b"\0\0"
    setcs(out, n)
    trace(5, "gen_ubx: buff=\n")
    return bytes(out)
