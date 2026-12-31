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
from pyrtklib.rtklib.download import *
from pyrtklib.rtklib.rtkcmn import epoch2time

mode = sys.argv[1]
types = sys.argv[4:8]
urls = []
n = dl_readurls(sys.argv[2], types, len(types), urls, 1024)
print("nurl=%d" % n)
for u in urls:
    print("[%s][%s][%s]" % (u.type, u.path, u.dir))
stas = []
ns = dl_readstas(sys.argv[3], stas, 256)
print("nsta=%d" % ns)
for s in stas:
    print("<%s>" % s)
ts = epoch2time([2023, 12, 30, 0, 0, 0])
te = epoch2time([2024, 1, 2, 6, 0, 0])
if mode == "exec":
    with open("log_p.txt", "w") as fp:
        s, msg = dl_exec(
            ts,
            te,
            86400.0,
            1,
            3,
            urls,
            n,
            stas,
            ns,
            "out_p/%Y/%n",
            "anonymous",
            "user@",
            "",
            0,
            fp,
        )
    print("stat=%d %s" % (s, msg))
    sys.stdout.flush()
    s, msg = dl_exec(
        ts,
        te,
        86400.0,
        1,
        3,
        urls,
        n,
        stas,
        ns,
        "out_p/%Y/%n",
        "anonymous",
        "user@",
        "",
        0,
        sys.stdout,
    )
    print("stat=%d %.20s" % (s, msg))
if mode == "test":
    for fmt in range(3):
        for nc in range(1, 12, 5):
            dl_test(
                ts,
                te,
                21600.0 * (fmt + 1),
                urls,
                n,
                stas,
                ns,
                "out_p/%Y/%n",
                nc,
                fmt,
                sys.stdout,
            )
