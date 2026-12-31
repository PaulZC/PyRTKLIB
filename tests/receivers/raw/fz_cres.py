import random, struct, sys
from navgen import NavGen

R = random.Random(int(sys.argv[2]))  # nosec B311
NG = NavGen(R)
out = bytearray()
week = R.randrange(1400, 2400)
tow = R.randrange(0, 600000) + 0.0


def rb(n):
    return NG.rb(n)


def msg(mid, payload, bad=False):
    b = bytearray(b"$BIN") + struct.pack("<HH", mid, len(payload)) + payload
    s = sum(b[8:]) & 0xFFFF
    if bad:
        s ^= 1
    b += struct.pack("<H", s) + b"\r\n"
    out.extend(b)


for ep in range(int(sys.argv[3])):
    tow += R.choice([1.0, 1.0, 0.2, 0.0, 2.0]) + R.choice([0, 0, 1e-4, -3e-4])
    if R.random() < 0.3:  # bin 96
        p = bytearray(300)
        struct.pack_into("<HHd", p, 0, 0, week, tow)
        for i in range(12):
            q = 12 + 24 * i
            struct.pack_into(
                "<IidD".replace("D", "d"),
                p,
                q,
                R.choice([0, R.randint(1, 32), R.randint(120, 158), 99])
                | R.randrange(256) << 8
                | R.randrange(256) << 24,
                R.randrange(-(2**31), 2**31),
                R.uniform(2e7, 3e7),
                R.uniform(-1e8, 1e8),
            )
        msg(96, p, bad=R.random() < 0.02)
    if R.random() < 0.5:  # bin 76
        p = rb(448)
        struct.pack_into("<dH", p, 0, tow, week)
        for i in range(15):
            w = (
                R.choice([0, R.randint(1, 32), R.randint(120, 140), 200])
                | R.getrandbits(5) << 8
                | R.randrange(80, 130) << 13
            )
            struct.pack_into("<I", p, 16 + 324 + 4 * i, w)
        msg(76, p)
    if R.random() < 0.4:  # bin 66
        p = rb(352)
        struct.pack_into("<dH", p, 0, tow, week)
        for i in range(12):
            struct.pack_into(
                "<I",
                p,
                16 + 288 + 4 * i,
                R.choice([0, R.randint(1, 24), 30])
                | R.getrandbits(5) << 8
                | R.randrange(80, 130) << 13,
            )
        msg(66, p)
    if R.random() < 0.1:  # bin 95
        sf = NG.gps(int(tow / 6))
        p = rb(128)
        struct.pack_into("<H", p, 0, R.randint(1, 33))
        for i in range(3):
            for j in range(10):
                struct.pack_into(
                    "<I",
                    p,
                    8 + i * 40 + j * 4,
                    int.from_bytes(sf[i * 30 + j * 3 : i * 30 + j * 3 + 3], "big") << 6
                    | R.getrandbits(6),
                )
        msg(95, p)
    if R.random() < 0.1:
        p = rb(96)
        for i in range(10):
            struct.pack_into(
                "<d", p, 8 * i, R.uniform(-1, 1) * 10 ** -R.randrange(0, 10)
            )
        msg(94, p)
    if R.random() < 0.1:
        p = rb(40)
        struct.pack_into(
            "<HI",
            p,
            0,
            R.choice([120, 129, 133, 200]),
            int(tow) + R.choice([0, 0, 400000, -400000]) & 0xFFFFFFFF,
        )
        msg(80, p)
    if R.random() < 0.1:  # bin 65
        slot = R.randint(1, 24)
        p = bytearray(8)
        p[0] = slot if R.random() < 0.95 else 30
        p[1] = R.randrange(1, 15)
        for st in NG.glo_strings(slot if R.random() < 0.9 else 2):
            b = bytearray(12)
            b[:11] = st
            for j in range(3):
                p += bytes(reversed(b[4 * j : 4 * j + 4]))
        msg(65, p + rb(R.choice([0, 4])))
    if R.random() < 0.05:
        msg(1, rb(R.choice([52, 50])))
    if R.random() < 0.03:
        out.extend(rb(R.randrange(1, 40)))
open(sys.argv[1], "wb").write(out)
