#!/usr/bin/env python3
"""
make_stonehenge_rtcm.py  (v2, PPP-grade)

Generate a synthetic RTCM3 log for a static geodetic receiver at Stonehenge,
24 h at 30 s, using the REAL orbits and clocks of the day:

  * observations are computed from IGS/MGEX precise orbits (SP3) and
    30 s clocks (RINEX CLK), so they are consistent with what PPP services
    (e.g. NRCan CSRS-PPP) use;
  * the stream carries the REAL broadcast ephemerides of the day (RINEX 3/4
    BRDC file), each sent from its transmission time onwards.

Messages
  1006 station ARP + antenna height, 1033 antenna/receiver descriptor
  1074/1084/1094/1104/1114/1124/1134  MSM4 (GPS/GLO/GAL/SBAS/QZSS/BDS/NavIC)
  1019/1020/1042/1046  GPS / GLONASS / BeiDou / Galileo I/NAV ephemerides

Observation model, per satellite and signal f (the terms PPP models):
  P_f = rho_f + c(dtr - dts) + T + I_f + shapiro + noise + multipath
  L_f = rho_f + c(dtr - dts) + T - I_f + shapiro + lambda_f (N_f + windup)
  rho_f   light-time iterated range with Earth rotation during flight
          (Sagnac), from the satellite antenna phase centre (CoM + PCO_f in
          the nominal yaw-steering frame, + nadir PCV) to the receiver ARP
          displaced by solid Earth tides (+ receiver PCO/PCV if the antenna
          is in the ATX file; ADVNULLANTENNA has none)
  dts     precise clock - 2 r.v/c^2 (periodic relativistic term)
  T       Saastamoinen ZHD + slowly varying ZWD, Niell mapping functions
  I_f     Klobuchar (coefficients from the nav header) scaled by (f1/f)^2
  windup  carrier phase wind-up (RTKLIB model)
  No inter-signal code biases are simulated (ideal hardware).

SBAS and NavIC have no precise products; they use nominal orbits at their
published slots and carry no ephemeris messages (none were requested).

usage:
  python make_stonehenge_rtcm.py --nav BRDC.rnx[.gz] --sp3 ORB.SP3[.gz]
         --clk CLK.CLK[.gz] --atx igs20.atx --out OUTDIR
         [--start "2026-06-21 00:00:00"] [--hours 24]
"""

import argparse
import gzip
import math
import os
import random
from bisect import bisect_left
from datetime import datetime, timedelta

CLIGHT = 299792458.0
OMGE = 7.2921151467e-5
MU_GPS = 3.9860050e14
GME = 3.986004415e14
GMS = 1.327124e20
GMM = 4.902801e12
RE_WGS84 = 6378137.0
GPS_EPOCH = datetime(1980, 1, 6)
LEAPS = 18.0  # GPS-UTC (s); no leap second in 2026

FREQ = {
    "L1": 1575.42e6,
    "L2": 1227.60e6,
    "L5": 1176.45e6,
    "E5b": 1207.140e6,
    "B1I": 1561.098e6,
    "B3I": 1268.52e6,
}
GLO_F1, GLO_D1, GLO_F2, GLO_D2 = 1602.0e6, 0.5625e6, 1246.0e6, 0.4375e6

# ---------------------------------------------------------------- station
MARKER_LLH = (
    51.178882,
    -1.826215,
    149.5,
)  # deg, deg, m (ITRF2020 ellipsoidal, ground mark)
ANT_HEIGHT = 1.500  # m, marker -> ARP
ANT_TYPE = "ADVNULLANTENNA"  # null antenna: no PCO/PCV
ANT_SERIAL = "SYNTH-0001"
REC_TYPE = "SEPT POLARX5"
REC_VER = "5.5.0"
REC_SERIAL = "SYNTH-0001"
STAID = 0
ELMASK = 0.0
DT = 30.0
EPH_EVERY = 4
SEED = 20260621

START = None
T0 = 0.0


def set_start(dt):
    global START, T0
    START = dt
    T0 = (dt - GPS_EPOCH).total_seconds()


def gpst_sec(dt):
    return (dt - GPS_EPOCH).total_seconds()


