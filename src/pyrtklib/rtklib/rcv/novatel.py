"""
novatel.py

Python port of rcv/novatel.c (rtklibexplorer RTKLIB 2.5.1): NovAtel OEM7,
OEM6, OEM5, OEM4 and OEM3 receiver dependent functions.

OEM4/V/6/7 messages: RANGECMPB, RANGEB, RAWEPHEMB, IONUTCB, RAWWAASFRAMEB,
RAWSBASFRAMEB, GLOEPHEMERISB, GALEPHEMERISB, GALIONOB, GALCLOCKB,
QZSSRAWEPHEMB, QZSSRAWSUBFRAMEB, QZSSIONUTCB, BDSEPHEMERISB,
NAVICEPHEMERISB.  OEM3 messages: RGEB, RGED, REPB, FRMB, IONB, UTCB.

Options (raw.opt): -EPHALL -GL1L -GL2S -GL2P -RL2C -EL6B -JL1L -JL1Z -CL1P
-CL7D -CL6I -GALINAV -GALFNAV -GLOBIAS=bias

Copyright (C) 2007-2020 T.Takasu, rtklibexplorer contributors (BSD-2-Clause).
Python port for PyRTKLIB.
"""

import math

from pyrtklib.rtklib.rcv import fgetc, fread, scan_float
from pyrtklib.rtklib.rcv._common import (
    I4,
    R4,
    R8,
    U1,
    U2,
    U4,
    adj_utcweek,
    exsign,
    i32,
    obsindex,
)
from pyrtklib.rtklib.rcvraw import decode_frame
from pyrtklib.rtklib.rtkcmn import (
    adjgpsweek,
    bdt2gpst,
    bdt2time,
    code2idx,
    f32,
    gpst2time,
    rtk_crc32,
    sat2freq,
    satno,
    time2gpst,
    time2str,
    timediff,
    trace,
)
from pyrtklib.rtklib.rtklib_h import *  # pylint: disable=wildcard-import,unused-wildcard-import

OEM4SYNC1 = 0xAA
OEM4SYNC2 = 0x44
OEM4SYNC3 = 0x12
OEM3SYNC1 = 0xAA
OEM3SYNC2 = 0x44
OEM3SYNC3 = 0x11
OEM4HLEN = 28
OEM3HLEN = 12

ID_RANGECMP = 140
ID_RANGE = 43
ID_RAWEPHEM = 41
ID_IONUTC = 8
ID_RAWWAASFRAME = 287
ID_RAWSBASFRAME = 973
ID_GLOEPHEMERIS = 723
ID_GALEPHEMERIS = 1122
ID_GALIONO = 1127
ID_GALCLOCK = 1121
ID_QZSSRAWEPHEM = 1331
ID_QZSSRAWSUBFRAME = 1330
ID_QZSSIONUTC = 1347
ID_BDSEPHEMERIS = 1696
ID_NAVICEPHEMERIS = 2123

ID_ALMB = 18
ID_IONB = 16
ID_UTCB = 17
ID_FRMB = 54
ID_RALB = 15
ID_RASB = 66
ID_REPB = 14
ID_RGEB = 32
ID_RGED = 65

WL1 = 0.1902936727984
WL2 = 0.2442102134246
MAXVAL = 8388608.0
OFF_FRQNO = -7


def chksum(buff, len_: int) -> int:
    """
    Checksum.

    :param bytes buff: data buffer
    :param int len_: length
    :return: checksum
    :rtype: int
    """
    s = 0
    for i in range(len_):
        s ^= buff[i]
    return s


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


_SIG2CODE = {
    SYS_GPS: {
        0: CODE_L1C,
        5: CODE_L2P,
        9: CODE_L2W,
        14: CODE_L5Q,
        16: CODE_L1L,
        17: CODE_L2S,
    },
    SYS_GLO: {0: CODE_L1C, 1: CODE_L2C, 5: CODE_L2P, 6: CODE_L3Q},
    SYS_GAL: {
        1: CODE_L1C,
        2: CODE_L1C,
        6: CODE_L6B,
        7: CODE_L6C,
        12: CODE_L5Q,
        17: CODE_L7Q,
        20: CODE_L8Q,
    },
    SYS_QZS: {0: CODE_L1C, 14: CODE_L5Q, 16: CODE_L1L, 17: CODE_L2S, 27: CODE_L6L},
    SYS_CMP: {
        0: CODE_L2I,
        1: CODE_L7I,
        2: CODE_L6I,
        4: CODE_L2I,
        5: CODE_L7I,
        6: CODE_L6I,
        7: CODE_L1P,
        9: CODE_L5P,
        11: CODE_L7D,
    },
    SYS_IRN: {0: CODE_L5A},
    SYS_SBS: {0: CODE_L1C, 6: CODE_L5I},
}


def sig2code(sys: int, sigtype: int) -> int:
    """
    Signal type to obs code.

    :param int sys: satellite system (``SYS_???``)
    :param int sigtype: signal type
    :return: observation code (``CODE_???``, 0: error)
    :rtype: int
    """
    return _SIG2CODE.get(sys, {}).get(sigtype, 0)


_SATSYS = (SYS_GPS, SYS_GLO, SYS_SBS, SYS_GAL, SYS_CMP, SYS_QZS, SYS_IRN)


def decode_track_stat(stat: int):
    """
    Decode the receiver tracking status word.

    :param int stat: tracking status word
    :return: (frequency index (-1: error), system, code, tracking state, phase lock,
        code lock, parity, half-cycle flag)
    :rtype: tuple
    """
    code = CODE_NONE
    track = stat & 0x1F
    plock = (stat >> 10) & 1
    parity = (stat >> 11) & 1
    clock = (stat >> 12) & 1
    satsys_ = (stat >> 16) & 7
    halfc = (stat >> 28) & 1
    sigtype = (stat >> 21) & 0x1F
    sys = 0
    if satsys_ < len(_SATSYS):
        sys = _SATSYS[satsys_]
    else:
        trace(2, "oem4 unknown system: sys=%d\n" % satsys_)
        return -1, sys, code, track, plock, clock, parity, halfc
    code = sig2code(sys, sigtype)
    idx = -1
    if not code or (idx := code2idx(sys, code)) < 0:
        trace(2, "oem4 signal type error: sys=%d sigtype=%d\n" % (sys, sigtype))
        return -1, sys, code, track, plock, clock, parity, halfc
    return idx, sys, code, track, plock, clock, parity, halfc


