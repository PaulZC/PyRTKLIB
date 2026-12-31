"""
rtkget_dialog.py

RTKGET tool window: GNSS data / product downloader, following RTKLIB's
RTKGET (app/qtapp/rtkget_qt/getmain.cpp) on the ported download backend
(rtklib/download.py, a port of download.c).

Layout: data type / sub type filters and the data list from the URL list
file, a station list, time span (GPST) with interval and sequence number,
FTP login, local directory, options (Skip existing, Unzip), and the
Options / Log / Test / Download buttons. Downloads run in a worker thread;
messages from the backend (showmsg) are shown in the three message lines.
"""

import json
import os
import queue
import subprocess  # nosec B404
import sys
import threading
from tkinter import (
    DISABLED,
    END,
    EW,
    EXTENDED,
    NORMAL,
    NSEW,
    Button,
    Checkbutton,
    Entry,
    Frame,
    IntVar,
    Label,
    LabelFrame,
    Listbox,
    Scrollbar,
    StringVar,
    Text,
    Toplevel,
    W,
    filedialog,
)
from tkinter.ttk import Combobox, Spinbox

from pyrtklib.rtklib import download as DL
from pyrtklib.rtklib import rtkcmn
from pyrtklib.rtklib.rtkcmn import (
    epoch2time,
    reppath,
    timediff,
    timeget,
    traceclose,
    tracelevel,
    traceopen,
    utc2gpst,
)
from pyrtklib.rtklib.rtklib_h import (
    DLOPT_FORCE,
    DLOPT_HOLDERR,
    DLOPT_HOLDLST,
    DLOPT_KEEPCMP,
)
from pyrtklib.ui.globals import (
    CLICK_CURSOR,
    CONFIGDIR,
    DLG_RTKGET,
    ERRCOL,
    INFOCOL,
    OKCOL,
    READONLY,
)
from pyrtklib.ui.toplevel_dialog import ToplevelDialog

CONFIGFILE = os.path.join(CONFIGDIR, "rtkget.json")
URL_FILE = os.path.join(os.path.dirname(DL.__file__), "data", "URL_LIST.txt")
TEST_FILE = os.path.join(CONFIGDIR, "rtkget_test.txt")
TRACE_FILE = "rtkget.trace"
MAX_URL = 2048
MAX_URL_SEL = 64
MAX_STA = 2048
MAX_HIST = 16
INTERVALS = ("-", "15 min", "30 min", "1 H", "3 H", "6 H", "12 H", "24 H", "7 day")
DATEFMTS = ("Year/DOY", "Year/Month/Day", "GPS Week")

KEYWORDS = """%Y -> yyyy    : year (4 digits) (2000-2099)
%y -> yy      : year (2 digits) (00-99)
%m -> mm      : month           (01-12)
%d -> dd      : day of month    (01-31)
%h -> hh      : hours           (00-23)
%H -> a       : hour code       (a-x)
%M -> mm      : minutes         (00-59)
%n -> ddd     : day of year     (001-366)
%W -> wwww    : gps week        (0001-9999)
%D -> d       : day of gps week (0-6)
%N -> nnn     : sequence number
%s -> ssss    : station name    (lower-case)
%S -> SSSS    : station name    (upper-case)
%r -> rrrr    : station name
%{env} -> env : environment variable"""


class _TextViewer(Toplevel):
    """simple read-only text viewer (RTKLIB TextViewer)"""

    def __init__(self, parent, title: str, text: str, savable: bool = False):
        super().__init__(parent)
        self.title(title)
        self._text = text
        txt = Text(self, width=110, height=36, font=("Courier", 9), wrap="none")
        sy = Scrollbar(self, command=txt.yview)
        sx = Scrollbar(self, orient="horizontal", command=txt.xview)
        txt.configure(yscrollcommand=sy.set, xscrollcommand=sx.set)
        txt.insert(END, text)
        txt.config(state=DISABLED)
        txt.grid(column=0, row=0, sticky=NSEW)
        sy.grid(column=1, row=0, sticky="ns")
        sx.grid(column=0, row=1, sticky=EW)
        fb = Frame(self)
        fb.grid(column=0, row=2, columnspan=2, sticky="e", pady=3)
        if savable:
            Button(fb, text="Save...", width=10, command=self._save).grid(
                column=0, row=0, padx=3
            )
        Button(fb, text="Close", width=10, command=self.destroy).grid(
            column=1, row=0, padx=3
        )
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

    def _save(self):
        file = filedialog.asksaveasfilename(parent=self, defaultextension=".txt")
        if file:
            with open(file, "w", encoding="utf-8") as fp:
                fp.write(self._text)


