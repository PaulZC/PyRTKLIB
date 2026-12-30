"""
rinex.py

Python port of rinex.c (rtklibexplorer RTKLIB 2.5.1): RINEX OBS/NAV/CLK
readers (readrnx, readrnxt, readrnxc, rnxctr), observation and navigation
file headers and bodies (RINEX 2.10 - 4.00 layouts as written by RTKLIB)
and rnxcomment().

Output functions take a text file object (anything with write()). Each
fprintf() of the C source maps to one write() so that output is
byte-identical to RTKLIB.

Copyright (C) 2007-2020 T.Takasu, rtklibexplorer contributors (BSD-2-Clause).
Python port for PyRTKLIB.
"""

import math
import os
import re

from pyrtklib.rtklib.rtklib_h import *  # pylint: disable=wildcard-import,unused-wildcard-import
from pyrtklib.rtklib.rtkcmn import (
    bdt2gpst,
    bdt2time,
    code2idx,
    code2obs,
    expath,
    f32,
    getcodepri,
    gpst2bdt,
    gpst2time,
    gpst2utc,
    norm,
    obs2code,
    rtk_uncompress,
    satid2no,
    satno,
    satsys,
    satsys_,
    screent,
    setstr,
    str2num,
    str2time,
    time2bdt,
    time2epoch,
    time2epoch_n,
    time2gpst,
    timeadd,
    timediff,
    timeget,
    trace,
    utc2gpst,
)

NAVEXP = "D"

navsys = [SYS_GPS, SYS_GLO, SYS_GAL, SYS_QZS, SYS_SBS, SYS_CMP, SYS_IRN]
syscodes = "GREJSCI"
obscodes_ = "CLDS"

ura_eph = [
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
]
ura_nominal = [
    2.0,
    2.8,
    4.0,
    5.7,
    8.0,
    11.3,
    16.0,
    32.0,
    64.0,
    128.0,
    256.0,
    512.0,
    1024.0,
    2048.0,
    4096.0,
    8192.0,
]


def timestr_rnx() -> str:
    """
    Current time for the RINEX header (yyyymmdd hhmmss UTC).

    :return: time string
    :rtype: str
    """
    t = timeget()
    t.sec = 0.0
    ep = time2epoch(t)
    return "%04.0f%02.0f%02.0f %02.0f%02.0f%02.0f UTC" % tuple(ep)


def sat2code(sat: int) -> str:
    """
    Satellite number to RINEX satellite code.

    :param int sat: satellite number
    :return: satellite code ("" on error)
    :rtype: str
    """
    sys, prn = satsys(sat)
    if sys == SYS_GPS:
        return "G%02d" % (prn - MINPRNGPS + 1)
    if sys == SYS_GLO:
        return "R%02d" % (prn - MINPRNGLO + 1)
    if sys == SYS_GAL:
        return "E%02d" % (prn - MINPRNGAL + 1)
    if sys == SYS_SBS:
        return "S%02d" % (prn - 100)
    if sys == SYS_QZS:
        return "J%02d" % (prn - MINPRNQZS + 1)
    if sys == SYS_CMP:
        return "C%02d" % (prn - MINPRNCMP + 1)
    if sys == SYS_IRN:
        return "I%02d" % (prn - MINPRNIRN + 1)
    return ""


def uravalue(sva: int) -> float:
    """
    URA index to URA nominal value (m).

    :param int sva: URA index
    :return: URA nominal value (m)
    :rtype: float
    """
    return ura_nominal[sva] if 0 <= sva < 15 else 8192.0


def uraindex(value: float) -> int:
    """
    URA value (m) to URA index.

    :param float value: value
    :return: URA index
    :rtype: int
    """
    i = 0
    while i < 15:
        if ura_eph[i] >= value:
            break
        i += 1
    return i


def sisa_value(sisa: int) -> float:
    """
    Galileo SISA index to SISA nominal value (m).

    :param int sisa: SISA index
    :return: SISA nominal value (m)
    :rtype: float
    """
    if sisa < 0:
        return -1.0
    if sisa <= 49:
        return sisa * 0.01
    if sisa <= 74:
        return 0.5 + (sisa - 50) * 0.02
    if sisa <= 99:
        return 1.0 + (sisa - 75) * 0.04
    if sisa <= 125:
        return 2.0 + (sisa - 100) * 0.16
    return -1.0


def sisa_index(value: float) -> int:
    """
    Galileo SISA value (m) to SISA index.

    :param float value: value
    :return: SISA index
    :rtype: int
    """

    def cround(x):
        return int(math.floor(x + 0.5)) if x >= 0 else -int(math.floor(-x + 0.5))

    if value < 0.0 or value > 6.0:
        return 255
    if value <= 0.49:
        return cround(value / 0.01)
    if value <= 0.98:
        return cround((value - 0.5) / 0.02) + 50
    if value <= 1.96:
        return cround((value - 1.0) / 0.04) + 75
    return cround((value - 2.0) / 0.16) + 100


def rnxcomment(opt, text: str) -> int:
    """
    Add a comment to the RINEX options, wrapped at 60 columns.

    The caller formats the text, as vsnprintf() does in C (at most 255 characters).

    :param rnxopt_t opt: RINEX options
    :param str text: text
    :return: status (1: ok, 0: no room)
    :rtype: int
    """
    buff = text[:255]
    if len(buff) == 0:
        return 1
    i = 0
    while i < MAXCOMMENT:
        if not opt.comment[i]:
            break
        i += 1
    j = 0
    rem = len(buff)
    while rem > 0:
        if i >= MAXCOMMENT:
            return 0
        indent = 2 if j > 0 else 0
        n = 60 - indent if rem > 60 - indent else rem
        opt.comment[i] = ("  " if indent else "") + buff[j : j + n]
        rem -= n
        j += n
        i += 1
    return 1


# output obs header ---------------------------------------------------------
def outobstype_ver2(fp, opt):
    """
    Output obs-types RINEX ver.2.

    :param file fp: file object
    :param rnxopt_t opt: RINEX options
    """
    label = "# / TYPES OF OBSERV"
    nobs = opt.nobs[RNX_SYS_GPS]
    fp.write("%6d" % nobs)
    i = 0
    for i in range(nobs):
        if i > 0 and i % 9 == 0:
            fp.write("      ")
        fp.write("%6s" % opt.tobs[RNX_SYS_GPS][i])
        if i % 9 == 8:
            fp.write("%-20s\n" % label)
    if nobs > 0:
        i = nobs
    if nobs == 0 or i % 9 > 0:
        fp.write("%*s%-20s\n" % ((9 - i % 9) * 6, "", label))


def outobstype_ver3(fp, opt):
    """
    Output obs-types RINEX ver.3.

    :param file fp: file object
    :param rnxopt_t opt: RINEX options
    """
    label = "SYS / # / OBS TYPES"
    for i in range(RNX_NUMSYS):
        if not navsys[i] & opt.navsys or not opt.nobs[i]:
            continue
        fp.write("%c  %3d" % (syscodes[i], opt.nobs[i]))
        j = 0
        for j in range(opt.nobs[i]):
            if j > 0 and j % 13 == 0:
                fp.write("      ")
            tobs = opt.tobs[i][j]
            if i == RNX_SYS_CMP and opt.rnxver == 302 and tobs[1:2] == "2":
                tobs = tobs[0] + "1" + tobs[2:]
            fp.write(" %3s" % tobs)
            if j % 13 == 12:
                fp.write("  %-20s\n" % label)
        j = opt.nobs[i]
        if j % 13 > 0:
            fp.write("%*s  %-20s\n" % ((13 - j % 13) * 4, "", label))


_REF_CODE = [
    [CODE_L1C, CODE_L2P, CODE_L5I],
    [CODE_L1C, CODE_L4A, CODE_L2C, CODE_L6A, CODE_L3I],
    [CODE_L1B, CODE_L5I, CODE_L7I, CODE_L8I, CODE_L6B],
    [CODE_L1C, CODE_L2S, CODE_L5I, CODE_L5D, CODE_L6S],
    [CODE_L1C, CODE_L5I],
    [CODE_L2I, CODE_L1D, CODE_L5D, CODE_L7I, CODE_L7D, CODE_L8D, CODE_L6I],
    [CODE_L5A, CODE_L9A],
]


def outrnx_phase_shift(fp, opt, nav):  # pylint: disable=unused-argument
    """
    Output RINEX phase shift.

    :param file fp: file object
    :param rnxopt_t opt: RINEX options
    :param nav_t nav: navigation data
    """
    label = "SYS / PHASE SHIFT"
    for i in range(RNX_NUMSYS):
        if not navsys[i] & opt.navsys or not opt.nobs[i]:
            continue
        for j in range(opt.nobs[i]):
            if opt.tobs[i][j][0:1] != "L":
                continue
            obs = opt.tobs[i][j]
            isref = obs2code(obs[1:]) in _REF_CODE[i]
            if i == RNX_SYS_CMP and opt.rnxver == 302 and obs[1:2] == "2":
                obs = obs[0] + "1" + obs[2:]
            if isref:
                fp.write("%c %3s %54s%-20s\n" % (syscodes[i], obs, "", label))
            else:
                fp.write(
                    "%c %3s %8.5f%46s%-20s\n"
                    % (syscodes[i], obs, opt.shift[i][j], "", label)
                )


