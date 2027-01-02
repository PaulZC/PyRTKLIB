"""
convrnx.py

Python port of convrnx.c (rtklibexplorer RTKLIB 2.5.1): RINEX translator
for RTCM and receiver raw data log.

Supported input formats: RTCM 3 and RINEX. RTCM 2 and the receiver raw
formats are used when the rtcm2 and rcvraw modules are available, and are
reported as unsupported otherwise.

Copyright (C) 2009-2020 T.Takasu, rtklibexplorer contributors (BSD-2-Clause).
Python port for PyRTKLIB.
"""

import copy
import math
import os

from pyrtklib.rtklib.rtklib_h import *  # pylint: disable=wildcard-import,unused-wildcard-import
from pyrtklib.rtklib.rtkcmn import (
    code2idx,
    code2obs,
    createdir,
    ecef2enu,
    ecef2pos,
    expath,
    formatstrs,
    getcodepri,
    gpst2time,
    norm,
    obs2code,
    reppath,
    satsys,
    satsys_,
    screent,
    showmsg,
    time2gpst,
    time2str,
    timeadd,
    timediff,
    trace,
)
from pyrtklib.rtklib.rtcm import CFile, free_rtcm, init_rtcm, input_rtcm3f, rtcm_t
from pyrtklib.rtklib.pntpos import pntpos
from pyrtklib.rtklib import rinex
from pyrtklib.rtklib.rinex import rnxcomment

NOUTFILE = 9
TSTARTMARGIN = 60.0
EVENT_STARTMOVE = 2
EVENT_NEWSITE = 3
EVENT_HEADER = 4
EVENT_EXTERNAL = 5

navsys = [SYS_GPS, SYS_GLO, SYS_GAL, SYS_QZS, SYS_SBS, SYS_CMP, SYS_IRN]

ver3code = [
    "00000000...0.0000000000000............................................",
    "00...........0....0..........44.4..........222...................444..",
    "0........0000..........0000000000...000...............................",
    "2.....22...22..222.....222......2422....................4444..........",
    "0......................000............................................",
    ".4...455.4.45....1.......41114..15....41111............444..44444...55",
    ".........................3......................3333333...............",
]
ver4code = [
    "00000000...0.0000000000000............................................",
    "00...........0....0..........00.0..........000...................000..",
    "0........0000..........00000000000..000...............................",
    "0.....000.000..000.....000......0000....................0000..........",
    "0......................000............................................",
    ".0....00...00....0.......0000...00....00000............000..00000...00",
    ".1.........1.............0......................00000001..............",
]

# PyRTKLIB extension: names for the message about dropped signals
_RNXVERS = (210, 211, 212, 300, 301, 302, 303, 304, 305, 400, 401, 402)
_SYSNAME = {
    SYS_GPS: "GPS",
    SYS_GLO: "GLO",
    SYS_GAL: "GAL",
    SYS_QZS: "QZS",
    SYS_SBS: "SBAS",
    SYS_CMP: "BDS",
    SYS_IRN: "NavIC",
}
_BANDNAME = {
    SYS_GPS: {"1": "L1", "2": "L2", "5": "L5"},
    SYS_GLO: {"1": "G1", "2": "G2", "3": "G3", "4": "G1a", "6": "G2a"},
    SYS_GAL: {"1": "E1", "5": "E5a", "6": "E6", "7": "E5b", "8": "E5ab"},
    SYS_QZS: {"1": "L1", "2": "L2", "5": "L5", "6": "L6"},
    SYS_SBS: {"1": "L1", "5": "L5"},
    SYS_CMP: {
        "1": "B1C",
        "2": "B1I",
        "5": "B2a",
        "6": "B3",
        "7": "B2I/B2b",
        "8": "B2ab",
    },
    SYS_IRN: {"1": "L1", "5": "L5", "9": "S"},
}


class stas_t:
    """Station list entry."""

    def __init__(self):
        self.staid = 0
        self.ts = gtime_t()
        self.te = gtime_t()
        self.sta = sta_t()
        self.next = None


class halfc_t:
    """Half-cycle ambiguity list entry."""

    def __init__(self):
        self.ts = gtime_t()
        self.te = gtime_t()
        self.stat = 0
        self.next = None


class strfile_t:
    """Stream file type."""

    def __init__(self):
        self.format = 0
        self.staid = -1
        self.ephsat = 0
        self.ephset = 0
        self.time = gtime_t()
        self.tstart = gtime_t()
        self.rtcm = rtcm_t()
        self.raw = None
        self.rnx = None
        self.stas = None
        self.slips = [[0] * (NFREQ + NEXOBS) for _ in range(MAXSAT)]
        self.halfc = [[None] * (NFREQ + NEXOBS) for _ in range(MAXSAT)]
        self.fp = None

    # pointers into the input decoder state (str->obs, str->nav, str->sta)
    def _dec(self):
        if self.format in (STRFMT_RTCM2, STRFMT_RTCM3):
            return self.rtcm
        if self.format == STRFMT_RINEX:
            return self.rnx
        return self.raw

    @property
    def obs(self):
        """
        Observation data of the decoder in use.

        :return: observation data
        :rtype: obs_t
        """
        return self._dec().obs

    @property
    def nav(self):
        """
        Navigation data of the decoder in use.

        :return: navigation data
        :rtype: nav_t
        """
        return self._dec().nav

    @property
    def sta(self):
        """
        Station parameters of the decoder in use.

        :return: station parameters
        :rtype: sta_t
        """
        return self._dec().sta


def convcode(rnxver: int, sys: int, type_: str) -> str:
    """
    Convert RINEX obs-type ver.3.

    :param int rnxver: RINEX version (x100)
    :param int sys: satellite system (``SYS_???``)
    :param str type_: type
    :return: RINEX 2 observation type
    :rtype: str
    """
    t = type_[1:]
    if rnxver >= 212 and sys in (SYS_GPS, SYS_QZS, SYS_SBS) and t == "1C":
        return type_[0] + "A"
    if rnxver >= 212 and sys in (SYS_GPS, SYS_QZS) and t in ("1S", "1L", "1X"):
        return type_[0] + "B"
    if rnxver >= 212 and sys in (SYS_GPS, SYS_QZS) and t in ("2S", "2L", "2X"):
        return type_[0] + "C"
    if rnxver >= 212 and sys == SYS_GLO and t == "1C":
        return type_[0] + "A"
    if rnxver >= 212 and sys == SYS_GLO and t == "2C":
        return type_[0] + "D"
    if sys == SYS_CMP and t in ("2I", "2Q", "2X"):
        return type_[0] + "2"
    if type_ in ("C1P", "C1W", "C1Y", "C1N"):
        return "P1"
    if type_ in ("C2P", "C2W", "C2Y", "C2N", "C2D"):
        return "P2"
    return type_[:2]


