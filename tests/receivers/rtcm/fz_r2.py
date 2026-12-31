import random, sys

R = random.Random(int(sys.argv[2]))  # nosec B311
H = (0xBB1F3480, 0x5D8F9A40, 0xAEC7CD00, 0x5763E680, 0x6BB1F340, 0x8B7A89C0)
bits = []  # transmitted stream bits
prev = 0


def word(d, bad=False):
    global prev
    wd = (prev << 30) | (d << 6)
    par = 0
    for h in H:
        par = (par << 1) | (bin((wd & h) >> 6).count("1") & 1)
    if bad:
        par ^= 1 << R.randrange(6)
    tx = ((d ^ (0xFFFFFF if prev & 1 else 0)) << 6) | par
    for k in range(29, -1, -1):
        bits.append((tx >> k) & 1)
    prev = tx & 3


class BW:
    def __init__(s):
        s.b = []

    def u(s, n, v):
        for k in range(n - 1, -1, -1):
            s.b.append((v >> k) & 1)

    def s_(s, n, v):
        s.u(n, v & ((1 << n) - 1))


def frame(type_, body, staid, zc, seq, health=0, badp=0.0, lenadj=0):
    bb = body.b + [R.randrange(2) for _ in range((-len(body.b)) % 24)]
    nw = len(bb) // 24
    if nw > 31:
        bb = bb[: 31 * 24]
        nw = 31
    h1 = (0x66 << 16) | (type_ << 10) | staid
    h2 = (zc << 11) | (seq << 8) | (((nw + lenadj) & 31) << 3) | health
    word(h1)
    word(h2, bad=R.random() < badp)
    for k in range(nw):
        d = 0
        for x in bb[24 * k : 24 * k + 24]:
            d = (d << 1) | x
        word(d, bad=R.random() < badp)


staid = R.randrange(1, 1024)
seq = 0
zc = R.randrange(0, 5900)


def body1():
    b = BW()
    for _ in range(R.randrange(1, 12)):
        b.u(1, R.randrange(2))
        b.u(2, R.randrange(4))
        b.u(5, R.randrange(32))
        b.s_(16, R.randint(-32768, 32767))
        b.s_(8, R.randint(-128, 127))
        b.u(8, R.randrange(256))
    return b


def body18(t):
    b = BW()
    b.u(2, R.choice([0, 0, 2, 2, 1]))
    b.u(2, 0)
    b.u(20, R.randrange(0, 1000000))
    sats = R.sample(range(32), R.randrange(1, 14))
    for k, s in enumerate(sats):
        b.u(1, 1 if k < len(sats) - 1 or R.random() < 0.3 else 0)
        b.u(1, R.randrange(2))
        b.u(1, 1 if R.random() < 0.2 else 0)
        b.u(5, s)
        if t == 18:
            b.u(3, 0)
            b.u(5, R.choice([0, 0, 0, 1, 5]))
            b.s_(32, R.randint(-(2**31), 2**31 - 1))
        else:
            b.u(8, 0)
            b.u(32, R.randrange(2**32))
    return b


for ep in range(int(sys.argv[3])):
    zc = (zc + R.choice([1, 2, 0, 5])) % 6000
    seq = (seq + (1 if R.random() < 0.95 else 2)) & 7
    t = R.choice([1, 9, 3, 14, 16, 17, 18, 19, 18, 19, 22, 23, 31, 59, 5])
    st = staid if R.random() < 0.97 else R.randrange(1, 1024)
    zz = zc if R.random() < 0.98 else R.randrange(6000, 8192)
    if t in (1, 9):
        b = body1()
    elif t == 3:
        b = BW()
        [
            b.s_(32, R.randint(-640000000, 640000000))
            for _ in range(3 if R.random() < 0.95 else 2)
        ]
    elif t == 14:
        b = BW()
        b.u(10, R.randrange(1024))
        b.u(8, R.randrange(168))
        b.u(6, R.randrange(10, 20))
    elif t == 16:
        b = BW()
        [
            b.u(8, R.choice([R.randrange(32, 127), 0, 200]))
            for _ in range(R.randrange(0, 40))
        ]
    elif t == 17:
        b = BW()
        [b.u(1, R.randrange(2)) for _ in range(480 if R.random() < 0.95 else 400)]
    elif t in (18, 19):
        for f in range(R.choice([1, 2])):
            frame(t, body18(t), st, zz, seq, badp=0.003)
            seq = (seq + 1) & 7
        continue
    elif t == 22:
        b = BW()
        [b.s_(8, R.randint(-128, 127)) for _ in range(3)]
        if R.random() < 0.7:
            b.u(5, 0)
            b.u(1, R.randrange(2))
            b.u(18, R.randrange(2**18))
        if R.random() < 0.5:
            [b.s_(8, R.randint(-128, 127)) for _ in range(3)]
        if R.random() < 0.05:
            b = BW()
    else:
        b = BW()
        [b.u(1, R.randrange(2)) for _ in range(R.randrange(0, 100))]
    frame(t, b, st, zz, seq, badp=0.003, lenadj=R.choice([0] * 30 + [1, -1]))
    if R.random() < 0.02:
        bits.extend(R.randrange(2) for _ in range(R.randrange(1, 60)))
while len(bits) % 6:
    bits.append(0)
out = bytearray()
for k in range(0, len(bits), 6):
    v = 0
    for j in range(6):
        v |= bits[k + j] << j
    out.append(0x40 | v)
    if R.random() < 0.002:
        out.append(R.randrange(256))
open(sys.argv[1], "wb").write(out)
