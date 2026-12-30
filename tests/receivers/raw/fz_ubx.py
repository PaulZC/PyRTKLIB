import random, struct, sys
from navgen import NavGen, S

R = random.Random(int(sys.argv[2]))  # nosec B311
NG = NavGen(R)
out = bytearray()


def msg(cls, id_, payload, bad=False):
    b = bytearray([0xB5, 0x62, cls, id_]) + struct.pack("<H", len(payload)) + payload
    a = c = 0
    for x in b[2:]:
        a = (a + x) & 255
        c = (c + a) & 255
    if bad:
        a ^= 1
    b += bytes([a, c])
    out.extend(b)


SYSPRN = {
    0: range(1, 33),
    1: range(120, 159),
    2: range(1, 37),
    3: range(1, 64),
    5: range(1, 11),
    6: range(1, 25),
    7: range(1, 15),
}
SIGS = {
    0: [0, 3, 4, 6, 7],
    1: [0],
    2: [0, 1, 3, 4, 5, 6, 8],
    3: [0, 1, 2, 3, 5, 6, 7, 8],
    5: [0, 1, 4, 5, 8, 9, 12],
    6: [0, 2],
    7: [0],
}
week = R.randrange(1900, 2400)
tow = R.randrange(0, 600000) + 0.0
sats = [(g, R.choice(list(SYSPRN[g]))) for g in R.choices(list(SYSPRN), k=25)]
nepoch = int(sys.argv[3])
for ep in range(nepoch):
    tow += R.choice([1.0, 1.0, 1.0, 0.5, 0.0, 2.0, -1.0])
    if R.random() < 0.3:
        p = bytearray(16)
        struct.pack_into(
            "<IiHbB",
            p,
            0,
            int(tow * 1000),
            R.randrange(-500000, 500000),
            week,
            18,
            R.choice([7, 3, 0]),
        )
        msg(1, 0x20, p)
    if R.random() < 0.1:
        p = bytearray(52)
        struct.pack_into(
            "<IiHB", p, 0, int(tow * 1000), 0, week, R.choice([0x0C, 0, 0x0F])
        )
        msg(1, 6, p)
    # RAWX
    nm = R.randrange(0, 22)
    p = bytearray(16 + 32 * nm)
    struct.pack_into(
        "<dHbBBB",
        p,
        0,
        tow + R.choice([0, 0, 1e-7, 0.5]),
        week if R.random() < 0.97 else 0,
        18,
        nm,
        R.choice([0, 1, 3, 2]),
        R.choice([0, 1]),
    )
    if R.random() < 0.2:
        sats[R.randrange(len(sats))] = (lambda g: (g, R.choice(list(SYSPRN[g]))))(
            R.choice(list(SYSPRN))
        )
    for i in range(nm):
        g, prn = (
            R.choice(sats)
            if R.random() < 0.95
            else (R.randrange(0, 9), R.randrange(0, 200))
        )
        q = 16 + 32 * i
        P = R.uniform(1.9e7, 4e7) if R.random() < 0.95 else 0.0
        L = R.uniform(-1e8, 2e8) if R.random() < 0.9 else 0.0
        struct.pack_into(
            "<ddfBBBBHBBBBBB",
            p,
            q,
            P,
            L,
            R.uniform(-5000, 5000),
            g,
            prn,
            R.choice(SIGS.get(g, [0])) if R.random() < 0.95 else R.randrange(16),
            R.randrange(0, 14),
            R.choice([0, 10, 500, 64500, R.randrange(65536)]),
            R.randrange(0, 60),
            R.randrange(256),
            R.randrange(256),
            R.randrange(256),
            R.randrange(16),
            R.randrange(256),
        )
    msg(2, 0x15, p, bad=R.random() < 0.02)
    # SFRBX: full frame sets for one satellite
    from pyrtklib.rtklib.rtkcmn import getbitu

    for _ in range(R.randrange(0, 3)):
        g = R.choice([0, 0, 2, 2, 3, 6, 5, 1, 7])
        prn = R.choice(list(SYSPRN[g]))
        msgs = []
        if g in (0, 5):
            sf = NG.gps(int(tow / 6))
            for k in range(5):
                words = [
                    (getbitu(sf, 240 * k + 24 * w, 24) << 6) | R.getrandbits(6)
                    for w in range(10)
                ]
                if R.random() < 0.03:
                    words[0] = 0x8B000000
                msgs.append((0, words))
        elif g == 2:
            if R.random() < 0.6:
                sig = R.choice([1, 1, 5])
                for w in NG.inav_words(prn if R.random() < 0.9 else 3):
                    pg = NG.inav_page(w)
                    msgs.append(
                        (
                            sig,
                            [
                                struct.unpack(">I", pg[4 * j : 4 * j + 4])[0]
                                for j in range(8)
                            ]
                            + [R.getrandbits(32)],
                        )
                    )
            else:
                for pg in NG.fnav_pages(prn if R.random() < 0.9 else 3):
                    pg = pg + bytearray(1)
                    msgs.append(
                        (
                            3,
                            [
                                struct.unpack(">I", pg[4 * j : 4 * j + 4])[0]
                                for j in range(8)
                            ],
                        )
                    )
        elif g == 3:
            prn = R.choice([3, 4, 20, 30])
            fr = NG.bdsd1() if prn > 5 else NG.bdsd2()
            sig = R.choice([0, 0, 0, 0, 0, 6, 8])
            for f in fr:
                msgs.append((sig, [getbitu(f, 30 * j, 30) for j in range(10)]))
        elif g == 6:
            for st in NG.glo_strings(prn if R.random() < 0.9 else 2):
                st = st + bytearray(5)
                msgs.append(
                    (
                        0,
                        [
                            int.from_bytes(st[4 * j : 4 * j + 4], "big")
                            for j in range(4)
                        ],
                    )
                )
        else:
            msgs.append((0, [R.getrandbits(32) for _ in range(8)]))
        if R.random() < 0.1:
            R.shuffle(msgs)
        for sig, words in msgs:
            if R.random() < 0.03:
                continue
            p = bytearray(8) + b"".join(
                struct.pack("<I", w & 0xFFFFFFFF) for w in words
            )
            p[0] = g
            p[1] = prn
            p[2] = sig
            p[3] = R.randrange(14)
            p[4] = len(words)
            msg(2, 0x13, p)
    if R.random() < 0.1:  # TRK-MEAS
        nch = R.randrange(0, 12)
        p = NG.rb(104 + nch * 56)
        p[2] = nch
        for i in range(nch):
            q = 104 + 56 * i
            g, prn = R.choice(sats)
            p[q + 1] = R.randrange(0, 8)
            p[q + 4] = g if g != 5 else 5
            p[q + 5] = prn
            struct.pack_into(
                "<q", p, q + 24, int(tow * 1000 * 2**32) + R.randrange(-(2**33), 2**33)
            )
        msg(3, 0x10, p)
    if R.random() < 0.1:  # TRK-D5
        ty = R.choice([3, 6, 0])
        off, ln = (86, 56) if ty == 3 else (86, 64) if ty == 6 else (78, 56)
        n = R.randrange(0, 10)
        p = NG.rb(off - 6 + n * ln)
        p[0] = ty
        for i in range(n):
            q = off - 6 + ln * i
            g, prn = R.choice(sats)
            p[q + 41] = R.randrange(0, 8)
            if ty == 6 and q + 59 < len(p):
                p[q + 56] = g
                p[q + 57] = prn
                p[q + 59] = R.randrange(14)
            else:
                p[q + 34] = prn
            struct.pack_into(
                "<q", p, q, int(tow * 1000 * 2**32) + R.randrange(-(2**33), 2**33)
            )
        msg(3, 0x0A, p)
    if R.random() < 0.05:  # TRK-SFRBX
        p = NG.rb(R.choice([13 + 40, 13 + 32, 13 + 16, 13 + 48]))
        g, prn = R.choice(sats)
        p[1] = g
        p[2] = prn
        p[4] = R.randrange(14)
        msg(3, 0x0F, p)
    if R.random() < 0.05:  # TIM-TM2
        p = bytearray(32)
        struct.pack_into(
            "<BBHHHIIIIII",
            p,
            0,
            0,
            R.randrange(256),
            R.randrange(9),
            week,
            week,
            int(tow * 1000),
            R.randrange(10**6),
            int(tow * 1000),
            R.randrange(10**6),
            10,
            0,
        )
        msg(0x0D, 3, p)
    if R.random() < 0.03:
        out.extend(NG.rb(R.randrange(1, 40)))
    if R.random() < 0.05:  # old RXM-RAW / SFRB
        n = R.randrange(0, 12)
        p = bytearray(8 + 24 * n)
        struct.pack_into("<iHBB", p, 0, int(tow * 1000), week, n, 0)
        for i in range(n):
            struct.pack_into(
                "<ddfBbbB",
                p,
                8 + 24 * i,
                R.uniform(-1e8, 1e8),
                R.uniform(2e7, 3e7),
                R.uniform(-5e3, 5e3),
                R.randrange(1, 33),
                R.randrange(-1, 8),
                R.randrange(20, 50),
                R.randrange(256),
            )
        msg(2, 0x10, p)
open(sys.argv[1], "wb").write(out)