def checkpri(opt: str, sys: int, code: int, idx: int) -> int:
    """
    Check the code priority and get the frequency index.

    :param str opt: receiver or file dependent options
    :param int sys: satellite system (``SYS_???``)
    :param int code: observation code (``CODE_???``)
    :param int idx: frequency index
    :return: frequency index (-1: not used)
    :rtype: int
    """
    nex = NEXOBS
    if sys == SYS_GPS:
        if "-GL1L" in opt and idx == 0:
            return 0 if code == CODE_L1L else -1
        if "-GL2S" in opt and idx == 1:
            return 1 if code == CODE_L2S else -1  # fixed (C bug), as in the RTKCONV App
        if "-GL2P" in opt and idx == 1:
            return 1 if code == CODE_L2P else -1
        if code == CODE_L1L:
            return -1 if nex < 1 else NFREQ
        if code == CODE_L2S:
            return -1 if nex < 2 else NFREQ + 1
        if code == CODE_L2P:
            return -1 if nex < 3 else NFREQ + 2
    elif sys == SYS_GLO:
        if "-RL2C" in opt and idx == 1:
            return 1 if code == CODE_L2C else -1
        if code == CODE_L2C:
            return -1 if nex < 1 else NFREQ
    elif sys == SYS_GAL:
        if "-EL6B" in opt and idx == 3:
            return 3 if code == CODE_L6B else -1
        if code == CODE_L6B:
            return -1 if nex < 2 else NFREQ
    elif sys == SYS_QZS:
        if "-JL1L" in opt and idx == 0:
            return 0 if code == CODE_L1L else -1
        if "-JL1Z" in opt and idx == 0:
            return 0 if code == CODE_L1Z else -1
        if code == CODE_L1L:
            return -1 if nex < 1 else NFREQ
        if code == CODE_L1Z:
            return -1 if nex < 2 else NFREQ + 1
    elif sys == SYS_CMP:
        if "-CL1P" in opt and idx == 0:
            return 0 if code == CODE_L1P else -1
        if "-CL7D" in opt and idx == 1:  # fixed (C bug), as in the RTKCONV App
            return 1 if code == CODE_L7D else -1
        if "-CL6I" in opt and idx == 3:  # fixed (C bug), as in the RTKCONV App
            return 3 if code == CODE_L6I else -1
        if code == CODE_L1P:
            return -1 if nex < 1 else NFREQ
        if code == CODE_L7D:
            return -1 if nex < 2 else NFREQ + 1
        if code == CODE_L6I:
            return -1 if nex < 3 else NFREQ + 2
    return idx if idx < NFREQ else -1


def _store(raw, sat, idx, L, P, D, SNR, lli, code):
    if abs(timediff(raw.obs.data[0].time, raw.time)) > 1e-9:
        raw.obs.n = 0
    index = obsindex(raw.obs, raw.time, sat)
    if index >= 0:
        d = raw.obs.data[index]
        d.L[idx] = L
        d.P[idx] = P
        d.D[idx] = f32(D)
        d.SNR[idx] = f32(SNR)
        d.LLI[idx] = lli & 0xFF
        d.code[idx] = code & 0xFF


def _msgtype_add(raw, s):
    if raw.outtype:
        raw.msgtype += s


