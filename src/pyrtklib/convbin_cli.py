"""
convbin_cli.py : convert receiver binary log file to RINEX obs/nav, SBAS messages

Python port of RTKLIB app/consapp/convbin/convbin.c (rtklibexplorer 2.5.1).
Copyright (C) 2007-2020 by T.TAKASU, All rights reserved. (BSD-2-Clause)
See LICENSE.md.

Usage::

    python -m pyrtklib convbin [option ...] file

Same options as C convbin.

The Python port adds the option ``--keepfcn``. It keeps the GLONASS frequency
channel numbers found in the scan pass, so that GLONASS carrier phase is written
before the first 1020 message (the RTKCONV-EX 2.5.0 behaviour). It is off by
default, as in the C convbin 2.5.1.
"""

import math
import os
import sys
import time as _time

from pyrtklib.rtklib.convrnx import convrnx, dropped_msg
from pyrtklib.rtklib.rinex import rnxcomment
from pyrtklib.rtklib.rtkcmn import (
    epoch2time,
    expath,
    obs2code,
    satid2no,
    set_showmsg,
    timeadd,
    traceclose,
    traceopen,
    tracelevel,
    utc2gpst,
    formatstrs,
)
from pyrtklib.rtklib.rtklib_h import (
    CODE_NONE,
    FREQTYPE_ALL,
    FREQTYPE_L1,
    FREQTYPE_L2,
    FREQTYPE_L3,
    FREQTYPE_L4,
    FREQTYPE_L5,
    MAXCODE,
    OBSTYPE_CP,
    OBSTYPE_DOP,
    OBSTYPE_PR,
    OBSTYPE_SNR,
    PATCH_LEVEL,
    RNX_NUMSYS,
    RNX_SYS_CMP,
    RNX_SYS_GAL,
    RNX_SYS_GLO,
    RNX_SYS_GPS,
    RNX_SYS_IRN,
    RNX_SYS_QZS,
    RNX_SYS_SBS,
    STRFMT_BINEX,
    STRFMT_CRES,
    STRFMT_JAVAD,
    STRFMT_NVS,
    STRFMT_OEM4,
    STRFMT_RINEX,
    STRFMT_RT17,
    STRFMT_RTCM2,
    STRFMT_RTCM3,
    STRFMT_SBP,
    STRFMT_SEPT,
    STRFMT_STQ,
    STRFMT_UBX,
    STRFMT_UNICORE,
    SYS_CMP,
    SYS_GAL,
    SYS_GLO,
    SYS_GPS,
    SYS_IRN,
    SYS_QZS,
    SYS_SBS,
    VER_RTKLIB,
    gtime_t,
    rnxopt_t,
)

try:
    from pyrtklib.rtklib.rtklib_h import FREQTYPE_L6
except ImportError:  # pragma: no cover
    FREQTYPE_L6 = 0x20

PRGNAME = "CONVBIN"
TRACEFILE = "convbin.trace"
NOUTFILE = 9
FILEPATHSEP = os.sep

