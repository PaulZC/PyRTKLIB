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
from pyrtklib.rtklib.rtkcmn import setbitu, getbitu
from navgen import NavGen

R = random.Random(int(sys.argv[2]))  # nosec B311
NG = NavGen(R)
out = bytearray()


def msg(body, bad=False):
    cs = 0
    for c in body:
        cs ^= c
    out.extend(
        b"\xa0\xa1"
        + struct.pack(">H", len(body))
        + body
        + bytes([cs ^ (1 if bad else 0)])
        + b"\r\n"
    )


week = R.randrange(1900, 2400)
tow = R.randrange(0, 600000) * 1000
iod = 0
PRN = [
    (0, (1, 32)),
    (2, (1, 24)),
    (3, (1, 36)),
    (4, (193, 199)),
    (5, (1, 63)),
    (1, (120, 140)),
    (6, (1, 14)),
    (7, (1, 3)),
]
for ep in range(int(sys.argv[3])):
    tow += R.choice([1000, 1000, 500, 0])
    iod = (iod + 1) & 0xFF
    if R.random() < 0.5:
        msg(
            bytes([0xDC, iod])
            + struct.pack(">HI", week, tow)
            + bytes(R.getrandbits(8) for _ in range(R.choice([2, 6])))
        )
        ns = R.randrange(0, 20)
        b = bytearray([0xDD, iod if R.random() < 0.95 else iod + 1, ns])
        for _ in range(ns):
            prn = R.choice(
                [
                    R.randint(1, 32),
                    R.randint(65, 88),
                    R.randint(193, 199),
                    R.randint(201, 237),
                    150,
                    0,
                ]
            )
            b += struct.pack(
                ">BBddfB",
                prn,
                R.randrange(20, 55),
                R.uniform(2e7, 4e7),
                R.uniform(-2e9, 2e9) if R.random() < 0.9 else float("nan"),
                R.uniform(-5e3, 5e3),
                R.randrange(16),
            )
        if R.random() < 0.03:
            b = b[:-3]
        msg(bytes(b))
    else:
        ns = R.randrange(0, 30)
        b = bytearray([0xE5, 1, iod]) + struct.pack(
            ">HIHBBB", week, tow, 1000, 0, 0, ns
        )
        for _ in range(ns):
            g, rng = R.choice(PRN)
            b += struct.pack(
                ">BBBBddfdH",
                g | R.randrange(8) << 4,
                R.randint(*rng) if R.random() < 0.97 else 0,
                R.randrange(16),
                R.randrange(20, 55),
                R.uniform(2e7, 4e7),
                R.uniform(-2e9, 2e9),
                R.uniform(-5e3, 5e3),
                0.0,
                R.randrange(65536),
            )
        if R.random() < 0.03:
            b = b[:-3]
        msg(bytes(b), bad=R.random() < 0.02)
    if R.random() < 0.1:
        prn = R.randint(1, 32) if R.random() < 0.8 else R.randint(193, 199)
        sf = NG.gps(tow // 6000)
        for k in range(5):
            s = bytearray(sf[30 * k : 30 * k + 30])
            s[0] = 0x8B if R.random() < 0.97 else 0x8A
            msg(bytes([0xE0, prn, k + 1]) + s + bytes(R.choice([0, 3])))
    if R.random() < 0.08:
        slot = R.randint(1, 24)
        for k, st in enumerate(NG.glo_strings(slot if R.random() < 0.9 else 2)[:4]):
            v = int.from_bytes(st, "big") >> (88 - 77)
            msg(
                bytes([0xE1, slot + 64, k + 1 if R.random() < 0.95 else 6])
                + ((v & ((1 << 72) - 1)).to_bytes(9, "big"))
                + bytes(3)
            )
    if R.random() < 0.05:
        msg(
            bytes([0x5C, R.randint(1, 25), R.randint(-7, 6) & 0xFF])
            + bytes(R.getrandbits(8) for _ in range(44))
        )
    if R.random() < 0.1:
        prn = R.randint(1, 55)
        fr = NG.bdsd1() if prn > 5 else NG.bdsd2()
        for k, f in enumerate(fr):
            bits = bytearray(36)
            setbitu(bits, 0, 26, getbitu(f, 0, 30) >> 4)
            for i in range(1, 10):
                setbitu(bits, 26 + (i - 1) * 22, 22, getbitu(f, i * 30, 30) >> 8)
            sid = getbitu(f, 15, 3)
            msg(
                bytes(
                    [R.choice([0xE2, 0xE3]), prn + 200, sid if R.random() < 0.97 else 7]
                )
                + bits[:28]
                + bytes(R.choice([0, 2]))
            )
    if R.random() < 0.1:
        prn = R.randint(1, 36)
        for w in NG.inav_words(prn if R.random() < 0.9 else 3):
            pg = NG.inav_page(w)
            msg(
                bytes([0xE6, 0, R.choice([3, 3, 3, 0]), prn, 0, 0])
                + pg
                + bytes(R.choice([0, 4]))
            )
    if R.random() < 0.05:
        msg(bytes([R.choice([0x83, 0x84]), R.randrange(256)]) + bytes(R.choice([0, 2])))
    if R.random() < 0.03:
        msg(
            bytes([R.choice([0xDE, 0xDF, 0x01])])
            + bytes(R.getrandbits(8) for _ in range(R.randrange(0, 30)))
        )
    if R.random() < 0.03:
        out.extend(bytes(R.getrandbits(8) for _ in range(R.randrange(1, 30))))
open(sys.argv[1], "wb").write(out)
