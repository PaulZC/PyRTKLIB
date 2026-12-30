"""tides.py : tidal displacement corrections (port of RTKLIB tides.c).

Solid earth tides (IERS dehanttideinel), ocean tide loading (IERS hardisp)
and pole tide, as in rtklibexplorer RTKLIB 2.5.1.
"""

import math

from pyrtklib.rtklib.rtklib_h import D2R, R2D, PI, AS2R
from pyrtklib.rtklib.rtkcmn import (
    trace,
    norm,
    dot,
    time2epoch,
    utc2gpst,
    timediff,
    epoch2time,
    timeadd,
    time2str,
    geterp,
    sunmoonpos,
    ecef2pos,
    xyz2enu,
    matmul,
    gtime_t,
)
from pyrtklib.rtklib._tides_tables import DATDI_LON, DATDI_DIU, TAMP, IDD, IDT

_EP2000 = [2000, 1, 1, 11, 59, 8.816]  # GPST of J2000.0


def SQR(x):
    """
    Square of a value.

    :param x: input value
    :return: ``x * x``
    :rtype: float
    """
    return x * x


def step2lon_(xsta, t):
    """
    In-phase and out-of-phase corrections in the long period band (mantle anelasticity).

    :param list xsta: station position (ECEF) (m)
    :param gtime_t t: time (Julian centuries)
    :return: displacement (ECEF) (m)
    :rtype: list
    """
    s = ((t * 1.85139e-6 - 0.0014663889) * t + 481267.88194) * t + 218.31664563
    pr = (((t * 7e-9 + 2.1e-8) * t + 3.08889e-4) * t + 1.396971278) * t
    s += pr
    h = (((t * -6.54e-9 + 2e-8) * t + 3.0322222e-4) * t + 36000.7697489) * t + 280.46645
    p = (
        ((t * 5.263e-8 - 1.24991e-5) * t - 0.01032172222) * t + 4069.01363525
    ) * t + 83.35324312
    zns = (
        ((t * 1.65e-8 - 2.13944e-6) * t - 0.00207561111) * t + 1934.13626197
    ) * t + 234.95544499
    ps = (
        ((t * -3.34e-9 - 1.778e-8) * t + 4.5688889e-4) * t + 1.71945766667
    ) * t + 282.93734098
    rsta = math.sqrt(xsta[0] * xsta[0] + xsta[1] * xsta[1] + xsta[2] * xsta[2])
    sinphi = xsta[2] / rsta
    cosphi = math.sqrt(xsta[0] * xsta[0] + xsta[1] * xsta[1]) / rsta
    cosla = xsta[0] / cosphi / rsta
    sinla = xsta[1] / cosphi / rsta
    s = math.fmod(s, 360)
    h = math.fmod(h, 360)
    p = math.fmod(p, 360)
    zns = math.fmod(zns, 360)
    ps = math.fmod(ps, 360)
    x = [0.0, 0.0, 0.0]
    for d in DATDI_LON:
        thetaf = (d[0] * s + d[1] * h + d[2] * p + d[3] * zns + d[4] * ps) * D2R
        dr = d[5] * (sinphi * sinphi * 3 - 1) / 2 * math.cos(thetaf) + d[7] * (
            sinphi * sinphi * 3 - 1
        ) / 2 * math.sin(thetaf)
        dn = d[6] * (cosphi * sinphi * 2) * math.cos(thetaf) + d[8] * (
            cosphi * sinphi * 2
        ) * math.sin(thetaf)
        de = 0
        x[0] += dr * cosla * cosphi - de * sinla - dn * sinphi * cosla
        x[1] += dr * sinla * cosphi + de * cosla - dn * sinphi * sinla
        x[2] += dr * sinphi + dn * cosphi
    return [v / 1e3 for v in x]


