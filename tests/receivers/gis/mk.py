import struct, random, sys

R = random.Random(int(sys.argv[2]))  # nosec B311
typ = int(sys.argv[3])
base = sys.argv[1]
recs = []
for k in range(R.randint(1, 30)):
    if typ == 1:
        c = struct.pack("<idd", 1, R.uniform(-180, 180), R.uniform(-90, 90))
    elif typ == 8:
        n = R.randint(0, 5)
        c = struct.pack("<i4di", 8, 0, 0, 0, 0, n) + b"".join(
            struct.pack("<dd", R.uniform(-180, 180), R.uniform(-90, 90))
            for _ in range(n)
        )
    else:
        nt = R.randint(1, 4)
        parts = []
        np_ = 0
        for _ in range(nt):
            parts.append(np_)
            np_ += R.randint(0, 6)
        pts = [
            (
                (R.uniform(-180, 180), R.uniform(-90, 90))
                if R.random() < 0.9
                else (-1e30, 0.0)
            )
            for _ in range(np_)
        ]
        c = (
            struct.pack("<i4dii", typ, 0, 0, 0, 0, nt, np_)
            + b"".join(struct.pack("<i", x) for x in parts)
            + b"".join(struct.pack("<dd", *p) for p in pts)
        )
    if R.random() < 0.05:
        c = struct.pack("<i", 99) + c[4:]
    recs.append(c)


def head(total):
    return (
        struct.pack(">i", 9994)
        + bytes(20)
        + struct.pack(">i", total // 2)
        + struct.pack("<ii", 1000, typ)
        + bytes(64)
    )


shp = bytearray()
shx = bytearray()
off = 100
for i, c in enumerate(recs):
    rh = struct.pack(">ii", i + 1 if R.random() < 0.97 else 77, len(c) // 2)
    shx += struct.pack(">ii", off // 2, len(c) // 2)
    shp += rh + c
    off += 8 + len(c)
if R.random() < 0.1:
    shp = shp[: -R.randint(1, 20)]
open(base + ".shp", "wb").write(head(100 + len(shp)) + shp)
open(base + ".shx", "wb").write(head(100 + len(shx)) + shx)
