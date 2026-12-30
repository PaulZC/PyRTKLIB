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
from pyrtklib.rtklib.rtkcmn import rtk_crc16, getbitu, setbitu
from navgen import NavGen

R = random.Random(int(sys.argv[2]))  # nosec B311
NG = NavGen(R)
out = bytearray()
week = R.randrange(1900, 2400)
tow = R.randrange(0, 600000) * 1000


def blk(bid, body, rev=0, bad=False, t=None, w=None):
    n = 14 + len(body)
    n += (-n) % 4
    b = bytearray(n)
    b[0:2] = b"$@"
    struct.pack_into(
        "<HHIH",
        b,
        4,
        bid | rev << 13,
        n,
        tow if t is None else t,
        week if w is None else w,
    )
    b[14 : 14 + len(body)] = body
    c = rtk_crc16(b[4:], n - 4) ^ (1 if bad else 0)
    struct.pack_into("<H", b, 2, c)
    out.extend(b)


def words(buf, n, shift=0):  # bitstream -> n little-endian U4 words
    return b"".join(
        struct.pack(
            "<I",
            (
                getbitu(buf, 32 * i, 32)
                if not shift
                else getbitu(buf, 24 * i, 24) << 6 | R.getrandbits(6)
            )
            & 0xFFFFFFFF,
        )
        for i in range(n)
    )


def rawnav(bid, svid, wd, crc=None, src=None, extra=0):
    body = bytearray(6) + wd + NG.rb(extra)
    body[0] = svid
    body[1] = (R.random() < 0.95) if crc is None else crc
    body[2] = R.randrange(3)
    body[3] = R.randrange(32) if src is None else src
    body[4] = R.randrange(15)
    body[5] = R.randrange(256)
    blk(bid, body)


SVID = {
    "G": (1, 37),
    "R": (38, 68),
    "E": (71, 106),
    "S": (120, 140),
    "C": (141, 180),
    "J": (181, 190),
    "I": (191, 197),
}


def svid(s):
    return (
        R.randint(*SVID[s])
        if R.random() < 0.97
        else R.choice([0, 62, 66, 110, 200, 220, 240, 255])
    )


