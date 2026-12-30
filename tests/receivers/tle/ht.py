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
from pyrtklib.rtklib.tle import tle_t, tle_read, tle_name_read, tle_pos
from pyrtklib.rtklib.rtkcmn import epoch2time, timeadd

t = tle_t()
tle_read(sys.argv[1], t)
if len(sys.argv) > 2 and sys.argv[2] != "-":
    tle_name_read(sys.argv[2], t)
g = lambda x: "%.17g" % x
o = ["n=%d" % t.n]
for d in t.data:
    o.append(
        "%s|%s|%s|%s|%s|%d %.9f|%s %s %s %d %d|%s %s %s %s %s %s %d"
        % (
            d.name,
            d.alias,
            d.satno,
            d.satclass,
            d.desig,
            d.epoch.time,
            d.epoch.sec,
            g(d.ndot),
            g(d.nddot),
            g(d.bstar),
            d.etype,
            d.eleno,
            g(d.inc),
            g(d.OMG),
            g(d.ecc),
            g(d.omg),
            g(d.M),
            g(d.n),
            d.rev,
        )
    )
for k in range(6):
    tt = timeadd(epoch2time([2020, 12, 1, 0, 0, 0]), k * 3600.0 * 7.3)
    for d in t.data:
        rs = [0.0] * 6
        if tle_pos(tt, d.name, "", "", t, None, rs):
            o.append("P %d %s " % (k, d.name) + " ".join(g(x) for x in rs))
        if tle_pos(tt, "", d.satno, "", t, None, rs):
            o.append("Q %d %s " % (k, d.satno) + " ".join(g(x) for x in rs[:3]))
print("\n".join(o))