def _rcvraw():
    """receiver raw decoders (rcvraw.py) if available, else None"""
    try:
        from pyrtklib.rtklib import rcvraw
    except ImportError:
        return None
    return rcvraw


def _rtcm2():
    try:
        from pyrtklib.rtklib import (
            rtcm2,
        )
    except ImportError:
        return None
    return rtcm2


def _init_dec(s, opt: str) -> int:
    """(re)initialize the input decoder of a stream file"""
    format_ = s.format
    if format_ in (STRFMT_RTCM2, STRFMT_RTCM3):
        if format_ == STRFMT_RTCM2 and _rtcm2() is None:
            showmsg(f"input format not yet supported: {formatstrs[format_]}")
            return 0
        if not init_rtcm(s.rtcm):
            showmsg("init rtcm error")
            return 0
        s.rtcm.time = gtime_t()
        s.rtcm.opt = opt
    elif format_ <= MAXRCVFMT:
        rr = _rcvraw()
        if rr is None or not rr.supported(format_):
            showmsg(f"input format not yet supported: {formatstrs[format_]}")
            return 0
        if s.raw is None:
            s.raw = rr.raw_t()
        else:  # C: free_raw() then init_raw() on the same struct
            rr.free_raw(s.raw)
        if not rr.init_raw(s.raw, format_):
            showmsg("init raw error")
            return 0
        s.raw.time = gtime_t()
        s.raw.opt = opt
    elif format_ == STRFMT_RINEX:
        s.rnx = rinex.rnxctr_t()
        if not rinex.init_rnxctr(s.rnx):
            showmsg("init rnx error")
            return 0
        s.rnx.time = gtime_t()
        s.rnx.opt = opt
    else:
        return 0
    return 1


def gen_strfile(format_: int, opt: str):
    """
    Generate stream file.

    :param int format_: format (``STRFMT_???``)
    :param str opt: receiver or file dependent options
    :return: stream file
    :rtype: strfile_t
    """
    trace(3, "init_strfile:\n")
    s = strfile_t()
    s.format = format_
    if not _init_dec(s, opt):
        return None
    return s


def free_strfile(s):
    """
    Free stream file.

    :param strfile_t s: stream file
    """
    if s.format in (STRFMT_RTCM2, STRFMT_RTCM3):
        free_rtcm(s.rtcm)
    elif s.format == STRFMT_RINEX and s.rnx is not None:
        rinex.free_rnxctr(s.rnx)
    elif s.raw is not None:
        _rcvraw().free_raw(s.raw)


def input_strfile(s) -> int:
    """
    Input stream file.

    :param strfile_t s: stream file
    :return: status (-2: end of file, -1: error, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    type_ = 0
    if s.format == STRFMT_RTCM2:
        type_ = _rtcm2().input_rtcm2f(s.rtcm, s.fp)
        if type_ >= 1:
            s.time = s.rtcm.time.copy()
            s.ephsat = s.rtcm.ephsat
            s.ephset = s.rtcm.ephset
            s.staid = s.rtcm.staid
    elif s.format == STRFMT_RTCM3:
        type_ = input_rtcm3f(s.rtcm, s.fp)
        if type_ >= 1:
            s.time = s.rtcm.time.copy()
            s.ephsat = s.rtcm.ephsat
            s.ephset = s.rtcm.ephset
            s.staid = s.rtcm.staid
    elif s.format <= MAXRCVFMT:
        type_ = _rcvraw().input_rawf(s.raw, s.format, s.fp)
        if type_ >= 1:
            s.time = s.raw.time.copy()
            s.ephsat = s.raw.ephsat
            s.ephset = s.raw.ephset
            s.staid = 0
    elif s.format == STRFMT_RINEX:
        type_ = rinex.input_rnxctr(s.rnx, s.fp)
        if type_ >= 1:
            s.time = s.rnx.time.copy()
            s.ephsat = s.rnx.ephsat
            s.ephset = s.rnx.ephset
            s.staid = 0
    if not s.tstart.time and s.time.time:
        s.tstart = s.time
    return type_


def open_strfile(s, file: str) -> int:
    """
    Open stream file.

    :param strfile_t s: stream file
    :param str file: file path
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "open_strfile: file=%s\n" % file)
    if s.format in (STRFMT_RTCM2, STRFMT_RTCM3):
        try:
            s.fp = CFile(file)
        except OSError:
            showmsg(f"rtcm open error: {file}")
            return 0
        s.rtcm.time = s.time.copy()
    elif s.format <= MAXRCVFMT:
        try:
            s.fp = CFile(file)
        except OSError:
            showmsg(f"log open error: {file}")
            return 0
        s.raw.time = s.time.copy()
    elif s.format == STRFMT_RINEX:
        try:
            with open(file, "r", encoding="latin-1", newline="") as f:
                data = f.read()
        except OSError:
            showmsg(f"rinex open error: {file}")
            return 0
        s.fp = rinex._Reader(data)  # pylint: disable=protected-access
        if not rinex.open_rnxctr(s.rnx, s.fp):
            showmsg(f"no rinex file: {file}")
            s.fp = None
            return 0
        s.rnx.time = s.time.copy()
    return 1


def close_strfile(s):
    """
    Close stream file.

    :param strfile_t s: stream file
    """
    if s.fp is not None and hasattr(s.fp, "close"):
        s.fp.close()
    s.fp = None


def setopt_file(format_: int, paths, n: int, mask, opt):
    """
    Set format and files in RINEX options comments.

    :param int format_: format (``STRFMT_???``)
    :param list paths: paths
    :param int n: number of paths
    :param list mask: signal mask
    :param rnxopt_t opt: RINEX options
    """
    rnxcomment(opt, "format: %s" % formatstrs[format_])
    if opt.rcvopt:
        rnxcomment(opt, "options: %s" % opt.rcvopt)
    for j in range(n):
        if not mask[j]:
            continue
        rnxcomment(opt, "log: %s" % paths[j])


