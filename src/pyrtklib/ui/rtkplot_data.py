"""
rtkplot_data.py

Data handling for the RTKPLOT window, ported from RTKLIB's
app/winapp/rtkplot (plotcmn.cpp, plotdata.cpp, plotmain.cpp UpdateOrigin,
TIMEPOS) for the rtklibexplorer 2.5.1 fork.
Copyright (C) 2007-2020 by T.TAKASU, All rights reserved. (BSD-2-Clause)

No tkinter here, so this module can also be used from scripts:

    from pyrtklib.ui.rtkplot_data import SolData
    sd = SolData(["test.pos"])
    pos = sd.positions()          # TimePos in E/N/U metres from the origin
    print(sd.stats(pos))
"""

import math

from pyrtklib.rtklib import rtkcmn
from pyrtklib.rtklib.rtkcmn import (
    covenu, dops, ecef2enu, ecef2pos, geodist, satazel, satsys, screent,
    sortobs, timeadd, timediff, uniqnav,
)
from pyrtklib.rtklib.rtklib_h import (
    DTTOL, MAXOBS, NFREQ, RE_WGS84, SYS_ALL, gtime_t, nav_t, obs_t, sol_t, solbuf_t,
    solstatbuf_t, sta_t,
)
from pyrtklib.rtklib.solution import getsol, readsolstatt, readsolt

MAXTDIFF = 60.0  # max differential time (s)
TTOL = DTTOL

ORIGINS = ("Start Position", "End Position", "Average Position",
           "Linear Fit Position", "Base Station Position")
ORG_STARTPOS, ORG_ENDPOS, ORG_AVEPOS, ORG_FITPOS, ORG_REFPOS = range(5)

# quality flag names and RTKPLOT default mark colours (MColor[0])
QNAMES = ("All", "Q=1:Fix", "Q=2:Float", "Q=3:SBAS", "Q=4:DGPS", "Q=5:Single", "Q=6:PPP")
QCOLOR = ("#C0C0C0", "#008000", "#FFAA00", "#FF00FF", "#0000FF", "#FF0000", "#008080",
          "#808080")


def sqrt0(x):
    """SQRT() of plotmain.h: sqrt, 0 for negative"""
    return math.sqrt(x) if x > 0.0 else 0.0


class TimePos:
    """TIMEPOS: time series of x/y/z with variances and quality"""

    def __init__(self):
        self.t = []
        self.x, self.y, self.z = [], [], []
        self.xs, self.ys, self.zs, self.xys = [], [], [], []
        self.q = []

    @property
    def n(self):
        return len(self.t)

    def add(self, t, x, y, z, xs=0.0, ys=0.0, zs=0.0, xys=0.0, q=0):
        self.t.append(t)
        self.x.append(x)
        self.y.append(y)
        self.z.append(z)
        self.xs.append(xs)
        self.ys.append(ys)
        self.zs.append(zs)
        self.xys.append(xys)
        self.q.append(q)

    def tdiff(self):
        """time difference (velocity from position etc.)"""
        out = TimePos()
        for i in range(self.n - 1):
            tt = timediff(self.t[i + 1], self.t[i])
            if tt == 0.0 or abs(tt) > MAXTDIFF:
                continue
            out.add(timeadd(self.t[i], tt / 2.0),
                    (self.x[i + 1] - self.x[i]) / tt,
                    (self.y[i + 1] - self.y[i]) / tt,
                    (self.z[i + 1] - self.z[i]) / tt,
                    self.xs[i + 1] ** 2 + self.xs[i] ** 2,
                    self.ys[i + 1] ** 2 + self.ys[i] ** 2,
                    self.zs[i + 1] ** 2 + self.zs[i] ** 2,
                    self.xys[i + 1] ** 2 + self.xys[i] ** 2,
                    max(self.q[i], self.q[i + 1]))
        return out

    def diff(self, pos2, qflag=0):
        """difference between two time series at common epochs"""
        out = TimePos()
        i = j = 0
        while i < self.n and j < pos2.n:
            tt = timediff(self.t[i], pos2.t[j])
            if tt < -TTOL:
                i += 1
                continue
            if tt > TTOL:
                j += 1
                continue
            q = max(self.q[i], pos2.q[j])
            if not qflag or qflag == q:
                out.add(self.t[i], self.x[i] - pos2.x[j], self.y[i] - pos2.y[j],
                        self.z[i] - pos2.z[j],
                        self.xs[i] ** 2 + pos2.xs[j] ** 2,
                        self.ys[i] ** 2 + pos2.ys[j] ** 2,
                        self.zs[i] ** 2 + pos2.zs[j] ** 2,
                        self.xys[i] ** 2 + pos2.xys[j] ** 2, q)
            i += 1
            j += 1
        return out


def calc_stats(x, ref=0.0):
    """CalcStats: (ave, std, rms)"""
    n = len(x)
    if n <= 0:
        return 0.0, 0.0, 0.0
    s = sum(x)
    sq = sum(v * v for v in x)
    ave = s / n
    std = sqrt0((sq - 2.0 * s * ave + ave * ave * n) / (n - 1)) if n > 1 else 0.0
    rms = sqrt0((sq - 2.0 * s * ref + ref * ref * n) / n)
    return ave, std, rms


