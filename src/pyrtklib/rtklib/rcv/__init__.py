"""
pyrtklib.rtklib.rcv

Receiver dependent raw data decoders: one module per ``rcv/*.c`` file of
rtklibexplorer RTKLIB 2.5.1 (BSD-2-Clause).  They are loaded on demand by
``pyrtklib.rtklib.rcvraw``.
"""

import re as _re


def scan_float(s: str, key: str, default):
    """
    Read the number that follows a key in a string.

    :param str s: text to search
    :param str key: key to search for
    :param float default: value used if the key is absent or invalid
    :return: number found, or the default
    :rtype: float
    """
    k = s.find(key)
    if k < 0:
        return default
    m = _re.match(
        r"\s*[+-]?(\d+\.?\d*([eE][+-]?\d+)?|\.\d+([eE][+-]?\d+)?)", s[k + len(key) :]
    )
    return float(m.group(0)) if m else default


def scan_int(s: str, key: str, default):
    """
    Read the integer that follows a key in a string.

    :param str s: text to search
    :param str key: key to search for
    :param int default: value used if the key is absent or invalid
    :return: integer found, or the default
    :rtype: int
    """
    k = s.find(key)
    if k < 0:
        return default
    m = _re.match(r"\s*[+-]?\d+", s[k + len(key) :])
    return int(m.group(0)) if m else default


def fgetc(fp) -> int:
    """
    Read one byte from an in-memory file, as the C fgetc().

    :param CFile fp: file object
    :return: byte value (-1: end of file)
    :rtype: int
    """
    if fp.pos >= len(fp.data):
        return -1
    c = fp.data[fp.pos]
    fp.pos += 1
    return c


def fread(fp, n: int) -> bytes:
    """
    Read bytes from an in-memory file, as the C fread().

    :param CFile fp: file object
    :param int n: number of bytes
    :return: bytes read (fewer than n at the end of the file)
    :rtype: bytes
    """
    b = fp.data[fp.pos : fp.pos + n]
    fp.pos += len(b)
    return b