def decode_rangecmpb(raw) -> int:
    """
    Decode RANGECMPB.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = OEM4HLEN
    glo_bias = scan_float(raw.opt, "-GLOBIAS=", 0.0)
    nobs = i32(U4(b, p))
    if raw.len < OEM4HLEN + 4 + nobs * 24:
        trace(2, "oem4 rangecmpb length error: len=%d nobs=%d\n" % (raw.len, nobs))
        return -1
    _msgtype_add(raw, " nobs=%d" % nobs)
    p += 4
    for _ in range(nobs):
        q = p
        p += 24
        idx, sys, code, _t, plock, clock, parity, halfc = decode_track_stat(U4(b, q))
        if idx < 0:
            continue
        prn = U1(b, q + 17)
        if sys == SYS_GLO:
            prn -= 37
        if sys == SYS_SBS and MINPRNQZS_S <= prn <= MAXPRNQZS_S and code == CODE_L1C:
            sys = SYS_QZS
            prn += 10
            code = CODE_L1Z
        sat = satno(sys, prn)
        if not sat:
            trace(
                3, "oem4 rangecmpb satellite number error: sys=%d,prn=%d\n" % (sys, prn)
            )
            continue
        if sys == SYS_GLO and not parity:
            continue
        idx = checkpri(raw.opt, sys, code, idx)
        if idx < 0:
            continue
        dop = exsign(U4(b, q + 4) & 0xFFFFFFF, 28) / 256.0
        psr = (U4(b, q + 7) >> 4) / 128.0 + U1(b, q + 11) * 2097152.0
        freq = sat2freq(sat, code & 0xFF, raw.nav)
        if freq != 0.0:
            adr = I4(b, q + 12) / 256.0
            adr_rolls = (psr * freq / CLIGHT + adr) / MAXVAL
            adr = -adr + MAXVAL * math.floor(
                adr_rolls + (-0.5 if adr_rolls <= 0 else 0.5)
            )
            if sys == SYS_GLO:
                adr += glo_bias * freq / CLIGHT
        else:
            adr = 1e-9
        lockt = (U4(b, q + 18) & 0x1FFFFF) / 32.0
        if raw.tobs[sat - 1][idx].time != 0:
            tt = timediff(raw.time, raw.tobs[sat - 1][idx])
            lli = (
                LLI_SLIP
                if (lockt < 65535.968 and lockt - raw.lockt[sat - 1][idx] + 0.05 <= tt)
                else 0
            )
        else:
            lli = 0
        if not parity:
            lli |= LLI_HALFC
        if halfc:
            lli |= LLI_HALFA
        raw.tobs[sat - 1][idx] = raw.time
        raw.lockt[sat - 1][idx] = lockt
        raw.halfc[sat - 1][idx] = halfc
        snr = ((U2(b, q + 20) & 0x3FF) >> 5) + 20.0
        if not clock:
            psr = 0.0
        if not plock:
            adr = dop = 0.0
        _store(raw, sat, idx, adr, psr, dop, snr, lli, code)
    return 1


def decode_rangeb(raw) -> int:
    """
    Decode RANGEB.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = OEM4HLEN
    glo_bias = scan_float(raw.opt, "-GLOBIAS=", 0.0)
    nobs = i32(U4(b, p))
    if raw.len < OEM4HLEN + 4 + nobs * 44:
        trace(2, "oem4 rangeb length error: len=%d nobs=%d\n" % (raw.len, nobs))
        return -1
    _msgtype_add(raw, " nobs=%d" % nobs)
    p += 4
    for _ in range(nobs):
        q = p
        p += 44
        idx, sys, code, _t, plock, clock, parity, halfc = decode_track_stat(
            U4(b, q + 40)
        )
        if idx < 0:
            continue
        prn = U2(b, q)
        if sys == SYS_GLO:
            prn -= 37
        if sys == SYS_SBS and MINPRNQZS_S <= prn <= MAXPRNQZS_S and code == CODE_L1C:
            sys = SYS_QZS
            prn += 10
            code = CODE_L1Z
        sat = satno(sys, prn)
        if not sat:
            trace(3, "oem4 rangeb satellite number error: sys=%d,prn=%d\n" % (sys, prn))
            continue
        if sys == SYS_GLO and not parity:
            continue
        idx = checkpri(raw.opt, sys, code, idx)
        if idx < 0:
            continue
        gfrq = U2(b, q + 2)
        psr = R8(b, q + 4)
        adr = R8(b, q + 16)
        dop = R4(b, q + 28)
        snr = R4(b, q + 32)
        lockt = R4(b, q + 36)
        if sys == SYS_GLO:
            freq = sat2freq(sat, code & 0xFF, raw.nav)
            adr -= glo_bias * freq / CLIGHT
            if not raw.nav.glo_fcn[prn - 1]:
                raw.nav.glo_fcn[prn - 1] = gfrq
        if raw.tobs[sat - 1][idx].time != 0:
            tt = timediff(raw.time, raw.tobs[sat - 1][idx])
            lli = LLI_SLIP if lockt - raw.lockt[sat - 1][idx] + 0.05 <= tt else 0
        else:
            lli = 0
        if not parity:
            lli |= LLI_HALFC
        if halfc:
            lli |= LLI_HALFA
        raw.tobs[sat - 1][idx] = raw.time
        raw.lockt[sat - 1][idx] = lockt
        raw.halfc[sat - 1][idx] = halfc
        if not clock:
            psr = 0.0
        if not plock:
            adr = dop = 0.0
        _store(raw, sat, idx, -adr, psr, dop, snr, lli, code)
    return 1


def _set_eph(raw, eph, sat, set_=0):
    raw.nav.eph[sat - 1 + MAXSAT * set_] = eph
    raw.ephsat = sat
    raw.ephset = set_
    return 2


def decode_rawephemb(raw) -> int:
    """
    Decode RAWEPHEMB.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = OEM4HLEN
    eph = eph_t()
    if raw.len < OEM4HLEN + 102:
        trace(2, "oem4 rawephemb length error: len=%d\n" % raw.len)
        return -1
    prn = i32(U4(b, p))
    sat = satno(SYS_GPS, prn)
    if not sat:
        trace(2, "oem4 rawephemb satellite number error: prn=%d\n" % prn)
        return -1
    _msgtype_add(raw, " prn=%d" % prn)
    subframe = bytearray(30 * 5)
    subframe[0:90] = b[p + 12 : p + 102]
    if not decode_frame(subframe, SYS_GPS, eph, None, None, None):
        trace(2, "oem4 rawephemb subframe error: prn=%d\n" % prn)
        return -1
    if "-EPHALL" not in raw.opt:
        if (
            eph.iode == raw.nav.eph[sat - 1].iode
            and eph.iodc == raw.nav.eph[sat - 1].iodc
        ):
            return 0
    eph.sat = sat
    return _set_eph(raw, eph, sat)


def decode_ionutcb(raw) -> int:
    """
    Decode IONUTCB.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = OEM4HLEN
    if raw.len < OEM4HLEN + 108:
        trace(2, "oem4 ionutcb length error: len=%d\n" % raw.len)
        return -1
    for i in range(8):
        raw.nav.ion_gps[i] = R8(b, p + i * 8)
    u = raw.nav.utc_gps
    u[0] = R8(b, p + 72)
    u[1] = R8(b, p + 80)
    u[2] = float(U4(b, p + 68))
    u[3] = float(U4(b, p + 64))
    u[4] = float(I4(b, p + 96))
    u[5] = float(U4(b, p + 88))
    u[6] = float(U4(b, p + 92))
    u[7] = float(I4(b, p + 100))
    return 9


