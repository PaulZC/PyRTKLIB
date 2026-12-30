"""
tle.py

Python port of tle.c (rtklibexplorer RTKLIB 2.5.1): NORAD TLE (two line
element) functions: tle_read, tle_name_read, tle_pos (SGP4 propagator of
Spacetrack report No.3).

Copyright (C) 2012-2020 T.Takasu (BSD-2-Clause). Python port for PyRTKLIB.
"""

import functools
import math

from pyrtklib.rtklib.rtkcmn import (
    epoch2time,
    geterp,
    gpst2utc,
    matmul,
    str2num,
    timeadd,
    timediff,
    trace,
    utc2gmst,
)
from pyrtklib.rtklib.rtklib_h import OMGE, gtime_t

DE2RA = 0.174532925e-1
E6A = 1.0e-6
PIO2 = 1.57079633
QO = 120.0
SO = 78.0
TOTHRD = 0.66666667
TWOPI = 6.2831853
XJ2 = 1.082616e-3
XJ3 = -0.253881e-5
XJ4 = -1.65597e-6
XKE = 0.743669161e-1
XKMPER = 6378.135
XMNPDA = 1440.0
AE = 1.0
CK2 = 5.413080e-4
CK4 = 0.62098875e-6
QOMS2T = 1.88027916e-9
S = 1.01222928


class tled_t:
    """NORAD TLE data type."""

    def __init__(self):
        self.name = ""
        self.alias = ""
        self.satno = ""
        self.satclass = ""
        self.desig = ""
        self.epoch = gtime_t()
        self.ndot = self.nddot = self.bstar = 0.0
        self.etype = self.eleno = 0
        self.inc = self.OMG = self.ecc = self.omg = self.M = self.n = 0.0
        self.rev = 0

    def copy(self):
        """
        Copy the struct.

        :return: independent copy
        :rtype: tled_t
        """
        d = tled_t()
        d.__dict__.update(self.__dict__)
        d.epoch = self.epoch.copy()
        return d


class tle_t:
    """NORAD TLE (two line element) type."""

    def __init__(self):
        self.n = self.nmax = 0
        self.data = []


# C math with IEEE results instead of Python exceptions
def _pow(x, y):
    try:
        return math.pow(x, y)
    except (ValueError, OverflowError):
        if math.isnan(x) or math.isnan(y):
            return math.nan
        if x < 0.0 and y != int(y):
            return math.nan
        return math.inf
    except ZeroDivisionError:
        return math.inf


def _sqrt(x):
    return math.sqrt(x) if x >= 0.0 else (x if math.isnan(x) else math.nan)


def _div(a, b):
    try:
        return a / b
    except ZeroDivisionError:
        if a == 0.0 or math.isnan(a):
            return math.nan
        return math.copysign(math.inf, a) * math.copysign(1.0, b)


def _trig(f, x):
    try:
        return f(x)
    except ValueError:
        return math.nan


def _fmod(x, y):
    try:
        return math.fmod(x, y)
    except ValueError:
        return math.nan


