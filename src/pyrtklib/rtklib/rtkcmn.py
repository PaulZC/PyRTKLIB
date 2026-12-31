"""
rtkcmn.py

Python port of rtkcmn.c (rtklibexplorer RTKLIB 2.5.1): RTKLIB common
functions - satellite/system/code utilities, bit fields, CRC, matrix
routines (non-LAPACK path), time conversions, coordinate transforms and
atmospheric models.

Numerical routines intentionally follow the C operation order so that
results are reproduced bit-for-bit where the platform's libm agrees.

Copyright (C) 2007-2020 T.Takasu, rtklibexplorer contributors (BSD-2-Clause).
Python port for PyRTKLIB.
"""

import functools
import glob
import gzip
import math
import os
import re
import shutil
import struct
import subprocess  # nosec B404
import tarfile
import time as _time
import zipfile
from datetime import datetime, timezone

import numpy as np

from pyrtklib.rtklib.rtklib_h import *  # pylint: disable=wildcard-import,unused-wildcard-import

MAX_VAR_EPH = 300.0 * 300.0
POLYCRC24Q = 0x1864CFB

gpst0 = (1980, 1, 6, 0, 0, 0)
gst0 = (1999, 8, 22, 0, 0, 0)
bdt0 = (2006, 1, 1, 0, 0, 0)

leaps = [
    (2017, 1, 1, 0, 0, 0, -18),
    (2015, 7, 1, 0, 0, 0, -17),
    (2012, 7, 1, 0, 0, 0, -16),
    (2009, 1, 1, 0, 0, 0, -15),
    (2006, 1, 1, 0, 0, 0, -14),
    (1999, 1, 1, 0, 0, 0, -13),
    (1997, 7, 1, 0, 0, 0, -12),
    (1996, 1, 1, 0, 0, 0, -11),
    (1994, 7, 1, 0, 0, 0, -10),
    (1993, 7, 1, 0, 0, 0, -9),
    (1992, 7, 1, 0, 0, 0, -8),
    (1991, 1, 1, 0, 0, 0, -7),
    (1990, 1, 1, 0, 0, 0, -6),
    (1988, 1, 1, 0, 0, 0, -5),
    (1985, 7, 1, 0, 0, 0, -4),
    (1983, 7, 1, 0, 0, 0, -3),
    (1982, 7, 1, 0, 0, 0, -2),
    (1981, 7, 1, 0, 0, 0, -1),
]

chisqr = [
    10.8,
    13.8,
    16.3,
    18.5,
    20.5,
    22.5,
    24.3,
    26.1,
    27.9,
    29.6,
    31.3,
    32.9,
    34.5,
    36.1,
    37.7,
    39.3,
    40.8,
    42.3,
    43.8,
    45.3,
    46.8,
    48.3,
    49.7,
    51.2,
    52.6,
    54.1,
    55.5,
    56.9,
    58.3,
    59.7,
    61.1,
    62.5,
    63.9,
    65.2,
    66.6,
    68.0,
    69.3,
    70.7,
    72.1,
    73.4,
    74.7,
    76.0,
    77.3,
    78.6,
    80.0,
    81.3,
    82.6,
    84.0,
    85.4,
    86.7,
    88.0,
    89.3,
    90.6,
    91.9,
    93.3,
    94.7,
    96.0,
    97.4,
    98.7,
    100,
    101,
    102,
    103,
    104,
    105,
    107,
    108,
    109,
    110,
    112,
    113,
    114,
    115,
    116,
    118,
    119,
    120,
    122,
    123,
    125,
    126,
    127,
    128,
    129,
    131,
    132,
    133,
    134,
    135,
    137,
    138,
    139,
    140,
    142,
    143,
    144,
    145,
    147,
    148,
    149,
]

formatstrs = [
    "RTCM 2",
    "RTCM 3",
    "NovAtel OEM7",
    "------",
    "u-blox UBX",
    "Swift Navigation SBP",
    "Hemisphere",
    "SkyTraq",
    "Javad GREIS",
    "NVS BINR",
    "BINEX",
    "Trimble RT17",
    "Septentrio SBF",
    "------",
    "Unicore",
    "RINEX",
    "SP3",
    "RINEX CLK",
    "SBAS",
    "NMEA 0183",
]

obscodes = [
    "",
    "1C",
    "1P",
    "1W",
    "1Y",
    "1M",
    "1N",
    "1S",
    "1L",
    "1E",
    "1A",
    "1B",
    "1X",
    "1Z",
    "2C",
    "2D",
    "2S",
    "2L",
    "2X",
    "2P",
    "2W",
    "2Y",
    "2M",
    "2N",
    "5I",
    "5Q",
    "5X",
    "7I",
    "7Q",
    "7X",
    "6A",
    "6B",
    "6C",
    "6X",
    "6Z",
    "6S",
    "6L",
    "8I",
    "8Q",
    "8X",
    "2I",
    "2Q",
    "6I",
    "6Q",
    "3I",
    "3Q",
    "3X",
    "1I",
    "1Q",
    "5A",
    "5B",
    "5C",
    "9A",
    "9B",
    "9C",
    "9X",
    "1D",
    "5D",
    "5P",
    "5Z",
    "6E",
    "7D",
    "7P",
    "7Z",
    "8D",
    "8P",
    "4A",
    "4B",
    "4X",
    "6D",
    "6P",
]
_obs2code = {s: i for i, s in enumerate(obscodes) if i > 0}

codepris = [
    ["CPYWMNSLX", "CPYWMNDLSX", "IQX", "", "", ""],  # GPS
    ["CPABX", "CPABX", "IQX", "", "", ""],  # GLO
    ["CABXZ", "XIQ", "XIQ", "ABCXZ", "IQX", ""],  # GAL
    ["CLSXZBE", "LSX", "IQXDPZ", "LSXEZ", "", ""],  # QZS
    ["C", "IQX", "", "", "", ""],  # SBS
    ["IQX", "IQXDPZ", "DPX", "IQXDPZA", "DPXSLZAN", "DPX"],  # BDS
    ["ABCX", "ABCX", "DPX", "", "", ""],  # IRN
]


# C helpers ------------------------------------------------------------------
def f32(x: float) -> float:
    """
    Round a number to single precision, as a C float.

    :param float x: input value
    :return: rounded value (infinite on overflow)
    :rtype: float
    """
    try:
        return struct.unpack("f", struct.pack("f", x))[0]
    except OverflowError:
        return math.copysign(math.inf, x)


def SQR(x: float) -> float:
    """
    Square of a value.

    :param float x: input value
    :return: ``x * x``
    :rtype: float
    """
    return x * x


def tdiv(a: int, b: int) -> int:
    """
    Integer division as in C (truncated toward zero).

    :param int a: dividend
    :param int b: divisor
    :return: quotient
    :rtype: int
    """
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b >= 0) else -q


def tmod(a: int, b: int) -> int:
    """
    Integer remainder as in C.

    :param int a: dividend
    :param int b: divisor
    :return: remainder
    :rtype: int
    """
    return a - tdiv(a, b) * b


def cfmt_f(fmt: str, value: float) -> str:
    """
    Format a number as the C printf().

    :param str fmt: format
    :param float value: value
    :return: formatted number
    :rtype: str
    """
    return fmt % value


# messages / trace -----------------------------------------------------------
_showmsg_cb = None
_trace_level = 0
_trace_fp = None


def set_showmsg(cb):
    """
    Set the callback that shows progress messages.

    :param callable cb: callback cb(msg), returns the abort flag (None: no callback)
    """
    global _showmsg_cb  # pylint: disable=global-statement
    _showmsg_cb = cb


def showmsg(msg: str = "") -> int:
    """
    Show a message with the registered callback.

    :param str msg: message text
    :return: abort status (1: abort, 0: continue)
    :rtype: int
    """
    if _showmsg_cb is not None:
        return _showmsg_cb(msg) or 0
    return 0


def traceopen(file: str):
    """
    Open the trace file.

    :param str file: file path
    """
    global _trace_fp, _trace_tick  # pylint: disable=global-statement
    try:
        _trace_fp = open(  # pylint: disable=consider-using-with
            file, "w", encoding="utf-8"
        )
    except OSError:
        _trace_fp = None
    _trace_tick = tickget()


def traceclose():
    """Close the trace file."""
    global _trace_fp  # pylint: disable=global-statement
    if _trace_fp:
        _trace_fp.close()
    _trace_fp = None


def tracelevel(level: int):
    """
    Set the trace level (0: no output).

    :param int level: trace level (0: no output)
    """
    global _trace_level  # pylint: disable=global-statement
    _trace_level = level


_trace_tick = 0
_trace_lock = __import__("threading").Lock()


def trace(level: int, msg: str):
    """
    Write a message to the trace file.

    :param int level: trace level of the message
    :param str msg: message text
    """
    if _trace_fp and level <= _trace_level:
        with _trace_lock:
            _trace_fp.write(f"{level} {msg}")


def traceb(level: int, p, n: int):
    """
    Write a buffer to the trace file as hexadecimal text.

    :param int level: trace level
    :param bytearray p: data buffer
    :param int n: number of bytes
    """
    if _trace_fp and level <= _trace_level:
        with _trace_lock:
            _trace_fp.write(
                "".join("%02X%s" % (p[i], " " if i % 8 == 7 else "") for i in range(n))
                + "\n"
            )


def tracet(level: int, msg: str):
    """
    Write a message with the tick time to the trace file.

    :param int level: trace level of the message
    :param str msg: message text
    """
    if _trace_fp and level <= _trace_level:
        with _trace_lock:
            _trace_fp.write(
                "%d %9.3f: %s"
                % (level, ((tickget() - _trace_tick) & 0xFFFFFFFF) / 1000.0, msg)
            )
            _trace_fp.flush()


# satellites, systems, codes -------------------------------------------------
def satno(sys: int, prn: int) -> int:
    """
    Satellite system and PRN or slot number to satellite number.

    :param int sys: satellite system (SYS_GPS,SYS_GLO,...)
    :param int prn: satellite PRN or slot number
    :return: satellite number (0: error)
    :rtype: int
    """
    if prn <= 0:
        return 0
    if sys == SYS_GPS:
        if prn < MINPRNGPS or MAXPRNGPS < prn:
            return 0
        return prn - MINPRNGPS + 1
    if sys == SYS_GLO:
        if prn < MINPRNGLO or MAXPRNGLO < prn:
            return 0
        return NSATGPS + prn - MINPRNGLO + 1
    if sys == SYS_GAL:
        if prn < MINPRNGAL or MAXPRNGAL < prn:
            return 0
        return NSATGPS + NSATGLO + prn - MINPRNGAL + 1
    if sys == SYS_QZS:
        if prn < MINPRNQZS or MAXPRNQZS < prn:
            return 0
        return NSATGPS + NSATGLO + NSATGAL + prn - MINPRNQZS + 1
    if sys == SYS_CMP:
        if prn < MINPRNCMP or MAXPRNCMP < prn:
            return 0
        return NSATGPS + NSATGLO + NSATGAL + NSATQZS + prn - MINPRNCMP + 1
    if sys == SYS_IRN:
        if prn < MINPRNIRN or MAXPRNIRN < prn:
            return 0
        return NSATGPS + NSATGLO + NSATGAL + NSATQZS + NSATCMP + prn - MINPRNIRN + 1
    if sys == SYS_LEO:
        if prn < MINPRNLEO or MAXPRNLEO < prn:
            return 0
        return (
            NSATGPS
            + NSATGLO
            + NSATGAL
            + NSATQZS
            + NSATCMP
            + NSATIRN
            + prn
            - MINPRNLEO
            + 1
        )
    if sys == SYS_SBS:
        if prn < MINPRNSBS or MAXPRNSBS < prn:
            return 0
        return (
            NSATGPS
            + NSATGLO
            + NSATGAL
            + NSATQZS
            + NSATCMP
            + NSATIRN
            + NSATLEO
            + prn
            - MINPRNSBS
            + 1
        )
    return 0


def _build_satsys_table():
    tbl = [(SYS_NONE, 0)] * (MAXSAT + 1)
    for sat in range(1, MAXSAT + 1):
        s = sat
        if s <= NSATGPS:
            tbl[sat] = (SYS_GPS, s + MINPRNGPS - 1)
            continue
        s -= NSATGPS
        if s <= NSATGLO:
            tbl[sat] = (SYS_GLO, s + MINPRNGLO - 1)
            continue
        s -= NSATGLO
        if s <= NSATGAL:
            tbl[sat] = (SYS_GAL, s + MINPRNGAL - 1)
            continue
        s -= NSATGAL
        if s <= NSATQZS:
            tbl[sat] = (SYS_QZS, s + MINPRNQZS - 1)
            continue
        s -= NSATQZS
        if s <= NSATCMP:
            tbl[sat] = (SYS_CMP, s + MINPRNCMP - 1)
            continue
        s -= NSATCMP
        if s <= NSATIRN:
            tbl[sat] = (SYS_IRN, s + MINPRNIRN - 1)
            continue
        s -= NSATIRN
        if s <= NSATLEO:
            tbl[sat] = (SYS_LEO, s + MINPRNLEO - 1)
            continue
        s -= NSATLEO
        if s <= NSATSBS:
            tbl[sat] = (SYS_SBS, s + MINPRNSBS - 1)
            continue
    return tbl


_SATSYS = _build_satsys_table()


def satsys(sat: int) -> tuple:
    """
    Satellite number to satellite system and PRN or slot number.

    :param int sat: satellite number (1-MAXSAT)
    :return: (satellite system, PRN or slot number (0: invalid))
    :rtype: tuple
    """
    if sat <= 0 or MAXSAT < sat:
        return SYS_NONE, 0
    return _SATSYS[sat]


def satsys_(sat: int) -> int:
    """
    Satellite number to satellite system.

    :param int sat: satellite number (1-MAXSAT)
    :return: satellite system (``SYS_???``)
    :rtype: int
    """
    if sat <= 0 or MAXSAT < sat:
        return SYS_NONE
    return _SATSYS[sat][0]


def satid2no(id_: str) -> int:
    """
    Satellite ID to satellite number.

    :param str id_: satellite ID (nn,Gnn,Rnn,Enn,Jnn,Cnn,Inn or Snn)
    :return: satellite number (0: error)
    :rtype: int
    """
    m = re.match(r"^\s*[+-]?\d+", id_)
    if m:
        prn = int(m.group(0))
        if MINPRNGPS <= prn <= MAXPRNGPS:
            sys = SYS_GPS
        elif MINPRNSBS <= prn <= MAXPRNSBS:
            sys = SYS_SBS
        elif MINPRNQZS <= prn <= MAXPRNQZS:
            sys = SYS_QZS
        else:
            return 0
        return satno(sys, prn)
    m = re.match(r"^(.)\s*([+-]?\d+)", id_, re.S)
    if not m:
        return 0
    code, prn = m.group(1), int(m.group(2))
    if code == "G":
        sys, prn = SYS_GPS, prn + MINPRNGPS - 1
    elif code == "R":
        sys, prn = SYS_GLO, prn + MINPRNGLO - 1
    elif code == "E":
        sys, prn = SYS_GAL, prn + MINPRNGAL - 1
    elif code == "J":
        sys, prn = SYS_QZS, prn + MINPRNQZS - 1
    elif code == "C":
        sys, prn = SYS_CMP, prn + MINPRNCMP - 1
    elif code == "I":
        sys, prn = SYS_IRN, prn + MINPRNIRN - 1
    elif code == "S":
        sys, prn = SYS_SBS, prn + 100
    else:
        return 0
    return satno(sys, prn)


def satno2id(sat: int) -> str:
    """
    Satellite number to satellite ID.

    :param int sat: satellite number
    :return: satellite ID (Gnn, Rnn, Enn, Jnn, Cnn, Inn or nnn, "": error)
    :rtype: str
    """
    sys, prn = satsys(sat)
    if sys == SYS_GPS:
        return "G%02d" % (prn - MINPRNGPS + 1)
    if sys == SYS_GLO:
        return "R%02d" % (prn - MINPRNGLO + 1)
    if sys == SYS_GAL:
        return "E%02d" % (prn - MINPRNGAL + 1)
    if sys == SYS_QZS:
        return "J%02d" % (prn - MINPRNQZS + 1)
    if sys == SYS_CMP:
        return "C%02d" % (prn - MINPRNCMP + 1)
    if sys == SYS_IRN:
        return "I%02d" % (prn - MINPRNIRN + 1)
    if sys == SYS_SBS:
        return "%03d" % prn
    return ""


