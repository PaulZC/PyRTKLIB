"""
septentrio.py

Python port of rcv/septentrio.c (rtklibexplorer RTKLIB 2.5.1): Septentrio
Binary Format (SBF) decoder for all Septentrio receivers.

Measurement blocks: MeasEpoch (v2), MeasExtra, Meas3Ranges, Meas3Doppler,
Meas3CN0HiRes, MeasEpochEnd.  Navigation pages: GPSRawCA, GPSRawL2C/L5,
GLORawCA, GALRawINAV, GALRawFNAV, GEORawL1/L5, BDSRaw, QZSRawL1CA,
NAVICRaw.  Decoded navigation: GPSNav/Alm/Ion/Utc/CNav, GLONav/Time,
GALNav/Alm/Ion/Utc, BDSNav/CNav1-3/Alm/Ion/Utc, QZSNav, GEONav and the SBAS
correction blocks.  Also ExtEvent and ReceiverSetup.

Options (raw.opt): -EPHALL -AUX1 -AUX2 -GL1W -GL1L -GL2L -RL1P -RL2C -JL1L
-JL1Z -CL1P -GALINAV -GALFNAV -NO_MEAS2 -NO_MEAS3 -RCVSTDS

The Meas3 decoder keeps its reference epoch in a byte image laid out exactly
as the C sbf_t structure (for the NFREQ and NEXOBS in use), so that the C code's
out-of-range indexing (signal index -1 and so on) gives the same results.

Copyright (C) 2013 Fabrizio Tappero, 2015 Jens Reimann, rtklibexplorer
contributors (BSD-2-Clause).  Python port for PyRTKLIB.
"""

import math
import struct

from pyrtklib.rtklib.rcv import fgetc, fread
from pyrtklib.rtklib.rcv._common import I1, I2, I4, R4, R8, U1, U2, U4, cstr
from pyrtklib.rtklib.rcvraw import (
    decode_bds_d1,
    decode_bds_d2,
    decode_frame,
    decode_gal_fnav,
    decode_gal_inav,
    decode_glostr,
    decode_irn_nav,
)
from pyrtklib.rtklib.rtkcmn import (
    adjgpsweek,
    bdt2gpst,
    bdt2time,
    code2freq,
    code2idx,
    epoch2time,
    f32,
    getbits,
    getbitu,
    gpst2time,
    pos2ecef,
    rtk_crc16,
    satno,
    satsys,
    setbitu,
    time2epoch,
    time2gpst,
    time2str,
    timeadd,
    timediff,
    trace,
)
from pyrtklib.rtklib.rtklib_h import *  # pylint: disable=wildcard-import,unused-wildcard-import
from pyrtklib.rtklib._sbas_tables import IGPBAND1, IGPBAND2

_NF = NFREQ + NEXOBS

MEAS3_SYS_MAX = 7
MEAS3_SAT_MAX = 64
MEAS3_SIG_MAX = 16

Meas3_EpochIntervals = (
    1,
    500,
    1000,
    2000,
    5000,
    10000,
    15000,
    30000,
    60000,
    120000,
    1,
    1,
    1,
    1,
    1,
    1,
)
Meas3_NavSys = (SYS_GPS, SYS_GLO, SYS_GAL, SYS_CMP, SYS_SBS, SYS_QZS, SYS_IRN)
Meas3_SVIDBase = (
    MINPRNGPS,
    MINPRNGLO,
    MINPRNGAL,
    MINPRNCMP,
    MINPRNSBS,
    MINPRNQZS,
    MINPRNIRN,
)
PRBase = (19e6, 19e6, 22e6, 20e6, 34e6, 34e6, 34e6)
Meas3_LTItoPLLTime = (
    0,
    60000,
    30000,
    15000,
    10000,
    5000,
    2000,
    1000,
    500,
    200,
    100,
    50,
    40,
    20,
    10,
    0,
)

SBF_SYNC1 = 0x24
SBF_SYNC2 = 0x40
SBF_MAXSIG = 39

ID_MEASEPOCH = 4027
ID_MEASEPOCHEXTRA = 4000
ID_MEASE3RNG = 4109
ID_MEASE3CN = 4110
ID_MEASE3DOPPLER = 4111
ID_MEASEPOCH_END = 5922
ID_GPSRAWCA = 4017
ID_GPSRAWL2C = 4018
ID_GPSRAWL5 = 4019
ID_GLORAWCA = 4026
ID_GALRAWFNAV = 4022
ID_GALRAWINAV = 4023
ID_GEORAWL1 = 4020
ID_GEORAWL5 = 4021
ID_BDSRAW = 4047
ID_QZSRAWL1CA = 4066
ID_QZSRAWL2C = 4067
ID_QZSRAWL5 = 4068
ID_IRNSSRAW = 4093
ID_GPSNAV = 5891
ID_GPSALM = 5892
ID_GPSION = 5893
ID_GPSUTC = 5894
ID_GPSCNAV = 4042
ID_GPSCNAV2 = 4258
ID_GLONAV = 4004
ID_GLOTIME = 4036
ID_GALNAV = 4002
ID_GALALM = 4003
ID_GALION = 4030
ID_GALUTC = 4031
ID_BDSNAV = 4081
ID_BDSCNAV1 = 4251
ID_BDSCNAV2 = 4252
ID_BDSCNAV3 = 4253
ID_BDSALM = 4119
ID_BDSION = 4120
ID_BDSUTC = 4121
ID_QZSSNAV = 4095
ID_GEOMT00 = 5925
ID_GEOPRNMASK = 5926
ID_GEOFASTCORR = 5927
ID_GEOINTEGRITY = 5928
ID_GEOFASTCORRDEGR = 5929
ID_GEONAV = 5896
ID_GEOIGPMASK = 5931
ID_GEOLONGTERMCOR = 5932
ID_GEOIONODELAY = 5933
ID_EXTEVENT = 5924
ID_RXSETUP = 5902


# C memory layout (x86-64 / Win64, any NFREQ and NEXOBS) -----------------------
def _al(n, a):
    return (n + a - 1) // a * a


# obsd_t: time(16) sat rcv freq LLI[NF] code[NF] | L[NF] P[NF] D[NF] SNR[NF]
# Lstd[NF] Pstd[NF] | 24 bytes of further members
_O_LLI = 19
_O_CODE = _O_LLI + _NF
_O_L = _al(_O_CODE + _NF, 8)
_O_P = _O_L + 8 * _NF
_O_D = _O_P + 8 * _NF
_O_SNR = _O_D + 4 * _NF
_O_LSTD = _O_SNR + 4 * _NF
_O_PSTD = _O_LSTD + 4 * _NF
_OBSD_SIZE = _al(_O_PSTD + 4 * _NF, 8) + 24
_OBSD_OFF = {
    "freq": (18, "B"),
    "LLI": (_O_LLI, "B"),
    "code": (_O_CODE, "B"),
    "L": (_O_L, "d"),
    "P": (_O_P, "d"),
    "D": (_O_D, "f"),
    "SNR": (_O_SNR, "f"),
    "Lstd": (_O_LSTD, "f"),
    "Pstd": (_O_PSTD, "f"),
}
_SZ = {"B": 1, "b": 1, "H": 2, "h": 2, "I": 4, "i": 4, "q": 8, "Q": 8, "d": 8, "f": 4}
_NSV = 7 * 64  # MEAS3_SYS_MAX * MEAS3_SAT_MAX
_REF = 16 + 2048 * 4  # offsetof(sbf_t, meas3_refEpoch)
_REF_OBS = _REF + 8  # obsData[7][64]
_REF_SIGIDX = _REF_OBS + _NSV * _OBSD_SIZE  # signalIdx[7][64][16]
_REF_SLAVE = _REF_SIGIDX + _NSV * 16  # slaveSignalMask[7][64]
_REF_PRRATE = _REF_SLAVE + _NSV * 4  # prRate[7][64]
_REF_LOCKT = _REF_PRRATE + _NSV * 2  # lockt[7][64][NF]
_REF_HDR = (
    _REF_LOCKT + _NSV * _NF * 5
)  # (after halfc[7][64][NF]) constellationHeader[7][32]
_REF_SIZE = _al(_REF_HDR + 7 * 32 - _REF, 8)
_FREQ_ASSIGN = _REF + _REF_SIZE  # meas3_freqAssignment[7][64][16]
_SBF_SIZE = _FREQ_ASSIGN + _NSV * 16


class sbf_t:
    """SBF decoder state (C sbf_t)."""

    def __init__(self):
        self.current_time = gtime_t()
        self.meas2_channelAssignment = [0] * 2048
        self.mem = bytearray(_SBF_SIZE)  # byte image of the C struct


def free_sbf(raw):
    """
    Free the SBF dependent private storage.

    :param raw_t raw: receiver raw data control struct
    """
    if raw.format != STRFMT_SEPT:
        return
    raw.rcv_data = None


