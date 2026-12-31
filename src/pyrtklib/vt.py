"""
vt.py : virtual console (local terminal or telnet socket)

Python port of RTKLIB app/consapp/rtkrcv/vt.c (rtklibexplorer 2.5.1).
Copyright (C) 2015 by T.TAKASU, All rights reserved. (BSD-2-Clause)
See LICENSE.md.

Differences from C (platform only):
  - sock is a socket object (None/0: local device) instead of an int fd.
  - The local console uses /dev/tty (or dev) in raw mode on POSIX, and the
    Windows console through msvcrt, where the arrow keys are mapped to the
    same ESC [ A/B/C/D sequences and Ctrl-C (delivered as SIGINT) is a break.
  - If no terminal can be opened, stdin/stdout are used without echo control.
"""

import os
import select
import sys

from pyrtklib.rtklib.rtkcmn import trace

MAXBUFF = 4096
MAXHIST = 256
DEF_DEV = "/dev/tty"

C_DEL = "\x7f"
C_ESC = "\x1b"
C_CTRC = "\x03"
C_CTRD = "\x04"
C_ECHO = 1
C_SUPPGA = 3
C_BRK = 243
C_IP = 244
C_EC = 247
C_EL = 248
C_WILL = 251
C_WONT = 252
C_DO = 253
C_DONT = 254
C_IAC = 255

try:
    import msvcrt  # type: ignore
except ImportError:  # POSIX
    msvcrt = None
try:
    import termios  # type: ignore
except ImportError:  # Windows
    termios = None

# break request set by the SIGINT handler while the Windows console is active
sigbrk = [0]


class vt_t:
    """Virtual console type."""

    def __init__(self):
        self.state = 0
        self.type = 0  # 0:dev, 1:telnet
        self.kind = ""  # 'tty', 'win', 'stdio', 'sock'
        self.fd = -1
        self.sock = None
        self.n = 0
        self.nesc = 0
        self.cur = 0
        self.cur_h = 0
        self.brk = 0
        self.blind = 0
        self.tio = None
        self.buff = [""] * MAXBUFF
        self.esc = [""] * 8
        self.hist = [None] * MAXHIST
        self.logfp = None
        self.pend = []  # pending translated characters (Windows keys)


def _write(vt, s):
    """raw write of a str; returns 1:ok, 0:error"""
    data = s.encode("latin-1", "replace")
    try:
        if vt.kind == "sock":
            vt.sock.sendall(data)
        elif vt.kind == "tty":
            os.write(vt.fd, data)
        else:
            sys.stdout.write(s)
            sys.stdout.flush()
    except OSError:
        return 0
    return 1


def vt_open(sock, dev):
    """
    Open a virtual console.

    :param socket sock: socket (None: use the device)
    :param str dev: device ("": standard tty)
    :return: virtual console, or None on error
    :rtype: vt_t or None
    """
    trace(3, "vt_open: sock=%s dev=%s\n" % (sock, dev))
    vt = vt_t()
    if not sock:
        if termios is not None:
            try:
                vt.fd = os.open(dev if dev else DEF_DEV, os.O_RDWR)
                vt.kind = "tty"
            except OSError:
                if dev:
                    return None
                vt.kind = "stdio"
            if vt.kind == "tty":
                try:  # set terminal mode echo-off (C: tcsetattr with tio={0})
                    vt.tio = termios.tcgetattr(vt.fd)
                    raw = termios.tcgetattr(vt.fd)
                    raw[0] = raw[1] = raw[3] = 0
                    raw[6][termios.VMIN] = 0
                    raw[6][termios.VTIME] = 0
                    termios.tcsetattr(vt.fd, termios.TCSANOW, raw)
                except termios.error:
                    vt.tio = None
        elif msvcrt is not None and not dev:
            vt.kind = "win"
        else:
            vt.kind = "stdio"
    else:
        vt.type = 1
        vt.kind = "sock"
        vt.sock = sock
        mode = bytes([C_IAC, C_WILL, C_SUPPGA, C_IAC, C_WILL, C_ECHO])
        try:
            sock.sendall(mode)
        except OSError:
            return None
    vt.state = 1
    return vt


def vt_close(vt):
    """
    Close a virtual console.

    :param vt_t vt: virtual console
    """
    trace(3, "vt_close:\n")
    if vt is None:
        return
    if vt.kind == "tty":
        if vt.tio is not None:
            try:
                termios.tcsetattr(vt.fd, termios.TCSANOW, vt.tio)
            except (OSError, termios.error):
                pass
        try:
            os.close(vt.fd)
        except OSError:
            pass
    elif vt.kind == "sock":
        try:
            vt.sock.close()
        except OSError:
            pass
    if vt.logfp:
        vt.logfp.close()
        vt.logfp = None
    vt.hist = [None] * MAXHIST
    vt.state = 0


def _bufstr(vt, a=0, b=None):
    return "".join(vt.buff[a : vt.n if b is None else b])