def unsetopt_file(opt):
    """
    Unset RINEX options comments.

    :param rnxopt_t opt: RINEX options
    """
    brk = 0
    i = MAXCOMMENT - 1
    while i >= 0 and not brk:
        if opt.comment[i]:
            if opt.comment[i].startswith("format: "):
                brk = 1
            opt.comment[i] = ""
        i -= 1


def sort_obstype(codes, types, n: int, sys: int):
    """
    Sort obs-types.

    :param list codes: observation codes
    :param list types: types
    :param int n: number of items
    :param int sys: satellite system (``SYS_???``)
    """
    for i in range(n - 1):
        for j in range(i + 1, n):
            idx1 = code2idx(navsys[sys], codes[i])
            idx2 = code2idx(navsys[sys], codes[j])
            pri1 = getcodepri(navsys[sys], codes[i], "")
            pri2 = getcodepri(navsys[sys], codes[j], "")
            if idx1 < idx2 or (idx1 == idx2 and pri1 >= pri2):
                continue
            codes[i], codes[j] = codes[j], codes[i]
            types[i], types[j] = types[j], types[i]


def setopt_obstype(codes, types, sys: int, opt):
    """
    Set obs-types in RINEX options.

    :param list codes: observation codes
    :param list types: types
    :param int sys: satellite system (``SYS_???``)
    :param rnxopt_t opt: RINEX options
    """
    type_str = "CLDS"
    opt.nobs[sys] = 0
    if not navsys[sys] & opt.navsys:
        return
    i = 0
    while codes[i]:
        c = codes[i]
        id_ = code2obs(c)
        idx = code2idx(navsys[sys], c)
        if not id_ or idx < 0:
            i += 1
            continue
        if not opt.freqtype & (1 << idx) or opt.mask[sys][c - 1] == "0":
            i += 1
            continue
        if opt.rnxver >= 400:
            ver = ver4code[sys][c - 1]
            if ver < "0" or ord(ver) > ord("0") + opt.rnxver - 400:
                i += 1
                continue
        elif opt.rnxver >= 300:
            ver = ver3code[sys][c - 1]
            if ver < "0" or ord(ver) > ord("0") + opt.rnxver - 300:
                i += 1
                continue
        for j in range(4):
            if not opt.obstype & (1 << j):
                continue
            if types is not None and not types[i] & (1 << j):
                continue
            t = type_str[j] + id_
            if t[0] == "C" and t[2:3] == "N":
                continue
            if opt.rnxver <= 299:
                t = convcode(opt.rnxver, navsys[sys], t)
                if t not in opt.tobs[0][: opt.nobs[0]] and opt.nobs[0] < MAXOBSTYPE:
                    opt.tobs[0][opt.nobs[0]] = t
                    opt.nobs[0] += 1
            elif opt.nobs[sys] < MAXOBSTYPE:
                opt.tobs[sys][opt.nobs[sys]] = t
                opt.nobs[sys] += 1
        i += 1


def rnxver_navsys(rnxver: int) -> int:
    """
    Satellite systems of a RINEX version.

    :param int rnxver: RINEX version (x100)
    :return: satellite systems (``SYS_???``)
    :rtype: int
    """
    sys_GRS = SYS_GPS | SYS_GLO | SYS_SBS
    if rnxver <= 210:
        return sys_GRS
    if rnxver <= 211:
        return sys_GRS | SYS_GAL
    if rnxver <= 212:
        return sys_GRS | SYS_GAL | SYS_CMP
    if rnxver <= 300:
        return sys_GRS | SYS_GAL
    if rnxver <= 301:
        return sys_GRS | SYS_GAL | SYS_CMP
    if rnxver <= 302:
        return sys_GRS | SYS_GAL | SYS_CMP | SYS_QZS
    return SYS_ALL


def rnxver_has(rnxver: int, sys: int, code: int) -> bool:
    """
    Test for a signal that can be written in a RINEX version.

    :param int rnxver: RINEX version (x100)
    :param int sys: satellite system (``SYS_???``)
    :param int code: observation code (``CODE_???``)
    :return: True if the RINEX version has the signal
    :rtype: bool
    """
    if not sys & rnxver_navsys(rnxver):
        return False
    if rnxver <= 210:
        return code2idx(sys, code) < 2
    if rnxver <= 299:
        return True
    table, base = (ver4code, 400) if rnxver >= 400 else (ver3code, 300)
    ver = table[navsys.index(sys)][code - 1]
    return "0" <= ver and ord(ver) <= ord("0") + rnxver - base


def dropped_signals(seen, opt) -> list:
    """
    Signals that the options ask for but that the RINEX version does not have.

    :param set seen: (satellite system, observation code) of the signals in the input
    :param rnxopt_t opt: RINEX options, as requested
    :return: list of (satellite system, observation code)
    :rtype: list
    """
    out = []
    for sys, code in sorted(seen, key=lambda x: (navsys.index(x[0]), code2obs(x[1]))):
        idx = code2idx(sys, code)
        if (
            idx >= 0
            and sys & opt.navsys
            and opt.freqtype & (1 << idx)
            and opt.mask[navsys.index(sys)][code - 1] != "0"
            and not rnxver_has(opt.rnxver, sys, code)
        ):
            out.append((sys, code))
    return out


def dropped_msg(opt) -> str:
    """
    Message about the signals that were left out of the observation file.

    :param rnxopt_t opt: RINEX options, after convrnx
    :return: message ("": no signals were left out)
    :rtype: str
    """
    if not opt.dropped:
        return ""
    names = []
    for sys, code in opt.dropped:
        obs = code2obs(code)
        band = _BANDNAME[sys].get(obs[0], "")
        if sys == SYS_CMP and obs[0] == "1" and obs[1] not in "DPX":
            band = "B1A"
        names.append(f"{_SYSNAME[sys]} {band} ({obs})")
    msg = f"RINEX {opt.rnxver / 100:.2f} does not have these signals, so they were "
    msg += "left out: " + ", ".join(names) + "."
    for ver in _RNXVERS:
        if ver > opt.rnxver and all(rnxver_has(ver, s, c) for s, c in opt.dropped):
            return msg + f" To keep them, use RINEX {ver / 100:.2f}."
    return msg


