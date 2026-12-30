"""
ntrip_dialog.py

NTRIP BROWSER tool window: retrieve and browse an NTRIP caster source
table, following RTKLIB's NTRIP Browser (app/qtapp/srctblbrows_qt/
browsmain.cpp). The source table is read through the ported NTRIP client
stream (stream.py, STR_NTRIPCLI) exactly as getsrctbl() does in C.

Views: STR (data streams), CAS (casters), NET (networks) and the raw
source table. Double-click a CAS row to browse that caster; double-click
a STR row to show the mountpoint details. File menu functions (open /
save source table) are on the button bar. The Qt map view (needs Qt
WebEngine, disabled in the default C build) is not provided.
"""

import json
import os
import threading
import time
from tkinter import (
    DISABLED,
    END,
    EW,
    NORMAL,
    NSEW,
    Button,
    Frame,
    Label,
    Radiobutton,
    Scrollbar,
    StringVar,
    Text,
    Toplevel,
    W,
    filedialog,
)
from tkinter.ttk import Combobox, Treeview

from pyrtklib.rtklib.rtkcmn import tickget
from pyrtklib.rtklib.rtklib_h import STR_MODE_R, STR_NTRIPCLI
from pyrtklib.rtklib.stream import (
    stream_t,
    strclose,
    strinit,
    strinitcom,
    stropen,
    strread,
    strstat,
)
from pyrtklib.ui.globals import (
    CLICK_CURSOR,
    CONFIGDIR,
    DLG_NTRIP,
    ERRCOL,
    INFOCOL,
    OKCOL,
)
from pyrtklib.ui.toplevel_dialog import ToplevelDialog

CONFIGFILE = os.path.join(CONFIGDIR, "ntripbrows.json")
NTRIP_HOME = "rtcm-ntrip.org:2101"  # caster list home
NTRIP_TIMEOUT = 10000  # response timeout (ms)
MAXSRCTBL = 512000  # max source table size (bytes)
ENDSRCTBL = "ENDSOURCETABLE"  # end marker of table
MAX_HIST = 32

HEADERS = (
    (
        "No",
        "Mountpoint",
        "ID",
        "Format",
        "Format-Details",
        "Carrier",
        "Nav-System",
        "Network",
        "Country",
        "Latitude",
        "Longitude",
        "NMEA",
        "Solution",
        "Generator",
        "Compr-Encrp",
        "Authentication",
        "Fee",
        "Bitrate",
    ),
    (
        "No",
        "Host",
        "Port",
        "ID",
        "Operator",
        "NMEA",
        "Country",
        "Latitude",
        "Longitude",
        "Fallback Host",
        "Fallback Port",
        "Misc",
    ),
    (
        "No",
        "ID",
        "Operator",
        "Authentication",
        "Fee",
        "Web-Net",
        "Web-Str",
        "Web-Reg",
        "Misc",
    ),
)
WIDTHS = (
    (30, 90, 110, 70, 200, 30, 90, 70, 40, 60, 60, 30, 30, 120, 40, 30, 30, 50),
    (30, 140, 50, 100, 160, 30, 40, 60, 60, 140, 50, 200),
    (30, 90, 140, 40, 30, 200, 200, 200, 200),
)
PREFIX = ("STR", "CAS", "NET")
VIEWS = ("STR", "CAS", "NET", "SRC")


