import random, sys
sys.path.insert(0, __import__('os').path.join(__import__('os').path.dirname(__import__('os').path.abspath(__file__)), '..', '..', '..', 'src'))
from pyrtklib.rtklib.rtkcmn import rtk_crc24q, setbitu
R = random.Random(int(sys.argv[2])); out = bytearray()
T = list(range(1057, 1069)) + list(range(1240, 1271))
for _ in range(int(sys.argv[3])):
    igs = R.random() < .3
    n = R.randrange(8, 300)
    b = bytearray(R.getrandbits(8) for _ in range(n + 3))
    if igs:
        setbitu(b, 0, 12, 4076); setbitu(b, 12, 3, R.randrange(8)); st = R.choice([21, 22, 23, 24, 25, 26, 27, 41, 42, 43, 44, 45, 46, 47, 61, 62, 63, 64, 65, 66, 67, 81, 82, 83, 84, 85, 86, 87, 101, 102, 103, 104, 105, 106, 107, 121, 122, 123, 124, 125, 126, 127, 201, 5, 28])
        setbitu(b, 15, 8, st)
        setbitu(b, 23, 20, R.randrange(604800))
        # igs head: epoch 20, udi 4, sync 1, [refd 1], iod 4, provid 16, solid 4, nsat 6
        ns = R.randrange(0, 6)
        k = st % 20
        off = 23 + 20 + 4 + 1 + (1 if k in (1, 4) else 0) + 4 + 16 + 4
        if k == 7: off = 23 + 20 + 4 + 1 + 4 + 16 + 4 + 1 + 1
        setbitu(b, off, 6, ns)
    else:
        t = R.choice(T); setbitu(b, 0, 12, t)
        glo = t in range(1063, 1069) or t == 1266
        setbitu(b, 12, 17 if glo else 20, R.randrange(86400 if glo else 604800))
        k = (t - 1057) % 6 + 1 if t < 1069 else ((t - 1240) % 6 + 1 if t < 1264 else 7)
        off = 12 + (17 if glo else 20) + 4 + 1 + (1 if k in (1, 4) else 0) + 4 + 16 + 4
        if k == 7: off = 12 + (17 if glo else 20) + 4 + 1 + 4 + 16 + 4 + 1 + 1
        if t != 1264: setbitu(b, off, 4 if t in range(1246, 1252) else 6, R.randrange(0, 6))
    fr = bytearray([0xD3, n >> 8, n & 0xFF]) + b[:n]
    crc = rtk_crc24q(fr, len(fr))
    out += fr + bytes([crc >> 16, (crc >> 8) & 0xFF, crc & 0xFF])
open(sys.argv[1], 'wb').write(out)