def setopt_phshift(opt):
    """
    Set phase shift in RINEX options (RINEX 3.04 A23).

    :param rnxopt_t opt: RINEX options
    """
    for i in range(RNX_NUMSYS):
        for j in range(opt.nobs[i]):
            if opt.tobs[i][j][0:1] != "L":
                continue
            code = obs2code(opt.tobs[i][j][1:])
            ns = navsys[i]
            if ns == SYS_GPS:
                if code in (CODE_L1S, CODE_L1L, CODE_L1X, CODE_L1P, CODE_L1W, CODE_L1N):
                    opt.shift[i][j] = 0.25
                elif code in (CODE_L2C, CODE_L2S, CODE_L2L, CODE_L2X, CODE_L5Q):
                    opt.shift[i][j] = -0.25
            elif ns == SYS_GLO:
                if code in (CODE_L1P, CODE_L2P, CODE_L3Q):
                    opt.shift[i][j] = 0.25
            elif ns == SYS_GAL:
                if code == CODE_L1C:
                    opt.shift[i][j] = 0.5
                elif code in (CODE_L5Q, CODE_L7Q, CODE_L8Q):
                    opt.shift[i][j] = -0.25
                elif code == CODE_L6C:
                    opt.shift[i][j] = -0.5
            elif ns == SYS_QZS:
                if code in (CODE_L1S, CODE_L1L, CODE_L1X):
                    opt.shift[i][j] = 0.25
                elif code in (CODE_L5Q, CODE_L5P):
                    opt.shift[i][j] = -0.25
            elif ns == SYS_CMP:
                if code in (CODE_L2P, CODE_L7Q, CODE_L6Q):
                    opt.shift[i][j] = -0.25
                elif code in (CODE_L1P, CODE_L5P, CODE_L7P):
                    opt.shift[i][j] = 0.25


def setopt_sta_list(s, opt):
    """
    Set station ID list to RINEX options comments.

    :param strfile_t s: stream file
    :param rnxopt_t opt: RINEX options
    """
    n = 0
    p = s.stas
    while p:
        n += 1
        p = p.next
    if n <= 1:
        return
    rnxcomment(
        opt, "%5s  %22s  %22s" % ("STAID", "TIME OF FIRST OBS", "TIME OF LAST OBS")
    )
    p = s.stas
    n -= 1
    while p and n >= 0:
        rnxcomment(
            opt, " %04d  %s  %s" % (p.staid, time2str(p.ts, 2), time2str(p.te, 2))
        )
        p = p.next
        n -= 1


def setopt_sta(s, opt):
    """
    Set station info in RINEX options.

    :param strfile_t s: stream file
    :param rnxopt_t opt: RINEX options
    """
    p = s.stas
    while p:
        if not p.next:
            break
        if opt.ts.time and timediff(p.next.te, opt.ts) < 0.0:
            break
        p = p.next
    if p and p.sta.name:
        sta = p.sta
        setopt_sta_list(s, opt)
    else:
        sta = s.sta
    if not opt.marker and not opt.markerno and not opt.markertype:
        opt.marker = sta.name
        opt.markerno = sta.markerno
        opt.markertype = sta.markertype
    if not opt.name[0] and not opt.name[1]:
        opt.name[0] = sta.observer
        opt.name[1] = sta.agency
    if not opt.rec[0] and not opt.rec[1] and not opt.rec[2]:
        opt.rec[0] = sta.recsno
        opt.rec[1] = sta.rectype
        opt.rec[2] = sta.recver
    if not opt.ant[0] and not opt.ant[1] and not opt.ant[2]:
        opt.ant[0] = sta.antsno
        opt.ant[1] = sta.antdes
        opt.ant[2] = "%d" % sta.antsetup if sta.antsetup else ""
    if not opt.autopos and norm(sta.pos, 3) > 0.0:
        opt.apppos = list(sta.pos[0:3])
    if norm(opt.antdel, 3) > 0.0:
        pass
    elif norm(sta.del_, 3) > 0.0:
        if not sta.deltype:
            opt.antdel = [sta.del_[2], sta.del_[0], sta.del_[1]]
        elif norm(sta.pos, 3) > 0.0:
            pos = ecef2pos(sta.pos)
            enu = ecef2enu(pos, sta.del_)
            opt.antdel = [enu[2], enu[0], enu[1]]
    else:
        opt.antdel = [sta.hgt, 0.0, 0.0]


def update_stas(s):
    """
    Update station list.

    :param strfile_t s: stream file
    """
    if not s.stas or s.stas.staid != s.staid:
        p = stas_t()
        p.staid = s.staid
        p.ts = s.time
        p.te = s.time
        p.next = s.stas
        s.stas = p
    else:
        s.stas.te = s.time


def update_stainf(s):
    """
    Update station info in station list.

    :param strfile_t s: stream file
    """
    if s.stas and s.stas.staid == s.staid:
        s.stas.sta = copy.deepcopy(s.sta)


