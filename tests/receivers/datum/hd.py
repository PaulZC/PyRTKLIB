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
from pyrtklib.rtklib.datum import loaddatump, tokyo2jgd, jgd2tokyo
from pyrtklib.rtklib.rtkcmn import D2R

if loaddatump(sys.argv[1]):
    print("err")
    sys.exit()
for i in range(3000):
    la = (34.0 + i * 0.00071) * D2R
    lo = (135.0 + i * 0.00097) * D2R
    p = [la, lo, 10]
    q = [la, lo, 10]
    r1 = tokyo2jgd(p)
    r2 = jgd2tokyo(q)
    print("%d %.17g %.17g %d %.17g %.17g" % (r1, p[0], p[1], r2, q[0], q[1]))
