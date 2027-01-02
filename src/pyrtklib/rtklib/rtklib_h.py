"""
rtklib_h.py

Python port of rtklib.h (rtklibexplorer RTKLIB 2.5.1 "demo5"/EX):
constants and data structures.

Build-time options replicate the rtklibexplorer Windows/Qt builds:
ENAGLO ENAQZS ENACMP ENAGAL ENAIRN, NFREQ=6 (env PYRTKLIB_NFREQ), NEXOBS=3.

C structs are represented by Python classes using ``__slots__``.
Fixed-size C arrays are represented by Python lists of the same length so
that index-based logic (including persistent "stale" entries that the C code
relies on) behaves identically.

Copyright (C) 2007-2020 T.Takasu, rtklibexplorer contributors (BSD-2-Clause).
Python port for PyRTKLIB.
"""

import copy
import os as _os

# constants -----------------------------------------------------------------
VER_RTKLIB = "EX"
PATCH_LEVEL = "2.5.1"
COPYRIGHT_RTKLIB = "Copyright (C) 2007-2020 T.Takasu\nAll rights reserved."

PI = 3.1415926535897932
D2R = PI / 180.0
R2D = 180.0 / PI
CLIGHT = 299792458.0
SC2RAD = 3.1415926535898
AU = 149597870691.0
AS2R = D2R / 3600.0

OMGE = 7.2921151467e-5
RE_WGS84 = 6378137.0
FE_WGS84 = 1.0 / 298.257223563
HION = 350000.0
TECK = 40.308193e16  # TECU to delay: TECK/freq^2 (m/TECU)

MAXFREQ = 6

FREQL1 = 1.57542e9
FREQL2 = 1.22760e9
FREQE5b = 1.20714e9
FREQL5 = 1.17645e9
FREQL6 = 1.27875e9
FREQE5ab = 1.191795e9
FREQs = 2.492028e9
FREQ1_GLO = 1.60200e9
DFRQ1_GLO = 0.56250e6
FREQ2_GLO = 1.24600e9
DFRQ2_GLO = 0.43750e6
FREQ3_GLO = 1.202025e9
FREQ1a_GLO = 1.600995e9
FREQ2a_GLO = 1.248060e9
FREQ1_CMP = 1.561098e9
FREQ2_CMP = 1.20714e9
FREQ3_CMP = 1.26852e9

EFACT_GPS = 1.0
EFACT_GLO = 1.5
EFACT_GAL = 1.0
EFACT_QZS = 1.0
EFACT_CMP = 1.0
EFACT_IRN = 1.5
EFACT_SBS = 3.0

SYS_NONE = 0x00
SYS_GPS = 0x01
SYS_SBS = 0x02
SYS_GLO = 0x04
SYS_GAL = 0x08
SYS_QZS = 0x10
SYS_CMP = 0x20
SYS_IRN = 0x40
SYS_LEO = 0x80
SYS_ALL = 0xFF

RNX_SYS_GPS = 0
RNX_SYS_GLO = 1
RNX_SYS_GAL = 2
RNX_SYS_QZS = 3
RNX_SYS_SBS = 4
RNX_SYS_CMP = 5
RNX_SYS_IRN = 6
RNX_NUMSYS = 7

TSYS_GPS = 0
TSYS_UTC = 1
TSYS_GLO = 2
TSYS_GAL = 3
TSYS_QZS = 4
TSYS_CMP = 5
TSYS_IRN = 6

# NFREQ: 6 as the rtklibexplorer RTKCONV and RTKPLOT builds (rtkconv.cbproj
# NFREQ=6). The environment variable PYRTKLIB_NFREQ (1-6) overrides it, as
# the C compile-time define does, e.g. 3 to match a C build with NFREQ=3.
NFREQ = 6
try:
    NFREQ = min(max(int(_os.environ.get("PYRTKLIB_NFREQ", NFREQ)), 1), 6)
except ValueError:
    pass
NFREQGLO = 2
NEXOBS = 3
NFE = NFREQ + NEXOBS

MINPRNGPS = 1
MAXPRNGPS = 32
NSATGPS = MAXPRNGPS - MINPRNGPS + 1
NSYSGPS = 1

MINPRNGLO = 1
MAXPRNGLO = 27
NSATGLO = MAXPRNGLO - MINPRNGLO + 1
NSYSGLO = 1

MINPRNGAL = 1
MAXPRNGAL = 36
NSATGAL = MAXPRNGAL - MINPRNGAL + 1
NSYSGAL = 1

MINPRNQZS = 193
MAXPRNQZS = 202
MINPRNQZS_S = 183
MAXPRNQZS_S = 191
NSATQZS = MAXPRNQZS - MINPRNQZS + 1
NSYSQZS = 1

MINPRNCMP = 1
MAXPRNCMP = 50
NSATCMP = MAXPRNCMP - MINPRNCMP + 1
NSYSCMP = 1

MINPRNIRN = 1
MAXPRNIRN = 14
NSATIRN = MAXPRNIRN - MINPRNIRN + 1
NSYSIRN = 1

