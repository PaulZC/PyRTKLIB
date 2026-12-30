"""
stream.py : stream input/output functions

Python port of RTKLIB src/stream.c (rtklibexplorer 2.5.1).
Copyright (C) 2008-2020 by T.TAKASU, All rights reserved. (BSD-2-Clause)
See LICENSE.md.

Stream types and path formats are those of the C library::

    STR_SERIAL   port[:brate[:bsize[:parity[:stopb[:fctr]]]]][#tcpport]
                 (needs the optional pyserial package)
    STR_FILE     path[::T][::+start][::xspeed][::S=swap][::P={4|8}]
    STR_TCPSVR   :port
    STR_TCPCLI   addr:port
    STR_NTRIPSVR [:passwd@]addr[:port]/mntpnt[:str]
    STR_NTRIPCLI [user[:passwd]@]addr[:port]/mntpnt
    STR_NTRIPCAS [user[:passwd]@][:port]/mntpnt[:srctbl]
    STR_UDPSVR   :port
    STR_UDPCLI   addr:port
    STR_MEMBUF   [size]
    STR_FTP/HTTP [user[:passwd]@]addr/path[::T=poff,tint,toff,tretry]

Sockets are non-blocking and polled exactly as in C (select() with zero
timeout), so stream servers and rtksvr can call strread()/strwrite() from
their own cycle threads. The ftp/http stream downloads with urllib instead
of calling wget.
"""

import base64
import errno
import math
import os
import select
import socket
import struct
import sys
import threading
import time as _time

from pyrtklib.rtklib.rtklib_h import (
    MAXSTRMSG,
    PATCH_LEVEL,
    STR_FILE,
    STR_FTP,
    STR_HTTP,
    STR_MEMBUF,
    STR_MODE_R,
    STR_MODE_W,
    STR_NTRIPCAS,
    STR_NTRIPCLI,
    STR_NTRIPSVR,
    STR_SERIAL,
    STR_TCPCLI,
    STR_TCPSVR,
    STR_UDPCLI,
    STR_UDPSVR,
    VER_RTKLIB,
    gtime_t,
)
from pyrtklib.rtklib.rtkcmn import (
    createdir,
    gpst2time,
    gpst2utc,
    reppath,
    rtk_uncompress,
    tickget,
    time2gpst,
    time2str,
    timeadd,
    timediff,
    timeget,
    timereset,
    timeset,
    trace,
    tracet,
    utc2gpst,
)

TINTACT = 200
SERIBUFFSIZE = 4096
TIMETAGH_LEN = 64
MAXCLI = 32
MAXSTATMSG = 32
DEFAULT_MEMBUF_SIZE = 4096

NTRIP_AGENT = "RTKLIB/" + VER_RTKLIB + "_" + PATCH_LEVEL
NTRIP_CLI_PORT = 2101
NTRIP_SVR_PORT = 80
NTRIP_MAXRSP = 32768
NTRIP_MAXSTR = 256
NTRIP_TOREQ = 10000  # ntrip caster client request timeout (ms)
NTRIP_RSP_OK_CLI = b"ICY 200 OK\r\n"
NTRIP_RSP_OK_SVR = b"OK\r\n"
NTRIP_RSP_SRCTBL = b"SOURCETABLE 200 OK\r\n"
NTRIP_RSP_TBLEND = "ENDSOURCETABLE"
NTRIP_RSP_HTTP = b"HTTP/"
NTRIP_RSP_ERROR = b"ERROR"
NTRIP_RSP_UNAUTH = b"HTTP/1.0 401 Unauthorized\r\n"
NTRIP_RSP_ERR_PWD = b"ERROR - Bad Password\r\n"
NTRIP_RSP_ERR_MNTP = b"ERROR - Bad Mountpoint\r\n"

FTP_TIMEOUT = 30


class _Opt:
    """global options (C statics)"""

    toinact = 10000
    ticonnect = 10000
    tirate = 1000
    buffsize = 32768
    localdir = ""
    proxyaddr = ""
    tick_master = 0
    fswapmargin = 30


_G = _Opt()


def _tdiff(t1, t0):
    """(int)(t1-t0) on uint32 ticks"""
    d = (t1 - t0) & 0xFFFFFFFF
    return d - 0x100000000 if d >= 0x80000000 else d


class _Msg:
    """mutable message buffer (char *msg)"""

    def __init__(self):
        self.s = ""


# stream type ---------------------------------------------------------------
class stream_t:
    """Stream type."""

    def __init__(self):
        self.type = 0
        self.mode = 0
        self.state = 0
        self.inb = self.inr = self.outb = self.outr = 0
        self.tick_i = self.tick_o = self.tact = 0
        self.inbt = self.outbt = 0
        self.lock = threading.RLock()
        self.port = None
        self.path = ""
        self.msg = _Msg()


# serial --------------------------------------------------------------------
class serial_t:
    """Serial port control."""

    def __init__(self):
        self.dev = None
        self.error = 0
        self.tcpsvr = None


_BRATES = (
    300,
    600,
    1200,
    2400,
    4800,
    9600,
    19200,
    38400,
    57600,
    115200,
    230400,
    460800,
    921600,
)


def openserial(path, mode, msg):
    """
    Open serial.

    :param str path: path
    :param int mode: mode
    :param str msg: message text
    :return: serial port, or None on error
    :rtype: serial_t or None
    """
    tracet(3, "openserial: path=%s mode=%d\n" % (path, mode))
    brate, bsize, parity, stopb, fctr, tcp_port = 115200, 8, "N", 1, "", 0
    p = path.find(":")
    if p >= 0:
        port = path[:p]
        f = path[p + 1 :].split("#")[0].split(":")
        try:
            if len(f) > 0 and f[0]:
                brate = int(f[0])
            if len(f) > 1 and f[1]:
                bsize = int(f[1])
            if len(f) > 2 and f[2]:
                parity = f[2][0]
            if len(f) > 3 and f[3]:
                stopb = int(f[3])
            if len(f) > 4:
                fctr = f[4][:63]
        except ValueError:
            pass
    else:
        port = path.split("#")[0]
    if "#" in path:
        try:
            tcp_port = int(path[path.index("#") + 1 :].split(":")[0])
        except ValueError:
            tcp_port = 0
    if brate not in _BRATES:
        msg.s = "bitrate error (%d)" % brate
        tracet(1, "openserial: %s path=%s\n" % (msg.s, path))
        return None
    parity = parity.upper()
    try:
        import serial as pyserial
    except ImportError:
        msg.s = "serial needs pyserial (pip install pyserial)"
        tracet(1, "openserial: %s\n" % msg.s)
        return None
    dev = (
        port
        if (sys.platform.startswith("win") or port.startswith("/"))
        else "/dev/" + port
    )
    try:
        s = pyserial.Serial(
            dev,
            brate,
            bytesize=pyserial.SEVENBITS if bsize == 7 else pyserial.EIGHTBITS,
            parity={"O": pyserial.PARITY_ODD, "E": pyserial.PARITY_EVEN}.get(
                parity, pyserial.PARITY_NONE
            ),
            stopbits=pyserial.STOPBITS_TWO if stopb == 2 else pyserial.STOPBITS_ONE,
            rtscts=fctr == "rts",
            timeout=0,
            write_timeout=0,
        )
        s.reset_input_buffer()
        s.reset_output_buffer()
    except Exception as err:  # pylint: disable=broad-exception-caught
        msg.s = "%s open error (%s)" % (dev, err)
        tracet(1, "openserial: %s dev=%s\n" % (msg.s, dev))
        return None
    serial = serial_t()
    serial.dev = s
    msg.s = dev
    if tcp_port > 0:
        serial.tcpsvr = opentcpsvr(":%d" % tcp_port, _Msg())
    return serial


def closeserial(serial):
    """
    Close serial.

    :param serial_t serial: serial port
    """
    if not serial:
        return
    try:
        serial.dev.close()
    except Exception as err:  # pylint: disable=broad-exception-caught
        tracet(2, "closeserial: close error %s\n" % err)
    if serial.tcpsvr:
        closetcpsvr(serial.tcpsvr)


def readserial(serial, n, msg):  # pylint: disable=unused-argument
    """
    Read serial.

    :param serial_t serial: serial port
    :param int n: number of items
    :param str msg: message text
    :return: data read
    :rtype: bytes
    """
    if not serial:
        return b""
    try:
        data = serial.dev.read(n)
    except Exception:  # pylint: disable=broad-exception-caught
        return b""
    if serial.tcpsvr and data:
        writetcpsvr(serial.tcpsvr, data, _Msg())
    return data


def writeserial(serial, buff, msg):  # pylint: disable=unused-argument
    """
    Write serial.

    :param serial_t serial: serial port
    :param bytes buff: data buffer
    :param str msg: message text
    :return: number of bytes written
    :rtype: int
    """
    if not serial:
        return 0
    try:
        ns = serial.dev.write(buff) or 0
    except Exception:  # pylint: disable=broad-exception-caught
        ns = 0
        serial.error = 1
    return ns


def stateserial(serial):
    """
    Get state serial.

    :param serial_t serial: serial port
    :return: state (-1: error, 0: close, 2: open)
    :rtype: int
    """
    return 0 if not serial else (-1 if serial.error else 2)


def statexserial(serial, msg):
    """
    Get extended state serial.

    :param serial_t serial: serial port
    :param str msg: message text
    :return: state (-1: error, 0: close, 1: wait, 2: connect, 3: active)
    """
    state = 0 if not serial else (-1 if serial.error else 2)
    msg.s = "serial:\n  state   = %d\n" % state
    if not state:
        return 0
    msg.s += "  dev     = %s\n  error   = %d\n" % (serial.dev.port, serial.error)
    return state


# file ------------------------------------------------------------------------
class file_t:
    """File stream control."""

    def __init__(self):
        self.fp = self.fp_tag = self.fp_tmp = self.fp_tag_tmp = None
        self.path = ""
        self.openpath = ""
        self.mode = 0
        self.timetag = 0
        self.repmode = 0
        self.offset = 0
        self.size_fpos = 4
        self.time = gtime_t()
        self.wtime = gtime_t()
        self.tick = self.tick_f = 0
        self.fpos_n = 0
        self.tick_n = 0
        self.start = 0.0
        self.speed = 1.0
        self.swapintv = 0.0
        self.lock = threading.Lock()
        self.stdio = False