def satexclude(sat: int, var: float, svh: int, opt) -> int:
    """
    Test excluded satellite.

    :param int sat: satellite number
    :param float var: variance of ephemeris (m^2)
    :param int svh: sv health flag
    :param prcopt_t opt: processing options (None: not used)
    :return: status (1: excluded, 0: not excluded)
    :rtype: int
    """
    sys = satsys_(sat)
    if svh < 0:
        return 1
    if opt is not None:
        if opt.exsats[sat - 1] == 1:
            return 1
        if opt.exsats[sat - 1] == 2:
            return 0
        if not sys & opt.navsys:
            return 1
    if sys == SYS_QZS:
        svh &= 0xFE
    if sys == SYS_GLO:
        if (svh & 9) != 0 or (svh & 6) == 4:
            return 1
    elif svh:
        return 1
    if var > MAX_VAR_EPH:
        return 1
    return 0


def testsnr(base: int, idx: int, el: float, snr: float, mask) -> int:
    """
    Test SNR mask.

    :param int base: rover or base-station (0: rover, 1: base station)
    :param int idx: frequency index (0: L1, 1: L2, 2: L3,...)
    :param float el: elevation angle (rad)
    :param float snr: C/N0 (dBHz)
    :param snrmask_t mask: SNR mask
    :return: status (1: masked, 0: unmasked)
    :rtype: int
    """
    if not mask.ena[base] or idx < 0 or idx >= NFREQ:
        return 0
    a = (el * R2D + 5.0) / 10.0
    i = int(math.floor(a))
    a -= i
    if i < 1:
        minsnr = mask.mask[idx][0]
    elif i > 8:
        minsnr = mask.mask[idx][8]
    else:
        minsnr = (1.0 - a) * mask.mask[idx][i - 1] + a * mask.mask[idx][i]
    return 1 if snr < minsnr else 0


def obs2code(obs: str) -> int:
    """
    Obs type string to obs code.

    :param str obs: observation code string ("1C", "1P", "1Y", ...)
    :return: obs code (``CODE_???``)
    :rtype: int
    """
    return _obs2code.get(obs, CODE_NONE)


def code2obs(code: int) -> str:
    """
    Obs code to obs code string.

    :param int code: obs code (``CODE_???``)
    :return: obs code string ("1C","1P","1P",...)
    :rtype: str
    """
    if code <= CODE_NONE or MAXCODE < code:
        return ""
    return obscodes[code]


def _code2freq_sys(sys: int, code: int, fcn: int) -> tuple:
    """return (freq index, frequency) (-1, 0.0 on error)"""
    obs = code2obs(code)
    c = obs[0] if obs else ""
    if sys == SYS_GPS:
        if c == "1":
            return 0, FREQL1
        if c == "2":
            return 1, FREQL2
        if c == "5":
            return 2, FREQL5
    elif sys == SYS_GLO:
        if c == "1":
            if fcn < -7 or fcn > 6:
                return -1, 0.0
            return 0, FREQ1_GLO + DFRQ1_GLO * fcn
        if c == "2":
            if fcn < -7 or fcn > 6:
                return -1, 0.0
            return 1, FREQ2_GLO + DFRQ2_GLO * fcn
        if c == "3":
            return 2, FREQ3_GLO
        if c == "4":
            return 0, FREQ1a_GLO
        if c == "6":
            return 1, FREQ2a_GLO
    elif sys == SYS_GAL:
        if c == "1":
            return 0, FREQL1
        if c == "7":
            return 1, FREQE5b
        if c == "5":
            return 2, FREQL5
        if c == "6":
            return 3, FREQL6
        if c == "8":
            return 4, FREQE5ab
    elif sys == SYS_QZS:
        if c == "1":
            return 0, FREQL1
        if c == "2":
            return 1, FREQL2
        if c == "5":
            return 2, FREQL5
        if c == "6":
            return 3, FREQL6
    elif sys == SYS_SBS:
        if c == "1":
            return 0, FREQL1
        if c == "5":
            return 1, FREQL5
    elif sys == SYS_CMP:
        if c == "2":
            return 0, FREQ1_CMP
        if c == "7":
            return 1, FREQ2_CMP
        if c == "5":
            return 2, FREQL5
        if c == "6":
            return 3, FREQ3_CMP
        if c == "1":
            return 4, FREQL1
        if c == "8":
            return 5, FREQE5ab
    elif sys == SYS_IRN:
        if c == "5":
            return 0, FREQL5
        if c == "9":
            return 1, FREQs
        if c == "1":
            return 2, FREQL1
    return -1, 0.0


def code2idx(sys: int, code: int) -> int:
    """
    System and obs code to frequency index.

    The index is 0: L1/G1/E1/B1, 1: L2/G2/E5b/B2b, 2: L5/G3/E5a/B2a, 3: L6/E6/B3, 4:
    E5ab/B1C and 5: B2ab. For SBAS it is 0: L1 and 1: L5, and for NavIC 0: L5, 1: S and
    2: L1.

    :param int sys: satellite system (``SYS_???``)
    :param int code: obs code (``CODE_???``)
    :return: frequency index (-1: error)
    :rtype: int
    """
    if sys == SYS_GLO:
        # code2freq_GLO with fcn=0 (G1/G2 with fcn out of range still give idx)
        return _code2freq_sys(sys, code, 0)[0]
    return _code2freq_sys(sys, code, 0)[0]


def code2freq(sys: int, code: int, fcn: int) -> float:
    """
    System and obs code to frequency.

    :param int sys: satellite system (``SYS_???``)
    :param int code: obs code (``CODE_???``)
    :param int fcn: frequency channel number for GLONASS
    :return: carrier frequency (Hz) (0.0: error)
    :rtype: float
    """
    idx, freq = _code2freq_sys(sys, code, fcn)
    return freq if idx >= 0 else 0.0


def sat2freq(sat: int, code: int, nav) -> float:
    """
    Satellite and obs code to frequency.

    :param int sat: satellite number
    :param int code: obs code (``CODE_???``)
    :param nav_t nav: navigation data
    :return: carrier frequency (Hz) (0.0: error)
    :rtype: float
    """
    fcn = -8
    sys, prn = satsys(sat)
    if sys == SYS_GLO and nav is not None:
        found = -1
        for i in range(nav.ng):
            if nav.geph[i].sat == sat:
                found = i
                break
        if found >= 0:
            fcn = nav.geph[found].frq
        elif nav.glo_fcn[prn - 1] > 0:
            fcn = nav.glo_fcn[prn - 1] - 8
    return code2freq(sys, code, fcn)


def setcodepri(sys: int, idx: int, pri: str):
    """
    Set code priority.

    :param int sys: satellite systems (sum of ``SYS_???``)
    :param int idx: frequency index
    :param str pri: priority of codes (series of code characters) (higher priority
        precedes lower)
    """
    if idx < 0 or idx >= MAXFREQ:
        return
    for i, s in enumerate(
        (SYS_GPS, SYS_GLO, SYS_GAL, SYS_QZS, SYS_SBS, SYS_CMP, SYS_IRN)
    ):
        if sys & s:
            codepris[i][idx] = pri


_SYSIDX = {
    SYS_GPS: (0, "G"),
    SYS_GLO: (1, "R"),
    SYS_GAL: (2, "E"),
    SYS_QZS: (3, "J"),
    SYS_SBS: (4, "S"),
    SYS_CMP: (5, "C"),
    SYS_IRN: (6, "I"),
}


def getcodepri(sys: int, code: int, opt: str) -> int:
    """
    Get code priority.

    :param int sys: system (``SYS_???``)
    :param int code: obs code (``CODE_???``)
    :param str opt: receiver options (None: no option)
    :return: priority (15: highest-1: lowest, 0: error)
    :rtype: int
    """
    if sys not in _SYSIDX:
        return 0
    i, c = _SYSIDX[sys]
    j = code2idx(sys, code)
    if j < 0:
        return 0
    obs = code2obs(code)
    # parse code options ("-GLss" etc.)
    if opt:
        p = opt.find("-")
        while p >= 0:
            m = re.match(r"-%sL(\S{1,2})" % c, opt[p:])
            if m:
                s = m.group(1)
                if s[0] == obs[0]:
                    return 15 if (len(s) > 1 and s[1] == obs[1]) else 0
            p = opt.find("-", p + 1)
    k = codepris[i][j].find(obs[1])
    return 14 - k if k >= 0 else 0


# bit fields -----------------------------------------------------------------
def getbitu(buff, pos: int, len_: int) -> int:
    """
    Extract an unsigned bit field.

    :param bytes buff: byte data
    :param int pos: bit position from start of data (bits)
    :param int len_: bit length (up to 32)
    :return: unsigned value
    :rtype: int
    """
    if len_ <= 0:
        return 0
    s = pos >> 3
    e = (pos + len_ + 7) >> 3
    v = int.from_bytes(buff[s:e], "big")
    return (v >> ((e << 3) - pos - len_)) & ((1 << len_) - 1)


def decode_word(word: int, data, off: int = 0) -> int:
    """
    Check the parity of an RTCM 2 or navigation data word and decode it.

    The 3 decoded bytes are stored in data[off:off+3].

    :param int word: data word (bits 31-30: last 2 bits of the previous word, bits 29-0:
        current word)
    :param bytearray data: buffer that receives 3 bytes from off
    :param int off: offset
    :return: status (1: ok, 0: parity error)
    :rtype: int
    """
    hamming = (0xBB1F3480, 0x5D8F9A40, 0xAEC7CD00, 0x5763E680, 0x6BB1F340, 0x8B7A89C0)
    trace(5, "decodeword: word=%08x\n" % word)
    word &= 0xFFFFFFFF
    if word & 0x40000000:
        word ^= 0x3FFFFFC0
    parity = 0
    for h in hamming:
        parity = (parity << 1) | (bin((word & h) >> 6).count("1") & 1)
    if parity != (word & 0x3F):
        return 0
    for i in range(3):
        data[off + i] = (word >> (22 - i * 8)) & 0xFF
    return 1


def getbits(buff, pos: int, len_: int) -> int:
    """
    Extract a signed bit field.

    :param bytes buff: data buffer
    :param int pos: bit position from the start of the data
    :param int len_: bit length (up to 32)
    :return: signed value
    :rtype: int
    """
    bits = getbitu(buff, pos, len_)
    if len_ <= 0 or 32 <= len_ or not bits & (1 << (len_ - 1)):
        if len_ >= 32 and bits & 0x80000000:
            return bits - (1 << 32)
        return bits
    return bits - (1 << len_)


def setbitu(buff: bytearray, pos: int, len_: int, data: int):
    """
    Set an unsigned bit field.

    :param bytearray buff: byte data
    :param int pos: bit position from start of data (bits)
    :param int len_: bit length (up to 32)
    :param int data: unsigned value
    """
    if len_ <= 0 or 32 < len_:
        return
    mask = 1 << (len_ - 1)
    for i in range(pos, pos + len_):
        if data & mask:
            buff[i >> 3] |= 1 << (7 - (i & 7))
        else:
            buff[i >> 3] &= ~(1 << (7 - (i & 7))) & 0xFF
        mask >>= 1


def setbits(buff: bytearray, pos: int, len_: int, data: int):
    """
    Set a signed bit field.

    :param bytearray buff: data buffer
    :param int pos: bit position from the start of the data
    :param int len_: bit length (up to 32)
    :param int data: signed value
    """
    if data < 0:
        data |= 1 << (len_ - 1)
    else:
        data &= ~(1 << (len_ - 1))
    setbitu(buff, pos, len_, data & 0xFFFFFFFF)


def _crc24q_table():
    tbl = []
    for i in range(256):
        crc = i << 16
        for _ in range(8):
            crc <<= 1
            if crc & 0x1000000:
                crc ^= POLYCRC24Q
        tbl.append(crc & 0xFFFFFF)
    return tbl


tbl_CRC24Q = _crc24q_table()


def rtk_crc24q(buff, len_: int) -> int:
    """
    CRC-24q parity.

    :param bytes buff: data
    :param int len_: data length (bytes)
    :return: CRC-24Q parity
    :rtype: int
    """
    crc = 0
    tbl = tbl_CRC24Q
    for i in range(len_):
        crc = ((crc << 8) & 0xFFFFFF) ^ tbl[(crc >> 16) ^ buff[i]]
    return crc


def rtk_crc32(buff, len_: int) -> int:
    """
    CRC-32 parity (NovAtel OEM, poly 0xEDB88320, init 0, no final xor).

    :param bytearray buff: data
    :param int len_: data length (bytes)
    :return: CRC-32 parity
    :rtype: int
    """
    import zlib

    return zlib.crc32(bytes(buff[:len_]), 0xFFFFFFFF) ^ 0xFFFFFFFF


def rtk_crc16(buff, len_: int) -> int:
    """
    CRC-16 parity (CCITT poly 0x1021, init 0, binex/nvs).

    :param bytearray buff: data
    :param int len_: data length (bytes)
    :return: CRC-16 parity
    :rtype: int
    """
    import binascii

    return binascii.crc_hqx(bytes(buff[:len_]), 0)


# matrix and vector (column-major flat lists, as in RTKLIB) -------------------
def mat(n: int, m: int) -> list:
    """
    New matrix filled with zeros.

    :param int n: number of items
    :param int m: number of rows or columns
    :return: matrix (n x m) as a list
    :rtype: list
    """
    return [0.0] * (n * m)


def zeros(n: int, m: int) -> list:
    """
    Zero matrix.

    :param int n: number of items
    :param int m: number of rows or columns
    :return: matrix pointer (if n<=0 or m<=0, return None)
    :rtype: list
    """
    return [0.0] * (n * m)


def eye(n: int) -> list:
    """
    Identity matrix.

    :param int n: number of rows and columns of matrix
    :return: matrix (n x n) as a list
    :rtype: list
    """
    p = [0.0] * (n * n)
    for i in range(n):
        p[i + i * n] = 1.0
    return p


def dot2(a, b) -> float:
    """
    Dot product of 2D vectors.

    :param list a: first operand
    :param list b: second operand
    :return: dot product
    :rtype: float
    """
    return a[0] * b[0] + a[1] * b[1]


def dot3(a, b) -> float:
    """
    Dot product of 3D vectors.

    :param list a: first operand
    :param list b: second operand
    :return: dot product
    :rtype: float
    """
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def dot(a, b, n: int) -> float:
    """
    Inner product.

    :param list a: first operand
    :param list b: second operand
    :param int n: size of vector a,b
    :return: inner product
    :rtype: float
    """
    c = 0.0
    n -= 1
    while n >= 0:
        c += a[n] * b[n]
        n -= 1
    return c


def norm(a, n: int) -> float:
    """
    Euclidean norm.

    :param list a: vector a (n x 1)
    :param int n: size of vector a
    :return: norm of the vector
    :rtype: float
    """
    return math.sqrt(dot(a, a, n))


def cross3(a, b) -> list:
    """
    Outer product of 3d vectors.

    :param list a: first operand
    :param bytes b: data buffer
    :return: a x b
    :rtype: list
    """
    return [
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    ]


