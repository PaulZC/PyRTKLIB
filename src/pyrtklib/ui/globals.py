"""
globals.py

PyRTKLIB UI global constants (colours, icons, dialog names), following
the conventions of PyGPSClient's globals.py.

Icons in resources/ are taken from PyGPSClient (BSD 3-Clause, see
resources/LICENSE_PyGPSClient.txt), which in turn uses iconmonstr icons.
"""

import os
from pathlib import Path

DIRNAME = os.path.dirname(__file__)
APPNAME = "PyRTKLIB"
HOME = Path.home()
CONFIGDIR = os.path.join(HOME, ".pyrtklib")

BGCOL = "#3D3D3D"
FGCOL = "#FFFFFF"
ERRCOL = "#FA8072"
INFOCOL = "#5CACEE"
OKCOL = "#02B102"
CLICK_CURSOR = "hand2"
READONLY = "readonly"


def _res(name: str) -> str:
    return os.path.join(DIRNAME, "resources", name)


ICON_BLANK = _res("blank-1-24.png")
ICON_CANCEL = _res("iconmonstr-x-mark-9-24.png")
ICON_CONFIRMED = _res("iconmonstr-check-mark-8-24.png")
ICON_EXIT = _res("iconmonstr-door-6-24.png")
ICON_LOAD = _res("iconmonstr-folder-18-24.png")
ICON_SETTINGS = _res("iconmonstr-gear-2-24.png")
ICON_PLAY = _res("iconmonstr-media-control-48-24.png")
ICON_STOP = _res("iconmonstr-stop-1-24.png")
ICON_PENDING = _res("iconmonstr-time-6-24.png")
ICON_WARNING = _res("iconmonstr-warning-1-24.png")
ICON_INFO = _res("iconmonstr-info-lined-24.png")
ICON_SAVE = _res("iconmonstr-save-14-24.png")
ICON_REDRAW = _res("iconmonstr-refresh-lined-24.png")
ICON_POS = _res("iconmonstr-location-1-24.png")
ICON_NTRIP = _res("iconmonstr-antenna-4-24.png")
ICON_STREAM = _res("iconmonstr-transmit-10-24.png")
ICON_BINARY = _res("binary-1-24.png")
ICON_IMPORT = _res("iconmonstr-import-24.png")
ICON_UNDO = _res("iconmonstr-undo-24.png")

# dialog (tool window) names
DLG_RTKPLOT = "RTKPLOT"
DLG_RTKCONV = "RTKCONV"
DLG_RTKPOST = "RTKPOST"
DLG_RTKNAVI = "RTKNAVI"
DLG_STRSVR = "STRSVR"
DLG_RTKGET = "RTKGET"
DLG_NTRIP = "NTRIP BROWSER"
DLG_CONVOPT = "RTKCONV Options"
