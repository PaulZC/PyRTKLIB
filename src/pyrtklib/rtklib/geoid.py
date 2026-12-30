"""geoid.py : geoid models (port of RTKLIB geoid.c).

Embedded EGM96 1x1 deg model (data/geoid_emb.f32, float32 [361][181]
lon x lat) and external EGM96 15', EGM2008 2.5'/1' and GSI2000 files.

Copyright (C) 2007-2020 T.Takasu, rtklibexplorer contributors (BSD-2-Clause).
Python port for PyRTKLIB.
"""

import array
import os
import re
import struct
import sys

from pyrtklib.rtklib.rtklib_h import (
    R2D,
    GEOID_EMBEDDED,
    GEOID_EGM96_M150,
    GEOID_EGM2008_M25,
    GEOID_EGM2008_M10,
    GEOID_GSI2000_M15,
)
from pyrtklib.rtklib.rtkcmn import trace

_RANGE = (0.00, 360.00, -90.00, 90.00)
_geoid = None
_state = {"fp": None, "model": GEOID_EMBEDDED}


def _emb():
    global _geoid  # pylint: disable=global-statement
    if _geoid is None:
        path = os.path.join(os.path.dirname(__file__), "data", "geoid_emb.f32")
        a = array.array("f")
        with open(path, "rb") as f:
            a.frombytes(f.read())
        if sys.byteorder != "little":
            a.byteswap()
        _geoid = a
    return _geoid


def interpb(y, a, b):
    """
    Bilinear interpolation.

    :param list y: values at the four grid points
    :param float a: position between the points in the first direction (0-1)
    :param float b: position between the points in the second direction (0-1)
    :return: interpolated value
    :rtype: float
    """
    return (
        y[0] * (1.0 - a) * (1.0 - b)
        + y[1] * a * (1.0 - b)
        + y[2] * (1.0 - a) * b
        + y[3] * a * b
    )


def geoidh_emb(pos):
    """
    Embedded geoid model.

    :param list pos: geodetic position {lat,lon,h} (rad,m)
    :return: geoid height (m)
    :rtype: float
    """
    dlon, dlat = 1.0, 1.0
    if (
        pos[1] < _RANGE[0]
        or _RANGE[1] < pos[1]
        or pos[0] < _RANGE[2]
        or _RANGE[3] < pos[0]
    ):
        trace(2, "out of geoid model range: lat=%.3f lon=%.3f\n" % (pos[0], pos[1]))
        return 0.0
    g = _emb()
    a = (pos[1] - _RANGE[0]) / dlon
    b = (pos[0] - _RANGE[2]) / dlat
    i1 = int(a)
    a -= i1
    i2 = i1 + 1 if i1 < 360 else i1
    j1 = int(b)
    b -= j1
    j2 = j1 + 1 if j1 < 180 else j1
    y = [g[i1 * 181 + j1], g[i2 * 181 + j1], g[i1 * 181 + j2], g[i2 * 181 + j2]]
    return interpb(y, a, b)


def fget2b(fp, off):
    """
    Get 2 byte signed integer from file.

    :param file fp: file object
    :param int off: offset
    :return: value (0: error)
    :rtype: int
    """
    try:
        fp.seek(off)
        v = fp.read(2)
    except (OSError, ValueError):
        v = b""
    if len(v) < 2:
        trace(2, "geoid data file range error: off=%d\n" % off)
        v = (v + b"\0\0")[:2]
    return struct.unpack(">h", v)[0]


def geoidh_egm96(pos):
    """
    EGM96 15x15" model.

    :param list pos: geodetic position {lat,lon,h} (rad,m)
    :return: geoid height (m)
    :rtype: float
    """
    lon0, lat0, dlon, dlat = 0.0, 90.0, 15.0 / 60.0, -15.0 / 60.0
    nlon, nlat = 1440, 721
    fp = _state["fp"]
    if not fp:
        return 0.0
    a = (pos[1] - lon0) / dlon
    b = (pos[0] - lat0) / dlat
    i1 = int(a)
    a -= i1
    i2 = i1 + 1 if i1 < nlon - 1 else 0
    j1 = int(b)
    b -= j1
    j2 = j1 + 1 if j1 < nlat - 1 else j1
    y = [
        fget2b(fp, 2 * (i1 + j1 * nlon)) * 0.01,
        fget2b(fp, 2 * (i2 + j1 * nlon)) * 0.01,
        fget2b(fp, 2 * (i1 + j2 * nlon)) * 0.01,
        fget2b(fp, 2 * (i2 + j2 * nlon)) * 0.01,
    ]
    return interpb(y, a, b)


def fget4f(fp, off):
    """
    Get 4byte float from file.

    :param file fp: file object
    :param int off: offset
    :return: value (0.0: error)
    :rtype: float
    """
    try:
        fp.seek(off)
        v = fp.read(4)
    except (OSError, ValueError):
        v = b""
    if len(v) < 4:
        trace(2, "geoid data file range error: off=%d\n" % off)
        return 0.0
    return struct.unpack("<f", v)[0]