def clear_buff(vt):
    """
    Clear the line buffer.

    :param vt_t vt: virtual console
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    s = _bufstr(vt)
    out = "\b" * vt.cur + " " * len(s) + "\b" * len(s)
    vt.n = vt.nesc = vt.cur = 0
    return _write(vt, out)


def ref_buff(vt):
    """
    Refresh line buffer.

    :param vt_t vt: virtual console
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    out = _bufstr(vt, vt.cur, vt.n) + " " + "\b" * (vt.n - vt.cur + 1)
    return _write(vt, out)


def right_cur(vt):
    """
    Move the cursor right.

    :param vt_t vt: virtual console
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    if vt.cur >= vt.n:
        return 1
    if not _write(vt, vt.buff[vt.cur]):
        return 0
    vt.cur += 1
    return 1


def left_cur(vt):
    """
    Move the cursor left.

    :param vt_t vt: virtual console
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    if vt.cur <= 0:
        return 1
    vt.cur -= 1
    return _write(vt, "\b")


def del_cur(vt):
    """
    Delete character before cursor.

    :param vt_t vt: virtual console
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    if vt.cur <= 0:
        return 1
    for i in range(vt.cur, vt.n):
        vt.buff[i - 1] = vt.buff[i]
    vt.n -= 1
    return left_cur(vt) and ref_buff(vt)


def ins_cur(vt, c):
    """
    Insert character after cursor.

    :param vt_t vt: virtual console
    :param int c: character
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    if vt.n >= MAXBUFF:
        return 1
    i = vt.n
    vt.n += 1
    while i > vt.cur:
        vt.buff[i] = vt.buff[i - 1]
        i -= 1
    vt.buff[vt.cur] = c
    vt.cur += 1
    if not _write(vt, "*" if vt.blind else c):
        return 0
    return ref_buff(vt)


def hist_add(vt, buff):
    """
    Add history.

    :param vt_t vt: virtual console
    :param str buff: command line
    :return: always 1
    :rtype: int
    """
    if vt.n <= 0:
        return 1
    vt.hist = [buff] + vt.hist[: MAXHIST - 1]
    return 1


def hist_prev(vt):
    """
    Call previous history.

    :param vt_t vt: virtual console
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    if vt.cur_h >= MAXHIST or not vt.hist[vt.cur_h]:
        return 1
    if not clear_buff(vt):
        return 0
    s = vt.hist[vt.cur_h]
    vt.cur_h += 1
    for ch in s:
        if not ins_cur(vt, ch):
            return 0
    return 1


def hist_next(vt):
    """
    Call next history.

    :param vt_t vt: virtual console
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    if not clear_buff(vt):
        return 0
    if vt.cur_h == 0 or not vt.hist[vt.cur_h - 1]:
        return 1
    vt.cur_h -= 1
    for ch in vt.hist[vt.cur_h]:
        if not ins_cur(vt, ch):
            return 0
    return 1


def seq_telnet(vt):
    """
    Handle telnet sequence.

    :param vt_t vt: virtual console
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    e1 = ord(vt.esc[1]) if vt.nesc > 1 else 0
    if e1 == C_WILL:
        if vt.nesc < 3:
            return 1
        e2 = ord(vt.esc[2])
        msg = bytes([C_IAC, C_DO if e2 in (C_ECHO, C_SUPPGA) else C_DONT, e2])
        if not _write(vt, msg.decode("latin-1")):
            return 0
    elif e1 == C_DO:
        if vt.nesc < 3:
            return 1
        e2 = ord(vt.esc[2])
        msg = bytes([C_IAC, C_WILL if e2 in (C_ECHO, C_SUPPGA) else C_WONT, e2])
        if not _write(vt, msg.decode("latin-1")):
            return 0
    elif e1 in (C_WONT, C_DONT):
        if vt.nesc < 3:
            return 1
        msg = bytes([C_IAC, C_DONT if e1 == C_WONT else C_WONT, ord(vt.esc[2])])
        if not _write(vt, msg.decode("latin-1")):
            return 0
    elif e1 in (C_BRK, C_IP):
        vt.brk = 1
    elif e1 == C_EC:
        del_cur(vt)
    elif e1 == C_EL:
        clear_buff(vt)
    vt.nesc = 0
    return 1


def seq_esc(vt):
    """
    Handle escape sequence.

    :param vt_t vt: virtual console
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    if vt.nesc < 3:
        return 1
    vt.nesc = 0
    if vt.esc[1] in ("[", "O"):
        if vt.esc[2] == "A":
            return hist_prev(vt)
        if vt.esc[2] == "B":
            return hist_next(vt)
        if vt.esc[2] == "C":
            return right_cur(vt)
        if vt.esc[2] == "D":
            return left_cur(vt)
    return 1


_WINKEYS = {"H": "A", "P": "B", "M": "C", "K": "D"}