def openfile_(file, time, msg):
    """
    Open file.

    :param file_t file: file stream
    :param gtime_t time: time
    :param object msg: message text
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    tracet(3, "openfile_: path=%s time=%s\n" % (file.path, time2str(time, 0)))
    file.time = utc2gpst(timeget())
    file.tick = file.tick_f = tickget()
    file.fpos_n = 0
    file.tick_n = 0
    if not file.path:  # stdin / stdout
        file.fp = sys.stdin.buffer if file.mode & STR_MODE_R else sys.stdout.buffer
        file.stdio = True
        return 1
    _, file.openpath = reppath(file.path, time, "", "")
    if (file.mode & STR_MODE_W) and not file.mode & STR_MODE_R:
        createdir(file.openpath)
    rw = "rb" if file.mode & STR_MODE_R else "wb"
    try:
        file.fp = open(file.openpath, rw)  # pylint: disable=consider-using-with
    except OSError:
        msg.s = "file open error: %s" % file.openpath
        tracet(1, "openfile: %s\n" % msg.s)
        return 0
    tracet(4, "openfile_: open file %s (%s)\n" % (file.openpath, rw))
    tagpath = file.openpath + ".tag"
    if file.timetag:
        try:
            file.fp_tag = open(tagpath, rw)  # pylint: disable=consider-using-with
        except OSError:
            msg.s = "tag open error: %s" % tagpath
            tracet(1, "openfile: %s\n" % msg.s)
            file.fp.close()
            file.fp = None
            return 0
        if file.mode & STR_MODE_R:
            head = file.fp_tag.read(TIMETAGH_LEN + 4 + 8)
            if len(head) == TIMETAGH_LEN + 12:
                file.tick_f = struct.unpack(
                    "<I", head[TIMETAGH_LEN - 4 : TIMETAGH_LEN]
                )[0]
                tt, ts = struct.unpack("<Id", head[TIMETAGH_LEN:])
                file.time = gtime_t(tt, ts)
                file.wtime = file.time
            else:
                file.tick_f = 0
            timeset(gpst2utc(file.time))
        else:
            tagh = ("TIMETAG RTKLIB %s" % VER_RTKLIB).encode()
            tagh = tagh[: TIMETAGH_LEN - 4].ljust(TIMETAGH_LEN - 4, b"\0")
            tagh += struct.pack("<I", file.tick_f & 0xFFFFFFFF)
            file.fp_tag.write(tagh)
            file.fp_tag.write(struct.pack("<I", file.time.time & 0xFFFFFFFF))
            file.fp_tag.write(struct.pack("<d", file.time.sec))
    elif file.mode & STR_MODE_W:
        if os.path.exists(tagpath):
            try:
                os.remove(tagpath)
            except OSError:
                pass
    return 1


def closefile_(file):
    """
    Close file.

    :param file_t file: file stream
    """
    tracet(3, "closefile_: path=%s\n" % file.path)
    for f in (file.fp, file.fp_tag, file.fp_tmp, file.fp_tag_tmp):
        if f is not None and not (file.stdio and f is file.fp):
            try:
                f.close()
            except OSError:
                pass
    file.fp = file.fp_tag = file.fp_tmp = file.fp_tag_tmp = None
    timereset()


def _fileopts(path):
    timetag, start, speed, swapintv, size_fpos = 0, 0.0, 1.0, 0.0, 4
    p = path.find("::")
    while p >= 0:
        o = path[p + 2 :]
        try:
            if o.startswith("T"):
                timetag = 1
            elif o.startswith("+"):
                start = float(_num(o[1:]))
            elif o.startswith("x"):
                speed = float(_num(o[1:]))
            elif o.startswith("S="):
                swapintv = float(_num(o[2:]))
            elif o.startswith("P="):
                size_fpos = int(_num(o[2:]))
        except ValueError:
            pass
        p = path.find("::", p + 2)
    return timetag, start, speed, swapintv, size_fpos


def _num(s):
    out = ""
    for c in s:
        if c in "+-.0123456789eE":
            out += c
        else:
            break
    return out or "0"


def openfile(path, mode, msg):
    """
    Open a file stream.

    The path is path[::T][::+off][::xspeed][::S=swapintv][::P={4,8}].

    :param str path: path
    :param int mode: mode
    :param object msg: message text
    :return: file stream, or None on error
    :rtype: file_t or None
    """
    tracet(3, "openfile: path=%s mode=%d\n" % (path, mode))
    if not mode & (STR_MODE_R | STR_MODE_W):
        return None
    timetag, start, speed, swapintv, size_fpos = _fileopts(path)
    file = file_t()
    file.path = path.split("::")[0]
    file.mode = mode
    file.timetag = timetag
    file.size_fpos = size_fpos
    file.start = max(start, 0.0)
    file.speed = speed
    file.swapintv = max(swapintv, 0.0)
    t = utc2gpst(timeget())
    if not openfile_(file, t, msg):
        return None
    return file


def closefile(file):
    """
    Close file.

    :param file_t file: file stream
    """
    if not file:
        return
    closefile_(file)


def swapfile(file, time, msg):
    """
    Open new swap file.

    :param file_t file: file stream
    :param gtime_t time: time
    :param str msg: message text
    """
    tracet(3, "swapfile: time=%s\n" % time2str(time, 0))
    if file.fp_tmp or file.fp_tag_tmp:
        return
    _, openpath = reppath(file.path, time, "", "")
    if openpath == file.openpath:
        tracet(2, "swapfile: no need to swap %s\n" % openpath)
        return
    file.fp_tmp = file.fp
    file.fp_tag_tmp = file.fp_tag
    openfile_(file, time, msg)


def swapclose(file):
    """
    Close old swap file.

    :param file_t file: file stream
    """
    for f in (file.fp_tmp, file.fp_tag_tmp):
        if f:
            f.close()
    file.fp_tmp = file.fp_tag_tmp = None


def statefile(file):
    """
    Get state file.

    :param file_t file: file stream
    :return: state (0: close, 2: open)
    :rtype: int
    """
    return 2 if file else 0


def statexfile(file, msg):
    """
    Get extended state file.

    :param file_t file: file stream
    :param str msg: message text
    :return: state (-1: error, 0: close, 1: wait, 2: connect, 3: active)
    """
    state = 2 if file else 0
    msg.s = "file:\n  state   = %d\n" % state
    if not state:
        return 0
    msg.s += (
        "  path    = %s\n  openpath= %s\n  mode    = %d\n  timetag = %d\n"
        "  repmode = %d\n  offsete = %d\n  time    = %s\n  wtime   = %s\n"
        "  tick    = %u\n  tick_f  = %u\n  start   = %.3f\n  speed   = %.3f\n"
        "  swapintv= %.3f\n"
        % (
            file.path,
            file.openpath,
            file.mode,
            file.timetag,
            file.repmode,
            file.offset,
            time2str(file.time, 3),
            time2str(file.wtime, 3),
            file.tick,
            file.tick_f,
            file.start,
            file.speed,
            file.swapintv,
        )
    )
    return state


def readfile(file, nmax, msg):
    """
    Read file.

    :param file_t file: file stream
    :param int nmax: maximum number of items
    :param object msg: message text
    :return: data read
    :rtype: bytes
    """
    if not file:
        return b""
    if file.stdio:
        if sys.platform.startswith("win"):
            return b""
        r, _, _ = select.select([sys.stdin], [], [], 0)
        if not r:
            return b""
        try:
            return os.read(sys.stdin.fileno(), nmax)
        except OSError:
            return b""
    if file.fp_tag:
        if file.repmode:
            t = (_G.tick_master + file.offset) & 0xFFFFFFFF
        else:
            t = (
                int(
                    ((tickget() - file.tick) & 0xFFFFFFFF) * file.speed
                    + file.start * 1000.0
                )
                & 0xFFFFFFFF
            )
            _G.tick_master = t
        while _tdiff(file.tick_n, t) <= 0:
            rec = file.fp_tag.read(4 + file.size_fpos)
            if len(rec) < 4 + file.size_fpos:
                file.tick_n = 0xFFFFFFFF
                pos = file.fp.tell()
                file.fp.seek(0, 2)
                file.fpos_n = file.fp.tell()
                file.fp.seek(pos)
                break
            file.tick_n = struct.unpack("<I", rec[:4])[0]
            file.fpos_n = struct.unpack("<I" if file.size_fpos == 4 else "<Q", rec[4:])[
                0
            ]
        if file.tick_n == 0xFFFFFFFF:
            msg.s = "end"
        else:
            ti = t - 0x100000000 if t >= 0x80000000 else t
            msg.s = "T%+.1fs" % (ti * 0.001)
            file.wtime = timeadd(file.time, ti * 0.001)
            tn = file.tick_n - 0x100000000 if file.tick_n >= 0x80000000 else file.tick_n
            timeset(timeadd(gpst2utc(file.time), tn * 0.001))
        n = file.fpos_n - file.fp.tell()
        nmax = min(nmax, n)
    data = b""
    if nmax > 0:
        data = file.fp.read(nmax)
    if nmax > 0 and len(data) < nmax:
        msg.s = "end"
    elif not file.fp_tag and nmax > 0 and not data:
        msg.s = "end"
    return data


def writefile(file, buff, msg):
    """
    Write file.

    :param file_t file: file stream
    :param bytes buff: data buffer
    :param object msg: message text
    :return: number of bytes written
    :rtype: int
    """
    if not file:
        return 0
    tick = tickget()
    wtime = utc2gpst(timeget())
    if file.swapintv > 0.0 and file.wtime.time != 0:
        intv = file.swapintv * 3600.0
        tow1, week1 = time2gpst(file.wtime)
        tow2, week2 = time2gpst(wtime)
        tow2 += 604800.0 * (week2 - week1)
        if math.floor((tow1 + _G.fswapmargin) / intv) < math.floor(
            (tow2 + _G.fswapmargin) / intv
        ):
            swapfile(file, timeadd(wtime, _G.fswapmargin), msg)
        if math.floor((tow1 - _G.fswapmargin) / intv) < math.floor(
            (tow2 - _G.fswapmargin) / intv
        ):
            swapclose(file)
    if not file.fp:
        return 0
    file.fp.write(buff)
    ns = len(buff)
    fpos = file.fp.tell() if not file.stdio else 0
    file.fp.flush()
    file.wtime = wtime
    fpos_tmp = 0
    if file.fp_tmp:
        file.fp_tmp.write(buff)
        fpos_tmp = file.fp_tmp.tell()
        file.fp_tmp.flush()
    if file.fp_tag:
        tick = (tick - file.tick) & 0xFFFFFFFF
        fmt = "<II" if file.size_fpos == 4 else "<IQ"
        file.fp_tag.write(struct.pack(fmt, tick, fpos))
        file.fp_tag.flush()
        if file.fp_tag_tmp:
            file.fp_tag_tmp.write(struct.pack(fmt, tick, fpos_tmp))
            file.fp_tag_tmp.flush()
    return ns


def syncfile(file1, file2):
    """
    Sync files by time-tag.

    :param file_t file1: file stream to follow
    :param file_t file2: file stream to synchronize
    """
    if not file1.fp_tag or not file2.fp_tag:
        return
    file1.repmode = 0
    file2.repmode = 1
    d = (file1.tick_f - file2.tick_f) & 0xFFFFFFFF
    file2.offset = d - 0x100000000 if d >= 0x80000000 else d


# tcp ---------------------------------------------------------------------
def decodetcppath(path):
    """
    Split a TCP or NTRIP stream path.

    The path is [user[:passwd]@]addr[:port][/mntpnt[:str]].

    :param str path: path
    :return: (address, port, user, password, mount point, string)
    :rtype: tuple
    """
    addr = port = user = passwd = mntpnt = str_ = ""  # nosec B105
    buff = path
    at = buff.rfind("@")
    p0 = at if at >= 0 else 0
    p = buff.find("/", p0)
    if p >= 0:
        rest = buff[p + 1 :]
        q = rest.find(":")
        if q >= 0:
            str_ = rest[q + 1 :][: NTRIP_MAXSTR - 1]
            rest = rest[:q]
        mntpnt = rest[:255]
        buff = buff[:p]
    at = buff.rfind("@")
    if at >= 0:
        up = buff[:at]
        hp = buff[at + 1 :]
        q = up.find(":")
        if q >= 0:
            passwd = up[q + 1 :][:255]
            up = up[:q]
        user = up[:255]
    else:
        hp = buff
    q = hp.find(":")
    if q >= 0:
        port = hp[q + 1 :][:255]
        hp = hp[:q]
    addr = hp[:255]
    return addr, port, user, passwd, mntpnt, str_


def _sscanf_int(s):
    s = s.strip()
    k = 0
    if k < len(s) and s[k] in "+-":
        k += 1
    while k < len(s) and s[k].isdigit():
        k += 1
    try:
        return int(s[:k])
    except ValueError:
        return None


class tcp_t:
    """TCP connection control."""

    def __init__(self):
        self.state = 0
        self.saddr = ""
        self.port = 0
        self.addr = None
        self.sock = None
        self.tcon = 0
        self.tact = 0
        self.tdis = 0


class tcpsvr_t:
    """TCP server control."""

    def __init__(self):
        self.svr = tcp_t()
        self.cli = [tcp_t() for _ in range(MAXCLI)]


class tcpcli_t:
    """TCP client control."""

    def __init__(self):
        self.svr = tcp_t()
        self.toinact = 0
        self.tirecon = 0


def _errno(err):
    return getattr(err, "errno", None) or getattr(err, "winerror", None) or -1


def setsock(sock, msg):
    """
    Set socket option.

    :param socket_t sock: socket
    :param str msg: message text
    :return: always 1
    :rtype: int
    """
    tracet(3, "setsock:\n")
    sock.setblocking(False)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, _G.buffsize)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, _G.buffsize)
    except OSError:
        msg.s = "sockopt error: bufsiz"
    if sock.type == socket.SOCK_STREAM:
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            msg.s = "sockopt error: nodelay"
    return 1


def accept_nb(sock):
    """
    Accept a connection without blocking.

    :param socket_t sock: socket
    :return: (socket (None: no connection, -1: error), address, error number)
    :rtype: tuple
    """
    try:
        r, _, _ = select.select([sock], [], [], 0)
    except (OSError, ValueError) as err:
        return -1, None, _errno(err)
    if not r:
        return None, None, 0
    try:
        nsock, addr = sock.accept()
    except OSError as err:
        return -1, None, _errno(err)
    return nsock, addr, 0


def connect_nb(sock, addr):
    """
    Connect a socket without blocking.

    :param socket_t sock: socket
    :param str addr: address and port
    :return: (status (1: connected, 0: in progress, -1: error), error number)
    :rtype: tuple
    """
    err = sock.connect_ex(addr)
    if err in (0, errno.EISCONN, getattr(errno, "WSAEISCONN", 10056)):
        return 1, 0
    if err in (
        errno.EINPROGRESS,
        errno.EALREADY,
        errno.EWOULDBLOCK,
        getattr(errno, "WSAEWOULDBLOCK", 10035),
        10035,
        10037,
        10022,
    ):
        try:
            _, w, x = select.select([], [sock], [sock], 0)
        except (OSError, ValueError) as e:
            return -1, _errno(e)
        if x:
            return -1, sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
        if not w:
            return 0, 0
        e = sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
        return (1, 0) if e == 0 else (-1, e)
    return -1, err


def recv_nb(sock, n):
    """
    Receive data without blocking.

    :param socket_t sock: socket
    :param int n: maximum number of bytes
    :return: (data (None: no data, -1: closed or error), error number)
    :rtype: tuple
    """
    try:
        r, _, _ = select.select([sock], [], [], 0)
    except (OSError, ValueError) as err:
        return -1, _errno(err)
    if not r:
        return None, 0
    try:
        data = sock.recv(n)
    except BlockingIOError:
        return None, 0
    except OSError as err:
        return -1, _errno(err)
    if not data:
        return -1, 0
    return data, 0


def send_nb(sock, buff):
    """
    Send data without blocking.

    :param socket_t sock: socket
    :param bytes buff: data buffer
    :return: (number of bytes sent (-1: error), error number)
    :rtype: tuple
    """
    try:
        _, w, _ = select.select([], [sock], [], 0)
    except (OSError, ValueError) as err:
        return -1, _errno(err)
    if not w:
        return 0, 0
    try:
        return sock.send(buff), 0
    except BlockingIOError:
        return 0, 0
    except OSError as err:
        return -1, _errno(err)


def gentcp(tcp, type_, msg):
    """
    Generate TCP socket.

    :param tcp_t tcp: TCP connection
    :param int type_: 0: server, 1: client
    :param str msg: message text
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    tracet(3, "gentcp: type=%d\n" % type_)
    try:
        tcp.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    except OSError as err:
        msg.s = "socket error (%d)" % _errno(err)
        tcp.state = -1
        return 0
    setsock(tcp.sock, msg)
    if type_ == 0:  # server
        host = ""
        if tcp.saddr:
            try:
                host = socket.gethostbyname(tcp.saddr)
            except OSError:
                msg.s = "address error (%s)" % tcp.saddr
                tcp.sock.close()
                tcp.state = -1
                return 0
        try:
            if not sys.platform.startswith("win"):
                tcp.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            tcp.sock.bind((host, tcp.port))
        except OSError as err:
            msg.s = "bind error (%d) : %d" % (_errno(err), tcp.port)
            tracet(1, "gentcp: bind error port=%d\n" % tcp.port)
            tcp.sock.close()
            tcp.state = -1
            return 0
        tcp.sock.listen(5)
    else:  # client
        try:
            tcp.addr = (socket.gethostbyname(tcp.saddr), tcp.port)
        except OSError:
            msg.s = "address error (%s)" % tcp.saddr
            tracet(1, "gentcp: gethostbyname error addr=%s\n" % tcp.saddr)
            tcp.sock.close()
            tcp.state = 0
            tcp.tcon = _G.ticonnect
            tcp.tdis = tickget()
            return 0
    tcp.state = 1
    tcp.tact = tickget()
    return 1