MINPRNLEO = 0
MAXPRNLEO = 0
NSATLEO = 0
NSYSLEO = 0

NSYS = NSYSGPS + NSYSGLO + NSYSGAL + NSYSQZS + NSYSCMP + NSYSIRN + NSYSLEO

MINPRNSBS = 120
MAXPRNSBS = 158
NSATSBS = MAXPRNSBS - MINPRNSBS + 1

MAXSAT = NSATGPS + NSATGLO + NSATGAL + NSATQZS + NSATCMP + NSATIRN + NSATSBS + NSATLEO

MAXSTA = 255
MAXOBS = 96
MAXRCV = 64
MAXOBSTYPE = 64
DTTOL = 0.025
MAXDTOE = 7200.0
MAXDTOE_QZS = 7200.0
MAXDTOE_GAL = 14400.0
MAXDTOE_CMP = 21600.0
MAXDTOE_GLO = 1800.0
MAXDTOE_IRN = 7200.0
MAXDTOE_SBS = 360.0
MAXDTOE_S = 86400.0
MAXGDOP = 300.0
MAXEXFILE = 1024
MAXCOMMENT = 100
MAXANT = 64
MAXLEAPS = 64
MAX_CODE_BIASES = 4

RNX2VER = 2.10
RNX3VER = 3.00

OBSTYPE_PR = 0x01
OBSTYPE_CP = 0x02
OBSTYPE_DOP = 0x04
OBSTYPE_SNR = 0x08
OBSTYPE_ALL = 0x0F

FREQTYPE_L1 = 0x01
FREQTYPE_L2 = 0x02
FREQTYPE_L3 = 0x04
FREQTYPE_L4 = 0x08
FREQTYPE_L5 = 0x10
FREQTYPE_L6 = 0x20
FREQTYPE_ALL = 0x3F

CODE_NONE = 0
CODE_L1C = 1
CODE_L1P = 2
CODE_L1W = 3
CODE_L1Y = 4
CODE_L1M = 5
CODE_L1N = 6
CODE_L1S = 7
CODE_L1L = 8
CODE_L1E = 9
CODE_L1A = 10
CODE_L1B = 11
CODE_L1X = 12
CODE_L1Z = 13
CODE_L2C = 14
CODE_L2D = 15
CODE_L2S = 16
CODE_L2L = 17
CODE_L2X = 18
CODE_L2P = 19
CODE_L2W = 20
CODE_L2Y = 21
CODE_L2M = 22
CODE_L2N = 23
CODE_L5I = 24
CODE_L5Q = 25
CODE_L5X = 26
CODE_L7I = 27
CODE_L7Q = 28
CODE_L7X = 29
CODE_L6A = 30
CODE_L6B = 31
CODE_L6C = 32
CODE_L6X = 33
CODE_L6Z = 34
CODE_L6S = 35
CODE_L6L = 36
CODE_L8I = 37
CODE_L8Q = 38
CODE_L8X = 39
CODE_L2I = 40
CODE_L2Q = 41
CODE_L6I = 42
CODE_L6Q = 43
CODE_L3I = 44
CODE_L3Q = 45
CODE_L3X = 46
CODE_L1I = 47
CODE_L1Q = 48
CODE_L5A = 49
CODE_L5B = 50
CODE_L5C = 51
CODE_L9A = 52
CODE_L9B = 53
CODE_L9C = 54
CODE_L9X = 55
CODE_L1D = 56
CODE_L5D = 57
CODE_L5P = 58
CODE_L5Z = 59
CODE_L6E = 60
CODE_L7D = 61
CODE_L7P = 62
CODE_L7Z = 63
CODE_L8D = 64
CODE_L8P = 65
CODE_L4A = 66
CODE_L4B = 67
CODE_L4X = 68
CODE_L6D = 69
CODE_L6P = 70
MAXCODE = 70

PMODE_SINGLE = 0
PMODE_DGPS = 1
PMODE_KINEMA = 2
PMODE_STATIC = 3
PMODE_STATIC_START = 4
PMODE_MOVEB = 5
PMODE_FIXED = 6
PMODE_PPP_KINEMA = 7
PMODE_PPP_STATIC = 8
PMODE_PPP_FIXED = 9

SOLQ_NONE = 0
SOLQ_FIX = 1
SOLQ_FLOAT = 2
SOLQ_SBAS = 3
SOLQ_DGPS = 4
SOLQ_SINGLE = 5
SOLQ_PPP = 6
SOLQ_DR = 7

SOLTYPE_FORWARD = 0

IONOOPT_OFF = 0
IONOOPT_BRDC = 1
IONOOPT_SBAS = 2
IONOOPT_IFLC = 3
IONOOPT_EST = 4
IONOOPT_TEC = 5
IONOOPT_QZS = 6

TROPOPT_OFF = 0
TROPOPT_SAAS = 1
TROPOPT_SBAS = 2
TROPOPT_EST = 3
TROPOPT_ESTG = 4

