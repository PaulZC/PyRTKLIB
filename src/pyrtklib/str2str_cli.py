"""
str2str_cli.py : console version of stream server

Python port of RTKLIB app/consapp/str2str/str2str.c (rtklibexplorer 2.5.1).
Copyright (C) 2007-2020 by T.TAKASU, All rights reserved. (BSD-2-Clause)
See LICENSE.md.

Usage::

    python -m pyrtklib str2str [-in stream] [[-msg ...] -out stream ...] [options]

Same options as the C str2str; -h for help; stop with Ctrl-C."""

import signal
import sys
import time as _time

from pyrtklib.rtklib.rtkcmn import (
    pos2ecef,
    reppath,
    time2str,
    timeget,
    traceclose,
    traceopen,
    tracelevel,
    utc2gpst,
)
from pyrtklib.rtklib.rtklib_h import (
    D2R,
    PATCH_LEVEL,
    STR_FILE,
    STR_NTRIPCAS,
    STR_NTRIPCLI,
    STR_NTRIPSVR,
    STR_SERIAL,
    STR_TCPCLI,
    STR_TCPSVR,
    STR_UDPCLI,
    STR_UDPSVR,
    STRFMT_BINEX,
    STRFMT_CRES,
    STRFMT_JAVAD,
    STRFMT_NVS,
    STRFMT_OEM4,
    STRFMT_RT17,
    STRFMT_RTCM2,
    STRFMT_RTCM3,
    STRFMT_SBP,
    STRFMT_SEPT,
    STRFMT_STQ,
    STRFMT_UBX,
    STRFMT_UNICORE,
    VER_RTKLIB,
)
from pyrtklib.rtklib.stream import strsetdir, strsetproxy
from pyrtklib.rtklib.streamsvr import (
    strconvnew,
    strsvr_t,
    strsvrinit,
    strsvrstart,
    strsvrstat,
    strsvrstop,
)

PRGNAME = "str2str"
MAXSTR = 5
TRACEFILE = "str2str_%Y%m%d%h%M.trace"
MAXRCVCMD = 4096

