"""options.py : options functions (port of RTKLIB options.c).

System options table (sysopts), load/save of RTKLIB .conf option files and
conversion to/from prcopt_t, solopt_t and filopt_t.

An option record (opt_t) refers to a target via an accessor; the format is
0:int, 1:double, 2:string, 3:enum, as in C.

Copyright (C) 2010-2020 T.Takasu, rtklibexplorer contributors (BSD-2-Clause).
Python port for PyRTKLIB.
"""

import re
import sys

from pyrtklib.rtklib.rtklib_h import (
    MAXSAT,
    NFREQ,
    D2R,
    R2D,
    POSOPT_POS_LLH,
    POSOPT_POS_XYZ,
    prcopt_t,
    solopt_t,
    filopt_t,
)
from pyrtklib.rtklib.rtkcmn import trace, pos2ecef, ecef2pos, satid2no, satno2id

SWTOPT = "0:off,1:on"
MODOPT = (
    "0:single,1:dgps,2:kinematic,3:static,4:static-start,5:movingbase,6:fixed,"
    "7:ppp-kine,8:ppp-static,9:ppp-fixed"
)
FRQOPT = "1:l1,2:l1+l2,3:l1+l2+l5,4:l1+l2+l5+l6"
TYPOPT = "0:forward,1:backward,2:combined,3:combined-nophasereset"
IONOPT = "0:off,1:brdc,2:sbas,3:dual-freq,4:est-stec,5:ionex-tec,6:qzs-brdc"
TRPOPT = "0:off,1:saas,2:sbas,3:est-ztd,4:est-ztdgrad"
EPHOPT = "0:brdc,1:precise,2:brdc+sbas,3:brdc+ssrapc,4:brdc+ssrcom"
NAVOPT = "1:gps+2:sbas+4:glo+8:gal+16:qzs+32:bds+64:navic"
GAROPT = "0:off,1:on,2:autocal,3:fix-and-hold"
WEIGHTOPT = "0:elevation,1:snr"
SOLOPT = "0:llh,1:xyz,2:enu,3:nmea"
TSYOPT = "0:gpst,1:utc,2:jst"
TFTOPT = "0:tow,1:hms"
DFTOPT = "0:deg,1:dms"
HGTOPT = "0:ellipsoidal,1:geodetic"
GEOOPT = "0:internal,1:egm96,2:egm08_2.5,3:egm08_1,4:gsi2000"
STAOPT = "0:all,1:single"
STSOPT = "0:off,1:state,2:residual"
ARMOPT = "0:off,1:continuous,2:instantaneous,3:fix-and-hold"
POSOPT = "0:llh,1:xyz,2:single,3:posfile,4:rinexhead,5:rtcm"
TIDEOPT = "1:solid+2:otl+4:spole"
PHWOPT = "0:off,1:on,2:precise"


class _Sys:
    """system options buffer (C statics prcopt_, solopt_, filopt_, ...)"""

    def __init__(self):
        self.prcopt = prcopt_t()
        self.solopt = solopt_t()
        self.filopt = filopt_t()
        self.elmask = 15.0
        self.elmaskar = 0.0
        self.elmaskhold = 0.0
        self.antpos = [[0.0] * 3, [0.0] * 3]
        self.exsats = ""
        self.snrmask = [""] * max(NFREQ, 4)  # C indexes [3] for L6 even with NFREQ=3


_S = _Sys()


class opt_t:
    """
    System option table record.

    :param str name: option name
    :param int format_: option format (0: int, 1: float, 2: string, 3: enum)
    :param str path: name of the attribute with the value, with an index if needed
    :param str comment: comment
    :param root: object that holds the option value
    """

    def __init__(self, name, format_, path, comment, root=None):
        self.name = name
        self.format = format_
        self.path = path  # e.g. 'prcopt.thresar[0]' relative to root
        self.comment = comment
        self.root = root  # None: system options buffer

    def _resolve(self):
        obj = self.root if self.root is not None else _S
        parts = re.findall(r"(\w+)|\[(\d+)\]", self.path)
        for attr, idx in parts[:-1]:
            obj = getattr(obj, attr) if attr else obj[int(idx)]
        return obj, parts[-1]

    def get(self):
        """
        Read the option value.

        :return: option value
        :rtype: int, float or str
        """
        obj, (attr, idx) = self._resolve()
        return getattr(obj, attr) if attr else obj[int(idx)]

    def set(self, v):
        """
        Set the option value.

        :param v: option value
        :type v: float or str
        """
        obj, (attr, idx) = self._resolve()
        if attr:
            setattr(obj, attr, v)
        else:
            obj[int(idx)] = v