def discontcp(tcp, tcon):
    """
    Disconnect TCP.

    :param tcp_t tcp: TCP connection
    :param int tcon: reconnect time (ms)
    """
    tracet(3, "discontcp: tcon=%d\n" % tcon)
    try:
        tcp.sock.close()
    except (OSError, AttributeError):
        pass
    tcp.state = 0
    tcp.tcon = tcon
    tcp.tdis = tickget()


def opentcpsvr(path, msg):
    """
    Open TCP server.

    :param str path: path
    :param str msg: message text
    :return: TCP server, or None on error
    :rtype: tcpsvr_t or None
    """
    tracet(3, "opentcpsvr: path=%s\n" % path)
    tcpsvr = tcpsvr_t()
    addr, port, *_ = decodetcppath(path)
    tcpsvr.svr.saddr = addr
    p = _sscanf_int(port)
    if p is None:
        msg.s = "port error: %s" % port
        tracet(1, "opentcpsvr: port error port=%s\n" % port)
        return None
    tcpsvr.svr.port = p
    if not gentcp(tcpsvr.svr, 0, msg):
        return None
    tcpsvr.svr.tcon = 0
    return tcpsvr


def closetcpsvr(tcpsvr):
    """
    Close TCP server.

    :param tcpsvr_t tcpsvr: TCP server
    """
    tracet(3, "closetcpsvr:\n")
    for c in tcpsvr.cli:
        if c.state:
            try:
                c.sock.close()
            except OSError:
                pass
    try:
        tcpsvr.svr.sock.close()
    except (OSError, AttributeError):
        pass


def updatetcpsvr(tcpsvr, msg):
    """
    Update TCP server.

    :param tcpsvr_t tcpsvr: TCP server
    :param str msg: message text
    """
    if tcpsvr.svr.state == 0:
        return
    saddr = ""
    n = 0
    for c in tcpsvr.cli:
        if not c.state:
            continue
        saddr = c.saddr
        n += 1
    if n == 0:
        tcpsvr.svr.state = 1
        msg.s = "waiting..."
        return
    tcpsvr.svr.state = 2
    msg.s = saddr if n == 1 else "%d clients" % n


def accsock(tcpsvr, msg):
    """
    Accept client connection.

    :param tcpsvr_t tcpsvr: TCP server
    :param str msg: message text
    :return: 1 if a client was accepted, otherwise 0
    :rtype: int
    """
    i = next((k for k, c in enumerate(tcpsvr.cli) if c.state == 0), None)
    if i is None:
        tracet(2, "accsock: too many clients\n")
        return 0
    sock, addr, err = accept_nb(tcpsvr.svr.sock)
    if sock == -1:
        msg.s = "accept error (%d)" % err
        tracet(1, "accsock: accept error err=%d\n" % err)
        tcpsvr.svr.sock.close()
        tcpsvr.svr.state = 0
        return 0
    if sock is None:
        return 0
    setsock(sock, msg)
    c = tcpsvr.cli[i]
    c.sock = sock
    c.addr = addr
    c.saddr = addr[0]
    msg.s = c.saddr
    tracet(3, "accsock: connected addr=%s i=%d\n" % (c.saddr, i))
    c.state = 2
    c.tact = tickget()
    return 1


def waittcpsvr(tcpsvr, msg):
    """
    Wait socket accept.

    :param tcpsvr_t tcpsvr: TCP server
    :param str msg: message text
    :return: 1 if a client is connected, otherwise 0
    :rtype: int
    """
    if tcpsvr.svr.state <= 0:
        return 0
    while accsock(tcpsvr, msg):
        pass
    updatetcpsvr(tcpsvr, msg)
    return tcpsvr.svr.state == 2