HELP = [
    "",
    " Synopsis",
    "",
    " convbin [option ...] file",
    "",
    " Description",
    "",
    " Convert RTCM, receiver raw data log and RINEX file to RINEX and SBAS/LEX",
    " message file. SBAS message file complies with RTKLIB SBAS/LEX message",
    " format. It supports the following messages or files:",
    "",
    " RTCM 2                 : Type 1, 3, 9, 14, 16, 17, 18, 19, 22",
    " RTCM 3                 : Type 1002, 1004, 1005, 1006, 1010, 1012, 1019, 1020",
    "                          Type 1071-1127 (MSM except for compact msg)",
    " NovAtel OEMV/4,OEMStar : RANGECMPB, RANGEB, RAWEPHEMB, IONUTCB, RAWWASSFRAMEB",
    " u-blox LEA-4T/5T/6T/8/9: RXM-RAW, RXM-RAWX, RXM-SFRB",
    " Swift Piksi Multi      : ",
    " Hemisphere             : BIN76, BIN80, BIN94, BIN95, BIN96",
    " SkyTraq S1315F         : msg0xDD, msg0xE0, msg0xDC",
    " GW10                   : msg0x08, msg0x03, msg0x27, msg0x20",
    " Javad                  : [R*],[r*],[*R],[*r],[P*],[p*],[*P],[*p],[D*],[*d],",
    "                          [E*],[*E],[F*],[TC],[GE],[NE],[EN],[QE],[UO],[IO],",
    "                          [WD]",
    " NVS                    : BINR",
    " BINEX                  : big-endian, regular CRC, forward record (0xE2)",
    "                          0x01-01,0x01-02,0x01-03,0x01-04,0x01-06,0x7f-05",
    " Trimble                : RT17",
    " Septentrio             : SBF",
    " RINEX                  : OBS, NAV, GNAV, HNAV, LNAV, QNAV",
    "",
    " Options [default]",
    "",
    "     file         input receiver binary log file",
    "     -ts y/m/d h:m:s  start time [all]",
    "     -te y/m/d h:m:s  end time [all]",
    "     -tr y/m/d h:m:s  approximated time for RTCM",
    "     -ti tint     observation data interval (s) [all]",
    "     -tt ttol     observation data epoch tolerance (s) [0.005]",
    "     -span span   time span (h) [all]",
    "     -r format    log format type",
    "                  rtcm2= RTCM 2",
    "                  rtcm3= RTCM 3",
    "                  nov  = NovAtel OEM/4/V/6/7,OEMStar",
    "                  ubx  = ublox LEA-4T/5T/6T/7T/M8T/F9",
    "                  sbp  = Swift Navigation SBP",
    "                  hemis= Hemisphere Eclipse/Crescent",
    "                  stq  = SkyTraq S1315F",
    "                  javad= Javad GREIS",
    "                  nvs  = NVS NV08C BINR",
    "                  binex= BINEX",
    "                  rt17 = Trimble RT17",
    "                  sbf  = Septentrio SBF",
    "                  unicore = Unicore binary data output",
    "                  rinex= RINEX",
    "     -ro opt      receiver options",
    "     -f freq      number of frequencies [all]",
    "     -hc comment  rinex header: comment line",
    "     -hm marker   rinex header: marker name",
    "     -hn markno   rinex header: marker number",
    "     -ht marktype rinex header: marker type",
    "     -ho observ   rinex header: observer name and agency separated by /",
    "     -hr rec      rinex header: receiver number, type and version separated by /",
    "     -ha ant      rinex header: antenna number and type separated by /",
    "     -hp pos      rinex header: approx position x/y/z separated by /",
    "     -hd delta    rinex header: antenna delta h/e/n separated by /",
    "     -v ver       rinex version [3.04]",
    "     -od          include doppler frequency in rinex obs [off]",
    "     -os          include snr in rinex obs [off]",
    "     -oi          include iono correction in rinex nav header [off]",
    "     -ot          include time correction in rinex nav header [off]",
    "     -ol          include leap seconds in rinex nav header [off]",
    "     -halfc       half-cycle ambiguity correction [off]",
    "     -sortsats    sort observations by the RTKLib satellite index [off]",
    "     -mask   [sig[,...]] signal mask(s) (sig={G|R|E|J|S|C|I}L{1C|1P|1W|...})",
    "     -nomask [sig[,...]] signal no mask (same as above)",
    "     -x sat       exclude satellite",
    "     -y sys       exclude systems (G:GPS,R:GLO,E:GAL,J:QZS,S:SBS,C:BDS,I:IRN)",
    "     --glofcn [-7 to 6][,...]] GLONASS fcn for R01 to R32",
    "     --keepfcn    keep GLONASS fcn from the scan pass [off] (Python port)",
    "     -d dir       output directory [same as input file]",
    "     -c staid     use RINEX file name convention with staid [off]",
    "     -o ofile     output RINEX OBS file",
    "     -n nfile     output RINEX NAV file",
    "     -g gfile     output RINEX GNAV file",
    "     -h hfile     output RINEX HNAV file",
    "     -q qfile     output RINEX QNAV file",
    "     -l lfile     output RINEX LNAV file",
    "     -b cfile     output RINEX CNAV file",
    "     -i ifile     output RINEX INAV file",
    "     -s sfile     output SBAS message file",
    "     -trace level output trace level [off]",
    "",
    " If any output file specified, default output files (<file>.obs,",
    " <file>.nav, <file>.gnav, <file>.hnav, <file>.qnav, <file>.lnav,",
    " <file>.cnav, <file>.inav and <file>.sbs) are used. To obtain RINEX 2",
    " use the -v option to set the RINEX version.",
    "",
    " If receiver type is not specified, type is recognized by the input",
    " file extension as follows.",
    "     *.rtcm2       RTCM 2",
    "     *.rtcm3       RTCM 3",
    "     *.gps         NovAtel OEM4/V/6/7,OEMStar",
    "     *.ubx         u-blox LEA-4T/5T/6T/7T/M8T/F9",
    "     *.sbp         Swift Navigation SBP",
    "     *.bin         Hemisphere Eclipse/Crescent",
    "     *.stq         SkyTraq S1315F",
    "     *.jps         Javad GREIS",
    "     *.bnx,*binex  BINEX",
    "     *.rt17        Trimble RT17",
    "     *.sbf         Septentrio SBF",
    "     *.unc         Unicore",
    "     *.obs,*.*o    RINEX OBS",
    "     *.rnx         RINEX OBS",
    "     *.nav,*.*n    RINEX NAV",
]