def _o(name, fmt, path, comment):
    return opt_t(name, fmt, path, comment)


sysopts = [
    _o("pos1-posmode", 3, "prcopt.mode", MODOPT),
    _o("pos1-frequency", 3, "prcopt.nf", FRQOPT),
    _o("pos1-soltype", 3, "prcopt.soltype", TYPOPT),
    _o("pos1-elmask", 1, "elmask", "deg"),
    _o("pos1-snrmask_r", 3, "prcopt.snrmask.ena[0]", SWTOPT),
    _o("pos1-snrmask_b", 3, "prcopt.snrmask.ena[1]", SWTOPT),
    _o("pos1-snrmask_L1", 2, "snrmask[0]", ""),
    _o("pos1-snrmask_L2", 2, "snrmask[1]", ""),
    _o("pos1-snrmask_L5", 2, "snrmask[2]", ""),
    _o("pos1-snrmask_L6", 2, "snrmask[3]", ""),
    _o("pos1-dynamics", 3, "prcopt.dynamics", SWTOPT),
    _o("pos1-tidecorr", 0, "prcopt.tidecorr", TIDEOPT),
    _o("pos1-ionoopt", 3, "prcopt.ionoopt", IONOPT),
    _o("pos1-tropopt", 3, "prcopt.tropopt", TRPOPT),
    _o("pos1-sateph", 3, "prcopt.sateph", EPHOPT),
    _o("pos1-posopt1", 3, "prcopt.posopt[0]", SWTOPT),
    _o("pos1-posopt2", 3, "prcopt.posopt[1]", SWTOPT),
    _o("pos1-posopt3", 3, "prcopt.posopt[2]", PHWOPT),
    _o("pos1-posopt4", 3, "prcopt.posopt[3]", SWTOPT),
    _o("pos1-posopt5", 3, "prcopt.posopt[4]", SWTOPT),
    _o("pos1-posopt6", 3, "prcopt.posopt[5]", SWTOPT),
    _o("pos1-exclsats", 2, "exsats", "prn ..."),
    _o("pos1-navsys", 0, "prcopt.navsys", NAVOPT),
    _o("pos2-armode", 3, "prcopt.modear", ARMOPT),
    _o("pos2-gloarmode", 3, "prcopt.glomodear", GAROPT),
    _o("pos2-bdsarmode", 3, "prcopt.bdsmodear", SWTOPT),
    _o("pos2-arfilter", 3, "prcopt.arfilter", SWTOPT),
    _o("pos2-arthres", 1, "prcopt.thresar[0]", ""),
    _o("pos2-arthresmin", 1, "prcopt.thresar[5]", ""),
    _o("pos2-arthresmax", 1, "prcopt.thresar[6]", ""),
    _o("pos2-arthres1", 1, "prcopt.thresar[1]", ""),
    _o("pos2-arthres2", 1, "prcopt.thresar[2]", ""),
    _o("pos2-arthres3", 1, "prcopt.thresar[3]", ""),
    _o("pos2-arthres4", 1, "prcopt.thresar[4]", ""),
    _o("pos2-varholdamb", 1, "prcopt.varholdamb", "cyc^2"),
    _o("pos2-gainholdamb", 1, "prcopt.gainholdamb", ""),
    _o("pos2-arlockcnt", 0, "prcopt.minlock", ""),
    _o("pos2-minfixsats", 0, "prcopt.minfixsats", ""),
    _o("pos2-minholdsats", 0, "prcopt.minholdsats", ""),
    _o("pos2-mindropsats", 0, "prcopt.mindropsats", ""),
    _o("pos2-arelmask", 1, "elmaskar", "deg"),
    _o("pos2-arminfix", 0, "prcopt.minfix", ""),
    _o("pos2-armaxiter", 0, "prcopt.armaxiter", ""),
    _o("pos2-elmaskhold", 1, "elmaskhold", "deg"),
    _o("pos2-aroutcnt", 0, "prcopt.maxout", ""),
    _o("pos2-maxage", 1, "prcopt.maxtdiff", "s"),
    _o("pos2-syncsol", 3, "prcopt.syncsol", SWTOPT),
    _o("pos2-slipthres", 1, "prcopt.thresslip", "m"),
    _o("pos2-dopthres", 1, "prcopt.thresdop", "m"),
    _o("pos2-rejionno", 1, "prcopt.maxinno[0]", "m (DEPRECATED)"),
    _o("pos2-rejphase", 1, "prcopt.maxinno[0]", "m"),
    _o("pos2-rejcode", 1, "prcopt.maxinno[1]", "m"),
    _o("pos2-niter", 0, "prcopt.niter", ""),
    _o("pos2-baselen", 1, "prcopt.baseline[0]", "m"),
    _o("pos2-basesig", 1, "prcopt.baseline[1]", "m"),
    _o("out-solformat", 3, "solopt.posf", SOLOPT),
    _o("out-outhead", 3, "solopt.outhead", SWTOPT),
    _o("out-outopt", 3, "solopt.outopt", SWTOPT),
    _o("out-outvel", 3, "solopt.outvel", SWTOPT),
    _o("out-timesys", 3, "solopt.times", TSYOPT),
    _o("out-timeform", 3, "solopt.timef", TFTOPT),
    _o("out-timendec", 0, "solopt.timeu", ""),
    _o("out-degform", 3, "solopt.degf", DFTOPT),
    _o("out-fieldsep", 2, "solopt.sep", ""),
    _o("out-outsingle", 3, "prcopt.outsingle", SWTOPT),
    _o("out-maxsolstd", 1, "solopt.maxsolstd", "m"),
    _o("out-height", 3, "solopt.height", HGTOPT),
    _o("out-geoid", 3, "solopt.geoid", GEOOPT),
    _o("out-solstatic", 3, "solopt.solstatic", STAOPT),
    _o("out-nmeaintv1", 1, "solopt.nmeaintv[0]", "s"),
    _o("out-nmeaintv2", 1, "solopt.nmeaintv[1]", "s"),
    _o("out-outstat", 3, "solopt.sstat", STSOPT),
    _o("stats-eratio1", 1, "prcopt.eratio[0]", ""),
    _o("stats-eratio2", 1, "prcopt.eratio[1]", ""),
    _o("stats-eratio5", 1, "prcopt.eratio[2]", ""),
    _o("stats-eratio6", 1, "prcopt.eratio[3]", ""),
    _o("stats-errphase", 1, "prcopt.err[1]", "m"),
    _o("stats-errphaseel", 1, "prcopt.err[2]", "m"),
    _o("stats-errphasebl", 1, "prcopt.err[3]", "m/10km"),
    _o("stats-errdoppler", 1, "prcopt.err[4]", "Hz"),
    _o("stats-snrmax", 1, "prcopt.err[5]", "dB.Hz"),
    _o("stats-errsnr", 1, "prcopt.err[6]", "m"),
    _o("stats-errrcv", 1, "prcopt.err[7]", " "),
    _o("stats-stdbias", 1, "prcopt.std[0]", "m"),
    _o("stats-stdiono", 1, "prcopt.std[1]", "m"),
    _o("stats-stdtrop", 1, "prcopt.std[2]", "m"),
    _o("stats-prnaccelh", 1, "prcopt.prn[3]", "m/s^2"),
    _o("stats-prnaccelv", 1, "prcopt.prn[4]", "m/s^2"),
    _o("stats-prnbias", 1, "prcopt.prn[0]", "m"),
    _o("stats-prniono", 1, "prcopt.prn[1]", "m"),
    _o("stats-prntrop", 1, "prcopt.prn[2]", "m"),
    _o("stats-prnpos", 1, "prcopt.prn[5]", "m"),
    _o("stats-clkstab", 1, "prcopt.sclkstab", "s/s"),
    _o("ant1-postype", 3, "prcopt.rovpos", POSOPT),
    _o("ant1-pos1", 1, "antpos[0][0]", "deg|m"),
    _o("ant1-pos2", 1, "antpos[0][1]", "deg|m"),
    _o("ant1-pos3", 1, "antpos[0][2]", "m|m"),
    _o("ant1-anttype", 2, "prcopt.anttype[0]", ""),
    _o("ant1-antdele", 1, "prcopt.antdel[0][0]", "m"),
    _o("ant1-antdeln", 1, "prcopt.antdel[0][1]", "m"),
    _o("ant1-antdelu", 1, "prcopt.antdel[0][2]", "m"),
    _o("ant2-postype", 3, "prcopt.refpos", POSOPT),
    _o("ant2-pos1", 1, "antpos[1][0]", "deg|m"),
    _o("ant2-pos2", 1, "antpos[1][1]", "deg|m"),
    _o("ant2-pos3", 1, "antpos[1][2]", "m|m"),
    _o("ant2-anttype", 2, "prcopt.anttype[1]", ""),
    _o("ant2-antdele", 1, "prcopt.antdel[1][0]", "m"),
    _o("ant2-antdeln", 1, "prcopt.antdel[1][1]", "m"),
    _o("ant2-antdelu", 1, "prcopt.antdel[1][2]", "m"),
    _o("ant2-maxaveep", 0, "prcopt.maxaveep", ""),
    _o("ant2-initrst", 3, "prcopt.initrst", SWTOPT),
    _o("misc-timeinterp", 3, "prcopt.intpref", SWTOPT),
    _o("misc-sbasatsel", 0, "prcopt.sbassatsel", "0:all"),
    _o("misc-rnxopt1", 2, "prcopt.rnxopt[0]", ""),
    _o("misc-rnxopt2", 2, "prcopt.rnxopt[1]", ""),
    _o("misc-pppopt", 2, "prcopt.pppopt", ""),
    _o("file-satantfile", 2, "filopt.satantp", ""),
    _o("file-rcvantfile", 2, "filopt.rcvantp", ""),
    _o("file-staposfile", 2, "filopt.stapos", ""),
    _o("file-geoidfile", 2, "filopt.geoid", ""),
    _o("file-ionofile", 2, "filopt.iono", ""),
    _o("file-dcbfile", 2, "filopt.dcb", ""),
    _o("file-eopfile", 2, "filopt.eop", ""),
    _o("file-blqfile", 2, "filopt.blq", ""),
    _o("file-tempdir", 2, "filopt.tempdir", ""),
    _o("file-geexefile", 2, "filopt.geexe", ""),
    _o("file-solstatfile", 2, "filopt.solstat", ""),
    _o("file-tracefile", 2, "filopt.trace", ""),
]

