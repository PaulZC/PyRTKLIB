"""
rtkplot_dialog.py

RTKPLOT tool window: plots solutions (.pos, NMEA) and observation data
(RINEX OBS + NAV), following RTKLIB's RTKPLOT plot types and colours:

  Gnd Trk, Position, Velocity, Accel, NSat, Resid, Resid-EL  (solutions)
  Sat Vis, Skyplot, DOP/NSat, SNR, SNR-EL                     (observations)

Drawing uses a plain tkinter Canvas, as PyGPSClient does for its graphs,
so no plotting library is needed. Data handling (origin, E/N/U
conversion, velocity, statistics, az/el, DOP) is in rtkplot_data.py.

Mouse: wheel zooms (time axis, or both axes on the track / sky plots),
left-drag pans, Fit restores the full extent.
"""

# pylint: disable=unnecessary-lambda

import json
import math
import os
from tkinter import (
    EW,
    NSEW,
    Button,
    Canvas,
    Checkbutton,
    Frame,
    IntVar,
    Label,
    StringVar,
    W,
    filedialog,
)
from tkinter.ttk import Combobox

from pyrtklib.rtklib.rtkcmn import (
    satno2id,
    satsys,
    time2epoch,
    time2gpst,
    time2str,
    timeadd,
    timediff,
)
from pyrtklib.rtklib.rtklib_h import (
    D2R,
    NEXOBS,
    NFREQ,
    R2D,
    SYS_CMP,
    SYS_GAL,
    SYS_GLO,
    SYS_GPS,
    SYS_IRN,
    SYS_QZS,
    SYS_SBS,
)
from pyrtklib.ui.globals import (
    CLICK_CURSOR,
    CONFIGDIR,
    DLG_RTKPLOT,
    ERRCOL,
    INFOCOL,
    OKCOL,
    READONLY,
)
from pyrtklib.ui.rtkplot_data import ORIGINS, QCOLOR, QNAMES, ObsData, SolData
from pyrtklib.ui.toplevel_dialog import ToplevelDialog

CONFIGFILE = os.path.join(CONFIGDIR, "rtkplot.json")
SOLPLOTS = ("Gnd Trk", "Position", "Velocity", "Accel", "NSat", "Resid", "Resid-EL")
OBSPLOTS = ("Sat Vis", "Skyplot", "DOP/NSat", "SNR", "SNR-EL")
PLOTTYPES = SOLPLOTS + OBSPLOTS
# frequency slots, with the names of the C RTKPLOT. Which slot a signal is in
# depends on the system (code2idx): BeiDou B1I is in L1/LC, B2I/B2b in L2/E5b,
# B2a in L5/E5a, B3I in L6 and B1C in L7.
FREQS = ("L1/LC", "L2/E5b", "L5/E5a", "L6", "L7", "L8")[:NFREQ]
OLDFREQS = {"L1": "L1/LC", "L2": "L2/E5b", "L5": "L5/E5a"}  # v1.0.0 settings
NSIG = NFREQ + NEXOBS  # signals per observation record
SYSCOL = {
    SYS_GPS: "#008000",
    SYS_GLO: "#800080",
    SYS_GAL: "#0060C0",
    SYS_QZS: "#C08000",
    SYS_CMP: "#C00000",
    SYS_IRN: "#008080",
    SYS_SBS: "#808080",
}
BG = "#FFFFFF"
GRIDCOL = "#D8D8D8"
AXCOL = "#606060"
FONT = ("TkDefaultFont", 8)
MARGIN_L, MARGIN_R, MARGIN_T, MARGIN_B = 62, 14, 22, 26


def nice_ticks(lo, hi, nmax=8):
    """
    Tick positions for a range.

    :param float lo: lower limit
    :param float hi: upper limit
    :param int nmax: maximum number of items
    :return: tick positions
    :rtype: list
    """
    span = hi - lo
    if span <= 0.0 or not math.isfinite(span):
        return [lo]
    raw = span / nmax
    mag = 10 ** math.floor(math.log10(raw))
    step = next((m * mag for m in (1, 2, 5, 10) if m * mag >= raw), 10 * mag)
    start = math.ceil(lo / step) * step
    ticks = []
    v = start
    while v <= hi + step * 1e-9:
        ticks.append(0.0 if abs(v) < step * 1e-9 else v)
        v += step
    return ticks


