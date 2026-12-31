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
from pyrtklib.rtklib.rtkcmn import rtk_crc32, getbitu
from navgen import NavGen

R = random.Random(int(sys.argv[2]))  # nosec B311
NG = NavGen(R)
out = bytearray()
week = R.randrange(1900, 2400)
tow = R.randrange(0, 600000) + 0.0


def msg(mid, payload, stat=180, w=None, msgt=0, bad=False):
    h = bytearray(28)
    h[0:3] = b"\xaa\x44\x12"
    h[3] = 28
    struct.pack_into("<HBBH", h, 4, mid, msgt << 4, 0, len(payload))
    h[13] = stat
    struct.pack_into("<HI", h, 14, week if w is None else w, int(tow * 1000))
    b = h + payload
    c = rtk_crc32(b, len(b)) ^ (1 if bad else 0)
    out.extend(b + struct.pack("<I", c))


SIG = {
    0: [0, 5, 9, 14, 16, 17, 3],
    1: [0, 1, 5, 6],
    2: [0, 6],
    3: [1, 2, 6, 7, 12, 17, 20],
    4: [0, 1, 2, 4, 5, 6, 7, 9, 11],
    5: [0, 14, 16, 17, 27],
    6: [0],
}
PRN = {
    0: (1, 32),
    1: (38, 61),
    2: (120, 158),
    3: (1, 36),
    4: (1, 63),
    5: (193, 202),
    6: (1, 14),
}
sats = [(s, R.randint(*PRN[s])) for s in R.choices(list(PRN), k=20)]
lock = {}