def decode_rawwaasframeb(raw) -> int:
    """
    Decode RAWWAASFRAMEB / RAWSBASFRAMEB.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = OEM4HLEN
    if raw.len < OEM4HLEN + 48:
        trace(2, "oem4 rawwaasframeb length error: len=%d\n" % raw.len)
        return -1
    prn = i32(U4(b, p + 4))
    if (prn < MINPRNSBS or prn > MAXPRNSBS) and (
        prn < MINPRNQZS_S or prn > MAXPRNQZS_S
    ):
        return 0
    _msgtype_add(raw, " prn=%d" % prn)
    tow, raw.sbsmsg.week = time2gpst(raw.time)
    raw.sbsmsg.tow = int(tow)
    raw.sbsmsg.prn = prn
    for i in range(29):
        raw.sbsmsg.msg[i] = b[p + 12 + i]
    raw.sbsmsg.msg[28] &= 0xC0
    return 3


decode_rawsbasframeb = decode_rawwaasframeb


def decode_gloephemerisb(raw) -> int:
    """
    Decode GLOEPHEMERISB.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = OEM4HLEN
    geph = geph_t()
    if raw.len < OEM4HLEN + 144:
        trace(2, "oem4 gloephemerisb length error: len=%d\n" % raw.len)
        return -1
    prn = U2(b, p) - 37
    sat = satno(SYS_GLO, prn)
    if not sat:
        trace(2, "oem4 gloephemerisb prn error: prn=%d\n" % prn)
        return -1
    _msgtype_add(raw, " prn=%d" % prn)
    geph.frq = U2(b, p + 2) + OFF_FRQNO
    week = U2(b, p + 6)
    tow = math.floor(U4(b, p + 8) / 1000.0 + 0.5)
    toff = float(U4(b, p + 12))
    geph.iode = U4(b, p + 20) & 0x7F
    geph.svh = 0 if U4(b, p + 24) < 4 else 1
    for k in range(3):
        geph.pos[k] = R8(b, p + 28 + 8 * k)
        geph.vel[k] = R8(b, p + 52 + 8 * k)
        geph.acc[k] = R8(b, p + 76 + 8 * k)
    geph.taun = R8(b, p + 100)
    geph.dtaun = R8(b, p + 108)
    geph.gamn = R8(b, p + 116)
    tof = U4(b, p + 124) - toff
    geph.age = i32(U4(b, p + 136))
    geph.toe = gpst2time(week, tow)
    tof += math.floor(tow / 86400.0) * 86400
    if tof < tow - 43200.0:
        tof += 86400.0
    elif tof > tow + 43200.0:
        tof -= 86400.0
    geph.tof = gpst2time(week, tof)
    if "-EPHALL" not in raw.opt:
        if (
            abs(timediff(geph.toe, raw.nav.geph[prn - 1].toe)) < 1.0
            and geph.svh == raw.nav.geph[prn - 1].svh
        ):
            return 0
    geph.sat = sat
    raw.nav.geph[prn - 1] = geph
    raw.ephsat = sat
    raw.ephset = 0
    return 2


def decode_qzssrawephemb(raw) -> int:
    """
    Decode QZSSRAWEPHEMB.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = OEM4HLEN
    eph = eph_t()
    if raw.len < OEM4HLEN + 106:
        trace(2, "oem4 qzssrawephemb length error: len=%d\n" % raw.len)
        return -1
    prn = i32(U4(b, p))
    sat = satno(SYS_QZS, prn)
    if not sat:
        trace(2, "oem4 qzssrawephemb satellite number error: prn=%d\n" % prn)
        return -1
    _msgtype_add(raw, " prn=%d" % prn)
    subfrm = bytearray(b[p + 12 : p + 102])
    if not decode_frame(subfrm, SYS_QZS, eph, None, None, None):
        trace(3, "oem4 qzssrawephemb ephemeris error: prn=%d\n" % prn)
        return 0
    if "-EPHALL" not in raw.opt:
        if (
            eph.iodc == raw.nav.eph[sat - 1].iodc
            and eph.iode == raw.nav.eph[sat - 1].iode
        ):
            return 0
    eph.sat = sat
    return _set_eph(raw, eph, sat)


def decode_qzssrawsubframeb(raw) -> int:
    """
    Decode QZSSRAWSUBFRAMEB.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = OEM4HLEN
    eph = eph_t()
    ion = [0.0] * 8
    utc = [0.0] * 8
    if raw.len < OEM4HLEN + 44:
        trace(2, "oem4 qzssrawsubframeb length error: len=%d\n" % raw.len)
        return -1
    prn = i32(U4(b, p))
    id_ = i32(U4(b, p + 4))
    sat = satno(SYS_QZS, prn)
    if not sat:
        trace(2, "oem4 qzssrawsubframeb satellite error: prn=%d\n" % prn)
        return -1
    _msgtype_add(raw, " prn=%d id=%d" % (prn, id_))
    if id_ < 1 or id_ > 5:
        trace(2, "oem4 qzssrawsubframeb subfrm id error: prn=%d id=%d\n" % (prn, id_))
        return -1
    sf = raw.subfrm[sat - 1]
    sf[30 * (id_ - 1) : 30 * id_] = b[p + 8 : p + 38]
    if id_ == 3:
        if not decode_frame(sf, SYS_QZS, eph, None, None, None):
            return 0
        if "-EPHALL" not in raw.opt:
            if (
                eph.iodc == raw.nav.eph[sat - 1].iodc
                and eph.iode == raw.nav.eph[sat - 1].iode
            ):
                return 0
        eph.sat = sat
        return _set_eph(raw, eph, sat)
    if id_ in (4, 5):
        if not decode_frame(sf, SYS_QZS, None, None, ion, utc):
            return 0
        adj_utcweek(raw.time, utc)
        raw.nav.ion_qzs[0:8] = ion
        raw.nav.utc_qzs[0:8] = utc
        return 9
    return 0