def SGP4_STR3(tsince: float, data, rs):
    """
    SGP4 orbital propagator of Spacetrack Report No. 3.

    :param float tsince: time since the TLE epoch (min)
    :param tled_t data: TLE record
    :param list rs: satellite positions and velocities (ECEF) (m, m/s)
    """

    def cos(v):
        return _trig(math.cos, v)

    def sin(v):
        return _trig(math.sin, v)

    xnodeo = data.OMG * DE2RA
    omegao = data.omg * DE2RA
    xmo = data.M * DE2RA
    xincl = data.inc * DE2RA
    temp = TWOPI / XMNPDA / XMNPDA
    xno = data.n * temp * XMNPDA
    # xndt2o, xndd6o are unused in the C code
    bstar = data.bstar / AE
    eo = data.ecc
    a1 = _pow(_div(XKE, xno), TOTHRD)
    cosio = cos(xincl)
    theta2 = cosio * cosio
    x3thm1 = 3.0 * theta2 - 1.0
    eosq = eo * eo
    betao2 = 1.0 - eosq
    betao = _sqrt(betao2)
    del1 = _div(1.5 * CK2 * x3thm1, a1 * a1 * betao * betao2)
    ao = a1 * (1.0 - del1 * (0.5 * TOTHRD + del1 * (1.0 + 134.0 / 81.0 * del1)))
    delo = _div(1.5 * CK2 * x3thm1, ao * ao * betao * betao2)
    xnodp = _div(xno, 1.0 + delo)
    aodp = _div(ao, 1.0 - delo)
    isimp = 0
    if (aodp * (1.0 - eo) / AE) < (220.0 / XKMPER + AE):
        isimp = 1
    s4 = S
    qoms24 = QOMS2T
    perige = (aodp * (1.0 - eo) - AE) * XKMPER
    if perige < 156.0:
        s4 = perige - 78.0
        if perige <= 98.0:
            s4 = 20.0
        qoms24 = _pow((120.0 - s4) * AE / XKMPER, 4.0)
        s4 = s4 / XKMPER + AE
    pinvsq = _div(1.0, aodp * aodp * betao2 * betao2)
    tsi = _div(1.0, aodp - s4)
    eta = aodp * eo * tsi
    etasq = eta * eta
    eeta = eo * eta
    psisq = abs(1.0 - etasq)
    coef = qoms24 * _pow(tsi, 4.0)
    coef1 = _div(coef, _pow(psisq, 3.5))
    c2 = (
        coef1
        * xnodp
        * (
            aodp * (1.0 + 1.5 * etasq + eeta * (4.0 + etasq))
            + _div(0.75 * CK2 * tsi, psisq)
            * x3thm1
            * (8.0 + 3.0 * etasq * (8.0 + etasq))
        )
    )
    c1 = bstar * c2
    sinio = sin(xincl)
    a3ovk2 = -XJ3 / CK2 * _pow(AE, 3.0)
    c3 = coef * tsi * a3ovk2 * xnodp * AE * sinio / eo if eo > 1e-4 else 0.0
    x1mth2 = 1.0 - theta2
    c4 = (
        2.0
        * xnodp
        * coef1
        * aodp
        * betao2
        * (
            eta * (2.0 + 0.5 * etasq)
            + eo * (0.5 + 2.0 * etasq)
            - _div(2.0 * CK2 * tsi, aodp * psisq)
            * (
                -3.0 * x3thm1 * (1.0 - 2.0 * eeta + etasq * (1.5 - 0.5 * eeta))
                + 0.75
                * x1mth2
                * (2.0 * etasq - eeta * (1.0 + etasq))
                * cos(2.0 * omegao)
            )
        )
    )
    c5 = 2.0 * coef1 * aodp * betao2 * (1.0 + 2.75 * (etasq + eeta) + eeta * etasq)
    theta4 = theta2 * theta2
    temp1 = 3.0 * CK2 * pinvsq * xnodp
    temp2 = temp1 * CK2 * pinvsq
    temp3 = 1.25 * CK4 * pinvsq * pinvsq * xnodp
    xmdot = (
        xnodp
        + 0.5 * temp1 * betao * x3thm1
        + 0.0625 * temp2 * betao * (13.0 - 78.0 * theta2 + 137.0 * theta4)
    )
    x1m5th = 1.0 - 5.0 * theta2
    omgdot = (
        -0.5 * temp1 * x1m5th
        + 0.0625 * temp2 * (7.0 - 114.0 * theta2 + 395.0 * theta4)
        + temp3 * (3.0 - 36.0 * theta2 + 49.0 * theta4)
    )
    xhdot1 = -temp1 * cosio
    xnodot = (
        xhdot1
        + (0.5 * temp2 * (4.0 - 19.0 * theta2) + 2.0 * temp3 * (3.0 - 7.0 * theta2))
        * cosio
    )
    omgcof = bstar * c3 * cos(omegao)
    xmcof = _div(-TOTHRD * coef * bstar * AE, eeta) if eo > 1e-4 else 0.0
    xnodcf = 3.5 * betao2 * xhdot1 * c1
    t2cof = 1.5 * c1
    xlcof = _div(0.125 * a3ovk2 * sinio * (3.0 + 5.0 * cosio), 1.0 + cosio)
    aycof = 0.25 * a3ovk2 * sinio
    delmo = _pow(1.0 + eta * cos(xmo), 3.0)
    sinmo = sin(xmo)
    x7thm1 = 7.0 * theta2 - 1.0
    if isimp != 1:
        c1sq = c1 * c1
        d2 = 4.0 * aodp * tsi * c1sq
        temp = d2 * tsi * c1 / 3.0
        d3 = (17.0 * aodp + s4) * temp
        d4 = 0.5 * temp * aodp * tsi * (221.0 * aodp + 31.0 * s4) * c1
        t3cof = d2 + 2.0 * c1sq
        t4cof = 0.25 * (3.0 * d3 + c1 * (12.0 * d2 + 10.0 * c1sq))
        t5cof = 0.2 * (
            3.0 * d4 + 12.0 * c1 * d3 + 6.0 * d2 * d2 + 15.0 * c1sq * (2.0 * d2 + c1sq)
        )
    else:
        d2 = d3 = d4 = t3cof = t4cof = t5cof = 0.0
    xmdf = xmo + xmdot * tsince
    omgadf = omegao + omgdot * tsince
    xnoddf = xnodeo + xnodot * tsince
    omega = omgadf
    xmp = xmdf
    tsq = tsince * tsince
    xnode = xnoddf + xnodcf * tsq
    tempa = 1.0 - c1 * tsince
    tempe = bstar * c4 * tsince
    templ = t2cof * tsq
    if isimp != 1:
        delomg = omgcof * tsince
        delm = xmcof * (_pow(1.0 + eta * cos(xmdf), 3.0) - delmo)
        temp = delomg + delm
        xmp = xmdf + temp
        omega = omgadf - temp
        tcube = tsq * tsince
        tfour = tsince * tcube
        tempa = tempa - d2 * tsq - d3 * tcube - d4 * tfour
        tempe = tempe + bstar * c5 * (sin(xmp) - sinmo)
        templ = templ + t3cof * tcube + tfour * (t4cof + tsince * t5cof)
    a = aodp * _pow(tempa, 2.0)
    e = eo - tempe
    xl = xmp + omega + xnode + xnodp * templ
    beta = _sqrt(1.0 - e * e)
    xn = _div(XKE, _pow(a, 1.5))
    axn = e * cos(omega)
    temp = _div(1.0, a * beta * beta)
    xll = temp * xlcof * axn
    aynl = temp * aycof
    xlt = xl + xll
    ayn = e * sin(omega) + aynl
    capu = _fmod(xlt - xnode, TWOPI)
    temp2 = capu
    sinepw = cosepw = temp3 = temp4 = temp5 = temp6 = 0.0
    for _ in range(10):
        sinepw = sin(temp2)
        cosepw = cos(temp2)
        temp3 = axn * sinepw
        temp4 = ayn * cosepw
        temp5 = axn * cosepw
        temp6 = ayn * sinepw
        epw = _div(capu - temp4 + temp3 - temp2, 1.0 - temp5 - temp6) + temp2
        if abs(epw - temp2) <= E6A:
            break
        temp2 = epw
    ecose = temp5 + temp6
    esine = temp3 - temp4
    elsq = axn * axn + ayn * ayn
    temp = 1.0 - elsq
    pl = a * temp
    r = a * (1.0 - ecose)
    temp1 = _div(1.0, r)
    rdot = XKE * _sqrt(a) * esine * temp1
    rfdot = XKE * _sqrt(pl) * temp1
    temp2 = a * temp1
    betal = _sqrt(temp)
    temp3 = _div(1.0, 1.0 + betal)
    cosu = temp2 * (cosepw - axn + ayn * esine * temp3)
    sinu = temp2 * (sinepw - ayn - axn * esine * temp3)
    u = math.atan2(sinu, cosu)
    sin2u = 2.0 * sinu * cosu
    cos2u = 2.0 * cosu * cosu - 1.0
    temp = _div(1.0, pl)
    temp1 = CK2 * temp
    temp2 = temp1 * temp
    rk = r * (1.0 - 1.5 * temp2 * betal * x3thm1) + 0.5 * temp1 * x1mth2 * cos2u
    uk = u - 0.25 * temp2 * x7thm1 * sin2u
    xnodek = xnode + 1.5 * temp2 * cosio * sin2u
    xinck = xincl + 1.5 * temp2 * cosio * sinio * cos2u
    rdotk = rdot - xn * temp1 * x1mth2 * sin2u
    rfdotk = rfdot + xn * temp1 * (x1mth2 * cos2u + 1.5 * x3thm1)
    sinuk = sin(uk)
    cosuk = cos(uk)
    sinik = sin(xinck)
    cosik = cos(xinck)
    sinnok = sin(xnodek)
    cosnok = cos(xnodek)
    xmx = -sinnok * cosik
    xmy = cosnok * cosik
    ux = xmx * sinuk + cosnok * cosuk
    uy = xmy * sinuk + sinnok * cosuk
    uz = sinik * sinuk
    vx = xmx * cosuk - cosnok * sinuk
    vy = xmy * cosuk - sinnok * sinuk
    vz = sinik * cosuk
    x = rk * ux
    y = rk * uy
    z = rk * uz
    xdot = rdotk * ux + rfdotk * vx
    ydot = rdotk * uy + rfdotk * vy
    zdot = rdotk * uz + rfdotk * vz
    rs[0] = x * XKMPER / AE * 1e3
    rs[1] = y * XKMPER / AE * 1e3
    rs[2] = z * XKMPER / AE * 1e3
    rs[3] = xdot * XKMPER / AE * XMNPDA / 86400.0 * 1e3
    rs[4] = ydot * XKMPER / AE * XMNPDA / 86400.0 * 1e3
    rs[5] = zdot * XKMPER / AE * XMNPDA / 86400.0 * 1e3


