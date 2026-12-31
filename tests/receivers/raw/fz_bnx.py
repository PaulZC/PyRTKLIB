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
from pyrtklib.rtklib.rtkcmn import rtk_crc16

R = random.Random(int(sys.argv[2]))  # nosec B311
out = bytearray()


def rb(n):
    return bytearray(R.getrandbits(8) for _ in range(n))


def bnxi(v):
    if v < 0x80:
        return bytes([v])
    if v < 0x4000:
        return bytes([0x80 | v >> 7, v & 0x7F])
    return bytes([0x80 | v >> 14, 0x80 | (v >> 7) & 0x7F, v & 0x7F])


def msg(rec, body, bad=False):
    b = bytearray([0xE2, rec]) + bnxi(len(body)) + body
    n = len(b) - 1  # raw->len-1 = len+len_h+2-1
    if n < 128:
        cs = bytes([0])
    else:
        cs = None
    if n < 128:
        c = 0
        for x in b[1:]:
            c ^= x
        cs = bytes([c ^ (1 if bad else 0)])
    else:
        cs = struct.pack(">H", rtk_crc16(b[1:], n) ^ (1 if bad else 0))
    out.extend(b + cs)


minute = R.randrange(14000000, 23000000)


def dd(k, s=1.0):
    return [R.uniform(-1, 1) * s * 10 ** -R.randrange(0, 10) for _ in range(k)]


def kep():
    return struct.pack(
        ">f3d6f3d2f",
        *dd(1, 1e-8),
        R.uniform(-3, 3),
        R.random() * 0.02,
        R.choice([5153.6, 5440.6, 6493.0]),
        *dd(6, 1e-4),
        *[R.uniform(-3, 3) for _ in range(3)],
        *dd(2, 1e-8),
    )


