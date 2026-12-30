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
from pyrtklib.rtklib.gis import gis_t, gis_read

g = gis_t()
f = lambda x: "%.17g" % x
o = []
for l, a in enumerate(sys.argv[1:], 1):
    o.append("r=%d" % gis_read(a, g, l % 2))
o.append("B " + " ".join(f(x) for x in g.bound))
for l in range(2):
    for d in g.data[l]:
        if d.type == 1:
            o.append("%d P " % l + " ".join(f(x) for x in d.data.pos))
        else:
            p = d.data
            o.append(
                "%d %d %d " % (l, d.type, p.npnt)
                + " ".join(f(x) for x in p.bound)
                + "".join(" " + f(x) for x in p.pos[: p.npnt * 3])
            )
print("\n".join(o))
