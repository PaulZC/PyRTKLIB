"""
strsvr_dialog.py

STRSVR tool window: relay one input stream to up to four output streams
with the ported stream server (streamsvr.py, the same engine as str2str).
Layout follows RTKLIB's STRSVR: input and output stream rows, optional
RTCM 3 conversion per output, Options, Start / Stop, byte and rate
counters, and a monitor of the incoming data.
"""

import json
import os
from tkinter import (
    DISABLED,
    END,
    EW,
    NORMAL,
    NSEW,
    Button,
    Checkbutton,
    Entry,
    Frame,
    IntVar,
    Label,
    LabelFrame,
    StringVar,
    Text,
    W,
)

from pyrtklib.rtklib import streamsvr as SS
from pyrtklib.rtklib.rtkcmn import time2str, timeget, utc2gpst
from pyrtklib.rtklib.rtklib_h import STR_NONE, STRFMT_RTCM3
from pyrtklib.rtklib.stream import strsetdir, strsetproxy
from pyrtklib.ui.globals import (
    CLICK_CURSOR,
    CONFIGDIR,
    DLG_STRSVR,
    ERRCOL,
    INFOCOL,
    OKCOL,
)
from pyrtklib.ui.stream_widgets import IN_FORMATS, IN_TYPES, OUT_TYPES, StreamRow
from pyrtklib.ui.toplevel_dialog import ToplevelDialog

CONFIGFILE = os.path.join(CONFIGDIR, "strsvr.json")
NOUT = 4
OPTNAMES = (
    ("Inactive timeout (ms)", 10000),
    ("Reconnect interval (ms)", 10000),
    ("Rate averaging (ms)", 1000),
    ("Buffer size (bytes)", 32768),
    ("Server cycle (ms)", 10),
    ("NMEA cycle (ms)", 0),
    ("File swap margin (s)", 30),
    ("Relay back (stream no.)", 0),
)


