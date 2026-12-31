"""
rtcm3.py

Python port of rtcm3.c (rtklibexplorer RTKLIB 2.5.1): RTCM ver.3 message
decoder.

Ported: observation messages 1001-1004, 1009-1012, MSM 1-7 for all
constellations, station/antenna/receiver messages 1005-1008, 1033, 1013,
1029, 1230, ephemerides 1019, 1020, 1041, 1042/63, 1044, 1045, 1046,
SSR messages 1057-1068 and 1240-1270 (including 1264 VTEC), IGS SSR 4076,
proprietary 4073 header.

Copyright (C) 2009-2020 T.Takasu, rtklibexplorer contributors (BSD-2-Clause).
Python port for PyRTKLIB.
"""

import math
import re

from pyrtklib.rtklib.rtkcmn import (
    adjgpsweek,
    bdt2gpst,
    bdt2time,
    code2freq,
    code2idx,
    ecef2pos,
    epoch2time,
    f32,
    getbits,
    getbitu,
    getcodepri,
    gpst2bdt,
    gpst2time,
    gpst2utc,
    obs2code,
    satno,
    tdiv,
    time2bdt,
    time2gpst,
    time2str,
    trace,
    timeadd,
    timediff,
    timeget,
    utc2gpst,
)
from pyrtklib.rtklib.rtklib_h import *  # pylint: disable=wildcard-import,unused-wildcard-import

PRUNIT_GPS = 299792.458
PRUNIT_GLO = 599584.916
RANGE_MS = CLIGHT * 0.001

P2_10 = 0.0009765625
P2_28 = 3.725290298461914e-09
P2_34 = 5.820766091346740e-11
P2_41 = 4.547473508864641e-13
P2_46 = 1.421085471520200e-14
P2_59 = 1.734723475976810e-18
P2_66 = 1.355252715606880e-20


class msm_h_t:
    """Multi-signal-message header type."""

    __slots__ = (
        "iod",
        "time_s",
        "clk_str",
        "clk_ext",
        "smooth",
        "tint_s",
        "nsat",
        "nsig",
        "sats",
        "sigs",
        "cellmask",
    )

    def __init__(self):
        self.iod = self.time_s = self.clk_str = self.clk_ext = 0
        self.smooth = self.tint_s = 0
        self.nsat = self.nsig = 0
        self.sats = [0] * 64
        self.sigs = [0] * 32
        self.cellmask = [0] * 64


# MSM signal ID tables --------------------------------------------------------
msm_sig_gps = [
    "",
    "1C",
    "1P",
    "1W",
    "",
    "",
    "",
    "2C",
    "2P",
    "2W",
    "",
    "",
    "",
    "",
    "2S",
    "2L",
    "2X",
    "",
    "",
    "",
    "",
    "5I",
    "5Q",
    "5X",
    "",
    "",
    "",
    "",
    "",
    "1S",
    "1L",
    "1X",
]
msm_sig_glo = [
    "",
    "1C",
    "1P",
    "",
    "",
    "",
    "",
    "2C",
    "2P",
    "",
    "",
    "",
    "",
    "3I",
    "3Q",
    "3X",
    "",
    "4A",
    "4B",
    "4X",
    "",
    "6A",
    "6B",
    "6X",
    "",
    "",
    "",
    "",
    "",
    "",
    "",
    "",
]
msm_sig_gal = [
    "",
    "1C",
    "1A",
    "1B",
    "1X",
    "1Z",
    "",
    "6C",
    "6A",
    "6B",
    "6X",
    "6Z",
    "",
    "7I",
    "7Q",
    "7X",
    "",
    "8I",
    "8Q",
    "8X",
    "",
    "5I",
    "5Q",
    "5X",
    "",
    "",
    "",
    "",
    "",
    "",
    "",
    "",
]
msm_sig_qzs = [
    "",
    "1C",
    "1E",
    "",
    "1E",
    "1Z",
    "1B",
    "",
    "6S",
    "6L",
    "6X",
    "6E",
    "6Z",
    "",
    "2S",
    "2L",
    "2X",
    "",
    "",
    "",
    "",
    "5I",
    "5Q",
    "5X",
    "5D",
    "5P",
    "5Z",
    "",
    "",
    "1S",
    "1L",
    "1X",
]
msm_sig_sbs = [
    "",
    "1C",
    "",
    "",
    "",
    "",
    "",
    "",
    "",
    "",
    "",
    "",
    "",
    "",
    "",
    "",
    "",
    "",
    "",
    "",
    "",
    "5I",
    "5Q",
    "5X",
    "",
    "",
    "",
    "",
    "",
    "",
    "",
    "",
]
msm_sig_bds = [
    "",
    "2I",
    "2Q",
    "2X",
    "1S",
    "1L",
    "1Z",
    "6I",
    "6Q",
    "6X",
    "6D",
    "6P",
    "6Z",
    "7I",
    "7Q",
    "7X",
    "",
    "8D",
    "8P",
    "8X",
    "",
    "5D",
    "5P",
    "5X",
    "7D",
    "7P",
    "7Z",
    "",
    "",
    "1D",
    "1P",
    "1X",
]
msm_sig_irn = [
    "",
    "1D",
    "1P",
    "1X",
    "",
    "",
    "",
    "9A",
    "9B",
    "9C",
    "9X",
    "",
    "",
    "",
    "",
    "",
    "",
    "",
    "",
    "",
    "",
    "5A",
    "5B",
    "5C",
    "5X",
    "",
    "",
    "",
    "",
    "",
    "",
    "",
]

_MSM_SIG = {
    SYS_GPS: msm_sig_gps,
    SYS_GLO: msm_sig_glo,
    SYS_GAL: msm_sig_gal,
    SYS_QZS: msm_sig_qzs,
    SYS_SBS: msm_sig_sbs,
    SYS_CMP: msm_sig_bds,
    SYS_IRN: msm_sig_irn,
}
_MSM_TYPEIDX = {
    SYS_GPS: 0,
    SYS_GLO: 1,
    SYS_GAL: 2,
    SYS_QZS: 3,
    SYS_SBS: 4,
    SYS_CMP: 5,
    SYS_IRN: 6,
}


# helpers ---------------------------------------------------------------------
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


def adjweek(rtcm, tow: float):
    """
    Adjust weekly rollover of GPS time.

    :param rtcm_t rtcm: RTCM control struct
    :param float tow: time of week (s)
    """
    if rtcm.time.time == 0:
        rtcm.time = utc2gpst(timeget())
    tow_p, week = time2gpst(rtcm.time)
    if tow < tow_p - 302400.0:
        tow += 604800.0
    elif tow > tow_p + 302400.0:
        tow -= 604800.0
    rtcm.time = gpst2time(week, tow)


def adjbdtweek(week: int) -> int:
    """
    Adjust weekly rollover of BDS time.

    :param int week: week number
    :return: week number
    :rtype: int
    """
    _, w = time2bdt(gpst2bdt(utc2gpst(timeget())))
    w = max(w, 1)
    return week + tdiv(w - week + 4095, 8192) * 8192


def adjday_glot(rtcm, tod: float):
    """
    Adjust daily rollover of GLONASS time.

    :param rtcm_t rtcm: RTCM control struct
    :param float tod: time of day (s)
    """
    if rtcm.time.time == 0:
        rtcm.time = utc2gpst(timeget())
    time = timeadd(gpst2utc(rtcm.time), 10800.0)
    tow, week = time2gpst(time)
    tod_p = math.fmod(tow, 86400.0)
    tow -= tod_p
    if tod < tod_p - 43200.0:
        tod += 86400.0
    elif tod > tod_p + 43200.0:
        tod -= 86400.0
    time = gpst2time(week, tow + tod)
    rtcm.time = utc2gpst(timeadd(time, -10800.0))


def adjcp(rtcm, sat: int, idx: int, cp: float) -> float:
    """
    Adjust the carrier-phase rollover.

    :param rtcm_t rtcm: RTCM control struct
    :param int sat: satellite number
    :param int idx: frequency index
    :param float cp: carrier phase (cycle)
    :return: carrier phase (cycle)
    :rtype: float
    """
    prev = rtcm.cp[sat - 1][idx]
    if prev == 0.0:
        pass
    elif cp < prev - 750.0:
        cp += 1500.0
    elif cp > prev + 750.0:
        cp -= 1500.0
    rtcm.cp[sat - 1][idx] = cp
    return cp


def lossoflock(rtcm, sat: int, idx: int, lock: int) -> int:
    """
    Loss of lock indicator from the lock time.

    :param rtcm_t rtcm: RTCM control struct
    :param int sat: satellite number
    :param int idx: frequency index
    :param int lock: lock time
    :return: loss of lock indicator
    :rtype: int
    """
    prev = rtcm.lock[sat - 1][idx]
    lli = 1 if ((not lock and not prev) or lock < prev) else 0
    rtcm.lock[sat - 1][idx] = lock & 0xFFFF
    return lli


def snratio(snr: float) -> float:
    """
    S/N ratio.

    :param float snr: signal-to-noise ratio (dBHz)
    :return: signal-to-noise ratio (0.0: invalid)
    :rtype: float
    """
    return 0.0 if (snr <= 0.0 or 100.0 <= snr) else snr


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
    for j in range(NFE):
        d.L[j] = d.P[j] = 0.0
        d.D[j] = 0.0
        d.SNR[j] = 0.0
        d.LLI[j] = d.code[j] = 0
    obs.n += 1
    return i


def test_staid(rtcm, staid: int) -> int:
    """
    Test station ID consistency.

    :param rtcm_t rtcm: RTCM control struct
    :param int staid: station ID
    :return: 1 if the station ID is consistent, otherwise 0
    :rtype: int
    """
    m = re.search(r"-STA=([+-]?\d+)", rtcm.opt)
    if m:
        if staid != int(m.group(1)):
            return 0
    if rtcm.staid == 0 or rtcm.obsflag:
        rtcm.staid = staid
    elif staid != rtcm.staid:
        rtcm.staid = 0
        return 0
    return 1


def _addmsg(rtcm, s: str):
    if rtcm.outtype:
        rtcm.msgtype += s


def _check_obstime(rtcm):
    tt = timediff(rtcm.obs.data[0].time, rtcm.time)
    if abs(tt) > 1e-9:
        rtcm.obs.n = rtcm.obsflag = 0


# legacy observation messages ---------------------------------------------------
def decode_head1001(rtcm):
    """
    Decode the header of types 1001-1004.

    :param rtcm_t rtcm: RTCM control struct
    :return: (number of satellites (-1: error), synchronous GNSS flag)
    :rtype: tuple
    """
    if rtcm.obsflag:
        rtcm.obs.n = rtcm.obsflag = 0
    b = rtcm.buff
    i = 24 + 12
    if i + 52 <= rtcm.len * 8:
        staid = getbitu(b, i, 12)
        i += 12
        tow = getbitu(b, i, 30) * 0.001
        i += 30
        sync = getbitu(b, i, 1)
        i += 1
        nsat = getbitu(b, i, 5)
    else:
        return -1, 0
    if not test_staid(rtcm, staid):
        return -1, 0
    adjweek(rtcm, tow)
    _addmsg(
        rtcm,
        " staid=%4d %s nsat=%2d sync=%d" % (staid, time2str(rtcm.time, 2), nsat, sync),
    )
    return nsat, sync


def decode_type1001(rtcm) -> int:
    """
    Decode type 1001: L1-only GPS RTK observation.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    nsat, sync = decode_head1001(rtcm)
    if nsat < 0:
        return -1
    rtcm.obsflag = 0 if sync else 1
    return 0 if sync else 1


def decode_type1003(rtcm) -> int:
    """
    Decode type 1003: L1&L2 GPS RTK observables.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    return decode_type1001(rtcm)


