"""
toplevel_dialog.py

Base class for PyRTKLIB tool windows, modelled on PyGPSClient's
ToplevelDialog: a Toplevel with a container frame for the tool's widgets
and a status bar holding a status label and an exit (door) button.

Subclasses build their widgets in self.container, then call
self._finalise().
"""

from logging import getLogger
from tkinter import EW, NSEW, Button, E, Frame, Label, TclError, Toplevel, W

from PIL import Image, ImageTk

from pyrtklib.ui.globals import (
    APPNAME,
    CLICK_CURSOR,
    ERRCOL,
    ICON_BLANK,
    ICON_CANCEL,
    ICON_CONFIRMED,
    ICON_EXIT,
    ICON_INFO,
    ICON_LOAD,
    ICON_PENDING,
    ICON_PLAY,
    ICON_SAVE,
    ICON_SETTINGS,
    ICON_STOP,
    ICON_WARNING,
    INFOCOL,
)


class ToplevelDialog(Toplevel):
    """Toplevel tool window with status bar."""

    def __init__(self, app, dlgname: str, *args, resizable: bool = False, **kwargs):
        """
        Constructor.

        :param app: reference to the launcher application (Tk root)
        :param str dlgname: dialog name (window title and registry key)
        :param bool resizable: whether window is resizable
        """
        self.__app = app
        self._dlgname = dlgname
        self.logger = getLogger(f"{APPNAME}.{dlgname}")
        super().__init__(app, *args, **kwargs)
        self.title(dlgname)
        self.resizable(resizable, resizable)
        self.protocol("WM_DELETE_WINDOW", self.on_exit)

        self.img_none = ImageTk.PhotoImage(Image.open(ICON_BLANK))
        self.img_cancel = ImageTk.PhotoImage(Image.open(ICON_CANCEL))
        self.img_confirmed = ImageTk.PhotoImage(Image.open(ICON_CONFIRMED))
        self.img_exit = ImageTk.PhotoImage(Image.open(ICON_EXIT))
        self.img_load = ImageTk.PhotoImage(Image.open(ICON_LOAD))
        self.img_settings = ImageTk.PhotoImage(Image.open(ICON_SETTINGS))
        self.img_play = ImageTk.PhotoImage(Image.open(ICON_PLAY))
        self.img_stop = ImageTk.PhotoImage(Image.open(ICON_STOP))
        self.img_pending = ImageTk.PhotoImage(Image.open(ICON_PENDING))
        self.img_warn = ImageTk.PhotoImage(Image.open(ICON_WARNING))
        self.img_info = ImageTk.PhotoImage(Image.open(ICON_INFO))
        self.img_save = ImageTk.PhotoImage(Image.open(ICON_SAVE))

        self._frm_container = Frame(self)
        self._frm_container.grid(column=0, row=0, sticky=NSEW, padx=3, pady=3)
        self._frm_status = Frame(self, borderwidth=2, relief="groove")
        self._lbl_status = Label(self._frm_status, anchor=W)
        self._btn_exit = Button(
            self._frm_status,
            image=self.img_exit,
            width=45,
            fg=ERRCOL,
            command=self.on_exit,
            cursor=CLICK_CURSOR,
        )
        self._frm_status.grid(column=0, row=2, sticky=EW)
        self._lbl_status.grid(column=0, row=0, sticky=EW)
        self._btn_exit.grid(column=1, row=0, padx=4, sticky=E)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._frm_status.grid_columnconfigure(0, weight=1)

    @property
    def app(self):
        """
        Launcher application.

        :return: launcher
        :rtype: App
        """
        return self.__app

    @property
    def container(self) -> Frame:
        """
        Container frame for the widgets of the tool.

        :return: frame
        :rtype: Frame
        """
        return self._frm_container

    def _finalise(self):
        """Finalise layout after child widgets are created."""
        self.update_idletasks()

    def set_status_label(self, msg: str, col: str = INFOCOL):
        """
        Set status bar message.

        :param str msg: message
        :param str col: colour
        """
        try:
            if len(msg) > 100:
                msg = "..." + msg[-100:]
            self._lbl_status["text"] = msg
            self._lbl_status["fg"] = col
        except TclError:
            pass

    def on_exit(self, *args, **kwargs):  # pylint: disable=unused-argument
        """
        Handle the exit button and the closing of the window.

        :param args: event arguments (unused)
        :param kwargs: event keyword arguments (unused)
        """
        try:
            self.__app.dialog_closed(self._dlgname)
        except AttributeError:
            pass
        self.destroy()
