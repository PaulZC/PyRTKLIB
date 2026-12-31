"""
rtkrcv_cli.py : rtk-gps/gnss receiver console app

Python port of RTKLIB app/consapp/rtkrcv/rtkrcv.c (rtklibexplorer 2.5.1).
Copyright (C) 2009-2015 by T.TAKASU, All rights reserved. (BSD-2-Clause)
See LICENSE.md.

Usage::

    python -m pyrtklib rtkrcv [-s][-nc][-p port -w pwd][-m port][-d dev]
                              [-o file][-r level][-t level][-sta sta][--version]

Differences from C (platform only): --daemon is not supported (run with -nc
in the background instead); on Windows the local console uses the Windows
console and SIGUSR2/SIGHUP do not exist.

Difference from C for security: the remote console (-p) needs a password from
-w. There is no default password, and the option console-passwd is not used
for the login.
"""

import copy
import math
import signal
import socket
import sys
import threading
import time as _time

from pyrtklib import vt as V
from pyrtklib.rtklib import options as O
from pyrtklib.rtklib import rtksvr as R
from pyrtklib.rtklib import stream as S
from pyrtklib.rtklib.geoid import closegeoid, geoidh, opengeoid
from pyrtklib.rtklib.preceph import readdcb
from pyrtklib.rtklib.rtkcmn import (
    code2obs,
    covenu,
    deg2dms,
    dops,
    ecef2enu,
    ecef2pos,
    gpst2utc,
    norm,
    pos2ecef,
    readnav,
    readpcv,
    reppath,
    satno2id,
    satsys,
    savenav,
    searchpcv,
    tickget,
    time2gpst,
    time2str,
    timeadd,
    timediff,
    timeget,
    trace,
    traceclose,
    tracelevel,
    traceopen,
    utc2gpst,
)
from pyrtklib.rtklib.rtklib_h import (
    D2R,
    MAXCODE,
    MAXDTOE,
    MAXDTOE_GLO,
    MAXPRNGLO,
    MAXRCV,
    MAXRCVCMD,
    MAXSAT,
    MSG_DISCONN,
    NFREQ,
    PATCH_LEVEL,
    PI,
    PMODE_FIXED,
    PMODE_KINEMA,
    PMODE_PPP_FIXED,
    PMODE_PPP_KINEMA,
    PMODE_PPP_STATIC,
    PMODE_SINGLE,
    PMODE_STATIC,
    PMODE_STATIC_START,
    POSOPT_RTCM,
    R2D,
    SOLF_LLH,
    SOLF_NMEA,
    STR_FILE,
    STR_MODE_RW,
    STR_NONE,
    STR_SERIAL,
    STR_TCPSVR,
    STRFMT_RTCM3,
    STRFMT_SP3,
    STRFMT_UBX,
    SYS_CMP,
    SYS_GAL,
    SYS_GLO,
    SYS_GPS,
    SYS_QZS,
    VER_RTKLIB,
    filopt_t,
    pcv_t,
    pcvs_t,
    prcopt_t,
    solopt_t,
    sta_t,
)
from pyrtklib.rtklib.rtkpos import rtkclosestat, rtkopenstat

PRGNAME = "rtkrcv"
CMDPROMPT = "rtkrcv> "
MAXCON = 32
MAXARG = 10
MAXCMD = 256
MAXSTR = 1024
OPTSDIR = "."
OPTSFILE = "rtkrcv.conf"
NAVIFILE = "rtkrcv.nav"
STATFILE = "rtkrcv_%Y%m%d%h%M.stat"
TRACEFILE = "rtkrcv_%Y%m%d%h%M.trace"
INTKEEPALIVE = 1000

ESC_CLEAR = "\033[H\033[2J"
ESC_RESET = "\033[0m"
ESC_BOLD = "\033[1m"


def SQRT(x):
    """
    Square root that accepts negative values.

    :param x: input value
    :return: square root, 0.0 if x is not positive or is NaN
    :rtype: float
    """
    return 0.0 if (x <= 0.0 or math.isnan(x)) else math.sqrt(x)


class con_t:
    """Console type."""

    def __init__(self):
        self.state = 0
        self.vt = None
        self.thread = None


class _G:
    """global variables (C statics)"""

    def __init__(self):
        # default of the C rtkrcv, set another one with option -w
        self.passwd = "admin"  # nosec B105 # option console-passwd, as in C
        self.conpwd = None  # remote console password (-w), None: not set
        self.timetype = 0
        self.soltype = 0
        self.solflag = 2
        self.strtype = [
            STR_SERIAL,
            STR_NONE,
            STR_NONE,
            STR_NONE,
            STR_NONE,
            STR_NONE,
            STR_NONE,
            STR_NONE,
        ]
        self.strpath = [""] * 8
        self.strfmt = [STRFMT_UBX, STRFMT_RTCM3, STRFMT_SP3, SOLF_LLH, SOLF_NMEA]
        self.rcvopt = ["", "", ""]
        self.svrcycle = 10
        self.timeout = 10000
        self.reconnect = 10000
        self.nmeacycle = 5000
        self.buffsize = 32768
        self.navmsgsel = 0
        self.proxyaddr = ""
        self.nmeareq = 0
        self.nmeapos = [0.0, 0.0, 0.0]
        self.rcvcmds = ["", "", ""]
        self.moniport = 0
        self.keepalive = 0
        self.start = 0
        self.fswapmargin = 30
        self.sta_name = ""
        self.intflg = 0


G = _G()
svr = R.rtksvr_t()
moni = S.stream_t()
prcopt = prcopt_t()
solopt = [solopt_t(), solopt_t()]
filopt = filopt_t()

TIMOPT = "0:gpst,1:utc,2:jst,3:tow"
CONOPT = "0:dms,1:deg,2:xyz,3:enu,4:pyl"
FLGOPT = "0:off,1:std+2:age/ratio/ns"
ISTOPT = "0:off,1:serial,2:file,3:tcpsvr,4:tcpcli,6:ntripcli,7:ftp,8:http"
OSTOPT = "0:off,1:serial,2:file,3:tcpsvr,4:tcpcli,5:ntripsvr,9:ntripcas,11:udpcli"
FMTOPT = (
    "0:rtcm2,1:rtcm3,2:oem4,4:ubx,5:swift,6:hemis,7:skytraq,8:javad,9:nvs,10:binex,"
    "11:rt17,12:sbf,14:unicore,15:rinex,16:sp3,17:clk"
)
NMEOPT = "0:off,1:latlon,2:single"
SOLOPT = "0:llh,1:xyz,2:enu,3:nmea,4:stat"
MSGOPT = "0:all,1:rover,2:base,3:corr"


def _r(name, fmt, path, comment):
    return O.opt_t(name, fmt, path, comment, root=G)


rcvopts = [
    _r("console-passwd", 2, "passwd", ""),
    _r("console-timetype", 3, "timetype", TIMOPT),
    _r("console-soltype", 3, "soltype", CONOPT),
    _r("console-solflag", 0, "solflag", FLGOPT),
    _r("inpstr1-type", 3, "strtype[0]", ISTOPT),
    _r("inpstr2-type", 3, "strtype[1]", ISTOPT),
    _r("inpstr3-type", 3, "strtype[2]", ISTOPT),
    _r("inpstr1-path", 2, "strpath[0]", ""),
    _r("inpstr2-path", 2, "strpath[1]", ""),
    _r("inpstr3-path", 2, "strpath[2]", ""),
    _r("inpstr1-format", 3, "strfmt[0]", FMTOPT),
    _r("inpstr2-format", 3, "strfmt[1]", FMTOPT),
    _r("inpstr3-format", 3, "strfmt[2]", FMTOPT),
    _r("inpstr1-rcvopt", 2, "rcvopt[0]", ""),
    _r("inpstr2-rcvopt", 2, "rcvopt[1]", ""),
    _r("inpstr3-rcvopt", 2, "rcvopt[2]", ""),
    _r("inpstr2-nmeareq", 3, "nmeareq", NMEOPT),
    _r("inpstr2-nmealat", 1, "nmeapos[0]", "deg"),
    _r("inpstr2-nmealon", 1, "nmeapos[1]", "deg"),
    _r("inpstr2-nmeahgt", 1, "nmeapos[2]", "m"),
    _r("outstr1-type", 3, "strtype[3]", OSTOPT),
    _r("outstr2-type", 3, "strtype[4]", OSTOPT),
    _r("outstr1-path", 2, "strpath[3]", ""),
    _r("outstr2-path", 2, "strpath[4]", ""),
    _r("outstr1-format", 3, "strfmt[3]", SOLOPT),
    _r("outstr2-format", 3, "strfmt[4]", SOLOPT),
    _r("logstr1-type", 3, "strtype[5]", OSTOPT),
    _r("logstr2-type", 3, "strtype[6]", OSTOPT),
    _r("logstr3-type", 3, "strtype[7]", OSTOPT),
    _r("logstr1-path", 2, "strpath[5]", ""),
    _r("logstr2-path", 2, "strpath[6]", ""),
    _r("logstr3-path", 2, "strpath[7]", ""),
    _r("misc-svrcycle", 0, "svrcycle", "ms"),
    _r("misc-timeout", 0, "timeout", "ms"),
    _r("misc-reconnect", 0, "reconnect", "ms"),
    _r("misc-nmeacycle", 0, "nmeacycle", "ms"),
    _r("misc-buffsize", 0, "buffsize", "bytes"),
    _r("misc-navmsgsel", 3, "navmsgsel", MSGOPT),
    _r("misc-proxyaddr", 2, "proxyaddr", ""),
    _r("misc-fswapmargin", 0, "fswapmargin", "s"),
    _r("file-cmdfile1", 2, "rcvcmds[0]", ""),
    _r("file-cmdfile2", 2, "rcvcmds[1]", ""),
    _r("file-cmdfile3", 2, "rcvcmds[2]", ""),
]
modflgr = [0] * 256
modflgs = [0] * 256

