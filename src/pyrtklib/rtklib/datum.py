"""
datum.py

Python port of datum.c (rtklibexplorer RTKLIB 2.5.1): Tokyo datum <-> JGD2000
transformation with a GSI TKY2JGD.par parameter file.

Copyright (C) 2007 T.Takasu (BSD-2-Clause). Python port for PyRTKLIB.
"""

import re
import sys

from pyrtklib.rtklib.rtkcmn import f32
from pyrtklib.rtklib.rtklib_h import D2R, R2D

MAXPRM = 400000

_prm = []  # (code, db, dl) sorted by code

_RE = re.compile(
    r"\s*([+-]?\d+)\s+([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)"
    r"\s+([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)"
)


def _cint(x: float) -> int:
    return int(x)


def searchprm(lat: float, lon: float) -> int:
    """
    Search datum trans parameter (binary search as in C).

    :param float lat: latitude (rad)
    :param float lon: longitude (rad)
    :return: index of the parameter, -1 if not found
    :rtype: int
    """
    lon -= 6000.0
    n1 = _cint(lat / 40.0)
    lat -= n1 * 40.0
    m1 = _cint(lon / 60.0)
    lon -= m1 * 60.0
    n2 = _cint(lat / 5.0)
    lat -= n2 * 5.0
    m2 = _cint(lon / 7.5)
    lon -= m2 * 7.5
    code = (
        n1 * 1000000
        + m1 * 10000
        + n2 * 1000
        + m2 * 100
        + _cint(lat / 0.5) * 10
        + _cint(lon / 0.75)
    )
    i, j = 0, len(_prm) - 1
    while i < j:
        k = (i + j) // 2
        if _prm[k][0] == code:
            return k
        if _prm[k][0] < code:
            i = k + 1
        else:
            j = k
    return -1


def dlatdlon(post, dpos) -> int:
    """
    Tokyo datum to JGD2000 lat/lon corrections.

    :param list post: position in Tokyo datum {lat,lon} (rad)
    :param list dpos: position corrections {dlat,dlon} (rad), output
    :return: status (0: ok, -1: no data in the area)
    :rtype: int
    """
    lat = post[0] * R2D * 60.0
    lon = post[1] * R2D * 60.0
    dlat, dlon = 0.5, 0.75
    db = [[0.0, 0.0], [0.0, 0.0]]
    dl = [[0.0, 0.0], [0.0, 0.0]]
    if not _prm:
        return -1
    for i in range(2):
        for j in range(2):
            k = searchprm(lat + i * dlat, lon + j * dlon)
            if k < 0:
                return -1
            db[i][j] = _prm[k][1]
            dl[i][j] = _prm[k][2]
    a = lat / dlat - _cint(lat / dlat)
    c = 1.0 - a
    b = lon / dlon - _cint(lon / dlon)
    d = 1.0 - b
    dpos[0] = (
        (db[0][0] * c * d + db[1][0] * a * d + db[0][1] * c * b + db[1][1] * a * b)
        * D2R
        / 3600.0
    )
    dpos[1] = (
        (dl[0][0] * c * d + dl[1][0] * a * d + dl[0][1] * c * b + dl[1][1] * a * b)
        * D2R
        / 3600.0
    )
    return 0


def loaddatump(file: str) -> int:
    """
    Load the datum transformation parameters (TKY2JGD.par).

    :param str file: datum trans parameter file path
    :return: status (0: ok,0>:error)
    :rtype: int
    """
    if _prm:
        return 0
    try:
        fp = open(file, "r", encoding="latin-1")
    except OSError:
        sys.stderr.write("%s : datum prm file open error : %s\n" % ("datum.c", file))
        return -1
    with fp:
        for line in fp:
            if len(_prm) >= MAXPRM:
                break
            m = _RE.match(line)
            if m:
                _prm.append(
                    (int(m.group(1)), f32(float(m.group(2))), f32(float(m.group(3))))
                )
    _prm.sort(key=lambda x: x[0])
    return 0


def tokyo2jgd(pos) -> int:
    """
    Transform position (lat,lon in rad) in Tokyo datum to JGD2000 in place.

    :param list pos: position {lat,lon,h} (rad,m), replaced by the JGD2000 position
    :return: status (0: ok,0>:error,out of range)
    :rtype: int
    """
    post = [pos[0], pos[1]]
    dpos = [0.0, 0.0]
    if dlatdlon(post, dpos):
        return -1
    pos[0] = post[0] + dpos[0]
    pos[1] = post[1] + dpos[1]
    return 0


def jgd2tokyo(pos) -> int:
    """
    Transform position (lat,lon in rad) in JGD2000 to Tokyo datum in place.

    :param list pos: position {lat,lon,h} (rad,m), replaced by the Tokyo datum position
    :return: status (0: ok,0>:error,out of range)
    :rtype: int
    """
    posj = [pos[0], pos[1]]
    dpos = [0.0, 0.0]
    for _ in range(2):
        if dlatdlon(pos, dpos):
            return -1
        pos[0] = posj[0] - dpos[0]
        pos[1] = posj[1] - dpos[1]
    return 0