sats = [svid(R.choice("GGGRREECCJIS")) for _ in range(24)]
lock = {}
OPTS = ""
for ep in range(int(sys.argv[3])):
    tow += R.choice([1000, 1000, 500, 0, 2000, 10000])
    # MeasEpoch
    if R.random() < 0.8:
        if R.random() < 0.1:
            sats[R.randrange(24)] = svid(R.choice("GREC"))
        len1, len2 = R.choice([(20, 12), (20, 12), (24, 16)])
        chans = []
        for chn, sv in enumerate(R.sample(sats, R.randrange(0, 24))):
            sig = R.randrange(0, 32)
            info = R.randrange(256)
            t1 = bytearray(NG.rb(len1))
            t1[0] = chn if R.random() < 0.95 else R.randrange(256)
            t1[1] = sig | ((R.random() < 0.05) * R.randrange(1, 8)) << 5
            t1[2] = sv
            if R.random() < 0.9:
                t1[3] = R.randrange(16)
            else:
                t1[3] = (
                    R.choice([0, 0x80 | R.randrange(16)]) if R.random() < 0.5 else t1[3]
                )
            k = (sv, sig)
            lock[k] = lock.get(k, 0) + R.choice([1, 1, 1, 0, -50])
            struct.pack_into(
                "<H", t1, 16, max(0, lock[k]) if R.random() < 0.95 else 65535
            )
            if R.random() < 0.05:
                struct.pack_into("<i", t1, 8, -2147483648)
            if R.random() < 0.05:
                t1[14] = 0x80
                struct.pack_into("<H", t1, 12, 0)
            if R.random() < 0.05:
                t1[15] = 255
            n2 = R.randrange(0, 4)
            t1[18] = info
            t1[19] = n2
            subs = bytearray()
            for j in range(n2):
                t2 = bytearray(NG.rb(len2))
                t2[0] = R.randrange(32) | ((R.random() < 0.05) << 5)
                if R.random() < 0.05:
                    t2[1] = 255
                subs += t2
            chans.append(t1 + subs)
        hdr = bytearray(6)
        hdr[0] = len(chans)
        hdr[1] = len1
        hdr[2] = len2
        hdr[3] = 0x80 if R.random() < 0.02 else R.randrange(0x80)
        hdr[4] = R.randrange(256)
        body = hdr + b"".join(chans)
        if R.random() < 0.03:
            body = body[: R.randrange(0, len(body) + 1)]
        blk(4027, body, rev=R.randrange(2), bad=R.random() < 0.02)
        if R.random() < 0.5:  # MeasExtra
            sbl = R.choice([16, 16, 24, 12])
            nc = R.randrange(0, 24)
            e = bytearray(6)
            e[0] = nc
            e[1] = sbl
            for c in range(nc):
                x = NG.rb(sbl)
                x[0] = R.randrange(26)
                x[1] = R.randrange(32) | ((R.random() < 0.05) << 5)
                if R.random() < 0.1:
                    x[6:8] = b"\xff\xff"
                e += x
            blk(4000, e, rev=R.randrange(4))
    # Meas3
    if R.random() < 0.5:
        t3 = tow
        misc = (
            R.randrange(8) & (0 if R.random() < 0.9 else 7)
            | (R.random() < 0.5) << 3
            | R.randrange(0, 12) << 4
        )
        con = R.randrange(1, 128)
        if con & 2:
            con &= ~1
        h = bytearray(6)
        struct.pack_into("<H", h, 0, con)
        h[2] = misc
        h[3] = R.choice([0, 0, 1, 2, 40])
        body = (
            bytearray(2) + h
        )  # p+6..p+11 relative to p=buff+8 -> body offs 0..5 = p+6..
        body = bytearray()
        hdr2 = bytearray(6)
        hdr2[0] = R.randrange(256)
        hdr2[1] = R.randrange(256)
        struct.pack_into("<H", hdr2, 2, con)
        hdr2[4] = misc
        hdr2[5] = R.choice([0, 0, 1, 2, 40])
        data = bytearray()
        for ns in range(7):
            if not con >> ns & 1:
                continue
            if R.random() < 0.3:
                data += b"\x00"
                continue  # use ref header
            nB = R.choice([1, 2, 4, 7])
            bf1 = nB | R.randrange(16) << 3 | (R.random() < 0.3) << 7
            data += bytes([bf1])
            m = NG.rb(8 if nB == 7 else nB)
            for i in range(len(m)):
                m[i] &= R.choice([0xFF, 0x11, 0x81, 0x03])
            if ns == 1:
                while sum(bin(x).count("1") for x in m) > 16:
                    m[R.randrange(len(m))] &= R.getrandbits(8)
            data += m
            nsat = sum(bin(x).count("1") for x in m)
            if ns == 1:
                data += NG.rb((nsat + 1) // 2)
            if ns == 3:
                data += NG.rb(2)
            if bf1 >> 7:
                data += NG.rb(1)
            for s in range(nsat):
                kind = R.randrange(4)
                if kind == 0:
                    b0 = NG.rb(10)
                    b0[0] |= 1
                    data += b0
                elif kind == 1:
                    b0 = NG.rb(13)
                    b0[0] &= ~3
                    data += b0
                elif kind == 2:
                    b0 = NG.rb(5)
                    b0[0] |= 0xC
                    b0[0] &= ~3
                    b0[0] |= 2
                    data += b0
                else:
                    b0 = NG.rb(4)
                    b0[0] = (b0[0] & ~0xF) | 2
                    data += b0
                for k in range(R.randrange(0, 3)):
                    data += NG.rb(R.choice([3, 4, 5, 7]))
        blk(4109, hdr2 + data + NG.rb(64), t=t3)
        if R.random() < 0.7:
            blk(4111, NG.rb(R.randrange(4, 200)), t=t3)
        if R.random() < 0.7:
            blk(4110, NG.rb(R.randrange(4, 100)), t=t3)
    if R.random() < 0.7:
        blk(5922, b"")
    # raw navigation
    if R.random() < 0.3:
        sv = R.randint(1, 37) if R.random() < 0.7 else R.randint(181, 190)
        sf = NG.gps(tow // 6000)
        bid = 4017 if sv <= 37 else 4066
        for k in range(5):
            rawnav(bid, sv, words(sf[30 * k : 30 * k + 30], 10, 1), extra=4)
    if R.random() < 0.1:
        rawnav(
            R.choice([4018, 4019, 4067, 4068]),
            R.choice([3, 185, 50]),
            NG.rb(40),
            extra=4,
        )
    if R.random() < 0.2:
        slot = R.randint(1, 24)
        sv = slot + 37 if R.random() < 0.95 else 62
        for st in NG.glo_strings(slot if R.random() < 0.9 else 2):
            b = bytearray(12)
            b[:11] = st
            rawnav(4026, sv, words(b, 3), extra=4)
    if R.random() < 0.2:
        prn = R.randint(1, 36)
        src = R.choice([17, 21, 22, 17, 3])
        for w in NG.inav_words(prn if R.random() < 0.9 else 3):
            b = NG.rb(32)
            setbitu(b, 0, 2, 0)
            setbitu(b, 114, 2, 2 if R.random() < 0.97 else 3)
            for i in range(14):
                setbitu(b, 2 + 8 * i, 8, w[i])
            for i in range(14, 16):
                setbitu(b, 116 + 8 * (i - 14), 8, w[i])
            rawnav(
                4023, prn + 70, words(b, 8), src=src | (R.random() < 0.3) << 5, extra=4
            )
    if R.random() < 0.15:
        prn = R.randint(1, 36)
        for pg in NG.fnav_pages(prn if R.random() < 0.9 else 3):
            b = bytearray(32)
            b[:31] = pg
            rawnav(4022, prn + 70, words(b, 8), src=R.choice([20, 22, 20, 5]), extra=4)
    if R.random() < 0.2:
        prn = R.randint(1, 63)
        sv = prn + 140 if prn <= 40 else prn + 182
        fr = NG.bdsd1() if prn > 5 and prn <= 58 else NG.bdsd2()
        for f in fr:
            b = bytearray(40)
            b[:38] = f
            rawnav(4047, sv, words(b, 10), extra=4)
    if R.random() < 0.15:
        prn = R.randint(1, 7)
        for f in NG.irn():
            b = bytearray(40)
            b[:37] = f
            rawnav(4093, prn + 190, words(b, 10), extra=4)
    if R.random() < 0.15:
        rawnav(
            R.choice([4020, 4021]),
            R.choice([120, 129, 133, 160, 199]),
            NG.rb(32),
            extra=4,
        )
    if R.random() < 0.05:
        blk(R.choice([4218, 4219, 4242, 4069, 4227, 4228, 4246, 4254]), NG.rb(40))
    # decoded navigation blocks
    for bid, ln, poff, ps in (
        (5891, 126, 0, "G"),
        (5892, 46, 0, "G"),
        (5893, 34, 0, "G"),
        (5894, 23, 0, "G"),
        (4042, 158, 0, "G"),
        (4258, 158, 0, "G"),
        (4004, 82, 0, "R"),
        (4036, 26, 0, "R"),
        (4005, 40, 0, "R"),
        (4002, 135, 0, "E"),
        (4003, 47, 0, "E"),
        (4030, 15, 0, "E"),
        (4031, 23, 0, "E"),
        (4081, 126, 0, "C"),
        (4251, 150, 0, "C"),
        (4252, 150, 0, "C"),
        (4253, 150, 0, "C"),
        (4119, 46, 0, "C"),
        (4120, 34, 0, "C"),
        (4121, 18, 0, "C"),
        (4095, 126, 0, "J"),
        (4116, 46, 0, "J"),
        (5896, 90, 0, "S"),
        (5927, 40, 0, "S"),
        (5926, 30, 0, "S"),
        (5928, 57, 0, "S"),
        (5929, 54, 0, "S"),
        (5933, 120, 0, "S"),
        (5931, 60, 0, "S"),
        (5932, 120, 0, "S"),
        (5925, 10, 0, "S"),
        (5930, 60, 0, "S"),
        (5918, 40, 0, "S"),
        (5897, 50, 0, "S"),
        (5917, 40, 0, "S"),
        (5934, 60, 0, "S"),
        (5958, 80, 0, "S"),
        (5924, 16, 0, None),
        (5902, 300, 0, None),
        (4006, 80, 0, None),
        (5914, 16, 0, None),
    ):
        if R.random() < 0.04:
            body = bytearray()
            for i in range(ln + R.randrange(-4, 20)):
                body.append(R.getrandbits(8))
            # sane doubles/floats: fill 8-byte slots with doubles in moderate range
            for o in range(2, len(body) - 8, 8):
                if R.random() < 0.5:
                    struct.pack_into(
                        "<d", body, o, R.uniform(-1e4, 1e4) * 10 ** -R.randrange(0, 12)
                    )
            for o in range(2, len(body) - 4, 4):
                if R.random() < 0.1:
                    struct.pack_into("<f", body, o, R.uniform(-100, 100))
            if body:
                body[0] = svid(ps) if ps else body[0]
            if len(body) > 6 and ps and R.random() < 0.6:
                body[0] = R.randrange(256)
                body[6 - 6] = body[0]
            blk(bid, body, rev=R.randrange(3))
    if R.random() < 0.3:  # SBAS PRN mask and fast corrections that use it
        iodp = R.randrange(4)
        mask = sorted(R.sample(range(1, 211), R.randrange(1, 52)))
        blk(5926, bytes([R.randint(120, 138), iodp, len(mask)]) + bytes(mask))
        for _ in range(R.randrange(1, 4)):
            ns = R.randrange(0, 14)
            ln = R.choice([8, 8, 12])
            body = bytes(
                [
                    R.randint(120, 138),
                    R.choice([0, 2, 3, 4, 5]),
                    iodp if R.random() < 0.95 else R.randrange(4),
                    R.randrange(4),
                    ns,
                    ln,
                ]
            )
            for _ in range(ns):
                body += (
                    bytes([R.randrange(0, len(mask) + 3), R.randrange(16), 0, 0])
                    + struct.pack("<f", R.uniform(-250, 250))
                    + NG.rb(4)
                )[:ln]
            blk(5927, body)
    if R.random() < 0.05:
        blk(
            R.choice([5924, 5902, 4006]),
            NG.rb(R.randrange(0, 60)),
            t=0xFFFFFFFF if R.random() < 0.5 else None,
        )
    if R.random() < 0.05:
        out.extend(NG.rb(R.randrange(1, 30)))
    if R.random() < 0.02:
        out.extend(b"$@" + NG.rb(6))
open(sys.argv[1], "wb").write(out)