def decode_type1002(rtcm) -> int:
    """
    Decode type 1002: extended L1-only GPS RTK observables.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    freq = FREQL1
    b = rtcm.buff
    i = 24 + 64
    nsat, sync = decode_head1001(rtcm)
    if nsat < 0:
        return -1
    j = 0
    while j < nsat and i + 74 <= rtcm.len * 8:
        prn = getbitu(b, i, 6)
        i += 6
        code = getbitu(b, i, 1)
        i += 1
        pr1 = getbitu(b, i, 24)
        i += 24
        ppr1 = getbits(b, i, 20)
        i += 20
        lock1 = getbitu(b, i, 7)
        i += 7
        amb = getbitu(b, i, 8)
        i += 8
        cnr1 = getbitu(b, i, 8)
        i += 8
        j += 1
        if prn < 40:
            sys = SYS_GPS
        else:
            sys = SYS_SBS
            prn += 80
        sat = satno(sys, prn)
        if not sat:
            continue
        _check_obstime(rtcm)
        index = obsindex(rtcm.obs, rtcm.time, sat)
        if index < 0:
            continue
        d = rtcm.obs.data[index]
        pr1 = pr1 * 0.02 + amb * PRUNIT_GPS
        d.P[0] = pr1
        if ppr1 != -524288:
            cp1 = adjcp(rtcm, sat, 0, ppr1 * 0.0005 * freq / CLIGHT)
            d.L[0] = pr1 * freq / CLIGHT + cp1
        d.LLI[0] = lossoflock(rtcm, sat, 0, lock1)
        d.SNR[0] = f32(snratio(cnr1 * 0.25))
        d.code[0] = CODE_L1P if code else CODE_L1C
    return 0 if sync else 1


def decode_type1004(rtcm) -> int:
    """
    Decode type 1004: extended L1&L2 GPS RTK observables.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    L2codes = (CODE_L2X, CODE_L2P, CODE_L2D, CODE_L2W)
    freq = (FREQL1, FREQL2)
    b = rtcm.buff
    i = 24 + 64
    nsat, sync = decode_head1001(rtcm)
    if nsat < 0:
        return -1
    j = 0
    while j < nsat and i + 125 <= rtcm.len * 8:
        prn = getbitu(b, i, 6)
        i += 6
        code1 = getbitu(b, i, 1)
        i += 1
        pr1 = getbitu(b, i, 24)
        i += 24
        ppr1 = getbits(b, i, 20)
        i += 20
        lock1 = getbitu(b, i, 7)
        i += 7
        amb = getbitu(b, i, 8)
        i += 8
        cnr1 = getbitu(b, i, 8)
        i += 8
        code2 = getbitu(b, i, 2)
        i += 2
        pr21 = getbits(b, i, 14)
        i += 14
        ppr2 = getbits(b, i, 20)
        i += 20
        lock2 = getbitu(b, i, 7)
        i += 7
        cnr2 = getbitu(b, i, 8)
        i += 8
        j += 1
        if prn < 40:
            sys = SYS_GPS
        else:
            sys = SYS_SBS
            prn += 80
        sat = satno(sys, prn)
        if not sat:
            continue
        _check_obstime(rtcm)
        index = obsindex(rtcm.obs, rtcm.time, sat)
        if index < 0:
            continue
        d = rtcm.obs.data[index]
        pr1 = pr1 * 0.02 + amb * PRUNIT_GPS
        d.P[0] = pr1
        if ppr1 != -524288:
            cp1 = adjcp(rtcm, sat, 0, ppr1 * 0.0005 * freq[0] / CLIGHT)
            d.L[0] = pr1 * freq[0] / CLIGHT + cp1
        d.LLI[0] = lossoflock(rtcm, sat, 0, lock1)
        d.SNR[0] = f32(snratio(cnr1 * 0.25))
        d.code[0] = CODE_L1P if code1 else CODE_L1C
        if pr21 != -8192:
            d.P[1] = pr1 + pr21 * 0.02
        if ppr2 != -524288:
            cp2 = adjcp(rtcm, sat, 1, ppr2 * 0.0005 * freq[1] / CLIGHT)
            d.L[1] = pr1 * freq[1] / CLIGHT + cp2
        d.LLI[1] = lossoflock(rtcm, sat, 1, lock2)
        d.SNR[1] = f32(snratio(cnr2 * 0.25))
        d.code[1] = L2codes[code2]
    rtcm.obsflag = 0 if sync else 1
    return 0 if sync else 1


def getbits_38(buff, pos: int) -> float:
    """
    Get signed 38bit field.

    :param bytearray buff: data buffer
    :param int pos: bit position from the start of the data
    :return: value
    :rtype: float
    """
    return float(getbits(buff, pos, 32)) * 64.0 + getbitu(buff, pos + 32, 6)


def decode_type1005(rtcm) -> int:
    """
    Decode type 1005: stationary RTK reference station ARP.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    b = rtcm.buff
    i = 24 + 12
    rr = [0.0] * 3
    if i + 140 == rtcm.len * 8:
        staid = getbitu(b, i, 12)
        i += 12
        itrf = getbitu(b, i, 6)
        i += 6 + 4
        rr[0] = getbits_38(b, i)
        i += 38 + 2
        rr[1] = getbits_38(b, i)
        i += 38 + 2
        rr[2] = getbits_38(b, i)
    else:
        return -1
    if rtcm.outtype:
        pos = ecef2pos([x * 0.0001 for x in rr])
        _addmsg(
            rtcm,
            " staid=%4d pos=%.8f %.8f %.3f"
            % (staid, pos[0] * R2D, pos[1] * R2D, pos[2]),
        )
    if not test_staid(rtcm, staid):
        return -1
    rtcm.sta.name = "%04d" % staid
    rtcm.sta.deltype = 0
    for j in range(3):
        rtcm.sta.pos[j] = rr[j] * 0.0001
        rtcm.sta.del_[j] = 0.0
    rtcm.sta.hgt = 0.0
    rtcm.sta.itrf = itrf
    return 5


def decode_type1006(rtcm) -> int:
    """
    Decode type 1006: stationary RTK reference station ARP with height.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    b = rtcm.buff
    i = 24 + 12
    rr = [0.0] * 3
    if i + 156 <= rtcm.len * 8:
        staid = getbitu(b, i, 12)
        i += 12
        itrf = getbitu(b, i, 6)
        i += 6 + 4
        rr[0] = getbits_38(b, i)
        i += 38 + 2
        rr[1] = getbits_38(b, i)
        i += 38 + 2
        rr[2] = getbits_38(b, i)
        i += 38
        anth = float(getbitu(b, i, 16))
    else:
        return -1
    if rtcm.outtype:
        pos = ecef2pos([x * 0.0001 for x in rr])
        _addmsg(
            rtcm,
            " staid=%4d pos=%.8f %.8f %.3f anth=%.3f"
            % (staid, pos[0] * R2D, pos[1] * R2D, pos[2], anth * 0.0001),
        )
    if not test_staid(rtcm, staid):
        return -1
    rtcm.sta.name = "%04d" % staid
    rtcm.sta.deltype = 1
    for j in range(3):
        rtcm.sta.pos[j] = rr[j] * 0.0001
        rtcm.sta.del_[j] = 0.0
    rtcm.sta.hgt = anth * 0.0001
    rtcm.sta.itrf = itrf
    return 5


def _getstr(b, i, n):
    s = []
    for _ in range(min(n, 31)):
        s.append(chr(getbitu(b, i, 8)))
        i += 8
    return "".join(s).split("\0", maxsplit=1)[0], i


def decode_type1007(rtcm) -> int:
    """
    Decode type 1007: antenna descriptor.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    b = rtcm.buff
    i = 24 + 12
    n = getbitu(b, i + 12, 8)
    if i + 28 + 8 * n <= rtcm.len * 8:
        staid = getbitu(b, i, 12)
        i += 12 + 8
        des, i = _getstr(b, i, n)
        setup = getbitu(b, i, 8)
    else:
        return -1
    _addmsg(rtcm, " staid=%4d" % staid)
    if not test_staid(rtcm, staid):
        return -1
    rtcm.sta.name = "%04d" % staid
    rtcm.sta.antdes = des[:n]
    rtcm.sta.antsetup = setup
    rtcm.sta.antsno = ""
    return 5


def decode_type1008(rtcm) -> int:
    """
    Decode type 1008: antenna descriptor & serial number.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    b = rtcm.buff
    i = 24 + 12
    n = getbitu(b, i + 12, 8)
    m = getbitu(b, i + 28 + 8 * n, 8)
    if i + 36 + 8 * (n + m) <= rtcm.len * 8:
        staid = getbitu(b, i, 12)
        i += 12 + 8
        des, i = _getstr(b, i, n)
        setup = getbitu(b, i, 8)
        i += 8 + 8
        sno, i = _getstr(b, i, m)
    else:
        return -1
    _addmsg(rtcm, " staid=%4d" % staid)
    if not test_staid(rtcm, staid):
        return -1
    rtcm.sta.name = "%04d" % staid
    rtcm.sta.antdes = des[:n]
    rtcm.sta.antsetup = setup
    rtcm.sta.antsno = sno[:m]
    return 5


def decode_head1009(rtcm):
    """
    Decode the header of types 1009-1012.

    :param rtcm_t rtcm: RTCM control struct
    :return: (number of satellites (-1: error), synchronous GNSS flag)
    :rtype: tuple
    """
    if rtcm.obsflag:
        rtcm.obs.n = rtcm.obsflag = 0
    b = rtcm.buff
    i = 24 + 12
    if i + 49 <= rtcm.len * 8:
        staid = getbitu(b, i, 12)
        i += 12
        tod = getbitu(b, i, 27) * 0.001
        i += 27
        sync = getbitu(b, i, 1)
        i += 1
        nsat = getbitu(b, i, 5)
    else:
        return -1, 0
    if not test_staid(rtcm, staid):
        return -1, 0
    adjday_glot(rtcm, tod)
    _addmsg(
        rtcm,
        " staid=%4d %s nsat=%2d sync=%d" % (staid, time2str(rtcm.time, 2), nsat, sync),
    )
    return nsat, sync


def decode_type1009(rtcm) -> int:
    """
    Decode type 1009: L1-only GLONASS RTK observables.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    nsat, sync = decode_head1009(rtcm)
    if nsat < 0:
        return -1
    rtcm.obsflag = 0 if sync else 1
    return 0 if sync else 1


def decode_type1011(rtcm) -> int:
    """
    Decode type 1011: L1&L2 GLONASS RTK observables.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    return decode_type1009(rtcm)


def decode_type1010(rtcm) -> int:
    """
    Decode type 1010: extended L1-only GLONASS RTK observables.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    b = rtcm.buff
    i = 24 + 61
    nsat, sync = decode_head1009(rtcm)
    if nsat < 0:
        return -1
    j = 0
    while j < nsat and i + 79 <= rtcm.len * 8:
        prn = getbitu(b, i, 6)
        i += 6
        code = getbitu(b, i, 1)
        i += 1
        fcn = getbitu(b, i, 5)
        i += 5
        pr1 = getbitu(b, i, 25)
        i += 25
        ppr1 = getbits(b, i, 20)
        i += 20
        lock1 = getbitu(b, i, 7)
        i += 7
        amb = getbitu(b, i, 7)
        i += 7
        cnr1 = getbitu(b, i, 8)
        i += 8
        j += 1
        sat = satno(SYS_GLO, prn)
        if not sat:
            continue
        if not rtcm.nav.glo_fcn[prn - 1]:
            rtcm.nav.glo_fcn[prn - 1] = fcn - 7 + 8
        _check_obstime(rtcm)
        index = obsindex(rtcm.obs, rtcm.time, sat)
        if index < 0:
            continue
        d = rtcm.obs.data[index]
        pr1 = pr1 * 0.02 + amb * PRUNIT_GLO
        d.P[0] = pr1
        if ppr1 != -524288:
            freq1 = code2freq(SYS_GLO, CODE_L1C, fcn - 7)
            cp1 = adjcp(rtcm, sat, 0, ppr1 * 0.0005 * freq1 / CLIGHT)
            d.L[0] = pr1 * freq1 / CLIGHT + cp1
        d.LLI[0] = lossoflock(rtcm, sat, 0, lock1)
        d.SNR[0] = f32(snratio(cnr1 * 0.25))
        d.code[0] = CODE_L1P if code else CODE_L1C
    return 0 if sync else 1


def decode_type1012(rtcm) -> int:
    """
    Decode type 1012: extended L1&L2 GLONASS RTK observables.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    b = rtcm.buff
    i = 24 + 61
    nsat, sync = decode_head1009(rtcm)
    if nsat < 0:
        return -1
    j = 0
    while j < nsat and i + 130 <= rtcm.len * 8:
        prn = getbitu(b, i, 6)
        i += 6
        code1 = getbitu(b, i, 1)
        i += 1
        fcn = getbitu(b, i, 5)
        i += 5
        pr1 = getbitu(b, i, 25)
        i += 25
        ppr1 = getbits(b, i, 20)
        i += 20
        lock1 = getbitu(b, i, 7)
        i += 7
        amb = getbitu(b, i, 7)
        i += 7
        cnr1 = getbitu(b, i, 8)
        i += 8
        code2 = getbitu(b, i, 2)
        i += 2
        pr21 = getbits(b, i, 14)
        i += 14
        ppr2 = getbits(b, i, 20)
        i += 20
        lock2 = getbitu(b, i, 7)
        i += 7
        cnr2 = getbitu(b, i, 8)
        i += 8
        j += 1
        sat = satno(SYS_GLO, prn)
        if not sat:
            continue
        if not rtcm.nav.glo_fcn[prn - 1]:
            rtcm.nav.glo_fcn[prn - 1] = fcn - 7 + 8
        _check_obstime(rtcm)
        index = obsindex(rtcm.obs, rtcm.time, sat)
        if index < 0:
            continue
        d = rtcm.obs.data[index]
        pr1 = pr1 * 0.02 + amb * PRUNIT_GLO
        d.P[0] = pr1
        if ppr1 != -524288:
            freq1 = code2freq(SYS_GLO, CODE_L1C, fcn - 7)
            cp1 = adjcp(rtcm, sat, 0, ppr1 * 0.0005 * freq1 / CLIGHT)
            d.L[0] = pr1 * freq1 / CLIGHT + cp1
        d.LLI[0] = lossoflock(rtcm, sat, 0, lock1)
        d.SNR[0] = f32(snratio(cnr1 * 0.25))
        d.code[0] = CODE_L1P if code1 else CODE_L1C
        if pr21 != -8192:
            d.P[1] = pr1 + pr21 * 0.02
        if ppr2 != -524288:
            freq2 = code2freq(SYS_GLO, CODE_L2C, fcn - 7)
            cp2 = adjcp(rtcm, sat, 1, ppr2 * 0.0005 * freq2 / CLIGHT)
            d.L[1] = pr1 * freq2 / CLIGHT + cp2
        d.LLI[1] = lossoflock(rtcm, sat, 1, lock2)
        d.SNR[1] = f32(snratio(cnr2 * 0.25))
        d.code[1] = CODE_L2P if code2 else CODE_L2C
    rtcm.obsflag = 0 if sync else 1
    return 0 if sync else 1


