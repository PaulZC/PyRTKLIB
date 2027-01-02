"""
rtkconv_dialog.py

RTKCONV tool window: converts RTCM 3 logs to RINEX OBS/NAV using the
ported convrnx module. Layout follows RTKLIB's RTKCONV (time window,
input file and format, output directory and files, options, convert /
abort) built with PyGPSClient-style widgets, icons and status bar.

Conversion runs in a worker thread; progress messages from RTKLIB's
showmsg() are passed back to the tkinter thread through a queue.
"""

# pylint: disable=unnecessary-lambda

import json
import os
import queue
import threading
from tkinter import (
    DISABLED,
    EW,
    NORMAL,
    Button,
    Checkbutton,
    E,
    Entry,
    Frame,
    IntVar,
    Label,
    LabelFrame,
    StringVar,
    W,
    filedialog,
    messagebox,
)
from tkinter.ttk import Combobox

from pyrtklib.rtklib.convrnx import convrnx, dropped_msg
from pyrtklib.rtklib.rtkcmn import (
    epoch2time,
    set_showmsg,
    str2time,
    time2epoch,
    time2str,
    timeget,
    utc2gpst,
)
from pyrtklib.rtklib.rtklib_h import STRFMT_RINEX, gtime_t
from pyrtklib.rtkconv_cli import (
    FORMATS,
    RNXVER,
    TRTCM_FORMATS,
    autoformat,
    default_rnxopt,
    format_by_name,
)
from pyrtklib.ui.convopt_dialog import DEFAULT_OPTIONS, ConvOptDialog
from pyrtklib.ui.globals import (
    CLICK_CURSOR,
    CONFIGDIR,
    DLG_CONVOPT,
    DLG_RTKCONV,
    ERRCOL,
    INFOCOL,
    OKCOL,
    READONLY,
)
from pyrtklib.ui.toplevel_dialog import ToplevelDialog

FORMAT_AUTO = "Auto"
OUTLABELS = (
    "RINEX OBS",
    "RINEX NAV",
    "GLO NAV",
    "SBAS NAV",
    "QZS NAV",
    "GAL NAV",
    "BDS NAV",
    "NavIC NAV",
    "SBAS Log",
)
OUTEXT = (".obs", ".nav", ".gnav", ".hnav", ".qnav", ".lnav", ".cnav", ".inav", ".sbs")
CONFIGFILE = os.path.join(CONFIGDIR, "rtkconv.json")
TIMEFMT = "%Y/%m/%d %H:%M:%S"


def time2text(t: gtime_t) -> str:
    """
    Time to text "yyyy/mm/dd hh:mm:ss".

    :param gtime_t t: time
    :return: time text
    :rtype: str
    """
    return time2str(t, 0)


def text2time(text: str):
    """
    Text "yyyy/mm/dd hh:mm:ss" to time.

    :param str text: text
    :return: time, or None if the text is not valid
    :rtype: gtime_t or None
    """
    s = text.replace("/", " ").replace(":", " ").replace("-", " ")
    return str2time(s, 0, len(s))