def tstat(s, sig):
    return (
        R.randrange(32)
        | (R.random() < 0.95) << 10
        | (R.random() < 0.95) << 11
        | (R.random() < 0.95) << 12
        | s << 16
        | sig << 21
        | (R.random() < 0.1) << 28
    )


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
    if R.random() < 0.5:  # RANGEB
        p = bytearray(4 + 44 * len(obs))
        struct.pack_into("<I", p, 0, len(obs))
        for i, (s, prn, sig, lk) in enumerate(obs):
            struct.pack_into(
                "<HHdfdffffI",
                p,
                4 + 44 * i,
                prn,
                R.randrange(1, 15),
                R.uniform(2e7, 4e7),
                R.random(),
                R.uniform(-2e8, 2e8),
                R.random(),
                R.uniform(-5e3, 5e3),
                R.uniform(20, 55),
                lk,
                tstat(s, sig),
            )
        msg(
            43,
            p,
            stat=R.choice([180, 180, 20]),
            w=week if R.random() < 0.97 else 0,
            bad=R.random() < 0.02,
        )
    else:  # RANGECMPB
        p = bytearray(4 + 24 * len(obs))
        struct.pack_into("<I", p, 0, len(obs))
        for i, (s, prn, sig, lk) in enumerate(obs):
            q = 4 + 24 * i
            struct.pack_into("<I", p, q, tstat(s, sig))
            struct.pack_into(
                "<I", p, q + 4, R.getrandbits(28) | (R.getrandbits(4) << 28)
            )
            v = int(R.uniform(2e7, 4e7) * 128)
            struct.pack_into("<I", p, q + 7, ((v & 0xFFFFFFF) << 4) | (p[q + 7] & 15))
            p[q + 11] = v >> 28 & 0xFF
            struct.pack_into("<i", p, q + 12, R.randrange(-(2**31), 2**31))
            p[q + 16] = R.randrange(256)
            p[q + 17] = prn & 0xFF
            struct.pack_into(
                "<I", p, q + 18, int(lk * 32) & 0x1FFFFF | (R.getrandbits(11) << 21)
            )
            struct.pack_into("<H", p, q + 20, R.getrandbits(16))
            p[q + 22] = R.randrange(256)
            p[q + 23] = R.randrange(256)
        msg(140, p)
    if R.random() < 0.15:  # RAWEPHEM GPS
        sf = NG.gps(int(tow / 6))
        p = bytearray(102)
        struct.pack_into("<III", p, 0, R.randint(0, 33), week, int(tow))
        p[12:102] = sf[:90]
        msg(41, p)
    if R.random() < 0.1:  # QZSS raw ephem / subframes
        prn = R.randint(193, 203)
        sf = NG.gps(int(tow / 6))
        if R.random() < 0.5:
            p = bytearray(106)
            struct.pack_into("<III", p, 0, prn, week, int(tow))
            p[12:102] = sf[:90]
            msg(1331, p)
        else:
            for k in range(5):
                p = bytearray(44)
                struct.pack_into("<II", p, 0, prn, k + 1 if R.random() < 0.97 else 7)
                p[8:38] = sf[30 * k : 30 * k + 30]
                msg(1330, p)
    if R.random() < 0.05:
        p = bytearray(R.choice([108, 112]))
        [struct.pack_into("<d", p, 8 * i, R.uniform(-1e-7, 1e-7)) for i in range(8)]
        struct.pack_into(
            "<IIdd I I i i",
            p,
            64,
            week % 256,
            503808,
            R.random() * 1e-8,
            R.random() * 1e-14,
            week % 256 + 3,
            7,
            18,
            18,
        )
        msg(R.choice([8, 1347]), p)
    if R.random() < 0.1:  # WAAS frame
        p = NG.rb(48)
        struct.pack_into("<II", p, 0, R.randrange(5), R.choice([120, 129, 183, 200, 5]))
        msg(R.choice([287, 973]), p)
    if R.random() < 0.1:  # GLO eph
        p = NG.rb(144)
        struct.pack_into(
            "<HHHHII",
            p,
            0,
            R.randint(37, 62),
            R.randint(0, 14),
            0,
            week,
            int(tow * 1000) // 900000 * 900000,
            18,
        )
        struct.pack_into("<II", p, 20, R.randrange(128), R.randrange(8))
        for k in range(12):
            struct.pack_into(
                "<d", p, 28 + 8 * k, R.uniform(-3e7, 3e7) * 10 ** -R.randrange(0, 12)
            )
        struct.pack_into("<I", p, 124, int(tow) % 86400 + R.randrange(-100, 100))
        struct.pack_into("<I", p, 136, R.randrange(30))
        msg(723, p)
    if R.random() < 0.1:  # GAL eph
        p = NG.rb(220)
        struct.pack_into("<III", p, 0, R.randint(0, 37), R.randrange(2), R.randrange(2))
        struct.pack_into("<II", p, 20, R.randrange(1024), R.randrange(0, 604800, 60))
        for k in range(15):
            struct.pack_into(
                "<d",
                p,
                28 + 8 * k,
                R.uniform(-1, 1) * 10 ** -R.randrange(0, 10) + (5440 if k == 0 else 0),
            )
        struct.pack_into("<I", p, 148, R.randrange(0, 604800, 60))
        struct.pack_into("<I", p, 176, R.randrange(0, 604800, 60))
        for o in (152, 160, 168, 180, 188, 196, 204, 212):
            struct.pack_into("<d", p, o, R.uniform(-1e-4, 1e-4))
        msg(1122, p)
    if R.random() < 0.05:
        msg(1127, NG.rb(29))
    if R.random() < 0.05:
        msg(1121, NG.rb(64))
    if R.random() < 0.1:  # BDS eph
        p = NG.rb(196)
        struct.pack_into(
            "<IIdI",
            p,
            0,
            R.randint(0, 64),
            week - 1356,
            R.choice([2.0, 10.0, 7000.0]),
            R.randrange(2),
        )
        struct.pack_into("<II", p, 36, R.randrange(32), R.randrange(0, 604800, 8))
        struct.pack_into("<II", p, 68, R.randrange(32), R.randrange(0, 604800, 8))
        for o in range(76, 196, 8):
            struct.pack_into("<d", p, o, R.uniform(-1, 1) * 10 ** -R.randrange(0, 8))
        for o in (44, 52, 60, 20, 28):
            struct.pack_into("<d", p, o, R.uniform(-1e-4, 1e-4))
        msg(1696, p)
    if R.random() < 0.05:  # NavIC
        p = NG.rb(204)
        t = R.randrange(0, 604800, 16)
        struct.pack_into("<II", p, 0, R.randint(0, 15), week - 1024)
        struct.pack_into(
            "<II", p, 32, R.randrange(16), t if R.random() < 0.9 else t + 16
        )
        struct.pack_into("<I", p, 140, t)
        msg(2123, p)
    if R.random() < 0.02:
        out.extend(NG.rb(R.randrange(1, 30)))
    if R.random() < 0.02:
        msg(43, NG.rb(4), msgt=1)
open(sys.argv[1], "wb").write(out)