_INT_RE = re.compile(r"\s*([+-]?\d+)")
_FLT_RE = re.compile(r"\s*([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)")


def _atoi(s):
    m = _INT_RE.match(s)
    return int(m.group(1)) if m else 0


def _atof(s):
    m = _FLT_RE.match(s)
    return float(m.group(1)) if m else 0.0


def chop(s):
    """
    Remove the comment and the trailing non-graphic characters.

    :param str s: text line
    :return: shortened text
    :rtype: str
    """
    p = s.find("#")
    if p >= 0:
        s = s[:p]
    i = len(s)
    while i > 0 and not "!" <= s[i - 1] <= "~":
        i -= 1
    return s[:i]


def enum2str(comment, val):
    """
    Enum to string.

    :param str comment: enum list "0:name,1:name,..."
    :param int val: option value
    :return: name of the value in the enum list, or the number
    :rtype: str
    """
    key = "%d:" % val
    p = comment.find(key)
    if p < 0:
        return "%d" % val
    n = len(key)
    q = comment.find(",", p + n)
    if q < 0:
        q = comment.find(")", p + n)
    if q < 0:
        return comment[p + n :]
    return comment[p + n : q]


def str2enum(s, comment):
    """
    Convert an enum name to its value.

    :param str s: enum name
    :param str comment: enum list "0:name,1:name,..."
    :return: value, or None if the name is not in the list
    :rtype: int or None
    """
    p = 0
    while True:
        p = comment.find(s, p)
        if p < 0:
            break
        i = p
        if i < 1:
            p += 1
            continue
        i -= 1
        if comment[i] != ":":
            p += 1
            continue
        j = i
        while j > 0 and "0" <= comment[j - 1] <= "9":
            j -= 1
        if j == i:
            p += 1
            continue
        m = _INT_RE.match(comment, j)
        return int(m.group(1)) if m else None
    key = s[:30] + ":"
    p = comment.find(key)
    if p >= 0:
        m = _INT_RE.match(comment, p)
        return int(m.group(1)) if m else None
    return None