def decode_type1013(rtcm) -> int:
    """
    Decode type 1013: system parameters.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    b = rtcm.buff
    i = 24 + 12
    if i + 58 > rtcm.len * 8:
        return -1
    refid = getbitu(b, i, 12)
    i += 12
    mjd = getbitu(b, i, 16)
    i += 16
    tod = getbitu(b, i, 17)
    i += 17
    nmsg = getbitu(b, i, 5)
    i += 5
    lps = getbitu(b, i, 8)
    i += 8
    if i + nmsg * 29 > rtcm.len * 8:
        return -1
    rtcm.nmsg = nmsg
    for n in range(nmsg):
        rtcm.msgs[n] = getbitu(b, i, 12)
        i += 12
        i += 1  # sync
        rtcm.tint[n] = getbitu(b, i, 16) * 0.1
        i += 16
    if rtcm.outtype:
        t = timeadd(
            epoch2time([2000, 1, 1, 12, 0, 0]), (mjd - 51544.5) * 86400.0 + tod + lps
        )
        _addmsg(
            rtcm,
            " %s refid=%4u mjd=%u tod=%u leaps=%u nmsg=%u"
            % (time2str(t, 0), refid, mjd, tod, lps, nmsg),
        )
    return 0


# ephemerides -----------------------------------------------------------------
def _ephall(rtcm) -> bool:
    return "-EPHALL" in rtcm.opt


def _settime(rtcm):
    if rtcm.time.time == 0:
        rtcm.time = utc2gpst(timeget())


def decode_type1019(rtcm) -> int:
    """
    Decode type 1019: GPS ephemeris.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    eph = eph_t()
    b = rtcm.buff
    i = 24 + 12
    sys = SYS_GPS
    if i + 476 <= rtcm.len * 8:
        prn = getbitu(b, i, 6)
        i += 6
        week = getbitu(b, i, 10)
        i += 10
        eph.sva = getbitu(b, i, 4)
        i += 4
        eph.code = getbitu(b, i, 2)
        i += 2
        eph.idot = getbits(b, i, 14) * P2_43 * SC2RAD
        i += 14
        eph.iode = getbitu(b, i, 8)
        i += 8
        toc = getbitu(b, i, 16) * 16.0
        i += 16
        eph.f2 = getbits(b, i, 8) * P2_55
        i += 8
        eph.f1 = getbits(b, i, 16) * P2_43
        i += 16
        eph.f0 = getbits(b, i, 22) * P2_31
        i += 22
        eph.iodc = getbitu(b, i, 10)
        i += 10
        eph.crs = getbits(b, i, 16) * P2_5
        i += 16
        eph.deln = getbits(b, i, 16) * P2_43 * SC2RAD
        i += 16
        eph.M0 = getbits(b, i, 32) * P2_31 * SC2RAD
        i += 32
        eph.cuc = getbits(b, i, 16) * P2_29
        i += 16
        eph.e = getbitu(b, i, 32) * P2_33
        i += 32
        eph.cus = getbits(b, i, 16) * P2_29
        i += 16
        sqrtA = getbitu(b, i, 32) * P2_19
        i += 32
        eph.toes = getbitu(b, i, 16) * 16.0
        i += 16
        eph.cic = getbits(b, i, 16) * P2_29
        i += 16
        eph.OMG0 = getbits(b, i, 32) * P2_31 * SC2RAD
        i += 32
        eph.cis = getbits(b, i, 16) * P2_29
        i += 16
        eph.i0 = getbits(b, i, 32) * P2_31 * SC2RAD
        i += 32
        eph.crc = getbits(b, i, 16) * P2_5
        i += 16
        eph.omg = getbits(b, i, 32) * P2_31 * SC2RAD
        i += 32
        eph.OMGd = getbits(b, i, 24) * P2_43 * SC2RAD
        i += 24
        eph.tgd[0] = getbits(b, i, 8) * P2_31
        i += 8
        eph.svh = getbitu(b, i, 6)
        i += 6
        eph.flag = getbitu(b, i, 1)
        i += 1
        eph.fit = 6.0 if getbitu(b, i, 1) else 4.0
    else:
        return -1
    if prn >= 40:
        sys = SYS_SBS
        prn += 80
    _addmsg(
        rtcm,
        " prn=%2d iode=%3d iodc=%3d week=%d toe=%6.0f toc=%6.0f svh=%02X"
        % (prn, eph.iode, eph.iodc, week, eph.toes, toc, eph.svh),
    )
    sat = satno(sys, prn)
    if not sat:
        return -1
    eph.sat = sat
    eph.week = adjgpsweek(week)
    _settime(rtcm)
    tt = timediff(gpst2time(eph.week, eph.toes), rtcm.time)
    if tt < -302400.0:
        eph.week += 1
    elif tt >= 302400.0:
        eph.week -= 1
    eph.toe = gpst2time(eph.week, eph.toes)
    eph.toc = gpst2time(eph.week, toc)
    eph.ttr = rtcm.time.copy()
    eph.A = sqrtA * sqrtA
    if not _ephall(rtcm):
        if eph.iode == rtcm.nav.eph[sat - 1].iode:
            return 0
    rtcm.nav.eph[sat - 1] = eph
    rtcm.ephsat = sat
    rtcm.ephset = 0
    return 2


def decode_type1020(rtcm) -> int:
    """
    Decode type 1020: GLONASS ephemeris.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    geph = geph_t()
    b = rtcm.buff
    i = 24 + 12
    if i + 348 > rtcm.len * 8:
        return -1
    prn = getbitu(b, i, 6)
    i += 6
    geph.frq = getbitu(b, i, 5) - 7
    i += 5
    Cn = getbitu(b, i, 1)
    i += 1
    Cn_a = getbitu(b, i, 1)
    i += 1
    P1 = getbitu(b, i, 2)
    i += 2
    tk_h = float(getbitu(b, i, 5))
    i += 5
    tk_m = float(getbitu(b, i, 6))
    i += 6
    tk_s = getbitu(b, i, 1) * 30.0
    i += 1
    Bn = getbitu(b, i, 1)
    i += 1
    P2 = getbitu(b, i, 1)
    i += 1
    tb = getbitu(b, i, 7)
    i += 7
    geph.vel[0] = getbitg(b, i, 24) * P2_20 * 1e3
    i += 24
    geph.pos[0] = getbitg(b, i, 27) * P2_11 * 1e3
    i += 27
    geph.acc[0] = getbitg(b, i, 5) * P2_30 * 1e3
    i += 5
    geph.vel[1] = getbitg(b, i, 24) * P2_20 * 1e3
    i += 24
    geph.pos[1] = getbitg(b, i, 27) * P2_11 * 1e3
    i += 27
    geph.acc[1] = getbitg(b, i, 5) * P2_30 * 1e3
    i += 5
    geph.vel[2] = getbitg(b, i, 24) * P2_20 * 1e3
    i += 24
    geph.pos[2] = getbitg(b, i, 27) * P2_11 * 1e3
    i += 27
    geph.acc[2] = getbitg(b, i, 5) * P2_30 * 1e3
    i += 5
    P3 = getbitu(b, i, 1)
    i += 1
    geph.gamn = getbitg(b, i, 11) * P2_40
    i += 11
    P = getbitu(b, i, 2)
    i += 2
    ln = getbitu(b, i, 1)
    i += 1
    geph.taun = getbitg(b, i, 22) * P2_30
    i += 22
    geph.dtaun = getbitg(b, i, 5) * P2_30
    i += 5
    geph.age = getbitu(b, i, 5)
    i += 5
    P4 = getbitu(b, i, 1)
    i += 1
    geph.sva = getbitu(b, i, 4)
    i += 4
    M = getbitu(b, i, 2)
    sat = satno(SYS_GLO, prn)
    if not sat:
        return -1
    _addmsg(
        rtcm,
        " prn=%2d tk=%02.0f:%02.0f:%02.0f frq=%2d Bn=%d tb=%d"
        % (prn, tk_h, tk_m, tk_s, geph.frq, Bn, tb),
    )
    geph.sat = sat
    geph.svh = (ln << 3) | (Cn_a << 2) | (Cn << 1) | Bn
    geph.flags = (M << 7) | (P4 << 6) | (P3 << 5) | (P2 << 4) | (P1 << 2) | P
    geph.iode = tb & 0x7F
    _settime(rtcm)
    tow, week = time2gpst(gpst2utc(rtcm.time))
    tod = math.fmod(tow, 86400.0)
    tow -= tod
    tof = tk_h * 3600.0 + tk_m * 60.0 + tk_s - 10800.0
    if tof < tod - 43200.0:
        tof += 86400.0
    elif tof > tod + 43200.0:
        tof -= 86400.0
    geph.tof = utc2gpst(gpst2time(week, tow + tof))
    toe = tb * 900.0 - 10800.0
    if toe < tod - 43200.0:
        toe += 86400.0
    elif toe > tod + 43200.0:
        toe -= 86400.0
    geph.toe = utc2gpst(gpst2time(week, tow + toe))
    if not _ephall(rtcm):
        old = rtcm.nav.geph[prn - 1]
        if abs(timediff(geph.toe, old.toe)) < 1.0 and geph.svh == old.svh:
            return 0
    rtcm.nav.geph[prn - 1] = geph
    rtcm.ephsat = sat
    rtcm.ephset = 0
    return 2


def decode_type1029(rtcm) -> int:
    """
    Decode type 1029: UNICODE text string.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    b = rtcm.buff
    i = 24 + 12
    if i + 60 <= rtcm.len * 8:
        staid = getbitu(b, i, 12)
        i += 12
        i += 16 + 17  # mjd, tod
        nchar = getbitu(b, i, 7)
        i += 7
        i += 8  # cunit
    else:
        return -1
    if i + nchar * 8 > rtcm.len * 8:
        return -1
    chars = []
    for _ in range(min(nchar, 126)):
        chars.append(getbitu(b, i, 8))
        i += 8
    rtcm.msg = bytes(chars).decode("utf-8", errors="replace")
    _addmsg(rtcm, " staid=%4d text=%s" % (staid, rtcm.msg))
    return 0