def step2diu_(xsta, fhr, t):
    """
    In-phase and out-of-phase corrections in the diurnal band (mantle anelasticity).

    :param list xsta: station position (ECEF) (m)
    :param float fhr: hour of the day (h)
    :param gtime_t t: time (Julian centuries)
    :return: displacement (ECEF) (m)
    :rtype: list
    """
    s = ((t * 1.85139e-6 - 0.0014663889) * t + 481267.88194) * t + 218.31664563
    tau = (
        fhr * 15.0
        + 280.4606184
        + ((t * -2.58e-8 + 3.8793e-4) * t + 36000.7700536) * t
        + (-s)
    )
    pr = (((t * 7e-9 + 2.1e-8) * t + 3.08889e-4) * t + 1.396971278) * t
    s += pr
    h__ = (
        ((t * -6.54e-9 + 2e-8) * t + 3.0322222e-4) * t + 36000.7697489
    ) * t + 280.46645
    p = (
        ((t * 5.263e-8 - 1.24991e-5) * t - 0.01032172222) * t + 4069.01363525
    ) * t + 83.35324312
    zns = (
        ((t * 1.65e-8 - 2.13944e-6) * t - 0.00207561111) * t + 1934.13626197
    ) * t + 234.95544499
    ps = (
        ((t * -3.34e-9 - 1.778e-8) * t + 4.5688889e-4) * t + 1.71945766667
    ) * t + 282.93734098
    s = math.fmod(s, 360)
    tau = math.fmod(tau, 360)
    h__ = math.fmod(h__, 360)
    p = math.fmod(p, 360)
    zns = math.fmod(zns, 360)
    ps = math.fmod(ps, 360)
    rsta = math.sqrt(SQR(xsta[0]) + SQR(xsta[1]) + SQR(xsta[2]))
    sinphi = xsta[2] / rsta
    cosphi = math.sqrt(SQR(xsta[0]) + SQR(xsta[1])) / rsta
    cosla = xsta[0] / cosphi / rsta
    sinla = xsta[1] / cosphi / rsta
    zla = math.atan2(xsta[1], xsta[0])
    x = [0.0, 0.0, 0.0]
    for d in DATDI_DIU:
        thetaf = (tau + d[0] * s + d[1] * h__ + d[2] * p + d[3] * zns + d[4] * ps) * D2R
        dr = d[5] * 2 * sinphi * cosphi * math.sin(thetaf + zla) + d[
            6
        ] * 2 * sinphi * cosphi * math.cos(thetaf + zla)
        dn = d[7] * (SQR(cosphi) - SQR(sinphi)) * math.sin(thetaf + zla) + d[8] * (
            SQR(cosphi) - SQR(sinphi)
        ) * math.cos(thetaf + zla)
        de = d[7] * sinphi * math.cos(thetaf + zla) - d[8] * sinphi * math.sin(
            thetaf + zla
        )
        x[0] += dr * cosla * cosphi - de * sinla - dn * sinphi * cosla
        x[1] += dr * sinla * cosphi + de * cosla - dn * sinphi * sinla
        x[2] += dr * sinphi + dn * cosphi
    return [v / 1e3 for v in x]


def st1idiu_(xsta, xsun, xmon, fac2sun, fac2mon):
    """
    Out-of-phase corrections in the diurnal band (mantle anelasticity).

    :param list xsta: station position (ECEF) (m)
    :param list xsun: sun position (ECEF) (m)
    :param list xmon: moon position (ECEF) (m)
    :param float fac2sun: degree 2 tide generating factor of the sun
    :param float fac2mon: degree 2 tide generating factor of the moon
    :return: displacement (ECEF) (m)
    :rtype: list
    """
    dhi, dli = -0.0025, -7e-4
    rsta = norm(xsta, 3)
    sinphi = xsta[2] / rsta
    cosphi = math.sqrt(SQR(xsta[0]) + SQR(xsta[1])) / rsta
    cos2phi = SQR(cosphi) - SQR(sinphi)
    sinla = xsta[1] / cosphi / rsta
    cosla = xsta[0] / cosphi / rsta
    rmon = norm(xmon, 3)
    rsun = norm(xsun, 3)
    drsun = (
        dhi
        * -3.0
        * sinphi
        * cosphi
        * fac2sun
        * xsun[2]
        * (xsun[0] * sinla - xsun[1] * cosla)
        / (rsun * rsun)
    )
    drmon = (
        dhi
        * -3.0
        * sinphi
        * cosphi
        * fac2mon
        * xmon[2]
        * (xmon[0] * sinla - xmon[1] * cosla)
        / (rmon * rmon)
    )
    dnsun = (
        dli
        * -3.0
        * cos2phi
        * fac2sun
        * xsun[2]
        * (xsun[0] * sinla - xsun[1] * cosla)
        / (rsun * rsun)
    )
    dnmon = (
        dli
        * -3.0
        * cos2phi
        * fac2mon
        * xmon[2]
        * (xmon[0] * sinla - xmon[1] * cosla)
        / (rmon * rmon)
    )
    desun = (
        dli
        * -3.0
        * sinphi
        * fac2sun
        * xsun[2]
        * (xsun[0] * cosla + xsun[1] * sinla)
        / (rsun * rsun)
    )
    demon = (
        dli
        * -3.0
        * sinphi
        * fac2mon
        * xmon[2]
        * (xmon[0] * cosla + xmon[1] * sinla)
        / (rmon * rmon)
    )
    dr = drsun + drmon
    dn = dnsun + dnmon
    de = desun + demon
    return [
        dr * cosla * cosphi - de * sinla - dn * sinphi * cosla,
        dr * sinla * cosphi + de * cosla - dn * sinphi * sinla,
        dr * sinphi + dn * cosphi,
    ]