def normv3(a, b) -> int:
    """
    Normalize a 3D vector.

    :param list a: vector a (3 x 1)
    :param bytes b: normalized vector (3 x 1), output
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    r = norm(a, 3)
    if r <= 0.0:
        return 0
    b[0] = a[0] / r
    b[1] = a[1] / r
    b[2] = a[2] / r
    return 1


def _npmat(A, r: int, c: int):
    """flat column-major (list or ndarray) -> numpy r x c"""
    return np.asarray(A[: r * c], dtype=float).reshape(c, r).T


def matmul(tr: str, n: int, k: int, m: int, A, B, C, mode: int = 0):
    """
    Multiply matrices: ``C=A*B`` (mode 0), ``C+=A*B`` (mode 1) or ``C-=A*B`` (mode -1).

    All matrices are column-major. Sums are accumulated in the same order as the C
    reference implementation (sequentially over the inner index), so results are
    bit-identical. Large products are vectorized with numpy over the output elements
    only.

    :param str tr: transpose flags ("N" or "T" for each matrix)
    :param int n: number of rows of C
    :param int k: number of columns of C
    :param int m: inner dimension
    :param list A: matrix A (column-major)
    :param list B: matrix B (column-major)
    :param list C: matrix C (n x k), output
    :param int mode: 0: set, 1: add, -1: subtract
    """
    f = (tr[0] != "N") * 2 + (tr[1] != "N")
    if n * k * m >= 512:
        a = _npmat(A, m, n).T if f & 2 else _npmat(A, n, m)
        b = _npmat(B, k, m).T if f & 1 else _npmat(B, m, k)
        d = np.zeros((n, k))
        for x in range(m):
            d += np.multiply.outer(a[:, x], b[x, :])
        flat = d.T.reshape(-1)
        if mode == 0:
            res = flat
        else:
            c = np.asarray(C[: n * k], dtype=float)
            res = c + flat if mode > 0 else c - flat
        if isinstance(C, np.ndarray):
            C[: n * k] = res
        else:
            C[: n * k] = res.tolist()
        return
    for j in range(k):
        for i in range(n):
            d = 0.0
            if f == 0:
                for x in range(m):
                    d += A[i + x * n] * B[x + j * m]
            elif f == 1:
                for x in range(m):
                    d += A[i + x * n] * B[j + x * k]
            elif f == 2:
                for x in range(m):
                    d += A[x + i * m] * B[x + j * m]
            else:
                for x in range(m):
                    d += A[x + i * m] * B[j + x * k]
            if mode == 0:
                C[i + j * n] = d
            elif mode > 0:
                C[i + j * n] += d
            else:
                C[i + j * n] -= d


def matmulp(tr, n, k, m, A, B, C):
    """
    Multiply matrices and add the result: ``C+=A*B``.

    :param str tr: transpose flags ("N" or "T" for each matrix)
    :param int n: number of rows of C
    :param int k: number of columns of C
    :param int m: inner dimension
    :param list A: matrix A (column-major)
    :param list B: matrix B (column-major)
    :param list C: matrix C (column-major), output
    """
    matmul(tr, n, k, m, A, B, C, 1)


def matmulm(tr, n, k, m, A, B, C):
    """
    Multiply matrices and subtract the result: ``C-=A*B``.

    :param str tr: transpose flags ("N" or "T" for each matrix)
    :param int n: number of rows of C
    :param int k: number of columns of C
    :param int m: inner dimension
    :param list A: matrix A (column-major)
    :param list B: matrix B (column-major)
    :param list C: matrix C (column-major), output
    """
    matmul(tr, n, k, m, A, B, C, -1)


def matcpy(A, B, n: int, m: int):
    """
    Copy matrix.

    :param list A: destination matrix A (n x m), output
    :param list B: source matrix B (n x m)
    :param int n: number of items
    :param int m: number of rows or columns
    """
    A[: n * m] = B[: n * m]


def imat(n: int, m: int) -> list:
    """
    New integer matrix.

    :param int n: number of items
    :param int m: number of rows or columns
    :return: matrix pointer (if n<=0 or m<=0, return None)
    :rtype: list
    """
    return [0] * (n * m)


def ludcmp(A, n: int, indx) -> int:
    """
    LU decomposition.

    :param list A: matrix A (column-major)
    :param int n: size of the matrix
    :param list indx: row permutation of the LU decomposition
    :return: status (0: ok, -1: singular matrix)
    :rtype: int
    """
    vv = [0.0] * n
    imax = 0
    for i in range(n):
        big = 0.0
        for j in range(n):
            tmp = abs(A[i + j * n])
            if tmp > big:  # pylint: disable=consider-using-max-builtin
                big = tmp
        if big > 0.0:
            vv[i] = 1.0 / big
        else:
            return -1
    for j in range(n):
        for i in range(j):
            s = A[i + j * n]
            for k in range(i):
                s -= A[i + k * n] * A[k + j * n]
            A[i + j * n] = s
        big = 0.0
        for i in range(j, n):
            s = A[i + j * n]
            for k in range(j):
                s -= A[i + k * n] * A[k + j * n]
            A[i + j * n] = s
            tmp = vv[i] * abs(s)
            if tmp >= big:
                big = tmp
                imax = i
        if j != imax:
            for k in range(n):
                tmp = A[imax + k * n]
                A[imax + k * n] = A[j + k * n]
                A[j + k * n] = tmp
            vv[imax] = vv[j]
        indx[j] = imax
        if A[j + j * n] == 0.0:
            return -1
        if j != n - 1:
            tmp = 1.0 / A[j + j * n]
            for i in range(j + 1, n):
                A[i + j * n] *= tmp
    return 0


def lubksb(A, n: int, indx, b, off: int = 0):
    """
    LU back-substitution.

    :param list A: matrix A (column-major)
    :param int n: size of the matrix
    :param list indx: row permutation of the LU decomposition
    :param list b: right-hand side vector, replaced by the solution
    :param int off: offset in b
    """
    ii = -1
    for i in range(n):
        ip = indx[i]
        s = b[off + ip]
        b[off + ip] = b[off + i]
        if ii >= 0:
            for j in range(ii, i):
                s -= A[i + j * n] * b[off + j]
        elif s:
            ii = i
        b[off + i] = s
    for i in range(n - 1, -1, -1):
        s = b[off + i]
        for j in range(i + 1, n):
            s -= A[i + j * n] * b[off + j]
        b[off + i] = s / A[i + i * n]


def matinv(A, n: int) -> int:
    """
    Inverse of matrix.

    :param list A: matrix (n x n), updated
    :param int n: size of matrix A
    :return: status (0: ok,0>:error)
    :rtype: int
    """
    indx = [0] * n
    B = list(A[: n * n])
    if ludcmp(B, n, indx):
        return -1
    for j in range(n):
        for i in range(n):
            A[i + j * n] = 0.0
        A[j + j * n] = 1.0
        lubksb(B, n, indx, A, j * n)
    return 0


def solve(tr: str, A, Y, n: int, m: int, X) -> int:
    """
    Solve linear equation.

    :param str tr: transpose flag ("N": normal, "T": transpose)
    :param list A: input matrix A (n x n)
    :param list Y: input matrix Y (n x m)
    :param int n: number of items
    :param int m: number of rows or columns
    :param list X: solution (n x m), output
    :return: status (0: ok,0>:error)
    :rtype: int
    """
    B = list(A[: n * n])
    info = matinv(B, n)
    if not info:
        matmul("NN" if tr[0] == "N" else "TN", n, m, n, B, Y, X)
    return info


def lsq(A, y, n: int, m: int, x, Q) -> int:
    """
    Least square estimation.

    :param list A: transpose of (weighted) design matrix (n x m)
    :param list y: (weighted) measurements (m x 1)
    :param int n: number of items
    :param int m: number of rows or columns
    :param list x: estimated parameters (n x 1), output
    :param list Q: estimated parameters covariance matrix (n x n), output
    :return: status (0: ok,0>:error)
    :rtype: int
    """
    if m < n:
        return -1
    Ay = mat(n, 1)
    matmul("NN", n, 1, m, A, y, Ay)
    matmul("NT", n, n, m, A, A, Q)
    info = matinv(Q, n)
    if not info:
        matmul("NN", n, 1, n, Q, Ay, x)
    return info


# time -----------------------------------------------------------------------
_FLT_RE = re.compile(r"\s*([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)")


def scan_floats(s: str, n: int) -> list:
    """
    Read numbers from a string, as the C sscanf() with %lf fields.

    :param str s: text
    :param int n: maximum number of values
    :return: numbers read
    :rtype: list
    """
    vals = []
    pos = 0
    while len(vals) < n:
        m = _FLT_RE.match(s, pos)
        if not m:
            break
        vals.append(float(m.group(1)))
        pos = m.end()
    return vals


def str2num(s: str, i: int, n: int) -> float:
    """
    String to number.

    :param str s: string
    :param int i: index
    :param int n: number of items
    :return: converted number (0.0: error)
    :rtype: float
    """
    if i < 0 or n > 255 or (i > 0 and len(s) < i):
        return 0.0
    sub = s[i : i + n].replace("d", "E").replace("D", "E")
    m = _FLT_RE.match(sub)
    return float(m.group(1)) if m else 0.0


def str2time(s: str, i: int, n: int):
    """
    String to time.

    :param str s: string ("... yyyy mm dd hh mm ss ...")
    :param int i: index
    :param int n: number of items
    :return: time, or None on error
    :rtype: gtime_t or None
    """
    if i < 0 or len(s) < i or i > 255:
        return None
    ep = scan_floats(s[i : i + n], 6)
    if len(ep) < 6:
        return None
    if ep[0] < 100.0:
        ep[0] += 2000.0 if ep[0] < 80.0 else 1900.0
    return epoch2time(ep)


_DOY = (1, 32, 60, 91, 121, 152, 182, 213, 244, 274, 305, 335)
_MDAY = (
    31,
    28,
    31,
    30,
    31,
    30,
    31,
    31,
    30,
    31,
    30,
    31,
    31,
    28,
    31,
    30,
    31,
    30,
    31,
    31,
    30,
    31,
    30,
    31,
    31,
    29,
    31,
    30,
    31,
    30,
    31,
    31,
    30,
    31,
    30,
    31,
    31,
    28,
    31,
    30,
    31,
    30,
    31,
    31,
    30,
    31,
    30,
    31,
)


def epoch2time(ep) -> gtime_t:
    """
    Convert calendar day/time to time.

    :param ep: day/time {year,month,day,hour,min,sec}
    :type ep: list or tuple
    :return: gtime_t struct
    :rtype: gtime_t
    """
    t = gtime_t()
    year, mon, day = int(ep[0]), int(ep[1]), int(ep[2])
    if year < 1970 or 2099 < year or mon < 1 or 12 < mon:
        return t
    days = (
        (year - 1970) * 365
        + (year - 1969) // 4
        + _DOY[mon - 1]
        + day
        - 2
        + (1 if (year % 4 == 0 and mon >= 3) else 0)
    )
    sec = int(math.floor(ep[5]))
    t.time = days * 86400 + int(ep[3]) * 3600 + int(ep[4]) * 60 + sec
    t.sec = ep[5] - sec
    return t


def time2epoch(t: gtime_t) -> list:
    """
    Time to calendar day/time.

    :param gtime_t t: gtime_t struct
    :return: day/time {year,month,day,hour,min,sec}
    :rtype: list
    """
    days = tdiv(t.time, 86400)
    sec = t.time - days * 86400
    day = tmod(days, 1461)
    mon = 0
    while mon < 48:
        if day >= _MDAY[mon]:
            day -= _MDAY[mon]
        else:
            break
        mon += 1
    return [
        float(1970 + tdiv(days, 1461) * 4 + mon // 12),
        float(mon % 12 + 1),
        float(day + 1),
        float(tdiv(sec, 3600)),  # C int division truncates toward zero
        float(tdiv(tmod(sec, 3600), 60)),
        tmod(sec, 60) + t.sec,
    ]


def time2epoch_n(t: gtime_t, n: int) -> list:
    """
    Time to calendar day and time, rounded to a number of decimals.

    :param gtime_t t: time
    :param int n: number of decimals
    :return: day/time {year,month,day,hour,min,sec}
    :rtype: list
    """
    n = max(0, min(12, n))
    if 1.0 - t.sec < 0.5 / math.pow(10.0, n):
        t = gtime_t(t.time + 1, 0.0)
    return time2epoch(t)


_T_GPST0 = None


def _cint(x: float) -> int:
    """C (int) conversion of a double, x86 semantics for NaN/out-of-range"""
    if math.isnan(x) or x >= 2147483648.0 or x <= -2147483649.0:
        return -2147483648
    return int(x)


def gpst2time(week: int, sec: float) -> gtime_t:
    """
    GPS time to time.

    :param int week: week number in GPS time
    :param float sec: time of week in GPS time (s)
    :return: gtime_t struct
    :rtype: gtime_t
    """
    t = epoch2time(gpst0)
    if sec < -1e9 or 1e9 < sec:
        sec = 0.0
    t.time += 86400 * 7 * week + _cint(sec)
    t.sec = sec - _cint(sec)
    return t


def time2gpst(t: gtime_t) -> tuple:
    """
    Time to GPS time.

    :param gtime_t t: gtime_t struct
    :return: (time of week (s), week number)
    :rtype: tuple
    """
    t0 = epoch2time(gpst0)
    sec = t.time - t0.time
    w = tdiv(sec, 86400 * 7)
    return float(sec - float(w) * 86400 * 7) + t.sec, w


def gst2time(week: int, sec: float) -> gtime_t:
    """
    Galileo system time to time.

    :param int week: week number in GST
    :param float sec: time of week in GST (s)
    :return: gtime_t struct
    :rtype: gtime_t
    """
    t = epoch2time(gst0)
    if sec < -1e9 or 1e9 < sec:
        sec = 0.0
    t.time += 86400 * 7 * week + _cint(sec)
    t.sec = sec - _cint(sec)
    return t


def time2gst(t: gtime_t) -> tuple:
    """
    Time to Galileo system time.

    :param gtime_t t: gtime_t struct
    :return: (time of week in GST (s), week number)
    :rtype: tuple
    """
    t0 = epoch2time(gst0)
    sec = t.time - t0.time
    w = tdiv(sec, 86400 * 7)
    return float(sec - float(w) * 86400 * 7) + t.sec, w


def bdt2time(week: int, sec: float) -> gtime_t:
    """
    BeiDou time (BDT) to time.

    :param int week: week number in BDT
    :param float sec: time of week in BDT (s)
    :return: gtime_t struct
    :rtype: gtime_t
    """
    t = epoch2time(bdt0)
    if sec < -1e9 or 1e9 < sec:
        sec = 0.0
    t.time += 86400 * 7 * week + _cint(sec)
    t.sec = sec - _cint(sec)
    return t


def time2bdt(t: gtime_t) -> tuple:
    """
    Time to BeiDou time (BDT).

    :param gtime_t t: gtime_t struct
    :return: (time of week in BDT (s), week number)
    :rtype: tuple
    """
    t0 = epoch2time(bdt0)
    sec = t.time - t0.time
    w = tdiv(sec, 86400 * 7)
    return float(sec - float(w) * 86400 * 7) + t.sec, w


def timeadd(t: gtime_t, sec: float) -> gtime_t:
    """
    Add time.

    :param gtime_t t: gtime_t struct
    :param float sec: time to add (s)
    :return: gtime_t struct (t+sec)
    :rtype: gtime_t
    """
    s = t.sec + sec
    if math.isnan(s) or s in (
        math.inf,
        -math.inf,
    ):  # C: floor(inf/nan), (int) -> INT_MIN
        return gtime_t(t.time - 2147483648, s - s)
    tt = math.floor(s)
    if -2147483649 < tt < 2147483648:
        return gtime_t(t.time + tt, s - tt)
    return gtime_t(t.time - 2147483648, s - float(tt))  # C (int) overflow


def timediff(t1: gtime_t, t2: gtime_t) -> float:
    """
    Time difference.

    :param gtime_t t1: first time
    :param gtime_t t2: second time
    :return: time difference (t1-t2) (s)
    :rtype: float
    """
    return float(t1.time - t2.time) + t1.sec - t2.sec


_timeoffset = 0.0


def timeget() -> gtime_t:
    """
    Get the current time in UTC.

    :return: current time in UTC
    :rtype: gtime_t
    """
    now = datetime.now(timezone.utc)
    ep = [
        now.year,
        now.month,
        now.day,
        now.hour,
        now.minute,
        now.second + now.microsecond * 1e-6,
    ]
    return timeadd(epoch2time(ep), _timeoffset)


def timeset(t: gtime_t):
    """
    Set current time in UTC.

    :param gtime_t t: current time in UTC
    """
    global _timeoffset  # pylint: disable=global-statement
    _timeoffset += timediff(t, timeget())


def timereset():
    """Reset current time."""
    global _timeoffset  # pylint: disable=global-statement
    _timeoffset = 0.0


def gpst2utc(t: gtime_t) -> gtime_t:
    """
    GPSTime to UTC.

    :param gtime_t t: time expressed in GPSTime
    :return: time expressed in UTC
    :rtype: gtime_t
    """
    for lp in leaps:
        tu = timeadd(t, lp[6])
        if timediff(tu, epoch2time(lp)) >= 0.0:
            return tu
    return t


def utc2gpst(t: gtime_t) -> gtime_t:
    """
    UTC to GPSTime.

    :param gtime_t t: time expressed in UTC
    :return: time expressed in GPSTime
    :rtype: gtime_t
    """
    for lp in leaps:
        if timediff(t, epoch2time(lp)) >= 0.0:
            return timeadd(t, -lp[6])
    return t


def gpst2bdt(t: gtime_t) -> gtime_t:
    """
    GPSTime to BDT.

    :param gtime_t t: time expressed in GPSTime
    :return: time expressed in BDT
    :rtype: gtime_t
    """
    return timeadd(t, -14.0)


def bdt2gpst(t: gtime_t) -> gtime_t:
    """
    BDT to GPSTime.

    :param gtime_t t: time expressed in BDT
    :return: time expressed in GPSTime
    :rtype: gtime_t
    """
    return timeadd(t, 14.0)


def time2str(t: gtime_t, n: int) -> str:
    """
    Time to string.

    :param gtime_t t: time
    :param int n: number of decimals
    :return: time string
    :rtype: str
    """
    n = max(0, min(12, n))
    if 1.0 - t.sec < 0.5 / math.pow(10.0, n):
        t = gtime_t(t.time + 1, 0.0)
    ep = time2epoch(t)
    w = 2 if n <= 0 else n + 3
    p = 0 if n <= 0 else n
    return "%04.0f/%02.0f/%02.0f %02.0f:%02.0f:%0*.*f" % (
        ep[0],
        ep[1],
        ep[2],
        ep[3],
        ep[4],
        w,
        p,
        ep[5],
    )


def time2doy(t: gtime_t) -> float:
    """
    Time to day of year.

    :param gtime_t t: gtime_t struct
    :return: day of year (days)
    :rtype: float
    """
    ep = time2epoch(t)
    ep[1] = ep[2] = 1.0
    ep[3] = ep[4] = ep[5] = 0.0
    return timediff(t, epoch2time(ep)) / 86400.0 + 1.0


def adjgpsweek(week: int) -> int:
    """
    Adjust GPS week number.

    :param int week: not-adjusted GPS week number (0-1023)
    :return: adjusted GPS week number
    :rtype: int
    """
    _, w = time2gpst(utc2gpst(timeget()))
    w = max(w, 1560)
    return week + tdiv(w - week + 1, 1024) * 1024


def tickget() -> int:
    """
    Get tick time.

    :return: current tick in ms
    :rtype: int
    """
    return int(_time.monotonic() * 1000) & 0xFFFFFFFF


# coordinates ----------------------------------------------------------------
def ecef2pos(r) -> list:
    """
    Transform ECEF to geodetic position.

    :param r: ECEF position {x,y,z} (m)
    :type r: list or numpy.ndarray
    :return: geodetic position {lat,lon,h} (rad,m)
    :rtype: list
    """
    e2 = FE_WGS84 * (2.0 - FE_WGS84)
    r2 = dot2(r, r)
    v = RE_WGS84
    z = r[2]
    zk = 0.0
    while abs(z - zk) >= 1e-4:
        zk = z
        sinp = z / math.sqrt(r2 + z * z)
        v = RE_WGS84 / math.sqrt(1.0 - e2 * sinp * sinp)
        z = r[2] + v * e2 * sinp
    lat = (
        math.atan(z / math.sqrt(r2))
        if r2 > 1e-12
        else (PI / 2.0 if r[2] > 0.0 else -PI / 2.0)
    )
    lon = math.atan2(r[1], r[0]) if r2 > 1e-12 else 0.0
    return [lat, lon, math.sqrt(r2 + z * z) - v]


def pos2ecef(pos) -> list:
    """
    Transform geodetic to ECEF position.

    :param list pos: geodetic position {lat,lon,h} (rad,m)
    :return: ECEF position {x,y,z} (m)
    :rtype: list
    """
    sinp, cosp = math.sin(pos[0]), math.cos(pos[0])
    sinl, cosl = math.sin(pos[1]), math.cos(pos[1])
    e2 = FE_WGS84 * (2.0 - FE_WGS84)
    v = RE_WGS84 / math.sqrt(1.0 - e2 * sinp * sinp)
    return [
        (v + pos[2]) * cosp * cosl,
        (v + pos[2]) * cosp * sinl,
        (v * (1.0 - e2) + pos[2]) * sinp,
    ]


def xyz2enu(pos) -> list:
    """
    ECEF to local coordinate transformation matrix.

    :param list pos: geodetic position {lat,lon} (rad)
    :return: transformation matrix (3 x 3, column-major)
    :rtype: list
    """
    sinp, cosp = math.sin(pos[0]), math.cos(pos[0])
    sinl, cosl = math.sin(pos[1]), math.cos(pos[1])
    E = [0.0] * 9
    E[0] = -sinl
    E[3] = cosl
    E[6] = 0.0
    E[1] = -sinp * cosl
    E[4] = -sinp * sinl
    E[7] = cosp
    E[2] = cosp * cosl
    E[5] = cosp * sinl
    E[8] = sinp
    return E


def ecef2enu(pos, r) -> list:
    """
    Transform ECEF vector to local tangential coordinate.

    :param list pos: geodetic position {lat,lon} (rad)
    :param list r: vector in ECEF {x,y,z}
    :return: vector in local tangential coordinates {e,n,u}
    :rtype: list
    """
    E = xyz2enu(pos)
    e = [0.0] * 3
    matmul("NN", 3, 1, 3, E, r, e)
    return e


def enu2ecef(pos, e) -> list:
    """
    Transform local vector to ECEF coordinate.

    :param list pos: geodetic position {lat,lon} (rad)
    :param list e: vector in local tangential coordinates {e,n,u}
    :return: vector in ECEF {x,y,z}
    :rtype: list
    """
    E = xyz2enu(pos)
    r = [0.0] * 3
    matmul("TN", 3, 1, 3, E, e, r)
    return r


def screent(time: gtime_t, ts: gtime_t, te: gtime_t, tint: float) -> int:
    """
    Screen by time.

    :param gtime_t time: time
    :param gtime_t ts: time start (ts.time==0: no screening by ts)
    :param gtime_t te: time end (te.time==0: no screening by te)
    :param float tint: time interval (s) (0.0: no screen by tint)
    :return: 1: on condition, 0: not on condition
    :rtype: int
    """
    return int(
        (tint <= 0.0 or math.fmod(time2gpst(time)[0] + DTTOL, tint) <= DTTOL * 2.0)
        and (ts.time == 0 or timediff(time, ts) >= -DTTOL)
        and (te.time == 0 or timediff(time, te) < DTTOL)
    )


# files ----------------------------------------------------------------------
def expath(path: str, nmax: int = MAXEXFILE) -> list:
    """
    Expand wild-cards in a path.

    :param str path: file path to expand
    :param int nmax: max number of expanded file paths
    :return: expanded paths, sorted
    :rtype: list
    """
    if "*" not in path and "?" not in path:
        return [path]
    paths = sorted(glob.glob(path))[:nmax]
    return paths


def createdir(path: str):
    """
    Create directory.

    :param str path: file path to be saved
    """
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)


def _repstr(s: str, pat: str, rep: str) -> tuple:
    if pat in s:
        return s.replace(pat, rep), 1
    return s, 0


def reppath(path: str, time: gtime_t, rov: str, base: str) -> tuple:
    """
    Replace keywords in a path.

    :param str path: file path with keywords (%Y, %m, %d, %h, %H, %M, %S, %t, %n, %W,
        %D, %ha-%hd, %r and %b)
    :param gtime_t time: time (GPST) (time.time==0: not replaced)
    :param str rov: rover ID string ("": not replaced)
    :param str base: base station ID string ("": not replaced)
    :return: (status (1: keywords replaced, 0: no valid keyword in the path, -1: no
        valid time), path)
    :rtype: tuple
    """
    rpath = path
    stat = 0
    if "%" not in rpath:
        return 0, rpath
    if rov:
        rpath, s = _repstr(rpath, "%r", rov)
        stat |= s
    if base:
        rpath, s = _repstr(rpath, "%b", base)
        stat |= s
    if time.time != 0:
        ep = time2epoch(time)
        ep0 = [ep[0], 1, 1, 0, 0, 0]
        tow, week = time2gpst(time)
        dow = int(math.floor(tow / 86400.0))
        doy = int(math.floor(timediff(time, epoch2time(ep0)) / 86400.0)) + 1
        for pat, rep in (
            ("%ha", "%02d" % ((int(ep[3]) // 3) * 3)),
            ("%hb", "%02d" % ((int(ep[3]) // 6) * 6)),
            ("%hc", "%02d" % ((int(ep[3]) // 12) * 12)),
            ("%Y", "%04.0f" % ep[0]),
            ("%y", "%02.0f" % math.fmod(ep[0], 100.0)),
            ("%m", "%02.0f" % ep[1]),
            ("%d", "%02.0f" % ep[2]),
            ("%h", "%02.0f" % ep[3]),
            ("%M", "%02.0f" % ep[4]),
            ("%S", "%02.0f" % math.floor(ep[5])),
            ("%n", "%03d" % doy),
            ("%W", "%04d" % week),
            ("%D", "%d" % dow),
            ("%H", "%c" % (ord("a") + int(ep[3]))),
            ("%t", "%02d" % ((int(ep[4]) // 15) * 15)),
        ):
            rpath, s = _repstr(rpath, pat, rep)
            stat |= s
    else:
        for pat in (
            "%ha",
            "%hb",
            "%hc",
            "%Y",
            "%y",
            "%m",
            "%d",
            "%h",
            "%M",
            "%S",
            "%n",
            "%W",
            "%D",
            "%H",
            "%t",
        ):
            if pat in rpath:
                return -1, rpath
    return stat, rpath


def reppaths(
    path: str, nmax: int, ts: gtime_t, te: gtime_t, rov: str, base: str
) -> list:
    """
    Replace keywords in a path for each time between ts and te.

    :param str path: file path (see below)
    :param int nmax: max number of output file paths
    :param gtime_t ts: time start (GPST)
    :param gtime_t te: time end (GPST)
    :param str rov: rover ID string ("": not replaced)
    :param str base: base station ID string ("": not replaced)
    :return: replaced file paths
    :rtype: list
    """
    trace(3, "reppaths: path =%s nmax=%d rov=%s base=%s\n" % (path, nmax, rov, base))
    out = []
    if ts.time == 0 or te.time == 0 or timediff(ts, te) > 0.0:
        return out
    tint = 86400.0
    if "%S" in path or "%M" in path or "%t" in path:
        tint = 900.0
    elif "%h" in path or "%H" in path:
        tint = 3600.0
    tow, week = time2gpst(ts)
    time = gpst2time(week, math.floor(tow / tint) * tint)
    while timediff(time, te) <= 0.0 and len(out) < nmax:
        rp = reppath(path, time, rov, base)[1]
        if not out or rp != out[-1]:
            out.append(rp)
        time = timeadd(time, tint)
    for r in out:
        trace(3, "reppaths: rpath=%s\n" % r)
    return out


# geometry and models --------------------------------------------------------
def geodist(rs, rr, e) -> float:
    """
    Geometric distance.

    :param list rs: satellite position (ECEF at transmission) (m)
    :param list rr: receiver position (ECEF at reception) (m)
    :param list e: line-of-sight vector (ECEF), output
    :return: geometric distance (m) (0>:error/no satellite position)
    :rtype: float
    """
    if norm(rs, 3) < RE_WGS84:
        return -1.0
    for i in range(3):
        e[i] = rs[i] - rr[i]
    r = norm(e, 3)
    for i in range(3):
        e[i] /= r
    return r + OMGE * (rs[0] * rr[1] - rs[1] * rr[0]) / CLIGHT


def satazel(pos, e, azel=None) -> float:
    """
    Satellite azimuth/elevation angle.

    :param list pos: geodetic position {lat,lon,h} (rad,m)
    :param list e: unit vector from the receiver to the satellite (ECEF)
    :param azel: azimuth/elevation {az,el} (rad), output (None: no output)
    :type azel: list or None
    :return: elevation angle (rad)
    :rtype: float
    """
    az = 0.0
    el = PI / 2.0
    if pos[2] > -RE_WGS84:
        enu = ecef2enu(pos, e)
        az = 0.0 if dot2(enu, enu) < 1e-12 else math.atan2(enu[0], enu[1])
        if az < 0.0:
            az += 2 * PI
        el = math.asin(enu[2])
    if azel is not None:
        azel[0] = az
        azel[1] = el
    return el


def _sqrt0(x):
    return 0.0 if (x < 0.0 or math.isnan(x)) else math.sqrt(x)


def dops(ns: int, azel, elmin: float) -> list:
    """
    Dilution of precision.

    :param int ns: number of satellites
    :param list azel: azimuth/elevation angles (rad)
    :param float elmin: elevation cutoff angle (rad)
    :return: {GDOP, PDOP, HDOP, VDOP}
    :rtype: list
    """
    dop = [0.0] * 4
    H = []
    n = 0
    for i in range(min(ns, MAXSAT)):
        if azel[1 + i * 2] < elmin or azel[1 + i * 2] <= 0.0:
            continue
        cosel = math.cos(azel[1 + i * 2])
        sinel = math.sin(azel[1 + i * 2])
        H += [cosel * math.sin(azel[i * 2]), cosel * math.cos(azel[i * 2]), sinel, 1.0]
        n += 1
    if n < 4:
        return dop
    Q = [0.0] * 16
    matmul("NT", 4, 4, n, H, H, Q)
    if not matinv(Q, 4):
        dop[0] = _sqrt0(Q[0] + Q[5] + Q[10] + Q[15])
        dop[1] = _sqrt0(Q[0] + Q[5] + Q[10])
        dop[2] = _sqrt0(Q[0] + Q[5])
        dop[3] = _sqrt0(Q[10])
    return dop


_ION_DEFAULT = [
    0.1118e-07,
    -0.7451e-08,
    -0.5961e-07,
    0.1192e-06,
    0.1167e06,
    -0.2294e06,
    -0.1311e06,
    0.1049e07,
]


def ionmodel(t: gtime_t, ion, pos, azel) -> float:
    """
    Ionosphere model.

    :param gtime_t t: time (GPST)
    :param list ion: iono model parameters {a0,a1,a2,a3,b0,b1,b2,b3}
    :param list pos: receiver position {lat,lon,h} (rad,m)
    :param list azel: azimuth/elevation angle {az,el} (rad)
    :return: ionospheric delay (L1) (m)
    :rtype: float
    """
    if pos[2] < -1e3 or azel[1] <= 0:
        return 0.0
    if norm(ion, 8) <= 0.0:
        ion = _ION_DEFAULT
    psi = 0.0137 / (azel[1] / PI + 0.11) - 0.022
    phi = pos[0] / PI + psi * math.cos(azel[0])
    if phi > 0.416:
        phi = 0.416
    elif phi < -0.416:
        phi = -0.416
    lam = pos[1] / PI + psi * math.sin(azel[0]) / math.cos(phi * PI)
    phi += 0.064 * math.cos((lam - 1.617) * PI)
    tt = 43200.0 * lam + time2gpst(t)[0]
    tt -= math.floor(tt / 86400.0) * 86400.0
    f = 1.0 + 16.0 * math.pow(0.53 - azel[1] / PI, 3.0)
    amp = ion[0] + phi * (ion[1] + phi * (ion[2] + phi * ion[3]))
    per = ion[4] + phi * (ion[5] + phi * (ion[6] + phi * ion[7]))
    amp = 0.0 if amp < 0.0 else amp
    per = 72000.0 if per < 72000.0 else per
    x = 2.0 * PI * (tt - 50400.0) / per
    return (
        CLIGHT
        * f
        * (
            5e-9 + amp * (1.0 + x * x * (-0.5 + x * x / 24.0))
            if abs(x) < 1.57
            else 5e-9
        )
    )


def ionmapf(pos, azel) -> float:
    """
    Ionosphere mapping function.

    :param list pos: receiver position {lat,lon,h} (rad,m)
    :param list azel: azimuth/elevation angle {az,el} (rad)
    :return: ionospheric mapping function
    :rtype: float
    """
    if pos[2] >= HION:
        return 1.0
    return 1.0 / math.cos(
        math.asin(
            (RE_WGS84 + pos[2]) / (RE_WGS84 + HION) * math.sin(PI / 2.0 - azel[1])
        )
    )


def seliflc(optnf: int, sys: int) -> int:
    """
    Select iono-free linear combination (L1/L2 or L1/L5).

    :param int optnf: number of frequencies of the options
    :param int sys: satellite system (``SYS_???``)
    :return: index of the second frequency (1: L2, 2: L5)
    :rtype: int
    """
    return 1 if (optnf == 2 or sys == SYS_GLO) else 2


def tropmodel(  # pylint: disable=unused-argument
    time: gtime_t, pos, azel, humi: float
) -> float:
    """
    Troposphere model.

    :param gtime_t time: time
    :param list pos: receiver position {lat,lon,h} (rad,m)
    :param list azel: azimuth/elevation angle {az,el} (rad)
    :param float humi: relative humidity
    :return: tropospheric delay (m)
    :rtype: float
    """
    temp0 = 15.0
    if pos[2] < -100.0 or 1e4 < pos[2] or azel[1] <= 0:
        return 0.0
    hgt = 0.0 if pos[2] < 0.0 else pos[2]
    pres = 1013.25 * math.pow(1.0 - 2.2557e-5 * hgt, 5.2568)
    temp = temp0 - 6.5e-3 * hgt + 273.16
    e = 6.108 * humi * math.exp((17.15 * temp - 4684.0) / (temp - 38.45))
    z = PI / 2.0 - azel[1]
    trph = (
        0.0022768
        * pres
        / (1.0 - 0.00266 * math.cos(2.0 * pos[0]) - 0.00028 * hgt / 1e3)
        / math.cos(z)
    )
    trpw = 0.002277 * (1255.0 / temp + 0.05) * e / math.cos(z)
    return trph + trpw


# kalman filter / smoother --------------------------------------------------
def filter_(x, P, H, v, R, n: int, m: int, xp, Pp) -> int:
    """
    Kalman filter.

    :param list x: states
    :param numpy.ndarray P: covariance matrix of states (n x n)
    :param numpy.ndarray H: transpose of design matrix (n x m)
    :param v: innovations
    :type v: list or numpy.ndarray
    :param R: covariance matrix of measurement error (m x m)
    :type R: list or numpy.ndarray
    :param int n: number of items
    :param int m: number of rows or columns
    :param list xp: states vector after update (n x 1), output
    :param numpy.ndarray Pp: covariance matrix of states after update (n x n), output
    :return: status (0: ok,<0: error)
    :rtype: int
    """
    F = mat(n, m)
    Q = list(R[: m * m])
    K = mat(n, m)
    I = eye(n)
    xp[:n] = x[:n]
    matmul("NN", n, m, n, P, H, F)  # Q=H'*P*H+R
    matmul("TN", m, m, n, H, F, Q, 1)
    info = matinv(Q, m)
    if not info:
        matmul("NN", n, m, m, F, Q, K)  # K=P*H*Q^-1
        matmul("NN", n, 1, m, K, v, xp, 1)  # xp=x+K*v
        matmul("NT", n, n, m, K, H, I, -1)  # Pp=(I-K*H')*P
        matmul("NN", n, n, n, I, P, Pp)
    return info


def filter(x, P, H, v, R, n: int, m: int) -> int:  # pylint: disable=redefined-builtin
    """
    Kalman filter state update.

    x and P are updated in place.

    :param numpy.ndarray x: states, updated
    :param numpy.ndarray P: covariance matrix (list or numpy array), updated
    :param numpy.ndarray H: design matrix (transposed, column-major)
    :param v: innovations
    :type v: list or numpy.ndarray
    :param R: measurement error covariance matrix
    :type R: list or numpy.ndarray
    :param int n: number of states
    :param int m: number of measurements
    :return: status (0: ok, <0: error)
    :rtype: int
    """
    ix = [i for i in range(n) if x[i] != 0.0 and P[i + i * n] > 0.0]
    k = len(ix)
    x_ = [x[i] for i in ix]
    xp_ = mat(k, 1)
    Pa = np.asarray(P[: n * n], dtype=float).reshape(n, n)  # [col][row]
    ixa = np.array(ix, dtype=int)
    P_ = Pa[np.ix_(ixa, ixa)].reshape(-1) if k else np.zeros(0)
    Ha = np.asarray(H[: n * m], dtype=float).reshape(m, n)
    H_ = Ha[:, ixa].reshape(-1) if k else np.zeros(0)
    Pp_ = np.zeros(k * k)
    info = filter_(x_, P_, H_, v, R, k, m, xp_, Pp_)
    for a, i in enumerate(ix):
        x[i] = xp_[a]
    if k:
        Pa[np.ix_(ixa, ixa)] = np.asarray(Pp_).reshape(k, k)
        if isinstance(P, np.ndarray):
            P[: n * n] = Pa.reshape(-1)
        else:
            P[: n * n] = Pa.reshape(-1).tolist()
    return info


def smoother(xf, Qf, xb, Qb, n: int, xs, Qs) -> int:
    """
    Smoother.

    :param list xf: forward solutions (n x 1)
    :param list Qf: forward solutions covariance matrix (n x n)
    :param list xb: backward solutions (n x 1)
    :param list Qb: backward solutions covariance matrix (n x n)
    :param int n: number of solutions
    :param list xs: smoothed solutions (n x 1), output
    :param list Qs: smoothed solutions covariance matrix (n x n), output
    :return: status (0: ok,0>:error)
    :rtype: int
    """
    invQf = list(Qf[: n * n])
    invQb = list(Qb[: n * n])
    xx = mat(n, 1)
    info = -1
    if not matinv(invQf, n) and not matinv(invQb, n):
        for i in range(n * n):
            Qs[i] = invQf[i] + invQb[i]
        info = matinv(Qs, n)
        if not info:
            matmul("NN", n, 1, n, invQf, xf, xx)
            matmul("NN", n, 1, n, invQb, xb, xx, 1)
            matmul("NN", n, 1, n, Qs, xx, xs)
    return info


def matfprint(A, n: int, m: int, p: int, q: int, fp):
    """
    Print matrix.

    :param list A: matrix A (n x m)
    :param int n: number of items
    :param int m: number of rows or columns
    :param int p: total number of characters
    :param int q: number of characters below the decimal point
    :param file fp: file object
    """
    for i in range(n):
        for j in range(m):
            fp.write(" %*.*f" % (p, q, A[i + j * n]))
        fp.write("\n")


def setstr(src: str, n: int) -> str:
    """
    Copy a string without the trailing white space.

    :param str src: source string
    :param int n: maximum number of characters
    :return: copied string
    :rtype: str
    """
    s = src[:n]
    k = s.find("\0")
    if k >= 0:
        s = s[:k]
    return s.rstrip(" \r\n\t")


# leap seconds table ----------------------------------------------------------
def _read_leaps_text(lines) -> list:
    out = []
    for buff in lines:
        if len(out) >= MAXLEAPS:
            break
        buff = buff.split("#", 1)[0]
        v = buff.split()
        try:
            ep = [int(x) for x in v[:7]]
        except ValueError:
            continue
        if len(ep) < 7:
            continue
        out.append(tuple(ep))
    return out


def _read_leaps_usno(lines) -> list:
    months = [
        "JAN",
        "FEB",
        "MAR",
        "APR",
        "MAY",
        "JUN",
        "JUL",
        "AUG",
        "SEP",
        "OCT",
        "NOV",
        "DEC",
    ]
    ls = []
    for buff in lines:
        if len(ls) >= MAXLEAPS:
            break
        m = re.match(r"\s*(\d+)\s+(\S+)\s+(\d+)\s+=JD\s+(\S+)\s+TAI-UTC=\s+(\S+)", buff)
        if not m:
            continue
        y, month, d = int(m.group(1)), m.group(2), int(m.group(3))
        tai_utc = float(scan_floats(m.group(5), 1)[0])
        if y < 1980 or month not in months:
            continue
        ls.append((y, months.index(month) + 1, d, 0, 0, 0, int(19.0 - tai_utc)))
    return ls[::-1]


def read_leaps(file: str) -> int:
    """
    Read leap seconds table.

    :param str file: leap seconds table file
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    global leaps  # pylint: disable=global-statement
    try:
        with open(file, "r", encoding="latin-1") as fp:
            lines = fp.readlines()
    except OSError:
        return 0
    n = _read_leaps_text(lines) or _read_leaps_usno(lines)
    if not n:
        return 0
    leaps = n
    return 1


