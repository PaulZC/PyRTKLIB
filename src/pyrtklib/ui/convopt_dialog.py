"""
convopt_dialog.py

RTKCONV options dialog (equivalent of RTKCONV's "Options" window):
RINEX version, station/receiver/antenna header fields, approximate
position and antenna delta, comments, satellite systems, observation
types, frequencies, excluded satellites, signal mask and output flags.
"""

from tkinter import (
    EW,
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
)
from tkinter.ttk import Combobox

from pyrtklib.rtklib.rtklib_h import MAXCODE, RNX_NUMSYS
from pyrtklib.ui.globals import CLICK_CURSOR, ERRCOL, OKCOL, READONLY
from pyrtklib.ui.toplevel_dialog import ToplevelDialog

RNXVERSTR = (
    "2.10",
    "2.11",
    "2.12",
    "3.00",
    "3.01",
    "3.02",
    "3.03",
    "3.04",
    "3.05",
    "4.00",
    "4.01",
    "4.02",
)
SYSTEMS = (
    ("GPS", 0x01),
    ("GLO", 0x04),
    ("GAL", 0x08),
    ("QZS", 0x10),
    ("SBAS", 0x02),
    ("BDS", 0x20),
    ("NavIC", 0x40),
)
OBSTYPES = (("C", 0x01), ("L", 0x02), ("D", 0x04), ("S", 0x08))
FREQS = (  # names as in the C RTKCONV
    ("L1/G1/E1/B1", 0x01),
    ("L2/G2/E5b/B2b", 0x02),
    ("L5/G3/E5a/B2a", 0x04),
    ("L6/E6/B3", 0x08),
    ("E5ab/B1C", 0x10),
    ("B2ab", 0x20),
)

DEFAULT_OPTIONS = {
    "rnxver": 7,  # index into RNXVERSTR (3.04)
    "rnxcode": "0000",
    "runby": "",
    "marker": "",
    "markerno": "",
    "markertype": "",
    "observer": "",
    "agency": "",
    "rec0": "",
    "rec1": "",
    "rec2": "",
    "ant0": "",
    "ant1": "",
    "ant2": "",
    "autopos": 0,
    "apppos": [0.0, 0.0, 0.0],
    "antdel": [0.0, 0.0, 0.0],
    "comment0": "",
    "comment1": "",
    "rcvopt": "",
    "navsys": 0x7F,
    "obstype": 0x0F,
    "freqtype": 0x3F,
    "exsats": "",
    "phshift": 0,
    "halfcyc": 0,
    "sortsats": 0,
    "outiono": 0,
    "outtime": 0,
    "outleaps": 0,
    "sepnav": 0,
    "timetol": 0.005,
    "codemask": ["1" * MAXCODE for _ in range(RNX_NUMSYS)],
}