def st1isem_(xsta, xsun, xmon, fac2sun, fac2mon):
    """
    Out-of-phase corrections in the semi-diurnal band (mantle anelasticity).

    :param list xsta: station position (ECEF) (m)
    :param list xsun: sun position (ECEF) (m)
    :param list xmon: moon position (ECEF) (m)
    :param float fac2sun: degree 2 tide generating factor of the sun
    :param float fac2mon: degree 2 tide generating factor of the moon
    :return: displacement (ECEF) (m)
    :rtype: list
    """
    dhi, dli = -0.0022, -7e-4
    rsta = norm(xsta, 3)
    sinphi = xsta[2] / rsta
    cosphi = math.sqrt(SQR(xsta[0]) + SQR(xsta[1])) / rsta
    sinla = xsta[1] / cosphi / rsta
    cosla = xsta[0] / cosphi / rsta
    costwola = SQR(cosla) - SQR(sinla)
    sintwola = cosla * 2.0 * sinla
    rmon = norm(xmon, 3)
    rsun = norm(xsun, 3)
    drsun = (
        -3.0
        / 4.0
        * dhi
        * SQR(cosphi)
        * fac2sun
        * (
            (SQR(xsun[0]) - SQR(xsun[1])) * sintwola
            - xsun[0] * 2.0 * xsun[1] * costwola
        )
        / SQR(rsun)
    )
    drmon = (
        -3.0
        / 4.0
        * dhi
        * SQR(cosphi)
        * fac2mon
        * (
            (SQR(xmon[0]) - SQR(xmon[1])) * sintwola
            - xmon[0] * 2.0 * xmon[1] * costwola
        )
        / SQR(rmon)
    )
    dnsun = (
        3.0
        / 2.0
        * dli
        * sinphi
        * cosphi
        * fac2sun
        * (
            (SQR(xsun[0]) - SQR(xsun[1])) * sintwola
            - xsun[0] * 2.0 * xsun[1] * costwola
        )
        / SQR(rsun)
    )
    dnmon = (
        3.0
        / 2.0
        * dli
        * sinphi
        * cosphi
        * fac2mon
        * (
            (SQR(xmon[0]) - SQR(xmon[1])) * sintwola
            - xmon[0] * 2.0 * xmon[1] * costwola
        )
        / SQR(rmon)
    )
    desun = (
        -3.0
        / 2.0
        * dli
        * cosphi
        * fac2sun
        * (
            (SQR(xsun[0]) - SQR(xsun[1])) * costwola
            + xsun[0] * 2.0 * xsun[1] * sintwola
        )
        / SQR(rsun)
    )
    demon = (
        -3.0
        / 2.0
        * dli
        * cosphi
        * fac2mon
        * (
            (SQR(xmon[0]) - SQR(xmon[1])) * costwola
            + xmon[0] * 2.0 * xmon[1] * sintwola
        )
        / SQR(rmon)
    )
    dr = drsun + drmon
    dn = dnsun + dnmon
    de = desun + demon
    return [
        dr * cosla * cosphi - de * sinla - dn * sinphi * cosla,
        dr * sinla * cosphi + de * cosla - dn * sinphi * sinla,
        dr * sinphi + dn * cosphi,
    ]


def st1l1_(xsta, xsun, xmon, fac2sun, fac2mon):
    """
    Corrections for the latitude dependence of the Love numbers.

    :param list xsta: station position (ECEF) (m)
    :param list xsun: sun position (ECEF) (m)
    :param list xmon: moon position (ECEF) (m)
    :param float fac2sun: degree 2 tide generating factor of the sun
    :param float fac2mon: degree 2 tide generating factor of the moon
    :return: displacement (ECEF) (m)
    :rtype: list
    """
    l1d, l1sd = 0.0012, 0.0024
    rsta = norm(xsta, 3)
    sinphi = xsta[2] / rsta
    cosphi = math.sqrt(SQR(xsta[0]) + SQR(xsta[1])) / rsta
    sinla = xsta[1] / cosphi / rsta
    cosla = xsta[0] / cosphi / rsta
    rmon = norm(xmon, 3)
    rsun = norm(xsun, 3)
    l1 = l1d
    dnsun = (
        -l1
        * SQR(sinphi)
        * fac2sun
        * xsun[2]
        * (xsun[0] * cosla + xsun[1] * sinla)
        / SQR(rsun)
    )
    dnmon = (
        -l1
        * SQR(sinphi)
        * fac2mon
        * xmon[2]
        * (xmon[0] * cosla + xmon[1] * sinla)
        / SQR(rmon)
    )
    desun = (
        l1
        * sinphi
        * (SQR(cosphi) - SQR(sinphi))
        * fac2sun
        * xsun[2]
        * (xsun[0] * sinla - xsun[1] * cosla)
        / SQR(rsun)
    )
    demon = (
        l1
        * sinphi
        * (SQR(cosphi) - SQR(sinphi))
        * fac2mon
        * xmon[2]
        * (xmon[0] * sinla - xmon[1] * cosla)
        / SQR(rmon)
    )
    de = 3 * (desun + demon)
    dn = 3 * (dnsun + dnmon)
    x = [
        -de * sinla - dn * sinphi * cosla,
        de * cosla - dn * sinphi * sinla,
        dn * cosphi,
    ]
    l1 = l1sd
    costwola = SQR(cosla) - SQR(sinla)
    sintwola = 2 * cosla * sinla
    dnsun = (
        -l1
        / 2
        * sinphi
        * cosphi
        * fac2sun
        * ((SQR(xsun[0]) - SQR(xsun[1])) * costwola + xsun[0] * 2 * xsun[1] * sintwola)
        / SQR(rsun)
    )
    dnmon = (
        -l1
        / 2
        * sinphi
        * cosphi
        * fac2mon
        * ((SQR(xmon[0]) - SQR(xmon[1])) * costwola + xmon[0] * 2 * xmon[1] * sintwola)
        / SQR(rmon)
    )
    desun = (
        -l1
        / 2
        * SQR(sinphi)
        * cosphi
        * fac2sun
        * ((SQR(xsun[0]) - SQR(xsun[1])) * sintwola - xsun[0] * 2 * xsun[1] * costwola)
        / SQR(rsun)
    )
    demon = (
        -l1
        / 2
        * SQR(sinphi)
        * cosphi
        * fac2mon
        * ((SQR(xmon[0]) - SQR(xmon[1])) * sintwola - xmon[0] * 2 * xmon[1] * costwola)
        / SQR(rmon)
    )
    de = 3 * (desun + demon)
    dn = 3 * (dnsun + dnmon)
    x[0] += -de * sinla - dn * sinphi * cosla
    x[1] += +de * cosla - dn * sinphi * sinla
    x[2] += dn * cosphi
    return x