def readtcpsvr(tcpsvr, n, msg):
    """
    Read TCP server.

    :param tcpsvr_t tcpsvr: TCP server
    :param int n: number of items
    :param str msg: message text
    :return: data read
    :rtype: bytes
    """
    if not waittcpsvr(tcpsvr, msg):
        return b""
    for c in tcpsvr.cli:
        if c.state != 2:
            continue
        data, err = recv_nb(c.sock, n)
        if data == -1:
            if err:
                tracet(2, "readtcpsvr: recv error err=%d\n" % err)
            discontcp(c, _G.ticonnect)
            updatetcpsvr(tcpsvr, msg)
            continue
        if data:
            c.tact = tickget()
            return data
    return b""


def writetcpsvr(tcpsvr, buff, msg):
    """
    Write TCP server.

    :param tcpsvr_t tcpsvr: TCP server
    :param bytes buff: data buffer
    :param str msg: message text
    :return: number of bytes written
    :rtype: int
    """
    if not waittcpsvr(tcpsvr, msg):
        return 0
    nmax = 0
    for c in tcpsvr.cli:
        if c.state != 2:
            continue
        ns, err = send_nb(c.sock, buff)
        if ns == -1:
            if err:
                tracet(2, "writetcpsvr: send error err=%d\n" % err)
            discontcp(c, _G.ticonnect)
            updatetcpsvr(tcpsvr, msg)
        else:
            nmax = max(nmax, ns)
            if ns > 0:
                c.tact = tickget()
    return nmax


def statetcpsvr(tcpsvr):
    """
    Get state TCP server.

    :param tcpsvr_t tcpsvr: TCP server
    :return: state (-1: error, 0: close, 1: wait, 2: connect, 3: active)
    """
    return tcpsvr.svr.state if tcpsvr else 0


def statextcp(tcp):
    """
    Print extended state TCP.

    :param tcp_t tcp: TCP connection
    :return: status text
    :rtype: int
    """
    return "    state = %d\n    saddr = %s\n    port  = %d\n    sock  = %d\n" % (
        tcp.state,
        tcp.saddr,
        tcp.port,
        tcp.sock.fileno() if tcp.sock else -1,
    )


def statextcpsvr(tcpsvr, msg):
    """
    Get extended state TCP server.

    :param tcpsvr_t tcpsvr: TCP server
    :param str msg: message text
    :return: state (-1: error, 0: close, 1: wait, 2: connect, 3: active)
    """
    state = tcpsvr.svr.state if tcpsvr else 0
    msg.s = "tcpsvr:\n  state   = %d\n" % state
    if not state:
        return 0
    msg.s += "  svr:\n" + statextcp(tcpsvr.svr)
    for i, c in enumerate(tcpsvr.cli):
        if c.state:
            msg.s += "  cli#%d:\n" % i + statextcp(c)
    return state


def consock(tcpcli, msg):
    """
    Connect server.

    :param tcpcli_t tcpcli: TCP client
    :param str msg: message text
    :return: 1 if connected, otherwise 0
    :rtype: int
    """
    s = tcpcli.svr
    if s.tcon < 0 or (s.tcon > 0 and _tdiff(tickget(), s.tdis) < s.tcon):
        return 0
    stat, err = connect_nb(s.sock, s.addr)
    if stat == -1:
        msg.s = "connect error (%d)" % err
        tracet(2, "consock: connect error err=%d\n" % err)
        s.sock.close()
        s.state = 0
        return 0
    if not stat:
        msg.s = "connecting..."
        return 0
    msg.s = s.saddr
    tracet(3, "consock: connected addr=%s\n" % s.saddr)
    s.state = 2
    s.tact = tickget()
    return 1


def opentcpcli(path, msg):
    """
    Open TCP client.

    :param str path: path
    :param str msg: message text
    :return: TCP client, or None on error
    :rtype: tcpcli_t or None
    """
    tracet(3, "opentcpcli: path=%s\n" % path)
    tcpcli = tcpcli_t()
    addr, port, *_ = decodetcppath(path)
    tcpcli.svr.saddr = addr
    p = _sscanf_int(port)
    if p is None:
        msg.s = "port error: %s" % port
        tracet(2, "opentcp: port error port=%s\n" % port)
        return None
    tcpcli.svr.port = p
    tcpcli.svr.tcon = 0
    tcpcli.toinact = _G.toinact
    tcpcli.tirecon = _G.ticonnect
    return tcpcli


def closetcpcli(tcpcli):
    """
    Close TCP client.

    :param tcpcli_t tcpcli: TCP client
    """
    try:
        tcpcli.svr.sock.close()
    except (OSError, AttributeError):
        pass


def waittcpcli(tcpcli, msg):
    """
    Wait socket connect.

    :param tcpcli_t tcpcli: TCP client
    :param str msg: message text
    :return: 1 if connected, otherwise 0
    :rtype: int
    """
    s = tcpcli.svr
    if s.state < 0:
        return 0
    if s.state == 0:
        if not gentcp(s, 1, msg):
            return 0
    if s.state == 1:
        if not consock(tcpcli, msg):
            return 0
    if s.state == 2:
        if 0 < tcpcli.toinact < _tdiff(tickget(), s.tact):
            msg.s = "timeout"
            tracet(2, "waittcpcli: inactive timeout\n")
            discontcp(s, tcpcli.tirecon)
            return 0
    return 1


def readtcpcli(tcpcli, n, msg):
    """
    Read TCP client.

    :param tcpcli_t tcpcli: TCP client
    :param int n: number of items
    :param str msg: message text
    :return: data read
    :rtype: bytes
    """
    if not waittcpcli(tcpcli, msg):
        return b""
    data, err = recv_nb(tcpcli.svr.sock, n)
    if data == -1:
        if err:
            tracet(2, "readtcpcli: recv error err=%d\n" % err)
            msg.s = "recv error (%d)" % err
        else:
            msg.s = "disconnected"
        discontcp(tcpcli.svr, tcpcli.tirecon)
        return b""
    if data:
        tcpcli.svr.tact = tickget()
        return data
    return b""


def writetcpcli(tcpcli, buff, msg):
    """
    Write TCP client.

    :param tcpcli_t tcpcli: TCP client
    :param bytes buff: data buffer
    :param str msg: message text
    :return: number of bytes written
    :rtype: int
    """
    if not waittcpcli(tcpcli, msg):
        return 0
    ns, err = send_nb(tcpcli.svr.sock, buff)
    if ns == -1:
        if err:
            tracet(2, "writetcp: send error err=%d\n" % err)
            msg.s = "send error (%d)" % err
        discontcp(tcpcli.svr, tcpcli.tirecon)
        return 0
    if ns > 0:
        tcpcli.svr.tact = tickget()
    return ns


def statetcpcli(tcpcli):
    """
    Get state TCP client.

    :param tcpcli_t tcpcli: TCP client
    :return: state (-1: error, 0: close, 1: wait, 2: connect, 3: active)
    """
    return tcpcli.svr.state if tcpcli else 0


def statextcpcli(tcpcli, msg):  # pylint: disable=unused-argument
    """
    Get extended state TCP client.

    :param tcpcli_t tcpcli: TCP client
    :param str msg: message text
    :return: state (-1: error, 0: close, 1: wait, 2: connect, 3: active)
    """
    return tcpcli.svr.state if tcpcli else 0


def encbase64(byte):
    """
    Encode binary data as base64.

    :param bytes byte: binary data
    :return: base64 text
    :rtype: str
    """
    return base64.b64encode(byte).decode("ascii")


# ntrip -----------------------------------------------------------------------
class ntrip_t:
    """NTRIP client or server control."""

    def __init__(self):
        self.state = 0
        self.type = 0
        self.url = ""
        self.mntpnt = self.user = self.passwd = self.str = ""  # nosec B105
        self.buff = bytearray()
        self.tcp = None

    @property
    def nb(self):
        """
        Number of bytes in the response buffer.

        :return: number of bytes
        :rtype: int
        """
        return len(self.buff)


def reqntrip_s(ntrip, msg):
    """
    Send NTRIP server request.

    :param ntrip_t ntrip: NTRIP connection
    :param str msg: message text
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    buff = (
        "SOURCE %s /%s\r\nSource-Agent: NTRIP %s\r\nSTR: %s\r\n\r\n"
        % (ntrip.passwd, ntrip.mntpnt, NTRIP_AGENT, ntrip.str)
    ).encode("latin-1")
    if writetcpcli(ntrip.tcp, buff, msg) != len(buff):
        return 0
    tracet(3, "reqntrip_s: send request state=%d ns=%d\n" % (ntrip.state, len(buff)))
    ntrip.state = 1
    return 1


def reqntrip_c(ntrip, msg):
    """
    Send NTRIP client request.

    :param ntrip_t ntrip: NTRIP connection
    :param str msg: message text
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    s = "GET %s/%s HTTP/1.0\r\nUser-Agent: NTRIP %s\r\n" % (
        ntrip.url,
        ntrip.mntpnt,
        NTRIP_AGENT,
    )
    if not ntrip.user:
        s += "Accept: */*\r\nConnection: close\r\n"
    else:
        s += "Authorization: Basic %s\r\n" % encbase64(
            ("%s:%s" % (ntrip.user, ntrip.passwd)).encode("latin-1")
        )
    s += "\r\n"
    buff = s.encode("latin-1")
    if writetcpcli(ntrip.tcp, buff, msg) != len(buff):
        return 0
    tracet(3, "reqntrip_c: send request state=%d ns=%d\n" % (ntrip.state, len(buff)))
    ntrip.state = 1
    return 1


