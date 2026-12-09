"""
_common.py

Little helpers shared by the receiver decoders in pyrtklib.rtklib.rcv:
little-endian field readers (the U1/I1/U2/.../R8 macros of the C sources),
C integer conversions and the obsindex()/adj_utcweek() helpers that most
rcv/*.c files define as static functions.

Python port for PyRTKLIB (rtklibexplorer RTKLIB 2.5.1, BSD-2-Clause).
"""

# pylint: disable=invalid-name

import math
import struct

from pyrtklib.rtklib.rtkcmn import time2gpst
from pyrtklib.rtklib.rtklib_h import CODE_NONE, MAXOBS, NEXOBS, NFREQ

_NF = NFREQ + NEXOBS

_u2 = struct.Struct("<H").unpack_from
_i2 = struct.Struct("<h").unpack_from
_u4 = struct.Struct("<I").unpack_from
_i4 = struct.Struct("<i").unpack_from
_r4 = struct.Struct("<f").unpack_from
_r8 = struct.Struct("<d").unpack_from
_i8 = struct.Struct("<q").unpack_from
_u8 = struct.Struct("<Q").unpack_from


def U1(b, p):
    return b[p]


def I1(b, p):
    v = b[p]
    return v - 256 if v > 127 else v


def U2(b, p):
    return _u2(b, p)[0]


def I2(b, p):
    return _i2(b, p)[0]


def U4(b, p):
    return _u4(b, p)[0]


def I4(b, p):
    return _i4(b, p)[0]


def R4(b, p):
    return _r4(b, p)[0]


def R8(b, p):
    return _r8(b, p)[0]


def I8(b, p):
    return _i8(b, p)[0]


def U8(b, p):
    return _u8(b, p)[0]


# big-endian readers (Javad uses little-endian, BINEX/RT17 big-endian)
def U2B(b, p):
    return (b[p] << 8) | b[p + 1]


def U4B(b, p):
    return struct.unpack_from(">I", b, p)[0]


def I4B(b, p):
    return struct.unpack_from(">i", b, p)[0]


def R4B(b, p):
    return struct.unpack_from(">f", b, p)[0]


def R8B(b, p):
    return struct.unpack_from(">d", b, p)[0]


def i32(v: int) -> int:
    """C (int32_t) conversion"""
    v &= 0xFFFFFFFF
    return v - 0x100000000 if v & 0x80000000 else v


def u32(v: int) -> int:
    return v & 0xFFFFFFFF


def i16(v: int) -> int:
    v &= 0xFFFF
    return v - 0x10000 if v & 0x8000 else v


def u8(v: int) -> int:
    return v & 0xFF


def exsign(v: int, bits: int) -> int:
    """extend sign of a bits-wide field (C exsign)"""
    v &= 0xFFFFFFFF
    if v & (1 << (bits - 1)):
        v |= (0xFFFFFFFF << bits) & 0xFFFFFFFF
    return i32(v)


def ROUND(x: float) -> int:
    return int(math.floor(x + 0.5))


def cdiv(a: int, b: int) -> int:
    """C integer division (truncation toward zero)"""
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b >= 0) else -q


def cmod(a: int, b: int) -> int:
    """C integer remainder"""
    return a - cdiv(a, b) * b


def adj_utcweek(time, utc):
    """UTC 8-bit week -> full week (same code in several rcv/*.c)"""
    _, week = time2gpst(time)
    utc[3] += week // 256 * 256
    if utc[3] < week - 127:
        utc[3] += 256.0
    elif utc[3] > week + 127:
        utc[3] -= 256.0
    utc[5] += utc[3] / 256 * 256  # (sic) float division in C
    if utc[5] < utc[3] - 127:
        utc[5] += 256.0
    elif utc[5] > utc[3] + 127:
        utc[5] -= 256.0


def clear_obsd(d, start: int = 0):
    for j in range(start, _NF):
        d.L[j] = d.P[j] = 0.0
        d.D[j] = d.SNR[j] = 0.0
        d.LLI[j] = 0
        d.code[j] = CODE_NONE


def obsindex(obs, time, sat: int) -> int:
    """get observation data index (adds a cleared record when new)"""
    if obs.n >= MAXOBS:
        return -1
    for i in range(obs.n):
        if obs.data[i].sat == sat:
            return i
    i = obs.n
    d = obs.data[i]
    d.time = time
    d.sat = sat
    clear_obsd(d)
    obs.n += 1
    return i


def cstr(b, p: int, n: int) -> str:
    """C string of at most n bytes at b[p]"""
    s = bytes(b[p:p + n])
    k = s.find(b"\0")
    if k >= 0:
        s = s[:k]
    return s.decode("latin-1")


def fdiv(a: float, b: float) -> float:
    """IEEE division (C semantics for b == 0)"""
    if b != 0.0:
        return a / b
    if a == 0.0 or a != a:
        return float("nan")
    return math.copysign(math.inf, a) * math.copysign(1.0, b)