def geoidh_egm08(pos, model):
    """
    EGM2008 model.

    :param list pos: geodetic position {lat,lon,h} (rad,m)
    :param int model: geoid model (``GEOID_???``)
    :return: geoid height (m)
    :rtype: float
    """
    lon0, lat0 = 0.0, 90.0
    fp = _state["fp"]
    if not fp:
        return 0.0
    if model == GEOID_EGM2008_M25:
        dlon, dlat, nlon, nlat = 2.5 / 60.0, -2.5 / 60.0, 8640, 4321
    else:
        dlon, dlat, nlon, nlat = 1.0 / 60.0, -1.0 / 60.0, 21600, 10801
    a = (pos[1] - lon0) / dlon
    b = (pos[0] - lat0) / dlat
    i1 = int(a)
    a -= i1
    i2 = i1 + 1 if i1 < nlon - 1 else 0
    j1 = int(b)
    b -= j1
    j2 = j1 + 1 if j1 < nlat - 1 else j1
    y = [
        fget4f(fp, 4 * (i1 + j1 * (nlon + 2) + 1)),
        fget4f(fp, 4 * (i2 + j1 * (nlon + 2) + 1)),
        fget4f(fp, 4 * (i1 + j2 * (nlon + 2) + 1)),
        fget4f(fp, 4 * (i2 + j2 * (nlon + 2) + 1)),
    ]
    return interpb(y, a, b)


def fgetgsi(fp, nlon, nlat, i, j):  # pylint: disable=unused-argument
    """
    Get GSI geoid data.

    :param file fp: file object
    :param int nlon: number of longitude grid points
    :param int nlat: number of latitude grid points
    :param int i: longitude index
    :param int j: latitude index
    :return: geoid height (m) (0.0: error)
    :rtype: float
    """
    nf, wf = 28, 9
    nl = nf * wf + 2
    nr = (nlon - 1) // nf + 1
    off = nl + j * nr * nl + i // nf * nl + i % nf * wf
    try:
        fp.seek(off)
        buff = fp.read(wf)
    except (OSError, ValueError):
        buff = b""
    if len(buff) < wf:
        trace(2, "out of range for gsi geoid: i=%d j=%d\n" % (i, j))
        return 0.0
    m = re.match(rb"\s*([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)", buff)
    if not m:
        trace(2, "gsi geoid data format error: i=%d j=%d\n" % (i, j))
        return 0.0
    return float(m.group(1))


def geoidh_gsi(pos):
    """
    GSI geoid 2000 1.0x1.5" model.

    :param list pos: geodetic position {lat,lon,h} (rad,m)
    :return: geoid height (m)
    :rtype: float
    """
    lon0, lon1, lat0, lat1 = 120.0, 150.0, 20.0, 50.0
    dlon, dlat = 1.5 / 60.0, 1.0 / 60.0
    nlon, nlat = 1201, 1801
    fp = _state["fp"]
    if not fp or pos[1] < lon0 or lon1 < pos[1] or pos[0] < lat0 or lat1 < pos[0]:
        trace(2, "out of range for gsi geoid: lat=%.3f lon=%.3f\n" % (pos[0], pos[1]))
        return 0.0
    a = (pos[1] - lon0) / dlon
    b = (pos[0] - lat0) / dlat
    i1 = int(a)
    a -= i1
    i2 = i1 + 1 if i1 < nlon - 1 else i1
    j1 = int(b)
    b -= j1
    j2 = j1 + 1 if j1 < nlat - 1 else j1
    y = [
        fgetgsi(fp, nlon, nlat, i1, j1),
        fgetgsi(fp, nlon, nlat, i2, j1),
        fgetgsi(fp, nlon, nlat, i1, j2),
        fgetgsi(fp, nlon, nlat, i2, j2),
    ]
    if 999.0 in y:
        trace(2, "geoidh_gsi: data outage (lat=%.3f lon=%.3f)\n" % (pos[0], pos[1]))
        return 0.0
    return interpb(y, a, b)


def opengeoid(model, file):
    """
    Open a geoid model file.

    :param int model: geoid model (``GEOID_???``)
    :param str file: geoid model file path
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "opengeoid: model=%d file=%s\n" % (model, file))
    closegeoid()
    if model == GEOID_EMBEDDED:
        return 1
    if model not in (
        GEOID_EGM96_M150,
        GEOID_EGM2008_M25,
        GEOID_EGM2008_M10,
        GEOID_GSI2000_M15,
    ):
        trace(2, "invalid geoid model: model=%d file=%s\n" % (model, file))
        return 0
    try:
        _state["fp"] = open(file, "rb")  # pylint: disable=consider-using-with
    except OSError:
        trace(2, "geoid model file open error: model=%d file=%s\n" % (model, file))
        return 0
    _state["model"] = model
    return 1


def closegeoid():
    """Close geoid model file."""
    trace(3, "closegoid:\n")
    if _state["fp"]:
        _state["fp"].close()
    _state["fp"] = None
    _state["model"] = GEOID_EMBEDDED


def geoidh(pos):
    """
    Geoid height from the open geoid model.

    :param list pos: geodetic position {lat,lon} (rad)
    :return: geoid height (m) (0.0: error)
    :rtype: float
    """
    posd = [pos[0] * R2D, pos[1] * R2D]
    if posd[1] < 0.0:
        posd[1] += 360.0
    if posd[1] < 0.0 or 360.0 - 1e-12 < posd[1] or posd[0] < -90.0 or 90.0 < posd[0]:
        trace(
            2, "out of range for geoid model: lat=%.3f lon=%.3f\n" % (posd[0], posd[1])
        )
        return 0.0
    model = _state["model"]
    if model == GEOID_EMBEDDED:
        h = geoidh_emb(posd)
    elif model == GEOID_EGM96_M150:
        h = geoidh_egm96(posd)
    elif model in (GEOID_EGM2008_M25, GEOID_EGM2008_M10):
        h = geoidh_egm08(posd, model)
    elif model == GEOID_GSI2000_M15:
        h = geoidh_gsi(posd)
    else:
        return 0.0
    if abs(h) > 200.0:
        trace(
            2, "invalid geoid model: lat=%.3f lon=%.3f h=%.3f\n" % (posd[0], posd[1], h)
        )
        return 0.0
    return h
