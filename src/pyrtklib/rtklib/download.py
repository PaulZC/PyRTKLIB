"""
download.py

Python port of download.c (rtklibexplorer RTKLIB 2.5.1): GNSS data download
backend used by RTKGET (URL list / station list parsing, path generation with
keywords, wget based FTP/FTPS/HTTP/HTTPS download and local file test).

As in the C code the transfer is done by the external command "wget".  When
wget is not found on the PATH (a plain Windows install), a Python urllib /
ftplib fallback is used instead with the same local file, listing file and
return code conventions, so RTKGET works without extra tools.

Copyright (C) 2012-2020 T.Takasu (BSD-2-Clause). Python port for PyRTKLIB.
"""

import ftplib  # nosec B402
import os
import shutil
import ssl
import subprocess  # nosec B404
import sys
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from pyrtklib.rtklib.rtkcmn import (
    reppath,
    rtk_uncompress,
    showmsg,
    tickget,
    time2gpst,
    time2str,
    timeadd,
    timediff,
    timeget,
    trace,
)
from pyrtklib.rtklib.rtklib_h import (
    DLOPT_FORCE,
    DLOPT_HOLDERR,
    DLOPT_HOLDLST,
    DLOPT_KEEPCMP,
    gtime_t,
)

FTP_CMD = "wget"  # FTP/HTTP command
FTP_TIMEOUT = 60  # FTP/HTTP timeout (s)
FTP_LISTING = ".listing"  # FTP listing file
FTP_NOFILE = 2048  # FTP error no file
HTTP_NOFILE = 1  # HTTP error no file
FTP_RETRY = 3  # FTP number of retry
MAX_PATHS = 131072  # max number of download paths

_WIN32 = os.name == "nt"
FILEPATHSEP = "\\" if _WIN32 else "/"


class url_t:
    """
    Download URL type.

    :param str type_: data type
    :param str path: path
    :param str dir_: directory
    :param float tint: time interval (s) (0: all)
    """

    def __init__(self, type_="", path="", dir_="", tint=0.0):
        self.type = type_  # data type (char[32])
        self.path = path  # URL path
        self.dir = dir_  # local directory
        self.tint = tint  # time interval (s)

    def __repr__(self):
        return f"url_t({self.type!r}, {self.path!r}, {self.dir!r})"


class path_t:
    """
    Download path type.

    :param str remot: remote file path
    :param str local: local file path
    """

    def __init__(self, remot="", local=""):
        self.remot = remot
        self.local = local


# helpers ---------------------------------------------------------------------
def _fgets_lines(file: str, size: int):
    """yield lines as C fgets(buff,size,fp) would return them"""
    with open(file, "rb") as fp:
        data = fp.read()
    text = data.decode("latin-1")
    for line in text.splitlines(keepends=True):
        while len(line) > size - 1:
            yield line[: size - 1]
            line = line[size - 1 :]
        if line:
            yield line


def _strtok(s: str, delims: str):
    tok, out = "", []
    for ch in s:
        if ch in delims:
            if tok:
                out.append(tok)
            tok = ""
        else:
            tok += ch
    if tok:
        out.append(tok)
    return out


def _remove(file: str):
    try:
        os.remove(file)
    except OSError:
        pass