def printhelp():
    """Print the help text and exit."""
    for s in HELP:
        sys.stderr.write("%s\n" % s)
    sys.exit(0)


def _atof(s):
    from pyrtklib.rtklib.options import (
        _atof as f,
    )

    return f(s)


def _atoi(s):
    from pyrtklib.rtklib.options import (
        _atoi as f,
    )

    return f(s)


def _sscanf_floats(s, sep, ep, n):
    """sscanf(s,"%lf<sep>%lf<sep>%lf") into ep[0:n] (stops at first failure)"""
    parts = s.split(sep)
    for k in range(min(n, len(parts))):
        p = parts[k].strip()
        try:
            ep[k] = float(p)
        except ValueError:
            # C %lf accepts a numeric prefix
            j = 0
            while j < len(p) and (p[j].isdigit() or p[j] in "+-.eE"):
                j += 1
            try:
                ep[k] = float(p[:j])
            except ValueError:
                return
            return


def convbin(format_, opt, ifile, file, dir_):
    """
    Convert the input file as set by the command line options.

    :param int format_: format (``STRFMT_???``)
    :param rnxopt_t opt: RINEX options
    :param str ifile: input file path
    :param list file: output file paths ("": default names)
    :param str dir_: directory
    :return: exit status (0: ok, 1: error)
    :rtype: int
    """
    extnav = "N" if (opt.rnxver <= 299 or opt.navsys == SYS_GPS) else "P"
    extlog = "sbs"
    ifile_ = ifile.replace("*", "0")
    deflt = not any(file[0:9])
    ofile = [""] * NOUTFILE

    def repl_ext(ext):
        p = ifile_.rfind(".")
        return (ifile_[:p] if p >= 0 else ifile_) + ext

    if file[0]:
        ofile[0] = file[0]
    elif opt.staid:
        ofile[0] = "%r%n0.%yO"
    elif deflt:
        ofile[0] = repl_ext(".obs")
    if file[1]:
        ofile[1] = file[1]
    elif opt.staid:
        ofile[1] = "%r%n0.%y" + extnav
    elif deflt:
        ofile[1] = repl_ext(".nav")
    for k, (letter, ext) in enumerate(
        (
            ("G", ".gnav"),
            ("H", ".hnav"),
            ("Q", ".qnav"),
            ("L", ".lnav"),
            ("C", ".cnav"),
            ("I", ".inav"),
        ),
        2,
    ):
        if file[k]:
            ofile[k] = file[k]
        elif opt.rnxver <= 299 and opt.staid:
            ofile[k] = "%r%n0.%y" + letter
        elif opt.rnxver <= 299 and deflt:
            ofile[k] = repl_ext(ext)
    if file[8]:
        ofile[8] = file[8]
    elif opt.staid:
        ofile[8] = "%r%n0_%y." + extlog
    elif deflt:
        p = ifile_.rfind(".")
        ofile[8] = (ifile_[:p] if p >= 0 else ifile_) + "." + extlog
    for i in range(NOUTFILE):
        if not dir_ or not ofile[i]:
            continue
        p = ofile[i].rfind(FILEPATHSEP)
        work = ofile[i][p + 1 :] if p >= 0 else ofile[i]
        ofile[i] = "%s%s%s" % (dir_, FILEPATHSEP, work)
    sys.stderr.write("input file  : %s (%s)\n" % (ifile, formatstrs[format_]))
    labels = (
        "->rinex obs : ",
        "->rinex nav : ",
        "->rinex gnav: ",
        "->rinex hnav: ",
        "->rinex qnav: ",
        "->rinex lnav: ",
        "->rinex cnav: ",
        "->rinex inav: ",
        "->sbas log  : ",
    )
    for i in range(NOUTFILE):
        if ofile[i]:
            sys.stderr.write("%s%s\n" % (labels[i], ofile[i]))
    if not convrnx(format_, opt, ifile, ofile):
        sys.stderr.write("\n")
        return 0
    sys.stderr.write("\n")
    return 1