class SolData:
    """solution file(s) with RTKPLOT origin / conversion logic"""

    def __init__(self, files, tint=0.0):
        self.files = list(files)
        self.buf = solbuf_t()
        self.tint = tint
        self.ok = bool(files) and readsolt(self.files, len(self.files), gtime_t(),
                                           gtime_t(), 0.0, 0, 0, self.buf) > 0
        self.stat = solstatbuf_t()
        statfiles = [f + ".stat" for f in self.files]
        try:
            readsolstatt(statfiles, len(statfiles), gtime_t(), gtime_t(), 0.0, self.stat)
        except OSError:
            pass
        self.opos = [0.0] * 3
        self.ovel = [0.0] * 3
        self.oepoch = gtime_t()
        self.origin = ORG_STARTPOS
        self.update_origin()

    @property
    def n(self):
        return self.buf.n

    def sols(self):
        i = 0
        while True:
            s = getsol(self.buf, i)
            if s is None:
                return
            yield s
            i += 1

    # origin ----------------------------------------------------------------
    def update_origin(self, origin=None):
        """UpdateOrigin (origin types 0-4)"""
        if origin is not None:
            self.origin = origin
        opos = [0.0] * 3
        ovel = [0.0] * 3
        oepoch = gtime_t()
        o = self.origin
        if o == ORG_STARTPOS:
            s = getsol(self.buf, 0)
            if s is None or s.type != 0:
                return
            opos = list(s.rr[0:3])
        elif o == ORG_ENDPOS:
            s = getsol(self.buf, self.buf.n - 1)
            if s is None or s.type != 0:
                return
            opos = list(s.rr[0:3])
        elif o == ORG_AVEPOS:
            n = 0
            for s in self.sols():
                if s.type != 0:
                    continue
                for j in range(3):
                    opos[j] += s.rr[j]
                n += 1
            if n > 0:
                opos = [v / n for v in opos]
        elif o == ORG_FITPOS:
            r = self.fitpos()
            if r is None:
                return
            oepoch, opos, ovel = r
        elif o == ORG_REFPOS:
            if rtkcmn.norm(self.buf.rb, 3) > 0.0:
                opos = list(self.buf.rb[0:3])
            else:
                s = getsol(self.buf, 0)
                if s is None or s.type != 0:
                    return
                opos = list(s.rr[0:3])
        self.opos, self.ovel, self.oepoch = opos, ovel, oepoch

    def fitpos(self):
        """FitPos: least-squares linear fit of x/y/z over time -> (epoch, pos, vel)"""
        t0 = None
        n = 0
        st = stt = 0.0
        sx = [0.0] * 3
        stx = [0.0] * 3
        for s in self.sols():
            if s.type != 0:
                continue
            if t0 is None:
                t0 = s.time
            t = timediff(s.time, t0)
            n += 1
            st += t
            stt += t * t
            for j in range(3):
                sx[j] += s.rr[j]
                stx[j] += t * s.rr[j]
        det = n * stt - st * st
        if t0 is None or det == 0.0:
            return None
        pos = [(stt * sx[j] - st * stx[j]) / det for j in range(3)]
        vel = [(n * stx[j] - st * sx[j]) / det for j in range(3)]
        return t0, pos, vel

    # conversions -------------------------------------------------------------
    def pos2xyz(self, time, rr, type_):
        """PosToXyz: ecef -> e/n/u from origin (enu solutions pass through)"""
        if type_ != 0:
            return rr[0], rr[1], rr[2]
        opos = list(self.opos)
        if time.time != 0 and self.oepoch.time != 0:
            dt = timediff(time, self.oepoch)
            opos = [opos[i] + self.ovel[i] * dt for i in range(3)]
        r = [rr[i] - opos[i] for i in range(3)]
        enu = ecef2enu(ecef2pos(opos), r)
        return enu[0], enu[1], enu[2]

    @staticmethod
    def cov2xyz(rr, qr, type_):
        """CovToXyz: (var e, var n, var u, cov en)"""
        if type_ != 0:
            return qr[0], qr[1], qr[2], qr[3]
        P = [qr[0], qr[3], qr[5], qr[3], qr[1], qr[4], qr[5], qr[4], qr[2]]
        Q = covenu(ecef2pos(rr), P)
        return Q[0], Q[4], Q[8], Q[1]

    def positions(self, qflag=0, kind=0):
        """SolToPos: kind 0:position 1:velocity 2:acceleration"""
        pos = TimePos()
        if rtkcmn.norm(self.opos, 3) <= 0.0:
            return pos
        ts = gtime_t()
        for s in self.sols():
            if not screent(s.time, ts, ts, self.tint):
                continue
            if qflag and s.stat != qflag:
                continue
            x, y, z = self.pos2xyz(s.time, s.rr, s.type)
            xs = self.cov2xyz(s.rr, s.qr, s.type)
            if z < -RE_WGS84:
                continue
            pos.add(s.time, x, y, z, xs[0], xs[1], xs[2], xs[3], s.stat)
        if kind == 0:
            return pos
        vel = pos.tdiff()
        return vel if kind == 1 else vel.tdiff()

    def nsat(self, qflag=0):
        """SolToNsat: x=ns, y=age, z=ratio"""
        ns = TimePos()
        for s in self.sols():
            if qflag and s.stat != qflag:
                continue
            ns.add(s.time, s.ns, s.age, s.ratio, q=s.stat)
        return ns

    def residuals(self, frq=1):
        """residuals from the .stat file: list of (time, sat, el, resp, resc, flag)"""
        out = []
        for d in self.stat.data[: self.stat.n]:
            if d.frq != frq:
                continue
            out.append((d.time, d.sat, d.el, d.resp, d.resc, d.flag))
        return out

    @staticmethod
    def stats(pos):
        """(ave, std, rms) for x, y, z"""
        return [calc_stats(v) for v in (pos.x, pos.y, pos.z)]


