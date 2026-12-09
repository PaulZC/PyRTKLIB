"""
PyRTKLIB entry point.

    python -m pyrtklib                          # launcher (RTKLAUNCH)
    python -m pyrtklib --tool RTKPOST           # open one tool window directly
    python -m pyrtklib --tool RTKPLOT a.pos     # RTKPLOT with solution file(s)
    python -m pyrtklib <command> [args...]      # command line tools:

        convert   RTCM 3 to RINEX (RTKCONV defaults)   = pyrtklib.rtkconv_cli
        rnx2rtkp  post-processing positioning          = pyrtklib.rnx2rtkp_cli

    Run a command with -h (rnx2rtkp: -?) for its options.
"""

import argparse
import importlib
import logging
import logging.handlers
import os
import sys

COMMANDS = {
    "convert": "pyrtklib.rtkconv_cli",
    "rtkconv": "pyrtklib.rtkconv_cli",
    "rnx2rtkp": "pyrtklib.rnx2rtkp_cli",
    "convbin": "pyrtklib.convbin_cli",
    "str2str": "pyrtklib.str2str_cli",
    "rtkrcv": "pyrtklib.rtkrcv_cli",
    "pos2kml": "pyrtklib.pos2kml_cli",
    "rtkget": "pyrtklib.rtkget_cli",
}


def setup_logging(level=logging.INFO, logfile=None):
    """
    Send log messages to the console and to a log file (by default
    ~/.pyrtklib/pyrtklib.log, rotated at 1 MB, 3 old copies kept).

    :param int level: logging level (logging.DEBUG with --debug)
    :param str logfile: log file path, or None for the default
    :return: log file path, or "" if it could not be opened
    :rtype: str
    """
    if logfile is None:
        logfile = os.path.join(os.path.expanduser("~"), ".pyrtklib", "pyrtklib.log")
    root = logging.getLogger()
    root.setLevel(level)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    con = logging.StreamHandler()
    con.setFormatter(fmt)
    root.addHandler(con)
    try:
        os.makedirs(os.path.dirname(os.path.abspath(logfile)), exist_ok=True)
        fh = logging.handlers.RotatingFileHandler(
            logfile, maxBytes=1 << 20, backupCount=3, encoding="utf-8")
        fh.setFormatter(fmt)
        root.addHandler(fh)
    except OSError as err:
        root.warning("cannot open log file %s: %s", logfile, err)
        return ""
    return logfile


def main():
    """main entry point"""
    if len(sys.argv) > 1 and sys.argv[1] in COMMANDS:
        mod = importlib.import_module(COMMANDS[sys.argv[1]])
        sys.exit(mod.main(sys.argv[2:]))
    ap = argparse.ArgumentParser(
        prog="pyrtklib", description="PyRTKLIB launcher",
        epilog="command line tools: python -m pyrtklib {%s} ..." % ",".join(COMMANDS))
    ap.add_argument("--tool", help="tool window to open on start, e.g. RTKPOST")
    ap.add_argument("files", nargs="*", help="files for the tool (RTKPLOT: solution files)")
    ap.add_argument("--debug", action="store_true", help="log debug messages too")
    ap.add_argument("--log", metavar="FILE", default=None,
                    help="log file (default ~/.pyrtklib/pyrtklib.log)")
    args = ap.parse_args()
    setup_logging(logging.DEBUG if args.debug else logging.INFO, args.log)
    from pyrtklib.ui.rtklaunch import App  # pylint: disable=import-outside-toplevel
    App(tool=args.tool, files=args.files).mainloop()


def rtkconv():
    """entry point opening RTKCONV directly"""
    setup_logging()
    from pyrtklib.ui.rtklaunch import App  # pylint: disable=import-outside-toplevel
    App(tool="RTKCONV").mainloop()


def rtkpost():
    """entry point opening RTKPOST directly"""
    setup_logging()
    from pyrtklib.ui.rtklaunch import App  # pylint: disable=import-outside-toplevel
    App(tool="RTKPOST").mainloop()


def rtknavi():
    """entry point opening RTKNAVI directly"""
    setup_logging()
    from pyrtklib.ui.rtklaunch import App  # pylint: disable=import-outside-toplevel
    App(tool="RTKNAVI").mainloop()


def strsvr():
    """entry point opening STRSVR directly"""
    setup_logging()
    from pyrtklib.ui.rtklaunch import App  # pylint: disable=import-outside-toplevel
    App(tool="STRSVR").mainloop()


def rtkget():
    """entry point opening RTKGET directly"""
    setup_logging()
    from pyrtklib.ui.rtklaunch import App  # pylint: disable=import-outside-toplevel
    App(tool="RTKGET").mainloop()


def ntripbrows():
    """entry point opening the NTRIP browser directly (arg: caster host:port)"""
    setup_logging()
    from pyrtklib.ui.rtklaunch import App  # pylint: disable=import-outside-toplevel
    App(tool="NTRIP BROWSER", files=sys.argv[1:]).mainloop()


def rtkplot():
    """entry point opening RTKPLOT directly (args: solution files)"""
    setup_logging()
    from pyrtklib.ui.rtklaunch import App  # pylint: disable=import-outside-toplevel
    App(tool="RTKPLOT", files=sys.argv[1:]).mainloop()


if __name__ == "__main__":
    main()
