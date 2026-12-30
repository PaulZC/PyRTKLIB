"""
gis.py

Python port of gis.c (rtklibexplorer RTKLIB 2.5.1): GIS data functions
(ESRI shapefile reader for RTKPLOT map layers).

Only point, multi-point, polyline and polygon records in lat-lon
projection are supported, as in C.  The C linked list of each layer is a
Python list (gis.data[layer]) in the same order.

Copyright (C) 2016 T.Takasu (BSD-2-Clause). Python port for PyRTKLIB.
"""

import struct

from pyrtklib.rtklib.rtkcmn import pos2ecef, trace
from pyrtklib.rtklib.rtklib_h import D2R, MAXGISLAYER, PI

SHAPE_CODE = 9994


class gis_pnt_t:
    """GIS point record."""

    def __init__(self):
        self.pos = [0.0] * 3  # point data {x,y,z} (m)


class gis_poly_t:
    """GIS polyline record."""

    def __init__(self):
        self.npnt = 0
        self.bound = [0.0] * 4  # {lat0,lat1,lon0,lon1}
        self.pos = []  # flat {x,y,z,...}


class gis_polygon_t(gis_poly_t):
    """GIS polygon record."""


class gisd_t:
    """
    GIS data list entry.

    :param int type_: data type (1: point, 2: polyline, 3: polygon)
    :param data: GIS record
    """

    def __init__(self, type_: int, data):
        self.type = type_  # 1:point,2:polyline,3:polygon
        self.data = data


class gis_t:
    """GIS data with all layers."""

    def __init__(self):
        self.name = [""] * MAXGISLAYER
        self.flag = [0] * MAXGISLAYER
        self.data = [[] for _ in range(MAXGISLAYER)]
        self.bound = [0.0] * 4


class _F:
    """FILE* stand-in for fread/fseek on a whole-file buffer"""

    def __init__(self, path):
        with open(path, "rb") as f:
            self.b = f.read()
        self.pos = 0

    def read(self, n):
        """
        Read bytes.

        :param int n: number of bytes
        :return: bytes read
        :rtype: bytes
        """
        r = self.b[self.pos : self.pos + n]
        self.pos += len(r)
        return r


def I4_B(b, p=0):
    """
    Get a big-endian signed 32-bit integer from a buffer.

    :param bytes b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: int
    """
    return struct.unpack_from(">i", b, p)[0]


def I4_L(b, p=0):
    """
    Get a little-endian signed 32-bit integer from a buffer.

    :param bytes b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: int
    """
    return struct.unpack_from("<i", b, p)[0]


def D8_L(b, p=0):
    """
    Get a little-endian double precision number from a buffer.

    :param bytes b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: float
    """
    return struct.unpack_from("<d", b, p)[0]


def read_shape_head(fp) -> int:
    """
    Read shapefile header.

    :param file fp: file object
    :return: shape type (-1: error)
    :rtype: int
    """
    buff = fp.read(100)
    if len(buff) != 100:
        return -1
    if I4_B(buff) != SHAPE_CODE:
        return -1
    return I4_L(buff, 32)


def init_bound(bound):
    """
    Initialize boundary.

    :param list bound: boundary {lat0,lat1,lon0,lon1}
    """
    bound[0] = PI / 2.0
    bound[1] = -PI / 2.0
    bound[2] = PI
    bound[3] = -PI


def update_bound(pos, bound):
    """
    Extend a boundary to include a position.

    :param list pos: position {lat,lon,h} (rad,m)
    :param list bound: boundary {lat0,lat1,lon0,lon1}
    """
    if pos[0] < bound[0]:
        bound[0] = pos[0]
    if pos[0] > bound[1]:
        bound[1] = pos[0]
    if pos[1] < bound[2]:
        bound[2] = pos[1]
    if pos[1] > bound[3]:
        bound[3] = pos[1]


def read_pnt(fp, bound, lst) -> int:
    """
    Read point data.

    :param file fp: file object
    :param list bound: boundary {lat0,lat1,lon0,lon1}
    :param list lst: list to add the records to
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    buff = fp.read(16)
    if len(buff) != 16:
        return 0
    pnt = gis_pnt_t()
    pos = [D8_L(buff, 8) * D2R, D8_L(buff, 0) * D2R, 0.0]
    update_bound(pos, bound)
    pnt.pos = pos2ecef(pos)
    lst.append(gisd_t(1, pnt))
    return 1


def read_mpnt(fp, bound, lst) -> int:
    """
    Read multi-point data.

    :param file fp: file object
    :param list bound: boundary {lat0,lat1,lon0,lon1}
    :param list lst: list to add the records to
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    buff = fp.read(36)
    if len(buff) != 36:
        return 0
    np_ = I4_L(buff, 32)
    for _ in range(np_):
        if not read_pnt(fp, bound, lst):
            return 0
    return 1