class _OptDialog(Toplevel):
    """RTKGET options (getoptdlg)"""

    def __init__(self, parent, opts: dict, on_ok):
        super().__init__(parent)
        self.title("Options")
        self.resizable(False, False)
        self._on_ok = on_ok
        self._v = {
            "proxy": StringVar(value=opts["proxy"]),
            "urlfile": StringVar(value=opts["urlfile"]),
            "logfile": StringVar(value=opts["logfile"]),
            "logappend": IntVar(value=opts["logappend"]),
            "holderr": IntVar(value=opts["holderr"]),
            "holdlist": IntVar(value=opts["holdlist"]),
            "ncol": StringVar(value=str(opts["ncol"])),
            "datefmt": StringVar(value=DATEFMTS[opts["datefmt"]]),
            "trace": StringVar(value=str(opts["trace"])),
        }
        v = self._v
        r = 0
        Label(self, text="Proxy Address").grid(column=0, row=r, sticky=W, padx=3)
        Entry(self, textvariable=v["proxy"], width=40).grid(
            column=1, row=r, columnspan=2, sticky=EW, padx=3
        )
        r += 1
        Label(self, text="URL List File").grid(column=0, row=r, sticky=W, padx=3)
        Entry(self, textvariable=v["urlfile"], width=40).grid(
            column=1, row=r, sticky=EW, padx=3
        )
        Button(self, text="...", command=lambda: self._browse("urlfile")).grid(
            column=2, row=r
        )
        r += 1
        Label(self, text="Log File").grid(column=0, row=r, sticky=W, padx=3)
        Entry(self, textvariable=v["logfile"], width=40).grid(
            column=1, row=r, sticky=EW, padx=3
        )
        Button(
            self, text="...", command=lambda: self._browse("logfile", save=True)
        ).grid(column=2, row=r)
        r += 1
        Checkbutton(self, text="Append Log", variable=v["logappend"]).grid(
            column=1, row=r, sticky=W
        )
        r += 1
        Checkbutton(self, text="Keep Error Files (.err)", variable=v["holderr"]).grid(
            column=1, row=r, sticky=W
        )
        r += 1
        Checkbutton(
            self, text="Keep Remote File Listing (.listing)", variable=v["holdlist"]
        ).grid(column=1, row=r, sticky=W)
        r += 1
        Label(self, text="Test Columns").grid(column=0, row=r, sticky=W, padx=3)
        Spinbox(self, from_=1, to=200, textvariable=v["ncol"], width=6).grid(
            column=1, row=r, sticky=W, padx=3
        )
        r += 1
        Label(self, text="Test Date Format").grid(column=0, row=r, sticky=W, padx=3)
        Combobox(
            self, values=DATEFMTS, textvariable=v["datefmt"], state=READONLY, width=16
        ).grid(column=1, row=r, sticky=W, padx=3)
        r += 1
        Label(self, text="Debug Trace").grid(column=0, row=r, sticky=W, padx=3)
        Combobox(
            self,
            values=[str(i) for i in range(6)],
            textvariable=v["trace"],
            state=READONLY,
            width=6,
        ).grid(column=1, row=r, sticky=W, padx=3)
        r += 1
        fb = Frame(self)
        fb.grid(column=0, row=r, columnspan=3, sticky="e", pady=4)
        Button(fb, text="OK", width=10, command=self._ok).grid(column=0, row=0, padx=3)
        Button(fb, text="Cancel", width=10, command=self.destroy).grid(
            column=1, row=0, padx=3
        )
        self.grab_set()

    def _browse(self, key, save=False):
        f = (filedialog.asksaveasfilename if save else filedialog.askopenfilename)(
            parent=self
        )
        if f:
            self._v[key].set(f)

    def _ok(self):
        v = self._v
        try:
            ncol = int(v["ncol"].get())
        except ValueError:
            ncol = 1
        self._on_ok(
            {
                "proxy": v["proxy"].get(),
                "urlfile": v["urlfile"].get(),
                "logfile": v["logfile"].get(),
                "logappend": v["logappend"].get(),
                "holderr": v["holderr"].get(),
                "holdlist": v["holdlist"].get(),
                "ncol": ncol,
                "datefmt": DATEFMTS.index(v["datefmt"].get()),
                "trace": int(v["trace"].get()),
            }
        )
        self.destroy()