def add_halfc(s, sat: int, idx: int, time) -> int:
    """
    Add half-cycle ambiguity list.

    :param s: stream file
    :param int sat: satellite number
    :param int idx: frequency index
    :param gtime_t time: time
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    p = halfc_t()
    p.ts = p.te = time
    p.stat = 0
    p.next = s.halfc[sat - 1][idx]
    s.halfc[sat - 1][idx] = p
    return 1


def update_halfc(s, obs):
    """
    Update half-cycle ambiguity.

    :param s: stream file
    :param obsd_t obs: observation data record
    """
    sat = obs.sat
    for i in range(NFREQ + NEXOBS):
        if obs.L[i] == 0.0:
            continue
        if not s.halfc[sat - 1][i]:
            add_halfc(s, sat, i, obs.time)
        h = s.halfc[sat - 1][i]
        if (obs.LLI[i] & LLI_SLIP) and not obs.LLI[i] & (LLI_HALFA | LLI_HALFS):
            h.stat = 0
        if obs.LLI[i] & LLI_HALFC:
            if h.stat == 0:
                h.ts = obs.time
            h.te = obs.time
            h.stat = 1
        elif h.stat == 1:
            if obs.LLI[i] & LLI_HALFA:
                h.stat = 2
            elif obs.LLI[i] & LLI_HALFS:
                h.stat = 3
            else:
                h.stat = 4
            add_halfc(s, sat, i, obs.time)


def resolve_halfc(s, data, n: int):
    """
    Resolve half-cycle ambiguity.

    :param s: stream file
    :param obsd_t data: observation data record
    :param int n: number of items
    """
    for i in range(n):
        sat = data[i].sat
        for j in range(NFREQ + NEXOBS):
            p = s.halfc[sat - 1][j]
            while p:
                if p.stat > 1 and not (
                    timediff(data[i].time, p.ts) < -DTTOL
                    or timediff(data[i].time, p.te) > DTTOL
                ):
                    if p.stat == 2:
                        data[i].L[j] += 0.5
                    elif p.stat == 3:
                        data[i].L[j] -= 0.5
                    data[i].LLI[j] &= ~LLI_HALFC
                p = p.next
            data[i].LLI[j] &= ~(LLI_HALFA | LLI_HALFS)


def scan_file(files, nf: int, opt, s, mask, seen=None) -> int:
    """
    Scan input files.

    :param list files: file paths
    :param int nf: number of files
    :param rnxopt_t opt: RINEX options
    :param strfile_t s: stream file
    :param list mask: signal mask
    :param seen: (satellite system, observation code) of the signals in the files,
        output
    :type seen: set or None
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    codes = [[0] * 33 for _ in range(RNX_NUMSYS)]
    types = [[0] * 33 for _ in range(RNX_NUMSYS)]
    n = [0] * RNX_NUMSYS
    c = 0
    abort = 0
    sysidx = {navsys[l]: l for l in range(RNX_NUMSYS)}
    for m in range(nf):
        if abort:
            break
        if not open_strfile(s, files[m]):
            continue
        while True:
            type_ = input_strfile(s)
            if type_ < -1:
                break
            if opt.ts.time and timediff(s.time, opt.ts) < -opt.ttol:
                continue
            if opt.te.time and timediff(s.time, opt.te) > -opt.ttol:
                break
            mask[m] = 1
            if type_ == 1:
                obs = s.obs
                for i in range(obs.n):
                    d = obs.data[i]
                    sys = satsys_(d.sat)
                    if not sys & opt.navsys:
                        if seen is not None and sys in sysidx:
                            for j in range(NFREQ + NEXOBS):
                                if d.code[j] and (d.P[j] != 0.0 or d.L[j] != 0.0):
                                    seen.add((sys, d.code[j]))
                        continue
                    l = sysidx.get(sys)
                    if l is None:
                        continue
                    cl = codes[l]
                    for j in range(NFREQ + NEXOBS):
                        cc = d.code[j]
                        if cc == CODE_NONE:
                            continue
                        k = 0
                        while k < n[l]:
                            if cl[k] == cc:
                                break
                            k += 1
                        if k >= n[l] and n[l] < 32:
                            cl[n[l]] = cc
                            n[l] += 1
                        if k < n[l]:
                            if d.P[j] != 0.0:
                                types[l][k] |= 1
                            if d.L[j] != 0.0:
                                types[l][k] |= 2
                            if d.D[j] != 0.0:
                                types[l][k] |= 4
                            if d.SNR[j] != 0:
                                types[l][k] |= 8
                    if opt.halfcyc:
                        update_halfc(s, d)
                update_stas(s)
            elif type_ == 5:
                update_stainf(s)
            c += 1
            if c % 11:
                continue
            msg = "scanning: %s %s%s%s%s%s%s%s" % (
                time2str(s.time, 0),
                "G" if n[0] else "",
                "R" if n[1] else "",
                "E" if n[2] else "",
                "J" if n[3] else "",
                "S" if n[4] else "",
                "C" if n[5] else "",
                "I" if n[6] else "",
            )
            abort = showmsg(msg)
            if abort:
                break
        close_strfile(s)
    showmsg("")
    if abort:
        trace(2, "aborted in scan\n")
        return 0
    for i in range(RNX_NUMSYS):
        if seen is not None:
            for j in range(n[i]):
                if types[i][j]:
                    seen.add((navsys[i], codes[i][j]))
        sort_obstype(codes[i], types[i], n[i], i)
        setopt_obstype(codes[i], types[i], i, opt)
    setopt_sta(s, opt)
    if opt.phshift:
        setopt_phshift(opt)
    nav = s.nav
    for i in range(nav.n):
        nav.eph[i] = eph_t(0, -1, -1)
    for i in range(nav.ng):
        sys, prn = satsys(nav.geph[i].sat)
        if sys != SYS_GLO:
            continue
        nav.glo_fcn[prn - 1] = nav.geph[i].frq + 8
        nav.geph[i] = geph_t(0, -1)
    for i in range(nav.ns):
        nav.seph[i] = seph_t()
    return 1


_HEADERS = [
    rinex.outrnxobsh,
    rinex.outrnxnavh,
    rinex.outrnxgnavh,
    rinex.outrnxhnavh,
    rinex.outrnxqnavh,
    rinex.outrnxlnavh,
    rinex.outrnxcnavh,
    rinex.outrnxinavh,
]


def write_header(ofp, idx: int, opt, nav):
    """
    Write RINEX header.

    :param list ofp: output file objects
    :param int idx: index of the output file
    :param rnxopt_t opt: RINEX options
    :param nav_t nav: navigation data
    """
    if idx < len(_HEADERS):
        _HEADERS[idx](ofp[idx], opt, nav)


