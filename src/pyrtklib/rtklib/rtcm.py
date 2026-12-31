"""
rtcm.py

Python port of rtcm.c (rtklibexplorer RTKLIB 2.5.1): RTCM functions -
control structure initialisation and RTCM 3 message framing from a byte
stream or file.

RTCM 3 message generation (gen_rtcm3) uses rtcm3e.py.  The RTCM 2 input
functions (input_rtcm2, input_rtcm2f, gen_rtcm2) live in rtcm2.py with the
RTCM 2 decoder and are re-exported here.

Copyright (C) 2009-2020 T.Takasu, rtklibexplorer contributors (BSD-2-Clause).
Python port for PyRTKLIB.
"""

from pyrtklib.rtklib.rtkcmn import getbitu, rtk_crc24q, setbitu, trace
from pyrtklib.rtklib.rtklib_h import (
    MAXOBS,
    MAXPRNGLO,
    MAXSAT,
    NFE,
    RTCM3PREAMB,
    eph_t,
    geph_t,
    gtime_t,
    nav_t,
    obs_t,
    ssr_t,
    sta_t,
)


class rtcm_t:
    """RTCM control struct type."""

    def __init__(self):
        self.staid = 0
        self.stah = 0
        self.seqno = 0
        self.outtype = 0
        self.time = gtime_t()
        self.time_s = gtime_t()
        self.obs = obs_t(0)
        self.nav = nav_t()
        self.sta = sta_t()
        self.dgps = None
        self.ssr = []
        self.msg = ""
        self.msgtype = ""
        self.msmtype = [""] * 7
        self.obsflag = 0
        self.ephsat = 0
        self.ephset = 0
        self.cp = None
        self.lock = None
        self.loss = None
        self.lltime = None
        self.nbyte = 0
        self.nbyte_invalid = 0
        self.nbit = 0
        self.len = 0
        self.buff = bytearray(1200)
        self.word = 0
        self.nmsg2 = [0] * 100
        self.nmsg3 = [0] * 400
        self.opt = ""
        self.nmsg = 0
        self.msgs = [0] * 32
        self.tint = [0.0] * 32


def init_rtcm(rtcm: rtcm_t) -> int:
    """
    Initialize RTCM control struct (reallocates obs/eph buffers).

    :param rtcm_t rtcm: RTCM control struct
    :return: status (1: ok, 0: memory allocation error)
    :rtype: int
    """
    rtcm.staid = rtcm.stah = rtcm.seqno = rtcm.outtype = 0
    rtcm.time = gtime_t()
    rtcm.time_s = gtime_t()
    rtcm.sta = sta_t()
    rtcm.dgps = None
    rtcm.ssr = [ssr_t() for _ in range(MAXSAT)]
    for s_ in rtcm.ssr:
        s_.iode = -1
    rtcm.msg = rtcm.msgtype = rtcm.opt = ""
    rtcm.msmtype = [""] * 7
    rtcm.obsflag = rtcm.ephsat = 0
    rtcm.cp = [[0.0] * NFE for _ in range(MAXSAT)]
    rtcm.lock = [[0] * NFE for _ in range(MAXSAT)]
    rtcm.loss = [[0] * NFE for _ in range(MAXSAT)]
    rtcm.lltime = [[gtime_t() for _ in range(NFE)] for _ in range(MAXSAT)]
    rtcm.nbyte = rtcm.nbit = rtcm.len = 0
    rtcm.nbyte_invalid = 0
    rtcm.word = 0
    rtcm.nmsg2 = [0] * 100
    rtcm.nmsg3 = [0] * 400

    rtcm.obs = obs_t(MAXOBS)
    rtcm.nav = nav_t()  # also clears the ssr vtec
    rtcm.nav.eph = [eph_t(0, -1, -1) for _ in range(MAXSAT * 2)]
    rtcm.nav.n = rtcm.nav.nmax = MAXSAT * 2
    rtcm.nav.ns = rtcm.nav.nsmax = 0
    rtcm.nav.geph = [geph_t(0, -1) for _ in range(MAXPRNGLO)]
    rtcm.nav.ng = rtcm.nav.ngmax = MAXPRNGLO
    rtcm.nav.glo_fcn = [0] * 32
    return 1