def decode_qzssionutcb(raw) -> int:
    """
    Decode QZSSIONUTCB.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = OEM4HLEN
    if raw.len < OEM4HLEN + 108:
        trace(2, "oem4 qzssionutcb length error: len=%d\n" % raw.len)
        return -1
    for i in range(8):
        raw.nav.ion_qzs[i] = R8(b, p + i * 8)
    u = raw.nav.utc_qzs
    u[0] = R8(b, p + 72)
    u[1] = R8(b, p + 80)
    u[2] = float(U4(b, p + 68))
    u[3] = float(U4(b, p + 64))
    u[4] = float(I4(b, p + 96))
    return 9


def decode_galephemerisb(raw) -> int:
    """
    Decode GALEPHEMERISB.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = OEM4HLEN
    eph = eph_t()
    sel_eph = 3
    if "-GALINAV" in raw.opt:
        sel_eph = 1
    if "-GALFNAV" in raw.opt:
        sel_eph = 2
    if raw.len < OEM4HLEN + 220:
        trace(2, "oem4 galephemrisb length error: len=%d\n" % raw.len)
        return -1
    prn = i32(U4(b, p))
    rcv_fnav = U4(b, p + 4) & 1
    U4(b, p + 8)  # rcv_inav (unused)
    svh_e1b = U1(b, p + 12) & 3
    svh_e5a = U1(b, p + 13) & 3
    svh_e5b = U1(b, p + 14) & 3
    dvs_e1b = U1(b, p + 15) & 1
    dvs_e5a = U1(b, p + 16) & 1
    dvs_e5b = U1(b, p + 17) & 1
    eph.sva = U1(b, p + 18)
    p += 20
    eph.iode = i32(U4(b, p))
    eph.toes = float(U4(b, p + 4))
    p += 8
    sqrtA = R8(b, p)
    vals = [R8(b, p + 8 * k) for k in range(1, 15)]
    (
        eph.deln,
        eph.M0,
        eph.e,
        eph.omg,
        eph.cuc,
        eph.cus,
        eph.crc,
        eph.crs,
        eph.cic,
        eph.cis,
        eph.i0,
        eph.idot,
        eph.OMG0,
        eph.OMGd,
    ) = vals
    p += 8 * 15
    toc_fnav = i32(U4(b, p))
    af0_fnav, af1_fnav, af2_fnav = R8(b, p + 4), R8(b, p + 12), R8(b, p + 20)
    p += 28
    toc_inav = i32(U4(b, p))
    af0_inav, af1_inav, af2_inav = R8(b, p + 4), R8(b, p + 12), R8(b, p + 20)
    p += 28
    eph.tgd[0] = R8(b, p)
    eph.tgd[1] = R8(b, p + 8)
    sat = satno(SYS_GAL, prn)
    if not sat:
        trace(2, "oemv galephemeris satellite error: prn=%d\n" % prn)
        return -1
    _msgtype_add(raw, " prn=%d" % prn)
    set_ = 1 if rcv_fnav else 0
    if not sel_eph & 1 and set_ == 0:
        return 0
    if not sel_eph & 2 and set_ == 1:
        return 0
    eph.sat = sat
    eph.A = sqrtA * sqrtA
    eph.f0 = af0_fnav if set_ else af0_inav
    eph.f1 = af1_fnav if set_ else af1_inav
    eph.f2 = af2_fnav if set_ else af2_inav
    eph.svh = (
        (svh_e5b << 7)
        | (dvs_e5b << 6)
        | (svh_e5a << 4)
        | (dvs_e5a << 3)
        | (svh_e1b << 1)
        | dvs_e1b
    )
    eph.code = ((1 << 1) + (1 << 8)) if set_ else ((1 << 0) + (1 << 2) + (1 << 9))
    eph.iodc = eph.iode
    _, week = time2gpst(raw.time)
    eph.week = week
    eph.toe = gpst2time(eph.week, eph.toes)
    tt = timediff(eph.toe, raw.time)
    if tt < -302400.0:
        eph.week += 1
    elif tt > 302400.0:
        eph.week -= 1
    eph.toe = gpst2time(eph.week, eph.toes)
    eph.toc = adjweek(raw.time, toc_fnav if set_ else toc_inav)
    eph.ttr = raw.time
    if "-EPHALL" not in raw.opt:
        o = raw.nav.eph[sat - 1 + MAXSAT * set_]
        if (
            eph.iode == o.iode
            and abs(timediff(eph.toe, o.toe)) < 1e-9
            and abs(timediff(eph.toc, o.toc)) < 1e-9
        ):
            return 0
    return _set_eph(raw, eph, sat, set_)


def decode_galclockb(raw) -> int:
    """
    Decode GALCLOCKB.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = OEM4HLEN
    if raw.len < OEM4HLEN + 64:
        trace(2, "oem4 galclockb length error: len=%d\n" % raw.len)
        return -1
    a0 = R8(b, p)
    a1 = R8(b, p + 8)
    dtls = I4(b, p + 16)
    tot = i32(U4(b, p + 20))
    wnt = i32(U4(b, p + 24))
    wnlsf = i32(U4(b, p + 28))
    dn = i32(U4(b, p + 32))
    dtlsf = i32(U4(b, p + 36))
    u = raw.nav.utc_gal
    u[0] = a0
    u[1] = a1
    u[2] = float(tot)
    u[3] = float(wnt)
    u[4] = float(dtls)
    u[5] = float(wnlsf)
    u[6] = float(dn)
    u[7] = float(dtlsf)
    return 9


def decode_galionob(raw) -> int:
    """
    Decode GALIONOB.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = OEM4HLEN
    if raw.len < OEM4HLEN + 29:
        trace(2, "oem4 galionob length error: len=%d\n" % raw.len)
        return -1
    for i in range(3):
        raw.nav.ion_gal[i] = R8(b, p + 8 * i)
    return 9