EPHOPT_BRDC = 0
EPHOPT_PREC = 1
EPHOPT_SBAS = 2
EPHOPT_SSRAPC = 3
EPHOPT_SSRCOM = 4

STRFMT_RTCM2 = 0
STRFMT_RTCM3 = 1
STRFMT_OEM4 = 2
STRFMT_UBX = 4
STRFMT_SBP = 5
STRFMT_CRES = 6
STRFMT_STQ = 7
STRFMT_JAVAD = 8
STRFMT_NVS = 9
STRFMT_BINEX = 10
STRFMT_RT17 = 11
STRFMT_SEPT = 12
STRFMT_UNICORE = 14
STRFMT_RINEX = 15
STRFMT_SP3 = 16
STRFMT_RNXCLK = 17
STRFMT_SBAS = 18
STRFMT_NMEA = 19
MAXRCVFMT = 14

LLI_SLIP = 0x01
LLI_HALFC = 0x02
LLI_BOCTRK = 0x04
LLI_HALFA = 0x40
LLI_HALFS = 0x80

# NB: these literals intentionally replicate rtklib.h exactly (some are not
# exact powers of two, e.g. P2_23).
P2_5 = 0.03125
P2_6 = 0.015625
P2_11 = 4.882812500000000e-04
P2_15 = 3.051757812500000e-05
P2_17 = 7.629394531250000e-06
P2_19 = 1.907348632812500e-06
P2_20 = 9.536743164062500e-07
P2_21 = 4.768371582031250e-07
P2_23 = 1.192092895507810e-07
P2_24 = 5.960464477539063e-08
P2_27 = 7.450580596923828e-09
P2_29 = 1.862645149230957e-09
P2_30 = 9.313225746154785e-10
P2_31 = 4.656612873077393e-10
P2_32 = 2.328306436538696e-10
P2_33 = 1.164153218269348e-10
P2_35 = 2.910383045673370e-11
P2_38 = 3.637978807091710e-12
P2_39 = 1.818989403545856e-12
P2_40 = 9.094947017729280e-13
P2_43 = 1.136868377216160e-13
P2_48 = 3.552713678800501e-15
P2_50 = 8.881784197001252e-16
P2_55 = 2.775557561562891e-17

RTCM2PREAMB = 0x66
RTCM3PREAMB = 0xD3


MAXSBSAGEF = 30.0
MAXSBSAGEL = 1800.0
MAXSBSURA = 8
MAXBAND = 10
MAXNIGP = 201
MAXNGEO = 4
MAXSTRPATH = 1024
MAXSTRMSG = 1024
MAXSTRRTK = 8
MAXSBSMSG = 32
MAXSOLLEN = 512
MAXSOLMSG = 32768
MAXRAWLEN = 16384
MAXERRMSG = 4096
MAXSOLBUF = 256
MAXOBSBUF = 128
MAXNRPOS = 16
MAXGISLAYER = 32
MAXRCVCMD = 4096
SOLF_LLH = 0
SOLF_XYZ = 1
SOLF_ENU = 2
SOLF_NMEA = 3
SOLF_STAT = 4
SOLF_GSIF = 5
MAXSOLQ = 7
SOLTYPE_BACKWARD = 1
SOLTYPE_COMBINED = 2
SOLTYPE_COMBINED_NORESET = 3
SOLMODE_SINGLE_DIR = 0
SOLMODE_COMBINED = 1
TIMES_GPST = 0
TIMES_UTC = 1
TIMES_JST = 2
ARMODE_OFF = 0
ARMODE_CONT = 1
ARMODE_INST = 2
ARMODE_FIXHOLD = 3
GLO_ARMODE_OFF = 0
GLO_ARMODE_ON = 1
GLO_ARMODE_AUTOCAL = 2
GLO_ARMODE_FIXHOLD = 3
SBSOPT_LCORR = 1
SBSOPT_FCORR = 2
SBSOPT_ICORR = 4
SBSOPT_RANGE = 8
POSOPT_POS_LLH = 0
POSOPT_POS_XYZ = 1
POSOPT_SINGLE = 2
POSOPT_FILE = 3
POSOPT_RINEX = 4
POSOPT_RTCM = 5
STR_NONE = 0
STR_SERIAL = 1
STR_FILE = 2
STR_TCPSVR = 3
STR_TCPCLI = 4
STR_NTRIPSVR = 5
STR_NTRIPCLI = 6
STR_FTP = 7
STR_HTTP = 8
STR_NTRIPCAS = 9
STR_UDPSVR = 10
STR_UDPCLI = 11
STR_MEMBUF = 12
STR_MODE_R = 0x1
STR_MODE_W = 0x2
STR_MODE_RW = 0x3
GEOID_EMBEDDED = 0
GEOID_EGM96_M150 = 1
GEOID_EGM2008_M25 = 2
GEOID_EGM2008_M10 = 3
GEOID_GSI2000_M15 = 4
GEOID_RAF09 = 5
COMMENTH = "%"
MSG_DISCONN = "$_DISCONNECT\r\n"
DLOPT_FORCE = 0x01
DLOPT_KEEPCMP = 0x02
DLOPT_HOLDERR = 0x04
DLOPT_HOLDLST = 0x08