def free_rtcm(rtcm: rtcm_t):
    """
    Free observation and ephemeris buffers.

    :param rtcm_t rtcm: RTCM control struct
    """
    rtcm.obs = obs_t(0)
    rtcm.nav.eph = []
    rtcm.nav.n = rtcm.nav.nmax = 0
    rtcm.nav.geph = []
    rtcm.nav.ng = rtcm.nav.ngmax = 0


class CFile:
    """
    Minimal in-memory file with the C getc() and seek behavior.

    It replaces a C ``FILE*`` opened with "rb" in the RTKLIB input functions.

    :param str path: path
    """

    def __init__(self, path: str):
        with open(path, "rb") as f:
            self.data = f.read()
        self.pos = 0

    def close(self):
        """Close the file (nothing to do)."""
        self.data = b""

    @property
    def size(self) -> int:
        """
        Size of the file.

        :return: number of bytes
        :rtype: int
        """
        return len(self.data)


def _rtcm3_complete(rtcm: rtcm_t) -> int:
    """message bytes complete: check parity and decode"""
    from pyrtklib.rtklib.rtcm3 import (
        decode_rtcm3,
    )

    rtcm.nbyte_invalid = rtcm.nbyte
    rtcm.nbyte = 0
    if rtk_crc24q(rtcm.buff, rtcm.len) != getbitu(rtcm.buff, rtcm.len * 8, 24):
        return 0
    rtcm.nbyte_invalid = 0
    return decode_rtcm3(rtcm)


def input_rtcm3(rtcm: rtcm_t, data: int) -> int:
    """
    Input RTCM 3 message from stream (one byte).

    :param rtcm_t rtcm: RTCM control struct
    :param int data: stream data (1 byte)
    :return: status (-1: error message, 0: no message, 1: input observation data, 2:
        input ephemeris, 5: input station pos/ant parameters, 10: input SSR messages)
    :rtype: int
    """
    if rtcm.nbyte == 0:
        if data != RTCM3PREAMB:
            return 0
        rtcm.buff[0] = data
        rtcm.nbyte = 1
        return 0
    rtcm.buff[rtcm.nbyte] = data
    rtcm.nbyte += 1
    if rtcm.nbyte == 3:
        rtcm.len = getbitu(rtcm.buff, 14, 10) + 3
    if rtcm.nbyte < 3 or rtcm.nbyte < rtcm.len + 3:
        return 0
    return _rtcm3_complete(rtcm)


def input_rtcm3f(rtcm: rtcm_t, fp: CFile) -> int:
    """
    Input an RTCM 3 message from a file.

    This is equivalent to the C byte loop: it returns 0 every 4096 bytes and -2 at the
    end of the file, and rewinds to the last preamble + 1 after a parity error. Message
    bodies are copied in bulk for speed.

    :param rtcm_t rtcm: RTCM control struct
    :param CFile fp: file pointer
    :return: status (-2: end of file, -1 and above: same as input_rtcm3())
    :rtype: int
    """
    data = fp.data
    n = len(data)
    i = 0
    while i < 4096:
        if fp.pos >= n:
            return -2
        if rtcm.nbyte == 0:
            lim = min(n, fp.pos + (4096 - i))
            k = data.find(b"\xd3", fp.pos, lim)
            if k < 0:
                i += lim - fp.pos
                fp.pos = lim
                continue
            i += k - fp.pos + 1
            fp.pos = k + 1
            rtcm.buff[0] = RTCM3PREAMB
            rtcm.nbyte = 1
            continue
        if rtcm.nbyte < 3:
            rtcm.buff[rtcm.nbyte] = data[fp.pos]
            fp.pos += 1
            i += 1
            rtcm.nbyte += 1
            if rtcm.nbyte == 3:
                rtcm.len = getbitu(rtcm.buff, 14, 10) + 3
            continue
        need = rtcm.len + 3 - rtcm.nbyte
        take = min(need, n - fp.pos, 4096 - i)
        rtcm.buff[rtcm.nbyte : rtcm.nbyte + take] = data[fp.pos : fp.pos + take]
        rtcm.nbyte += take
        fp.pos += take
        i += take
        if rtcm.nbyte < rtcm.len + 3:
            continue
        ret = _rtcm3_complete(rtcm)
        if ret:
            return ret
        if rtcm.nbyte_invalid != 0:
            fp.pos -= rtcm.nbyte_invalid - 1
            i -= rtcm.nbyte_invalid - 1
            rtcm.nbyte_invalid = 0
    return 0