def _chop(s: str) -> str:
    return s.rstrip(" \r\n")


def _checksum(buff: str) -> bool:
    if len(buff) < 69:
        return False
    cs = 0
    for c in buff[:68]:
        if "0" <= c <= "9":
            cs += ord(c) - 48
        elif c == "-":
            cs += 1
    return ord(buff[68]) - 48 == cs % 10


def decode_line1(buff: str, data) -> int:
    """
    Decode TLE line 1.

    :param str buff: text line
    :param tled_t data: TLE record, output
    :return: always 1
    :rtype: int
    """
    ep = [2000.0, 1.0, 1.0, 0.0, 0.0, 0.0]
    data.satno = _chop(buff[2:7])
    data.satclass = buff[7]
    data.desig = _chop(buff[9:17])
    year = str2num(buff, 18, 2)
    doy = str2num(buff, 20, 12)
    data.ndot = str2num(buff, 33, 10)
    nddot = str2num(buff, 44, 6)
    exp1 = str2num(buff, 50, 2)
    bstar = str2num(buff, 53, 6)
    exp2 = str2num(buff, 59, 2)
    data.etype = int(str2num(buff, 62, 1))
    data.eleno = int(str2num(buff, 64, 4))
    data.nddot = nddot * 1e-5 * _pow(10.0, exp1)
    data.bstar = bstar * 1e-5 * _pow(10.0, exp2)
    ep[0] = year + (2000.0 if year < 57.0 else 1900.0)
    data.epoch = timeadd(epoch2time(ep), (doy - 1.0) * 86400.0)
    data.inc = data.OMG = data.ecc = data.omg = data.M = data.n = 0.0
    data.rev = 0
    return 1


