"""
rtkconv_cli.py

Command line RINEX converter using the ported convrnx module, with the
same default options as the RTKCONV GUI (RINEX 3.04, all systems, all
observation types and frequencies, time tolerance 0.005 s).

Input: every format the RTKCONV window accepts (RTCM 2/3, all receiver raw
formats, RINEX). The format comes from the file extension as in RTKCONV's
Auto mode, or from -f.

Usage::

    python -m pyrtklib.rtkconv_cli input [-f FORMAT] [-o out.obs] [-n out.nav]
                                    [-v 3.04] [-tr "2026/12/08 18:00:00"]"""

import argparse
import os
import sys

from pyrtklib.rtklib.rtklib_h import (
    FREQTYPE_ALL,
    MAXPRNGLO,
    MAXRCVFMT,
    OBSTYPE_ALL,
    STRFMT_BINEX,
    STRFMT_CRES,
    STRFMT_JAVAD,
    STRFMT_OEM4,
    STRFMT_RINEX,
    STRFMT_RT17,
    STRFMT_RTCM2,
    STRFMT_RTCM3,
    STRFMT_SBP,
    STRFMT_SEPT,
    STRFMT_STQ,
    STRFMT_UBX,
    STRFMT_UNICORE,
    gtime_t,
    rnxopt_t,
)
from pyrtklib.rtklib.rtkcmn import (
    formatstrs,
    satid2no,
    set_showmsg,
    str2time,
    timeget,
    utc2gpst,
)
from pyrtklib.rtklib.convrnx import convrnx, dropped_msg
from pyrtklib.rtklib.rinex import rnxcomment

PRGNAME = "PyRTKCONV"
VER_RTKLIB = "2.5.1"

RNXVER = [210, 211, 212, 300, 301, 302, 303, 304, 305, 400, 401, 402]

# input formats of the RTKCONV window (convmain.cpp: formatstrs[0..MAXRCVFMT]
# and RINEX; the unused "------" slots are left out)
FORMATS = tuple(
    formatstrs[i] for i in range(MAXRCVFMT + 1) if formatstrs[i] != "------"
) + (formatstrs[STRFMT_RINEX],)

# formats that need the approximate log start time (RTKCONV asks for it)
TRTCM_FORMATS = (STRFMT_RTCM2, STRFMT_RTCM3, STRFMT_RT17)

_EXT_FMT = {
    ".rtcm2": STRFMT_RTCM2,
    ".rtcm3": STRFMT_RTCM3,
    ".gps": STRFMT_OEM4,
    ".ubx": STRFMT_UBX,
    ".sbp": STRFMT_SBP,
    ".bin": STRFMT_CRES,
    ".jps": STRFMT_JAVAD,
    ".bnx": STRFMT_BINEX,
    ".binex": STRFMT_BINEX,
    ".rt17": STRFMT_RT17,
    ".sbf": STRFMT_SEPT,
    ".unc": STRFMT_UNICORE,
    ".stq": STRFMT_STQ,
    ".obs": STRFMT_RINEX,
    ".OBS": STRFMT_RINEX,
    ".nav": STRFMT_RINEX,
    ".NAV": STRFMT_RINEX,
    ".rnx": STRFMT_RINEX,
    ".RNX": STRFMT_RINEX,
}


def autoformat(path: str) -> int:
    """
    Input format from the file extension, as the Auto setting of the RTKCONV
    window (convmain.cpp ConvertFile). Matching is case sensitive as in C.
    PyRTKLIB additions: .stq is SkyTraq (as in convbin; the C window would
    take it as RINEX because of its .yyq rule), and .rtcm, .rtc and .rt3
    are RTCM 3.

    :param str path: input file path
    :return: STRFMT_* or -1 if not recognized
    :rtype: int
    """
    i = path.rfind(".")
    p = path[i:] if i >= 0 else path
    if p in _EXT_FMT:
        return _EXT_FMT[p]
    if p[2:] in ("nav", "NAV"):  # .?nav (.gnav, .hnav, ...)
        return STRFMT_RINEX
    if (
        p[3:]
        in (
            "o",
            "O",
            "n",
            "N",
            "p",
            "P",
            "g",
            "G",
            "h",
            "H",
            "q",
            "Q",
            "l",
            "L",
            "c",
            "C",
            "i",
            "I",
        )
        and len(p) == 4
    ):  # .yyo, .yyn, ...
        return STRFMT_RINEX
    if p.lower() in (".rtcm", ".rtc", ".rt3"):
        return STRFMT_RTCM3
    return -1


def format_by_name(name: str) -> int:
    """
    Get the input format from a format name.

    :param str name: entry of formatstrs ("u-blox UBX") or short name as in convbin -r
        ("ubx"), case ignored
    :return: format (``STRFMT_???``, -1: unknown)
    :rtype: int
    """
    from pyrtklib.convbin_cli import NAME_FMT

    n = name.strip().lower()
    for i, s in enumerate(formatstrs):
        if s.lower() == n and s != "------":
            return i
    return NAME_FMT.get(n, -1)