def time2sec(time: gtime_t) -> tuple:
    """
    Split a time into seconds of the day and the start of the day.

    :param gtime_t time: time
    :return: (seconds of the day (s), start of the day)
    :rtype: tuple
    """
    ep = time2epoch(time)
    sec = ep[3] * 3600.0 + ep[4] * 60.0 + ep[5]
    ep[3] = ep[4] = ep[5] = 0.0
    return sec, epoch2time(ep)


def utc2gmst(t: gtime_t, ut1_utc: float) -> float:
    """
    UTC to GMST.

    :param gtime_t t: time expressed in UTC
    :param float ut1_utc: UT1-UTC (s)
    :return: GMST (rad)
    :rtype: float
    """
    ep2000 = [2000, 1, 1, 12, 0, 0]
    tut = timeadd(t, ut1_utc)
    ut, tut0 = time2sec(tut)
    t1 = timediff(tut0, epoch2time(ep2000)) / 86400.0 / 36525.0
    t2 = t1 * t1
    t3 = t2 * t1
    gmst0 = 24110.54841 + 8640184.812866 * t1 + 0.093104 * t2 - 6.2e-6 * t3
    gmst = gmst0 + 1.002737909350795 * ut
    return math.fmod(gmst, 86400.0) * PI / 43200.0