# type definitions ----------------------------------------------------------
class gtime_t:
    """
    Time struct: time (s, integer, as time_t) + fraction of second.

    :param int time: time
    :param float sec: seconds
    """

    __slots__ = ("time", "sec")

    def __init__(self, time: int = 0, sec: float = 0.0):
        self.time = int(time)
        self.sec = float(sec)

    def copy(self):
        """
        Copy the struct.

        :return: independent copy
        :rtype: gtime_t
        """
        return gtime_t(self.time, self.sec)

    def __repr__(self):
        return f"gtime_t({self.time},{self.sec!r})"


def _f32list(n):
    return [0.0] * n


class obsd_t:
    """Observation data record."""

    __slots__ = (
        "time",
        "sat",
        "rcv",
        "freq",
        "LLI",
        "code",
        "L",
        "P",
        "D",
        "SNR",
        "Lstd",
        "Pstd",
        "timevalid",
        "eventime",
    )

    def __init__(self):
        self.time = gtime_t()
        self.sat = 0
        self.rcv = 0
        self.freq = 0
        self.LLI = [0] * NFE
        self.code = [0] * NFE
        self.L = [0.0] * NFE
        self.P = [0.0] * NFE
        self.D = [0.0] * NFE  # float (single precision)
        self.SNR = [0.0] * NFE  # float (single precision)
        self.Lstd = [0.0] * NFE
        self.Pstd = [0.0] * NFE
        self.timevalid = 0
        self.eventime = gtime_t()

    def copy(self):
        """
        Copy the struct.

        :return: independent copy
        :rtype: obsd_t
        """
        o = obsd_t()
        o.time = self.time.copy()
        o.sat = self.sat
        o.rcv = self.rcv
        o.freq = self.freq
        o.LLI = list(self.LLI)
        o.code = list(self.code)
        o.L = list(self.L)
        o.P = list(self.P)
        o.D = list(self.D)
        o.SNR = list(self.SNR)
        o.Lstd = list(self.Lstd)
        o.Pstd = list(self.Pstd)
        o.timevalid = self.timevalid
        o.eventime = self.eventime.copy()
        return o


class obs_t:
    """
    Observation data.

    :param int nmax: maximum number of items
    """

    __slots__ = ("n", "nmax", "flag", "rcvcount", "tmcount", "data")

    def __init__(self, nmax: int = 0):
        self.n = 0
        self.nmax = nmax
        self.flag = 0
        self.rcvcount = 0
        self.tmcount = 0
        self.data = [obsd_t() for _ in range(nmax)]


class eph_t:
    """
    GPS/QZS/GAL/BDS/IRN broadcast ephemeris.

    :param int sat: satellite number
    :param int iode: issue of data ephemeris (-1: select the closest in time)
    :param int iodc: issue of data, clock
    """

    __slots__ = (
        "sat",
        "iode",
        "iodc",
        "sva",
        "svh",
        "week",
        "code",
        "flag",
        "toe",
        "toc",
        "ttr",
        "A",
        "e",
        "i0",
        "OMG0",
        "omg",
        "M0",
        "deln",
        "OMGd",
        "idot",
        "crc",
        "crs",
        "cuc",
        "cus",
        "cic",
        "cis",
        "toes",
        "fit",
        "f0",
        "f1",
        "f2",
        "tgd",
        "Adot",
        "ndot",
    )

    def __init__(self, sat=0, iode=0, iodc=0):
        self.sat = sat
        self.iode = iode
        self.iodc = iodc
        self.sva = 0
        self.svh = 0
        self.week = 0
        self.code = 0
        self.flag = 0
        self.toe = gtime_t()
        self.toc = gtime_t()
        self.ttr = gtime_t()
        self.A = self.e = self.i0 = self.OMG0 = self.omg = self.M0 = 0.0
        self.deln = self.OMGd = self.idot = 0.0
        self.crc = self.crs = self.cuc = self.cus = self.cic = self.cis = 0.0
        self.toes = 0.0
        self.fit = 0.0
        self.f0 = self.f1 = self.f2 = 0.0
        self.tgd = [0.0] * 6
        self.Adot = self.ndot = 0.0

    def copy(self):
        """
        Copy the struct.

        :return: independent copy
        :rtype: eph_t
        """
        return copy.deepcopy(self)


