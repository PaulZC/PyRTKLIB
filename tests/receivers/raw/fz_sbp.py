import random, struct, sys, base64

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
from pyrtklib.rtklib.rcv.swiftnav import sbp_checksum

R = random.Random(int(sys.argv[2]))  # nosec B311
JS = len(sys.argv) > 4 and sys.argv[4] == "json"
out = []


def msg(t, payload, sender=None, bad=False):
    if JS and not payload:
        payload = b"\x01"  # (C crashes on an empty JSON payload)
    if sender is None:
        sender = R.choice([0, 0x42, 0x42, 0x42, 1234])
    h = (
        bytearray(b"\x55")
        + struct.pack("<HHB", t, sender, len(payload) & 0xFF)
        + payload
    )
    crc = sbp_checksum(h, 1, len(h) - 1) ^ (1 if bad else 0)
    if JS:
        js = (
            '{"crc":%d,"length":%d,"msg_type":%d,"payload":"%s","preamble":85,"sender":%d}'
            % (crc, len(payload), t, base64.b64encode(payload).decode(), sender)
        )
        r = R.random()
        if r < 0.01:
            js = js.replace('"sender"', '"sendr"')
        elif r < 0.02:
            js = js.replace("=", "")
        elif r < 0.03:
            js = js.replace('"crc":', '"crc": -')
        out.append(js.encode() + b"\n")
    else:
        out.append(bytes(h) + struct.pack("<H", crc))


def rb(n):
    return bytes(R.getrandbits(8) for _ in range(n))


week = R.randrange(1900, 2400)
tow = R.randrange(0, 600000) * 1000
GL = list(range(0, 34)) + [59, 60, 61, 62, 63, 40, 50, 255]


def obsmsg(sender=None):
    k = R.randrange(0, 15)
    b = bytearray(
        struct.pack(
            "<IiHB",
            tow,
            R.choice([0, 0, 0, R.randint(-500000, 500000)]),
            week if R.random() < 0.97 else R.randrange(65536),
            (R.randrange(16) << 4) | R.randrange(16),
        )
    )
    for _ in range(k):
        c = R.choice(GL)
        sys_ = c
        sid = R.choice(
            [
                R.randint(1, 32),
                R.randint(1, 27),
                R.randint(1, 36),
                R.randint(120, 158),
                R.randint(193, 199),
                R.randint(1, 63),
                0,
            ]
        )
        b += struct.pack(
            "<IiBhBBBBBB",
            R.randrange(1 << 31),
            R.randint(-(2**31), 2**31 - 1),
            R.randrange(256),
            R.randint(-30000, 30000),
            R.randrange(256),
            R.randrange(256),
            R.choice([R.randrange(16), R.randrange(256)]),
            R.choice([0x0F, 0x0F, 0x0B, 0x07, 0x01, 0x8F, R.randrange(256)]),
            sid,
            c,
        )
    if R.random() < 0.03:
        b = b[: -R.randint(1, 5)]
    msg(ID["obs"], bytes(b), sender, bad=R.random() < 0.02)


ID = dict(
    obs=0x4A,
    e=0x81,
    f=0x86,
    gps=0x8A,
    bds=0x89,
    qzs=0x8E,
    gala=0x95,
    gal=0x8D,
    glod=0x88,
    glo=0x8B,
    ion=0x90,
    sbs=0x7777,
)
for s in (0, 0x42):
    obsmsg(s)