def rspntrip_s(ntrip, msg):
    """
    Test the response to an NTRIP server request.

    :param ntrip_t ntrip: NTRIP connection
    :param str msg: message text
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    b = bytes(ntrip.buff)
    p = b.find(NTRIP_RSP_OK_SVR)
    if p >= 0:
        ntrip.buff = bytearray(b[p + len(NTRIP_RSP_OK_SVR) :])
        ntrip.state = 2
        msg.s = "%s/%s" % (ntrip.tcp.svr.saddr, ntrip.mntpnt)
        return 1
    if NTRIP_RSP_ERROR in b:
        m = b[:MAXSTATMSG].decode("latin-1")
        msg.s = m.split("\r")[0]
        ntrip.buff = bytearray()
        ntrip.state = 0
        discontcp(ntrip.tcp.svr, ntrip.tcp.tirecon)
    elif len(b) >= NTRIP_MAXRSP:
        msg.s = "response overflow"
        ntrip.buff = bytearray()
        ntrip.state = 0
        discontcp(ntrip.tcp.svr, ntrip.tcp.tirecon)
    return 0


def rspntrip_c(ntrip, msg):
    """
    Test NTRIP client response.

    :param ntrip_t ntrip: NTRIP connection
    :param str msg: message text
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    b = bytes(ntrip.buff)
    p = b.find(NTRIP_RSP_OK_CLI)
    if p >= 0:
        ntrip.buff = bytearray(b[p + len(NTRIP_RSP_OK_CLI) :])
        ntrip.state = 2
        msg.s = "%s/%s" % (ntrip.tcp.svr.saddr, ntrip.mntpnt)
        ntrip.tcp.tirecon = _G.ticonnect
        return 1
    if NTRIP_RSP_SRCTBL in b:
        if not ntrip.mntpnt:
            ntrip.state = 2
            msg.s = "source table received"
            return 1
        msg.s = "no mountp. reconnect..."
        tracet(2, "rspntrip_c: no mount point nb=%d\n" % len(b))
        ntrip.buff = bytearray()
        ntrip.state = 0
        if ntrip.tcp.tirecon > 300000:
            ntrip.tcp.tirecon = ntrip.tcp.tirecon * 5 // 4
        discontcp(ntrip.tcp.svr, ntrip.tcp.tirecon)
    elif NTRIP_RSP_HTTP in b:
        p = b.find(NTRIP_RSP_HTTP)
        line = b[p:]
        q = line.find(b"\r")
        line = line[:q] if q >= 0 else b[p:128]
        msg.s = line.decode("latin-1")
        ntrip.buff = bytearray()
        ntrip.state = 0
        discontcp(ntrip.tcp.svr, ntrip.tcp.tirecon)
    elif len(b) >= NTRIP_MAXRSP:
        msg.s = "response overflow"
        ntrip.buff = bytearray()
        ntrip.state = 0
        discontcp(ntrip.tcp.svr, ntrip.tcp.tirecon)
    return 0


def waitntrip(ntrip, msg):
    """
    Wait NTRIP request/response.

    :param ntrip_t ntrip: NTRIP connection
    :param str msg: message text
    :return: 1 if the NTRIP session is active, otherwise 0
    :rtype: int
    """
    if ntrip.state < 0:
        return 0
    if ntrip.tcp.svr.state < 2:
        ntrip.state = 0
    if ntrip.state == 0:
        if not (reqntrip_s(ntrip, msg) if ntrip.type == 0 else reqntrip_c(ntrip, msg)):
            return 0
    if ntrip.state == 1:
        data = readtcpcli(ntrip.tcp, NTRIP_MAXRSP - len(ntrip.buff) - 1, msg)
        if not data:
            return 0
        ntrip.buff += data
        return rspntrip_s(ntrip, msg) if ntrip.type == 0 else rspntrip_c(ntrip, msg)
    return 1


def openntrip(path, type_, msg):
    """
    Open NTRIP.

    :param str path: path
    :param int type_: 0: server, 1: client
    :param str msg: message text
    :return: NTRIP connection, or None on error
    :rtype: ntrip_t or None
    """
    tracet(3, "openntrip: path=%s type=%d\n" % (path, type_))
    ntrip = ntrip_t()
    ntrip.type = type_
    addr, port, ntrip.user, ntrip.passwd, ntrip.mntpnt, ntrip.str = decodetcppath(path)
    if not port:
        port = "%d" % (NTRIP_CLI_PORT if type_ else NTRIP_SVR_PORT)
    tpath = "%s:%s" % (addr, port)
    if _G.proxyaddr:
        ntrip.url = "http://%s" % tpath
        tpath = _G.proxyaddr
    ntrip.tcp = opentcpcli(tpath, msg)
    if not ntrip.tcp:
        tracet(2, "openntrip: opentcp error\n")
        return None
    return ntrip


def closentrip(ntrip):
    """
    Close NTRIP.

    :param ntrip_t ntrip: NTRIP connection
    """
    closetcpcli(ntrip.tcp)


def readntrip(ntrip, n, msg):
    """
    Read NTRIP.

    :param ntrip_t ntrip: NTRIP connection
    :param int n: number of items
    :param str msg: message text
    :return: data read
    :rtype: bytes
    """
    if not waitntrip(ntrip, msg):
        return b""
    if ntrip.buff:
        data = bytes(ntrip.buff[:n])
        del ntrip.buff[:n]
        return data
    return readtcpcli(ntrip.tcp, n, msg)


def writentrip(ntrip, buff, msg):
    """
    Write NTRIP.

    :param ntrip_t ntrip: NTRIP connection
    :param bytes buff: data buffer
    :param str msg: message text
    :return: number of bytes written
    :rtype: int
    """
    if not waitntrip(ntrip, msg):
        return 0
    return writetcpcli(ntrip.tcp, buff, msg)


def statentrip(ntrip):
    """
    Get state NTRIP.

    :param ntrip_t ntrip: NTRIP connection
    :return: state (-1: error, 0: close, 1: wait, 2: connect, 3: active)
    """
    return (
        0 if not ntrip else (ntrip.tcp.svr.state if ntrip.state == 0 else ntrip.state)
    )


def statexntrip(ntrip, msg):
    """
    Get extended state NTRIP.

    :param ntrip_t ntrip: NTRIP connection
    :param str msg: message text
    :return: state (-1: error, 0: close, 1: wait, 2: connect, 3: active)
    """
    state = statentrip(ntrip)
    msg.s = "ntrip:\n  state   = %d\n" % state
    if not state:
        return 0
    msg.s += (
        "  state   = %d\n  type    = %d\n  nb      = %d\n  url     = %s\n"
        "  mntpnt  = %s\n  user    = %s\n  passwd  = %s\n  str     = %s\n  svr:\n"
        % (
            state,
            ntrip.type,
            ntrip.nb,
            ntrip.url,
            ntrip.mntpnt,
            ntrip.user,
            ntrip.passwd,
            ntrip.str,
        )
    ) + statextcp(ntrip.tcp.svr)
    return state


# ntrip caster ------------------------------------------------------------------
class ntripc_con_t:
    """Connection of an NTRIP caster client."""

    def __init__(self):
        self.state = 0
        self.mntpnt = ""
        self.str = ""
        self.buff = bytearray()


class ntripc_t:
    """NTRIP caster control."""

    def __init__(self):
        self.state = 0
        self.type = 0
        self.mntpnt = self.user = self.passwd = self.srctbl = ""  # nosec B105
        self.tcp = None
        self.con = [ntripc_con_t() for _ in range(MAXCLI)]


def openntripc(path, msg):
    """
    Open NTRIP-caster.

    :param str path: path
    :param str msg: message text
    :return: NTRIP caster, or None on error
    :rtype: ntripc_t or None
    """
    tracet(3, "openntripc: path=%s\n" % path)
    c = ntripc_t()
    _, port, c.user, c.passwd, c.mntpnt, c.srctbl = decodetcppath(path)
    if not c.mntpnt:
        tracet(2, "openntripc: no mountpoint path=%s\n" % path)
        return None
    if not port:
        port = "%d" % NTRIP_CLI_PORT
    c.tcp = opentcpsvr(":%s" % port, msg)
    if not c.tcp:
        return None
    return c


def closentripc(ntripc):
    """
    Close NTRIP-caster.

    :param ntripc_t ntripc: NTRIP caster
    """
    closetcpsvr(ntripc.tcp)


def discon_ntripc(ntripc, i):
    """
    Disconnect NTRIP-caster connection.

    :param ntripc_t ntripc: NTRIP caster
    :param int i: index
    """
    discontcp(ntripc.tcp.cli[i], _G.ticonnect)
    ntripc.con[i].buff = bytearray()
    ntripc.con[i].state = 0


def send_srctbl(ntripc, sock):
    """
    Send NTRIP source table.

    :param ntripc_t ntripc: NTRIP caster
    :param socket_t sock: socket
    """
    srctbl = "STR;%s;%s\r\n%s\r\n" % (ntripc.mntpnt, ntripc.srctbl, NTRIP_RSP_TBLEND)
    head = (
        NTRIP_RSP_SRCTBL.decode()
        + "Server: %s %s %s\r\n" % ("RTKLIB", VER_RTKLIB, PATCH_LEVEL)
        + "Date: %s UTC\r\n" % time2str(timeget(), 0)
        + "Connection: close\r\nContent-Type: text/plain\r\n"
        + "Content-Length: %d\r\n\r\n" % len(srctbl)
    )
    send_nb(sock, head.encode("latin-1"))
    send_nb(sock, srctbl.encode("latin-1"))


def rsp_ntripc(ntripc, i):
    """
    Test NTRIP client request.

    :param ntripc_t ntripc: NTRIP caster
    :param int i: index
    """
    con = ntripc.con[i]
    b = bytes(con.buff)
    if len(b) >= NTRIP_MAXRSP - 1:
        discon_ntripc(ntripc, i)
        return
    p = b.find(b"GET")
    q = b.find(b"\r\n", p) if p >= 0 else -1
    q = b.find(b"User-Agent:", q) if q >= 0 else -1
    if p < 0 or q < 0 or b.find(b"\r\n", q) < 0:
        tracet(2, "rsp_ntripc_c: NTRIP request error\n")
        discon_ntripc(ntripc, i)
        return
    f = b[p:].split()
    if len(f) < 3 or f[2] not in (b"HTTP/1.0", b"HTTP/1.1"):
        discon_ntripc(ntripc, i)
        return
    url = f[1].decode("latin-1")[:255]
    mntpnt = url[url.find("/") + 1 :] if "/" in url else ""
    if not mntpnt or mntpnt != ntripc.mntpnt:
        send_srctbl(ntripc, ntripc.tcp.cli[i].sock)
        discon_ntripc(ntripc, i)
        return
    if ntripc.passwd:
        user_pwd = (
            "Authorization: Basic %s\r\n"
            % encbase64(("%s:%s" % (ntripc.user, ntripc.passwd)).encode("latin-1"))
        ).encode("latin-1")
        k = b.find(b"Authorization:")
        if k < 0 or not b[k:].startswith(user_pwd):
            send_nb(ntripc.tcp.cli[i].sock, NTRIP_RSP_UNAUTH)
            discon_ntripc(ntripc, i)
            return
    send_nb(ntripc.tcp.cli[i].sock, NTRIP_RSP_OK_CLI)
    con.state = 1
    con.mntpnt = mntpnt


def wait_ntripc(ntripc, msg):
    """
    Handle NTRIP client connect request.

    :param ntripc_t ntripc: NTRIP caster
    :param str msg: message text
    """
    ntripc.state = ntripc.tcp.svr.state
    if not waittcpsvr(ntripc.tcp, msg):
        return
    for i in range(MAXCLI):
        if ntripc.tcp.cli[i].state != 2 or ntripc.con[i].state:
            continue
        # disconnect client without valid request within timeout
        if _tdiff(tickget(), ntripc.tcp.cli[i].tact) > NTRIP_TOREQ:
            tracet(2, "wait_ntripc: request timeout i=%d\n" % i)
            discon_ntripc(ntripc, i)
            continue
        data, err = recv_nb(
            ntripc.tcp.cli[i].sock, NTRIP_MAXRSP - len(ntripc.con[i].buff) - 1
        )
        if data == -1:
            if err:
                tracet(2, "wait_ntripc: recv error err=%d\n" % err)
            discon_ntripc(ntripc, i)
            continue
        if not data:
            continue
        ntripc.con[i].buff += data
        rsp_ntripc(ntripc, i)


