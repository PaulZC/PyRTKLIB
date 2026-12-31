"""
rtkget_cli.py

Command line front end for the RTKGET download backend (rtklib/download.py,
a port of download.c). RTKLIB itself has only the RTKGET GUI; this CLI
exposes the same dl_readurls / dl_readstas / dl_exec / dl_test calls.

usage: python -m pyrtklib rtkget [options] TYPE [TYPE ...]

  TYPE            data types from the URL list (wildcard * allowed, e.g. IGS_EPH 'IGS_*')
  -u file         URL list file (default: bundled URL_LIST.txt)
  -ts y/m/d h:m:s start time (GPST)       -te y/m/d h:m:s end time (default: start)
  -ti sec         time interval (s) (default: 86400)
  -n s[-e]        sequence number(s) for %N (default: 0)
  -s sta,...      stations                -S file   station list file
  -d dir          local directory (default: per-type directory of the URL list)
  -usr user       FTP login (default: anonymous)   -pwd pass (default: user@)
  -proxy addr     proxy server address (host:port)
  -f              force download even if the local file exists
  -k              keep compressed files (no uncompress)
  -he / -hl       keep .err files / keep the .listing file
  -l file         log file (default: stdout)
  -test           local file test instead of download
  -ncol n         columns in the test table (default: 35)
  -datefmt n      test date format (0:year-doy,1:year-mm/dd,2:week)
  -list           list the data types in the URL list and exit
"""

import os
import sys

from pyrtklib.rtklib import download as DL
from pyrtklib.rtklib.rtkcmn import set_showmsg, str2time, timediff
from pyrtklib.rtklib.rtklib_h import (
    DLOPT_FORCE,
    DLOPT_HOLDERR,
    DLOPT_HOLDLST,
    DLOPT_KEEPCMP,
)

URL_FILE = os.path.join(os.path.dirname(DL.__file__), "data", "URL_LIST.txt")


def _time(date: str, tim: str):
    s = ("%s %s" % (date, tim)).replace("/", " ").replace(":", " ")
    t = str2time(s, 0, len(s))
    if t is None:
        raise ValueError(s)
    return t


def main(argv=None) -> int:
    """
    Main entry point of the command line tool.

    :param argv: command line arguments (None: sys.argv)
    :type argv: list or None
    :return: exit status (0: ok)
    :rtype: int
    """
    argv = sys.argv[1:] if argv is None else argv
    urlfile, stas, stafile, dir_ = URL_FILE, [], "", ""
    usr, pwd, proxy, logfile = "anonymous", "user@", "", ""
    ts = te = None
    ti, seqnos, seqnoe, opts = 86400.0, 0, 0, 0
    test, ncol, datefmt, listonly = False, 35, 0, False
    types = []
    i = 0
    try:
        while i < len(argv):
            a = argv[i]
            if a == "-u":
                urlfile = argv[i + 1]
                i += 1
            elif a == "-ts":
                ts = _time(argv[i + 1], argv[i + 2])
                i += 2
            elif a == "-te":
                te = _time(argv[i + 1], argv[i + 2])
                i += 2
            elif a == "-ti":
                ti = float(argv[i + 1])
                i += 1
            elif a == "-n":
                tok = argv[i + 1].split("-")
                i += 1
                seqnos = int(tok[0])
                seqnoe = int(tok[1]) if len(tok) > 1 else seqnos
            elif a == "-s":
                stas += [s for s in argv[i + 1].split(",") if s]
                i += 1
            elif a == "-S":
                stafile = argv[i + 1]
                i += 1
            elif a == "-d":
                dir_ = argv[i + 1]
                i += 1
            elif a == "-usr":
                usr = argv[i + 1]
                i += 1
            elif a == "-pwd":
                pwd = argv[i + 1]
                i += 1
            elif a == "-proxy":
                proxy = argv[i + 1]
                i += 1
            elif a == "-l":
                logfile = argv[i + 1]
                i += 1
            elif a == "-f":
                opts |= DLOPT_FORCE
            elif a == "-k":
                opts |= DLOPT_KEEPCMP
            elif a == "-he":
                opts |= DLOPT_HOLDERR
            elif a == "-hl":
                opts |= DLOPT_HOLDLST
            elif a == "-test":
                test = True
            elif a == "-ncol":
                ncol = int(argv[i + 1])
                i += 1
            elif a == "-datefmt":
                datefmt = int(argv[i + 1])
                i += 1
            elif a == "-list":
                listonly = True
            elif a in ("-h", "--help", "-?"):
                print(__doc__)
                return 0
            elif a.startswith("-"):
                sys.stderr.write("unknown option: %s\n" % a)
                return 2
            else:
                types.append(a)
            i += 1
    except (IndexError, ValueError):
        sys.stderr.write("option argument error (-h for help)\n")
        return 2

    if listonly:
        urls = []
        n = DL.dl_readurls(urlfile, ["*"], 1, urls, 4096)
        for u in urls[:n]:
            print("%-14s %s  %s" % (u.type, u.path, u.dir))
        return 0 if n else 1
    if not types:
        sys.stderr.write("no data type (-list shows them, -h for help)\n")
        return 2
    if ts is None:
        sys.stderr.write("no start time (-ts, -h for help)\n")
        return 2
    if te is None:
        te = ts
    if timediff(ts, te) > 0.0:
        sys.stderr.write("end time (-te) is before start time (-ts)\n")
        return 2
    urls = []
    nurl = DL.dl_readurls(urlfile, types, len(types), urls, 4096)
    if nurl <= 0:
        sys.stderr.write("data type not in the URL list (-list shows them)\n")
        return 1
    if stafile:
        more = []
        DL.dl_readstas(stafile, more, 2048)
        stas += more

    def showmsg(msg):
        if logfile and not test and "->" in msg and "STAT=" not in msg:
            sys.stderr.write("\r%-79.79s" % msg)
        return 0

    set_showmsg(showmsg)
    fp = (
        open(logfile, "a", encoding="utf-8")  # pylint: disable=consider-using-with
        if logfile
        else sys.stdout
    )
    try:
        if test:
            DL.dl_test(ts, te, ti, urls, nurl, stas, len(stas), dir_, ncol, datefmt, fp)
            return 0
        stat, msg = DL.dl_exec(
            ts,
            te,
            ti,
            seqnos,
            seqnoe,
            urls,
            nurl,
            stas,
            len(stas),
            dir_,
            usr,
            pwd,
            proxy,
            opts,
            fp,
        )
        sys.stderr.write("\r%-79s\r%s\n" % ("", msg))
        return 0 if stat else 1
    finally:
        set_showmsg(None)
        if fp is not sys.stdout:
            fp.close()


if __name__ == "__main__":
    sys.exit(main())