def week_tow(rel, offset=0.0):
    a = T0 + rel + offset
    w = int(a // 604800)
    return w, a - w * 604800


def rel2dt(rel):
    return START + timedelta(seconds=rel)


def opentext(path):
    if path.endswith(".gz"):
        return gzip.open(path, "rt", errors="replace")
    return open(path, errors="replace")


# ---------------------------------------------------------------- vectors
def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return [
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    ]


def norm(a):
    return math.sqrt(dot(a, a))


def unit(a):
    n = norm(a)
    return [x / n for x in a]


def sub(a, b):
    return [a[0] - b[0], a[1] - b[1], a[2] - b[2]]


def add(a, b):
    return [a[0] + b[0], a[1] + b[1], a[2] + b[2]]


def scale(a, s):
    return [a[0] * s, a[1] * s, a[2] * s]


# ---------------------------------------------------------------- geodesy
def pos2ecef(lat, lon, h):
    f = 1 / 298.257223563
    e2 = f * (2 - f)
    sl, cl = math.sin(lat), math.cos(lat)
    N = RE_WGS84 / math.sqrt(1 - e2 * sl * sl)
    return [
        (N + h) * cl * math.cos(lon),
        (N + h) * cl * math.sin(lon),
        (N * (1 - e2) + h) * sl,
    ]


def enu_axes(lat, lon):
    sl, cl, so, co = math.sin(lat), math.cos(lat), math.sin(lon), math.cos(lon)
    return [-so, co, 0.0], [-sl * co, -sl * so, cl], [cl * co, cl * so, sl]


def azel(rr, llh, rs):
    E, N, U = enu_axes(llh[0], llh[1])
    d = sub(rs, rr)
    e, n, u = dot(E, d), dot(N, d), dot(U, d)
    return math.atan2(e, n) % (2 * math.pi), math.atan2(u, math.hypot(e, n))


# ---------------------------------------------------------------- sun / moon (low precision)
def jd_of(rel):
    t = rel2dt(rel) - timedelta(seconds=LEAPS)
    return 2440587.5 + (t - datetime(1970, 1, 1)).total_seconds() / 86400.0


def gmst_rad(jd):
    return (
        2 * math.pi * ((0.7790572732640 + 1.00273781191135448 * (jd - 2451545.0)) % 1.0)
    )


def sun_moon_ecef(rel):
    jd = jd_of(rel)
    n = jd - 2451545.0
    d = math.radians
    eps = d(23.439 - 0.0000004 * n)
    L = d((280.460 + 0.9856474 * n) % 360)
    g = d((357.528 + 0.9856003 * n) % 360)
    lam = L + d(1.915) * math.sin(g) + d(0.020) * math.sin(2 * g)
    R_ = (1.00014 - 0.01671 * math.cos(g) - 0.00014 * math.cos(2 * g)) * 149597870700.0
    sun = [
        R_ * math.cos(lam),
        R_ * math.cos(eps) * math.sin(lam),
        R_ * math.sin(eps) * math.sin(lam),
    ]
    Lm = d((218.316 + 13.176396 * n) % 360)
    Mm = d((134.963 + 13.064993 * n) % 360)
    F = d((93.272 + 13.229350 * n) % 360)
    D = d((297.850 + 12.190749 * n) % 360)
    Ms = d((357.529 + 0.985600 * n) % 360)
    lm = (
        Lm
        + d(6.289) * math.sin(Mm)
        + d(1.274) * math.sin(2 * D - Mm)
        + d(0.658) * math.sin(2 * D)
        + d(0.214) * math.sin(2 * Mm)
        - d(0.186) * math.sin(Ms)
        - d(0.114) * math.sin(2 * F)
    )
    bm = (
        d(5.128) * math.sin(F)
        + d(0.281) * math.sin(Mm + F)
        + d(0.278) * math.sin(Mm - F)
        + d(0.173) * math.sin(2 * D - F)
    )
    rm = (
        385001
        - 20905 * math.cos(Mm)
        - 3699 * math.cos(2 * D - Mm)
        - 2956 * math.cos(2 * D)
        - 570 * math.cos(2 * Mm)
    ) * 1e3
    xe = [
        rm * math.cos(bm) * math.cos(lm),
        rm * math.cos(bm) * math.sin(lm),
        rm * math.sin(bm),
    ]
    moon = [
        xe[0],
        xe[1] * math.cos(eps) - xe[2] * math.sin(eps),
        xe[1] * math.sin(eps) + xe[2] * math.cos(eps),
    ]
    th = gmst_rad(jd)
    c, s = math.cos(th), math.sin(th)

    def rot(v):
        return [c * v[0] + s * v[1], -s * v[0] + c * v[1], v[2]]

    return rot(sun), rot(moon), th


# ---------------------------------------------------------------- solid Earth tide (IERS step 1/2 simplified)
def tide_pl(eu, rp, GMp, pos):
    H3, L3 = 0.292, 0.015
    r = norm(rp)
    ep = scale(rp, 1 / r)
    K2 = GMp / GME * RE_WGS84**4 / r**3
    K3 = K2 * RE_WGS84 / r
    latp, lonp = math.asin(ep[2]), math.atan2(ep[1], ep[0])
    cosp, sinl, cosl = math.cos(latp), math.sin(pos[0]), math.cos(pos[0])
    p = (3.0 * sinl * sinl - 1.0) / 2.0
    H2, L2 = 0.6078 - 0.0006 * p, 0.0847 + 0.0002 * p
    a = dot(ep, eu)
    dp = K2 * 3.0 * L2 * a
    du = K2 * (H2 * (1.5 * a * a - 0.5) - 3.0 * L2 * a * a)
    dp += K3 * L3 * (7.5 * a * a - 1.5)
    du += K3 * (H3 * (2.5 * a * a * a - 1.5 * a) - L3 * (7.5 * a * a - 1.5) * a)
    du += (
        0.75
        * 0.0025
        * K2
        * math.sin(2 * latp)
        * math.sin(2 * pos[0])
        * math.sin(pos[1] - lonp)
    )
    du += 0.75 * 0.0022 * K2 * cosp * cosp * cosl * cosl * math.sin(2 * (pos[1] - lonp))
    return [dp * ep[i] + du * eu[i] for i in range(3)]


def tide_solid(rel, pos):
    rsun, rmoon, gmst = sun_moon_ecef(rel)
    _, _, eu = enu_axes(pos[0], pos[1])
    d1 = tide_pl(eu, rsun, GMS, pos)
    d2 = tide_pl(eu, rmoon, GMM, pos)
    du = -0.012 * math.sin(2 * pos[0]) * math.sin(gmst + pos[1])
    return [d1[i] + d2[i] + du * eu[i] for i in range(3)]


# ---------------------------------------------------------------- troposphere / ionosphere
def _interpc(coef, lat):
    i = int(lat / 15.0)
    if i < 1:
        return coef[0]
    if i > 4:
        return coef[4]
    return coef[i - 1] * (1.0 - lat / 15.0 + i) + coef[i] * (lat / 15.0 - i)


def _mapf(el, a, b, c):
    s = math.sin(el)
    return (1.0 + a / (1.0 + b / (1.0 + c))) / (s + (a / (s + b / (s + c))))


def nmf(doy, llh, el):
    coef = [
        [1.2769934e-3, 1.2683230e-3, 1.2465397e-3, 1.2196049e-3, 1.2045996e-3],
        [2.9153695e-3, 2.9152299e-3, 2.9288445e-3, 2.9022565e-3, 2.9024912e-3],
        [62.610505e-3, 62.837393e-3, 63.721774e-3, 63.824265e-3, 64.258455e-3],
        [0.0, 1.2709626e-5, 2.6523662e-5, 3.4000452e-5, 4.1202191e-5],
        [0.0, 2.1414979e-5, 3.0160779e-5, 7.2562722e-5, 11.723375e-5],
        [0.0, 9.0128400e-5, 4.3497037e-5, 84.795348e-5, 170.37206e-5],
        [5.8021897e-4, 5.6794847e-4, 5.8118019e-4, 5.9727542e-4, 6.1641693e-4],
        [1.4275268e-3, 1.5138625e-3, 1.4572752e-3, 1.5007428e-3, 1.7599082e-3],
        [4.3472961e-2, 4.6729510e-2, 4.3908931e-2, 4.4626982e-2, 5.4736038e-2],
    ]
    aht = [2.53e-5, 5.49e-3, 1.14e-3]
    lat = math.degrees(llh[0])
    y = (doy - 28.0) / 365.25 + (0.5 if lat < 0 else 0.0)
    cosy = math.cos(2 * math.pi * y)
    lat = abs(lat)
    ah = [_interpc(coef[i], lat) - _interpc(coef[i + 3], lat) * cosy for i in range(3)]
    aw = [_interpc(coef[i + 6], lat) for i in range(3)]
    dm = (1.0 / math.sin(el) - _mapf(el, *aht)) * llh[2] / 1e3
    return _mapf(el, *ah) + dm, _mapf(el, *aw)


def zhd_saas(llh):
    h = llh[2]
    pres = 1013.25 * (1.0 - 2.2557e-5 * h) ** 5.2568
    return 0.0022768 * pres / (1.0 - 0.00266 * math.cos(2 * llh[0]) - 0.00028 * h / 1e3)


def klobuchar(ion, t_tow, llh, az, el):
    psi = 0.0137 / (el / math.pi + 0.11) - 0.022
    phi = llh[0] / math.pi + psi * math.cos(az)
    phi = max(-0.416, min(0.416, phi))
    lam = llh[1] / math.pi + psi * math.sin(az) / math.cos(phi * math.pi)
    phi += 0.064 * math.cos((lam - 1.617) * math.pi)
    tt = (43200.0 * lam + t_tow) % 86400.0
    f = 1.0 + 16.0 * (0.53 - el / math.pi) ** 3
    amp = max(0.0, ion[0] + phi * (ion[1] + phi * (ion[2] + phi * ion[3])))
    per = max(72000.0, ion[4] + phi * (ion[5] + phi * (ion[6] + phi * ion[7])))
    x = 2 * math.pi * (tt - 50400.0) / per
    return (
        CLIGHT
        * f
        * (5e-9 + (amp * (1 + x * x * (x * x / 24 - 0.5)) if abs(x) < 1.57 else 0.0))
    )


# ---------------------------------------------------------------- RINEX nav (3.x / 4.x)
def ffloat(s):
    s = s.strip().replace("D", "E").replace("d", "E")
    try:
        return float(s) if s else 0.0
    except ValueError:
        return 0.0


def read_rinex_nav(path):
    """Returns (records, ion). record = dict(sys, prn, epoch, v, kind)."""
    lines = opentext(path).read().splitlines()
    ga = gb = None
    ver = float(lines[0][:9])
    i = 0
    while i < len(lines) and "END OF HEADER" not in lines[i]:
        l = lines[i]
        if "IONOSPHERIC CORR" in l and l[:4] == "GPSA":
            ga = [ffloat(l[5 + 12 * k : 17 + 12 * k]) for k in range(4)]
        if "IONOSPHERIC CORR" in l and l[:4] == "GPSB":
            gb = [ffloat(l[5 + 12 * k : 17 + 12 * k]) for k in range(4)]
        if "ION ALPHA" in l:
            ga = [ffloat(l[2 + 12 * k : 14 + 12 * k]) for k in range(4)]
        if "ION BETA" in l:
            gb = [ffloat(l[2 + 12 * k : 14 + 12 * k]) for k in range(4)]
        i += 1
    i += 1
    recs = []
    kind = ""
    while i < len(lines):
        ln = lines[i]
        if ln.startswith(">"):
            p = ln[1:].split()
            if p and p[0] == "EPH":
                kind = p[2] if len(p) > 2 else ""
            elif (
                p
                and p[0] == "ION"
                and len(p) > 2
                and p[1].startswith("G")
                and p[2] == "LNAV"
            ):
                vals = []
                j = i + 1
                while j < len(lines) and not lines[j].startswith(">"):
                    l2 = lines[j]
                    if j == i + 1:
                        vals += [
                            ffloat(l2[23 + 19 * k : 42 + 19 * k]) for k in range(3)
                        ]
                    else:
                        vals += [ffloat(l2[4 + 19 * k : 23 + 19 * k]) for k in range(4)]
                    j += 1
                if len(vals) >= 8:
                    ga, gb = vals[0:4], vals[4:8]
                i = j
                continue
            else:
                kind = "SKIP"
            i += 1
            continue
        if not ln.strip() or ln[0] not in "GRECJSI":
            i += 1
            continue
        block = [ln]
        j = i + 1
        while j < len(lines) and lines[j].startswith("    "):
            block.append(lines[j])
            j += 1
        i = j
        if kind == "SKIP" or (
            ver >= 4 and kind not in ("LNAV", "INAV", "D1", "D2", "FDMA")
        ):
            continue
        try:
            prn = int(ln[1:3])
            ep = datetime(
                int(ln[4:8]),
                int(ln[9:11]),
                int(ln[12:14]),
                int(ln[15:17]),
                int(ln[18:20]),
                int(float(ln[21:23])),
            )
        except ValueError:
            continue
        v = [ffloat(ln[23 + 19 * k : 42 + 19 * k]) for k in range(3)]
        for b in block[1:]:
            v += [ffloat(b[4 + 19 * k : 23 + 19 * k]) for k in range(4)]
        recs.append(dict(sys=ln[0], prn=prn, epoch=ep, v=v, kind=kind))
    return recs, (ga + gb if ga and gb else None)


# ---------------------------------------------------------------- SP3 / CLK / ATX
def read_sp3(path):
    data = {}
    t = None
    for ln in opentext(path):
        if ln.startswith("*  "):
            p = ln[3:].split()
            ep = datetime(
                int(p[0]), int(p[1]), int(p[2]), int(p[3]), int(p[4])
            ) + timedelta(seconds=float(p[5]))
            t = gpst_sec(ep) - T0
        elif ln.startswith("P") and t is not None:
            sid = ln[1:4]
            try:
                x, y, z = float(ln[4:18]), float(ln[18:32]), float(ln[32:46])
            except ValueError:
                continue
            if abs(x) < 1e-6 and abs(y) < 1e-6 and abs(z) < 1e-6:
                continue
            key = (sid[0] if sid[0] != " " else "G", int(sid[1:]))
            data.setdefault(key, []).append((t, x * 1e3, y * 1e3, z * 1e3))
    for k in data:
        data[k].sort()
    return data


def read_clk(path):
    data = {}
    hdr = True
    for ln in opentext(path):
        if hdr:
            if "END OF HEADER" in ln:
                hdr = False
            continue
        if not ln.startswith("AS "):
            continue
        p = ln[3:].split()
        try:
            name = p[0]
            yr, mo, dy, hh, mi = (int(x) for x in p[1:6])
            sec = float(p[6])
            bias = float(p[8])
            key = (name[0], int(name[1:]))
        except (ValueError, IndexError):
            continue
        t = gpst_sec(datetime(yr, mo, dy, hh, mi) + timedelta(seconds=sec)) - T0
        data.setdefault(key, []).append((t, bias))
    for k in data:
        data[k].sort()
    return data


def read_atx(path, when):
    """sat_pcv[(sys,prn)] / rec_pcv[type20] = {freq: (off[3] m, zen0, dzen, var[] m)}.
    Satellite offsets are body-frame X,Y,Z; receiver offsets N,E,U."""
    sats, recs = {}, {}
    cur = None
    with opentext(path) as f:
        for ln in f:
            lab = ln[60:].strip()
            if lab == "START OF ANTENNA":
                cur = dict(
                    type="",
                    serial="",
                    freqs={},
                    vfrom=None,
                    vuntil=None,
                    zen=(0.0, 90.0, 5.0),
                    f=None,
                )
            elif cur is None:
                continue
            elif lab == "TYPE / SERIAL NO":
                cur["type"] = ln[0:20]
                cur["serial"] = ln[20:40].strip()
            elif lab == "ZEN1 / ZEN2 / DZEN":
                cur["zen"] = tuple(float(x) for x in ln[2:20].split())
            elif lab in ("VALID FROM", "VALID UNTIL"):
                p = ln[:43].split()
                d = datetime(int(p[0]), int(p[1]), int(p[2]), int(p[3]), int(p[4]))
                cur["vfrom" if lab == "VALID FROM" else "vuntil"] = d
            elif lab == "START OF FREQUENCY":
                cur["f"] = ln[3:6]
                cur["freqs"][cur["f"]] = [None, []]
            elif lab == "NORTH / EAST / UP" and cur["f"]:
                cur["freqs"][cur["f"]][0] = [float(x) * 1e-3 for x in ln[:30].split()]
            elif ln.startswith("   NOAZI") and cur["f"]:
                cur["freqs"][cur["f"]][1] = [float(x) * 1e-3 for x in ln[8:].split()]
            elif lab == "END OF ANTENNA":
                z0, _, dz = cur["zen"]
                fr = {
                    k: (v[0], z0, dz, v[1])
                    for k, v in cur["freqs"].items()
                    if v[0] is not None
                }
                ser = cur["serial"]
                if len(ser) == 3 and ser[0] in "GRECJSI" and ser[1:].isdigit():
                    if (cur["vfrom"] is None or cur["vfrom"] <= when) and (
                        cur["vuntil"] is None or when <= cur["vuntil"]
                    ):
                        sats[(ser[0], int(ser[1:]))] = fr
                else:
                    recs.setdefault(cur["type"], fr)
                cur = None
    return sats, recs


def interp_var(z0, dz, var, ang):
    if not var:
        return 0.0
    a = (ang - z0) / dz
    i = int(math.floor(a))
    if i < 0:
        return var[0]
    if i >= len(var) - 1:
        return var[-1]
    return var[i] * (1 - (a - i)) + var[i + 1] * (a - i)


# ---------------------------------------------------------------- precise ephemeris
class Precise:
    NMAX = 10

    def __init__(self, sp3, clk):
        self.sp3, self.clk = sp3, clk
        self.sp3t = {k: [r[0] for r in v] for k, v in sp3.items()}
        self.clkt = {k: [r[0] for r in v] for k, v in clk.items()}

    def has(self, key):
        return key in self.sp3 and key in self.clk and len(self.sp3[key]) > self.NMAX

    def pos(self, key, t):
        ts, recs = self.sp3t[key], self.sp3[key]
        n = len(ts)
        if t < ts[0] - 900 or t > ts[-1] + 900:
            return None
        i = bisect_left(ts, t)
        j0 = max(0, min(n - self.NMAX, i - self.NMAX // 2))
        pts = recs[j0 : j0 + self.NMAX]
        if pts[-1][0] - pts[0][0] > (self.NMAX + 2) * 900:  # data gap
            return None
        tt = [p[0] - t for p in pts]
        xs, ys, zs = [], [], []
        for p, dtk in zip(pts, tt):  # rotate samples for earth rotation (as RTKLIB)
            s, c = math.sin(OMGE * dtk), math.cos(OMGE * dtk)
            xs.append(c * p[1] - s * p[2])
            ys.append(s * p[1] + c * p[2])
            zs.append(p[3])
        out = [0.0, 0.0, 0.0]
        m = len(pts)
        for k in range(m):
            w = 1.0
            for q in range(m):
                if q != k:
                    w *= (0.0 - tt[q]) / (tt[k] - tt[q])
            out[0] += w * xs[k]
            out[1] += w * ys[k]
            out[2] += w * zs[k]
        return out

    def clock(self, key, t):
        ts, recs = self.clkt[key], self.clk[key]
        if len(ts) < 2:
            return None
        i = min(max(bisect_left(ts, t), 1), len(ts) - 1)
        t1, c1 = recs[i - 1]
        t2, c2 = recs[i]
        if t2 - t1 > 300 or t < t1 - 300 or t > t2 + 300:
            return None
        return c1 + (c2 - c1) * (t - t1) / (t2 - t1)


class BroadcastTruth:
    """Orbit/clock from the broadcast ephemeris current at time t (used for
    systems without precise products). Clock excludes the periodic
    relativistic term, like precise clocks."""

    MU = {
        "G": 3.9860050e14,
        "J": 3.9860050e14,
        "E": 3.986004418e14,
        "C": 3.986004418e14,
    }
    WE = {
        "G": 7.2921151467e-5,
        "J": 7.2921151467e-5,
        "E": 7.2921151467e-5,
        "C": 7.292115e-5,
    }

    def __init__(self, bc):
        self.bc = bc

    def rec(self, key, t):
        return current_eph(self.bc[key], t)

    def pos(self, key, t):
        r = self.rec(key, t)
        if r is None:
            return None
        s, v = key[0], r["v"]
        if s == "R":
            x = [
                v[3] * 1e3,
                v[7] * 1e3,
                v[11] * 1e3,
                v[4] * 1e3,
                v[8] * 1e3,
                v[12] * 1e3,
            ]
            acc = (v[5] * 1e3, v[9] * 1e3, v[13] * 1e3)
            return glo_prop(x, t - r["toe"], 60.0, acc)[:3]
        mu, we = self.MU[s], self.WE[s]
        tk = t - r["toe"]
        A, e = v[10] ** 2, v[8]
        M = v[6] + (math.sqrt(mu / A**3) + v[5]) * tk
        E = M
        for _ in range(30):
            Ek = E
            E -= (E - e * math.sin(E) - M) / (1.0 - e * math.cos(E))
            if abs(E - Ek) < 1e-14:
                break
        u = math.atan2(math.sqrt(1 - e * e) * math.sin(E), math.cos(E) - e) + v[17]
        rr = A * (1 - e * math.cos(E))
        i = v[15] + v[19] * tk
        s2, c2 = math.sin(2 * u), math.cos(2 * u)
        u += v[9] * s2 + v[7] * c2
        rr += v[4] * s2 + v[16] * c2
        i += v[14] * s2 + v[12] * c2
        x, y = rr * math.cos(u), rr * math.sin(u)
        ci = math.cos(i)
        toes = v[11]
        if s == "C" and (key[1] <= 5 or key[1] >= 59):
            O = v[13] + v[18] * tk - we * toes
            xg, yg, zg = (
                x * math.cos(O) - y * ci * math.sin(O),
                x * math.sin(O) + y * ci * math.cos(O),
                y * math.sin(i),
            )
            so, co = math.sin(we * tk), math.cos(we * tk)
            c5, s5 = math.cos(math.radians(-5)), math.sin(math.radians(-5))
            return [
                xg * co + yg * so * c5 + zg * so * s5,
                -xg * so + yg * co * c5 + zg * co * s5,
                -yg * s5 + zg * c5,
            ]
        O = v[13] + (v[18] - we) * tk - we * toes
        return [
            x * math.cos(O) - y * ci * math.sin(O),
            x * math.sin(O) + y * ci * math.cos(O),
            y * math.sin(i),
        ]

    def clock(self, key, t):
        r = self.rec(key, t)
        if r is None:
            return None
        v = r["v"]
        if key[0] == "R":
            return v[0] + v[1] * (t - r["toe"])  # -TauN + GammaN (t - tb)
        toc = gpst_sec(r["epoch"]) + (14.0 if key[0] == "C" else 0.0) - T0
        tc = t - toc
        return v[0] + v[1] * tc + v[2] * tc * tc


MU_GLO, J2_GLO, RE_GLO, OMGE_GLO = 3.9860044e14, 1.0826257e-3, 6378136.0, 7.292115e-5


def glo_deq(x, acc):
    r2 = x[0] ** 2 + x[1] ** 2 + x[2] ** 2
    r3 = r2 * math.sqrt(r2)
    a = 1.5 * J2_GLO * MU_GLO * RE_GLO**2 / r2 / r3
    b = 5.0 * x[2] ** 2 / r2
    c = -MU_GLO / r3 - a * (1.0 - b)
    w2 = OMGE_GLO**2
    return [
        x[3],
        x[4],
        x[5],
        (c + w2) * x[0] + 2.0 * OMGE_GLO * x[4] + acc[0],
        (c + w2) * x[1] - 2.0 * OMGE_GLO * x[3] + acc[1],
        (c - 2.0 * a) * x[2] + acc[2],
    ]


def glo_prop(x, dt, step, acc):
    """RK4 integration as in RTKLIB geph2pos."""
    x = list(x)
    tt = -step if dt < 0 else step
    while abs(dt) > 1e-9:
        if abs(dt) < step:
            tt = dt
        k1 = glo_deq(x, acc)
        w = [x[i] + k1[i] * tt / 2 for i in range(6)]
        k2 = glo_deq(w, acc)
        w = [x[i] + k2[i] * tt / 2 for i in range(6)]
        k3 = glo_deq(w, acc)
        w = [x[i] + k3[i] * tt for i in range(6)]
        k4 = glo_deq(w, acc)
        x = [x[i] + (k1[i] + 2 * k2[i] + 2 * k3[i] + k4[i]) * tt / 6 for i in range(6)]
        dt -= tt
    return x


# ---------------------------------------------------------------- nominal GEO/IGSO (SBAS, NavIC)
class NominalOrbit:
    def __init__(self, lon, inc, e, omg, tnode, f0):
        self.A = (MU_GPS / OMGE**2) ** (1 / 3)
        self.e, self.i0, self.omg = e, math.radians(inc), math.radians(omg)
        nu = -self.omg
        E = 2 * math.atan(math.sqrt((1 - e) / (1 + e)) * math.tan(nu / 2))
        self.M0 = E - e * math.sin(E)
        self.toe, self.OmE, self.f0 = tnode, math.radians(lon), f0

    def pos(self, t):
        tk = t - self.toe
        M = self.M0 + math.sqrt(MU_GPS / self.A**3) * tk
        E = M
        for _ in range(20):
            E -= (E - self.e * math.sin(E) - M) / (1 - self.e * math.cos(E))
        u = (
            math.atan2(math.sqrt(1 - self.e**2) * math.sin(E), math.cos(E) - self.e)
            + self.omg
        )
        r = self.A * (1 - self.e * math.cos(E))
        O = self.OmE - OMGE * tk
        x, y = r * math.cos(u), r * math.sin(u)
        ci = math.cos(self.i0)
        return [
            x * math.cos(O) - y * ci * math.sin(O),
            x * math.sin(O) + y * ci * math.cos(O),
            y * math.sin(self.i0),
        ]


# ---------------------------------------------------------------- bit writer / framing
class Bits:
    def __init__(self):
        self.v, self.n = 0, 0

    def u(self, n, val):
        val = int(val)
        if val < 0 or val >= (1 << n):
            raise ValueError(f"unsigned field overflow {val} in {n} bits")
        self.v = (self.v << n) | val
        self.n += n

    def s(self, n, val):
        val = int(val)
        if val < -(1 << (n - 1)) or val >= (1 << (n - 1)):
            raise ValueError(f"signed field overflow {val} in {n} bits")
        self.u(n, val & ((1 << n) - 1))

    def g(self, n, val):
        val = int(val)
        if abs(val) >= (1 << (n - 1)):
            raise ValueError("sign-magnitude overflow")
        self.u(1, 1 if val < 0 else 0)
        self.u(n - 1, abs(val))

    def payload(self):
        pad = (-self.n) % 8
        return (self.v << pad).to_bytes((self.n + pad) // 8, "big")


def crc24q(data):
    crc = 0
    for b in data:
        crc ^= b << 16
        for _ in range(8):
            crc <<= 1
            if crc & 0x1000000:
                crc ^= 0x1864CFB
    return crc & 0xFFFFFF


def frame(payload):
    if len(payload) > 1023:
        raise ValueError("RTCM payload too long")
    msg = bytes([0xD3, (len(payload) >> 8) & 0x03, len(payload) & 0xFF]) + payload
    return msg + crc24q(msg).to_bytes(3, "big")


def R(x):
    return int(math.floor(x + 0.5))


def P2(n):
    return 2.0**n


SC2RAD = 3.1415926535898


def sc(x, n):
    return R(x / P2(n) / SC2RAD)


# ---------------------------------------------------------------- station messages
def enc_1006(arp, hgt):
    b = Bits()
    b.u(12, 1006)
    b.u(12, STAID)
    b.u(6, 0)
    b.u(1, 1)
    b.u(1, 1)
    b.u(1, 1)
    b.u(1, 0)
    b.s(38, R(arp[0] / 1e-4))
    b.u(1, 1)
    b.u(1, 0)
    b.s(38, R(arp[1] / 1e-4))
    b.u(2, 0)
    b.s(38, R(arp[2] / 1e-4))
    b.u(16, R(hgt / 1e-4))
    return frame(b.payload())


def enc_1033():
    b = Bits()
    b.u(12, 1033)
    b.u(12, STAID)
    for s, setup in (
        (ANT_TYPE, True),
        (ANT_SERIAL, False),
        (REC_TYPE, False),
        (REC_VER, False),
        (REC_SERIAL, False),
    ):
        b.u(8, len(s))
        for ch in s:
            b.u(8, ord(ch))
        if setup:
            b.u(8, 0)
    return frame(b.payload())


# ---------------------------------------------------------------- ephemeris encoders (from RINEX records)
URA_EPH = [
    2.4,
    3.4,
    4.85,
    6.85,
    9.65,
    13.65,
    24.0,
    48.0,
    96.0,
    192.0,
    384.0,
    768.0,
    1536.0,
    3072.0,
    6144.0,
]


def ura_index(v):
    for i, u in enumerate(URA_EPH):
        if u >= v:
            return i
    return 15


def sisa_index(v):
    if v < 0 or v > 6:
        return 255
    if v <= 0.5:
        return R(v / 0.01)
    if v <= 1.0:
        return R((v - 0.5) / 0.02) + 50
    if v <= 2.0:
        return R((v - 1.0) / 0.04) + 75
    return R((v - 2.0) / 0.16) + 100


def enc_1019(r):
    v = r["v"]
    toc = gpst_sec(r["epoch"]) % 604800
    b = Bits()
    b.u(12, 1019)
    b.u(6, r["prn"])
    b.u(10, int(v[21]) % 1024)
    b.u(4, ura_index(v[23]))
    b.u(2, int(v[20]) & 3)
    b.s(14, sc(v[19], -43))
    b.u(8, int(v[3]) & 0xFF)
    b.u(16, R(toc / 16))
    b.s(8, R(v[2] / P2(-55)))
    b.s(16, R(v[1] / P2(-43)))
    b.s(22, R(v[0] / P2(-31)))
    b.u(10, int(v[26]) & 0x3FF)
    b.s(16, R(v[4] / P2(-5)))
    b.s(16, sc(v[5], -43))
    b.s(32, sc(v[6], -31))
    b.s(16, R(v[7] / P2(-29)))
    b.u(32, R(v[8] / P2(-33)))
    b.s(16, R(v[9] / P2(-29)))
    b.u(32, R(v[10] / P2(-19)))
    b.u(16, R(v[11] / 16))
    b.s(16, R(v[12] / P2(-29)))
    b.s(32, sc(v[13], -31))
    b.s(16, R(v[14] / P2(-29)))
    b.s(32, sc(v[15], -31))
    b.s(16, R(v[16] / P2(-5)))
    b.s(32, sc(v[17], -31))
    b.s(24, sc(v[18], -43))
    b.s(8, R(v[25] / P2(-31)))
    b.u(6, int(v[24]) & 0x3F)
    b.u(1, int(v[22]) & 1)
    b.u(1, 1 if len(v) > 28 and v[28] > 4 else 0)
    return frame(b.payload())


def enc_1046(r):
    v = r["v"]
    toc = gpst_sec(r["epoch"]) % 604800
    svh = int(v[24])
    b = Bits()
    b.u(12, 1046)
    b.u(6, r["prn"])
    b.u(12, (int(v[21]) - 1024) % 4096)
    b.u(10, int(v[3]) & 0x3FF)
    b.u(8, sisa_index(v[23]))
    b.s(14, sc(v[19], -43))
    b.u(14, R(toc / 60))
    b.s(6, R(v[2] / P2(-59)))
    b.s(21, R(v[1] / P2(-46)))
    b.s(31, R(v[0] / P2(-34)))
    b.s(16, R(v[4] / P2(-5)))
    b.s(16, sc(v[5], -43))
    b.s(32, sc(v[6], -31))
    b.s(16, R(v[7] / P2(-29)))
    b.u(32, R(v[8] / P2(-33)))
    b.s(16, R(v[9] / P2(-29)))
    b.u(32, R(v[10] / P2(-19)))
    b.u(14, R(v[11] / 60))
    b.s(16, R(v[12] / P2(-29)))
    b.s(32, sc(v[13], -31))
    b.s(16, R(v[14] / P2(-29)))
    b.s(32, sc(v[15], -31))
    b.s(16, R(v[16] / P2(-5)))
    b.s(32, sc(v[17], -31))
    b.s(24, sc(v[18], -43))
    b.s(10, R(v[25] / P2(-32)))
    b.s(10, R(v[26] / P2(-32)))
    b.u(2, (svh >> 7) & 3)
    b.u(1, (svh >> 6) & 1)
    b.u(2, (svh >> 1) & 3)
    b.u(1, svh & 1)
    return frame(b.payload())


def enc_1042(r):
    v = r["v"]
    toc = gpst_sec(r["epoch"]) % 604800  # RINEX BDS epoch is BDT
    b = Bits()
    b.u(12, 1042)
    b.u(6, r["prn"])
    b.u(13, int(v[21]) % 8192)
    b.u(4, ura_index(v[23]))
    b.s(14, sc(v[19], -43))
    b.u(5, int(v[3]) & 0x1F)
    b.u(17, R(toc / 8))
    b.s(11, R(v[2] / P2(-66)))
    b.s(22, R(v[1] / P2(-50)))
    b.s(24, R(v[0] / P2(-33)))
    b.u(5, int(v[28]) & 0x1F if len(v) > 28 else 0)
    b.s(18, R(v[4] / P2(-6)))
    b.s(16, sc(v[5], -43))
    b.s(32, sc(v[6], -31))
    b.s(18, R(v[7] / P2(-31)))
    b.u(32, R(v[8] / P2(-33)))
    b.s(18, R(v[9] / P2(-31)))
    b.u(32, R(v[10] / P2(-19)))
    b.u(17, R(v[11] / 8))
    b.s(18, R(v[12] / P2(-31)))
    b.s(32, sc(v[13], -31))
    b.s(18, R(v[14] / P2(-31)))
    b.s(32, sc(v[15], -31))
    b.s(18, R(v[16] / P2(-6)))
    b.s(32, sc(v[17], -31))
    b.s(24, sc(v[18], -43))
    b.s(10, R(v[25] / 1e-10))
    b.s(10, R(v[26] / 1e-10))
    b.u(1, int(v[24]) & 1)
    return frame(b.payload())


def enc_1020(r):
    v = r["v"]
    toe_utc = r["epoch"]  # RINEX GLONASS epoch is UTC
    toe = toe_utc + timedelta(hours=3)
    tb = R((toe.hour * 3600 + toe.minute * 60 + toe.second) / 900.0)
    tof_utc = toe_utc - timedelta(minutes=15)
    tk = v[2] % 86400.0
    cand = datetime(toe_utc.year, toe_utc.month, toe_utc.day) + timedelta(seconds=tk)
    for dd in (-1, 0, 1):
        c = cand + timedelta(days=dd)
        if abs((c - toe_utc).total_seconds()) <= 3600:
            tof_utc = c
    tof = tof_utc + timedelta(hours=3)
    y4 = (tof.year // 4) * 4
    NT = (tof.date() - datetime(y4, 1, 1).date()).days + 1
    pos = [R(v[k] / P2(-11)) for k in (3, 7, 11)]
    vel = [R(v[k] / P2(-20)) for k in (4, 8, 12)]
    acc = [R(v[k] / P2(-30)) for k in (5, 9, 13)]
    b = Bits()
    b.u(12, 1020)
    b.u(6, r["prn"])
    b.u(5, int(v[10]) + 7)
    b.u(1, 0)
    b.u(1, 0)
    b.u(2, 1)
    b.u(5, tof.hour)
    b.u(6, tof.minute)
    b.u(1, 1 if tof.second >= 30 else 0)
    b.u(1, int(v[6]) & 1)
    b.u(1, (tb // 2) & 1)
    b.u(7, tb)
    for j in range(3):
        b.g(24, vel[j])
        b.g(27, pos[j])
        b.g(5, acc[j])
    b.u(1, 0)
    b.g(11, R(v[1] / P2(-40)))
    b.u(2, 3)
    b.u(1, 0)
    b.g(22, R(-v[0] / P2(-30)))
    b.g(5, 0)
    b.u(5, max(0, min(31, int(v[14]))))
    b.u(1, 0)
    b.u(4, 2)
    b.u(11, NT)
    b.u(2, 1)
    b.u(1, 0)
    b.u(11, 0)
    b.u(32, 0)
    b.u(5, 0)
    b.u(22, 0)
    b.u(1, 0)
    b.u(7, 0)
    return frame(b.payload())


ENC = {
    "G": (enc_1019, 1019),
    "R": (enc_1020, 1020),
    "E": (enc_1046, 1046),
    "C": (enc_1042, 1042),
}


# ---------------------------------------------------------------- broadcast scheduling
def prepare_broadcast(recs):
    """Per satellite, records with rel 'toe' and 'tx' (first transmission), sorted by tx."""
    out = {}
    for r in recs:
        s, v = r["sys"], r["v"]
        if s in "GEJ":
            if len(v) < 28:
                continue
            if s == "E" and not (int(v[20]) & 5):  # I/NAV only
                continue
            week = int(v[21])
            r["toe"] = week * 604800 + v[11] - T0
            tx = week * 604800 + v[27] - T0
        elif s == "C":
            if len(v) < 28:
                continue
            week = int(v[21]) + 1356
            r["toe"] = week * 604800 + v[11] + 14.0 - T0
            tx = week * 604800 + v[27] + 14.0 - T0
        elif s == "R":
            r["toe"] = gpst_sec(r["epoch"]) + LEAPS - T0
            tx = r["toe"] - 900.0
        else:
            continue
        while tx - r["toe"] > 302400:
            tx -= 604800
        while r["toe"] - tx > 302400:
            tx += 604800
        if not (r["toe"] - 4 * 3600 <= tx <= r["toe"] + 2 * 3600):
            tx = r["toe"] - (900.0 if s == "R" else 3600.0 if s in "GC" else 600.0)
        r["tx"] = tx
        out.setdefault((s, r["prn"]), []).append(r)
    for k in out:
        best = {}
        for r in out[k]:
            key = round(r["toe"])
            if key not in best or r["tx"] < best[key]["tx"]:
                best[key] = r
        out[k] = sorted(best.values(), key=lambda r: (r["tx"], r["toe"]))
    return out


def current_eph(lst, t):
    cur = None
    for r in lst:
        if r["tx"] <= t:
            cur = r
        else:
            break
    if cur is None and lst and lst[0]["toe"] - t < 7200:
        cur = lst[0]
    if cur is not None and abs(cur["toe"] - t) > 4 * 3600:
        return None
    return cur


# ---------------------------------------------------------------- MSM4
def to_msm_lock(lock):
    lim = 0.032
    for k in range(15):
        if lock < lim:
            return k
        lim *= 2
    return 15


MSM_TYPE = {"G": 1074, "R": 1084, "E": 1094, "S": 1104, "J": 1114, "C": 1124, "I": 1134}
RANGE_MS = CLIGHT * 0.001


def msm_epoch(sysc, rel):
    if sysc == "R":
        t = rel2dt(rel) - timedelta(seconds=LEAPS) + timedelta(hours=3)
        dow = (t.weekday() + 1) % 7
        tod = t.hour * 3600 + t.minute * 60 + t.second + t.microsecond * 1e-6
        return (dow << 27) + R(tod * 1000)
    return R(week_tow(rel, -14.0 if sysc == "C" else 0.0)[1] * 1000)


def enc_msm4(sysc, rel, sats, multi):
    sigs = sorted({s for _, d in sats for s in d})
    b = Bits()
    b.u(12, MSM_TYPE[sysc])
    b.u(12, STAID)
    b.u(30, msm_epoch(sysc, rel))
    b.u(1, 1 if multi else 0)
    b.u(3, 0)
    b.u(7, 0)
    b.u(2, 0)
    b.u(2, 0)
    b.u(1, 0)
    b.u(3, 0)
    satids = [s for s, _ in sats]
    for i in range(1, 65):
        b.u(1, 1 if i in satids else 0)
    for i in range(1, 33):
        b.u(1, 1 if i in sigs else 0)
    cells = []
    for sid, d in sats:
        for s in sigs:
            b.u(1, 1 if s in d else 0)
            if s in d:
                cells.append((sid, d[s]))
    rr = {}
    for sid, d in sats:
        P = d[sigs[0]][0] if sigs[0] in d else next(iter(d.values()))[0]
        rr[sid] = R(P / RANGE_MS / P2(-10)) * RANGE_MS * P2(-10)
    for sid in satids:
        b.u(8, R(rr[sid] / RANGE_MS / P2(-10)) >> 10)
    for sid in satids:
        b.u(10, R(rr[sid] / RANGE_MS / P2(-10)) & 0x3FF)
    for sid, c in cells:
        b.s(15, R((c[0] - rr[sid]) / RANGE_MS / P2(-24)))
    for sid, c in cells:
        b.s(22, R((c[1] - rr[sid]) / RANGE_MS / P2(-29)))
    for sid, c in cells:
        b.u(4, to_msm_lock(c[2]))
    for sid, c in cells:
        b.u(1, 0)
    for sid, c in cells:
        b.u(6, max(0, min(63, R(c[3]))))
    return frame(b.payload())


# ---------------------------------------------------------------- signals
def gps_signals(prn):
    iir = {2, 13, 16, 19, 20, 21, 22}  # approximate 2026 block types
    iirm = {5, 7, 12, 15, 17, 29, 31}
    sig = {2: ("L1", "G01"), 10: ("L2", "G02")}
    if prn not in iir:
        sig[16] = ("L2", "G02")
    if prn not in iir and prn not in iirm:
        sig[23] = ("L5", "G05")
    return sig


def signal_plan(sysc, prn, frq=0):
    """{MSM signal id: (freq Hz, ATX frequency code, CNR offset dB)}"""
    if sysc == "G":
        return {
            sid: (FREQ[b], code, {2: 0, 10: -5, 16: -2, 23: 2}[sid])
            for sid, (b, code) in gps_signals(prn).items()
        }
    if sysc == "R":
        return {
            2: (GLO_F1 + frq * GLO_D1, "R01", -1),
            8: (GLO_F2 + frq * GLO_D2, "R02", -3),
        }
    if sysc == "E":
        return {
            2: (FREQ["L1"], "E01", 0),
            15: (FREQ["E5b"], "E07", 2),
            23: (FREQ["L5"], "E05", 3),
        }
    if sysc == "C":
        out = {2: (FREQ["B1I"], "C02", 0), 8: (FREQ["B3I"], "C06", 2)}
        if 19 <= prn <= 58:
            out[23] = (FREQ["L5"], "C05", 3)
        return out
    if sysc == "J":
        return {
            2: (FREQ["L1"], "J01", 0),
            16: (FREQ["L2"], "J02", -2),
            23: (FREQ["L5"], "J05", 2),
        }
    if sysc == "S":
        return {2: (FREQ["L1"], "S01", -2), 22: (FREQ["L5"], "S05", 0)}
    if sysc == "I":
        return {22: (FREQ["L5"], "I05", -6)}
    return {}


FALLBACK = {
    "R01": "G01",
    "R02": "G02",
    "E01": "G01",
    "E05": "G05",
    "E07": "E05",
    "C02": "C01",
    "C06": "C07",
    "C05": "C07",
    "J01": "G01",
    "J02": "G02",
    "J05": "G05",
}


def pick_freq(table, code):
    if not table:
        return None
    for c in (code, FALLBACK.get(code), code[0] + "01", code[0] + "02", "G01"):
        if c and c in table:
            return table[c]
    return next(iter(table.values()))


# ---------------------------------------------------------------- phase wind-up (RTKLIB model)
def windup(rr, rs, exs, eys, E, N, prev):
    ek = unit(sub(rr, rs))
    exr, eyr = N, scale(E, -1.0)
    eks = cross(ek, eys)
    ekr = cross(ek, eyr)
    ds = [exs[i] - ek[i] * dot(ek, exs) - eks[i] for i in range(3)]
    dr = [exr[i] - ek[i] * dot(ek, exr) + ekr[i] for i in range(3)]
    cosp = max(-1.0, min(1.0, dot(ds, dr) / norm(ds) / norm(dr)))
    ph = math.acos(cosp) / 2 / math.pi
    if dot(ek, cross(ds, dr)) < 0:
        ph = -ph
    return ph + math.floor(prev - ph + 0.5)


# ---------------------------------------------------------------- main simulation
def simulate(args):
    rng = random.Random(SEED)  # nosec B311
    recs, ion = read_rinex_nav(args.nav)
    if ion is None:
        ion = [
            0.1211e-7,
            0.1490e-7,
            -0.5960e-7,
            -0.1192e-6,
            0.1167e6,
            0.1638e6,
            -0.1311e6,
            -0.4588e6,
        ]
    bc = prepare_broadcast(recs)
    glo_fcn = {r["prn"]: int(r["v"][10]) for r in recs if r["sys"] == "R"}
    sp3, clk = {}, {}
    for path in args.sp3:
        for k, v in read_sp3(path).items():
            sp3.setdefault(k, []).extend(v)
    for path in args.clk:
        for k, v in read_clk(path).items():
            clk.setdefault(k, []).extend(v)
    for d in (sp3, clk):
        for k in d:
            d[k] = sorted({round(x[0], 3): x for x in d[k]}.values())
    prec = Precise(sp3, clk)
    btruth = BroadcastTruth(bc)
    sat_atx, rec_atx = read_atx(args.atx, START)
    ratx = rec_atx.get(ANT_TYPE.ljust(20)) or rec_atx.get(
        (ANT_TYPE.ljust(16) + "NONE")[:20]
    )

    sats, source = [], {}
    for key in sorted(set(prec.sp3) | set(bc)):
        s, prn = key
        if s not in "GRECJ":
            continue
        if s in "GREC" and key not in bc:
            continue
        if s == "R" and prn not in glo_fcn:
            continue
        if prec.has(key):
            source[key] = prec
        elif key in bc:
            source[key] = btruth  # no precise product: real broadcast orbit
        else:
            continue
        sats.append(key)
    nominal = {
        ("S", 121): NominalOrbit(-5.0, 0.05, 0.0002, 0.0, 0.0, 1.1e-8),
        ("S", 123): NominalOrbit(31.5, 0.05, 0.0002, 0.0, 6 * 3600.0, -2.3e-8),
        ("S", 136): NominalOrbit(5.0, 0.05, 0.0002, 0.0, 12 * 3600.0, 0.7e-8),
        ("I", 2): NominalOrbit(55.0, 29.0, 0.002, 180.0, 0.0, 1.2e-4),
        ("I", 9): NominalOrbit(55.0, 29.0, 0.002, 180.0, 12 * 3600.0, -0.8e-4),
        ("I", 3): NominalOrbit(83.0, 4.5, 0.0005, 0.0, 3 * 3600.0, 0.3e-4),
        ("I", 6): NominalOrbit(32.5, 4.5, 0.0005, 0.0, 9 * 3600.0, -0.5e-4),
        ("I", 10): NominalOrbit(129.5, 4.5, 0.0005, 0.0, 15 * 3600.0, 0.2e-4),
    }
    sats += sorted(nominal)

    mllh = (math.radians(MARKER_LLH[0]), math.radians(MARKER_LLH[1]), MARKER_LLH[2])
    marker = pos2ecef(*mllh)
    E, N, U = enu_axes(mllh[0], mllh[1])
    arp = add(marker, scale(U, ANT_HEIGHT))
    llh = (mllh[0], mllh[1], MARKER_LLH[2] + ANT_HEIGHT)
    doy = START.timetuple().tm_yday
    zhd = zhd_saas(llh)

    utc_start = START - timedelta(seconds=LEAPS)
    nep = int(round(args.hours * 3600 / DT))
    fname = f"Stonehenge_{utc_start:%Y%m%d_%H%M%S}UTC_{args.hours:g}h_30s_MSM4.rtcm3"
    out = open(os.path.join(args.out, fname), "wb")
    state, last_eph, nmsg = {}, {}, {}
    stats = {s: set() for s in "GRECJSI"}
    zwd = 0.12

    def count(t):
        nmsg[t] = nmsg.get(t, 0) + 1

    for ep in range(nep):
        rel = ep * DT
        dtr = 15e-9 * math.sin(2 * math.pi * rel / 5400.0) + rng.gauss(0, 2e-9)
        t_true = rel - dtr
        _, tow = week_tow(rel)
        zwd = min(0.25, max(0.04, zwd + rng.gauss(0, 0.0012)))
        rr0 = add(arp, tide_solid(rel, llh))
        rsun, _, _ = sun_moon_ecef(rel)
        msm, eph_out = {}, []
        for key in sats:
            s, prn = key
            if key in nominal:
                orb = nominal[key]
                satpos = orb.pos
            else:
                src = source[key]
                satpos = lambda tt, key=key, src=src: src.pos(key, tt)
            tau, rs, rsr = 0.075, None, None
            for _ in range(3):
                rs = satpos(t_true - tau)
                if rs is None:
                    break
                ang = OMGE * tau
                rsr = [
                    math.cos(ang) * rs[0] + math.sin(ang) * rs[1],
                    -math.sin(ang) * rs[0] + math.cos(ang) * rs[1],
                    rs[2],
                ]
                tau = norm(sub(rsr, rr0)) / CLIGHT
            if rs is None:
                state[key] = None
                continue
            az, el = azel(rr0, llh, rsr)
            eld = math.degrees(el)
            # broadcast ephemerides, sent from slightly before rise
            if s in "GREC" and eld > ELMASK - 5.0:
                r = current_eph(bc[key], rel)
                if r is not None:
                    last = last_eph.get(key)
                    if last is None or last[0] is not r or ep - last[1] >= EPH_EVERY:
                        eph_out.append(r)
                        last_eph[key] = (r, ep)
            if eld < ELMASK:
                state[key] = None
                continue
            ts = t_true - tau
            if key in nominal:
                dts = orb.f0
            else:
                c = source[key].clock(key, ts)
                p2, p1 = satpos(ts + 0.5), satpos(ts - 0.5)
                if c is None or p1 is None or p2 is None:
                    state[key] = None
                    continue
                dts = c - 2.0 * dot(rs, sub(p2, p1)) / CLIGHT**2
            # nominal yaw-steering attitude (in the rotated frame)
            ez = unit(scale(rsr, -1.0))
            ey = unit(cross(ez, unit(sub(rsun, rsr))))
            ex = cross(ey, ez)
            plan = signal_plan(s, prn, glo_fcn.get(prn, 0) if s == "R" else 0)
            st = state.get(key)
            if st is None:
                st = dict(
                    start=rel,
                    N={sid: rng.randint(-300, 300) for sid in plan},
                    mp=rng.uniform(0, 2 * math.pi),
                    wu=0.0,
                )
                state[key] = st
            los = unit(sub(rsr, rr0))
            mh, mw = nmf(doy, llh, el)
            T = zhd * mh + zwd * mw
            I1 = klobuchar(ion, tow, llh, az, el)
            rho0 = norm(sub(rsr, rr0))
            rsn, rrn = norm(rs), norm(rr0)
            shap = (
                2 * GME / CLIGHT**2 * math.log((rsn + rrn + rho0) / (rsn + rrn - rho0))
            )
            st["wu"] = wu = windup(rr0, rsr, ex, ey, E, N, st["wu"])
            satab = sat_atx.get(key)
            nadir = math.degrees(math.acos(max(-1.0, min(1.0, -dot(ez, los)))))
            sinel = math.sin(el)
            cells = {}
            for sid, (f, fcode, cnroff) in plan.items():
                lam = CLIGHT / f
                dant = 0.0
                sp = pick_freq(satab, fcode)
                if sp:
                    o = sp[0]
                    off = [o[0] * ex[i] + o[1] * ey[i] + o[2] * ez[i] for i in range(3)]
                    dant += dot(off, los) + interp_var(sp[1], sp[2], sp[3], nadir)
                rp = pick_freq(ratx, fcode)
                if rp:
                    o = rp[0]
                    off = [o[0] * N[i] + o[1] * E[i] + o[2] * U[i] for i in range(3)]
                    dant += -dot(off, los) + interp_var(rp[1], rp[2], rp[3], 90.0 - eld)
                base = rho0 + dant + CLIGHT * (dtr - dts) + T + shap
                I = I1 * (FREQ["L1"] / f) ** 2
                mp = (
                    0.20
                    * math.exp(-eld / 20.0)
                    * math.sin(2 * math.pi * rel / 600.0 + st["mp"] + sid)
                )
                P = base + I + mp + rng.gauss(0, 0.12 + 0.5 * math.exp(-eld / 15.0))
                L = (
                    base
                    - I
                    + lam * (st["N"][sid] + wu)
                    + rng.gauss(0, 0.0015 + 0.003 * math.exp(-eld / 15.0))
                )
                cnr = (
                    32.0
                    + 18.0 * sinel**0.6
                    + cnroff
                    + rng.gauss(0, 0.7)
                    - (3.0 if s in "SI" else 0.0)
                )
                lock = rel - st["start"] + (3600.0 if st["start"] == 0 else 0.0)
                cells[sid] = (P, L, lock, cnr)
            msm.setdefault(s, []).append((prn - 119 if s == "S" else prn, cells))
            stats[s].add(prn)
        # ---- write epoch
        if ep % 10 == 0:
            out.write(enc_1006(arp, ANT_HEIGHT))
            count(1006)
            out.write(enc_1033())
            count(1033)
        chunks = []
        for s in [x for x in "GRESJCI" if x in msm]:
            lst = sorted(msm[s])
            per = max(1, 64 // len({sid for _, d in lst for sid in d}))
            for i in range(0, len(lst), per):
                chunks.append((s, lst[i : i + per]))

        def write_eph():
            for r in eph_out:
                fn, mt = ENC[r["sys"]]
                out.write(fn(r))
                count(mt)

        for i, (s, lst) in enumerate(chunks):
            out.write(enc_msm4(s, rel, lst, i < len(chunks) - 1))
            count(MSM_TYPE[s])
            if ep == 0 and i == 0:
                write_eph()  # decoder learns date + GLONASS FCNs before the GLONASS MSM
        if ep != 0:
            write_eph()
    out.close()
    src = {
        s: sorted(
            {
                "precise" if v is prec else "broadcast"
                for k, v in source.items()
                if k[0] == s
            }
        )
        for s in "GRECJ"
    }
    return fname, stats, nmsg, marker, arp, ratx is not None, src


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--nav", required=True)
    ap.add_argument(
        "--sp3",
        required=True,
        nargs="+",
        help="one or more SP3 files (neighbouring days help)",
    )
    ap.add_argument("--clk", required=True, nargs="+")
    ap.add_argument("--atx", required=True)
    ap.add_argument("--out", default=".")
    ap.add_argument("--start", default="2026-06-21 00:00:00", help="first epoch, GPST")
    ap.add_argument("--hours", type=float, default=24.0)
    args = ap.parse_args()
    set_start(datetime.strptime(args.start, "%Y-%m-%d %H:%M:%S"))
    fname, stats, nmsg, marker, arp, have_rpcv, src = simulate(args)
    print("orbit source per system:", src)
    print("wrote", fname)
    print("marker ECEF %.4f %.4f %.4f" % tuple(marker))
    print("ARP    ECEF %.4f %.4f %.4f" % tuple(arp))
    print("receiver antenna PCO/PCV applied:", have_rpcv)
    for s in "GRECJSI":
        print(s, "sats:", sorted(stats[s]))
    print("messages:", dict(sorted(nmsg.items())))


if __name__ == "__main__":
    main()
