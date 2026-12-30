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
from pyrtklib.rtklib.rtkcmn import rtk_crc32

R = random.Random(int(sys.argv[2]))  # nosec B311
out = bytearray()
week = R.randrange(1900, 2400)
tow = R.randrange(0, 600000) + 0.0


def rb(n):
    return bytearray(R.getrandbits(8) for _ in range(n))


def msg(mid, payload, stat=1, w=None, bad=False):
    h = bytearray(24)
    h[0:3] = b"\xaa\x44\xb5"
    struct.pack_into("<HH", h, 4, mid, len(payload))
    h[9] = stat
    struct.pack_into(
        "<HI", h, 10, week if w is None else w, int(tow * 1000) & 0xFFFFFFFF
    )
    b = h + payload
    c = rtk_crc32(b, len(b)) ^ (1 if bad else 0)
    out.extend(b + struct.pack("<I", c))


def dd(n, scale=1.0):
    return [R.uniform(-1, 1) * scale * 10 ** -R.randrange(0, 12) for _ in range(n)]


SIG = {
    0: [0, 9, 3, 11, 6, 14, 17, 2],
    1: [0, 5, 6, 7, 1],
    2: [0, 6, 3],
    3: [1, 2, 12, 17, 18, 22, 4],
    4: [0, 4, 8, 23, 5, 17, 12, 28, 6, 21, 13],
    5: [0, 1, 3, 4, 6, 9, 11, 14, 17, 21, 27],
    6: [6, 14],
    7: [0],
}
PRN = {
    0: (1, 32),
    1: (38, 61),
    2: (120, 158),
    3: (1, 36),
    4: (1, 63),
    5: (193, 202),
    6: (1, 14),
    7: (1, 5),
}
sats = [(s, R.randint(*PRN[s])) for s in R.choices(list(PRN), k=20)]
lock = {}
for ep in range(int(sys.argv[3])):
    tow += R.choice([1.0, 1.0, 0.5, 0.0, 2.0])
    if R.random() < 0.2:
        sats[R.randrange(20)] = (lambda s: (s, R.randint(*PRN[s])))(R.choice(list(PRN)))
    obs = []
    for s, prn in R.sample(sats, R.randrange(0, 20)):
        for sig in R.sample(SIG[s], R.randrange(1, min(4, len(SIG[s])) + 1)):
            k = (s, prn, sig)
            lock[k] = lock.get(k, 0) + R.choice([1, 1, 1, 0, -5, 0.5])
            obs.append((s, prn, sig, max(lock[k], 0)))
    p = bytearray(4 + 40 * len(obs))
    struct.pack_into("<I", p, 0, len(obs))
    for i, (s, prn, sig, lk) in enumerate(obs):
        st = (
            (R.random() < 0.95) << 10
            | (R.random() < 0.95) << 12
            | s << 16
            | sig << 21
            | (R.random() < 0.5) << 26
            | R.getrandbits(5)
        )
        struct.pack_into(
            "<HHddHHfHHfI",
            p,
            4 + 40 * i,
            R.randrange(0, 14),
            prn,
            R.uniform(2e7, 4e7),
            R.uniform(-2e8, 2e8),
            R.randrange(65536),
            R.randrange(65536),
            R.uniform(-5e3, 5e3),
            R.randrange(2000, 5500),
            R.randrange(65536),
            lk,
            st,
        )
    if R.random() < 0.03:
        p = p[: R.randrange(len(p) + 1)]
    msg(
        12,
        p,
        stat=R.choice([1, 1, 1, 201]),
        w=week if R.random() < 0.97 else 0,
        bad=R.random() < 0.02,
    )
    for mid in (106, 110):
        if R.random() < 0.15:
            p = bytearray(224)
            prn = R.randint(1, 33) if mid == 106 else R.randint(1, 11)
            struct.pack_into(
                "<IdIIIII",
                p,
                0,
                prn,
                tow,
                R.randrange(64),
                R.randrange(256),
                0,
                week,
                week,
            )
            struct.pack_into(
                "<d", p, 32, R.choice([R.randrange(0, 604800, 16), tow // 16 * 16])
            )
            struct.pack_into("<15d", p, 40, 2.6e7, *dd(14))
            struct.pack_into(
                "<Id4dId",
                p,
                160,
                R.randrange(1024),
                R.randrange(0, 604800, 16),
                *dd(4, 1e-3),
                0,
                0.0,
            )
            struct.pack_into("<d", p, 216, R.choice([2.0, 3.0, 100.0, 1e5]))
            msg(mid, p + rb(R.choice([0, 0, 8])))
    if R.random() < 0.15:
        p = bytearray(144)
        struct.pack_into(
            "<HHBBHIIHH",
            p,
            0,
            R.randint(37, 62),
            R.randint(0, 14),
            0,
            0,
            week,
            int(tow * 1000) // 900000 * 900000,
            18,
            0,
            0,
        )
        struct.pack_into("<II", p, 20, R.randrange(128), R.randrange(8))
        struct.pack_into(
            "<12d",
            p,
            28,
            *[R.uniform(-3e7, 3e7) * 10 ** -R.randrange(0, 12) for _ in range(12)],
        )
        struct.pack_into(
            "<IIII",
            p,
            124,
            int(tow) % 86400 + R.randrange(-100, 100),
            0,
            0,
            R.randrange(30),
        )
        msg(107, p)
    if R.random() < 0.15:
        p = bytearray(220)
        struct.pack_into(
            "<III6BBB",
            p,
            0,
            R.randint(0, 37),
            R.randrange(2),
            R.randrange(2),
            *[R.randrange(4) for _ in range(6)],
            R.randrange(256),
            0,
        )
        struct.pack_into("<II", p, 20, R.randrange(1024), R.randrange(0, 604800, 60))
        struct.pack_into("<15d", p, 28, 5440.0, *dd(14))
        struct.pack_into(
            "<I3dI3d2d",
            p,
            148,
            R.randrange(0, 604800, 60),
            *dd(3, 1e-3),
            R.randrange(0, 604800, 60),
            *dd(3, 1e-3),
            *dd(2, 1e-8),
        )
        msg(109, p)
    if R.random() < 0.15:
        p = bytearray(232)
        struct.pack_into(
            "<IdIIIII",
            p,
            0,
            R.randint(0, 64),
            tow,
            R.randrange(2),
            R.randrange(32),
            0,
            week - R.choice([0, 1356]) + 1356,
            0,
        )
        struct.pack_into("<16d", p, 32, R.randrange(0, 604800, 8), *dd(15))
        struct.pack_into(
            "<Id5dIdd",
            p,
            160,
            R.randrange(32),
            R.randrange(0, 604800, 8),
            *dd(5, 1e-3),
            0,
            0.0,
            R.choice([2.0, 5.0]),
        )
        msg(108, p)
    if R.random() < 0.1:
        p = bytearray(224)
        t = R.randrange(0, 604800, 16)
        struct.pack_into(
            "<IdIIII",
            p,
            0,
            R.randint(0, 15),
            tow,
            R.randrange(2),
            R.randrange(256),
            R.randrange(2),
            week,
        )
        struct.pack_into("<16d", p, 32, t, *dd(15))
        struct.pack_into(
            "<d5dId", p, 164, t if R.random() < 0.9 else t + 16, *dd(5, 1e-3), 0, 0.0
        )
        struct.pack_into("<d", p, 216, 4.0)
        msg(112, p)
    if R.random() < 0.05:
        msg(R.choice([2999, 111, 5]), rb(R.randrange(0, 100)))
    if R.random() < 0.03:
        out.extend(rb(R.randrange(1, 40)))
open(sys.argv[1], "wb").write(out)