class geph_t:
    """
    GLONASS broadcast ephemeris.

    :param int sat: satellite number
    :param int iode: issue of data ephemeris (-1: select the closest in time)
    """

    __slots__ = (
        "sat",
        "iode",
        "frq",
        "svh",
        "flags",
        "sva",
        "age",
        "toe",
        "tof",
        "pos",
        "vel",
        "acc",
        "taun",
        "gamn",
        "dtaun",
    )

    def __init__(self, sat=0, iode=0):
        self.sat = sat
        self.iode = iode
        self.frq = 0
        self.svh = 0
        self.flags = 0
        self.sva = 0
        self.age = 0
        self.toe = gtime_t()
        self.tof = gtime_t()
        self.pos = [0.0] * 3
        self.vel = [0.0] * 3
        self.acc = [0.0] * 3
        self.taun = self.gamn = self.dtaun = 0.0

    def copy(self):
        """
        Copy the struct.

        :return: independent copy
        :rtype: geph_t
        """
        return copy.deepcopy(self)


class seph_t:
    """SBAS ephemeris."""

    __slots__ = ("sat", "t0", "tof", "sva", "svh", "pos", "vel", "acc", "af0", "af1")

    def __init__(self):
        self.sat = 0
        self.t0 = gtime_t()
        self.tof = gtime_t()
        self.sva = 0
        self.svh = 0
        self.pos = [0.0] * 3
        self.vel = [0.0] * 3
        self.acc = [0.0] * 3
        self.af0 = self.af1 = 0.0

    def copy(self):
        """
        Copy the struct.

        :return: independent copy
        :rtype: seph_t
        """
        return copy.deepcopy(self)


class nav_t:
    """Navigation data (subset of members used by the ported modules)."""

    def __init__(self):
        self.n = self.nmax = 0
        self.ng = self.ngmax = 0
        self.ns = self.nsmax = 0
        self.eph = []
        self.geph = []
        self.seph = []
        self.utc_gps = [0.0] * 8
        self.utc_glo = [0.0] * 8
        self.utc_gal = [0.0] * 8
        self.utc_qzs = [0.0] * 8
        self.utc_cmp = [0.0] * 8
        self.utc_irn = [0.0] * 9
        self.utc_sbs = [0.0] * 4
        self.ion_gps = [0.0] * 8
        self.ion_gal = [0.0] * 4
        self.ion_qzs = [0.0] * 8
        self.ion_cmp = [0.0] * 8
        self.ion_irn = [0.0] * 8
        self.glo_fcn = [0] * 32
        # cbias[MAXSAT][NFREQ][MAX_CODE_BIASES] (None: all zero)
        self.cbias = None
        self.ne = self.nemax = 0
        self.nc = self.ncmax = 0
        self.na = self.namax = 0
        self.nt = self.ntmax = 0
        self.peph = []
        self.pclk = []
        self.alm = []
        self.tec = []
        self.erp = erp_t()
        self.pcvs = [pcv_t() for _ in range(MAXSAT)]
        self.sbssat = sbssat_t()
        self.sbsion = [sbsion_t() for _ in range(MAXBAND + 1)]
        self.dgps = [dgps_t() for _ in range(MAXSAT)]
        self.ssr = [ssr_t() for _ in range(MAXSAT)]
        self.vtec = vtec_t()


class sta_t:
    """Station parameters."""

    def __init__(self):
        self.name = ""
        self.markerno = ""
        self.markertype = ""
        self.observer = ""
        self.agency = ""
        self.antdes = ""
        self.antsno = ""
        self.rectype = ""
        self.recver = ""
        self.recsno = ""
        self.antsetup = 0
        self.itrf = 0
        self.deltype = 0
        self.pos = [0.0] * 3
        self.del_ = [0.0] * 3
        self.hgt = 0.0
        self.glo_cp_align = 0
        self.glo_cp_bias = [0.0] * 4

    def copy(self):
        """
        Copy the struct.

        :return: independent copy
        :rtype: sta_t
        """
        return copy.deepcopy(self)


class sol_t:
    """Solution."""

    def __init__(self):
        self.time = gtime_t()
        self.eventime = gtime_t()
        self.rr = [0.0] * 6
        self.qr = [0.0] * 6  # float
        self.qv = [0.0] * 6  # float
        self.dtr = [0.0] * 6
        self.type = 0
        self.stat = 0
        self.ns = 0
        self.age = 0.0  # float
        self.ratio = 0.0  # float
        self.prev_ratio1 = 0.0
        self.prev_ratio2 = 0.0
        self.thres = 0.0
        self.refstationid = 0

    def copy(self):
        """
        Copy the struct.

        :return: independent copy
        :rtype: sol_t
        """
        s = sol_t()
        s.time = self.time.copy()
        s.eventime = self.eventime.copy()
        s.rr = list(self.rr)
        s.qr = list(self.qr)
        s.qv = list(self.qv)
        s.dtr = list(self.dtr)
        s.type, s.stat, s.ns = self.type, self.stat, self.ns
        s.age, s.ratio, s.thres = self.age, self.ratio, self.thres
        s.prev_ratio1, s.prev_ratio2 = self.prev_ratio1, self.prev_ratio2
        s.refstationid = self.refstationid
        return s


class snrmask_t:
    """SNR mask."""

    def __init__(self):
        self.ena = [0, 0]
        self.mask = [[0.0] * 9 for _ in range(MAXFREQ)]