class ObsData:
    """observation + navigation data with satellite az/el (UpdateSatPos)"""

    def __init__(self, obsfiles, navfiles=(), rcvpos=None, elmask=0.0, navsys=SYS_ALL):
        from pyrtklib.rtklib.rinex import readrnxt  # pylint: disable=import-outside-toplevel
        self.obs = obs_t()
        self.nav = nav_t()
        self.sta = sta_t()
        self.elmask = elmask
        self.navsys = navsys
        for f in obsfiles:
            readrnxt(f, 1, gtime_t(), gtime_t(), 0.0, "", self.obs, self.nav, self.sta)
        for f in navfiles:
            readrnxt(f, 1, gtime_t(), gtime_t(), 0.0, "", None, self.nav, None)
        sortobs(self.obs)
        uniqnav(self.nav)
        self.rr = list(rcvpos) if rcvpos else list(self.sta.pos)
        self.azel = []  # per obs record: (az, el) radians, el<=0 if unknown
        self.epochs = []  # list of (index start, count)
        self._index_epochs()
        if rtkcmn.norm(self.rr, 3) <= 0.0:
            self._approx_pos()
        self.update_satpos()

    @property
    def n(self):
        return self.obs.n

    def _index_epochs(self):
        data = self.obs.data
        i = 0
        while i < self.obs.n:
            j = i + 1
            while j < self.obs.n and timediff(data[j].time, data[i].time) <= DTTOL:
                j += 1
            self.epochs.append((i, j - i))
            i = j

    def _approx_pos(self):
        """receiver position from single point positioning (first good epoch)"""
        from pyrtklib.rtklib.pntpos import pntpos  # pylint: disable=import-outside-toplevel
        from pyrtklib.rtklib.rtklib_h import prcopt_default  # pylint: disable=import-outside-toplevel
        opt = prcopt_default()
        opt.navsys = self.navsys
        sol = sol_t()
        for i, m in self.epochs[:200]:
            data = self.obs.data[i: i + m][:MAXOBS]
            stat, _ = pntpos(data, len(data), self.nav, opt, sol)
            if stat:
                self.rr = list(sol.rr[0:3])
                return

    def update_satpos(self):
        """satellite az/el for every observation (UpdateSatPos)"""
        from pyrtklib.rtklib.ephemeris import satposs  # pylint: disable=import-outside-toplevel
        self.azel = [(0.0, 0.0)] * self.obs.n
        if rtkcmn.norm(self.rr, 3) <= 0.0:
            return
        pos = ecef2pos(self.rr)
        for i, m in self.epochs:
            data = self.obs.data[i: i + m]
            rs = [0.0] * (6 * m)
            dts = [0.0] * (2 * m)
            var = [0.0] * m
            svh = [0] * m
            satposs(data[0].time, data, m, self.nav, 0, rs, dts, var, svh)
            for k in range(m):
                e = [0.0] * 3
                if geodist(rs[k * 6: k * 6 + 3], self.rr, e) <= 0.0:
                    continue
                azel = [0.0, 0.0]
                satazel(pos, e, azel)
                self.azel[i + k] = (azel[0], azel[1])

    def dop(self, elmask=None):
        """per epoch: (time, ns, gdop, pdop, hdop, vdop)"""
        el0 = self.elmask if elmask is None else elmask
        out = []
        for i, m in self.epochs:
            az = []
            ns = 0
            for k in range(m):
                a, e = self.azel[i + k]
                sat = self.obs.data[i + k].sat
                if e <= 0.0 or e < el0 or not satsys(sat)[0] & self.navsys:
                    continue
                az += [a, e]
                ns += 1
            d = dops(ns, az, el0)
            out.append((self.obs.data[i].time, ns, d[0], d[1], d[2], d[3]))
        return out

    def records(self):
        """iterate (obsd_t, az, el)"""
        for k in range(self.obs.n):
            d = self.obs.data[k]
            if not satsys(d.sat)[0] & self.navsys:
                continue
            yield d, self.azel[k][0], self.azel[k][1]


__all__ = ["TimePos", "SolData", "ObsData", "calc_stats", "ORIGINS", "QNAMES", "QCOLOR",
           "NFREQ"]