USAGE = [
    "usage: rtkrcv [-s][-p port -w pwd][-d dev][-o file][-r level][-t level][-sta sta]",
    "options",
    "  -s         start RTK server on program startup",
    "  -nc        start RTK server on program startup with no console",
    "  -p port    port number for telnet console (needs -w)",
    "  -m port    port number for monitor stream",
    "  -d dev     terminal device for console",
    "  -o file    processing options file",
    '  -w pwd     login password for remote console ("": no password)',
    "  -r level   output solution status file (0:off,1:states,2:residuals)",
    "  -t level   debug trace level (0:off,1-5:on)",
    "  -sta sta   station name for receiver dcb",
    "  --daemon   detach from the console",
    "  --version  print the version and exit",
]
HELPTXT = [
    "start                 : start rtk server",
    "stop                  : stop rtk server",
    "restart               : restart rtk sever",
    "solution [cycle]      : show solution",
    "status [cycle]        : show rtk status",
    "satellite [-n] [cycle]: show satellite status",
    "observ [-n] [cycle]   : show observation data",
    "navidata [-p] [-n] [cycle] : show navigation data",
    "stream [cycle]        : show stream status",
    "ssr [-[1,2,3]] [-c] [-p] [cycle] : show ssr corrections",
    "error                 : show error/warning messages",
    "option [opt]          : show option(s)",
    "set opt [val]         : set option",
    "mark [name] [comment] : log a marker",
    "mode ['g'|'s'|'f'|n]  : set the processing mode",
    "load [file]           : load options from file",
    "save [file]           : save options to file",
    "log [file|off]        : start/stop log to file",
    "help|? [path]         : print help",
    "exit|ctr-D            : logout console (only for telnet)",
    "shutdown              : shutdown rtk server",
]
PATHOPTS = [
    "stream path formats",
    "serial   : port[:bit_rate[:byte[:parity(n|o|e)[:stopb[:fctr(off|on)[#port]]]]]]]",
    "file     : path[::T[::+offset][::xspeed]]",
    "tcpsvr   : :port",
    "tcpcli   : addr:port",
    "ntripsvr : [passwd@]addr:port/mntpnt[:str]",
    "ntripcli : user:passwd@addr:port/mntpnt",
    "ntripcas : user:passwd@:[port]/mpoint[:srctbl]",
    "ftp      : user:passwd@addr/path[::T=poff,tint,off,rint]",
    "http     : addr/path[::T=poff,tint,off,rint]",
]


def _atoi(s):
    return O._atoi(s)  # pylint: disable=protected-access


def _atof(s):
    return O._atof(s)  # pylint: disable=protected-access


def sleepms(ms):
    """
    Sleep for a time in milliseconds.

    :param int ms: time (ms)
    """
    _time.sleep(ms / 1000.0)


def printusage():
    """Print usage."""
    for s in USAGE:
        sys.stderr.write("%s\n" % s)
    sys.exit(0)


def sigshut(sig, frame):  # pylint: disable=unused-argument
    """
    External stop signal.

    :param str sig: signal number
    :param frame: current stack frame
    """
    trace(3, "sigshut: sig=%d\n" % sig)
    G.intflg = 1


def chop(s):
    """
    Remove the comment and the trailing non-graphic characters.

    :param s: text line
    :return: shortened text
    :rtype: str
    """
    i = len(s)
    while i > 0 and not "!" <= s[i - 1] <= "~":
        i -= 1
    return s[:i]


def sendkeepalive():
    """Thread to send keep alive for monitor port."""
    trace(3, "sendkeepalive: start\n")
    while G.keepalive:
        S.strwrite(moni, b"\r")
        sleepms(INTKEEPALIVE)
    trace(3, "sendkeepalive: stop\n")


def openmoni(port):
    """
    Open monitor port.

    :param int port: port number
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "openmomi: port=%d\n" % port)
    if not S.stropen(moni, STR_TCPSVR, STR_MODE_RW, ":%d" % port):
        return 0
    S.strsettimeout(moni, G.timeout, G.reconnect)
    G.keepalive = 1
    threading.Thread(target=sendkeepalive, daemon=True).start()
    return 1


def closemoni():
    """Close monitor port."""
    trace(3, "closemoni:\n")
    G.keepalive = 0
    S.strwrite(moni, MSG_DISCONN.encode("ascii"))
    sleepms(1000)
    S.strclose(moni)


def confwrite(vt, file):
    """
    Confirm overwrite.

    :param vt_t vt: virtual console
    :param str file: file path
    :return: 1 if the file can be written, otherwise 0
    :rtype: int
    """
    buff = file
    p = buff.find("::")
    if p >= 0:
        buff = buff[:p]
    if vt is None or not vt.state:
        return 1
    try:
        with open(buff, "r", encoding="latin-1"):
            pass
    except OSError:
        return 1
    V.vt_printf(vt, "overwrite %-16s ? (y/n): " % buff)
    st, ans = V.vt_gets(vt, MAXSTR)
    if not st or vt.brk:
        return 0
    return 1 if ans[:1].upper() == "Y" else 0


def login(vt):
    """
    Login.

    :param vt_t vt: virtual console
    :return: 1 if logged in, otherwise 0
    :rtype: int
    """
    trace(3, "login: type=%d\n" % vt.type)
    if not vt.type or G.conpwd == "":
        return 1
    while not G.intflg & 2:
        if not V.vt_printf(vt, "password: "):
            return 0
        vt.blind = 1
        st, buff = V.vt_gets(vt, 256)
        if not st or vt.brk:
            vt.blind = 0
            return 0
        vt.blind = 0
        if G.conpwd is not None and buff == G.conpwd:
            break
        V.vt_printf(vt, "\ninvalid password\n")
    return 1


def readcmd(file, type_):
    """
    Read receiver commands from a command file.

    :param str file: file path
    :param int type_: section (0: start, 1: stop, 2: periodic)
    :return: commands, or None on error
    :rtype: str or None
    """
    trace(3, "readcmd: file=%s\n" % file)
    try:
        fp = open(file, "r", encoding="latin-1")
    except OSError:
        return None
    cmd = ""
    i = 0
    with fp:
        for buff in fp:
            if buff.startswith("@"):
                i += 1
            elif i == type_ and len(cmd) + len(buff) + 1 < MAXRCVCMD:
                cmd += buff
    return cmd


def readant(vt, opt, nav, pcvsr):
    """
    Read antenna file.

    :param vt_t vt: virtual console
    :param prcopt_t opt: processing options
    :param nav_t nav: navigation data
    :param pcvs_t pcvsr: receiver antenna parameters
    """
    trace(3, "readant:\n")
    opt.pcvr = [pcv_t(), pcv_t()]
    if filopt.rcvantp:
        time = timeget()
        if readpcv(filopt.rcvantp, pcvsr):
            for i in range(2):
                if not opt.anttype[i] or opt.anttype[i] == "*":
                    continue
                pcv = searchpcv(0, opt.anttype[i], time, pcvsr)
                if not pcv:
                    V.vt_printf(
                        vt, "no antenna %s in %s" % (opt.anttype[i], filopt.rcvantp)
                    )
                    continue
                opt.pcvr[i] = copy.deepcopy(pcv)
        else:
            V.vt_printf(vt, "antenna file open error %s" % filopt.rcvantp)
    if filopt.satantp:
        pcvs = pcvs_t()
        if readpcv(filopt.satantp, pcvs):
            time = timeget()
            missing = []
            for i in range(MAXSAT):
                pcv = searchpcv(i + 1, "", time, pcvs)
                if not pcv:
                    missing.append(satno2id(i + 1))
                    continue
                nav.pcvs[i] = copy.deepcopy(pcv)
            if missing:
                trace(
                    2,
                    "Satellites missing pcv in %s: %s\n"
                    % (filopt.satantp, " ".join(missing)),
                )
        else:
            V.vt_printf(vt, "antenna file open error %s" % filopt.satantp)


def startsvr(vt):
    """
    Start RTK server.

    :param vt_t vt: virtual console
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(3, "startsvr:\n")
    cmds = [None, None, None]
    cmds_periodic = [None, None, None]
    for i in range(3):
        if not G.rcvcmds[i]:
            continue
        s = readcmd(G.rcvcmds[i], 0)
        if s is None:
            V.vt_printf(vt, "no command file: %s\n" % G.rcvcmds[i])
        else:
            cmds[i] = s
        s = readcmd(G.rcvcmds[i], 2)
        if s is None:
            V.vt_printf(vt, "no command file: %s\n" % G.rcvcmds[i])
        else:
            cmds_periodic[i] = s
    if vt is not None:
        for i in range(3, 8):
            if G.strtype[i] == STR_FILE and not confwrite(vt, G.strpath[i]):
                return 0
    if prcopt.refpos == POSOPT_RTCM:
        for i in range(3):
            prcopt.rb[i] = 0.0
    npos = pos2ecef([G.nmeapos[0] * D2R, G.nmeapos[1] * D2R, G.nmeapos[2]])

    readant(vt, prcopt, svr.nav, svr.pcvsr)

    if filopt.dcb:
        sta = [sta_t() for _ in range(MAXRCV)]
        sta[0].name = G.sta_name
        readdcb(filopt.dcb, svr.nav, sta)
    if solopt[0].geoid > 0 and not opengeoid(solopt[0].geoid, filopt.geoid):
        trace(2, "geoid data open error: %s\n" % filopt.geoid)
        V.vt_printf(vt, "geoid data open error: %s\n" % filopt.geoid)
    for i in range(len(rcvopts)):
        modflgr[i] = 0
    for i in range(len(O.sysopts)):
        modflgs[i] = 0

    S.strsetopt([G.timeout, G.reconnect, 1000, G.buffsize, G.fswapmargin, 0, 0, 0])
    S.strsetdir(filopt.tempdir)
    S.strsetproxy(G.proxyaddr)

    solopt[0].posf = G.strfmt[3]
    solopt[1].posf = G.strfmt[4]

    errmsg = []
    if not R.rtksvrstart(
        svr,
        G.svrcycle,
        G.buffsize,
        G.strtype,
        G.strpath,
        G.strfmt,
        G.navmsgsel,
        cmds,
        cmds_periodic,
        G.rcvopt,
        G.nmeacycle,
        G.nmeareq,
        npos,
        prcopt,
        solopt,
        moni,
        errmsg,
    ):
        m = errmsg[0] if errmsg else ""
        trace(2, "rtk server start error (%s)\n" % m)
        V.vt_printf(vt, "rtk server start error (%s)\n" % m)
        svr.pcvsr = pcvs_t()
        return 0
    return 1