def searchopt(name, opts):
    """
    Search option.

    :param str name: option name
    :param list opts: options table (terminated with table[i].name="")
    :return: option record (None: not found)
    :rtype: opt_t or None
    """
    trace(3, "searchopt: name=%s\n" % name)
    for o in opts:
        if name in o.name:
            return o
    return None


def str2opt(opt, s):
    """
    String to option value.

    :param opt_t opt: option, output
    :param str s: option value text
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    if opt.format == 0:
        opt.set(_atoi(s))
    elif opt.format == 1:
        opt.set(_atof(s))
    elif opt.format == 2:
        opt.set(s)
    elif opt.format == 3:
        v = str2enum(s, opt.comment)
        if v is None:
            return 0
        opt.set(v)
    else:
        return 0
    return 1


def opt2str(opt):
    """
    Option value to string.

    :param opt_t opt: option
    :return: option value text
    :rtype: str
    """
    trace(3, "opt2str : name=%s\n" % opt.name)
    v = opt.get()
    if opt.format == 0:
        return "%d" % v
    if opt.format == 1:
        return "%.15g" % v
    if opt.format == 2:
        return "%s" % v
    if opt.format == 3:
        return enum2str(opt.comment, v)
    return ""


def opt2buf(opt):
    """
    Option to string.

    :param opt_t opt: option
    :return: option line
    :rtype: str
    """
    trace(3, "opt2buf : name=%s\n" % opt.name)
    p = "%-18s =" % opt.name
    p += opt2str(opt)
    if opt.comment:
        n = 30 - len(p)
        if n > 0:
            p += " " * n
        p += " # (%s)" % opt.comment
    return p


def loadopts(file, opts):
    """
    Load options from a file.

    :param str file: options file
    :param list opts: options table (terminated with table[i].name=""), updated
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "loadopts: file=%s\n" % file)
    try:
        fp = open(file, "r", encoding="latin-1")
    except OSError:
        trace(1, "loadopts: options file open error (%s)\n" % file)
        return 0
    with fp:
        n = 0
        for buff in fp:
            n += 1
            buff = chop(buff)
            if not buff:
                continue
            p = buff.find("=")
            if p < 0:
                sys.stderr.write("invalid option %s (%s:%d)\n" % (buff, file, n))
                continue
            name = chop(buff[:p])
            val = buff[p + 1 :]
            opt = searchopt(name, opts)
            if not opt:
                continue
            if not str2opt(opt, val):
                sys.stderr.write("invalid option value %s (%s:%d)\n" % (name, file, n))
                continue
    return 1