class RTKGETDialog(ToplevelDialog):
    """
    RTKGET window.

    :param App app: launcher application
    :param args: positional arguments
    :param kwargs: keyword arguments
    """

    def __init__(self, app, *args, **kwargs):
        kwargs.pop("files", None)
        super().__init__(app, DLG_RTKGET, *args, resizable=True, **kwargs)
        self._types, self._urls, self._locals = [], [], []
        self._opts = {
            "proxy": "",
            "urlfile": "",
            "logfile": "",
            "logappend": 0,
            "holderr": 0,
            "holdlist": 0,
            "ncol": 35,
            "datefmt": 0,
            "trace": 0,
        }
        self._tstart = StringVar(value="2025/01/01 00:00")
        self._tend = StringVar(value="2025/01/01 00:00")
        self._tint = StringVar(value="24 H")
        self._number = StringVar(value="0")
        self._login = StringVar(value="anonymous")
        self._passwd = StringVar(value="user@")
        self._hidepw = IntVar(value=0)
        self._unzip = IntVar(value=1)
        self._skip = IntVar(value=1)
        self._localena = IntVar(value=0)
        self._localdir = StringVar()
        self._dtype = StringVar(value="ALL")
        self._stype = StringVar(value="")
        self._msg = [StringVar(), StringVar(), StringVar()]
        self._q = queue.Queue()
        self._thread = None
        self._test = False
        self._result = None
        self._abort = False
        self._busy = 0
        self._body()
        self._load_config()
        self._load_url_list(self._opts["urlfile"])
        self._update_data_list()
        self._update_enable()
        if self._opts["trace"] > 0:
            traceopen(TRACE_FILE)
            tracelevel(self._opts["trace"])
        self._finalise()
        self.set_status_label(
            "Select data types, stations and time span, then Download", INFOCOL
        )

    # layout --------------------------------------------------------------
    def _body(self):
        c = self.container
        # time span
        ft = LabelFrame(c, text="Time Span (GPST)")
        ft.grid(column=0, row=0, columnspan=2, sticky=EW, padx=3, pady=3)
        Label(ft, text="Start").grid(column=0, row=0, sticky=W, padx=3)
        Entry(ft, textvariable=self._tstart, width=18).grid(column=1, row=0, padx=3)
        self._lbl_end = Label(ft, text="End")
        self._lbl_end.grid(column=2, row=0, sticky=W, padx=3)
        self._ent_end = Entry(ft, textvariable=self._tend, width=18)
        self._ent_end.grid(column=3, row=0, padx=3)
        Label(ft, text="Interval").grid(column=4, row=0, sticky=W, padx=3)
        cb = Combobox(
            ft, values=INTERVALS, textvariable=self._tint, state=READONLY, width=8
        )
        cb.grid(column=5, row=0, padx=3)
        cb.bind("<<ComboboxSelected>>", lambda e: self._update_enable())
        Label(ft, text="No.").grid(column=6, row=0, sticky=W, padx=3)
        Entry(ft, textvariable=self._number, width=8).grid(column=7, row=0, padx=3)
        Label(ft, text="(yyyy/mm/dd hh:mm; No.: e.g. 2 or 1-5)", fg=INFOCOL).grid(
            column=8, row=0, sticky=W, padx=3
        )
        self._time_panel = ft

        # data types
        fd = LabelFrame(c, text="Data Type")
        fd.grid(column=0, row=1, sticky=NSEW, padx=3, pady=3)
        self._cb_dtype = Combobox(
            fd, textvariable=self._dtype, state=READONLY, width=12
        )
        self._cb_dtype.grid(column=0, row=0, sticky=W, padx=3, pady=2)
        self._cb_stype = Combobox(
            fd, textvariable=self._stype, state=READONLY, width=12
        )
        self._cb_stype.grid(column=1, row=0, sticky=W, padx=3, pady=2)
        for w in (self._cb_dtype, self._cb_stype):
            w.bind("<<ComboboxSelected>>", lambda e: self._update_data_list())
        self._lst_data = Listbox(
            fd, selectmode=EXTENDED, height=16, width=34, exportselection=False
        )
        sy = Scrollbar(fd, command=self._lst_data.yview)
        self._lst_data.configure(yscrollcommand=sy.set)
        self._lst_data.grid(column=0, row=1, columnspan=2, sticky=NSEW, padx=3)
        sy.grid(column=2, row=1, sticky="ns")
        self._lst_data.bind("<<ListboxSelect>>", lambda e: self._on_data_select())
        fd.grid_rowconfigure(1, weight=1)
        fd.grid_columnconfigure(1, weight=1)

        # stations
        fs = LabelFrame(c, text="Stations")
        fs.grid(column=1, row=1, sticky=NSEW, padx=3, pady=3)
        self._lbl_sta = Label(fs, text="Stations (0)")
        self._lbl_sta.grid(column=0, row=0, sticky=W, padx=3)
        self._btn_all = Button(fs, text="All", width=6, command=self._on_all)
        self._btn_all.grid(column=1, row=0, padx=2)
        Button(fs, text="Edit...", width=6, command=self._on_edit_stations).grid(
            column=2, row=0, padx=2
        )
        Button(fs, text="Load...", width=6, command=self._on_load_stations).grid(
            column=3, row=0, padx=2
        )
        self._lst_sta = Listbox(
            fs, selectmode=EXTENDED, height=16, width=24, exportselection=False
        )
        sy2 = Scrollbar(fs, command=self._lst_sta.yview)
        self._lst_sta.configure(yscrollcommand=sy2.set)
        self._lst_sta.grid(column=0, row=1, columnspan=4, sticky=NSEW, padx=3)
        sy2.grid(column=4, row=1, sticky="ns")
        self._lst_sta.bind("<<ListboxSelect>>", lambda e: self._update_station_label())
        fs.grid_rowconfigure(1, weight=1)
        fs.grid_columnconfigure(0, weight=1)
        self._sta_panel = fs

        # login / directory / options
        fl = LabelFrame(c, text="FTP Login / Local Directory")
        fl.grid(column=0, row=2, columnspan=2, sticky=EW, padx=3, pady=3)
        Label(fl, text="User").grid(column=0, row=0, sticky=W, padx=3)
        Entry(fl, textvariable=self._login, width=16).grid(
            column=1, row=0, padx=3, sticky=W
        )
        Label(fl, text="Password").grid(column=2, row=0, sticky=W, padx=3)
        self._ent_pw = Entry(fl, textvariable=self._passwd, width=16)
        self._ent_pw.grid(column=3, row=0, padx=3, sticky=W)
        Checkbutton(
            fl, text="Hide", variable=self._hidepw, command=self._update_enable
        ).grid(column=4, row=0, sticky=W)
        Checkbutton(fl, text="Skip Existing Files", variable=self._skip).grid(
            column=5, row=0, sticky=W, padx=6
        )
        Checkbutton(fl, text="Unzip/Uncompact Files", variable=self._unzip).grid(
            column=6, row=0, sticky=W
        )
        Checkbutton(
            fl,
            text="Local Directory",
            variable=self._localena,
            command=self._on_local_toggle,
        ).grid(column=0, row=1, columnspan=2, sticky=W)
        self._cb_dir = Combobox(fl, textvariable=self._localdir, width=60)
        self._cb_dir.grid(column=2, row=1, columnspan=4, sticky=EW, padx=3, pady=2)
        self._cb_dir.bind("<KeyRelease>", lambda e: self._update_message())
        self._btn_dir = Button(
            fl, image=self.img_load, command=self._on_dir, cursor=CLICK_CURSOR
        )
        self._btn_dir.grid(column=6, row=1, sticky=W, padx=3)
        fl.grid_columnconfigure(5, weight=1)

        # messages
        fm = Frame(c, borderwidth=1, relief="sunken")
        fm.grid(column=0, row=3, columnspan=2, sticky=EW, padx=3, pady=3)
        self._lbl_msg = []
        for i in range(3):
            lbl = Label(fm, textvariable=self._msg[i], anchor=W, font=("Courier", 9))
            lbl.grid(column=0, row=i, sticky=EW, padx=3)
            self._lbl_msg.append(lbl)
        fm.grid_columnconfigure(0, weight=1)

        # buttons
        fb = Frame(c)
        fb.grid(column=0, row=4, columnspan=2, sticky=EW, padx=3, pady=3)
        self._btns = {}
        for i, (name, cmd) in enumerate(
            (
                ("Keywords...", self._on_keywords),
                ("Files...", self._on_files),
                ("Log...", self._on_log),
                ("Options...", self._on_options),
                ("Test...", self._on_test),
                ("Download", self._on_download),
            )
        ):
            b = Button(fb, text=name, width=11, cursor=CLICK_CURSOR, command=cmd)
            b.grid(column=i, row=0, padx=3)
            self._btns[name] = b
        self._btns["Download"].configure(image=self.img_play, compound="left", width=90)
        self._lbl_busy = Label(fb, text="", fg=OKCOL, width=4)
        self._lbl_busy.grid(column=7, row=0, padx=3)
        c.grid_columnconfigure(0, weight=1)
        c.grid_columnconfigure(1, weight=1)
        c.grid_rowconfigure(1, weight=1)

    # URL list / data list ------------------------------------------------
    def _url_file(self):
        return self._opts["urlfile"] or URL_FILE

    def _load_url_list(self, file: str):
        urls = []
        n = DL.dl_readurls(file or URL_FILE, ["*"], 1, urls, MAX_URL)
        self._types = [u.type for u in urls[:n]]
        self._urls = [u.path for u in urls[:n]]
        self._locals = [u.dir for u in urls[:n]]
        dtypes, stypes = ["ALL"], [""]
        for t in self._types:
            p = t.find("_")
            if p < 0:
                continue
            if t[:p] not in dtypes:
                dtypes.append(t[:p])
            sub = t[p + 1 :].split("_")[0]
            if sub not in stypes:
                stypes.append(sub)
        self._cb_dtype["values"] = dtypes
        self._cb_stype["values"] = stypes
        if self._dtype.get() not in dtypes:
            self._dtype.set("ALL")
        if self._stype.get() not in stypes:
            self._stype.set("")

    def _update_data_list(self):
        self._lst_data.delete(0, END)
        for t in self._types:
            tok = t.split("_")
            typ = tok[0]
            sub = tok[1] if len(tok) > 1 else ""
            if self._dtype.get() != "ALL" and self._dtype.get() != typ:
                continue
            if self._stype.get() and self._stype.get() != sub:
                continue
            self._lst_data.insert(END, t)
        self._msg[0].set("")
        self._msg[1].set("")

    def _selected_types(self):
        return [self._lst_data.get(i) for i in self._lst_data.curselection()][
            :MAX_URL_SEL
        ]

    def _on_data_select(self):
        self._update_message()
        self._msg[2].set("")

    def _update_message(self):
        n = 0
        for t in self._selected_types():
            if t in self._types:
                j = self._types.index(t)
                self._msg[0].set(self._urls[j])
                self._msg[1].set(
                    self._localdir.get() if self._localena.get() else self._locals[j]
                )
                n += 1
        if n >= 2:
            self._msg[0].set(self._msg[0].get() + " ...")
            if not self._localena.get():
                self._msg[1].set(self._msg[1].get() + " ...")

    # stations ------------------------------------------------------------
    def _update_station_label(self):
        self._lbl_sta.config(text="Stations (%d)" % len(self._lst_sta.curselection()))

    def _on_all(self):
        if self._btn_all["text"] == "All":
            self._lst_sta.selection_set(0, END)
            self._btn_all.config(text="Clear")
        else:
            self._lst_sta.selection_clear(0, END)
            self._btn_all.config(text="All")
        self._update_station_label()

    def _set_stations(self, stas):
        self._lst_sta.delete(0, END)
        for s in stas:
            self._lst_sta.insert(END, s)
        self._btn_all.config(text="All")
        self._update_station_label()

    def _on_load_stations(self):
        file = filedialog.askopenfilename(parent=self, title="Station List File")
        if not file:
            return
        stas = []
        DL.dl_readstas(file, stas, MAX_STA)
        self._set_stations(stas)

    def _on_edit_stations(self):
        top = Toplevel(self)
        top.title("Station List")
        txt = Text(top, width=40, height=20)
        txt.insert(END, "\n".join(self._lst_sta.get(0, END)))
        txt.grid(column=0, row=0, sticky=NSEW)

        def ok():
            stas = []
            for line in txt.get("1.0", END).splitlines():
                line = line.split("#")[0]
                stas.extend(s for s in line.replace(",", " ").split() if s)
            self._set_stations(stas)
            top.destroy()

        fb = Frame(top)
        fb.grid(column=0, row=1, sticky="e", pady=3)
        Button(fb, text="OK", width=10, command=ok).grid(column=0, row=0, padx=3)
        Button(fb, text="Cancel", width=10, command=top.destroy).grid(
            column=1, row=0, padx=3
        )
        top.grid_columnconfigure(0, weight=1)
        top.grid_rowconfigure(0, weight=1)

    def _selected_stations(self):
        out = []
        for i in self._lst_sta.curselection()[:MAX_STA]:
            s = self._lst_sta.get(i)
            if " " in s:
                s = s[: s.find(" ")]
            out.append(s[:15])
        return out

    # time ----------------------------------------------------------------
    @staticmethod
    def _parse_time(s: str):
        s = s.replace("-", "/").replace(":", " ").replace("/", " ").split()
        v = [float(x) for x in s[:5]] + [0.0] * (6 - min(5, len(s)))
        if len(v) < 6 or v[0] < 1900:
            raise ValueError
        v[5] = 0.0
        return epoch2time(v[:6])

    def _get_time(self):
        ts = self._parse_time(self._tstart.get())
        te = self._parse_time(self._tend.get())
        ti = 86400.0
        s = self._tint.get()
        if s == "-":
            te = ts
        tok = s.split()
        if tok and tok[0] != "-":
            val = float(tok[0])
            unit = tok[1] if len(tok) > 1 else "H"
            ti = val * (86400.0 if unit == "day" else 60.0 if unit == "min" else 3600.0)
        return ts, te, ti

    # enable --------------------------------------------------------------
    def _update_enable(self):
        st = NORMAL if self._localena.get() else DISABLED
        self._cb_dir.config(state=st)
        self._btn_dir.config(state=st)
        self._ent_pw.config(show="*" if self._hidepw.get() else "")
        st = NORMAL if self._tint.get() != "-" else DISABLED
        self._lbl_end.config(state=st)
        self._ent_end.config(state=st)

    def _panel_enable(self, ena: bool):
        st = NORMAL if ena else DISABLED
        for w in (self._lst_data, self._lst_sta, self._btn_all):
            w.config(state=st)
        for name in ("Files...", "Log...", "Options...", "Keywords..."):
            self._btns[name].config(state=st)

    def _on_local_toggle(self):
        self._update_message()
        self._update_enable()

    def _on_dir(self):
        d = filedialog.askdirectory(
            parent=self, initialdir=self._localdir.get() or None
        )
        if d:
            d = os.path.normpath(d)
            self._localdir.set(d)
            self._add_history(d)
            self._update_message()

    def _add_history(self, d):
        if not d:
            return
        hist = [h for h in self._cb_dir["values"] if h != d]
        self._cb_dir["values"] = ([d] + hist)[:MAX_HIST]

    # buttons -------------------------------------------------------------
    def _on_keywords(self):
        _TextViewer(self, "Keywords in URL / Directory", KEYWORDS)

    def _on_files(self):
        s = self._localdir.get() if self._localena.get() else self._msg[1].get()
        path = "."
        try:
            ts, _, _ = self._get_time()
            if s:
                path = reppath(s.replace(" ...", ""), ts, "", "")[1]
        except ValueError:
            pass
        if not os.path.isdir(path):
            self.set_status_label("Directory not found: %s" % path, ERRCOL)
            return
        if sys.platform.startswith("win"):
            os.startfile(path)  # pylint: disable=no-member # nosec B606
        else:
            subprocess.Popen(  # pylint: disable=consider-using-with # nosec B603
                ["open" if sys.platform == "darwin" else "xdg-open", path]
            )

    def _on_log(self):
        f = self._opts["logfile"]
        if not f:
            self.set_status_label("No log file set (Options...)", ERRCOL)
            return
        try:
            with open(
                reppath(f, utc2gpst(timeget()), "", "")[1], encoding="latin-1"
            ) as fp:
                text = fp.read()
        except OSError:
            text = ""
        _TextViewer(self, f, text)

    def _on_options(self):
        old = self._opts["urlfile"]

        def ok(opts):
            self._opts.update(opts)
            if self._opts["urlfile"] != old:
                self._load_url_list(self._opts["urlfile"])
                self._update_data_list()

        _OptDialog(self, self._opts, ok)

    def _showmsg(self, msg: str) -> int:
        """showmsg callback (worker thread): queue messages for the GUI"""
        k = msg.find("STAT=")
        if k >= 0:
            self._q.put((3, msg[k + 5 :]))
        else:
            k = msg.find("->")
            if k >= 0:
                self._q.put((0, msg[:k]))
                self._q.put((1, msg[k + 2 :]))
        return 1 if self._abort else 0

    def _refuse(self, msg: str):
        """show why a download or test cannot start"""
        self._msg[2].set(msg)
        self.set_status_label(msg, ERRCOL)

    def _prepare(self, test: bool):
        try:
            ts, te, ti = self._get_time()
        except (ValueError, IndexError):
            return self._refuse("Invalid time (yyyy/mm/dd hh:mm)")
        if timediff(ts, te) > 0.0:
            return self._refuse("End time is before Start time")
        urls = []
        types = self._selected_types()
        if not types:
            return self._refuse("No data type selected in the Data Type list")
        nurl = DL.dl_readurls(self._url_file(), types, len(types), urls, MAX_URL_SEL)
        if nurl <= 0:
            return self._refuse("No local data" if test else "No download data")
        stas = self._selected_stations()
        d = self._localdir.get() if self._localena.get() else ""
        return ts, te, ti, urls, nurl, stas, d

    def _on_test(self):
        if self._thread is not None:
            self._abort = True
            self._btns["Test..."].config(state=DISABLED)
            return
        p = self._prepare(True)
        if p is None:
            return
        ts, te, ti, urls, nurl, stas, d = p
        ncol, datefmt = self._opts["ncol"], self._opts["datefmt"]

        def work():
            os.makedirs(CONFIGDIR, exist_ok=True)
            with open(TEST_FILE, "w", encoding="utf-8") as fp:
                DL.dl_test(
                    ts, te, ti, urls, nurl, stas, len(stas), d, ncol, datefmt, fp
                )

        self._start(work, True)

    def _on_download(self):
        if self._thread is not None:
            self._abort = True
            self._btns["Download"].config(state=DISABLED)
            return
        tok = self._number.get().split("-")
        try:
            if len(tok) == 2:
                seqnos, seqnoe = int(tok[0] or 0), int(tok[1] or 0)
            elif len(tok) == 1:
                seqnos = seqnoe = int(tok[0] or 0)
            else:
                return
        except ValueError:
            seqnos = seqnoe = 0
        p = self._prepare(False)
        if p is None:
            return
        ts, te, ti, urls, nurl, stas, d = p
        opts = 0
        if not self._skip.get():
            opts |= DLOPT_FORCE
        if not self._unzip.get():
            opts |= DLOPT_KEEPCMP
        if self._opts["holderr"]:
            opts |= DLOPT_HOLDERR
        if self._opts["holdlist"]:
            opts |= DLOPT_HOLDLST
        usr, pwd, proxy = self._login.get(), self._passwd.get(), self._opts["proxy"]
        logfile, append = self._opts["logfile"], self._opts["logappend"]

        def work():
            fp = None
            if logfile:
                try:
                    fp = open(  # pylint: disable=consider-using-with
                        reppath(logfile, utc2gpst(timeget()), "", "")[1],
                        "a" if append else "w",
                        encoding="utf-8",
                    )
                except OSError:
                    fp = None
            try:
                _, msg = DL.dl_exec(
                    ts,
                    te,
                    ti,
                    seqnos,
                    seqnoe,
                    urls,
                    nurl,
                    stas,
                    len(stas),
                    d,
                    usr,
                    pwd,
                    proxy,
                    opts,
                    fp,
                )
            finally:
                if fp:
                    fp.close()
            return msg

        self._start(work, False)

    def _start(self, work, test: bool):
        self._abort = False
        self._test = test
        self._result = None
        self._panel_enable(False)
        name = "Test..." if test else "Download"
        other = "Download" if test else "Test..."
        self._btns[name].config(text="Abort")
        self._btns[other].config(state=DISABLED)
        self._msg[2].set("")
        rtkcmn.set_showmsg(self._showmsg)

        def run():
            try:
                self._result = work()
            except Exception as err:  # pylint: disable=broad-exception-caught
                self._result = "error: %s" % err

        self._thread = threading.Thread(target=run, daemon=True)
        self._thread.start()
        self.set_status_label("Test running..." if test else "Downloading...", INFOCOL)
        self.after(200, self._poll)

    def _poll(self):
        try:
            while True:
                i, m = self._q.get_nowait()
                self._msg[min(i, 2)].set(m[-110:])
        except queue.Empty:
            pass
        if self._thread is not None and self._thread.is_alive():
            self._busy += 1
            self._lbl_busy.config(text="|/-\\"[self._busy % 4])
            self.after(200, self._poll)
            return
        self._finished()

    def _finished(self):
        rtkcmn.set_showmsg(None)
        self._thread = None
        self._lbl_busy.config(text="")
        self._panel_enable(True)
        self._btns["Download"].config(text="Download", state=NORMAL)
        self._btns["Test..."].config(text="Test...", state=NORMAL)
        if self._localena.get():
            self._add_history(self._localdir.get())
        if self._test:
            self._msg[2].set("")
            try:
                with open(TEST_FILE, encoding="utf-8") as fp:
                    text = fp.read()
                os.remove(TEST_FILE)
            except OSError:
                text = ""
            _TextViewer(self, "Local File Test", text, savable=True)
            self.set_status_label("Local file test finished", OKCOL)
        else:
            msg = self._result or ""
            self._msg[2].set(msg)
            self.set_status_label(
                "Download finished" if not msg.startswith("error") else msg,
                ERRCOL if msg.startswith("error") else OKCOL,
            )
        self._update_message()
        self._update_enable()

    # settings ------------------------------------------------------------
    def _load_config(self):
        try:
            with open(CONFIGFILE, encoding="utf-8") as fp:
                cfg = json.load(fp)
        except (OSError, ValueError):
            return
        if "passwd" in cfg:  # saved by version 0.3.0 and earlier
            del cfg["passwd"]
            self._write_config(cfg)
        for key, var in (
            ("startd", self._tstart),
            ("endd", self._tend),
            ("timeint", self._tint),
            ("number", self._number),
            ("login", self._login),
            ("localdir", self._localdir),
            ("datatype", self._dtype),
        ):
            if key in cfg:
                var.set(cfg[key])
        for key, var in (
            ("unzip", self._unzip),
            ("skipexist", self._skip),
            ("hidepasswd", self._hidepw),
            ("localdirena", self._localena),
        ):
            if key in cfg:
                var.set(int(cfg[key]))
        if self._login.get() != "anonymous":
            self._passwd.set("")  # not saved, has to be entered again
        self._opts.update(
            {k: v for k, v in cfg.get("opts", {}).items() if k in self._opts}
        )
        self._cb_dir["values"] = cfg.get("dirhist", [])[:MAX_HIST]
        self._set_stations(cfg.get("stations", []))

    def _save_config(self):
        # the password is left out on purpose: the file is plain text
        cfg = {
            "startd": self._tstart.get(),
            "endd": self._tend.get(),
            "timeint": self._tint.get(),
            "number": self._number.get(),
            "login": self._login.get(),
            "unzip": self._unzip.get(),
            "skipexist": self._skip.get(),
            "hidepasswd": self._hidepw.get(),
            "localdirena": self._localena.get(),
            "localdir": self._localdir.get(),
            "datatype": self._dtype.get(),
            "stations": list(self._lst_sta.get(0, END)),
            "dirhist": list(self._cb_dir["values"]),
            "opts": self._opts,
        }
        self._write_config(cfg)

    @staticmethod
    def _write_config(cfg: dict):
        try:
            os.makedirs(CONFIGDIR, exist_ok=True)
            with open(CONFIGFILE, "w", encoding="utf-8") as fp:
                json.dump(cfg, fp, indent=1)
        except OSError:
            pass

    # scripting helpers -----------------------------------------------------
    def select(self, types=(), stations=()):
        """
        Select data types and stations by name (for scripts and tests).

        :param list types: types
        :param list stations: station names
        """
        self._dtype.set("ALL")
        self._stype.set("")
        self._update_data_list()
        for i, t in enumerate(self._lst_data.get(0, END)):
            if t in types:
                self._lst_data.selection_set(i)
        for i, s in enumerate(self._lst_sta.get(0, END)):
            if s in stations:
                self._lst_sta.selection_set(i)
        self._update_station_label()
        self._update_message()

    def on_exit(self, *args, **kwargs):
        """
        Handle the exit button and the closing of the window.

        :param args: event arguments (unused)
        :param kwargs: event keyword arguments (unused)
        """
        if self._thread is not None:
            self._abort = True
        rtkcmn.set_showmsg(None)
        traceclose()
        self._save_config()
        super().on_exit(*args, **kwargs)
