"""
stream_widgets.py

Shared stream selector widgets for the STRSVR and RTKNAVI windows: one row
per stream with type, RTKLIB path string, optional format and a status
lamp. Paths use the same syntax as the C tools (see rtkrcv "help path"):

    serial   : port[:bit_rate[:byte[:parity(n|o|e)[:stopb[:fctr(off|on)]]]]]
    file     : path[::T[::+offset][::xspeed]]
    tcpsvr   : :port
    tcpcli   : addr:port
    ntripsvr : [passwd@]addr:port/mntpnt[:str]
    ntripcli : user:passwd@addr:port/mntpnt
    ntripcas : user:passwd@:[port]/mpoint[:srctbl]
    udpsvr   : :port
    udpcli   : addr:port
    ftp      : user:passwd@addr/path[::T=poff,tint,off,rint]
    http     : addr/path[::T=poff,tint,off,rint]
"""

from tkinter import EW, Button, Entry, Label, StringVar, TclError, W, filedialog
from tkinter.ttk import Combobox

from pyrtklib.rtklib.rtklib_h import (
    SOLF_ENU,
    SOLF_LLH,
    SOLF_NMEA,
    SOLF_STAT,
    SOLF_XYZ,
    STR_FILE,
    STR_FTP,
    STR_HTTP,
    STR_NONE,
    STR_NTRIPCAS,
    STR_NTRIPCLI,
    STR_NTRIPSVR,
    STR_SERIAL,
    STR_TCPCLI,
    STR_TCPSVR,
    STR_UDPCLI,
    STR_UDPSVR,
    STRFMT_BINEX,
    STRFMT_CRES,
    STRFMT_JAVAD,
    STRFMT_NVS,
    STRFMT_OEM4,
    STRFMT_RNXCLK,
    STRFMT_RT17,
    STRFMT_RTCM2,
    STRFMT_RTCM3,
    STRFMT_SBP,
    STRFMT_SEPT,
    STRFMT_SP3,
    STRFMT_STQ,
    STRFMT_UBX,
    STRFMT_UNICORE,
)
from pyrtklib.ui.globals import CLICK_CURSOR, READONLY

IN_TYPES = (
    ("-", STR_NONE),
    ("Serial", STR_SERIAL),
    ("TCP Client", STR_TCPCLI),
    ("TCP Server", STR_TCPSVR),
    ("NTRIP Client", STR_NTRIPCLI),
    ("UDP Server", STR_UDPSVR),
    ("File", STR_FILE),
    ("FTP", STR_FTP),
    ("HTTP", STR_HTTP),
)
OUT_TYPES = (
    ("-", STR_NONE),
    ("Serial", STR_SERIAL),
    ("TCP Client", STR_TCPCLI),
    ("TCP Server", STR_TCPSVR),
    ("NTRIP Server", STR_NTRIPSVR),
    ("NTRIP Caster", STR_NTRIPCAS),
    ("UDP Client", STR_UDPCLI),
    ("File", STR_FILE),
)
LOG_TYPES = (
    ("-", STR_NONE),
    ("Serial", STR_SERIAL),
    ("TCP Client", STR_TCPCLI),
    ("TCP Server", STR_TCPSVR),
    ("NTRIP Server", STR_NTRIPSVR),
    ("File", STR_FILE),
)
IN_FORMATS = (
    ("RTCM 2", STRFMT_RTCM2),
    ("RTCM 3", STRFMT_RTCM3),
    ("NovAtel OEM", STRFMT_OEM4),
    ("u-blox UBX", STRFMT_UBX),
    ("Swift SBP", STRFMT_SBP),
    ("Hemisphere", STRFMT_CRES),
    ("SkyTraq", STRFMT_STQ),
    ("Javad", STRFMT_JAVAD),
    ("NVS", STRFMT_NVS),
    ("BINEX", STRFMT_BINEX),
    ("Trimble RT17", STRFMT_RT17),
    ("Septentrio SBF", STRFMT_SEPT),
    ("Unicore", STRFMT_UNICORE),
    ("SP3", STRFMT_SP3),
    ("RINEX CLK", STRFMT_RNXCLK),
)
SOL_FORMATS = (
    ("Lat/Lon/Height", SOLF_LLH),
    ("X/Y/Z-ECEF", SOLF_XYZ),
    ("E/N/U-Baseline", SOLF_ENU),
    ("NMEA0183", SOLF_NMEA),
    ("Solution Status", SOLF_STAT),
)
PATH_HINTS = {
    STR_SERIAL: "port[:bit_rate[:byte[:parity[:stopb[:fctr]]]]]  e.g. COM3:115200",
    STR_FILE: "path[::T[::+offset][::xspeed]]",
    STR_TCPSVR: ":port",
    STR_TCPCLI: "addr:port",
    STR_NTRIPSVR: "[passwd@]addr:port/mntpnt[:str]",
    STR_NTRIPCLI: "user:passwd@addr:port/mntpnt",
    STR_NTRIPCAS: "user:passwd@:[port]/mpoint[:srctbl]",
    STR_UDPSVR: ":port",
    STR_UDPCLI: "addr:port",
    STR_FTP: "user:passwd@addr/path[::T=poff,tint,off,rint]",
    STR_HTTP: "addr/path[::T=poff,tint,off,rint]",
}
# lamp colours for strstat() values -1..3 (error, close, wait, connect, active)
LAMP = {-1: "#E02020", 0: "#808080", 1: "#E0A000", 2: "#20B020", 3: "#20B020"}