def saveopts(file, mode, comment, opts):
    """
    Save options to a file.

    :param str file: options file
    :param str mode: write mode ("w": overwrite, "a": append)
    :param str comment: header comment (None: no comment)
    :param opt_t opts: options table (terminated with table[i].name="")
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "saveopts: file=%s mode=%s\n" % (file, mode))
    try:
        fp = open(file, mode, encoding="latin-1", newline="\n")
    except OSError:
        trace(1, "saveopts: options file open error (%s)\n" % file)
        return 0
    with fp:
        if comment:
            fp.write("# %s\n\n" % comment)
        for o in opts:
            fp.write("%s\n" % opt2buf(o))
    return 1


def buff2sysopts():
    """System options buffer to options."""
    p = _S.prcopt
    p.elmin = _S.elmask * D2R
    p.elmaskar = _S.elmaskar * D2R
    p.elmaskhold = _S.elmaskhold * D2R
    for i in range(2):
        ps = p.rovpos if i == 0 else p.refpos
        rr = p.ru if i == 0 else p.rb
        if ps == POSOPT_POS_LLH:
            rr[0:3] = pos2ecef(
                [_S.antpos[i][0] * D2R, _S.antpos[i][1] * D2R, _S.antpos[i][2]]
            )
        elif ps == POSOPT_POS_XYZ:
            rr[0:3] = list(_S.antpos[i])
    p.exsats = [0] * MAXSAT
    if _S.exsats:
        for tok in _S.exsats.split(" "):
            if not tok:
                continue
            id_ = tok[1:] if tok[0] == "+" else tok
            sat = satid2no(id_)
            if not sat:
                continue
            p.exsats[sat - 1] = 2 if tok[0] == "+" else 1
    for i in range(NFREQ):
        p.snrmask.mask[i] = [0.0] * 9
        j = 0
        for tok in _S.snrmask[i].split(","):
            if j >= 9:
                break
            if not tok:
                continue
            p.snrmask.mask[i][j] = _atof(tok)
            j += 1
    if p.nf > NFREQ:
        sys.stderr.write(
            "Number of frequencies %d limited to %d, rebuild with NFREQ=%d\n"
            % (p.nf, NFREQ, p.nf)
        )
        p.nf = NFREQ


def sysopts2buff():
    """Options to system options buffer."""
    p = _S.prcopt
    _S.elmask = p.elmin * R2D
    _S.elmaskar = p.elmaskar * R2D
    _S.elmaskhold = p.elmaskhold * R2D
    for i in range(2):
        ps = p.rovpos if i == 0 else p.refpos
        rr = p.ru if i == 0 else p.rb
        if ps == POSOPT_POS_LLH:
            pos = ecef2pos(rr)
            _S.antpos[i] = [pos[0] * R2D, pos[1] * R2D, pos[2]]
        elif ps == POSOPT_POS_XYZ:
            _S.antpos[i] = [rr[0], rr[1], rr[2]]
    toks = []
    for sat in range(1, MAXSAT + 1):
        if p.exsats[sat - 1]:
            toks.append(("+" if p.exsats[sat - 1] == 2 else "") + satno2id(sat))
    _S.exsats = " ".join(toks)
    for i in range(NFREQ):
        _S.snrmask[i] = ",".join("%.0f" % p.snrmask.mask[i][j] for j in range(9))


def resetsysopts():
    """Reset system options to default."""
    trace(3, "resetsysopts:\n")
    _S.prcopt = prcopt_t()
    _S.solopt = solopt_t()
    f = _S.filopt
    f.satantp = f.rcvantp = f.stapos = f.geoid = f.dcb = f.blq = f.solstat = f.trace = (
        ""
    )
    _S.elmask = 15.0
    _S.elmaskar = 0.0
    _S.elmaskhold = 0.0
    _S.antpos = [[0.0] * 3, [0.0] * 3]
    _S.exsats = ""


def getsysopts(popt=None, sopt=None, fopt=None):
    """
    Copy the system options to processing, solution and file options.

    :param popt: processing options (None: no output)
    :type popt: prcopt_t or None
    :param sopt: solution options (None: no output)
    :type sopt: solopt_t or None
    :param fopt: file options (None: no output)
    :type fopt: filopt_t or None
    :return: (processing options, solution options, file options)
    :rtype: tuple
    """
    trace(3, "getsysopts:\n")
    buff2sysopts()
    p, s, f = _S.prcopt.copy(), _S.solopt.copy(), _S.filopt.copy()
    if popt is not None:
        popt.__dict__.update(p.__dict__)
    if sopt is not None:
        sopt.__dict__.update(s.__dict__)
    if fopt is not None:
        fopt.__dict__.update(f.__dict__)
    return p, s, f


def setsysopts(prcopt=None, solopt=None, filopt=None):
    """
    Set system options.

    :param prcopt: processing options (None: default)
    :type prcopt: prcopt_t or None
    :param solopt: solution options (None: default)
    :type solopt: solopt_t or None
    :param filopt: file options (None: default)
    :type filopt: filopt_t or None
    """
    trace(3, "setsysopts:\n")
    resetsysopts()
    if prcopt is not None:
        _S.prcopt = prcopt.copy()
    if solopt is not None:
        _S.solopt = solopt.copy()
    if filopt is not None:
        _S.filopt = filopt.copy()
    sysopts2buff()
