"""
rtknavi_dialog.py

RTKNAVI tool window: real-time positioning with the ported RTK server
(rtksvr.py, the same engine as rtkrcv). Layout follows RTKLIB's RTKNAVI:
input streams (rover, base, correction), solution output and log streams,
processing Options (the shared RTKLIB options editor, kept as
~/.pyrtklib/rtknavi.conf so it can be used with rtkrcv -o), Start / Stop,
the current solution with its quality, a rover SNR bar chart and the
solution / message monitor.
"""

import copy
import json
import math
import os
from tkinter import (
    DISABLED,
    END,
    EW,
    NORMAL,
    NSEW,
    Button,
    Canvas,
    Entry,
    Frame,
    Label,
    LabelFrame,
    StringVar,
    Text,
    W,
)
from tkinter.ttk import Combobox

from pyrtklib.rtklib import rtksvr as R
from pyrtklib.rtklib.geoid import closegeoid, opengeoid
from pyrtklib.rtklib.preceph import readdcb
from pyrtklib.rtklib.rtkcmn import (
    covenu,
    ecef2pos,
    norm,
    pos2ecef,
    readpcv,
    satno2id,
    satsys,
    searchpcv,
    time2str,
    timeget,
)
from pyrtklib.rtklib.rtklib_h import (
    D2R,
    MAXRCV,
    MAXSAT,
    POSOPT_RTCM,
    R2D,
    SOLF_LLH,
    SOLF_NMEA,
    STR_NONE,
    STRFMT_RTCM3,
    filopt_t,
    pcv_t,
    pcvs_t,
    prcopt_default,
    solopt_default,
    sta_t,
)
from pyrtklib.rtklib.stream import strsetdir, strsetproxy, strsetopt
from pyrtklib.ui.globals import (
    CLICK_CURSOR,
    CONFIGDIR,
    DLG_RTKNAVI,
    ERRCOL,
    INFOCOL,
    OKCOL,
    READONLY,
)
from pyrtklib.ui.procopt_dialog import (
    ProcOptDialog,
    base_pos_missing,
    load_conf,
    needs_base_pos,
    pos_unset,
    save_conf,
)
from pyrtklib.ui.rtkplot_data import QCOLOR
from pyrtklib.ui.stream_widgets import (
    IN_FORMATS,
    IN_TYPES,
    LOG_TYPES,
    OUT_TYPES,
    SOL_FORMATS,
    StreamRow,
)
from pyrtklib.ui.toplevel_dialog import ToplevelDialog

CONFIGFILE = os.path.join(CONFIGDIR, "rtknavi.json")
OPTSFILE = os.path.join(CONFIGDIR, "rtknavi.conf")
SOLQ = ("----", "FIX", "FLOAT", "SBAS", "DGPS", "SINGLE", "PPP")
NAVSEL = ("All", "Rover", "Base", "Correction")
NMEAREQ = ("Off", "Lat/Lon", "Single solution")
SYSCOL = {
    1: "#008000",
    4: "#800080",
    8: "#0060C0",
    16: "#C08000",
    32: "#C00000",
    64: "#606060",
    2: "#808000",
}