class pcv_t:
    """Antenna parameter."""

    def __init__(self):
        self.sat = 0
        self.type = ""
        self.code = ""
        self.ts = gtime_t()
        self.te = gtime_t()
        self.off = [[0.0] * 3 for _ in range(NFREQ)]
        self.var = [[0.0] * 19 for _ in range(NFREQ)]

    def copy(self):
        """
        Copy the struct.

        :return: independent copy
        :rtype: pcv_t
        """
        return copy.deepcopy(self)


class pcvs_t:
    """Antenna parameters list."""

    def __init__(self):
        self.n = self.nmax = 0
        self.pcv = []


class erpd_t:
    """Earth rotation parameter record."""

    def __init__(self):
        self.mjd = self.xp = self.yp = self.xpr = self.ypr = 0.0
        self.ut1_utc = self.lod = 0.0


class erp_t:
    """Earth rotation parameters."""

    def __init__(self):
        self.n = self.nmax = 0
        self.data = []


class alm_t:
    """Almanac."""

    def __init__(self):
        self.sat = self.svh = self.svconf = self.week = 0
        self.toa = gtime_t()
        self.A = self.e = self.i0 = self.OMG0 = self.omg = self.M0 = self.OMGd = 0.0
        self.toas = self.f0 = self.f1 = 0.0


class peph_t:
    """Precise ephemeris."""

    def __init__(self):
        self.time = gtime_t()
        self.index = 0
        self.pos = [[0.0] * 4 for _ in range(MAXSAT)]
        self.std = [[0.0] * 4 for _ in range(MAXSAT)]
        self.vel = [[0.0] * 4 for _ in range(MAXSAT)]
        self.vst = [[0.0] * 4 for _ in range(MAXSAT)]
        self.cov = [[0.0] * 3 for _ in range(MAXSAT)]
        self.vco = [[0.0] * 3 for _ in range(MAXSAT)]


class pclk_t:
    """Precise clock."""

    def __init__(self):
        self.time = gtime_t()
        self.index = 0
        self.clk = [[0.0] for _ in range(MAXSAT)]
        self.std = [[0.0] for _ in range(MAXSAT)]


class tec_t:
    """TEC grid."""

    def __init__(self):
        self.time = gtime_t()
        self.ndata = [0, 0, 0]
        self.rb = 0.0
        self.lats = [0.0] * 3
        self.lons = [0.0] * 3
        self.hgts = [0.0] * 3
        self.data = []
        self.rms = []


class vtec_t:
    """VTEC spherical harmonic coefficients (SSR)."""

    def __init__(self):
        self.udint = 0.0
        self.qi = 0.0
        self.iod = 0
        self.nlay = 0
        self.nmax = [0] * 4
        self.mmax = [0] * 4
        self.hgt = [0.0] * 4
        self.cosC = [[[0.0] * 17 for _ in range(17)] for _ in range(4)]
        self.sinC = [[[0.0] * 17 for _ in range(17)] for _ in range(4)]


class sbsmsg_t:
    """SBAS message."""

    def __init__(self):
        self.week = self.tow = 0
        self.prn = self.rcv = 0
        self.msg = bytearray(29)


class sbs_t:
    """SBAS messages list."""

    def __init__(self):
        self.n = self.nmax = 0
        self.msgs = []


class sbsfcorr_t:
    """SBAS fast correction."""

    def __init__(self):
        self.t0 = gtime_t()
        self.prc = self.rrc = self.dt = 0.0
        self.iodf = self.udre = self.ai = 0


class sbslcorr_t:
    """SBAS long term satellite error correction."""

    def __init__(self):
        self.t0 = gtime_t()
        self.iode = 0
        self.dpos = [0.0] * 3
        self.dvel = [0.0] * 3
        self.daf0 = self.daf1 = 0.0


class sbssatp_t:
    """SBAS satellite correction."""

    def __init__(self):
        self.sat = 0
        self.fcorr = sbsfcorr_t()
        self.lcorr = sbslcorr_t()


class sbssat_t:
    """SBAS satellite corrections."""

    def __init__(self):
        self.iodp = self.nsat = self.tlat = 0
        self.sat = [sbssatp_t() for _ in range(MAXSAT)]


class sbsigp_t:
    """SBAS ionospheric grid point."""

    def __init__(self):
        self.t0 = gtime_t()
        self.lat = self.lon = self.give = 0
        self.delay = 0.0


class sbsion_t:
    """SBAS ionospheric corrections of a band."""

    def __init__(self):
        self.iodi = self.nigp = 0
        self.igp = [sbsigp_t() for _ in range(MAXNIGP)]


class dgps_t:
    """DGPS/GNSS correction."""

    def __init__(self):
        self.t0 = gtime_t()
        self.prc = self.rrc = 0.0
        self.iod = 0
        self.udre = 0.0


