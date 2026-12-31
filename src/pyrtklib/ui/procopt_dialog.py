"""
procopt_dialog.py

Processing options window shared by RTKPOST (and RTKNAVI): every entry of
RTKLIB's system option table (options.sysopts, the same names and values
as a .conf file) is shown on tabbed pages like RTKPOST's Options dialog
(Setting1, Setting2, Output, Statistics, Positions, Files, Misc).

The dialog works on configuration text: it is filled from
(prcopt, solopt, filopt) with setsysopts()/opt2str() and returns new
copies through str2opt()/getsysopts(), so values behave exactly as when
loaded from a .conf file by the C tools. Load/Save read and write .conf
files with loadopts()/saveopts().

One difference: an llh antenna position of 0,0,0 means "not set" here and is
kept as such. The C conversion turns it into a point near the centre of the
earth, or on the equator.
"""

# pylint: disable=unnecessary-lambda

import os
from tkinter import (
    EW,
    NW,
    Button,
    E,
    Entry,
    Frame,
    Label,
    LabelFrame,
    StringVar,
    W,
    filedialog,
)
from tkinter.ttk import Combobox, Notebook

from pyrtklib.rtklib import options as rtkopts
from pyrtklib.rtklib.rtkcmn import norm, pos2ecef
from pyrtklib.rtklib.rtklib_h import (
    PMODE_DGPS,
    PMODE_FIXED,
    PMODE_MOVEB,
    POSOPT_POS_LLH,
    POSOPT_POS_XYZ,
    RE_WGS84,
)
from pyrtklib.ui.globals import CLICK_CURSOR, ERRCOL, OKCOL, READONLY
from pyrtklib.ui.toplevel_dialog import ToplevelDialog

PAGES = (
    ("Setting1", ("pos1-",)),
    ("Setting2", ("pos2-",)),
    ("Output", ("out-",)),
    ("Statistics", ("stats-",)),
    ("Positions", ("ant1-", "ant2-")),
    ("Files", ("file-",)),
    ("Misc", ("misc-",)),
)
GROUPS = {"Positions": (("Rover", "ant1-"), ("Base station", "ant2-"))}
ROWS_PER_COL = 17


def pos_unset(rr) -> bool:
    """
    Test for an antenna position that is not set.

    :param list rr: antenna position {x,y,z} (ECEF) (m)
    :return: True if it is zero, or deep inside the earth
    :rtype: bool
    """
    return norm(rr, 3) < RE_WGS84 / 2.0


def needs_base_pos(prcopt) -> bool:
    """
    Test for a positioning mode that needs the base station position.

    :param prcopt_t prcopt: processing options
    :return: True if the position is needed
    :rtype: bool
    """
    return PMODE_DGPS <= prcopt.mode <= PMODE_FIXED and prcopt.mode != PMODE_MOVEB


def base_pos_missing(prcopt) -> bool:
    """
    Test for a base station position that is needed, but not entered.

    :param prcopt_t prcopt: processing options
    :return: True if the position has to be entered in the options
    :rtype: bool
    """
    return (
        needs_base_pos(prcopt)
        and prcopt.refpos in (POSOPT_POS_LLH, POSOPT_POS_XYZ)
        and pos_unset(prcopt.rb)
    )


def _set_sysopts(prcopt, solopt, filopt):
    """setsysopts(), with 0,0,0 for llh antenna positions that are not set"""
    rtkopts.setsysopts(prcopt, solopt, filopt)
    names = []
    for ant, postype, rr in (
        ("ant1", prcopt.rovpos, prcopt.ru),
        ("ant2", prcopt.refpos, prcopt.rb),
    ):
        if postype == POSOPT_POS_LLH and pos_unset(rr):
            names += [f"{ant}-pos{i}" for i in (1, 2, 3)]
    for o in rtkopts.sysopts:
        if o.name in names:
            rtkopts.str2opt(o, "0")


def _get_sysopts() -> tuple:
    """getsysopts(), with zero for llh antenna positions that are not set"""
    opts = rtkopts.getsysopts()
    p = opts[0]
    for postype, rr in ((p.rovpos, p.ru), (p.refpos, p.rb)):
        if postype == POSOPT_POS_LLH and (
            pos_unset(rr) or list(rr[0:3]) == pos2ecef([0.0, 0.0, 0.0])
        ):
            rr[0:3] = [0.0, 0.0, 0.0]
    return opts


def opts_to_text(prcopt, solopt, filopt) -> dict:
    """
    Convert the options to texts.

    :param prcopt_t prcopt: processing options
    :param solopt_t solopt: solution options
    :param filopt_t filopt: file options
    :return: option value texts, by name
    :rtype: dict
    """
    _set_sysopts(prcopt, solopt, filopt)
    return {o.name: rtkopts.opt2str(o) for o in rtkopts.sysopts}


def text_to_opts(values: dict):
    """
    Convert option texts to options.

    :param dict values: option value texts, by name
    :return: (processing options, solution options, file options)
    :rtype: tuple
    """
    rtkopts.resetsysopts()
    bad = []
    for o in rtkopts.sysopts:
        if o.name in values and not rtkopts.str2opt(o, values[o.name]):
            bad.append(o.name)
    if bad:
        raise ValueError("invalid option value: " + ", ".join(bad))
    return _get_sysopts()


def load_conf(file: str):
    """
    Load the options from a .conf file.

    :param str file: file path
    :return: (processing options, solution options, file options), or None on error
    :rtype: tuple or None
    """
    rtkopts.resetsysopts()
    if not rtkopts.loadopts(file, rtkopts.sysopts):
        return None
    return _get_sysopts()