def decode_type1033(rtcm) -> int:
    """
    Decode type 1033: receiver and antenna descriptor.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    b = rtcm.buff
    i = 24 + 12
    n = getbitu(b, i + 12, 8)
    m = getbitu(b, i + 28 + 8 * n, 8)
    n1 = getbitu(b, i + 36 + 8 * (n + m), 8)
    n2 = getbitu(b, i + 44 + 8 * (n + m + n1), 8)
    n3 = getbitu(b, i + 52 + 8 * (n + m + n1 + n2), 8)
    if i + 60 + 8 * (n + m + n1 + n2 + n3) <= rtcm.len * 8:
        staid = getbitu(b, i, 12)
        i += 12 + 8
        des, i = _getstr(b, i, n)
        setup = getbitu(b, i, 8)
        i += 8 + 8
        sno, i = _getstr(b, i, m)
        i += 8
        rec, i = _getstr(b, i, n1)
        i += 8
        ver, i = _getstr(b, i, n2)
        i += 8
        rsn, i = _getstr(b, i, n3)
    else:
        return -1
    _addmsg(rtcm, " staid=%4d" % staid)
    if not test_staid(rtcm, staid):
        return -1
    rtcm.sta.name = "%04d" % staid
    rtcm.sta.antdes = des[:n]
    rtcm.sta.antsetup = setup
    rtcm.sta.antsno = sno[:m]
    rtcm.sta.rectype = rec[:n1]
    rtcm.sta.recver = ver[:n2]
    rtcm.sta.recsno = rsn[:n3]
    return 5


def _finish_eph(rtcm, eph, sat, week_adj, toc, sqrtA):
    """common GPS-like week resolution"""
    eph.sat = sat
    eph.week = week_adj
    _settime(rtcm)
    tt = timediff(gpst2time(eph.week, eph.toes), rtcm.time)
    if tt < -302400.0:
        eph.week += 1
    elif tt >= 302400.0:
        eph.week -= 1
    eph.toe = gpst2time(eph.week, eph.toes)
    eph.toc = gpst2time(eph.week, toc)
    eph.ttr = rtcm.time.copy()
    eph.A = sqrtA * sqrtA


def decode_type1041(rtcm) -> int:
    """
    Decode type 1041: NavIC/IRNSS ephemeris.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    eph = eph_t()
    b = rtcm.buff
    i = 24 + 12
    if i + 482 - 12 <= rtcm.len * 8:
        prn = getbitu(b, i, 6)
        i += 6
        week = getbitu(b, i, 10)
        i += 10
        eph.f0 = getbits(b, i, 22) * P2_31
        i += 22
        eph.f1 = getbits(b, i, 16) * P2_43
        i += 16
        eph.f2 = getbits(b, i, 8) * P2_55
        i += 8
        eph.sva = getbitu(b, i, 4)
        i += 4
        toc = getbitu(b, i, 16) * 16.0
        i += 16
        eph.tgd[0] = getbits(b, i, 8) * P2_31
        i += 8
        eph.deln = getbits(b, i, 22) * P2_41 * SC2RAD
        i += 22
        eph.iode = getbitu(b, i, 8)
        i += 8 + 10
        eph.svh = getbitu(b, i, 2)
        i += 2
        eph.cuc = getbits(b, i, 15) * P2_28
        i += 15
        eph.cus = getbits(b, i, 15) * P2_28
        i += 15
        eph.cic = getbits(b, i, 15) * P2_28
        i += 15
        eph.cis = getbits(b, i, 15) * P2_28
        i += 15
        eph.crc = getbits(b, i, 15) * 0.0625
        i += 15
        eph.crs = getbits(b, i, 15) * 0.0625
        i += 15
        eph.idot = getbits(b, i, 14) * P2_43 * SC2RAD
        i += 14
        eph.M0 = getbits(b, i, 32) * P2_31 * SC2RAD
        i += 32
        eph.toes = getbitu(b, i, 16) * 16.0
        i += 16
        eph.e = getbitu(b, i, 32) * P2_33
        i += 32
        sqrtA = getbitu(b, i, 32) * P2_19
        i += 32
        eph.OMG0 = getbits(b, i, 32) * P2_31 * SC2RAD
        i += 32
        eph.omg = getbits(b, i, 32) * P2_31 * SC2RAD
        i += 32
        eph.OMGd = getbits(b, i, 22) * P2_41 * SC2RAD
        i += 22
        eph.i0 = getbits(b, i, 32) * P2_31 * SC2RAD
    else:
        return -1
    _addmsg(
        rtcm,
        " prn=%2d iode=%3d week=%d toe=%6.0f toc=%6.0f svh=%02X"
        % (prn, eph.iode, week, eph.toes, toc, eph.svh),
    )
    sat = satno(SYS_IRN, prn)
    if not sat:
        return -1
    _finish_eph(rtcm, eph, sat, adjgpsweek(week), toc, sqrtA)
    eph.iodc = eph.iode
    if not _ephall(rtcm):
        if eph.iode == rtcm.nav.eph[sat - 1].iode:
            return 0
    rtcm.nav.eph[sat - 1] = eph
    rtcm.ephsat = sat
    rtcm.ephset = 0
    return 2


def decode_type1044(rtcm) -> int:
    """
    Decode type 1044: QZSS ephemeris.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    eph = eph_t()
    b = rtcm.buff
    i = 24 + 12
    if i + 473 <= rtcm.len * 8:
        prn = getbitu(b, i, 4) + 192
        i += 4
        toc = getbitu(b, i, 16) * 16.0
        i += 16
        eph.f2 = getbits(b, i, 8) * P2_55
        i += 8
        eph.f1 = getbits(b, i, 16) * P2_43
        i += 16
        eph.f0 = getbits(b, i, 22) * P2_31
        i += 22
        eph.iode = getbitu(b, i, 8)
        i += 8
        eph.crs = getbits(b, i, 16) * P2_5
        i += 16
        eph.deln = getbits(b, i, 16) * P2_43 * SC2RAD
        i += 16
        eph.M0 = getbits(b, i, 32) * P2_31 * SC2RAD
        i += 32
        eph.cuc = getbits(b, i, 16) * P2_29
        i += 16
        eph.e = getbitu(b, i, 32) * P2_33
        i += 32
        eph.cus = getbits(b, i, 16) * P2_29
        i += 16
        sqrtA = getbitu(b, i, 32) * P2_19
        i += 32
        eph.toes = getbitu(b, i, 16) * 16.0
        i += 16
        eph.cic = getbits(b, i, 16) * P2_29
        i += 16
        eph.OMG0 = getbits(b, i, 32) * P2_31 * SC2RAD
        i += 32
        eph.cis = getbits(b, i, 16) * P2_29
        i += 16
        eph.i0 = getbits(b, i, 32) * P2_31 * SC2RAD
        i += 32
        eph.crc = getbits(b, i, 16) * P2_5
        i += 16
        eph.omg = getbits(b, i, 32) * P2_31 * SC2RAD
        i += 32
        eph.OMGd = getbits(b, i, 24) * P2_43 * SC2RAD
        i += 24
        eph.idot = getbits(b, i, 14) * P2_43 * SC2RAD
        i += 14
        eph.code = getbitu(b, i, 2)
        i += 2
        week = getbitu(b, i, 10)
        i += 10
        eph.sva = getbitu(b, i, 4)
        i += 4
        eph.svh = getbitu(b, i, 6)
        i += 6
        eph.tgd[0] = getbits(b, i, 8) * P2_31
        i += 8
        eph.iodc = getbitu(b, i, 10)
        i += 10
        eph.fit = 4.0 if getbitu(b, i, 1) else 2.0
    else:
        return -1
    _addmsg(
        rtcm,
        " prn=%3d iode=%3d iodc=%3d week=%d toe=%6.0f toc=%6.0f svh=%02X"
        % (prn, eph.iode, eph.iodc, week, eph.toes, toc, eph.svh),
    )
    sat = satno(SYS_QZS, prn)
    if not sat:
        return -1
    _finish_eph(rtcm, eph, sat, adjgpsweek(week), toc, sqrtA)
    eph.flag = 1
    if not _ephall(rtcm):
        old = rtcm.nav.eph[sat - 1]
        if eph.iode == old.iode and eph.iodc == old.iodc:
            return 0
    rtcm.nav.eph[sat - 1] = eph
    rtcm.ephsat = sat
    rtcm.ephset = 0
    return 2


def _decode_gal_common(b, i, eph):
    prn = getbitu(b, i, 6)
    i += 6
    week = getbitu(b, i, 12)
    i += 12
    eph.iode = getbitu(b, i, 10)
    i += 10
    eph.sva = getbitu(b, i, 8)
    i += 8
    eph.idot = getbits(b, i, 14) * P2_43 * SC2RAD
    i += 14
    toc = getbitu(b, i, 14) * 60.0
    i += 14
    eph.f2 = getbits(b, i, 6) * P2_59
    i += 6
    eph.f1 = getbits(b, i, 21) * P2_46
    i += 21
    eph.f0 = getbits(b, i, 31) * P2_34
    i += 31
    eph.crs = getbits(b, i, 16) * P2_5
    i += 16
    eph.deln = getbits(b, i, 16) * P2_43 * SC2RAD
    i += 16
    eph.M0 = getbits(b, i, 32) * P2_31 * SC2RAD
    i += 32
    eph.cuc = getbits(b, i, 16) * P2_29
    i += 16
    eph.e = getbitu(b, i, 32) * P2_33
    i += 32
    eph.cus = getbits(b, i, 16) * P2_29
    i += 16
    sqrtA = getbitu(b, i, 32) * P2_19
    i += 32
    eph.toes = getbitu(b, i, 14) * 60.0
    i += 14
    eph.cic = getbits(b, i, 16) * P2_29
    i += 16
    eph.OMG0 = getbits(b, i, 32) * P2_31 * SC2RAD
    i += 32
    eph.cis = getbits(b, i, 16) * P2_29
    i += 16
    eph.i0 = getbits(b, i, 32) * P2_31 * SC2RAD
    i += 32
    eph.crc = getbits(b, i, 16) * P2_5
    i += 16
    eph.omg = getbits(b, i, 32) * P2_31 * SC2RAD
    i += 32
    eph.OMGd = getbits(b, i, 24) * P2_43 * SC2RAD
    i += 24
    eph.tgd[0] = getbits(b, i, 10) * P2_32
    i += 10
    return prn, week, toc, sqrtA, i


def decode_type1045(rtcm) -> int:
    """
    Decode type 1045: Galileo F/NAV satellite ephemeris.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    if "-GALINAV" in rtcm.opt:
        return 0
    eph = eph_t()
    b = rtcm.buff
    i = 24 + 12
    if i + 484 <= rtcm.len * 8:
        prn, week, toc, sqrtA, i = _decode_gal_common(b, i, eph)
        e5a_hs = getbitu(b, i, 2)
        i += 2
        e5a_dvs = getbitu(b, i, 1)
        i += 1
    else:
        return -1
    _addmsg(
        rtcm,
        " prn=%2d iode=%3d week=%d toe=%6.0f toc=%6.0f hs=%d dvs=%d"
        % (prn, eph.iode, week, eph.toes, toc, e5a_hs, e5a_dvs),
    )
    sat = satno(SYS_GAL, prn)
    if not sat:
        return -1
    _finish_eph(rtcm, eph, sat, week + 1024, toc, sqrtA)
    eph.svh = (e5a_hs << 4) + (e5a_dvs << 3)
    eph.code = (1 << 1) + (1 << 8)
    eph.iodc = eph.iode
    if not _ephall(rtcm):
        if eph.iode == rtcm.nav.eph[sat - 1 + MAXSAT].iode:
            return 0
    rtcm.nav.eph[sat - 1 + MAXSAT] = eph
    rtcm.ephsat = sat
    rtcm.ephset = 1
    return 2


