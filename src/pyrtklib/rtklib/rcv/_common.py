"""
_common.py

Little helpers shared by the receiver decoders in pyrtklib.rtklib.rcv:
little-endian field readers (the U1/I1/U2/.../R8 macros of the C sources),
C integer conversions and the obsindex()/adj_utcweek() helpers that most
``rcv/*.c`` files define as static functions.

Python port for PyRTKLIB (rtklibexplorer RTKLIB 2.5.1, BSD-2-Clause).
"""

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
    """
    Get an unsigned 8-bit integer from a buffer.

    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: int
    """
    return b[p]


def I1(b, p):
    """
    Get a signed 8-bit integer from a buffer.

    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: int
    """
    v = b[p]
    return v - 256 if v > 127 else v


def U2(b, p):
    """
    Get an unsigned 16-bit integer from a buffer.

    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: int
    """
    return _u2(b, p)[0]


def I2(b, p):
    """
    Get a signed 16-bit integer from a buffer.

    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: int
    """
    return _i2(b, p)[0]


def U4(b, p):
    """
    Get an unsigned 32-bit integer from a buffer.

    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: int
    """
    return _u4(b, p)[0]


def I4(b, p):
    """
    Get a signed 32-bit integer from a buffer.

    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: int
    """
    return _i4(b, p)[0]


def R4(b, p):
    """
    Get a single precision number from a buffer.

    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: float
    """
    return _r4(b, p)[0]


def R8(b, p):
    """
    Get a double precision number from a buffer.

    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: float
    """
    return _r8(b, p)[0]


def I8(b, p):
    """
    Get a signed 64-bit integer from a buffer.

    :param bytes b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: int
    """
    return _i8(b, p)[0]


def U8(b, p):
    """
    Get an unsigned 64-bit integer from a buffer.

    :param bytes b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: int
    """
    return _u8(b, p)[0]


# big-endian readers (Javad uses little-endian, BINEX/RT17 big-endian)
def U2B(b, p):
    """
    Get a big-endian unsigned 16-bit integer from a buffer.

    :param bytes b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: int
    """
    return (b[p] << 8) | b[p + 1]


def U4B(b, p):
    """
    Get a big-endian unsigned 32-bit integer from a buffer.

    :param bytes b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: int
    """
    return struct.unpack_from(">I", b, p)[0]


def I4B(b, p):
    """
    Get a big-endian signed 32-bit integer from a buffer.

    :param bytes b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: int
    """
    return struct.unpack_from(">i", b, p)[0]


def R4B(b, p):
    """
    Get a big-endian single precision number from a buffer.

    :param bytes b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: float
    """
    return struct.unpack_from(">f", b, p)[0]


def R8B(b, p):
    """
    Get a big-endian double precision number from a buffer.

    :param bytes b: data buffer
    :param int p: offset of the field in the buffer
    :return: value
    :rtype: float
    """
    return struct.unpack_from(">d", b, p)[0]


def i32(v: int) -> int:
    """
    Wrap an integer to a signed 32-bit integer.

    :param int v: value
    :return: wrapped value
    :rtype: int
    """
    v &= 0xFFFFFFFF
    return v - 0x100000000 if v & 0x80000000 else v


def u32(v: int) -> int:
    """
    Wrap an integer to an unsigned 32-bit integer.

    :param int v: value
    :return: wrapped value
    :rtype: int
    """
    return v & 0xFFFFFFFF


def i16(v: int) -> int:
    """
    Wrap an integer to a signed 16-bit integer.

    :param int v: value
    :return: wrapped value
    :rtype: int
    """
    v &= 0xFFFF
    return v - 0x10000 if v & 0x8000 else v


def u8(v: int) -> int:
    """
    Wrap an integer to an unsigned 8-bit integer.

    :param int v: value
    :return: wrapped value
    :rtype: int
    """
    return v & 0xFF


def exsign(v: int, bits: int) -> int:
    """
    Extend the sign of a bit field.

    :param int v: value
    :param int bits: number of bits
    :return: signed value
    :rtype: int
    """
    v &= 0xFFFFFFFF
    if v & (1 << (bits - 1)):
        v |= (0xFFFFFFFF << bits) & 0xFFFFFFFF
    return i32(v)


def ROUND(x: float) -> int:
    """
    Round to the nearest integer (halves up).

    :param float x: input value
    :return: rounded value
    :rtype: int
    """
    return int(math.floor(x + 0.5))


def cdiv(a: int, b: int) -> int:
    """
    Integer division as in C (truncated toward zero).

    :param int a: dividend
    :param int b: divisor
    :return: quotient
    :rtype: int
    """
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b >= 0) else -q


def cmod(a: int, b: int) -> int:
    """
    Integer remainder as in C.

    :param int a: dividend
    :param int b: divisor
    :return: remainder
    :rtype: int
    """
    return a - cdiv(a, b) * b


def adj_utcweek(time, utc):
    """
    Convert the 8-bit week of the UTC parameters to the full week.

    :param gtime_t time: time
    :param list utc: UTC parameters
    """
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
    """
    Clear the frequency fields of an observation record.

    :param obsd_t d: observation record
    :param int start: first index to clear
    """
    for j in range(start, _NF):
        d.L[j] = d.P[j] = 0.0
        d.D[j] = d.SNR[j] = 0.0
        d.LLI[j] = 0
        d.code[j] = CODE_NONE


def obsindex(obs, time, sat: int) -> int:
    """
    Get the observation data index of a satellite, adding a record if it is new.

    :param obs_t obs: observation data
    :param gtime_t time: time
    :param int sat: satellite number
    :return: index (-1: buffer full)
    :rtype: int
    """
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
    """
    Get a C string from a buffer.

    :param bytearray b: data buffer
    :param int p: offset of the field in the buffer
    :param int n: maximum number of bytes
    :return: text up to the NUL character
    :rtype: str
    """
    s = bytes(b[p : p + n])
    k = s.find(b"\0")
    if k >= 0:
        s = s[:k]
    return s.decode("latin-1")


def fdiv(a: float, b: float) -> float:
    """
    Division as in C, with an infinite or NaN result for a zero divisor.

    :param float a: dividend
    :param float b: divisor
    :return: quotient
    :rtype: float
    """
    if b != 0.0:
        return a / b
    if a == 0.0 or math.isnan(a):
        return float("nan")
    return math.copysign(math.inf, a) * math.copysign(1.0, b)