def prepare_server(svr, prcopt, solopt, filopt, sta_name=""):
    """
    Set up antenna, DCB and geoid data before the server starts.

    :param svr: server control struct
    :param prcopt_t prcopt: processing options
    :param solopt_t solopt: solution options
    :param filopt_t filopt: file options
    :param str sta_name: station name for the ocean loading parameters
    :return: error messages
    :rtype: list
    """
    msgs = []
    if prcopt.refpos == POSOPT_RTCM:
        for i in range(3):
            prcopt.rb[i] = 0.0
    prcopt.pcvr = [pcv_t(), pcv_t()]
    if filopt.rcvantp:
        svr.pcvsr = pcvs_t()
        if readpcv(filopt.rcvantp, svr.pcvsr):
            for i in range(2):
                if not prcopt.anttype[i] or prcopt.anttype[i] == "*":
                    continue
                pcv = searchpcv(0, prcopt.anttype[i], timeget(), svr.pcvsr)
                if pcv is None:
                    msgs.append(
                        "no antenna %s in %s" % (prcopt.anttype[i], filopt.rcvantp)
                    )
                    continue
                prcopt.pcvr[i] = copy.deepcopy(pcv)
        else:
            msgs.append("antenna file open error %s" % filopt.rcvantp)
    if filopt.satantp:
        pcvs = pcvs_t()
        if readpcv(filopt.satantp, pcvs):
            for i in range(MAXSAT):
                pcv = searchpcv(i + 1, "", timeget(), pcvs)
                if pcv is not None:
                    svr.nav.pcvs[i] = copy.deepcopy(pcv)
        else:
            msgs.append("antenna file open error %s" % filopt.satantp)
    if filopt.dcb:
        sta = [sta_t() for _ in range(MAXRCV)]
        sta[0].name = sta_name
        readdcb(filopt.dcb, svr.nav, sta)
    if solopt.geoid > 0 and not opengeoid(solopt.geoid, filopt.geoid):
        msgs.append("geoid data open error: %s" % filopt.geoid)
    return msgs