def deg2dms(deg: float, ndec: int) -> list:
    """
    Convert degree to deg-min-sec.

    :param float deg: degree
    :param int ndec: number of decimals of second
    :return: angle {deg,min,sec}
    :rtype: list
    """
    sign = -1.0 if deg < 0.0 else 1.0
    a = abs(deg)
    unit = math.pow(0.1, ndec)
    dms = [0.0, 0.0, 0.0]
    dms[0] = math.floor(a)
    a = (a - dms[0]) * 60.0
    dms[1] = math.floor(a)
    a = (a - dms[1]) * 60.0
    dms[2] = math.floor(a / unit + 0.5) * unit
    if dms[2] >= 60.0:
        dms[2] = 0.0
        dms[1] += 1.0
        if dms[1] >= 60.0:
            dms[1] = 0.0
            dms[0] += 1.0
    dms[0] *= sign
    return dms


def dms2deg(dms) -> float:
    """
    Convert deg-min-sec to degree.

    :param list dms: degree-minute-second {deg,min,sec}
    :return: degree
    :rtype: float
    """
    sign = -1.0 if dms[0] < 0.0 else 1.0
    return sign * (abs(dms[0]) + dms[1] / 60.0 + dms[2] / 3600.0)


def covenu(pos, P) -> list:
    """
    Transform covariance to local tangential coordinate.

    :param list pos: geodetic position {lat,lon} (rad)
    :param list P: covariance in ECEF (3 x 3)
    :return: covariance in local tangential coordinates (3 x 3)
    :rtype: list
    """
    E = xyz2enu(pos)
    EP = mat(3, 3)
    Q = mat(3, 3)
    matmul("NN", 3, 3, 3, E, P, EP)
    matmul("NT", 3, 3, 3, EP, E, Q)
    return Q


def covecef(pos, Q) -> list:
    """
    Transform covariance in local tangential coordinates to ECEF.

    :param list pos: geodetic position {lat,lon} (rad)
    :param list Q: covariance in local tangential coordinates (3 x 3)
    :return: covariance in ECEF (3 x 3)
    :rtype: list
    """
    E = xyz2enu(pos)
    EQ = mat(3, 3)
    P = mat(3, 3)
    matmul("TN", 3, 3, 3, E, Q, EQ)
    matmul("NN", 3, 3, 3, EQ, E, P)
    return P


def _Rx(t):
    X = [0.0] * 9
    X[0] = 1.0
    X[4] = X[8] = math.cos(t)
    X[7] = math.sin(t)
    X[5] = -X[7]
    return X


def _Ry(t):
    X = [0.0] * 9
    X[4] = 1.0
    X[0] = X[8] = math.cos(t)
    X[2] = math.sin(t)
    X[6] = -X[2]
    return X


def _Rz(t):
    X = [0.0] * 9
    X[8] = 1.0
    X[0] = X[4] = math.cos(t)
    X[3] = math.sin(t)
    X[1] = -X[3]
    return X


_FC = (
    (134.96340251, 1717915923.2178, 31.8792, 0.051635, -0.00024470),
    (357.52910918, 129596581.0481, -0.5532, 0.000136, -0.00001149),
    (93.27209062, 1739527262.8478, -12.7512, -0.001037, 0.00000417),
    (297.85019547, 1602961601.2090, -6.3706, 0.006593, -0.00003169),
    (125.04455501, -6962890.2665, 7.4722, 0.007702, -0.00005939),
)


def ast_args(t: float) -> list:
    """
    Astronomical arguments {l,l',F,D,OMG}.

    :param float t: time
    :return: astronomical arguments (rad)
    :rtype: list
    """
    tt = [t, 0.0, 0.0, 0.0]
    for i in range(1, 4):
        tt[i] = tt[i - 1] * t
    f = [0.0] * 5
    for i in range(5):
        f[i] = _FC[i][0] * 3600.0
        for j in range(4):
            f[i] += _FC[i][j + 1] * tt[j]
        f[i] = math.fmod(f[i] * AS2R, 2.0 * PI)
    return f


