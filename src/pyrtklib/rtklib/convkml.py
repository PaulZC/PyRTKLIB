"""
convkml.py

Python port of convkml.c (rtklibexplorer RTKLIB 2.5.1): convert solutions to
Google Earth KML file (convkml) or CSV file (convcsv).

Copyright (C) 2007-2017 T.Takasu (BSD-2-Clause). Python port for PyRTKLIB.
"""

import math
import sys

from pyrtklib.rtklib.geoid import geoidh
from pyrtklib.rtklib.rtkcmn import (
    ecef2pos,
    enu2ecef,
    expath,
    gpst2utc,
    norm,
    time2epoch,
    timeadd,
    trace,
)
from pyrtklib.rtklib.rtklib_h import MAXEXFILE, R2D
from pyrtklib.rtklib.solution import freesolbuf, readsolt
from pyrtklib.rtklib.rtklib_h import solbuf_t

SIZP = 0.2
SIZR = 0.3
TINT = 60.0
head1 = '<?xml version="1.0" encoding="UTF-8"?>'
head2 = '<kml xmlns="http://earth.google.com/kml/2.1">'
mark = "http://maps.google.com/mapfiles/kml/pal2/icon18.png"


def _fmod(x: float, y: float) -> float:
    return math.fmod(x, y)


def _ep_str(ep) -> str:
    return "%04.0f-%02.0f-%02.0fT%02.0f:%02.0f:%05.2fZ" % tuple(ep[:6])


def _time(time, outtime):
    if outtime == 2:
        time = gpst2utc(time)
    elif outtime == 3:
        time = timeadd(gpst2utc(time), 9 * 3600.0)
    return time


def outtrack(  # pylint: disable=unused-argument
    f, solbuf, name, color, outalt, outtime
):
    """
    Output track.

    :param file f: output file object
    :param solbuf_t solbuf: solution buffer
    :param name: name
    :type name: str or None
    :param str color: color
    :param int outalt: output altitude (0: off, 1: ellipsoidal, 2: geodetic)
    :param int outtime: output time (0: off, 1: GPST, 2: UTC, 3: JST)
    """
    w = f.write
    w("<Placemark>\n")
    if name is None:
        name = "Rover Track"
    w("<name>%s</name>\n" % name)
    w("<Style>\n<LineStyle>\n<color>%s</color>\n</LineStyle>\n</Style>\n" % color)
    w("<LineString>\n")
    if outalt:
        w("<altitudeMode>absolute</altitudeMode>\n")
    w("<coordinates>\n")
    for i in range(solbuf.n):
        pos = ecef2pos(solbuf.data[i].rr)
        if outalt == 0:
            pos[2] = 0.0
        elif outalt == 2:
            pos[2] -= geoidh(pos)
        w("%13.9f,%12.9f,%5.3f\n" % (pos[1] * R2D, pos[0] * R2D, pos[2]))
    w("</coordinates>\n</LineString>\n</Placemark>\n")


def outpoint(fp, time, pos, label, name, style, outalt, outtime):
    """
    Output point.

    :param file fp: file object
    :param gtime_t time: time
    :param list pos: geodetic position {lat,lon,h} (rad,m)
    :param str label: label
    :param name: name
    :type name: str or None
    :param int style: style
    :param int outalt: output altitude (0: off, 1: ellipsoidal, 2: geodetic)
    :param int outtime: output time (0: off, 1: GPST, 2: UTC, 3: JST)
    """
    w = fp.write
    alt = 0.0
    w("<Placemark>\n")
    if label:
        w("<name>%s</name>\n" % label)
    w("<styleUrl>#P%d</styleUrl>\n" % style)
    if outtime:
        ep = time2epoch(_time(time, outtime))
        if not label and _fmod(ep[5] + 0.005, TINT) < 0.01:
            s = "%02.0f:%02.0f" % (ep[3], ep[4])
            if name is not None:
                w("<name>%s %s</name>\n" % (name, s))
            else:
                w("<name>%s</name>\n" % s)
        w("<TimeStamp><when>%s</when></TimeStamp>\n" % _ep_str(ep))
    w("<Point>\n")
    if outalt:
        w("<extrude>1</extrude>\n<altitudeMode>absolute</altitudeMode>\n")
        alt = pos[2] - (geoidh(pos) if outalt == 2 else 0.0)
    w(
        "<coordinates>%13.9f,%12.9f,%5.3f</coordinates>\n"
        % (pos[1] * R2D, pos[0] * R2D, alt)
    )
    w("</Point>\n</Placemark>\n")