HELP = """
 usage: str2str [-in stream] [[-msg ...] -out stream [-out stream...]] [options]

 Input data from a stream and divide and output them to multiple streams.
 The input stream can be serial, tcp client, tcp server, ntrip client, or
 a file. The output stream can be serial, tcp client, tcp server, ntrip
 server, or a file. str2str is a resident type application. To stop it, type
 ctr-c in the console if run in the foreground or send signal SIGINT for a
 background process. If both of the input stream and the output stream have a
 #format then the format of the input messages are converted to the output
 format. To specify the output messages use the -msg option before the
 respective -out options. To specify the log file use the -log option before
 a respective -in or -out option, and the streams should have separate
 log files. If the options -in or -out are omitted then stdin for input or
 stdout for output are used. If the stream for the option -in or -out is null,
 the stdin or stdout are used. Command options are as follows.

 -in  stream[#format] input  stream path and format
 -out stream[#format] output stream path and format

  stream path
    serial       : serial://port[:brate[:bsize[:parity[:stopb[:fctr]]]]][#tcp_port]
    tcp server   : tcpsvr://:port
    tcp client   : tcpcli://addr[:port]
    ntrip client : ntrip://[user[:passwd]@]addr[:port][/mntpnt]
    ntrip server : ntrips://[:passwd@]addr[:port]/mntpnt[:str] (only out)
    ntrip caster : ntripc://[user:passwd@][:port]/mntpnt[:srctbl] (only out)
    udp server   : udpsvr://:port (only in)
    udp client   : udpcli://addr:port (only out)
    file         : [file://]path[::T][::+start][::xseppd][::S=swap]

  format
    rtcm2        : RTCM 2 (only in)
    rtcm3        : RTCM 3
    nov          : NovAtel OEMV/4/6,OEMStar (only in)
    ubx          : ublox LEA-4T/5T/6T/8/9 (only in)
    swiftnav     : SwiftNav Piksi Multi
    hemis        : Hemisphere Eclipse/Crescent (only in)
    stq          : SkyTraq S1315F (only in)
    javad        : Javad (only in)
    nvs          : NVS BINR (only in)
    binex        : BINEX (only in)
    rt17         : Trimble RT17 (only in)
    sbf          : Septentrio SBF (only in)
    unicore      : Unicore (only in)

 -msg "type[(tint)][,type[(tint)]...]"
                   rtcm message types and output intervals (s)
 -log file         input log file or output return log file -sta sta          station id
 -opt opt          receiver dependent options
 -s  msec          timeout time (ms) [10000]
 -r  msec          reconnect interval (ms) [10000]
 -n  msec          nmea request cycle (m) [0]
 -f  sec           file swap margin (s) [30]
 -c  file          input commands file [no]
 -c1 file          output 1 commands file [no]
 -c2 file          output 2 commands file [no]
 -c3 file          output 3 commands file [no]
 -c4 file          output 4 commands file [no]
 -p  lat lon hgt   station position (latitude/longitude/height) (deg,m)
 -px x y z         station position (x/y/z-ecef) (m)
 -a  antinfo       antenna info (separated by ,)
 -i  rcvinfo       receiver info (separated by ,)
 -o  e n u         antenna offset (e,n,u) (m)
 -l  local_dir     ftp/http local directory []
 -x  proxy_addr    http/ntrip proxy address [no]
 -b  str_no        relay back messages from output str to input str [no]
 -t  level         trace level [0]
 -fl file          log file [str2str.trace]
 --daemon          detach from the console (not supported in the Python port)
 --version         print version
 -h                print help

  command file cheat sheet:
    - # begins a comment, empty lines are ignored
    - @ separates sections: first startup commands, then stop commands, then periodic commands
    - binary commands begin with !
      - WAIT sleep for milliseconds (max 3 seconds)
      - BRATE set the bitrate, defaults to 115200
      - UBX send a UBX command (space separated; messages like CFG-MSG, followed by integer decimal (not hex) arguments)
      - STQ send Skytraq commands
      - NVS send Nvs commands
      - HEX send hex messages
    - other string lines (like NMEA commands) are send as is"""

FMTS = {
    "#rtcm2": STRFMT_RTCM2,
    "#rtcm3": STRFMT_RTCM3,
    "#nov": STRFMT_OEM4,
    "#ubx": STRFMT_UBX,
    "#swift": STRFMT_SBP,
    "#hemis": STRFMT_CRES,
    "#stq": STRFMT_STQ,
    "#javad": STRFMT_JAVAD,
    "#nvs": STRFMT_NVS,
    "#binex": STRFMT_BINEX,
    "#rt17": STRFMT_RT17,
    "#sbf": STRFMT_SEPT,
    "#unicore": STRFMT_UNICORE,
}

_intr = [0]


def decodefmt(path):
    """
    Split the format from a stream path.

    :param str path: path
    :return: (path without the format, format (-1: none))
    :rtype: tuple
    """
    p = path.rfind("#")
    if p >= 0 and path[p:] in FMTS:
        return path[:p], FMTS[path[p:]]
    return path, -1


def decodepath(path):
    """
    Decode a stream path.

    :param str path: path
    :return: (stream type, stream path, format), or None on error
    :rtype: tuple or None
    """
    buff, fmt = decodefmt(path)
    p = buff.find("://")
    if p < 0:
        return STR_FILE, buff, fmt
    for key, typ in (
        ("serial", STR_SERIAL),
        ("tcpsvr", STR_TCPSVR),
        ("tcpcli", STR_TCPCLI),
        ("ntripc", STR_NTRIPCAS),
        ("ntrips", STR_NTRIPSVR),
        ("ntrip", STR_NTRIPCLI),
        ("file", STR_FILE),
        ("udpsvr", STR_UDPSVR),
        ("udpcli", STR_UDPCLI),
    ):
        if path.startswith(key):
            return typ, buff[p + 3 :], fmt
    sys.stderr.write("stream path error: %s\n" % buff)
    return None