def dehanttideinel(tutc, xsta, xsun, xmon):
    """
    Station tidal displacement by lunar and solar attraction.

    :param gtime_t tutc: time (UTC)
    :param list xsta: station position (ECEF) (m)
    :param list xsun: sun position (ECEF) (m)
    :param list xmon: moon position (ECEF) (m)
    :return: displacement (ECEF) (m)
    :rtype: list
    """
    h20, l20, h3, l3 = 0.6078, 0.0847, 0.292, 0.015
    rsta = math.sqrt(SQR(xsta[0]) + SQR(xsta[1]) + SQR(xsta[2]))
    rsun = math.sqrt(SQR(xsun[0]) + SQR(xsun[1]) + SQR(xsun[2]))
    rmon = math.sqrt(SQR(xmon[0]) + SQR(xmon[1]) + SQR(xmon[2]))
    scs = dot(xsta, xsun, 3)
    scm = dot(xsta, xmon, 3)
    scsun = scs / rsta / rsun
    scmon = scm / rsta / rmon
    cosphi = math.sqrt(SQR(xsta[0]) + SQR(xsta[1])) / rsta
    h2 = h20 - (1 - 3.0 / 2.0 * SQR(cosphi)) * 6e-4
    l2 = l20 + (1 - 3.0 / 2.0 * SQR(cosphi)) * 2e-4
    p2sun = 3 * (h2 / 2 - l2) * SQR(scsun) - h2 / 2
    p2mon = 3 * (h2 / 2 - l2) * SQR(scmon) - h2 / 2
    p3sun = (
        5.0 / 2.0 * (h3 - l3 * 3) * (SQR(scsun) * scsun) + 3.0 / 2.0 * (l3 - h3) * scsun
    )
    p3mon = (
        5.0 / 2.0 * (h3 - l3 * 3) * (SQR(scmon) * scmon) + 3.0 / 2.0 * (l3 - h3) * scmon
    )
    x2sun = 3 * l2 * scsun
    x2mon = 3 * l2 * scmon
    x3sun = 3.0 / 2.0 * l3 * (SQR(scsun) * 5 - 1)
    x3mon = 3.0 / 2.0 * l3 * (SQR(scmon) * 5 - 1)
    mass_ratio_sun = 332946.0482
    mass_ratio_moon = 0.0123000371
    re = 6378136.6
    resun = re / rsun
    fac2sun = mass_ratio_sun * re * SQR(resun) * resun
    remon = re / rmon
    fac2mon = mass_ratio_moon * re * SQR(remon) * remon
    fac3sun = fac2sun * resun
    fac3mon = fac2mon * remon
    dxtide = [0.0] * 3
    for i in range(3):
        dxtide[i] = (
            fac2sun * (x2sun * xsun[i] / rsun + p2sun * xsta[i] / rsta)
            + fac2mon * (x2mon * xmon[i] / rmon + p2mon * xsta[i] / rsta)
            + fac3sun * (x3sun * xsun[i] / rsun + p3sun * xsta[i] / rsta)
            + fac3mon * (x3mon * xmon[i] / rmon + p3mon * xsta[i] / rsta)
        )
    for fn in (st1idiu_, st1isem_, st1l1_):
        xc = fn(xsta, xsun, xmon, fac2sun, fac2mon)
        for i in range(3):
            dxtide[i] += xc[i]
    ep = time2epoch(tutc)
    fhr = ep[3] + ep[4] / 60.0 + ep[5] / 3600.0
    tgps = utc2gpst(tutc)
    t = timediff(tgps, epoch2time(_EP2000)) / 86400.0 / 36525.0
    xc = step2diu_(xsta, fhr, t)
    for i in range(3):
        dxtide[i] += xc[i]
    xc = step2lon_(xsta, t)
    for i in range(3):
        dxtide[i] += xc[i]
    return dxtide


