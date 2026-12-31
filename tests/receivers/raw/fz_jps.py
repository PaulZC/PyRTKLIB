import random, struct, sys
from navgen import NavGen

R = random.Random(int(sys.argv[2]))  # nosec B311
NG = NavGen(R)
out = bytearray(b"header junk\r\n")


def rol(v):
    return ((v << 2) | (v >> 6)) & 0xFF


def msg(mid, body, bad=False):
    b = bytearray(mid.encode("latin-1")) + ("%03X" % (len(body) + 1)).encode() + body
    cs = 0
    for c in b:
        cs = rol(cs) ^ c
    cs = rol(cs) ^ (1 if bad else 0)
    out.extend(b + bytes([cs]) + b"\r\n")


year, mon, day = R.randrange(2008, 2025), R.randint(1, 12), R.randint(1, 28)
tod = R.randrange(0, 86400000)
tbase = R.choice([0, 0, 1, 3])
USI = (
    list(range(1, 33))
    + list(range(38, 71))
    + list(range(71, 107))
    + list(range(120, 140))
    + list(range(193, 198))
    + list(range(211, 241))
    + list(range(241, 248))
)
sats = R.sample(USI, 20)
lockt = {}
SIGS = ["c", "C", "1", "2", "3", "5", "l"]


def fz(x, sentinel, p=0.03):
    return sentinel if R.random() < p else x


