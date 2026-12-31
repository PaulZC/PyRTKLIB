"""
rnx2rtkp_cli.py : read rinex obs/nav files and compute receiver positions

Python port of RTKLIB app/consapp/rnx2rtkp/rnx2rtkp.c (rtklibexplorer 2.5.1).
Copyright (C) 2007-2016 by T.TAKASU, All rights reserved. (BSD-2-Clause)
See LICENSE.md.

Usage::

    python -m pyrtklib.rnx2rtkp_cli [option]... file file [...]

Same options as the C rnx2rtkp; run with -? for help."""

import re
import sys

from pyrtklib.rtklib.rtklib_h import (
    D2R,
    GLO_ARMODE_ON,
    PATCH_LEVEL,
    PMODE_KINEMA,
    POSOPT_POS_LLH,
    POSOPT_POS_XYZ,
    POSOPT_SINGLE,
    SOLF_ENU,
    SOLF_NMEA,
    SOLF_XYZ,
    SYS_CMP,
    SYS_GAL,
    SYS_GLO,
    SYS_GPS,
    SYS_IRN,
    SYS_QZS,
    TIMES_UTC,
    VER_RTKLIB,
    filopt_t,
    gtime_t,
    prcopt_default,
    solopt_default,
)
from pyrtklib.rtklib import rtkcmn
from pyrtklib.rtklib.rtkcmn import epoch2time, pos2ecef, traceopen, tracelevel
from pyrtklib.rtklib.options import getsysopts, loadopts, resetsysopts, sysopts
from pyrtklib.rtklib.postpos import postpos

PROGNAME = "rnx2rtkp"
MAXFILE = 16

HELP = [
    "",
    " usage: rnx2rtkp [option]... file file [...]",
    "",
    " Read RINEX OBS/NAV/GNAV/HNAV/CLK, SP3, SBAS message log files and compute ",
    " receiver (rover) positions and output position solutions.",
    " The first RINEX OBS file shall contain receiver (rover) observations. For the",
    " relative mode, the second RINEX OBS file shall contain reference",
    " (base station) receiver observations. At least one RINEX NAV/GNAV/HNAV",
    " file shall be included in input files. To use SP3 precise ephemeris, specify",
    " the path in the files. The extension of the SP3 file shall be .sp3 or .eph.",
    " All of the input file paths can include wild-cards (*). To avoid command",
    ' line deployment of wild-cards, use "..." for paths with wild-cards.',
    " Command line options are as follows ([]:default). A maximum number of",
    " input files is currently set to 16. With -k option, the",
    " processing options are input from the configuration file. In this case,",
    " command line options precede options in the configuration file.",
    "",
    " -?        print help",
    " -k file   input options from configuration file [off]",
    " -o file   set output file [stdout]",
    " -ts ds ts start day/time (ds=y/m/d ts=h:m:s) [obs start time]",
    " -te de te end day/time   (de=y/m/d te=h:m:s) [obs end time]",
    " -ti tint  time interval (sec) [all]",
    " -p mode   mode (0:single,1:dgps,2:kinematic,3:static,4:static-start,",
    "                 5:moving-base,6:fixed,7:ppp-kinematic,8:ppp-static,9:ppp-fixed) [2]",
    " -m mask   elevation mask angle (deg) [15]",
    " -sys s[,s...] nav system(s) (s=G:GPS,R:GLO,E:GAL,J:QZS,C:BDS,I:IRN) [G|R]",
    " -f freq   number of frequencies for relative mode (1:L1,2:L1+L2,3:L1+L2+L5) [2]",
    " -v thres  validation threshold for integer ambiguity (0.0:no AR) [3.0]",
    " -b        backward solutions [off]",
    " -c        forward/backward combined solutions [off]",
    " -i        instantaneous integer ambiguity resolution [off]",
    " -h        fix and hold for integer ambiguity resolution [off]",
    " -bl bl,std     baseline distance and stdev",
    " -e        output x/y/z-ecef position [latitude/longitude/height]",
    " -a        output e/n/u-baseline [latitude/longitude/height]",
    " -n        output NMEA-0183 GGA sentence [off]",
    " -g        output latitude/longitude in the form of ddd mm ss.ss' [ddd.ddd]",
    " -t        output time in the form of yyyy/mm/dd hh:mm:ss.ss [sssss.ss]",
    " -u        output time in utc [gpst]",
    " -d col    number of decimals in time [3]",
    " -s sep    field separator [' ']",
    " -r x y z  reference (base) receiver ecef pos (m) [average of single pos]",
    "           rover receiver ecef pos (m) for fixed or ppp-fixed mode",
    " -l lat lon hgt reference (base) receiver latitude/longitude/height (deg/m)",
    "           rover latitude/longitude/height for fixed or ppp-fixed mode",
    " -y level  output solution status (0:off,1:states,2:residuals) [0]",
    " -x level  debug trace level (0:off) [0]",
    " --rover list rover names for processing, separated by a space",
    " --base list  base names for processing, separated by a space",
    " --version display release version",
]