def decode_type1046(rtcm) -> int:
    """
    Decode type 1046: Galileo I/NAV satellite ephemeris.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    if "-GALFNAV" in rtcm.opt:
        return 0
    eph = eph_t()
    b = rtcm.buff
    i = 24 + 12
    if i + 492 <= rtcm.len * 8:
        prn, week, toc, sqrtA, i = _decode_gal_common(b, i, eph)
        eph.tgd[1] = getbits(b, i, 10) * P2_32
        i += 10
        e5b_hs = getbitu(b, i, 2)
        i += 2
        e5b_dvs = getbitu(b, i, 1)
        i += 1
        e1_hs = getbitu(b, i, 2)
        i += 2
        e1_dvs = getbitu(b, i, 1)
        i += 1
    else:
        return -1
    _addmsg(
        rtcm,
        " prn=%2d iode=%3d week=%d toe=%6.0f toc=%6.0f hs=%d %d dvs=%d %d"
        % (prn, eph.iode, week, eph.toes, toc, e5b_hs, e1_hs, e5b_dvs, e1_dvs),
    )
    sat = satno(SYS_GAL, prn)
    if not sat:
        return -1
    _finish_eph(rtcm, eph, sat, week + 1024, toc, sqrtA)
    eph.svh = (e5b_hs << 7) + (e5b_dvs << 6) + (e1_hs << 1) + (e1_dvs << 0)
    eph.code = (1 << 0) + (1 << 2) + (1 << 9)
    eph.iodc = eph.iode
    if not _ephall(rtcm):
        if eph.iode == rtcm.nav.eph[sat - 1].iode:
            return 0
    rtcm.nav.eph[sat - 1] = eph
    rtcm.ephsat = sat
    rtcm.ephset = 0
    return 2


def decode_type1042(rtcm) -> int:
    """
    Decode type 1042/63: BeiDou ephemeris.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    eph = eph_t()
    b = rtcm.buff
    i = 24 + 12
    if i + 499 <= rtcm.len * 8:
        prn = getbitu(b, i, 6)
        i += 6
        week = getbitu(b, i, 13)
        i += 13
        eph.sva = getbitu(b, i, 4)
        i += 4
        eph.idot = getbits(b, i, 14) * P2_43 * SC2RAD
        i += 14
        i += 5  # AODE
        toc = getbitu(b, i, 17) * 8.0
        i += 17
        eph.f2 = getbits(b, i, 11) * P2_66
        i += 11
        eph.f1 = getbits(b, i, 22) * P2_50
        i += 22
        eph.f0 = getbits(b, i, 24) * P2_33
        i += 24
        eph.iodc = getbitu(b, i, 5)
        i += 5
        eph.crs = getbits(b, i, 18) * P2_6
        i += 18
        eph.deln = getbits(b, i, 16) * P2_43 * SC2RAD
        i += 16
        eph.M0 = getbits(b, i, 32) * P2_31 * SC2RAD
        i += 32
        eph.cuc = getbits(b, i, 18) * P2_31
        i += 18
        eph.e = getbitu(b, i, 32) * P2_33
        i += 32
        eph.cus = getbits(b, i, 18) * P2_31
        i += 18
        sqrtA = getbitu(b, i, 32) * P2_19
        i += 32
        eph.toes = getbitu(b, i, 17) * 8.0
        i += 17
        eph.cic = getbits(b, i, 18) * P2_31
        i += 18
        eph.OMG0 = getbits(b, i, 32) * P2_31 * SC2RAD
        i += 32
        eph.cis = getbits(b, i, 18) * P2_31
        i += 18
        eph.i0 = getbits(b, i, 32) * P2_31 * SC2RAD
        i += 32
        eph.crc = getbits(b, i, 18) * P2_6
        i += 18
        eph.omg = getbits(b, i, 32) * P2_31 * SC2RAD
        i += 32
        eph.OMGd = getbits(b, i, 24) * P2_43 * SC2RAD
        i += 24
        eph.tgd[0] = getbits(b, i, 10) * 1e-10
        i += 10
        eph.tgd[1] = getbits(b, i, 10) * 1e-10
        i += 10
        eph.svh = getbitu(b, i, 1)
        i += 1
    else:
        return -1
    _addmsg(
        rtcm,
        " prn=%2d iode=%3d iodc=%3d week=%d toe=%6.0f toc=%6.0f svh=%02X"
        % (prn, eph.iode, eph.iodc, week, eph.toes, toc, eph.svh),
    )
    sat = satno(SYS_CMP, prn)
    if not sat:
        return -1
    eph.sat = sat
    eph.week = adjbdtweek(week)
    eph.iode = int(toc / 720.0) % 240
    _settime(rtcm)
    tt = timediff(bdt2gpst(bdt2time(eph.week, eph.toes)), rtcm.time)
    if tt < -302400.0:
        eph.week += 1
    elif tt >= 302400.0:
        eph.week -= 1
    eph.toe = bdt2gpst(bdt2time(eph.week, eph.toes))
    eph.toc = bdt2gpst(bdt2time(eph.week, toc))
    eph.ttr = rtcm.time.copy()
    eph.A = sqrtA * sqrtA
    if not _ephall(rtcm):
        old = rtcm.nav.eph[sat - 1]
        if (
            abs(timediff(eph.toe, old.toe)) < 1.0
            and eph.iode == old.iode
            and eph.iodc == old.iodc
        ):
            return 0
    rtcm.nav.eph[sat - 1] = eph
    rtcm.ephset = 0
    rtcm.ephsat = sat
    return 2


# MSM -----------------------------------------------------------------------------
def sigindex(sys: int, code, n: int, opt: str, idx):
    """
    Assign the signals of an MSM message to frequency indices.

    :param int sys: satellite system (``SYS_???``)
    :param list code: observation codes of the signals
    :param int n: number of signals
    :param str opt: RTCM options text
    :param list idx: frequency indices, updated
    """
    pri_h = [0] * 8
    index = [0] * 8
    ex = [0] * 32
    for i in range(n):
        if not code[i]:
            continue
        if idx[i] >= NFREQ:
            ex[i] = 1
            continue
        pri = getcodepri(sys, code[i], opt)
        if pri > pri_h[idx[i]]:
            if index[idx[i]]:
                ex[index[idx[i]] - 1] = 1
            pri_h[idx[i]] = pri
            index[idx[i]] = i + 1
        else:
            ex[i] = 1
    nex = 0
    for i in range(n):
        if ex[i] == 0:
            pass
        elif nex < NEXOBS:
            idx[i] = NFREQ + nex
            nex += 1
        else:
            idx[i] = -1


def save_msm_obs(rtcm, sys, h, r, pr, cp, rr, rrf, cnr, lock, ex, half):
    """
    Save the observation data of an MSM message.

    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :param msm_h_t h: MSM header
    :param list r: satellite ranges (m)
    :param list pr: pseudoranges (m)
    :param list cp: phase ranges (m)
    :param rr: satellite range rates (m/s)
    :type rr: list or None
    :param rrf: fine phase-range rates (m/s)
    :type rrf: list or None
    :param list cnr: carrier-to-noise ratios (dBHz)
    :param list lock: lock times
    :param ex: extended satellite information
    :type ex: list or None
    :param list half: half-cycle ambiguity indicators
    """
    sigtbl = _MSM_SIG.get(sys)
    sig = [""] * 32
    code = [0] * 32
    idx = [0] * 32
    parts = []
    for i in range(h.nsig):
        sig[i] = sigtbl[h.sigs[i] - 1] if sigtbl else ""
        code[i] = obs2code(sig[i])
        idx[i] = code2idx(sys, code[i])
        if code[i] != CODE_NONE:
            parts.append("L%s%s" % (sig[i], "," if i < h.nsig - 1 else ""))
        else:
            parts.append("(%d)%s" % (h.sigs[i], "," if i < h.nsig - 1 else ""))
    if sys in _MSM_TYPEIDX:
        rtcm.msmtype[_MSM_TYPEIDX[sys]] = "".join(parts)

    sigindex(sys, code, h.nsig, rtcm.opt, idx)

    obs = rtcm.obs
    j = 0
    index = 0
    for i in range(h.nsat):
        prn = h.sats[i]
        if sys == SYS_QZS:
            prn += MINPRNQZS - 1
        elif sys == SYS_SBS:
            prn += MINPRNSBS - 1
        sat = satno(sys, prn)
        if sat:
            tt = timediff(obs.data[0].time, rtcm.time)
            if rtcm.obsflag or abs(tt) > 1e-9:
                obs.n = rtcm.obsflag = 0
            index = obsindex(obs, rtcm.time, sat)
        fcn = 0
        if sys == SYS_GLO:
            fcn = -8
            if ex is not None and ex[i] <= 13:
                fcn = ex[i] - 7
                if not rtcm.nav.glo_fcn[prn - 1]:
                    rtcm.nav.glo_fcn[prn - 1] = fcn + 8
            elif sat and rtcm.nav.geph[prn - 1].sat == sat:
                fcn = rtcm.nav.geph[prn - 1].frq
            elif rtcm.nav.glo_fcn[prn - 1] > 0:
                fcn = rtcm.nav.glo_fcn[prn - 1] - 8
        for k in range(h.nsig):
            if not h.cellmask[k + i * h.nsig]:
                continue
            if sat and index >= 0 and idx[k] >= 0:
                d = obs.data[index]
                ik = idx[k]
                freq = 0.0 if fcn < -7 else code2freq(sys, code[k], fcn)
                if r[i] != 0.0 and pr[j] > -1e12:
                    d.P[ik] = r[i] + pr[j]
                if r[i] != 0.0 and cp[j] > -1e12:
                    d.L[ik] = (r[i] + cp[j]) * freq / CLIGHT
                if rr is not None and rrf is not None and rrf[j] > -1e12:
                    d.D[ik] = f32(-(rr[i] + rrf[j]) * freq / CLIGHT)
                d.LLI[ik] = (
                    lossoflock(rtcm, sat, ik, lock[j]) + (2 if half[j] else 0)
                ) & 0xFF
                d.SNR[ik] = f32(cnr[j])
                d.code[ik] = code[k]
            j += 1


def decode_msm_head(rtcm, sys: int):
    """
    Decode the header of an MSM message.

    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :return: (number of cells (-1: error), synchronous GNSS flag, issue of data, header,
        header size (bits))
    :rtype: tuple
    """
    h = msm_h_t()
    if rtcm.obsflag:
        rtcm.obs.n = rtcm.obsflag = 0
    b = rtcm.buff
    i = 24 + 12
    if i + 157 <= rtcm.len * 8:
        staid = getbitu(b, i, 12)
        i += 12
        if sys == SYS_GLO:
            i += 3  # dow
            tod = getbitu(b, i, 27) * 0.001
            i += 27
            adjday_glot(rtcm, tod)
        elif sys == SYS_CMP:
            tow = getbitu(b, i, 30) * 0.001
            i += 30
            tow += 14.0
            adjweek(rtcm, tow)
        else:
            tow = getbitu(b, i, 30) * 0.001
            i += 30
            adjweek(rtcm, tow)
        sync = getbitu(b, i, 1)
        i += 1
        iod = getbitu(b, i, 3)
        i += 3
        h.time_s = getbitu(b, i, 7)
        i += 7
        h.clk_str = getbitu(b, i, 2)
        i += 2
        h.clk_ext = getbitu(b, i, 2)
        i += 2
        h.smooth = getbitu(b, i, 1)
        i += 1
        h.tint_s = getbitu(b, i, 3)
        i += 3
        satmask = getbitu(b, i, 32) << 32 | getbitu(b, i + 32, 32)
        i += 64
        for j in range(1, 65):
            if satmask >> (64 - j) & 1:
                h.sats[h.nsat] = j
                h.nsat += 1
        sigmask = getbitu(b, i, 32)
        i += 32
        for j in range(1, 33):
            if sigmask >> (32 - j) & 1:
                h.sigs[h.nsig] = j
                h.nsig += 1
    else:
        return -1, 0, 0, h, 0
    if not test_staid(rtcm, staid):
        return -1, 0, 0, h, 0
    if h.nsat * h.nsig > 64:
        return -1, 0, 0, h, 0
    if i + h.nsat * h.nsig > rtcm.len * 8:
        return -1, 0, 0, h, 0
    ncell = 0
    for j in range(h.nsat * h.nsig):
        h.cellmask[j] = getbitu(b, i, 1)
        i += 1
        if h.cellmask[j]:
            ncell += 1
    _addmsg(
        rtcm,
        " staid=%4d %s nsat=%2d nsig=%2d iod=%2d ncell=%2d sync=%d"
        % (staid, time2str(rtcm.time, 2), h.nsat, h.nsig, iod, ncell, sync),
    )
    return ncell, sync, iod, h, i


