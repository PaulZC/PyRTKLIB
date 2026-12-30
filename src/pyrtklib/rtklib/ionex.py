"""ionex.py : IONEX TEC grid functions (port of RTKLIB ionex.c).

Reads IONEX ionospheric TEC grid files, interpolates TEC grids and computes
ionospheric delay, plus VTEC spherical harmonics (RTCM SSR MT1264).
"""

import math

from pyrtklib.rtklib.rtklib_h import (
    MAXSAT,
    R2D,
    PI,
    FREQL1,
    TECK,
    tec_t,
    gtime_t,
)
from pyrtklib.rtklib.rtkcmn import (
    trace,
    satid2no,
    str2num,
    str2time,
    timediff,
    time2str,
    expath,
    ionppp,
    f32,
    norm,
    pos2ecef,
    time2gpst,
)


def SQR(x):
    """
    Square of a value.

    :param float x: input value
    :return: ``x * x``
    :rtype: float
    """
    return x * x


VAR_NOTEC = SQR(30.0)
VAR_SSR_VTEC = SQR(10.0)  # minimum vertical L1 variance (m^2)
MIN_EL = 0.0
MIN_HGT = -1000.0


def getindex(value, range_):
    """
    Get index.

    :param float value: grid coordinate
    :param list range_: grid range {start,end,interval}
    :return: index in the range (-1: out of range)
    :rtype: int
    """
    if range_[2] == 0.0:
        return 0
    if range_[1] > 0.0 and (value < range_[0] or range_[1] < value):
        return -1
    if range_[1] < 0.0 and (value < range_[1] or range_[0] < value):
        return -1
    return int(math.floor((value - range_[0]) / range_[2] + 0.5))


def nitem(range_):
    """
    Get number of items.

    :param list range_: grid range {start,end,interval}
    :return: number of grid points
    :rtype: int
    """
    return getindex(range_[1], range_) + 1


def dataindex(i, j, k, ndata):
    """
    Data index (i:lat,j:lon,k:hgt).

    :param int i: latitude index
    :param int j: longitude index
    :param int k: height index
    :param list ndata: numbers of grid points {lat,lon,h}
    :return: index in the grid data (-1: out of range)
    :rtype: int
    """
    if i < 0 or ndata[0] <= i or j < 0 or ndata[1] <= j or k < 0 or ndata[2] <= k:
        return -1
    return i + ndata[0] * (j + ndata[1] * k)


def addtec(lats, lons, hgts, rb, nav):
    """
    Add TEC data to navigation data.

    :param list lats: latitude range {start,end,interval} (deg)
    :param list lons: longitude range {start,end,interval} (deg)
    :param list hgts: height range {start,end,interval} (km)
    :param float rb: earth radius (km)
    :param nav_t nav: navigation data
    :return: the new TEC grid record, or None on error
    :rtype: tec_t or None
    """
    trace(3, "addtec  :\n")
    ndata = [nitem(lats), nitem(lons), nitem(hgts)]
    if ndata[0] > 1 and ndata[1] > 1 and ndata[2] > 0:
        p = tec_t()
        p.time = gtime_t()
        p.rb = rb
        for i in range(3):
            p.ndata[i] = ndata[i]
            p.lats[i] = lats[i]
            p.lons[i] = lons[i]
            p.hgts[i] = hgts[i]
        n = ndata[0] * ndata[1] * ndata[2]
        p.data = [0.0] * n
        p.rms = [0.0] * n
        nav.tec.append(p)
        nav.nt = len(nav.tec)
        return p
    return None


class _Lines:
    """fgets-like line reader over a text file (1023 byte buffer)"""

    def __init__(self, fp):
        self.fp = fp

    def fgets(self):
        """
        Read a line.

        :return: line, or None at the end of the file
        :rtype: str or None
        """
        line = self.fp.readline(1023)
        return line if line else None