def decode_bdsephemerisb(raw) -> int:
    """
    Decode BDSEPHEMERISB.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = OEM4HLEN
    eph = eph_t()
    if raw.len < OEM4HLEN + 196:
        trace(2, "oem4 bdsephemrisb length error: len=%d\n" % raw.len)
        return -1
    prn = i32(U4(b, p))
    eph.week = i32(U4(b, p + 4))
    ura = R8(b, p + 8)
    eph.svh = U4(b, p + 16) & 1
    eph.tgd[0] = R8(b, p + 20)
    eph.tgd[1] = R8(b, p + 28)
    eph.iodc = i32(U4(b, p + 36))
    toc = i32(U4(b, p + 40))
    eph.f0 = R8(b, p + 44)
    eph.f1 = R8(b, p + 52)
    eph.f2 = R8(b, p + 60)
    eph.iode = i32(U4(b, p + 68))
    eph.toes = float(U4(b, p + 72))
    p += 76
    sqrtA = R8(b, p)
    vals = [R8(b, p + 8 * k) for k in range(1, 15)]
    (
        eph.e,
        eph.omg,
        eph.deln,
        eph.M0,
        eph.OMG0,
        eph.OMGd,
        eph.i0,
        eph.idot,
        eph.cuc,
        eph.cus,
        eph.crc,
        eph.crs,
        eph.cic,
        eph.cis,
    ) = vals
    sat = satno(SYS_CMP, prn)
    if not sat:
        trace(2, "oemv bdsephemeris satellite error: prn=%d\n" % prn)
        return -1
    _msgtype_add(raw, " prn=%d" % prn)
    eph.sat = sat
    eph.A = sqrtA * sqrtA
    eph.sva = uraindex(ura)
    eph.toe = bdt2gpst(bdt2time(eph.week, eph.toes))
    eph.toc = bdt2gpst(bdt2time(eph.week, toc))
    eph.ttr = raw.time
    if "-EPHALL" not in raw.opt:
        o = raw.nav.eph[sat - 1]
        if (
            abs(timediff(o.toe, eph.toe)) < 1e-9
            and abs(timediff(o.toc, eph.toc)) < 1e-9
        ):
            return 0
    return _set_eph(raw, eph, sat)


def decode_navicephemerisb(raw) -> int:
    """
    Decode NAVICEPHEMERISB.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = OEM4HLEN
    eph = eph_t()
    if raw.len < OEM4HLEN + 204:
        trace(2, "oem4 navicephemrisb length error: len=%d\n" % raw.len)
        return -1
    prn = i32(U4(b, p))
    eph.week = i32(U4(b, p + 4))
    eph.f0 = R8(b, p + 8)
    eph.f1 = R8(b, p + 16)
    eph.f2 = R8(b, p + 24)
    eph.sva = i32(U4(b, p + 32))
    toc = i32(U4(b, p + 36))
    eph.tgd[0] = R8(b, p + 40)
    eph.deln = R8(b, p + 48)
    eph.iode = i32(U4(b, p + 56))
    l5_health = U4(b, p + 64) & 1
    s_health = U4(b, p + 68) & 1
    p += 72
    eph.cuc, eph.cus, eph.cic, eph.cis, eph.crc, eph.crs, eph.idot = [
        R8(b, p + 8 * k) for k in range(7)
    ]
    p += 56 + 4
    eph.M0 = R8(b, p)
    eph.toes = float(U4(b, p + 8))
    p += 12
    eph.e = R8(b, p)
    sqrtA = R8(b, p + 8)
    eph.OMG0 = R8(b, p + 16)
    eph.omg = R8(b, p + 24)
    eph.OMGd = R8(b, p + 32)
    eph.i0 = R8(b, p + 40)
    if toc != eph.toes:
        trace(2, "oem4 navicephemrisb toe and toc unmatch prn=%d\n" % prn)
        return -1
    sat = satno(SYS_IRN, prn)
    if not sat:
        trace(2, "oemv navicephemeris satellite error: prn=%d\n" % prn)
        return 0
    _msgtype_add(raw, " prn=%d" % prn)
    eph.sat = sat
    eph.A = sqrtA * sqrtA
    eph.svh = (l5_health << 1) | s_health
    eph.iodc = eph.iode
    eph.week += 1024
    eph.toe = gpst2time(eph.week, eph.toes)
    eph.toc = gpst2time(eph.week, toc)
    eph.ttr = raw.time
    eph.tgd[1] = 0.0
    if "-EPHALL" not in raw.opt:
        o = raw.nav.eph[sat - 1]
        if abs(timediff(o.toe, eph.toe)) < 1e-9 and o.iode == eph.iode:
            return 0
    return _set_eph(raw, eph, sat)


# OEM3 ------------------------------------------------------------------------
def _oem3_sat(sys_, prn):
    return satno(SYS_GLO if sys_ == 1 else (SYS_SBS if sys_ == 2 else SYS_GPS), prn)


def _oem3_lli(raw, sat, freq, lockt, parity):
    if raw.tobs[sat - 1][freq].time != 0:
        tt = timediff(raw.time, raw.tobs[sat - 1][freq])
        lli = (
            1
            if (
                lockt - raw.lockt[sat - 1][freq] + 0.05 < tt
                or parity != raw.halfc[sat - 1][freq]
            )
            else 0
        )
    else:
        lli = 0
    if not parity:
        lli |= 2
    raw.tobs[sat - 1][freq] = raw.time
    raw.lockt[sat - 1][freq] = lockt
    raw.halfc[sat - 1][freq] = parity
    return lli


def decode_rgeb(raw) -> int:
    """
    Decode RGEB.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = OEM3HLEN
    week = adjgpsweek(i32(U4(b, p)))
    tow = R8(b, p + 4)
    nobs = i32(U4(b, p + 12))
    raw.time = gpst2time(week, tow)
    if raw.len != OEM3HLEN + 20 + nobs * 44:
        trace(2, "oem3 regb length error: len=%d nobs=%d\n" % (raw.len, nobs))
        return -1
    p += 20
    for _ in range(nobs):
        q = p
        p += 44
        prn = i32(U4(b, q))
        psr = R8(b, q + 4)
        adr = R8(b, q + 16)
        dop = R4(b, q + 28)
        snr = R4(b, q + 32)
        lockt = R4(b, q + 36)
        stat = I4(b, q + 40)
        freq = (stat >> 20) & 1
        sys_ = (stat >> 15) & 7
        parity = (stat >> 10) & 1
        sat = _oem3_sat(sys_, prn)
        if not sat:
            trace(2, "oem3 regb satellite number error: sys=%d prn=%d\n" % (sys_, prn))
            continue
        lli = _oem3_lli(raw, sat, freq, lockt, parity)
        _store(
            raw,
            sat,
            freq,
            -adr,
            psr,
            dop,
            snr if 0.0 <= snr < 255.0 else 0,
            lli,
            CODE_L1C if freq == 0 else CODE_L2P,
        )
    return 1


def decode_rged(raw) -> int:
    """
    Decode RGED.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = OEM3HLEN
    nobs = U2(b, p)
    week = adjgpsweek(U2(b, p + 2))
    tow = U4(b, p + 4) / 100.0
    raw.time = gpst2time(week, tow)
    if raw.len != OEM3HLEN + 12 + nobs * 20:
        trace(2, "oem3 regd length error: len=%d nobs=%d\n" % (raw.len, nobs))
        return -1
    p += 12
    for _ in range(nobs):
        q = p
        p += 20
        word = U4(b, q)
        prn = word & 0x3F
        snr = ((word >> 6) & 0x1F) + 20
        lockt = (word >> 11) / 32.0
        adr = -I4(b, q + 4) / 256.0
        word = U4(b, q + 8)
        psrh = float(word & 0xF)
        dop = exsign(word >> 4, 28) / 256.0
        psrl = float(U4(b, q + 12))
        stat = i32(U4(b, q + 16) >> 8)
        freq = (stat >> 20) & 1
        sys_ = (stat >> 15) & 7
        parity = (stat >> 10) & 1
        sat = _oem3_sat(sys_, prn)
        if not sat:
            trace(2, "oem3 regd satellite number error: sys=%d prn=%d\n" % (sys_, prn))
            continue
        psr = (psrh * 4294967296.0 + psrl) / 128.0
        adr_rolls = math.floor((psr / (WL1 if freq == 0 else WL2) - adr) / MAXVAL + 0.5)
        adr = adr + MAXVAL * adr_rolls
        lli = _oem3_lli(raw, sat, freq, lockt, parity)
        _store(
            raw, sat, freq, adr, psr, dop, snr, lli, CODE_L1C if freq == 0 else CODE_L2P
        )
    return 1


