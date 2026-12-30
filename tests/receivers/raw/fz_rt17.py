import random, struct, sys

R = random.Random(int(sys.argv[2]))  # nosec B311
out = bytearray()


def pkt(typ, data, bad=False, noetx=False):
    data = bytes(data)[:255]
    body = bytes([R.choice([0, 0x20, 0x28]), typ, len(data)]) + data
    cs = sum(body) & 0xFF
    out.extend(
        b"\x02"
        + body
        + bytes([cs ^ (1 if bad else 0)])
        + (b"\x04" if noetx else b"\x03")
    )


def B(fmt, *v):
    return struct.pack(">" + fmt, *v)


reply = 0


def rawdata(rtype, payload, rif):
    global reply
    reply = (reply + 1) & 0xFF
    ch = [payload[i : i + 248] for i in range(0, len(payload), 248)] or [b""]
    np_ = len(ch)
    for k, c in enumerate(ch):
        page = k + 1
        if R.random() < 0.02:
            page = R.randint(0, 15)
        pkt(
            0x57,
            bytes(
                [
                    rtype,
                    ((page & 15) << 4) | (np_ & 15),
                    reply if R.random() < 0.98 else reply ^ 1,
                    rif,
                ]
            )
            + c,
            bad=R.random() < 0.01,
            noetx=R.random() < 0.01,
        )


def genout(recs):
    global reply
    reply = (reply + 1) & 0xFF
    payload = b"".join(bytes([t, len(d)]) + d for t, d in recs)
    ch = [payload[i : i + 245] for i in range(0, len(payload), 245)] or [b""]
    for k, c in enumerate(ch):
        pkt(0x40, bytes([reply, k, len(ch) - 1]) + c)


week = R.randrange(1900, 2400)
tow = R.randrange(0, 600000) * 1000.0


def rv(lo, hi):
    return (
        R.uniform(lo, hi)
        if R.random() < 0.97
        else R.choice([float("nan"), 0.0, float("inf")])
    )


def gsof_time():
    t = R.choice([1, 16, 26, 41])
    d = B(
        "iH",
        int(tow) + R.randint(-2, 2),
        week if R.random() < 0.95 else R.randrange(65536),
    )
    if t == 16:
        d = d + bytes([0, 0, R.choice([1, 1, 0, 3])]) + bytes(R.randrange(0, 4))
    else:
        d = d + bytes(R.randrange(0, 20))
    if R.random() < 0.05:
        d = d[: R.randrange(0, 6)]
    return (t, d)


if not (len(sys.argv) > 4 and sys.argv[4] == "noweek"):
    genout([gsof_time()])
for ep in range(int(sys.argv[3])):
    tow += R.choice([1000.0, 1000.0, 200.0, 0.0])
    if tow >= 604800000:
        tow -= 604800000
        week += 1
    rif = R.choice([0, 1, 2, 3, 0, 1])
    ns = R.randrange(0, 20)
    pay = bytearray(
        B("dd", tow if R.random() < 0.98 else rv(0, 6e8), R.choice([0.0, 0.123]))
        + bytes([ns if R.random() < 0.97 else R.randrange(256)])
    )
    for _ in range(ns):
        prn = R.randint(1, 32) if R.random() < 0.95 else R.choice([0, 33, 200])
        f1 = R.choice(
            [0x71, 0x71, 0x51, 0x41, 0x40, 0x01, 0x73, 0x75, R.randrange(256)]
        )
        f2 = R.randrange(8)
        if rif & 1:
            pay += bytes([prn, f1, f2, R.randrange(90)]) + B("h", R.randrange(360))
            if f1 & 0x40:
                pay += bytes([R.randrange(256)]) + B(
                    "ddf", rv(2e7, 3e7), rv(-1e9, 1e9), rv(-5e3, 5e3)
                )
            if f1 & 1:
                pay += bytes([R.randrange(256)]) + B("df", rv(-1e9, 1e9), rv(-10, 10))
            if rif & 2:
                pay += bytes(R.getrandbits(8) for _ in range(3))
        else:
            pay += bytes([prn, f1, f2, 1 if R.random() < 0.98 else 0]) + B(
                "hh", R.randrange(90), R.randrange(360)
            )
            if f1 & 0x40:
                pay += B(
                    "ddddd", rv(30, 55), rv(2e7, 3e7), rv(-1e9, 1e9), rv(-5e3, 5e3), 0.0
                )
            if f1 & 1:
                pay += B("ddd", rv(30, 55), rv(-1e9, 1e9), rv(-10, 10))
            if rif & 2:
                pay += bytes(4) + B("d", rv(-5e3, 5e3))
    if R.random() < 0.03:
        pay = pay[: R.randrange(17, len(pay) + 1)]
    rawdata(0, bytes(pay), rif)
    r = R.random()
    if r < 0.1:
        d = bytearray(
            bytes([1, R.randint(1, 32) if R.random() < 0.95 else R.choice([0, 40])])
            + B(
                "HHBB",
                week if R.random() < 0.9 else week + R.choice([1, -1, 5]),
                R.choice([10, 20, 250, 500, 760, 1015, 1, 2]),
                0,
                R.choice([10, 20, 1, 2]),
            )
        )
        d += B("iiI", int(tow / 1000), R.randrange(604800), R.randrange(604800))
        d += B("19d", *[rv(-1, 1) for _ in range(19)]) + B("I", R.getrandbits(32))
        if R.random() < 0.05:
            d = d[: R.randrange(100, len(d))]
        pkt(0x55, d)
    elif r < 0.14:
        pkt(
            0x55,
            bytes([3, 0])
            + B("12d", *[rv(-1e-7, 1e-7) for _ in range(12)])
            + bytes(R.choice([27, 27, 10])),
        )
    elif r < 0.17:
        pkt(
            0x55,
            bytes([R.choice([9, 11, 14, 21, 0, 2, 30]), R.randint(1, 30)])
            + bytes(R.getrandbits(8) for _ in range(R.randrange(0, 200))),
        )
    elif r < 0.25:
        recs = [gsof_time() for _ in range(R.randint(0, 2))]
        if R.random() < 0.3:
            recs.append(
                (
                    3,
                    B("ddd", rv(-6e6, 6e6), rv(-6e6, 6e6), rv(-6e6, 6e6))
                    + bytes(R.choice([0, 0, 3])),
                )
            )
        if R.random() < 0.2:
            recs.append((15, B("I", R.getrandbits(32)) + bytes(R.choice([11, 11, 3]))))
        if R.random() < 0.2:
            recs.append(
                (
                    R.choice([2, 8, 9, 27, 33, 99]),
                    bytes(R.getrandbits(8) for _ in range(R.randrange(0, 120))),
                )
            )
        R.shuffle(recs)
        genout(recs)
    elif r < 0.28:
        p = (
            bytes([R.choice([7, 7, 3])])
            + B("hi", week, int(tow) + 7)
            + bytes(R.randrange(0, 20))
        )
        rawdata(7, p, 0)
    elif r < 0.3:
        rawdata(
            R.choice([1, 2, 6]),
            bytes(R.getrandbits(8) for _ in range(R.randrange(0, 60))),
            0,
        )
    if R.random() < 0.03:
        out.extend(bytes(R.getrandbits(8) for _ in range(R.randrange(1, 40))))
    if R.random() < 0.01:
        pkt(
            R.choice([0x41, 0x56]),
            bytes(R.getrandbits(8) for _ in range(R.randrange(0, 20))),
        )
open(sys.argv[1], "wb").write(out)