class RTKNAVIDialog(ToplevelDialog):
    """
    RTKNAVI window.

    :param App app: launcher application
    :param args: positional arguments
    :param kwargs: keyword arguments
    """

    def __init__(self, app, *args, **kwargs):
        kwargs.pop("files", None)
        super().__init__(app, DLG_RTKNAVI, *args, **kwargs)
        self._svr = R.rtksvr_t()
        R.rtksvrinit(self._svr)
        self.opts = (prcopt_default(), solopt_default(), filopt_t())
        self._hint = StringVar()
        self._cycle = StringVar(value="10")
        self._buffsize = StringVar(value="32768")
        self._timeout = StringVar(value="10000")
        self._reconnect = StringVar(value="10000")
        self._navsel = StringVar(value=NAVSEL[0])
        self._nmeareq = StringVar(value=NMEAREQ[0])
        self._nmeapos = [StringVar(value="0") for _ in range(3)]
        self._proxy = StringVar()
        self._optdlg = None
        self._body()
        self._load_config()
        self._finalise()
        self.set_status_label(
            "Set the input streams and options, then press Start", INFOCOL
        )

    # widgets ---------------------------------------------------------------
    def _body(self):
        c = self.container
        frm = LabelFrame(c, text="Streams")
        frm.grid(column=0, row=0, columnspan=2, sticky=EW, padx=3, pady=3)
        for col, t in ((0, "Stream"), (1, "Type"), (2, "Path"), (4, "Format")):
            Label(frm, text=t).grid(column=col, row=0, sticky=W)
        self._inp = [
            StreamRow(frm, i + 1, n, IN_TYPES, IN_FORMATS, hint=self._hint)
            for i, n in enumerate(("(1) Rover", "(2) Base", "(3) Correction"))
        ]
        for r in self._inp:
            r.set_fmt(STRFMT_RTCM3)
        self._out = [
            StreamRow(frm, i + 4, n, OUT_TYPES, SOL_FORMATS, hint=self._hint)
            for i, n in enumerate(("Solution 1", "Solution 2"))
        ]
        self._out[1].set_fmt(SOLF_NMEA)
        self._log = [
            StreamRow(frm, i + 6, n, LOG_TYPES, hint=self._hint)
            for i, n in enumerate(("Log rover", "Log base", "Log corr"))
        ]
        Label(frm, textvariable=self._hint, fg=INFOCOL, anchor=W).grid(
            column=2, row=9, columnspan=3, sticky=W
        )
        frm.grid_columnconfigure(2, weight=1)

        fm = LabelFrame(c, text="Misc")
        fm.grid(column=0, row=1, columnspan=2, sticky=EW, padx=3, pady=3)
        items = (
            ("Cycle (ms)", self._cycle, 7),
            ("Buffer (bytes)", self._buffsize, 8),
            ("Timeout (ms)", self._timeout, 7),
            ("Reconnect (ms)", self._reconnect, 7),
            ("Proxy", self._proxy, 14),
        )
        for i, (t, v, w) in enumerate(items):
            Label(fm, text=t).grid(column=i * 2, row=0, sticky=W, padx=3)
            Entry(fm, textvariable=v, width=w).grid(column=i * 2 + 1, row=0, padx=3)
        Label(fm, text="Nav message").grid(column=0, row=1, sticky=W, padx=3)
        Combobox(
            fm, textvariable=self._navsel, values=NAVSEL, state=READONLY, width=10
        ).grid(column=1, row=1, padx=3)
        Label(fm, text="NMEA request").grid(column=2, row=1, sticky=W, padx=3)
        Combobox(
            fm, textvariable=self._nmeareq, values=NMEAREQ, state=READONLY, width=13
        ).grid(column=3, row=1, padx=3)
        for i, t in enumerate(("Lat (deg)", "Lon (deg)", "Hgt (m)")):
            Label(fm, text=t).grid(column=4 + i * 2, row=1, sticky=W, padx=3)
            Entry(fm, textvariable=self._nmeapos[i], width=12).grid(
                column=5 + i * 2, row=1, padx=3
            )

        fb = Frame(c)
        fb.grid(column=0, row=2, columnspan=2, sticky=EW, padx=3, pady=3)
        self._btn_opt = Button(
            fb,
            image=self.img_settings,
            text=" Options",
            compound="left",
            width=100,
            cursor=CLICK_CURSOR,
            command=self._on_options,
        )
        self._btn_start = Button(
            fb,
            image=self.img_play,
            text=" Start",
            compound="left",
            width=90,
            cursor=CLICK_CURSOR,
            command=self._on_start,
        )
        self._btn_stop = Button(
            fb,
            image=self.img_stop,
            text=" Stop",
            compound="left",
            width=90,
            cursor=CLICK_CURSOR,
            command=self._on_stop,
            state=DISABLED,
        )
        self._btn_opt.grid(column=0, row=0, padx=3)
        self._btn_start.grid(column=1, row=0, padx=3)
        self._btn_stop.grid(column=2, row=0, padx=3)

        fs = LabelFrame(c, text="Solution")
        fs.grid(column=0, row=3, sticky=NSEW, padx=3, pady=3)
        self._lbl_q = Label(
            fs,
            text=SOLQ[0],
            width=8,
            font=("TkDefaultFont", 14, "bold"),
            fg="white",
            bg=QCOLOR[0],
        )
        self._lbl_q.grid(column=0, row=0, rowspan=2, padx=4, pady=4)
        self._lbl_time = Label(fs, text="-", anchor=W, font=("Courier", 11))
        self._lbl_time.grid(column=1, row=0, sticky=W)
        self._lbl_pos = Label(
            fs, text="", anchor=W, justify="left", font=("Courier", 11)
        )
        self._lbl_pos.grid(column=0, row=2, columnspan=2, sticky=W, padx=4)
        self._lbl_info = Label(fs, text="", anchor=W, font=("Courier", 10))
        self._lbl_info.grid(column=1, row=1, sticky=W)

        self._cnv = Canvas(c, width=420, height=190, bg="white")
        self._cnv.grid(column=1, row=3, sticky=NSEW, padx=3, pady=3)

        self._txt = Text(c, height=8, width=110, font=("Courier", 9))
        self._txt.grid(column=0, row=4, columnspan=2, sticky=NSEW, padx=3, pady=3)
        c.grid_columnconfigure(0, weight=1)
        c.grid_columnconfigure(1, weight=1)
        c.grid_rowconfigure(4, weight=1)

    # options ---------------------------------------------------------------
    def _on_options(self):
        if self._optdlg is not None and self._optdlg.winfo_exists():
            self._optdlg.lift()
            return
        self._optdlg = ProcOptDialog(
            self, "RTKNAVI Options", self.opts, self._on_options_ok
        )

    def _on_options_ok(self, opts):
        self.opts = opts
        self._save_config()

    def _int(self, var, default):
        try:
            return int(float(var.get()))
        except ValueError:
            return default

    def _float(self, var):
        try:
            return float(var.get())
        except ValueError:
            return 0.0

    # start / stop ------------------------------------------------------------
    def _on_start(self):
        svr = self._svr
        if svr.state:
            return
        prcopt, solopt, filopt = (o.copy() for o in self.opts)
        rows = self._inp + self._out + self._log
        strs = [r.get_type() for r in rows]
        paths = [r.path.get() for r in rows]
        if strs[0] == STR_NONE:
            self.set_status_label("Select the rover input stream", ERRCOL)
            return
        if base_pos_missing(prcopt):
            self.set_status_label(
                "No base position. Enter it in Options > Positions, or set the base "
                "postype to rtcm",
                ERRCOL,
            )
            return
        formats = [r.get_fmt() for r in self._inp]
        sopt = [solopt.copy(), solopt.copy()]
        sopt[0].posf = self._out[0].get_fmt()
        sopt[1].posf = self._out[1].get_fmt()
        for m in prepare_server(svr, prcopt, solopt, filopt):
            self._log_msg(m)
        timeout = self._int(self._timeout, 10000)
        reconnect = self._int(self._reconnect, 10000)
        buffsize = self._int(self._buffsize, 32768)
        strsetopt([timeout, reconnect, 1000, buffsize, 30, 0, 0, 0])
        strsetdir(filopt.tempdir)
        strsetproxy(self._proxy.get())
        npos = pos2ecef(
            [
                self._float(self._nmeapos[0]) * D2R,
                self._float(self._nmeapos[1]) * D2R,
                self._float(self._nmeapos[2]),
            ]
        )
        err = []
        if not R.rtksvrstart(
            svr,
            self._int(self._cycle, 10),
            buffsize,
            strs,
            paths,
            formats,
            NAVSEL.index(self._navsel.get()),
            None,
            None,
            ["", "", ""],
            5000,
            NMEAREQ.index(self._nmeareq.get()),
            npos,
            prcopt,
            sopt,
            None,
            err,
        ):
            self.set_status_label(
                "RTK server start error (%s)" % (err[0] if err else ""), ERRCOL
            )
            return
        self._save_config()
        self._set_running(True)
        self.set_status_label("RTK server started", OKCOL)
        self.after(200, self._poll)

    def _on_stop(self):
        if not self._svr.state:
            return
        R.rtksvrstop(self._svr, None)
        if self.opts[1].geoid > 0:
            closegeoid()
        self._set_running(False)
        self.set_status_label("RTK server stopped", INFOCOL)

    def _set_running(self, on):
        self._btn_start.configure(state=DISABLED if on else NORMAL)
        self._btn_stop.configure(state=NORMAL if on else DISABLED)
        self._btn_opt.configure(state=DISABLED if on else NORMAL)
        for r in self._inp + self._out + self._log:
            r.enable(not on)

    # monitor -------------------------------------------------------------------
    def _log_msg(self, s):
        self._txt.insert(END, s.rstrip("\n") + "\n")
        n = int(self._txt.index("end-1c").split(".", maxsplit=1)[0])
        if n > 1000:
            self._txt.delete("1.0", "%d.0" % (n - 1000))
        self._txt.see(END)

    def _poll(self):
        svr = self._svr
        if not svr.state:
            for r in self._inp + self._out + self._log:
                r.set_state(0)
            return
        try:
            self._update_view()
        except Exception as err:  # pylint: disable=broad-except
            self.set_status_label(str(err), ERRCOL)
        self.after(500, self._poll)

    def _update_view(self):
        svr = self._svr
        sstat, msg = R.rtksvrsstat(svr)
        for i, r in enumerate(self._inp + self._out + self._log):
            r.set_state(sstat[i])
        if msg:
            self.set_status_label(msg, INFOCOL)
        with svr.lock:
            sols = svr.solbuf[: svr.nsol]
            svr.solbuf = []
            svr.nsol = 0
            sol = svr.rtk.sol.copy()
            rb = list(svr.rtk.rb[0:3])
            mode = svr.rtk.opt.mode
            nobase = needs_base_pos(svr.rtk.opt) and pos_unset(rb)
            errs = svr.rtk.errbuf[: svr.rtk.neb] if svr.rtk.neb > 0 else ""
            svr.rtk.neb = 0
            svr.rtk.errbuf = ""
        for s in sols[-20:]:
            if s.stat and s.time.time:
                p = ecef2pos(s.rr)
                self._log_msg(
                    "%s %-6s %13.8f %14.8f %10.3f ns=%2d"
                    % (
                        time2str(s.time, 1),
                        SOLQ[s.stat] if s.stat < len(SOLQ) else "?",
                        p[0] * R2D,
                        p[1] * R2D,
                        p[2],
                        s.ns,
                    )
                )
        if errs:
            self._log_msg(errs)
        q = sol.stat if 0 <= sol.stat < len(SOLQ) else 0
        self._lbl_q.configure(text=SOLQ[q], bg=QCOLOR[q])
        self._lbl_time.configure(
            text=(time2str(sol.time, 1) + " GPST") if sol.time.time else "-"
        )
        if norm(sol.rr, 3) > 0.0:
            pos = ecef2pos(sol.rr)
            Qr = [
                sol.qr[0],
                sol.qr[3],
                sol.qr[5],
                sol.qr[3],
                sol.qr[1],
                sol.qr[4],
                sol.qr[5],
                sol.qr[4],
                sol.qr[2],
            ]
            Qe = covenu(pos, Qr)
            sd = [math.sqrt(max(Qe[k], 0.0)) for k in (0, 4, 8)]
            bl = 0.0
            if mode > 0 and norm(rb, 3) > 0.0:
                bl = norm([sol.rr[k] - rb[k] for k in range(3)], 3)
            base = "no base position yet" if nobase else "%10.3f m" % bl
            self._lbl_pos.configure(
                text=(
                    "Lat %14.9f deg   E std %7.3f m\nLon %14.9f deg   N std %7.3f m\n"
                    "Hgt %14.4f m     U std %7.3f m\nBaseline %s"
                    % (pos[0] * R2D, sd[0], pos[1] * R2D, sd[1], pos[2], sd[2], base)
                )
            )
        self._lbl_info.configure(
            text="Ns %2d  Age %5.1f s  Ratio %5.1f" % (sol.ns, sol.age, sol.ratio)
        )
        self._draw_snr()

    def _draw_snr(self):
        ns, _, sat, _, el, snr, vsat = R.rtksvrostat(self._svr, 0)
        c = self._cnv
        c.delete("all")
        w = int(c.winfo_width()) or 420
        h = int(c.winfo_height()) or 190
        x0, y0, y1 = 30, h - 30, 10
        c.create_text(4, y1, text="dBHz", anchor="nw", font=("TkDefaultFont", 7))
        for v in (10, 20, 30, 40, 50):
            y = y0 - (y0 - y1) * v / 60.0
            c.create_line(x0, y, w - 5, y, fill="#E0E0E0")
            c.create_text(x0 - 3, y, text=str(v), anchor="e", font=("TkDefaultFont", 7))
        if ns <= 0:
            c.create_text(w / 2, h / 2, text="No rover observations", fill="#808080")
            return
        bw = max(4, min(20, (w - x0 - 10) / ns))
        for k in range(ns):
            x = x0 + 4 + k * bw
            s = snr[k][0] if snr[k] else 0
            y = y0 - (y0 - y1) * min(s, 60) / 60.0
            col = SYSCOL.get(satsys(sat[k])[0], "#000000") if vsat[k][0] else "#C0C0C0"
            c.create_rectangle(x, y, x + bw - 2, y0, fill=col, outline="")
            c.create_text(
                x + bw / 2 - 1,
                y0 + 3,
                text=satno2id(sat[k]),
                angle=90,
                anchor="e",
                font=("TkDefaultFont", 6),
            )
            if el[k] > 0:
                c.create_text(
                    x + bw / 2 - 1,
                    y - 2,
                    text="%d" % int(el[k] * R2D),
                    anchor="s",
                    font=("TkDefaultFont", 6),
                    fill="#606060",
                )

    # settings ----------------------------------------------------------------
    def _load_config(self):
        opts = load_conf(OPTSFILE) if os.path.exists(OPTSFILE) else None
        if opts is not None:
            self.opts = opts
        try:
            with open(CONFIGFILE, encoding="utf-8") as fp:
                cfg = json.load(fp)
        except (OSError, ValueError):
            return
        for rows, key in ((self._inp, "inp"), (self._out, "out"), (self._log, "log")):
            for r, d in zip(rows, cfg.get(key, [])):
                r.from_dict(d)
        for var, key in (
            (self._cycle, "cycle"),
            (self._buffsize, "buffsize"),
            (self._timeout, "timeout"),
            (self._reconnect, "reconnect"),
            (self._navsel, "navsel"),
            (self._nmeareq, "nmeareq"),
            (self._proxy, "proxy"),
        ):
            if key in cfg:
                var.set(cfg[key])
        for var, v in zip(self._nmeapos, cfg.get("nmeapos", [])):
            var.set(v)

    def _save_config(self):
        cfg = {
            "inp": [r.to_dict() for r in self._inp],
            "out": [r.to_dict() for r in self._out],
            "log": [r.to_dict() for r in self._log],
            "cycle": self._cycle.get(),
            "buffsize": self._buffsize.get(),
            "timeout": self._timeout.get(),
            "reconnect": self._reconnect.get(),
            "navsel": self._navsel.get(),
            "nmeareq": self._nmeareq.get(),
            "proxy": self._proxy.get(),
            "nmeapos": [v.get() for v in self._nmeapos],
        }
        try:
            os.makedirs(CONFIGDIR, exist_ok=True)
            with open(CONFIGFILE, "w", encoding="utf-8") as fp:
                json.dump(cfg, fp, indent=1)
            save_conf(OPTSFILE, *self.opts, comment="RTKNAVI options (PyRTKLIB)")
        except OSError:
            pass

    # scripting helpers -----------------------------------------------------------
    def set_streams(self, rover, out1=None, conf=None, fmt=STRFMT_RTCM3, solf=SOLF_LLH):
        """
        Set the streams (for scripts and tests).

        :param tuple rover: rover stream (type, path)
        :param out1: solution output stream (type, path) (None: none)
        :type out1: tuple or None
        :param conf: options file (.conf) path (None: none)
        :type conf: str or None
        :param str fmt: input format (``STRFMT_???``)
        :param sol_t solf: solution format (``SOLF_???``)
        """
        self._inp[0].set_type(rover[0])
        self._inp[0].path.set(rover[1])
        self._inp[0].set_fmt(fmt)
        if out1:
            self._out[0].set_type(out1[0])
            self._out[0].path.set(out1[1])
            self._out[0].set_fmt(solf)
        if conf:
            opts = load_conf(conf)
            if opts is not None:
                self.opts = opts

    def start(self):
        """Start the server, as the Start button."""
        self._on_start()

    def stop(self):
        """Stop the server, as the Stop button."""
        self._on_stop()

    def on_exit(self, *args, **kwargs):
        """
        Handle the exit button and the closing of the window.

        :param args: event arguments (unused)
        :param kwargs: event keyword arguments (unused)
        """
        self._on_stop()
        self._save_config()
        super().on_exit(*args, **kwargs)
