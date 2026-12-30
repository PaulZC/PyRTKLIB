"""
Convert a real RTCM 3 log with RTKCONV default options and compare the
observation file with the reference produced by RTKCONV-EX.

usage: python tests/compare.py <in.rtcm3> <reference.obs> [<out.obs>]

Lines that legitimately differ (PGM / RUN BY / DATE and the "log:"
comment holding the input path) are ignored, as are line endings.
"""

import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from pyrtklib.rtklib.rtklib_h import STRFMT_RTCM3, rnxopt_t  # noqa: E402
from pyrtklib.rtklib.convrnx import convrnx  # noqa: E402
from pyrtklib.rtklib.rtkcmn import timeget, utc2gpst, set_showmsg  # noqa: E402
from pyrtklib.rtkconv_cli import default_rnxopt  # noqa: E402


def main():
    infile, ref = sys.argv[1], sys.argv[2]
    out = sys.argv[3] if len(sys.argv) > 3 else os.path.splitext(infile)[0] + "_py.obs"
    nav = os.path.splitext(out)[0] + ".nav"
    opt = default_rnxopt()
    ofile = [out, nav, "", "", "", "", "", "", ""]
    last = [0.0]

    def cb(msg):
        if time.time() - last[0] > 5:
            print(msg, flush=True)
            last[0] = time.time()
        return 0

    set_showmsg(cb)
    t0 = time.time()
    stat = convrnx(STRFMT_RTCM3, opt, infile, ofile)
    print(f"convrnx stat={stat} in {time.time() - t0:.1f}s")

    skip = ("PGM / RUN BY / DATE",)
    with open(out, newline=None) as f:
        a = f.read().splitlines()
    with open(ref, newline=None) as f:
        b = f.read().splitlines()
    ndiff = 0
    for i in range(max(len(a), len(b))):
        la = a[i] if i < len(a) else "<EOF>"
        lb = b[i] if i < len(b) else "<EOF>"
        if la == lb:
            continue
        if la.rstrip().endswith(skip) and lb.rstrip().endswith(skip):
            continue
        if la.startswith("log: ") and lb.startswith("log: "):
            continue
        ndiff += 1
        if ndiff <= 20:
            print(f"line {i + 1}:\n  py : {la!r}\n  ref: {lb!r}")
    print(f"lines: py={len(a)} ref={len(b)} differing={ndiff}")
    return 0 if ndiff == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
