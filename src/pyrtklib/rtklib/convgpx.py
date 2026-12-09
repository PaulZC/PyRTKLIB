"""
convgpx.py

Python port of convgpx.c (rtklibexplorer RTKLIB 2.5.1): convert solutions to
GPX file.

Copyright (C) 2016 T.Takasu (BSD-2-Clause). Python port for PyRTKLIB.
"""

# pylint: disable=invalid-name,too-many-arguments,too-many-locals

import sys

from pyrtklib.rtklib.convkml import _ep_str, _outname, _read_offset, _time
from pyrtklib.rtklib.geoid import geoidh
from pyrtklib.rtklib.rtkcmn import ecef2pos, norm, time2epoch, trace
from pyrtklib.rtklib.rtklib_h import R2D, VER_RTKLIB
from pyrtklib.rtklib.solution import freesolbuf

HEADXML = '<?xml version="1.0" encoding="UTF-8"?>\n'
HEADGPX = '<gpx version="1.1" creator="%s" xmlns="%s">\n'
TAILGPX = "</gpx>"
XMLNS = "http://www.topografix.com/GPX/1/1"


def outpoint(fp, time, pos, label, stat, outalt, outtime):
    """output waypoint"""
    fix_label = ["fix", "float", "sbas", "dgps", "3d", "ppp"]
    fp.write('<wpt lat="%.9f" lon="%.9f">\n' % (pos[0] * R2D, pos[1] * R2D))
    if outalt:
        fp.write(" <ele>%.4f</ele>\n" % (pos[2] - (geoidh(pos) if outalt == 2 else 0.0)))
    if outtime:
        ep = time2epoch(_time(time, outtime))
        fp.write(" <time>%s</time>\n" % _ep_str(ep))
    if outalt == 2:
        fp.write(" <geoidheight>%.4f</geoidheight>\n" % geoidh(pos))
    if 1 <= stat <= 6:
        fp.write(" <fix>%s</fix>\n" % fix_label[stat - 1])
    if label:
        fp.write(" <name>%s</name>\n" % label)
    fp.write("</wpt>\n")


def outtrack(fp, solbuf, name, outalt, outtime):
    """output track"""
    fp.write("<trk>\n")
    if name:
        fp.write(" <name>%s</name>\n" % name)
    fp.write(" <trkseg>\n")
    for i in range(solbuf.n):
        pos = ecef2pos(solbuf.data[i].rr)
        fp.write('  <trkpt lat="%.9f" lon="%.9f">\n' % (pos[0] * R2D, pos[1] * R2D))
        if outalt:
            fp.write("   <ele>%.4f</ele>\n" % (pos[2] - (geoidh(pos) if outalt == 2 else 0.0)))
        if outtime:
            ep = time2epoch(_time(solbuf.data[i].time, outtime))
            fp.write("   <time>%s</time>\n" % _ep_str(ep))
        if outalt == 2:
            fp.write("   <geoidheight>%.4f</geoidheight>\n" % geoidh(pos))
        fp.write("  </trkpt>\n")
    fp.write(" </trkseg>\n</trk>\n")


def savegpx(file, solbuf, name, outtrk, outpnt, outalt, outtime) -> int:
    """save gpx file"""
    try:
        fp = open(file, "w", encoding="utf-8")  # pylint: disable=consider-using-with
    except OSError:
        sys.stderr.write("file open error : %s\n" % file)
        return 0
    with fp:
        fp.write(HEADXML)
        fp.write(HEADGPX % ("RTKLIB " + VER_RTKLIB, XMLNS))
        if outpnt:
            for i in range(solbuf.n):
                pos = ecef2pos(solbuf.data[i].rr)
                outpoint(fp, solbuf.data[i].time, pos, name if solbuf.n == 1 else "",
                         solbuf.data[i].stat, outalt, outtime)
        if norm(solbuf.rb, 3) > 0.0:
            pos = ecef2pos(solbuf.rb)
            outpoint(fp, solbuf.data[0].time, pos, "Reference Position", 0, outalt, 0)
        if outtrk:
            outtrack(fp, solbuf, name, outalt, outtime)
        fp.write("%s\n" % TAILGPX)
    return 1


def convgpx(infile, outfile, ts, te, tint, qflg, mean, name, offset, outtrk, outpnt,
            outalt, outtime) -> int:
    """convert solutions to GPX file
    return : status (0:ok,-1:file read,-2:file format,-3:no data,-4:file write)"""
    trace(3, "convgpx : infile=%s outfile=%s\n" % (infile, outfile))
    file = _outname(infile, outfile, ".gpx")
    solbuf = _read_offset([infile], ts, te, tint, qflg, mean, offset)
    if solbuf is None:
        return -1
    r = 0 if savegpx(file, solbuf, name, outtrk, outpnt, outalt, outtime) else -4
    freesolbuf(solbuf)
    return r
