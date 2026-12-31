"""
rtkpost_dialog.py

RTKPOST tool window: post-processing positioning with the ported postpos
module (the same engine as rnx2rtkp). Layout follows RTKLIB's RTKPOST:
time window, rover / base RINEX OBS, navigation and precise products,
solution output file, Options / Execute / Abort / View / Plot.

Processing runs in a worker thread; progress messages from showmsg() are
passed back to the tkinter thread through a queue, and Abort makes
showmsg() return 1 so that postpos stops as in the C GUI.

Processing options are kept as an RTKLIB .conf file (~/.pyrtklib/rtkpost.conf)
so they can be used unchanged with rnx2rtkp -k.
"""

# pylint: disable=unnecessary-lambda

import json
import os
import queue
import threading
from tkinter import (
    DISABLED,
    END,
    EW,
    NORMAL,
    NSEW,
    Button,
    Checkbutton,
    E,
    Entry,
    Frame,
    IntVar,
    Label,
    LabelFrame,
    Scrollbar,
    StringVar,
    Text,
    Toplevel,
    W,
    filedialog,
    messagebox,
)

from pyrtklib.rtklib.postpos import postpos
from pyrtklib.rtklib.rtkcmn import set_showmsg, str2time, time2str, timeget, utc2gpst
from pyrtklib.rtklib.rtklib_h import (
    PATCH_LEVEL,
    PMODE_DGPS,
    PMODE_FIXED,
    VER_RTKLIB,
    filopt_t,
    gtime_t,
    prcopt_default,
    solopt_default,
)
from pyrtklib.ui.globals import (
    CLICK_CURSOR,
    CONFIGDIR,
    DLG_RTKPOST,
    ERRCOL,
    INFOCOL,
    OKCOL,
)
from pyrtklib.ui.procopt_dialog import (
    ProcOptDialog,
    base_pos_missing,
    load_conf,
    save_conf,
)
from pyrtklib.ui.toplevel_dialog import ToplevelDialog

CONFIGFILE = os.path.join(CONFIGDIR, "rtkpost.json")
OPTSFILE = os.path.join(CONFIGDIR, "rtkpost.conf")
NNAV = 4
OBS_TYPES = (("RINEX OBS", "*.obs *.*o *.*O *.rnx *.crx *.*d"), ("All files", "*.*"))
NAV_TYPES = (
    (
        "RINEX NAV / SP3 / CLK",
        "*.nav *.*n *.*N *.*g *.*p *.rnx *.sp3 *.eph *.clk *.*i *.sbs *.fcb",
    ),
    ("All files", "*.*"),
)


def text2time(text: str):
    """
    Text "yyyy/mm/dd hh:mm:ss" to time.

    :param str text: text
    :return: time, or None if the text is not valid
    :rtype: gtime_t or None
    """
    s = text.replace("/", " ").replace(":", " ").replace("-", " ")
    return str2time(s, 0, len(s))


def default_opts():
    """
    Default options of RTKPOST.

    :return: (processing options, solution options, file options)
    :rtype: tuple
    """
    sopt = solopt_default()
    return prcopt_default(), sopt, filopt_t()