def decode_msm0(rtcm, sys: int) -> int:
    """
    Decode unsupported MSM message.

    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    ncell, sync, _, _, _ = decode_msm_head(rtcm, sys)
    if ncell < 0:
        return -1
    rtcm.obsflag = 0 if sync else 1
    return 0 if sync else 1


def _read_n(b, i, n, bits, signed):
    vals = []
    fn = getbits if signed else getbitu
    for _ in range(n):
        vals.append(fn(b, i, bits))
        i += bits
    return vals, i


def decode_msm4(rtcm, sys: int) -> int:
    """
    Decode MSM 4: full pseudorange and phaserange plus CNR.

    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    ncell, sync, _, h, i = decode_msm_head(rtcm, sys)
    if ncell < 0:
        return -1
    b = rtcm.buff
    if i + h.nsat * 18 + ncell * 48 > rtcm.len * 8:
        rtcm.obsflag = 0 if sync else 1
        return 0 if sync else 1
    r = [0.0] * 64
    pr = [-1e16] * 64
    cp = [-1e16] * 64
    rng, i = _read_n(b, i, h.nsat, 8, False)
    for j in range(h.nsat):
        if rng[j] != 255:
            r[j] = rng[j] * RANGE_MS
    rng_m, i = _read_n(b, i, h.nsat, 10, False)
    for j in range(h.nsat):
        if r[j] != 0.0:
            r[j] += rng_m[j] * P2_10 * RANGE_MS
    prv, i = _read_n(b, i, ncell, 15, True)
    for j in range(ncell):
        if prv[j] != -16384:
            pr[j] = prv[j] * P2_24 * RANGE_MS
    cpv, i = _read_n(b, i, ncell, 22, True)
    for j in range(ncell):
        if cpv[j] != -2097152:
            cp[j] = cpv[j] * P2_29 * RANGE_MS
    lock, i = _read_n(b, i, ncell, 4, False)
    half, i = _read_n(b, i, ncell, 1, False)
    cnrv, i = _read_n(b, i, ncell, 6, False)
    cnr = [c * 1.0 for c in cnrv]
    save_msm_obs(rtcm, sys, h, r, pr, cp, None, None, cnr, lock, None, half)
    rtcm.obsflag = 0 if sync else 1
    return 0 if sync else 1


def decode_msm5(rtcm, sys: int) -> int:
    """
    Decode MSM 5: full pseudorange, phaserange, phaserangerate and CNR.

    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    ncell, sync, _, h, i = decode_msm_head(rtcm, sys)
    if ncell < 0:
        return -1
    b = rtcm.buff
    if i + h.nsat * 36 + ncell * 63 > rtcm.len * 8:
        rtcm.obsflag = 0 if sync else 1
        return 0 if sync else 1
    r = [0.0] * 64
    rr = [0.0] * 64
    pr = [-1e16] * 64
    cp = [-1e16] * 64
    rrf = [-1e16] * 64
    rng, i = _read_n(b, i, h.nsat, 8, False)
    for j in range(h.nsat):
        if rng[j] != 255:
            r[j] = rng[j] * RANGE_MS
    ex, i = _read_n(b, i, h.nsat, 4, False)
    rng_m, i = _read_n(b, i, h.nsat, 10, False)
    for j in range(h.nsat):
        if r[j] != 0.0:
            r[j] += rng_m[j] * P2_10 * RANGE_MS
    rate, i = _read_n(b, i, h.nsat, 14, True)
    for j in range(h.nsat):
        if rate[j] != -8192:
            rr[j] = rate[j] * 1.0
    prv, i = _read_n(b, i, ncell, 15, True)
    for j in range(ncell):
        if prv[j] != -16384:
            pr[j] = prv[j] * P2_24 * RANGE_MS
    cpv, i = _read_n(b, i, ncell, 22, True)
    for j in range(ncell):
        if cpv[j] != -2097152:
            cp[j] = cpv[j] * P2_29 * RANGE_MS
    lock, i = _read_n(b, i, ncell, 4, False)
    half, i = _read_n(b, i, ncell, 1, False)
    cnrv, i = _read_n(b, i, ncell, 6, False)
    cnr = [c * 1.0 for c in cnrv]
    rrv, i = _read_n(b, i, ncell, 15, True)
    for j in range(ncell):
        if rrv[j] != -16384:
            rrf[j] = rrv[j] * 0.0001
    ex += [15] * (64 - len(ex))
    save_msm_obs(rtcm, sys, h, r, pr, cp, rr, rrf, cnr, lock, ex, half)
    rtcm.obsflag = 0 if sync else 1
    return 0 if sync else 1


def decode_msm6(rtcm, sys: int) -> int:
    """
    Decode MSM 6: full pseudorange and phaserange plus CNR (high-res).

    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    ncell, sync, _, h, i = decode_msm_head(rtcm, sys)
    if ncell < 0:
        return -1
    b = rtcm.buff
    if i + h.nsat * 18 + ncell * 65 > rtcm.len * 8:
        rtcm.obsflag = 0 if sync else 1
        return 0 if sync else 1
    r = [0.0] * 64
    pr = [-1e16] * 64
    cp = [-1e16] * 64
    rng, i = _read_n(b, i, h.nsat, 8, False)
    for j in range(h.nsat):
        if rng[j] != 255:
            r[j] = rng[j] * RANGE_MS
    rng_m, i = _read_n(b, i, h.nsat, 10, False)
    for j in range(h.nsat):
        if r[j] != 0.0:
            r[j] += rng_m[j] * P2_10 * RANGE_MS
    prv, i = _read_n(b, i, ncell, 20, True)
    for j in range(ncell):
        if prv[j] != -524288:
            pr[j] = prv[j] * P2_29 * RANGE_MS
    cpv, i = _read_n(b, i, ncell, 24, True)
    for j in range(ncell):
        if cpv[j] != -8388608:
            cp[j] = cpv[j] * P2_31 * RANGE_MS
    lock, i = _read_n(b, i, ncell, 10, False)
    half, i = _read_n(b, i, ncell, 1, False)
    cnrv, i = _read_n(b, i, ncell, 10, False)
    cnr = [c * 0.0625 for c in cnrv]
    save_msm_obs(rtcm, sys, h, r, pr, cp, None, None, cnr, lock, None, half)
    rtcm.obsflag = 0 if sync else 1
    return 0 if sync else 1


def decode_msm7(rtcm, sys: int) -> int:
    """
    Decode MSM 7: full pseudorange, phaserange, phaserangerate and CNR (h-res).

    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    ncell, sync, _, h, i = decode_msm_head(rtcm, sys)
    if ncell < 0:
        return -1
    b = rtcm.buff
    if i + h.nsat * 36 + ncell * 80 > rtcm.len * 8:
        rtcm.obsflag = 0 if sync else 1
        return 0 if sync else 1
    inv = "-INVPRR" in rtcm.opt
    r = [0.0] * 64
    rr = [0.0] * 64
    pr = [-1e16] * 64
    cp = [-1e16] * 64
    rrf = [-1e16] * 64
    rng, i = _read_n(b, i, h.nsat, 8, False)
    for j in range(h.nsat):
        if rng[j] != 255:
            r[j] = rng[j] * RANGE_MS
    ex, i = _read_n(b, i, h.nsat, 4, False)
    rng_m, i = _read_n(b, i, h.nsat, 10, False)
    for j in range(h.nsat):
        if r[j] != 0.0:
            r[j] += rng_m[j] * P2_10 * RANGE_MS
    rate, i = _read_n(b, i, h.nsat, 14, True)
    for j in range(h.nsat):
        if rate[j] != -8192:
            rr[j] = rate[j] * 1.0
            if inv:
                rr[j] = -rr[j]
    prv, i = _read_n(b, i, ncell, 20, True)
    for j in range(ncell):
        if prv[j] != -524288:
            pr[j] = prv[j] * P2_29 * RANGE_MS
    cpv, i = _read_n(b, i, ncell, 24, True)
    for j in range(ncell):
        if cpv[j] != -8388608:
            cp[j] = cpv[j] * P2_31 * RANGE_MS
    lock, i = _read_n(b, i, ncell, 10, False)
    half, i = _read_n(b, i, ncell, 1, False)
    cnrv, i = _read_n(b, i, ncell, 10, False)
    cnr = [c * 0.0625 for c in cnrv]
    rrv, i = _read_n(b, i, ncell, 15, True)
    for j in range(ncell):
        if rrv[j] != -16384:
            rrf[j] = rrv[j] * 0.0001
            if inv:
                rrf[j] = -rrf[j]
    ex += [15] * (64 - len(ex))
    save_msm_obs(rtcm, sys, h, r, pr, cp, rr, rrf, cnr, lock, ex, half)
    rtcm.obsflag = 0 if sync else 1
    return 0 if sync else 1


def decode_type1230(rtcm) -> int:
    """
    Decode type 1230: GLONASS L1 and L2 code-phase biases.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    b = rtcm.buff
    i = 24 + 12
    if i + 20 >= rtcm.len * 8:
        return -1
    staid = getbitu(b, i, 12)
    i += 12
    align = getbitu(b, i, 1)
    i += 1 + 3
    mask = getbitu(b, i, 4)
    i += 4
    _addmsg(rtcm, " staid=%4d align=%d mask=0x%X" % (staid, align, mask))
    if not test_staid(rtcm, staid):
        return -1
    rtcm.sta.glo_cp_align = align
    for j in range(4):
        rtcm.sta.glo_cp_bias[j] = 0.0
    j = 0
    while j < 4 and i + 16 <= rtcm.len * 8:
        if mask & (1 << (3 - j)):
            bias = getbits(b, i, 16)
            i += 16
            if bias != -32768:
                rtcm.sta.glo_cp_bias[j] = bias * 0.02
        j += 1
    return 5


