import sys, os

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
sys.stdout.reconfigure(encoding="latin-1")
from pyrtklib.rtklib.rtklib_h import *
from pyrtklib.rtklib.rtkcmn import epoch2time
from pyrtklib.rtklib import rtcm as RT, rtcm2 as R2


def g(x):
    return ("%.17g" % x).replace("inf", "inf")


def g9(x):
    return "%.9g" % x


r = RT.rtcm_t()
fp = RT.CFile(sys.argv[1])
if len(sys.argv) > 3 and sys.argv[3] != "-":
    from pyrtklib.rtklib import rtkcmn as T

    T.traceopen("pytrace.txt")
    T.tracelevel(int(sys.argv[3]))
RT.init_rtcm(r)
dg = [dgps_t() for _ in range(MAXSAT)]
r.dgps = dg
r.time = epoch2time([float(x) for x in sys.argv[2].split("/")])
st = bool(os.environ.get("STREAM"))
out = []
while True:
    if st:
        if fp.pos >= len(fp.data):
            break
        c = fp.data[fp.pos]
        fp.pos += 1
        ret = R2.input_rtcm2(r, c)
        if not ret:
            continue
    else:
        ret = R2.input_rtcm2f(r, fp)
        if ret < -1:
            break
        if not ret:
            continue
    out.append(
        "R %d %d %.9f %d %d %d"
        % (ret, r.time.time, r.time.sec, r.seqno, r.stah, r.staid)
    )
    if ret == 1:
        for i in range(r.obs.n):
            d = r.obs.data[i]
            s = "O %d %.9f %d" % (d.time.time, d.time.sec, d.sat)
            for j in range(NFREQ + NEXOBS):
                s += " %s %s %s %s %d %d" % (
                    g(d.P[j]),
                    g(d.L[j]),
                    g9(d.D[j]),
                    g9(d.SNR[j]),
                    d.LLI[j],
                    d.code[j],
                )
            out.append(s)
    elif ret == 2:
        e = r.nav.eph[r.ephsat - 1]
        out.append(
            "EPH %d %d %d %d %d %d %d %d %d %d %d "
            % (
                e.sat,
                e.iode,
                e.iodc,
                e.sva,
                e.svh,
                e.week,
                e.code,
                e.flag,
                e.toe.time,
                e.toc.time,
                e.ttr.time,
            )
            + " ".join(
                g(v)
                for v in [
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
                    e.f0,
                    e.f1,
                    e.f2,
                    e.tgd[0],
                ]
            )
        )
    elif ret == 5:
        s_ = r.sta
        out.append(
            "STA %.6f %.6f %.6f %.9f %.9f %.9f %.9f %d"
            % (
                s_.pos[0],
                s_.pos[1],
                s_.pos[2],
                s_.del_[0],
                s_.del_[1],
                s_.del_[2],
                s_.hgt,
                s_.deltype,
            )
        )
    elif ret == 6:
        out.append("T %s" % g(r.nav.utc_gps[4]))
    elif ret == 7:
        for i in range(MAXSAT):
            if dg[i].t0.time:
                out.append(
                    "D %d %d %s %s %d %s"
                    % (
                        i + 1,
                        dg[i].t0.time,
                        g(dg[i].prc),
                        g(dg[i].rrc),
                        dg[i].iod,
                        g(dg[i].udre),
                    )
                )
    elif ret == 9:
        out.append("M %s" % r.msg)
out.append("N " + " ".join(str(x) for x in r.nmsg2))
print("\n".join(out))