_SYSIDX = {
    "G": RNX_SYS_GPS,
    "R": RNX_SYS_GLO,
    "E": RNX_SYS_GAL,
    "J": RNX_SYS_QZS,
    "S": RNX_SYS_SBS,
    "C": RNX_SYS_CMP,
    "I": RNX_SYS_IRN,
}


def setmask(arg, opt, mask):
    """
    Set signal mask.

    :param str arg: argument text
    :param rnxopt_t opt: RINEX options
    :param list mask: signal mask
    """
    for p in arg.split(","):
        if len(p) < 4 or p[1] != "L":
            continue
        i = _SYSIDX.get(p[0])
        if i is None:
            continue
        code = obs2code(p[2:])
        if code != CODE_NONE:
            m = list(opt.mask[i])
            m[code - 1] = "1" if mask else "0"
            opt.mask[i] = "".join(m)


def setglofcn(arg, opt):
    """
    Set GLONASS frequency channel numbers from the option text.

    :param str arg: argument text
    :param opt: processing options
    """
    parts = arg.split(",")
    for i in range(min(32, len(parts))):
        fcnstr = parts[i]
        if len(fcnstr) < 1:
            continue
        t = fcnstr.strip()
        j = 1 if t[:1] in "+-" else 0
        k = j
        while k < len(t) and t[k].isdigit():
            k += 1
        if k == j:
            sys.stderr.write("GLONASS R%02d fcn invalid '%s'\n" % (i + 1, fcnstr))
            continue
        fcn = int(t[:k])
        if fcn < -7 or fcn > 6:
            sys.stderr.write(
                "GLONASS R%02d fcn %d out of range [-7 to 6]\n" % (i + 1, fcn)
            )
            continue
        opt.glofcn[i] = fcn + 8


def get_filetime(file):
    """
    Get the start time of an input file (time tag or modified time).

    :param str file: file path
    :return: start time, or None if the file cannot be read
    :rtype: gtime_t or None
    """
    paths = expath(file, 1)
    if not paths:
        return None
    path = paths[0]
    try:
        with open(path + ".tag", "rb") as fp:
            buff = fp.read(64)
            tt = fp.read(4)
            if len(buff) == 64 and buff[:7] == b"TIMETAG" and len(tt) == 4:
                t = gtime_t()
                t.time = int.from_bytes(tt, sys.byteorder)
                t.sec = 0.0
                return t
    except OSError:
        pass
    try:
        st = os.stat(path)
    except OSError:
        return None
    tm = _time.gmtime(st.st_mtime)
    ep = [tm.tm_year, tm.tm_mon, tm.tm_mday, tm.tm_hour, tm.tm_min, tm.tm_sec]
    return utc2gpst(epoch2time(ep))


EXT_FMT = {
    ".rtcm2": STRFMT_RTCM2,
    ".rtcm3": STRFMT_RTCM3,
    ".gps": STRFMT_OEM4,
    ".ubx": STRFMT_UBX,
    ".sbp": STRFMT_SBP,
    ".bin": STRFMT_CRES,
    ".stq": STRFMT_STQ,
    ".jps": STRFMT_JAVAD,
    ".bnx": STRFMT_BINEX,
    ".binex": STRFMT_BINEX,
    ".rt17": STRFMT_RT17,
    ".sbf": STRFMT_SEPT,
    ".unc": STRFMT_UNICORE,
    ".obs": STRFMT_RINEX,
    ".rnx": STRFMT_RINEX,
    ".nav": STRFMT_RINEX,
}
NAME_FMT = {
    "rtcm2": STRFMT_RTCM2,
    "rtcm3": STRFMT_RTCM3,
    "nov": STRFMT_OEM4,
    "ubx": STRFMT_UBX,
    "sbp": STRFMT_SBP,
    "hemis": STRFMT_CRES,
    "stq": STRFMT_STQ,
    "javad": STRFMT_JAVAD,
    "nvs": STRFMT_NVS,
    "binex": STRFMT_BINEX,
    "rt17": STRFMT_RT17,
    "sbf": STRFMT_SEPT,
    "unicore": STRFMT_UNICORE,
    "rinex": STRFMT_RINEX,
}