def _label_is(buff, text):
    return buff[60:].startswith(text)


def readionexdcb(fp, dcb, rms):
    """
    Read IONEX DCB aux data.

    :param file fp: file object
    :param list dcb: differential code biases (m)
    :param list rms: RMS of the differential code biases (m)
    """
    trace(3, "readionexdcb:\n")
    for i in range(MAXSAT):
        dcb[i] = rms[i] = 0.0
    while True:
        buff = fp.fgets()
        if buff is None:
            break
        if len(buff) < 60:
            continue
        if _label_is(buff, "PRN / BIAS / RMS"):
            id_ = buff[3:6]
            sat = satid2no(id_)
            if not sat:
                trace(2, "ionex invalid satellite: %s\n" % id_)
                continue
            dcb[sat - 1] = str2num(buff, 6, 10)
            rms[sat - 1] = str2num(buff, 16, 10)
        elif _label_is(buff, "END OF AUX DATA"):
            break


def readionexh(fp, h, dcb, rms):
    """
    Read the IONEX header into h (lats, lons, hgts, rb and nexp).

    :param file fp: file object
    :param h: header data
    :param list dcb: differential code biases (m)
    :param list rms: RMS of the differential code biases (m)
    :return: IONEX version (0.0: error)
    :rtype: float
    """
    ver = 0.0
    trace(3, "readionexh:\n")
    while True:
        buff = fp.fgets()
        if buff is None:
            break
        if len(buff) < 60:
            continue
        if _label_is(buff, "IONEX VERSION / TYPE"):
            if len(buff) > 20 and buff[20] == "I":
                ver = str2num(buff, 0, 8)
        elif _label_is(buff, "BASE RADIUS"):
            h["rb"] = str2num(buff, 0, 8)
        elif _label_is(buff, "HGT1 / HGT2 / DHGT"):
            h["hgts"] = [str2num(buff, 2, 6), str2num(buff, 8, 6), str2num(buff, 14, 6)]
        elif _label_is(buff, "LAT1 / LAT2 / DLAT"):
            h["lats"] = [str2num(buff, 2, 6), str2num(buff, 8, 6), str2num(buff, 14, 6)]
        elif _label_is(buff, "LON1 / LON2 / DLON"):
            h["lons"] = [str2num(buff, 2, 6), str2num(buff, 8, 6), str2num(buff, 14, 6)]
        elif _label_is(buff, "EXPONENT"):
            h["nexp"] = str2num(buff, 0, 6)
        elif (
            _label_is(buff, "START OF AUX DATA") and "DIFFERENTIAL CODE BIASES" in buff
        ):
            readionexdcb(fp, dcb, rms)
        elif _label_is(buff, "END OF HEADER"):
            return ver
    return 0.0