def gen_rtcm3(rtcm: rtcm_t, type_: int, subtype: int, sync: int) -> int:
    """
    Generate an RTCM 3 message.

    The message is stored in rtcm.buff (rtcm.nbyte bytes with preamble, length and
    CRC-24Q).

    :param rtcm_t rtcm: RTCM control struct
    :param int type_: message type
    :param int subtype: message subtype
    :param int sync: sync flag (1: another message follows)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    from pyrtklib.rtklib.rtcm3e import (
        encode_rtcm3,
    )

    trace(4, "gen_rtcm3: type=%d subtype=%d sync=%d\n" % (type_, subtype, sync))
    rtcm.nbit = rtcm.len = rtcm.nbyte = 0
    b = rtcm.buff
    setbitu(b, 0, 8, RTCM3PREAMB)
    setbitu(b, 8, 6, 0)
    setbitu(b, 14, 10, 0)
    if not encode_rtcm3(rtcm, type_, subtype, sync):
        return 0
    i = rtcm.nbit
    while i % 8:  # padding to align 8 bit boundary
        setbitu(b, i, 1, 0)
        i += 1
    rtcm.len = i // 8
    if rtcm.len >= 3 + 1024:
        trace(2, "generate rtcm 3 message length error len=%d\n" % (rtcm.len - 3))
        rtcm.nbit = rtcm.len = 0
        return 0
    setbitu(b, 14, 10, rtcm.len - 3)  # message length without header/parity
    crc = rtk_crc24q(b, rtcm.len)
    setbitu(b, i, 24, crc)
    rtcm.nbyte = rtcm.len + 3
    return 1


def input_rtcm2(rtcm: rtcm_t, data: int) -> int:
    """
    Input RTCM 2 message from stream (see rtcm2.py).

    :param rtcm_t rtcm: RTCM control struct
    :param int data: stream data (1 byte)
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 5: station position/antenna parameters, 6: time parameter, 7: DGPS
        corrections, 9: special message)
    :rtype: int
    """
    from pyrtklib.rtklib.rtcm2 import (
        input_rtcm2 as f,
    )

    return f(rtcm, data)


def input_rtcm2f(rtcm: rtcm_t, fp: CFile) -> int:
    """
    Input RTCM 2 message from file (see rtcm2.py).

    :param rtcm_t rtcm: RTCM control struct
    :param CFile fp: file pointer
    :return: status (-2: end of file, -1 and above: same as input_rtcm2())
    :rtype: int
    """
    from pyrtklib.rtklib.rtcm2 import (
        input_rtcm2f as f,
    )

    return f(rtcm, fp)


def gen_rtcm2(rtcm: rtcm_t, type_: int, sync: int) -> int:
    """
    Generate an RTCM 2 message (not implemented in RTKLIB).

    :param rtcm_t rtcm: RTCM control struct
    :param int type_: message type
    :param int sync: sync flag (1: another message follows)
    :return: always 0
    :rtype: int
    """
    from pyrtklib.rtklib.rtcm2 import (
        gen_rtcm2 as f,
    )

    return f(rtcm, type_, sync)
