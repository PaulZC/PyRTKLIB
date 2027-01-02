# PyRTKLIB

A Python port of [RTKLIB](https://github.com/rtklibexplorer/RTKLIB)
(rtklibexplorer fork, 2.5.1) with a tkinter user interface in the style of
[PyGPSClient](https://github.com/semuadmin/PyGPSClient). Each RTKLIB
`src/*.c` file is ported to one Python module that follows the C code
closely. The GUI tools and the console applications call those modules.

_**Ported by Claude.** All Paul did was point it in the right direction..._

![PyRTKLIB launcher with RTKCONV, an RTKPLOT skyplot of the Stonehenge example and the NTRIP browser](img/Screenshot.png)

## Documentation

The documentation is at <https://paulzc.github.io/PyRTKLIB/>. It contains this
page, the porting status of each C file and a reference of all modules.

## About

PyRTKLIB is a personal project by [@PaulZC](https://github.com/PaulZC). It
won't be added to PyPI since it contains very little original work, and stands
squarely on the shoulders of giants. There is also an existing PyPI package
named [`pyrtklib`](https://pypi.org/project/pyrtklib/); this project should not
be confused with that one. As described
[below](#using-the-virtual-environment), it is recommended to install this
package in a virtual environment to avoid any naming clashes.

## What is ported

| RTKLIB tool | Python | How it was checked |
|---|---|---|
| RTKLAUNCH | launcher window (`python -m pyrtklib`) | |
| RTKCONV | window + `convert` command | All RTKCONV input formats: RTCM 2/3, every receiver raw format and RINEX. RINEX output identical to the RTKCONV-EX output for a real RTCM 3 log, apart from the date and log-path lines. Receiver logs use the same decoders and convrnx as `convbin` |
| convbin | `convbin` command | RTCM 3, RINEX and the RTKLIB sample receiver logs (u-blox, NovAtel, Hemisphere, Javad): output identical to C convbin (RINEX 2.11 and 3.04, masks, `-y`, `-te`, `-ti`). The one exception is a long observer name, which C convbin 2.5.1 copies past the end of its buffer |
| RTKPOST | window | same results as rnx2rtkp |
| rnx2rtkp | `rnx2rtkp` command | all 25 tests of the RTKLIB `rnx2rtkp` makefile byte-identical to C (single, DGPS, kinematic, static, PPP, `.stat` files) |
| RTKPLOT | window | solutions, `.stat` residuals, RINEX observations (sky plot, SNR, DOP, ...) |
| str2str | `str2str` command | file, TCP, NTRIP caster/client and UDP relays tested locally |
| STRSVR | window | file relay byte-identical to the input |
| rtkrcv | `rtkrcv` command with console | real-time solution file and `rtkrcv.nav` byte-identical to C rtkrcv; console commands give the same output |
| RTKNAVI | window | same solutions as rtkrcv |
| pos2kml | `pos2kml` command | KML, GPX and CSV output identical to C pos2kml for 14 option sets |
| RTKGET | window + `rtkget` command | download log, downloaded files and local-file test table identical to the C `download.c` (local HTTP server test) |
| NTRIP browser | window | source table read through the ported NTRIP client; STR / CAS / NET / raw views |

Input formats, in convbin, RTKCONV, str2str, STRSVR, rtkrcv and RTKNAVI:

| Format | `-r` name (convbin, str2str) | Checked against C |
|---|---|---|
| RTCM 2 | `rtcm2` | test file and randomised streams identical |
| RTCM 3 (incl. MSM, SSR, VTEC, IGS SSR) | `rtcm3` | identical |
| NovAtel OEM4/6/7 | `nov` | identical |
| u-blox | `ubx` | identical |
| Swift Navigation SBP | `sbp` | identical |
| Hemisphere (Crescent) | `hemis` | identical |
| SkyTraq | `stq` | identical |
| Javad | `javad` | identical |
| NVS BINR | `nvs` | identical |
| BINEX | `binex` | identical |
| Trimble RT17 | `rt17` | identical |
| Septentrio SBF | `sbf` | identical |
| Unicore | `unicore` | identical |
| RINEX 2/3/4 | `rinex` | identical |

"Identical" means each decoder was fed the same real or randomised byte
streams as the C decoder (file and byte-by-byte stream input, with the
receiver options) and gave the same observations, ephemerides and message
counts. The C reference is RTKLIB 2.5.1 with the later fixes that PyRTKLIB
also has. They are listed, with their authors, in [PORTING.md](PORTING.md#fixes-added-after-rtklib-251).
ComNav and Tersus are not offered because the C 2.5.1 dispatch
disables them too.

The RTCM 3 encoder (str2str / STRSVR `#rtcm3` conversion) is ported. SP3,
clock, IONEX and SBAS files work in rnx2rtkp, RTKPOST and RTKPLOT.

See `PORTING.md` for each C file.

## Install

Requires Python 3.10 or later with tkinter, plus Pillow and numpy (both
installed automatically). For serial ports, also install pyserial.

On Windows, run `Install_PyRTKLIB.bat` once. It creates `.venv` in the
repository folder and installs everything, including pyserial. Then
`Run_PyRTKLIB.bat` starts the launcher.

Anywhere else:

```
python -m venv .venv
.venv/bin/pip install -e ".[serial]"     # Windows: .venv\Scripts\pip ...
```

You can also run it without installing: `cd src`, then
`python -m pyrtklib ...`. You must install Pillow and numpy yourself in that
case.

## Using the virtual environment

The install steps above put PyRTKLIB in `.venv`, not in the system Python. All
the `python` and `py...` commands on this page need that environment to be
active. Activate it once in each new terminal, from the repository folder:

| Terminal | Command |
|---|---|
| Windows Command Prompt | `.venv\Scripts\activate.bat` |
| Windows PowerShell | `.venv\Scripts\Activate.ps1` |
| Linux, macOS | `source .venv/bin/activate` |

The prompt then starts with `(.venv)`, and commands work from any folder:

```
python -m pyrtklib str2str -h
pystr2str -h
```

`deactivate` leaves the environment.

To run without activating it, give the path of the environment's Python or
script instead:

```
.venv\Scripts\python -m pyrtklib str2str -h     # Windows
.venv\Scripts\pystr2str -h                      # Windows
.venv/bin/python -m pyrtklib str2str -h         # Linux, macOS
```

This also works if PowerShell refuses to run `Activate.ps1` because scripts
are disabled.

On Windows, `Run_PyRTKLIB.bat` uses `.venv` by itself. It opens the launcher,
and also runs the command-line tools:

```
.\Run_PyRTKLIB.bat str2str -h
```

It runs in the repository folder, so give full paths for files that are
elsewhere.

`No module named pyrtklib` means that `python` is not the one in `.venv`.
Activate the environment, or use one of the other ways above. If the error
stays, repeat the install step.

## Running the GUI tools

```
python -m pyrtklib                         # launcher (RTKLAUNCH)
python -m pyrtklib --tool RTKCONV          # open one tool directly:
                                           #   RTKCONV RTKPOST RTKPLOT RTKNAVI STRSVR
                                           #   RTKGET "NTRIP BROWSER"
python -m pyrtklib --tool RTKPLOT a.pos b.pos   # RTKPLOT with solution files
Run_PyRTKLIB.bat --tool RTKPOST            # the same through the Windows launcher
```

After `pip install`, these commands do the same:

| Command | Opens |
|---|---|
| `pyrtklib` | launcher |
| `pyrtkconv-gui` | RTKCONV |
| `pyrtkpost` | RTKPOST |
| `pyrtkplot [files]` | RTKPLOT |
| `pyrtknavi` | RTKNAVI |
| `pystrsvr` | STRSVR |
| `pyrtkget` | RTKGET |
| `pyntripbrows [host:port]` | NTRIP browser (reads that caster at once) |

Window settings are saved in `~/.pyrtklib/` (on Windows,
`C:\Users\<you>\.pyrtklib\`). RTKPOST and RTKNAVI store their processing
options as normal RTKLIB `.conf` files there (`rtkpost.conf`,
`rtknavi.conf`). That means `rnx2rtkp -k` and `rtkrcv -o` can use them
unchanged. RTKGET does not save the FTP password, so enter it again each time
the window is opened.

STRSVR and RTKNAVI save their stream settings in `strsvr.json` and
`rtknavi.json` in the same folder. These include any NTRIP or FTP passwords, as
plain text. Remove the passwords before you share these files.

### Diagnostics and logging

The GUI writes its log to the console window and to
`~/.pyrtklib/pyrtklib.log`. The log file rotates at 1 MB and keeps three
old copies. When a window hits an unexpected error, the full Python
traceback goes to the log. The launcher's status bar shows a one-line
summary of the error.

```
python -m pyrtklib --debug                 # also log debug messages
python -m pyrtklib --log my.log            # log to another file
Run_PyRTKLIB.bat --debug                   # the same on Windows
```

RTKPLOT logs every obs/nav file it reads, with these counts:

* observation records and epochs
* GPS/Galileo/BeiDou ephemerides and GLONASS ephemerides
* the receiver position used
* how many records got an azimuth and elevation

If you open only an obs/nav file, use the observation plots: Sat Vis,
Skyplot, DOP/NSat, SNR and SNR-EL. Gnd Trk and the other solution plots
need a solution (`.pos`) file, and they now say so on the canvas.

The Freq list has the six frequencies of the C RTKPLOT, then each signal in
the observation file by its RINEX code, such as `1X` or `6I`. A frequency can
hold a different signal for each system. For BeiDou:

| Freq | BeiDou signal |
|---|---|
| L1/LC | B1I |
| L2/E5b | B2I, B2b |
| L5/E5a | B2a |
| L6 | B3I |
| L7 | B1C |
| L8 | B2ab |

So a log with only B1C, B2a and B3I, such as one from a u-blox ZED-X20P with
its default signals, has no BeiDou points in the SNR plots for L1/LC and
L2/E5b.

## Running the command-line tools

Every console application has three ways to start it. All three take the
same options:

```
python -m pyrtklib <tool> [options]          # e.g. python -m pyrtklib rnx2rtkp ...
python -m pyrtklib.<tool>_cli [options]      # e.g. python -m pyrtklib.rnx2rtkp_cli ...
py<tool> [options]                           # installed script, e.g. pyrnx2rtkp ...
```

| `<tool>` | Module | Script | C original |
|---|---|---|---|
| `convert` (or `rtkconv`) | `pyrtklib.rtkconv_cli` | `pyrtkconv` | RTKCONV defaults |
| `convbin` | `pyrtklib.convbin_cli` | `pyconvbin` | app/consapp/convbin |
| `rnx2rtkp` | `pyrtklib.rnx2rtkp_cli` | `pyrnx2rtkp` | app/consapp/rnx2rtkp |
| `str2str` | `pyrtklib.str2str_cli` | `pystr2str` | app/consapp/str2str |
| `rtkrcv` | `pyrtklib.rtkrcv_cli` | `pyrtkrcv` | app/consapp/rtkrcv |
| `pos2kml` | `pyrtklib.pos2kml_cli` | `pypos2kml` | app/consapp/pos2kml |
| `rtkget` | `pyrtklib.rtkget_cli` | `pyrtkget-cli` | RTKGET's download.c (C has no console version) |

The options are the same as in the C programs. Each tool prints its full
help text: `convbin -h` (or any unknown option), `rnx2rtkp -?`,
`str2str -h`, `pos2kml -h`, `rtkget -h`, and `rtkrcv -h` for the usage
line. Exit status is 0 on success and 1 on error. The examples below need the
[virtual environment](#using-the-virtual-environment) to be active.

### convert: RTCM, receiver raw data or RINEX to RINEX with the RTKCONV defaults

```
python -m pyrtklib convert examples/Stonehenge_20260620_235942UTC_24h_30s_MSM4.rtcm3 -tr "2026/06/20 23:59:42"
python -m pyrtklib convert in.rtcm3 -o out.obs -n out.nav -v 2.11 -y RS
python -m pyrtklib convert rover.ubx --sbas            # also writes rover.sbs
python -m pyrtklib convert log.dat -f "Septentrio SBF" -ro -EPHALL
```

* The input format comes from the file extension, as RTKCONV's Auto
  setting does it:

  | Extension | Format |
  |---|---|
  | `.rtcm2` | RTCM 2 |
  | `.rtcm3` | RTCM 3 |
  | `.gps` | NovAtel |
  | `.ubx` | u-blox |
  | `.sbp` | Swift SBP |
  | `.bin` | Hemisphere |
  | `.jps` | Javad |
  | `.bnx` or `.binex` | BINEX |
  | `.rt17` | Trimble RT17 |
  | `.sbf` | Septentrio |
  | `.unc` | Unicore |
  | `.obs`, `.nav`, `.rnx`, `.yyo`, `.yyn` and so on | RINEX |

  PyRTKLIB also takes `.stq` as SkyTraq, and `.rtcm`, `.rtc` and `.rt3` as
  RTCM 3.
* `-f` sets the format instead. Give either a window name, such as
  `"u-blox UBX"` or `"NVS BINR"`, or a convbin name: rtcm2, rtcm3, nov, ubx,
  sbp, hemis, stq, javad, nvs, binex, rt17, sbf, unicore or rinex. NVS has
  no Auto extension, so it always needs `-f`.
* `-tr` is the approximate start time of the log (GPST). It is used only for
  RTCM 2, RTCM 3 and Trimble RT17, which carry no full date, and is ignored
  for every other format, as in RTKCONV. The default is now.
* `-ro` passes receiver options to the decoder, for example `-EPHALL` or
  `-TADJ=1`. `--sbas` also writes the SBAS log (`.sbs`); it is not
  available for RINEX input.
* Other options: `-ts`/`-te` (time window), `-ti` (interval),
  `--sepnav` (separate nav file per system), `--quiet`.
* The output matches the RTKCONV window.

### convbin: receiver log / RTCM to RINEX

```
python -m pyrtklib convbin -r rtcm3 -tr 2026/06/20 23:59:42 -d out Stonehenge.rtcm3
python -m pyrtklib convbin -r ubx -o rover.obs -n rover.nav rover.ubx
python -m pyrtklib convbin -r nov -ro -EPHALL -od -os -v 3.04 log.gps
python -m pyrtklib convbin -v 2.11 -od -os -ts 2026/06/21 00:00:00 -span 2 in.rtcm3
python -m pyrtklib convbin -mask GL1C,GL2W,EL1C -y C -hm MARK -o x.obs -n x.nav in.rtcm3
```

* Without `-o`/`-n`/..., the outputs are `<file>.obs`, `<file>.nav` and so
  on. RINEX 2 also writes `.gnav`, `.hnav` and the other per-system files.
* `-c STAID` uses the RINEX naming convention.
* `-r` names the format (`rtcm2 rtcm3 nov ubx sbp hemis stq javad nvs
  binex rt17 sbf unicore rinex`). Otherwise convbin picks it from the file
  extension: `.rtcm2 .rtcm3 .gps .ubx .sbp .bin .stq .jps .bnx .binex
  .rt17 .sbf .unc .obs .rnx .nav`.
* `-ro "opts"` passes receiver options, as in C (for example `-EPHALL`,
  `-INVCP`, `-TADJ=0.1`, `-WEEK=2300`). The options for each receiver are
  listed in the RTKLIB manual.
* The `-ts`/`-te`/`-tr` dates and times are two separate arguments, as in
  C: `-ts 2026/06/21 00:00:00`.
* Python addition: `--keepfcn` writes GLONASS carrier phase before each
  satellite's first 1020 message, which is what the RTKCONV window does.
  Without it, convbin behaves like the C convbin 2.5.1.

### rnx2rtkp: post-processing

```
python -m pyrtklib rnx2rtkp -k rtkpost.conf -o out.pos rover.obs base.obs nav.nav
python -m pyrtklib rnx2rtkp -p 0 -sys G,R,E -t -e rover.obs nav.nav        # single, stdout
python -m pyrtklib rnx2rtkp -p 7 -y 2 -o ppp.pos rov.obs nav.nav igs.sp3 igs.clk
```

* `-k` reads a configuration file (`.conf`). Command line options override
  it.
* `-y 1|2` also writes the `.stat` solution status file next to the output.
  RTKPLOT shows its residuals.

### str2str: stream relay

```
python -m pyrtklib str2str -in ntrip://user:pwd@caster:2101/MOUNT -out file://log_%Y%m%d%h.rtcm3::S=1
python -m pyrtklib str2str -in serial://COM3:115200 -out tcpsvr://:2102 -out file://raw.ubx
python -m pyrtklib str2str -in file://log.rtcm3::T::x10 -out ntripc://:pwd@:2101/MNT
```

* Stop with Ctrl-C.
* A status line is printed every 5 s (`-d` changes this).
* `--daemon` is not supported. Run it in the background instead.

### pos2kml: solutions to Google Earth KML, GPX or CSV

```
python -m pyrtklib pos2kml rover.pos                       # -> rover.kml
python -m pyrtklib pos2kml -gpx -tu -a rover.pos           # -> rover.gpx with UTC times and altitude
python -m pyrtklib pos2kml -csv -q 1 -i 10 -o fix.csv rover.pos   # fixed solutions, every 10 s
python -m pyrtklib pos2kml -c 2 -p 5 -ag -n a.pos b.pos    # several files, colour by quality flag
```

* Input is any RTKLIB solution file (lat/lon/height or ECEF).
* `-o` names the output. The default is the input name with `.kml`,
  `.gpx` or `.csv`.
* `-c`/`-p` set the track and point colours, `-p 5` colours points by
  quality flag (fix green, float yellow, ...).
* `-tg`/`-tu` add GPST/UTC time stamps, `-a`/`-ag` add ellipsoidal or
  geodetic altitude, `-m` writes a single mean position, `-f n e h` adds a
  north/east/up offset in metres, `-lonlat` swaps the CSV column order.
* As in C, `-i` and `-q` must not be the last argument before the files.

### rtkget: download GNSS data and products

```
python -m pyrtklib rtkget -list                                   # data types in the URL list
python -m pyrtklib rtkget -ts 2026/12/01 0:0:0 -te 2026/12/03 0:0:0 IGS_EPH IGS_CLK -d C:\GNSS_DATA\%W
python -m pyrtklib rtkget -ts 2026/12/01 0:0:0 -s algo,nrc1 -d data/%Y/%n IGS_OBS
python -m pyrtklib rtkget -ts 2026/12/01 0:0:0 -te 2026/12/07 0:0:0 -test -d data/%Y/%n IGS_OBS -s algo
```

* The positional arguments are data types from the URL list. `*` works
  as a wildcard (quote it in a shell: `'IGS_*'`).
* `-u file` uses another URL list. The default is the RTKLIB
  `URL_LIST.txt` bundled with PyRTKLIB.
* `-ts`/`-te` take a date and a time as two arguments (GPST). `-ti`
  sets the interval in seconds (default 86400), `-n 1-5` the `%N`
  sequence numbers.
* `-s a,b,c` or `-S stations.txt` give stations for `%s`/`%S` types.
* `-d dir` overrides the per-type local directory. The directory may
  contain the time and station keywords (`%Y %n %W %s` ...).
* `-usr`/`-pwd` set the FTP login (default anonymous / user@),
  `-proxy host:port` a proxy.
* `-f` downloads even if the file exists, `-k` keeps compressed files,
  `-he`/`-hl` keep `.err` and `.listing` files, `-l file` appends the log
  to a file (otherwise it goes to the console).
* `-test` writes the local-file availability table instead of
  downloading (`-ncol n`, `-datefmt 0|1|2`).
* Downloads use `wget`, as in C. If `wget` is not on the PATH (a plain
  Windows install), PyRTKLIB uses Python's own HTTP/FTP/FTPS client
  instead. CDDIS and other HTTPS archives that need an Earthdata login
  take `-usr`/`-pwd`.

### rtkrcv: real-time positioning console

```
python -m pyrtklib rtkrcv -o rtkrcv.conf               # local console, then type "start"
python -m pyrtklib rtkrcv -s -o rtkrcv.conf            # start the server at once
python -m pyrtklib rtkrcv -nc -o rtkrcv.conf           # no console (stop with Ctrl-C)
python -m pyrtklib rtkrcv -nc -p 2105 -w secret -o rtkrcv.conf   # telnet console on port 2105
```

* The `.conf` holds the `inpstr*`, `outstr*`, `logstr*`, `misc-*` and
  `console-*` options plus all processing options, as for C rtkrcv. RTKNAVI
  writes a compatible `~/.pyrtklib/rtknavi.conf` with the processing part.
* Console commands, which also work over telnet:
  * `start`, `stop`, `restart`
  * `solution [cycle]`, `status [cycle]`, `satellite [-n] [cycle]`
  * `observ`, `navidata`, `stream`, `ssr`, `error`
  * `option [name]`, `set name value`, `load`/`save [file]`
  * `mode g|s|f`, `mark`, `log file|off`
  * `help`/`?` (with `help path` for the stream path formats), `exit`,
    `shutdown`
* The telnet console (`-p port`) needs a password, given with `-w`. There is
  no default password, and `console-passwd` in the `.conf` is not used for the
  login. `-w ""` turns the password off. The connection is not encrypted and
  the port is open on all network interfaces, so use it only on a network you
  trust.
* Navigation data is kept in `rtkrcv.nav` between runs.
* On Windows the local console uses the Windows console, and Ctrl-C stops
  a cyclic display. `--daemon` is not supported.

Stream paths (str2str, rtkrcv, RTKNAVI, STRSVR):

```
serial   : port[:bit_rate[:byte[:parity(n|o|e)[:stopb[:fctr(off|on)]]]]]   e.g. COM3:115200, /dev/ttyACM0:115200
file     : path[::T[::+offset][::xspeed]]     (::T replays with the .tag time tags)
tcpsvr   : :port
tcpcli   : addr:port
ntripsvr : [passwd@]addr:port/mntpnt[:str]
ntripcli : user:passwd@addr:port/mntpnt
ntripcas : user:passwd@:[port]/mpoint[:srctbl]
udpsvr   : :port            udpcli : addr:port
ftp      : user:passwd@addr/path[::T=poff,tint,off,rint]
http     : addr/path[::T=poff,tint,off,rint]
```

File paths may contain the RTKLIB time keywords: `%Y %y %m %d %h %M %S
%n %W %D %H %ha %hb %hc`.

## Using the modules from Python

The library modules sit under `pyrtklib.rtklib` and keep the RTKLIB C names.
Where C uses output parameters, the Python versions return values or tuples
instead. Each function's docstring shows its form.

```python
from pyrtklib.rtklib.rtklib_h import prcopt_default, solopt_default, filopt_t, gtime_t
from pyrtklib.rtklib.options import loadopts, getsysopts, resetsysopts, sysopts
from pyrtklib.rtklib.postpos import postpos

resetsysopts(); loadopts("rtkpost.conf", sysopts)
popt, sopt, fopt = getsysopts()
postpos(gtime_t(), gtime_t(), 0.0, 0.0, popt, sopt, fopt,
        ["rover.obs", "base.obs", "nav.nav"], 3, "out.pos", "", "")
```

```python
from pyrtklib.rtklib.convrnx import convrnx            # RTCM/raw/RINEX -> RINEX
from pyrtklib.rtkconv_cli import default_rnxopt
from pyrtklib.rtklib.rtklib_h import STRFMT_RTCM3
convrnx(STRFMT_RTCM3, default_rnxopt(), "in.rtcm3", ["in.obs", "in.nav"] + [""] * 7)
```

Other useful entry points:

* `rinex.readrnxt` (read RINEX)
* `pntpos.pntpos` (single point positioning)
* `solution.readsolt` (read solutions)
* `stream.stropen` / `strread` / `strwrite` (streams)
* `rcvraw.init_raw` / `input_raw` / `input_rawf` (receiver raw data)
* `rtcm.input_rtcm2` / `input_rtcm3` / `gen_rtcm3` (RTCM decode / encode)
* `convkml.convkml`, `convgpx.convgpx` (solutions to KML / GPX)
* `download.dl_readurls` / `dl_exec` / `dl_test` (RTKGET backend)
* `tle.tle_read` / `tle_pos` (satellite positions from NORAD TLE)
* `datum.loaddatump` / `tokyo2jgd` (Tokyo datum to JGD2000)
* `gis.gis_read` (ESRI shapefiles for RTKPLOT maps)
* `streamsvr.strsvrstart` (relay)
* `rtksvr.rtksvrstart` (real-time server)

A module with a command line can always run as `python -m pyrtklib.<module>`.

## Layout

```
PyRTKLIB/
  pyproject.toml, README.md, PORTING.md, LICENSE.md
  Install_PyRTKLIB.bat, Run_PyRTKLIB.bat   Windows install and start
  src/pyrtklib/
    __main__.py        launcher / command dispatcher
    rtkconv_cli.py  convbin_cli.py  rnx2rtkp_cli.py  str2str_cli.py  rtkrcv_cli.py
    pos2kml_cli.py  rtkget_cli.py
    vt.py              rtkrcv virtual console (vt.c)
    rtklib/            one module per RTKLIB src/*.c (see PORTING.md)
      rcv/             one module per src/rcv/*.c receiver decoder
      data/            embedded geoid, RTKLIB URL_LIST.txt
    ui/                tkinter windows: rtklaunch, rtkconv, rtkpost, rtkplot,
                       rtknavi, strsvr, rtkget, ntrip browser, options
                       editors, shared stream widgets
  tests/compare.py     RINEX comparison against the RTKCONV-EX reference
  tests/receivers/     C-versus-Python harnesses and byte-stream generators
                       for each decoder and library module (see its README)
  docs/                Sphinx settings and page list of the documentation
  examples/            synthetic 24 h RTCM 3 MSM4 log (Stonehenge) and the
                       script that generated it (examples/synth_rtcm)
```

## Checking changes

The code is formatted with [black](https://pypi.org/project/black/), and
docstrings use the [Sphinx](https://www.sphinx-doc.org/en/master/) style
(`:param type name:`, `:return:`, `:rtype:`). The settings are in
`pyproject.toml`.

```
pip install black pylint bandit
black --check .
pylint src/pyrtklib
bandit -r src tests examples
```

The code follows the C source function by function and keeps the C names, so
the pylint messages about names and function sizes are turned off. The
comparisons with C are described in `tests/receivers/README.md`.

## Building the documentation

The documentation is made from the docstrings, this file and `PORTING.md`.
Python 3.11 or later is needed.

```
pip install -e ".[docs]"
python -m sphinx -E -b html docs docs/_build/html
```

Then open `docs/_build/html/index.html`. The workflow
`.github/workflows/docs.yml` publishes it on GitHub Pages for each release, or
when run manually from any branch. In a fork, first set Settings > Pages >
Source to "GitHub Actions", and allow the tags `v*` and any branches other than
`main` in Settings > Environments > github-pages.

## Notes

* The RTKCONV window offers every input format of the C window: Auto,
  RTCM 2, RTCM 3, all receiver raw formats and RINEX. Auto detects the
  format from the file extension, as `convert` does. The approximate log
  start time is enabled only for RTCM 2, RTCM 3 and RT17. The SBAS log
  output is disabled for RINEX input. Receiver options (for example
  `-EPHALL`) are set in Options.
* Older RINEX versions do not have all signals. For example, 3.02 and 3.03 do
  not have BeiDou B1C and B2a. As in C, such signals are left out of the output.
  PyRTKLIB then shows a warning with their names and the RINEX version that
  keeps them (RTKCONV window, `convert` and `convbin`). Signals and systems
  that you switch off yourself give no warning.
* The RTKCONV window keeps the GLONASS frequency channel numbers found in
  the scan pass (`rnxopt_t.keepfcn`, on by default). That makes it match the
  RTKCONV-EX 2.5.0 executable that produced the reference file. `convbin`
  turns this off by default, which makes it match the C convbin 2.5.1.
* PyRTKLIB keeps 6 frequencies plus 3 extra signals per satellite
  (`NFREQ=6`, `NEXOBS=3`), as rtklibexplorer's own RTKCONV and RTKPLOT
  builds do. So signals such as Galileo E6 and BeiDou B1C from u-blox
  receivers reach the RINEX output. To match a C build with another value,
  set the environment variable `PYRTKLIB_NFREQ`, for example
  `set PYRTKLIB_NFREQ=4` (the rtklibexplorer convbin, rnx2rtkp and RTKPOST
  builds use 4).
* For C comparisons, RTKLIB was built with `NFREQ=6`, `NEXOBS=3` and
  `MAXSAT=208`, as the Python port uses.

## Licences

RTKLIB: BSD 2-Clause, Copyright (c) 2007-2020 T. Takasu and rtklibexplorer
contributors (see `LICENSE.md`). Each ported module repeats the
original copyright notice. Icons in `src/pyrtklib/ui/resources` come from
PyGPSClient (BSD 3-Clause, Copyright 2020-2026 semuadmin (Steve Smith)), see
`resources/LICENSE_PyGPSClient.txt`.