class RTKCONVDialog(ToplevelDialog):
    """
    RTKCONV window.

    :param App app: launcher application
    :param args: positional arguments
    :param kwargs: keyword arguments
    """

    def __init__(self, app, *args, **kwargs):
        super().__init__(app, DLG_RTKCONV, *args, **kwargs)
        now = time2text(utc2gpst(timeget()))
        self._ts_ena = IntVar()
        self._te_ena = IntVar()
        self._tint_ena = IntVar()
        self._tunit_ena = IntVar()
        self._ts = StringVar(value=now)
        self._te = StringVar(value=now)
        self._tint = StringVar(value="1")
        self._tunit = StringVar(value="24")
        self._infile = StringVar()
        self._format = StringVar(value=FORMAT_AUTO)
        self._trtcm = StringVar(value=now)
        self._outdir_ena = IntVar()
        self._outdir = StringVar()
        self._out_ena = [IntVar(value=1 if i < 2 else 0) for i in range(len(OUTLABELS))]
        self._outfile = [StringVar() for _ in OUTLABELS]
        self.options = dict(DEFAULT_OPTIONS)
        self._queue = queue.Queue()
        self._abort = threading.Event()
        self._worker = None
        self._optdlg = None

        self._body()
        self._do_layout()
        self._load_config()
        self._attach_events()
        self._update_widgets()
        self._finalise()
        self.set_status_label("Select input file and press Convert", INFOCOL)

    # widgets ------------------------------------------------------------
    def _body(self):
        c = self.container
        self._frm_time = LabelFrame(c, text="Time window (GPST)")
        self._chk_ts = Checkbutton(self._frm_time, text="Start", variable=self._ts_ena)
        self._ent_ts = Entry(self._frm_time, textvariable=self._ts, width=20)
        self._chk_te = Checkbutton(self._frm_time, text="End", variable=self._te_ena)
        self._ent_te = Entry(self._frm_time, textvariable=self._te, width=20)
        self._chk_tint = Checkbutton(
            self._frm_time, text="Interval (s)", variable=self._tint_ena
        )
        self._ent_tint = Entry(self._frm_time, textvariable=self._tint, width=8)
        self._chk_tunit = Checkbutton(
            self._frm_time, text="Unit (H)", variable=self._tunit_ena
        )
        self._ent_tunit = Entry(self._frm_time, textvariable=self._tunit, width=8)

        self._frm_in = LabelFrame(c, text="RTCM, Receiver Raw Data or RINEX OBS")
        self._ent_infile = Entry(self._frm_in, textvariable=self._infile, width=60)
        self._btn_infile = Button(
            self._frm_in,
            image=self.img_load,
            width=45,
            height=35,
            command=lambda: self._on_infile(),
            cursor=CLICK_CURSOR,
        )
        self._lbl_format = Label(self._frm_in, text="Format")
        self._cmb_format = Combobox(
            self._frm_in,
            textvariable=self._format,
            width=20,
            values=(FORMAT_AUTO,) + FORMATS,
            state=READONLY,
        )
        self._lbl_trtcm = Label(self._frm_in, text="Approx. log start (GPST)")
        self._ent_trtcm = Entry(self._frm_in, textvariable=self._trtcm, width=20)
        self._btn_now = Button(
            self._frm_in,
            text="Now",
            command=lambda: self._on_now(),
            cursor=CLICK_CURSOR,
        )

        self._frm_out = LabelFrame(c, text="RINEX output")
        self._chk_outdir = Checkbutton(
            self._frm_out, text="Output Directory", variable=self._outdir_ena
        )
        self._ent_outdir = Entry(self._frm_out, textvariable=self._outdir, width=50)
        self._btn_outdir = Button(
            self._frm_out,
            image=self.img_load,
            width=45,
            height=35,
            command=lambda: self._on_outdir(),
            cursor=CLICK_CURSOR,
        )
        self._chk_out = []
        self._ent_out = []
        for i, lbl in enumerate(OUTLABELS):
            self._chk_out.append(
                Checkbutton(
                    self._frm_out,
                    text=lbl,
                    width=10,
                    anchor=W,
                    variable=self._out_ena[i],
                    command=self._update_widgets,
                )
            )
            self._ent_out.append(
                Entry(self._frm_out, textvariable=self._outfile[i], width=60)
            )

        self._frm_btn = Frame(c)
        self._btn_options = Button(
            self._frm_btn,
            image=self.img_settings,
            width=45,
            height=35,
            command=lambda: self._on_options(),
            cursor=CLICK_CURSOR,
        )
        self._lbl_options = Label(self._frm_btn, text="Options")
        self._btn_convert = Button(
            self._frm_btn,
            image=self.img_play,
            width=45,
            height=35,
            command=lambda: self._on_convert(),
            cursor=CLICK_CURSOR,
        )
        self._lbl_convert = Label(self._frm_btn, text="Convert")
        self._btn_abort = Button(
            self._frm_btn,
            image=self.img_stop,
            width=45,
            height=35,
            command=lambda: self._on_abort(),
            cursor=CLICK_CURSOR,
            state=DISABLED,
        )
        self._lbl_abort = Label(self._frm_btn, text="Abort")

    def _do_layout(self):
        self._frm_time.grid(column=0, row=0, sticky=EW, padx=3, pady=3)
        for col, (chk, ent) in enumerate(
            (
                (self._chk_ts, self._ent_ts),
                (self._chk_te, self._ent_te),
                (self._chk_tint, self._ent_tint),
                (self._chk_tunit, self._ent_tunit),
            )
        ):
            chk.grid(column=col * 2, row=0, sticky=W)
            ent.grid(column=col * 2 + 1, row=0, sticky=W, padx=(0, 8))

        self._frm_in.grid(column=0, row=1, sticky=EW, padx=3, pady=3)
        self._ent_infile.grid(column=0, row=0, columnspan=5, sticky=EW, padx=3)
        self._btn_infile.grid(column=5, row=0, padx=3, pady=2)
        self._lbl_format.grid(column=0, row=1, sticky=W, padx=3)
        self._cmb_format.grid(column=1, row=1, sticky=W)
        self._lbl_trtcm.grid(column=2, row=1, sticky=E, padx=(12, 3))
        self._ent_trtcm.grid(column=3, row=1, sticky=W)
        self._btn_now.grid(column=4, row=1, sticky=W, padx=3)
        self._frm_in.grid_columnconfigure(0, weight=1)

        self._frm_out.grid(column=0, row=2, sticky=EW, padx=3, pady=3)
        self._chk_outdir.grid(column=0, row=0, sticky=W)
        self._ent_outdir.grid(column=1, row=0, sticky=EW)
        self._btn_outdir.grid(column=2, row=0, padx=3, pady=2)
        for i in range(len(OUTLABELS)):
            self._chk_out[i].grid(column=0, row=i + 1, sticky=W)
            self._ent_out[i].grid(
                column=1, row=i + 1, columnspan=2, sticky=EW, padx=(0, 3)
            )
        self._frm_out.grid_columnconfigure(1, weight=1)

        self._frm_btn.grid(column=0, row=3, sticky=E, padx=3, pady=3)
        for col, (btn, lbl) in enumerate(
            (
                (self._btn_options, self._lbl_options),
                (self._btn_convert, self._lbl_convert),
                (self._btn_abort, self._lbl_abort),
            )
        ):
            btn.grid(column=col, row=0, padx=6)
            lbl.grid(column=col, row=1)
        self.container.grid_columnconfigure(0, weight=1)

    def _attach_events(self):
        for var in (
            self._ts_ena,
            self._te_ena,
            self._tint_ena,
            self._tunit_ena,
            self._outdir_ena,
        ):
            var.trace_add("write", lambda *a: self._update_widgets())
        self._infile.trace_add("write", lambda *a: self._set_outfiles())
        self._outdir.trace_add("write", lambda *a: self._set_outfiles())
        self._outdir_ena.trace_add("write", lambda *a: self._set_outfiles())
        self._format.trace_add("write", lambda *a: self._update_widgets())
        self._infile.trace_add("write", lambda *a: self._update_widgets())

    def _input_format(self) -> int:
        """selected input format (Auto: from the file extension), -1 if unknown"""
        fmt = self._format.get()
        if fmt == FORMAT_AUTO:
            return autoformat(self._infile.get().strip())
        return format_by_name(fmt)

    def _update_widgets(self):
        busy = self._worker is not None and self._worker.is_alive()
        self._ent_ts["state"] = NORMAL if self._ts_ena.get() else DISABLED
        self._ent_te["state"] = NORMAL if self._te_ena.get() else DISABLED
        self._ent_tint["state"] = NORMAL if self._tint_ena.get() else DISABLED
        self._ent_tunit["state"] = (
            NORMAL
            if self._tunit_ena.get() and self._ts_ena.get() and self._te_ena.get()
            else DISABLED
        )
        self._ent_outdir["state"] = NORMAL if self._outdir_ena.get() else DISABLED
        fmt = self._input_format()
        # SBAS log only for non-RINEX input (UpdateEnable: OutFileEna9=!rnx)
        rnx = (
            fmt == STRFMT_RINEX
            if self._format.get() == FORMAT_AUTO
            else "RINEX" in self._format.get()
        )
        self._chk_out[8]["state"] = DISABLED if rnx else NORMAL
        for i in range(len(OUTLABELS)):
            ena = self._out_ena[i].get() and not (i == 8 and rnx)
            self._ent_out[i]["state"] = NORMAL if ena else DISABLED
        # approx. log start time only for RTCM 2, RTCM 3 and RT17 (or unknown)
        st = NORMAL if fmt in TRTCM_FORMATS or fmt < 0 else DISABLED
        self._ent_trtcm["state"] = st
        self._btn_now["state"] = st
        self._btn_convert["state"] = DISABLED if busy else NORMAL
        self._btn_options["state"] = DISABLED if busy else NORMAL
        self._btn_abort["state"] = NORMAL if busy else DISABLED

    # events -------------------------------------------------------------
    def _set_outfiles(self):
        """derive output file names from input file (as RTKCONV SetOutFiles)"""
        infile = self._infile.get().strip()
        if not infile:
            return
        if self._outdir_ena.get() and self._outdir.get().strip():
            base = os.path.join(self._outdir.get().strip(), os.path.basename(infile))
        else:
            base = infile
        base = base.replace("*", "0").replace("?", "0")
        base = os.path.splitext(base)[0]
        for i, ext in enumerate(OUTEXT):
            self._outfile[i].set(base + ext)

    def _on_infile(self):
        path = filedialog.askopenfilename(
            parent=self,
            title="Input RTCM, RCV RAW or RINEX File",
            initialdir=os.path.dirname(self._infile.get()) or os.getcwd(),
            filetypes=(
                ("All files", "*.*"),
                ("RTCM 2", "*.rtcm2"),
                ("RTCM 3", "*.rtcm3 *.rtcm *.rtc *.rt3"),
                ("NovAtel", "*.gps"),
                ("u-blox", "*.ubx"),
                ("Swift SBP", "*.sbp"),
                ("Hemisphere", "*.bin"),
                ("Javad", "*.jps"),
                ("BINEX", "*.bnx *.binex"),
                ("Trimble RT17", "*.rt17"),
                ("Septentrio", "*.sbf"),
                ("Unicore", "*.unc"),
                ("RINEX OBS", "*.obs *.*o *.*O *.rnx"),
                ("RINEX NAV", "*.nav *.*n *.*g *.*l *.*p"),
            ),
        )
        if path:
            self._infile.set(os.path.normpath(path))

    def _on_outdir(self):
        path = filedialog.askdirectory(
            parent=self,
            title="Output Directory",
            initialdir=self._outdir.get() or os.getcwd(),
        )
        if path:
            self._outdir.set(os.path.normpath(path))
            self._outdir_ena.set(1)

    def _on_now(self):
        self._trtcm.set(time2text(utc2gpst(timeget())))

    def _on_options(self):
        if self._optdlg is not None and self._optdlg.winfo_exists():
            self._optdlg.lift()
            return
        self._optdlg = ConvOptDialog(
            self, DLG_CONVOPT, self.options, self._on_options_ok
        )

    def _on_options_ok(self, options: dict):
        self.options = options
        self._save_config()
        self.set_status_label("Options updated", OKCOL)

    def _build_rnxopt(self):
        """build rnxopt_t from the window and options settings"""
        o = self.options
        kw = {}
        if self._ts_ena.get():
            t = text2time(self._ts.get())
            if t is None:
                raise ValueError("invalid start time")
            kw["ts"] = t
        if self._te_ena.get():
            t = text2time(self._te.get())
            if t is None:
                raise ValueError("invalid end time")
            kw["te"] = t
        if self._tint_ena.get():
            kw["tint"] = float(self._tint.get())
        if self._tunit_ena.get() and self._ts_ena.get() and self._te_ena.get():
            kw["tunit"] = float(self._tunit.get()) * 3600.0
        if self._input_format() in TRTCM_FORMATS:  # as RTKCONV's start-time dialog
            t = text2time(self._trtcm.get())
            if t is None:
                raise ValueError("invalid approx. log start time")
            kw["trtcm"] = t
        else:
            kw["trtcm"] = gtime_t()
        kw["rnxver"] = RNXVER[o["rnxver"]]
        kw["staid"] = o["rnxcode"]
        kw["runby"] = o["runby"]
        kw["marker"] = o["marker"]
        kw["markerno"] = o["markerno"]
        kw["markertype"] = o["markertype"]
        kw["name"] = [o["observer"], o["agency"]]
        kw["rec"] = [o["rec0"], o["rec1"], o["rec2"]]
        kw["ant"] = [o["ant0"], o["ant1"], o["ant2"]]
        kw["antdel"] = [float(x) for x in o["antdel"]]
        if o["autopos"]:
            kw["apppos"] = [float(x) for x in o["apppos"]]
        kw["autopos"] = int(o["autopos"])
        kw["rcvopt"] = o["rcvopt"]
        kw["navsys"] = int(o["navsys"])
        kw["obstype"] = int(o["obstype"])
        kw["freqtype"] = int(o["freqtype"])
        kw["comment"] = [o["comment0"], o["comment1"]]
        kw["exsats"] = o["exsats"]
        kw["phshift"] = int(o["phshift"])
        kw["halfcyc"] = int(o["halfcyc"])
        kw["sortsats"] = int(o["sortsats"])
        kw["outiono"] = int(o["outiono"])
        kw["outtime"] = int(o["outtime"])
        kw["outleaps"] = int(o["outleaps"])
        kw["sep_nav"] = int(o["sepnav"])
        kw["ttol"] = float(o["timetol"])
        kw["mask"] = list(o["codemask"])
        return default_rnxopt(**kw)

    def _on_convert(self):
        infile = self._infile.get().strip()
        if not infile:
            self.set_status_label("No input file", ERRCOL)
            return
        fmt = self._input_format()
        if fmt < 0:
            self.set_status_label("File format can not be recognized", ERRCOL)
            return
        try:
            opt = self._build_rnxopt()
        except ValueError as err:
            self.set_status_label(f"Option error: {err}", ERRCOL)
            return
        sep_nav = opt.rnxver <= 299 or opt.sep_nav
        ofile = [""] * 9
        for i in range(9):
            if i in range(2, 8) and not sep_nav:
                continue
            if self._out_ena[i].get():
                ofile[i] = self._outfile[i].get().strip()
        if fmt == STRFMT_RINEX:
            ofile[8] = ""  # no SBAS log from RINEX input (OutFile9 disabled)
        if not ofile[0] and not any(ofile[1:]):
            self.set_status_label("No output file selected", ERRCOL)
            return
        # check overwrite output files (as RTKCONV's confirmation dialog)
        exist = [f for f in ofile if f and os.path.exists(f)]
        if exist and not messagebox.askyesno(
            "Overwrite",
            "Overwrite existing file(s)?\n\n" + "\n".join(exist),
            parent=self,
        ):
            self.set_status_label("Conversion cancelled", INFOCOL)
            return
        self._save_config()
        self._abort.clear()
        self._worker = threading.Thread(
            target=self._run, args=(fmt, opt, infile, ofile), daemon=True
        )
        self._worker.start()
        self._update_widgets()
        self.after(100, self._poll)

    def _run(self, fmt, opt, infile, ofile):
        """worker thread"""

        def cb(msg: str) -> int:
            if msg:
                self._queue.put(("msg", msg))
            return 1 if self._abort.is_set() else 0

        set_showmsg(cb)
        try:
            stat = convrnx(fmt, opt, infile, ofile)
            self._queue.put(("done", (stat, opt, ofile)))
        except Exception as err:  # pylint: disable=broad-exception-caught
            self.logger.exception("conversion error")
            self._queue.put(("error", str(err)))
        finally:
            set_showmsg(None)

    def _poll(self):
        last = None
        try:
            while True:
                kind, val = self._queue.get_nowait()
                if kind == "msg":
                    last = val
                elif kind == "done":
                    stat, opt, ofile = val
                    if stat > 0:
                        made = [f for f in ofile if f and os.path.exists(f)]
                        self.set_status_label(
                            f"Done: {time2text(opt.tstart)} - {time2text(opt.tend)} "
                            f"-> {', '.join(os.path.basename(f) for f in made)}",
                            OKCOL,
                        )
                        if opt.dropped:
                            msg = dropped_msg(opt)
                            nsig = len(opt.dropped)
                            self.logger.warning(msg)
                            self.set_status_label(
                                f"Done, but {nsig} signal{'s' * (nsig > 1)} left out "
                                f"(not in RINEX {opt.rnxver / 100:.2f})",
                                ERRCOL,
                            )
                            self.after_idle(
                                lambda: messagebox.showwarning(
                                    "Signals left out", msg, parent=self
                                )
                            )
                    elif stat < 0:
                        self.set_status_label("Conversion aborted", ERRCOL)
                    else:
                        self.set_status_label(f"Conversion failed {last or ''}", ERRCOL)
                    self._worker = None
                    self._update_widgets()
                    return
                elif kind == "error":
                    self.set_status_label(f"Error: {val}", ERRCOL)
                    self._worker = None
                    self._update_widgets()
                    return
        except queue.Empty:
            pass
        if last:
            self.set_status_label(last, INFOCOL)
        self.after(100, self._poll)

    def _on_abort(self):
        self._abort.set()
        self.set_status_label("Aborting...", ERRCOL)

    def on_exit(self, *args, **kwargs):
        """
        Handle the exit button and the closing of the window.

        :param args: event arguments (unused)
        :param kwargs: event keyword arguments (unused)
        """
        self._abort.set()
        self._save_config()
        super().on_exit(*args, **kwargs)

    # configuration --------------------------------------------------------
    def _load_config(self):
        try:
            with open(CONFIGFILE, encoding="utf-8") as f:
                cfg = json.load(f)
        except (OSError, ValueError):
            return
        self.options.update(cfg.get("options", {}))
        for key, var in self._persist_vars():
            if key in cfg:
                var.set(cfg[key])
        for i, v in enumerate(cfg.get("out_ena", [])[: len(OUTLABELS)]):
            self._out_ena[i].set(v)

    def _save_config(self):
        cfg = {key: var.get() for key, var in self._persist_vars()}
        cfg["out_ena"] = [v.get() for v in self._out_ena]
        cfg["options"] = self.options
        try:
            os.makedirs(CONFIGDIR, exist_ok=True)
            with open(CONFIGFILE, "w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=2)
        except OSError:
            pass

    def _persist_vars(self):
        return (
            ("ts_ena", self._ts_ena),
            ("te_ena", self._te_ena),
            ("tint_ena", self._tint_ena),
            ("tunit_ena", self._tunit_ena),
            ("ts", self._ts),
            ("te", self._te),
            ("tint", self._tint),
            ("tunit", self._tunit),
            ("infile", self._infile),
            ("format", self._format),
            ("outdir_ena", self._outdir_ena),
            ("outdir", self._outdir),
        )

    # for scripting / tests --------------------------------------------------
    def set_input(self, path: str, trtcm: str = None):
        """
        Set the input file.

        :param str path: path
        :param trtcm: approximate log start time "yyyy/mm/dd hh:mm:ss"
        :type trtcm: str or None
        """
        self._infile.set(path)
        if trtcm:
            self._trtcm.set(trtcm)

    def convert(self):
        """Start the conversion, as the Convert button."""
        self._on_convert()

    @property
    def busy(self) -> bool:
        """
        Test for a running conversion.

        :return: True while a conversion is running
        :rtype: bool
        """
        return self._worker is not None


__all__ = ["RTKCONVDialog", "time2epoch", "epoch2time"]