# hardisp support --------------------------------------------------------------


def shell_sort_stable(x, n):
    """
    Stable shell sort of the first n values in place.

    :param x: values
    :param int n: number of items
    :return: original index of each sorted value
    :rtype: list
    """
    k = list(range(n))
    igap = n
    while igap > 1:
        igap //= 2
        imax = n - igap
        while True:
            iex = 0
            for i in range(imax):
                ipl = i + igap
                if x[i] <= x[ipl]:
                    continue
                x[i], x[ipl] = x[ipl], x[i]
                k[i], k[ipl] = k[ipl], k[i]
                iex += 1
            if iex <= 0:
                break
    j = 0
    while j + 1 < n:
        if x[j] != x[j + 1]:
            j += 1
            continue
        l = j + 1
        while l + 1 < n:
            if x[l] != x[l + 1]:
                break
            l += 1
        nj = l - j + 1
        igap = nj
        while igap > 1:
            igap //= 2
            imax = nj - igap
            while True:
                iex = 0
                for i in range(imax):
                    ipl = j + i + igap
                    if k[j + i] <= k[ipl]:
                        continue
                    k[j + i], k[ipl] = k[ipl], k[j + i]
                    iex += 1
                if iex <= 0:
                    break
        j = l
        j += 1
    return k


def _csq(u1, x1, u2, x2):
    return (u1 / (x1 * x1) - u2 / (x2 * x2)) / (1 / x1 - 1 / x2)


def cubic_spline(nn, x, u, s, a):
    """
    Set up a cubic spline.

    :param int nn: number of points
    :param x: x values
    :param u: y values
    :param s: second derivatives, output
    :param a: work array
    """
    n = abs(nn)
    if n <= 3:
        for i in range(n):
            s[i] = 0
        return
    q1 = _csq(u[1] - u[0], x[1] - x[0], u[2] - u[0], x[2] - x[0])
    qn = _csq(
        u[n - 2] - u[n - 1],
        x[n - 2] - x[n - 1],
        u[n - 3] - u[n - 1],
        x[n - 3] - x[n - 1],
    )
    if nn <= 0:
        q1 = s[0]
        qn = s[1]
    s[0] = ((u[1] - u[0]) / (x[1] - x[0]) - q1) * 6
    n1 = n - 1
    for i in range(1, n1):
        s[i] = (
            u[i - 1] / (x[i] - x[i - 1])
            - u[i] * (1 / (x[i] - x[i - 1]) + 1 / (x[i + 1] - x[i]))
            + u[i + 1] / (x[i + 1] - x[i])
        ) * 6
    s[n - 1] = (qn + (u[n1 - 1] - u[n - 1]) / (x[n - 1] - x[n1 - 1])) * 6
    a[0] = (x[1] - x[0]) * 2
    a[1] = (x[1] - x[0]) * 1.5 + (x[2] - x[1]) * 2
    s[1] -= s[0] * 0.5
    for i in range(2, n1):
        c = (x[i] - x[i - 1]) / a[i - 1]
        a[i] = (x[i + 1] - x[i - 1]) * 2 - c * (x[i] - x[i - 1])
        s[i] -= c * s[i - 1]
    c = (x[n - 1] - x[n1 - 1]) / a[n1 - 1]
    a[n - 1] = (2 - c) * (x[n - 1] - x[n1 - 1])
    s[n - 1] -= c * s[n1 - 1]
    s[n - 1] /= a[n - 1]
    for i in range(n1 - 1, -1, -1):
        s[i] = (s[i] - (x[i + 1] - x[i]) * s[i + 1]) / a[i]


def cubic_spline_eval(y, nn, x, u, s):
    """
    Evaluate a cubic spline.

    :param y: x value to interpolate at
    :param int nn: number of points
    :param x: x values
    :param u: y values
    :param s: second derivatives
    :return: interpolated value
    :rtype: float
    """
    nn = abs(nn)
    if nn <= 0:
        return 0
    if nn == 1:
        return u[0]
    if y <= x[0]:
        return u[0]
    if y >= x[nn - 1]:
        return u[nn - 1]
    k1 = k2 = 0
    for k in range(1, nn):
        if x[k - 1] < y <= x[k]:
            k1 = k - 1
            k2 = k
    dy = x[k2] - y
    dy1 = y - x[k1]
    dk = x[k2] - x[k1]
    f1 = (s[k1] * dy * dy * dy + s[k2] * dy1 * dy1 * dy1) / (dk * 6)
    f2 = dy1 * (u[k2] / dk - s[k2] * dk / 6)
    f3 = dy * (u[k1] / dk - s[k1] * dk / 6)
    return f1 + f2 + f3