def save_conf(file: str, prcopt, solopt, filopt, comment="") -> int:
    """
    Save the options to a .conf file.

    :param str file: file path
    :param prcopt_t prcopt: processing options
    :param solopt_t solopt: solution options
    :param filopt_t filopt: file options
    :param str comment: comment
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    _set_sysopts(prcopt, solopt, filopt)
    return rtkopts.saveopts(file, "w", comment, rtkopts.sysopts)


class ProcOptDialog(ToplevelDialog):
    """Processing options window."""

    def __init__(self, parent, dlgname, opts, callback, *args, **kwargs):
        """
        :param parent: owning tool window
        :param str dlgname: window title
        :param tuple opts: (prcopt, solopt, filopt) to edit
        :param callback: called with (prcopt, solopt, filopt) on OK
        """
        super().__init__(parent, dlgname, *args, **kwargs)
        self.transient(parent)
        self._callback = callback
        self._vars = {}
        self._body()
        self._set_values(opts_to_text(*opts))
        self._finalise()
        self.set_status_label("Edit options and press OK")

    def _body(self):
        c = self.container
        nb = Notebook(c)
        nb.grid(column=0, row=0, sticky=EW)
        for title, prefixes in PAGES:
            page = Frame(nb)
            nb.add(page, text=title)
            if title not in GROUPS:
                self._add_items(page, prefixes)
                continue
            for i, (name, prefix) in enumerate(GROUPS[title]):
                group = LabelFrame(page, text=name)
                group.grid(column=i, row=0, sticky=NW, padx=6, pady=4)
                self._add_items(group, prefix)
        frm = Frame(c)
        frm.grid(column=0, row=1, sticky=E, pady=4)
        Button(
            frm,
            image=self.img_load,
            width=45,
            height=35,
            cursor=CLICK_CURSOR,
            command=lambda: self._on_load(),
        ).grid(column=0, row=0, padx=4)
        Label(frm, text="Load").grid(column=0, row=1)
        Button(
            frm,
            image=self.img_save,
            width=45,
            height=35,
            cursor=CLICK_CURSOR,
            command=lambda: self._on_save(),
        ).grid(column=1, row=0, padx=4)
        Label(frm, text="Save").grid(column=1, row=1)
        Button(
            frm,
            image=self.img_confirmed,
            width=45,
            height=35,
            cursor=CLICK_CURSOR,
            command=lambda: self._on_ok(),
        ).grid(column=2, row=0, padx=4)
        Label(frm, text="OK").grid(column=2, row=1)
        Button(
            frm,
            image=self.img_cancel,
            width=45,
            height=35,
            cursor=CLICK_CURSOR,
            command=lambda: self.on_exit(),
        ).grid(column=3, row=0, padx=4)
        Label(frm, text="Cancel").grid(column=3, row=1)

    def _add_items(self, page, prefixes):
        items = [o for o in rtkopts.sysopts if o.name.startswith(prefixes)]
        for k, o in enumerate(items):
            col, row = divmod(k, ROWS_PER_COL)
            self._add_item(page, o, row, col * 3)

    def _add_item(self, page, o, row, col):
        var = StringVar()
        self._vars[o.name] = var
        label = o.name.split("-", 1)[1]
        Label(page, text=label, anchor=W).grid(
            column=col, row=row, sticky=W, padx=(6, 2)
        )
        if o.format == 3:
            values = [s.split(":", 1)[1] for s in o.comment.split(",") if ":" in s]
            w = Combobox(
                page, textvariable=var, values=values, width=18, state=READONLY
            )
            w.grid(column=col + 1, row=row, sticky=W, pady=1)
        else:
            width = 40 if o.name.startswith("file-") else 20
            w = Entry(page, textvariable=var, width=width)
            w.grid(column=col + 1, row=row, sticky=EW, pady=1)
            if o.name.startswith("file-"):
                Button(
                    page,
                    text="...",
                    cursor=CLICK_CURSOR,
                    command=lambda v=var: self._browse(v),
                ).grid(column=col + 2, row=row)
            elif o.comment:
                Label(page, text=o.comment, fg="grey").grid(
                    column=col + 2, row=row, sticky=W
                )

    def _browse(self, var):
        path = filedialog.askopenfilename(
            parent=self, initialdir=os.path.dirname(var.get()) or os.getcwd()
        )
        if path:
            var.set(os.path.normpath(path))

    def _set_values(self, values: dict):
        for name, var in self._vars.items():
            var.set(values.get(name, ""))

    def _get_values(self) -> dict:
        return {name: var.get() for name, var in self._vars.items()}

    def _on_load(self):
        path = filedialog.askopenfilename(
            parent=self,
            title="Load Options",
            filetypes=(("Options", "*.conf"), ("All", "*.*")),
        )
        if not path:
            return
        opts = load_conf(path)
        if opts is None:
            self.set_status_label(f"Options file read error: {path}", ERRCOL)
            return
        self._set_values(opts_to_text(*opts))
        self.set_status_label(f"Loaded {os.path.basename(path)}", OKCOL)

    def _on_save(self):
        path = filedialog.asksaveasfilename(
            parent=self,
            title="Save Options",
            defaultextension=".conf",
            filetypes=(("Options", "*.conf"), ("All", "*.*")),
        )
        if not path:
            return
        try:
            opts = text_to_opts(self._get_values())
        except ValueError as err:
            self.set_status_label(str(err), ERRCOL)
            return
        if save_conf(path, *opts, comment="PyRTKLIB options"):
            self.set_status_label(f"Saved {os.path.basename(path)}", OKCOL)
        else:
            self.set_status_label(f"Options file write error: {path}", ERRCOL)

    def _on_ok(self):
        try:
            opts = text_to_opts(self._get_values())
        except ValueError as err:
            self.set_status_label(str(err), ERRCOL)
            return
        self._callback(opts)
        self.on_exit()