def readcmd(file, type_):
    """
    Read receiver commands from a command file.

    :param str file: file path
    :param int type_: section (0: start, 1: stop, 2: periodic)
    :return: commands ("" on error)
    :rtype: str
    """
    try:
        with open(file, encoding="latin-1") as fp:
            lines = fp.read().splitlines(keepends=True)
    except OSError:
        return ""
    out = []
    i = 0
    for line in lines:
        if line.startswith("@"):
            i += 1
            continue
        if i == type_:
            out.append(line)
    cmd = "".join(out)
    if len(cmd) >= MAXRCVCMD:
        sys.stderr.write("Stream command size overflow in file %s\n" % file)
        cmd = cmd[: MAXRCVCMD - 1]
    return cmd


def _atoi(s):
    """C atoi"""
    s = s.strip()
    k = 1 if s[:1] in "+-" else 0
    while k < len(s) and s[k].isdigit():
        k += 1
    try:
        return int(s[:k])
    except ValueError:
        return 0


def _atof(s):
    try:
        return float(s)
    except ValueError:
        return 0.0


def main(argv=None):
    """
    Main entry point of the command line tool.

    :param argv: command line arguments (None: sys.argv)
    :type argv: list or None
    :return: exit status (0: ok)
    :rtype: int
    """
    argv = list(sys.argv[1:] if argv is None else argv)
    ss = "E-WCC"
    conv = [None] * MAXSTR
    stapos = [0.0] * 3
    stadel = [0.0] * 3
    paths = [""] * MAXSTR
    types = [STR_FILE, STR_FILE, 0, 0, 0]  # C: {STR_FILE,STR_FILE} then STR_NONE
    fmts = [0] * MAXSTR
    cmdfile = [""] * MAXSTR
    local = proxy = opt = antinfo = rcvinfo = logfile = ""
    n = 0
    dispint = 5000
    trlevel = 0
    sta = 0
    opts = [10000, 10000, 2000, 32768, 10, 0, 30, 0]
    msg = "1004,1019"
    msgs = [msg] * MAXSTR
    log = ""
    logs = [""] * MAXSTR
    i = 0
    argc = len(argv)
    while i < argc:
        a = argv[i]
        if a == "-in" and i + 1 < argc:
            i += 1
            r = decodepath(argv[i])
            if r is None:
                return 1
            types[0], paths[0], fmts[0] = r
            logs[0] = log
            log = ""
        elif a == "-msg" and i + 1 < argc:
            i += 1
            msg = argv[i]
        elif a == "-out" and i + 1 < argc and n < MAXSTR - 1:
            i += 1
            r = decodepath(argv[i])
            if r is None:
                return 1
            types[n + 1], paths[n + 1], fmts[n + 1] = r
            msgs[n + 1] = msg
            logs[n + 1] = log
            log = ""
            n += 1
        elif a == "-log" and i + 1 < argc:
            if log:
                sys.stderr.write("Warning log '%s' ignored.\n" % log)
            i += 1
            log = argv[i]
        elif a == "-p" and i + 3 < argc:
            pos = [
                _atof(argv[i + 1]) * D2R,
                _atof(argv[i + 2]) * D2R,
                _atof(argv[i + 3]),
            ]
            stapos = pos2ecef(pos)
            i += 3
        elif a == "-px" and i + 3 < argc:
            stapos = [_atof(argv[i + k]) for k in (1, 2, 3)]
            i += 3
        elif a == "-o" and i + 3 < argc:
            stadel = [_atof(argv[i + k]) for k in (1, 2, 3)]
            i += 3
        elif (
            a
            in (
                "-opt",
                "-sta",
                "-d",
                "-s",
                "-r",
                "-n",
                "-f",
                "-c",
                "-c1",
                "-c2",
                "-c3",
                "-c4",
                "-a",
                "-i",
                "-l",
                "-x",
                "-b",
                "-fl",
                "-t",
            )
            and i + 1 < argc
        ):
            i += 1
            v = argv[i]
            if a == "-opt":
                opt = v
            elif a == "-sta":
                sta = _atoi(v)
            elif a == "-d":
                dispint = _atoi(v)
            elif a == "-s":
                opts[0] = _atoi(v)
            elif a == "-r":
                opts[1] = _atoi(v)
            elif a == "-n":
                opts[5] = _atoi(v)
            elif a == "-f":
                opts[6] = _atoi(v)
            elif a == "-c":
                cmdfile[0] = v
            elif a in ("-c1", "-c2", "-c3", "-c4"):
                cmdfile[int(a[2])] = v
            elif a == "-a":
                antinfo = v
            elif a == "-i":
                rcvinfo = v
            elif a == "-l":
                local = v
            elif a == "-x":
                proxy = v
            elif a == "-b":
                opts[7] = _atoi(v)
            elif a == "-fl":
                logfile = v
            elif a == "-t":
                trlevel = _atoi(v)
        elif a in ("--daemon", "--deamon"):
            sys.stderr.write("--daemon is not supported by the Python port (ignored)\n")
        elif a == "--version":
            sys.stderr.write("str2str RTKLIB %s %s\n" % (VER_RTKLIB, PATCH_LEVEL))
            return 0
        elif a.startswith("-"):
            sys.stderr.write(HELP + "\n")
            return 0
        i += 1
    if n <= 0:
        n = 1
        logs[1] = log
        log = ""
    if log:
        sys.stderr.write("Warning log '%s' ignored.\n" % log)
    for i in range(n):
        if fmts[i + 1] <= 0:
            continue
        if fmts[i + 1] != STRFMT_RTCM3:
            sys.stderr.write("unsupported output format\n")
            return 1
        if fmts[0] < 0:
            sys.stderr.write("specify input format\n")
            return 1
        conv[i] = strconvnew(fmts[0], fmts[i + 1], msgs[i + 1], sta, sta != 0, opt)
        if conv[i] is None:
            sys.stderr.write("stream conversion error\n")
            return 1
        ant = (antinfo.split(",") + ["", "", ""])[:3] if antinfo else ["", "", ""]
        rcv = (rcvinfo.split(",") + ["", "", ""])[:3] if rcvinfo else ["", "", ""]
        st = conv[i].out.sta
        st.antdes, st.antsno, st.antsetup = (
            ant[0],
            ant[1],
            _atoi(ant[2]) if ant[2] else 0,
        )
        st.rectype, st.recver, st.recsno = rcv[0], rcv[1], rcv[2]
        st.pos = list(stapos)
        st.del_ = list(stadel)
    _intr[0] = 0
    signal.signal(signal.SIGINT, lambda *a: _intr.__setitem__(0, 1))
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, lambda *a: _intr.__setitem__(0, 1))
    svr = strsvr_t()
    strsvrinit(svr, n + 1)
    if trlevel > 0:
        traceopen(logfile or reppath(TRACEFILE, utc2gpst(timeget()), "", "")[1])
        tracelevel(trlevel)
    sys.stderr.write("stream server start\n")
    strsetdir(local)
    strsetproxy(proxy)
    cmds = [readcmd(f, 0) if f else "" for f in cmdfile]
    cmds_periodic = [readcmd(f, 2) if f else "" for f in cmdfile]
    if not strsvrstart(
        svr, opts, types, paths, logs, conv, cmds, cmds_periodic, stapos
    ):
        sys.stderr.write("stream server start error\n")
        return 1
    while not _intr[0]:
        stat, _, byte, bps, strmsg = strsvrstat(svr)
        buff = "".join(ss[(stat[k] if k < len(stat) else 0) + 1] for k in range(MAXSTR))
        sys.stderr.write(
            "%s [%s] %10d B %7d bps %s\n"
            % (time2str(utc2gpst(timeget()), 0), buff, byte[0], bps[0], strmsg)
        )
        sys.stderr.flush()
        t_end = _time.time() + dispint / 1000.0
        while not _intr[0] and _time.time() < t_end:
            _time.sleep(0.05)
    cmds = [readcmd(f, 1) if f else "" for f in cmdfile]
    strsvrstop(svr, cmds)
    if trlevel > 0:
        traceclose()
    sys.stderr.write("stream server stop\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