NL = 8
NT = 342
NCON = 20
NTIN = 11

_tdfrph_cache = {"ctime": gtime_t(), "d": [0.0] * 6, "dd": [0.0] * 6}


def tdfrph(tut, idood):
    """
    Frequency and phase of a tidal constituent.

    :param gtime_t tut: time (UT)
    :param list idood: Doodson number of the constituent
    :return: (frequency (cycle/day), phase (deg))
    :rtype: tuple
    """
    c = _tdfrph_cache
    d, dd = c["d"], c["dd"]
    if abs(timediff(tut, c["ctime"])) > 0.001:
        ep = time2epoch(tut)
        dayfr = ep[3] / 24.0 + ep[4] / 1440.0 + ep[5] / 86400.0
        tgps = utc2gpst(tut)
        t = timediff(tgps, epoch2time(_EP2000)) / 86400.0 / 36525.0
        c["ctime"] = tut
        f1 = (
            t * (t * (t * (t * -6.8e-8 + 1.43431e-5) + 0.0088553333) + 477198.8675605)
            + 134.96340251
        )
        f2 = (
            t * (t * (t * (t * -3.2e-9 + 3.78e-8) - 1.536667e-4) + 35999.0502911389)
            + 357.5291091806
        )
        f3 = (
            t * (t * (t * (t * 1.2e-9 - 2.881e-7) - 0.003542) + 483202.0174577222)
            + 93.27209062
        )
        f4 = (
            t * (t * (t * (t * -8.8e-9 + 1.8314e-6) - 0.0017696111) + 445267.1114469445)
            + 297.8501954694
        )
        f5 = (
            t * (t * (t * (t * -1.65e-8 + 2.1394e-6) + 0.0020756111) - 1934.1362619722)
            + 125.04455501
        )
        d[0] = dayfr * 360 - f4
        d[1] = f3 + f5
        d[2] = d[1] - f4
        d[3] = d[1] - f1
        d[4] = -f5
        d[5] = d[2] - f2
        fd1 = t * 1.3e-9 + 0.0362916471
        fd2 = 0.0027377786
        fd3 = 0.0367481951 - t * 5e-10
        fd4 = 0.033863192 - t * 3e-10
        fd5 = t * 3e-10 - 1.470938e-4
        dd[0] = 1 - fd4
        dd[1] = fd3 + fd5
        dd[2] = dd[1] - fd4
        dd[3] = dd[1] - fd1
        dd[4] = -fd5
        dd[5] = dd[2] - fd2
    freq = 0.0
    phase = 0.0
    for i in range(6):
        freq += idood[i] * dd[i]
        phase += idood[i] * d[i]
    phase = math.fmod(phase, 360)
    if phase < 0:
        phase += 360
    return freq, phase


def admint(time, ampin, idtin, phin, amp, f, p, nin):
    """
    Ocean loading amplitude, frequency and phase of the tidal constituents.

    :param gtime_t time: time
    :param list ampin: amplitudes of the input constituents
    :param list idtin: Doodson numbers of the input constituents
    :param list phin: phases of the input constituents (deg)
    :param list amp: amplitudes, output
    :param int f: frequencies (cycle/day), output
    :param int p: phases (deg), output
    :param int nin: number of input constituents
    :return: number of constituents
    :rtype: int
    """
    rl = [0.0] * NCON
    aim = [0.0] * NCON
    rf = [0.0] * NCON
    k = 0
    for ll in range(nin):
        ii = 0
        kk = 0
        for kk in range(NT):
            ii = 0
            for i in range(6):
                ii += abs(IDD[kk][i] - idtin[ll][i])
            if ii == 0:
                break
        else:
            kk = NT
        if ii == 0 and k < NCON:
            rl[k] = ampin[ll] * math.cos(phin[ll] * D2R) / abs(TAMP[kk])
            aim[k] = ampin[ll] * math.sin(phin[ll] * D2R) / abs(TAMP[kk])
            fr, _ = tdfrph(time, IDD[kk])
            rf[k] = fr
            k += 1
    key = shell_sort_stable(rf, k)
    nlp = ndi = nsd = 0
    scr = [0.0] * NCON
    for i in range(k):
        if rf[i] < 0.5:
            nlp += 1
        if 0.5 < rf[i] < 1.5:
            ndi += 1
        if 1.5 < rf[i] < 2.5:
            nsd += 1
        scr[i] = rl[key[i]]
    for i in range(k):
        rl[i] = scr[i]
        scr[i] = aim[key[i]]
    for i in range(k):
        aim[i] = scr[i]
    zdr = [0.0] * NCON
    zdi = [0.0] * NCON
    if nlp != 0:
        cubic_spline(nlp, rf, rl, zdr, scr)
        cubic_spline(nlp, rf, aim, zdi, scr)
    dr = [0.0] * NCON
    di = [0.0] * NCON
    sdr = [0.0] * NCON
    sdi = [0.0] * NCON
    o1 = nlp
    o2 = nlp + ndi
    rf1, rl1, aim1 = rf[o1:], rl[o1:], aim[o1:]
    rf2, rl2, aim2 = rf[o2:], rl[o2:], aim[o2:]
    cubic_spline(ndi, rf1, rl1, dr, scr)
    cubic_spline(ndi, rf1, aim1, di, scr)
    cubic_spline(nsd, rf2, rl2, sdr, scr)
    cubic_spline(nsd, rf2, aim2, sdi, scr)
    nout = 0
    for i in range(NT):
        if IDD[i][0] == 0 and nlp == 0:
            continue
        f[nout], p[nout] = tdfrph(time, IDD[i])
        c = IDD[i][0]
        sf = f[nout]
        if c == 0:
            p[nout] += 180
            re = cubic_spline_eval(sf, nlp, rf, rl, zdr)
            am = cubic_spline_eval(sf, nlp, rf, aim, zdi)
        elif c == 1:
            p[nout] += 90
            re = cubic_spline_eval(sf, ndi, rf1, rl1, dr)
            am = cubic_spline_eval(sf, ndi, rf1, aim1, di)
        elif c == 2:
            re = cubic_spline_eval(sf, nsd, rf2, rl2, sdr)
            am = cubic_spline_eval(sf, nsd, rf2, aim2, sdi)
        else:
            trace(1, "admint: unexpected state c=%d\n" % c)
            continue
        amp[nout] = TAMP[i] * math.sqrt(re * re + am * am)
        p[nout] += math.atan2(am, re) * R2D
        if p[nout] > 180:
            p[nout] += -360
        nout += 1
    return nout


