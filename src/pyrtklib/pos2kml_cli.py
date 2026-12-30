"""
pos2kml_cli.py : convert positions to google earth KML, GPX or CSV file

Python port of RTKLIB app/consapp/pos2kml/pos2kml.c (rtklibexplorer 2.5.1).
Copyright (C) 2007-2016 by T.TAKASU, All rights reserved. (BSD-2-Clause)

Usage::

    python -m pyrtklib pos2kml [option]... file [...]

Same options as C."""

import sys

from pyrtklib.rtklib.convgpx import convgpx
from pyrtklib.rtklib.convkml import convcsv, convkml
from pyrtklib.rtklib.rtkcmn import epoch2time
from pyrtklib.rtklib.rtklib_h import PATCH_LEVEL, VER_RTKLIB, gtime_t

help_ = [
    "",
    " usage: pos2kml [option]... file [...]",
    "",
    " Read solution file(s) and convert it to Google Earth KML file or GPX file.",
    " Each line in the input file shall contain fields of time, position fields ",
    " (latitude/longitude/height or x/y/z-ecef), and quality flag(option). The line",
    " started with '%', '#', ';' is treated as comment. Command options are as ",
    " follows. ([]:default)",
    "",
    " -h        print help",
    " -o file   output file [infile + .kml]",
    " -c color  track color (0:off,1:white,2:green,3:orange,4:red,5:yellow) [5]",
    " -p color  point color (0:off,1:white,2:green,3:orange,4:red,5:by qflag) [5]",
    " -a        output altitude information [off]",
    " -ag       output geodetic altitude [off]",
    " -tg       output time stamp of gpst [off]",
    " -tu       output time stamp of utc [gpst]",
    " -i tint   output time interval (s) (0:all) [0]",
    " -q qflg   output q-flags (0:all) [0]",
    " -m        output a single mean position [false]",
    " -n        output point name [none]",
    " -lonlat   CSV format order longitude / latitude [latitude/longitude]",
    " -f n e h  add north/east/height offset to position (m) [0 0 0]",
    " -gpx      output GPX file -csv      output CSV file",
]


def _atof(s: str) -> float:
    import re

    m = re.match(r"\s*[+-]?(\d+\.?\d*([eE][+-]?\d+)?|\.\d+([eE][+-]?\d+)?)", s)
    return float(m.group(0)) if m else 0.0


def _atoi(s: str) -> int:
    import re

    m = re.match(r"\s*[+-]?\d+", s)
    return int(m.group(0)) if m else 0


def _scan3(s: str, sep: str, ep, off: int):
    """sscanf(s,"%lf<sep>%lf<sep>%lf",...): fills what parses"""
    parts = s.split(sep)
    for k in range(3):
        if k >= len(parts):
            return
        try:
            ep[off + k] = float(parts[k])
        except ValueError:
            v = _atof(parts[k])
            if v == 0.0 and not parts[k].strip()[:1].isdigit():
                return
            ep[off + k] = v
            return


def printhelp():
    """Print the help text and exit."""
    for line in help_:
        sys.stderr.write(line + "\n")
    sys.exit(0)


def main(argv=None) -> int:
    """
    Main entry point of the command line tool.

    :param argv: command line arguments (None: sys.argv)
    :type argv: list or None
    :return: exit status (0: ok)
    :rtype: int
    """
    argv = sys.argv[1:] if argv is None else argv
    argv = ["pos2kml"] + list(argv)
    argc = len(argv)
    outalt = outtime = qflg = gpx = csv = 0
    tcolor = pcolor = 5
    mean = csvorder = 0
    infile = []
    outfile = ""
    name = None
    offset = [0.0, 0.0, 0.0]
    tint = 0.0
    es = [2000.0, 1.0, 1.0, 0.0, 0.0, 0.0]
    ee = [2000.0, 1.0, 1.0, 0.0, 0.0, 0.0]
    ts = gtime_t()
    te = gtime_t()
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
        elif a == "-c" and i + 1 < argc:
            i += 1
            tcolor = _atoi(argv[i])
        elif a == "-p" and i + 1 < argc:
            i += 1
            pcolor = _atoi(argv[i])
        elif a == "-f" and i + 3 < argc:
            for j in range(3):
                i += 1
                offset[j] = _atof(argv[i])
        elif a == "-a":
            outalt = 1
        elif a == "-ag":
            outalt = 2
        elif a == "-tg":
            outtime = 1
        elif a == "-tu":
            outtime = 2
        elif a == "-lonlat":
            csvorder = 1
        elif a == "-i" and i + i < argc:  # (sic) as in C
            i += 1
            tint = _atof(argv[i])
        elif a == "-q" and i + i < argc:  # (sic) as in C
            i += 1
            qflg = _atoi(argv[i])
        elif a == "-m":
            mean = 1
        elif a == "-n" and i + 1 < argc:
            i += 1
            name = argv[i]
        elif a == "-gpx":
            gpx = 1
        elif a == "-csv":
            csv = 1
        elif a == "--version":
            sys.stderr.write("pos2kml RTKLIB %s %s\n" % (VER_RTKLIB, PATCH_LEVEL))
            sys.exit(0)
        elif a.startswith("-"):
            printhelp()
        elif len(infile) < 32:
            infile.append(a)
        i += 1
    if tcolor < 0 or tcolor > 5 or pcolor < 0 or pcolor > 5:
        sys.stderr.write("pos2kml : command option error\n")
        return 1
    if not infile:
        sys.stderr.write("pos2kml : no input file\n")
        return 1
    for k, f in enumerate(infile):
        if gpx:
            stat = convgpx(
                f,
                outfile,
                ts,
                te,
                tint,
                qflg,
                mean,
                name,
                offset,
                tcolor,
                pcolor,
                outalt,
                outtime,
            )
        elif csv:
            stat = convcsv(
                f,
                outfile,
                ts,
                te,
                tint,
                qflg,
                mean,
                name,
                offset,
                outalt,
                outtime,
                csvorder,
            )
        else:
            stat = convkml(
                f,
                outfile,
                ts,
                te,
                tint,
                qflg,
                mean,
                name,
                offset,
                tcolor,
                pcolor,
                outalt,
                outtime,
            )
        msg = {
            -1: "file read error",
            -2: "file format error",
            -3: "no input data",
            -4: "file write error",
        }.get(stat)
        if msg:
            sys.stderr.write("pos2kml : %s (%d)\n" % (msg, k + 1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