_NUT = (
    (0, 0, 0, 0, 1, -6798.4, -171996, -174.2, 92025, 8.9),
    (0, 0, 2, -2, 2, 182.6, -13187, -1.6, 5736, -3.1),
    (0, 0, 2, 0, 2, 13.7, -2274, -0.2, 977, -0.5),
    (0, 0, 0, 0, 2, -3399.2, 2062, 0.2, -895, 0.5),
    (0, -1, 0, 0, 0, -365.3, -1426, 3.4, 54, -0.1),
    (1, 0, 0, 0, 0, 27.6, 712, 0.1, -7, 0.0),
    (0, 1, 2, -2, 2, 121.7, -517, 1.2, 224, -0.6),
    (0, 0, 2, 0, 1, 13.6, -386, -0.4, 200, 0.0),
    (1, 0, 2, 0, 2, 9.1, -301, 0.0, 129, -0.1),
    (0, -1, 2, -2, 2, 365.2, 217, -0.5, -95, 0.3),
    (-1, 0, 0, 2, 0, 31.8, 158, 0.0, -1, 0.0),
    (0, 0, 2, -2, 1, 177.8, 129, 0.1, -70, 0.0),
    (-1, 0, 2, 0, 2, 27.1, 123, 0.0, -53, 0.0),
    (1, 0, 0, 0, 1, 27.7, 63, 0.1, -33, 0.0),
    (0, 0, 0, 2, 0, 14.8, 63, 0.0, -2, 0.0),
    (-1, 0, 2, 2, 2, 9.6, -59, 0.0, 26, 0.0),
    (-1, 0, 0, 0, 1, -27.4, -58, -0.1, 32, 0.0),
    (1, 0, 2, 0, 1, 9.1, -51, 0.0, 27, 0.0),
    (-2, 0, 0, 2, 0, -205.9, -48, 0.0, 1, 0.0),
    (-2, 0, 2, 0, 1, 1305.5, 46, 0.0, -24, 0.0),
    (0, 0, 2, 2, 2, 7.1, -38, 0.0, 16, 0.0),
    (2, 0, 2, 0, 2, 6.9, -31, 0.0, 13, 0.0),
    (2, 0, 0, 0, 0, 13.8, 29, 0.0, -1, 0.0),
    (1, 0, 2, -2, 2, 23.9, 29, 0.0, -12, 0.0),
    (0, 0, 2, 0, 0, 13.6, 26, 0.0, -1, 0.0),
    (0, 0, 2, -2, 0, 173.3, -22, 0.0, 0, 0.0),
    (-1, 0, 2, 0, 1, 27.0, 21, 0.0, -10, 0.0),
    (0, 2, 0, 0, 0, 182.6, 17, -0.1, 0, 0.0),
    (0, 2, 2, -2, 2, 91.3, -16, 0.1, 7, 0.0),
    (-1, 0, 0, 2, 1, 32.0, 16, 0.0, -8, 0.0),
    (0, 1, 0, 0, 1, 386.0, -15, 0.0, 9, 0.0),
    (1, 0, 0, -2, 1, -31.7, -13, 0.0, 7, 0.0),
    (0, -1, 0, 0, 1, -346.6, -12, 0.0, 6, 0.0),
    (2, 0, -2, 0, 0, -1095.2, 11, 0.0, 0, 0.0),
    (-1, 0, 2, 2, 1, 9.5, -10, 0.0, 5, 0.0),
    (1, 0, 2, 2, 2, 5.6, -8, 0.0, 3, 0.0),
    (0, -1, 2, 0, 2, 14.2, -7, 0.0, 3, 0.0),
    (0, 0, 2, 2, 1, 7.1, -7, 0.0, 3, 0.0),
    (1, 1, 0, -2, 0, -34.8, -7, 0.0, 0, 0.0),
    (0, 1, 2, 0, 2, 13.2, 7, 0.0, -3, 0.0),
    (-2, 0, 0, 2, 1, -199.8, -6, 0.0, 3, 0.0),
    (0, 0, 0, 2, 1, 14.8, -6, 0.0, 3, 0.0),
    (2, 0, 2, -2, 2, 12.8, 6, 0.0, -3, 0.0),
    (1, 0, 0, 2, 0, 9.6, 6, 0.0, 0, 0.0),
    (1, 0, 2, -2, 1, 23.9, 6, 0.0, -3, 0.0),
    (0, 0, 0, -2, 1, -14.7, -5, 0.0, 3, 0.0),
    (0, -1, 2, -2, 1, 346.6, -5, 0.0, 3, 0.0),
    (2, 0, 2, 0, 1, 6.9, -5, 0.0, 3, 0.0),
    (1, -1, 0, 0, 0, 29.8, 5, 0.0, 0, 0.0),
    (1, 0, 0, -1, 0, 411.8, -4, 0.0, 0, 0.0),
    (0, 0, 0, 1, 0, 29.5, -4, 0.0, 0, 0.0),
    (0, 1, 0, -2, 0, -15.4, -4, 0.0, 0, 0.0),
    (1, 0, -2, 0, 0, -26.9, 4, 0.0, 0, 0.0),
    (2, 0, 0, -2, 1, 212.3, 4, 0.0, -2, 0.0),
    (0, 1, 2, -2, 1, 119.6, 4, 0.0, -2, 0.0),
    (1, 1, 0, 0, 0, 25.6, -3, 0.0, 0, 0.0),
    (1, -1, 0, -1, 0, -3232.9, -3, 0.0, 0, 0.0),
    (-1, -1, 2, 2, 2, 9.8, -3, 0.0, 1, 0.0),
    (0, -1, 2, 2, 2, 7.2, -3, 0.0, 1, 0.0),
    (1, -1, 2, 0, 2, 9.4, -3, 0.0, 1, 0.0),
    (3, 0, 2, 0, 2, 5.5, -3, 0.0, 1, 0.0),
    (-2, 0, 2, 0, 2, 1615.7, -3, 0.0, 1, 0.0),
    (1, 0, 2, 0, 0, 9.1, 3, 0.0, 0, 0.0),
    (-1, 0, 2, 4, 2, 5.8, -2, 0.0, 1, 0.0),
    (1, 0, 0, 0, 2, 27.8, -2, 0.0, 1, 0.0),
    (-1, 0, 2, -2, 1, -32.6, -2, 0.0, 1, 0.0),
    (0, -2, 2, -2, 1, 6786.3, -2, 0.0, 1, 0.0),
    (-2, 0, 0, 0, 1, -13.7, -2, 0.0, 1, 0.0),
    (2, 0, 0, 0, 1, 13.8, 2, 0.0, -1, 0.0),
    (3, 0, 0, 0, 0, 9.2, 2, 0.0, 0, 0.0),
    (1, 1, 2, 0, 2, 8.9, 2, 0.0, -1, 0.0),
    (0, 0, 2, 1, 2, 9.3, 2, 0.0, -1, 0.0),
    (1, 0, 0, 2, 1, 9.6, -1, 0.0, 0, 0.0),
    (1, 0, 2, 2, 1, 5.6, -1, 0.0, 1, 0.0),
    (1, 1, 0, -2, 1, -34.7, -1, 0.0, 0, 0.0),
    (0, 1, 0, 2, 0, 14.2, -1, 0.0, 0, 0.0),
    (0, 1, 2, -2, 0, 117.5, -1, 0.0, 0, 0.0),
    (0, 1, -2, 2, 0, -329.8, -1, 0.0, 0, 0.0),
    (1, 0, -2, 2, 0, 23.8, -1, 0.0, 0, 0.0),
    (1, 0, -2, -2, 0, -9.5, -1, 0.0, 0, 0.0),
    (1, 0, 2, -2, 0, 32.8, -1, 0.0, 0, 0.0),
    (1, 0, 0, -4, 0, -10.1, -1, 0.0, 0, 0.0),
    (2, 0, 0, -4, 0, -15.9, -1, 0.0, 0, 0.0),
    (0, 0, 2, 4, 2, 4.8, -1, 0.0, 0, 0.0),
    (0, 0, 2, -1, 2, 25.4, -1, 0.0, 0, 0.0),
    (-2, 0, 2, 4, 2, 7.3, -1, 0.0, 1, 0.0),
    (2, 0, 2, 2, 2, 4.7, -1, 0.0, 0, 0.0),
    (0, -1, 2, 0, 1, 14.2, -1, 0.0, 0, 0.0),
    (0, 0, -2, 0, 1, -13.6, -1, 0.0, 0, 0.0),
    (0, 0, 4, -2, 2, 12.7, 1, 0.0, 0, 0.0),
    (0, 1, 0, 0, 2, 409.2, 1, 0.0, 0, 0.0),
    (1, 1, 2, -2, 2, 22.5, 1, 0.0, -1, 0.0),
    (3, 0, 2, -2, 2, 8.7, 1, 0.0, 0, 0.0),
    (-2, 0, 2, 2, 2, 14.6, 1, 0.0, -1, 0.0),
    (-1, 0, 0, 0, 2, -27.3, 1, 0.0, -1, 0.0),
    (0, 0, -2, 2, 1, -169.0, 1, 0.0, 0, 0.0),
    (0, 1, 2, 0, 1, 13.1, 1, 0.0, 0, 0.0),
    (-1, 0, 4, 0, 2, 9.1, 1, 0.0, 0, 0.0),
    (2, 1, 0, -2, 0, 131.7, 1, 0.0, 0, 0.0),
    (2, 0, 0, 2, 0, 7.1, 1, 0.0, 0, 0.0),
    (2, 0, 2, -2, 1, 12.8, 1, 0.0, -1, 0.0),
    (2, 0, -2, 0, 1, -943.2, 1, 0.0, 0, 0.0),
    (1, -1, 0, -2, 0, -29.3, 1, 0.0, 0, 0.0),
    (-1, 0, 0, 1, 1, -388.3, 1, 0.0, 0, 0.0),
    (-1, -1, 0, 2, 1, 35.0, 1, 0.0, 0, 0.0),
    (0, 1, 0, 1, 0, 27.3, 1, 0.0, 0, 0.0),
)


def nut_iau1980(t: float, f) -> tuple:
    """
    IAU 1980 nutation.

    :param float t: time
    :param int f: astronomical arguments (rad)
    :return: (nutation in longitude (rad), nutation in obliquity (rad))
    :rtype: tuple
    """
    dpsi = deps = 0.0
    for row in _NUT:
        ang = 0.0
        for j in range(5):
            ang += row[j] * f[j]
        dpsi += (row[6] + row[7] * t) * math.sin(ang)
        deps += (row[8] + row[9] * t) * math.cos(ang)
    dpsi *= 1e-4 * AS2R
    deps *= 1e-4 * AS2R
    return dpsi, deps


_eci_cache = {"t": gtime_t(), "U": [0.0] * 9, "gmst": 0.0}


def eci2ecef(tutc: gtime_t, erpv) -> tuple:
    """
    ECI to ECEF transformation matrix.

    :param gtime_t tutc: time in UTC
    :param list erpv: erp values {xp,yp,ut1_utc,lod} (rad,rad,s,s/d)
    :return: (transformation matrix, GMST (rad))
    :rtype: tuple
    """
    c = _eci_cache
    if abs(timediff(tutc, c["t"])) < 0.01:
        return list(c["U"]), c["gmst"]
    c["t"] = tutc.copy()
    ep2000 = [2000, 1, 1, 12, 0, 0]
    tgps = utc2gpst(tutc)
    t = (timediff(tgps, epoch2time(ep2000)) + 19.0 + 32.184) / 86400.0 / 36525.0
    t2 = t * t
    t3 = t2 * t
    f = ast_args(t)
    ze = (2306.2181 * t + 0.30188 * t2 + 0.017998 * t3) * AS2R
    th = (2004.3109 * t - 0.42665 * t2 - 0.041833 * t3) * AS2R
    z = (2306.2181 * t + 1.09468 * t2 + 0.018203 * t3) * AS2R
    eps = (84381.448 - 46.8150 * t - 0.00059 * t2 + 0.001813 * t3) * AS2R
    R = mat(3, 3)
    P = mat(3, 3)
    N = mat(3, 3)
    W = mat(3, 3)
    NP = mat(3, 3)
    U = mat(3, 3)
    matmul("NN", 3, 3, 3, _Rz(-z), _Ry(th), R)
    matmul("NN", 3, 3, 3, R, _Rz(-ze), P)
    dpsi, deps = nut_iau1980(t, f)
    matmul("NN", 3, 3, 3, _Rx(-eps - deps), _Rz(-dpsi), R)
    matmul("NN", 3, 3, 3, R, _Rx(eps), N)
    gmst = utc2gmst(tutc, erpv[2])
    gast = gmst + dpsi * math.cos(eps)
    gast += (0.00264 * math.sin(f[4]) + 0.000063 * math.sin(2.0 * f[4])) * AS2R
    matmul("NN", 3, 3, 3, _Ry(-erpv[0]), _Rx(-erpv[1]), W)
    matmul("NN", 3, 3, 3, W, _Rz(gast), R)
    matmul("NN", 3, 3, 3, N, P, NP)
    matmul("NN", 3, 3, 3, R, NP, U)
    c["U"] = U
    c["gmst"] = gmst
    return list(U), gmst


# antenna parameters ----------------------------------------------------------
def decodef(p: str, n: int, v) -> int:
    """
    Decode antenna parameter field.

    :param str p: text
    :param int n: maximum number of fields
    :param list v: values, output
    :return: number of fields read
    :rtype: int
    """
    for i in range(n):
        v[i] = 0.0
    i = 0
    for tok in p.split(" "):
        if not tok:
            continue
        if i >= n:
            break
        v[i] = _atof(tok) * 1e-3
        i += 1
    return i


def _atof(s: str) -> float:
    m = _FLT_RE.match(s)
    return float(m.group(1)) if m else 0.0


def addpcv(pcv, pcvs):
    """
    Add antenna parameter.

    :param pcv_t pcv: antenna parameters
    :param pcvs_t pcvs: antenna parameters
    """
    pcvs.pcv.append(pcv)
    pcvs.n = pcvs.nmax = len(pcvs.pcv)


def _fgets_lines(file: str):
    with open(file, "r", encoding="latin-1", newline="") as fp:
        data = fp.read()
    # fgets keeps '\n'; text mode on Windows maps CRLF to LF
    return data.replace("\r\n", "\n").splitlines(keepends=True)


def readngspcv(file: str, pcvs) -> int:
    """
    Read NGS antenna parameter file.

    :param str file: file path
    :param pcvs_t pcvs: antenna parameters
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    try:
        lines = _fgets_lines(file)
    except OSError:
        trace(2, "ngs pcv file open error: %s\n" % file)
        return 0
    n = 0
    pcv = pcv_t()
    neu = [0.0] * 3
    for buff in lines:
        buff = buff[:255]
        if len(buff) >= 62 and buff[61] == "|":
            continue
        if buff[0:1] != " ":
            n = 0
        n += 1
        if n == 1:
            pcv = pcv_t()
            pcv.type = setstr(buff, 61)
        elif n == 2:
            if decodef(buff, 3, neu) < 3:
                continue
            pcv.off[0][0] = neu[1]
            pcv.off[0][1] = neu[0]
            pcv.off[0][2] = neu[2]
        elif n == 3:
            tmp = [0.0] * 10
            decodef(buff, 10, tmp)
            pcv.var[0][0:10] = tmp
        elif n == 4:
            tmp = [0.0] * 9
            decodef(buff, 9, tmp)
            pcv.var[0][10:19] = tmp
        elif n == 5:
            if decodef(buff, 3, neu) < 3:
                continue
            pcv.off[1][0] = neu[1]
            pcv.off[1][1] = neu[0]
            pcv.off[1][2] = neu[2]
        elif n == 6:
            tmp = [0.0] * 10
            decodef(buff, 10, tmp)
            pcv.var[1][0:10] = tmp
        elif n == 7:
            tmp = [0.0] * 9
            decodef(buff, 9, tmp)
            pcv.var[1][10:19] = tmp
            addpcv(pcv, pcvs)
    return 1


def readantex(file: str, pcvs) -> int:
    """
    Read ANTEX file.

    :param str file: file path
    :param pcvs_t pcvs: antenna parameters
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "readantex: file=%s\n" % file)
    try:
        lines = _fgets_lines(file)
    except OSError:
        trace(2, "antex pcv file open error: %s\n" % file)
        return 0
    freqs = [1, 2, 5]
    freq = 0
    state = 0
    pcv = pcv_t()
    neu = [0.0] * 3
    for buff in lines:
        buff = buff[:255]
        lab = buff[60:]
        if len(buff) < 60 or "COMMENT" in lab:
            continue
        if "START OF ANTENNA" in lab:
            pcv = pcv_t()
            state = 1
        if "END OF ANTENNA" in lab:
            addpcv(pcv, pcvs)
            state = 0
        if not state:
            continue
        if "TYPE / SERIAL NO" in lab:
            pcv.type = setstr(buff, 20)
            pcv.code = setstr(buff[20:], 20)
            if len(pcv.code) == 3:
                pcv.sat = satid2no(pcv.code)
        elif "VALID FROM" in lab:
            t = str2time(buff, 0, 43)
            if t is not None:
                pcv.ts = t
        elif "VALID UNTIL" in lab:
            t = str2time(buff, 0, 43)
            if t is not None:
                pcv.te = t
        elif "START OF FREQUENCY" in lab:
            if not pcv.sat and buff[3:4] != "G":
                continue
            m = re.match(r"\s*([+-]?\d+)", buff[4:])
            if not m:
                continue
            f = int(m.group(1))
            if f in freqs:
                freq = freqs.index(f) + 1
            if satsys_(pcv.sat) == SYS_GAL and f == 7:
                freq = 2
        elif "END OF FREQUENCY" in lab:
            freq = 0
        elif "NORTH / EAST / UP" in lab:
            if freq < 1 or NFREQ < freq:
                continue
            if decodef(buff, 3, neu) < 3:
                continue
            pcv.off[freq - 1][0] = neu[0 if pcv.sat else 1]
            pcv.off[freq - 1][1] = neu[1 if pcv.sat else 0]
            pcv.off[freq - 1][2] = neu[2]
        elif "NOAZI" in buff:
            if freq < 1 or NFREQ < freq:
                continue
            var = pcv.var[freq - 1]
            i = decodef(buff[8:], 19, var)
            if i <= 0:
                continue
            while i < 19:
                var[i] = var[i - 1]
                i += 1
    return 1


def readpcv(file: str, pcvs) -> int:
    """
    Read antenna parameters.

    :param str file: antenna parameter file (ANTEX)
    :param pcvs_t pcvs: antenna parameters
    :return: status (1: ok, 0: file open error)
    :rtype: int
    """
    trace(3, "readpcv: file=%s\n" % file)
    k = file.rfind(".")
    ext = file[k:] if k >= 0 else ""
    if ext in (".atx", ".ATX"):
        return readantex(file, pcvs)
    return readngspcv(file, pcvs)


def searchpcv(sat: int, type_: str, time: gtime_t, pcvs):
    """
    Search antenna parameter.

    :param int sat: satellite number (0: receiver antenna)
    :param str type_: antenna type (for a receiver antenna)
    :param gtime_t time: time to search parameters
    :param pcvs_t pcvs: antenna parameters
    :return: antenna parameter (None: no antenna)
    :rtype: pcv_t or None
    """
    if sat:
        for pcv in pcvs.pcv[: pcvs.n]:
            if pcv.sat != sat:
                continue
            if pcv.ts.time != 0 and timediff(pcv.ts, time) > 0.0:
                continue
            if pcv.te.time != 0 and timediff(pcv.te, time) < 0.0:
                continue
            return pcv
    else:
        types = [t for t in type_.split(" ") if t][:2]
        if not types:
            return None
        for pcv in pcvs.pcv[: pcvs.n]:
            if all(t in pcv.type for t in types):
                return pcv
        for pcv in pcvs.pcv[: pcvs.n]:
            if not pcv.type.startswith(types[0]):
                continue
            trace(2, "pcv without radome is used type=%s\n" % type_)
            return pcv
    return None