IODS = [1, 2, 3, 77]
for ep in range(int(sys.argv[3])):
    tow += R.choice([1000, 1000, 200, 0, 1])
    for _ in range(R.choice([1, 1, 2, 3])):
        obsmsg()
    r = R.random()
    if r < 0.25:
        kind = R.choice(["e", "f", "gps", "bds", "qzs", "gala", "gal", "glod", "glo"])
        L = dict(
            e=185, f=183, gps=139, bds=147, qzs=139, gala=152, gal=153, glod=120, glo=92
        )[kind]
        p = bytearray(rb(L + R.choice([0, 0, 0, 1, 5])))
        if R.random() < 0.05:
            p = p[: R.randrange(10, L)]
        prn = {
            "e": R.randint(0, 31),
            "f": R.randint(1, 32),
            "gps": R.randint(1, 32),
            "bds": R.randint(1, 63),
            "qzs": R.randint(193, 202),
            "gala": R.randint(1, 36),
            "gal": R.randint(1, 36),
            "glod": R.randint(1, 27),
            "glo": R.randint(1, 27),
        }[kind]
        if R.random() < 0.03:
            prn = R.randrange(256)
        code = {
            "e": 0,
            "f": 0,
            "gps": R.choice([0, 1, 5, 6]),
            "bds": 12,
            "qzs": 27,
            "gala": 14,
            "gal": R.choice([14, 20]),
            "glod": 3,
            "glo": 4,
        }[kind]
        if R.random() < 0.05:
            code = R.randrange(64)

        def put(fmt, off, *v):
            if off + struct.calcsize(fmt) <= len(p):
                struct.pack_into(fmt, p, off, *v)

        if kind == "e":
            put("<H", 0, prn)
        else:
            put("<BB", 0, prn, code)
        if kind in ("glod", "glo"):
            put("<IH", 2, R.randrange(604800), week)
            put("<B", 119 if kind == "glod" else 91, R.choice(IODS))
            put("<B", 118 if kind == "glod" else 90, R.randrange(15))
            if R.random() < 0.7:
                if kind == "glo":
                    put("<f", 8, R.uniform(0, 20))
                else:
                    put("<d", 8, R.uniform(0, 20))
        else:
            q = (
                -2 if kind != "e" else 0
            )  # field offsets relative to buff+4 (or +6 for dep_e)
            put(
                "<IH",
                4 + q,
                R.randrange(604800),
                week if R.random() < 0.95 else R.randrange(65536),
            )
            if kind in ("e", "f"):
                put("<d", 10 + q, R.uniform(0, 30))
                put("<d", 104 + q, R.uniform(5150, 5160))
                put(
                    "<IHBH",
                    176 + q,
                    R.randrange(604800),
                    week,
                    R.choice(IODS),
                    R.choice(IODS),
                )
            elif kind in ("gps", "qzs"):
                put("<f", 10 + q, R.uniform(0, 30))
                put("<d", 72 + q, R.uniform(5150, 5160))
                put(
                    "<IHBH",
                    132 + q,
                    R.randrange(604800),
                    week,
                    R.choice(IODS),
                    R.choice(IODS),
                )
            elif kind == "bds":
                put("<f", 10 + q, R.uniform(0, 30))
                put("<I", 4 + q, R.choice([R.randrange(604800), 3]))
                put(
                    "<IHBH",
                    140 + q,
                    R.randrange(604800),
                    week,
                    R.choice(IODS),
                    R.choice(IODS),
                )
            else:
                put("<f", 10 + q, R.choice([R.uniform(0, 7), -1.0, 0.3, 0.7, 1.5, 3.3]))
                put(
                    "<IHHH",
                    144 + q,
                    R.randrange(604800),
                    week,
                    R.choice(IODS),
                    R.choice(IODS),
                )
                put("<B", 156, R.choice([0, 1]))
        msg(ID[kind], bytes(p), bad=R.random() < 0.03)
    elif r < 0.3:
        msg(ID["ion"], rb(R.choice([66, 70, 20])))
    elif r < 0.37:
        msg(
            ID["sbs"],
            struct.pack(
                "<BBI",
                R.choice([R.randint(120, 158), 3]),
                R.choice([2, 2, 2, 0]),
                R.randrange(1000, 604800000),
            )
            + rb(R.choice([28, 28, 20])),
        )
    elif r < 0.4:
        msg(R.choice([0x83, 0x85, 0x1234, 0x0102]), rb(R.randrange(0, 50)))
    elif r < 0.42:
        out.append(rb(R.randrange(1, 30)) if not JS else b"garbage line\n")
open(sys.argv[1], "wb").write(b"".join(out))