class STRSVRDialog(ToplevelDialog):
    """
    STRSVR window.

    :param App app: launcher application
    :param args: positional arguments
    :param kwargs: keyword arguments
    """

    def __init__(self, app, *args, **kwargs):
        kwargs.pop("files", None)
        super().__init__(app, DLG_STRSVR, *args, **kwargs)
        self._svr = SS.strsvr_t()
        self._hint = StringVar()
        self._conv = [IntVar() for _ in range(NOUT)]
        self._msgs = [StringVar(value="1004,1012,1019,1020,1006") for _ in range(NOUT)]
        self._opts = [StringVar(value=str(v)) for _, v in OPTNAMES]
        self._staid = StringVar(value="0")
        self._proxy = StringVar()
        self._localdir = StringVar()
        self._mon = IntVar()
        self._counters = []
        self._body()
        self._load_config()
        self._finalise()
        self.set_status_label("Set the streams and press Start", INFOCOL)

    def _body(self):
        c = self.container
        frm = LabelFrame(c, text="Streams")
        frm.grid(column=0, row=0, sticky=EW, padx=3, pady=3)
        Label(frm, text="Stream").grid(column=0, row=0, sticky=W)
        Label(frm, text="Type").grid(column=1, row=0)
        Label(frm, text="Path").grid(column=2, row=0)
        Label(frm, text="Format / Conversion").grid(column=4, row=0, columnspan=3)
        Label(frm, text="Bytes / bps").grid(column=7, row=0)
        self._in = StreamRow(frm, 1, "(0) Input", IN_TYPES, IN_FORMATS, hint=self._hint)
        self._in.set_fmt(STRFMT_RTCM3)
        self._out = []
        for i in range(NOUT):
            r = StreamRow(
                frm, i + 2, "(%d) Output" % (i + 1), OUT_TYPES, hint=self._hint
            )
            Checkbutton(frm, text="RTCM3", variable=self._conv[i]).grid(
                column=4, row=i + 2, sticky=W
            )
            Entry(frm, textvariable=self._msgs[i], width=22).grid(
                column=6, row=i + 2, padx=2
            )
            self._out.append(r)
        for i in range(NOUT + 1):
            lbl = Label(frm, text="0 / 0", width=20, anchor="e")
            lbl.grid(column=7, row=i + 1, padx=3)
            self._counters.append(lbl)
        Label(frm, textvariable=self._hint, fg=INFOCOL, anchor=W).grid(
            column=2, row=NOUT + 2, columnspan=5, sticky=W, padx=2
        )
        frm.grid_columnconfigure(2, weight=1)

        fo = LabelFrame(c, text="Options")
        fo.grid(column=0, row=1, sticky=EW, padx=3, pady=3)
        for i, (name, _) in enumerate(OPTNAMES):
            Label(fo, text=name, anchor=W).grid(
                column=(i % 4) * 2, row=i // 4, sticky=W, padx=3
            )
            Entry(fo, textvariable=self._opts[i], width=8).grid(
                column=(i % 4) * 2 + 1, row=i // 4, padx=3
            )
        Label(fo, text="Station ID (conv)").grid(column=0, row=2, sticky=W, padx=3)
        Entry(fo, textvariable=self._staid, width=8).grid(column=1, row=2, padx=3)
        Label(fo, text="HTTP/NTRIP proxy").grid(column=2, row=2, sticky=W, padx=3)
        Entry(fo, textvariable=self._proxy, width=16).grid(column=3, row=2, padx=3)
        Label(fo, text="FTP/HTTP local dir").grid(column=4, row=2, sticky=W, padx=3)
        Entry(fo, textvariable=self._localdir, width=16).grid(column=5, row=2, padx=3)

        fb = Frame(c)
        fb.grid(column=0, row=2, sticky=EW, padx=3, pady=3)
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
        self._btn_start.grid(column=0, row=0, padx=3)
        self._btn_stop.grid(column=1, row=0, padx=3)
        Checkbutton(fb, text="Monitor input", variable=self._mon).grid(
            column=2, row=0, padx=10
        )
        self._lbl_time = Label(fb, text="", anchor="e")
        self._lbl_time.grid(column=3, row=0, sticky="e", padx=3)
        fb.grid_columnconfigure(3, weight=1)

        self._txt = Text(c, height=8, width=100, font=("Courier", 9))
        self._txt.grid(column=0, row=3, sticky=NSEW, padx=3, pady=3)
        c.grid_columnconfigure(0, weight=1)
        c.grid_rowconfigure(3, weight=1)

    # actions -------------------------------------------------------------
    def _int(self, i):
        try:
            return int(float(self._opts[i].get()))
        except ValueError:
            return OPTNAMES[i][1]

    def _on_start(self):
        if self._svr.state:
            return
        rows = [self._in] + self._out
        types = [r.get_type() for r in rows]
        paths = [r.path.get() for r in rows]
        if types[0] == STR_NONE:
            self.set_status_label("Select an input stream", ERRCOL)
            return
        conv = [None] * NOUT
        for i in range(NOUT):
            if not self._conv[i].get() or types[i + 1] == STR_NONE:
                continue
            try:
                staid = int(self._staid.get() or 0)
            except ValueError:
                staid = 0
            conv[i] = SS.strconvnew(
                self._in.get_fmt(),
                STRFMT_RTCM3,
                self._msgs[i].get(),
                staid,
                1 if staid else 0,
                "",
            )
            if conv[i] is None:
                self.set_status_label(
                    "Output %d: invalid conversion messages" % (i + 1), ERRCOL
                )
                return
        opts = [self._int(i) for i in range(len(OPTNAMES))]
        SS.strsvrinit(self._svr, NOUT)
        strsetdir(self._localdir.get())
        strsetproxy(self._proxy.get())
        logs = [""] * (NOUT + 1)
        cmds = [""] * (NOUT + 1)
        if not SS.strsvrstart(
            self._svr, opts, types, paths, logs, conv, cmds, cmds, [0.0] * 3
        ):
            _, _, _, _, msg = SS.strsvrstat(self._svr)
            self.set_status_label("Stream server start error %s" % msg, ERRCOL)
            return
        self._save_config()
        self._set_running(True)
        self.set_status_label("Stream server started", OKCOL)
        self.after(500, self._poll)

    def _on_stop(self):
        if not self._svr.state:
            return
        SS.strsvrstop(self._svr, None)
        self._set_running(False)
        self.set_status_label("Stream server stopped", INFOCOL)

    def _set_running(self, on):
        self._btn_start.configure(state=DISABLED if on else NORMAL)
        self._btn_stop.configure(state=NORMAL if on else DISABLED)
        for r in [self._in] + self._out:
            r.enable(not on)

    def _poll(self):
        if not self._svr.state:
            for r in [self._in] + self._out:
                r.set_state(0)
            return
        try:
            stat, _, byte, bps, msg = SS.strsvrstat(self._svr)
            rows = [self._in] + self._out
            for i, r in enumerate(rows):
                if i < len(stat):
                    r.set_state(stat[i])
                    self._counters[i].configure(text="%d / %d" % (byte[i], bps[i]))
            self._lbl_time.configure(text=time2str(utc2gpst(timeget()), 0) + " GPST")
            if msg:
                self.set_status_label(msg, INFOCOL)
            if self._mon.get():
                data = SS.strsvrpeek(self._svr, 4096)
                if data:
                    self._show(data)
        except Exception as err:  # pylint: disable=broad-except
            self.set_status_label(str(err), ERRCOL)
        self.after(500, self._poll)

    def _show(self, data):
        lines = []
        for k in range(0, min(len(data), 512), 16):
            chunk = data[k : k + 16]
            lines.append(
                "%-48s %s"
                % (
                    " ".join("%02X" % b for b in chunk),
                    "".join(chr(b) if 32 <= b < 127 else "." for b in chunk),
                )
            )
        self._txt.insert(END, "\n".join(lines) + "\n")
        n = int(self._txt.index("end-1c").split(".", maxsplit=1)[0])
        if n > 2000:
            self._txt.delete("1.0", "%d.0" % (n - 2000))
        self._txt.see(END)

    # settings ------------------------------------------------------------
    def _load_config(self):
        try:
            with open(CONFIGFILE, encoding="utf-8") as fp:
                cfg = json.load(fp)
        except (OSError, ValueError):
            return
        self._in.from_dict(cfg.get("in", {}))
        for i, d in enumerate(cfg.get("out", [])[:NOUT]):
            self._out[i].from_dict(d)
            self._conv[i].set(d.get("conv", 0))
            self._msgs[i].set(d.get("msgs", self._msgs[i].get()))
        for i, v in enumerate(cfg.get("opts", [])[: len(OPTNAMES)]):
            self._opts[i].set(str(v))
        self._staid.set(cfg.get("staid", "0"))
        self._proxy.set(cfg.get("proxy", ""))
        self._localdir.set(cfg.get("localdir", ""))

    def _save_config(self):
        outs = []
        for i, r in enumerate(self._out):
            d = r.to_dict()
            d["conv"] = self._conv[i].get()
            d["msgs"] = self._msgs[i].get()
            outs.append(d)
        cfg = {
            "in": self._in.to_dict(),
            "out": outs,
            "opts": [self._int(i) for i in range(len(OPTNAMES))],
            "staid": self._staid.get(),
            "proxy": self._proxy.get(),
            "localdir": self._localdir.get(),
        }
        try:
            os.makedirs(CONFIGDIR, exist_ok=True)
            with open(CONFIGFILE, "w", encoding="utf-8") as fp:
                json.dump(cfg, fp, indent=1)
        except OSError:
            pass

    # scripting helpers -----------------------------------------------------
    def set_streams(self, inp, outs, fmt=STRFMT_RTCM3):
        """
        Set the streams (for scripts and tests).

        :param tuple inp: input stream (type, path)
        :param list outs: output streams (type, path)
        :param str fmt: input format (``STRFMT_???``)
        """
        self._in.set_type(inp[0])
        self._in.path.set(inp[1])
        self._in.set_fmt(fmt)
        for i, (t, p) in enumerate(outs[:NOUT]):
            self._out[i].set_type(t)
            self._out[i].path.set(p)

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