def default_rnxopt(**kw) -> rnxopt_t:
    """
    RINEX options with the RTKCONV defaults (see winapp convmain.cpp).

    :param kw: option values: rnxver, navsys, obstype, freqtype, ttol, trtcm, ts, te,
        tint, tunit, staid, runby, marker, markerno, markertype, name, rec, ant, antdel,
        apppos, autopos, rcvopt, phshift, halfcyc, sortsats, outiono, outtime, outleaps,
        sep_nav, comment (list of 2), exsats (space separated satellite IDs), glofcn and
        mask
    :return: RINEX options
    :rtype: rnxopt_t
    """
    opt = rnxopt_t()
    opt.rnxver = 304
    opt.navsys = 0x7F
    opt.obstype = OBSTYPE_ALL
    opt.freqtype = FREQTYPE_ALL
    opt.ttol = 0.005
    opt.trtcm = utc2gpst(timeget())
    opt.prog = f"{PRGNAME} {VER_RTKLIB}"
    opt.staid = "0000"
    comments = kw.pop("comment", ["", ""])
    exsats = kw.pop("exsats", "")
    for key, val in kw.items():
        if val is None:
            continue
        setattr(opt, key, val)
    for c in comments:
        if c:
            rnxcomment(opt, c)
    for sid in exsats.split():
        sat = satid2no(sid)
        if sat:
            opt.exsats[sat - 1] = 1
    if len(opt.glofcn) < MAXPRNGLO:
        opt.glofcn = list(opt.glofcn) + [0] * (MAXPRNGLO - len(opt.glofcn))
    return opt


def _parse_time(s: str):
    s2 = s.replace("/", " ").replace(":", " ").replace("-", " ")
    t = str2time(s2, 0, len(s2))
    if t is None:
        raise argparse.ArgumentTypeError(f"invalid time: {s}")
    return t


def main(argv=None) -> int:
    """
    Main entry point of the command line tool.

    :param argv: command line arguments (None: sys.argv)
    :type argv: list or None
    :return: exit status (0: ok)
    :rtype: int
    """
    ap = argparse.ArgumentParser(
        prog="pyrtkconv",
        description="Convert RTCM 2/3, receiver raw data or RINEX to RINEX "
        "(Python port of RTKLIB convrnx, RTKCONV defaults)",
        epilog="formats (-f): " + ", ".join(FORMATS) + "; or the convbin names "
        "rtcm2, rtcm3, nov, ubx, sbp, hemis, stq, javad, nvs, binex, rt17, sbf, "
        "unicore, rinex. Auto (extension): .rtcm2 .rtcm3 .gps .ubx .sbp .bin .jps "
        ".bnx .binex .rt17 .sbf .unc .stq .obs .nav .rnx .yyo .yyn ...",
    )
    ap.add_argument("infile", help="input file (wild-cards allowed)")
    ap.add_argument(
        "-f",
        "--format",
        default="auto",
        help="input format (default auto: from the file extension)",
    )
    ap.add_argument("-o", "--obs", help="output RINEX OBS file (default: <infile>.obs)")
    ap.add_argument("-n", "--nav", help="output RINEX NAV file (default: <infile>.nav)")
    ap.add_argument("-v", "--ver", default="3.04", help="RINEX version (default 3.04)")
    ap.add_argument(
        "-tr",
        "--trtcm",
        type=_parse_time,
        help='approx. log start time "y/m/d h:m:s" (GPST, default now); '
        "used for RTCM 2, RTCM 3 and RT17",
    )
    ap.add_argument("-ts", type=_parse_time, help='start time "y/m/d h:m:s"')
    ap.add_argument("-te", type=_parse_time, help='end time "y/m/d h:m:s"')
    ap.add_argument("-ti", type=float, default=0.0, help="time interval (s)")
    ap.add_argument(
        "-y",
        "--exclude-sys",
        default="",
        help="exclude systems, e.g. RS (G,R,E,J,S,C,I)",
    )
    ap.add_argument(
        "--sepnav", action="store_true", help="separate nav files per system"
    )
    ap.add_argument(
        "--sbas",
        action="store_true",
        help="also write the SBAS log <infile>.sbs (receiver raw formats)",
    )
    ap.add_argument(
        "-ro", "--rcvopt", default="", help="receiver options, e.g. -EPHALL"
    )
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    ver = int(round(float(args.ver) * 100))
    if ver not in RNXVER:
        ap.error(f"unsupported RINEX version {args.ver}")
    navsys = 0x7F
    for c in args.exclude_sys.upper():
        navsys &= ~{"G": 1, "S": 2, "R": 4, "E": 8, "J": 16, "C": 32, "I": 64}.get(c, 0)

    if args.format.lower() == "auto":
        fmt = autoformat(args.infile)
        if fmt < 0:
            ap.error("file format can not be recognized, use -f")
    else:
        fmt = format_by_name(args.format)
        if fmt < 0:
            ap.error(f"unknown format {args.format}")

    base = os.path.splitext(args.infile)[0]
    obs = args.obs or base + ".obs"
    nav = args.nav or base + ".nav"
    kw = {
        "rnxver": ver,
        "navsys": navsys,
        "tint": args.ti,
        "sep_nav": int(args.sepnav),
        "rcvopt": args.rcvopt,
    }
    if fmt not in TRTCM_FORMATS:
        kw["trtcm"] = gtime_t()  # RTKCONV sets it only for RTCM 2/3 and RT17
    elif args.trtcm is not None:
        kw["trtcm"] = args.trtcm
    if args.ts is not None:
        kw["ts"] = args.ts
    if args.te is not None:
        kw["te"] = args.te
    opt = default_rnxopt(**kw)
    ofile = [obs, nav, "", "", "", "", "", "", ""]
    if args.sepnav:
        ofile[2:8] = [
            base + ext for ext in (".gnav", ".hnav", ".qnav", ".lnav", ".cnav", ".inav")
        ]
    if args.sbas and fmt != STRFMT_RINEX:
        ofile[8] = base + ".sbs"

    def cb(msg):
        if not args.quiet and msg:
            print("\r" + msg[:79].ljust(79), end="", flush=True)
        return 0

    set_showmsg(cb)
    stat = convrnx(fmt, opt, args.infile, ofile)
    if not args.quiet:
        print()
    if stat > 0 and opt.dropped:
        print("warning: " + dropped_msg(opt), file=sys.stderr)
    return 0 if stat > 0 else 1


if __name__ == "__main__":
    sys.exit(main())