def decode_repb(raw) -> int:
    """
    Decode REPB.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = OEM3HLEN
    eph = eph_t()
    if raw.len != OEM3HLEN + 96:
        trace(2, "oem3 repb length error: len=%d\n" % raw.len)
        return -1
    prn = i32(U4(b, p))
    sat = satno(SYS_GPS, prn)
    if not sat:
        trace(2, "oem3 repb satellite number error: prn=%d\n" % prn)
        return -1
    # C passes p+4 (90 bytes of subframes 1-3 followed by the rest of buff)
    if not decode_frame(b[p + 4 : p + 4 + 150], SYS_GPS, eph, None, None, None):
        trace(2, "oem3 repb subframe error: prn=%d\n" % prn)
        return -1
    if "-EPHALL" not in raw.opt:
        if eph.iode == raw.nav.eph[sat - 1].iode:
            return 0
    eph.sat = sat
    return _set_eph(raw, eph, sat)


def decode_frmb(raw) -> int:
    """
    Decode FRMB.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = OEM3HLEN
    trace(3, "decode_frmb: len=%d\n" % raw.len)
    week = adjgpsweek(i32(U4(b, p)))
    tow = R8(b, p + 4)
    prn = i32(U4(b, p + 12))
    nbit = i32(U4(b, p + 20))
    raw.time = gpst2time(week, tow)
    if nbit != 250:
        return 0
    if prn < MINPRNSBS or MAXPRNSBS < prn:
        trace(2, "oem3 frmb satellite number error: prn=%d\n" % prn)
        return -1
    raw.sbsmsg.week = week
    raw.sbsmsg.tow = int(tow)
    raw.sbsmsg.prn = prn
    for i in range(29):
        raw.sbsmsg.msg[i] = b[p + 24 + i]
    return 3


def decode_ionb(raw) -> int:
    """
    Decode IONB.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = OEM3HLEN
    if raw.len != 64 + OEM3HLEN:
        trace(2, "oem3 ionb length error: len=%d\n" % raw.len)
        return -1
    for i in range(8):
        raw.nav.ion_gps[i] = R8(b, p + i * 8)
    return 9


def decode_utcb(raw) -> int:
    """
    Decode UTCB.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = OEM3HLEN
    if raw.len != 40 + OEM3HLEN:
        trace(2, "oem3 utcb length error: len=%d\n" % raw.len)
        return -1
    u = raw.nav.utc_gps
    u[0] = R8(b, p)
    u[1] = R8(b, p + 8)
    u[2] = float(U4(b, p + 16))
    u[3] = float(adjgpsweek(i32(U4(b, p + 20))))
    u[4] = float(I4(b, p + 28))
    return 9


_DECODE4 = {
    ID_RANGECMP: decode_rangecmpb,
    ID_RANGE: decode_rangeb,
    ID_RAWEPHEM: decode_rawephemb,
    ID_IONUTC: decode_ionutcb,
    ID_RAWWAASFRAME: decode_rawwaasframeb,
    ID_RAWSBASFRAME: decode_rawsbasframeb,
    ID_GLOEPHEMERIS: decode_gloephemerisb,
    ID_GALEPHEMERIS: decode_galephemerisb,
    ID_GALIONO: decode_galionob,
    ID_GALCLOCK: decode_galclockb,
    ID_QZSSRAWEPHEM: decode_qzssrawephemb,
    ID_QZSSRAWSUBFRAME: decode_qzssrawsubframeb,
    ID_QZSSIONUTC: decode_qzssionutcb,
    ID_BDSEPHEMERIS: decode_bdsephemerisb,
    ID_NAVICEPHEMERIS: decode_navicephemerisb,
}
_DECODE3 = {
    ID_RGEB: decode_rgeb,
    ID_RGED: decode_rged,
    ID_REPB: decode_repb,
    ID_FRMB: decode_frmb,
    ID_IONB: decode_ionb,
    ID_UTCB: decode_utcb,
}


