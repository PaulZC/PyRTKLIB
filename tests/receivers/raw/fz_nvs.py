import random, struct, sys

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
from pyrtklib.rtklib.rtkcmn import rtk_crc24q

R = random.Random(int(sys.argv[2]))  # nosec B311
out = bytearray()


def msg(mid, body, stuff=True):
    b = bytes([mid]) + body
    if stuff:
        b = b.replace(b"\x10", b"\x10\x10")
    out.extend(b"\x10" + b + b"\x10\x03")


def rv(lo, hi, p=0.03):
    r = R.random()
    if r < p:
        return float("nan")
    if r < 2 * p:
        return R.choice([1e11, -1e11, 2e5, float("inf")])
    return R.uniform(lo, hi)


week = R.randrange(1900, 2400) % 1024 if R.random() < 0.5 else R.randrange(1900, 2400)
tow = R.randrange(0, 600000) * 1000.0
for ep in range(int(sys.argv[3])):
    tow += R.choice([1000.0, 1000.0, 200.0, 0.0, 1e-4, 9e7])
    ns = R.randrange(0, 25)
    b = struct.pack(
        "<dHddb",
        tow - 18000 + R.uniform(-3, 3) if R.random() < 0.97 else float("nan"),
        week if R.random() < 0.97 else 5000,
        18000.0,
        0.0,
        R.randint(-5, 5),
    )
    for _ in range(ns):
        s = R.choice([1, 2, 2, 4, 3])
        prn = {1: R.randint(1, 24), 2: R.randint(1, 32), 4: R.randint(0, 20), 3: 1}[s]
        if R.random() < 0.03:
            prn = R.randint(0, 255)
        b += struct.pack(
            "<BBbbdddBB",
            s,
            prn,
            R.randint(-7, 6),
            R.randint(20, 55),
            rv(-2e9, 2e9),
            rv(60, 90),
            rv(-5e3, 5e3),
            R.randrange(256),
            R.randrange(256),
        )
    if R.random() < 0.03:
        b = b[: -R.randint(1, 5)]
    msg(0xF5, b)
    if R.random() < 0.1:
        prn = R.randint(1, 32)
        e = struct.pack("<BB", 1, prn) + struct.pack(
            "<ffdfdfdd",
            *[
                R.uniform(-100, 100),
                R.uniform(0, 1e-8),
                R.uniform(-3, 3),
                R.uniform(-1e-5, 1e-5),
                R.uniform(0, 0.02),
                R.uniform(-1e-5, 1e-5),
                R.uniform(5150, 5160),
                R.choice([R.randrange(0, 604800) * 1000.0, rv(0, 6e8, 0.2)]),
            ],
        )
        e += struct.pack(
            "<fdfdfdddf",
            R.uniform(-1e-6, 1e-6),
            R.uniform(-3, 3),
            R.uniform(-1e-6, 1e-6),
            R.uniform(0, 1),
            R.uniform(-300, 300),
            R.uniform(-3, 3),
            R.uniform(-1e-8, 0),
            R.uniform(-1e-9, 1e-9),
            R.uniform(-1e-5, 1e-5),
        )
        e += struct.pack(
            "<dfff",
            R.randrange(0, 604800) * 1000.0,
            0.0,
            R.uniform(-1e-11, 1e-11),
            R.uniform(-1e-1, 1e-1),
        )
        e += struct.pack(
            "<hhhhhh",
            R.choice([2, 5, 100, 9999]),
            R.randrange(256) if R.random() < 0.7 else 7,
            R.randrange(1024),
            R.randrange(4),
            R.randrange(2),
            week if R.random() < 0.95 else 4097,
        )
        if R.random() < 0.05:
            e = e[: R.randint(10, 90)]
        msg(0xF7, e)
    if R.random() < 0.1:
        e = struct.pack(
            "<Bbb",
            2 if R.random() < 0.9 else R.choice([0, 3]),
            R.randint(1, 24) if R.random() < 0.95 else R.randint(-3, 40),
            R.randint(-7, 6),
        )
        e += struct.pack(
            "<9d",
            *[R.uniform(-2.5e4, 2.5e4) for _ in range(3)]
            + [R.uniform(-4, 4) for _ in range(3)]
            + [R.uniform(-1e-9, 1e-9) for _ in range(3)],
        )
        e += struct.pack(
            "<dffh",
            R.choice([R.randrange(0, 96) * 900000.0, rv(0, 9e7, 0.2)]),
            R.uniform(-1e-9, 1e-9),
            R.uniform(-1e-4, 1e-4),
            R.randint(0, 31),
        )
        if R.random() < 0.05:
            e = e[: R.randint(10, 85)]
        msg(0xF7, e)
    if R.random() < 0.1:
        nb = R.randint(0, 3) if R.random() < 0.95 else 17
        e = bytearray([nb])
        for k in range(nb):
            t = R.choice([1, 2, 4, 4, 9])
            blk = bytearray([R.randrange(256), t, R.randint(0, 18)]) + bytes(
                R.getrandbits(8) for _ in range({1: 16, 2: 44, 4: 44, 9: 8}[t])
            )
            if t == 4:
                m = bytearray(R.getrandbits(8) for _ in range(29))
                m[0] = R.choice([0x53, 0x9A, 0xC6])
                m[1] = (
                    R.choice([0, 1, 2, 3, 6, 7, 9, 10, 12, 17, 18, 24, 25, 26, 63]) << 2
                ) | (m[1] & 3)
                m[28] &= 0xC0
                ff = bytearray(29)
                for i in range(28, 0, -1):
                    ff[i] = ((m[i] >> 6) + (m[i - 1] << 2)) & 0xFF
                ff[0] = m[0] >> 6
                crc = rtk_crc24q(bytes(ff), 29) ^ (1 if R.random() < 0.1 else 0)
                ws = [int.from_bytes(m[4 * i : 4 * i + 4], "big") for i in range(7)]
                ws.append((((m[28] >> 6) << 24 | crc) << 6) & 0xFFFFFFFF)
                ws += [R.getrandbits(32), R.getrandbits(32)]
                blk = blk[:7] + b"".join(struct.pack("<I", w) for w in ws)
            e += blk
        if R.random() < 0.05:
            e = e[: R.randint(1, len(e) + 1)]
        msg(0xE5, bytes(e))
    if R.random() < 0.05:
        msg(
            0x4A,
            struct.pack("<8f", *[R.uniform(-1e5, 1e5) for _ in range(8)])
            + bytes(R.choice([0, 1])),
        )
    if R.random() < 0.05:
        msg(
            0x4B,
            struct.pack(
                "<ddihb",
                R.uniform(-1e-8, 1e-8),
                R.uniform(-1e-14, 1e-14),
                R.randrange(604800),
                R.randrange(2400),
                R.randint(10, 20),
            )
            + bytes(R.choice([0, 4])),
        )
    if R.random() < 0.03:
        msg(
            R.choice([0x60, 0xF6, 0x10, 0x03]),
            bytes(R.getrandbits(8) for _ in range(R.randrange(0, 30))),
            stuff=R.random() < 0.5,
        )
    if R.random() < 0.03:
        out.extend(bytes(R.getrandbits(8) for _ in range(R.randrange(1, 30))))
open(sys.argv[1], "wb").write(out)