def decode_type4073(rtcm) -> int:
    """
    Decode type 4073: proprietary message Mitsubishi Electric.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    subtype = getbitu(rtcm.buff, 24 + 12, 4)
    _addmsg(rtcm, " subtype=%d" % subtype)
    return 0


# SSR -------------------------------------------------------------------------
ssr_sig_gps = [
    CODE_L1C,
    CODE_L1P,
    CODE_L1W,
    CODE_L1S,
    CODE_L1L,
    CODE_L2C,
    CODE_L2D,
    CODE_L2S,
    CODE_L2L,
    CODE_L2X,
    CODE_L2P,
    CODE_L2W,
    CODE_L2Y,
    CODE_L2M,
    CODE_L5I,
    CODE_L5Q,
    CODE_L5X,
    CODE_L1S,
    CODE_L1L,
    CODE_L1X,
] + [0] * 12
ssr_sig_glo = [
    CODE_L1C,
    CODE_L1P,
    CODE_L2C,
    CODE_L2P,
    CODE_L4A,
    CODE_L4B,
    CODE_L4X,
    CODE_L6A,
    CODE_L6B,
    CODE_L6X,
    CODE_L3I,
    CODE_L3Q,
    CODE_L3X,
] + [0] * 19
ssr_sig_gal = [
    CODE_L1A,
    CODE_L1B,
    CODE_L1C,
    CODE_L1X,
    CODE_L1Z,
    CODE_L5I,
    CODE_L5Q,
    CODE_L5X,
    CODE_L7I,
    CODE_L7Q,
    CODE_L7X,
    CODE_L8I,
    CODE_L8Q,
    CODE_L8X,
    CODE_L6A,
    CODE_L6B,
    CODE_L6C,
    CODE_L6X,
    CODE_L6Z,
] + [0] * 13
ssr_sig_qzs = [
    CODE_L1C,
    CODE_L1S,
    CODE_L1L,
    CODE_L2S,
    CODE_L2L,
    CODE_L2X,
    CODE_L5I,
    CODE_L5Q,
    CODE_L5X,
    CODE_L6S,
    CODE_L6L,
    CODE_L6X,
    CODE_L1X,
    CODE_L1Z,
    CODE_L5D,
    CODE_L5P,
    CODE_L5Z,
    CODE_L6E,
    CODE_L6Z,
] + [0] * 13
ssr_sig_bds = [
    CODE_L2I,
    CODE_L2Q,
    CODE_L2X,
    CODE_L6I,
    CODE_L6Q,
    CODE_L6X,
    CODE_L7I,
    CODE_L7Q,
    CODE_L7X,
    CODE_L1D,
    CODE_L1P,
    CODE_L1X,
    CODE_L5D,
    CODE_L5P,
    CODE_L5X,
    CODE_L1A,
    0,
    0,
    CODE_L6A,
] + [0] * 13
ssr_sig_sbs = [CODE_L1C, CODE_L5I, CODE_L5Q] + [0] * 29
ssr_igs_sig_gps = [
    CODE_L1C,
    CODE_L1P,
    CODE_L1W,
    CODE_L1S,
    CODE_L1L,
    CODE_L2C,
    CODE_L2D,
    CODE_L2S,
    CODE_L2L,
    0,
    CODE_L2P,
    CODE_L2W,
    0,
    0,
    CODE_L5I,
    CODE_L5Q,
] + [0] * 16
ssr_igs_sig_glo = [
    CODE_L1C,
    CODE_L1P,
    CODE_L2C,
    CODE_L2P,
    CODE_L4A,
    CODE_L4B,
    CODE_L6A,
    CODE_L6B,
    CODE_L3I,
    CODE_L3Q,
] + [0] * 22
ssr_igs_sig_gal = [
    CODE_L1A,
    CODE_L1B,
    CODE_L1C,
    0,
    0,
    CODE_L5I,
    CODE_L5Q,
    0,
    CODE_L7I,
    CODE_L7Q,
    0,
    0,
    0,
    0,
    CODE_L6A,
    CODE_L6B,
    CODE_L6C,
] + [0] * 15
ssr_igs_sig_qzs = [
    CODE_L1C,
    CODE_L1S,
    CODE_L1L,
    CODE_L2S,
    CODE_L2L,
    0,
    CODE_L5I,
    CODE_L5Q,
    0,
    CODE_L6S,
    CODE_L6L,
    0,
    0,
    0,
    0,
    0,
    0,
    CODE_L6E,
] + [0] * 14
ssr_igs_sig_bds = [
    CODE_L2I,
    CODE_L2Q,
    0,
    CODE_L6I,
    CODE_L6Q,
    0,
    CODE_L7I,
    CODE_L7Q,
    0,
    CODE_L1D,
    CODE_L1P,
    0,
    CODE_L5D,
    CODE_L5P,
    0,
    CODE_L1A,
    0,
    0,
    CODE_L6A,
] + [0] * 13
ssr_igs_sig_sbs = [CODE_L1C, CODE_L5I, CODE_L5Q] + [0] * 29

ssrudint = [1, 2, 5, 10, 15, 30, 60, 120, 240, 300, 600, 900, 1800, 3600, 7200, 10800]

_SSR_NP = {
    SYS_GPS: (6, 0),
    SYS_GLO: (5, 0),
    SYS_GAL: (6, 0),
    SYS_QZS: (4, 192),
    SYS_CMP: (6, 0),
    SYS_SBS: (6, 120),
}
_SSR_NIJ = {
    SYS_GPS: (8, 0),
    SYS_GLO: (8, 0),
    SYS_GAL: (10, 0),
    SYS_QZS: (8, 0),
    SYS_CMP: (10, 8),
    SYS_SBS: (9, 24),
}
_SSR_SIGS = {
    SYS_GPS: ssr_sig_gps,
    SYS_GLO: ssr_sig_glo,
    SYS_GAL: ssr_sig_gal,
    SYS_QZS: ssr_sig_qzs,
    SYS_CMP: ssr_sig_bds,
    SYS_SBS: ssr_sig_sbs,
}
_SSR_IGS_SIGS = {
    SYS_GPS: ssr_igs_sig_gps,
    SYS_GLO: ssr_igs_sig_glo,
    SYS_GAL: ssr_igs_sig_gal,
    SYS_QZS: ssr_igs_sig_qzs,
    SYS_CMP: ssr_igs_sig_bds,
    SYS_SBS: ssr_igs_sig_sbs,
}


def decode_ssr_epoch(rtcm, sys: int, subtype: int) -> int:
    """
    Decode the epoch time of an SSR message.

    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :param int subtype: message subtype (IGS SSR 4076, 0: none)
    :return: bit position after the epoch time
    :rtype: int
    """
    i = 24 + 12
    if subtype == 0:  # RTCM SSR
        if sys == SYS_GLO:
            tod = getbitu(rtcm.buff, i, 17)
            i += 17
            adjday_glot(rtcm, tod)
        else:
            tow = getbitu(rtcm.buff, i, 20)
            i += 20
            adjweek(rtcm, tow)
    else:  # IGS SSR
        i += 3 + 8
        tow = getbitu(rtcm.buff, i, 20)
        i += 20
        adjweek(rtcm, tow)
    return i


def _ssr_head(rtcm, sys, subtype, kind):
    """
    decode SSR header. kind: 1 (SSR 1,4), 2 (SSR 2,3,5,6), 7 (SSR 7).
    returns (nsat, sync, iod, udint, refd, hsize) or None on length error
    """
    i = 24 + 12
    extra = {1: 1, 2: 0, 7: 2}[kind]
    if subtype == 0:
        ns = 4 if sys == SYS_QZS else 6
        if i + ((52 + extra) if sys == SYS_GLO else (49 + extra + ns)) > rtcm.len * 8:
            return None
    else:
        ns = 6
        if i + 3 + 8 + 49 + extra + ns > rtcm.len * 8:
            return None
    b = rtcm.buff
    refd = 0
    i = decode_ssr_epoch(rtcm, sys, subtype)
    udi = getbitu(b, i, 4)
    i += 4
    sync = getbitu(b, i, 1)
    i += 1
    if kind == 1 and subtype == 0:
        refd = getbitu(b, i, 1)
        i += 1  # satellite ref datum
    iod = getbitu(b, i, 4)
    i += 4  # IOD SSR
    provid = getbitu(b, i, 16)
    i += 16  # provider ID
    solid = getbitu(b, i, 4)
    i += 4  # solution ID
    if kind == 1 and subtype > 0:
        refd = getbitu(b, i, 1)
        i += 1  # global/regional CRS indicator
    if kind == 7:
        i += 2  # dispersive bias consistency ind, MW consistency indicator
    nsat = getbitu(b, i, ns)
    i += ns
    udint = ssrudint[udi]
    tstr = time2str(rtcm.time, 2)
    trace(
        4,
        "decode_ssr%d_head: time=%s sys=%d subtype=%d nsat=%d sync=%d "
        "iod=%d provid=%d solid=%d\n"
        % (kind, tstr, sys, subtype, nsat, sync, iod, provid, solid),
    )
    _addmsg(rtcm, " %s nsat=%2d iod=%2d udi=%2d sync=%d" % (tstr, nsat, iod, udi, sync))
    return nsat, sync, iod, udint, refd, i


def _ssr_np(sys, subtype):
    if sys not in _SSR_NP:
        return None
    np_, offp = _SSR_NP[sys]
    if subtype > 0:
        np_ = 6
        if sys == SYS_SBS:
            offp = 119
    return np_, offp


def _ssr_sigs(sys, subtype):
    if subtype > 0:
        if sys not in _SSR_IGS_SIGS:
            return None
        return 6, {SYS_QZS: 192, SYS_SBS: 119}.get(sys, 0), _SSR_IGS_SIGS[sys]
    if sys not in _SSR_SIGS:
        return None
    return _SSR_NP[sys][0], _SSR_NP[sys][1], _SSR_SIGS[sys]


def _ssr_lenerr(rtcm, type_, subtype):
    trace(2, "rtcm3 %d/%d length error: len=%d\n" % (type_, subtype, rtcm.len))
    return -1


def _ssr_orbclk(rtcm, sys, subtype, clk):
    """decode SSR 1 (orbit) / SSR 4 (orbit and clock)"""
    b = rtcm.buff
    type_ = getbitu(b, 24, 12)
    h = _ssr_head(rtcm, sys, subtype, 1)
    if h is None:
        return _ssr_lenerr(rtcm, type_, subtype)
    nsat, sync, iod, udint, refd, i = h
    r = _ssr_np(sys, subtype)
    if r is None:
        return 0 if sync else 10
    np_, offp = r
    ni, nj = _SSR_NIJ[sys]
    if subtype > 0:
        ni, nj = 8, 0
    nbit = 191 if clk else 121
    j = 0
    while j < nsat and i + nbit + np_ + ni + nj <= rtcm.len * 8:
        j += 1
        prn = getbitu(b, i, np_) + offp
        i += np_
        iode = getbitu(b, i, ni)
        i += ni
        iodcrc = getbitu(b, i, nj)
        i += nj
        deph = [
            getbits(b, i, 22) * 1e-4,
            getbits(b, i + 22, 20) * 4e-4,
            getbits(b, i + 42, 20) * 4e-4,
        ]
        i += 62
        ddeph = [
            getbits(b, i, 21) * 1e-6,
            getbits(b, i + 21, 19) * 4e-6,
            getbits(b, i + 40, 19) * 4e-6,
        ]
        i += 59
        if clk:
            dclk = [
                getbits(b, i, 22) * 1e-4,
                getbits(b, i + 22, 21) * 1e-6,
                getbits(b, i + 43, 27) * 2e-8,
            ]
            i += 70
        sat = satno(sys, prn)
        if not sat:
            trace(
                2,
                "rtcm3 %d/%d satellite number error: prn=%d\n" % (type_, subtype, prn),
            )
            continue
        ssr = rtcm.ssr[sat - 1]
        ssr.t0[0] = rtcm.time
        ssr.udi[0] = udint
        ssr.iod[0] = iod
        if clk:
            ssr.t0[1] = rtcm.time
            ssr.udi[1] = udint
            ssr.iod[1] = iod
        if sys == SYS_CMP and subtype == 0:
            iode = iodcrc  # BDS per-satellite SSR IOD
        ssr.iode = iode  # SBAS/BDS: toe/t0 modulo
        ssr.iodcrc = iodcrc  # SBAS/BDS: IOD CRC
        ssr.refd = refd
        ssr.deph = deph
        ssr.ddeph = ddeph
        if clk:
            ssr.dclk = dclk
        ssr.update = 1
    return 0 if sync else 10


def decode_ssr1(rtcm, sys, subtype):
    """
    Decode SSR 1: orbit corrections.

    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :param int subtype: message subtype (IGS SSR 4076, 0: none)
    :return: status (-1: error message, 0: no message, 10: SSR message)
    :rtype: int
    """
    return _ssr_orbclk(rtcm, sys, subtype, False)


def decode_ssr4(rtcm, sys, subtype):
    """
    Decode SSR 4: combined orbit and clock corrections.

    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :param int subtype: message subtype (IGS SSR 4076, 0: none)
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    return _ssr_orbclk(rtcm, sys, subtype, True)


def decode_ssr2(rtcm, sys, subtype):
    """
    Decode SSR 2: clock corrections.

    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :param int subtype: message subtype (IGS SSR 4076, 0: none)
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    b = rtcm.buff
    type_ = getbitu(b, 24, 12)
    h = _ssr_head(rtcm, sys, subtype, 2)
    if h is None:
        return _ssr_lenerr(rtcm, type_, subtype)
    nsat, sync, iod, udint, _, i = h
    r = _ssr_np(sys, subtype)
    if r is None:
        return 0 if sync else 10
    np_, offp = r
    j = 0
    while j < nsat and i + 70 + np_ <= rtcm.len * 8:
        j += 1
        prn = getbitu(b, i, np_) + offp
        i += np_
        dclk = [
            getbits(b, i, 22) * 1e-4,
            getbits(b, i + 22, 21) * 1e-6,
            getbits(b, i + 43, 27) * 2e-8,
        ]
        i += 70
        sat = satno(sys, prn)
        if not sat:
            trace(
                2,
                "rtcm3 %d/%d satellite number error: prn=%d\n" % (type_, subtype, prn),
            )
            continue
        ssr = rtcm.ssr[sat - 1]
        ssr.t0[1] = rtcm.time
        ssr.udi[1] = udint
        ssr.iod[1] = iod
        ssr.dclk = dclk
        ssr.update = 1
    return 0 if sync else 10


def decode_ssr3(rtcm, sys, subtype):
    """
    Decode SSR 3: satellite code biases.

    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :param int subtype: message subtype (IGS SSR 4076, 0: none)
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    b = rtcm.buff
    type_ = getbitu(b, 24, 12)
    h = _ssr_head(rtcm, sys, subtype, 2)
    if h is None:
        return _ssr_lenerr(rtcm, type_, subtype)
    nsat, sync, iod, udint, _, i = h
    r = _ssr_sigs(sys, subtype)
    if r is None:
        return 0 if sync else 10
    np_, offp, sigs = r
    j = 0
    while j < nsat and i + 5 + np_ <= rtcm.len * 8:
        j += 1
        prn = getbitu(b, i, np_) + offp
        i += np_
        nbias = getbitu(b, i, 5)
        i += 5
        cbias = [0.0] * MAXCODE
        k = 0
        while k < nbias and i + 19 <= rtcm.len * 8:
            k += 1
            mode = getbitu(b, i, 5)
            i += 5
            bias = getbits(b, i, 14) * 0.01
            i += 14
            if sigs[mode]:
                cbias[sigs[mode] - 1] = bias
            else:
                trace(
                    2,
                    "rtcm3 %d/%d not supported mode: mode=%d\n"
                    % (type_, subtype, mode),
                )
        sat = satno(sys, prn)
        if not sat:
            trace(
                2,
                "rtcm3 %d/%d satellite number error: prn=%d\n" % (type_, subtype, prn),
            )
            continue
        ssr = rtcm.ssr[sat - 1]
        ssr.t0[4] = rtcm.time
        ssr.udi[4] = udint
        ssr.iod[4] = iod
        ssr.cbias = [f32(x) for x in cbias]
        ssr.update = 1
    return 0 if sync else 10