class ssr_t:
    """SSR correction."""

    def __init__(self):
        self.t0 = [gtime_t() for _ in range(6)]
        self.udi = [0.0] * 6
        self.iod = [0] * 6
        self.iode = self.iodcrc = self.ura = self.refd = 0
        self.deph = [0.0] * 3
        self.ddeph = [0.0] * 3
        self.dclk = [0.0] * 3
        self.hrclk = 0.0
        self.cbias = [0.0] * MAXCODE
        self.pbias = [0.0] * MAXCODE
        self.yaw_ang = self.yaw_rate = 0.0
        self.update = 0


class prcopt_t:
    """Processing options (defaults = prcopt_default)."""

    def __init__(self):
        self.mode = PMODE_KINEMA
        self.soltype = SOLTYPE_FORWARD
        self.nf = 2
        self.navsys = SYS_GPS | SYS_GLO | SYS_GAL | SYS_CMP
        self.elmin = 15.0 * D2R
        self.snrmask = snrmask_t()
        self.sateph = 0
        self.modear = 3
        self.glomodear = 1
        self.gpsmodear = 1
        self.bdsmodear = 0
        self.arfilter = 1
        self.maxout = 20
        self.minlock = 0
        self.minfixsats = 4
        self.minholdsats = 5
        self.mindropsats = 10
        self.minfix = 20
        self.armaxiter = 1
        self.ionoopt = 1
        self.tropopt = 1
        self.dynamics = 1
        self.tidecorr = 0
        self.niter = 1
        self.codesmooth = 0
        self.intpref = 0
        self.sbascorr = 0
        self.sbassatsel = 0
        self.rovpos = 0
        self.refpos = 0
        self.eratio = [300.0, 300.0, 300.0, 300.0, 0.0, 0.0]
        self.err = [100.0, 0.003, 0.003, 0.0, 1.0, 52.0, 0.0, 0.0]
        self.std = [30.0, 0.03, 0.3]
        self.prn = [1e-4, 1e-3, 1e-4, 1e-1, 1e-2, 0.0]
        self.sclkstab = 5e-12
        self.thresar = [3.0, 0.25, 0.0, 1e-9, 1e-5, 3.0, 3.0, 0.0]
        self.elmaskar = 0.0
        self.elmaskhold = 0.0
        self.thresslip = 0.05
        self.thresdop = 0.0
        self.varholdamb = 0.1
        self.gainholdamb = 0.01
        self.maxtdiff = 30.0
        self.maxinno = [5.0, 30.0]
        self.baseline = [0.0, 0.0]
        self.ru = [0.0] * 3
        self.rb = [0.0] * 3
        self.anttype = ["", ""]
        self.antdel = [[0.0] * 3, [0.0] * 3]
        self.pcvr = [pcv_t(), pcv_t()]
        self.exsats = [0] * MAXSAT
        self.maxaveep = 1
        self.initrst = 1
        self.outsingle = 0
        self.rnxopt = ["", ""]
        self.posopt = [0] * 6
        self.syncsol = 0
        self.odisp = [
            [[[0.0] * 3 for _ in range(11)] for _ in range(2)] for _ in range(2)
        ]
        self.freqopt = 0
        self.pppopt = ""

    def copy(self):
        """
        Copy the struct.

        :return: independent copy
        :rtype: prcopt_t
        """
        return copy.deepcopy(self)


def prcopt_default() -> prcopt_t:
    """
    Default processing options.

    :return: new copy of the default options
    :rtype: prcopt_t
    """
    return prcopt_t()


class solopt_t:
    """Solution output options (defaults = solopt_default)."""

    def __init__(self):
        self.posf = SOLF_LLH
        self.times = TIMES_GPST
        self.timef = 1
        self.timeu = 3
        self.degf = 0
        self.outhead = 1
        self.outopt = 0
        self.outvel = 0
        self.datum = 0
        self.height = 0
        self.geoid = 0
        self.solstatic = 0
        self.sstat = 0
        self.trace = 0
        self.nmeaintv = [0.0, 0.0]
        self.sep = " "
        self.prog = ""
        self.maxsolstd = 0.0

    def copy(self):
        """
        Copy the struct.

        :return: independent copy
        :rtype: solopt_t
        """
        return copy.deepcopy(self)


def solopt_default() -> solopt_t:
    """
    Default solution options.

    :return: new copy of the default options
    :rtype: solopt_t
    """
    return solopt_t()


class filopt_t:
    """File options."""

    def __init__(self):
        self.satantp = ""
        self.rcvantp = ""
        self.stapos = ""
        self.geoid = ""
        self.iono = ""
        self.dcb = ""
        self.eop = ""
        self.blq = ""
        self.tempdir = ""
        self.geexe = ""
        self.solstat = ""
        self.trace = ""

    def copy(self):
        """
        Copy the struct.

        :return: independent copy
        :rtype: filopt_t
        """
        return copy.deepcopy(self)


class solbuf_t:
    """Solution buffer."""

    def __init__(self):
        self.n = self.nmax = 0
        self.cyclic = 0
        self.start = self.end = 0
        self.time = gtime_t()
        self.data = []
        self.rb = [0.0] * 3
        self.buff = bytearray()
        self.nb = 0