def _readc(vt):
    """read one char with 1 ms timeout -> (status, char or '')"""
    if vt.kind == "win":
        if vt.pend:
            return 1, vt.pend.pop(0)
        if sigbrk[0]:
            sigbrk[0] = 0
            return 1, C_CTRC
        if not msvcrt.kbhit():
            import time

            time.sleep(0.001)
            return 1, ""
        c = msvcrt.getwch()
        if c in ("\x00", "\xe0"):
            k = msvcrt.getwch()
            if k in _WINKEYS:
                vt.pend = ["[", _WINKEYS[k]]
                return 1, C_ESC
            return 1, ""
        if c == "\x1a":  # Ctrl-Z: treat as logout like Ctrl-D
            c = C_CTRD
        return 1, c
    if vt.kind == "sock":
        try:
            r, _, _ = select.select([vt.sock], [], [], 0.001)
        except (OSError, ValueError):
            return 0, ""
        if not r:
            return 1, ""
        try:
            d = vt.sock.recv(1)
        except OSError:
            return 0, ""
        if not d:
            return 0, ""
        return 1, d.decode("latin-1")
    fd = vt.fd if vt.kind == "tty" else sys.stdin.fileno()
    try:
        r, _, _ = select.select([fd], [], [], 0.001)
    except (OSError, ValueError):
        return 0, ""
    if not r:
        return 1, ""
    try:
        d = os.read(fd, 1)
    except OSError:
        return 0, ""
    if not d:
        return 0, ""
    c = d.decode("latin-1")
    if vt.kind == "stdio" and c == "\n":
        c = "\r"
    return 1, c


def vt_getc(vt):
    """
    Get a character from the console.

    :param vt_t vt: virtual console
    :return: (status (1: ok, 0: error), character ("": no input))
    :rtype: tuple
    """
    if vt is None or not vt.state:
        return 0, ""
    st, c = _readc(vt)
    if not st:
        return 0, ""
    if not c:
        return 1, ""
    if (vt.type and ord(c) == C_IAC) or c == C_ESC:
        vt.esc[0] = c
        vt.nesc = 1
        return 1, ""
    if vt.nesc > 0 and ord(vt.esc[0]) == C_IAC:
        vt.esc[vt.nesc] = c
        vt.nesc += 1
        if not seq_telnet(vt):
            return 0, ""
        return 1, ""
    if vt.nesc > 0 and vt.esc[0] == C_ESC:
        vt.esc[vt.nesc] = c
        vt.nesc += 1
        if not seq_esc(vt):
            return 0, ""
        return 1, ""
    if c in ("\b", C_DEL):
        if not del_cur(vt):
            return 0, ""
    elif c == C_CTRC:
        vt.brk = 1
        if not vt_puts(vt, "^C\n"):
            return 0, ""
    elif c.isprintable() and ord(c) < 256 and c not in ("\r", "\n"):
        if not ins_cur(vt, c):
            return 0, ""
    return 1, c


def vt_gets(vt, n=MAXBUFF):
    """
    Get a line from the console.

    :param vt_t vt: virtual console
    :param int n: maximum number of characters
    :return: (status (1: ok, 0: no input), line)
    :rtype: tuple
    """
    if vt is None or not vt.state:
        return 0, ""
    vt.n = vt.cur = vt.nesc = vt.brk = 0
    while vt.state:
        st, c = vt_getc(vt)
        if not st:
            return 0, ""
        if c == C_CTRD and vt.n == 0:
            vt.state = 0
        elif vt.brk:
            return vt_puts(vt, "\n"), ""
        elif c == "\r":
            buff = _bufstr(vt)[: n - 1]
            if not vt.blind:
                hist_add(vt, buff)
            return vt_putc(vt, "\n"), buff
    return 0, ""


def _putchar(vt, s):
    if vt is None or not vt.state:
        return 0
    if vt.logfp:
        vt.logfp.write(s)
    return _write(vt, s)


def vt_putc(vt, c):
    """
    Put character to console.

    :param vt_t vt: virtual console
    :param int c: character
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    if c == "\n" and not _putchar(vt, "\r"):
        return 0
    return _putchar(vt, c)


def vt_puts(vt, buff):
    """
    Put a string to the console, with each newline sent as CR LF.

    :param vt_t vt: virtual console
    :param str buff: text
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    if vt is None or not vt.state:
        return 0
    if not buff:
        return 1
    return _putchar(vt, buff.replace("\n", "\r\n"))


def vt_printf(vt, s):
    """
    Print a formatted string to the console.

    :param vt_t vt: virtual console
    :param s: formatted text
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    return vt_puts(vt, s)


def vt_chkbrk(vt):
    """
    Check for a break.

    :param vt_t vt: virtual console
    :return: status (1: break, 0: no break)
    :rtype: int
    """
    if vt is None:
        return 1
    vt.brk = 0
    st, _ = vt_getc(vt)
    return 1 if (not st or vt.brk) else 0


def vt_openlog(vt, file):
    """
    Open console log.

    :param vt_t vt: virtual console
    :param str file: log file path
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    if vt is None or not vt.state:
        return 0
    try:
        vt.logfp = open(  # pylint: disable=consider-using-with
            file, "w", encoding="latin-1", newline=""
        )
    except OSError:
        return 0
    return 1


def vt_closelog(vt):
    """
    Close console log.

    :param vt_t vt: virtual console
    """
    if vt is None or not vt.state or not vt.logfp:
        return
    vt.logfp.close()
    vt.logfp = None