def decode_line2(buff: str, data) -> int:
    """
    Decode TLE line 2.

    :param str buff: text line
    :param tled_t data: TLE record, output
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    satno = _chop(buff[2:7])
    data.inc = str2num(buff, 8, 8)
    data.OMG = str2num(buff, 17, 8)
    data.ecc = str2num(buff, 26, 7) * 1e-7
    data.omg = str2num(buff, 34, 8)
    data.M = str2num(buff, 43, 8)
    data.n = str2num(buff, 52, 11)
    data.rev = int(str2num(buff, 63, 5))
    if satno != data.satno:
        trace(2, "tle satno mismatch: %s %s\n" % (data.satno, satno))
        return 0
    if data.n <= 0.0 or data.ecc < 0.0:
        trace(2, "tle data error: %s\n" % satno)
        return 0
    return 1


def _add_data(tle, data) -> int:
    tle.data.append(data.copy())
    tle.n = len(tle.data)
    tle.nmax = max(tle.nmax, tle.n)
    return 1


def _cmp_name(a, b) -> int:
    x, y = a.name.encode("latin-1"), b.name.encode("latin-1")
    return (x > y) - (x < y)


def _lines(path: str):
    """fgets(buff,256,fp) lines"""
    with open(path, "rb") as f:
        raw = f.read()
    out = []
    i = 0
    while i < len(raw):
        j = raw.find(b"\n", i, i + 255)
        end = j + 1 if j >= 0 else min(len(raw), i + 255)
        out.append(raw[i:end].decode("latin-1"))
        i = end
    return out


def tle_read(file: str, tle) -> int:
    """
    Read a NORAD TLE data file (two or three line format).

    :param str file: NORAD TLE data file
    :param tle_t tle: TLE data, output
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    data = tled_t()
    line = 0
    try:
        lines = _lines(file)
    except OSError:
        trace(2, "tle file open error: %s\n" % file)
        return 0
    for buff in lines:
        k = buff.find("#")
        if k >= 0:
            buff = buff[:k]
        k = buff.find("\0")
        if k >= 0:
            buff = buff[:k]
        buff = _chop(buff)
        if buff[:1] == "1" and _checksum(buff):
            if decode_line1(buff, data):
                line = 1
        elif line == 1 and buff[:1] == "2" and _checksum(buff):
            if not decode_line2(buff, data):
                continue
            _add_data(tle, data)
            data.name = ""
            data.alias = ""
        elif buff:
            alias = buff[:31]  # (C: strcpy into char[32], longer names overflow)
            k = alias.find("(")
            if k >= 0:
                alias = alias[:k]
            data.alias = _chop(alias)
            line = 0
    if tle.n > 0:
        tle.data.sort(key=functools.cmp_to_key(_cmp_name))
    return 1