def decode_oem4(raw) -> int:
    """
    Decode NovAtel OEM4/V/6/7 message.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    type_ = U2(b, 4)
    trace(3, "decode_oem4: type=%3d len=%d\n" % (type_, raw.len))
    if rtk_crc32(b, raw.len) != U4(b, raw.len):
        trace(2, "oem4 crc error: type=%3d len=%d\n" % (type_, raw.len))
        return -1
    msg = (U1(b, 6) >> 4) & 0x3
    stat = U1(b, 13)
    week = U2(b, 14)
    if stat == 20 or week == 0:
        trace(
            3,
            "oem4 time error: type=%3d msg=%d stat=%d week=%d\n"
            % (type_, msg, stat, week),
        )
        return 0
    week = adjgpsweek(week)
    tow = U4(b, 16) * 0.001
    raw.time = gpst2time(week, tow)
    if msg != 0:
        return 0
    if raw.outtype:
        raw.msgtype = "OEM4 %4d (%4d): %s" % (
            type_,
            raw.len,
            time2str(gpst2time(week, tow), 2),
        )
    fn = _DECODE4.get(type_)
    return fn(raw) if fn else 0


def decode_oem3(raw) -> int:
    """
    Decode NovAtel OEM3 message.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    type_ = i32(U4(b, 4))
    trace(3, "decode_oem3: type=%3d len=%d\n" % (type_, raw.len))
    if chksum(b, raw.len):
        trace(2, "oem3 checksum error: type=%3d len=%d\n" % (type_, raw.len))
        return -1
    if raw.outtype:
        raw.msgtype = "OEM3 %4d (%4d):" % (type_, raw.len)
    fn = _DECODE3.get(type_)
    return fn(raw) if fn else 0


def sync_oem4(buff, data: int) -> bool:
    """
    Synchronize the buffer to a message header.

    :param bytearray buff: data buffer
    :param int data: data byte (0-255)
    :return: True if the start of a message was found
    :rtype: bool
    """
    buff[0] = buff[1]
    buff[1] = buff[2]
    buff[2] = data
    return buff[0] == OEM4SYNC1 and buff[1] == OEM4SYNC2 and buff[2] == OEM4SYNC3


def sync_oem3(buff, data: int) -> bool:
    """
    Synchronize the buffer to an OEM3 header.

    :param bytes buff: data buffer
    :param int data: data byte (0-255)
    :return: True if the start of a message was found
    :rtype: bool
    """
    buff[0] = buff[1]
    buff[1] = buff[2]
    buff[2] = data
    return buff[0] == OEM3SYNC1 and buff[1] == OEM3SYNC2 and buff[2] == OEM3SYNC3


def input_oem4(raw, data: int) -> int:
    """
    Input NovAtel OEM4/V/6/7 raw data from stream (one byte).

    :param raw_t raw: receiver raw data control struct
    :param int data: stream data (1 byte)
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    trace(5, "input_oem4: data=%02x\n" % data)
    if raw.nbyte == 0:
        if sync_oem4(raw.buff, data):
            raw.nbyte = 3
        return 0
    raw.buff[raw.nbyte] = data
    raw.nbyte += 1
    if raw.nbyte == 10:
        raw.len = U2(raw.buff, 8) + OEM4HLEN
        if raw.len > MAXRAWLEN - 4:
            trace(2, "oem4 length error: len=%d\n" % raw.len)
            raw.nbyte = 0
            return -1
    if raw.nbyte < 10 or raw.nbyte < raw.len + 4:
        return 0
    raw.nbyte = 0
    return decode_oem4(raw)


def input_oem3(raw, data: int) -> int:
    """
    Input NovAtel OEM3 raw data from stream (one byte).

    :param raw_t raw: receiver raw data control struct
    :param int data: stream data (1 byte)
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    trace(5, "input_oem3: data=%02x\n" % data)
    if raw.nbyte == 0:
        if sync_oem3(raw.buff, data):
            raw.nbyte = 3
        return 0
    raw.buff[raw.nbyte] = data
    raw.nbyte += 1
    if raw.nbyte == 12:
        raw.len = i32(U4(raw.buff, 8))
        if raw.len > MAXRAWLEN:
            trace(2, "oem3 length error: len=%d\n" % raw.len)
            raw.nbyte = 0
            return -1
    if raw.nbyte < 12 or raw.nbyte < raw.len:
        return 0
    raw.nbyte = 0
    return decode_oem3(raw)


def input_oem4f(raw, fp) -> int:
    """
    Input NovAtel OEM4/V/6/7 raw data from file (fp: rtcm.CFile).

    :param raw_t raw: receiver raw data control struct
    :param CFile fp: file pointer
    :return: status (-2: end of file, -1: error message, 0: no message, 1: observation
        data, 2: ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC
        parameters)
    :rtype: int
    """
    trace(4, "input_oem4f:\n")
    if raw.nbyte == 0:
        i = 0
        while True:
            data = fgetc(fp)
            if data < 0:
                return -2
            if sync_oem4(raw.buff, data):
                break
            if i >= 4096:
                return 0
            i += 1
    b = fread(fp, 7)
    if len(b) < 7:
        return -2
    raw.buff[3:10] = b
    raw.nbyte = 10
    raw.len = U2(raw.buff, 8) + OEM4HLEN
    if raw.len > MAXRAWLEN - 4:
        trace(2, "oem4 length error: len=%d\n" % raw.len)
        raw.nbyte = 0
        return -1
    n = raw.len - 6
    b = fread(fp, n)
    if len(b) < n:
        return -2
    raw.buff[10 : 10 + n] = b
    raw.nbyte = 0
    return decode_oem4(raw)


def input_oem3f(raw, fp) -> int:
    """
    Input NovAtel OEM3 raw data from file (fp: rtcm.CFile).

    :param raw_t raw: receiver raw data control struct
    :param file fp: file pointer
    :return: status (-2: end of file, -1: error message, 0: no message, 1: observation
        data, 2: ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC
        parameters)
    :rtype: int
    """
    trace(4, "input_oem3f:\n")
    if raw.nbyte == 0:
        i = 0
        while True:
            data = fgetc(fp)
            if data < 0:
                return -2
            if sync_oem3(raw.buff, data):
                break
            if i >= 4096:
                return 0
            i += 1
    b = fread(fp, 9)
    if len(b) < 9:
        return -2
    raw.buff[3:12] = b
    raw.nbyte = 12
    raw.len = i32(U4(raw.buff, 8))
    if raw.len > MAXRAWLEN:
        trace(2, "oem3 length error: len=%d\n" % raw.len)
        raw.nbyte = 0
        return -1
    n = raw.len - 12
    b = fread(fp, n) if n > 0 else b""
    if len(b) < n:
        return -2
    raw.buff[12 : 12 + max(n, 0)] = b
    raw.nbyte = 0
    return decode_oem3(raw)