def readntripc(ntripc, n, msg):
    """
    Read NTRIP-caster.

    :param ntripc_t ntripc: NTRIP caster
    :param int n: number of items
    :param str msg: message text
    :return: data read
    :rtype: bytes
    """
    wait_ntripc(ntripc, msg)
    for i in range(MAXCLI):
        if not ntripc.con[i].state:
            continue
        data, err = recv_nb(ntripc.tcp.cli[i].sock, n)
        if data == -1:
            if err:
                tracet(2, "readntripc: recv error i=%d err=%d\n" % (i, err))
            discon_ntripc(ntripc, i)
        elif data:
            ntripc.tcp.cli[i].tact = tickget()
            return data
    return b""


def writentripc(ntripc, buff, msg):
    """
    Write NTRIP-caster.

    :param ntripc_t ntripc: NTRIP caster
    :param bytes buff: data buffer
    :param str msg: message text
    :return: number of bytes written
    :rtype: int
    """
    wait_ntripc(ntripc, msg)
    ns = 0
    for i in range(MAXCLI):
        if not ntripc.con[i].state:
            continue
        ns, err = send_nb(ntripc.tcp.cli[i].sock, buff)
        if ns < len(buff):
            if err:
                tracet(2, "writentripc: send error i=%d err=%d\n" % (i, err))
            discon_ntripc(ntripc, i)
        else:
            ntripc.tcp.cli[i].tact = tickget()
    return ns


def statentripc(ntripc):
    """
    Get state NTRIP-caster.

    :param ntripc_t ntripc: NTRIP caster
    :return: state (-1: error, 0: close, 1: wait, 2: connect, 3: active)
    """
    return ntripc.state if ntripc else 0


def statexntripc(ntripc, msg):
    """
    Get extended state NTRIP-caster.

    :param ntripc_t ntripc: NTRIP caster
    :param str msg: message text
    :return: state (-1: error, 0: close, 1: wait, 2: connect, 3: active)
    """
    state = ntripc.state if ntripc else 0
    msg.s = "ntripc:\n  state   = %d\n" % state
    if not state:
        return 0
    msg.s += (
        "  type    = %d\n  mntpnt  = %s\n  user    = %s\n  passwd  = %s\n"
        "  srctbl  = %s\n  svr:\n"
        % (ntripc.type, ntripc.mntpnt, ntripc.user, ntripc.passwd, ntripc.srctbl)
    )
    msg.s += statextcp(ntripc.tcp.svr)
    for i, c in enumerate(ntripc.tcp.cli):
        if c.state:
            msg.s += "  cli#%d:\n" % i + statextcp(c)
            msg.s += "    mntpnt= %s\n    nb    = %d\n" % (
                ntripc.con[i].mntpnt,
                len(ntripc.con[i].buff),
            )
    return state


# udp -------------------------------------------------------------------------
class udp_t:
    """UDP control."""

    def __init__(self):
        self.state = 0
        self.type = 0
        self.port = 0
        self.saddr = ""
        self.addr = None
        self.sock = None


def genudp(type_, port, saddr, msg):
    """
    Generate UDP socket.

    :param int type_: 0: server, 1: client
    :param int port: port number
    :param str saddr: server address
    :param str msg: message text
    :return: UDP control, or None on error
    :rtype: udp_t or None
    """
    udp = udp_t()
    udp.state = 2
    udp.type = type_
    udp.port = port
    udp.saddr = saddr
    try:
        udp.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    except OSError as err:
        msg.s = "socket error (%d)" % _errno(err)
        return None
    try:
        udp.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, _G.buffsize)
        udp.sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, _G.buffsize)
    except OSError:
        msg.s = "sockopt error: bufsiz"
    if not type_:
        try:
            if not sys.platform.startswith("win"):
                udp.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            udp.sock.bind(("", port))
        except OSError as err:
            msg.s = "bind error (%d): %d" % (_errno(err), port)
            udp.sock.close()
            return None
    else:
        if saddr == "255.255.255.255":
            try:
                udp.sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            except OSError:
                msg.s = "sockopt error: broadcast"
        try:
            udp.addr = (socket.gethostbyname(saddr), port)
        except OSError:
            msg.s = "address error (%s)" % saddr
            udp.sock.close()
            return None
    return udp


def openudpsvr(path, msg):
    """
    Open UDP server.

    :param str path: path
    :param str msg: message text
    :return: UDP server, or None on error
    :rtype: udp_t or None
    """
    _, sport, *_ = decodetcppath(path)
    port = _sscanf_int(sport)
    if port is None:
        msg.s = "port error: %s" % sport
        return None
    return genudp(0, port, "", msg)


def closeudpsvr(udpsvr):
    """
    Close UDP server.

    :param udp_t udpsvr: UDP server
    """
    udpsvr.sock.close()


def readudpsvr(udpsvr, n, msg):  # pylint: disable=unused-argument
    """
    Read UDP server.

    :param udp_t udpsvr: UDP server
    :param int n: number of items
    :param str msg: message text
    :return: data read
    :rtype: bytes
    """
    try:
        r, _, _ = select.select([udpsvr.sock], [], [], 0)
        if not r:
            return b""
        return udpsvr.sock.recvfrom(n)[0]
    except OSError:
        return b""


def stateudpsvr(udpsvr):
    """
    Get state UDP server.

    :param udp_t udpsvr: UDP server
    :return: state (-1: error, 0: close, 1: wait, 2: connect, 3: active)
    """
    return udpsvr.state if udpsvr else 0


def statexudpsvr(udpsvr, msg):
    """
    Get extended state UDP server.

    :param udp_t udpsvr: UDP server
    :param str msg: message text
    :return: state (-1: error, 0: close, 1: wait, 2: connect, 3: active)
    """
    state = udpsvr.state if udpsvr else 0
    msg.s = "udpsvr:\n  state   = %d\n" % state
    if not state:
        return 0
    msg.s += "  type    = %d\n  sock    = %d\n  port    = %d\n" % (
        udpsvr.type,
        udpsvr.sock.fileno(),
        udpsvr.port,
    )
    return state


def openudpcli(path, msg):
    """
    Open UDP client.

    :param str path: path
    :param str msg: message text
    :return: UDP client, or None on error
    :rtype: udp_t or None
    """
    saddr, sport, *_ = decodetcppath(path)
    port = _sscanf_int(sport)
    if port is None:
        msg.s = "port error: %s" % sport
        return None
    return genudp(1, port, saddr, msg)


def closeudpcli(udpcli):
    """
    Close UDP client.

    :param udp_t udpcli: UDP client
    """
    udpcli.sock.close()


def writeudpcli(udpcli, buff, msg):  # pylint: disable=unused-argument
    """
    Write UDP client.

    :param udp_t udpcli: UDP client
    :param bytes buff: data buffer
    :param str msg: message text
    :return: number of bytes written (-1: error)
    :rtype: int
    """
    try:
        return udpcli.sock.sendto(buff, udpcli.addr)
    except OSError:
        return -1


def stateudpcli(udpcli):
    """
    Get state UDP client.

    :param udp_t udpcli: UDP client
    :return: state (-1: error, 0: close, 1: wait, 2: connect, 3: active)
    """
    return udpcli.state if udpcli else 0


def statexudpcli(udpcli, msg):
    """
    Get extended state UDP client.

    :param udp_t udpcli: UDP client
    :param str msg: message text
    :return: state (-1: error, 0: close, 1: wait, 2: connect, 3: active)
    """
    state = udpcli.state if udpcli else 0
    msg.s = "udpsvr:\n  state   = %d\n" % state
    if not state:
        return 0
    msg.s += "  type    = %d\n  sock    = %d\n  addr    = %s\n  port    = %d\n" % (
        udpcli.type,
        udpcli.sock.fileno(),
        udpcli.saddr,
        udpcli.port,
    )
    return state


# ftp / http ---------------------------------------------------------------------
class ftp_t:
    """FTP/HTTP download control."""

    def __init__(self):
        self.state = 0
        self.proto = 0
        self.error = 0
        self.addr = self.file = self.user = self.passwd = self.local = ""  # nosec B105
        self.topts = [0, 3600, 0, 0]
        self.tnext = gtime_t()
        self.thread = None


def decodeftppath(path):
    """
    Split a download path.

    The path is [user[:passwd]@]addr/path[::T=poff,tint,toff,tretry].

    :param str path: path
    :return: (address, file, user, password, time options)
    :rtype: tuple
    """
    user = passwd = ""  # nosec B105
    topts = [0, 3600, 0, 0]
    buff = path
    p = buff.find("/")
    if p >= 0:
        file = buff[p + 1 :]
        q = file.find("::")
        if q >= 0:
            opts = file[q + 2 :]
            file = file[:q]
            if opts.startswith("T="):
                for k, v in enumerate(opts[2:].split(",")[:4]):
                    iv = _sscanf_int(v)
                    if iv is None:
                        break
                    topts[k] = iv
        buff = buff[:p]
    else:
        file = ""
    at = buff.rfind("@")
    if at >= 0:
        up = buff[:at]
        buff = buff[at + 1 :]
        q = up.find(":")
        if q >= 0:
            passwd = up[q + 1 :]
            up = up[:q]
        user = up
    return buff, file, user, passwd, topts


def nextdltime(topts, stat):
    """
    Next download time.

    :param list topts: download time options {poff,tint,toff,tretry} (s)
    :param int stat: download status (0: retry)
    :return: time of the next download
    :rtype: gtime_t
    """
    t = utc2gpst(timeget())
    tow, week = time2gpst(t)
    if stat == 0 and topts[3] > 0:
        tow = (math.floor((tow - topts[2]) / topts[3]) + 1.0) * topts[3] + topts[2]
        return gpst2time(week, tow)
    tint = 3600 if topts[1] <= 0 else topts[1]
    tow = (math.floor((tow - topts[2]) / tint) + 1.0) * tint + topts[2]
    return gpst2time(week, tow)