def tle_name_read(file: str, tle) -> int:
    """
    Read a TLE satellite name file.

    :param str file: TLE satellite name file
    :param tle_t tle: TLE data
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    try:
        lines = _lines(file)
    except OSError:
        trace(2, "tle satellite name file open error: %s\n" % file)
        return 0
    for buff in lines:
        k = buff.find("#")
        if k >= 0:
            buff = buff[:k]
        tok = buff.split()
        if len(tok) < 2:
            continue
        name, satno = tok[0][:255], tok[1][:5]
        desig = tok[2][:255] if len(tok) > 2 else ""
        i = 0
        while i < tle.n:
            if tle.data[i].satno == satno or tle.data[i].desig == desig:
                break
            i += 1
        if i >= tle.n:
            trace(4, "no tle data: satno=%s desig=%s\n" % (satno, desig))
            continue
        if not tle.data[i].name:
            tle.data[i].name = name[:31]
        else:
            data = tle.data[i].copy()
            data.name = name[:31]
            _add_data(tle, data)
    if tle.n > 0:
        tle.data.sort(key=functools.cmp_to_key(_cmp_name))
    return 1


def tle_pos(time, name: str, satno: str, desig: str, tle, erp, rs) -> int:
    """
    Satellite position and velocity (ECEF) with TLE data.

    :param gtime_t time: time (GPST)
    :param str name: satellite name ("": not specified)
    :param str satno: satellite catalog number ("": not specified)
    :param str desig: international designator ("": not specified)
    :param tle_t tle: TLE data
    :param erp: EOP data (None: not used)
    :type erp: erp_t or None
    :param list rs: sat position/velocity {x,y,z,vx,vy,vz} (m,m/s), output
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    i = 0
    stat = 1
    if name:
        while i < tle.n:
            d = tle.data[i]
            if name == d.name or (not d.name and name == d.alias):
                break
            i += 1
        if i < tle.n:
            stat = 0
    if stat and (satno or desig):
        i = 0
        while i < tle.n:
            if tle.data[i].satno == satno or tle.data[i].desig == desig:
                break
            i += 1
        if i < tle.n:
            stat = 0
    if stat:
        trace(4, "no tle data: name=%s satno=%s desig=%s\n" % (name, satno, desig))
        return 0
    tutc = gpst2utc(time)
    tsince = timediff(tutc, tle.data[i].epoch) / 60.0
    rs_tle = [0.0] * 6
    SGP4_STR3(tsince, tle.data[i], rs_tle)
    erpv = [0.0] * 5
    if erp:
        geterp(erp, time, erpv)
    gmst = utc2gmst(tutc, erpv[2])
    R1 = [0.0] * 9
    R2 = [0.0] * 9
    R3 = [0.0] * 9
    R1[0] = 1.0
    R1[4] = R1[8] = math.cos(-erpv[1])
    R1[7] = math.sin(-erpv[1])
    R1[5] = -R1[7]
    R2[4] = 1.0
    R2[0] = R2[8] = math.cos(-erpv[0])
    R2[2] = math.sin(-erpv[0])
    R2[6] = -R2[2]
    R3[8] = 1.0
    R3[0] = R3[4] = math.cos(gmst)
    R3[3] = math.sin(gmst)
    R3[1] = -R3[3]
    rs_pef = [0.0] * 6
    a = [0.0] * 3
    matmul("NN", 3, 1, 3, R3, rs_tle[0:3], a)
    rs_pef[0:3] = a
    a = [0.0] * 3
    matmul("NN", 3, 1, 3, R3, rs_tle[3:6], a)
    rs_pef[3:6] = a
    rs_pef[3] += OMGE * rs_pef[1]
    rs_pef[4] -= OMGE * rs_pef[0]
    W = [0.0] * 9
    matmul("NN", 3, 3, 3, R1, R2, W)
    a = [0.0] * 3
    matmul("NN", 3, 1, 3, W, rs_pef[0:3], a)
    rs[0:3] = a
    a = [0.0] * 3
    matmul("NN", 3, 1, 3, W, rs_pef[3:6], a)
    rs[3:6] = a
    return 1