def time_ticks(lo, hi, nmax=7):
    """
    Tick positions for a time axis.

    :param float lo: lower limit
    :param float hi: upper limit
    :param int nmax: maximum number of items
    :return: (tick positions, tick spacing) (s)
    :rtype: tuple
    """
    span = hi - lo
    for step in (
        1,
        2,
        5,
        10,
        15,
        30,
        60,
        120,
        300,
        600,
        900,
        1800,
        3600,
        7200,
        10800,
        21600,
        43200,
        86400,
        172800,
        604800,
    ):
        if span / step <= nmax:
            break
    start = math.ceil(lo / step) * step
    return [start + k * step for k in range(int((hi - start) // step) + 1)], step


def tlabel(sec, step):
    """
    Label of a time axis tick.

    :param float sec: seconds since 1980 (GPST)
    :param float step: tick spacing
    :return: label
    :rtype: str
    """
    ep = time2epoch(timeadd(_T0, sec))
    if step >= 86400:
        return "%02d/%02d" % (ep[1], ep[2])
    if step >= 60:
        return "%02d:%02d" % (ep[3], ep[4])
    return "%02d:%02d:%02.0f" % (ep[3], ep[4], ep[5])


_T0 = None


def tsec(t):
    """
    Time to seconds from the plot epoch.

    :param gtime_t t: time
    :return: seconds
    :rtype: float
    """
    return timediff(t, _T0)


class Panel:
    """
    One x/y graph area on the canvas.

    :param Canvas cv: canvas
    :param float x0: left edge (pixel)
    :param int y0: top edge (pixel)
    :param float x1: right edge (pixel)
    :param int y1: bottom edge (pixel)
    """

    def __init__(self, cv, x0, y0, x1, y1):
        self.cv = cv
        self.px0, self.py0, self.px1, self.py1 = x0, y0, x1, y1
        self.xl = self.yl = (0.0, 1.0)

    def set(self, xl, yl):
        """
        Set the axis limits.

        :param tuple xl: x axis limits
        :param tuple yl: y axis limits
        """
        self.xl, self.yl = xl, yl

    def X(self, x):
        """
        Convert an x value to a canvas position.

        :param float x: x value
        :return: position (pixel)
        :rtype: float
        """
        a, b = self.xl
        return self.px0 + (x - a) / ((b - a) or 1.0) * (self.px1 - self.px0)

    def Y(self, y):
        """
        Convert a y value to a canvas position.

        :param float y: y value
        :return: position (pixel)
        :rtype: float
        """
        a, b = self.yl
        return self.py1 - (y - a) / ((b - a) or 1.0) * (self.py1 - self.py0)

    def inside(self, px, py):
        """
        Test for a canvas position in the panel.

        :param int px: x position on the canvas (pixel)
        :param int py: y position on the canvas (pixel)
        :return: True if the position is in the panel
        :rtype: bool
        """
        return self.px0 <= px <= self.px1 and self.py0 <= py <= self.py1

    def frame(self, ylabel="", timeaxis=True, xlabel="", showx=True, yticks=True):
        """
        Draw the frame, the grid and the labels.

        :param str ylabel: label of the y axis
        :param bool timeaxis: show times on the x axis
        :param str xlabel: label of the x axis
        :param bool showx: show the x axis labels
        :param bool yticks: tick positions of the y axis (None: automatic)
        """
        cv = self.cv
        for v in nice_ticks(*sorted(self.yl)) if yticks else ():
            y = self.Y(v)
            cv.create_line(self.px0, y, self.px1, y, fill=GRIDCOL)
            cv.create_text(
                self.px0 - 4, y, text="%g" % round(v, 10), anchor="e", font=FONT
            )
        if timeaxis:
            ticks, step = time_ticks(*self.xl)
            labels = [(v, tlabel(v, step)) for v in ticks]
        else:
            labels = [(v, "%g" % round(v, 10)) for v in nice_ticks(*self.xl)]
        for v, lab in labels:
            x = self.X(v)
            cv.create_line(x, self.py0, x, self.py1, fill=GRIDCOL)
            if showx:
                cv.create_text(x, self.py1 + 3, text=lab, anchor="n", font=FONT)
        cv.create_rectangle(self.px0, self.py0, self.px1, self.py1, outline=AXCOL)
        if ylabel:
            cv.create_text(
                self.px0 + 4,
                self.py0 + 3,
                text=ylabel,
                anchor="nw",
                font=FONT,
                fill=AXCOL,
            )
        if xlabel:
            cv.create_text(
                self.px1 - 4,
                self.py1 - 3,
                text=xlabel,
                anchor="se",
                font=FONT,
                fill=AXCOL,
            )

    def marks(self, xs, ys, cols, size=2):
        """
        Draw point marks.

        :param list xs: x values
        :param list ys: y values
        :param list cols: colors of the points
        :param int size: size of the marks (pixel)
        """
        cv = self.cv
        x0, x1 = sorted(self.xl)
        y0, y1 = sorted(self.yl)
        for x, y, c in zip(xs, ys, cols):
            if not (x0 <= x <= x1 and y0 <= y <= y1):
                continue
            px, py = self.X(x), self.Y(y)
            cv.create_rectangle(
                px - size, py - size, px + size, py + size, fill=c, outline=c
            )

    def line(self, xs, ys, col, maxgap=None, width=1):
        """
        Draw a line.

        :param list xs: x values
        :param list ys: y values
        :param str col: color
        :param maxgap: largest gap that is joined by the line (None: no limit)
        :type maxgap: float or None
        :param int width: line width (pixel)
        """
        pts = []
        prev = None
        for x, y in zip(xs, ys):
            if (
                maxgap is not None
                and prev is not None
                and x - prev > maxgap
                and len(pts) > 2
            ):
                self.cv.create_line(*pts, fill=col, width=width)
                pts = []
            elif maxgap is not None and prev is not None and x - prev > maxgap:
                pts = []
            pts += [self.X(x), self.Y(y)]
            prev = x
        if len(pts) >= 4:
            self.cv.create_line(*pts, fill=col, width=width)


def _range(vals, pad=0.05, minspan=1e-3):
    vals = [v for v in vals if math.isfinite(v)]
    if not vals:
        return (-1.0, 1.0)
    lo, hi = min(vals), max(vals)
    span = max(hi - lo, minspan)
    c = (lo + hi) / 2
    return (c - span * (0.5 + pad), c + span * (0.5 + pad))


def syscol(sat):
    """
    Color of a satellite system.

    :param int sat: satellite number
    :return: color
    :rtype: str
    """
    return SYSCOL.get(satsys(sat)[0], "#000000")


class RTKPLOTDialog(ToplevelDialog):
    """
    RTKPLOT window.

    :param App app: launcher application
    :param args: positional arguments
    :param files: file paths
    :type files: list or None
    :param kwargs: keyword arguments
    """

    def __init__(self, app, *args, files=None, **kwargs):
        super().__init__(app, DLG_RTKPLOT, *args, resizable=True, **kwargs)
        self._ptype = StringVar(value=PLOTTYPES[0])
        self._qflag = StringVar(value=QNAMES[0])
        self._origin = StringVar(value=ORIGINS[0])
        self._freq = StringVar(value=FREQS[0])
        self._showstats = IntVar(value=1)
        self._elmask = StringVar(value="0")
        self.sol = None
        self.obsdata = None
        self._solfiles = []
        self._obsfiles = []
        self._navfiles = []
        self._view = {}  # plot type -> (xl, yl) overrides
        self._panels = []
        self._drag = None
        self._body()
        self._load_config()
        self._finalise()
        if files:
            self.open_files(files=files)
        else:
            self.redraw()
            self.set_status_label("Open a solution or observation file", INFOCOL)

    # widgets ------------------------------------------------------------
    def _body(self):
        c = self.container
        tbar = Frame(c)
        tbar.grid(column=0, row=0, sticky=EW)
        Button(
            tbar,
            image=self.img_load,
            width=40,
            height=26,
            cursor=CLICK_CURSOR,
            command=lambda: self._on_open_sol(),
        ).grid(column=0, row=0, padx=2)
        Label(tbar, text="Solution").grid(column=0, row=1)
        Button(
            tbar,
            image=self.img_load,
            width=40,
            height=26,
            cursor=CLICK_CURSOR,
            command=lambda: self._on_open_obs(),
        ).grid(column=1, row=0, padx=2)
        Label(tbar, text="Obs/Nav").grid(column=1, row=1)
        for col, (lbl, var, vals, w) in enumerate(
            (
                ("Plot", self._ptype, PLOTTYPES, 10),
                ("Quality", self._qflag, QNAMES, 10),
                ("Origin", self._origin, ORIGINS, 18),
                ("Freq", self._freq, FREQS, 7),
            ),
            2,
        ):
            cb = Combobox(tbar, textvariable=var, values=vals, width=w, state=READONLY)
            cb.grid(column=col, row=0, padx=3)
            cb.bind("<<ComboboxSelected>>", lambda e: self._on_change())
            Label(tbar, text=lbl).grid(column=col, row=1)
            if var is self._freq:
                self._cmb_freq = cb
        Checkbutton(
            tbar, text="Stats", variable=self._showstats, command=lambda: self.redraw()
        ).grid(column=6, row=0, padx=3)
        Button(
            tbar,
            image=self.img_pending,
            width=40,
            height=26,
            cursor=CLICK_CURSOR,
            command=lambda: self._on_fit(),
        ).grid(column=7, row=0, padx=2)
        Label(tbar, text="Fit").grid(column=7, row=1)
        self.canvas = Canvas(c, width=900, height=600, bg=BG, highlightthickness=0)
        self.canvas.grid(column=0, row=1, sticky=NSEW)
        self._lbl_pos = Label(c, anchor=W, font=FONT)
        self._lbl_pos.grid(column=0, row=2, sticky=EW)
        c.grid_columnconfigure(0, weight=1)
        c.grid_rowconfigure(1, weight=1)
        cv = self.canvas
        cv.bind("<Configure>", lambda e: self.redraw())
        cv.bind("<MouseWheel>", self._on_wheel)
        cv.bind("<Button-4>", lambda e: self._zoom(e, 0.8))
        cv.bind("<Button-5>", lambda e: self._zoom(e, 1.25))
        cv.bind("<ButtonPress-1>", self._on_press)
        cv.bind("<B1-Motion>", self._on_drag)
        cv.bind("<Motion>", self._on_motion)

    # file handling ------------------------------------------------------------
    def open_files(self, files=(), obsfiles=(), navfiles=()):
        """
        Open solution files, observation files and navigation files.

        :param list files: file paths
        :param tuple obsfiles: observation file paths
        :param tuple navfiles: navigation file paths
        """
        if files:
            self._solfiles = [f for f in files if f]
            self.sol = SolData(self._solfiles)
            self.sol.update_origin(ORIGINS.index(self._origin.get()))
            if not self.sol.ok:
                self.set_status_label(f"No solution data: {', '.join(files)}", ERRCOL)
            else:
                self.set_status_label(
                    f"{os.path.basename(self._solfiles[0])}: {self.sol.n} solutions",
                    OKCOL,
                )
                if self._ptype.get() in OBSPLOTS:
                    self._ptype.set(SOLPLOTS[0])
        if obsfiles:
            self._obsfiles, self._navfiles = list(obsfiles), list(navfiles)
            try:
                el = float(self._elmask.get()) * D2R
            except ValueError:
                el = 0.0
            self.logger.info("reading obs %s, nav %s", self._obsfiles, self._navfiles)
            self.set_status_label(
                f"Reading {os.path.basename(obsfiles[0])} ...", INFOCOL
            )
            self.update_idletasks()
            try:
                self.obsdata = ObsData(self._obsfiles, self._navfiles, elmask=el)
            except Exception as err:  # pylint: disable=broad-exception-caught
                self.logger.exception("error reading obs/nav files")
                self.obsdata = None
                self._update_freqs()
                self.set_status_label(
                    f"Error reading obs/nav: {type(err).__name__}: {err} "
                    "(details in ~/.pyrtklib/pyrtklib.log)",
                    ERRCOL,
                )
                self.redraw()
                return
            self._update_freqs()
            d = self.obsdata
            nvis = sum(1 for _, el_ in d.azel if el_ > 0.0)
            self.logger.info(
                "obs: %d records, %d epochs; nav: %d eph, %d geph, %d seph; "
                "receiver pos %s; %d records with az/el",
                d.n,
                len(d.epochs),
                d.nav.n,
                d.nav.ng,
                d.nav.ns,
                [round(x, 1) for x in d.rr[:3]],
                nvis,
            )
            msg = f"{os.path.basename(obsfiles[0])}: {d.n} obs, {len(d.epochs)} epochs"
            if not self._navfiles:
                msg += ", no nav file (no elevations)"
            elif nvis == 0:
                msg += ", no satellite positions (check the nav file)"
            self.set_status_label(msg, OKCOL if d.n > 0 else ERRCOL)
            if self._ptype.get() in SOLPLOTS and self.sol is None:
                self._ptype.set(OBSPLOTS[0])
        self._view.clear()
        self._save_config()
        self.redraw()

    def _update_freqs(self):
        """List the frequencies, then the signals in the observation data."""
        codes = self.obsdata.codes() if self.obsdata is not None else []
        self._cmb_freq["values"] = (*FREQS, *codes)
        if self._freq.get() not in self._cmb_freq["values"]:
            self._freq.set(FREQS[0])

    def _on_open_sol(self):
        paths = filedialog.askopenfilenames(
            parent=self,
            title="Open Solution",
            initialdir=(
                os.path.dirname(self._solfiles[0]) if self._solfiles else os.getcwd()
            ),
            filetypes=(("Solution", "*.pos *.nmea *.txt *.ubx.pos"), ("All", "*.*")),
        )
        if paths:
            self.open_files(files=[os.path.normpath(p) for p in paths])

    def _on_open_obs(self):
        obs = filedialog.askopenfilenames(
            parent=self,
            title="Open RINEX OBS",
            filetypes=(("RINEX OBS", "*.obs *.*o *.rnx"), ("All", "*.*")),
        )
        if not obs:
            return
        nav = filedialog.askopenfilenames(
            parent=self,
            title="Open RINEX NAV (cancel to search beside OBS)",
            filetypes=(("RINEX NAV", "*.nav *.*n *.*g *.*p *.rnx"), ("All", "*.*")),
        )
        if not nav:
            base = os.path.splitext(obs[0])[0]
            nav = [
                base + e
                for e in (".nav", ".gnav", ".hnav", ".lnav", ".cnav")
                if os.path.exists(base + e)
            ]
            if not nav and obs[0][-1:].lower() == "o":
                cand = obs[0][:-1] + ("n" if obs[0][-1] == "o" else "N")
                nav = [cand] if os.path.exists(cand) else []
        self.open_files(
            obsfiles=[os.path.normpath(p) for p in obs],
            navfiles=[os.path.normpath(p) for p in nav],
        )

    # events -------------------------------------------------------------------
    def _on_change(self):
        if self.sol is not None:
            self.sol.update_origin(ORIGINS.index(self._origin.get()))
        self._view.pop(self._ptype.get(), None)
        self._save_config()
        self.redraw()

    def _on_fit(self):
        self._view.pop(self._ptype.get(), None)
        self.redraw()

    def _panel_at(self, px, py):
        for k, p in enumerate(self._panels):
            if p.inside(px, py):
                return k, p
        return None, None

    def _on_wheel(self, e):
        self._zoom(e, 0.8 if e.delta > 0 else 1.25)

    def _zoom(self, e, f):
        _, p = self._panel_at(e.x, e.y)
        if p is None:
            return
        xl, yl = p.xl, p.yl
        x = xl[0] + (e.x - p.px0) / (p.px1 - p.px0) * (xl[1] - xl[0])
        y = yl[1] - (e.y - p.py0) / (p.py1 - p.py0) * (yl[1] - yl[0])
        nxl = (x - (x - xl[0]) * f, x + (xl[1] - x) * f)
        if self._ptype.get() in ("Gnd Trk", "Skyplot"):
            nyl = (y - (y - yl[0]) * f, y + (yl[1] - y) * f)
            self._view[self._ptype.get()] = (nxl, nyl)
        else:
            old = self._view.get(self._ptype.get(), (None, {}))
            self._view[self._ptype.get()] = (
                nxl,
                old[1] if isinstance(old[1], dict) else {},
            )
        self.redraw()

    def _on_press(self, e):
        _, p = self._panel_at(e.x, e.y)
        self._drag = (e.x, e.y, p.xl, p.yl, p) if p is not None else None

    def _on_drag(self, e):
        if self._drag is None:
            return
        x0, y0, xl, yl, p = self._drag
        dx = (e.x - x0) / (p.px1 - p.px0) * (xl[1] - xl[0])
        dy = (e.y - y0) / (p.py1 - p.py0) * (yl[1] - yl[0])
        nxl = (xl[0] - dx, xl[1] - dx)
        if self._ptype.get() in ("Gnd Trk", "Skyplot"):
            self._view[self._ptype.get()] = (nxl, (yl[0] + dy, yl[1] + dy))
        else:
            self._view[self._ptype.get()] = (nxl, {})
        self.redraw()

    def _on_motion(self, e):
        _, p = self._panel_at(e.x, e.y)
        if p is None:
            self._lbl_pos["text"] = ""
            return
        x = p.xl[0] + (e.x - p.px0) / (p.px1 - p.px0) * (p.xl[1] - p.xl[0])
        y = p.yl[1] - (e.y - p.py0) / (p.py1 - p.py0) * (p.yl[1] - p.yl[0])
        if self._ptype.get() in ("Gnd Trk",):
            self._lbl_pos["text"] = f"E: {x:.4f} m  N: {y:.4f} m"
        elif self._ptype.get() in ("Skyplot",):
            az = math.degrees(math.atan2(x, y)) % 360.0
            el = 90.0 * (1.0 - min(1.0, math.hypot(x, y)))
            self._lbl_pos["text"] = f"Az: {az:.1f}  El: {el:.1f} deg"
        elif self._ptype.get() in ("Resid-EL", "SNR-EL"):
            self._lbl_pos["text"] = f"El: {x:.1f} deg  {y:.4f}"
        elif _T0 is not None:
            t = timeadd(_T0, x)
            self._lbl_pos["text"] = f"{time2str(t, 1)} GPST  {y:.4f}"

    # drawing ------------------------------------------------------------------
    def redraw(self):
        """Draw the plot again."""
        global _T0  # pylint: disable=global-statement
        cv = self.canvas
        cv.delete("all")
        self._panels = []
        w, h = max(cv.winfo_width(), 200), max(cv.winfo_height(), 150)
        ptype = self._ptype.get()
        qflag = QNAMES.index(self._qflag.get())
        src = self.sol if ptype in SOLPLOTS else self.obsdata
        if src is None or src.n <= 0:
            if ptype in SOLPLOTS and self.obsdata is not None:
                msg = (
                    f"no solution data for {ptype}: open a solution (.pos) file,\n"
                    f"or choose an observation plot ({', '.join(OBSPLOTS)})"
                )
            elif ptype in OBSPLOTS and self.sol is not None:
                msg = (
                    f"no observation data for {ptype}: open an obs/nav file,\n"
                    f"or choose a solution plot ({', '.join(SOLPLOTS)})"
                )
            else:
                msg = "no data"
            cv.create_text(w / 2, h / 2, text=msg, fill=AXCOL, justify="center")
            return
        if ptype in SOLPLOTS:
            first = next(self.sol.sols())
            _T0 = first.time
        else:
            _T0 = self.obsdata.obs.data[0].time
        tow, week = time2gpst(_T0)
        title = f"{ptype}   {time2str(_T0, 0)} GPST (week {week} {tow:.0f} s)"
        if ptype in SOLPLOTS and self._solfiles:
            title += "   " + os.path.basename(self._solfiles[0])
        elif ptype in OBSPLOTS and self._obsfiles:
            title += "   " + os.path.basename(self._obsfiles[0])
        cv.create_text(MARGIN_L, 4, text=title, anchor="nw", font=FONT)
        try:
            getattr(
                self,
                "_draw_"
                + ptype.lower().replace(" ", "").replace("/", "_").replace("-", "_"),
            )(w, h, qflag)
        except Exception as err:  # pylint: disable=broad-exception-caught
            self.logger.exception("plot error")
            self.set_status_label(f"Plot error: {err}", ERRCOL)

    def _stacked(self, w, h, n):
        ph = (h - MARGIN_T - MARGIN_B) / n
        out = []
        for k in range(n):
            p = Panel(
                self.canvas,
                MARGIN_L,
                MARGIN_T + k * ph + 2,
                w - MARGIN_R,
                MARGIN_T + (k + 1) * ph - 6,
            )
            out.append(p)
        self._panels = out
        return out

    def _xlim(self, ts):
        v = self._view.get(self._ptype.get())
        if v is not None:
            return v[0]
        return _range(ts, pad=0.02)

    def _time_series(self, w, h, pos, labels, units, qcolor=True):
        ts = [tsec(t) for t in pos.t]
        xl = self._xlim(ts)
        panels = self._stacked(w, h, 3)
        cols = [
            QCOLOR[q] if qcolor and 0 <= q < len(QCOLOR) else "#000000" for q in pos.q
        ]
        for k, (p, vals) in enumerate(zip(panels, (pos.x, pos.y, pos.z))):
            sel = [v for t, v in zip(ts, vals) if xl[0] <= t <= xl[1]]
            p.set(xl, _range(sel))
            p.frame(f"{labels[k]} ({units})", showx=k == 2)
            p.marks(ts, vals, cols)
            if self._showstats.get() and sel:
                n = len(sel)
                ave = sum(sel) / n
                std = (
                    math.sqrt(sum((v - ave) ** 2 for v in sel) / (n - 1))
                    if n > 1
                    else 0.0
                )
                rms = math.sqrt(sum(v * v for v in sel) / n)
                self.canvas.create_text(
                    p.px1 - 4,
                    p.py0 + 3,
                    anchor="ne",
                    font=FONT,
                    text=f"AVE={ave:.4f} STD={std:.4f} RMS={rms:.4f}",
                )
        self._legend_q(pos.q)

    def _legend_q(self, qs):
        present = sorted(set(qs))
        x = self.canvas.winfo_width() - MARGIN_R
        for q in reversed(present):
            lab = QNAMES[q].split(":")[-1] if 0 < q < len(QNAMES) else str(q)
            t = self.canvas.create_text(
                x,
                4,
                text=lab,
                anchor="ne",
                font=FONT,
                fill=QCOLOR[q] if q < len(QCOLOR) else "#000",
            )
            x = self.canvas.bbox(t)[0] - 8

    def _draw_gndtrk(self, w, h, qflag):
        pos = self.sol.positions(qflag)
        size = min(w - MARGIN_L - MARGIN_R, h - MARGIN_T - MARGIN_B)
        cx = MARGIN_L + (w - MARGIN_L - MARGIN_R - size) / 2
        p = Panel(self.canvas, cx, MARGIN_T, cx + size, MARGIN_T + size)
        self._panels = [p]
        v = self._view.get("Gnd Trk")
        if v is None:
            xl, yl = _range(pos.x), _range(pos.y)
            half = max(xl[1] - xl[0], yl[1] - yl[0]) / 2
            cxv, cyv = sum(xl) / 2, sum(yl) / 2
            xl, yl = (cxv - half, cxv + half), (cyv - half, cyv + half)
        else:
            xl, yl = v
        p.set(xl, yl)
        p.frame("N (m)", timeaxis=False, xlabel="E (m)")
        p.marks(pos.x, pos.y, [QCOLOR[q] if q < len(QCOLOR) else "#000" for q in pos.q])
        if self._showstats.get() and pos.n:
            st = SolData.stats(pos)
            self.canvas.create_text(
                p.px1 - 4,
                p.py0 + 3,
                anchor="ne",
                font=FONT,
                text="STD E=%.4f N=%.4f U=%.4f m  N=%d"
                % (st[0][1], st[1][1], st[2][1], pos.n),
            )
        self._legend_q(pos.q)

    def _draw_position(self, w, h, qflag):
        self._time_series(w, h, self.sol.positions(qflag, 0), ("E", "N", "U"), "m")

    def _draw_velocity(self, w, h, qflag):
        self._time_series(
            w, h, self.sol.positions(qflag, 1), ("Vel E", "Vel N", "Vel U"), "m/s"
        )

    def _draw_accel(self, w, h, qflag):
        self._time_series(
            w, h, self.sol.positions(qflag, 2), ("Acc E", "Acc N", "Acc U"), "m/s2"
        )

    def _draw_nsat(self, w, h, qflag):
        self._time_series(
            w,
            h,
            self.sol.nsat(qflag),
            ("# of Valid Sat", "Age of Diff (s)", "Ratio Factor"),
            "",
        )

    def _resid(self, w, h):
        """residuals of the selected frequency, or None after showing why not"""
        freq = self._freq.get()
        if freq not in FREQS:
            self.canvas.create_text(
                w / 2,
                h / 2,
                text=f"no residuals for signal {freq}: choose a frequency "
                f"({', '.join(FREQS)})",
            )
            return None
        res = self.sol.residuals(FREQS.index(freq) + 1)
        if not res:
            self.canvas.create_text(w / 2, h / 2, text="no residuals (.pos.stat, -y 2)")
            return None
        return res

    def _draw_resid(self, w, h, qflag):
        del qflag
        res = self._resid(w, h)
        if res is None:
            return
        ts = [tsec(r[0]) for r in res]
        xl = self._xlim(ts)
        panels = self._stacked(w, h, 3)
        cols = [syscol(r[1]) for r in res]
        for k, (p, idx, lab) in enumerate(
            zip(
                panels,
                (3, 4, 2),
                (
                    "Pseudorange Residuals (m)",
                    "Carrier-Phase Residuals (m)",
                    "Elevation (deg)",
                ),
            )
        ):
            vals = [r[idx] * (R2D if idx == 2 else 1.0) for r in res]
            sel = [v for t, v in zip(ts, vals) if xl[0] <= t <= xl[1]]
            p.set(xl, (0.0, 90.0) if idx == 2 else _range(sel))
            p.frame(lab, showx=k == 2)
            p.marks(ts, vals, cols, size=1)
        self._legend_sys()

    def _draw_resid_el(self, w, h, qflag):
        del qflag
        res = self._resid(w, h)
        if res is None:
            return
        panels = self._stacked(w, h, 2)
        els = [r[2] * R2D for r in res]
        cols = [syscol(r[1]) for r in res]
        for k, (p, idx, lab) in enumerate(
            zip(
                panels,
                (3, 4),
                ("Pseudorange Residuals (m)", "Carrier-Phase Residuals (m)"),
            )
        ):
            vals = [r[idx] for r in res]
            p.set((0.0, 90.0), _range(vals))
            p.frame(
                lab,
                timeaxis=False,
                xlabel="Elevation (deg)" if k == 1 else "",
                showx=k == 1,
            )
            p.marks(els, vals, cols, size=1)
        self._legend_sys()

    def _legend_sys(self):
        x = self.canvas.winfo_width() - MARGIN_R
        for sys_, name in (
            (SYS_IRN, "IRN"),
            (SYS_CMP, "BDS"),
            (SYS_QZS, "QZS"),
            (SYS_GAL, "GAL"),
            (SYS_GLO, "GLO"),
            (SYS_GPS, "GPS"),
        ):
            t = self.canvas.create_text(
                x, 4, text=name, anchor="ne", font=FONT, fill=SYSCOL[sys_]
            )
            x = self.canvas.bbox(t)[0] - 8

    # observation plots ------------------------------------------------------
    def _draw_satvis(self, w, h, qflag):
        del qflag
        od = self.obsdata
        sats = sorted({d.sat for d, _, _ in od.records()})
        ts_all = [tsec(od.obs.data[i].time) for i, _ in od.epochs]
        xl = self._xlim(ts_all)
        p = Panel(self.canvas, MARGIN_L, MARGIN_T, w - MARGIN_R, h - MARGIN_B)
        self._panels = [p]
        p.set(xl, (len(sats) + 0.5, 0.5))
        p.frame("", showx=True, yticks=False)
        cv = self.canvas
        row = {s: k + 1 for k, s in enumerate(sats)}
        step = max(1, len(sats) // 40 + 1)
        for s, k in row.items():
            if (k - 1) % step == 0:
                cv.create_text(
                    p.px0 - 4, p.Y(k), text=satno2id(s), anchor="e", font=FONT
                )
        dt = min((b - a for a, b in zip(ts_all, ts_all[1:]) if b > a), default=1.0)
        half = max(1.0, (p.X(xl[0] + dt) - p.X(xl[0])) / 2)
        hh = max(1.0, min(4.0, (p.py1 - p.py0) / max(len(sats), 1) / 3))
        for d, _, el in od.records():
            t = tsec(d.time)
            if not xl[0] <= t <= xl[1]:
                continue
            nf = sum(1 for f in range(NSIG) if d.L[f] != 0.0 or d.P[f] != 0.0)
            col = syscol(d.sat) if nf >= 2 else "#A0A0A0"
            x, y = p.X(t), p.Y(row[d.sat])
            cv.create_rectangle(
                x - half, y - hh, x + half, y + hh, fill=col, outline=""
            )
            if any(d.LLI[f] & 1 for f in range(NSIG)):
                cv.create_line(x, y - hh - 2, x, y + hh + 2, fill="#FF0000")
            del el
        self._legend_sys()

    def _draw_skyplot(self, w, h, qflag):
        del qflag
        od = self.obsdata
        size = min(w - MARGIN_L - MARGIN_R, h - MARGIN_T - MARGIN_B)
        cx = MARGIN_L + (w - MARGIN_L - MARGIN_R - size) / 2
        p = Panel(self.canvas, cx, MARGIN_T, cx + size, MARGIN_T + size)
        self._panels = [p]
        v = self._view.get("Skyplot")
        p.set(*(v if v else ((-1.05, 1.05), (-1.05, 1.05))))
        cv = self.canvas
        for el in (0, 30, 60):
            r = 1.0 - el / 90.0
            cv.create_oval(
                p.X(-r), p.Y(r), p.X(r), p.Y(-r), outline=GRIDCOL if el else AXCOL
            )
        for az in range(0, 360, 30):
            a = az * D2R
            cv.create_line(
                p.X(0), p.Y(0), p.X(math.sin(a)), p.Y(math.cos(a)), fill=GRIDCOL
            )
            lab = {0: "N", 90: "E", 180: "S", 270: "W"}.get(az, str(az))
            cv.create_text(
                p.X(1.04 * math.sin(a)), p.Y(1.04 * math.cos(a)), text=lab, font=FONT
            )
        last = {}
        for d, az, el in od.records():
            if el <= 0.0:
                continue
            r = 1.0 - el * R2D / 90.0
            x, y = r * math.sin(az), r * math.cos(az)
            px, py = p.X(x), p.Y(y)
            col = syscol(d.sat)
            cv.create_rectangle(px - 1, py - 1, px + 1, py + 1, fill=col, outline=col)
            last[d.sat] = (px, py)
        for sat, (px, py) in last.items():
            cv.create_text(
                px + 3, py, text=satno2id(sat), anchor="w", font=FONT, fill=syscol(sat)
            )
        self._legend_sys()

    def _draw_dop_nsat(self, w, h, qflag):
        del qflag
        try:
            el = float(self._elmask.get()) * D2R
        except ValueError:
            el = 0.0
        dop = self.obsdata.dop(el)
        ts = [tsec(d[0]) for d in dop]
        xl = self._xlim(ts)
        p1, p2 = self._stacked(w, h, 2)  # pylint: disable=unbalanced-tuple-unpacking
        p1.set(xl, _range([d[1] for d in dop] + [0]))
        p1.frame("# of Satellites", showx=False)
        p1.line(ts, [d[1] for d in dop], "#008000", maxgap=120)
        vals = [v for d in dop for v in d[2:] if 0 < v < 30]
        p2.set(xl, (0.0, max(vals + [1.0]) * 1.1))
        p2.frame("DOP (EL>=%.0f deg)" % (el * R2D))
        x = p2.px1 - 4
        doplines = (
            ("GDOP", "#000000"),
            ("PDOP", "#FF0000"),
            ("HDOP", "#008000"),
            ("VDOP", "#0000FF"),
        )
        for k, (lab, col) in reversed(list(enumerate(doplines))):
            ys = [d[2 + k] if d[2 + k] > 0 else float("nan") for d in dop]
            pts_t = [t for t, y in zip(ts, ys) if not math.isnan(y)]
            pts_y = [y for y in ys if not math.isnan(y)]
            p2.line(pts_t, pts_y, col, maxgap=120)
            t = self.canvas.create_text(
                x, p2.py0 + 3, text=lab, anchor="ne", font=FONT, fill=col
            )
            x = self.canvas.bbox(t)[0] - 6

    def _snr_points(self):
        freq = self._freq.get()
        return [
            (tsec(t), sat, el * R2D, snr)
            for t, sat, el, snr in self.obsdata.snr(
                FREQS.index(freq) if freq in FREQS else freq
            )
        ]

    def _draw_snr(self, w, h, qflag):
        del qflag
        pts = self._snr_points()
        ts = [p[0] for p in pts]
        xl = self._xlim(ts or [0.0, 1.0])
        p1, p2 = self._stacked(w, h, 2)  # pylint: disable=unbalanced-tuple-unpacking
        p1.set(xl, (10.0, 60.0))
        p1.frame(f"SNR {self._freq.get()} (dBHz)", showx=False)
        p1.marks(ts, [p[3] for p in pts], [syscol(p[1]) for p in pts], size=1)
        p2.set(xl, (0.0, 90.0))
        p2.frame("Elevation (deg)")
        p2.marks(ts, [p[2] for p in pts], [syscol(p[1]) for p in pts], size=1)
        self._legend_sys()

    def _draw_snr_el(self, w, h, qflag):
        del qflag
        pts = [p for p in self._snr_points() if p[2] > 0.0]
        p = Panel(self.canvas, MARGIN_L, MARGIN_T, w - MARGIN_R, h - MARGIN_B)
        self._panels = [p]
        p.set((0.0, 90.0), (10.0, 60.0))
        p.frame(
            f"SNR {self._freq.get()} (dBHz)", timeaxis=False, xlabel="Elevation (deg)"
        )
        p.marks(
            [q[2] for q in pts],
            [q[3] for q in pts],
            [syscol(q[1]) for q in pts],
            size=1,
        )
        self._legend_sys()

    # configuration --------------------------------------------------------
    def _load_config(self):
        try:
            with open(CONFIGFILE, encoding="utf-8") as f:
                cfg = json.load(f)
        except (OSError, ValueError):
            return
        for key, var in (
            ("ptype", self._ptype),
            ("qflag", self._qflag),
            ("origin", self._origin),
            ("freq", self._freq),
            ("showstats", self._showstats),
        ):
            if key in cfg:
                var.set(cfg[key])
        freq = OLDFREQS.get(self._freq.get(), self._freq.get())
        self._freq.set(freq if freq in FREQS else FREQS[0])

    def _save_config(self):
        cfg = {
            "ptype": self._ptype.get(),
            "qflag": self._qflag.get(),
            "origin": self._origin.get(),
            "freq": self._freq.get(),
            "showstats": self._showstats.get(),
        }
        try:
            os.makedirs(CONFIGDIR, exist_ok=True)
            with open(CONFIGFILE, "w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=2)
        except OSError:
            pass

    def set_plot(self, ptype):
        """
        Select a plot type by name (for scripts and tests).

        :param str ptype: plot type name
        """
        self._ptype.set(ptype)
        self.redraw()


__all__ = ["RTKPLOTDialog"]