def openfile(ofp, files, file: str, opt, nav) -> int:
    """
    Open the output files and write the headers.

    :param list ofp: output file objects
    :param list files: file paths
    :param str file: file path
    :param rnxopt_t opt: RINEX options
    :param nav_t nav: navigation data
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    for i in range(NOUTFILE):
        if not files[i]:
            continue
        path = files[i]
        if path == file:
            path += "_"
        createdir(path)
        try:
            # text mode with platform newline, as C fopen(path,"w")
            ofp[i] = open(  # pylint: disable=consider-using-with
                path, "w", encoding="latin-1"
            )
        except OSError:
            showmsg(f"file open error: {path}")
            for k in range(i - 1, -1, -1):
                if ofp[k]:
                    ofp[k].close()
            return 0
        write_header(ofp, i, opt, nav)
    return 1


def closefile(ofp, opt, nav):
    """
    Close output files (header is rewritten first).

    :param list ofp: output file objects
    :param rnxopt_t opt: RINEX options
    :param nav_t nav: navigation data
    """
    for i in range(NOUTFILE):
        if not ofp[i]:
            continue
        ofp[i].seek(0)
        write_header(ofp, i, opt, nav)
        ofp[i].close()


def outrnxevent(fp, opt, time, event: int, stas, staid: int):
    """
    Output RINEX event.

    :param file fp: file object
    :param rnxopt_t opt: RINEX options
    :param gtime_t time: time
    :param int event: event flag
    :param list stas: stations
    :param int staid: station ID
    """
    w = 31 if opt.rnxver >= 300 else 28
    if event == EVENT_STARTMOVE:
        fp.write(" " * w + "%d%3d\n" % (event, 2))
        fp.write("%-60s%-20s\n" % ("EVENT: START MOVING ANTENNA", "COMMENT"))
        fp.write("%-60s%-20s\n" % (opt.marker, "MARKER NAME"))
    elif event == EVENT_NEWSITE:
        p = None
        q = stas
        while q:
            if q.staid == staid and timediff(time, q.te) <= 0.0:
                p = q
            q = q.next
        fp.write(" " * w + "%d%3d\n" % (event, 6))
        fp.write("%-60s%-20s\n" % ("EVENT: NEW SITE OCCUPATION", "COMMENT"))
        if not p:
            fp.write("%04d%56s%-20s\n" % (staid, "", "MARKER NAME"))
            return
        st = p.sta
        fp.write("%-60s%-20s\n" % (st.name, "MARKER NAME"))
        fp.write(
            "%-20.20s%-20.20s%-20.20s%-20s\n"
            % (st.recsno, st.rectype, st.recver, "REC # / TYPE / VERS")
        )
        fp.write(
            "%-20.20s%-20.20s%-20.20s%-20s\n"
            % (st.antsno, st.antdes, "", "ANT # / TYPE")
        )
        fp.write(
            "%14.4f%14.4f%14.4f%-18s%-20s\n"
            % (st.pos[0], st.pos[1], st.pos[2], "", "APPROX POSITION XYZ")
        )
        if norm(st.del_, 3) > 0.0:
            if not st.deltype:
                dl = [st.del_[2], st.del_[0], st.del_[1]]
            elif norm(st.pos, 3) > 0.0:
                enu = ecef2enu(ecef2pos(st.pos), st.del_)
                dl = [enu[2], enu[0], enu[1]]
            else:
                dl = [0.0, 0.0, 0.0]
        else:
            dl = [st.hgt, 0.0, 0.0]
        fp.write(
            "%14.4f%14.4f%14.4f%-18s%-20s\n"
            % (dl[0], dl[1], dl[2], "", "ANTENNA: DELTA H/E/N")
        )
    elif event == EVENT_EXTERNAL:
        from pyrtklib.rtklib.rtkcmn import (
            time2epoch,
        )

        ep = time2epoch(time)
        fp.write(
            "%s %02d %02.0f %02.0f %02.0f %02.0f %010.7f  %d%3d\n"
            % (
                ">" if opt.rnxver >= 300 else "",
                int(ep[0]) if opt.rnxver >= 300 else int(ep[0]) % 100,
                ep[1],
                ep[2],
                ep[3],
                ep[4],
                ep[5],
                event,
                1,
            )
        )
        fp.write("%-60s%-20s\n" % ("EXTERNAL EVENT", "COMMENT"))


def save_slips(s, data, n: int):
    """
    Save cycle slips.

    :param strfile_t s: stream file
    :param list data: observation data records
    :param int n: number of items
    """
    for i in range(n):
        d = data[i]
        for j in range(NFREQ + NEXOBS):
            if d.LLI[j] & LLI_SLIP:
                s.slips[d.sat - 1][j] = 1


def rest_slips(s, data, n: int):
    """
    Restore cycle slips.

    :param strfile_t s: stream file
    :param list data: observation data records
    :param int n: number of items
    """
    for i in range(n):
        d = data[i]
        for j in range(NFREQ + NEXOBS):
            if d.L[j] != 0.0 and s.slips[d.sat - 1][j]:
                d.LLI[j] |= LLI_SLIP
                s.slips[d.sat - 1][j] = 0


def screent_ttol(time, ts, te, tint: float, ttol: float) -> int:
    """
    Screen time with time tolerance.

    :param gtime_t time: time
    :param gtime_t ts: start time (time.time == 0: no limit)
    :param gtime_t te: end time (time.time == 0: no limit)
    :param float tint: time interval (s) (0: all)
    :param float ttol: time tolerance (s)
    :return: 1 if the time is in the range, otherwise 0
    :rtype: int
    """
    if ttol <= 0.0:
        ttol = DTTOL
    return int(
        (tint <= 0.0 or math.fmod(time2gpst(time)[0] + ttol, tint) <= ttol * 2.0)
        and (ts.time == 0 or timediff(time, ts) >= -ttol)
        and (te.time == 0 or timediff(time, te) < ttol)
    )


def convobs(ofp, opt, s, n, tend, staid):
    """
    Convert observation data.

    :param list ofp: output file objects
    :param rnxopt_t opt: RINEX options
    :param strfile_t s: stream file
    :param list n: output counts by message type
    :param list tend: time of the last output, as a one-element list
    :param list staid: current station ID, as a one-element list
    """
    obs = s.obs
    if not ofp[0] or obs.n <= 0:
        return
    time = obs.data[0].time
    if tend[0].time and timediff(time, tend[0]) < -opt.ttol:
        return
    tend[0] = time
    save_slips(s, obs.data, obs.n)
    if not screent_ttol(time, opt.ts, opt.te, opt.tint, opt.ttol):
        return
    rest_slips(s, obs.data, obs.n)
    if s.staid != staid[0]:
        if staid[0] >= 0:
            outrnxevent(ofp[0], opt, s.time, EVENT_NEWSITE, s.stas, s.staid)
            for i in range(obs.n):
                for j in range(NFREQ + NEXOBS):
                    if obs.data[i].L[j] != 0.0:
                        obs.data[i].LLI[j] |= LLI_SLIP
        staid[0] = s.staid
    if opt.halfcyc:
        resolve_halfc(s, obs.data, obs.n)
    if opt.sortsats:
        # qsort by satellite number (stable sort; qsort is not, but sats
        # within an epoch are unique)
        obs.data[0 : obs.n] = sorted(obs.data[0 : obs.n], key=lambda d: d.sat)
    rinex.outrnxobsb(ofp[0], opt, obs.data, obs.n, obs.flag)
    if obs.flag == 5:
        n[NOUTFILE + 1] += 1
    obs.flag = 0
    if opt.tstart.time == 0:
        opt.tstart = time
    opt.tend = time
    n[0] += 1


_DTOE = {
    SYS_GLO: MAXDTOE_GLO,
    SYS_GAL: MAXDTOE_GAL,
    SYS_QZS: MAXDTOE_QZS,
    SYS_CMP: MAXDTOE_CMP,
    SYS_IRN: MAXDTOE_IRN,
    SYS_SBS: MAXDTOE_SBS,
}


def convnav(ofp, opt, s, n):
    """
    Convert navigation data.

    :param list ofp: output file objects
    :param rnxopt_t opt: RINEX options
    :param strfile_t s: stream file
    :param list n: output counts by message type
    """
    sep_nav = opt.rnxver <= 299 or opt.sep_nav
    sat = s.ephsat
    set_ = s.ephset
    sys, prn = satsys(sat)
    if not sys & opt.navsys or opt.exsats[sat - 1]:
        return
    dtoe = _DTOE.get(sys, MAXDTOE)
    ts = opt.ts
    if ts.time != 0:
        ts = timeadd(ts, -dtoe)
    if not screent(s.time, ts, opt.te, 0.0):
        return
    nav = s.nav

    def eph():
        return nav.eph[sat - 1 + MAXSAT * set_]

    if sys == SYS_GPS:
        if ofp[1]:
            rinex.outrnxnavb(ofp[1], opt, eph())
            n[1] += 1
    elif sys == SYS_GLO:
        if ofp[1] and not sep_nav:
            rinex.outrnxgnavb(ofp[1], opt, nav.geph[prn - 1])
            n[1] += 1
        elif ofp[2] and sep_nav:
            rinex.outrnxgnavb(ofp[2], opt, nav.geph[prn - 1])
            n[2] += 1
    elif sys == SYS_SBS:
        if ofp[1] and not sep_nav:
            rinex.outrnxhnavb(ofp[1], opt, nav.seph[prn - MINPRNSBS])
            n[1] += 1
        elif ofp[3] and sep_nav:
            rinex.outrnxhnavb(ofp[3], opt, nav.seph[prn - MINPRNSBS])
            n[3] += 1
    else:
        k = {SYS_QZS: 4, SYS_GAL: 5, SYS_CMP: 6, SYS_IRN: 7}.get(sys)
        if k is None:
            return
        if ofp[1] and not sep_nav:
            rinex.outrnxnavb(ofp[1], opt, eph())
            n[1] += 1
        elif ofp[k] and sep_nav:
            rinex.outrnxnavb(ofp[k], opt, eph())
            n[k] += 1


def convsbs(ofp, opt, s, n, tend, k=1):
    """
    Convert an SBAS message.

    :param list ofp: output file objects
    :param rnxopt_t opt: RINEX options
    :param strfile_t s: stream file
    :param list n: output counts by message type
    :param list tend: time of the last output, as a one-element list
    :param int k: index in tend
    """
    from pyrtklib.rtklib.rtkcmn import satno
    from pyrtklib.rtklib.sbas import (
        _sbs_seph_table,
        sbsoutmsg,
        sbsupdatecorr,
    )

    sep_nav = opt.rnxver <= 299 or opt.sep_nav
    msg = s.raw.sbsmsg
    time = gpst2time(msg.week, msg.tow)
    if not screent(time, opt.ts, opt.te, 0.0):
        return
    # avoid duplicated data by multiple files handover
    if tend[k].time and timediff(time, tend[k]) < -opt.ttol:
        return
    tend[k] = time
    prn = msg.prn
    if MINPRNSBS <= prn <= MAXPRNSBS:
        sys = SYS_SBS
    elif MINPRNQZS_S <= prn <= MAXPRNQZS_S:
        sys = SYS_QZS
        prn += 10
    else:
        trace(2, "sbas message satellite error: prn=%d\n" % prn)
        return
    sat = satno(sys, prn)
    if not sat or opt.exsats[sat - 1] == 1:
        return
    if ofp[NOUTFILE - 1]:
        sbsoutmsg(ofp[NOUTFILE - 1], msg)
        n[NOUTFILE - 1] += 1
    if (opt.navsys & SYS_SBS) and sbsupdatecorr(msg, s.nav) == 9:
        if ofp[1] and not sep_nav:
            rinex.outrnxhnavb(ofp[1], opt, _sbs_seph_table(s.nav)[prn - MINPRNSBS])
            n[1] += 1
        elif ofp[3] and sep_nav:
            rinex.outrnxhnavb(ofp[3], opt, _sbs_seph_table(s.nav)[prn - MINPRNSBS])
            n[3] += 1


def setopt_apppos(s, opt):
    """
    Set the approximate position in the RINEX options by point positioning with the
    current observation data.

    :param strfile_t s: stream file
    :param rnxopt_t opt: RINEX options
    """
    prcopt = prcopt_default()
    prcopt.navsys = opt.navsys
    sol = sol_t()
    stat, msg = pntpos(s.obs.data, s.obs.n, s.nav, prcopt, sol)
    if not stat:
        trace(2, f"point position error ({msg})\n")
        return
    opt.apppos = list(sol.rr[0:3])


def showstat(sess: int, ts, te, n) -> int:
    """
    Show conversion status.

    :param int sess: session number (0: single session)
    :param gtime_t ts: start time (time.time == 0: no limit)
    :param gtime_t te: end time (time.time == 0: no limit)
    :param list n: output counts by message type
    :return: abort status (1: abort, 0: continue)
    :rtype: int
    """
    type_ = "ONGHQLCISET"
    msg = ""
    if sess > 0:
        msg += "(%d) " % sess
    if ts.time != 0:
        msg += time2str(ts, 0)
    if te.time != 0 and timediff(te, ts) > 0.9:
        msg += "-" + time2str(te, 0)[5:]
    msg += ": "
    for i in range(NOUTFILE + 2):
        if n[i] == 0:
            continue
        msg += "%c=%d%s" % (type_[i], n[i], " " if i < NOUTFILE + 1 else "")
    return showmsg(msg)


def convrnx_s(sess: int, format_: int, opt, file: str, ofile, seen=None) -> int:
    """
    RINEX converter for single-session.

    :param int sess: session number (0: single session)
    :param int format_: format (``STRFMT_???``)
    :param rnxopt_t opt: RINEX options
    :param str file: file path
    :param list ofile: output file paths
    :param seen: (satellite system, observation code) of the signals in the files,
        output
    :type seen: set or None
    :return: status (1: ok, 0: error, -1: aborted)
    :rtype: int
    """
    ofp = [None] * NOUTFILE
    tend = [gtime_t(), gtime_t(), gtime_t()]
    n = [0] * (NOUTFILE + 2)
    staid = [-1]
    abort = 0
    staname = opt.staid if opt.staid else "0000"

    stat, path = reppath(file, opt.ts, staname, "")
    if stat < 0:
        showmsg(f"no time for input file: {file}")
        return 0
    epath = expath(path, MAXEXFILE)
    nf = len(epath)
    if nf <= 0:
        showmsg(f"no input file: {path}")
        return 0
    mask = [0] * nf
    s = gen_strfile(format_, opt.rcvopt)
    if s is None:
        return 0
    if format_ in (STRFMT_RTCM2, STRFMT_RTCM3, STRFMT_RT17):
        s.time = opt.trtcm
    elif opt.ts.time:
        s.time = timeadd(opt.ts, -1.0)
    for i in range(MAXPRNGLO):
        s.nav.glo_fcn[i] = opt.glofcn[i]
    if not scan_file(epath, nf, opt, s, mask, seen):
        free_strfile(s)
        return 0
    setopt_file(format_, epath, nf, mask, opt)

    paths = []
    for i in range(NOUTFILE):
        stat, p = reppath(ofile[i], opt.ts if opt.ts.time else s.tstart, staname, "")
        if stat < 0:
            showmsg(f"no time for output path: {ofile[i]}")
            free_strfile(s)
            return 0
        paths.append(p)
    if not openfile(ofp, paths, path, opt, s.nav):
        free_strfile(s)
        return 0
    s.time = s.tstart

    # reinitialize the input state for the conversion pass
    # NOTE: the GLONASS FCNs collected by scan_file() are kept. This matches
    # the output of the RTKCONV-EX 2.5.0 executable (carrier phase is output
    # for GLONASS satellites before their 1020 ephemeris is received); the
    # 2.5.1 source clears them here.
    glo_fcn = list(s.nav.glo_fcn)
    free_strfile(s)
    if not _init_dec(s, opt.rcvopt):
        showmsg("reinit input error")
        return 0
    if opt.keepfcn:
        s.nav.glo_fcn = glo_fcn
    for i in range(MAXSAT):
        for j in range(NFREQ + NEXOBS):
            s.slips[i][j] = 0

    for i in range(nf):
        if abort:
            break
        if not mask[i]:
            continue
        if not open_strfile(s, epath[i]):
            continue
        j = 0
        while True:
            type_ = input_strfile(s)
            if type_ < -1:
                break
            if not j % 11:
                abort = showstat(sess, s.time, s.time, n)
                if abort:
                    break
            if opt.te.time and timediff(s.time, opt.te) > -opt.ttol:
                break
            if type_ == 1:
                convobs(ofp, opt, s, n, tend, staid)
            elif type_ == 2:
                convnav(ofp, opt, s, n)
            elif type_ == 3:
                convsbs(ofp, opt, s, n, tend, 1)
            elif type_ == -1:
                n[NOUTFILE] += 1
            if type_ == 1 and not opt.autopos and norm(opt.apppos, 3) <= 0.0:
                setopt_apppos(s, opt)
            j += 1
        close_strfile(s)

    closefile(ofp, opt, s.nav)
    for i in range(NOUTFILE):
        if ofp[i] and n[i] <= 0:
            try:
                os.remove(ofile[i])
            except OSError:
                pass
    showstat(sess, opt.tstart, opt.tend, n)
    unsetopt_file(opt)
    free_strfile(s)
    return -1 if abort else 1


def convrnx(format_: int, opt, file: str, ofile) -> int:
    """
    Convert a receiver log, RTCM or RINEX file to RINEX files.

    :param int format_: input format (STRFMT_RTCM2, STRFMT_RTCM3, receiver raw format or
        STRFMT_RINEX)
    :param rnxopt_t opt: RINEX options (tstart and tend are set from the converted data,
        and dropped from the signals that the RINEX version does not have)
    :param str file: input file path (wild-cards are expanded)
    :param list ofile: 9 output paths: obs, nav, gnav, hnav, qnav, lnav, cnav, inav and
        sbas ("": no output)
    :return: status (1: ok, 0: error, -1: aborted)
    :rtype: int
    """
    t0 = gtime_t()
    opt_ = opt.copy()
    opt.dropped = []
    seen = set()
    showmsg("")
    opt_.navsys &= rnxver_navsys(opt.rnxver)
    if opt.rnxver <= 210:
        opt_.freqtype &= 0x3

    if opt.ts.time == 0 or opt.te.time == 0 or opt.tunit <= 0.0:
        opt_.tstart = opt_.tend = t0
        stat = convrnx_s(0, format_, opt_, file, ofile, seen)
    elif timediff(opt.ts, opt.te) < 0.0:
        tu = opt.tunit if opt.tunit < 86400.0 else 86400.0
        tow, week = time2gpst(opt.ts)
        ts = tu * int(math.floor(tow / tu))
        stat = 1
        i = 0
        while True:
            opt_.ts = gpst2time(week, ts + i * tu)
            opt_.te = timeadd(opt_.ts, tu)
            if opt.trtcm.time:
                opt_.trtcm = timeadd(opt.trtcm, timediff(opt_.ts, opt.ts))
            if timediff(opt_.ts, opt.te) > -opt.ttol:
                break
            if timediff(opt_.ts, opt.ts) < 0.0:
                opt_.ts = opt.ts
            if timediff(opt_.te, opt.te) > 0.0:
                opt_.te = opt.te
            opt_.tstart = opt_.tend = t0
            stat = convrnx_s(i + 1, format_, opt_, file, ofile, seen)
            if stat < 0:
                break
            i += 1
    else:
        showmsg("no period")
        return 0
    opt.tstart = opt_.tstart
    opt.tend = opt_.tend
    opt.dropped = dropped_signals(seen, opt) if ofile[0] else []
    return stat