def readionexb(fp, lats, lons, hgts, rb, nexp, nav):
    """
    Read IONEX body.

    :param file fp: file object
    :param list lats: latitude range {start,end,interval} (deg)
    :param list lons: longitude range {start,end,interval} (deg)
    :param list hgts: height range {start,end,interval} (km)
    :param float rb: earth radius (km)
    :param float nexp: exponent of the TEC values
    :param nav_t nav: navigation data
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    p = None
    time = gtime_t()
    type_ = 0
    trace(3, "readionexb:\n")
    while True:
        buff = fp.fgets()
        if buff is None:
            break
        if len(buff) < 60:
            continue
        if _label_is(buff, "START OF TEC MAP"):
            p = addtec(lats, lons, hgts, rb, nav)
            if p:
                type_ = 1
        elif _label_is(buff, "END OF TEC MAP"):
            type_ = 0
            p = None
        elif _label_is(buff, "START OF RMS MAP"):
            type_ = 2
            p = None
        elif _label_is(buff, "END OF RMS MAP"):
            type_ = 0
            p = None
        elif _label_is(buff, "EPOCH OF CURRENT MAP"):
            t = str2time(buff, 0, 36)
            if t is None:
                trace(2, "ionex epoch invalid: %-36.36s\n" % buff)
                continue
            time = t
            if type_ == 2:
                for i in range(len(nav.tec) - 1, -1, -1):
                    if abs(timediff(time, nav.tec[i].time)) >= 1.0:
                        continue
                    p = nav.tec[i]
                    break
            elif p:
                p.time = time
        elif _label_is(buff, "LAT/LON1/LON2/DLON/H") and p:
            lat = str2num(buff, 2, 6)
            lon = [str2num(buff, 8, 6), str2num(buff, 14, 6), str2num(buff, 20, 6)]
            hgt = str2num(buff, 26, 6)
            i = getindex(lat, p.lats)
            k = getindex(hgt, p.hgts)
            n = nitem(lon)
            for m in range(n):
                if m % 16 == 0:
                    buff = fp.fgets()
                    if buff is None:
                        break
                j = getindex(lon[0] + lon[2] * m, p.lons)
                index = dataindex(i, j, k, p.ndata)
                if index < 0:
                    continue
                x = str2num(buff, m % 16 * 5, 5)
                if x == 9999.0:
                    continue
                if type_ == 1:
                    p.data[index] = x * math.pow(10.0, nexp)
                else:
                    p.rms[index] = f32(x * math.pow(10.0, nexp))
            if buff is None:
                break
    return 1


def combtec(nav):
    """
    Combine TEC grid data.

    :param nav_t nav: navigation data
    """
    trace(3, "combtec : nav->nt=%d\n" % len(nav.tec))
    tec = nav.tec
    nt = len(tec)
    for i in range(nt - 1):
        for j in range(i + 1, nt):
            if timediff(tec[j].time, tec[i].time) < 0.0:
                tec[i], tec[j] = tec[j], tec[i]
    n = 0
    for i in range(nt):
        if i > 0 and timediff(tec[i].time, tec[n - 1].time) == 0.0:
            tec[n - 1] = tec[i]
            continue
        tec[n] = tec[i]
        n += 1
    del tec[n:]
    nav.nt = n
    trace(4, "combtec : nav->nt=%d\n" % nav.nt)


def readtec(file, nav, opt):
    """
    Read IONEX TEC grid file(s) (wild-card expanded) into nav.TEC.

    :param str file: IONEX TEC grid file (wild-card ``*`` is expanded)
    :param nav_t nav: navigation data, updated
    :param int opt: read option (1: no clear of TEC data, 0: clear)
    """
    dcb = [0.0] * MAXSAT
    rms = [0.0] * MAXSAT
    trace(3, "readtec : file=%s\n" % file)
    if not opt:
        nav.tec = []
        nav.nt = nav.ntmax = 0
    for f in expath(file):
        try:
            fh = open(f, "r", encoding="latin-1", newline=None)
        except OSError:
            trace(2, "ionex file open error %s\n" % f)
            continue
        with fh:
            fp = _Lines(fh)
            h = {
                "lats": [0.0] * 3,
                "lons": [0.0] * 3,
                "hgts": [0.0] * 3,
                "rb": 0.0,
                "nexp": -1.0,
            }
            if readionexh(fp, h, dcb, rms) <= 0.0:
                trace(2, "ionex file format error %s\n" % f)
                continue
            readionexb(fp, h["lats"], h["lons"], h["hgts"], h["rb"], h["nexp"], nav)
    if len(nav.tec) > 0:
        combtec(nav)


def interptec(tec, k, posp):
    """
    Interpolate a TEC grid.

    :param tec_t tec: TEC grid data
    :param int k: height index
    :param list posp: ionospheric pierce point position {lat,lon,h} (rad,m)
    :return: (status (1: ok, 0: error), TEC (TECU), RMS (TECU))
    :rtype: tuple
    """
    trace(3, "interptec: k=%d posp=%.2f %.2f\n" % (k, posp[0] * R2D, posp[1] * R2D))
    value = rms = 0.0
    if tec.lats[2] == 0.0 or tec.lons[2] == 0.0:
        return 0, value, rms
    dlat = posp[0] * R2D - tec.lats[0]
    dlon = posp[1] * R2D - tec.lons[0]
    if tec.lons[2] > 0.0:
        dlon -= math.floor(dlon / 360) * 360.0
    else:
        dlon += math.floor(-dlon / 360) * 360.0
    a = dlat / tec.lats[2]
    b = dlon / tec.lons[2]
    i = int(math.floor(a))
    a -= i
    j = int(math.floor(b))
    b -= j
    d = [0.0] * 4
    r = [0.0] * 4
    for n in range(4):
        index = dataindex(i + (n % 2), j + (0 if n < 2 else 1), k, tec.ndata)
        if index < 0:
            continue
        d[n] = tec.data[index]
        r[n] = tec.rms[index]
    if d[0] > 0.0 and d[1] > 0.0 and d[2] > 0.0 and d[3] > 0.0:
        value = (
            (1.0 - a) * (1.0 - b) * d[0]
            + a * (1.0 - b) * d[1]
            + (1.0 - a) * b * d[2]
            + a * b * d[3]
        )
        rms = (
            (1.0 - a) * (1.0 - b) * r[0]
            + a * (1.0 - b) * r[1]
            + (1.0 - a) * b * r[2]
            + a * b * r[3]
        )
    elif a <= 0.5 and b <= 0.5 and d[0] > 0.0:
        value, rms = d[0], r[0]
    elif b <= 0.5 < a and d[1] > 0.0:
        value, rms = d[1], r[1]
    elif a <= 0.5 < b and d[2] > 0.0:
        value, rms = d[2], r[2]
    elif a > 0.5 and b > 0.5 and d[3] > 0.0:
        value, rms = d[3], r[3]
    else:
        i = 0
        for n in range(4):
            if d[n] > 0.0:
                i += 1
                value += d[n]
                rms += r[n]
        if i == 0:
            return 0, value, rms
        value /= i
        rms /= i
    return 1, value, rms


def iondelay(time, tec, pos, azel, opt):
    """
    Ionosphere delay by one TEC grid.

    :param gtime_t time: time
    :param tec_t tec: TEC grid data
    :param list pos: geodetic position {lat,lon,h} (rad,m)
    :param list azel: azimuth/elevation angle {az,el} (rad)
    :param int opt: model options (bit 0: 0: earth-fixed, 1: sun-fixed, bit 1: 0:
        single-layer, 1: modified single-layer)
    :return: (status (1: ok, 0: error), delay (m), variance (m^2))
    :rtype: tuple
    """
    fact = TECK / SQR(FREQL1)  # tecu->L1 iono (m)
    posp = [0.0] * 3
    trace(
        3,
        "iondelay: time=%s pos=%.1f %.1f azel=%.1f %.1f\n"
        % (time2str(time, 0), pos[0] * R2D, pos[1] * R2D, azel[0] * R2D, azel[1] * R2D),
    )
    delay = var = 0.0
    for i in range(tec.ndata[2]):
        hion = tec.hgts[0] + tec.hgts[2] * i
        fs = ionppp(pos, azel, tec.rb, hion, posp)
        if opt & 2:
            rp = tec.rb / (tec.rb + hion) * math.sin(0.9782 * (PI / 2.0 - azel[1]))
            fs = 1.0 / math.sqrt(1.0 - rp * rp)
        if opt & 1:
            posp[1] += 2.0 * PI * timediff(time, tec.time) / 86400.0
        stat, vtec, rms = interptec(tec, i, posp)
        if not stat:
            return 0, delay, var
        delay += fact * fs * vtec
        var += SQR(fact * fs * rms)
    trace(4, "iondelay: delay=%7.2f std=%6.2f\n" % (delay, math.sqrt(var)))
    return 1, delay, var


def iontec(time, nav, pos, azel, opt, delay, var):
    """
    Ionospheric delay by TEC grid data.

    :param gtime_t time: time (GPST)
    :param nav_t nav: navigation data
    :param list pos: receiver position {lat,lon,h} (rad,m)
    :param list azel: azimuth/elevation angle {az,el} (rad)
    :param int opt: model options (bit 0: 0: earth-fixed, 1: sun-fixed, bit 1: 0:
        single-layer, 1: modified single-layer)
    :param list delay: ionospheric delay (L1) (m), output
    :param list var: ionospheric delay (L1) variance (m^2), output
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(
        3,
        "iontec  : time=%s pos=%.1f %.1f azel=%.1f %.1f\n"
        % (time2str(time, 0), pos[0] * R2D, pos[1] * R2D, azel[0] * R2D, azel[1] * R2D),
    )
    if azel[1] < MIN_EL or pos[2] < MIN_HGT:
        delay[0] = 0.0
        var[0] = VAR_NOTEC
        return 1
    tec = nav.tec
    nt = len(tec)
    i = 0
    while i < nt:
        if timediff(tec[i].time, time) > 0.0:
            break
        i += 1
    if i == 0 or i >= nt:
        trace(2, "%s: tec grid out of period\n" % time2str(time, 0))
        return 0
    tt = timediff(tec[i].time, tec[i - 1].time)
    if tt == 0.0:
        trace(2, "tec grid time interval error\n")
        return 0
    s0, d0, v0 = iondelay(time, tec[i - 1], pos, azel, opt)
    s1, d1, v1 = iondelay(time, tec[i], pos, azel, opt)
    if not s0 and not s1:
        trace(
            2,
            "%s: tec grid out of area pos=%6.2f %7.2f azel=%6.1f %5.1f\n"
            % (
                time2str(time, 0),
                pos[0] * R2D,
                pos[1] * R2D,
                azel[0] * R2D,
                azel[1] * R2D,
            ),
        )
        return 0
    if s0 and s1:
        a = timediff(time, tec[i - 1].time) / tt
        delay[0] = d0 * (1.0 - a) + d1 * a
        var[0] = v0 * (1.0 - a) + v1 * a
    elif s0:
        delay[0] = d0
        var[0] = v0
    else:
        delay[0] = d1
        var[0] = v1
    trace(4, "iontec  : delay=%5.2f std=%5.2f\n" % (delay[0], math.sqrt(var[0])))
    return 1