def init_sbf(raw) -> int:
    """
    Initialize the SBF dependent private storage.

    :param raw_t raw: receiver raw data control struct
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    if raw.format != STRFMT_SEPT:
        return 0
    raw.rcv_data = sbf_t()
    return 1


def _sq(v):
    return v * v


# byte image accessors ---------------------------------------------------------
def _mget(mem, off, t):
    if off < 0 or off + _SZ[t] > len(mem):
        return 0
    return struct.unpack_from("<" + t, mem, off)[0]


def _mset(mem, off, t, v):
    if off < 0 or off + _SZ[t] > len(mem):
        return
    if t == "B":
        v = int(v) & 0xFF
    struct.pack_into("<" + t, mem, off, v)


def _obsd_pack(d) -> bytearray:
    b = bytearray(_OBSD_SIZE)
    struct.pack_into(
        "<qdBBB",
        b,
        0,
        d.time.time,
        d.time.sec,
        d.sat & 0xFF,
        d.rcv & 0xFF,
        d.freq & 0xFF,
    )
    for i in range(_NF):
        b[_O_LLI + i] = d.LLI[i] & 0xFF
        b[_O_CODE + i] = d.code[i] & 0xFF
        struct.pack_into("<d", b, _O_L + 8 * i, d.L[i])
        struct.pack_into("<d", b, _O_P + 8 * i, d.P[i])
        struct.pack_into("<f", b, _O_D + 4 * i, d.D[i])
        struct.pack_into("<f", b, _O_SNR + 4 * i, d.SNR[i])
        struct.pack_into("<f", b, _O_LSTD + 4 * i, d.Lstd[i])
        struct.pack_into("<f", b, _O_PSTD + 4 * i, d.Pstd[i])
    return b


def _obsd_unpack(d, b):
    d.freq = b[18]
    for i in range(_NF):
        d.LLI[i] = b[_O_LLI + i]
        d.code[i] = b[_O_CODE + i]
        d.L[i] = struct.unpack_from("<d", b, _O_L + 8 * i)[0]
        d.P[i] = struct.unpack_from("<d", b, _O_P + 8 * i)[0]
        d.D[i] = struct.unpack_from("<f", b, _O_D + 4 * i)[0]
        d.SNR[i] = struct.unpack_from("<f", b, _O_SNR + 4 * i)[0]
        d.Lstd[i] = struct.unpack_from("<f", b, _O_LSTD + 4 * i)[0]
        d.Pstd[i] = struct.unpack_from("<f", b, _O_PSTD + 4 * i)[0]


def oget(d, fld, i):
    """
    Read an observation field, with the C result for an index out of range.

    :param obsd_t d: observation record
    :param str fld: name of the obsd_t field
    :param int i: index
    :return: field value
    :rtype: float
    """
    if 0 <= i < _NF:
        return getattr(d, fld)[i]
    off, t = _OBSD_OFF[fld]
    return _mget(_obsd_pack(d), off + i * _SZ[t], t)


def oset(d, fld, i, v):
    """
    Write an observation field, rounding float fields to single precision.

    :param obsd_t d: observation record
    :param str fld: name of the obsd_t field
    :param int i: index
    :param float v: value
    """
    off, t = _OBSD_OFF[fld]
    if 0 <= i < _NF:
        if t == "f":
            v = f32(v)
        elif t == "B":
            v = int(v) & 0xFF
        getattr(d, fld)[i] = v
        return
    b = _obsd_pack(d)
    _mset(b, off + i * _SZ[t], t, v)
    _obsd_unpack(d, b)


def _ref_obs(ns, sv, fld, i):
    off, t = _OBSD_OFF[fld]
    return _REF_OBS + (ns * 64 + sv) * _OBSD_SIZE + off + i * _SZ[t], t


def rget(sbf, ns, sv, fld, i):
    """
    Read a field of the Meas3 reference epoch.

    :param sbf_t sbf: SBF decoder memory
    :param int ns: navigation system index
    :param int sv: satellite index
    :param str fld: field name
    :param int i: index
    :return: field value
    :rtype: float
    """
    off, t = _ref_obs(ns, sv, fld, i)
    return _mget(sbf.mem, off, t)


def rset(sbf, ns, sv, fld, i, v):
    """
    Write a field of the Meas3 reference epoch.

    :param sbf_t sbf: SBF decoder memory
    :param int ns: navigation system index
    :param int sv: satellite index
    :param str fld: field name
    :param int i: index
    :param float v: value
    """
    off, t = _ref_obs(ns, sv, fld, i)
    _mset(sbf.mem, off, t, v)


def _u32(v) -> int:
    try:
        return int(v) & 0xFFFFFFFF
    except (ValueError, OverflowError):
        return 0


def ref_lockt(sbf, ns, sv, i):
    """
    Read a lock time of the Meas3 reference epoch.

    :param sbf_t sbf: SBF decoder memory
    :param int ns: navigation system index
    :param int sv: satellite index
    :param int i: index
    :return: lock time
    :rtype: int
    """
    return _mget(sbf.mem, _REF_LOCKT + ((ns * 64 + sv) * _NF + i) * 4, "I")


def ref_lockt_set(sbf, ns, sv, i, v):
    """
    Write a lock time of the Meas3 reference epoch.

    :param sbf_t sbf: SBF decoder memory
    :param int ns: navigation system index
    :param int sv: satellite index
    :param int i: index
    :param float v: value
    """
    _mset(sbf.mem, _REF_LOCKT + ((ns * 64 + sv) * _NF + i) * 4, "I", _u32(v))


def raw_lockt(raw, s, i):
    """
    Read raw.lockt[s][i], with the C result for an index out of range.

    :param raw_t raw: receiver raw data control struct
    :param int s: satellite index
    :param int i: signal index
    :return: lock time
    :rtype: float
    """
    f = s * _NF + i
    if f >= 0:
        return raw.lockt[f // _NF][f % _NF]
    off = 380 + f * 8  # memory before lockt[] is the end of subfrm[]
    return struct.unpack_from("<d", raw.subfrm[MAXSAT - 1], off)[0] if off >= 0 else 0.0


def raw_lockt_set(raw, s, i, v):
    """
    Write raw.lockt[s][i], as C does for an index out of range.

    :param raw_t raw: receiver raw data control struct
    :param int s: satellite index
    :param int i: signal index
    :param float v: value
    """
    f = s * _NF + i
    if f >= 0:
        raw.lockt[f // _NF][f % _NF] = v
        return
    off = 380 + f * 8
    if off >= 0:
        struct.pack_into("<d", raw.subfrm[MAXSAT - 1], off, float(v))


def fa_get(sbf, ns, sv, k):
    """
    Read a GLONASS frequency number of the Meas3 data.

    :param sbf_t sbf: SBF decoder memory
    :param int ns: navigation system index
    :param int sv: satellite index
    :param int k: index of the frequency number
    :return: frequency number
    :rtype: int
    """
    v = _mget(sbf.mem, _FREQ_ASSIGN + (ns * 64 + sv) * 16 + k, "B")
    return v - 256 if v > 127 else v


def fa_set(sbf, ns, sv, k, v):
    """
    Write a GLONASS frequency number of the Meas3 data.

    :param sbf_t sbf: SBF decoder memory
    :param int ns: navigation system index
    :param int sv: satellite index
    :param int k: index of the frequency number
    :param int v: value
    """
    _mset(sbf.mem, _FREQ_ASSIGN + (ns * 64 + sv) * 16 + k, "B", v)


def _fdiv(a: float, b: float) -> float:
    """IEEE division (C semantics for b == 0)"""
    if b != 0.0:
        return a / b
    if a == 0.0 or math.isnan(a):
        return math.nan
    return math.copysign(math.inf, a) * math.copysign(1.0, b)


# common helpers -----------------------------------------------------------------
def sbf_checksum(buff, len_: int) -> int:
    """
    SBF checksum calculation.

    :param bytearray buff: data buffer
    :param int len_: length
    :return: checksum
    :rtype: int
    """
    return rtk_crc16(buff, len_)


def bitcnt(b: int) -> int:
    """
    Count number of bits set in byte.

    :param int b: byte value
    :return: number of bits set
    :rtype: int
    """
    return bin(b & 0xFF).count("1")


def svid2sat(svid: int) -> int:
    """
    Satellite ID of an SBF block to satellite number.

    :param int svid: satellite ID of the receiver protocol
    :return: satellite number (0: error)
    :rtype: int
    """
    if svid == 0:
        return 0
    if svid <= 37:
        return satno(SYS_GPS, svid)
    if svid <= 61:
        return satno(SYS_GLO, svid - 37)
    if svid <= 62:
        return 0
    if svid <= 68:
        return satno(SYS_GLO, svid - 38)
    if svid <= 70:
        return 0
    if svid <= 106:
        return satno(SYS_GAL, svid - 70)
    if svid <= 119:
        return 0
    if svid <= 140:
        return satno(SYS_SBS, svid)
    if svid <= 180:
        return satno(SYS_CMP, svid - 140)
    if svid <= 190:
        return satno(SYS_QZS, svid - 180 + 192)
    if svid <= 197:
        return satno(SYS_IRN, svid - 190)
    if svid <= 215:
        return satno(SYS_SBS, svid - 57)
    if svid <= 222:
        return satno(SYS_IRN, svid - 208)
    if svid <= 245:
        return satno(SYS_CMP, svid - 182)
    return 0


sig_tbl = (
    (SYS_GPS, CODE_L1C),
    (SYS_GPS, CODE_L1W),
    (SYS_GPS, CODE_L2W),
    (SYS_GPS, CODE_L2L),
    (SYS_GPS, CODE_L5Q),
    (SYS_GPS, CODE_L1L),
    (SYS_QZS, CODE_L1C),
    (SYS_QZS, CODE_L2L),
    (SYS_GLO, CODE_L1C),
    (SYS_GLO, CODE_L1P),
    (SYS_GLO, CODE_L2P),
    (SYS_GLO, CODE_L2C),
    (SYS_GLO, CODE_L3Q),
    (SYS_CMP, CODE_L1P),
    (SYS_CMP, CODE_L5P),
    (SYS_IRN, CODE_L5A),
    (0, 0),
    (SYS_GAL, CODE_L1C),
    (0, 0),
    (SYS_GAL, CODE_L6C),
    (SYS_GAL, CODE_L5Q),
    (SYS_GAL, CODE_L7Q),
    (SYS_GAL, CODE_L8Q),
    (0, 0),
    (SYS_SBS, CODE_L1C),
    (SYS_SBS, CODE_L5I),
    (SYS_QZS, CODE_L5Q),
    (SYS_QZS, CODE_L6L),
    (SYS_CMP, CODE_L2I),
    (SYS_CMP, CODE_L7I),
    (SYS_CMP, CODE_L6I),
    (0, 0),
    (SYS_QZS, CODE_L1L),
    (SYS_QZS, CODE_L1Z),
    (SYS_CMP, CODE_L7D),
    (0, 0),
    (SYS_IRN, CODE_L9A),
    (SYS_IRN, 0),
    (SYS_QZS, CODE_L1E),
    (SYS_QZS, CODE_L5P),
)

_N = CODE_NONE
Meas3SigIdx2SignalType_Default = (
    (CODE_L1C, CODE_L2L, CODE_L5Q, CODE_L1W, CODE_L2W, CODE_L1L) + (_N,) * 10,
    (CODE_L1C, CODE_L2C, CODE_L1P, CODE_L2P, CODE_L3Q) + (_N,) * 11,
    (CODE_L1C, CODE_L5Q, CODE_L7Q, CODE_L6C, CODE_L8Q) + (_N,) * 11,
    (CODE_L2I, CODE_L7I, CODE_L6I, CODE_L1P, CODE_L5P, CODE_L7D) + (_N,) * 10,
    (CODE_L1C, CODE_L5I) + (_N,) * 14,
    (CODE_L1C, CODE_L2L, CODE_L5Q, CODE_L6L, CODE_L1L, CODE_L1Z, CODE_L5P, CODE_L1E)
    + (_N,) * 8,
    (CODE_L5A, CODE_L1E, CODE_L9A) + (_N,) * 13,
)


def sigPriority(sys: int, idx: int, opt: str, code: int) -> int:
    """
    Check the code priority and get the frequency index.

    :param int sys: satellite system (``SYS_???``)
    :param int idx: frequency index
    :param str opt: receiver or file dependent options
    :param int code: observation code (``CODE_???``)
    :return: frequency index (-1: not used)
    :rtype: int
    """
    nex = NEXOBS
    if sys == SYS_GPS:
        if "-GL1W" in opt and idx == 0:
            return 0 if code == CODE_L1W else -1
        if "-GL1L" in opt and idx == 0:
            return 0 if code == CODE_L1L else -1
        if "-GL2L" in opt and idx == 1:
            return 1 if code == CODE_L2L else -1
        if code == CODE_L1W:
            return -1 if nex < 1 else NFREQ
        if code == CODE_L2L:
            return -1 if nex < 2 else NFREQ + 1
        if code == CODE_L1L:
            return -1 if nex < 3 else NFREQ + 2
    elif sys == SYS_GLO:
        if "-RL1P" in opt and idx == 0:
            return 0 if code == CODE_L1P else -1
        if "-RL2C" in opt and idx == 1:
            return 1 if code == CODE_L2C else -1
        if code == CODE_L1P:
            return -1 if nex < 1 else NFREQ
        if code == CODE_L2C:
            return -1 if nex < 2 else NFREQ + 1
    elif sys == SYS_QZS:
        if "-JL1L" in opt and idx == 0:
            return 0 if code == CODE_L1L else -1
        if "-JL1Z" in opt and idx == 0:
            return 0 if code == CODE_L1Z else -1
        if code == CODE_L1L:
            return -1 if nex < 1 else NFREQ
        if code == CODE_L1Z:
            return -1 if nex < 2 else NFREQ + 1
    elif sys == SYS_CMP:
        if "-CL1P" in opt and idx == 0:
            return 0 if code == CODE_L1P else -1
        if code == CODE_L1P:
            return -1 if nex < 1 else NFREQ
    return idx if idx < NFREQ + nex else -1


def meas2_sig2idx(sat: int, sig: int, opt: str):
    """
    Convert a signal number to frequency index and code.

    :param int sat: satellite number
    :param int sig: signal number
    :param str opt: receiver or file dependent options
    :return: (frequency index (-1: not used), code (None: not assigned))
    :rtype: tuple or None
    """
    sys = satsys(sat)[0]
    if sig < 0 or sig > SBF_MAXSIG or sig_tbl[sig][0] != sys:
        return -1, None
    code = sig_tbl[sig][1]
    idx = code2idx(sys, code)
    return sigPriority(sys, idx, opt, code), code


def meas3_sig2idx(sbf_navsys: int, sig: int, opt: str, sigTable):
    """
    Signal number to freq-index and code for meas3 data.

    :param int sbf_navsys: Meas3 navigation system index
    :param int sig: signal number
    :param str opt: receiver or file dependent options
    :param list sigTable: signal table
    :return: (frequency index (-1: not used), code (None: not assigned))
    :rtype: tuple or None
    """
    if sig < 0 or sig >= MEAS3_SIG_MAX:
        return -1, None
    if sbf_navsys < 0 or sbf_navsys >= MEAS3_SYS_MAX:
        return -1, None
    code = sigTable[sig]
    idx = code2idx(Meas3_NavSys[sbf_navsys], code)
    return sigPriority(Meas3_NavSys[sbf_navsys], idx, opt, code), code


def init_obsd(time, sat: int, d):
    """
    Initialize obs data fields.

    :param gtime_t time: time
    :param int sat: satellite number
    :param obsd_t d: observation record
    """
    d.time = time
    d.sat = sat & 0xFF
    for i in range(_NF):
        d.L[i] = d.P[i] = 0.0
        d.D[i] = d.SNR[i] = 0.0
        d.Lstd[i] = d.Pstd[i] = 0.0
        d.LLI[i] = 0
        d.code[i] = CODE_NONE


def adj_utcweek(time, utc, k=0):
    """
    Convert the 8-bit week of the UTC parameters to the full week.

    :param gtime_t time: time
    :param list utc: UTC parameters
    :param int k: index of the week in utc
    """
    if utc[k] >= 256.0:
        return
    _, week = time2gpst(time)
    utc[k] += (week // 256) * 256
    if utc[k] < week - 128:
        utc[k] += 256.0
    elif utc[k] > week + 128:
        utc[k] -= 256.0


def _i16(v):
    v &= 0xFFFF
    return v - 0x10000 if v & 0x8000 else v


def _adjust_WN(ref_WN: int, WN: int, mod: int) -> int:
    offset = _i16((ref_WN % mod) - WN)
    if offset > mod // 2:
        offset -= mod
    if offset < -(mod // 2 - 1):
        offset += mod
    return (ref_WN + offset) & 0xFFFF


def adjust_WN8(ref_WN, WN):
    """
    Convert 8-bit week -> full week.

    :param int ref_WN: reference week number
    :param int WN: truncated week number
    :return: full week number
    :rtype: int
    """
    return _adjust_WN(ref_WN & 0xFFFF, WN & 0xFF, 256)


def adjust_WN10(ref_WN, WN):
    """
    Convert 10-bit week -> full week.

    :param int ref_WN: reference week number
    :param int WN: truncated week number
    :return: full week number
    :rtype: int
    """
    return _adjust_WN(ref_WN & 0xFFFF, WN & 0xFFFF, 1024)


def adjust_WN12(ref_WN, WN):
    """
    Convert 12-bit week -> full week.

    :param int ref_WN: reference week number
    :param int WN: truncated week number
    :return: full week number
    :rtype: int
    """
    return _adjust_WN(ref_WN & 0xFFFF, WN & 0xFFFF, 4096)


def adjust_WN14(ref_WN, WN):
    """
    Convert 14-bit week -> full week.

    :param int ref_WN: reference week number
    :param int WN: truncated week number
    :return: full week number
    :rtype: int
    """
    return _adjust_WN(ref_WN & 0xFFFF, WN & 0xFFFF, 8192)


def adjday(time, tod: float):
    """
    Adjust daily rollover of time.

    :param gtime_t time: time
    :param float tod: time of day (s)
    :return: time with the day adjusted
    :rtype: gtime_t
    """
    ep = time2epoch(time)
    tod_p = ep[3] * 3600.0 + ep[4] * 60.0 + ep[5]
    if tod < tod_p - 43200.0:
        tod += 86400.0
    elif tod > tod_p + 43200.0:
        tod -= 86400.0
    ep[3] = ep[4] = ep[5] = 0.0
    return timeadd(epoch2time(ep), tod)


def _set_eph(raw, eph, sat, set_=0):
    eph.sat = sat
    raw.nav.eph[sat - 1 + MAXSAT * set_] = eph
    raw.ephsat = sat
    raw.ephset = set_
    return 2


# measurement blocks ----------------------------------------------------------
def flushobuf(raw) -> int:
    """
    Flush observation data buffer.

    :param raw_t raw: receiver raw data control struct
    :return: 1 if observation data is ready, otherwise 0
    :rtype: int
    """
    trace(3, "flushobuf: n=%d\n" % raw.obuf.n)
    n = 0
    i = 0
    while i < raw.obuf.n and i < MAXOBS:
        d = raw.obuf.data[i]
        i += 1
        if not satsys(d.sat)[0]:
            continue
        if d.time.time == 0:
            continue
        raw.obs.data[n] = d.copy()
        n += 1
    raw.obs.n = n
    for d in raw.obuf.data[:MAXOBS]:
        d.time = gtime_t()
        for j in range(_NF):
            d.L[j] = d.P[j] = 0.0
            d.D[j] = d.SNR[j] = 0.0
            d.Lstd[j] = d.Pstd[j] = 0.0
            d.LLI[j] = 0
            d.code[j] = CODE_NONE
    for i in range(MAXSAT):
        raw.prCA[i] = raw.dpCA[i] = 0.0
    return 1 if n > 0 else 0


def _ant_sel(opt: str) -> int:
    if "-AUX1" in opt:
        return 1
    if "-AUX2" in opt:
        return 2
    return 0


def decode_measepoch(raw) -> int:
    """
    Decode SBF MeasEpoch (v2).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    sbf = raw.rcv_data
    b = raw.buff
    p = 14
    ret = 0
    if timediff(raw.time, sbf.current_time) > 0:
        sbf.current_time = raw.time
        ret = flushobuf(raw)
    if "-NO_MEAS2" in raw.opt:
        return ret
    ant_sel = _ant_sel(raw.opt)
    if raw.len < 20:
        trace(2, "sbf measepoch length error: len=%d\n" % raw.len)
        return ret if ret else -1
    n1 = U1(b, p)
    len1 = U1(b, p + 1)
    len2 = U1(b, p + 2)
    if U1(b, p + 3) & 0x80:
        trace(2, "sbf measepoch scrambled\n")
        return ret if ret else -1
    sbf.meas2_channelAssignment = [-1] * 2048
    if raw.outtype:
        raw.msgtype += " nsat=%d" % n1
    n = 0
    i = 0
    p += 6
    obuf = raw.obuf.data
    while i < n1 and n < MAXOBS and p + 20 <= raw.len:
        i += 1
        chn = U1(b, p)
        ant = U1(b, p + 1) >> 5
        sig = U1(b, p + 1) & 0x1F
        svid = U1(b, p + 2)
        info = U1(b, p + 18)
        n2 = U1(b, p + 19)
        fcn = 0
        if sig == 31:
            sig = (info >> 3) + 32
        elif 8 <= sig <= 11:
            fcn = (info >> 3) - 8
        obuf[n].freq = (fcn + 7) & 0xFF
        if ant != ant_sel:
            trace(3, "sbf measepoch ant error: svid=%d ant=%d\n" % (svid, ant))
            p += len1 + len2 * n2
            continue
        sat = svid2sat(svid)
        if not sat:
            trace(3, "sbf measepoch svid error: svid=%d\n" % svid)
            p += len1 + len2 * n2
            continue
        idx, code = meas2_sig2idx(sat, sig, raw.opt)
        if idx < 0:
            trace(2, "sbf measepoch sig error: sat=%d sig=%d\n" % (sat, sig))
            p += len1 + len2 * n2
            continue
        d = obuf[n]
        init_obsd(raw.time, sat, d)
        sbf.meas2_channelAssignment[chn] = n
        P1 = D1 = 0.0
        sys = satsys(sat)[0]
        freq1 = code2freq(sys, code, fcn)
        if (U1(b, p + 3) & 0x0F) != 0 or U4(b, p + 4) != 0:
            P1 = (U1(b, p + 3) & 0x0F) * 4294967.296 + U4(b, p + 4) * 0.001
            d.P[idx] = P1
        if I4(b, p + 8) != -2147483648:
            D1 = I4(b, p + 8) * 0.0001
            d.D[idx] = f32(D1)
        lock = U2(b, p + 16)
        if (
            P1 != 0.0
            and freq1 > 0.0
            and lock != 65535
            and (I1(b, p + 14) != -128 or U2(b, p + 12) != 0)
        ):
            L1 = I1(b, p + 14) * 65.536 + U2(b, p + 12) * 0.001
            d.L[idx] = P1 * freq1 / CLIGHT + L1
            LLI = (1 if lock < raw.lockt[sat - 1][idx] else 0) + (
                2 if info & (1 << 2) else 0
            )
            d.LLI[idx] = LLI
            raw.lockt[sat - 1][idx] = lock
        if U1(b, p + 15) != 255:
            S1 = U1(b, p + 15) * 0.25 + (0.0 if sig in (1, 2) else 10.0)
            d.SNR[idx] = f32(S1)
        d.code[idx] = code
        p += len1
        j = 0
        while j < n2 and p + 12 <= raw.len:
            q = p
            j += 1
            p += len2
            sig = U1(b, q) & 0x1F
            ant = U1(b, q) >> 5
            lock = U1(b, q + 1)
            info = U1(b, q + 5)
            if sig == 31:
                sig = (info >> 3) + 32
            if ant != ant_sel:
                trace(3, "sbf measepoch ant error: sat=%d ant=%d\n" % (sat, ant))
                continue
            idx, code2 = meas2_sig2idx(sat, sig, raw.opt)
            if code2 is not None:
                code = code2
            if idx < 0:
                trace(3, "sbf measepoch sig error: sat=%d sig=%d\n" % (sat, sig))
                continue
            P2 = 0.0
            freq2 = code2freq(sys, code, fcn)
            if lock != 255:
                LLI = (1 if lock < raw.lockt[sat - 1][idx] else 0) + (
                    2 if info & (1 << 2) else 0
                )
                d.LLI[idx] = LLI
                raw.lockt[sat - 1][idx] = lock
            if U1(b, q + 2) != 255:
                S2 = U1(b, q + 2) * 0.25 + (0.0 if sig in (1, 2) else 10.0)
                d.SNR[idx] = f32(S2)
            gb = getbits(b, (q + 3) * 8 + 5, 3)
            if P1 != 0.0 and (gb != -4 or U2(b, q + 6) != 0):
                P2 = P1 + gb * 65.536 + U2(b, q + 6) * 0.001
                d.P[idx] = P2
            if (
                P2 != 0.0
                and freq2 > 0.0
                and (I1(b, q + 4) != -128 or U2(b, q + 8) != 0)
            ):
                L2 = I1(b, q + 4) * 65.536 + U2(b, q + 8) * 0.001
                d.L[idx] = P2 * freq2 / CLIGHT + L2
            gd = getbits(b, (q + 3) * 8, 5)
            if (
                D1 != 0.0
                and freq1 > 0.0
                and freq2 > 0.0
                and (gd != -16 or U2(b, q + 10) != 0)
            ):
                D2 = gd * 6.5536 + U2(b, q + 10) * 0.0001
                d.D[idx] = f32(f32(D1 * freq2 / freq1) + D2)
            d.code[idx] = code
        n += 1
    raw.obuf.n = n
    return ret


