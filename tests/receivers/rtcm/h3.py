import sys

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
from pyrtklib.rtklib.rtkcmn import epoch2time
from pyrtklib.rtklib import rtcm as RT


def g(x):
    return "%.17g" % x


r = RT.rtcm_t()
fp = RT.CFile(sys.argv[1])
RT.init_rtcm(r)
r.outtype = 1
r.time = epoch2time([float(x) for x in sys.argv[2].split("/")])
if len(sys.argv) > 3:
    r.opt = sys.argv[3]
out = []
while True:
    ret = RT.input_rtcm3f(r, fp)
    if ret < -1:
        break
    if not ret:
        continue
    out.append("R %d %d %.9f %s" % (ret, r.time.time, r.time.sec, r.msgtype))
    if ret == 10:
        for i in range(MAXSAT):
            s = r.ssr[i]
            if not s.update:
                continue
            s.update = 0
            t = "S %d" % (i + 1)
            for j in range(6):
                t += " %d/%.3f/%s/%d" % (
                    s.t0[j].time,
                    s.t0[j].sec,
                    g(s.udi[j]),
                    s.iod[j],
                )
            t += " %d %d %d %d" % (s.iode, s.iodcrc, s.ura, s.refd)
            for j in range(3):
                t += " %s %s %s" % (g(s.deph[j]), g(s.ddeph[j]), g(s.dclk[j]))
            t += " %s %s %s" % (g(s.hrclk), g(s.yaw_ang), g(s.yaw_rate))
            for j in range(MAXCODE):
                if s.cbias[j] != 0 or s.pbias[j] != 0:
                    t += " c%d=%.9g/%s" % (j, s.cbias[j], g(s.pbias[j]))
            out.append(t)
        if r.msgtype.startswith("RTCM 1264") or "subtype=201" in r.msgtype:
            v = r.nav.vtec
            t = "V %s %s %d %d" % (g(v.udint), g(v.qi), v.iod, v.nlay)
            for i in range(4):
                t += " %d %d %s" % (v.nmax[i], v.mmax[i], g(v.hgt[i]))
            fc = [x for a in v.cosC for b_ in a for x in b_]
            fs = [x for a in v.sinC for b_ in a for x in b_]
            for i, x in enumerate(fc):
                if x != 0:
                    t += " c%d=%s" % (i, g(x))
            for i, x in enumerate(fs):
                if x != 0:
                    t += " s%d=%s" % (i, g(x))
            out.append(t)
out.append("N " + " ".join(str(x) for x in r.nmsg3))
print("\n".join(out))