def _ssr_simple(rtcm, sys, subtype, k, nbit):
    """decode SSR 5 (URA, k=3) / SSR 6 (high rate clock, k=2)"""
    b = rtcm.buff
    type_ = getbitu(b, 24, 12)
    h = _ssr_head(rtcm, sys, subtype, 2)
    if h is None:
        return _ssr_lenerr(rtcm, type_, subtype)
    nsat, sync, iod, udint, _, i = h
    r = _ssr_np(sys, subtype)
    if r is None:
        return 0 if sync else 10
    np_, offp = r
    j = 0
    while j < nsat and i + nbit + np_ <= rtcm.len * 8:
        j += 1
        prn = getbitu(b, i, np_) + offp
        i += np_
        if k == 3:
            val = getbitu(b, i, 6)
            i += 6
        else:
            val = getbits(b, i, 22) * 1e-4
            i += 22
        sat = satno(sys, prn)
        if not sat:
            trace(
                2,
                "rtcm3 %d/%d satellite number error: prn=%d\n" % (type_, subtype, prn),
            )
            continue
        ssr = rtcm.ssr[sat - 1]
        ssr.t0[k] = rtcm.time
        ssr.udi[k] = udint
        ssr.iod[k] = iod
        if k == 3:
            ssr.ura = val
        else:
            ssr.hrclk = val
        ssr.update = 1
    return 0 if sync else 10


def decode_ssr5(rtcm, sys, subtype):
    """
    Decode SSR 5: URA.

    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :param int subtype: message subtype (IGS SSR 4076, 0: none)
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    return _ssr_simple(rtcm, sys, subtype, 3, 6)


def decode_ssr6(rtcm, sys, subtype):
    """
    Decode SSR 6: high rate clock correction.

    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :param int subtype: message subtype (IGS SSR 4076, 0: none)
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    return _ssr_simple(rtcm, sys, subtype, 2, 22)


def decode_ssr7(rtcm, sys, subtype):
    """
    Decode SSR 7: phase bias.

    :param rtcm_t rtcm: RTCM control struct
    :param int sys: satellite system (``SYS_???``)
    :param int subtype: message subtype (IGS SSR 4076, 0: none)
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    b = rtcm.buff
    type_ = getbitu(b, 24, 12)
    h = _ssr_head(rtcm, sys, subtype, 7)
    if h is None:
        return _ssr_lenerr(rtcm, type_, subtype)
    nsat, sync, iod, udint, _, i = h
    r = _ssr_sigs(sys, subtype)
    if r is None:
        return 0 if sync else 10
    np_, offp, sigs = r
    j = 0
    while j < nsat and i + 5 + 17 + np_ <= rtcm.len * 8:
        j += 1
        prn = getbitu(b, i, np_) + offp
        i += np_
        nbias = getbitu(b, i, 5)
        i += 5
        yaw_ang = getbitu(b, i, 9)
        i += 9
        yaw_rate = getbits(b, i, 8)
        i += 8
        pbias = [0.0] * MAXCODE
        k = 0
        while k < nbias and i + (49 if subtype == 0 else 32) <= rtcm.len * 8:
            k += 1
            mode = getbitu(b, i, 5)
            i += 5
            i += 1 + 2 + 4  # integer, WL integer indicators, discont counter
            bias = getbits(b, i, 20)
            i += 20  # phase bias (m)
            if sigs[mode]:
                pbias[sigs[mode] - 1] = bias * 0.0001
            else:
                trace(
                    2,
                    "rtcm3 %d/%d not supported mode: mode=%d\n"
                    % (type_, subtype, mode),
                )
        sat = satno(sys, prn)
        if not sat:
            trace(
                2,
                "rtcm3 %d/%d satellite number error: prn=%d\n" % (type_, subtype, prn),
            )
            continue
        ssr = rtcm.ssr[sat - 1]
        ssr.t0[5] = rtcm.time
        ssr.udi[5] = udint
        ssr.iod[5] = iod
        ssr.yaw_ang = yaw_ang / 256.0 * 180.0  # (deg)
        ssr.yaw_rate = yaw_rate / 8192.0 * 180.0  # (deg/s)
        ssr.pbias = pbias
    return 20


def decode_ssr8(rtcm, subtype):
    """
    Decode SSR 8: VTEC ionosphere.

    :param rtcm_t rtcm: RTCM control struct
    :param int subtype: message subtype (IGS SSR 4076, 0: none)
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    b = rtcm.buff
    # validate the whole message before changing the decoder time or model
    nbit = rtcm.len * 8
    i = 24 + 12 + (11 if subtype else 0)
    if i + 60 > nbit or getbitu(b, i, 20) >= 604800:
        return -1
    nlay = getbitu(b, i + 58, 2) + 1
    i += 60
    for _ in range(nlay):
        if i + 16 > nbit:
            return -1
        nmax = getbitu(b, i + 8, 4) + 1
        mmax = getbitu(b, i + 12, 4) + 1
        i += 16
        if mmax > nmax:
            return -1
        # total cosine and sine coefficients for orders 0..mmax
        ncoef = (2 * mmax + 1) * (nmax + 1) - mmax * (mmax + 1)
        if i + 16 * ncoef > nbit:
            return -1
        # IGS SSR v1.00 IDF039/IDF040: -163.84 TECU is unavailable/out of range
        for _ in range(ncoef):
            if getbits(b, i, 16) == -32768:
                return -1
            i += 16
    i = decode_ssr_epoch(rtcm, SYS_GPS, subtype)
    udi = getbitu(b, i, 4)
    i += 4
    udint = ssrudint[udi]
    sync = getbitu(b, i, 1)
    i += 1
    iod = getbitu(b, i, 4)
    i += 4
    i += 16 + 4  # provider ID, solution ID
    qi = getbitu(b, i, 9)
    i += 9  # quality indicator
    nlay = getbitu(b, i, 2) + 1
    i += 2  # number of layers (1-4)
    if rtcm.outtype:
        _addmsg(
            rtcm,
            " %s nsat=   iod=%2d udi=%2d sync=%d"
            % (time2str(rtcm.time, 2), iod, udi, sync),
        )
    v = rtcm.nav.vtec
    # clear once so decoding a later layer retains earlier coefficients
    v.cosC = [[[0.0] * 17 for _ in range(17)] for _ in range(4)]
    v.sinC = [[[0.0] * 17 for _ in range(17)] for _ in range(4)]
    for j in range(nlay):
        hgt = getbitu(b, i, 8) * 10
        i += 8  # height (km)
        nmax = getbitu(b, i, 4) + 1
        i += 4  # degree
        mmax = getbitu(b, i, 4) + 1
        i += 4  # order
        v.hgt[j] = float(hgt)
        v.nmax[j] = nmax
        v.mmax[j] = mmax
        for k in range(mmax + 1):
            for l in range(k, nmax + 1):
                v.cosC[j][l][k] = getbits(b, i, 16) / 200.0
                i += 16
        for k in range(1, mmax + 1):
            for l in range(k, nmax + 1):
                v.sinC[j][l][k] = getbits(b, i, 16) / 200.0
                i += 16
    v.udint = udint
    v.iod = iod
    v.nlay = nlay
    v.qi = qi * 0.05  # TECU
    trace(3, "ssr8 vtec: nlay=%d\n" % nlay)
    return 10


_SSR_DEC = {
    1: decode_ssr1,
    2: decode_ssr2,
    3: decode_ssr3,
    4: decode_ssr4,
    5: decode_ssr5,
    6: decode_ssr6,
    7: decode_ssr7,
}
_IGS_SUB = {1: 1, 2: 2, 3: 4, 4: 6, 5: 3, 6: 7, 7: 5}
_IGS_SYS = {
    20: SYS_GPS,
    40: SYS_GLO,
    60: SYS_GAL,
    80: SYS_QZS,
    100: SYS_CMP,
    120: SYS_SBS,
}


def decode_type4076(rtcm) -> int:
    """
    Decode type 4076: proprietary message IGS.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 10: SSR message)
    :rtype: int
    """
    i = 24 + 12
    if i + 3 + 8 >= rtcm.len * 8:
        trace(2, "rtcm3 4076: length error len=%d\n" % rtcm.len)
        return -1
    ver = getbitu(rtcm.buff, i, 3)
    i += 3
    subtype = getbitu(rtcm.buff, i, 8)
    _addmsg(rtcm, " ver=%d subtype=%3d" % (ver, subtype))
    k = subtype % 20
    sys = _IGS_SYS.get(subtype - k) if k else None
    if sys is not None and k in _IGS_SUB:
        return _SSR_DEC[_IGS_SUB[k]](rtcm, sys, subtype)
    if subtype == 201:
        return decode_ssr8(rtcm, subtype) if ver == 1 else -1
    trace(2, "rtcm3 4076: unsupported message subtype=%d\n" % subtype)
    return 0


def _zero(_rtcm) -> int:
    return 0


_DECODERS = {
    1001: decode_type1001,
    1002: decode_type1002,
    1003: decode_type1003,
    1004: decode_type1004,
    1005: decode_type1005,
    1006: decode_type1006,
    1007: decode_type1007,
    1008: decode_type1008,
    1009: decode_type1009,
    1010: decode_type1010,
    1011: decode_type1011,
    1012: decode_type1012,
    1013: decode_type1013,
    1019: decode_type1019,
    1020: decode_type1020,
    1029: decode_type1029,
    1033: decode_type1033,
    1041: decode_type1041,
    1044: decode_type1044,
    1045: decode_type1045,
    1046: decode_type1046,
    63: decode_type1042,
    1042: decode_type1042,
    1230: decode_type1230,
    4073: decode_type4073,
    4076: decode_type4076,
}
for _t in (
    1021,
    1022,
    1023,
    1024,
    1025,
    1026,
    1027,
    1030,
    1031,
    1032,
    1034,
    1035,
    1037,
    1038,
    1039,
):
    _DECODERS[_t] = _zero
_SSR_TYPES = {}
for _k in range(6):
    _SSR_TYPES[1057 + _k] = (SYS_GPS, _k + 1)
    _SSR_TYPES[1063 + _k] = (SYS_GLO, _k + 1)
    for _sys, _base in (
        (SYS_GAL, 1240),
        (SYS_QZS, 1246),
        (SYS_SBS, 1252),
        (SYS_CMP, 1258),
    ):
        _SSR_TYPES[_base + _k] = (_sys, _k + 1)
for _k, _sys in enumerate((SYS_GPS, SYS_GLO, SYS_GAL, SYS_QZS, SYS_SBS, SYS_CMP)):
    _SSR_TYPES[1265 + _k] = (_sys, 7)
_SSR_TYPES[1264] = (SYS_NONE, 8)
_MSMSYS = {
    107: SYS_GPS,
    108: SYS_GLO,
    109: SYS_GAL,
    110: SYS_SBS,
    111: SYS_QZS,
    112: SYS_CMP,
    113: SYS_IRN,
}
_MSMFN = {
    1: decode_msm0,
    2: decode_msm0,
    3: decode_msm0,
    4: decode_msm4,
    5: decode_msm5,
    6: decode_msm6,
    7: decode_msm7,
}


def decode_rtcm3(rtcm) -> int:
    """
    Decode RTCM ver.3 message.

    :param rtcm_t rtcm: RTCM control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station parameters, 7: DGPS corrections, 9: special message, 10:
        SSR message)
    :rtype: int
    """
    mtype = getbitu(rtcm.buff, 24, 12)
    if rtcm.outtype:
        rtcm.msgtype = "RTCM %4d (%4d):" % (mtype, rtcm.len)
    if "-RT_INP" in rtcm.opt:
        tow, week = time2gpst(utc2gpst(timeget()))
        rtcm.time = gpst2time(week, math.floor(tow))
    fn = _DECODERS.get(mtype)
    if fn is not None:
        ret = fn(rtcm)
    elif 1071 <= mtype <= 1137 and mtype // 10 in _MSMSYS and mtype % 10 in _MSMFN:
        ret = _MSMFN[mtype % 10](rtcm, _MSMSYS[mtype // 10])
    elif mtype in _SSR_TYPES:
        sys, k = _SSR_TYPES[mtype]
        ret = decode_ssr8(rtcm, 0) if k == 8 else _SSR_DEC[k](rtcm, sys, 0)
    else:
        ret = 0
    if ret >= 0:
        if 1001 <= mtype <= 1299:
            rtcm.nmsg3[mtype - 1000] += 1
        elif 4070 <= mtype <= 4099:
            rtcm.nmsg3[mtype - 3770] += 1
        else:
            rtcm.nmsg3[0] += 1
    return ret