def readpos(file: str, rcv: str, pos):
    """
    Read station positions.

    :param str file: station position file containing lat(deg) lon(deg) height(m) name
        in a line
    :param str rcv: receiver number (1: rover, 2: base)
    :param list pos: station position {lat,lon,h} (rad/m) (all 0 if search error),
        output
    """
    try:
        lines = _fgets_lines(file)
    except OSError:
        import sys

        sys.stderr.write("reference position file open error : %s\n" % file)
        return
    stas = []
    for buff in lines:
        if len(stas) >= 2048:
            break
        if buff[:1] in ("%", "#"):
            continue
        v = scan_floats(buff, 3)
        if len(v) < 3:
            continue
        m = re.match(r"\s*\S+\s+\S+\s+\S+\s+(\S+)", buff)
        if not m:
            continue
        stas.append((m.group(1)[:15], v))
    for name, v in stas:
        if not name.startswith(rcv):
            continue
        pos[0] = v[0] * D2R
        pos[1] = v[1] * D2R
        pos[2] = v[2]
        return
    pos[0] = pos[1] = pos[2] = 0.0


def readblq(file: str, sta: str, odisp) -> int:
    """
    Read ocean tide loading parameters from a BLQ file.

    :param str file: BLQ ocean tide loading parameter file
    :param str sta: station name
    :param list odisp: ocean tide loading parameters, output
    :return: status (1: ok, 0: file open error)
    :rtype: int
    """
    v = sta.split()
    if not v:
        return 0
    staname = v[0][:16].upper()
    try:
        lines = _fgets_lines(file)
    except OSError:
        trace(2, "blq file open error: file=%s\n" % file)
        return 0
    it = iter(lines)
    for buff in it:
        if buff.startswith("$$") or len(buff) < 2:
            continue
        w = buff[2:].split()
        if not w or w[0][:16].upper() != staname:
            continue
        n = 0
        for b in it:
            if b.startswith("$$"):
                continue
            vals = scan_floats(b, 11)
            if len(vals) < 11:
                continue
            for i in range(11):
                if n < 3:
                    odisp[0][i][n] = vals[i]
                else:
                    odisp[1][i][n - 3] = -vals[i]
            n += 1
            if n == 6:
                return 1
        break
    trace(2, "no otl parameters: sta=%s file=%s\n" % (sta, file))
    return 0


def readerp(file: str, erp) -> int:
    """
    Read earth rotation parameters.

    :param str file: IGS ERP file (IGS ERP ver.2)
    :param erp_t erp: earth rotation parameters, output
    :return: number of files read.
    :rtype: int
    """
    trace(3, "readerp: file=%s\n" % file)
    nr = 0
    for f in expath(file, MAXEXFILE):
        k = f.rfind(".")
        if k < 0:
            continue
        ext = f[k:]
        if ".erp" not in ext and ".ERP" not in ext:
            continue
        try:
            lines = _fgets_lines(f)
        except OSError:
            trace(2, "erp file open error: file=%s\n" % f)
            return 0
        state = 0
        taip = 0
        nerp = 0
        for buff in lines:
            buff = buff[:255]
            if "version 2" in buff or "VERSION 2" in buff:
                state = 1
                continue
            if state == 0:
                continue
            if state == 1:
                if any(
                    k_ in buff
                    for k_ in (
                        "MJD",
                        "mjd",
                        "Xpole",
                        "xpole",
                        "Ypole",
                        "ypole",
                        "UT1",
                        "ut1",
                        "UTC",
                        "utc",
                        "TAI",
                        "tai",
                        "LOD",
                        "lod",
                    )
                ):
                    taip = 1 if ("TAI" in buff or "tai" in buff) else 0
                    state = 2
                continue
            data = 0
            for ch in buff:
                if ch in "\r\n":
                    break
                if ch in ".-+ \t":
                    continue
                if ch < "0" or ch > "9":
                    data = 0
                    break
                data = 1
            if not data:
                continue
            v = scan_floats(buff, 14)
            if len(v) < 5:
                continue
            v += [0.0] * (14 - len(v))
            d = erpd_t()
            d.mjd = v[0]
            d.xp = v[1] * 1e-6 * AS2R
            d.yp = v[2] * 1e-6 * AS2R
            d.ut1_utc = v[3] * 1e-7
            if taip:
                ep = [2000, 1, 1, 12, 0, 0]
                tutc = timeadd(epoch2time(ep), (v[0] - 51544.5) * 86400.0)
                d.ut1_utc += timediff(utc2gpst(tutc), tutc) + 19
            d.lod = v[4] * 1e-7
            d.xpr = v[12] * 1e-6 * AS2R
            d.ypr = v[13] * 1e-6 * AS2R
            erp.data.append(d)
            erp.n = erp.nmax = len(erp.data)
            nerp += 1
        if nerp > 0:
            nr += 1
    return nr


def geterp(erp, time: gtime_t, erpv) -> int:
    """
    Get earth rotation parameter values.

    :param erp_t erp: earth rotation parameters
    :param gtime_t time: time (GPST)
    :param list erpv: earth rotation parameters {xp,yp,ut1_utc,lod} (rad,rad,s,s/d),
        output
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    ep = [2000, 1, 1, 12, 0, 0]
    if erp.n <= 0:
        return 0
    d = erp.data
    mjd = 51544.5 + (timediff(gpst2utc(time), epoch2time(ep))) / 86400.0
    if mjd <= d[0].mjd:
        day = mjd - d[0].mjd
        erpv[0] = d[0].xp + d[0].xpr * day
        erpv[1] = d[0].yp + d[0].ypr * day
        erpv[2] = d[0].ut1_utc - d[0].lod * day
        erpv[3] = d[0].lod
        return 1
    e = d[erp.n - 1]
    if mjd >= e.mjd:
        day = mjd - e.mjd
        erpv[0] = e.xp + e.xpr * day
        erpv[1] = e.yp + e.ypr * day
        erpv[2] = e.ut1_utc - e.lod * day
        erpv[3] = e.lod
        return 1
    j, k = 0, erp.n - 1
    while j < k - 1:
        i = (j + k) // 2
        if mjd < d[i].mjd:
            k = i
        else:
            j = i
    if d[j].mjd == d[j + 1].mjd:
        a = 0.5
    else:
        a = (mjd - d[j].mjd) / (d[j + 1].mjd - d[j].mjd)
    erpv[0] = (1.0 - a) * d[j].xp + a * d[j + 1].xp
    erpv[1] = (1.0 - a) * d[j].yp + a * d[j + 1].yp
    erpv[2] = (1.0 - a) * d[j].ut1_utc + a * d[j + 1].ut1_utc
    erpv[3] = (1.0 - a) * d[j].lod + a * d[j + 1].lod
    return 1


# sort / unique -----------------------------------------------------------------
def _galset(code: int) -> int:
    return 1 if code & ((1 << 8) | (1 << 1)) else 0


def _cmpeph(q1, q2) -> int:
    if q1.ttr.time != q2.ttr.time:
        return q1.ttr.time - q2.ttr.time
    if q1.toe.time != q2.toe.time:
        return q1.toe.time - q2.toe.time
    if q1.sat != q2.sat:
        return q1.sat - q2.sat
    if satsys_(q1.sat) == SYS_GAL:
        return _galset(q1.code) - _galset(q2.code)
    return 0


def uniqeph(nav):
    """
    Sort and unique ephemeris.

    :param nav_t nav: navigation data
    """
    if nav.n <= 0:
        return
    e = sorted(nav.eph[: nav.n], key=functools.cmp_to_key(_cmpeph))
    out = [e[0]]
    for x in e[1:]:
        j = out[-1]
        if x.sat != j.sat or x.toe.time != j.toe.time or x.iode != j.iode:
            out.append(x)
            continue
        if satsys_(x.sat) == SYS_GAL and _galset(x.code) != _galset(j.code):
            out.append(x)
    nav.eph = out
    nav.n = nav.nmax = len(out)


def uniqgeph(nav):
    """
    Sort and unique GLONASS ephemeris.

    :param nav_t nav: navigation data
    """
    if nav.ng <= 0:
        return
    g = sorted(nav.geph[: nav.ng], key=lambda q: (q.tof.time, q.toe.time, q.sat))
    out = [g[0]]
    for x in g:
        j = out[-1]
        if x.sat != j.sat or x.toe.time != j.toe.time or x.svh != j.svh:
            out.append(x)
    nav.geph = out
    nav.ng = nav.ngmax = len(out)


def uniqseph(nav):
    """
    Sort and unique SBAS ephemeris.

    :param nav_t nav: navigation data
    """
    if nav.ns <= 0:
        return
    g = sorted(nav.seph[: nav.ns], key=lambda q: (q.tof.time, q.t0.time, q.sat))
    out = [g[0]]
    for x in g:
        j = out[-1]
        if x.sat != j.sat or x.t0.time != j.t0.time:
            out.append(x)
    nav.seph = out
    nav.ns = nav.nsmax = len(out)


def uniqnav(nav):
    """
    Unique ephemeris.

    :param nav_t nav: navigation data
    """
    trace(3, "uniqnav: neph=%d ngeph=%d nseph=%d\n" % (nav.n, nav.ng, nav.ns))
    uniqeph(nav)
    uniqgeph(nav)
    uniqseph(nav)


def _cmpobs(q1, q2) -> int:
    tt = timediff(q1.time, q2.time)
    if abs(tt) > DTTOL:
        return -1 if tt < 0 else 1
    if q1.rcv != q2.rcv:
        return q1.rcv - q2.rcv
    return q1.sat - q2.sat


def sortobs(obs) -> int:
    """
    Sort and unique observation data.

    :param obs_t obs: observation data
    :return: number of epochs
    :rtype: int
    """
    trace(3, "sortobs: nobs=%d\n" % obs.n)
    if obs.n <= 0:
        return 0
    d = sorted(obs.data[: obs.n], key=functools.cmp_to_key(_cmpobs))
    out = [d[0]]
    for x in d:
        j = out[-1]
        if x.sat != j.sat or x.rcv != j.rcv or timediff(x.time, j.time) != 0.0:
            out.append(x)
    obs.data = out
    obs.n = obs.nmax = len(out)
    n = 0
    i = 0
    while i < obs.n:
        j = i + 1
        while j < obs.n:
            if timediff(obs.data[j].time, obs.data[i].time) > DTTOL:
                break
            j += 1
        i = j
        n += 1
    return n


def freeobs(obs):
    """
    Free observation data.

    :param obs_t obs: observation data
    """
    obs.data = []
    obs.n = obs.nmax = 0


def freenav(nav, opt: int):
    """
    Free navigation data.

    :param nav_t nav: navigation data
    :param int opt: option (or of followings) (0x01: gps/qzs ephemeris, 0x02: GLONASS
        ephemeris, 0x04: SBAS ephemeris, 0x08: precise ephemeris, 0x10: precise clock
        0x20: almanac, 0x40: TEC data)
    """
    if opt & 0x01:
        nav.eph = []
        nav.n = nav.nmax = 0
    if opt & 0x02:
        nav.geph = []
        nav.ng = nav.ngmax = 0
    if opt & 0x04:
        nav.seph = []
        nav.ns = nav.nsmax = 0
    if opt & 0x08:
        nav.peph = []
        nav.ne = nav.nemax = 0
    if opt & 0x10:
        nav.pclk = []
        nav.nc = nav.ncmax = 0
    if opt & 0x20:
        nav.alm = []
        nav.na = nav.namax = 0
    if opt & 0x40:
        nav.tec = []
        nav.nt = nav.ntmax = 0


def readnav(file: str, nav) -> int:
    """
    Read navigation data saved by savenav().

    :param str file: file path
    :param nav_t nav: navigation data
    :return: status (1: ok, 0: no file)
    :rtype: int
    """
    try:
        lines = _fgets_lines(file)
    except OSError:
        return 0
    while len(nav.eph) < MAXSAT:
        nav.eph.append(eph_t())
    while len(nav.geph) < MAXPRNGLO:
        nav.geph.append(geph_t())
    for buff in lines:
        if buff.startswith("IONUTC"):
            v = buff[7:].split(",")
            nav.ion_gps = [0.0] * 8
            nav.utc_gps = [0.0] * 8
            for i, x in enumerate(v[:13]):
                val = _atof(x)
                if i < 8:
                    nav.ion_gps[i] = val
                else:
                    nav.utc_gps[i - 8] = val
            continue
        if "," not in buff:
            continue
        sid, rest = buff.split(",", 1)
        sat = satid2no(sid)
        if not sat:
            continue
        f = rest.strip().split(",")
        sys, prn = satsys(sat)
        try:
            if sys == SYS_GLO:
                g = geph_t(sat)
                g.iode, g.frq, g.svh, g.flags, g.sva, g.age = [int(x) for x in f[0:6]]
                g.toe.time = int(f[6])
                g.tof.time = int(f[7])
                vals = [float(x) for x in f[8:20]]
                g.pos, g.vel, g.acc = vals[0:3], vals[3:6], vals[6:9]
                g.taun, g.gamn, g.dtaun = vals[9:12]
                nav.geph[prn - 1] = g
            else:
                e = eph_t(sat)
                e.iode, e.iodc, e.sva, e.svh = [int(x) for x in f[0:4]]
                e.toe.time, e.toc.time, e.ttr.time = [int(x) for x in f[4:7]]
                vals = [float(x) for x in f[7:28]]
                (
                    e.A,
                    e.e,
                    e.i0,
                    e.OMG0,
                    e.omg,
                    e.M0,
                    e.deln,
                    e.OMGd,
                    e.idot,
                    e.crc,
                    e.crs,
                    e.cuc,
                    e.cus,
                    e.cic,
                    e.cis,
                    e.toes,
                    e.fit,
                    e.f0,
                    e.f1,
                    e.f2,
                    e.tgd[0],
                ) = vals
                e.code, e.flag = int(f[28]), int(f[29])
                nav.eph[sat - 1] = e
        except (ValueError, IndexError):
            continue
    return 1


def savenav(file: str, nav) -> int:
    """
    Save navigation data to a file.

    :param str file: file path
    :param nav_t nav: navigation data
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    try:
        fp = open(file, "w", encoding="latin-1")
    except OSError:
        return 0
    with fp:
        for i in range(min(MAXSAT, len(nav.eph))):
            e = nav.eph[i]
            if e.ttr.time == 0:
                continue
            fp.write(
                ("%s,%d,%d,%d,%d,%d,%d,%d" + ",%.14E" * 21 + ",%d,%d\n")
                % (
                    satno2id(e.sat),
                    e.iode,
                    e.iodc,
                    e.sva,
                    e.svh,
                    e.toe.time,
                    e.toc.time,
                    e.ttr.time,
                    e.A,
                    e.e,
                    e.i0,
                    e.OMG0,
                    e.omg,
                    e.M0,
                    e.deln,
                    e.OMGd,
                    e.idot,
                    e.crc,
                    e.crs,
                    e.cuc,
                    e.cus,
                    e.cic,
                    e.cis,
                    e.toes,
                    e.fit,
                    e.f0,
                    e.f1,
                    e.f2,
                    e.tgd[0],
                    e.code,
                    e.flag,
                )
            )
        for i in range(min(MAXPRNGLO, len(nav.geph))):
            g = nav.geph[i]
            if g.tof.time == 0:
                continue
            fp.write(
                ("%s,%d,%d,%d,%d,%d,%d,%d,%d" + ",%.14E" * 12 + "\n")
                % (
                    satno2id(g.sat),
                    g.iode,
                    g.frq,
                    g.svh,
                    g.flags,
                    g.sva,
                    g.age,
                    g.toe.time,
                    g.tof.time,
                    g.pos[0],
                    g.pos[1],
                    g.pos[2],
                    g.vel[0],
                    g.vel[1],
                    g.vel[2],
                    g.acc[0],
                    g.acc[1],
                    g.acc[2],
                    g.taun,
                    g.gamn,
                    g.dtaun,
                )
            )
    return 1


def execcmd(args: list, stdin=None, stdout=None) -> int:
    """
    Run a program and wait for it to finish.

    Unlike the C execcmd(), the program is started without a shell, so
    characters in file names are never interpreted as shell syntax.

    :param list args: program name and arguments
    :param file stdin: file object for the standard input, or None
    :param file stdout: file object for the standard output, or None
    :return: exit status of the program (0: ok), -1 if it could not be started
    :rtype: int
    """
    try:
        return subprocess.run(  # nosec B603
            args,
            stdin=stdin,
            stdout=stdout,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).returncode
    except OSError as err:
        trace(2, "execcmd: %s error: %s\n" % (args[0], err))
        return -1