def stopsvr(vt):
    """
    Stop RTK server.

    :param vt_t vt: virtual console
    """
    trace(3, "stopsvr:\n")
    if not svr.state:
        return
    cmds = [None, None, None]
    for i in range(3):
        if not G.rcvcmds[i]:
            continue
        s = readcmd(G.rcvcmds[i], 1)
        if s is None:
            V.vt_printf(vt, "no command file: %s\n" % G.rcvcmds[i])
        else:
            cmds[i] = s
    R.rtksvrstop(svr, cmds)
    if solopt[0].geoid > 0:
        closegeoid()
    svr.pcvsr = pcvs_t()
    V.vt_printf(vt, "stop rtk server\n")


def prtime(vt, time):
    """
    Print time.

    :param vt_t vt: virtual console
    :param gtime_t time: time
    """
    if G.timetype == 1:
        tstr = time2str(gpst2utc(time), 2)
    elif G.timetype == 2:
        tstr = time2str(timeadd(gpst2utc(time), 9 * 3600.0), 2)
    elif G.timetype == 3:
        tow, week = time2gpst(time)
        tstr = "  %04d %9.2f" % (week, tow)
    else:
        tstr = time2str(time, 1)
    V.vt_printf(vt, "%s " % tstr)


def prsolution(vt, sol, rb):
    """
    Print solution.

    :param vt_t vt: virtual console
    :param sol_t sol: solution
    :param list rb: base position (ECEF) (m)
    """
    solstr = ["------", "FIX", "FLOAT", "SBAS", "DGPS", "SINGLE", "PPP", ""]
    pos = [0.0, 0.0, 0.0]
    Qe = [0.0] * 9
    dms1 = [0.0] * 3
    dms2 = [0.0] * 3
    bl = [0.0] * 3
    enu = [0.0] * 3
    pitch = yaw = 0.0
    trace(4, "prsolution:\n")
    if sol.time.time == 0 or not sol.stat:
        return
    prtime(vt, sol.time)
    V.vt_printf(vt, "(%-6s)" % solstr[sol.stat])
    if norm(sol.rr, 3) > 0.0 and norm(rb, 3) > 0.0:
        bl = [sol.rr[i] - rb[i] for i in range(3)]
    ln = norm(bl, 3)
    Qr = [0.0] * 9
    Qr[0] = sol.qr[0]
    Qr[4] = sol.qr[1]
    Qr[8] = sol.qr[2]
    Qr[1] = Qr[3] = sol.qr[3]
    Qr[5] = Qr[7] = sol.qr[4]
    Qr[2] = Qr[6] = sol.qr[5]
    out = ""
    if G.soltype == 0:
        if norm(sol.rr, 3) > 0.0:
            pos = ecef2pos(sol.rr)
            Qe = covenu(pos, Qr)
            dms1 = deg2dms(pos[0] * R2D, 4)
            dms2 = deg2dms(pos[1] * R2D, 4)
            if solopt[0].height == 1:
                pos[2] -= geoidh(pos)
        out += " %s:%2.0f %02.0f %07.4f" % (
            "S" if pos[0] < 0 else "N",
            abs(dms1[0]),
            dms1[1],
            dms1[2],
        )
        out += " %s:%3.0f %02.0f %07.4f" % (
            "W" if pos[1] < 0 else "E",
            abs(dms2[0]),
            dms2[1],
            dms2[2],
        )
        out += " H:%8.3f" % pos[2]
        if G.solflag & 1:
            out += " (N:%6.3f E:%6.3f U:%6.3f)" % (
                SQRT(Qe[4]),
                SQRT(Qe[0]),
                SQRT(Qe[8]),
            )
    elif G.soltype == 1:
        if norm(sol.rr, 3) > 0.0:
            pos = ecef2pos(sol.rr)
            Qe = covenu(pos, Qr)
            if solopt[0].height == 1:
                pos[2] -= geoidh(pos)
        out += " %s:%11.8f" % ("S" if pos[0] < 0.0 else "N", abs(pos[0]) * R2D)
        out += " %s:%12.8f" % ("W" if pos[1] < 0.0 else "E", abs(pos[1]) * R2D)
        out += " H:%8.3f" % pos[2]
        if G.solflag & 1:
            out += " (E:%6.3f N:%6.3f U:%6.3fm)" % (
                SQRT(Qe[0]),
                SQRT(Qe[4]),
                SQRT(Qe[8]),
            )
    elif G.soltype == 2:
        out += " X:%12.3f Y:%12.3f Z:%12.3f" % (sol.rr[0], sol.rr[1], sol.rr[2])
        if G.solflag & 1:
            out += " (X:%6.3f Y:%6.3f Z:%6.3f)" % (
                SQRT(Qr[0]),
                SQRT(Qr[4]),
                SQRT(Qr[8]),
            )
    elif G.soltype == 3:
        if ln > 0.0:
            pos = ecef2pos(rb)
            enu = ecef2enu(pos, bl)
            Qe = covenu(pos, Qr)
        out += " E:%12.3f N:%12.3f U:%12.3f" % (enu[0], enu[1], enu[2])
        if G.solflag & 1:
            out += " (E:%6.3f N:%6.3f U:%6.3f)" % (
                SQRT(Qe[0]),
                SQRT(Qe[4]),
                SQRT(Qe[8]),
            )
    elif G.soltype == 4:
        if ln > 0.0:
            pos = ecef2pos(rb)
            enu = ecef2enu(pos, bl)
            Qe = covenu(pos, Qr)
            pitch = math.asin(enu[2] / ln)
            yaw = math.atan2(enu[0], enu[1])
            if yaw < 0.0:
                yaw += 2.0 * PI
        out += " P:%12.3f Y:%12.3f L:%12.3f" % (pitch * R2D, yaw * R2D, ln)
        if G.solflag & 1:
            out += " (E:%6.3f N:%6.3f U:%6.3f)" % (
                SQRT(Qe[0]),
                SQRT(Qe[4]),
                SQRT(Qe[8]),
            )
    if G.solflag & 2:
        out += " A:%4.1f R:%5.1f N:%2d" % (sol.age, sol.ratio, sol.ns)
    V.vt_printf(vt, out + "\n")


def _vsat(rtk, i):
    if rtk.opt.mode == PMODE_SINGLE:
        return rtk.ssat[i].vs
    return 1 if any(rtk.ssat[i].vsat[f] for f in range(NFREQ)) else 0