def getsrctbl(addr: str, showmsg=None, abort=None) -> str:
    """
    Get the source table of an NTRIP caster.

    :param str addr: address and port
    :param showmsg: callback to show a message
    :type showmsg: callable or None
    :param abort: callback that returns True to abort
    :type abort: callable or None
    :return: source table text ("" on error)
    :rtype: str
    """
    str_ = stream_t()
    buff = bytearray()
    tick = tickget()
    strinit(str_)
    if not stropen(str_, STR_NTRIPCLI, STR_MODE_R, addr):
        if showmsg:
            showmsg("stream open error")
        return ""
    if showmsg:
        showmsg("connecting...")
    while len(buff) < MAXSRCTBL - 1:
        buff += strread(str_, MAXSRCTBL - len(buff) - 1)
        msg = []
        stat = strstat(str_, msg)
        if showmsg:
            showmsg(msg[0] if msg else "")
        if stat <= 0:
            break
        if ENDSRCTBL.encode() in buff:
            break
        if (tickget() - tick) & 0xFFFFFFFF > NTRIP_TIMEOUT:
            if showmsg:
                showmsg("response timeout")
            break
        if abort is not None and abort():
            break
        time.sleep(0.01)
    strclose(str_)
    return buff.decode("latin-1")


class NTRIPDialog(ToplevelDialog):
    """
    NTRIP source table browser window.

    :param App app: launcher application
    :param args: positional arguments
    :param kwargs: keyword arguments
    """

    def __init__(self, app, *args, **kwargs):
        files = kwargs.pop("files", None)
        super().__init__(app, DLG_NTRIP, *args, resizable=True, **kwargs)
        strinitcom()
        self._addr = StringVar()
        self._view = StringVar(value="STR")
        self._srctbl = ""
        self._addr_caster = ""
        self._thread = None
        self._result = None
        self._mode = ""
        self._closing = False
        self._body()
        self._load_config()
        self._show_table()
        self._finalise()
        if files:
            self._addr.set(files[0])
            self.get_table()
        self.set_status_label(
            "Enter a caster address (host:port) and press Update", INFOCOL
        )

    # layout --------------------------------------------------------------
    def _body(self):
        c = self.container
        ft = Frame(c)
        ft.grid(column=0, row=0, sticky=EW, padx=3, pady=3)
        Label(ft, text="Caster").grid(column=0, row=0, sticky=W, padx=3)
        self._cb_addr = Combobox(ft, textvariable=self._addr, width=40)
        self._cb_addr.grid(column=1, row=0, sticky=EW, padx=3)
        self._cb_addr.bind("<<ComboboxSelected>>", lambda e: self.get_table())
        self._cb_addr.bind("<Return>", lambda e: self.get_table())
        self._btn_update = Button(
            ft,
            image=self.img_play,
            text=" Update",
            compound="left",
            width=90,
            cursor=CLICK_CURSOR,
            command=self.get_table,
        )
        self._btn_update.grid(column=2, row=0, padx=3)
        self._btn_list = Button(
            ft,
            text="Caster List",
            width=11,
            cursor=CLICK_CURSOR,
            command=self.get_caster,
        )
        self._btn_list.grid(column=3, row=0, padx=3)
        for i, v in enumerate(VIEWS):
            Radiobutton(
                ft,
                text=v,
                value=v,
                variable=self._view,
                indicatoron=0,
                width=5,
                command=self._show_table,
            ).grid(column=4 + i, row=0, padx=1)
        Button(
            ft, image=self.img_load, cursor=CLICK_CURSOR, command=self._on_open
        ).grid(column=8, row=0, padx=(10, 2))
        Button(
            ft, image=self.img_save, cursor=CLICK_CURSOR, command=self._on_save
        ).grid(column=9, row=0, padx=2)
        ft.grid_columnconfigure(1, weight=1)

        fv = Frame(c)
        fv.grid(column=0, row=1, sticky=NSEW, padx=3, pady=3)
        self._tables = []
        for k in range(3):
            tv = Treeview(
                fv,
                columns=[str(i) for i in range(len(HEADERS[k]))],
                show="headings",
                height=24,
            )
            for i, h in enumerate(HEADERS[k]):
                tv.heading(str(i), text=h, command=lambda t=tv, i=i: self._sort(t, i))
                tv.column(str(i), width=WIDTHS[k][i], stretch=False, anchor=W)
            self._tables.append(tv)
        self._tables[0].bind("<Double-1>", self._on_str_dblclick)
        self._tables[1].bind("<Double-1>", self._on_cas_dblclick)
        self._txt = Text(fv, height=24, width=140, font=("Courier", 9), wrap="none")
        self._sy = Scrollbar(fv)
        self._sx = Scrollbar(fv, orient="horizontal")
        self._sy.grid(column=1, row=0, sticky="ns")
        self._sx.grid(column=0, row=1, sticky=EW)
        fv.grid_columnconfigure(0, weight=1)
        fv.grid_rowconfigure(0, weight=1)
        self._fv = fv
        c.grid_columnconfigure(0, weight=1)
        c.grid_rowconfigure(1, weight=1)

    # table ---------------------------------------------------------------
    def _type(self) -> int:
        return VIEWS.index(self._view.get())

    def _show_table(self):
        typ = self._type()
        for w in self._tables + [self._txt]:
            w.grid_remove()
        w = self._txt if typ == 3 else self._tables[typ]
        w.grid(column=0, row=0, sticky=NSEW)
        self._sy.config(command=w.yview)
        self._sx.config(command=w.xview)
        w.configure(yscrollcommand=self._sy.set, xscrollcommand=self._sx.set)
        if typ == 3:
            self._txt.config(state=NORMAL)
            self._txt.delete("1.0", END)
        else:
            self._tables[typ].delete(*self._tables[typ].get_children())
        if self._addr_caster != self._addr.get():
            return
        if typ == 3:
            self._txt.insert(END, self._srctbl.replace("\r", ""))
            return
        tv = self._tables[typ]
        ncol = len(HEADERS[typ])
        j = 0
        for line in self._srctbl.split("\n"):
            if not line.startswith(PREFIX[typ]):
                continue
            tok = line.rstrip("\r").split(";")
            vals = [str(j)] + tok[1:ncol]
            vals += [""] * (ncol - len(vals))
            if len(tok) > ncol:  # trailing misc fields
                vals[-1] = ";".join(tok[ncol - 1 :])
            tv.insert("", END, values=vals)
            j += 1

    @staticmethod
    def _sort(tv, col):
        rows = [(tv.set(k, str(col)), k) for k in tv.get_children("")]

        def key(r):
            try:
                return (0, float(r[0]), "")
            except ValueError:
                return (1, 0.0, r[0])

        rev = getattr(tv, "_sortrev", {}).get(col, False)
        rows.sort(key=key, reverse=rev)
        for i, (_, k) in enumerate(rows):
            tv.move(k, "", i)
        tv._sortrev = {col: not rev}  # pylint: disable=protected-access

    def _on_str_dblclick(self, _event):
        tv = self._tables[0]
        sel = tv.focus()
        if not sel:
            return
        vals = tv.item(sel, "values")
        top = Toplevel(self)
        top.title("Mountpoint: %s" % vals[1])
        for i, (h, v) in enumerate(zip(HEADERS[0], vals)):
            Label(top, text=h, anchor=W).grid(column=0, row=i, sticky=W, padx=4)
            Label(top, text=v, anchor=W, fg=INFOCOL).grid(
                column=1, row=i, sticky=W, padx=4
            )
        Button(top, text="Close", width=10, command=top.destroy).grid(
            column=1, row=len(HEADERS[0]), sticky="e", pady=4, padx=4
        )

    def _on_cas_dblclick(self, _event):
        tv = self._tables[1]
        sel = tv.focus()
        if not sel:
            return
        vals = tv.item(sel, "values")
        self._addr.set("%s:%s" % (vals[1], vals[2]))
        self.get_table()

    # retrieval -----------------------------------------------------------
    def _msg(self, msg):
        try:
            self.after(0, lambda: self.set_status_label(msg, INFOCOL))
        except RuntimeError:
            pass

    def _start(self, mode):
        if self._thread is not None:
            return
        addr = self._addr.get() or NTRIP_HOME
        self._mode = mode
        self._btn_update.config(state=DISABLED)
        self._btn_list.config(state=DISABLED)
        self._cb_addr.config(state=DISABLED)

        def run():
            self._result = getsrctbl(addr, self._msg, lambda: self._closing)

        self._thread = threading.Thread(target=run, daemon=True)
        self._thread.start()
        self.after(100, self._poll)

    def _poll(self):
        if self._thread is not None and self._thread.is_alive():
            self.after(100, self._poll)
            return
        self._thread = None
        if self._closing:
            return
        self._btn_update.config(state=NORMAL)
        self._btn_list.config(state=NORMAL)
        self._cb_addr.config(state=NORMAL)
        srctbl = self._result or ""
        if self._mode == "table":
            if srctbl:
                self._srctbl = srctbl
                self._addr_caster = self._addr.get()
                self._add_history(self._addr.get())
                n = sum(1 for ln in srctbl.split("\n") if ln.startswith("STR"))
                self.set_status_label(
                    "%d data streams from %s" % (n, self._addr.get() or NTRIP_HOME),
                    OKCOL,
                )
            else:
                self.set_status_label(
                    "No source table from %s" % (self._addr.get() or NTRIP_HOME), ERRCOL
                )
            self._show_table()
        else:
            if not srctbl:
                return
            cur = self._addr.get()
            items = [""]
            for line in srctbl.split("\n"):
                if "CAS" not in line:
                    continue
                tok = line.split(";")
                if len(tok) < 3:
                    continue
                items.append("%s:%s" % (tok[1], tok[2]))
            self._cb_addr["values"] = items
            self._addr.set(cur)
            self.set_status_label("%d casters listed" % (len(items) - 1), OKCOL)

    def get_table(self):
        """Retrieve the source table of the caster in the address box."""
        self._start("table")

    def get_caster(self):
        """Retrieve the caster list into the address list."""
        self._start("caster")

    def _add_history(self, addr):
        if not addr:
            return
        hist = [h for h in self._cb_addr["values"] if h and h != addr]
        self._cb_addr["values"] = ([addr] + hist)[:MAX_HIST]

    # file ----------------------------------------------------------------
    def _on_open(self):
        file = filedialog.askopenfilename(parent=self, title="Open source table")
        if not file:
            return
        try:
            with open(file, "rb") as fp:
                self._srctbl = fp.read().decode("latin-1")
        except OSError:
            self._srctbl = ""
            return
        self._addr_caster = self._addr.get()
        self._show_table()
        self.set_status_label("Source table loaded", OKCOL)

    def _on_save(self):
        file = filedialog.asksaveasfilename(parent=self, title="Save source table")
        if not file:
            return
        with open(file, "wb") as fp:
            fp.write(self._srctbl.encode("latin-1", "replace"))
        self.set_status_label("Source table saved", OKCOL)

    # settings ------------------------------------------------------------
    def _load_config(self):
        try:
            with open(CONFIGFILE, encoding="utf-8") as fp:
                cfg = json.load(fp)
        except (OSError, ValueError):
            return
        self._cb_addr["values"] = cfg.get("addrlist", [])[:MAX_HIST]
        self._addr.set(cfg.get("address", ""))
        if cfg.get("view") in VIEWS:
            self._view.set(cfg["view"])

    def _save_config(self):
        cfg = {
            "address": self._addr.get(),
            "addrlist": list(self._cb_addr["values"]),
            "view": self._view.get(),
        }
        try:
            os.makedirs(CONFIGDIR, exist_ok=True)
            with open(CONFIGFILE, "w", encoding="utf-8") as fp:
                json.dump(cfg, fp, indent=1)
        except OSError:
            pass

    def on_exit(self, *args, **kwargs):
        """
        Handle the exit button and the closing of the window.

        :param args: event arguments (unused)
        :param kwargs: event keyword arguments (unused)
        """
        self._closing = True
        self._save_config()
        super().on_exit(*args, **kwargs)