def _extract_tar(file: str, dir_: str):
    """
    Extract a tar archive, refusing members that would be written outside the
    target directory (absolute paths, "..", links) or that are special files.

    :param str file: tar file path
    :param str dir_: directory to extract to
    :raises tarfile.TarError: if the archive is damaged or has an unsafe member
    """
    with tarfile.open(file) as tf:
        if hasattr(tarfile, "data_filter"):
            tf.extractall(dir_, filter="data")
            return
        # Python versions without extraction filters
        root = os.path.realpath(dir_)
        for m in tf.getmembers():
            path = os.path.realpath(os.path.join(root, m.name))
            if not (m.isfile() or m.isdir()) or (
                os.path.commonpath([root, path]) != root
            ):
                raise tarfile.TarError("unsafe tar member: %s" % m.name)
        tf.extractall(dir_)  # nosec B202


# ionosphere / troposphere / antenna models ----------------------------------
def ionppp(  # pylint: disable=redefined-outer-name
    pos, azel, re: float, hion: float, posp
) -> float:
    """
    Ionospheric pierce point position.

    :param list pos: receiver position {lat,lon,h} (rad,m)
    :param list azel: azimuth/elevation angle {az,el} (rad)
    :param float re: earth radius (km)
    :param float hion: altitude of ionosphere (km)
    :param list posp: pierce point position {lat,lon,h} (rad,m), output
    :return: slant factor, the single-layer mapping function.
    :rtype: float
    """
    r = re + pos[2] / 1000.0
    rp = r / (re + hion) * math.cos(azel[1])
    ap = PI / 2.0 - azel[1] - math.asin(rp)
    sinap = math.sin(ap)
    tanap = math.tan(ap)
    cosaz = math.cos(azel[0])
    posp[0] = math.asin(
        math.sin(pos[0]) * math.cos(ap) + math.cos(pos[0]) * sinap * cosaz
    )
    if (pos[0] > 70.0 * D2R and tanap * cosaz > math.tan(PI / 2.0 - pos[0])) or (
        pos[0] < -70.0 * D2R and -tanap * cosaz > math.tan(PI / 2.0 + pos[0])
    ):
        posp[1] = pos[1] + PI - math.asin(sinap * math.sin(azel[0]) / math.cos(posp[0]))
    else:
        posp[1] = pos[1] + math.asin(sinap * math.sin(azel[0]) / math.cos(posp[0]))
    return 1.0 / math.sqrt(1.0 - rp * rp)


def _interpc(coef, lat: float) -> float:
    i = int(lat / 15.0)
    if i < 1:
        return coef[0]
    if i > 4:
        return coef[4]
    return coef[i - 1] * (1.0 - lat / 15.0 + i) + coef[i] * (lat / 15.0 - i)


def _mapf(el: float, a: float, b: float, c: float) -> float:
    sinel = math.sin(el)
    return (1.0 + a / (1.0 + b / (1.0 + c))) / (sinel + (a / (sinel + b / (sinel + c))))


_NMF_COEF = (
    (1.2769934e-3, 1.2683230e-3, 1.2465397e-3, 1.2196049e-3, 1.2045996e-3),
    (2.9153695e-3, 2.9152299e-3, 2.9288445e-3, 2.9022565e-3, 2.9024912e-3),
    (62.610505e-3, 62.837393e-3, 63.721774e-3, 63.824265e-3, 64.258455e-3),
    (0.0000000e-0, 1.2709626e-5, 2.6523662e-5, 3.4000452e-5, 4.1202191e-5),
    (0.0000000e-0, 2.1414979e-5, 3.0160779e-5, 7.2562722e-5, 11.723375e-5),
    (0.0000000e-0, 9.0128400e-5, 4.3497037e-5, 84.795348e-5, 170.37206e-5),
    (5.8021897e-4, 5.6794847e-4, 5.8118019e-4, 5.9727542e-4, 6.1641693e-4),
    (1.4275268e-3, 1.5138625e-3, 1.4572752e-3, 1.5007428e-3, 1.7599082e-3),
    (4.3472961e-2, 4.6729510e-2, 4.3908931e-2, 4.4626982e-2, 5.4736038e-2),
)
_NMF_AHT = (2.53e-5, 5.49e-3, 1.14e-3)


def nmf(time: gtime_t, pos, azel) -> tuple:
    """
    Niell mapping functions.

    :param gtime_t time: time
    :param list pos: geodetic position {lat,lon,h} (rad,m)
    :param list azel: azimuth/elevation angle {az,el} (rad)
    :return: (dry mapping function, wet mapping function)
    :rtype: tuple
    """
    el = azel[1]
    lat = pos[0] * R2D
    hgt = pos[2]
    if el <= 0.0:
        return 0.0, 0.0
    y = (time2doy(time) - 28.0) / 365.25 + (0.5 if lat < 0.0 else 0.0)
    cosy = math.cos(2.0 * PI * y)
    lat = abs(lat)
    ah = [0.0] * 3
    aw = [0.0] * 3
    for i in range(3):
        ah[i] = _interpc(_NMF_COEF[i], lat) - _interpc(_NMF_COEF[i + 3], lat) * cosy
        aw[i] = _interpc(_NMF_COEF[i + 6], lat)
    dm = (
        (1.0 / math.sin(el) - _mapf(el, _NMF_AHT[0], _NMF_AHT[1], _NMF_AHT[2]))
        * hgt
        / 1e3
    )
    return _mapf(el, ah[0], ah[1], ah[2]) + dm, _mapf(el, aw[0], aw[1], aw[2])


def tropmapf(time: gtime_t, pos, azel) -> tuple:
    """
    Tropospheric mapping functions (NMF).

    :param gtime_t time: time
    :param list pos: receiver position {lat,lon,h} (rad,m)
    :param list azel: azimuth/elevation angle {az,el} (rad)
    :return: (dry mapping function, wet mapping function)
    :rtype: tuple
    """
    if pos[2] < -1000.0 or pos[2] > 20000.0:
        return 0.0, 0.0
    return nmf(time, pos, azel)


def _interpvar(ang: float, var) -> float:
    a = ang / 5.0
    i = int(a)
    if i < 0:
        return var[0]
    if i >= 18:
        return var[18]
    return var[i] * (1.0 - a + i) + var[i + 1] * (a - i)


def antmodel(pcv, del_, azel, opt: int, dant):
    """
    Receiver antenna model.

    :param pcv_t pcv: antenna phase center parameters
    :param list del_: antenna delta {e,n,u} (m)
    :param list azel: azimuth/elevation for receiver {az,el} (rad)
    :param int opt: option (0: only offset, 1: offset+pcv)
    :param list dant: range offsets for each frequency (m), output
    """
    cosel = math.cos(azel[1])
    e = [math.sin(azel[0]) * cosel, math.cos(azel[0]) * cosel, math.sin(azel[1])]
    off = [0.0] * 3
    for i in range(NFREQ):
        for j in range(3):
            off[j] = pcv.off[i][j] + del_[j]
        dant[i] = -dot3(off, e) + (
            _interpvar(90.0 - azel[1] * R2D, pcv.var[i]) if opt else 0.0
        )


def antmodel_s(pcv, nadir: float, dant):
    """
    Satellite antenna model.

    :param pcv_t pcv: antenna phase center parameters
    :param float nadir: nadir angle for satellite (rad)
    :param list dant: range offsets for each frequency (m), output
    """
    for i in range(NFREQ):
        dant[i] = _interpvar(nadir * R2D * 5.0, pcv.var[i])


def _sunpos_eci(tutc: gtime_t, erpv) -> list:
    tut = timeadd(tutc, erpv[2])
    ep2000 = [2000, 1, 1, 12, 0, 0]
    t = timediff(tut, epoch2time(ep2000)) / 86400.0 / 36525.0
    ast_args(t)
    eps = 23.439291 - 0.0130042 * t
    sine = math.sin(eps * D2R)
    cose = math.cos(eps * D2R)
    Ms = 357.5277233 + 35999.05034 * t
    ls = (
        280.460
        + 36000.770 * t
        + 1.914666471 * math.sin(Ms * D2R)
        + 0.019994643 * math.sin(2.0 * Ms * D2R)
    )
    rs = AU * (
        1.000140612
        - 0.016708617 * math.cos(Ms * D2R)
        - 0.000139589 * math.cos(2.0 * Ms * D2R)
    )
    sinl = math.sin(ls * D2R)
    cosl = math.cos(ls * D2R)
    return [rs * cosl, rs * cose * sinl, rs * sine * sinl]


def _moonpos_eci(tutc: gtime_t, erpv) -> list:
    tut = timeadd(tutc, erpv[2])
    ep2000 = [2000, 1, 1, 12, 0, 0]
    t = timediff(tut, epoch2time(ep2000)) / 86400.0 / 36525.0
    f = ast_args(t)
    eps = 23.439291 - 0.0130042 * t
    sine = math.sin(eps * D2R)
    cose = math.cos(eps * D2R)
    sin = math.sin
    cos = math.cos
    lm = (
        218.32
        + 481267.883 * t
        + 6.29 * sin(f[0])
        - 1.27 * sin(f[0] - 2.0 * f[3])
        + 0.66 * sin(2.0 * f[3])
        + 0.21 * sin(2.0 * f[0])
        - 0.19 * sin(f[1])
        - 0.11 * sin(2.0 * f[2])
    )
    pm = (
        5.13 * sin(f[2])
        + 0.28 * sin(f[0] + f[2])
        - 0.28 * sin(f[2] - f[0])
        - 0.17 * sin(f[2] - 2.0 * f[3])
    )
    rm = RE_WGS84 / sin(
        (
            0.9508
            + 0.0518 * cos(f[0])
            + 0.0095 * cos(f[0] - 2.0 * f[3])
            + 0.0078 * cos(2.0 * f[3])
            + 0.0028 * cos(2.0 * f[0])
        )
        * D2R
    )
    sinl = sin(lm * D2R)
    cosl = cos(lm * D2R)
    sinp = sin(pm * D2R)
    cosp = cos(pm * D2R)
    return [
        rm * cosp * cosl,
        rm * (cose * cosp * sinl - sine * sinp),
        rm * (sine * cosp * sinl + cose * sinp),
    ]


def sunmoonpos(tutc: gtime_t, erpv, rsun=None, rmoon=None) -> float:
    """
    Sun and moon position in ECEF.

    :param gtime_t tutc: time (UTC)
    :param list erpv: earth rotation parameters {xp,yp,ut1_utc,lod} (rad,rad,s,s/d)
    :param rsun: sun position (ECEF) (m), output (None: no output)
    :type rsun: list or None
    :param rmoon: moon position (ECEF) (m), output (None: no output)
    :type rmoon: list or None
    :return: GMST (rad)
    :rtype: float
    """
    U, gmst = eci2ecef(tutc, erpv)
    if rsun is not None:
        rs = _sunpos_eci(tutc, erpv)
        matmul("NN", 3, 1, 3, U, rs, rsun)
    if rmoon is not None:
        rm = _moonpos_eci(tutc, erpv)
        matmul("NN", 3, 1, 3, U, rm, rmoon)
    return gmst


def rtk_uncompress(file: str) -> tuple:
    """
    Uncompress a file.

    gzip, zip and Z files and tar archives are uncompressed in Python. Hatanaka
    compressed files need the crx2rnx program.

    :param str file: input file
    :return: (status (-1: error, 0: not compressed, 1: uncompressed), uncompressed file
        path)
    :rtype: tuple
    """
    stat = 0
    tmpfile = file
    k = tmpfile.rfind(".")
    if k < 0:
        return 0, ""
    ext = tmpfile[k:]
    uncfile = ""
    if ext in (".z", ".Z", ".gz", ".GZ", ".zip", ".ZIP"):
        uncfile = tmpfile[:k]
        try:
            if ext in (".zip", ".ZIP"):
                with zipfile.ZipFile(tmpfile) as z:
                    name = z.namelist()[0]
                    with z.open(name) as src, open(uncfile, "wb") as dst:
                        shutil.copyfileobj(src, dst)
            elif ext in (".gz", ".GZ"):
                with gzip.open(tmpfile, "rb") as src, open(uncfile, "wb") as dst:
                    shutil.copyfileobj(src, dst)
            else:
                with open(uncfile, "wb") as dst:
                    stat = execcmd(["gzip", "-f", "-d", "-c", "--", tmpfile], None, dst)
                if stat:
                    raise OSError
        except (OSError, EOFError, zipfile.BadZipFile, IndexError):
            try:
                os.remove(uncfile)
            except OSError:
                pass
            return -1, ""
        tmpfile = uncfile
        stat = 1
    k = tmpfile.rfind(".")
    ext = tmpfile[k:] if k >= 0 else ""
    if ext == ".tar":
        uncfile = tmpfile[:k]
        try:
            _extract_tar(tmpfile, os.path.dirname(tmpfile) or ".")
        except (OSError, ValueError, tarfile.TarError):
            if stat:
                os.remove(tmpfile)
            return -1, ""
        if stat:
            os.remove(tmpfile)
        stat = 1
    elif k >= 0 and ((len(ext) > 3 and ext[3] in "dD") or ext in (".crx", ".CRX")):
        uncfile = (
            tmpfile[: k + 3] + ("O" if ext[3:4] == "D" else "o") + tmpfile[k + 4 :]
        )
        try:
            with open(tmpfile, "rb") as src, open(uncfile, "wb") as dst:
                ret = execcmd(["crx2rnx"], src, dst)
            if ret:
                raise OSError
        except OSError:
            try:
                os.remove(uncfile)
            except OSError:
                pass
            if stat:
                os.remove(tmpfile)
            return -1, ""
        if stat:
            os.remove(tmpfile)
        stat = 1
    return stat, uncfile


def getstapos(file: str, name: str, r) -> int:
    """
    Station position from file.

    :param str file: file path
    :param str name: name
    :param list r: station position (ECEF) (m), output
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "getstapos: file=%s name=%s\n" % (file, name))
    try:
        lines = _fgets_lines(file)
    except OSError:
        trace(1, "station position file open error: %s\n" % file)
        return 0
    state = 0
    n = 0
    posp = 0
    poss = [0.0] * 3
    for buff in lines:
        buff = buff[:255]
        if state == 0:
            if buff.startswith("%=SNX"):
                state = 1
                continue
            b = buff.split("%", 1)[0]
            pos = scan_floats(b, 3)
            m = re.match(r"\s*\S+\s+\S+\s+\S+\s+(\S+)", b)
            if len(pos) == 3 and m:
                sname = m.group(1)
                i = 0
                while i < len(sname) and i < len(name):
                    if sname[i].upper() != name[i].upper():
                        break
                    i += 1
                if i == len(sname) and i == len(name):
                    pos[0] *= D2R
                    pos[1] *= D2R
                    r[:3] = pos2ecef(pos)
                    return 1
                if i > 3 and (i == len(sname) or i == len(name)) and i > posp:
                    posp = i
                    poss = list(pos)
        if buff[:1] == "*":
            continue
        if buff.startswith("+SOLUTION/ESTIMATE"):
            state = 2
            continue
        if state != 2:
            continue
        if buff.startswith("-SOLUTION/ESTIMATE"):
            state = 1
            continue
        if len(buff) < 68:
            continue
        sname = setstr(buff[14:], 4)
        i = 0
        while i < 4 and i < len(sname) and i < len(name):
            if sname[i].upper() != name[i].upper():
                break
            i += 1
        if i < len(sname):
            continue
        if i < 4 and i < len(name):
            continue
        if buff[7:11] == "STAX":
            r[0] = str2num(buff, 47, 21)
            n |= 1
        if buff[7:11] == "STAY":
            r[1] = str2num(buff, 47, 21)
            n |= 2
        if buff[7:11] == "STAZ":
            r[2] = str2num(buff, 47, 21)
            n |= 4
        if n == 7:
            return 1
    if state == 0 and posp > 0:
        poss[0] *= D2R
        poss[1] *= D2R
        r[:3] = pos2ecef(poss)
        return 1
    trace(1, "no station position: %s %s\n" % (name, file))
    return 0


def settspan(ts, te):  # pylint: disable=unused-argument
    """
    Set the time span for the progress display (replaced by applications).

    :param gtime_t ts: start time (time.time == 0: no limit)
    :param gtime_t te: end time (time.time == 0: no limit)
    """


def settime(time):  # pylint: disable=unused-argument
    """
    Set the current time for the progress display (replaced by applications).

    :param gtime_t time: time
    """