def prstatus(vt):
    """
    Print status.

    :param vt_t vt: virtual console
    """
    svrstate = ["stop", "run"]
    type_ = ["rover", "base", "corr"]
    solq = ["-", "fix", "float", "SBAS", "DGPS", "single", "PPP", ""]
    mode = [
        "single",
        "DGPS",
        "kinematic",
        "static",
        "static-start",
        "moving-base",
        "fixed",
        "PPP-kinema",
        "PPP-static",
        "PPP-fixed",
    ]
    freq = ["-", "L1", "L1+L2", "L1+L2+E5b", "L1+L2+E5b+L5", "5", "6", "7"]
    trace(4, "prstatus:\n")
    rt = [0.0, 0.0, 0.0]
    with svr.lock:
        rtk = copy.deepcopy(svr.rtk)
        thread = svr.thread.ident if svr.thread else 0
        cycle = svr.cycle
        state = svr.state
        rtkstat = svr.rtk.sol.stat
        nsat0 = svr.obs[0][0].n
        nsat1 = svr.obs[1][0].n
        raw0 = svr.raw[0]
        rcvcount = raw0.obs.rcvcount if raw0 is not None else 0
        tmcount = raw0.obs.tmcount if raw0 is not None else 0
        cputime = svr.cputime
        prcout = svr.prcout
        nave = svr.nave
        nb = svr.nb
        nmsg = [list(m) for m in svr.nmsg]
        if svr.state:
            runtime = (
                S._tdiff(tickget(), svr.tick)  # pylint: disable=protected-access
                / 1000.0
            )
            rt[0] = math.floor(runtime / 3600.0)
            runtime -= rt[0] * 3600.0
            rt[1] = math.floor(runtime / 60.0)
            rt[2] = runtime - rt[1] * 60.0
        rtcm = [(list(svr.rtcm[i].nmsg2), list(svr.rtcm[i].nmsg3)) for i in range(3)]
        eventime = None
        if raw0 is not None and raw0.obs.data:
            eventime = raw0.obs.data[0].eventime
    tmstr = time2str(eventime, 9) if eventime is not None else ""

    azel = []
    for i in range(MAXSAT):
        if not _vsat(rtk, i):
            continue
        azel += [rtk.ssat[i].azel[0], rtk.ssat[i].azel[1]]
    dop = dops(len(azel) // 2, azel, 0.0)

    w = []
    w.append("\n%s%-28s: %s%s\n" % (ESC_BOLD, "Parameter", "Value", ESC_RESET))
    w.append("%-28s: %s %s\n" % ("rtklib version", VER_RTKLIB, PATCH_LEVEL))
    w.append("%-28s: %x\n" % ("rtk server thread", thread))
    w.append("%-28s: %s\n" % ("rtk server state", svrstate[state]))
    w.append("%-28s: %d\n" % ("processing cycle (ms)", cycle))
    w.append("%-28s: %s\n" % ("positioning mode", mode[rtk.opt.mode]))
    w.append("%-28s: %s\n" % ("frequencies", freq[rtk.opt.nf]))
    w.append(
        "%-28s: %02.0f:%02.0f:%04.1f\n"
        % ("accumulated time to run", rt[0], rt[1], rt[2])
    )
    w.append("%-28s: %d\n" % ("cpu time for a cycle (ms)", cputime))
    w.append("%-28s: %d\n" % ("missing obs data count", prcout))
    w.append("%-28s: %d,%d\n" % ("bytes in input buffer", nb[0], nb[1]))
    for i in range(3):
        s = "# of input data %s" % type_[i]
        m = nmsg[i]
        w.append(
            "%-28s: obs(%d),nav(%d),gnav(%d),ion(%d),sbs(%d),pos(%d),dgps(%d),ssr(%d),err(%d)\n"
            % (s, m[0], m[1], m[6], m[2], m[3], m[4], m[5], m[7], m[9])
        )
    for i in range(3):
        n2, n3 = rtcm[i]
        parts = []
        for j in range(1, 100):
            if n2[j]:
                parts.append("%d(%d)" % (j, n2[j]))
        if n2[0] > 0:
            parts.append("other2(%d)" % n2[0])
        for j in range(1, 300):
            if n3[j]:
                parts.append("%d(%d)" % (j + 1000, n3[j]))
        for j in range(300, 399):
            if n3[j]:
                parts.append("%d(%d)" % (j + 3770, n3[j]))
        if n3[0] > 0:
            parts.append("other3(%d)" % n3[0])
        w.append("%-15s %-9s: %s\n" % ("# of rtcm messages", type_[i], ",".join(parts)))
    w.append("%-28s: %s\n" % ("solution status", solq[rtkstat]))
    tstr = time2str(rtk.sol.time, 9)
    w.append(
        "%-28s: %s\n"
        % ("time of receiver clock rover", tstr if rtk.sol.time.time else "-")
    )
    w.append(
        "%-28s: %.3f,%.3f,%.3f,%.3f\n"
        % (
            "time sys offset (ns)",
            rtk.sol.dtr[1] * 1e9,
            rtk.sol.dtr[2] * 1e9,
            rtk.sol.dtr[3] * 1e9,
            rtk.sol.dtr[4] * 1e9,
        )
    )
    w.append("%-28s: %.3f\n" % ("solution interval (s)", rtk.tt))
    w.append("%-28s: %.3f\n" % ("age of differential (s)", rtk.sol.age))
    w.append("%-28s: %.3f\n" % ("ratio for ar validation", rtk.sol.ratio))
    w.append("%-28s: %d\n" % ("# of satellites rover", nsat0))
    w.append("%-28s: %d\n" % ("# of satellites base", nsat1))
    w.append("%-28s: %d\n" % ("# of valid satellites", rtk.sol.ns))
    w.append(
        "%-28s: %.1f,%.1f,%.1f,%.1f\n"
        % ("GDOP/PDOP/HDOP/VDOP", dop[0], dop[1], dop[2], dop[3])
    )
    w.append("%-28s: %d\n" % ("# of real estimated states", rtk.na))
    w.append("%-28s: %d\n" % ("# of all estimated states", rtk.nx))
    w.append(
        "%-28s: %.3f,%.3f,%.3f\n"
        % ("pos xyz single (m) rover", rtk.sol.rr[0], rtk.sol.rr[1], rtk.sol.rr[2])
    )
    pos = ecef2pos(rtk.sol.rr) if norm(rtk.sol.rr, 3) > 0.0 else [0.0, 0.0, 0.0]
    w.append(
        "%-28s: %.8f,%.8f,%.3f\n"
        % ("pos llh single (deg,m) rover", pos[0] * R2D, pos[1] * R2D, pos[2])
    )
    vel = ecef2enu(pos, rtk.sol.rr[3:6])
    w.append(
        "%-28s: %.3f,%.3f,%.3f\n" % ("vel enu (m/s) rover", vel[0], vel[1], vel[2])
    )
    x, P, xa, Pa = rtk.x, rtk.P, rtk.xa, rtk.Pa
    w.append(
        "%-28s: %.3f,%.3f,%.3f\n"
        % (
            "pos xyz float (m) rover",
            x[0] if len(x) else 0,
            x[1] if len(x) else 0,
            x[2] if len(x) else 0,
        )
    )
    w.append(
        "%-28s: %.3f,%.3f,%.3f\n"
        % (
            "pos xyz float std (m) rover",
            SQRT(P[0]) if len(P) else 0,
            SQRT(P[1 + 1 * rtk.nx]) if len(P) else 0,
            SQRT(P[2 + 2 * rtk.nx]) if len(P) else 0,
        )
    )
    w.append(
        "%-28s: %.3f,%.3f,%.3f\n"
        % (
            "pos xyz fixed (m) rover",
            xa[0] if len(xa) else 0,
            xa[1] if len(xa) else 0,
            xa[2] if len(xa) else 0,
        )
    )
    w.append(
        "%-28s: %.3f,%.3f,%.3f\n"
        % (
            "pos xyz fixed std (m) rover",
            SQRT(Pa[0]) if len(Pa) else 0,
            SQRT(Pa[1 + 1 * rtk.na]) if len(Pa) else 0,
            SQRT(Pa[2 + 2 * rtk.na]) if len(Pa) else 0,
        )
    )
    w.append(
        "%-28s: %.3f,%.3f,%.3f\n"
        % ("pos xyz (m) base", rtk.rb[0], rtk.rb[1], rtk.rb[2])
    )
    pos = ecef2pos(rtk.rb) if norm(rtk.rb, 3) > 0.0 else [0.0, 0.0, 0.0]
    w.append(
        "%-28s: %.8f,%.8f,%.3f\n"
        % ("pos llh (deg,m) base", pos[0] * R2D, pos[1] * R2D, pos[2])
    )
    w.append("%-28s: %d\n" % ("# of average single pos base", nave))
    w.append("%-28s: %s\n" % ("ant type rover", rtk.opt.pcvr[0].type))
    d = rtk.opt.antdel[0]
    w.append("%-28s: %.4f %.4f %.4f\n" % ("ant delta rover", d[0], d[1], d[2]))
    w.append("%-28s: %s\n" % ("ant type base", rtk.opt.pcvr[1].type))
    d = rtk.opt.antdel[1]
    w.append("%-28s: %.4f %.4f %.4f\n" % ("ant delta base", d[0], d[1], d[2]))
    vel = ecef2enu(pos, rtk.rb[3:6])
    w.append("%-28s: %.3f,%.3f,%.3f\n" % ("vel enu (m/s) base", vel[0], vel[1], vel[2]))
    bl1 = bl2 = 0.0
    if rtk.opt.mode > 0 and len(x) and norm(x, 3) > 0.0:
        bl1 = norm([x[i] - rtk.rb[i] for i in range(3)], 3)
    if rtk.opt.mode > 0 and len(xa) and norm(xa, 3) > 0.0:
        bl2 = norm([xa[i] - rtk.rb[i] for i in range(3)], 3)
    w.append("%-28s: %.3f\n" % ("baseline length float (m)", bl1))
    w.append("%-28s: %.3f\n" % ("baseline length fixed (m)", bl2))
    w.append("%-28s: %s\n" % ("last time mark", tmstr if tmcount else "-"))
    w.append("%-28s: %d\n" % ("receiver time mark count", rcvcount))
    w.append("%-28s: %d\n" % ("rtklib time mark count", tmcount))
    V.vt_printf(vt, "".join(w))


def prsatellite(vt, nf):
    """
    Print satellite.

    :param vt_t vt: virtual console
    :param int nf: number of frequencies
    """
    frq = [1, 2, 5, 7, 8, 6]
    trace(4, "prsatellite:\n")
    with svr.lock:
        rtk = copy.deepcopy(svr.rtk)
    if nf <= 0 or nf > NFREQ:
        nf = NFREQ
    w = ["\n%s%3s %2s %5s %4s" % (ESC_BOLD, "SAT", "V", "Az", "El")]
    w += [" L%d" % frq[j] for j in range(nf)]
    w += ["  Fix%d" % frq[j] for j in range(nf)]
    w += ["  P%dRes" % frq[j] for j in range(nf)]
    w += ["   L%dRes" % frq[j] for j in range(nf)]
    w += ["  Sl%d" % frq[j] for j in range(nf)]
    w += ["  Lock%d" % frq[j] for j in range(nf)]
    w += [" Rj%d" % frq[j] for j in range(nf)]
    w.append("%s\n" % ESC_RESET)
    for i in range(MAXSAT):
        ss = rtk.ssat[i]
        if ss.azel[1] <= 0.0:
            continue
        w.append("%3s %2s" % (satno2id(i + 1), "OK" if _vsat(rtk, i) else "-"))
        az = ss.azel[0] * R2D
        if az < 0.0:
            az += 360.0
        w.append(" %5.1f %4.1f" % (az, ss.azel[1] * R2D))
        for j in range(nf):
            w.append(" %2s" % ("OK" if ss.vsat[j] else "-"))
        for j in range(nf):
            fix = ss.fix[j]
            w.append(
                " %5s"
                % (
                    "FLOAT"
                    if fix == 1
                    else "FIX" if fix == 2 else "HOLD" if fix == 3 else "-"
                )
            )
        for j in range(nf):
            w.append("%7.3f" % ss.resp[j])
        for j in range(nf):
            w.append("%8.4f" % ss.resc[j])
        for j in range(nf):
            w.append(" %4d" % ss.slipc[j])
        for j in range(nf):
            w.append(" %6d" % ss.lock[j])
        for j in range(nf):
            w.append(" %3d" % ss.rejc[j])
        w.append("\n")
    V.vt_printf(vt, "".join(w))


def probserv(vt, nf):
    """
    Print observation data.

    :param vt_t vt: virtual console
    :param int nf: number of frequencies
    """
    frq = [1, 2, 5, 7, 8, 6, 9]
    trace(4, "probserv:\n")
    obs = []
    with svr.lock:
        for r in range(2):
            o = svr.obs[r][0]
            for i in range(o.n):
                if len(obs) >= 2 * 96 * 2:
                    break
                obs.append(o.data[i].copy())
    if nf <= 0 or nf > NFREQ:
        nf = NFREQ
    w = ["\n%s%-22s %3s %s" % (ESC_BOLD, "      TIME(GPST)", "SAT", "R")]
    w += ["        P%d(m)" % frq[i] for i in range(nf)]
    w += ["       L%d(cyc)" % frq[i] for i in range(nf)]
    w += ["  D%d(Hz)" % frq[i] for i in range(nf)]
    w += [" S%d" % frq[i] for i in range(nf)]
    w.append(" LLI%s\n" % ESC_RESET)
    for o in obs:
        w.append("%s %3s %d" % (time2str(o.time, 2), satno2id(o.sat), o.rcv))
        w += ["%13.3f" % o.P[j] for j in range(nf)]
        w += ["%14.3f" % o.L[j] for j in range(nf)]
        w += ["%8.1f" % o.D[j] for j in range(nf)]
        w += ["%3.0f" % o.SNR[j] for j in range(nf)]
        w += ["%2d" % o.LLI[j] for j in range(nf)]
        w.append("\n")
    V.vt_printf(vt, "".join(w))


def prnavidata(vt, prev, set_):
    """
    Print navigation data.

    :param vt_t vt: virtual console
    :param int prev: show the previous ephemeris (0: no, 1: yes)
    :param int set_: ephemeris set
    """
    trace(4, "prnavidata:\n")
    with svr.lock:
        time = svr.rtk.sol.time
        if 0 <= set_ <= 1 and 0 <= prev <= 1:
            eph = [
                svr.nav.eph[i + (prev * 2 + set_) * MAXSAT].copy()
                for i in range(MAXSAT)
            ]
        else:
            eph = None
        if set_ == 0 and 0 <= prev <= 1:
            geph = [
                svr.nav.geph[i + (prev * 1 + set_) * MAXPRNGLO].copy()
                for i in range(MAXPRNGLO)
            ]
        else:
            geph = None
        ion = list(svr.nav.ion_gps[0:8])
        utc = list(svr.nav.utc_gps[0:8])
    w = [
        "\n%s%3s %3s %3s %3s %3s %3s %3s %19s %19s %19s %3s %3s%s\n"
        % (
            ESC_BOLD,
            "SAT",
            "S",
            "IOD",
            "IOC",
            "FRQ",
            "A/A",
            "SVH",
            "Toe",
            "Toc",
            "Ttr/Tof",
            "L2C",
            "L2P",
            ESC_RESET,
        )
    ]
    if eph is not None:
        for i in range(MAXSAT):
            sys_, _ = satsys(i + 1)
            e = eph[i]
            if (
                sys_ & (SYS_GPS | SYS_GAL | SYS_QZS | SYS_CMP) & prcopt.navsys
            ) == 0 or e.sat != i + 1:
                continue
            valid = (
                e.toe.time != 0
                and abs(timediff(time, e.toe)) <= MAXDTOE
                and ((e.svh & 0xFE) == 0 if sys_ == SYS_QZS else e.svh == 0)
            )
            s1 = time2str(e.toe, 0) if e.toe.time != 0 else "-"
            s2 = time2str(e.toc, 0) if e.toc.time != 0 else "-"
            s3 = time2str(e.ttr, 0) if e.ttr.time != 0 else "-"
            w.append(
                "%3s %3s %3d %3d %3d %3d %03X %19s %19s %19s %3d %3d\n"
                % (
                    satno2id(i + 1),
                    "OK" if valid else "-",
                    e.iode,
                    e.iodc,
                    0,
                    e.sva,
                    e.svh,
                    s1,
                    s2,
                    s3,
                    e.code,
                    e.flag,
                )
            )
    if geph is not None:
        for i in range(MAXSAT):
            sys_, prn = satsys(i + 1)
            if (sys_ & SYS_GLO & prcopt.navsys) == 0 or geph[prn - 1].sat != i + 1:
                continue
            g = geph[prn - 1]
            valid = (
                g.toe.time != 0
                and abs(timediff(time, g.toe)) <= MAXDTOE_GLO
                and (g.svh & 9) == 0
                and (g.svh & 6) != 4
            )
            s1 = time2str(g.toe, 0) if g.toe.time != 0 else "-"
            s2 = time2str(g.tof, 0) if g.tof.time != 0 else "-"
            w.append(
                "%3s %3s %3d %3d %3d %3d  %02X %19s %19s %19s %3d %3d\n"
                % (
                    satno2id(i + 1),
                    "OK" if valid else "-",
                    g.iode,
                    0,
                    g.frq,
                    g.age,
                    g.svh,
                    s1,
                    "-",
                    s2,
                    0,
                    0,
                )
            )
    w.append("ION: %9.2E %9.2E %9.2E %9.2E %9.2E %9.2E %9.2E %9.2E\n" % tuple(ion))
    w.append(
        "UTC: %9.2E %9.2E %9.2E %9.2E  LEAPS: %.0f\n"
        % (utc[0], utc[1], utc[2], utc[3], utc[4])
    )
    V.vt_printf(vt, "".join(w))


def prerror(vt):
    """
    Print error/warning messages.

    :param vt_t vt: virtual console
    """
    trace(4, "prerror:\n")
    with svr.lock:
        if svr.rtk.neb > 0:
            V.vt_puts(vt, svr.rtk.errbuf[: svr.rtk.neb])
            svr.rtk.neb = 0
            svr.rtk.errbuf = ""


def prstream(vt):
    """
    Print stream.

    :param vt_t vt: virtual console
    """
    ch = [
        "input rover",
        "input base",
        "input corr",
        "output sol1",
        "output sol2",
        "log rover",
        "log base",
        "log corr",
        "monitor",
    ]
    type_ = [
        "-",
        "serial",
        "file",
        "tcpsvr",
        "tcpcli",
        "ntrips",
        "ntripc",
        "ftp",
        "http",
        "ntripcas",
        "udpsvr",
        "udpcli",
        "membuf",
    ]
    fmt = [
        "rtcm2",
        "rtcm3",
        "oem4",
        "",
        "ubx",
        "swift",
        "hemis",
        "skytreq",
        "javad",
        "nvs",
        "binex",
        "rt17",
        "sbf",
        "",
        "unicore",
        "sp3",
        "",
    ]
    sol = ["llh", "xyz", "enu", "nmea", "stat", "-"]
    trace(4, "prstream:\n")
    with svr.lock:
        streams = list(svr.stream[0:8]) + [moni]
        format_ = list(svr.format[0:3]) + [
            svr.solopt[0].posf,
            svr.solopt[1].posf,
            0,
            0,
            0,
            SOLF_LLH,
        ]
        rows = []
        for i in range(9):
            st = streams[i]
            m = []
            S.strstat(st, m)
            rows.append((st.type, st.state, *S.strsum(st), st.path, m[0] if m else ""))
    w = [
        "\n%s%-12s %-8s %-5s %s %10s %7s %10s %7s %-24s %s%s\n"
        % (
            ESC_BOLD,
            "Stream",
            "Type",
            "Fmt",
            "S",
            "In-byte",
            "In-bps",
            "Out-byte",
            "Out-bps",
            "Path",
            "Message",
            ESC_RESET,
        )
    ]
    for i in range(9):
        t, state, inb, inr, outb, outr, path, msg = rows[i]
        f = (
            fmt[format_[i]]
            if i < 3
            else (sol[format_[i]] if (i < 5 or i == 8) else "-")
        )
        w.append(
            "%-12s %-8s %-5s %s %10d %7d %10d %7d %-24.24s %s\n"
            % (
                ch[i],
                type_[t],
                f,
                "E" if state < 0 else ("C" if state else "-"),
                inb,
                inr,
                outb,
                outr,
                path,
                msg,
            )
        )
    V.vt_printf(vt, "".join(w))


def prssr(vt, ri, cbias, pbias):
    """
    Print SSR correction.

    :param vt_t vt: virtual console
    :param int ri: output update intervals (0: off, 1: on)
    :param int cbias: output code biases (0: off, 1: on)
    :param int pbias: output phase biases (0: off, 1: on)
    """
    with svr.lock:
        time = svr.rtk.sol.time
        src = svr.nav.ssr if (ri <= 0 or ri > 3) else svr.rtcm[ri - 1].ssr
        ssr = [copy.deepcopy(s) for s in src[:MAXSAT]]
    w = [
        "\n%s%3s %3s %3s %3s %3s %19s %6s %6s %6s %6s %6s %6s %8s %6s %6s %6s%s%s%s\n"
        % (
            ESC_BOLD,
            "SAT",
            "S",
            "UDI",
            "IOD",
            "URA",
            "T0",
            "D0-A",
            "D0-C",
            "D0-R",
            "D1-A",
            "D1-C",
            "D1-R",
            "C0",
            "C1",
            "C2",
            "C-HR",
            "  CBIAS" if cbias else "",
            "  PBIAS" if pbias else "",
            ESC_RESET,
        )
    ]
    for i in range(MAXSAT):
        s = ssr[i]
        if not s.t0[0].time:
            continue
        sys_, _ = satsys(i + 1)
        if (sys_ & prcopt.navsys) == 0:
            continue
        valid = abs(timediff(time, s.t0[0])) <= 1800.0
        w.append(
            "%3s %3s %3.0f %3d %3d %19s "
            "%6.3f %6.3f %6.3f %6.3f %6.3f %6.3f %8.3f %6.3f %6.4f %6.3f "
            % (
                satno2id(i + 1),
                "OK" if valid else "-",
                s.udi[0],
                s.iode,
                s.ura,
                time2str(s.t0[0], 0),
                s.deph[0],
                s.deph[1],
                s.deph[2],
                s.ddeph[0] * 1e3,
                s.ddeph[1] * 1e3,
                s.ddeph[2] * 1e3,
                s.dclk[0],
                s.dclk[1] * 1e3,
                s.dclk[2] * 1e3,
                s.hrclk,
            )
        )
        if cbias:
            for k in range(1, MAXCODE):
                if s.cbias[k - 1] == 0.0:
                    continue
                w.append(" %s: %7.3f" % (code2obs(k), s.cbias[k - 1]))
            if pbias:
                w.append(" /")
        if pbias:
            for k in range(1, MAXCODE):
                if s.pbias[k - 1] == 0.0:
                    continue
                w.append(" %s: %6.3f" % (code2obs(k), s.pbias[k - 1]))
        w.append("\n")
    V.vt_puts(vt, "".join(w))


def _cycle(arg):
    return int(_atof(arg) * 1000.0)


def _sscanf_dash_int(s):
    """sscanf(s,"-%d",&v) -> v or None"""
    if len(s) < 2 or s[0] != "-":
        return None
    t = s[1:]
    j = 0
    if j < len(t) and t[j] in "+-":
        j += 1
    k = j
    while k < len(t) and t[k].isdigit():
        k += 1
    return int(t[:k]) if k > j else None


def cmd_start(args, narg, vt):  # pylint: disable=unused-argument
    """
    Start command.

    :param list args: positional arguments
    :param int narg: number of command arguments
    :param vt_t vt: virtual console
    """
    trace(3, "cmd_start:\n")
    if not startsvr(vt):
        return
    V.vt_printf(vt, "rtk server start\n")


def cmd_stop(args, narg, vt):  # pylint: disable=unused-argument
    """
    Stop command.

    :param list args: positional arguments
    :param int narg: number of command arguments
    :param vt_t vt: virtual console
    """
    trace(3, "cmd_stop:\n")
    stopsvr(vt)
    V.vt_printf(vt, "rtk server stop\n")


def cmd_restart(args, narg, vt):  # pylint: disable=unused-argument
    """
    Restart command.

    :param list args: positional arguments
    :param int narg: number of command arguments
    :param vt_t vt: virtual console
    """
    trace(3, "cmd_restart:\n")
    stopsvr(vt)
    if not startsvr(vt):
        return
    V.vt_printf(vt, "rtk server restart\n")


def cmd_solution(args, narg, vt):
    """
    Solution command.

    :param list args: positional arguments
    :param int narg: number of command arguments
    :param vt_t vt: virtual console
    """
    trace(3, "cmd_solution:\n")
    cycle = _cycle(args[1]) if narg > 1 else 0
    if cycle > 0:
        with svr.lock:
            svr.nsol = 0
            svr.solbuf = []
    while not V.vt_chkbrk(vt):
        with svr.lock:
            sols = svr.solbuf[: svr.nsol]
            rb = list(svr.rtk.rb)
            svr.nsol = 0
            svr.solbuf = []
        for s in sols:
            prsolution(vt, s, rb)
        if cycle > 0:
            sleepms(cycle)
        else:
            return


def _cyclic(vt, cycle, fn, *a):
    while not V.vt_chkbrk(vt):
        if cycle > 0:
            V.vt_printf(vt, ESC_CLEAR)
        fn(vt, *a)
        if cycle > 0:
            sleepms(cycle)
        else:
            return
    V.vt_printf(vt, "\n")


def cmd_status(args, narg, vt):
    """
    Status command.

    :param list args: positional arguments
    :param int narg: number of command arguments
    :param vt_t vt: virtual console
    """
    trace(3, "cmd_status:\n")
    _cyclic(vt, _cycle(args[1]) if narg > 1 else 0, prstatus)


def _nf_cycle(args, narg):
    nf, cycle = 2, 0
    for i in range(1, narg):
        v = _sscanf_dash_int(args[i])
        if v is None:
            cycle = _cycle(args[i])
        else:
            nf = v
    return nf, cycle


def cmd_satellite(args, narg, vt):
    """
    Satellite command.

    :param list args: positional arguments
    :param int narg: number of command arguments
    :param vt_t vt: virtual console
    """
    trace(3, "cmd_satellite:\n")
    nf, cycle = _nf_cycle(args, narg)
    _cyclic(vt, cycle, prsatellite, nf)


def cmd_observ(args, narg, vt):
    """
    Observ command.

    :param list args: positional arguments
    :param int narg: number of command arguments
    :param vt_t vt: virtual console
    """
    trace(3, "cmd_observ:\n")
    nf, cycle = _nf_cycle(args, narg)
    _cyclic(vt, cycle, probserv, nf)


def cmd_navidata(args, narg, vt):
    """
    Navidata command.

    :param list args: positional arguments
    :param int narg: number of command arguments
    :param vt_t vt: virtual console
    """
    trace(3, "cmd_navidata:\n")
    cycle = prev = set_ = 0
    for i in range(1, narg):
        if args[i] == "-p":
            prev = 1
            continue
        v = _sscanf_dash_int(args[i])
        if v is not None:
            set_ = v
            continue
        cycle = _cycle(args[i])
    _cyclic(vt, cycle, prnavidata, prev, set_)


def cmd_error(args, narg, vt):  # pylint: disable=unused-argument
    """
    Error command.

    :param list args: positional arguments
    :param int narg: number of command arguments
    :param vt_t vt: virtual console
    """
    trace(3, "cmd_error:\n")
    with svr.lock:
        svr.rtk.neb = 0
        svr.rtk.errbuf = ""
    while not V.vt_chkbrk(vt):
        prerror(vt)
        sleepms(100)
    V.vt_printf(vt, "\n")


def cmd_stream(args, narg, vt):
    """
    Stream command.

    :param list args: positional arguments
    :param int narg: number of command arguments
    :param vt_t vt: virtual console
    """
    trace(3, "cmd_stream:\n")
    _cyclic(vt, _cycle(args[1]) if narg > 1 else 0, prstream)


def cmd_ssr(args, narg, vt):
    """
    SSR command.

    :param list args: positional arguments
    :param int narg: number of command arguments
    :param vt_t vt: virtual console
    """
    trace(3, "cmd_ssr:\n")
    cycle = ri = cbias = pbias = 0
    for i in range(1, narg):
        v = _sscanf_dash_int(args[i])
        if v is not None:
            ri = v
            continue
        if args[i] == "-c":
            cbias = 1
            continue
        if args[i] == "-p":
            pbias = 1
            continue
        cycle = _cycle(args[i])
    _cyclic(vt, cycle, prssr, ri, cbias, pbias)


def _optline(o, flag):
    p = "%-18s =" % o.name
    p += O.opt2str(o)
    if o.comment:
        n = 30 - len(p)
        if n > 0:
            p += " " * n
        p += " # (%s)" % o.comment
    return "%s%s\n" % ("*" if flag else " ", p)


def cmd_option(args, narg, vt):
    """
    Option command.

    :param list args: positional arguments
    :param int narg: number of command arguments
    :param vt_t vt: virtual console
    """
    trace(3, "cmd_option:\n")
    w = []
    for i, o in enumerate(rcvopts):
        if narg >= 2 and args[1] not in o.name:
            continue
        w.append(_optline(o, modflgr[i]))
    for i, o in enumerate(O.sysopts):
        if narg >= 2 and args[1] not in o.name:
            continue
        w.append(_optline(o, modflgs[i]))
    V.vt_printf(vt, "".join(w))


def _getsysopts():
    O.getsysopts(prcopt, solopt[0], filopt)
    solopt[1] = solopt[0].copy()


def cmd_set(args, narg, vt):
    """
    Set command.

    :param list args: positional arguments
    :param int narg: number of command arguments
    :param vt_t vt: virtual console
    """
    trace(3, "cmd_set:\n")
    if narg < 2:
        V.vt_printf(vt, "specify option type\n")
        return
    opt = O.searchopt(args[1], rcvopts)
    if opt is not None:
        modf = (modflgr, rcvopts.index(opt))
    else:
        opt = O.searchopt(args[1], O.sysopts)
        if opt is not None:
            modf = (modflgs, O.sysopts.index(opt))
        else:
            V.vt_printf(vt, "no option type: %s\n" % args[1])
            return
    if narg < 3:
        V.vt_printf(vt, opt.name)
        if opt.comment:
            V.vt_printf(vt, " (%s)" % opt.comment)
        V.vt_printf(vt, ": ")
        st, buff = V.vt_gets(vt, MAXSTR)
        if not st or vt.brk:
            return
    else:
        buff = args[2]
    buff = chop(buff)
    if not O.str2opt(opt, buff):
        V.vt_printf(vt, "invalid option value: %s %s\n" % (opt.name, buff))
        return
    _getsysopts()
    V.vt_printf(vt, "option %s changed." % opt.name)
    if not opt.name.startswith("console"):
        modf[0][modf[1]] = 1
        V.vt_printf(vt, " restart to enable it")
    V.vt_printf(vt, "\n")


_mark = {"n": 1, "name": "%r"}


def cmd_mark(args, narg, vt):
    """
    Mark command.

    :param list args: positional arguments
    :param int narg: number of command arguments
    :param vt_t vt: virtual console
    """
    trace(3, "cmd_mark:\n")
    comment = ""
    if narg > 1:
        _mark["name"] = args[1][:127]
    if narg > 2:
        comment = args[2][:255]
    nstr = "%03d" % _mark["n"]
    _mark["n"] += 1
    _, rep = reppath(_mark["name"], utc2gpst(timeget()), nstr, "")
    R.rtksvrmark(svr, rep, comment)
    V.vt_printf(vt, "%-28s: %s %s\n" % ("mark", rep, comment))


def cmd_mode(args, narg, vt):
    """
    Mode command.

    :param list args: positional arguments
    :param int narg: number of command arguments
    :param vt_t vt: virtual console
    """
    mode = [
        "single",
        "DGPS",
        "kinematic",
        "static",
        "static-start",
        "moving-base",
        "fixed",
        "PPP-kinematic",
        "PPP-static",
        "PPP-fixed",
    ]
    trace(3, "cmd_mode:\n")
    if narg < 2:
        V.vt_printf(vt, "%-28s: %s\n" % ("positioning mode", mode[svr.rtk.opt.mode]))
        return
    with svr.lock:
        pmode = svr.rtk.opt.mode
    rel = (PMODE_KINEMA, PMODE_STATIC, PMODE_STATIC_START, PMODE_FIXED)
    ppp = (PMODE_PPP_KINEMA, PMODE_PPP_STATIC, PMODE_PPP_FIXED)
    a = args[1][0]
    if a in "Gg":
        if pmode in rel:
            pmode = PMODE_KINEMA
        elif pmode in ppp:
            pmode = PMODE_PPP_KINEMA
    elif a in "Ss":
        if pmode in rel:
            pmode = PMODE_STATIC
        elif pmode in ppp:
            pmode = PMODE_PPP_KINEMA
    elif a in "Ff":
        if pmode in rel:
            pmode = PMODE_FIXED
        elif pmode in ppp:
            pmode = PMODE_PPP_FIXED
    else:
        t = args[1].strip()
        j = 1 if t[:1] in "+-" else 0
        k = j
        while k < len(t) and t[k].isdigit():
            k += 1
        if k == j:
            V.vt_printf(vt, "invalid processing mode: %s\n" % args[1])
            return
        pmode = int(t[:k])
    if pmode < PMODE_SINGLE or pmode > PMODE_PPP_FIXED:
        V.vt_printf(vt, "unexpected processing mode: %d\n" % pmode)
        return
    with svr.lock:
        svr.rtk.opt.mode = pmode
    V.vt_printf(vt, "%-28s: %s\n" % ("positioning mode", mode[pmode]))


def cmd_load(args, narg, vt):
    """
    Load command.

    :param list args: positional arguments
    :param int narg: number of command arguments
    :param vt_t vt: virtual console
    """
    trace(3, "cmd_load:\n")
    file = args[1] if narg >= 2 else "%s/%s" % (OPTSDIR, OPTSFILE)
    O.resetsysopts()
    if not O.loadopts(file, O.sysopts):
        V.vt_printf(vt, "no options file: %s\n" % file)
        return
    _getsysopts()
    if not O.loadopts(file, rcvopts):
        V.vt_printf(vt, "no options file: %s\n" % file)
        return
    V.vt_printf(vt, "options loaded from %s. restart to enable them\n" % file)


def cmd_save(args, narg, vt):
    """
    Save command.

    :param list args: positional arguments
    :param int narg: number of command arguments
    :param vt_t vt: virtual console
    """
    trace(3, "cmd_save:\n")
    file = args[1] if narg >= 2 else "%s/%s" % (OPTSDIR, OPTSFILE)
    if not confwrite(vt, file):
        return
    s = time2str(utc2gpst(timeget()), 0)
    comment = "%s options (%s, v.%s %s)" % (PRGNAME, s, VER_RTKLIB, PATCH_LEVEL)
    O.setsysopts(prcopt, solopt[0], filopt)
    if not O.saveopts(file, "w", comment, rcvopts) or not O.saveopts(
        file, "a", None, O.sysopts
    ):
        V.vt_printf(vt, "options save error: %s\n" % file)
        return
    V.vt_printf(vt, "options saved to %s\n" % file)


def cmd_log(args, narg, vt):
    """
    Log command.

    :param list args: positional arguments
    :param int narg: number of command arguments
    :param vt_t vt: virtual console
    """
    trace(3, "cmd_log:\n")
    if narg < 2:
        V.vt_printf(vt, "specify log file\n")
        return
    if args[1] == "off":
        V.vt_closelog(vt)
        V.vt_printf(vt, "log off\n")
        return
    if not confwrite(vt, args[1]):
        return
    if not V.vt_openlog(vt, args[1]):
        V.vt_printf(vt, "log open error: %s\n" % args[1])
        return
    V.vt_printf(vt, "log on: %s\n" % args[1])


def cmd_help(args, narg, vt):
    """
    Help command.

    :param list args: positional arguments
    :param int narg: number of command arguments
    :param vt_t vt: virtual console
    """
    if narg < 2:
        V.vt_printf(vt, "%s (ver.%s %s)\n" % (PRGNAME, VER_RTKLIB, PATCH_LEVEL))
        V.vt_printf(vt, "".join(s + "\n" for s in HELPTXT))
    elif "path".startswith(args[1]):
        V.vt_printf(vt, "".join(s + "\n" for s in PATHOPTS))
    else:
        V.vt_printf(vt, "unknown help: %s\n" % args[1])


CMDS = [
    "start",
    "stop",
    "restart",
    "solution",
    "status",
    "satellite",
    "observ",
    "navidata",
    "stream",
    "ssr",
    "error",
    "option",
    "set",
    "mark",
    "mode",
    "load",
    "save",
    "log",
    "help",
    "?",
    "exit",
    "shutdown",
]
FUNCS = [
    cmd_start,
    cmd_stop,
    cmd_restart,
    cmd_solution,
    cmd_status,
    cmd_satellite,
    cmd_observ,
    cmd_navidata,
    cmd_stream,
    cmd_ssr,
    cmd_error,
    cmd_option,
    cmd_set,
    cmd_mark,
    cmd_mode,
    cmd_load,
    cmd_save,
    cmd_log,
    cmd_help,
    cmd_help,
]


def con_thread(con):
    """
    Console thread.

    :param con: console
    """
    trace(3, "console_thread:\n")
    V.vt_printf(
        con.vt,
        "\n%s** %s ver.%s %s console (h:help) **%s\n"
        % (ESC_BOLD, PRGNAME, VER_RTKLIB, PATCH_LEVEL, ESC_RESET),
    )
    if not login(con.vt):
        V.vt_close(con.vt)
        con.state = 0
        return
    if G.start & 1:
        cmd_start(None, 0, con.vt)
        G.start = 0
    while con.state:
        if not V.vt_puts(con.vt, CMDPROMPT):
            con.state = 0
            break
        st, buff = V.vt_gets(con.vt, MAXCMD)
        if not st:
            break
        args = buff.replace("\t", " ").replace("\n", " ").split()[:MAXARG]
        narg = len(args)
        if narg == 0:
            continue
        j = -1
        for i, c in enumerate(CMDS):
            if c.startswith(args[0]):
                j = i
        try:
            if 0 <= j <= 19:
                FUNCS[j](args, narg, con.vt)
            elif j == 20:
                if con.vt.type:
                    con.state = 0
            elif j == 21:
                if args[0] == "shutdown":
                    V.vt_printf(con.vt, "rtk server shutdown ...\n")
                    sleepms(1000)
                    G.intflg = 1
                    con.state = 0
            else:
                V.vt_printf(con.vt, "unknown command: %s.\n" % args[0])
        except Exception as e:  # pylint: disable=broad-except
            V.vt_printf(con.vt, "command error: %s\n" % e)
    V.vt_close(con.vt)
    con.state = 0


def con_open(sock, dev):
    """
    Open console.

    :param socket sock: socket
    :param str dev: device ("": default)
    :return: console, or None on error
    :rtype: con_t or None
    """
    trace(3, "con_open: sock=%s dev=%s\n" % (sock, dev))
    con = con_t()
    con.vt = V.vt_open(sock, dev)
    if con.vt is None:
        return None
    con.state = 1
    con.thread = threading.Thread(target=con_thread, args=(con,), daemon=True)
    con.thread.start()
    return con


def con_close(con):
    """
    Close console.

    :param con_t con: console
    """
    trace(3, "con_close:\n")
    if not con:
        return
    con.state = 0
    if con.thread is not None and con.thread is not threading.current_thread():
        con.thread.join(2.0)


def open_sock(port):
    """
    Open socket for remote console.

    :param int port: port number
    :return: listening socket, or None on error
    :rtype: socket or None
    """
    trace(3, "open_sock: port=%d\n" % port)
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    except OSError as e:
        sys.stderr.write("socket error (%s)\n" % e)
        return None
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind(("", port))
    except OSError as e:
        sys.stderr.write("bind error (%s)\n" % e.errno)
        sock.close()
        return None
    sock.listen(5)
    sock.setblocking(False)
    return sock


def accept_sock(ssock, con):
    """
    Accept remote console connection.

    :param socket ssock: listening socket
    :param con_t con: consoles
    """
    if ssock is None:
        return
    trace(4, "accept_sock:\n")
    for i in range(1, MAXCON):
        if not con[i] or con[i].state:
            continue
        con_close(con[i])
        con[i] = None
    try:
        sock, addr = ssock.accept()
    except (BlockingIOError, OSError):
        return
    sock.setblocking(True)
    for i in range(1, MAXCON):
        if con[i]:
            continue
        con[i] = con_open(sock, "")
        trace(3, "remote console connected: addr=%s\n" % addr[0])
        return
    sock.close()
    trace(2, "remote console connection refused. addr=%s\n" % addr[0])


def main(argv=None):
    """
    Main entry point of the command line tool.

    :param argv: command line arguments (None: sys.argv)
    :type argv: list or None
    :return: exit status (0: ok)
    :rtype: int
    """
    if argv is None:
        argv = sys.argv[1:]
    argv = [PRGNAME] + list(argv)
    con = [None] * MAXCON
    port = 0
    outstat = 0
    outstatp = 0
    tlevel = 0
    dev = ""
    file = ""
    i = 1
    argc = len(argv)
    while i < argc:
        a = argv[i]
        if a == "-s":
            G.start |= 1
        elif a == "-nc":
            G.start |= 2
        elif a == "-p" and i + 1 < argc:
            i += 1
            port = _atoi(argv[i])
        elif a == "-m" and i + 1 < argc:
            i += 1
            G.moniport = _atoi(argv[i])
        elif a == "-d" and i + 1 < argc:
            i += 1
            dev = argv[i]
        elif a == "-o" and i + 1 < argc:
            i += 1
            file = argv[i]
        elif a == "-w" and i + 1 < argc:
            i += 1
            G.conpwd = argv[i]
        elif a == "-r" and i + 1 < argc:
            i += 1
            outstat = _atoi(argv[i])
            outstatp = 1
        elif a == "-t" and i + 1 < argc:
            i += 1
            tlevel = _atoi(argv[i])
        elif a == "-sta" and i + 1 < argc:
            i += 1
            G.sta_name = argv[i]
        elif a in ("--daemon", "--deamon"):
            sys.stderr.write("--daemon is not supported by the Python port; use -nc\n")
            return 1
        elif a == "--version":
            sys.stderr.write("rtkrcv RTKLIB %s %s\n" % (VER_RTKLIB, PATCH_LEVEL))
            return 0
        else:
            printusage()
        i += 1
    if port and G.conpwd is None:
        sys.stderr.write("-p needs a console password: add -w pwd\n")
        return 1
    if tlevel > 0:
        _, tf = reppath(TRACEFILE, utc2gpst(timeget()), "", "")
        traceopen(tf)
        tracelevel(tlevel)
    R.rtksvrinit(svr)
    S.strinit(moni)

    if not file:
        file = "%s/%s" % (OPTSDIR, OPTSFILE)
    O.resetsysopts()
    if not O.loadopts(file, rcvopts) or not O.loadopts(file, O.sysopts):
        sys.stderr.write("no options file: %s. defaults used\n" % file)
    _getsysopts()

    if not readnav(NAVIFILE, svr.nav):
        sys.stderr.write("no navigation data: %s\n" % NAVIFILE)
    if not outstatp:
        outstat = solopt[0].sstat
    if outstat > 0:
        rtkopenstat(filopt.solstat if filopt.solstat else STATFILE, outstat)
    if G.moniport > 0 and not openmoni(G.moniport):
        sys.stderr.write("monitor port open error: %d\n" % G.moniport)
    sock = None
    if port:
        sock = open_sock(port)
        if sock is None:
            sys.stderr.write("console open error port=%d\n" % port)
            if G.moniport > 0:
                closemoni()
            if outstat > 0:
                rtkclosestat()
            traceclose()
            return 1
    if G.start & 2:
        startsvr(None)
    else:
        con[0] = con_open(0, dev)
        if con[0] is None:
            sys.stderr.write("console open error dev=%s\n" % dev)
            if G.moniport > 0:
                closemoni()
            if outstat > 0:
                rtkclosestat()
            traceclose()
            return 1
    local = con[0] is not None and con[0].vt.kind == "win"

    def _sigint(sig, frame):
        if local:
            V.sigbrk[0] = 1  # Windows console: ctrl-C is a break, as on a raw tty
        else:
            sigshut(sig, frame)

    signal.signal(signal.SIGINT, _sigint)
    signal.signal(signal.SIGTERM, sigshut)
    for name in ("SIGUSR2",):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), sigshut)
    for name in ("SIGHUP", "SIGPIPE"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), signal.SIG_IGN)

    try:
        while not G.intflg:
            accept_sock(sock, con)
            sleepms(100)
    except KeyboardInterrupt:
        pass
    stopsvr(None)
    for c in con:
        con_close(c)
    if sock is not None:
        sock.close()
    if G.moniport > 0:
        closemoni()
    if outstat > 0:
        rtkclosestat()
    if not savenav(NAVIFILE, svr.nav):
        sys.stderr.write("navigation data save error: %s\n" % NAVIFILE)
    traceclose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