def cmdopts(argv, opt, st):
    """
    Parse the command line options.

    :param list argv: command line arguments (None: sys.argv)
    :param rnxopt_t opt: RINEX options
    :param dict st: dict that receives ifile, ofile, dir and trace
    :return: input format (``STRFMT_???``, -1: unknown)
    :rtype: int
    """
    eps = [1980, 1, 1, 0, 0, 0]
    epe = [2037, 12, 31, 0, 0, 0]
    epr = [2010, 1, 1, 0, 0, 0]
    span = 0.0
    nf = 6
    fmt = ""
    opt.rnxver = 304
    opt.obstype = OBSTYPE_PR | OBSTYPE_CP
    opt.navsys = SYS_GPS | SYS_GLO | SYS_GAL | SYS_QZS | SYS_SBS | SYS_CMP | SYS_IRN
    opt.ttol = 0.005
    opt.keepfcn = 0
    opt.mask = ["1" * MAXCODE for _ in range(RNX_NUMSYS)]
    argc = len(argv)
    i = 1
    while i < argc:
        a = argv[i]
        has1 = i + 1 < argc
        has2 = i + 2 < argc
        if a == "-ts" and has2:
            _sscanf_floats(argv[i + 1], "/", eps, 3)
            e2 = eps[3:]
            _sscanf_floats(argv[i + 2], ":", e2, 3)
            eps[3:] = e2
            i += 2
            opt.ts = epoch2time(eps)
        elif a == "-te" and has2:
            _sscanf_floats(argv[i + 1], "/", epe, 3)
            e2 = epe[3:]
            _sscanf_floats(argv[i + 2], ":", e2, 3)
            epe[3:] = e2
            i += 2
            opt.te = epoch2time(epe)
        elif a == "-tr" and has2:
            _sscanf_floats(argv[i + 1], "/", epr, 3)
            e2 = epr[3:]
            _sscanf_floats(argv[i + 2], ":", e2, 3)
            epr[3:] = e2
            i += 2
            opt.trtcm = epoch2time(epr)
        elif a == "-ti" and has1:
            i += 1
            opt.tint = _atof(argv[i])
        elif a == "-tt" and has1:
            i += 1
            opt.ttol = _atof(argv[i])
        elif a == "-span" and has1:
            i += 1
            span = _atof(argv[i])
        elif a == "-r" and has1:
            i += 1
            fmt = argv[i]
        elif a == "-ro" and has1:
            i += 1
            opt.rcvopt = argv[i]
        elif a == "-f" and has1:
            i += 1
            nf = _atoi(argv[i])
        elif a == "-hc" and has1:
            i += 1
            rnxcomment(opt, argv[i])
        elif a == "-hm" and has1:
            i += 1
            opt.marker = argv[i]
        elif a == "-hn" and has1:
            i += 1
            opt.markerno = argv[i]
        elif a == "-ht" and has1:
            i += 1
            opt.markertype = argv[i]
        elif a == "-ho" and has1:
            i += 1
            for j, p in enumerate([t for t in argv[i].split("/") if t][:2]):
                opt.name[j] = p
        elif a == "-hr" and has1:
            i += 1
            for j, p in enumerate([t for t in argv[i].split("/") if t][:3]):
                opt.rec[j] = p
        elif a == "-ha" and has1:
            i += 1
            for j, p in enumerate([t for t in argv[i].split("/") if t][:3]):
                opt.ant[j] = p
        elif a == "-hp" and has1:
            i += 1
            for j, p in enumerate([t for t in argv[i].split("/") if t][:3]):
                opt.apppos[j] = _atof(p)
        elif a == "-hd" and has1:
            i += 1
            for j, p in enumerate([t for t in argv[i].split("/") if t][:3]):
                opt.antdel[j] = _atof(p)
        elif a == "-v" and has1:
            i += 1
            opt.rnxver = int(math.floor(_atof(argv[i]) * 100.0 + 0.5))
        elif a == "-od":
            opt.obstype |= OBSTYPE_DOP
        elif a == "-os":
            opt.obstype |= OBSTYPE_SNR
        elif a == "-oi":
            opt.outiono = 1
        elif a == "-ot":
            opt.outtime = 1
        elif a == "-ol":
            opt.outleaps = 1
        elif a == "-scan":
            pass
        elif a == "-halfc":
            opt.halfcyc = 1
        elif a == "-sortsats":
            opt.sortsats = 1
        elif a == "-mask" and has1:
            opt.mask = ["0" * MAXCODE for _ in range(RNX_NUMSYS)]
            i += 1
            setmask(argv[i], opt, 1)
        elif a == "-nomask" and has1:
            i += 1
            setmask(argv[i], opt, 0)
        elif a == "-x" and has1:
            i += 1
            sat = satid2no(argv[i])
            if sat:
                opt.exsats[sat - 1] = 1
        elif a == "-y" and has1:
            i += 1
            s = argv[i]
            m = {
                "G": SYS_GPS,
                "R": SYS_GLO,
                "E": SYS_GAL,
                "J": SYS_QZS,
                "S": SYS_SBS,
                "C": SYS_CMP,
                "I": SYS_IRN,
            }.get(s, 0)
            opt.navsys &= ~m
        elif a == "--glofcn" and has1:
            i += 1
            setglofcn(argv[i], opt)
        elif a == "--keepfcn":
            opt.keepfcn = 1
        elif a == "-d" and has1:
            i += 1
            st["dir"] = argv[i]
        elif a == "-c" and has1:
            i += 1
            opt.staid = argv[i]
        elif a in ("-o", "-n", "-g", "-h", "-q", "-l", "-b", "-i", "-s") and has1:
            i += 1
            st["ofile"]["onghqlbis".index(a[1])] = argv[i]
        elif a == "-trace" and has1:
            i += 1
            st["trace"] = _atoi(argv[i])
        elif a == "--version":
            sys.stderr.write("convbin RTKLIB %s %s\n" % (VER_RTKLIB, PATCH_LEVEL))
            sys.exit(0)
        elif a.startswith("-"):
            printhelp()
        else:
            st["ifile"] = a
        i += 1
    if span > 0.0 and opt.ts.time:
        opt.te = timeadd(opt.ts, span * 3600.0 - 1e-3)
    for k, f in enumerate(
        (
            FREQTYPE_L1,
            FREQTYPE_L2,
            FREQTYPE_L3,
            FREQTYPE_L4,
            FREQTYPE_L5,
            FREQTYPE_L6,
            FREQTYPE_ALL,
        ),
        1,
    ):
        if nf >= k:
            opt.freqtype |= f
    if opt.trtcm.time == 0:
        if opt.ts.time != 0:
            opt.trtcm = opt.ts
        elif opt.te.time != 0:
            opt.trtcm = opt.te
        else:
            t = get_filetime(st["ifile"])
            if t is not None:
                opt.trtcm = t
    if fmt:
        return NAME_FMT.get(fmt, -1)
    paths = expath(st["ifile"], 1)
    if not paths:
        return -1
    path = paths[0]
    p = path.rfind(".")
    if p < 0:
        return -1
    ext = path[p:]
    if ext in EXT_FMT:
        return EXT_FMT[ext]
    if ext[3:] in ("o", "O", "n", "N"):
        return STRFMT_RINEX
    return -1