def _showmsg(msg):
    sys.stderr.write(msg + "\r")
    sys.stderr.flush()
    return 0


def _printhelp():
    for line in HELP:
        sys.stderr.write(line + "\n")
    sys.exit(0)


def _atof(s):
    """C atof: parse the longest leading float, 0.0 if none"""
    m = re.match(r"\s*[+-]?(\d+\.?\d*([eE][+-]?\d+)?|\.\d+([eE][+-]?\d+)?)", s)
    return float(m.group(0)) if m else 0.0


def _atoi(s):
    m = re.match(r"\s*[+-]?\d+", s)
    return int(m.group(0)) if m else 0


def _scan3(s, sep, dst, off):
    """sscanf(s,"%lf<sep>%lf<sep>%lf",dst+off...): fills until a field fails"""
    for k, f in enumerate(s.split(sep)[:3]):
        try:
            dst[off + k] = float(f)
        except ValueError:
            break


def main(argv=None):
    """
    Main entry point of the command line tool.

    :param argv: command line arguments (None: sys.argv)
    :type argv: list or None
    :return: exit status (0: ok)
    :rtype: int
    """
    argv = list(sys.argv if argv is None else [PROGNAME] + list(argv))
    argc = len(argv)
    rtkcmn.set_showmsg(_showmsg)

    prcopt = prcopt_default()
    solopt = solopt_default()
    filopt = filopt_t()
    ts, te = gtime_t(), gtime_t()
    tint = 0.0
    es = [2000, 1, 1, 0, 0, 0]
    ee = [2000, 12, 31, 23, 59, 59]
    infile = []
    outfile = ""
    rover = base = ""

    prcopt.mode = PMODE_KINEMA
    prcopt.navsys = 0
    prcopt.refpos = POSOPT_SINGLE
    prcopt.glomodear = GLO_ARMODE_ON
    solopt.timef = 0
    solopt.prog = "%s ver.%s %s" % (PROGNAME, VER_RTKLIB, PATCH_LEVEL)

    # load options from configuration file
    i = 1
    while i < argc:
        if argv[i] == "-k" and i + 1 < argc:
            resetsysopts()
            i += 1
            if not loadopts(argv[i], sysopts):
                return 1
            getsysopts(prcopt, solopt, filopt)
        i += 1

    i = 1
    while i < argc:
        a = argv[i]
        if a == "-o" and i + 1 < argc:
            i += 1
            outfile = argv[i]
        elif a == "-ts" and i + 2 < argc:
            _scan3(argv[i + 1], "/", es, 0)
            _scan3(argv[i + 2], ":", es, 3)
            i += 2
            ts = epoch2time(es)
        elif a == "-te" and i + 2 < argc:
            _scan3(argv[i + 1], "/", ee, 0)
            _scan3(argv[i + 2], ":", ee, 3)
            i += 2
            te = epoch2time(ee)
        elif a == "-ti" and i + 1 < argc:
            i += 1
            tint = _atof(argv[i])
        elif a == "-k" and i + 1 < argc:
            i += 1
        elif a == "-p" and i + 1 < argc:
            i += 1
            prcopt.mode = _atoi(argv[i])
        elif a == "-f" and i + 1 < argc:
            i += 1
            prcopt.nf = _atoi(argv[i])
        elif a == "-sys" and i + 1 < argc:
            i += 1
            prcopt.navsys = 0
            sysmap = {
                "G": SYS_GPS,
                "R": SYS_GLO,
                "E": SYS_GAL,
                "J": SYS_QZS,
                "C": SYS_CMP,
                "I": SYS_IRN,
            }
            # C checks the first char, then the char at each ',' (switch on ',')
            s = argv[i]
            p = 0
            while p < len(s):
                prcopt.navsys |= sysmap.get(s[p], 0)
                q = s.find(",", p)
                if q < 0:
                    break
                p = q + 1  # C loop p++ after p=strchr(p,',')
        elif a == "-m" and i + 1 < argc:
            i += 1
            prcopt.elmin = _atof(argv[i]) * D2R
        elif a == "-v" and i + 1 < argc:
            i += 1
            prcopt.thresar[0] = _atof(argv[i])
        elif a == "-s" and i + 1 < argc:
            i += 1
            solopt.sep = argv[i]
        elif a == "-d" and i + 1 < argc:
            i += 1
            solopt.timeu = _atoi(argv[i])
        elif a == "-b":
            prcopt.soltype = 1
        elif a == "-c":
            prcopt.soltype = 2
        elif a == "-i":
            prcopt.modear = 2
        elif a == "-h":
            prcopt.modear = 3
        elif a == "-t":
            solopt.timef = 1
        elif a == "-u":
            solopt.times = TIMES_UTC
        elif a == "-e":
            solopt.posf = SOLF_XYZ
        elif a == "-a":
            solopt.posf = SOLF_ENU
        elif a == "-n":
            solopt.posf = SOLF_NMEA
        elif a == "-g":
            solopt.degf = 1
        elif a == "-bl" and i + 2 < argc:
            for j in range(2):
                i += 1
                prcopt.baseline[j] = _atof(argv[i])
        elif a == "-r" and i + 3 < argc:
            prcopt.refpos = prcopt.rovpos = POSOPT_POS_XYZ
            for j in range(3):
                i += 1
                prcopt.rb[j] = _atof(argv[i])
            prcopt.ru[0:3] = prcopt.rb[0:3]
        elif a == "-l" and i + 3 < argc:
            prcopt.refpos = prcopt.rovpos = POSOPT_POS_LLH
            pos = [0.0] * 3
            for j in range(3):
                i += 1
                pos[j] = _atof(argv[i])
            pos[0] *= D2R
            pos[1] *= D2R
            rb = pos2ecef(pos)
            prcopt.rb[0:3] = rb[0:3]
            prcopt.ru[0:3] = rb[0:3]
        elif a == "--rover" and i + 1 < argc:
            i += 1
            rover = argv[i]
        elif a == "--base" and i + 1 < argc:
            i += 1
            base = argv[i]
        elif a == "-y" and i + 1 < argc:
            i += 1
            solopt.sstat = _atoi(argv[i])
        elif a == "-x" and i + 1 < argc:
            i += 1
            solopt.trace = _atoi(argv[i])
        elif a == "--version":
            sys.stderr.write("rnx2rtkp RTKLIB %s %s\n" % (VER_RTKLIB, PATCH_LEVEL))
            sys.exit(0)
        elif a.startswith("-"):
            _printhelp()
        elif len(infile) < MAXFILE:
            infile.append(a)
        i += 1

    if not prcopt.navsys:
        prcopt.navsys = SYS_GPS | SYS_GLO | SYS_GAL | SYS_CMP
    if not infile:
        _showmsg("error : no input file")
        return 1
    if solopt.trace > 0:
        if not filopt.trace:
            filopt.trace = "%s.trace" % PROGNAME
        traceopen(filopt.trace)
        tracelevel(solopt.trace)
    ret = postpos(
        ts,
        te,
        tint,
        0.0,
        prcopt,
        solopt,
        filopt,
        infile,
        len(infile),
        outfile,
        rover,
        base,
    )
    if not ret:
        sys.stderr.write("%40s\r" % "")
    return 1 if ret else 0


if __name__ == "__main__":
    sys.exit(main())
