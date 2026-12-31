import sys

sys.stdout.reconfigure(encoding="latin-1", errors="replace")
sys.path.insert(
    0,
    __import__("os").path.join(
        __import__("os").path.dirname(__import__("os").path.abspath(__file__)),
        "..",
        "..",
        "..",
        "src",
    ),
)
from pyrtklib.rtklib.rtklib_h import *
from pyrtklib.rtklib.rtkcmn import satsys
from pyrtklib.rtklib import rcvraw
from pyrtklib.rtklib.rtcm import CFile


def g(x):
    return "%.17g" % x


def g9(x):
    return "%.9g" % x


def C(x):  # emulate C %.17g printing of floats stored in float fields handled by caller
    return g(x)


def pe(e):
    vals = [
        e.A,
        e.e,
        e.i0,
        e.OMG0,
        e.omg,
        e.M0,
        e.deln,
        e.OMGd,
        e.idot,
        e.crc,
        e.crs,
        e.cuc,
        e.cus,
        e.cic,
        e.cis,
        e.toes,
        e.fit,
        e.f0,
        e.f1,
        e.f2,
        e.tgd[0],
        e.tgd[1],
        e.tgd[2],
        e.tgd[3],
        e.Adot,
    ]
    print(
        "EPH %d %d %d %d %d %d %d %d %d %d %d %.9f %d %d "
        % (
            e.sat,
            e.iode,
            e.iodc,
            e.sva,
            e.svh,
            e.week,
            e.code,
            e.flag,
            e.tgd[0] != 0,
            e.fit != 0,
            e.toe.time,
            e.toe.sec,
            e.toc.time,
            e.ttr.time,
        )
        + " ".join(g(v) for v in vals)
    )


def pg(x):
    vals = list(x.pos) + list(x.vel) + list(x.acc) + [x.taun, x.gamn, x.dtaun]
    print(
        "GEPH %d %d %d %d %d %d %d %d %d "
        % (x.sat, x.iode, x.frq, x.svh, x.flags, x.sva, x.age, x.toe.time, x.tof.time)
        + " ".join(g(v) for v in vals)
    )


fmt = int(sys.argv[2])
oem3 = fmt == 99
if oem3:
    fmt = STRFMT_OEM4
    from pyrtklib.rtklib.rcv.novatel import input_oem3f
JS = fmt == 98
if JS:
    fmt = STRFMT_SBP
    from pyrtklib.rtklib.rcv.swiftnav import input_sbpjsonf
raw = rcvraw.raw_t()
if len(sys.argv) > 3 and sys.argv[3] != "-":
    from pyrtklib.rtklib import rtkcmn as T

    T.traceopen("pytrace.txt")
    T.tracelevel(int(sys.argv[3]))
if not rcvraw.init_raw(raw, fmt):
    sys.exit(1)
if len(sys.argv) > 4:
    raw.opt = sys.argv[4]
fp = CFile(sys.argv[1])
n = 0
out = sys.stdout.write
import os


def input_rs(raw, fmt, fp):
    while True:
        if fp.pos >= len(fp.data):
            return -2
        c = fp.data[fp.pos]
        fp.pos += 1
        r = rcvraw.input_raw(raw, fmt, c)
        if r:
            return r


STREAM = bool(os.environ.get("STREAM"))
while True:
    ret = (
        input_sbpjsonf(raw, fp)
        if JS
        else (
            input_oem3f(raw, fp)
            if oem3
            else (input_rs(raw, fmt, fp) if STREAM else rcvraw.input_rawf(raw, fmt, fp))
        )
    )
    if ret < -1:
        break
    n += 1
    if ret == 0:
        continue
    print("R %d %d %.9f" % (ret, raw.time.time, raw.time.sec))
    if ret == 1:
        for i in range(raw.obs.n):
            d = raw.obs.data[i]
            s = "O %d %.9f %d %d %d" % (d.time.time, d.time.sec, d.sat, d.rcv, d.freq)
            for j in range(NFREQ + NEXOBS):
                s += " %s %s %s %s %d %d %s %s" % (
                    g(d.P[j]),
                    g(d.L[j]),
                    g9(d.D[j]),
                    g9(d.SNR[j]),
                    d.LLI[j],
                    d.code[j],
                    g9(d.Lstd[j]),
                    g9(d.Pstd[j]),
                )
            print(s)
    elif ret == 2:
        s_ = raw.ephsat
        sy, prn = satsys(s_)
        if sy == SYS_GLO:
            pg(raw.nav.geph[prn - 1])
        elif sy == SYS_SBS:
            print("SEPH %d" % s_)
        else:
            pe(raw.nav.eph[s_ - 1 + MAXSAT * raw.ephset])
    elif ret == 9:
        nv = raw.nav
        v = (
            list(nv.ion_gps[:8])
            + list(nv.utc_gps[:8])
            + list(nv.ion_gal[:4])
            + list(nv.utc_gal[:8])
            + list(nv.ion_cmp[:8])
            + list(nv.utc_cmp[:8])
            + list(nv.utc_glo[:8])
        )
        print("ION " + " ".join(g(x) for x in v))
    elif ret == 3:
        m = raw.sbsmsg
        print(
            "SBS %d %d %d " % (m.week, m.tow, m.prn)
            + " ".join(str(x) for x in m.msg[:29])
        )
        if fmt == STRFMT_SEPT:
            q = raw.nav.sbssat
            s = "SAT %d %d" % (q.iodp, q.nsat)
            for i in range(min(q.nsat, MAXSAT)):
                c = q.sat[i].fcorr
                if c.t0.time:
                    s += " %d:%d/%s/%s/%s/%d/%d" % (
                        i,
                        q.sat[i].sat,
                        g9(c.prc),
                        g9(c.rrc),
                        g9(c.dt),
                        c.iodf,
                        c.udre,
                    )
            print(s)
    elif ret == 5:
        print(
            "STA %.6f %.6f %.6f %s %s %s %d"
            % (
                raw.sta.pos[0],
                raw.sta.pos[1],
                raw.sta.pos[2],
                raw.sta.rectype,
                raw.sta.antdes,
                raw.sta.recsno,
                raw.sta.deltype,
            )
        )
print("END %d" % n)