def savekml(file, solbuf, name, tcolor, pcolor, outalt, outtime) -> int:
    """
    Save KML file.

    :param str file: file path
    :param solbuf_t solbuf: solution buffer
    :param name: name
    :type name: str or None
    :param int tcolor: track color (0: none, 1: white, 2: green, 3: orange, 4: red, 5:
        yellow)
    :param int pcolor: point color (0: none, 1: white, 2: green, 3: orange, 4: red, 5:
        by quality flag)
    :param int outalt: output altitude (0: off, 1: ellipsoidal, 2: geodetic)
    :param int outtime: output time (0: off, 1: GPST, 2: UTC, 3: JST)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    qcolor = [0, 1, 2, 5, 4, 3, 0]
    color = ["ffffffff", "ff008800", "ff00aaff", "ff0000ff", "ff00ffff", "ffff00ff"]
    try:
        fp = open(file, "w", encoding="utf-8")
    except OSError:
        sys.stderr.write("file open error : %s\n" % file)
        return 0
    with fp:
        fp.write("%s\n%s\n" % (head1, head2))
        fp.write("<Document>\n")
        for i in range(6):
            fp.write('<Style id="P%d">\n' % i)
            fp.write("  <IconStyle>\n")
            fp.write("    <color>%s</color>\n" % color[i])
            fp.write("    <scale>%.1f</scale>\n" % (SIZR if i == 0 else SIZP))
            fp.write("    <Icon><href>%s</href></Icon>\n" % mark)
            fp.write("  </IconStyle>\n")
            fp.write("</Style>\n")
        if tcolor > 0:
            outtrack(fp, solbuf, name, color[tcolor - 1], outalt, outtime)
        if pcolor > 0:
            fp.write("<Folder>\n  <name>Rover Position</name>\n")
            for i in range(solbuf.n):
                pos = ecef2pos(solbuf.data[i].rr)
                label = (name or "") if solbuf.n == 1 else ""
                outpoint(
                    fp,
                    solbuf.data[i].time,
                    pos,
                    label,
                    name,
                    qcolor[solbuf.data[i].stat] if pcolor == 5 else pcolor - 1,
                    outalt,
                    outtime,
                )
            fp.write("</Folder>\n")
        if norm(solbuf.rb, 3) > 0.0:
            pos = ecef2pos(solbuf.rb)
            outpoint(
                fp, solbuf.data[0].time, pos, "Reference Position", None, 0, outalt, 0
            )
        fp.write("</Document>\n</kml>\n")
    return 1


def _outname(infile: str, outfile: str, ext: str) -> str:
    if outfile:
        return outfile
    p = infile.rfind(".")
    return infile[:p] + ext if p >= 0 else infile + ext


def _read_offset(infile_list, ts, te, tint, qflg, mean, offset, rb=True):
    solbuf = solbuf_t()
    if not readsolt(infile_list, len(infile_list), ts, te, tint, qflg, mean, solbuf):
        return None
    rr = [0.0, 0.0, 0.0]
    for i in range(3):
        for j in range(solbuf.n):
            rr[i] += solbuf.data[j].rr[i]
        rr[i] = rr[i] / solbuf.n if solbuf.n else math.nan  # (C: 0/0)
    pos = ecef2pos(rr)
    dr = enu2ecef(pos, list(offset))
    for i in range(solbuf.n):
        for j in range(3):
            solbuf.data[i].rr[j] += dr[j]
    if rb and norm(solbuf.rb, 3) > 0.0:
        for i in range(3):
            solbuf.rb[i] += dr[i]
    return solbuf


def convkml(
    infile,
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
) -> int:
    """
    Convert solutions to a Google Earth KML file.

    :param str infile: input solutions file (wild-card (``*``) is expanded)
    :param str outfile: output KML file path ("": <infile>.kml)
    :param gtime_t ts: start time (time.time == 0: no limit)
    :param gtime_t te: end time (time.time == 0: no limit)
    :param float tint: time interval (s) (0.0: all)
    :param int qflg: quality flag (0: all)
    :param int mean: calculate the mean when true
    :param name: point name
    :type name: str or None
    :param list offset: add offset {east,north,up} (m)
    :param int tcolor: track color (0: none, 1: white, 2: green, 3: orange, 4: red, 5:
        yellow)
    :param int pcolor: point color (0: none, 1: white, 2: green, 3: orange, 4: red, 5:
        by qflag)
    :param int outalt: output altitude (0: off, 1: ellipsoidal, 2: geodetic)
    :param int outtime: output time (0: off, 1: GPST, 2: UTC, 3: JST)
    :return: status (0: ok, -1: file read, -2: file format, -3: no data, -4: file write)
    :rtype: int
    """
    trace(3, "convkml : infile=%s outfile=%s\n" % (infile, outfile))
    files = expath(infile, MAXEXFILE)
    if len(files) <= 0:
        return -3
    file = _outname(infile, outfile, ".kml")
    solbuf = _read_offset(files, ts, te, tint, qflg, mean, offset)
    if solbuf is None:
        return -1
    r = 0 if savekml(file, solbuf, name, tcolor, pcolor, outalt, outtime) else -4
    freesolbuf(solbuf)
    return r


def savecsv(file, solbuf, name, outalt, outtime, outorder) -> int:
    """
    Save CSV file.

    :param str file: file path
    :param solbuf_t solbuf: solution buffer
    :param str name: name
    :param int outalt: output altitude (0: off, 1: ellipsoidal, 2: geodetic)
    :param int outtime: output time (0: off, 1: GPST, 2: UTC, 3: JST)
    :param int outorder: output order of the coordinates
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    try:
        fp = open(file, "w", encoding="utf-8")
    except OSError:
        sys.stderr.write("file open error : %s\n" % file)
        return 0
    with fp:
        for i in range(solbuf.n):
            if name:
                fp.write("%s," % name)
            pos = ecef2pos(solbuf.data[i].rr)
            if outtime:
                ep = time2epoch(_time(solbuf.data[i].time, outtime))
                fp.write(_ep_str(ep) + ",")
            if outorder == 0:
                fp.write("%14.9f,%14.9f" % (pos[0] * R2D, pos[1] * R2D))
            else:
                fp.write("%14.9f,%14.9f" % (pos[1] * R2D, pos[0] * R2D))
            if outalt:
                alt = pos[2] - (geoidh(pos) if outalt == 2 else 0.0)
                fp.write(",%10.4f" % alt)
            fp.write("\n")
    return 1


