"""valid-structure navigation frames for fuzzing (shared by receivers)"""

import random, sys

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
from pyrtklib.rtklib.rtkcmn import setbitu, getbitu, rtk_crc24q
from pyrtklib.rtklib.rcvraw import test_glostr


def S(b, p, n, v):
    setbitu(b, p, n, v & ((1 << n) - 1))


class NavGen:
    def __init__(self, R):
        self.R = R

    def rb(self, n):
        return bytearray(self.R.getrandbits(8) for _ in range(n))

    def gps(self, tow=None):
        """5 subframes x 30 bytes (24 bits per word, no parity)"""
        R = self.R
        b = self.rb(150)
        tow = R.randrange(0, 100000) if tow is None else tow
        for k in range(5):
            S(b, 240 * k + 24, 17, tow + k)
            S(b, 240 * k + 43, 3, k + 1)
        if R.random() < 0.7:
            S(b, 240 * 3 + 48, 2, 1)
        if R.random() < 0.4:
            S(b, 240 * 3 + 50, 6, R.choice([56, 63, 25, 30]))
        if R.random() < 0.4:
            S(b, 240 * 4 + 50, 6, R.choice([51, 56, 5, 24]))
        if R.random() < 0.8:
            v = R.getrandbits(8)
            S(b, 240 + 48, 8, v)
            S(b, 168, 8, v)
            S(b, 696, 8, v)
        return b

    def inav_words(self, svid):
        """7 x 128-bit words (type 0..6)"""
        R = self.R
        b = self.rb(16 * 7)
        iod = R.getrandbits(10)
        for k in range(7):
            S(b, 128 * k, 6, k)
        for k in range(1, 5):
            S(b, 128 * k + 6, 10, iod)
        S(b, 128 * 4 + 16, 6, svid)
        return [b[16 * k : 16 * k + 16] for k in range(7)]

    def inav_page(self, word):
        """even/odd I/NAV page pair (8 x 32 bits) holding a 128-bit word, crc ok"""
        R = self.R
        buff = self.rb(32)
        S(buff, 0, 1, 0)
        S(buff, 1, 1, 0)
        S(buff, 128, 1, 1)
        S(buff, 129, 1, 0)
        for i in range(14):
            S(buff, 2 + 8 * i, 8, word[i])
        for i in range(14, 16):
            S(buff, 130 + 8 * (i - 14), 8, word[i])
        crc = bytearray(26)
        for i in range(15):
            S(crc, 4 + 8 * i, 8, getbitu(buff, i * 8, 8))
        for i in range(11):
            S(crc, 118 + 8 * i, 8, getbitu(buff, i * 8 + 128, 8))
        if R.random() < 0.97:
            S(buff, 210, 24, rtk_crc24q(crc, 25))
        return buff

    def fnav_pages(self, svid):
        R = self.R
        b = self.rb(31 * 6)
        iod = R.getrandbits(10)
        for k in range(6):
            S(b, 248 * k, 6, k + 1)
        S(b, 6, 6, svid)
        S(b, 12, 10, iod)
        for k in range(1, 4):
            S(b, 248 * k + 6, 10, iod)
        return [b[31 * k : 31 * k + 31] for k in range(6)]

    def bdsd1(self):
        R = self.R
        b = self.rb(38 * 5)
        sow = R.randrange(0, 600000)
        for k in range(5):
            i = 8 * 38 * k
            S(b, i + 15, 3, k + 1)
            s = sow + 6 * k
            S(b, i + 18, 8, s >> 12)
            S(b, i + 30, 12, s)
        T = R.getrandbits(17)
        S(b, 73, 9, T >> 8)
        S(b, 90, 8, T)
        S(b, 8 * 38 + 290, 2, T >> 15)
        t2 = T & 0x7FFF
        S(b, 8 * 38 * 2 + 42, 10, t2 >> 5)
        S(b, 8 * 38 * 2 + 60, 5, t2)
        if R.random() < 0.6:
            S(b, 8 * 38 * 4 + 43, 7, 10)
        return [b[38 * k : 38 * k + 38] for k in range(5)]

    def bdsd2(self):
        R = self.R
        b = self.rb(38 * 11)
        sow = R.randrange(0, 600000)
        for k in range(10):
            i = 8 * 38 * k
            S(b, i + 42, 4, k + 1)
            S(b, i + 15, 3, 1)
            s = sow if k == 0 else sow + 6 + 3 * (k - 2) if k >= 2 else sow + 3
            S(b, i + 18, 8, s >> 12)
            S(b, i + 30, 12, s)
        T = R.getrandbits(17)
        S(b, 77, 5, T >> 12)
        S(b, 90, 12, T)
        i = 8 * 38 * 6
        S(b, i + 80, 2, T >> 15)
        S(b, i + 90, 15, T)
        i = 8 * 38 * 10
        S(b, i + 15, 3, 5)
        S(b, i + 43, 7, 102)
        return [b[38 * k : 38 * k + 38] for k in range(11)]

    def irn(self):
        R = self.R
        b = self.rb(37 * 4)
        tow = R.randrange(0, 50000)
        S(b, 8, 17, tow)
        S(b, 8 + 19, 2, 0)
        S(b, 8 * 37 + 8, 17, tow + 1)
        S(b, 8 * 37 + 8 + 19, 2, 1)
        T = R.getrandbits(16)
        S(b, 90, 16, T)
        S(b, 8 * 37 + 8 + 17 + 2 + 2 + 1 + 32, 16, T)
        S(b, 8 * 37 * 2 + 30, 6, R.choice([11, 9, 26, 0]))
        S(b, 8 * 37 * 3 + 30, 6, R.choice([11, 9, 26, 0]))
        return [b[37 * k : 37 * k + 37] for k in range(4)]

    def glo_strings(self, slot):
        """strings 1..5, each 11 bytes (85 bits + pad) with valid hamming"""
        R = self.R
        out = []
        fid = self.rb(2)
        for k in range(5):
            b = self.rb(11)
            S(b, 0, 1, 0)
            S(b, 1, 4, k + 1)
            if k == 3:
                S(b, 1 + 4 + 22 + 5 + 5 + 14 + 1 + 4 + 3 + 11, 5, slot)
            if R.random() < 0.95:
                for v in range(256):
                    S(b, 77, 8, v)
                    if test_glostr(b):
                        break
            out.append(b)
        return out