def ftpthread(ftp):
    """
    Download thread of an FTP/HTTP stream.

    :param ftp_t ftp: FTP/HTTP download control
    """
    import urllib.request

    if not _G.localdir:
        tracet(2, "no local directory\n")
        ftp.error = 11
        ftp.state = 3
        return
    t = timeadd(utc2gpst(timeget()), ftp.topts[0])
    _, remote = reppath(ftp.file, t, "", "")
    base = remote[remote.rfind("/") + 1 :]
    local = os.path.join(_G.localdir, base)
    tmpfile = local
    root, ext = os.path.splitext(local)
    if ext in (".z", ".gz", ".zip", ".Z", ".GZ", ".ZIP"):
        tmpfile = root
    if os.path.exists(tmpfile):
        ftp.local = tmpfile
        ftp.state = 2
        return
    proto = "http" if ftp.proto else "ftp"
    if ftp.proto == 0 and ftp.user:
        url = "ftp://%s:%s@%s/%s" % (ftp.user, ftp.passwd, ftp.addr, remote)
    else:
        url = "%s://%s/%s" % (proto, ftp.addr, remote)
    handlers = []
    if _G.proxyaddr:
        handlers.append(urllib.request.ProxyHandler({proto: "http://" + _G.proxyaddr}))
    try:
        opener = urllib.request.build_opener(*handlers)
        with opener.open(url, timeout=FTP_TIMEOUT) as r, open(local, "wb") as f:
            f.write(r.read())
    except Exception as err:  # pylint: disable=broad-exception-caught
        tracet(
            2,
            "download error: url=%s://%s/%s err=%s\n" % (proto, ftp.addr, remote, err),
        )
        try:
            os.remove(local)
        except OSError:
            pass
        ftp.error = 8
        ftp.state = 3
        return
    if ext in (".z", ".gz", ".zip", ".Z", ".GZ", ".ZIP"):
        stat, unc = rtk_uncompress(local)
        if stat > 0:
            os.remove(local)
            local = unc
        else:
            ftp.error = 12
            ftp.state = 3
            return
    ftp.local = local
    ftp.state = 2


def openftp(path, type_, msg):
    """
    Open FTP.

    :param str path: path
    :param int type_: 0: FTP, 1: HTTP
    :param str msg: message text
    :return: download control
    :rtype: ftp_t
    """
    msg.s = ""
    ftp = ftp_t()
    ftp.proto = type_
    ftp.addr, ftp.file, ftp.user, ftp.passwd, ftp.topts = decodeftppath(path)
    ftp.tnext = timeadd(timeget(), 10.0)
    return ftp


def closeftp(ftp):  # pylint: disable=unused-argument
    """
    Close FTP.

    :param ftp_t ftp: FTP/HTTP download control
    """
    return


def readftp(ftp, n, msg):
    """
    Read FTP.

    :param ftp_t ftp: FTP/HTTP download control
    :param int n: number of items
    :param str msg: message text
    :return: path of the downloaded file, followed by CR LF
    :rtype: bytes
    """
    t = utc2gpst(timeget())
    if timediff(t, ftp.tnext) < 0.0:
        return b""
    if ftp.state <= 0:
        ftp.state = 1
        msg.s = "%s://%s" % ("http" if ftp.proto else "ftp", ftp.addr)
        ftp.thread = threading.Thread(target=ftpthread, args=(ftp,), daemon=True)
        ftp.thread.start()
    if ftp.state <= 1:
        return b""
    if ftp.state == 3:
        msg.s = "%s error (%d)" % ("http" if ftp.proto else "ftp", ftp.error)
        ftp.tnext = nextdltime(ftp.topts, 0)
        ftp.state = 0
        return b""
    data = ftp.local.encode()[:n] + b"\r\n"
    ftp.tnext = nextdltime(ftp.topts, 1)
    ftp.state = 0
    msg.s = ""
    return data


def stateftp(ftp):
    """
    Get state FTP.

    :param ftp_t ftp: FTP/HTTP download control
    :return: state (0: close, 2: wait, 3: active)
    :rtype: int
    """
    return 0 if not ftp else (2 if ftp.state == 0 else (3 if ftp.state <= 2 else -1))


def statexftp(ftp, msg):  # pylint: disable=unused-argument
    """
    Get extended state FTP.

    :param ftp_t ftp: FTP/HTTP download control
    :param str msg: message text
    :return: state (-1: error, 0: close, 1: wait, 2: connect, 3: active)
    """
    return stateftp(ftp)


# memory buffer -------------------------------------------------------------------
class membuf_t:
    """
    Memory buffer control.

    :param int size: buffer size (bytes)
    """

    def __init__(self, size):
        self.state = 1
        self.wp = self.rp = 0
        self.bufsize = size
        self.buf = bytearray(size)
        self.lock = threading.Lock()


def openmembuf(path, msg):
    """
    Open memory buffer.

    :param str path: path
    :param str msg: message text
    :return: memory buffer, or None on error
    :rtype: membuf_t or None
    """
    size = _sscanf_int(path) if path else None
    membuf = membuf_t(size or DEFAULT_MEMBUF_SIZE)
    msg.s = "membuf sizebuf=%d" % membuf.bufsize
    return membuf


def closemembuf(membuf):  # pylint: disable=unused-argument
    """
    Close memory buffer.

    :param membuf_t membuf: memory buffer
    """
    return


def readmembuf(membuf, n, msg):  # pylint: disable=unused-argument
    """
    Read memory buffer.

    :param membuf_t membuf: memory buffer
    :param int n: number of items
    :param str msg: message text
    :return: data read
    :rtype: bytes
    """
    if not membuf:
        return b""
    with membuf.lock:
        out = bytearray()
        i = membuf.rp
        while i != membuf.wp and len(out) < n:
            out.append(membuf.buf[i])
            i += 1
            if i >= membuf.bufsize:
                i = 0
        membuf.rp = i
    return bytes(out)


def writemembuf(membuf, buff, msg):
    """
    Write memory buffer.

    :param membuf_t membuf: memory buffer
    :param bytes buff: data buffer
    :param str msg: message text
    :return: number of bytes written
    :rtype: int
    """
    if not membuf:
        return 0
    with membuf.lock:
        for i, b in enumerate(buff):
            membuf.buf[membuf.wp] = b
            membuf.wp += 1
            if membuf.wp >= membuf.bufsize:
                membuf.wp = 0
            if membuf.wp == membuf.rp:
                msg.s = "mem-buffer overflow"
                membuf.state = -1
                return i + 1
    return len(buff)


def statemembuf(membuf):
    """
    Get state memory buffer.

    :param membuf_t membuf: memory buffer
    :return: state (-1: error, 0: close, 1: wait, 2: connect, 3: active)
    """
    return membuf.state if membuf else 0


def statexmembuf(membuf, msg):
    """
    Get extended state memory buffer.

    :param membuf_t membuf: memory buffer
    :param str msg: message text
    :return: state (-1: error, 0: close, 1: wait, 2: connect, 3: active)
    """
    state = membuf.state if membuf else 0
    msg.s = "membuf:\n  state   = %d\n" % state
    if not state:
        return 0
    msg.s += "  buffsize= %d\n  wp      = %d\n  rp      = %d\n" % (
        membuf.bufsize,
        membuf.wp,
        membuf.rp,
    )
    return state


# public api -------------------------------------------------------------------------
_OPEN = {
    STR_SERIAL: openserial,
    STR_FILE: openfile,
    STR_TCPSVR: lambda p, m, msg: opentcpsvr(p, msg),
    STR_TCPCLI: lambda p, m, msg: opentcpcli(p, msg),
    STR_NTRIPSVR: lambda p, m, msg: openntrip(p, 0, msg),
    STR_NTRIPCLI: lambda p, m, msg: openntrip(p, 1, msg),
    STR_NTRIPCAS: lambda p, m, msg: openntripc(p, msg),
    STR_UDPSVR: lambda p, m, msg: openudpsvr(p, msg),
    STR_UDPCLI: lambda p, m, msg: openudpcli(p, msg),
    STR_MEMBUF: lambda p, m, msg: openmembuf(p, msg),
    STR_FTP: lambda p, m, msg: openftp(p, 0, msg),
    STR_HTTP: lambda p, m, msg: openftp(p, 1, msg),
}
_CLOSE = {
    STR_SERIAL: closeserial,
    STR_FILE: closefile,
    STR_TCPSVR: closetcpsvr,
    STR_TCPCLI: closetcpcli,
    STR_NTRIPSVR: closentrip,
    STR_NTRIPCLI: closentrip,
    STR_NTRIPCAS: closentripc,
    STR_UDPSVR: closeudpsvr,
    STR_UDPCLI: closeudpcli,
    STR_MEMBUF: closemembuf,
    STR_FTP: closeftp,
    STR_HTTP: closeftp,
}
_READ = {
    STR_SERIAL: readserial,
    STR_FILE: readfile,
    STR_TCPSVR: readtcpsvr,
    STR_TCPCLI: readtcpcli,
    STR_NTRIPSVR: readntrip,
    STR_NTRIPCLI: readntrip,
    STR_NTRIPCAS: readntripc,
    STR_UDPSVR: readudpsvr,
    STR_MEMBUF: readmembuf,
    STR_FTP: readftp,
    STR_HTTP: readftp,
}
_WRITE = {
    STR_SERIAL: writeserial,
    STR_FILE: writefile,
    STR_TCPSVR: writetcpsvr,
    STR_TCPCLI: writetcpcli,
    STR_NTRIPSVR: writentrip,
    STR_NTRIPCLI: writentrip,
    STR_NTRIPCAS: writentripc,
    STR_UDPCLI: writeudpcli,
    STR_MEMBUF: writemembuf,
}
_STATE = {
    STR_SERIAL: stateserial,
    STR_FILE: statefile,
    STR_TCPSVR: statetcpsvr,
    STR_TCPCLI: statetcpcli,
    STR_NTRIPSVR: statentrip,
    STR_NTRIPCLI: statentrip,
    STR_NTRIPCAS: statentripc,
    STR_UDPSVR: stateudpsvr,
    STR_UDPCLI: stateudpcli,
    STR_MEMBUF: statemembuf,
    STR_FTP: stateftp,
    STR_HTTP: stateftp,
}
_STATEX = {
    STR_SERIAL: statexserial,
    STR_FILE: statexfile,
    STR_TCPSVR: statextcpsvr,
    STR_TCPCLI: statextcpcli,
    STR_NTRIPSVR: statexntrip,
    STR_NTRIPCLI: statexntrip,
    STR_NTRIPCAS: statexntripc,
    STR_UDPSVR: statexudpsvr,
    STR_UDPCLI: statexudpcli,
    STR_MEMBUF: statexmembuf,
    STR_FTP: statexftp,
    STR_HTTP: statexftp,
}


def strinitcom():
    """Initialize the stream environment (nothing to do in Python)."""
    tracet(3, "strinitcom:\n")


def strinit(stream):
    """
    Initialize a stream.

    :param stream_t stream: stream
    """
    tracet(3, "strinit:\n")
    stream.__init__()  # pylint: disable=unnecessary-dunder-call