def convcsv(
    infile, outfile, ts, te, tint, qflg, mean, name, offset, outalt, outtime, outorder
) -> int:
    """
    Convert solutions to a CSV file.

    :param infile: input file path
    :param str outfile: output CSV file path ("": <infile>.csv)
    :param gtime_t ts: start time (time.time == 0: no limit)
    :param gtime_t te: end time (time.time == 0: no limit)
    :param float tint: time interval (s) (0: all)
    :param int qflg: quality flag (0: all)
    :param int mean: output the mean position (0: off, 1: on)
    :param str name: name
    :param list offset: offset {e,n,u} (m) to add
    :param int outalt: output altitude (0: off, 1: ellipsoidal, 2: geodetic)
    :param int outtime: output time (0: off, 1: GPST, 2: UTC, 3: JST)
    :param int outorder: output order of the coordinates
    :return: status (0: ok, -1: file read, -2: file format, -3: no data, -4: file write)
    :rtype: int
    """
    trace(3, "convcsv : infile=%s outfile=%s\n" % (infile, outfile))
    files = expath(infile, MAXEXFILE)
    if len(files) <= 0:
        return -3
    file = _outname(infile, outfile, ".csv")
    solbuf = _read_offset(files, ts, te, tint, qflg, mean, offset, rb=False)
    if solbuf is None:
        return -1
    r = 0 if savecsv(file, solbuf, name, outalt, outtime, outorder) else -4
    freesolbuf(solbuf)
    return r