def outrnx_glo_fcn(fp, opt, nav):
    """
    Output RINEX GLONASS slot/freq #.

    :param file fp: file object
    :param rnxopt_t opt: RINEX options
    :param nav_t nav: navigation data
    """
    label = "GLONASS SLOT / FRQ #"
    prn = []
    fcn = []
    if opt.navsys & SYS_GLO:
        for i in range(MAXPRNGLO):
            sat = satno(SYS_GLO, i + 1)
            found = -1
            for j in range(nav.ng):
                if nav.geph[j].sat == sat:
                    found = j
                    break
            if found >= 0:
                prn.append(i + 1)
                fcn.append(nav.geph[found].frq)
            elif nav.glo_fcn[i]:
                prn.append(i + 1)
                fcn.append(nav.glo_fcn[i] - 8)
    n = len(prn)
    j = 0
    for i in range(1 if n <= 0 else (n - 1) // 8 + 1):
        fp.write("%3d" % n if i == 0 else "   ")
        k = 0
        while k < 8 and j < n:
            fp.write(" R%02d %2d" % (prn[j], fcn[j]))
            k += 1
            j += 1
        fp.write("%*s %-20s\n" % ((8 - k) * 7, "", label))


def outrnx_glo_bias(fp, opt):
    """
    Output RINEX GLONASS code/phase/bias.

    :param file fp: file object
    :param rnxopt_t opt: RINEX options
    """
    label = "GLONASS COD/PHS/BIS"
    tobs = ["C1C", "C1P", "C2C", "C2P"]
    if opt.navsys & SYS_GLO:
        b = opt.glo_cp_bias
        fp.write(
            " %s %8.3f %s %8.3f %s %8.3f %s %8.3f%8s%-20s\n"
            % (tobs[0], b[0], tobs[1], b[1], tobs[2], b[2], tobs[3], b[3], "", label)
        )
    else:
        fp.write("%*s%-20s\n" % (60, "", label))


def igsanttype(anttype: str) -> str:
    """
    Convert an antenna type to the IGS format.

    :param str anttype: antenna type
    :return: antenna type (20 characters)
    :rtype: str
    """
    buff = [" "] * 20
    s = anttype + "\0"
    i = 0
    while s[i] == " ":
        i += 1
    if s[i] == "\0":
        return "".join(buff)
    j = 0
    while j < 15:
        if s[i] in ("\0", " "):
            break
        buff[j] = s[i]
        j += 1
        i += 1
    if j == 15:
        while s[i] not in ("\0", " "):
            i += 1
    while s[i] == " ":
        i += 1
    if s[i] == "\0":
        return "".join(buff)
    j = 16
    while j < 20:
        if s[i] in ("\0", " "):
            break
        buff[j] = s[i]
        j += 1
        i += 1
    return "".join(buff)


def _sysname(opt):
    if opt.navsys == SYS_GPS:
        return "G: GPS"
    if opt.navsys == SYS_GLO:
        return "R: GLONASS"
    if opt.navsys == SYS_GAL:
        return "E: Galileo"
    if opt.navsys == SYS_QZS:
        return "J: QZSS"
    if opt.navsys == SYS_CMP:
        return "C: BeiDou"
    if opt.navsys == SYS_IRN:
        return "I: IRNSS"
    if opt.navsys == SYS_SBS:
        return "S: SBAS Payload"
    return None


def _out_comments(fp, opt):
    for i in range(MAXCOMMENT):
        if not opt.comment[i]:
            continue
        fp.write("%-60.60s%-20s\n" % (opt.comment[i], "COMMENT"))


def outrnxobsh(fp, opt, nav) -> int:
    """
    Output RINEX observation data file header.

    :param file fp: output file pointer
    :param rnxopt_t opt: RINEX options
    :param nav_t nav: navigation data
    :return: status (1: ok, 0: output error)
    :rtype: int
    """
    tsys = "GPS"
    date = timestr_rnx()
    sys = _sysname(opt) or "M: Mixed"
    fp.write(
        "%9.2f%-11s%-20s%-20s%-20s\n"
        % (opt.rnxver / 100.0, "", "OBSERVATION DATA", sys, "RINEX VERSION / TYPE")
    )
    fp.write(
        "%-20.20s%-20.20s%-20.20s%-20s\n"
        % (opt.prog, opt.runby, date, "PGM / RUN BY / DATE")
    )
    _out_comments(fp, opt)
    fp.write("%-60.60s%-20s\n" % (opt.marker, "MARKER NAME"))
    fp.write("%-20.20s%-40.40s%-20s\n" % (opt.markerno, "", "MARKER NUMBER"))
    if opt.rnxver >= 300:
        fp.write("%-20.20s%-40.40s%-20s\n" % (opt.markertype, "", "MARKER TYPE"))
    fp.write(
        "%-20.20s%-40.40s%-20s\n" % (opt.name[0], opt.name[1], "OBSERVER / AGENCY")
    )
    fp.write(
        "%-20.20s%-20.20s%-20.20s%-20s\n"
        % (opt.rec[0], opt.rec[1], opt.rec[2], "REC # / TYPE / VERS")
    )
    fp.write(
        "%-20.20s%-20.20s%-20.20s%-20s\n"
        % (opt.ant[0], igsanttype(opt.ant[1]), "", "ANT # / TYPE")
    )
    pos = [opt.apppos[i] if abs(opt.apppos[i]) < 1e8 else 0.0 for i in range(3)]
    dl = [opt.antdel[i] if abs(opt.antdel[i]) < 1e8 else 0.0 for i in range(3)]
    fp.write(
        "%14.4f%14.4f%14.4f%-18s%-20s\n"
        % (pos[0], pos[1], pos[2], "", "APPROX POSITION XYZ")
    )
    fp.write(
        "%14.4f%14.4f%14.4f%-18s%-20s\n"
        % (dl[0], dl[1], dl[2], "", "ANTENNA: DELTA H/E/N")
    )
    if opt.rnxver <= 299:
        fp.write("%6d%6d%-48s%-20s\n" % (1, 1, "", "WAVELENGTH FACT L1/2"))
        outobstype_ver2(fp, opt)
    else:
        outobstype_ver3(fp, opt)
    if opt.tint > 0.0:
        fp.write("%10.3f%50s%-20s\n" % (opt.tint, "", "INTERVAL"))
    fmt = "  %04.0f    %02.0f    %02.0f    %02.0f    %02.0f   %010.7f     %-12s%-20s\n"
    ep = time2epoch(opt.tstart)
    fp.write(
        fmt % (ep[0], ep[1], ep[2], ep[3], ep[4], ep[5], tsys, "TIME OF FIRST OBS")
    )
    ep = time2epoch(opt.tend)
    fp.write(fmt % (ep[0], ep[1], ep[2], ep[3], ep[4], ep[5], tsys, "TIME OF LAST OBS"))
    if opt.rnxver >= 301:
        outrnx_phase_shift(fp, opt, nav)
    if opt.rnxver >= 302:
        outrnx_glo_fcn(fp, opt, nav)
        outrnx_glo_bias(fp, opt)
    fp.write("%-60.60s%-20s\n" % ("", "END OF HEADER"))
    return 1


# output obs body -----------------------------------------------------------
def outrnxobsf(fp, obs: float, lli: int, std: int):
    """
    Output observation data field.

    :param file fp: file object
    :param float obs: observation value
    :param int lli: loss of lock indicator
    :param int std: standard deviation (negative: no output)
    """
    if obs == 0.0:
        s = "              "
    else:
        s = "%14.3f" % math.fmod(obs, 1e9)
    if lli < 0 or not lli & (LLI_SLIP | LLI_HALFC | LLI_BOCTRK):
        s += " "
    else:
        s += "%1.1d" % (lli & (LLI_SLIP | LLI_HALFC | LLI_BOCTRK))
    if std <= 0:
        s += " "
    else:
        s += "%1.1x" % (9 if std > 9 else std)
    fp.write(s)


def obsindex(rnxver: int, sys: int, code, tobs: str, mask: str) -> int:
    """
    Search the index of an observation type.

    :param int rnxver: RINEX version (x100)
    :param int sys: satellite system (``SYS_???``)
    :param list code: observation code (such as "1C")
    :param str tobs: observation type
    :param str mask: signal mask text
    :return: index in tobs (-1: not found)
    :rtype: int
    """
    for i in range(NFREQ + NEXOBS):
        c = code[i]
        if c == CODE_NONE:
            continue
        if mask[c - 1] == "0":
            continue
        if rnxver <= 299:
            t1 = tobs[1:2]
            if tobs == "C1" and sys in (SYS_GPS, SYS_GLO, SYS_QZS, SYS_SBS, SYS_CMP):
                if c == CODE_L1C:
                    return i
            elif tobs == "P1":
                if c in (CODE_L1P, CODE_L1W, CODE_L1Y, CODE_L1N):
                    return i
            elif tobs == "C2" and sys in (SYS_GPS, SYS_QZS):
                if c in (CODE_L2S, CODE_L2L, CODE_L2X):
                    return i
            elif tobs == "C2" and sys == SYS_GLO:
                if c == CODE_L2C:
                    return i
            elif tobs == "P2":
                if c in (CODE_L2P, CODE_L2W, CODE_L2Y, CODE_L2N, CODE_L2D):
                    return i
            elif rnxver >= 212 and t1 == "A":
                if c == CODE_L1C:
                    return i
            elif rnxver >= 212 and t1 == "B":
                if c in (CODE_L1S, CODE_L1L, CODE_L1X):
                    return i
            elif rnxver >= 212 and t1 == "C":
                if c in (CODE_L2S, CODE_L2L, CODE_L2X):
                    return i
            elif rnxver >= 212 and t1 == "D" and sys == SYS_GLO:
                if c == CODE_L2C:
                    return i
            elif t1 == "2" and sys == SYS_CMP:
                if c in (CODE_L2I, CODE_L2Q, CODE_L2X):
                    return i
            else:
                if code2obs(c)[0:1] == t1:
                    return i
        else:
            if code2obs(c) == tobs[1:]:
                return i
    return -1


def outrinexevent(fp, opt, obs, epdiff: float):
    """
    Output the time of an event.

    :param file fp: file object
    :param rnxopt_t opt: RINEX options
    :param obsd_t obs: observation data record
    :param float epdiff: digits offset of the RINEX version
    """
    if abs(epdiff) > 60:
        return
    epe = time2epoch(obs[0].eventime)
    n = 0 if obs[0].timevalid else 1
    if opt.rnxver <= 299:
        if epdiff < 0:
            fp.write("\n")
        fp.write(
            " %02d %02.0f %02.0f %02.0f %02.0f%11.7f  %d%3d"
            % (int(epe[0]) % 100, epe[1], epe[2], epe[3], epe[4], epe[5], 5, n)
        )
        if epdiff >= 0:
            fp.write("\n")
    else:
        fp.write(
            "> %04.0f %02.0f %02.0f %02.0f %02.0f%11.7f  %d%3d\n"
            % (epe[0], epe[1], epe[2], epe[3], epe[4], epe[5], 5, n)
        )
    if n:
        fp.write("%-60.60s%-20s\n" % (" Time mark is not valid", "COMMENT"))


_SYS2RNX = {
    SYS_GPS: RNX_SYS_GPS,
    SYS_GLO: RNX_SYS_GLO,
    SYS_GAL: RNX_SYS_GAL,
    SYS_QZS: RNX_SYS_QZS,
    SYS_SBS: RNX_SYS_SBS,
    SYS_CMP: RNX_SYS_CMP,
    SYS_IRN: RNX_SYS_IRN,
}


def outrnxobsb(fp, opt, obs, n: int, flag: int) -> int:
    """
    Output RINEX observation data body (obs: list of obsd_t).

    :param file fp: output file pointer
    :param rnxopt_t opt: RINEX options
    :param list obs: observation data
    :param int n: number of observation data
    :param int flag: epoch flag (0: ok, 1: power failure,>1: event flag)
    :return: status (1: ok, 0: output error)
    :rtype: int
    """
    ep = time2epoch_n(obs[0].time, 7)
    sats = []
    ind = []
    s = []
    for i in range(n):
        if len(ind) >= MAXOBS:
            break
        o = obs[i]
        sys = satsys_(o.sat)
        if not sys & opt.navsys or opt.exsats[o.sat - 1]:
            continue
        code = sat2code(o.sat)
        if not code:
            continue
        if sys not in _SYS2RNX:
            continue
        sn = _SYS2RNX[sys]
        m = RNX_SYS_GPS if opt.rnxver <= 299 else sn
        mask = opt.mask[m]
        nobs = 0
        for j in range(opt.nobs[m]):
            if obsindex(opt.rnxver, sys, o.code, opt.tobs[m][j], mask) >= 0:
                nobs += 1
        if nobs == 0:
            continue
        sats.append(code)
        s.append(sn)
        ind.append(i)
    ns = len(ind)
    if ns <= 0:
        return 1
    epdiff = timediff(obs[0].time, obs[0].eventime)
    if flag == 5 and epdiff >= 0:
        outrinexevent(fp, opt, obs, epdiff)
    if opt.rnxver <= 299:
        fp.write(
            " %02d %02.0f %02.0f %02.0f %02.0f %010.7f  %d%3d"
            % (int(ep[0]) % 100, ep[1], ep[2], ep[3], ep[4], ep[5], 0, ns)
        )
        for i in range(ns):
            if i > 0 and i % 12 == 0:
                fp.write("\n%32s" % "")
            fp.write("%-3s" % sats[i])
    else:
        fp.write(
            "> %04.0f %02.0f %02.0f %02.0f %02.0f %010.7f  %d%3d%21s\n"
            % (ep[0], ep[1], ep[2], ep[3], ep[4], ep[5], 0, ns, "")
        )
    for i in range(ns):
        o = obs[ind[i]]
        sys = satsys_(o.sat)
        if opt.rnxver <= 299:
            m = RNX_SYS_GPS
            mask = opt.mask[s[i]]
        else:
            fp.write("%-3s" % sats[i])
            m = s[i]
            mask = opt.mask[m]
        for j in range(opt.nobs[m]):
            if opt.rnxver <= 299 and j % 5 == 0:
                fp.write("\n")
            tobs = opt.tobs[m][j]
            k = obsindex(opt.rnxver, sys, o.code, tobs, mask)
            if k < 0:
                outrnxobsf(fp, 0.0, -1, -1)
                continue
            dL = opt.shift[m][j] if o.L[k] != 0.0 else 0.0
            t0 = tobs[0]
            if t0 in ("C", "P"):
                std = o.Pstd[k]
                stdi = int(math.log2(std * 100) - 5 + 0.5) if std > 0.0003125 else 0
                outrnxobsf(fp, o.P[k], -1, stdi)
            elif t0 == "L":
                lstdi = int(o.Lstd[k] / 0.004 + 0.5)
                outrnxobsf(fp, o.L[k] + dL, o.LLI[k], lstdi)
            elif t0 == "D":
                outrnxobsf(fp, o.D[k], -1, -1)
            elif t0 == "S":
                outrnxobsf(fp, o.SNR[k], -1, -1)
        if opt.rnxver >= 300:
            fp.write("\n")
    if flag == 5 and epdiff < 0:
        outrinexevent(fp, opt, obs, epdiff)
    if opt.rnxver >= 300:
        return 1
    fp.write("\n")
    return 1


# output nav ----------------------------------------------------------------
def _fmt_navf_n(value: float, n: int) -> str:
    if not math.isfinite(value):
        # C: inf -> e=inf, inf/inf gives the x86 default NaN (sign bit set)
        # printed as "-nan"; nan -> e=nan, mantissa "nan"
        if math.isinf(value):
            return " %s.%*s%s+inf" % ("-" if value < 0.0 else " ", n, "-nan", NAVEXP)
        return " %s.%*s%s+nan" % (" ", n, "nan", NAVEXP)
    e = 0.0 if abs(value) < 1e-99 else math.floor(math.log10(abs(value)) + 1.0)
    return " %s.%0*.0f%s%+03.0f" % (  # pylint: disable=bad-string-format-type
        "-" if value < 0.0 else " ",
        n,
        abs(value) / math.pow(10.0, e - n),
        NAVEXP,
        e,
    )


def outnavf_n(fp, value: float, n: int):
    """
    Output data field in RINEX navigation data.

    :param file fp: file object
    :param float value: value
    :param int n: number of digits
    """
    fp.write(_fmt_navf_n(float(value), n))


def outnavf(fp, value: float):
    """
    Output a data field with 12 digits in RINEX navigation data.

    :param file fp: file object
    :param float value: value
    """
    outnavf_n(fp, value, 12)


def out_iono_sys(fp, sys: str, ion, n: int):
    """
    Output iono correction for a system.

    :param file fp: file object
    :param str sys: system name in the header
    :param list ion: ionosphere parameters
    :param int n: number of parameters
    """
    label1 = ["ION ALPHA", "ION BETA"]
    label2 = "IONOSPHERIC CORR"
    if norm(ion, n) <= 0.0:
        return
    for i in range((n + 3) // 4):
        s = sys + (" " if (not sys or n < 4) else chr(ord("A") + i))
        fp.write("%-*s " % (1 if not sys else 4, s))
        j = 0
        while j < 4 and i * 4 + j < n:
            fp.write(" ")
            outnavf_n(fp, ion[i * 4 + j], 4)
            j += 1
        fp.write(
            "%*s%-20s\n"
            % (
                10 if not sys else 7 + 12 * (4 - j),
                "",
                label1[i] if not sys else label2,
            )
        )


def out_iono(fp, sys: int, opt, nav):
    """
    Output iono corrections.

    :param file fp: file object
    :param int sys: satellite system (``SYS_???``)
    :param rnxopt_t opt: RINEX options
    :param nav_t nav: navigation data
    """
    if not opt.outiono:
        return
    if sys & opt.navsys & SYS_GPS:
        if opt.rnxver <= 211:
            out_iono_sys(fp, "", nav.ion_gps, 8)
        else:
            out_iono_sys(fp, "GPS", nav.ion_gps, 8)
    if (sys & opt.navsys & SYS_GAL) and opt.rnxver >= 212:
        out_iono_sys(fp, "GAL", nav.ion_gal, 3)
    if (sys & opt.navsys & SYS_QZS) and opt.rnxver >= 302:
        out_iono_sys(fp, "QZS", nav.ion_qzs, 8)
    if (sys & opt.navsys & SYS_CMP) and opt.rnxver >= 302:
        out_iono_sys(fp, "BDS", nav.ion_cmp, 8)
    if (sys & opt.navsys & SYS_IRN) and opt.rnxver >= 303:
        out_iono_sys(fp, "IRN", nav.ion_irn, 8)


def out_time_sys(fp, sys: str, utc):
    """
    Output time system correction for a system.

    :param file fp: file object
    :param str sys: system name in the header
    :param list utc: UTC parameters
    """
    label1 = "TIME SYSTEM CORR"
    label2 = "DELTA-UTC: A0,A1,T,W"
    if norm(utc, 3) <= 0.0:
        return
    if sys:
        fp.write("%-4s " % sys)
        outnavf_n(fp, utc[0], 10)
        outnavf_n(fp, utc[1], 9)
        fp.write("%7.0f%5.0f%10s%-20s\n" % (utc[2], utc[3], "", label1))
    else:
        fp.write("   ")
        outnavf_n(fp, utc[0], 12)
        outnavf_n(fp, utc[1], 12)
        fp.write("%9.0f%9.0f %-20s\n" % (utc[2], utc[3], label2))


def out_time(fp, sys: int, opt, nav):
    """
    Output time system corrections.

    :param file fp: file object
    :param int sys: satellite system (``SYS_???``)
    :param rnxopt_t opt: RINEX options
    :param nav_t nav: navigation data
    """
    if not opt.outtime:
        return
    if sys & opt.navsys & SYS_GPS:
        out_time_sys(fp, "" if opt.rnxver <= 211 else "GPUT", nav.utc_gps)
    if (sys & opt.navsys & SYS_GLO) and opt.rnxver >= 212:
        utc = [0.0] * 8
        utc[0] = nav.utc_glo[0] if opt.rnxver <= 302 else -nav.utc_glo[0]
        out_time_sys(fp, "GLUT", utc)
    if (sys & opt.navsys & SYS_SBS) and opt.rnxver >= 212:
        out_time_sys(fp, "SBUT", nav.utc_sbs)
    if (sys & opt.navsys & SYS_GAL) and opt.rnxver >= 212:
        out_time_sys(fp, "GAUT", nav.utc_gal)
    if (sys & opt.navsys & SYS_QZS) and opt.rnxver >= 302:
        out_time_sys(fp, "QZUT", nav.utc_qzs)
    if (sys & opt.navsys & SYS_CMP) and opt.rnxver >= 302:
        out_time_sys(fp, "BDUT", nav.utc_cmp)
    if (sys & opt.navsys & SYS_IRN) and opt.rnxver >= 303:
        out_time_sys(fp, "IRUT", nav.utc_irn)


def out_leaps(fp, sys: int, opt, nav):
    """
    Output leap seconds.

    :param file fp: file object
    :param int sys: satellite system (``SYS_???``)
    :param rnxopt_t opt: RINEX options
    :param nav_t nav: navigation data
    """
    label = "LEAP SECONDS"
    if not opt.outleaps:
        return
    if sys == SYS_GAL:
        leaps = nav.utc_gal[4:]
    elif sys == SYS_QZS:
        leaps = nav.utc_qzs[4:]
    elif sys == SYS_CMP:
        leaps = nav.utc_cmp[4:]
    elif sys == SYS_IRN:
        leaps = nav.utc_irn[4:]
    else:
        leaps = nav.utc_gps[4:]
    if leaps[0] == 0.0:
        return
    bds = "BDS" if sys == SYS_CMP else ""
    if opt.rnxver <= 300:
        if sys == SYS_GPS:
            fp.write("%6.0f%54s%-20s\n" % (leaps[0], "", label))
    elif norm(leaps[1:4], 3) <= 0.0:
        fp.write("%6.0f%18s%3s%33s%-20s\n" % (leaps[0], "", bds, "", label))
    else:
        fp.write(
            "%6.0f%6.0f%6.0f%6.0f%3s%33s%-20s\n"
            % (leaps[0], leaps[3], leaps[1], leaps[2], bds, "", label)
        )


def _navh_common(fp, opt, typ: str, sysname: str):
    date = timestr_rnx()
    fp.write(
        "%9.2f           %-20s%-20s%-20s\n"
        % (opt.rnxver / 100.0, typ, sysname, "RINEX VERSION / TYPE")
    )
    fp.write(
        "%-20.20s%-20.20s%-20.20s%-20s\n"
        % (opt.prog, opt.runby, date, "PGM / RUN BY / DATE")
    )
    _out_comments(fp, opt)


def outrnxnavh(fp, opt, nav) -> int:
    """
    Output RINEX navigation data file header.

    :param file fp: output file pointer
    :param rnxopt_t opt: RINEX options
    :param nav_t nav: navigation data (None: no input)
    :return: status (1: ok, 0: output error)
    :rtype: int
    """
    if opt.rnxver <= 299:
        _navh_common(fp, opt, "N: GPS NAV DATA", "")
    else:
        sys = _sysname(opt)
        if sys is None:
            sys = "G: GPS" if opt.sep_nav else "M: Mixed"
        _navh_common(fp, opt, "N: GNSS NAV DATA", sys)
    out_iono(fp, SYS_GPS if opt.sep_nav else SYS_ALL, opt, nav)
    out_time(fp, SYS_GPS if opt.sep_nav else SYS_ALL, opt, nav)
    out_leaps(fp, SYS_GPS, opt, nav)
    fp.write("%60s%-20s\n" % ("", "END OF HEADER"))
    return 1


def outrnxnavb(fp, opt, eph) -> int:
    """
    Output RINEX navigation data file body.

    :param file fp: output file pointer
    :param rnxopt_t opt: RINEX options
    :param eph_t eph: ephemeris
    :return: status (1: ok, 0: output error)
    :rtype: int
    """
    sys, prn = satsys(eph.sat)
    if not sys or not sys & opt.navsys:
        return 0
    if sys != SYS_CMP:
        ep = time2epoch(eph.toc)
    else:
        ep = time2epoch(gpst2bdt(eph.toc))
    if (
        (opt.rnxver >= 300 and sys == SYS_GPS)
        or (opt.rnxver >= 212 and sys == SYS_GAL)
        or (opt.rnxver >= 302 and sys == SYS_QZS)
        or (opt.rnxver >= 302 and sys == SYS_CMP)
        or (opt.rnxver >= 303 and sys == SYS_IRN)
    ):
        code = sat2code(eph.sat)
        if not code:
            return 0
        fp.write(
            "%-3s %04.0f %02.0f %02.0f %02.0f %02.0f %02.0f"
            % (code, ep[0], ep[1], ep[2], ep[3], ep[4], ep[5])
        )
        sep = "    "
    elif opt.rnxver <= 299 and sys == SYS_GPS:
        fp.write(
            "%2d %02d %02.0f %02.0f %02.0f %02.0f %04.1f"
            % (prn, int(ep[0]) % 100, ep[1], ep[2], ep[3], ep[4], ep[5])
        )
        sep = "   "
    else:
        return 0
    outnavf(fp, eph.f0)
    outnavf(fp, eph.f1)
    outnavf(fp, eph.f2)
    fp.write("\n" + sep)
    outnavf(fp, eph.iode)
    outnavf(fp, eph.crs)
    outnavf(fp, eph.deln)
    outnavf(fp, eph.M0)
    fp.write("\n" + sep)
    outnavf(fp, eph.cuc)
    outnavf(fp, eph.e)
    outnavf(fp, eph.cus)
    outnavf(fp, math.sqrt(eph.A))
    fp.write("\n" + sep)
    outnavf(fp, eph.toes)
    outnavf(fp, eph.cic)
    outnavf(fp, eph.OMG0)
    outnavf(fp, eph.cis)
    fp.write("\n" + sep)
    outnavf(fp, eph.i0)
    outnavf(fp, eph.crc)
    outnavf(fp, eph.omg)
    outnavf(fp, eph.OMGd)
    fp.write("\n" + sep)
    outnavf(fp, eph.idot)
    outnavf(fp, eph.code)
    outnavf(fp, eph.week)
    outnavf(fp, eph.flag if sys in (SYS_GPS, SYS_QZS) else 0.0)
    fp.write("\n" + sep)
    outnavf(fp, sisa_value(eph.sva) if sys == SYS_GAL else uravalue(eph.sva))
    outnavf(fp, eph.svh)
    outnavf(fp, eph.tgd[0])
    if sys in (SYS_GAL, SYS_CMP):
        outnavf(fp, eph.tgd[1])
    elif sys in (SYS_GPS, SYS_QZS):
        outnavf(fp, eph.iodc)
    else:
        outnavf(fp, 0.0)
    fp.write("\n" + sep)
    if sys != SYS_CMP:
        ttr, week = time2gpst(eph.ttr)
    else:
        ttr, week = time2bdt(gpst2bdt(eph.ttr))
    outnavf(fp, ttr + (week - eph.week) * 604800.0)
    if sys == SYS_GPS:
        outnavf(fp, eph.fit)
    elif sys == SYS_QZS:
        outnavf(fp, 1.0 if eph.fit > 2 else 0.0)
    elif sys == SYS_CMP:
        outnavf(fp, eph.iodc)
    else:
        outnavf(fp, 0.0)
    fp.write("\n")
    return 1


def outrnxgnavh(fp, opt, nav) -> int:
    """
    Output RINEX GLONASS navigation data file header.

    :param file fp: output file pointer
    :param rnxopt_t opt: RINEX options
    :param nav_t nav: navigation data (None: no input)
    :return: status (1: ok, 0: output error)
    :rtype: int
    """
    if opt.rnxver <= 299:
        _navh_common(fp, opt, "GLONASS NAV DATA", "")
    else:
        _navh_common(fp, opt, "N: GNSS NAV DATA", "R: GLONASS")
    out_time(fp, SYS_GLO, opt, nav)
    out_leaps(fp, SYS_GPS, opt, nav)
    fp.write("%60s%-20s\n" % ("", "END OF HEADER"))
    return 1


def outrnxgnavb(fp, opt, geph) -> int:
    """
    Output RINEX GLONASS navigation data file body.

    :param file fp: output file pointer
    :param rnxopt_t opt: RINEX options
    :param geph_t geph: GLONASS ephemeris
    :return: status (1: ok, 0: output error)
    :rtype: int
    """
    sys, prn = satsys(geph.sat)
    if (sys & opt.navsys) != SYS_GLO:
        return 0
    tof = time2gpst(gpst2utc(geph.tof))[0]
    if opt.rnxver <= 299:
        tof = math.fmod(tof, 86400.0)
    ep = time2epoch(gpst2utc(geph.toe))
    if opt.rnxver <= 299:
        fp.write(
            "%2d %02d %02.0f %02.0f %02.0f %02.0f %04.1f"
            % (prn, int(ep[0]) % 100, ep[1], ep[2], ep[3], ep[4], ep[5])
        )
        sep = "   "
    else:
        code = sat2code(geph.sat)
        if not code:
            return 0
        fp.write(
            "%-3s %04.0f %02.0f %02.0f %02.0f %02.0f %02.0f"
            % (code, ep[0], ep[1], ep[2], ep[3], ep[4], ep[5])
        )
        sep = "    "
    outnavf(fp, -geph.taun)
    outnavf(fp, geph.gamn)
    outnavf(fp, tof)
    fp.write("\n" + sep)
    outnavf(fp, geph.pos[0] / 1e3)
    outnavf(fp, geph.vel[0] / 1e3)
    outnavf(fp, geph.acc[0] / 1e3)
    outnavf(fp, geph.svh & 1)
    fp.write("\n" + sep)
    outnavf(fp, geph.pos[1] / 1e3)
    outnavf(fp, geph.vel[1] / 1e3)
    outnavf(fp, geph.acc[1] / 1e3)
    outnavf(fp, geph.frq)
    fp.write("\n" + sep)
    outnavf(fp, geph.pos[2] / 1e3)
    outnavf(fp, geph.vel[2] / 1e3)
    outnavf(fp, geph.acc[2] / 1e3)
    outnavf(fp, geph.age)
    if opt.rnxver >= 305:
        fp.write("\n" + sep)
        outnavf(fp, geph.flags)
        outnavf(fp, geph.dtaun)
        outnavf(fp, geph.sva)
        outnavf(fp, (geph.svh >> 1) & 7)
    fp.write("\n")
    return 1


def outrnxhnavh(fp, opt, nav) -> int:
    """
    Output RINEX SBAS (GEO) navigation data file header.

    :param file fp: output file pointer
    :param rnxopt_t opt: RINEX options
    :param nav_t nav: navigation data (None: no input)
    :return: status (1: ok, 0: output error)
    :rtype: int
    """
    if opt.rnxver <= 299:
        _navh_common(fp, opt, "H: GEO NAV MSG DATA", "")
    else:
        _navh_common(fp, opt, "N: GNSS NAV DATA", "S: SBAS Payload")
    out_time(fp, SYS_SBS, opt, nav)
    out_leaps(fp, SYS_GPS, opt, nav)
    fp.write("%60s%-20s\n" % ("", "END OF HEADER"))
    return 1


def outrnxhnavb(fp, opt, seph) -> int:
    """
    Output RINEX SBAS (GEO) navigation data file body.

    :param file fp: output file pointer
    :param rnxopt_t opt: RINEX options
    :param seph_t seph: SBAS ephemeris
    :return: status (1: ok, 0: output error)
    :rtype: int
    """
    sys, prn = satsys(seph.sat)
    if (sys & opt.navsys) != SYS_SBS:
        return 0
    ep = time2epoch(seph.t0)
    if opt.rnxver <= 299:
        fp.write(
            "%2d %02d %02.0f %02.0f %02.0f %02.0f %04.1f"
            % (prn - 100, int(ep[0]) % 100, ep[1], ep[2], ep[3], ep[4], ep[5])
        )
        sep = "   "
    else:
        code = sat2code(seph.sat)
        if not code:
            return 0
        fp.write(
            "%-3s %04.0f %02.0f %02.0f %02.0f %02.0f %02.0f"
            % (code, ep[0], ep[1], ep[2], ep[3], ep[4], ep[5])
        )
        sep = "    "
    outnavf(fp, seph.af0)
    outnavf(fp, seph.af1)
    outnavf(fp, time2gpst(seph.tof)[0])
    fp.write("\n" + sep)
    outnavf(fp, seph.pos[0] / 1e3)
    outnavf(fp, seph.vel[0] / 1e3)
    outnavf(fp, seph.acc[0] / 1e3)
    outnavf(fp, seph.svh)
    fp.write("\n" + sep)
    outnavf(fp, seph.pos[1] / 1e3)
    outnavf(fp, seph.vel[1] / 1e3)
    outnavf(fp, seph.acc[1] / 1e3)
    outnavf(fp, uravalue(seph.sva))
    fp.write("\n" + sep)
    outnavf(fp, seph.pos[2] / 1e3)
    outnavf(fp, seph.vel[2] / 1e3)
    outnavf(fp, seph.acc[2] / 1e3)
    outnavf(fp, 0)
    fp.write("\n")
    return 1


def _sysnavh(fp, opt, nav, minver, sysname, sys) -> int:
    if opt.rnxver < minver:
        return 0
    _navh_common(fp, opt, "N: GNSS NAV DATA", sysname)
    out_iono(fp, sys, opt, nav)
    out_time(fp, sys, opt, nav)
    out_leaps(fp, sys, opt, nav)
    fp.write("%60s%-20s\n" % ("", "END OF HEADER"))
    return 1


def outrnxlnavh(fp, opt, nav) -> int:
    """
    Output RINEX Galileo NAV header.

    :param file fp: output file pointer
    :param rnxopt_t opt: RINEX options
    :param nav_t nav: navigation data (None: no input)
    :return: status (1: ok, 0: output error)
    :rtype: int
    """
    return _sysnavh(fp, opt, nav, 212, "E: Galileo", SYS_GAL)


def outrnxqnavh(fp, opt, nav) -> int:
    """
    Output RINEX QZSS NAV header.

    :param file fp: output file pointer
    :param rnxopt_t opt: RINEX options
    :param nav_t nav: navigation data (None: no input)
    :return: status (1: ok, 0: output error)
    :rtype: int
    """
    return _sysnavh(fp, opt, nav, 302, "J: QZSS", SYS_QZS)


def outrnxcnavh(fp, opt, nav) -> int:
    """
    Output RINEX BDS NAV header.

    :param file fp: output file pointer
    :param rnxopt_t opt: RINEX options
    :param nav_t nav: navigation data (None: no input)
    :return: status (1: ok, 0: output error)
    :rtype: int
    """
    return _sysnavh(fp, opt, nav, 302, "C: BeiDou", SYS_CMP)


def outrnxinavh(fp, opt, nav) -> int:
    """
    Output RINEX NavIC/IRNSS NAV header.

    :param file fp: output file pointer
    :param rnxopt_t opt: RINEX options
    :param nav_t nav: navigation data (None: no input)
    :return: status (1: ok, 0: output error)
    :rtype: int
    """
    return _sysnavh(fp, opt, nav, 303, "I: IRNSS", SYS_IRN)


# =============================================================================
# input RINEX functions
# =============================================================================
MAXRNXLEN = 16 * MAXOBSTYPE + 4
MAXPOSHEAD = 1024
NINCOBS = 262144
MINFREQ_GLO = -7  # min frequency number GLONASS
MAXFREQ_GLO = 13  # max frequency number GLONASS
obscodes = "CLDS"


class _Reader:
    """line source emulating fgets() on a C text stream (CRLF -> LF) and the
    reuse of a fixed char buffer (stale bytes after the terminating NUL)"""

    def __init__(self, data: str):
        self.lines = data.replace("\r\n", "\n").splitlines(keepends=True)
        self.i = 0
        self.raw = ""

    def fgets(self, size: int = MAXRNXLEN):
        """
        Read a line, as the C fgets().

        :param int size: size of the C line buffer
        :return: line, or None at the end of the file
        :rtype: str or None
        """
        if self.i >= len(self.lines):
            return None
        line = self.lines[self.i]
        if len(line) > size - 1:  # fgets splits over-long lines
            self.lines[self.i] = line[size - 1 :]
            line = line[: size - 1]
        else:
            self.i += 1
        self.raw = line + "\0" + self.raw[len(line) + 1 :]
        return line

    def rewind(self):
        """Go back to the first line."""
        self.i = 0


def _num(raw: str, i: int, n: int) -> float:
    """str2num(buff+i,0,n) on the raw buffer (stops at NUL, may read stale)"""
    s = raw[i : i + n]
    k = s.find("\0")
    if k >= 0:
        s = s[:k]
    return str2num(s, 0, n)


class sigind_t:
    """Signal index type."""

    def __init__(self):
        self.n = 0
        self.idx = [0] * MAXOBSTYPE
        self.pos = [0] * MAXOBSTYPE
        self.pri = [0] * MAXOBSTYPE
        self.type = [0] * MAXOBSTYPE
        self.code = [0] * MAXOBSTYPE
        self.shift = [0.0] * MAXOBSTYPE


def init_sta(sta):
    """
    Initialize station parameter.

    :param sta_t sta: station parameters
    """
    sta.name = sta.markerno = sta.markertype = sta.observer = sta.agency = ""
    sta.antdes = sta.antsno = sta.rectype = sta.recver = sta.recsno = ""
    sta.antsetup = sta.itrf = sta.deltype = 0
    sta.pos = [0.0] * 3
    sta.del_ = [0.0] * 3
    sta.hgt = 0.0


def convcode(ver: float, sys: int, s: str) -> str:
    """
    Convert RINEX obs-type ver.2.

    :param float ver: RINEX version
    :param int sys: satellite system (``SYS_???``)
    :param str s: text
    :return: RINEX 3 observation type
    :rtype: str
    """
    t = "   "
    c0 = s[0:1]
    c1 = s[1:2]
    if s == "P1":
        if sys == SYS_GPS:
            t = "C1W"
        elif sys == SYS_GLO:
            t = "C1P"
    elif s == "P2":
        if sys == SYS_GPS:
            t = "C2W"
        elif sys == SYS_GLO:
            t = "C2P"
    elif s == "C1":
        if ver >= 2.12:
            pass
        elif sys in (SYS_GPS, SYS_GLO, SYS_QZS, SYS_SBS):
            t = "C1C"
        elif sys == SYS_GAL:
            t = "C1X"
    elif s == "C2":
        if sys == SYS_GPS:
            t = "C2W" if ver >= 2.12 else "C2X"
        elif sys == SYS_GLO:
            t = "C2C"
        elif sys in (SYS_QZS, SYS_CMP):
            t = "C2X"
    elif ver >= 2.12 and c1 == "A":
        if sys in (SYS_GPS, SYS_GLO, SYS_QZS, SYS_SBS):
            t = c0 + "1C"
    elif ver >= 2.12 and c1 == "B":
        if sys in (SYS_GPS, SYS_QZS):
            t = c0 + "1X"
    elif ver >= 2.12 and c1 == "C":
        if sys in (SYS_GPS, SYS_QZS):
            t = c0 + "2X"
    elif ver >= 2.12 and c1 == "D":
        if sys == SYS_GLO:
            t = c0 + "2C"
    elif ver >= 2.12 and c1 == "1":
        if sys == SYS_GPS:
            t = c0 + "1W"
        elif sys == SYS_GLO:
            t = c0 + "1P"
        elif sys == SYS_GAL:
            t = c0 + "1X"
        elif sys == SYS_CMP:
            t = c0 + "2X"
    elif ver < 2.12 and c1 == "1":
        if sys in (SYS_GPS, SYS_GLO, SYS_QZS, SYS_SBS):
            t = c0 + "1C"
        elif sys == SYS_GAL:
            t = c0 + "1X"
    elif c1 == "2":
        if sys == SYS_GPS:
            t = c0 + "2W"
        elif sys == SYS_GLO:
            t = c0 + "2P"
        elif sys in (SYS_QZS, SYS_CMP):
            t = c0 + "2X"
    elif c1 == "5":
        if sys in (SYS_GPS, SYS_GAL, SYS_QZS, SYS_SBS):
            t = c0 + "5X"
    elif c1 == "6":
        if sys in (SYS_GAL, SYS_QZS, SYS_CMP):
            t = c0 + "6X"
    elif c1 == "7":
        if sys in (SYS_GAL, SYS_CMP):
            t = c0 + "7X"
    elif c1 == "8":
        if sys == SYS_GAL:
            t = c0 + "8X"
    trace(3, "convcode: ver=%.2f sys=%2d type= %s -> %s\n" % (ver, sys, s, t))
    return t


def decode_obsh(fp, buff: str, ver: float, tsys: list, tobs, nav, sta):
    """
    Decode RINEX observation data file header (tsys: one-element list).

    :param file fp: file object
    :param str buff: text line
    :param float ver: RINEX version
    :param list tsys: time system, as a one-element list
    :param list tobs: observation types
    :param nav: navigation data
    :type nav: nav_t or None
    :param sta: station parameters
    :type sta: sta_t or None
    """
    label = buff[60:]
    if "MARKER NAME" in label:
        if sta:
            sta.name = setstr(buff, 60)
    elif "MARKER NUMBER" in label:
        if sta:
            sta.markerno = setstr(buff, 20)
    elif "MARKER TYPE" in label:
        if sta:
            sta.markertype = setstr(buff, 20)
    elif "OBSERVER / AGENCY" in label:
        if sta:
            sta.observer = setstr(buff, 20)
            sta.agency = setstr(buff[20:], 40)
    elif "REC # / TYPE / VERS" in label:
        if sta:
            sta.recsno = setstr(buff, 20)
            sta.rectype = setstr(buff[20:], 20)
            sta.recver = setstr(buff[40:], 20)
    elif "ANT # / TYPE" in label:
        if sta:
            sta.antsno = setstr(buff, 20)
            sta.antdes = setstr(buff[20:], 20)
    elif "APPROX POSITION XYZ" in label:
        if sta:
            for i in range(3):
                sta.pos[i] = str2num(buff, i * 14, 14)
    elif "ANTENNA: DELTA H/E/N" in label:
        if sta:
            d = [str2num(buff, i * 14, 14) for i in range(3)]
            sta.del_[2] = d[0]
            sta.del_[0] = d[1]
            sta.del_[1] = d[2]
    elif any(
        k in label
        for k in (
            "ANTENNA: DELTA X/Y/Z",
            "ANTENNA: PHASECENTER",
            "ANTENNA: B.SIGHT XYZ",
            "ANTENNA: ZERODIR AZI",
            "ANTENNA: ZERODIR XYZ",
            "CENTER OF MASS: XYZ",
        )
    ):
        pass
    elif "SYS / # / OBS TYPES" in label:
        c = buff[0:1]
        if not c or c not in syscodes:
            trace(2, "invalid system code: sys=%s\n" % c)
            return
        i = syscodes.index(c)
        n = int(str2num(buff, 3, 3))
        nt = 0
        k = 7
        for _ in range(n):
            if k > 58:
                nb = fp.fgets()
                if nb is None:
                    break
                buff = nb
                k = 7
            if nt < MAXOBSTYPE - 1:
                tobs[i][nt] = setstr(buff[k:], 3)
                nt += 1
            k += 4
        tobs[i][nt] = ""
        if i == RNX_SYS_CMP and abs(ver - 3.02) < 1e-3:
            for j in range(nt):
                if tobs[i][j][1:2] == "1":
                    tobs[i][j] = tobs[i][j][0] + "2" + tobs[i][j][2:]
    elif "WAVELENGTH FACT L1/2" in label:
        pass
    elif "# / TYPES OF OBSERV" in label:
        n = int(str2num(buff, 0, 6))
        nt = 0
        j = 10
        for _ in range(n):
            if j > 58:
                nb = fp.fgets()
                if nb is None:
                    break
                buff = nb
                j = 10
            if nt >= MAXOBSTYPE - 1:
                j += 6
                continue
            if ver <= 2.99:
                s = setstr(buff[j:], 2)
                tobs[RNX_SYS_GPS][nt] = convcode(ver, SYS_GPS, s)
                tobs[RNX_SYS_GLO][nt] = convcode(ver, SYS_GLO, s)
                tobs[RNX_SYS_GAL][nt] = convcode(ver, SYS_GAL, s)
                tobs[RNX_SYS_QZS][nt] = convcode(ver, SYS_QZS, s)
                tobs[RNX_SYS_SBS][nt] = convcode(ver, SYS_SBS, s)
                tobs[RNX_SYS_CMP][nt] = convcode(ver, SYS_CMP, s)
            nt += 1
            j += 6
        tobs[0][nt] = ""
    elif "SIGNAL STRENGTH UNIT" in label or "INTERVAL" in label:
        pass
    elif "TIME OF FIRST OBS" in label:
        s = buff[48:51]
        if s == "GPS":
            tsys[0] = TSYS_GPS
        elif s == "GLO":
            tsys[0] = TSYS_UTC
        elif s == "GAL":
            tsys[0] = TSYS_GAL
        elif s == "QZS":
            tsys[0] = TSYS_QZS
        elif s == "BDT":
            tsys[0] = TSYS_CMP
        elif s == "IRN":
            tsys[0] = TSYS_IRN
    elif any(
        k in label
        for k in (
            "TIME OF LAST OBS",
            "RCV CLOCK OFFS APPL",
            "SYS / DCBS APPLIED",
            "SYS / PCVS APPLIED",
            "SYS / SCALE FACTOR",
            "SYS / PHASE SHIFTS",
        )
    ):
        pass
    elif "GLONASS SLOT / FRQ #" in label:
        for i in range(8):
            if buff[4 + i * 7 : 5 + i * 7] != "R":
                continue
            prn = int(str2num(buff, 5 + i * 7, 2))
            fcn = int(str2num(buff, 8 + i * 7, 2))
            if prn < 1 or prn > MAXPRNGLO or fcn < -7 or fcn > 6:
                continue
            if nav:
                nav.glo_fcn[prn - 1] = fcn + 8
    elif "GLONASS COD/PHS/BIS" in label:
        if sta:
            sta.glo_cp_bias[0] = str2num(buff, 5, 8)
            sta.glo_cp_bias[1] = str2num(buff, 18, 8)
            sta.glo_cp_bias[2] = str2num(buff, 31, 8)
            sta.glo_cp_bias[3] = str2num(buff, 44, 8)
    elif "LEAP SECONDS" in label:
        if nav:
            nav.utc_gps[4] = str2num(buff, 0, 6)
            nav.utc_gps[7] = str2num(buff, 6, 6)
            nav.utc_gps[5] = str2num(buff, 12, 6)
            nav.utc_gps[6] = str2num(buff, 18, 6)


def decode_navh(buff: str, nav):
    """
    Decode RINEX NAV header.

    :param str buff: text line
    :param nav_t nav: navigation data
    """
    label = buff[60:]
    if not nav:
        return

    def four(arr, off, j0=5):
        for i in range(4):
            arr[i + off] = str2num(buff, j0 + i * 12, 12)

    def utc4(arr):
        arr[0] = str2num(buff, 5, 17)
        arr[1] = str2num(buff, 22, 16)
        arr[2] = str2num(buff, 38, 7)
        arr[3] = str2num(buff, 45, 5)

    if "ION ALPHA" in label:
        four(nav.ion_gps, 0, 2)
    elif "ION BETA" in label:
        four(nav.ion_gps, 4, 2)
    elif "DELTA-UTC: A0,A1,T,W" in label:
        j = 3
        for i in range(2):
            nav.utc_gps[i] = str2num(buff, j, 19)
            j += 19
        for i in range(2, 4):
            nav.utc_gps[i] = str2num(buff, j, 9)
            j += 9
    elif "IONOSPHERIC CORR" in label:
        h = buff[:4]
        if h == "GPSA":
            four(nav.ion_gps, 0)
        elif h == "GPSB":
            four(nav.ion_gps, 4)
        elif h[:3] == "GAL":
            four(nav.ion_gal, 0)
        elif h == "QZSA":
            four(nav.ion_qzs, 0)
        elif h == "QZSB":
            four(nav.ion_qzs, 4)
        elif h == "BDSA":
            four(nav.ion_cmp, 0)
        elif h == "BDSB":
            four(nav.ion_cmp, 4)
        elif h == "IRNA":
            four(nav.ion_irn, 0)
        elif h == "IRNB":
            four(nav.ion_irn, 4)
    elif "TIME SYSTEM CORR" in label:
        h = buff[:4]
        if h == "GPUT":
            utc4(nav.utc_gps)
        elif h == "GLUT":
            nav.utc_glo[0] = -str2num(buff, 5, 17)
        elif h == "GLGP":
            nav.utc_glo[1] = str2num(buff, 5, 17)
        elif h == "GAUT":
            utc4(nav.utc_gal)
        elif h == "QZUT":
            utc4(nav.utc_qzs)
        elif h == "BDUT":
            utc4(nav.utc_cmp)
        elif h == "SBUT":
            utc4(nav.utc_sbs)
        elif h == "IRUT":
            utc4(nav.utc_irn)
            nav.utc_irn[8] = 0.0
    elif "LEAP SECONDS" in label:
        nav.utc_gps[4] = str2num(buff, 0, 6)
        nav.utc_gps[7] = str2num(buff, 6, 6)
        nav.utc_gps[5] = str2num(buff, 12, 6)
        nav.utc_gps[6] = str2num(buff, 18, 6)


class _hdr:
    """RINEX header values (C output arguments of readrnxh)"""

    def __init__(self):
        self.ver = 2.10
        self.type = " "
        self.sys = SYS_GPS
        self.tsys = [TSYS_GPS]
        self.tobs = [[""] * MAXOBSTYPE for _ in range(RNX_NUMSYS)]


def readrnxh(fp, h, nav, sta, flag: int) -> int:
    """
    Read a RINEX file header.

    :param file fp: file object
    :param object h: header data
    :param nav_t nav: navigation data
    :param sta: station parameters
    :type sta: sta_t or None
    :param int flag: flag
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "readrnxh:\n")
    h.ver = 2.10
    h.type = " "
    h.sys = SYS_GPS
    h.tsys[0] = TSYS_GPS
    i = 0
    while True:
        buff = fp.fgets()
        if buff is None:
            break
        label = buff[60:]
        if len(buff) <= 60:
            continue
        if "RINEX VERSION / TYPE" in label:
            h.ver = str2num(buff, 0, 9)

            def ch(k):
                return buff[k] if k < len(buff) else "\0"

            if h.ver >= 3.04:
                if flag == 1:
                    h.type = ch(21)
                    sc = ch(42)
                    if h.type != "C":
                        h.type = ch(20)
                        sc = ch(40)
                else:
                    h.type = ch(20)
                    sc = ch(40)
                    if h.type == " " and ch(21) == "C":
                        h.type = ch(21)
                        sc = ch(42)
            else:
                h.type = ch(20)
                sc = ch(40)
            tbl = {
                " ": (SYS_GPS, TSYS_GPS),
                "G": (SYS_GPS, TSYS_GPS),
                "R": (SYS_GLO, TSYS_UTC),
                "E": (SYS_GAL, TSYS_GAL),
                "S": (SYS_SBS, TSYS_GPS),
                "J": (SYS_QZS, TSYS_QZS),
                "C": (SYS_CMP, TSYS_CMP),
                "I": (SYS_IRN, TSYS_IRN),
                "M": (SYS_NONE, TSYS_GPS),
            }
            if sc in tbl:
                h.sys, h.tsys[0] = tbl[sc]
            else:
                trace(2, "not supported satellite system: %s\n" % sc)
            continue
        if "PGM / RUN BY / DATE" in label or "COMMENT" in label:
            continue
        if h.type == "O":
            decode_obsh(fp, buff, h.ver, h.tsys, h.tobs, nav, sta)
        elif h.type in ("N", "J", "L"):
            decode_navh(buff, nav)
        if "END OF HEADER" in label:
            return 1
        i += 1
        if i >= MAXPOSHEAD and h.type == " ":
            break
    return 0


def decode_obsepoch(fp, buff: str, ver: float, st, sats) -> int:
    """
    Decode the epoch line of RINEX observation data.

    :param file fp: file object
    :param str buff: text line
    :param float ver: RINEX version
    :param _obsstate st: state with the epoch time and flag, output
    :param list sats: satellites in the epoch, output
    :return: number of satellites (0: error)
    :rtype: int
    """
    if ver <= 2.99:
        st.flag = int(str2num(buff, 28, 1))
        if st.flag == 5:
            t = str2time(buff, 0, 26)
            if t is not None:
                st.time = t
        n = int(str2num(buff, 29, 3))
        if n <= 0:
            return 0
        if 3 <= st.flag <= 5:
            return n
        t = str2time(buff, 0, 26)
        if t is None:
            trace(2, "rinex obs invalid epoch: epoch=%26.26s\n" % buff)
            return 0
        st.time = t
        j = 32
        for i in range(n):
            if j >= 68:
                nb = fp.fgets()
                if nb is None:
                    break
                buff = nb
                j = 32
            if i < MAXOBS:
                sid = fp.raw[j : j + 3]
                k = sid.find("\0")
                sats[i] = satid2no(sid[:k] if k >= 0 else sid)
            j += 3
    else:
        st.flag = int(str2num(buff, 31, 1))
        if st.flag == 5:
            t = str2time(buff, 1, 28)
            if t is not None:
                st.time = t
        n = int(str2num(buff, 32, 3))
        if n <= 0:
            return 0
        if 3 <= st.flag <= 5:
            return n
        t = str2time(buff, 1, 28) if buff[0:1] == ">" else None
        if t is None:
            trace(2, "rinex obs invalid epoch: epoch=%29.29s\n" % buff)
            return 0
        st.time = t
    return n


_SYSIND = {SYS_GLO: 1, SYS_GAL: 2, SYS_QZS: 3, SYS_SBS: 4, SYS_CMP: 5, SYS_IRN: 6}


def decode_obsdata(fp, buff: str, ver: float, mask: int, index, obs) -> int:
    """
    Decode observation data.

    :param file fp: file object
    :param str buff: text line
    :param float ver: RINEX version
    :param int mask: signal mask
    :param list index: input file indices
    :param obsd_t obs: observation data record
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    val = [0.0] * MAXOBSTYPE
    lli = [0] * MAXOBSTYPE
    std = [0.0] * MAXOBSTYPE
    stat = 1
    if ver > 2.99:
        obs.sat = satid2no(buff[:3]) & 0xFF
    if not obs.sat:
        stat = 0
    elif not satsys_(obs.sat) & mask:
        stat = 0
    ind = index[_SYSIND.get(satsys_(obs.sat), 0)]
    j = 0 if ver <= 2.99 else 3
    for i in range(ind.n):
        if ver <= 2.99 and j >= 80:
            nb = fp.fgets()
            if nb is None:
                break
            buff = nb
            j = 0
        if stat:
            val[i] = str2num(buff, j, 14) + ind.shift[i]
            lli[i] = int(str2num(buff, j + 14, 1)) & 3
            std[i] = str2num(buff, j + 15, 1)
        j += 16
    if not stat:
        return 0
    for i in range(NFREQ + NEXOBS):
        obs.P[i] = obs.L[i] = 0.0
        obs.D[i] = obs.SNR[i] = 0.0
        obs.LLI[i] = obs.code[i] = 0
        obs.Lstd[i] = obs.Pstd[i] = 0.0
    p = [0] * MAXOBSTYPE
    k = []
    l_ = []
    r = []
    for i in range(ind.n):
        p[i] = ind.idx[i] if ver <= 2.11 else ind.pos[i]
        if ind.type[i] == 0 and p[i] == 0:
            k.append(i)
        if ind.type[i] == 0 and p[i] == 1:
            l_.append(i)
        if ind.type[i] == 0 and p[i] == 2:
            r.append(i)
    if ver <= 2.11:
        for q, f in ((k, 0), (l_, 1), (r, 2)):
            if len(q) < 2:
                continue
            ext = -1 if NEXOBS < f + 1 else NFREQ + f
            if val[q[0]] == 0.0 and val[q[1]] == 0.0:
                p[q[0]] = -1
                p[q[1]] = -1
            elif val[q[0]] != 0.0 and val[q[1]] == 0.0:
                p[q[0]] = f
                p[q[1]] = -1
            elif val[q[0]] == 0.0 and val[q[1]] != 0.0:
                p[q[0]] = -1
                p[q[1]] = f
            elif ind.pri[q[1]] > ind.pri[q[0]]:
                p[q[1]] = f
                p[q[0]] = ext
            else:
                p[q[0]] = f
                p[q[1]] = ext
    for i in range(ind.n):
        if p[i] < 0 or (val[i] == 0.0 and lli[i] == 0):
            continue
        t = ind.type[i]
        if t == 0:
            obs.P[p[i]] = val[i]
            obs.code[p[i]] = ind.code[i]
            obs.Pstd[p[i]] = f32(0.01 * math.pow(2, std[i] + 5)) if std[i] > 0 else 0.0
        elif t == 1:
            obs.L[p[i]] = val[i]
            obs.LLI[p[i]] = lli[i]
            obs.Lstd[p[i]] = f32(std[i] * 0.004) if std[i] > 0 else 0.0
        elif t == 2:
            obs.D[p[i]] = f32(val[i])
        elif t == 3:
            obs.SNR[p[i]] = f32(val[i])
    return 1


def saveslips(slips, data):
    """
    Save cycle slips.

    :param list slips: saved cycle slip flags
    :param obsd_t data: observation data record
    """
    for i in range(NFREQ + NEXOBS):
        if data.LLI[i] & 1:
            slips[data.sat - 1][i] |= LLI_SLIP


def restslips(slips, data):
    """
    Restore cycle slips.

    :param list slips: saved cycle slip flags
    :param obsd_t data: observation data record
    """
    for i in range(NFREQ + NEXOBS):
        if slips[data.sat - 1][i] & 1:
            data.LLI[i] |= LLI_SLIP
        slips[data.sat - 1][i] = 0


def set_sysmask(opt: str) -> int:
    """
    Set system mask.

    :param str opt: RINEX options text
    :return: mask of the systems (``SYS_???``)
    :rtype: int
    """
    k = opt.find("-SYS=")
    if k < 0:
        return SYS_ALL
    mask = SYS_NONE
    tbl = {
        "G": SYS_GPS,
        "R": SYS_GLO,
        "E": SYS_GAL,
        "J": SYS_QZS,
        "C": SYS_CMP,
        "I": SYS_IRN,
        "S": SYS_SBS,
    }
    for c in opt[k + 5 :]:
        if c == " ":
            break
        mask |= tbl.get(c, 0)
    return mask


_SHIFT_RE = re.compile(r"\s*(\S{1,2})=\s*([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)")


def set_index(  # pylint: disable=unused-argument
    ver: float, sys: int, opt: str, tobs, ind
):
    """
    Set signal index.

    :param float ver: RINEX version
    :param int sys: satellite system (``SYS_???``)
    :param str opt: RINEX options text
    :param list tobs: observation types
    :param sigind_t ind: signal index table, output
    """
    n = 0
    while n < MAXOBSTYPE and tobs[n]:
        t = tobs[n]
        ind.code[n] = obs2code(t[1:])
        ind.type[n] = obscodes.index(t[0]) if t[0] in obscodes else 0
        ind.idx[n] = code2idx(sys, ind.code[n])
        ind.pri[n] = getcodepri(sys, ind.code[n], opt)
        ind.pos[n] = -1
        n += 1
    pre = {
        SYS_GPS: "-GL",
        SYS_GLO: "-RL",
        SYS_GAL: "-EL",
        SYS_QZS: "-JL",
        SYS_SBS: "-SL",
        SYS_CMP: "-CL",
        SYS_IRN: "-IL",
    }.get(sys, "")
    p = 0
    while pre:
        p = opt.find("-", p)
        if p < 0:
            break
        if opt.startswith(pre, p):
            m = _SHIFT_RE.match(opt, p + 3)
            if m:
                s, shift = m.group(1), float(m.group(2))
                for i in range(n):
                    if code2obs(ind.code[i]) != s:
                        continue
                    ind.shift[i] = shift
                    trace(
                        2,
                        "phase shift: sys=%2d tobs=%s shift=%.3f\n"
                        % (sys, tobs[i], shift),
                    )
        p += 1
    for i in range(NFREQ):
        k = -1
        for j in range(n):
            if ind.idx[j] == i and ind.pri[j] and (k < 0 or ind.pri[j] > ind.pri[k]):
                k = j
        if k < 0:
            continue
        for j in range(n):
            if ind.code[j] == ind.code[k]:
                ind.pos[j] = i
    for i in range(NEXOBS):
        j = 0
        while j < n:
            if ind.code[j] and ind.pri[j] and ind.pos[j] < 0:
                break
            j += 1
        if j >= n:
            break
        for k in range(n):
            if ind.code[k] == ind.code[j]:
                ind.pos[k] = NFREQ + i
    for i in range(n):
        if not ind.code[i] or not ind.pri[i] or ind.pos[i] >= 0:
            continue
        trace(4, "reject obs type: sys=%2d, obs=%s\n" % (sys, tobs[i]))
    ind.n = n


class _obsstate:
    def __init__(self):
        self.time = gtime_t()
        self.flag = 0


_INDSYS = (SYS_GPS, SYS_GLO, SYS_GAL, SYS_QZS, SYS_SBS, SYS_CMP, SYS_IRN)


def readrnxobsb(fp, opt: str, ver: float, tsys, tobs, st, data, sta) -> int:
    """
    Read one epoch of RINEX observation data.

    :param file fp: file object
    :param str opt: receiver or file dependent options
    :param float ver: RINEX version
    :param list tsys: time system, as a one-element list
    :param list tobs: observation types
    :param _obsstate st: state with the epoch flag, output
    :param list data: observation records, output
    :param sta_t sta: station parameters
    :return: number of observations (-1: end of file)
    :rtype: int
    """
    mask = set_sysmask(opt)
    index = [sigind_t() for _ in range(RNX_NUMSYS)]
    for k in range(RNX_NUMSYS):
        set_index(ver, _INDSYS[k], opt, tobs[k], index[k])
    i = n = nsat = 0
    sats = [0] * MAXOBS
    st.time = gtime_t()
    while True:
        buff = fp.fgets()
        if buff is None:
            break
        if i == 0:
            nsat = decode_obsepoch(fp, buff, ver, st, sats)
            if nsat <= 0 and st.flag != 5:
                continue
            if st.flag == 5:
                data[0].eventime = st.time
                return 0
        elif (st.flag <= 2 or st.flag == 6) and n < MAXOBS:
            data[n].time = st.time
            data[n].sat = sats[i - 1] & 0xFF
            if decode_obsdata(fp, buff, ver, mask, index, data[n]):
                n += 1
        elif st.flag in (3, 4):
            decode_obsh(fp, buff, ver, tsys, tobs, None, sta)
        i += 1
        if i > nsat:
            return n
    return -1


def readrnxobs(fp, ts, te, tint, opt, rcv, ver, tsys, tobs, obs, sta) -> int:
    """
    Read RINEX observation data.

    :param file fp: file object
    :param gtime_t ts: start time (time.time == 0: no limit)
    :param gtime_t te: end time (time.time == 0: no limit)
    :param float tint: time interval (s) (0: all)
    :param str opt: receiver or file dependent options
    :param int rcv: receiver number (1: rover, 2: base)
    :param float ver: RINEX version
    :param list tsys: time system, as a one-element list
    :param list tobs: observation types
    :param obs_t obs: observation data
    :param sta_t sta: station parameters
    :return: status (1: ok, 0: no data, -1: error)
    :rtype: int
    """
    trace(4, "readrnxobs: rcv=%d ver=%.2f tsys=%d\n" % (rcv, ver, tsys[0]))
    if obs is None or rcv > MAXRCV:
        return 0
    data = [obsd_t() for _ in range(MAXOBS)]
    slips = [[0] * (NFREQ + NEXOBS) for _ in range(MAXSAT)]
    eventime = gtime_t()
    time0 = gtime_t()
    time1 = gtime_t()
    n1 = 0
    dtime1 = 0.0
    stat = 0
    st = _obsstate()
    while True:
        n = readrnxobsb(fp, opt, ver, tsys, tobs, st, data, sta)
        if not (n >= 0 and stat >= 0):
            break
        if st.flag == 5:
            eventime = data[0].eventime
            n = readrnxobsb(fp, opt, ver, tsys, tobs, st, data, sta)
            if abs(timediff(data[0].time, time1) - dtime1) >= DTTOL:
                n = readrnxobsb(fp, opt, ver, tsys, tobs, st, data, sta)
        if eventime.time == 0 or obs.n - n1 <= 0 or timediff(eventime, time1) >= 0:
            for i in range(n):
                data[i].eventime = eventime
        else:
            for i in range(n1):
                obs.data[obs.n - i - 1].eventime = eventime
            for i in range(n):
                data[i].eventime = time0
        eventime = gtime_t()
        for i in range(n):
            if tsys[0] == TSYS_UTC:
                data[i].time = utc2gpst(data[i].time)
            saveslips(slips, data[i])
        if n > 0 and not screent(data[0].time, ts, te, tint):
            continue
        for i in range(n):
            restslips(slips, data[i])
            data[i].rcv = rcv
            obs.data.append(data[i].copy())
            obs.n += 1
            stat = 1
        n1 = n
        dtime1 = timediff(data[0].time, time1)
        time1 = data[0].time
    obs.nmax = len(obs.data)
    trace(4, "readrnxobs: nobs=%d stat=%d\n" % (obs.n, stat))
    return stat


def _adjweek(t, t0):
    tt = timediff(t, t0)
    if tt < -302400.0:
        return timeadd(t, 604800.0)
    if tt > 302400.0:
        return timeadd(t, -604800.0)
    return t


def _adjday(t, t0):
    tt = timediff(t, t0)
    if tt < -43200.0:
        return timeadd(t, 86400.0)
    if tt > 43200.0:
        return timeadd(t, -86400.0)
    return t


def decode_eph(ver, sat, toc, data):  # pylint: disable=unused-argument
    """
    Decode ephemeris.

    :param float ver: RINEX version
    :param int sat: satellite number
    :param gtime_t toc: time of clock
    :param list data: values of the record
    :return: ephemeris, or None on error
    :rtype: eph_t or None
    """
    sys = satsys_(sat)
    if not sys & (SYS_GPS | SYS_GAL | SYS_QZS | SYS_CMP | SYS_IRN):
        trace(4, "ephemeris error: invalid satellite sat=%2d\n" % sat)
        return None
    eph = eph_t()
    eph.sat = sat
    eph.toc = toc
    eph.f0, eph.f1, eph.f2 = data[0], data[1], data[2]
    eph.A = data[10] * data[10]
    eph.e = data[8]
    eph.i0 = data[15]
    eph.OMG0 = data[13]
    eph.omg = data[17]
    eph.M0 = data[6]
    eph.deln = data[5]
    eph.OMGd = data[18]
    eph.idot = data[19]
    eph.crc = data[16]
    eph.crs = data[4]
    eph.cuc = data[7]
    eph.cus = data[9]
    eph.cic = data[12]
    eph.cis = data[14]
    if sys in (SYS_GPS, SYS_QZS):
        eph.iode = int(data[3])
        eph.iodc = int(data[26])
        eph.toes = data[11]
        eph.week = int(data[21])
        eph.toe = _adjweek(gpst2time(eph.week, data[11]), toc)
        eph.ttr = _adjweek(gpst2time(eph.week, data[27]), toc)
        eph.code = int(data[20])
        eph.svh = int(data[24])
        eph.sva = uraindex(data[23])
        eph.flag = int(data[22])
        eph.tgd[0] = data[25]
        if sys == SYS_GPS:
            eph.fit = data[28]
        else:
            eph.fit = 2 if data[28] == 0.0 else 4
    elif sys == SYS_GAL:
        eph.iode = int(data[3])
        eph.toes = data[11]
        eph.week = int(data[21])
        eph.toe = _adjweek(gpst2time(eph.week, data[11]), toc)
        eph.ttr = _adjweek(gpst2time(eph.week, data[27]), toc)
        eph.code = int(data[20])
        eph.svh = int(data[24])
        eph.sva = sisa_index(data[23])
        eph.tgd[0] = data[25]
        eph.tgd[1] = data[26]
    elif sys == SYS_CMP:
        eph.toc = bdt2gpst(eph.toc)
        eph.iode = int(data[3])
        eph.iodc = int(data[28])
        eph.toes = data[11]
        eph.week = int(data[21])
        eph.toe = bdt2gpst(bdt2time(eph.week, data[11]))
        eph.ttr = bdt2gpst(bdt2time(eph.week, data[27]))
        eph.toe = _adjweek(eph.toe, toc)
        eph.ttr = _adjweek(eph.ttr, toc)
        eph.svh = int(data[24])
        eph.sva = uraindex(data[23])
        eph.tgd[0] = data[25]
        eph.tgd[1] = data[26]
    elif sys == SYS_IRN:
        eph.iode = int(data[3])
        eph.toes = data[11]
        eph.week = int(data[21])
        eph.toe = _adjweek(gpst2time(eph.week, data[11]), toc)
        eph.ttr = _adjweek(gpst2time(eph.week, data[27]), toc)
        eph.svh = int(data[24])
        eph.sva = uraindex(data[23])
        eph.tgd[0] = data[25]
    if eph.iode < 0 or 1023 < eph.iode:
        trace(2, "rinex nav invalid: sat=%2d iode=%d\n" % (sat, eph.iode))
    if eph.iodc < 0 or 1023 < eph.iodc:
        trace(2, "rinex nav invalid: sat=%2d iodc=%d\n" % (sat, eph.iodc))
    return eph


def decode_geph(ver, sat, toc, data):
    """
    Decode GLONASS ephemeris.

    :param float ver: RINEX version
    :param int sat: satellite number
    :param gtime_t toc: time of clock
    :param list data: values of the record
    :return: ephemeris, or None on error
    :rtype: geph_t or None
    """
    if satsys_(sat) != SYS_GLO:
        trace(4, "glonass ephemeris error: invalid satellite sat=%2d\n" % sat)
        return None
    geph = geph_t()
    geph.sat = sat
    tow, week = time2gpst(toc)
    toc = gpst2time(week, math.floor((tow + 450.0) / 900.0) * 900)
    dow = int(math.floor(tow / 86400.0))
    tod = data[2] if ver <= 2.99 else math.fmod(data[2], 86400.0)
    tof = gpst2time(week, tod + dow * 86400.0)
    tof = _adjday(tof, toc)
    geph.toe = utc2gpst(toc)
    geph.tof = utc2gpst(tof)
    geph.iode = int(math.fmod(tow + 10800.0, 86400.0) / 900.0 + 0.5)
    geph.taun = -data[0]
    geph.gamn = data[1]
    geph.pos = [data[3] * 1e3, data[7] * 1e3, data[11] * 1e3]
    geph.vel = [data[4] * 1e3, data[8] * 1e3, data[12] * 1e3]
    geph.acc = [data[5] * 1e3, data[9] * 1e3, data[13] * 1e3]
    geph.svh = int(data[6])
    geph.frq = int(data[10])
    geph.age = int(data[14])
    if ver >= 3.05:
        geph.flags = int(data[15])
        # L1/L2 group delay difference, .999999999999E+09 if not known
        geph.dtaun = data[16] if abs(data[16]) < 0.999e9 else 0.0
        geph.sva = int(data[17])
        geph.svh |= int(data[18]) << 1
    if geph.frq > 128:
        geph.frq -= 256
    if geph.frq < MINFREQ_GLO or MAXFREQ_GLO < geph.frq:
        trace(2, "rinex gnav invalid freq: sat=%2d fn=%d\n" % (sat, geph.frq))
    return geph


def decode_seph(ver, sat, toc, data):  # pylint: disable=unused-argument
    """
    Decode GEO ephemeris.

    :param float ver: RINEX version
    :param int sat: satellite number
    :param gtime_t toc: time of clock
    :param list data: values of the record
    :return: ephemeris, or None on error
    :rtype: seph_t or None
    """
    if satsys_(sat) != SYS_SBS:
        trace(4, "geo ephemeris error: invalid satellite sat=%2d\n" % sat)
        return None
    seph = seph_t()
    seph.sat = sat
    seph.t0 = toc
    _, week = time2gpst(toc)
    seph.tof = _adjweek(gpst2time(week, data[2]), toc)
    seph.af0 = data[0]
    seph.af1 = data[1]
    seph.pos = [data[3] * 1e3, data[7] * 1e3, data[11] * 1e3]
    seph.vel = [data[4] * 1e3, data[8] * 1e3, data[12] * 1e3]
    seph.acc = [data[5] * 1e3, data[9] * 1e3, data[13] * 1e3]
    seph.svh = int(data[6])
    seph.sva = uraindex(data[10])
    return seph


_ION_REC = {
    ("G", "LNAV"): ("ion_gps", 8),
    ("J", "LNAV"): ("ion_qzs", 8),
    ("I", "LNAV"): ("ion_irn", 8),
    ("C", "D1D2"): ("ion_cmp", 8),
    ("E", "IFNV"): ("ion_gal", 3),
}


def readrnxion(fp, rec: str, nav):
    """
    Read RINEX 4 ionosphere parameters.

    The record starts with a line such as "> ION G12 LNAV".

    :param file fp: file object
    :param str rec: first line of the record
    :param nav_t nav: navigation data
    """
    name, n = _ION_REC.get((rec[6:7], rec[10:14]), (None, 0))
    if name is None:
        return
    data = []
    k = 1  # the epoch takes the first field of the first line
    while len(data) < n:
        buff = fp.fgets()
        if buff is None:
            return
        for j in range(k, 4):
            if len(data) < n:
                data.append(str2num(buff, 4 + j * 19, 19))
        k = 0
    getattr(nav, name)[:n] = data


def iseph3(rec: str) -> bool:
    """
    Test for a RINEX 4 ephemeris record with the layout of RINEX 3.

    :param str rec: record header line
    :return: True if the layout is the same
    :rtype: bool
    """
    return rec.startswith("> EPH ") and rec[10:].startswith(
        ("LNAV", "FDMA", "INAV", "FNAV", "D1", "D2", "SBAS")
    )


def readrnxnavb(fp, opt: str, ver: float, sys: int, nav) -> tuple:
    """
    Read one RINEX navigation record.

    :param file fp: file object
    :param str opt: receiver or file dependent options
    :param float ver: RINEX version
    :param int sys: satellite system (``SYS_???``)
    :param nav_t nav: navigation data
    :return: (status (1: ok, 0: error or skipped, -1: end of file), type (0: eph_t, 1:
        geph_t, 2: seph_t), ephemeris)
    :rtype: tuple
    """
    data = [0.0] * 64
    i = 0
    sat = 0
    sp = 3
    toc = gtime_t()
    mask = set_sysmask(opt)
    nglo = 19 if ver >= 3.05 else 15
    skip = False
    while True:
        buff = fp.fgets()
        if buff is None:
            break
        raw = fp.raw
        if i == 0:
            # record type (ver.4), skip records other than ephemeris
            if ver >= 4.0:
                if buff.startswith(">"):
                    skip = not iseph3(buff)
                    if buff.startswith("> ION "):
                        readrnxion(fp, buff, nav)
                    continue
                if skip:
                    continue
            if ver >= 3.0 or sys in (SYS_GAL, SYS_QZS):
                sid = raw[:3].split("\0")[0]
                sat = satid2no(sid)
                sp = 4
                if ver >= 3.0:
                    sys = satsys_(sat)
                    if not sys:
                        c = sid[:1]
                        sys = (
                            SYS_SBS if c == "S" else (SYS_GLO if c == "R" else SYS_GPS)
                        )
            else:
                prn = int(str2num(buff, 0, 2))
                if sys == SYS_SBS:
                    sat = satno(SYS_SBS, prn + 100)
                elif sys == SYS_GLO:
                    sat = satno(SYS_GLO, prn)
                elif 93 <= prn <= 97:
                    sat = satno(SYS_QZS, prn + 100)
                else:
                    sat = satno(SYS_GPS, prn)
            s = raw[sp:].split("\0")[0]
            t = str2time(s, 0, 19)
            if t is None:
                trace(2, "rinex nav toc error: %23.23s\n" % buff)
                return 0, 0, None
            toc = t
            p = sp + 19
            for _ in range(3):
                data[i] = _num(raw, p, 19)
                i += 1
                p += 19
        else:
            p = sp
            for _ in range(4):
                data[i] = _num(raw, p, 19)
                i += 1
                p += 19
            if sys == SYS_GLO and i >= nglo:
                if not mask & sys:
                    return 0, 1, None
                g = decode_geph(ver, sat, toc, data)
                return (1 if g else 0), 1, g
            if sys == SYS_SBS and i >= 15:
                if not mask & sys:
                    return 0, 2, None
                s_ = decode_seph(ver, sat, toc, data)
                return (1 if s_ else 0), 2, s_
            if i >= 31:
                if not mask & sys:
                    return 0, 0, None
                e = decode_eph(ver, sat, toc, data)
                return (1 if e else 0), 0, e
    return -1, 0, None


def add_eph(nav, eph) -> int:
    """
    Add ephemeris to navigation data.

    :param nav_t nav: navigation data
    :param eph_t eph: broadcast ephemeris
    :return: always 1
    :rtype: int
    """
    nav.eph.append(eph)
    nav.n = nav.nmax = len(nav.eph)
    return 1


def add_geph(nav, geph) -> int:
    """
    Add a GLONASS ephemeris to the navigation data.

    :param nav_t nav: navigation data
    :param geph_t geph: GLONASS broadcast ephemeris
    :return: always 1
    :rtype: int
    """
    nav.geph.append(geph)
    nav.ng = nav.ngmax = len(nav.geph)
    return 1


def add_seph(nav, seph) -> int:
    """
    Add an SBAS ephemeris to the navigation data.

    :param nav_t nav: navigation data
    :param seph_t seph: SBAS broadcast ephemeris
    :return: always 1
    :rtype: int
    """
    nav.seph.append(seph)
    nav.ns = nav.nsmax = len(nav.seph)
    return 1


def readrnxnav(fp, opt, ver, sys, nav) -> int:
    """
    Read RINEX navigation data.

    :param file fp: file object
    :param str opt: receiver or file dependent options
    :param float ver: RINEX version
    :param int sys: satellite system (``SYS_???``)
    :param nav_t nav: navigation data
    :return: status (1: ok, 0: no data)
    :rtype: int
    """
    trace(3, "readrnxnav: ver=%.2f sys=%d\n" % (ver, sys))
    if nav is None:
        return 0
    # make sure list lengths agree with the counts (convrnx uses fixed arrays)
    del nav.eph[nav.n :]
    del nav.geph[nav.ng :]
    del nav.seph[nav.ns :]
    while True:
        stat, typ, e = readrnxnavb(fp, opt, ver, sys, nav)
        if stat < 0:
            break
        if stat:
            if typ == 1:
                add_geph(nav, e)
            elif typ == 2:
                add_seph(nav, e)
            else:
                add_eph(nav, e)
    return 1 if (nav.n > 0 or nav.ng > 0 or nav.ns > 0) else 0


def readrnxclk(fp, opt, ver, index, nav) -> int:
    """
    Read RINEX clock.

    :param file fp: file object
    :param str opt: receiver or file dependent options
    :param float ver: RINEX version
    :param int index: index of the input file
    :param nav_t nav: navigation data
    :return: status (1: ok, 0: no data or error)
    :rtype: int
    """
    trace(3, "readrnxclk: index=%d\n" % index)
    if nav is None:
        return 0
    mask = set_sysmask(opt)
    off = 5 if ver >= 3.04 else 0
    del nav.pclk[nav.nc :]
    while True:
        buff = fp.fgets(MAXRNXLEN)
        if buff is None:
            break
        time = str2time(buff, 8 + off, 26)
        if time is None:
            trace(2, "rinex clk invalid epoch: %34.34s\n" % buff)
            continue
        sat = satid2no(buff[3:7])
        if buff[:2] != "AS" or not sat:
            continue
        if not satsys_(sat) & mask:
            continue
        data = [str2num(buff, 40 + off + i * 20, 19) for i in range(2)]
        if nav.nc <= 0 or abs(timediff(time, nav.pclk[nav.nc - 1].time)) > 1e-9:
            pc = pclk_t()
            pc.time = time
            pc.index = index
            nav.pclk.append(pc)
            nav.nc += 1
        nav.pclk[nav.nc - 1].clk[sat - 1][0] = data[0]
        nav.pclk[nav.nc - 1].std[sat - 1][0] = f32(data[1])
    nav.ncmax = nav.nc
    pk = nav.pclk
    for k in range(MAXSAT):
        last = -1
        for i in range(nav.nc):
            std = pk[i].std[k][0]
            if std > 0:
                if last < 0:
                    for j in range(i):
                        if pk[j].clk[k][0] != 0:
                            pk[j].std[k][0] = std
                else:
                    for j in range(last + 1, i):
                        if pk[j].clk[k][0] != 0:
                            lstd = pk[last].std[k][0]
                            t0 = timediff(pk[j].time, pk[last].time)
                            t1 = timediff(pk[j].time, pk[i].time)
                            var = (std * std * t0 - lstd * lstd * t1) / (t0 - t1)
                            pk[j].std[k][0] = f32(math.sqrt(var))
                last = i
        if last >= 0:
            lstd = pk[last].std[k][0]
            for j in range(last + 1, nav.nc):
                if pk[j].clk[k][0] != 0:
                    pk[j].std[k][0] = lstd
    return 1 if nav.nc > 0 else 0


def readrnxfp(fp, ts, te, tint, opt, flag, index, typ, obs, nav, sta) -> int:
    """
    Read RINEX data from an open file.

    :param file fp: file object
    :param gtime_t ts: start time (time.time == 0: no limit)
    :param gtime_t te: end time (time.time == 0: no limit)
    :param float tint: time interval (s) (0: all)
    :param str opt: receiver or file dependent options
    :param int flag: 0: except the clock data, 1: clock data only
    :param int index: index of the input file
    :param list typ: file type output, as a one-element list
    :param obs: observation data
    :type obs: obs_t or None
    :param nav_t nav: navigation data
    :param sta: station parameters
    :type sta: sta_t or None
    :return: status (1: ok, 0: no data, -1: error)
    :rtype: int
    """
    trace(3, "readrnxfp: flag=%d index=%d\n" % (flag, index))
    h = _hdr()
    if not readrnxh(fp, h, nav, sta, flag):
        return 0
    typ[0] = h.type
    if (not flag and h.type == "C") or (flag and h.type != "C"):
        return 0
    t = h.type
    if t == "O":
        return readrnxobs(fp, ts, te, tint, opt, index, h.ver, h.tsys, h.tobs, obs, sta)
    if t == "N":
        return readrnxnav(fp, opt, h.ver, h.sys, nav)
    if t == "G":
        return readrnxnav(fp, opt, h.ver, SYS_GLO, nav)
    if t == "H":
        return readrnxnav(fp, opt, h.ver, SYS_SBS, nav)
    if t == "J":
        return readrnxnav(fp, opt, h.ver, SYS_QZS, nav)
    if t == "L":
        return readrnxnav(fp, opt, h.ver, SYS_GAL, nav)
    if t == "C":
        return readrnxclk(fp, opt, h.ver, index, nav)
    trace(2, "unsupported rinex type ver=%.2f type=%s\n" % (h.ver, t))
    return 0


def _open_reader(path: str):
    with open(path, "rb") as f:
        return _Reader(f.read().decode("latin-1"))


def readrnxfile(file, ts, te, tint, opt, flag, index, typ, obs, nav, sta) -> int:
    """
    Uncompress and read RINEX file.

    :param str file: file path
    :param gtime_t ts: start time (time.time == 0: no limit)
    :param gtime_t te: end time (time.time == 0: no limit)
    :param float tint: time interval (s) (0: all)
    :param str opt: receiver or file dependent options
    :param int flag: 0: except the clock data, 1: clock data only
    :param int index: index of the input file
    :param list typ: file type output, as a one-element list
    :param obs: observation data
    :type obs: obs_t or None
    :param nav_t nav: navigation data
    :param sta: station parameters
    :type sta: sta_t or None
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "readrnxfile: file=%s flag=%d index=%d\n" % (file, flag, index))
    if sta is not None:
        init_sta(sta)
    cstat, tmpfile = rtk_uncompress(file)
    if cstat < 0:
        trace(2, "rinex file uncompact error: %s\n" % file)
        return 0
    try:
        fp = _open_reader(tmpfile if cstat else file)
    except OSError:
        trace(2, "rinex file open error: %s\n" % (tmpfile if cstat else file))
        return 0
    stat = readrnxfp(fp, ts, te, tint, opt, flag, index, typ, obs, nav, sta)
    if cstat:
        try:
            os.remove(tmpfile)
        except OSError:
            pass
    return stat


def readrnxt(file: str, rcv: int, ts, te, tint: float, opt: str, obs, nav, sta) -> int:
    """
    Read RINEX observation and navigation files (wild-cards are expanded, "": stdin).

    :param str file: file (wild-card ``*`` expanded) ("": stdin)
    :param int rcv: receiver number for obs data
    :param gtime_t ts: start time (time.time == 0: no limit)
    :param gtime_t te: end time (time.time == 0: no limit)
    :param float tint: time interval (s) (0: all)
    :param str opt: RINEX options ("": no option)
    :param obs_t obs: observation data (None: no input)
    :param nav_t nav: navigation data (None: no input)
    :param sta_t sta: station parameters (None: no input)
    :return: status (1: ok, 0: no data, -1: error)
    :rtype: int
    """
    trace(3, "readrnxt: file=%s rcv=%d\n" % (file, rcv))
    typ = [" "]
    if not file:
        import sys as _sys

        return readrnxfp(
            _Reader(_sys.stdin.read()), ts, te, tint, opt, 0, 1, typ, obs, nav, sta
        )
    files = expath(file, MAXEXFILE)
    if not files:
        return 0
    stat = 0
    for f in files:
        if stat < 0:
            break
        stat = readrnxfile(f, ts, te, tint, opt, 0, rcv, typ, obs, nav, sta)
    if typ[0] == "O" and sta is not None:
        k = file.rfind(os.sep)
        if not sta.name:
            sta.name = setstr(file[k + 1 :], 4)
    return stat


def readrnx(file: str, rcv: int, opt: str, obs, nav, sta) -> int:
    """
    Read RINEX observation and navigation files without a time window.

    :param str file: file path
    :param int rcv: receiver number (1: rover, 2: base)
    :param str opt: receiver or file dependent options
    :param obs_t obs: observation data
    :param nav_t nav: navigation data
    :param sta_t sta: station parameters
    :return: status (1: ok, 0: no data, -1: error)
    :rtype: int
    """
    t = gtime_t()
    return readrnxt(file, rcv, t, t, 0.0, opt, obs, nav, sta)


def combpclk(nav):
    """
    Combine precise clock.

    :param nav_t nav: navigation data
    """
    trace(3, "combpclk: nc=%d\n" % nav.nc)
    if nav.nc <= 0:
        return
    import functools

    def cmp(q1, q2):
        tt = timediff(q1.time, q2.time)
        return -1 if tt < -1e-9 else (1 if tt > 1e-9 else q1.index - q2.index)

    pk = sorted(nav.pclk[: nav.nc], key=functools.cmp_to_key(cmp))
    i = 0
    for j in range(1, len(pk)):
        if abs(timediff(pk[i].time, pk[j].time)) < 1e-9:
            for k in range(MAXSAT):
                if pk[j].clk[k][0] == 0.0:
                    continue
                pk[i].clk[k][0] = pk[j].clk[k][0]
                pk[i].std[k][0] = pk[j].std[k][0]
        else:
            i += 1
            if i < j:
                pk[i] = pk[j]
    nav.pclk = pk[: i + 1]
    nav.nc = nav.ncmax = i + 1


def readrnxc(file: str, nav) -> int:
    """
    Read RINEX clock files.

    :param str file: file (wild-card ``*`` expanded)
    :param nav_t nav: navigation data (None: no input)
    :return: number of precise clocks
    :rtype: int
    """
    trace(3, "readrnxc: file=%s\n" % file)
    t = gtime_t()
    index = 0
    typ = [" "]
    for f in expath(file, MAXEXFILE):
        if readrnxfile(f, t, t, 0.0, "", 1, index, typ, None, nav, None):
            index += 1
            continue
        return 0
    combpclk(nav)
    return nav.nc


# RINEX control (stream input) ----------------------------------------------
class rnxctr_t:
    """RINEX control struct type."""

    def __init__(self):
        self.time = gtime_t()
        self.ver = 0.0
        self.type = " "
        self.sys = 0
        self.tsys = [0]
        self.tobs = [[""] * MAXOBSTYPE for _ in range(RNX_NUMSYS)]
        self.obs = obs_t()
        self.nav = nav_t()
        self.sta = sta_t()
        self.ephsat = 0
        self.ephset = 0
        self.opt = ""
        self.fp = None


def init_rnxctr(rnx) -> int:
    """
    Initialize RINEX control.

    :param rnxctr_t rnx: RINEX control struct
    :return: status (1: ok, 0: memory allocation error)
    :rtype: int
    """
    rnx.time = gtime_t()
    rnx.ver = 0.0
    rnx.sys = 0
    rnx.tsys = [0]
    rnx.tobs = [[""] * MAXOBSTYPE for _ in range(RNX_NUMSYS)]
    rnx.obs = obs_t(MAXOBS)
    rnx.obs.n = 0
    rnx.nav = nav_t()
    rnx.nav.eph = [eph_t(0, -1, -1) for _ in range(MAXSAT * 2)]
    rnx.nav.n = rnx.nav.nmax = MAXSAT * 2
    rnx.nav.seph = [seph_t() for _ in range(NSATSBS * 2)]
    rnx.nav.ns = rnx.nav.nsmax = NSATSBS * 2
    rnx.nav.geph = [geph_t(0, -1) for _ in range(MAXPRNGLO)]
    rnx.nav.ng = rnx.nav.ngmax = MAXPRNGLO
    rnx.ephsat = rnx.ephset = 0
    rnx.opt = ""
    return 1


def free_rnxctr(rnx):
    """
    Free RINEX control.

    :param rnxctr_t rnx: RINEX control struct
    """
    rnx.obs = obs_t()
    rnx.nav.eph = []
    rnx.nav.geph = []
    rnx.nav.seph = []
    rnx.nav.n = rnx.nav.ng = rnx.nav.ns = 0


def open_rnxctr(rnx, fp) -> int:
    """
    Read the header of a RINEX file into the control struct.

    :param rnxctr_t rnx: RINEX control struct
    :param file fp: file pointer
    :return: status (-2: end of file, 0: no message, 1: input observation data, 2: input
        navigation data)
    :rtype: int
    """
    if not isinstance(fp, _Reader):
        fp = _Reader(fp.read())
    rnx.fp = fp
    h = _hdr()
    if not readrnxh(fp, h, rnx.nav, rnx.sta, 0):
        trace(2, "open_rnxctr: rinex header read error\n")
        return 0
    if h.type not in "ONGLJHC":
        trace(2, "open_rnxctr: not supported rinex type type=%s\n" % h.type)
        return 0
    rnx.ver = h.ver
    rnx.type = h.type
    rnx.sys = h.sys
    rnx.tsys = h.tsys
    for i in range(RNX_NUMSYS):
        for j in range(MAXOBSTYPE):
            if not h.tobs[i][j]:
                break
            rnx.tobs[i][j] = h.tobs[i][j]
    rnx.ephset = rnx.ephsat = 0
    return 1


def input_rnxctr(rnx, fp=None) -> int:
    """
    Input RINEX control.

    :param rnxctr_t rnx: RINEX control struct
    :param fp: file pointer
    :type fp: file or None
    :return: status (-2: end of file, 0: no message, 1: input observation data, 2: input
        navigation data)
    :rtype: int
    """
    fp = fp if isinstance(fp, _Reader) else rnx.fp
    if rnx.type == "O":
        st = _obsstate()
        n = readrnxobsb(
            fp, rnx.opt, rnx.ver, rnx.tsys, rnx.tobs, st, rnx.obs.data, rnx.sta
        )
        if n <= 0:
            rnx.obs.n = 0
            return -2 if n < 0 else 0
        rnx.time = rnx.obs.data[0].time
        rnx.obs.n = n
        return 1
    # RINEX 2 needs the header system for "N"
    sys = {"N": rnx.sys, "G": SYS_GLO, "H": SYS_SBS, "L": SYS_GAL, "J": SYS_QZS}.get(
        rnx.type
    )
    if sys is None:
        return 0
    stat, typ, e = readrnxnavb(fp, rnx.opt, rnx.ver, sys, rnx.nav)
    if stat <= 0:
        return -2 if stat < 0 else 0
    if typ == 1:
        _, prn = satsys(e.sat)
        rnx.nav.geph[prn - 1] = e
        rnx.time = e.tof
        rnx.ephsat = e.sat
        rnx.ephset = 0
    elif typ == 2:
        _, prn = satsys(e.sat)
        rnx.nav.seph[prn - MINPRNSBS] = e
        rnx.time = e.tof
        rnx.ephsat = e.sat
        rnx.ephset = 0
    else:
        s, prn = satsys(e.sat)
        st_ = 1 if (s == SYS_GAL and (e.code & ((1 << 8) | (1 << 1)))) else 0
        rnx.nav.eph[e.sat - 1 + MAXSAT * st_] = e
        rnx.time = e.ttr
        rnx.ephsat = e.sat
        rnx.ephset = st_
    return 2