def _label(table, val):
    for t, v in table:
        if v == val:
            return t
    return table[0][0]


def _value(table, label):
    for t, v in table:
        if t == label:
            return v
    return table[0][1]


class StreamRow:
    """
    One stream selector row: label, type, path, [format], [browse], lamp.

    :param LabelFrame frm: subframe number
    :param int row: grid row
    :param str name: name
    :param tuple types: types
    :param formats: stream formats
    :type formats: tuple or None
    :param hint: text shown as a hint for the stream path
    :type hint: StringVar or None
    """

    def __init__(self, frm, row, name, types, formats=None, hint=None):
        self.types = types
        self.formats = formats
        self.type = StringVar(value=types[0][0])
        self.path = StringVar()
        self.fmt = StringVar(value=formats[0][0] if formats else "")
        Label(frm, text=name, anchor=W).grid(column=0, row=row, sticky=W, padx=3)
        self._cmb = Combobox(
            frm,
            textvariable=self.type,
            state=READONLY,
            width=13,
            values=[t for t, _ in types],
        )
        self._cmb.grid(column=1, row=row, padx=2, pady=1)
        self._ent = Entry(frm, textvariable=self.path, width=48)
        self._ent.grid(column=2, row=row, sticky=EW, padx=2)
        self._btn = Button(
            frm, text="...", width=2, cursor=CLICK_CURSOR, command=self._browse
        )
        self._btn.grid(column=3, row=row, padx=1)
        self._cmbf = None
        if formats:
            self._cmbf = Combobox(
                frm,
                textvariable=self.fmt,
                state=READONLY,
                width=15,
                values=[t for t, _ in formats],
            )
            self._cmbf.grid(column=4, row=row, padx=2)
        self._lamp = Label(frm, text="  ", bg=LAMP[0], width=2)
        self._lamp.grid(column=5, row=row, padx=3)
        self._hint = hint
        self.type.trace_add("write", lambda *a: self._update())
        self._update()

    def _update(self):
        t = self.get_type()
        self._ent.configure(state="normal" if t != STR_NONE else "disabled")
        self._btn.configure(state="normal" if t == STR_FILE else "disabled")
        if self._cmbf is not None:
            self._cmbf.configure(state=READONLY if t != STR_NONE else "disabled")
        if self._hint is not None:
            self._hint.set(PATH_HINTS.get(t, ""))

    def _browse(self):
        p = self.path.get().split("::")
        f = (
            filedialog.asksaveasfilename(title="File path", initialfile=p[0])
            if self.types is not IN_TYPES
            else filedialog.askopenfilename(title="File path")
        )
        if f:
            self.path.set(f + ("::" + "::".join(p[1:]) if len(p) > 1 else ""))

    def get_type(self):
        """
        Get the selected stream type.

        :return: stream type (``STR_???``)
        :rtype: int
        """
        return _value(self.types, self.type.get())

    def set_type(self, v):
        """
        Select a stream type.

        :param v: stream type (``STR_???``)
        """
        self.type.set(_label(self.types, v))

    def get_fmt(self):
        """
        Get the selected format.

        :return: format (``STRFMT_???``)
        :rtype: int
        """
        return _value(self.formats, self.fmt.get()) if self.formats else 0

    def set_fmt(self, v):
        """
        Select a format.

        :param int v: format (``STRFMT_???``)
        """
        if self.formats:
            self.fmt.set(_label(self.formats, v))

    def set_state(self, stat):
        """
        Show the stream state in the lamp.

        :param int stat: status
        """
        try:
            self._lamp.configure(bg=LAMP.get(stat, LAMP[0]))
        except TclError:  # window already closed
            pass

    def enable(self, on):
        """
        Enable or disable the row.

        :param bool on: True to enable
        """
        st = "normal" if on else "disabled"
        self._cmb.configure(state=READONLY if on else "disabled")
        self._ent.configure(state=st)
        self._btn.configure(state=st)
        if self._cmbf is not None:
            self._cmbf.configure(state=READONLY if on else "disabled")
        if on:
            self._update()

    def to_dict(self):
        """
        Get the settings of the row.

        :return: settings, by name
        :rtype: dict
        """
        return {"type": self.get_type(), "path": self.path.get(), "fmt": self.get_fmt()}

    def from_dict(self, d):
        """
        Restore the settings of the row.

        :param d: settings from to_dict()
        """
        self.set_type(d.get("type", STR_NONE))
        self.path.set(d.get("path", ""))
        if self.formats:
            self.set_fmt(d.get("fmt", self.formats[0][1]))
