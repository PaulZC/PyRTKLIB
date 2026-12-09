"""
pyrtklib.rtklib.rcv

Receiver dependent raw data decoders: one module per rcv/*.c file of
rtklibexplorer RTKLIB 2.5.1 (BSD-2-Clause).  They are loaded on demand by
``pyrtklib.rtklib.rcvraw``.
"""

import re as _re


def scan_float(s: str, key: str, default):
    """sscanf(strstr(s,key),"key%lf") equivalent (default if absent/invalid)"""
    k = s.find(key)
    if k < 0:
        return default
    m = _re.match(r"\s*[+-]?(\d+\.?\d*([eE][+-]?\d+)?|\.\d+([eE][+-]?\d+)?)",
                  s[k + len(key):])
    return float(m.group(0)) if m else default


def scan_int(s: str, key: str, default):
    """sscanf(strstr(s,key),"key%d") equivalent"""
    k = s.find(key)
    if k < 0:
        return default
    m = _re.match(r"\s*[+-]?\d+", s[k + len(key):])
    return int(m.group(0)) if m else default


def fgetc(fp) -> int:
    """fgetc() on an rtcm.CFile (-1 at EOF)"""
    if fp.pos >= len(fp.data):
        return -1
    c = fp.data[fp.pos]
    fp.pos += 1
    return c


def fread(fp, n: int) -> bytes:
    """fread() on an rtcm.CFile (may return fewer bytes at EOF)"""
    b = fp.data[fp.pos:fp.pos + n]
    fp.pos += len(b)
    return b