def recurs(x, xo, n, hc, nf, om, scr):
    """
    Sine and cosine recursion to fill a time series.

    :param x: work array
    :param list xo: time series, output
    :param int n: number of samples
    :param list hc: sine and cosine amplitudes
    :param int nf: number of frequencies
    :param list om: angular frequencies
    :param list scr: work array
    """
    for i in range(nf):
        scr[i * 3] = hc[i * 2]
        scr[i * 3 + 1] = hc[i * 2] * math.cos(om[i]) - hc[i * 2 + 1] * math.sin(om[i])
        scr[i * 3 + 2] = math.cos(om[i]) * 2
    for i in range(n):
        x[xo + i] = 0
        for j in range(nf):
            sc = scr[j * 3]
            x[xo + i] += sc
            scr[j * 3] = scr[j * 3 + 2] * sc - scr[j * 3 + 1]
            scr[j * 3 + 1] = sc


def hardisp(time, samp, irnt, tamp, tph):
    """
    Ocean loading displacements.

    :param gtime_t time: time
    :param float samp: sampling interval (s)
    :param int irnt: number of samples
    :param list tamp: amplitudes of the 11 main tides [3][11]
    :param list tph: phases of the 11 main tides [3][11] (deg)
    :return: (up, south, west displacements (m))
    :rtype: tuple
    """
    amp = [0.0] * NTIN
    phase = [0.0] * NTIN
    f = [0.0] * NT
    az, pz = [0.0] * NT, [0.0] * NT
    aw, pw = [0.0] * NT, [0.0] * NT
    as_, ps = [0.0] * NT, [0.0] * NT
    for i in range(NTIN):
        amp[i] = tamp[i][0]
        phase[i] = tph[i][0]
    admint(time, amp, IDT, phase, az, f, pz, NTIN)
    for i in range(NTIN):
        amp[i] = tamp[i][1]
        phase[i] = tph[i][1]
    admint(time, amp, IDT, phase, aw, f, pw, NTIN)
    for i in range(NTIN):
        amp[i] = tamp[i][2]
        phase[i] = tph[i][2]
    ntout = admint(time, amp, IDT, phase, as_, f, ps, NTIN)
    wf = [0.0] * NT
    for i in range(ntout):
        pz[i] = D2R * pz[i]
        ps[i] = D2R * ps[i]
        pw[i] = D2R * pw[i]
        f[i] = samp * PI * f[i] / 43200
        wf[i] = f[i]
    dz = [0.0] * irnt
    ds = [0.0] * irnt
    dw = [0.0] * irnt
    irli = 1
    j = 0
    while True:
        irhi = irli + NL - 1
        irhi = min(irhi, irnt)
        np_ = irhi - irli + 1
        hcz = [0.0] * (NT * 2)
        hcs = [0.0] * (NT * 2)
        hcw = [0.0] * (NT * 2)
        for i in range(NT):
            hcz[i * 2] = az[i] * math.cos(pz[i])
            hcz[i * 2 + 1] = -az[i] * math.sin(pz[i])
            hcs[i * 2] = as_[i] * math.cos(ps[i])
            hcs[i * 2 + 1] = -as_[i] * math.sin(ps[i])
            hcw[i * 2] = aw[i] * math.cos(pw[i])
            hcw[i * 2 + 1] = -aw[i] * math.sin(pw[i])
        scr = [0.0] * (NT * 3)
        recurs(dz, j * NL, np_, hcz, ntout, wf, scr)
        recurs(ds, j * NL, np_, hcs, ntout, wf, scr)
        recurs(dw, j * NL, np_, hcw, ntout, wf, scr)
        if irhi >= irnt:
            break
        irli = irhi + 1
        for i in range(NT):
            pz[i] = math.fmod(pz[i] + np_ * f[i], 2 * PI)
            ps[i] = math.fmod(ps[i] + np_ * f[i], 2 * PI)
            pw[i] = math.fmod(pw[i] + np_ * f[i], 2 * PI)
        j += 1
    return dz, ds, dw