class solstat_t:
    """Solution status record."""

    def __init__(self):
        self.time = gtime_t()
        self.sat = self.frq = 0
        self.az = self.el = self.resp = self.resc = 0.0
        self.flag = 0
        self.snr = 0.0
        self.lock = self.outc = self.slipc = self.rejc = 0


class solstatbuf_t:
    """Solution status buffer."""

    def __init__(self):
        self.n = self.nmax = 0
        self.data = []


class ssat_t:
    """Satellite status."""

    def __init__(self):
        self.sys = 0
        self.vs = 0
        self.azel = [0.0, 0.0]
        self.resp = [0.0] * NFREQ
        self.resc = [0.0] * NFREQ
        self.icbias = [0.0] * NFREQ
        self.vsat = [0] * NFREQ
        self.snr_rover = [0.0] * NFREQ
        self.snr_base = [0.0] * NFREQ
        self.fix = [0] * NFREQ
        self.code = [[0, 0] for _ in range(NFREQ)]
        self.slip = [0] * NFREQ
        self.half = [0] * NFREQ
        self.lock = [0] * NFREQ
        self.outc = [0] * NFREQ
        self.slipc = [0] * NFREQ
        self.rejc = [0] * NFREQ
        self.gf = [0.0] * (NFREQ - 1)
        self.mw = [0.0] * (NFREQ - 1)
        self.phw = 0.0
        self.pt = [[gtime_t() for _ in range(NFREQ)] for _ in range(2)]
        self.ph = [[0.0] * NFREQ for _ in range(2)]

    def copy(self):
        """
        Copy the struct.

        :return: independent copy
        :rtype: ssat_t
        """
        return copy.deepcopy(self)


class ambc_t:
    """Ambiguity control."""

    def __init__(self):
        self.epoch = [gtime_t() for _ in range(4)]
        self.n = [0] * 4
        self.LC = [0.0] * 4
        self.LCv = [0.0] * 4
        self.fixcnt = 0
        self.flags = [0] * MAXSAT


class rtk_t:
    """RTK control/result."""

    def __init__(self):
        self.sol = sol_t()
        self.rb = [0.0] * 6
        self.nx = self.na = 0
        self.tt = 0.0
        self.x = []
        self.P = []
        self.xa = []
        self.Pa = []
        self.nfix = 0
        self.excsat = 0
        self.nb_ar = 0
        self.holdamb = 0
        self.ambc = [ambc_t() for _ in range(MAXSAT)]
        self.ssat = [ssat_t() for _ in range(MAXSAT)]
        self.neb = 0
        self.errbuf = ""
        self.opt = prcopt_t()
        self.initial_mode = 0
        self.epoch = 0
        self.intpres_nb = 0
        self.intpres_obsb = [obsd_t() for _ in range(MAXOBS)]


class rnxopt_t:
    """RINEX options."""

    def __init__(self):
        self.ts = gtime_t()
        self.te = gtime_t()
        self.tint = 0.0
        self.ttol = 0.0
        self.tunit = 0.0
        self.rnxver = 0
        self.navsys = 0
        self.obstype = 0
        self.freqtype = 0
        self.mask = ["1" * MAXCODE for _ in range(RNX_NUMSYS)]
        self.staid = ""
        self.prog = ""
        self.runby = ""
        self.marker = ""
        self.markerno = ""
        self.markertype = ""
        self.name = ["", ""]
        self.rec = ["", "", ""]
        self.ant = ["", "", ""]
        self.apppos = [0.0] * 3
        self.antdel = [0.0] * 3
        self.glo_cp_bias = [0.0] * 4
        self.comment = [""] * MAXCOMMENT
        self.rcvopt = ""
        self.exsats = [0] * MAXSAT
        self.glofcn = [0] * 32
        self.outiono = 0
        self.outtime = 0
        self.outleaps = 0
        self.autopos = 0
        self.phshift = 0
        self.halfcyc = 0
        self.sortsats = 0
        self.sep_nav = 0
        # PyRTKLIB extension: keep GLONASS FCNs found in the scan pass for
        # the conversion pass (RTKCONV-EX 2.5.0 behaviour, default on)
        self.keepfcn = 1
        # PyRTKLIB extension: (system, code) of the signals in the input that
        # are not in the output, because the RINEX version does not have them
        self.dropped = []
        self.tstart = gtime_t()
        self.tend = gtime_t()
        self.trtcm = gtime_t()
        self.tobs = [[""] * MAXOBSTYPE for _ in range(RNX_NUMSYS)]
        self.shift = [[0.0] * MAXOBSTYPE for _ in range(RNX_NUMSYS)]
        self.nobs = [0] * RNX_NUMSYS

    def copy(self):
        """
        Copy the struct.

        :return: independent copy
        :rtype: rnxopt_t
        """
        return copy.deepcopy(self)


INT_SWAP_STAT = 86400.0  # swap interval of solution status file (s)
