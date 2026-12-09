"""
rtkconv_cli.py

Command line RINEX converter using the ported convrnx module, with the
same default options as the RTKCONV GUI (RINEX 3.04, all systems, all
observation types and frequencies, time tolerance 0.005 s).

usage: python -m pyrtklib.rtkconv_cli input.rtcm3 [-o out.obs] [-n out.nav]
                                       [-v 3.04] [-tr "2026/12/08 18:00:00"]
"""

import argparse
import os
import sys

from pyrtklib.rtklib.rtklib_h import (
    FREQTYPE_ALL, MAXPRNGLO, OBSTYPE_ALL, STRFMT_RTCM3, rnxopt_t,
)
from pyrtklib.rtklib.rtkcmn import (
    epoch2time, satid2no, set_showmsg, str2time, timeget, utc2gpst,
)
from pyrtklib.rtklib.convrnx import convrnx
from pyrtklib.rtklib.rinex import rnxcomment

PRGNAME = "PyRTKCONV"
VER_RTKLIB = "2.5.1"

RNXVER = [210, 211, 212, 300, 301, 302, 303, 304, 305, 400, 401, 402]


def default_rnxopt(**kw) -> rnxopt_t:
    """RINEX options with the RTKCONV defaults (see winapp convmain.cpp).

    Keyword overrides: rnxver, navsys, obstype, freqtype, ttol, trtcm,
    ts, te, tint, tunit, staid, runby, marker, markerno, markertype,
    name, rec, ant, antdel, apppos, autopos, rcvopt, phshift, halfcyc,
    sortsats, outiono, outtime, outleaps, sep_nav, comment (list of 2),
    exsats (space separated satellite ids), glofcn, mask.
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
    """CLI entry point"""
    ap = argparse.ArgumentParser(
        prog="pyrtkconv",
        description="Convert RTCM 3 to RINEX (Python port of RTKLIB convrnx)")
    ap.add_argument("infile", help="input RTCM 3 file (wild-cards allowed)")
    ap.add_argument("-o", "--obs", help="output RINEX OBS file (default: <infile>.obs)")
    ap.add_argument("-n", "--nav", help="output RINEX NAV file (default: <infile>.nav)")
    ap.add_argument("-v", "--ver", default="3.04", help="RINEX version (default 3.04)")
    ap.add_argument("-tr", "--trtcm", type=_parse_time,
                    help='approx. RTCM start time "y/m/d h:m:s" (GPST, default now)')
    ap.add_argument("-ts", type=_parse_time, help='start time "y/m/d h:m:s"')
    ap.add_argument("-te", type=_parse_time, help='end time "y/m/d h:m:s"')
    ap.add_argument("-ti", type=float, default=0.0, help="time interval (s)")
    ap.add_argument("-y", "--exclude-sys", default="",
                    help="exclude systems, e.g. RS (G,R,E,J,S,C,I)")
    ap.add_argument("--sepnav", action="store_true", help="separate nav files per system")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    ver = int(round(float(args.ver) * 100))
    if ver not in RNXVER:
        ap.error(f"unsupported RINEX version {args.ver}")
    navsys = 0x7F
    for c in args.exclude_sys.upper():
        navsys &= ~{"G": 1, "S": 2, "R": 4, "E": 8, "J": 16, "C": 32, "I": 64}.get(c, 0)

    base = os.path.splitext(args.infile)[0]
    obs = args.obs or base + ".obs"
    nav = args.nav or base + ".nav"
    kw = {"rnxver": ver, "navsys": navsys, "tint": args.ti, "sep_nav": int(args.sepnav)}
    if args.trtcm is not None:
        kw["trtcm"] = args.trtcm
    if args.ts is not None:
        kw["ts"] = args.ts
    if args.te is not None:
        kw["te"] = args.te
    opt = default_rnxopt(**kw)
    ofile = [obs, nav, "", "", "", "", "", "", ""]
    if args.sepnav:
        ofile[2:8] = [base + ext for ext in (".gnav", ".hnav", ".qnav", ".lnav",
                                             ".cnav", ".inav")]

    def cb(msg):
        if not args.quiet and msg:
            print("\r" + msg[:79].ljust(79), end="", flush=True)
        return 0

    set_showmsg(cb)
    stat = convrnx(STRFMT_RTCM3, opt, args.infile, ofile)
    if not args.quiet:
        print()
    return 0 if stat > 0 else 1


if __name__ == "__main__":
    sys.exit(main())