class RTKPOSTDialog(ToplevelDialog):
    """
    RTKPOST window.

    :param App app: launcher application
    :param args: positional arguments
    :param kwargs: keyword arguments
    """

    def __init__(self, app, *args, **kwargs):
        super().__init__(app, DLG_RTKPOST, *args, **kwargs)
        now = time2str(utc2gpst(timeget()), 0)
        self._ts_ena, self._te_ena = IntVar(), IntVar()
        self._tint_ena, self._tunit_ena = IntVar(), IntVar()
        self._ts, self._te = StringVar(value=now), StringVar(value=now)
        self._tint, self._tunit = StringVar(value="0"), StringVar(value="24")
        self._rov = StringVar()
        self._base = StringVar()
        self._nav = [StringVar() for _ in range(NNAV)]
        self._outdir_ena = IntVar()
        self._outdir = StringVar()
        self._outfile = StringVar()
        self.opts = default_opts()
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
        self.set_status_label("Select input files and press Execute", INFOCOL)

    # widgets ------------------------------------------------------------
    def _filerow(self, frm, var, row, cmd):
        ent = Entry(frm, textvariable=var, width=64)
        ent.grid(column=0, row=row, sticky=EW, padx=3)
        Button(
            frm,
            image=self.img_load,
            width=45,
            height=26,
            cursor=CLICK_CURSOR,
            command=cmd,
        ).grid(column=1, row=row, padx=3, pady=1)
        return ent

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

        self._frm_rov = LabelFrame(c, text="RINEX OBS: Rover")
        self._filerow(
            self._frm_rov,
            self._rov,
            0,
            lambda: self._browse(self._rov, "Rover RINEX OBS", OBS_TYPES),
        )
        self._frm_base = LabelFrame(c, text="RINEX OBS: Base Station")
        self._ent_base = self._filerow(
            self._frm_base,
            self._base,
            0,
            lambda: self._browse(self._base, "Base RINEX OBS", OBS_TYPES),
        )
        self._frm_nav = LabelFrame(c, text="RINEX NAV / CLK, SP3, FCB, IONEX, SBAS")
        for i in range(NNAV):
            self._filerow(
                self._frm_nav,
                self._nav[i],
                i,
                lambda v=self._nav[i]: self._browse(v, "NAV / Products", NAV_TYPES),
            )

        self._frm_out = LabelFrame(c, text="Solution")
        self._chk_outdir = Checkbutton(
            self._frm_out, text="Dir", variable=self._outdir_ena
        )
        self._ent_outdir = Entry(self._frm_out, textvariable=self._outdir, width=56)
        self._btn_outdir = Button(
            self._frm_out,
            image=self.img_load,
            width=45,
            height=26,
            cursor=CLICK_CURSOR,
            command=lambda: self._on_outdir(),
        )
        self._ent_outfile = Entry(self._frm_out, textvariable=self._outfile, width=64)
        self._btn_outfile = Button(
            self._frm_out,
            image=self.img_load,
            width=45,
            height=26,
            cursor=CLICK_CURSOR,
            command=lambda: self._browse(
                self._outfile,
                "Solution file",
                (("Position", "*.pos"), ("All", "*.*")),
                save=True,
            ),
        )

        self._frm_btn = Frame(c)
        self._btns = {}
        for key, img, text, cmd in (
            ("options", self.img_settings, "Options", self._on_options),
            ("execute", self.img_play, "Execute", self._on_execute),
            ("abort", self.img_stop, "Abort", self._on_abort),
            ("view", self.img_info, "View", self._on_view),
            ("plot", self.img_pending, "Plot", self._on_plot),
        ):
            self._btns[key] = Button(
                self._frm_btn,
                image=img,
                width=45,
                height=35,
                cursor=CLICK_CURSOR,
                command=cmd,
            )
            self._btns[key].text = Label(self._frm_btn, text=text)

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
        for row, frm in enumerate((self._frm_rov, self._frm_base, self._frm_nav), 1):
            frm.grid(column=0, row=row, sticky=EW, padx=3, pady=3)
            frm.grid_columnconfigure(0, weight=1)
        self._frm_out.grid(column=0, row=4, sticky=EW, padx=3, pady=3)
        self._chk_outdir.grid(column=0, row=0, sticky=W)
        self._ent_outdir.grid(column=1, row=0, sticky=EW)
        self._btn_outdir.grid(column=2, row=0, padx=3, pady=1)
        self._ent_outfile.grid(column=0, row=1, columnspan=2, sticky=EW, padx=3)
        self._btn_outfile.grid(column=2, row=1, padx=3, pady=1)
        self._frm_out.grid_columnconfigure(1, weight=1)
        self._frm_btn.grid(column=0, row=5, sticky=E, padx=3, pady=3)
        for col, btn in enumerate(self._btns.values()):
            btn.grid(column=col, row=0, padx=6)
            btn.text.grid(column=col, row=1)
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
        self._rov.trace_add("write", lambda *a: self._set_outfile())
        self._outdir.trace_add("write", lambda *a: self._set_outfile())
        self._outdir_ena.trace_add("write", lambda *a: self._set_outfile())

    def _relative(self) -> bool:
        return PMODE_DGPS <= self.opts[0].mode <= PMODE_FIXED

    def _update_widgets(self):
        busy = self.busy
        self._ent_ts["state"] = NORMAL if self._ts_ena.get() else DISABLED
        self._ent_te["state"] = NORMAL if self._te_ena.get() else DISABLED
        self._ent_tint["state"] = NORMAL if self._tint_ena.get() else DISABLED
        self._ent_tunit["state"] = NORMAL if self._tunit_ena.get() else DISABLED
        self._ent_outdir["state"] = NORMAL if self._outdir_ena.get() else DISABLED
        self._ent_base["state"] = NORMAL if self._relative() else DISABLED
        for key in ("options", "execute"):
            self._btns[key]["state"] = DISABLED if busy else NORMAL
        self._btns["abort"]["state"] = NORMAL if busy else DISABLED

    # events -------------------------------------------------------------
    def _browse(self, var, title, types, save=False):
        init = (
            os.path.dirname(var.get())
            or os.path.dirname(self._rov.get())
            or os.getcwd()
        )
        if save:
            path = filedialog.asksaveasfilename(
                parent=self, title=title, initialdir=init, filetypes=types
            )
        else:
            path = filedialog.askopenfilename(
                parent=self, title=title, initialdir=init, filetypes=types
            )
        if path:
            var.set(os.path.normpath(path))

    def _on_outdir(self):
        path = filedialog.askdirectory(
            parent=self,
            title="Output Directory",
            initialdir=self._outdir.get() or os.getcwd(),
        )
        if path:
            self._outdir.set(os.path.normpath(path))
            self._outdir_ena.set(1)

    def _set_outfile(self):
        """solution file from rover file name (as RTKPOST SetOutFile)"""
        rov = self._rov.get().strip()
        if not rov:
            return
        if self._outdir_ena.get() and self._outdir.get().strip():
            rov = os.path.join(self._outdir.get().strip(), os.path.basename(rov))
        rov = rov.replace("*", "0").replace("?", "0")
        self._outfile.set(os.path.splitext(rov)[0] + ".pos")

    def _on_options(self):
        if self._optdlg is not None and self._optdlg.winfo_exists():
            self._optdlg.lift()
            return
        self._optdlg = ProcOptDialog(
            self, "RTKPOST Options", self.opts, self._on_options_ok
        )

    def _on_options_ok(self, opts):
        self.opts = opts
        self._save_config()
        self._update_widgets()
        self.set_status_label("Options updated", OKCOL)

    def _on_execute(self):
        rov = self._rov.get().strip()
        if not rov:
            self.set_status_label("No rover obs file", ERRCOL)
            return
        infile = [rov]
        if self._relative():
            base = self._base.get().strip()
            if not base:
                self.set_status_label("No base station obs file", ERRCOL)
                return
            if base_pos_missing(self.opts[0]):
                self.set_status_label(
                    "No base position. Enter it in Options > Positions, or set the "
                    "base postype to rinexhead",
                    ERRCOL,
                )
                return
            infile.append(base)
        infile += [v.get().strip() for v in self._nav if v.get().strip()]
        outfile = self._outfile.get().strip()
        if not outfile:
            self.set_status_label("No output file", ERRCOL)
            return
        if os.path.abspath(outfile) in [os.path.abspath(f) for f in infile]:
            self.set_status_label("Output file is same as an input file", ERRCOL)
            return
        ts, te = gtime_t(), gtime_t()
        tint = tunit = 0.0
        try:
            if self._ts_ena.get():
                ts = text2time(self._ts.get())
                if ts is None:
                    raise ValueError("invalid start time")
            if self._te_ena.get():
                te = text2time(self._te.get())
                if te is None:
                    raise ValueError("invalid end time")
            if self._tint_ena.get():
                tint = float(self._tint.get())
            if self._tunit_ena.get():
                tunit = float(self._tunit.get()) * 3600.0
        except ValueError as err:
            self.set_status_label(str(err), ERRCOL)
            return
        popt, sopt, fopt = (o.copy() for o in self.opts)
        sopt.prog = "RTKPOST ver.%s %s" % (VER_RTKLIB, PATCH_LEVEL)
        self._save_config()
        self._abort.clear()
        self._worker = threading.Thread(
            target=self._run,
            args=(ts, te, tint, tunit, popt, sopt, fopt, infile, outfile),
            daemon=True,
        )
        self._worker.start()
        self._update_widgets()
        self.after(100, self._poll)

    def _run(self, ts, te, tint, tunit, popt, sopt, fopt, infile, outfile):
        """worker thread"""

        def cb(msg: str) -> int:
            if msg:
                self._queue.put(("msg", msg))
            return 1 if self._abort.is_set() else 0

        set_showmsg(cb)
        try:
            stat = postpos(
                ts,
                te,
                tint,
                tunit,
                popt,
                sopt,
                fopt,
                infile,
                len(infile),
                outfile,
                "",
                "",
            )
            self._queue.put(("done", stat))
        except Exception as err:  # pylint: disable=broad-exception-caught
            self.logger.exception("processing error")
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
                    continue
                if kind == "done":
                    if val == 0 and not (last or "").startswith("error"):
                        self.set_status_label(f"Done: {self._outfile.get()}", OKCOL)
                    elif val == 1:
                        self.set_status_label("Processing aborted", ERRCOL)
                    else:
                        self.set_status_label(last or "Processing error", ERRCOL)
                else:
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

    def _on_view(self):
        path = self._outfile.get().strip()
        if not os.path.exists(path):
            self.set_status_label(f"No file: {path}", ERRCOL)
            return
        TextViewer(self, path)

    def _on_plot(self):
        path = self._outfile.get().strip()
        try:
            self.app.start_dialog(
                "RTKPLOT", files=[path] if os.path.exists(path) else []
            )
        except (AttributeError, TypeError):
            self.set_status_label("RTKPLOT is not available", ERRCOL)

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
        if os.path.exists(OPTSFILE):
            opts = load_conf(OPTSFILE)
            if opts is not None:
                self.opts = opts
        try:
            with open(CONFIGFILE, encoding="utf-8") as f:
                cfg = json.load(f)
        except (OSError, ValueError):
            return
        for key, var in self._persist_vars():
            if key in cfg:
                var.set(cfg[key])

    def _save_config(self):
        cfg = {key: var.get() for key, var in self._persist_vars()}
        try:
            os.makedirs(CONFIGDIR, exist_ok=True)
            with open(CONFIGFILE, "w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=2)
            save_conf(OPTSFILE, *self.opts, comment="RTKPOST options (PyRTKLIB)")
        except OSError:
            pass

    def _persist_vars(self):
        out = [
            ("ts_ena", self._ts_ena),
            ("te_ena", self._te_ena),
            ("tint_ena", self._tint_ena),
            ("tunit_ena", self._tunit_ena),
            ("ts", self._ts),
            ("te", self._te),
            ("tint", self._tint),
            ("tunit", self._tunit),
            ("rov", self._rov),
            ("base", self._base),
            ("outdir_ena", self._outdir_ena),
            ("outdir", self._outdir),
            ("outfile", self._outfile),
        ]
        out += [(f"nav{i}", v) for i, v in enumerate(self._nav)]
        return out

    # for scripting / tests --------------------------------------------------
    def set_inputs(self, rov, base="", nav=(), outfile=None, conf=None):
        """
        Set the input files.

        :param str rov: rover observation file path
        :param str base: base station observation file path
        :param nav_t nav: navigation file paths
        :param outfile: output file path
        :type outfile: str or None
        :param conf: options file (.conf) path (None: none)
        :type conf: str or None
        """
        self._rov.set(rov)
        self._base.set(base)
        for i in range(NNAV):
            self._nav[i].set(nav[i] if i < len(nav) else "")
        if outfile:
            self._outfile.set(outfile)
        if conf:
            opts = load_conf(conf)
            if opts is not None:
                self.opts = opts
        self._update_widgets()

    def execute(self):
        """Start the processing, as the Execute button."""
        self._on_execute()

    @property
    def busy(self) -> bool:
        """
        Test for running processing.

        :return: True while processing is running
        :rtype: bool
        """
        return self._worker is not None and self._worker.is_alive()


class TextViewer(Toplevel):
    """
    Simple read-only text file viewer (RTKPOST View).

    :param parent: parent window
    :param str path: path
    """

    MAXBYTES = 4 * 1024 * 1024

    def __init__(self, parent, path):
        super().__init__(parent)
        self.title(os.path.basename(path))
        txt = Text(self, width=140, height=40, wrap="none", font=("Courier", 9))
        sby = Scrollbar(self, command=txt.yview)
        sbx = Scrollbar(self, orient="horizontal", command=txt.xview)
        txt.configure(yscrollcommand=sby.set, xscrollcommand=sbx.set)
        txt.grid(column=0, row=0, sticky=NSEW)
        sby.grid(column=1, row=0, sticky="ns")
        sbx.grid(column=0, row=1, sticky=EW)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)
        try:
            with open(path, "rb") as f:
                data = f.read(self.MAXBYTES)
            txt.insert(END, data.decode("latin-1"))
        except OSError as err:
            messagebox.showerror("View", str(err), parent=self)
        txt.configure(state=DISABLED)