for ep in range(int(sys.argv[3])):
    tod = (tod + R.choice([1000, 1000, 500, 0, 2000])) % 86400000
    if R.random() < 0.05:
        tod = (tod + R.choice([43000000, -1000])) % 86400000
    msg("~~", struct.pack("<IB", tod, 0), bad=R.random() < 0.01)
    if ep == 0 or R.random() < 0.03:
        msg("RD", struct.pack("<HBBB", year, mon, day, tbase))
    if R.random() < 0.1:
        sats[R.randrange(20)] = R.choice(USI + [0, 150, 250])
    ns = R.randrange(1, 20)
    ss = sats[:ns]
    msg("SI", bytes(ss))
    ng = sum(1 for u in ss if 38 <= u <= 70)
    if ng and R.random() < 0.95:
        msg(
            "NN",
            bytes(
                R.randint(1, 24) if R.random() < 0.97 else 30
                for _ in range(ng + R.choice([0, 0, -1, 1]))
            ),
        )
    n = ns
    for mid in R.sample(
        ["R", "r", "xR", "xr", "P", "p", "xP", "xp", "D", "xd", "E", "xE", "F", "TC"],
        R.randrange(3, 14),
    ):
        for sig in R.sample(SIGS, R.randrange(1, 4)):
            if mid == "R":
                name, b = "R" + sig, b"".join(
                    struct.pack("<d", fz(R.uniform(0.06, 0.09), 0.0)) for _ in range(n)
                )
            elif mid == "r":
                name, b = "r" + sig, b"".join(
                    struct.pack("<i", fz(R.randrange(-(2**31), 2**31 - 1), 0x7FFFFFFF))
                    for _ in range(n)
                )
            elif mid == "xR":
                name, b = sig + "R", b"".join(
                    struct.pack("<f", fz(R.uniform(-1e-6, 1e-6), 0.0)) for _ in range(n)
                )
            elif mid == "xr":
                name, b = sig + "r", b"".join(
                    struct.pack("<h", fz(R.randrange(-32768, 32767), 0x7FFF))
                    for _ in range(n)
                )
            elif mid == "P":
                name, b = "P" + sig, b"".join(
                    struct.pack("<d", fz(R.uniform(-1e8, 1e8), 0.0)) for _ in range(n)
                )
            elif mid == "p":
                name, b = "p" + sig, b"".join(
                    struct.pack("<I", fz(R.getrandbits(32), 0xFFFFFFFF))
                    for _ in range(n)
                )
            elif mid == "xP":
                name, b = sig + "P", b"".join(
                    struct.pack("<f", fz(R.uniform(-10, 10), 0.0)) for _ in range(n)
                )
            elif mid == "xp":
                name, b = sig + "p", b"".join(
                    struct.pack("<i", fz(R.randrange(-(2**31), 2**31 - 1), 0x7FFFFFFF))
                    for _ in range(n)
                )
            elif mid == "D":
                name, b = "D" + sig, b"".join(
                    struct.pack("<i", fz(R.randrange(-5000000, 5000000), 0x7FFFFFFF))
                    for _ in range(n)
                )
            elif mid == "xd":
                name, b = sig + "d", b"".join(
                    struct.pack("<h", fz(R.randrange(-32768, 32767), 0x7FFF))
                    for _ in range(n)
                )
            elif mid == "E":
                name, b = "E" + sig, bytes(
                    fz(R.randrange(20, 60), 255) for _ in range(n)
                )
            elif mid == "xE":
                name, b = sig + "E", bytes(
                    fz(R.randrange(80, 240), 255) for _ in range(n)
                )
            elif mid == "F":
                name, b = "F" + sig, b"".join(
                    struct.pack("<H", R.getrandbits(16)) for _ in range(n)
                )
            else:
                name = "TC"
                b = b""
                for u in ss:
                    lockt[u] = (
                        fz(lockt.get(u, 0) + R.choice([1, 1, 1, -3]), 0xFFFF) & 0xFFFF
                    )
                    b += struct.pack("<H", lockt[u])
            if R.random() < 0.02:
                b = b[:-1]
            msg(name, b)
    if R.random() < 0.7 and R.random() < 0.9:
        msg("::", struct.pack("<IB", tod if R.random() < 0.95 else tod + 1, 0))
    # navigation
    if R.random() < 0.1:
        sys_ = R.choice(["GE", "QE", "EN", "CN", "IE"])
        prn = {
            "GE": R.randint(1, 33),
            "QE": R.randint(193, 203),
            "EN": R.randint(1, 37),
            "CN": R.randint(1, 64),
            "IE": R.randint(1, 15),
        }[sys_]
        b = bytearray(
            struct.pack(
                "<BIBhibBh4fih",
                prn,
                R.randrange(0, 604800),
                R.randrange(16),
                R.randrange(1024),
                R.randrange(0, 604800, 16),
                R.randrange(-1, 16),
                R.randrange(64),
                R.choice([R.randrange(1500, 2300), R.randrange(500, 1023)]),
                *[R.uniform(-1e-4, 1e-4) for _ in range(4)],
                R.randrange(0, 604800, 16),
                R.randrange(1024),
            )
        )
        b += struct.pack(
            "<6d", 5153.0, R.random() * 0.02, *[R.uniform(-1, 1) for _ in range(4)]
        )
        b += struct.pack("<9f", *[R.uniform(-1e-6, 1e-6) for _ in range(9)])
        if R.random() < 0.05:
            b[16:20] = struct.pack("<I", 0x7FC00000)
        b += NG.rb(30)
        if sys_ == "EN":
            b[123 + 8 + 13] = R.choice([0, 1, 3])
        if sys_ == "CN":
            b[123 + 4] = R.randrange(4)
        msg(
            sys_,
            bytes(
                b[
                    : {"GE": 122, "QE": 122, "EN": 144, "CN": 127, "IE": 123}[sys_]
                    + R.choice([0, 0, 2, -3])
                ]
            ),
        )
    if R.random() < 0.08:
        tb = R.randrange(0, 86400, 900)
        b = struct.pack(
            "<Bb2xiiBBx3d6f8x2f",
            R.randint(1, 25),
            R.randint(-7, 6),
            R.randrange(0, 86400),
            tb + R.choice([0, 10800, -10800, 3600]),
            R.randrange(2),
            R.randrange(32),
            *[R.uniform(-2e4, 2e4) for _ in range(3)],
            *[R.uniform(-4, 4) for _ in range(6)],
            R.uniform(-1e-4, 1e-4),
            R.uniform(-1e-9, 1e-9),
        )
        msg(
            "NE",
            b
            + struct.pack("<fB", 1e-9, 3)[: R.choice([0, 5])]
            + NG.rb(R.choice([0, 1])),
        )
    if R.random() < 0.05:
        msg(
            "WE",
            struct.pack(
                "<BBBBI3d3f3f2fIH",
                R.choice([120, 129, 133, 160]),
                0,
                0,
                R.randrange(16),
                R.randrange(86400),
                *[R.uniform(-4e7, 4e7) for _ in range(3)],
                *[R.uniform(-3, 3) for _ in range(6)],
                1e-6,
                1e-12,
                R.randrange(604800),
                R.randrange(1000, 2300),
            )
            + NG.rb(1),
        )
    if R.random() < 0.05:
        msg(
            "UO",
            struct.pack(
                "<dfIHb",
                R.uniform(-1e-8, 1e-8),
                R.uniform(-1e-14, 1e-14),
                R.randrange(0, 604800, 4096),
                R.randrange(0, 2400),
                18,
            )
            + NG.rb(5),
        )
    if R.random() < 0.05:
        msg(
            "IO",
            NG.rb(6)
            + struct.pack("<8f", *[R.uniform(-1e-6, 1e-6) for _ in range(8)])
            + NG.rb(5),
        )
    if R.random() < 0.1:
        prn = R.randint(1, 32) if R.random() < 0.8 else R.randint(193, 199)
        sf = NG.gps(R.randrange(0, 100000))
        for k in range(5):
            b = struct.pack(
                "<BIBB", prn, R.randrange(604800), R.choice([0, 0, 0, 1, 2, 3]), 10
            ) + b"".join(
                struct.pack(
                    "<I",
                    int.from_bytes(sf[30 * k + 3 * j : 30 * k + 3 * j + 3], "big") << 6
                    | R.getrandbits(6),
                )
                for j in range(10)
            )
            if b[5] in (1, 2):
                b = b[:7] + bytes([0x8B]) + b[8:] if R.random() < 0.5 else b
            msg("gd" if prn < 100 else "qd", b + NG.rb(R.choice([0, 0, 1])))
    if R.random() < 0.05:
        siz = R.choice([42, 44])
        msg(R.choice(["GD", "QD"]), bytes([siz]) + NG.rb(siz * R.randint(1, 3)))
    if R.random() < 0.08:
        slot = R.randint(1, 24)
        for st in NG.glo_strings(slot if R.random() < 0.9 else 3):
            w = [int.from_bytes(st[0:4], "big") >> 7, None, None, None]
            bits = int.from_bytes(st, "big") >> (88 - 77)
            words = [(bits >> (77 - 25 * (i + 1))) & 0x1FFFFFF for i in range(3)] + [
                (bits & 3) << 23
            ]
            words[0] |= getattr(st, "__len__")() and 0
            b = struct.pack(
                "<BbIBB",
                slot if R.random() < 0.97 else 40,
                R.randint(-7, 6),
                R.randrange(86400000),
                R.choice([0, 0, 0, 1]),
                4,
            ) + b"".join(struct.pack("<I", x) for x in words)
            msg("lD", b)
    if R.random() < 0.05:
        msg(
            "WD",
            struct.pack(
                "<BIH", R.choice([120, 129, 133, 193, 197, 150]), R.randrange(604800), 0
            )
            + NG.rb(32 + R.choice([0, 0, -2])),
        )
    if R.random() < 0.05:
        msg(
            R.choice(
                [
                    "GA",
                    "NA",
                    "EA",
                    "WA",
                    "QA",
                    "CA",
                    "IA",
                    "NU",
                    "EU",
                    "WU",
                    "QU",
                    "ED",
                    "cd",
                    "id",
                    "LD",
                    "PM",
                    "xx",
                ]
            ),
            NG.rb(R.randrange(1, 40)),
        )
    if R.random() < 0.02:
        out.extend(NG.rb(R.randrange(1, 30)))
open(sys.argv[1], "wb").write(out)