def _showmsg(msg):
    sys.stderr.write(msg)
    sys.stderr.write("\r" if msg else "\n")
    return 0


def main(argv=None):
    """
    Main entry point of the command line tool.

    :param argv: command line arguments (None: sys.argv)
    :type argv: list or None
    :return: exit status (0: ok)
    :rtype: int
    """
    set_showmsg(_showmsg)
    if argv is None:
        argv = sys.argv[1:]
    argv = ["convbin"] + list(argv)
    opt = rnxopt_t()
    st = {"ifile": "", "ofile": [""] * NOUTFILE, "dir": "", "trace": 0}
    format_ = cmdopts(argv, opt, st)
    if not st["ifile"]:
        sys.stderr.write("no input file\n")
        return 1
    if format_ < 0:
        sys.stderr.write("input format can not be recognized\n")
        return 1
    opt.prog = "%s %s %s" % (PRGNAME, VER_RTKLIB, PATCH_LEVEL)
    if st["trace"] > 0:
        traceopen(TRACEFILE)
        tracelevel(st["trace"])
    stat = convbin(format_, opt, st["ifile"], st["ofile"], st["dir"])
    traceclose()
    if stat and opt.dropped:
        sys.stderr.write("warning: " + dropped_msg(opt) + "\n")
    return 0 if stat else 1


if __name__ == "__main__":
    sys.exit(main())