def stropen(stream, type_, mode, path):
    """
    Open a stream.

    :param stream_t stream: stream
    :param int type_: stream type (``STR_???``)
    :param int mode: stream mode (``STR_MODE_???``)
    :param str path: stream path
    :return: status (0: error, 1: ok)
    :rtype: int
    """
    tracet(3, "stropen: type=%d mode=%d path=%s\n" % (type_, mode, path))
    stream.type = type_
    stream.mode = mode
    stream.path = path
    stream.inb = stream.inr = stream.outb = stream.outr = 0
    stream.tick_i = stream.tick_o = tickget()
    stream.inbt = stream.outbt = 0
    stream.msg.s = ""
    stream.port = None
    fn = _OPEN.get(type_)
    if fn is None:
        stream.state = 0
        return 1
    stream.port = fn(path, mode, stream.msg)
    stream.state = -1 if stream.port is None else 1
    return 1 if stream.port is not None else 0


def strclose(stream):
    """
    Close a stream.

    :param stream_t stream: stream
    """
    tracet(3, "strclose: type=%d mode=%d\n" % (stream.type, stream.mode))
    with stream.lock:
        if stream.port is not None:
            fn = _CLOSE.get(stream.type)
            if fn:
                fn(stream.port)
        else:
            trace(3, "no port to close stream: type=%d\n" % stream.type)
        stream.type = stream.mode = stream.state = 0
        stream.inr = stream.outr = 0
        stream.path = ""
        stream.msg.s = ""
        stream.port = None


def strsync(stream1, stream2):
    """
    Synchronize the time of two file replay streams.

    :param stream_t stream1: stream 1
    :param stream_t stream2: stream 2
    """
    if stream1.type != STR_FILE or stream2.type != STR_FILE:
        return
    if stream1.port and stream2.port:
        syncfile(stream1.port, stream2.port)


def strlock(stream):
    """
    Lock a stream.

    :param stream_t stream: stream
    """
    stream.lock.acquire()


def strunlock(stream):
    """
    Unlock a stream.

    :param stream_t stream: stream
    """
    stream.lock.release()


def strread(stream, n):
    """
    Read from a stream (without blocking).

    :param stream_t stream: stream
    :param int n: maximum number of bytes
    :return: data read
    :rtype: bytes
    """
    tick = tickget()
    if not stream.mode & STR_MODE_R or stream.port is None:
        return b""
    with stream.lock:
        fn = _READ.get(stream.type)
        if fn is None:
            return b""
        data = fn(stream.port, n, stream.msg) or b""
        if data:
            stream.inb += len(data)
            stream.tact = tick
        tt = _tdiff(tick, stream.tick_i)
        if tt >= _G.tirate:
            stream.inr = int((stream.inb - stream.inbt) * 8 / (tt * 0.001))
            stream.tick_i = tick
            stream.inbt = stream.inb
    return bytes(data)


def strwrite(stream, buff):
    """
    Write to a stream (without blocking).

    :param stream_t stream: stream unsinged
    :param bytes buff: data buffer
    :return: status (0: error, 1: ok)
    :rtype: int
    """
    tick = tickget()
    if not stream.mode & STR_MODE_W or stream.port is None:
        return 0
    with stream.lock:
        fn = _WRITE.get(stream.type)
        if fn is None:
            return 0
        ns = fn(stream.port, bytes(buff), stream.msg)
        if ns > 0:
            stream.outb += ns
            stream.tact = tick
        tt = _tdiff(tick, stream.tick_o)
        if tt > _G.tirate:
            stream.outr = int((stream.outb - stream.outbt) * 8 / (tt * 0.001))
            stream.tick_o = tick
            stream.outbt = stream.outb
    return ns


def strstat(stream, msg=None):
    """
    Get the stream status.

    :param stream_t stream: stream
    :param msg: list that receives the status message as its first item (None: no
        output)
    :type msg: list or None
    :return: status (-1: error, 0: close, 1: wait, 2: connect, 3: active)
    :rtype: int
    """
    with stream.lock:
        if msg is not None:
            msg[:] = [stream.msg.s[: MAXSTRMSG - 1]]
        if stream.port is None:
            return stream.state
        fn = _STATE.get(stream.type)
        if fn is None:
            return 0
        state = fn(stream.port)
        if state == 2 and _tdiff(tickget(), stream.tact) <= TINTACT:
            state = 3
    return state


def strstatx(stream):
    """
    Get the extended stream status.

    :param stream_t stream: stream
    :return: (state, message)
    :rtype: tuple
    """
    with stream.lock:
        if stream.port is None:
            return stream.state, ""
        fn = _STATEX.get(stream.type)
        if fn is None:
            return 0, ""
        m = _Msg()
        state = fn(stream.port, m)
        if state == 2 and _tdiff(tickget(), stream.tact) <= TINTACT:
            state = 3
    return state, m.s


def strsum(stream):
    """
    Get the stream statistics.

    :param stream_t stream: stream
    :return: (input bytes, input rate (bps), output bytes, output rate (bps))
    :rtype: tuple
    """
    with stream.lock:
        return stream.inb, stream.inr, stream.outb, stream.outr


def strsetopt(opt):
    """
    Set the global stream options.

    :param list opt: {inactive timeout (ms), reconnect interval (ms), rate averaging
        time (ms), buffer size (bytes), file swap margin (s)}
    """
    tracet(3, "strsetopt: opt=%s\n" % " ".join("%d" % v for v in opt))
    _G.toinact = 1000 if 0 < opt[0] < 1000 else opt[0]
    _G.ticonnect = 1000 if opt[1] < 1000 else opt[1]
    _G.tirate = 100 if opt[2] < 100 else opt[2]
    _G.buffsize = 4096 if opt[3] < 4096 else opt[3]
    _G.fswapmargin = 0 if opt[4] < 0 else opt[4]


def strsettimeout(stream, toinact, tirecon):
    """
    Set the timeouts of a TCP or NTRIP client stream.

    :param stream_t stream: stream (STR_TCPCLI,STR_NTRIPCLI,STR_NTRIPSVR)
    :param int toinact: inactive timeout (ms) (0: no timeout)
    :param int tirecon: reconnect interval (ms) (0: no reconnect)
    """
    if stream.type == STR_TCPCLI:
        tcpcli = stream.port
    elif stream.type in (STR_NTRIPCLI, STR_NTRIPSVR):
        tcpcli = stream.port.tcp if stream.port else None
    else:
        return
    if tcpcli is None:
        return
    tcpcli.toinact = toinact
    tcpcli.tirecon = tirecon


def strsetdir(dir_):
    """
    Set the local directory for FTP/HTTP downloads.

    :param str dir_: directory for download files
    """
    _G.localdir = dir_


def strsetproxy(addr):
    """
    Set the HTTP/NTRIP proxy address.

    :param str addr: http/NTRIP proxy address <address>:<port>
    """
    _G.proxyaddr = addr


def strgettime(stream):
    """
    Get the stream time (start time of a file replay, otherwise the current time).

    :param stream_t stream: stream
    :return: time (GPST)
    :rtype: gtime_t
    """
    if stream.type == STR_FILE and stream.mode & STR_MODE_R and stream.port:
        return timeadd(stream.port.time, stream.port.start)
    return utc2gpst(timeget())


def strsendnmea(stream, sol):
    """
    Send an NMEA GGA request.

    :param stream_t stream: stream
    :param sol_t sol: solution
    """
    from pyrtklib.rtklib.solution import (
        outnmea_gga,
    )

    tracet(3, "strsendnmea: rr=%.3f %.3f %.3f\n" % (sol.rr[0], sol.rr[1], sol.rr[2]))
    buff = outnmea_gga(sol)
    if isinstance(buff, str):
        buff = buff.encode("latin-1")
    strwrite(stream, buff)


def gen_hex(msg):
    """
    Generate general hex message.

    :param str msg: hexadecimal text
    :return: message bytes
    :rtype: bytes
    """
    out = bytearray()
    for a in msg.split(" ")[:256]:
        if not a:
            continue
        try:
            out.append(int(a, 16) & 0xFF)
        except ValueError:
            k = 0
            while k < len(a) and a[k] in "0123456789abcdefABCDEF":
                k += 1
            if k:
                out.append(int(a[:k], 16) & 0xFF)
    return bytes(out)


def set_brate(stream, brate):
    """
    Set bitrate.

    :param stream_t stream: stream
    :param int brate: bit rate (bps)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    if stream.type != STR_SERIAL:
        return 0
    type_, mode, path = stream.type, stream.mode, stream.path
    p = path.find(":")
    if p < 0:
        path = path + ":%d" % brate
    else:
        q = path.find(":", p + 1)
        path = path[:p] + ":%d" % brate + (path[q:] if q >= 0 else "")
    strclose(stream)
    return stropen(stream, type_, mode, path)


def _gen_rcv(kind, msg):
    """receiver command generators (ublox/skytraq/nvs modules when available)"""
    try:
        if kind == "UBX":
            from pyrtklib.rtklib.rcv.ublox import (
                gen_ubx as fn,
            )
        elif kind == "STQ":
            from pyrtklib.rtklib.rcv.skytraq import (
                gen_stq as fn,
            )
        else:
            from pyrtklib.rtklib.rcv.nvs import (
                gen_nvs as fn,
            )
    except ImportError:
        tracet(2, "strsendcmd: %s command generator not available\n" % kind)
        return b""
    return fn(msg)


def strsendcmd(stream, cmd):
    """
    Send receiver commands, one per line (!WAIT, !BRATE, !UBX, !STQ, !NVS and !HEX are
    special).

    :param stream_t stream: stream
    :param str cmd: receiver command strings
    """
    tracet(3, "strsendcmd: cmd=%s\n" % cmd)
    for msg in cmd.replace("\r", "\n").split("\n"):
        if not msg or msg[0] == "#":
            continue
        if msg[0] == "!":
            if msg[1:5] == "WAIT":
                ms = _sscanf_int(msg[5:]) if msg[5:].strip() else None
                ms = 100 if ms is None else min(ms, 3000)
                _time.sleep(ms / 1000.0)
            elif msg[1:6] == "BRATE":
                b = _sscanf_int(msg[6:]) if msg[6:].strip() else None
                set_brate(stream, 115200 if b is None else b)
                _time.sleep(0.5)
            elif msg[1:4] in ("UBX", "STQ", "NVS"):
                buff = _gen_rcv(msg[1:4], msg[4:])
                if buff:
                    strwrite(stream, buff)
            elif msg[1:4] == "HEX":
                buff = gen_hex(msg[4:])
                if buff:
                    strwrite(stream, buff)
        else:
            strwrite(stream, (msg + "\r\n").encode("latin-1"))


__all__ = [
    n
    for n in dir()
    if n.startswith("str") or n in ("stream_t", "decodetcppath", "decodeftppath")
]
