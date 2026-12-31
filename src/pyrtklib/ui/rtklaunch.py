"""
rtklaunch.py

PyRTKLIB launcher (Python equivalent of RTKLIB's RTKLAUNCH): the main
application window, with one button per RTKLIB tool. Each tool opens in
its own Toplevel window, as PyGPSClient opens its dialogs.
"""

import traceback
from logging import getLogger
from tkinter import EW, NSEW, Button, E, Frame, Label, Tk, W

from PIL import Image, ImageTk

from pyrtklib import __version__
from pyrtklib.ui.globals import (
    APPNAME,
    CLICK_CURSOR,
    DLG_NTRIP,
    DLG_RTKCONV,
    DLG_RTKGET,
    DLG_RTKNAVI,
    DLG_RTKPLOT,
    DLG_RTKPOST,
    DLG_STRSVR,
    ERRCOL,
    ICON_BINARY,
    ICON_EXIT,
    ICON_IMPORT,
    ICON_NTRIP,
    ICON_PLAY,
    ICON_POS,
    ICON_REDRAW,
    ICON_STREAM,
    INFOCOL,
    OKCOL,
)
from pyrtklib.ui.rtkconv_dialog import RTKCONVDialog
from pyrtklib.ui.ntrip_dialog import NTRIPDialog
from pyrtklib.ui.rtkget_dialog import RTKGETDialog
from pyrtklib.ui.rtkplot_dialog import RTKPLOTDialog
from pyrtklib.ui.rtknavi_dialog import RTKNAVIDialog
from pyrtklib.ui.rtkpost_dialog import RTKPOSTDialog
from pyrtklib.ui.strsvr_dialog import STRSVRDialog

TOOLS = (
    (DLG_RTKPLOT, "Plot solutions and observation data", ICON_REDRAW, RTKPLOTDialog),
    (DLG_RTKCONV, "RINEX converter", ICON_BINARY, RTKCONVDialog),
    (DLG_RTKPOST, "Post-processing analysis", ICON_POS, RTKPOSTDialog),
    (DLG_RTKNAVI, "Real-time positioning", ICON_PLAY, RTKNAVIDialog),
    (DLG_STRSVR, "Stream server", ICON_STREAM, STRSVRDialog),
    (DLG_RTKGET, "GNSS data downloader", ICON_IMPORT, RTKGETDialog),
    (DLG_NTRIP, "NTRIP caster browser", ICON_NTRIP, NTRIPDialog),
)


class App(Tk):
    """PyRTKLIB launcher application."""

    def __init__(self, *args, **kwargs):
        """
        Constructor.

        :param str tool: optional tool name to open on start (e.g. "RTKCONV")
        """
        tool = kwargs.pop("tool", None)
        files = kwargs.pop("files", None)
        super().__init__(*args, **kwargs)
        self.logger = getLogger(APPNAME)
        self.title(f"{APPNAME} {__version__}")
        self.resizable(False, False)
        self.protocol("WM_DELETE_WINDOW", self.on_exit)
        self._dialogs = {}
        self._images = {}
        self._body()
        if tool:
            kw = {"files": list(files)} if files else {}
            self.after(10, lambda: self.start_dialog(tool.upper(), **kw))

    def _body(self):
        frm = Frame(self)
        frm.grid(column=0, row=0, sticky=NSEW, padx=5, pady=5)
        for row, (name, desc, icon, _) in enumerate(TOOLS):
            img = ImageTk.PhotoImage(Image.open(icon))
            self._images[name] = img
            Button(
                frm,
                image=img,
                width=45,
                height=35,
                cursor=CLICK_CURSOR,
                command=lambda n=name: self.start_dialog(n),
            ).grid(column=0, row=row, padx=3, pady=2)
            Button(
                frm,
                text=name,
                width=14,
                anchor=W,
                cursor=CLICK_CURSOR,
                command=lambda n=name: self.start_dialog(n),
            ).grid(column=1, row=row, sticky=EW, padx=3)
            Label(frm, text=desc, anchor=W).grid(column=2, row=row, sticky=W, padx=3)

        self._frm_status = Frame(self, borderwidth=2, relief="groove")
        self._frm_status.grid(column=0, row=1, sticky=EW)
        self._lbl_status = Label(
            self._frm_status,
            anchor=W,
            fg=INFOCOL,
            text="RTKLIB 2.5.1 (rtklibexplorer) Python port",
        )
        self._lbl_status.grid(column=0, row=0, sticky=EW)
        self._img_exit = ImageTk.PhotoImage(Image.open(ICON_EXIT))
        Button(
            self._frm_status,
            image=self._img_exit,
            width=45,
            fg=ERRCOL,
            command=self.on_exit,
            cursor=CLICK_CURSOR,
        ).grid(column=1, row=0, padx=4, sticky=E)
        self._frm_status.grid_columnconfigure(0, weight=1)

    def report_callback_exception(self, exc, val, tb):
        """
        Log an exception and show it in the status bar.

        Tk calls this for an exception in any button, menu or timer callback of any
        window. The traceback goes to the console and the log file.

        :param list exc: exception class
        :param list val: exception
        :param traceback tb: traceback
        """
        self.logger.error(
            "unhandled error in a window callback:\n%s",
            "".join(traceback.format_exception(exc, val, tb)),
        )
        self.set_status(
            f"Error: {exc.__name__}: {val} (details in ~/.pyrtklib/pyrtklib.log)",
            ERRCOL,
        )

    def set_status(self, msg: str, col: str = INFOCOL):
        """
        Set the message in the status bar of the launcher.

        :param str msg: message text
        :param str col: color
        """
        self._lbl_status.config(text=msg, fg=col)

    def start_dialog(self, name: str, **kwargs):
        """
        Open or raise a tool window.

        :param str name: name
        :param kwargs: arguments of the tool window, such as files
        :return: tool window
        :rtype: ToplevelDialog or None
        """
        cls = {n: c for n, _, _, c in TOOLS}.get(name)
        if cls is None:
            self.set_status(f"{name} is not yet ported to Python", ERRCOL)
            return None
        dlg = self._dialogs.get(name)
        if dlg is not None and dlg.winfo_exists():
            dlg.deiconify()
            dlg.lift()
            if kwargs and hasattr(dlg, "open_files"):
                dlg.open_files(**kwargs)
            return dlg
        dlg = cls(self, **kwargs)
        self._dialogs[name] = dlg
        self.set_status(f"{name} opened", OKCOL)
        return dlg

    def dialog_closed(self, name: str):
        """
        Forget a tool window that was closed.

        :param str name: name
        """
        self._dialogs.pop(name, None)

    def on_exit(self, *args, **kwargs):  # pylint: disable=unused-argument
        """
        Handle the exit button and the closing of the window.

        :param args: event arguments (unused)
        :param kwargs: event keyword arguments (unused)
        """
        for dlg in list(self._dialogs.values()):
            try:
                dlg.on_exit()
            except Exception:  # pylint: disable=broad-exception-caught
                self.logger.debug("error closing a tool window", exc_info=True)
        self.quit()
        self.destroy()