def _read_poly(fp, bound, lst, cls, type_) -> int:
    buff = fp.read(40)
    if len(buff) != 40:
        return 0
    nt = I4_L(buff, 32)
    np_ = I4_L(buff, 36)
    part = []
    last = bytearray(buff[:4])
    for _ in range(max(nt, 0)):
        b = fp.read(4)
        last[: len(b)] = b  # (C: a short read keeps the old buffer bytes)
        part.append(I4_L(last))
    for i in range(max(nt, 0)):
        nr = (part[i + 1] if i < nt - 1 else np_) - part[i]
        poly = cls()
        init_bound(poly.bound)
        n = 0
        for _ in range(max(nr, 0)):
            b = fp.read(16)
            if len(b) != 16:
                return 0
            pos = [D8_L(b, 8) * D2R, D8_L(b, 0) * D2R, 0.0]
            if pos[0] < -1e16 or pos[1] < -1e16:
                continue
            update_bound(pos, poly.bound)
            update_bound(pos, bound)
            poly.pos.extend(pos2ecef(pos))
            n += 1
        poly.npnt = n
        lst.append(gisd_t(type_, poly))
    return 1


def read_poly(fp, bound, lst) -> int:
    """
    Read polyline data.

    :param file fp: file object
    :param list bound: boundary {lat0,lat1,lon0,lon1}
    :param list lst: list to add the records to
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    return _read_poly(fp, bound, lst, gis_poly_t, 2)


def read_polygon(fp, bound, lst) -> int:
    """
    Read polygon data.

    :param file fp: file object
    :param list bound: boundary {lat0,lat1,lon0,lon1}
    :param list lst: list to add the records to
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    return _read_poly(fp, bound, lst, gis_polygon_t, 3)


def gis_read_record(fp, fp_idx, type_, bound, layer_list) -> int:
    """
    Read shapefile records.

    :param file fp: file object
    :param file fp_idx: file object of the index file (.shx)
    :param int type_: shape type
    :param list bound: boundary {lat0,lat1,lon0,lon1}
    :param list layer_list: list to add the records to
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    new = []
    i = 0
    while True:
        buff = fp_idx.read(8)
        if len(buff) != 8:
            break
        off = I4_B(buff) * 2
        len1 = I4_B(buff, 4) * 2
        if off < 0:
            return 0
        fp.pos = off
        b = fp.read(12)
        if len(b) != 12:
            return 0
        num = I4_B(b)
        len2 = I4_B(b, 4) * 2
        typ2 = I4_L(b, 8)
        if num != i + 1 or len1 != len2 or type_ != typ2:
            trace(
                2,
                "shapefile record error n=%d %d len=%d %d type=%d %d\n"
                % (i + 1, num, len1, len2, type_, typ2),
            )
            i += 1
            continue
        if type_ == 1:
            read_pnt(fp, bound, new)
        elif type_ == 8:
            read_mpnt(fp, bound, new)
        elif type_ == 3:
            read_poly(fp, bound, new)
        elif type_ == 5:
            read_polygon(fp, bound, new)
        else:
            fp.read(max(len1 - 4, 0))
        i += 1
    # C prepends to the list and then reverses the whole list
    old = list(layer_list)
    layer_list[:] = old[::-1] + new
    return 1


def gis_read(file: str, gis, layer: int) -> int:
    """
    Read GIS data from a shapefile into gis.data[layer].

    :param str file: shapefile
    :param gis_t gis: GIS data
    :param int layer: layer number
    :return: status (0: error)
    :rtype: int
    """
    trace(3, "gis_read file=%s layer=%d\n" % (file, layer))
    p = file.rfind(".")
    path = (file[:p] if p >= 0 else file) + ".shx"
    try:
        fp = _F(file)
    except OSError:
        trace(2, "shapefile open error: %s\n" % file)
        return 0
    try:
        fp_idx = _F(path)
    except OSError:
        trace(2, "shapefile index open error: %s\n" % path)
        return 0
    type1 = read_shape_head(fp)
    type2 = read_shape_head(fp_idx) if type1 >= 0 else -1
    if type1 < 0 or type2 < 0 or type1 != type2:
        trace(2, "shapefile header error: %s type=%d %d\n" % (file, type1, type2))
        return 0
    init_bound(gis.bound)
    if not gis_read_record(fp, fp_idx, type1, gis.bound, gis.data[layer]):
        return 0
    gis.name[layer] = ""
    gis.flag[layer] = 1
    return 1


def gis_free(gis):
    """
    Free and initialize GIS data.

    :param gis_t gis: GIS data
    """
    for i in range(MAXGISLAYER):
        gis.data[i] = []
        gis.name[i] = ""
        gis.flag[i] = 0