def decode_measepochextra(raw) -> int:
    """
    Decode SBF MeasExtra.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    sbf = raw.rcv_data
    b = raw.buff
    p = 8
    ret = 0
    if timediff(raw.time, sbf.current_time) != 0:
        sbf.current_time = raw.time
        ret = flushobuf(raw)
    if raw.outtype:
        raw.msgtype = "SBF Measurement Data Extra"
    if "-NO_MEAS2" in raw.opt:
        return ret
    ant_sel = _ant_sel(raw.opt)
    revision = U2(b, 4) >> 13
    n_chn = U1(b, p + 6)
    sbLen = U1(b, p + 7)
    rcvstds = "-RCVSTDS" in raw.opt
    for i in range(n_chn):
        pc = p + 12 + i * sbLen
        chn = U1(b, pc)
        type_ = U1(b, pc + 1)
        if (type_ >> 5) != ant_sel:
            continue
        sig = type_ & 0x1F
        if sig == 31:
            sig = (U1(b, pc + 15) >> 3) + 32
        n = sbf.meas2_channelAssignment[chn]
        if n < 0:
            continue
        d = raw.obuf.data[n]
        sat = d.sat
        idx, _ = meas2_sig2idx(sat, sig, raw.opt)
        if idx < 0:
            trace(2, "sbf measepochextra sig error: sat=%d sig=%d\n" % (sat, sig))
            continue
        if rcvstds:
            codeVarU = U2(b, pc + 6)
            if codeVarU != 65535:
                d.Pstd[idx] = f32(math.sqrt(codeVarU / 10000.0))
            carrierVarU = U2(b, pc + 8)
            if carrierVarU != 65535:
                d.Lstd[idx] = f32(math.sqrt(carrierVarU / 1000000.0))
        if revision >= 3 and sbLen >= 16:
            misc = U1(b, pc + 15)
            d.SNR[idx] = f32(d.SNR[idx] + (misc & 0x7) * 0.03125)
    return ret


def _pr_delta(prRate: int, TOW: int, refEpochInterval: int) -> float:
    v = prRate * 64 * (TOW % refEpochInterval)
    q = abs(v) // 1000
    return (q if v >= 0 else -q) * 0.001


def decode_meas3ranges(raw) -> int:
    """
    Decode SBF Meas3Ranges.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    sbf = raw.rcv_data
    b = raw.buff
    mem = sbf.mem
    p = 8
    n = 0
    idx = 0
    ret = 0
    if timediff(raw.time, sbf.current_time) != 0:
        sbf.current_time = raw.time
        ret = flushobuf(raw)
    if "-NO_MEAS3" in raw.opt:
        return ret
    ant_sel = _ant_sel(raw.opt)
    if raw.len < 12:
        trace(2, "sbf meas3ranges length error: len=%d\n" % raw.len)
        return ret if ret else -1
    TOW = U4(b, p)
    constellations = U2(b, p + 8) & 0xFF
    misc = U1(b, p + 10)
    reserved = U1(b, p + 11)
    prrAvailable = (misc & 8) != 0
    if reserved > 31:
        trace(2, "sbf meas3ranges invalid data version: len=%d\n" % raw.len)
        return ret if ret else -1
    antennaIdx = misc & 7
    if ant_sel != antennaIdx:
        return ret
    refEpochInterval = Meas3_EpochIntervals[misc >> 4]
    isref = (TOW % refEpochInterval) == 0
    if isref:
        mem[_REF : _REF + _REF_SIZE] = bytes(_REF_SIZE)
        struct.pack_into("<I", mem, _REF, TOW)
    p += 12
    mem[_FREQ_ASSIGN : _FREQ_ASSIGN + 7 * 64 * 16] = b"\xff" * (7 * 64 * 16)
    if (
        not isref
        and _mget(mem, _REF, "I") != (TOW // refEpochInterval) * refEpochInterval
    ):
        raw.obuf.n = 0
        return ret
    opt = raw.opt
    obuf = raw.obuf.data
    for navsys in range(MEAS3_SYS_MAX):
        if not constellations & (1 << navsys):
            continue
        # constellation header: from the block or from the reference epoch
        if U1(b, p + idx) == 0:
            hb, hp = mem, _REF_HDR + navsys * 32
        else:
            hb, hp = b, p + idx
        idx_navsys = 0
        nSats = 0
        satCnt = 0
        bdsLongRange = 0
        gloFncs = [0] * 8
        satMask = 0
        BF1 = hb[hp]
        nB = BF1 & 0x7
        signalIndexMasterShort = (BF1 >> 3) & 0xF
        signalExcludedPresent = (BF1 >> 7) != 0
        idx_navsys += 1
        if nB == 7:
            nB = 8
        for i in range(nB):
            v = hb[hp + idx_navsys + i]
            satMask |= v << (i * 8)
            nSats = (nSats + bitcnt(v)) & 0xFF
        idx_navsys += nB
        if navsys == 1:
            k = (nSats + 1) // 2
            for i in range(k):
                if i < 8:
                    gloFncs[i] = hb[hp + idx_navsys + i]
            idx_navsys += k
        elif navsys == 3:
            bdsLongRange = hb[hp + idx_navsys] | (hb[hp + idx_navsys + 1] << 8)
            idx_navsys += 2
        idx_navsys &= 0xFF
        if signalExcludedPresent:
            sigExcluded = hb[hp + idx_navsys]
            idx_navsys = (idx_navsys + 1) & 0xFF
        else:
            sigExcluded = 0
        if isref:
            if idx_navsys > 23:
                trace(2, "sbf meas3ranges idx_navsys too large\n")
            dst = _REF_HDR + navsys * 32
            mem[dst : dst + idx_navsys] = b[p + idx : p + idx + idx_navsys]
        if U1(b, p + idx) == 0:
            idx += 1
        else:
            idx += idx_navsys
        sigTable = [CODE_NONE] * MEAS3_SIG_MAX
        j = 0
        for i in range(MEAS3_SIG_MAX):
            if not sigExcluded & (1 << i):
                sigTable[j] = Meas3SigIdx2SignalType_Default[navsys][i]
                j += 1
        nsys = Meas3_NavSys[navsys]
        for svid in range(MEAS3_SAT_MAX):
            if satCnt >= nSats:
                break
            if not satMask & (1 << svid):
                continue
            if n >= MAXOBS:  # (C would overrun the obs buffer)
                break
            glofnc = 0
            if navsys == 1:
                glofnc = ((gloFncs[satCnt // 2 % 8] >> (4 * (satCnt % 2))) & 0xF) - 8
            freqMaster = 0.0
            satNo = satno(nsys, Meas3_SVIDBase[navsys] + svid)
            prbase = 34e6 if (bdsLongRange & (1 << satCnt)) else PRBase[navsys]
            blockTypeMaster = U1(b, p + idx)
            d = obuf[n]
            init_obsd(raw.time, satNo, d)
            masterFreqIndex = -1
            codeMaster = None
            if (blockTypeMaster & 1) == 1:  # master short
                BF1 = U4(b, p + idx)
                pr_lsb = U4(b, p + idx + 4)
                cmc = (BF1 >> 1) & 0x3FFFF
                prMsb = (BF1 >> 19) & 1
                lti3 = (BF1 >> 20) & 0x7
                CN0 = (BF1 >> 23) & 0x1F
                signalList = (BF1 >> 28) & 0xF
                lockTime = Meas3_LTItoPLLTime[lti3]
                masterSignalIndex = signalIndexMasterShort
                slaveSignalMask = (signalList << (masterSignalIndex + 1)) & 0xFFFFFFFF
                masterFreqIndex, c = meas3_sig2idx(
                    navsys, masterSignalIndex, opt, sigTable
                )
                if c is not None:
                    codeMaster = c
                if masterFreqIndex >= 0 and satNo > 0:
                    freqMaster = code2freq(nsys, codeMaster, glofnc)
                    pr = prbase + (pr_lsb + 4294967296.0 * prMsb) * 0.001
                    d.P[masterFreqIndex] = pr
                    d.SNR[masterFreqIndex] = f32(CN0 + 24.0)
                    d.code[masterFreqIndex] = codeMaster
                    if cmc != 0:
                        d.L[masterFreqIndex] = (
                            _fdiv(pr, _fdiv(CLIGHT, freqMaster)) - 131.072 + cmc * 0.001
                        )
                    d.LLI[masterFreqIndex] = (
                        LLI_SLIP
                        if lockTime < raw.lockt[satNo - 1][masterFreqIndex]
                        else 0
                    ) | (LLI_HALFC if lti3 == 0 else 0)
                    raw.lockt[satNo - 1][masterFreqIndex] = lockTime
                    d.freq = (glofnc + 7) & 0xFF
                    fa_set(sbf, navsys, svid, 0, masterFreqIndex)
                prRate = I2(b, p + idx + 8) if prrAvailable else 0
                idx += 10 if prrAvailable else 8
            elif (blockTypeMaster & 3) == 0:  # master long
                BF1 = U4(b, p + idx)
                prLsb = U4(b, p + idx + 4)
                BF2 = U2(b, p + idx + 8)
                BF3 = U1(b, p + idx + 10)
                prMsb = (BF1 >> 2) & 0xF
                cmc = (BF1 >> 6) & 0x3FFFFF
                lti4 = (BF1 >> 28) & 0xF
                CN0 = BF2 & 0x3F
                signalMask = (BF2 >> 6) & 0x1FF
                cont = (BF2 >> 15) & 0x1
                lockTime = Meas3_LTItoPLLTime[lti4]
                if cont != 0:
                    signalMask |= (BF3 & 0x7F) << 9
                masterSignalIndex = 0
                while masterSignalIndex < 32:
                    if (signalMask >> masterSignalIndex) & 1:
                        break
                    masterSignalIndex += 1
                slaveSignalMask = (signalMask ^ (1 << masterSignalIndex)) & 0xFFFFFFFF
                masterFreqIndex, c = meas3_sig2idx(
                    navsys, masterSignalIndex, opt, sigTable
                )
                if c is not None:
                    codeMaster = c
                if masterFreqIndex >= 0 and satNo > 0:
                    freqMaster = code2freq(nsys, codeMaster, glofnc)
                    isGPSPCode = navsys == 0 and codeMaster in (CODE_L1W, CODE_L2W)
                    d.P[masterFreqIndex] = (prLsb + 4294967296.0 * prMsb) * 0.001
                    d.SNR[masterFreqIndex] = f32(CN0 if isGPSPCode else CN0 + 10.0)
                    d.code[masterFreqIndex] = codeMaster
                    if cmc != 0:
                        d.L[masterFreqIndex] = (
                            _fdiv(d.P[masterFreqIndex], _fdiv(CLIGHT, freqMaster))
                            - 2097.152
                            + cmc * 0.001
                        )
                    d.LLI[masterFreqIndex] = (
                        LLI_SLIP
                        if lockTime < raw.lockt[satNo - 1][masterFreqIndex]
                        else 0
                    ) | (LLI_HALFC if lti4 == 0 else 0)
                    raw.lockt[satNo - 1][masterFreqIndex] = lockTime
                    d.freq = (glofnc + 7) & 0xFF
                    fa_set(sbf, navsys, svid, 0, masterFreqIndex)
                prRate = I2(b, p + idx + 10) if prrAvailable else 0
                idx += (12 + cont) if prrAvailable else (10 + cont)
            elif (blockTypeMaster & 0xC) == 0xC:  # master long delta
                masterSignalIndex = mem[_REF_SIGIDX + (navsys * 64 + svid) * 16]
                slaveSignalMask = _mget(mem, _REF_SLAVE + (navsys * 64 + svid) * 4, "I")
                masterFreqIndex, c = meas3_sig2idx(
                    navsys, masterSignalIndex, opt, sigTable
                )
                if c is not None:
                    codeMaster = c
                if masterFreqIndex >= 0 and satNo > 0:
                    BF1 = U1(b, p + idx)
                    BF2 = U4(b, p + idx + 1)
                    pr = ((BF1 >> 4) << 13) | (BF2 & 0x1FFF)
                    CN0 = (BF2 >> 13) & 0x7
                    cmc = BF2 >> 16
                    freqMaster = code2freq(nsys, codeMaster, glofnc)
                    refpr = _mget(mem, _REF_PRRATE + (navsys * 64 + svid) * 2, "h")
                    refP = rget(sbf, navsys, svid, "P", masterFreqIndex)
                    d.P[masterFreqIndex] = (
                        refP
                        + _pr_delta(refpr, TOW, refEpochInterval)
                        + pr * 0.001
                        - 65.536
                    )
                    d.SNR[masterFreqIndex] = f32(
                        rget(sbf, navsys, svid, "SNR", masterFreqIndex) - 4.0 + CN0
                    )
                    d.code[masterFreqIndex] = codeMaster
                    if cmc != 0:
                        d.L[masterFreqIndex] = (
                            _fdiv(
                                d.P[masterFreqIndex] - refP, _fdiv(CLIGHT, freqMaster)
                            )
                            + rget(sbf, navsys, svid, "L", masterFreqIndex)
                            - 32.768
                            + cmc * 0.001
                        )
                    d.LLI[masterFreqIndex] = rget(
                        sbf, navsys, svid, "LLI", masterFreqIndex
                    )
                    raw.lockt[satNo - 1][masterFreqIndex] = ref_lockt(
                        sbf, navsys, svid, masterFreqIndex
                    )
                    d.freq = (glofnc + 7) & 0xFF
                    fa_set(sbf, navsys, svid, 0, masterFreqIndex)
                prRate = 0
                idx += 5
            else:  # master short delta
                BF1 = U4(b, p + idx)
                pr = (BF1 >> 4) & 0x3FFF
                cmc = (BF1 >> 18) & 0x3FFF
                CN0 = (BF1 >> 2) & 0x3
                masterSignalIndex = mem[_REF_SIGIDX + (navsys * 64 + svid) * 16]
                masterFreqIndex, c = meas3_sig2idx(
                    navsys, masterSignalIndex, opt, sigTable
                )
                if c is not None:
                    codeMaster = c
                if masterFreqIndex >= 0 and satNo > 0:
                    freqMaster = code2freq(nsys, codeMaster, glofnc)
                    refpr = _mget(mem, _REF_PRRATE + (navsys * 64 + svid) * 2, "h")
                    refP = rget(sbf, navsys, svid, "P", masterFreqIndex)
                    d.P[masterFreqIndex] = (
                        refP
                        + _pr_delta(refpr, TOW, refEpochInterval)
                        + pr * 0.001
                        - 8.192
                    )
                    if cmc != 0:
                        d.L[masterFreqIndex] = (
                            _fdiv(
                                d.P[masterFreqIndex] - refP, _fdiv(CLIGHT, freqMaster)
                            )
                            + rget(sbf, navsys, svid, "L", masterFreqIndex)
                            - 8.192
                            + cmc * 0.001
                        )
                    d.SNR[masterFreqIndex] = f32(
                        rget(sbf, navsys, svid, "SNR", masterFreqIndex) - 1.0 + CN0
                    )
                    d.LLI[masterFreqIndex] = rget(
                        sbf, navsys, svid, "LLI", masterFreqIndex
                    )
                    raw.lockt[satNo - 1][masterFreqIndex] = ref_lockt(
                        sbf, navsys, svid, masterFreqIndex
                    )
                    d.code[masterFreqIndex] = codeMaster
                    d.freq = (glofnc + 8) & 0xFF
                    fa_set(sbf, navsys, svid, 0, masterFreqIndex)
                prRate = 0
                slaveSignalMask = _mget(mem, _REF_SLAVE + (navsys * 64 + svid) * 4, "I")
                idx += 4
            # keep reference measurement to decode the delta measurements
            if isref and satNo > 0:
                if masterFreqIndex > _NF or masterFreqIndex < 0:
                    trace(
                        2, "sbf meas3ranges index out of bounds: %d\n" % masterFreqIndex
                    )
                mem[_REF_SIGIDX + (navsys * 64 + svid) * 16] = masterSignalIndex & 0xFF
                _mset(mem, _REF_SLAVE + (navsys * 64 + svid) * 4, "I", slaveSignalMask)
                _mset(mem, _REF_PRRATE + (navsys * 64 + svid) * 2, "h", _i16(prRate))
                for fld in ("P", "L", "SNR", "LLI"):
                    rset(
                        sbf,
                        navsys,
                        svid,
                        fld,
                        masterFreqIndex,
                        oget(d, fld, masterFreqIndex),
                    )
                ref_lockt_set(
                    sbf,
                    navsys,
                    svid,
                    masterFreqIndex,
                    raw_lockt(raw, satNo - 1, masterFreqIndex),
                )
            # update PLL lock time
            if satNo > 0 and (
                raw_lockt(raw, satNo - 1, masterFreqIndex)
                > ref_lockt(sbf, navsys, svid, masterFreqIndex)
            ):
                ref_lockt_set(
                    sbf,
                    navsys,
                    svid,
                    masterFreqIndex,
                    raw_lockt(raw, satNo - 1, masterFreqIndex),
                )
            # decode slave data
            slaveCnt = 0
            codeSlave = None
            slaveSignalIndex = 1
            while slaveSignalIndex < MEAS3_SIG_MAX and slaveSignalMask != 0:
                ssi = slaveSignalIndex
                slaveSignalIndex += 1
                if not slaveSignalMask & (1 << ssi):
                    continue
                slaveFreqIndex = -1
                blockTypeSlave = U1(b, p + idx)
                if (blockTypeSlave & 1) == 1:  # slave short
                    BF1 = U4(b, p + idx)
                    BF2 = U1(b, p + idx + 4)
                    cmcRes = (BF1 >> 1) & 0xFFFF
                    prRel = BF1 >> 17
                    lti3 = BF2 & 0x7
                    CN0 = BF2 >> 3
                    lockTime = Meas3_LTItoPLLTime[lti3]
                    slaveFreqIndex, c = meas3_sig2idx(navsys, ssi, opt, sigTable)
                    if c is not None:
                        codeSlave = c
                    if slaveFreqIndex >= 0 and satNo > 0:
                        freqSlave = code2freq(nsys, codeSlave, glofnc)
                        Pm = oget(d, "P", masterFreqIndex)
                        if freqMaster > freqSlave:
                            d.P[slaveFreqIndex] = Pm + prRel * 0.001 - 10
                        else:
                            d.P[slaveFreqIndex] = Pm - prRel * 0.001 + 10
                        if cmcRes != 0:
                            d.L[slaveFreqIndex] = (
                                _fdiv(d.P[slaveFreqIndex], _fdiv(CLIGHT, freqSlave))
                                + (
                                    oget(d, "L", masterFreqIndex)
                                    - _fdiv(
                                        oget(d, "P", masterFreqIndex),
                                        _fdiv(CLIGHT, freqMaster),
                                    )
                                )
                                * _fdiv(freqMaster, freqSlave)
                                - 32.768
                                + cmcRes * 0.001
                            )
                        if navsys == 0 and codeSlave in (CODE_L1W, CODE_L2W):
                            d.SNR[slaveFreqIndex] = f32(
                                oget(d, "SNR", masterFreqIndex) - 3.0 - CN0
                            )
                        else:
                            d.SNR[slaveFreqIndex] = f32(CN0 + 24.0)
                        d.code[slaveFreqIndex] = codeSlave
                        d.LLI[slaveFreqIndex] = (
                            LLI_SLIP
                            if lockTime < raw.lockt[satNo - 1][slaveFreqIndex]
                            else 0
                        ) | (LLI_HALFC if lti3 == 0 else 0)
                        raw.lockt[satNo - 1][slaveFreqIndex] = lockTime
                        fa_set(sbf, navsys, svid, slaveCnt + 1, slaveFreqIndex)
                    idx += 5
                elif (blockTypeSlave & 3) == 0:  # slave long
                    BF1 = U4(b, p + idx)
                    prLsbRel = U2(b, p + idx + 4)
                    BF3 = U1(b, p + idx + 6)
                    cmc = (BF1 >> 2) & 0x3FFFFF
                    lti4 = (BF1 >> 24) & 0xF
                    prMsbRel = (BF1 >> 28) & 0x7
                    CN0 = BF3 & 0x3F
                    lockTime = Meas3_LTItoPLLTime[lti4]
                    slaveFreqIndex, c = meas3_sig2idx(navsys, ssi, opt, sigTable)
                    if c is not None:
                        codeSlave = c
                    if slaveFreqIndex >= 0 and satNo > 0:
                        freqSlave = code2freq(nsys, codeSlave, glofnc)
                        d.P[slaveFreqIndex] = (
                            oget(d, "P", masterFreqIndex)
                            + (prMsbRel * 65536 + prLsbRel) * 0.001
                            - 262.144
                        )
                        if cmc != 0:
                            d.L[slaveFreqIndex] = (
                                _fdiv(d.P[slaveFreqIndex], _fdiv(CLIGHT, freqSlave))
                                - 2097.152
                                + cmc * 0.001
                            )
                        if navsys == 0 and codeSlave in (CODE_L1W, CODE_L2W):
                            d.SNR[slaveFreqIndex] = f32(CN0)
                        else:
                            d.SNR[slaveFreqIndex] = f32(CN0 + 10.0)
                        d.code[slaveFreqIndex] = codeSlave
                        d.LLI[slaveFreqIndex] = (
                            LLI_SLIP
                            if lockTime < raw.lockt[satNo - 1][slaveFreqIndex]
                            else 0
                        ) | (LLI_HALFC if lti4 == 0 else 0)
                        raw.lockt[satNo - 1][slaveFreqIndex] = lockTime
                        fa_set(sbf, navsys, svid, slaveCnt + 1, slaveFreqIndex)
                    idx += 7
                else:  # slave delta
                    BF1 = U2(b, p + idx)
                    dC = U1(b, p + idx + 2)
                    dPr = (BF1 >> 2) & 0xFFF
                    CN0 = BF1 >> 14
                    slaveFreqIndex, c = meas3_sig2idx(navsys, ssi, opt, sigTable)
                    if c is not None:
                        codeSlave = c
                    if slaveFreqIndex >= 0 and satNo > 0:
                        freqSlave = code2freq(nsys, codeSlave, glofnc)
                        base = _REF_SIGIDX + (navsys * 64 + svid) * 16
                        masterRefFreqIdx, c = meas3_sig2idx(
                            navsys, mem[base], opt, sigTable
                        )
                        if c is not None:
                            codeSlave = c
                        k = base + slaveCnt + 1
                        slaveRefFreqIdx, c = meas3_sig2idx(
                            navsys, mem[k] if k < len(mem) else 0, opt, sigTable
                        )
                        if c is not None:
                            codeSlave = c
                        refLs = rget(sbf, navsys, svid, "L", slaveRefFreqIdx)
                        d.L[slaveFreqIndex] = (
                            refLs
                            + _fdiv(
                                (
                                    oget(d, "L", masterFreqIndex)
                                    - rget(sbf, navsys, svid, "L", masterRefFreqIdx)
                                )
                                * freqSlave,
                                freqMaster,
                            )
                            - 0.128
                            + dC * 0.001
                        )
                        d.P[slaveFreqIndex] = (
                            rget(sbf, navsys, svid, "P", slaveRefFreqIdx)
                            + (d.L[slaveFreqIndex] - refLs) * _fdiv(CLIGHT, freqSlave)
                            - 2.048
                            + dPr * 0.001
                        )
                        d.SNR[slaveFreqIndex] = f32(
                            rget(sbf, navsys, svid, "SNR", slaveRefFreqIdx) - 2.0 + CN0
                        )
                        d.code[slaveFreqIndex] = codeSlave
                        d.LLI[slaveFreqIndex] = rget(
                            sbf, navsys, svid, "LLI", slaveRefFreqIdx
                        )
                        raw.lockt[satNo - 1][slaveFreqIndex] = ref_lockt(
                            sbf, navsys, svid, slaveCnt + 1
                        )
                        fa_set(sbf, navsys, svid, slaveCnt + 1, slaveFreqIndex)
                    idx += 3
                # keep reference measurement to decode delta measurements
                if isref and satNo > 0:
                    if slaveFreqIndex > _NF or slaveFreqIndex < 0:
                        trace(
                            2,
                            "sbf meas3ranges index out of bounds: %d\n"
                            % slaveFreqIndex,
                        )
                    k = _REF_SIGIDX + (navsys * 64 + svid) * 16 + slaveCnt + 1
                    if k < len(mem):
                        mem[k] = ssi & 0xFF
                    for fld in ("P", "L", "SNR", "LLI"):
                        rset(
                            sbf,
                            navsys,
                            svid,
                            fld,
                            slaveFreqIndex,
                            oget(d, fld, slaveFreqIndex),
                        )
                    ref_lockt_set(
                        sbf,
                        navsys,
                        svid,
                        slaveFreqIndex,
                        raw_lockt(raw, satNo - 1, slaveFreqIndex),
                    )
                if raw_lockt(raw, satNo - 1, slaveFreqIndex) > ref_lockt(
                    sbf, navsys, svid, slaveFreqIndex
                ):
                    ref_lockt_set(
                        sbf,
                        navsys,
                        svid,
                        slaveFreqIndex,
                        raw_lockt(raw, satNo - 1, slaveFreqIndex),
                    )
                slaveCnt += 1
                slaveSignalMask ^= 1 << ssi
            n += 1
            satCnt += 1
    raw.obuf.n = n
    return ret


def meas3_DopplerPrRate(raw, offset):
    """
    Decode a pseudorange rate of the Meas3Doppler block.

    :param raw_t raw: receiver raw data control struct
    :param int offset: offset in the block
    :return: (pseudorange rate, new offset)
    :rtype: tuple
    """
    b = raw.buff
    q = 16 + offset
    value = b[q] | (b[q + 1] << 8) | (b[q + 2] << 16) | (b[q + 3] << 24)
    if (value & 2) == 0:
        prRate = (value & 0xFF) >> 2
        offset += 1
    elif (value & 6) == 2:
        prRate = (value & 0xFFFF) >> 3
        offset += 2
    elif (value & 0xE) == 6:
        prRate = (value & 0xFFFFFF) >> 4
        offset += 3
    else:
        prRate = value >> 4
        offset += 4
    if value & 1:
        prRate = -prRate
    return prRate, offset


def _navsys_of(sys):
    for navsys in range(7):
        if Meas3_NavSys[navsys] == sys:
            return navsys
    return 7


def decode_meas3Doppler(raw) -> int:
    """
    Decode SBF Meas3Doppler.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    sbf = raw.rcv_data
    offset = 0
    ret = 0
    if timediff(raw.time, sbf.current_time) != 0:
        sbf.current_time = raw.time
        ret = flushobuf(raw)
    if "-NO_MEAS3" in raw.opt:
        return ret
    flags = U2(raw.buff, 14)
    if (flags & 0x7) != _ant_sel(raw.opt):
        return ret
    n = 0
    while n < raw.obuf.n and offset + 16 < raw.len:
        d = raw.obuf.data[n]
        n += 1
        prRate, offset = meas3_DopplerPrRate(raw, offset)
        if prRate in (-0x80000000, -268435455):
            continue
        sys, prn = satsys(d.sat)
        navsys = _navsys_of(sys)
        if navsys == 7:
            continue
        svid = prn - Meas3_SVIDBase[navsys]
        if svid >= MEAS3_SAT_MAX:
            trace(
                1,
                "SBF decode_meas3Doppler: svid=%d out of bounds %d\n"
                % (svid, MEAS3_SAT_MAX),
            )
            return ret
        mfi = fa_get(sbf, navsys, svid, 0)
        freqMaster = code2freq(sys, oget(d, "code", mfi), d.freq - 7)
        refpr = _mget(sbf.mem, _REF_PRRATE + (navsys * 64 + svid) * 2, "h")
        oset(
            d,
            "D",
            mfi,
            _fdiv(-(prRate + refpr * 64) * 0.001, _fdiv(CLIGHT, freqMaster)),
        )
        for i in range(1, MEAS3_SIG_MAX):
            sfi = fa_get(sbf, navsys, svid, i)
            if sfi < 0:
                break
            prRate, offset = meas3_DopplerPrRate(raw, offset)
            freqSlave = code2freq(sys, oget(d, "code", sfi), d.freq - 7)
            oset(
                d,
                "D",
                sfi,
                _fdiv(
                    (oget(d, "D", mfi) * _fdiv(CLIGHT, freqMaster) * 1000 - prRate)
                    * 0.001,
                    _fdiv(CLIGHT, freqSlave),
                ),
            )
    return ret


def decode_meas3CN(raw) -> int:
    """
    Decode SBF Meas3CN0HiRes.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    sbf = raw.rcv_data
    b = raw.buff
    offset = 0
    ret = 0
    if timediff(raw.time, sbf.current_time) != 0:
        sbf.current_time = raw.time
        ret = flushobuf(raw)
    if "-NO_MEAS3" in raw.opt:
        return ret
    flags = U2(b, 14)
    if (flags & 0x7) != _ant_sel(raw.opt):
        return ret
    n = 0
    while n < raw.obuf.n and offset // 2 + 16 < raw.len:
        d = raw.obuf.data[n]
        n += 1
        sys, prn = satsys(d.sat)
        navsys = _navsys_of(sys)
        if navsys == 7:
            continue
        svid = prn - Meas3_SVIDBase[navsys]
        if svid >= MEAS3_SAT_MAX:
            trace(
                1,
                "SBF decode_meas3CN: svid=%d out of bounds %d\n"
                % (svid, MEAS3_SAT_MAX),
            )
            return ret
        mfi = fa_get(sbf, navsys, svid, 0)
        mc = (b[16 + offset // 2] >> ((offset % 2) * 4)) & 0xF
        oset(d, "SNR", mfi, oget(d, "SNR", mfi) + mc * 0.0625 - 0.5)
        offset += 1
        for i in range(1, MEAS3_SIG_MAX):
            sfi = fa_get(sbf, navsys, svid, i)
            if sfi < 0:
                break
            v = (b[16 + offset // 2] >> ((offset % 2) * 4)) & 0xF
            oset(d, "SNR", sfi, oget(d, "SNR", sfi) + v * 0.0625 - 0.5)
            offset += 1
    return ret


# navigation page blocks ------------------------------------------------------
def decode_gpsionutc(raw, sat) -> int:
    """
    Decode ION/UTC parameters.

    :param raw_t raw: receiver raw data control struct
    :param int sat: satellite number
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    ion = [0.0] * 8
    utc = [0.0] * 8
    if not decode_frame(raw.subfrm[sat - 1], SYS_GPS, None, None, ion, utc):
        return 0
    adj_utcweek(raw.time, utc, 3)
    adj_utcweek(raw.time, utc, 5)
    if satsys(sat)[0] == SYS_QZS:
        raw.nav.ion_qzs[0:8] = ion
        raw.nav.utc_qzs[0:8] = utc
    else:
        raw.nav.ion_gps[0:8] = ion
        raw.nav.utc_gps[0:8] = utc
    return 9


def decode_gpsrawcanav(raw, sys) -> int:
    """
    Decode SBF raw nav message (raw navigation data).

    :param raw_t raw: receiver raw data control struct
    :param int sys: satellite system (``SYS_???``)
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    trace(3, "SBF decode_gpsrawcanav: len=%d\n" % raw.len)
    b = raw.buff
    if raw.len < 60:
        trace(2, "SBF decode_gpsrawcanav block length error: len=%d\n" % raw.len)
        return -1
    svid = U1(b, 14)
    sat = svid2sat(svid)
    s_, prn = satsys(sat)
    if not sat or s_ != sys:
        trace(2, "sbf rawca svid error: sys=%d svid=%d\n" % (sys, svid))
        return -1
    if not U1(b, 15):
        trace(3, "sbf rawca parity/crc error: sys=%d prn=%d\n" % (sys, prn))
        return 0
    if raw.outtype:
        if sys == SYS_GPS:
            raw.msgtype = "SBF GPS Raw Navigation Data (PRN=%d)" % prn
        if sys == SYS_QZS:
            raw.msgtype = "SBF QZSS Raw Navigation Data (PRN=%d)" % prn
    buf = bytearray(30)
    for i in range(10):
        setbitu(buf, 24 * i, 24, U4(b, 20 + 4 * i) >> 6)
    id_ = getbitu(buf, 43, 3)
    if id_ < 1 or id_ > 5:
        trace(2, "sbf rawca subframe id error: sys=%d prn=%d id=%d\n" % (sys, prn, id_))
        return -1
    sf = raw.subfrm[sat - 1]
    sf[(id_ - 1) * 30 : id_ * 30] = buf
    if id_ == 3:
        eph = eph_t()
        if not decode_frame(sf, sys, eph, None, None, None):
            return 0
        if "-EPHALL" not in raw.opt:
            o = raw.nav.eph[sat - 1]
            if (
                eph.iode == o.iode
                and eph.iodc == o.iodc
                and timediff(eph.toe, o.toe) == 0.0
                and timediff(eph.toc, o.toc) == 0.0
            ):
                return 0
        return _set_eph(raw, eph, sat)
    if id_ in (4, 5):
        ret = decode_gpsionutc(raw, sat)
        sf[(id_ - 1) * 30 : id_ * 30] = bytes(30)
        return ret
    trace(4, "SBF, decode_gpsrawcanav: sat=%2d\n" % sat)
    return 0


def decode_gpsrawcnav(raw, sys) -> int:
    """
    Decode SBF GPS raw cnav message (raw navigation data).

    :param raw_t raw: receiver raw data control struct
    :param int sys: satellite system (``SYS_???``)
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    trace(3, "SBF decode_gpsrawcnav: len=%d\n" % raw.len)
    b = raw.buff
    if raw.len < 60:
        trace(2, "SBF decode_gpsrawcnav block length error: len=%d\n" % raw.len)
        return -1
    svid = U1(b, 14)
    sat = svid2sat(svid)
    if not sat or satsys(sat)[0] != sys:
        trace(2, "sbf rawcnav svid error: sys=%d svid=%d\n" % (sys, svid))
        return -1
    if not U1(b, 15):
        trace(3, "sbf rawcnav parity/crc error: sys=%d svid=%d\n" % (sys, svid))
        return 0
    buf = bytearray(40)
    for i in range(10):
        setbitu(buf, 32 * i, 32, U4(b, 20 + 4 * i))
    preamble = getbitu(buf, 0, 8)
    if preamble != 0x8B:
        trace(2, "sbf rawcnav unexpected preamble %02x\n" % preamble)
        return -1
    type_ = getbitu(buf, 14, 6)
    if type_ in (10, 11, 12, 13, 14, 15, 30, 31, 32, 33, 34, 35, 36, 37, 40):
        trace(3, "sbf rawcnav unsupported message type %d\n" % type_)
    else:
        trace(3, "sbf rawcnav unexpected message type %d\n" % type_)
    return 0


def decode_glorawcanav(raw) -> int:
    """
    Decode SBF raw nav message (raw navigation data) for GLONASS.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    if raw.len < 32:
        trace(2, "sbf glorawca length error: len=%d\n" % raw.len)
        return -1
    svid = U1(b, 14)
    sat = svid2sat(svid)
    s_, prn = satsys(sat)
    if not sat or s_ != SYS_GLO:
        trace(3, "sbf glorawca svid error: svid=%d\n" % svid)
        return 0 if svid == 62 else -1
    if not U1(b, 15):
        trace(3, "sbf glorawca parity/crc error: prn=%d\n" % prn)
        return 0
    if raw.outtype:
        raw.msgtype += " prn=%d" % prn
    buf = bytearray(12)
    for i in range(3):
        setbitu(buf, 32 * i, 32, U4(b, 20 + 4 * i))
    m = getbitu(buf, 1, 4)
    if m < 1 or m > 15:
        trace(2, "sbf glorawca string number error: prn=%d m=%d\n" % (prn, m))
        return -1
    sf = raw.subfrm[sat - 1]
    t32 = raw.time.time & 0xFFFFFFFF
    t32 = t32 - 0x100000000 if t32 & 0x80000000 else t32
    dt = (t32 - struct.unpack_from("<i", sf, 152)[0]) & 0xFFFFFFFF
    dt = dt - 0x100000000 if dt & 0x80000000 else dt
    if dt > 30 or dt < -30:
        sf[0:40] = bytes(40)
        struct.pack_into("<i", sf, 152, t32)
    sf[(m - 1) * 10 : m * 10] = buf[:10]
    if m != 4:
        return 0
    geph = geph_t()
    geph.tof = raw.time
    utc = [0.0] * 8
    if not decode_glostr(sf, geph, utc):
        return 0
    raw.nav.utc_glo[0:8] = utc
    if geph.sat != sat:
        trace(2, "sbf glorawca satellite error: sat=%d %d\n" % (sat, geph.sat))
        return -1
    geph.frq = U1(b, 18) - 8
    if "-EPHALL" not in raw.opt:
        o = raw.nav.geph[prn - 1]
        if (
            geph.iode == o.iode
            and geph.svh == o.svh
            and timediff(geph.toe, o.toe) == 0.0
        ):
            return 0
    raw.nav.geph[prn - 1] = geph
    raw.ephsat = sat
    raw.ephset = 0
    return 2


def decode_galrawfnav(raw) -> int:
    """
    Decode SBF Galileo F/NAV navigation page.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    if "-GALINAV" in raw.opt:
        return 0
    b = raw.buff
    if raw.len < 52:
        trace(2, "sbf galrawfnav length error: len=%d\n" % raw.len)
        return -1
    svid = U1(b, 14)
    src = U1(b, 17) & 0x1F
    sat = svid2sat(svid)
    s_, prn = satsys(sat)
    if not sat or s_ != SYS_GAL:
        trace(2, "sbf galrawfnav svid error: svid=%d src=%d\n" % (svid, src))
        return -1
    if not U1(b, 15):
        trace(3, "sbf galrawfnav parity/crc error: prn=%d src=%d\n" % (prn, src))
        return 0
    if raw.outtype:
        raw.msgtype += " prn=%d src=%d" % (prn, src)
    if src not in (20, 22):
        trace(2, "sbf galrawfnav source error: prn=%d src=%d\n" % (prn, src))
        return -1
    buf = bytearray(32)
    for i in range(8):
        setbitu(buf, 32 * i, 32, U4(b, 20 + 4 * i))
    type_ = getbitu(buf, 0, 6)
    if type_ == 63:
        return 0
    if type_ < 1 or type_ > 6:
        trace(2, "sbf galrawfnav page type error: prn=%d type=%d\n" % (prn, type_))
        return -1
    sf = raw.subfrm[sat - 1]
    sf[128 + (type_ - 1) * 31 : 128 + type_ * 31] = buf[:31]
    if type_ != 4:
        return 0
    eph = eph_t()
    ion = [0.0] * 4
    utc = [0.0] * 8
    if not decode_gal_fnav(sf[128:], eph, ion, utc):
        return 0
    if eph.sat != sat:
        trace(2, "sbf galrawfnav satellite error: sat=%d %d\n" % (sat, eph.sat))
        return -1
    eph.code |= (1 << 1) | (1 << 8)
    adj_utcweek(raw.time, utc, 0)
    raw.nav.ion_gal[0:4] = ion
    raw.nav.utc_gal[0:8] = utc
    if "-EPHALL" not in raw.opt:
        o = raw.nav.eph[sat - 1 + MAXSAT]
        if (
            eph.iode == o.iode
            and timediff(eph.toe, o.toe) == 0.0
            and timediff(eph.toc, o.toc) == 0.0
        ):
            return 0
    raw.nav.eph[sat - 1 + MAXSAT] = eph
    raw.ephsat = sat
    raw.ephset = 1
    return 2


def decode_galrawinav(raw) -> int:
    """
    Decode SBF raw nav message (raw navigation data) for Galileo I/NAV.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    if "-GALFNAV" in raw.opt:
        return 0
    b = raw.buff
    p = 14
    if raw.len < 52:
        trace(2, "sbf galrawinav length error: len=%d\n" % raw.len)
        return -1
    svid = U1(b, p)
    src = U1(b, p + 3) & 0x1F
    sat = svid2sat(svid)
    s_, prn = satsys(sat)
    if not sat or s_ != SYS_GAL:
        trace(2, "sbf galrawinav svid error: svid=%d src=%d\n" % (svid, src))
        return -1
    if not U1(b, p + 1):
        trace(3, "sbf galrawinav parity/crc error: prn=%d src=%d\n" % (prn, src))
        return 0
    if raw.outtype:
        raw.msgtype += " prn=%d src=%d" % (prn, src)
    if src not in (17, 21, 22):
        trace(2, "sbf galrawinav source error: prn=%d src=%d\n" % (prn, src))
        return -1
    buf = bytearray(32)
    p += 6
    for i in range(8):
        setbitu(buf, 32 * i, 32, U4(b, p + 4 * i))
    part1 = getbitu(buf, 0, 1)
    page1 = getbitu(buf, 1, 1)
    part2 = getbitu(buf, 114, 1)
    page2 = getbitu(buf, 115, 1)
    if part1 != 0 or part2 != 1:
        trace(
            3,
            "sbf galrawinav part error: prn=%d even/odd=%d %d\n" % (prn, part1, part2),
        )
        return -1
    if page1 == 1 or page2 == 1:
        return 0
    type_ = getbitu(buf, 2, 6)
    if type_ > 6:
        return 0
    sf = raw.subfrm[sat - 1]
    j = 2
    for i in range(14):
        sf[type_ * 16 + i] = getbitu(buf, j, 8)
        j += 8
    j = 116
    for i in range(14, 16):
        sf[type_ * 16 + i] = getbitu(buf, j, 8)
        j += 8
    if type_ != 5:
        return 0
    eph = eph_t()
    ion = [0.0] * 4
    utc = [0.0] * 8
    if not decode_gal_inav(sf, eph, ion, utc):
        return 0
    if eph.sat != sat:
        trace(2, "sbf galrawinav satellite error: sat=%d %d\n" % (sat, eph.sat))
        return -1
    eph.code |= (1 << 0) if src == 17 else ((1 << 2) | (1 << 9))
    if U1(b, 17) & 0x20:
        eph.code |= 1 << 2
    adj_utcweek(raw.time, utc, 0)
    raw.nav.ion_gal[0:4] = ion
    raw.nav.utc_gal[0:8] = utc
    if "-EPHALL" not in raw.opt:
        o = raw.nav.eph[sat - 1]
        if (
            eph.iode == o.iode
            and timediff(eph.toe, o.toe) == 0.0
            and timediff(eph.toc, o.toc) == 0.0
        ):
            return 0
    raw.nav.eph[sat - 1] = eph
    raw.ephsat = sat
    raw.ephset = 0
    return 2


def decode_georaw(raw) -> int:
    """
    Decode SBF raw nav message (raw navigation data).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 14
    if raw.len < 52:
        trace(2, "sbf georawl1 length error: len=%d\n" % raw.len)
        return -1
    svid = U1(b, p)
    sat = svid2sat(svid)
    s_, prn = satsys(sat)
    if not sat or s_ != SYS_SBS:
        trace(2, "sbf georawl1 svid error: svid=%d\n" % svid)
        return -1
    if not U1(b, p + 1):
        trace(3, "sbf georaw parity/crc error: prn=%d err=%d\n" % (prn, U1(b, p + 2)))
        return 0
    if raw.outtype:
        raw.msgtype += " prn=%d" % prn
    tow, raw.sbsmsg.week = time2gpst(raw.time)
    raw.sbsmsg.tow = int(tow)
    raw.sbsmsg.prn = prn
    buf = bytearray(32)
    for i in range(8):
        setbitu(buf, 32 * i, 32, U4(b, p + 6 + 4 * i))
    for i in range(29):
        raw.sbsmsg.msg[i] = buf[i]
    raw.sbsmsg.msg[28] &= 0xC0
    return 3


def decode_cmpraw(raw) -> int:
    """
    Decode SBF raw nav message (raw navigation data) for COMPASS.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 14
    if raw.len < 52:
        trace(2, "sbf cmpraw length error: len=%d\n" % raw.len)
        return -1
    svid = U1(b, p)
    sat = svid2sat(svid)
    s_, prn = satsys(sat)
    if not sat or s_ != SYS_CMP:
        trace(2, "sbf cmpraw svid error: svid=%d\n" % svid)
        return -1
    if not U1(b, p + 1):
        trace(3, "sbf cmpraw parity/crc error: prn=%d\n" % prn)
        return 0
    if raw.outtype:
        raw.msgtype += " prn=%d" % prn
    buf = bytearray(40)
    p += 6
    for i in range(10):
        setbitu(buf, 32 * i, 32, U4(b, p + 4 * i))
    id_ = getbitu(buf, 15, 3)
    if id_ < 1 or id_ > 5:
        trace(2, "sbf cmpraw id error: prn=%d id=%d\n" % (prn, id_))
        return -1
    sf = raw.subfrm[sat - 1]
    eph = eph_t()
    if 6 <= prn <= 58:  # IGSO/MEO
        sf[(id_ - 1) * 38 : id_ * 38] = buf[:38]
        if id_ == 3:
            if not decode_bds_d1(sf, eph, None, None):
                return 0
        elif id_ == 5:
            ion = [0.0] * 8
            utc = [0.0] * 8
            if not decode_bds_d1(sf, None, ion, utc):
                return 0
            raw.nav.ion_cmp[0:8] = ion
            raw.nav.utc_cmp[0:8] = utc
            return 9
        else:
            return 0
    else:  # GEO
        if id_ == 1:
            pgn = getbitu(buf, 42, 4)
            if pgn < 1 or pgn > 10:
                return 0
            sf[(pgn - 1) * 38 : pgn * 38] = buf[:38]
            if pgn != 10:
                return 0
            if not decode_bds_d2(sf, eph, None):
                return 0
        elif id_ == 5:
            pgn = getbitu(buf, 43, 7)
            if pgn != 102:
                return 0
            # C quirk: page 102 (bytes 380-417) spills into the next row
            if sat < MAXSAT:
                raw.subfrm[sat][0:38] = buf[:38]
                sf2 = bytes(sf[:380]) + bytes(raw.subfrm[sat][:38])
            else:
                sf[380:418] = buf[:38]
                sf2 = sf
            utc = [0.0] * 8
            if not decode_bds_d2(sf2, None, utc):
                return 0
            raw.nav.utc_cmp[0:8] = utc
            return 9
        else:
            return 0
    if "-EPHALL" not in raw.opt:
        if timediff(eph.toe, raw.nav.eph[sat - 1].toe) == 0.0:
            return 0
    return _set_eph(raw, eph, sat)


def decode_navicraw(raw) -> int:
    """
    Decode SBF NavIC/IRNSS subframe.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    if raw.len < 52:
        trace(2, "sbf navicraw length error: len=%d\n" % raw.len)
        return -1
    svid = U1(b, 14)
    sat = svid2sat(svid)
    s_, prn = satsys(sat)
    if not sat or s_ != SYS_IRN:
        trace(2, "sbf navicraw svid error: svid=%d\n" % svid)
        return -1
    if not U1(b, 15):
        trace(3, "sbf navicraw parity/crc error: prn=%d err=%d\n" % (prn, U1(b, 16)))
        return 0
    if raw.outtype:
        raw.msgtype += " prn=%d" % prn
    buf = bytearray(40)
    for i in range(10):
        setbitu(buf, 32 * i, 32, U4(b, 20 + i * 4))
    id_ = getbitu(buf, 27, 2)
    sf = raw.subfrm[sat - 1]
    sf[id_ * 37 : id_ * 37 + 37] = buf[:37]
    if id_ == 1:
        eph = eph_t()
        if not decode_irn_nav(sf, eph, None, None):
            return 0
        if "-EPHALL" not in raw.opt:
            o = raw.nav.eph[sat - 1]
            if eph.iode == o.iode and timediff(eph.toe, o.toe) == 0.0:
                return 0
        return _set_eph(raw, eph, sat)
    if id_ in (2, 3):
        ion = [0.0] * 8
        utc = [0.0] * 9
        ret = 0
        if decode_irn_nav(sf, None, ion, None):
            raw.nav.ion_irn[0:8] = ion
            ret = 9
        if decode_irn_nav(sf, None, None, utc):
            adj_utcweek(raw.time, utc, 0)
            raw.nav.utc_irn[0:9] = utc
            ret = 9
        sf[id_ * 37 : id_ * 37 + 37] = bytes(37)
        return ret
    return 0


# decoded navigation blocks ------------------------------------------------------
def decode_gpsnav(raw) -> int:
    """
    Decode SBF nav message for GPS (navigation data).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    trace(4, "SBF decode_gpsnav: len=%d\n" % raw.len)
    b = raw.buff
    if raw.len < 140:
        trace(2, "SBF decode_gpsnav frame length error: len=%d\n" % raw.len)
        return -1
    prn = U1(b, 14)
    sat = satno(SYS_GPS, prn) & 0xFF
    if sat == 0:
        return -1
    if not 1 <= prn <= 37:
        trace(2, "SBF decode_gpsnav prn error: sat=%d\n" % prn)
        return -1
    week = U2(b, 12)
    eph = eph_t()
    eph.code = U1(b, 18)
    eph.sva = U1(b, 19)
    eph.svh = U1(b, 20)
    eph.flag = U1(b, 21)
    eph.iodc = U2(b, 22)
    eph.iode = U1(b, 24)
    iode3 = U1(b, 25)
    if eph.iode != iode3:
        trace(
            2,
            "SBF decode_gpsnav: mismatch of IODE in subframe 2 and 3: iode2=%d iode3=%d\n"
            % (eph.iode, iode3),
        )
    eph.fit = 6 if U1(b, 26) else 4
    eph.tgd[0] = R4(b, 28)
    tocs = U4(b, 32)
    eph.f2 = R4(b, 36)
    eph.f1 = R4(b, 40)
    eph.f0 = R4(b, 44)
    eph.crs = R4(b, 48)
    eph.deln = R4(b, 52) * PI
    eph.M0 = R8(b, 56) * PI
    eph.cuc = R4(b, 64)
    eph.e = R8(b, 68)
    eph.cus = R4(b, 76)
    eph.A = _sq(R8(b, 80))
    eph.toes = float(U4(b, 88))
    eph.cic = R4(b, 92)
    eph.OMG0 = R8(b, 96) * PI
    eph.cis = R4(b, 104)
    eph.i0 = R8(b, 108) * PI
    eph.crc = R4(b, 116)
    eph.omg = R8(b, 120) * PI
    eph.OMGd = R4(b, 128) * PI
    eph.idot = R4(b, 132) * PI
    week_toc = adjust_WN10(week, U2(b, 136))
    week_toe = adjust_WN10(week, U2(b, 138))
    eph.week = adjgpsweek(week)
    eph.toe = gpst2time(adjgpsweek(week_toe), eph.toes)
    eph.toc = gpst2time(adjgpsweek(week_toc), tocs)
    eph.ttr = raw.time
    if raw.outtype:
        raw.msgtype = (
            "SBF GPS Decoded Navigation Data (PRN=%d, IODE=%d, IODC=%d, TOES=%6.0f )"
            % (prn, eph.iode, eph.iodc, eph.toes)
        )
    if "-EPHALL" not in raw.opt:
        o = raw.nav.eph[sat - 1]
        if eph.iode == o.iode and eph.iodc == o.iodc:
            return 0
    return _set_eph(raw, eph, sat)


def _alm_r4(b, p, alm, order):
    for name, off in order:
        setattr(alm, name, R4(b, p + off))


def decode_gpsalm(raw) -> int:
    """
    Decode SBF gpsalm.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 8
    trace(4, "SBF decode_gpsalm: len=%d\n" % raw.len)
    if raw.len < 60:
        trace(1, "SBF decode_gpsalm: Block too short\n")
        return -1
    alm = alm_t()
    week = U2(b, p + 4)
    alm.sat = satno(SYS_GPS, U1(b, p + 6))
    alm.e = R4(b, p + 8)
    alm.toas = float(U4(b, p + 12))
    alm.i0 = R4(b, p + 16)
    alm.OMGd = R4(b, p + 20)
    alm.A = _sq(R4(b, p + 24))
    alm.OMG0 = R4(b, p + 28)
    alm.omg = R4(b, p + 32)
    alm.M0 = R4(b, p + 36)
    alm.f1 = R4(b, p + 40)
    alm.f0 = R4(b, p + 44)
    alm.week = adjust_WN8(week, U1(b, p + 48))
    alm.svconf = U1(b, p + 49)
    alm.svh = U1(b, p + 50)
    if alm.sat == 0:
        return -1
    alm.toa = gpst2time(alm.week, alm.toas)
    raw.nav.alm[alm.sat - 1] = alm
    if raw.outtype:
        raw.msgtype = "SBF GPS Almanach (PRN=%d)" % U1(b, p + 6)
    return 9


def decode_gpsion(raw) -> int:
    """
    Decode SBF gpsion.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 8
    if raw.len < 48:
        trace(1, "SBF decode_gpsion: Block too short\n")
        return -1
    for i in range(8):
        raw.nav.ion_gps[i] = R4(b, p + 8 + 4 * i)
    if raw.outtype:
        raw.msgtype = "SBF GPS Ionospheric Data"
    return 9


def _utc_block(raw, u, p):
    b = raw.buff
    week = U2(b, p + 4)
    u[1] = R4(b, p + 8)
    u[0] = R8(b, p + 12)
    u[2] = float(U4(b, p + 20))
    u[3] = float(adjust_WN8(week, U1(b, p + 24)))
    u[4] = float(I1(b, p + 25))
    u[5] = float(adjust_WN8(week, U1(b, p + 26)))
    u[6] = float(U1(b, p + 27))
    u[7] = float(I1(b, p + 28))


def decode_gpsutc(raw) -> int:
    """
    Decode SBF gpsutc.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    if raw.len < 37:
        trace(1, "SBF decode_gpsutc: Block too short\n")
        return -1
    _utc_block(raw, raw.nav.utc_gps, 8)
    if raw.outtype:
        raw.msgtype = "SBF GPS UTC Offsets"
    return 9


def decode_gpscnav(raw, sbf_id) -> int:
    """
    Decode SBF cnav message for GPS (navigation data).

    :param raw_t raw: receiver raw data control struct
    :param int sbf_id: SBF block number
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 8
    trace(4, "SBF decode_gpscnav: len=%d\n" % raw.len)
    if raw.len < 172:
        trace(2, "SBF decode_gpscnav frame length error: len=%d\n" % raw.len)
        return -1
    prn = U1(b, p + 6)
    sat = satno(SYS_GPS, prn) & 0xFF
    if sat == 0:
        return -1
    if not 1 <= prn <= 37:
        trace(2, "SBF decode_gpscnav prn error: sat=%d\n" % prn)
        return -1
    eph = eph_t()
    eph.flag = U1(b, p + 7)
    eph.week = U2(b, p + 8)
    eph.svh = U1(b, p + 10)
    eph.sva = I1(b, p + 11)
    tops = U4(b, p + 12)
    eph.toes = float(U4(b, p + 16))
    eph.A = R8(b, p + 20)
    eph.Adot = R8(b, p + 28)
    eph.deln = R4(b, p + 36) * PI
    eph.ndot = R4(b, p + 40)
    eph.M0 = R8(b, p + 44) * PI
    eph.e = R8(b, p + 52)
    eph.omg = R8(b, p + 60) * PI
    eph.OMG0 = R8(b, p + 68) * PI
    eph.OMGd = R8(b, p + 76) * PI
    eph.i0 = R8(b, p + 84) * PI
    eph.idot = R4(b, p + 92) * PI
    eph.cis = R4(b, p + 96)
    eph.cic = R4(b, p + 100)
    eph.crs = R4(b, p + 104)
    eph.crc = R4(b, p + 108)
    eph.cus = R4(b, p + 112)
    eph.cuc = R4(b, p + 116)
    tocs = U4(b, p + 120)
    eph.f2 = R4(b, p + 128)
    eph.f1 = R4(b, p + 132)
    eph.f0 = R8(b, p + 136)
    if sbf_id == ID_GPSCNAV:
        if R4(b, p + 144) != -2.0e10:
            eph.tgd[0] = R4(b, p + 144)
    eph.fit = 0
    tops_i = tops - 0x100000000 if tops & 0x80000000 else tops
    eph.iodc = tops_i
    eph.iode = tops_i
    eph.toe = gpst2time(eph.week, eph.toes)
    eph.toc = gpst2time(eph.week, tocs)
    eph.ttr = raw.time
    if raw.outtype:
        raw.msgtype = (
            "SBF GPS Decoded C-Navigation Data (PRN=%d, IODE=%d, IODC=%d, TOES=%6.0f )"
            % (prn, eph.iode, eph.iodc, eph.toes)
        )
    if "-EPHALL" not in raw.opt:
        o = raw.nav.eph[sat - 1]
        if eph.iode == o.iode and eph.iodc == o.iodc:
            return 0
    return _set_eph(raw, eph, sat)


def decode_glonav(raw) -> int:
    """
    Decode SBF nav message for GLONASS (navigation data).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 8
    trace(4, "SBF decode_glonav: len=%d\n" % raw.len)
    if raw.len < 96:
        trace(2, "SBF decode_glonav frame length error: len=%d\n" % raw.len)
        return -1
    # SVID 38-61: R01-R24, 63-68: R25-R30
    sat = svid2sat(U1(b, p + 6))
    sys, prn = satsys(sat)
    if sat == 0 or sys != SYS_GLO:
        trace(2, "SBF decode_glonav svid error: svid=%d\n" % U1(b, p + 6))
        return -1
    eph = geph_t()
    tow = U4(b, p) * 0.001
    week = U2(b, p + 4)
    eph.frq = U1(b, p + 7) - 8
    for k in range(3):
        eph.pos[k] = R8(b, p + 8 + 8 * k) * 1000
        eph.vel[k] = R4(b, p + 32 + 4 * k) * 1000.0
        eph.acc[k] = R4(b, p + 44 + 4 * k) * 1000.0
    eph.gamn = R4(b, p + 56)
    eph.taun = R4(b, p + 60)
    eph.dtaun = R4(b, p + 64)
    toes = U4(b, p + 68)
    week_toes = adjust_WN10(week, U2(b, p + 72))
    eph.age = U1(b, p + 76)
    eph.svh = U1(b, p + 77) >> 2
    eph.iode = U2(b, p + 78)
    eph.sva = U2(b, p + 86)
    eph.tof = gpst2time(week, tow)
    eph.toe = gpst2time(week_toes, toes)
    if raw.outtype:
        raw.msgtype = (
            "SBF GLONASS Decoded Navigation Data (PRN=%d, Frequency Number=%d IODE=%d, AGE=%d )"
            % (prn, eph.frq, eph.iode, eph.age)
        )
    if "-EPHALL" not in raw.opt:
        if eph.iode == raw.nav.geph[prn - 1].iode:
            return 0
    eph.sat = sat
    raw.nav.geph[prn - 1] = eph
    raw.ephsat = sat
    raw.ephset = 0
    raw.nav.glo_fcn[prn - 1] = eph.frq + 8
    return 2


def decode_gloutc(raw) -> int:
    """
    Decode SBF gloutc.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 8
    if raw.len < 40:
        trace(1, "SBF decode_gloutc: Block too short\n")
        return -1
    u = raw.nav.utc_glo
    u[1] = R4(b, p + 12)
    u[0] = R8(b, p + 16)
    u[2] = R4(b, p + 24)
    u[3] = R4(b, p + 28)
    if raw.outtype:
        raw.msgtype = "SBF GLONASS UTC Offsets"
    return 9


def decode_galnav(raw) -> int:
    """
    Decode SBF nav message for Galileo (navigation data).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 8
    trace(4, "SBF decode_galnav: len=%d\n" % raw.len)
    if raw.len < 149:
        trace(2, "SBF decode_galnav frame length error: len=%d\n" % raw.len)
        return -1
    prn = U1(b, p + 6) - 70
    sat = satno(SYS_GAL, prn)
    if sat == 0:
        return -1
    if not 1 <= prn <= 36:
        trace(2, "SBF decode_galnav prn error: sat=%d\n" % prn)
        return -1
    eph = eph_t()
    tow = U4(b, p) * 0.001
    eph.week = U2(b, p + 4)
    code = U1(b, p + 7)
    if code not in (2, 16):
        trace(2, "SBF decode_galnav code error: sat=%d code=%d\n" % (prn, code))
        return -1
    eph.code = ((1 << 0) | (1 << 2) | (1 << 9)) if code == 2 else ((1 << 1) | (1 << 8))
    eph.A = _sq(R8(b, p + 8))
    eph.M0 = R8(b, p + 16) * PI
    eph.e = R8(b, p + 24)
    eph.i0 = R8(b, p + 32) * PI
    eph.omg = R8(b, p + 40) * PI
    eph.OMG0 = R8(b, p + 48) * PI
    eph.OMGd = R4(b, p + 56) * PI
    eph.idot = R4(b, p + 60) * PI
    eph.deln = R4(b, p + 64) * PI
    eph.cuc = R4(b, p + 68)
    eph.cus = R4(b, p + 72)
    eph.crc = R4(b, p + 76)
    eph.crs = R4(b, p + 80)
    eph.cic = R4(b, p + 84)
    eph.cis = R4(b, p + 88)
    eph.toes = float(U4(b, p + 92))
    tocs = U4(b, p + 96)
    eph.f2 = R4(b, p + 100)
    eph.f1 = R4(b, p + 104)
    eph.f0 = R8(b, p + 108)
    week_toe = adjust_WN12(eph.week, U2(b, p + 116))
    week_toc = adjust_WN12(eph.week, U2(b, p + 118))
    eph.iode = U2(b, p + 120)
    eph.iodc = 0
    health = U2(b, p + 122)
    svh = 0
    if health & 0x001:
        svh |= (health >> 1) & 7
    if health & 0x010:
        svh |= ((health >> 5) & 7) << 6
    if health & 0x100:
        svh |= ((health >> 9) & 7) << 3
    eph.svh = svh
    sva = U1(b, p + (126 if code == 2 else 125))
    eph.sva = 0 if sva == 255 else sva
    if R4(b, p + 128) != -2.0e10:
        eph.tgd[0] = R4(b, p + 128)
    if R4(b, p + 132) != -2.0e10:
        eph.tgd[1] = R4(b, p + 132)
    eph.fit = 0
    eph.toe = gpst2time(week_toe, eph.toes)
    eph.toc = gpst2time(week_toc, tocs)
    eph.ttr = gpst2time(eph.week, tow)
    if raw.outtype:
        raw.msgtype = (
            "SBF Galileo Decoded Navigation Data (PRN=%d, IODE=%d, IODC=%d, TOES=%6.0f )"
            % (prn, eph.iode, eph.iodc, eph.toes)
        )
    if "-EPHALL" not in raw.opt:
        if eph.iode == raw.nav.eph[sat - 1].iode:
            return 0
    return _set_eph(raw, eph, sat)


def decode_galalm(raw) -> int:
    """
    Decode SBF galalm.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 8
    if raw.len < 61:
        trace(1, "SBF decode_galalm: Block too short\n")
        return -1
    alm = alm_t()
    week = U2(b, p + 4)
    alm.e = R4(b, p + 8)
    alm.toas = float(U4(b, p + 12))
    alm.i0 = R4(b, p + 16) + 0.3
    alm.OMGd = R4(b, p + 20)
    alm.A = _sq(R4(b, p + 24))
    alm.OMG0 = R4(b, p + 28)
    alm.omg = R4(b, p + 32)
    alm.M0 = R4(b, p + 36)
    alm.f1 = R4(b, p + 40)
    alm.f0 = R4(b, p + 44)
    alm.week = week + U1(b, p + 48)
    alm.sat = satno(SYS_GAL, U1(b, p + 49) - 70)
    health = U2(b, p + 50)
    if health & 0x01:
        health &= ~0x007
    if health & 0x08:
        health &= ~0x038
    if health & 0x40:
        health &= ~0x1B0
    alm.svh = health & 0xFFFF
    alm.toa = gpst2time(alm.week, alm.toas)
    alm.svconf = 0
    if alm.sat == 0:
        return -1
    raw.nav.alm[alm.sat - 1] = alm
    if raw.outtype:
        raw.msgtype = "SBF Galileo Almanach (PRN=%d)" % (U1(b, p + 49) - 70)
    return 9


def decode_galion(raw) -> int:
    """
    Decode SBF galion.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 8
    if raw.len < 29:
        trace(1, "SBF decode_galion: Block too short\n")
        return -1
    for i in range(3):
        raw.nav.ion_gal[i] = R4(b, p + 8 + 4 * i)
    raw.nav.ion_gal[3] = 0.0
    if raw.outtype:
        raw.msgtype = "SBF Galileo Ionospheric Data"
    return 9


def decode_galutc(raw) -> int:
    """
    Decode SBF galutc.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    if raw.len < 37:
        trace(1, "SBF decode_galutc: Block too short\n")
        return -1
    _utc_block(raw, raw.nav.utc_gal, 8)
    if raw.outtype:
        raw.msgtype = "SBF Galileo UTC Offsets"
    return 9


def decode_cmpnav(raw) -> int:
    """
    Decode SBF nav message for Compass/BeiDou (navigation data).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    trace(4, "SBF decode_cmpnav: len=%d\n" % raw.len)
    if raw.len < 140:
        trace(2, "SBF decode_cmpnav frame length error: len=%d\n" % raw.len)
        return -1
    prn = (U1(b, 14) - 140) & 0xFF
    sat = satno(SYS_CMP, prn)
    if sat == 0:
        return -1
    if not 1 <= prn <= 32:
        trace(2, "SBF decode_cmpnav prn error: sat=%d\n" % prn)
        return -1
    eph = eph_t()
    eph.sva = U1(b, 18)
    eph.svh = U1(b, 19)
    eph.iodc = U1(b, 20)
    eph.iode = U1(b, 21)
    eph.tgd[0] = R4(b, 24)
    if R4(b, 28) != -2.0e10:
        eph.tgd[1] = R4(b, 28)
    tocs = U4(b, 32)
    eph.f2 = R4(b, 36)
    eph.f1 = R4(b, 40)
    eph.f0 = R4(b, 44)
    eph.crs = R4(b, 48)
    eph.deln = R4(b, 52) * PI
    eph.M0 = R8(b, 56) * PI
    eph.cuc = R4(b, 64)
    eph.e = R8(b, 68)
    eph.cus = R4(b, 76)
    eph.A = _sq(R8(b, 80))
    eph.toes = float(U4(b, 88))
    eph.cic = R4(b, 92)
    eph.OMG0 = R8(b, 96) * PI
    eph.cis = R4(b, 104)
    eph.i0 = R8(b, 108) * PI
    eph.crc = R4(b, 116)
    eph.omg = R8(b, 120) * PI
    eph.OMGd = R4(b, 128) * PI
    eph.idot = R4(b, 132) * PI
    week = (U2(b, 12) - 1356) & 0xFFFF
    week_toc = adjust_WN14(week, U2(b, 136))
    week_toe = adjust_WN14(week, U2(b, 138))
    eph.week = week_toe
    eph.fit = 0
    eph.toe = bdt2gpst(bdt2time(week_toe, eph.toes))
    eph.toc = bdt2gpst(bdt2time(week_toc, tocs))
    eph.ttr = raw.time
    if raw.outtype:
        raw.msgtype = (
            "SBF Compass Decoded Navigation Data (PRN=%d, IODE=%d, IODC=%d, TOES=%6.0f )"
            % (prn, eph.iode, eph.iodc, eph.toes)
        )
    if "-EPHALL" not in raw.opt:
        if eph.iode == raw.nav.eph[sat - 1].iode:
            return 0
    return _set_eph(raw, eph, sat)


def decode_cmpcnav2(raw, sbf_id) -> int:
    """
    Decode SBF cnav2 message for BDS (navigation data).

    :param raw_t raw: receiver raw data control struct
    :param int sbf_id: SBF block number
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 8
    trace(4, "SBF decode_cmpcnav2: len=%d\n" % raw.len)
    if raw.len < 164:
        trace(2, "SBF decode_cmpcnav2 frame length error: len=%d\n" % raw.len)
        return -1
    prn = U1(b, p + 6)
    sat = satno(SYS_CMP, prn) & 0xFF
    if sat == 0:
        return -1
    if not 1 <= prn <= 37:
        trace(2, "SBF decode_cmpcnav2 prn error: sat=%d\n" % prn)
        return -1
    eph = eph_t()
    eph.week = U2(b, p + 4)
    eph.flag = U1(b, p + 7)
    eph.toes = float(U4(b, p + 8))
    eph.A = R8(b, p + 12)
    eph.Adot = R8(b, p + 20)
    eph.deln = R4(b, p + 28) * PI
    eph.ndot = R4(b, p + 32)
    eph.M0 = R8(b, p + 36) * PI
    eph.e = R8(b, p + 44)
    eph.omg = R8(b, p + 52) * PI
    eph.OMG0 = R8(b, p + 60) * PI
    eph.OMGd = R8(b, p + 68) * PI
    eph.i0 = R8(b, p + 76) * PI
    eph.idot = R4(b, p + 84) * PI
    eph.cis = R4(b, p + 88)
    eph.cic = R4(b, p + 92)
    eph.crs = R4(b, p + 96)
    eph.crc = R4(b, p + 100)
    eph.cus = R4(b, p + 104)
    eph.cuc = R4(b, p + 108)
    tocs = U4(b, p + 112)
    eph.f2 = R4(b, p + 116)
    eph.f1 = R4(b, p + 120)
    eph.f0 = R8(b, p + 124)
    tops = U4(b, p + 132)
    eph.sva = U1(b, p + 139)
    eph.svh = U1(b, p + 140)
    v = [R4(b, p + 144), R4(b, p + 148), R4(b, p + 152)]
    if sbf_id == ID_BDSCNAV1:
        for k, t in zip(v, (4, 2, 3)):
            if k != -2.0e10:
                eph.tgd[t] = k
    elif sbf_id == ID_BDSCNAV2:
        for k, t in zip(v, (5, 3, 2)):
            if k != -2.0e10:
                eph.tgd[t] = k
    elif sbf_id == ID_BDSCNAV3:
        if v[0] != -2.0e10:
            eph.tgd[1] = v[0]
    eph.fit = 0
    tops_i = tops - 0x100000000 if tops & 0x80000000 else tops
    eph.iodc = tops_i
    eph.iode = tops_i
    eph.toe = gpst2time(eph.week, eph.toes)
    eph.toc = gpst2time(eph.week, tocs)
    eph.ttr = raw.time
    if raw.outtype:
        raw.msgtype = (
            "SBF BDS Decoded C-Navigation 2 Data (PRN=%d, IODE=%d, IODC=%d, TOES=%6.0f )"
            % (prn, eph.iode, eph.iodc, eph.toes)
        )
    if "-EPHALL" not in raw.opt:
        o = raw.nav.eph[sat - 1]
        if eph.iode == o.iode and eph.iodc == o.iodc:
            return 0
    return _set_eph(raw, eph, sat)


def decode_cmpalm(raw) -> int:
    """
    Decode SBF cmpalm.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 8
    if raw.len < 60:
        trace(1, "SBF decode_cmpalm: Block too short\n")
        return -1
    alm = alm_t()
    week = U2(b, p + 4)
    alm.sat = satno(SYS_CMP, U1(b, p + 6) - 140)
    alm.week = adjust_WN8(week, U1(b, p + 7))
    alm.toas = float(U4(b, p + 8))
    alm.A = _sq(R4(b, p + 12))
    alm.e = R4(b, p + 16)
    alm.omg = R4(b, p + 20)
    alm.M0 = R4(b, p + 24)
    alm.OMG0 = R4(b, p + 28)
    alm.OMGd = R4(b, p + 32)
    alm.i0 = R4(b, p + 36)
    alm.f0 = R4(b, p + 40)
    alm.f1 = R4(b, p + 44)
    alm.svh = U2(b, p + 48)
    alm.svconf = 0
    alm.toa = gpst2time(alm.week, alm.toas)
    if alm.sat == 0:
        return -1
    raw.nav.alm[alm.sat - 1] = alm
    if raw.outtype:
        raw.msgtype = "SBF Compass Almanach (PRN=%d)" % U1(b, p + 6)
    return 9


def decode_cmpion(raw) -> int:
    """
    Decode SBF cmpion.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 8
    if raw.len < 48:
        trace(1, "SBF decode_cmpion: Block too short\n")
        return -1
    for i in range(8):
        raw.nav.ion_cmp[i] = R4(b, p + 8 + 4 * i)
    if raw.outtype:
        raw.msgtype = "SBF Compass Ionospheric Data"
    return 9


def decode_cmputc(raw) -> int:
    """
    Decode SBF cmputc.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 8
    if raw.len < 32:
        trace(1, "SBF decode_cmputc: Block too short\n")
        return -1
    week = U2(b, p + 4)
    u = raw.nav.utc_cmp
    u[1] = R4(b, p + 8)
    u[0] = R8(b, p + 12)
    u[2] = 0.0
    u[3] = 0.0
    u[4] = float(I1(b, p + 20))
    u[5] = float(adjust_WN8(week, U1(b, p + 21)))
    u[6] = float(U1(b, p + 22))
    u[7] = float(I1(b, p + 23))
    if raw.outtype:
        raw.msgtype = "SBF Compass UTC Offsets"
    return 9


def decode_qzssnav(raw) -> int:
    """
    Decode SBF nav message for QZSS (navigation data).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    trace(4, "SBF decode_qzssnav: len=%d\n" % raw.len)
    if raw.len < 140:
        trace(2, "SBF decode_qzssnav frame length error: len=%d\n" % raw.len)
        return -1
    svid = U1(b, 14)
    sat = svid2sat(svid)
    if sat == 0:
        trace(2, "SBF decode_qzssnav svid error: svid=%d prn=%d\n" % (svid, svid - 180))
        return -1
    week = U2(b, 12)
    eph = eph_t()
    eph.code = U1(b, 18)
    eph.sva = U1(b, 19)
    eph.svh = U1(b, 20)
    eph.iodc = U2(b, 22)
    eph.iode = U1(b, 24)
    eph.fit = 4 if U1(b, 26) else 2
    if R4(b, 28) != -2.0e10:
        eph.tgd[0] = R4(b, 28)
    toc = float(U4(b, 32))
    eph.f2 = R4(b, 36)
    eph.f1 = R4(b, 40)
    eph.f0 = R4(b, 44)
    eph.crs = R4(b, 48)
    eph.deln = R4(b, 52) * PI
    eph.M0 = R8(b, 56) * PI
    eph.cuc = R4(b, 64)
    eph.e = R8(b, 68)
    eph.cus = R4(b, 76)
    eph.A = _sq(R8(b, 80))
    eph.toes = float(U4(b, 88))
    eph.cic = R4(b, 92)
    eph.OMG0 = R8(b, 96) * PI
    eph.cis = R4(b, 104)
    eph.i0 = R8(b, 108) * PI
    eph.crc = R4(b, 116)
    eph.omg = R8(b, 120) * PI
    eph.OMGd = R4(b, 128) * PI
    eph.idot = R4(b, 132) * PI
    week_oc = U2(b, 136)
    week_oe = U2(b, 138)
    eph.week = adjust_WN10(week, week_oc)
    eph.toe = gpst2time(adjust_WN10(week, week_oe), eph.toes)
    eph.toc = gpst2time(eph.week, toc)
    eph.ttr = raw.time
    if raw.outtype:
        raw.msgtype = (
            "SBF QZSS Decoded Navigation Data (PRN=%d, IODE=%d, IODC=%d, TOES=%6.0f )"
            % (svid - 180, eph.iode, eph.iodc, eph.toes)
        )
    if "-EPHALL" not in raw.opt:
        if eph.iode == raw.nav.eph[sat - 1].iode:
            return 0
    return _set_eph(raw, eph, sat)


def decode_geonav(raw) -> int:
    """
    Decode SBF nav message for SBAS (navigation data).

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 8
    trace(4, "SBF decode_geonav: len=%d\n" % raw.len)
    if raw.len < 104:
        trace(2, "SBF decode_geonav frame length error: len=%d\n" % raw.len)
        return -1
    prn = U1(b, p + 6)
    sat = satno(SYS_SBS, prn)
    if not 120 <= prn <= 140:
        trace(2, "SBF decode_geonav prn error: sat=%d\n" % prn)
        return -1
    if sat == 0:
        return -1
    eph = seph_t()
    tow = U4(b, p) * 0.001
    week = U2(b, p + 4)
    eph.sva = U2(b, p + 10)
    tod = U4(b, p + 12)
    for k in range(3):
        eph.pos[k] = R8(b, p + 16 + 8 * k)
        eph.vel[k] = R8(b, p + 40 + 8 * k)
        eph.acc[k] = R8(b, p + 64 + 8 * k)
    eph.af0 = R4(b, p + 88)
    eph.af1 = R4(b, p + 92)
    eph.tof = gpst2time(week, tow)
    eph.t0 = adjday(eph.tof, tod)
    eph.svh = 1 if eph.sva == 15 else 0
    trace(2, "sat=%2d, week=%d, tow=%f\n" % (sat, week, tow))
    if raw.outtype:
        raw.msgtype = "SBF SBAS Decoded Navigation Data (PRN=%d, TOW=%f, SVA=%d )" % (
            prn,
            tow,
            eph.sva,
        )
    if "-EPHALL" not in raw.opt:
        o = raw.nav.seph[prn - 120]
        if abs(timediff(eph.t0, o.t0)) < 1.0 and eph.sva == o.sva:
            return 0
    eph.sat = sat
    raw.nav.seph[prn - 120] = eph
    raw.ephsat = eph.sat
    raw.ephset = 0
    return 2


# SBAS correction blocks ----------------------------------------------------
def decode_sbsfast(raw) -> int:
    """
    Decode SBAS message types 2-5 and 0: fast corrections.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 8
    if raw.len < 20:
        trace(1, "SBF decode_sbsfast: Block too short\n")
        return -1
    prn = U1(b, p + 6)
    if prn < 120 or prn > 140:
        return -1
    sat = satno(SYS_SBS, prn)
    if sat == 0:
        return -1
    if raw.outtype:
        raw.msgtype = "SBF SBAS Ionosphere Fast Correction from PRN=%d" % prn
    tow = U4(b, p) * 0.001
    week = U2(b, p + 4)
    type_ = U1(b, p + 7)
    ss = raw.nav.sbssat
    if ss.iodp != U1(b, p + 8):
        return 0
    iodf = U1(b, p + 9)
    sbCount = U1(b, p + 10)
    sbLength = U1(b, p + 11)
    if type_ > 5 or type_ == 1:
        return -1
    for i in range(sbCount):
        # PRNMaskNo: sequence number in the PRN mask, 0 if the sub-block is to be discarded
        no = U1(b, p + 12 + i * sbLength)
        if no == 0 or no > ss.nsat:
            continue
        j = no - 1
        fc = ss.sat[j].fcorr
        t0_old = fc.t0
        prc_old = fc.prc
        fc.t0 = gpst2time(week, tow)
        fc.udre = U1(b, p + 12 + i * sbLength + 1)
        fc.prc = R4(b, p + 12 + i * sbLength + 4)
        dt = timediff(fc.t0, t0_old)
        if t0_old.time == 0 or dt <= 0.0 or 18.0 < dt or fc.ai == 0:
            fc.rrc = 0.0
            fc.dt = 0.0
        else:
            fc.rrc = (fc.prc - prc_old) / dt
            fc.dt = dt
        fc.iodf = iodf
    trace(5, "SBF decode_sbsfast: type=%d iodf=%d\n" % (U1(b, p + 9), iodf))
    return 3


def decode_sbsprnmask(raw) -> int:
    """
    Decode type 1: PRN masks.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 8
    if raw.len < 17:
        trace(1, "SBF decode_sbsprnmask: Block too short\n")
        return -1
    prn = U1(b, p + 6)
    if prn < 120 or prn > 139:
        return -1
    ss = raw.nav.sbssat
    ss.iodp = U1(b, p + 7)
    ss.nsat = U1(b, p + 8)
    if raw.outtype:
        raw.msgtype = "SBF SBAS PRN Mask from PRN=%d" % prn
    n = 0
    while n < ss.nsat and n < MAXSAT:
        i = U1(b, p + 9 + n)
        if i <= 37:
            sat = satno(SYS_GPS, i)
        elif i <= 61:
            sat = satno(SYS_GLO, i - 37)
        elif i <= 119:
            sat = 0
        elif i <= 138:
            sat = satno(SYS_SBS, i)
        elif i <= 182:
            sat = 0
        elif i <= 192:
            sat = satno(SYS_SBS, i + 10)
        elif i <= 202:
            sat = satno(SYS_QZS, i)
        else:
            sat = 0
        ss.sat[n].sat = sat
        n += 1
    trace(5, "SBF decode_sbsprnmask: nprn=%d iodp=%d\n" % (n, ss.iodp))
    return 3


def decode_sbsintegriy(raw) -> int:
    """
    Decode type 6: integrity info.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 6
    if raw.len < 71:
        trace(1, "SBF decode_sbsintegriy: Block too short\n")
        return -1
    prn = U1(b, p + 8)
    if prn < 120 or prn > 139:
        return -1
    if raw.outtype:
        raw.msgtype = "SBF SABS Integrity Data from PRN=%d" % prn
    iodf = [U1(b, p + 10 + i) for i in range(4)]
    ss = raw.nav.sbssat
    i = 0
    while i < ss.nsat and i < 51:
        if ss.sat[i].fcorr.iodf == iodf[i // 13]:
            ss.sat[i].fcorr.udre = U1(b, p + 14 + i)
        i += 1
    return 3


def decode_sbsfastcorrdegr(raw) -> int:
    """
    Decode type 7: fast correction degradation factor.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 6
    if raw.len < 68:
        trace(1, "SBF decode_sbsfastcorrdegr: Block too short\n")
        return -1
    prn = U1(b, p + 8)
    if prn < 120 or prn > 139:
        return -1
    if raw.outtype:
        raw.msgtype = "SBF SBAS Fast Correction Degradation Factor from PRN=%d" % prn
    ss = raw.nav.sbssat
    if ss.iodp != U1(b, p + 9):
        return 0
    ss.tlat = U1(b, p + 10)
    i = 0
    while i < ss.nsat and i < MAXSAT:
        ss.sat[i].fcorr.ai = U1(b, p + 11 + i)
        i += 1
    return 0


def decode_sbsionodelay(raw) -> int:
    """
    Decode type 26: ionospheric delay corrections.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 8
    if raw.len < 20:
        trace(1, "SBF decode_sbsionodelay: Block too short\n")
        return -1
    prn = U1(b, p + 6)
    if prn < 120 or prn > 139:
        return -1
    if raw.outtype:
        raw.msgtype = "SBF SBAS Ionospheric Delay Correction from PRN=%d" % prn
    band = U1(b, p + 7)
    if band > MAXBAND or raw.nav.sbsion[band].iodi != U1(b, p + 8):
        return 0
    tow = U4(b, p) * 0.001
    week = U2(b, p + 4)
    count = U1(b, p + 9)
    sbLength = U1(b, p + 10)
    if count != 15:
        trace(1, "SBF decode_sbsionodelay: wrong number of IDC blocks: %d\n" % count)
        return -1
    for i in range(count):
        j = U1(b, p + 12 + i * sbLength)
        give = U1(b, p + 12 + i * sbLength + 1)
        if j >= len(raw.nav.sbsion[band].igp):
            continue  # (C writes out of bounds)
        igp = raw.nav.sbsion[band].igp[j]
        igp.t0 = gpst2time(week, tow)
        igp.delay = R4(b, p + 12 + i * sbLength + 4)
        igp.give = give
        if igp.give >= 16:
            igp.give = 0
    return 3


def decode_sbsigpmask(raw) -> int:
    """
    Decode SBAS message type 18: ionospheric grid point masks.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 8
    if raw.len < 20:
        trace(1, "SBF decode_sbsigpmask: Block too short\n")
        return -1
    prn = U1(b, p + 6)
    if prn < 120 or prn > 139:
        return -1
    if raw.outtype:
        raw.msgtype = "SBF SBAS Ionospheric Grid Points from PRN=%d" % prn
    band = U1(b, p + 8)
    if band <= 8:
        tb = IGPBAND1[band]
        m = 8
    elif band <= 10:
        tb = IGPBAND2[band - 9]
        m = 5
    else:
        return 0
    si = raw.nav.sbsion[band]
    si.iodi = U1(b, p + 9)
    si.nigp = U1(b, p + 10)
    n = 0
    while n < si.nigp:
        i = U1(b, p + 11 + n)
        for j in range(m):
            x, y, bits, bite = tb[j]
            if i < bits or bite < i:
                continue
            if n < len(si.igp):
                si.igp[n].lat = y[i - bits] if band <= 8 else x
                si.igp[n].lon = x if band <= 8 else y[i - bits]
            n += 1
            break
        n += 1
    return 3


def decode_sbslongcorrh(raw) -> int:
    """
    Decode long term correction.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 8
    if raw.len < 20:
        trace(1, "SBF decode_sbslongcorrh: Block too short\n")
        return -1
    prn = U1(b, p + 6)
    if prn < 120 or prn > 139:
        return -1
    if raw.outtype:
        raw.msgtype = "SBF SBAS Long Term Corrections from PRN=%d" % prn
    tow = U4(b, p) * 0.001
    week = U2(b, p + 4)
    count = U1(b, p + 7)
    sbLength = U1(b, p + 8)
    if count > 4:
        return -1
    for i in range(count):
        q = p + 12 + i * sbLength
        no = U1(b, q + 1)
        if no < 1 or no > MAXSAT:
            continue  # (C indexes out of bounds)
        lc = raw.nav.sbssat.sat[no - 1].lcorr
        lc.iode = U1(b, q + 3)
        lc.dpos[0] = R4(b, q + 4)
        lc.dpos[1] = R4(b, q + 8)
        lc.dpos[2] = R4(b, q + 12)
        lc.daf0 = R4(b, q + 28)
        if U1(b, q) == 1:
            if i < 3:
                lc.dvel[i] = R4(b, q + 24)  # (sic) C writes dvel[i] three times
            lc.daf1 = R4(b, q + 32)
            t = U4(b, q + 36) - math.fmod(tow, 86400)
            if t <= -43200:
                t += 86400
            elif t > 43200:
                t -= 86400
            lc.t0 = gpst2time(week, tow + t)
        else:
            lc.dvel[0] = lc.dvel[1] = lc.dvel[2] = 0.0
            lc.daf1 = 0.0
            lc.t0 = gpst2time(week, tow)
    return 3


def decode_extevent(raw) -> int:
    """
    Decode external event block.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    p = 8
    if raw.len < 20:
        trace(1, "SBF decode_extevent: Block too short\n")
        return -1
    tow = U4(b, p) * 0.001
    week = U2(b, p + 4)
    source = U1(b, p + 6)
    polarity = U1(b, p + 7)
    offset = R4(b, p + 8)
    clk_bias = R8(b, p + 12)
    if clk_bias == -2e10:
        clk_bias = 0
    eventime = gpst2time(week, tow + offset - clk_bias)
    raw.obs.flag = 1 + source
    raw.obs.data[0].eventime = eventime
    raw.obs.tmcount += 1
    if raw.outtype:
        raw.msgtype = "SBF external event WN=%d, tow=%f: source=%d, polarity=%d" % (
            week,
            tow + offset - clk_bias,
            source,
            polarity,
        )
    return 0


def decode_rxsetup(raw) -> int:
    """
    Decode SBF ReceiverSetup.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    if raw.len < 264:
        trace(1, "SBF decode_rxsetup: Block too short len=%d\n" % raw.len)
        return -1
    if raw.outtype:
        raw.msgtype = "SBF RX Setup"
    st = raw.sta
    st.name = cstr(b, 16, 60)
    st.markerno = cstr(b, 76, 20)
    st.observer = cstr(b, 96, 20)
    st.agency = cstr(b, 116, 40)
    st.recsno = cstr(b, 156, 20)
    st.rectype = cstr(b, 176, 20)
    st.recver = cstr(b, 196, 20)
    st.antsno = cstr(b, 216, 20)
    st.antdes = cstr(b, 236, 20)
    st.del_[2] = R4(b, 256)
    st.del_[0] = R4(b, 260)
    st.del_[1] = R4(b, 264)
    st.deltype = 0
    if raw.len > 288:
        st.markertype = cstr(b, 268, 20)
    if raw.len > 402:
        pos = [R8(b, 368), R8(b, 376), R4(b, 384)]
        if pos[0] != -2e10 and pos[1] != -2e10 and pos[2] != -2e10:
            st.pos = pos2ecef(pos)
    return 5


def _dec_cnav2(raw):
    return decode_cmpcnav2(raw, U2(raw.buff, 4) & 0x1FFF)


def _dec_gpscnav(raw):
    return decode_gpscnav(raw, U2(raw.buff, 4) & 0x1FFF)


_DECODE = {
    ID_MEASEPOCH: decode_measepoch,
    ID_MEASEPOCHEXTRA: decode_measepochextra,
    ID_MEASE3RNG: decode_meas3ranges,
    ID_MEASE3DOPPLER: decode_meas3Doppler,
    ID_MEASE3CN: decode_meas3CN,
    ID_GPSRAWCA: lambda r: decode_gpsrawcanav(r, SYS_GPS),
    ID_GPSRAWL2C: lambda r: decode_gpsrawcnav(r, SYS_GPS),
    ID_GPSRAWL5: lambda r: decode_gpsrawcnav(r, SYS_GPS),
    ID_GLORAWCA: decode_glorawcanav,
    ID_GALRAWINAV: decode_galrawinav,
    ID_GALRAWFNAV: decode_galrawfnav,
    ID_GEORAWL1: decode_georaw,
    ID_GEORAWL5: decode_georaw,
    ID_BDSRAW: decode_cmpraw,
    ID_QZSRAWL1CA: lambda r: decode_gpsrawcanav(r, SYS_QZS),
    ID_QZSRAWL2C: lambda r: decode_gpsrawcnav(r, SYS_QZS),
    ID_QZSRAWL5: lambda r: decode_gpsrawcnav(r, SYS_QZS),
    ID_IRNSSRAW: decode_navicraw,
    ID_GPSNAV: decode_gpsnav,
    ID_GPSALM: decode_gpsalm,
    ID_GPSION: decode_gpsion,
    ID_GPSUTC: decode_gpsutc,
    ID_GPSCNAV: _dec_gpscnav,
    ID_GPSCNAV2: _dec_gpscnav,
    ID_GLONAV: decode_glonav,
    ID_GLOTIME: decode_gloutc,
    ID_GALNAV: decode_galnav,
    ID_GALALM: decode_galalm,
    ID_GALION: decode_galion,
    ID_GALUTC: decode_galutc,
    ID_BDSNAV: decode_cmpnav,
    ID_BDSCNAV1: _dec_cnav2,
    ID_BDSCNAV2: _dec_cnav2,
    ID_BDSCNAV3: _dec_cnav2,
    ID_BDSALM: decode_cmpalm,
    ID_BDSION: decode_cmpion,
    ID_BDSUTC: decode_cmputc,
    ID_QZSSNAV: decode_qzssnav,
    ID_GEOMT00: decode_sbsfast,
    ID_GEOPRNMASK: decode_sbsprnmask,
    ID_GEOFASTCORR: decode_sbsfast,
    ID_GEOINTEGRITY: decode_sbsintegriy,
    ID_GEOFASTCORRDEGR: decode_sbsfastcorrdegr,
    ID_GEONAV: decode_geonav,
    ID_GEOIGPMASK: decode_sbsigpmask,
    ID_GEOLONGTERMCOR: decode_sbslongcorrh,
    ID_GEOIONODELAY: decode_sbsionodelay,
    ID_EXTEVENT: decode_extevent,
    ID_RXSETUP: decode_rxsetup,
}


def decode_sbf(raw) -> int:
    """
    Decode SBF raw message.

    :param raw_t raw: receiver raw data control struct
    :return: status (-1: error message, 0: no message, 1: observation data, 2:
        ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC parameters)
    :rtype: int
    """
    b = raw.buff
    type_ = U2(b, 4) & 0x1FFF
    trace(3, "decode_sbf: type=%04x len=%d\n" % (type_, raw.len))
    crc = U2(b, 2)
    if sbf_checksum(b[4 : raw.len], raw.len - 4) != crc:
        trace(2, "sbf checksum error: type=%04x len=%d\n" % (type_, raw.len))
        return -1
    if raw.len < 14:
        trace(2, "sbf length error: type=%d len=%d\n" % (type_, raw.len))
        return -1
    tow = U4(b, 8)
    week = U2(b, 12)
    if tow != 4294967295 and week != 65535:
        raw.time = gpst2time(week, tow * 0.001)
    else:
        trace(2, "sbf tow/week error: type=%d len=%d\n" % (type_, raw.len))
        if type_ != ID_RXSETUP:
            return -1
    if raw.outtype:
        raw.msgtype = "SBF %4d (%4d): %s" % (type_, raw.len, time2str(raw.time, 2))
    if type_ == ID_MEASEPOCH_END:
        if raw.outtype:
            raw.msgtype = "SBF Measurement Epoch End"
        return flushobuf(raw)
    fn = _DECODE.get(type_)
    if fn is None:
        trace(3, "decode_sbf: unused frame type=%04x len=%d\n" % (type_, raw.len))
        return 0
    return fn(raw)


def sync_sbf(buff, data: int) -> bool:
    """
    Sync to the beginning of a block.

    :param bytearray buff: data buffer
    :param int data: data byte (0-255)
    :return: True if the start of a message was found
    :rtype: bool
    """
    buff[0] = buff[1]
    buff[1] = data
    return buff[0] == SBF_SYNC1 and buff[1] == SBF_SYNC2


def input_sbf(raw, data: int) -> int:
    """
    Input SBF raw data from stream (one byte).

    :param raw_t raw: receiver raw data control struct
    :param int data: stream data (1byte)
    :return: status (-2: end of file, -1: error message, 0: no message, 1: observation
        data, 2: ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC
        parameters)
    :rtype: int
    """
    trace(5, "input_sbf: data=%02x\n" % data)
    if raw.nbyte == 0:
        if sync_sbf(raw.buff, data):
            raw.nbyte = 2
        return 0
    raw.buff[raw.nbyte] = data
    raw.nbyte += 1
    if raw.nbyte < 8:
        return 0
    raw.len = U2(raw.buff, 6)
    if raw.len > MAXRAWLEN:
        trace(2, "sbf length error: len=%d\n" % raw.len)
        raw.nbyte = 0
        return -1
    if raw.nbyte < raw.len:
        return 0
    raw.nbyte = 0
    return decode_sbf(raw)


def input_sbff(raw, fp) -> int:
    """
    Input SBF raw data from file (fp: rtcm.CFile).

    :param raw_t raw: receiver raw data control struct
    :param CFile fp: file pointer
    :return: status (-2: end of file, -1: error message, 0: no message, 1: observation
        data, 2: ephemeris, 3: SBAS message, 5: station parameters, 9: ion/UTC
        parameters)
    :rtype: int
    """
    trace(4, "input_sbff:\n")
    if raw.nbyte == 0:
        i = 0
        while True:
            data = fgetc(fp)
            if data < 0:
                return -2
            if sync_sbf(raw.buff, data):
                break
            if i >= MAXRAWLEN:
                return 0
            i += 1
    bb = fread(fp, 6)
    if len(bb) < 6:
        return -2
    raw.buff[2:8] = bb
    raw.nbyte = 8
    raw.len = U2(raw.buff, 6)
    if raw.len > MAXRAWLEN:
        trace(2, "sbf length error: len=%d\n" % raw.len)
        raw.nbyte = 0
        return -1
    n = raw.len - 8
    bb = fread(fp, n) if n > 0 else b""
    if len(bb) < n:
        return -2
    if n > 0:
        raw.buff[8 : 8 + n] = bb
    raw.nbyte = 0
    return decode_sbf(raw)