def ionvtec(time, nav, pos, azel, freq, delay, var):
    """
    Ionospheric delay by VTEC spherical harmonics.

    The delay is positive for the code at freq: corrected = measured - delay.

    :param gtime_t time: time (GPST)
    :param nav_t nav: navigation data (VTEC coefficients)
    :param list pos: receiver position {lat,lon,h} (rad,rad,m)
    :param list azel: azimuth/elevation {az,el} (rad)
    :param float freq: signal frequency (Hz)
    :param list delay: ionospheric delay (m), output
    :param list var: variance output (m^2), as a one-element list
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    re = 6370.0  # IGS SSR spherical Earth radius (km)
    trace(
        4,
        "ionvtec: time=%s pos=%.3f %.3f azel=%.3f %.3f\n"
        % (time2str(time, 0), pos[0] * R2D, pos[1] * R2D, azel[0] * R2D, azel[1] * R2D),
    )
    delay[0] = var[0] = 0.0
    v = nav.vtec
    if v.nlay <= 0 or v.nlay > 4:
        trace(2, "ionvtec: no vtec data\n")
        return 0
    if pos[2] < MIN_HGT or azel[1] <= 0.0 or not math.isfinite(freq) or freq <= 0.0:
        return 0
    # 0 means unknown; the saturated QI gives only a lower bound
    if not math.isfinite(v.qi) or v.qi < 0.0 or v.qi >= 25.55:
        return 0
    r = pos2ecef(pos)
    spos = [
        math.atan2(r[2], math.sqrt(SQR(r[0]) + SQR(r[1]))),
        pos[1],
        norm(r, 3) - re * 1000.0,
    ]
    # Retain geodetic az/el: local vertical differs by at most ~0.2 deg. An
    # exact spherical line of sight would require changing the caller.
    tod = math.fmod(time2gpst(time)[0], 86400.0)  # SSR time is GPST, not UTC
    stec = 0.0
    maxfs = 0.0
    pppos = [0.0] * 3
    P = [[0.0] * 17 for _ in range(17)]
    cosl = [0.0] * 17
    sinl = [0.0] * 17
    for i in range(v.nlay):
        # ionospheric pierce point position
        if v.hgt[i] * 1000.0 <= spos[2]:
            return 0
        fs = ionppp(spos, azel, re, v.hgt[i], pppos)
        if not math.isfinite(fs):
            return 0
        maxfs = max(maxfs, fs)
        lon = math.fmod(pppos[1] + (tod - 50400.0) * PI / 43200.0, 2.0 * PI)
        nmax = v.nmax[i]
        mmax = v.mmax[i]
        if not 1 <= nmax <= 16 or not 1 <= mmax <= nmax:
            return 0
        sinp = math.sin(pppos[0])
        cosp = math.cos(pppos[0])
        # Fully normalized associated Legendre polynomials. Compute each degree
        # after the lower degrees used by its recurrence.
        P[0][0] = 1.0
        P[1][0] = math.sqrt(3.0) * sinp
        P[1][1] = math.sqrt(3.0) * cosp
        for j in range(2, nmax + 1):
            for k in range(j - 1):
                anm = math.sqrt((2 * j + 1) * (2 * j - 1) / (float(j - k) * (j + k)))
                bnm = math.sqrt(
                    (2 * j + 1)
                    * (j + k - 1)
                    * (j - k - 1)
                    / (float(j - k) * (j + k) * (2 * j - 3))
                )
                P[j][k] = anm * sinp * P[j - 1][k] - bnm * P[j - 2][k]
            P[j][j - 1] = math.sqrt(2 * j + 1) * sinp * P[j - 1][j - 1]
            P[j][j] = math.sqrt((2 * j + 1) / (2.0 * j)) * cosp * P[j - 1][j - 1]
        # cosine and sine of longitude multiples
        cosl[0] = 1.0
        sinl[0] = 0.0
        for j in range(1, mmax + 1):
            cosl[j] = math.cos(j * lon)
            sinl[j] = math.sin(j * lon)
        # evaluate vertical TEC for this layer, then accumulate slant TEC
        vtec = 0.0
        for j in range(nmax + 1):
            vtec += v.cosC[i][j][0] * P[j][0]
            for k in range(1, min(j, mmax) + 1):
                vtec += (v.cosC[i][j][k] * cosl[k] + v.sinC[i][j][k] * sinl[k]) * P[j][
                    k
                ]
        stec += max(vtec, 0.0) * fs
    fact = TECK / SQR(freq)
    delay[0] = fact * stec
    # QI describes the whole model, not independent errors for each layer. Use
    # the largest shell mapping once. The spec does not define QI as sigma;
    # retain a conservative 10 m L1 vertical uncertainty floor.
    var[0] = SQR(maxfs) * (VAR_SSR_VTEC * SQR(SQR(FREQL1 / freq)) + SQR(fact * v.qi))
    trace(
        4,
        "ionvtec: pppos=%.3f %.3f stec=%.1f delay=%.3f var=%.2f, freq=%.1f\n"
        % (pppos[0] * R2D, pppos[1] * R2D, stec, delay[0], var[0], freq),
    )
    return 1