for ep in range(int(sys.argv[3])):
    msec = R.choice([0, 0, 500, 1000, 59000])
    minute += R.choice([0, 1, 1, 2])
    # 0x7f-05 obs
    if R.random() < 0.8:
        nsat = R.randint(1, 20)
        fl = (nsat - 1) | (R.random() < 0.3) << 7 | (R.random() < 0.3) << 6
        body = bytearray(struct.pack(">BIH", 5, minute, msec)) + bytes([fl])
        if fl & 0x80:
            body += rb(3)
        if fl & 0x40:
            ns = R.randrange(0, 4)
            body += bytes([ns << 4 | R.randrange(16)]) + rb(4 * ns)
        for s in range(nsat):
            sysid = R.choice([0, 0, 1, 2, 3, 4, 5, 6, 0, 3, 7])
            prn = {
                0: R.randint(1, 32),
                1: R.randint(1, 24),
                2: R.randint(120, 140),
                3: R.randint(1, 36),
                4: R.randint(1, 63),
                5: R.randint(193, 199),
                6: R.randint(1, 14),
                7: 1,
            }[sysid]
            if sysid == 7 and R.random() < 0.7:
                sysid = 0
            nobs = R.randint(1, 7)
            body += bytes([prn, R.randrange(2) << 7 | nobs << 4 | sysid])
            for i in range(nobs):
                more = R.random() < 0.5
                body += bytes(
                    [
                        more << 7
                        | R.randrange(2) << 6
                        | R.randrange(2) << 5
                        | R.choice(
                            [0, 1, 2, 3, 10, 11, 12, 13, 14, 23, 24, R.randrange(32)]
                        )
                    ]
                )
                flags = [0, 0, 0, 0]
                j = 0
                f = more
                while f and j < 4:
                    v = (
                        R.randrange(256)
                        if R.random() < 0.3
                        else (R.choice([0, 0x80]) | R.randrange(0x80))
                    )
                    if j == 0 and R.random() < 0.5:
                        v = (v & ~3) | 0
                    if R.random() < 0.3:
                        v = (v & 0x80) | (R.randrange(32) << 2) | 2
                    body += bytes([v])
                    flags[v & 3] = v & 0x7F
                    f = v & 0x80
                    j += 1
                body += rb(1)
                if i == 0:
                    body += rb(5)
                elif flags[0] & 0x40:
                    body += rb(3)
                else:
                    body += rb(2)
                body += rb(3)
                if flags[0] & 0x04:
                    body += rb(3)
                if flags[0] & 0x08:
                    body += rb(2 if flags[0] & 0x10 else 1)
        if R.random() < 0.03:
            body = body[: -R.randrange(1, 5)]
        msg(0x7F, body, bad=R.random() < 0.02)
    if R.random() < 0.03:
        msg(0x7F, bytes([R.randrange(5)]) + struct.pack(">IH", minute, msec) + rb(10))
    # ephemerides
    if R.random() < 0.08:
        b = (
            struct.pack(
                ">BBHiif",
                1,
                R.randrange(0, 33),
                R.randrange(1500, 2300),
                R.randrange(604800),
                R.randrange(0, 604800, 16),
                1e-9,
            )
            + struct.pack(">i3fi", R.randrange(1024), *dd(3, 1e-4), R.randrange(256))
            + kep()
            + struct.pack(
                ">fHH",
                R.choice([20.0, 30.0, 1000.0]),
                R.randrange(64),
                R.randrange(65536),
            )
        )
        msg(1, b + rb(R.choice([0, 0, 2])))
    if R.random() < 0.08:
        b = (
            struct.pack(
                ">BBHIddI",
                2,
                R.randrange(0, 25),
                R.randrange(1000),
                R.randrange(0, 86400, 900),
                *dd(2, 1e-4),
                R.randrange(86400),
            )
            + struct.pack(">9d", *[R.uniform(-2e4, 2e4) for _ in range(9)])
            + struct.pack(
                ">BbBBdd",
                R.randrange(8),
                R.randint(-7, 6),
                R.randrange(32),
                18,
                *dd(2, 1e-8),
            )
        )
        msg(1, b)
    if R.random() < 0.05:
        b = (
            struct.pack(
                ">BBHIdfI",
                3,
                R.choice([120, 129, 133, 160]),
                R.randrange(1500, 2300),
                R.randrange(604800),
                1e-7,
                0.0,
                R.randrange(604800),
            )
            + struct.pack(">9d", *[R.uniform(-4e4, 4e4) for _ in range(9)])
            + bytes([R.randrange(4), R.randrange(16), R.randrange(256)])
        )
        msg(1, b)
    if R.random() < 0.08:
        if R.random() < 0.5:
            b = (
                struct.pack(
                    ">BBHiiffi3f",
                    4,
                    R.randrange(0, 37),
                    R.randrange(1500, 2300),
                    R.randrange(604800),
                    R.randrange(0, 604800, 60),
                    *dd(2, 1e-8),
                    R.randrange(1024),
                    *dd(3, 1e-4),
                )
                + kep()
                + struct.pack(
                    ">fHH",
                    R.choice([3.0, 0.3, 0.7, 1.5, -2.0, -255.0, 7.0]),
                    R.randrange(512),
                    R.choice([0x201, 0x102, 0x205, 0]),
                )
            )
        else:
            b = (
                struct.pack(
                    ">BBHiiiffi2fd",
                    0x14,
                    R.randrange(0, 37),
                    R.randrange(1500, 2300),
                    R.randrange(604800),
                    R.randrange(0, 604800, 60),
                    R.randrange(0, 604800, 60),
                    *dd(2, 1e-8),
                    R.randrange(1024),
                    *dd(3, 1e-4),
                )
                + kep()
                + struct.pack(
                    ">fHH",
                    R.choice([3.0, 0.3, -1.0]),
                    R.randrange(512),
                    R.choice([0x201, 0x102, 0x205]),
                )
            )
        msg(1, b)
    if R.random() < 0.06:
        b = (
            struct.pack(
                ">BBHiii3f",
                5,
                R.randrange(0, 64),
                R.randrange(500, 1000),
                R.randrange(604800),
                R.randrange(604800),
                R.randrange(0, 604800, 8),
                *dd(3, 1e-4),
            )
            + kep()
            + struct.pack(">HI", R.randrange(65536), R.getrandbits(32))
        )
        msg(1, b)
    if R.random() < 0.05:
        b = (
            struct.pack(
                ">BBHiifi3fi",
                6,
                R.randrange(190, 205),
                R.randrange(1500, 2300),
                R.randrange(604800),
                R.randrange(0, 604800, 16),
                1e-9,
                R.randrange(1024),
                *dd(3, 1e-4),
                R.randrange(256),
            )
            + kep()
            + struct.pack(">fHH", 20.0, R.randrange(64), R.randrange(4))
        )
        msg(1, b)
    if R.random() < 0.05:
        b = (
            struct.pack(
                ">BBHiii3f",
                7,
                R.randrange(0, 15),
                R.randrange(500, 1300),
                R.randrange(604800),
                R.randrange(604800),
                R.randrange(0, 604800, 16),
                *dd(3, 1e-4),
            )
            + kep()
            + struct.pack(">BH", R.randrange(256), R.randrange(65536))
        )
        msg(1, b)
    if R.random() < 0.04:
        b = bytearray(struct.pack(">IBB", minute, R.randrange(240), R.randrange(256)))
        for _ in range(R.randrange(1, 6)):
            fid = R.choice(
                [
                    0x08,
                    0x09,
                    0x17,
                    0x18,
                    0x19,
                    0x1A,
                    0x1B,
                    0x0C,
                    0x20,
                    0x7F,
                    0x1D,
                    0x1E,
                    0x1F,
                    0x30,
                ]
            )
            b += bnxi(fid)
            if fid in (0x1D, 0x1E, 0x1F):
                if fid != 0x1F:
                    b += bnxi(2) + rb(2)
                b += struct.pack(
                    ">3d",
                    *(
                        [R.uniform(-6e6, 6e6) for _ in range(3)]
                        if fid == 0x1D
                        else (
                            [
                                R.uniform(-80, 80),
                                R.uniform(-180, 180),
                                R.uniform(-100, 3000),
                            ]
                            if fid == 0x1E
                            else [R.uniform(0, 3), 0.01, -0.02]
                        )
                    ),
                )
            else:
                s = bytes(
                    R.choice(b"ABCDEFGHIJ 0123456789-")
                    for _ in range(R.randrange(0, 80))
                )
                b += bnxi(len(s)) + s
        msg(0, b)
    if R.random() < 0.03:
        msg(
            R.choice([2, 3, 0x7D, 0x7E, 1]),
            bytes([R.choice([0, 0x10, 0x20])]) + rb(R.randrange(0, 200)),
        )
    if R.random() < 0.03:
        out.extend(rb(R.randrange(1, 30)))
open(sys.argv[1], "wb").write(out)