def iers_secular_pole(tutc):
    """
    IERS secular pole.

    :param gtime_t tutc: time (UTC)
    :return: (xp, yp) (mas)
    :rtype: tuple
    """
    tgps = utc2gpst(tutc)
    y = timediff(tgps, epoch2time(_EP2000)) / 86400.0 / 365.25
    return 55.0 + 1.677 * y, 320.5 + 3.460 * y


def tide_pole(tutc, pos, erpv):
    """
    Displacement by the pole tide.

    :param gtime_t tutc: time (UTC)
    :param list pos: geodetic position {lat,lon,h} (rad,m)
    :param list erpv: earth rotation parameters {xp,yp,ut1_utc,lod} (rad,rad,s,s/d)
    :return: displacement {e,n,u} (m)
    :rtype: list
    """
    trace(3, "tide_pole: pos=%.3f %.3f\n" % (pos[0] * R2D, pos[1] * R2D))
    xp_bar, yp_bar = iers_secular_pole(tutc)
    m1 = erpv[0] / AS2R - xp_bar * 1e-3
    m2 = -erpv[1] / AS2R + yp_bar * 1e-3
    cosl = math.cos(pos[1])
    sinl = math.sin(pos[1])
    denu = [
        9e-3 * math.sin(pos[0]) * (m1 * sinl - m2 * cosl),
        -9e-3 * math.cos(2.0 * pos[0]) * (m1 * cosl + m2 * sinl),
        -33e-3 * math.sin(2.0 * pos[0]) * (m1 * cosl + m2 * sinl),
    ]
    trace(5, "tide_pole : denu=%.3f %.3f %.3f\n" % tuple(denu))
    return denu


def tidedisp(tutc, rr, opt, erp, odisp, dr):
    """
    Tidal displacement by earth tides, ocean loading and pole tide.

    :param gtime_t tutc: time (UTC)
    :param list rr: receiver position (ECEF) (m)
    :param int opt: sum of 1: solid earth tides, 2: ocean tide loading, 4: pole tide
    :param erp_t erp: earth rotation parameters
    :param list odisp: ocean loading parameters [2][11][3] (None: not used)
    :param list dr: displacement (ECEF) (m), output
    """
    trace(3, "tidedisp: tutc=%s\n" % time2str(tutc, 0))
    erpv = [0.0] * 5
    if erp:
        geterp(erp, utc2gpst(tutc), erpv)
    dr[0] = dr[1] = dr[2] = 0.0
    if norm(rr, 3) <= 0.0:
        return
    if opt & 1:
        rs = [0.0] * 3
        rm = [0.0] * 3
        sunmoonpos(tutc, erpv, rs, rm)
        drt = dehanttideinel(tutc, rr, rs, rm)
        for i in range(3):
            dr[i] += drt[i]
        trace(5, "tidedisp solid: dr=%.3f %.3f %.3f\n" % tuple(drt))
    pos = E = None
    if ((opt & 2) and odisp) or ((opt & 4) and erp):
        pos = ecef2pos(rr)
        E = xyz2enu(pos)
    if (opt & 2) and odisp:
        tut = timeadd(tutc, erpv[2])
        dz, ds, dw = hardisp(tut, 1, 1, odisp[0], odisp[1])
        denu = [-dw[0], -ds[0], dz[0]]
        drt = [0.0] * 3
        matmul("TN", 3, 1, 3, E, denu, drt)
        for i in range(3):
            dr[i] += drt[i]
        trace(5, "tidedisp otide: dr=%.3f %.3f %.3f\n" % tuple(drt))
    if (opt & 4) and erp:
        denu = tide_pole(tutc, pos, erpv)
        drt = [0.0] * 3
        matmul("TN", 3, 1, 3, E, denu, drt)
        for i in range(3):
            dr[i] += drt[i]
        trace(5, "tidedisp spole: dr=%.3f %.3f %.3f\n" % tuple(drt))
    trace(5, "tidedisp: dr=%.3f %.3f %.3f\n" % tuple(dr))