class ConvOptDialog(ToplevelDialog):
    """RTKCONV options dialog."""

    def __init__(self, parent, dlgname: str, options: dict, callback):
        """
        :param parent: RTKCONV window
        :param str dlgname: dialog name
        :param dict options: current options (copied)
        :param callback: called with the new options dict on OK
        """
        super().__init__(parent, dlgname)
        self._callback = callback
        self._opt = {**DEFAULT_OPTIONS, **options}
        o = self._opt
        self._vars = {}
        for key in (
            "rnxcode",
            "runby",
            "marker",
            "markerno",
            "markertype",
            "observer",
            "agency",
            "rec0",
            "rec1",
            "rec2",
            "ant0",
            "ant1",
            "ant2",
            "comment0",
            "comment1",
            "rcvopt",
            "exsats",
        ):
            self._vars[key] = StringVar(value=o[key])
        for key in (
            "autopos",
            "phshift",
            "halfcyc",
            "sortsats",
            "outiono",
            "outtime",
            "outleaps",
            "sepnav",
        ):
            self._vars[key] = IntVar(value=int(o[key]))
        self._rnxver = StringVar(value=RNXVERSTR[o["rnxver"]])
        self._timetol = StringVar(value=str(o["timetol"]))
        self._apppos = [StringVar(value=f"{v:.4f}") for v in o["apppos"]]
        self._antdel = [StringVar(value=f"{v:.4f}") for v in o["antdel"]]
        self._sys = [IntVar(value=1 if o["navsys"] & m else 0) for _, m in SYSTEMS]
        self._obs = [IntVar(value=1 if o["obstype"] & m else 0) for _, m in OBSTYPES]
        self._frq = [IntVar(value=1 if o["freqtype"] & m else 0) for _, m in FREQS]
        self._mask = [StringVar(value=m) for m in o["codemask"]]
        self._body()
        self._finalise()

    def _entry(self, frm, label, var, row, col=0, width=20):
        Label(frm, text=label).grid(column=col, row=row, sticky=W, padx=3)
        ent = Entry(frm, textvariable=var, width=width)
        ent.grid(column=col + 1, row=row, sticky=EW, padx=3, pady=1)
        return ent

    def _body(self):
        c = self.container
        v = self._vars

        frm = LabelFrame(c, text="RINEX")
        frm.grid(column=0, row=0, sticky=EW, padx=3, pady=3)
        Label(frm, text="RINEX Version").grid(column=0, row=0, sticky=W, padx=3)
        Combobox(
            frm, textvariable=self._rnxver, values=RNXVERSTR, width=6, state=READONLY
        ).grid(column=1, row=0, sticky=W, padx=3)
        self._entry(frm, "Station ID", v["rnxcode"], 0, 2, 8)
        self._entry(frm, "Run By", v["runby"], 1, 0)
        self._entry(frm, "Time Tol (s)", self._timetol, 1, 2, 8)
        Checkbutton(frm, text="Separated Nav", variable=v["sepnav"]).grid(
            column=4, row=0, sticky=W
        )
        Checkbutton(frm, text="Phase Shift", variable=v["phshift"]).grid(
            column=4, row=1, sticky=W
        )
        Checkbutton(frm, text="Half Cyc Corr", variable=v["halfcyc"]).grid(
            column=5, row=0, sticky=W
        )
        Checkbutton(frm, text="Sort Sats", variable=v["sortsats"]).grid(
            column=5, row=1, sticky=W
        )
        Checkbutton(frm, text="Iono Corr", variable=v["outiono"]).grid(
            column=6, row=0, sticky=W
        )
        Checkbutton(frm, text="Time Corr", variable=v["outtime"]).grid(
            column=6, row=1, sticky=W
        )
        Checkbutton(frm, text="Leap Sec", variable=v["outleaps"]).grid(
            column=6, row=2, sticky=W
        )

        frm = LabelFrame(c, text="Header")
        frm.grid(column=0, row=1, sticky=EW, padx=3, pady=3)
        self._entry(frm, "Marker Name", v["marker"], 0, 0)
        self._entry(frm, "Marker No", v["markerno"], 0, 2)
        self._entry(frm, "Marker Type", v["markertype"], 0, 4)
        self._entry(frm, "Observer", v["observer"], 1, 0)
        self._entry(frm, "Agency", v["agency"], 1, 2)
        self._entry(frm, "Receiver #", v["rec0"], 2, 0)
        self._entry(frm, "Type", v["rec1"], 2, 2)
        self._entry(frm, "Version", v["rec2"], 2, 4)
        self._entry(frm, "Antenna #", v["ant0"], 3, 0)
        self._entry(frm, "Type", v["ant1"], 3, 2)
        self._entry(frm, "Setup", v["ant2"], 3, 4)
        Checkbutton(frm, text="Approx Pos XYZ", variable=v["autopos"]).grid(
            column=0, row=4, sticky=W
        )
        for i in range(3):
            Entry(frm, textvariable=self._apppos[i], width=20).grid(
                column=1 + 2 * i, row=4, sticky=EW, padx=3, pady=1
            )
        Label(frm, text="Ant Delta H/E/N").grid(column=0, row=5, sticky=W, padx=3)
        for i in range(3):
            Entry(frm, textvariable=self._antdel[i], width=20).grid(
                column=1 + 2 * i, row=5, sticky=EW, padx=3, pady=1
            )
        Label(frm, text="Comment").grid(column=0, row=6, sticky=W, padx=3)
        Entry(frm, textvariable=v["comment0"], width=60).grid(
            column=1, row=6, columnspan=5, sticky=EW, padx=3, pady=1
        )
        Entry(frm, textvariable=v["comment1"], width=60).grid(
            column=1, row=7, columnspan=5, sticky=EW, padx=3, pady=1
        )
        Label(frm, text="Receiver Options").grid(column=0, row=8, sticky=W, padx=3)
        Entry(frm, textvariable=v["rcvopt"], width=60).grid(
            column=1, row=8, columnspan=5, sticky=EW, padx=3, pady=1
        )

        frm = LabelFrame(c, text="Satellite Systems / Observation Types / Frequencies")
        frm.grid(column=0, row=2, sticky=EW, padx=3, pady=3)
        for i, (name, _) in enumerate(SYSTEMS):
            Checkbutton(frm, text=name, variable=self._sys[i]).grid(
                column=i, row=0, sticky=W
            )
        for i, (name, _) in enumerate(OBSTYPES):
            Checkbutton(frm, text=name, variable=self._obs[i]).grid(
                column=i, row=1, sticky=W
            )
        for i, (name, _) in enumerate(FREQS):
            Checkbutton(frm, text=name, variable=self._frq[i]).grid(
                column=i, row=2, sticky=W
            )
        Label(frm, text="Excluded Sats").grid(column=0, row=3, sticky=W, padx=3)
        Entry(frm, textvariable=v["exsats"], width=50).grid(
            column=1, row=3, columnspan=6, sticky=EW, padx=3, pady=1
        )
        Label(
            frm, text="Signal mask (1=on, by RTKLIB code index), one row per system:"
        ).grid(column=0, row=4, columnspan=7, sticky=W, padx=3)
        for i, (name, _) in enumerate(SYSTEMS):
            Label(frm, text=name).grid(column=0, row=5 + i, sticky=W, padx=3)
            Entry(
                frm, textvariable=self._mask[i], width=MAXCODE + 2, font=("Courier", 9)
            ).grid(column=1, row=5 + i, columnspan=6, sticky=W, padx=3)

        frm = Frame(c)
        frm.grid(column=0, row=3, sticky=E, padx=3, pady=3)
        Button(
            frm,
            image=self.img_confirmed,
            width=45,
            height=35,
            cursor=CLICK_CURSOR,
            command=self._on_ok,
        ).grid(column=0, row=0, padx=6)
        Button(
            frm,
            image=self.img_cancel,
            width=45,
            height=35,
            cursor=CLICK_CURSOR,
            command=self.on_exit,
        ).grid(column=1, row=0, padx=6)
        Label(frm, text="OK").grid(column=0, row=1)
        Label(frm, text="Cancel").grid(column=1, row=1)

    def _on_ok(self):
        o = dict(self._opt)
        try:
            for key, var in self._vars.items():
                o[key] = var.get()
            o["rnxver"] = RNXVERSTR.index(self._rnxver.get())
            o["timetol"] = float(self._timetol.get())
            o["apppos"] = [float(x.get()) for x in self._apppos]
            o["antdel"] = [float(x.get()) for x in self._antdel]
            masks = []
            for m in self._mask:
                s = m.get().strip()
                if len(s) != MAXCODE or set(s) - {"0", "1"}:
                    raise ValueError(f"signal mask must be {MAXCODE} characters of 0/1")
                masks.append(s)
            o["codemask"] = masks
        except ValueError as err:
            self.set_status_label(f"Invalid option: {err}", ERRCOL)
            return
        o["navsys"] = sum(m for (_, m), var in zip(SYSTEMS, self._sys) if var.get())
        o["obstype"] = sum(m for (_, m), var in zip(OBSTYPES, self._obs) if var.get())
        o["freqtype"] = sum(m for (_, m), var in zip(FREQS, self._frq) if var.get())
        self.set_status_label("Options saved", OKCOL)
        self._callback(o)
        self.on_exit()