# execute command with test timeout -------------------------------------------
def execcmd_to(args: list, env: dict = None, quiet: bool = False) -> int:
    """
    Run a program and wait for it to finish, updating the message display while
    waiting on Windows.

    The program is started without a shell. File names in the remote listing
    and in the URL list therefore cannot run other commands.

    :param list args: program name and arguments
    :param dict env: environment variables to add, or None
    :param bool quiet: discard the standard error output
    :return: exit status as returned by the C system() (POSIX: exit code * 256),
        -1 if the program could not be started
    :rtype: int
    """
    try:
        proc = subprocess.Popen(  # pylint: disable=consider-using-with # nosec B603
            args,
            env={**os.environ, **(env or {})},
            stderr=subprocess.DEVNULL if quiet else None,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError:
        return -1
    if not _WIN32:
        ret = proc.wait()
        return ret << 8 if ret >= 0 else -ret
    while True:
        try:
            return proc.wait(timeout=0.01)
        except subprocess.TimeoutExpired:
            showmsg("")


# generate path by replacing keywords -----------------------------------------
def genpath(file: str, name: str, time: gtime_t, seqno: int) -> str:
    """
    Generate path by replacing keywords.

    :param str file: file path
    :param str name: name
    :param gtime_t time: time
    :param int seqno: sequence number
    :return: path with the keywords replaced
    :rtype: str
    """
    l_name = name.lower()
    u_name = name.upper()
    out = []
    i, n = 0, len(file)
    while i < n:
        c = file[i]
        if c != "%":
            out.append(c)
            i += 1
            continue
        q = file[i + 1] if i + 1 < n else ""
        if q in ("s", "r"):
            out.append(l_name)
            i += 2
        elif q in ("S", "R"):
            out.append(u_name)
            i += 2
        elif q == "N":
            out.append("%d" % seqno)
            i += 2
        elif q == "{" and file.find("}", i + 2) >= 0:
            r = file.find("}", i + 2)
            env = os.environ.get(file[i + 2 : r])
            # C: unset variable leaves the '%' in place
            out.append(env if env is not None else "%")
            i = r + 1
        else:
            out.append("%")
            i += 1
    return reppath("".join(out), time, "", "")[1]


# parse field strings separated by spaces -------------------------------------
def parse_str(buff: str, nmax: int):
    """
    Get the next blank separated or quoted field.

    :param str buff: text line
    :param int nmax: maximum number of items
    :return: (rest of the text, field)
    :rtype: tuple
    """
    p = 0
    while p < len(buff) and buff[p] == " ":
        p += 1
    sep = " \r\n"
    if p < len(buff) and buff[p] == '"':
        sep = '"\r\n'
        p += 1
    s = []
    while p < len(buff) and buff[p] not in sep and buff[p] != "\0":
        if len(s) < nmax - 1:
            s.append(buff[p])
        p += 1
    return (buff[p + 1 :] if p < len(buff) else ""), "".join(s)


# compare str1 and str2 with wildcards (*) ------------------------------------
def cmp_str(str1: str, str2: str) -> int:
    """
    Compare str1 and str2 with wildcards (``*``).

    :param str str1: string
    :param str str2: pattern with wild-cards (``*``)
    :return: 1 if the strings match, otherwise 0
    :rtype: int
    """
    s1 = "^%s$" % str1
    s2 = "^%s$" % str2
    p = 0
    for q in _strtok(s2, "*"):
        k = s1.find(q, p)
        if k < 0:
            return 0
        p = k + len(q)
    return 1


# remote to local file path ---------------------------------------------------
def remot2local(remot: str, dir_: str) -> str:
    """
    Remote to local file path.

    :param str remot: remote file path
    :param str dir_: directory
    :return: local file path
    :rtype: str
    """
    k = remot.rfind("=")
    if k < 0:
        k = remot.rfind("/")
    p = remot[k + 1 :] if k >= 0 else remot
    return "%s%c%s" % (dir_, FILEPATHSEP, p)


# test file existence ---------------------------------------------------------
def exist_file(local: str) -> int:
    """
    Test file existence.

    :param str local: local file path
    :return: 1 if the file exists, otherwise 0
    :rtype: int
    """
    try:
        st = os.stat(local)
    except (OSError, ValueError):
        return 0
    if _WIN32:
        return 1
    return 1 if st.st_mode & 0o400 else 0


# test local file existence ---------------------------------------------------
def test_file(local: str) -> int:
    """
    Test local file existence.

    :param str local: local file path
    :return: 0: no file, 1: file exists, 2: only the compressed file exists
    :rtype: int
    """
    comp = 0
    if "*" in local:
        return 0
    buff = local
    k = buff.rfind(".")
    if k >= 0 and buff[k:] in (".z", ".gz", ".zip", ".Z", ".GZ", ".ZIP"):
        buff = buff[:k]
        if exist_file(buff):
            return 1
        comp = 1
    k = buff.rfind(".")
    if k >= 0 and len(buff) - k == 4 and buff[k + 3] in ("d", "D"):
        buff = buff[: k + 3] + ("o" if buff[k + 3] == "d" else "O")
        if exist_file(buff):
            return 1
        comp = 1
    k = buff.rfind(".")
    if k >= 0 and buff[k:] in (".crx", ".CRX"):
        buff = buff[:k] + (".cro" if buff[k:] == ".crx" else ".CRO")
        if exist_file(buff):
            return 1
        comp = 1
    if not exist_file(buff):
        return 0
    return 2 if comp else 1


# add download paths ----------------------------------------------------------
def add_path(paths: list, remot: str, dir_: str) -> int:
    """
    Add download paths.

    :param list paths: paths
    :param str remot: remote file path
    :param str dir_: directory
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    if len(paths) >= MAX_PATHS:
        return 0
    paths.append(path_t(remot, remot2local(remot, dir_)))
    return 1


# generate download path ------------------------------------------------------
def gen_path(time, time_p, seqnos, seqnoe, url, sta, dir_, paths) -> int:
    """
    Generate download path.

    :param gtime_t time: time
    :param gtime_t time_p: time of the previous path
    :param int seqnos: first sequence number
    :param int seqnoe: last sequence number
    :param url_t url: download URL
    :param str sta: station name
    :param str dir_: directory
    :param list paths: paths
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    if not dir_:
        dir_ = url.dir
    if not dir_:
        dir_ = "."
    if "%N" in url.path:
        for i in range(seqnos, seqnoe + 1):
            remot = genpath(url.path, sta, time, i)
            dir_t = genpath(dir_, sta, time, i)
            if time_p.time:
                remot_p = genpath(url.path, sta, time_p, i)
                if remot_p == remot:
                    continue
            if not add_path(paths, remot, dir_t):
                return 0
    else:
        remot = genpath(url.path, sta, time, 0)
        dir_t = genpath(dir_, sta, time, 0)
        if time_p.time:
            remot_p = genpath(url.path, sta, time_p, 0)
            if remot_p == remot:
                return 1
        if not add_path(paths, remot, dir_t):
            return 0
    return 1


def _has_sta(path: str) -> bool:
    return "%s" in path or "%S" in path


# generate download paths -----------------------------------------------------
def gen_paths(time, time_p, seqnos, seqnoe, url, stas, nsta, dir_, paths) -> int:
    """
    Generate download paths.

    :param gtime_t time: time
    :param gtime_t time_p: time of the previous path
    :param int seqnos: first sequence number
    :param int seqnoe: last sequence number
    :param url_t url: download URL
    :param list stas: stations
    :param int nsta: number of stations
    :param str dir_: directory
    :param list paths: paths
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    if _has_sta(url.path):
        for i in range(nsta):
            if not gen_path(time, time_p, seqnos, seqnoe, url, stas[i], dir_, paths):
                return 0
    else:
        if not gen_path(time, time_p, seqnos, seqnoe, url, "", dir_, paths):
            return 0
    return 1


# compact download paths ------------------------------------------------------
def compact_paths(paths: list):
    """
    Remove duplicated download paths.

    :param list paths: paths
    """
    seen = set()
    out = []
    for p in paths:
        if p.remot in seen:
            continue
        seen.add(p.remot)
        out.append(p)
    paths[:] = out


# generate local directory recursively ----------------------------------------
def mkdir_r(dir_: str) -> int:
    """
    Generate local directory recursively.

    :param str dir_: directory
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    if not dir_:
        return 1
    if _WIN32 and dir_[1:] == ":\\":
        return 1
    k = dir_.rfind(FILEPATHSEP)
    if k >= 0:
        pdir = dir_[:k]
        if not os.path.exists(pdir):
            if not mkdir_r(pdir):
                return 0
    try:
        os.mkdir(dir_, 0o777)
        return 1
    except FileExistsError:
        return 1
    except OSError:
        pass
    trace(2, "directory generation error: dir=%s\n" % dir_)
    return 0


# Python fallback when wget is not available ----------------------------------
def _have_wget() -> bool:
    return shutil.which(FTP_CMD) is not None


def _split_ftp(url: str):
    u = urlsplit(url)
    return u.hostname, u.port, u.path


def _py_ftp(
    url: str, usr: str, pwd: str, local: str = None, listing: bool = False
) -> int:
    host, port, path = _split_ftp(url)
    try:
        if url.startswith("ftps://"):
            # check the server certificate, as wget does
            ftp = ftplib.FTP_TLS(
                timeout=FTP_TIMEOUT, context=ssl.create_default_context()
            )
        else:
            ftp = ftplib.FTP(timeout=FTP_TIMEOUT)  # nosec B321
        ftp.connect(host, port or 21)
        ftp.login(usr or "anonymous", pwd or "")
        if isinstance(ftp, ftplib.FTP_TLS):
            ftp.prot_p()
        ftp.set_pasv(True)
        d, f = path.rsplit("/", 1)
        if d:
            ftp.cwd(d)
        if listing:
            lines = []
            ftp.retrlines("LIST", lines.append)
            with open(FTP_LISTING, "w", encoding="latin-1") as fp:
                fp.write("\r\n".join(lines) + "\r\n")
        else:
            with open(local, "wb") as fp:
                ftp.retrbinary("RETR " + f, fp.write)
        ftp.quit()
        return 0
    except ftplib.error_perm as e:
        return FTP_NOFILE if str(e).startswith("550") else 8
    except Exception:  # pylint: disable=broad-except
        return 4


def _py_http(url: str, usr: str, pwd: str, local: str, proxy: str) -> int:
    handlers = []
    if proxy:
        handlers.append(
            urllib.request.ProxyHandler(
                {"http": "http://" + proxy, "https": "http://" + proxy}
            )
        )
    if pwd:
        mgr = urllib.request.HTTPPasswordMgrWithDefaultRealm()
        mgr.add_password(None, url, usr, pwd)
        handlers.append(urllib.request.HTTPBasicAuthHandler(mgr))
    opener = urllib.request.build_opener(*handlers)
    for _ in range(FTP_RETRY):
        try:
            with opener.open(url, timeout=FTP_TIMEOUT) as r, open(local, "wb") as fp:
                shutil.copyfileobj(r, fp)
            return 0
        except urllib.error.HTTPError as e:
            return HTTP_NOFILE if e.code == 404 else 8
        except Exception as err:  # pylint: disable=broad-except
            trace(2, "_py_http: download error %s\n" % err)
    return 4


# get remote file list for FTP or FTPS ----------------------------------------
def get_list(path: path_t, usr: str, pwd: str, proxy: str) -> int:
    """
    Get remote file list for FTP or FTPS.

    :param path_t path: download path
    :param str usr: login user
    :param str pwd: login password
    :param str proxy: proxy server address ("": none)
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    env = {}
    _remove(FTP_LISTING)
    remot = path.remot
    k = remot.rfind("/")
    if k < 0:
        return 0
    remot = remot[: k + 1] + "__REQUEST_LIST__"
    if _have_wget():
        args = [
            FTP_CMD,
            remot,
            "--ftp-user=" + usr,
            "--ftp-password=" + pwd,
            "--glob=off",
            "--passive-ftp",
            "--no-remove-listing",
            "-N",
        ]
        if proxy:
            env["ftp_proxy"] = "http://" + proxy
            args.append("--proxy=on")
        args += ["-t", "1", "-T", str(FTP_TIMEOUT)]
        if not _WIN32:
            args += ["-o", os.devnull]
        execcmd_to(args, env)
    else:
        _py_ftp(remot, usr, pwd, listing=True)
    return 1 if os.path.exists(FTP_LISTING) else 0


# replace wild-card (*) in the paths ------------------------------------------
def rep_paths(path: path_t, file: str) -> int:
    """
    Replace wild-card (``*``) in the paths.

    :param path_t path: download path
    :param str file: file path
    :return: always 1
    :rtype: int
    """
    k = path.remot.rfind("/")
    path.remot = path.remot[: k + 1] + file
    k = path.local.rfind(FILEPATHSEP)
    path.local = path.local[: k + 1] + file
    return 1


def _safe_name(file: str) -> bool:
    """
    Test that a file name sent by a server is a plain name, so that it cannot
    direct the download to another folder.

    :param str file: file name in the remote file list
    :return: True if the name has no folder, drive or parent part
    :rtype: bool
    """
    return file not in ("", ".", "..") and not any(c in file for c in "/\\:")


# test file in remote file list -----------------------------------------------
def test_list(path: path_t) -> int:
    """
    Test file in remote file list.

    :param path_t path: download path
    :return: 1 if the file is in the list, otherwise 0
    :rtype: int
    """
    if not os.path.exists(FTP_LISTING):
        return 1
    k = path.remot.rfind("/")
    if k < 0:
        return 1
    file = path.remot[k + 1 :]
    for buff in _fgets_lines(FTP_LISTING, 1024):
        k = buff.find("->")  # remove symbolic link
        if k >= 0:
            buff = buff[:k]
        buff = buff.rstrip(" \r\n")
        k = buff.rfind(" ")  # file as last field
        lst = buff[k + 1 :] if k >= 0 else buff
        if not _safe_name(lst):
            continue
        if file == lst:
            return 1
        if cmp_str(lst, file):  # compare with wild-card (*)
            return rep_paths(path, lst)
    return 0


# execute download ------------------------------------------------------------
def exec_down(
    path: path_t, remot_p: list, usr: str, pwd: str, proxy: str, opts: int, n: list, fp
) -> int:
    """
    Execute download.

    :param path_t path: download path
    :param list remot_p: previous remote path, as a one-element list
    :param str usr: login user
    :param str pwd: login password
    :param str proxy: proxy server address ("": none)
    :param int opts: download options (``DLOPT_???``)
    :param list n: counts {ok, no file, skipped, error}, updated
    :param file fp: file object
    :return: 1 if aborted, otherwise 0
    :rtype: int
    """
    dir_ = path.local
    k = dir_.rfind(FILEPATHSEP)
    if k >= 0:
        dir_ = dir_[:k]

    if path.remot.startswith("ftp://"):
        proto = 0
    elif path.remot.startswith("ftps://"):
        proto = 2
    elif path.remot.startswith("http://") or path.remot.startswith("https://"):
        proto = 1
    else:
        trace(2, "exec_down: invalid path %s\n" % path.remot)
        showmsg("STAT=X")
        if fp:
            fp.write("%s ERROR (INVALID PATH)\n" % path.remot)
        n[1] += 1
        return 0
    # test local file existence
    if not opts & DLOPT_FORCE and test_file(path.local):
        showmsg("STAT=.")
        if fp:
            fp.write("%s in %s\n" % (path.remot, dir_))
        n[2] += 1
        return 0
    showmsg("STAT=_")

    # get remote file list for FTP or FTPS
    k = path.remot.rfind("/")
    if proto in (0, 2) and k >= 0 and path.remot[:k] != remot_p[0][:k]:
        if get_list(path, usr, pwd, proxy):
            remot_p[0] = path.remot
    # test file in listing for FTP or FTPS or extend wild-card in file path
    if proto in (0, 2) and not test_list(path):
        showmsg("STAT=x")
        if fp:
            fp.write("%s NO_FILE\n" % path.remot)
        n[1] += 1
        return 0
    # generate local directory recursively
    if not mkdir_r(dir_):
        showmsg("STAT=X")
        if fp:
            fp.write("%s -> %s ERROR (LOCAL DIR)\n" % (path.remot, dir_))
        n[3] += 1
        return 0
    # re-test local file existence for file with wild-card
    if not opts & DLOPT_FORCE and test_file(path.local):
        showmsg("STAT=.")
        if fp:
            fp.write("%s in %s\n" % (path.remot, dir_))
        n[2] += 1
        return 0
    # download command
    env = {}
    errfile = "%s.err" % path.local
    args = [FTP_CMD, path.remot]
    if proto in (0, 2):
        args += ["--ftp-user=" + usr, "--ftp-password=" + pwd, "--glob=off"]
        args.append("--passive-ftp")
    if proxy:
        env["ftp_proxy" if proto in (0, 2) else "http_proxy"] = "http://" + proxy
        args.append("--proxy=on")
    if proto == 1 and pwd:
        args += ["--http-user=" + usr, "--http-password=" + pwd]
    args += ["-t", str(FTP_RETRY), "-T", str(FTP_TIMEOUT)]
    args += ["-O", path.local, "-o", errfile]
    if fp:
        fp.write("%s -> %s" % (path.remot, dir_))

    # execute download command
    if _have_wget():
        ret = execcmd_to(args, env, not _WIN32)  # C status: wget exit 8 -> 2048
    elif proto in (0, 2):
        ret = _py_ftp(path.remot, usr, pwd, local=path.local)
    else:
        ret = _py_http(path.remot, usr, pwd, path.local, proxy)
    if ret:
        if (proto == 0 and ret == FTP_NOFILE) or (proto == 1 and ret == HTTP_NOFILE):
            showmsg("STAT=x")
            if fp:
                fp.write(" NO_FILE\n")
            n[1] += 1
        else:
            trace(2, "exec_down: error proto=%d %d\n" % (proto, ret))
            showmsg("STAT=X")
            if fp:
                fp.write(" ERROR (%d)\n" % ret)
            n[3] += 1
        _remove(path.local)
        if not opts & DLOPT_HOLDERR:
            _remove(errfile)
        return 1 if ret == 2 else 0
    _remove(errfile)

    # uncompress download file
    k = path.local.rfind(".")
    if (
        not opts & DLOPT_KEEPCMP
        and k >= 0
        and path.local[k:] in (".z", ".gz", ".zip", ".Z", ".GZ", ".ZIP")
    ):
        stat, _ = rtk_uncompress(path.local)
        if stat:
            _remove(path.local)
        else:
            trace(2, "exec_down: uncompress error\n")
            showmsg("STAT=C")
            if fp:
                fp.write(" ERROR (UNCOMP)\n")
            n[3] += 1
            return 0
    showmsg("STAT=o")
    if fp:
        fp.write(" OK\n")
    n[0] += 1
    return 0


# test local file -------------------------------------------------------------
def test_local(ts, te, ti, path, sta, dir_, nc, nt, i0, fp) -> int:
    """
    Test local file.

    :param gtime_t ts: start time (time.time == 0: no limit)
    :param gtime_t te: end time (time.time == 0: no limit)
    :param float ti: time interval (s)
    :param str path: path
    :param str sta: station name
    :param str dir_: directory
    :param int nc: number of columns
    :param int nt: number of time periods
    :param int i0: row number of the first line
    :param file fp: file object
    :return: abort status (1: abort, 0: continue)
    :rtype: int
    """
    abort = 0
    time = ts
    while timediff(time, te) <= 1e-3:
        remot = genpath(path, sta, time, 0)
        dir_t = genpath(dir_, sta, time, 0)
        local = remot2local(remot, dir_t)
        if showmsg("%s->%s" % (path, local)):
            abort = 1
            break
        stat = test_file(local)
        fp.write(" %s" % ("-" if stat == 0 else ("o" if stat == 1 else "z")))
        showmsg("STAT=%s" % ("x" if stat == 0 else ("o" if stat == 1 else "z")))
        nt[i0] += 1
        if stat:
            nc[i0] += 1
        time = timeadd(time, ti)
    fp.write("\n")
    return abort


# test local files ------------------------------------------------------------
def test_locals(ts, te, ti, url, stas, nsta, dir_, nc, nt, j, fp) -> int:
    """
    Test local files.

    :param gtime_t ts: start time (time.time == 0: no limit)
    :param gtime_t te: end time (time.time == 0: no limit)
    :param float ti: time interval (s)
    :param url_t url: download URL
    :param list stas: stations
    :param int nsta: number of stations
    :param str dir_: directory
    :param int nc: number of columns
    :param int nt: number of time periods
    :param int j: index of the row
    :param file fp: file object
    :return: abort status (1: abort, 0: continue)
    :rtype: int
    """
    d = dir_ if dir_ else url.dir
    if _has_sta(url.path):
        fp.write("%s\n" % url.type)
        for i in range(nsta):
            fp.write("%-12s:" % stas[i])
            if test_local(ts, te, ti, url.path, stas[i], d, nc, nt, j + i, fp):
                return 1
    else:
        fp.write("%-12s:" % url.type)
        if test_local(ts, te, ti, url.path, "", d, nc, nt, j, fp):
            return 1
    return 0


# print total count of local files --------------------------------------------
def print_total(url, stas, nsta, nc, nt, j, fp) -> int:
    """
    Print total count of local files.

    :param url_t url: download URL
    :param list stas: stations
    :param int nsta: number of stations
    :param int nc: number of columns
    :param int nt: number of time periods
    :param int j: number of columns printed
    :param file fp: file object
    :return: number of printed lines
    :rtype: int
    """
    if _has_sta(url.path):
        fp.write("%s\n" % url.type)
        for i in range(nsta):
            fp.write("%-12s: %5d/%5d\n" % (stas[i], nc[j + i], nt[j + i]))
        return nsta
    fp.write("%-12s: %5d/%5d\n" % (url.type, nc[j], nt[j]))
    return 1


# read URL list file ----------------------------------------------------------
def dl_readurls(file: str, types, ntype: int, urls: list, nmax: int) -> int:
    """
    Read a URL list file.

    :param str file: URL list file
    :param list types: data types to read
    :param int ntype: number of selected types
    :param list urls: list to add the url_t entries to
    :param int nmax: max number of URL list
    :return: number of URL addresses (0: error)
    :rtype: int
    """
    if not os.path.isfile(file):
        sys.stderr.write("options file read error %s\n" % file)
        return 0
    try:
        lines = list(_fgets_lines(file, 2048))
    except OSError:
        sys.stderr.write("options file read error %s\n" % file)
        return 0
    n = 0
    del urls[:]
    for i in range(ntype):
        for buff in lines:
            if n >= nmax:
                break
            k = buff.find("#")
            if k >= 0:
                buff = buff[:k]
            p, type_ = parse_str(buff, 32)
            p, path = parse_str(p, 1024)
            p, dir_ = parse_str(p, 1024)
            if not type_ or not path:
                continue
            if not cmp_str(type_, types[i]):
                continue
            urls.append(url_t(type_, path, dir_))
            n += 1
    if n <= 0:
        sys.stderr.write("no url in options file %s\n" % file)
        return 0
    return n


# read station list file ------------------------------------------------------
def dl_readstas(file: str, stas: list, nmax: int) -> int:
    """
    Read a station list file and add the names to stas.

    :param str file: station list file
    :param list stas: list to add the station names to
    :param int nmax: max number of stations
    :return: number of stations (0: error)
    :rtype: int
    """
    try:
        lines = list(_fgets_lines(file, 4096))
    except OSError:
        sys.stderr.write("station list file read error %s\n" % file)
        return 0
    n = 0
    del stas[:]
    for buff in lines:
        if n >= nmax:
            break
        k = buff.find("#")
        if k >= 0:
            buff = buff[:k]
        for p in _strtok(buff, " \r\n"):
            if n >= nmax:
                break
            stas.append(p)
            n += 1
    if n <= 0:
        sys.stderr.write("no station in station file %s\n" % file)
        return 0
    return n


# execute download ------------------------------------------------------------
def dl_exec(
    ts,
    te,
    ti,
    seqnos,
    seqnoe,
    urls,
    nurl,
    stas,
    nsta,
    dir_,
    usr,
    pwd,
    proxy,
    opts,
    fp=None,
):
    """
    Execute the download.

    :param gtime_t ts: start time (time.time == 0: no limit)
    :param gtime_t te: end time (time.time == 0: no limit)
    :param float ti: time interval (s)
    :param int seqnos: sequence number start
    :param int seqnoe: sequence number end
    :param list urls: URL list
    :param int nurl: number of URL list
    :param list stas: station list
    :param int nsta: number of station list
    :param str dir_: local directory
    :param str usr: login user for FTP or FTPS
    :param str pwd: login password for FTP or FTPS
    :param str proxy: proxy server address
    :param int opts: download options (``DLOPT_???``)
    :param fp: log file pointer (None: no output log)
    :type fp: file or None
    :return: (status (1: ok, 0: error), result message)
    :rtype: tuple
    """
    paths = []
    ts_p = gtime_t()
    remot_p = [""]
    n = [0, 0, 0, 0]
    tick = tickget()

    showmsg("STAT=_")

    # generate download paths
    while timediff(ts, te) < 1e-3:
        for i in range(nurl):
            if not gen_paths(
                ts, ts_p, seqnos, seqnoe, urls[i], stas, nsta, dir_, paths
            ):
                return 0, "too many download files"
        ts_p = ts
        ts = timeadd(ts, ti)
    # compact download paths
    compact_paths(paths)

    if len(paths) <= 0:
        return 0, "no download data"
    for i, path in enumerate(paths):
        if showmsg("%s->%s (%d/%d)" % (path.remot, path.local, i + 1, len(paths))):
            break
        # execute download
        if exec_down(path, remot_p, usr, pwd, proxy, opts, n, fp):
            break
    if not opts & DLOPT_HOLDLST:
        _remove(FTP_LISTING)
    msg = "OK=%d No_File=%d Skip=%d Error=%d (Time=%.1f s)" % (
        n[0],
        n[1],
        n[2],
        n[3],
        ((tickget() - tick) & 0xFFFFFFFF) * 0.001,
    )
    return 1, msg


# execute local file test -----------------------------------------------------
def dl_test(ts, te, ti, urls, nurl, stas, nsta, dir_, ncol, datefmt, fp):
    """
    Execute local file test (writes availability table to fp).

    :param gtime_t ts: start time (time.time == 0: no limit)
    :param gtime_t te: end time (time.time == 0: no limit)
    :param float ti: time interval (s)
    :param list urls: remote URL addresses
    :param int nurl: number of remote URL addresses
    :param list stas: stations
    :param int nsta: number of stations
    :param str dir_: local directory
    :param int ncol: number of column
    :param int datefmt: date format (0: year-dow, 1: year-dd/mm, 2: week)
    :param file fp: log test result file pointer
    """
    abort = 0
    ncol = 1 if ncol < 1 else (200 if ncol > 200 else ncol)

    fp.write(
        "** LOCAL DATA AVAILABILITY (%s, %s) **\n\n"
        % (time2str(timeget(), 0), dir_ if dir_ else "*")
    )
    n = 0
    for i in range(nurl):
        n += nsta if _has_sta(urls[i].path) else 1
    nc = [0] * n
    nt = [0] * n
    date = ""
    while timediff(ts, te) < 1e-3 and not abort:
        year = genpath("   %Y-" if datefmt == 0 else "%Y/%m/", "", ts, 0)
        if datefmt <= 1:
            fp.write("%s %s" % ("DOY " if datefmt == 0 else "DATE", year))
        else:
            fp.write("WEEK          ")
        date_p = ""
        flag = 0
        m = 1 if datefmt == 2 else 2
        for i in range((ncol + m - 1) // m):
            time = timeadd(ts, ti * i * m)
            if timediff(time, te) >= 1e-3:
                break
            if datefmt <= 1:
                date = genpath("%n" if datefmt == 0 else "%d", "", time, 0)
                fp.write("%-4s" % (date if date != date_p else ""))
            else:
                tow, week = time2gpst(time)
                if abs(tow) < 1.0:
                    fp.write("%04d" % week)
                    flag = 1
                else:
                    fp.write("" if flag else "  ")
                    flag = 0
            date_p = date
        fp.write("\n")
        j = 0
        i = 0
        while i < nurl and not abort:
            time = timeadd(ts, ti * ncol - 1.0)
            if timediff(time, te) >= 0.0:
                time = te
            # test local files
            abort = test_locals(ts, time, ti, urls[i], stas, nsta, dir_, nc, nt, j, fp)
            j += nsta if _has_sta(urls[i].path) else 1
            i += 1
        fp.write("\n")
        ts = timeadd(ts, ti * ncol)
    fp.write("# COUNT     : FILES/TOTAL\n")
    j = 0
    for i in range(nurl):
        j += print_total(urls[i], stas, nsta, nc, nt, j, fp)
