# C-versus-Python comparison harnesses

These are the harnesses used to check that each ported module gives the
same output as the RTKLIB C code: version 2.5.1 with the later fixes listed in
`PORTING.md`. Each one is a small C program and a
Python script that print the same text for the same input, so a plain `cmp`
or `diff` shows any difference. Linux (or WSL) with gcc is needed for the C
side.

## Build

```
cd /path/to/RTKLIB-2.5.1 && patch -p1 < .../common/rtklib-2.5.1-fixes.patch
RTKLIB=/path/to/RTKLIB-2.5.1 ./build.sh        # binaries go to $WORK (default /tmp/pyrtklib_fz)
```

The C code is built with `common/cflags` (`NFREQ=6`, `NEXOBS=3`, all
systems), the sizes the Python port uses.

## Receiver raw formats (`raw/`)

`h.c` / `h.py` decode a file with `input_rawf` (or byte by byte with
`input_raw` when `STREAM=1` is set) and print every observation, ephemeris,
SBAS message, station position and return code.

The `fz_*.py` generators write randomised but well-formed byte streams for
each format (valid framing and CRC, random payloads, navigation frames from
`navgen.py`), so every decoder branch is exercised.

```
raw/run_gen.sh fz_ubx.py  ubx  4  SEED NMSG ["-EPHALL ..."]   # u-blox
raw/run_gen.sh fz_oem4.py gps  2  SEED NMSG                   # NovAtel
raw/run_gen.sh fz_sbf.py  sbf  12 SEED NMSG                   # Septentrio
raw/run_gen.sh fz_unc.py  unc  14 SEED NMSG                   # Unicore
raw/run_gen.sh fz_cres.py bin  6  SEED NMSG                   # Hemisphere
raw/run_gen.sh fz_jps.py  jps  8  SEED NMSG                   # Javad
raw/run_gen.sh fz_bnx.py  bnx  10 SEED NMSG                   # BINEX
raw/run_gen.sh fz_stq.py  stq  7  SEED NMSG                   # SkyTraq
raw/run_gen.sh fz_nvs.py  nvs  9  SEED NMSG                   # NVS
raw/run_gen.sh fz_sbp.py  sbp  5  SEED NMSG                   # Swift SBP
raw/run_gen.sh fz_rt17.py rt17 11 SEED NMSG                   # Trimble RT17
```

Each run prints `SAME` or the first differing lines. `g.c` / `g.py` compare
the receiver command generators (`gen_ubx`, `gen_stq`, `gen_nvs`) on the
command lists `ubxcmds.txt`, `stqcmds.txt` and `nvscmds.txt`.

## RTCM (`rtcm/`)

* `hr.c` / `hr.py`: RTCM 2 decoder, file and stream input. `fz_r2.py`
  writes randomised RTCM 2 streams (30-bit words with valid parity).
* `h3.c` / `h3.py`: RTCM 3 SSR and VTEC messages (1264 and 4076 subtype 201). `fz_ssr.py` writes
  randomised SSR streams (1057-1068, 1240-1270, 4076).

## Other library modules

* `tle/`: `ht.c` / `ht.py TLE_FILE [SATNO_FILE]` print the parsed TLE data
  and `tle_pos` positions at six epochs. With the RTKLIB data files
  `TLE_20201201txt.txt` and `TLE_GNSS_SATNO.txt` the 143,302 lines matched
  in the 2.5.1 port. The sample files in `test/data/tle` match with the fixes.
* `gis/`: `mk.py` writes shapefiles of every record type, `hg.c` / `hg.py`
  print what `gis_read` returns.
* `datum/`: `hd.c` / `hd.py PARAM_FILE` print 3,000 Tokyo/JGD2000
  transformations for a TKY2JGD-style parameter file.
* `download/`: `hdl.c` / `hdl.py exec|test URL_FILE STA_FILE TYPE...` run
  `dl_exec` / `dl_test` against a local web server
  (`python3 -m http.server 8765 --bind 127.0.0.1` in a folder with test
  files; set `no_proxy=127.0.0.1`). `urls.txt` and `stas.txt` cover quoted
  fields, comments, `%N`, `%{env}`, invalid protocols and duplicates.

## Applications

* rnx2rtkp: the 25 tests of RTKLIB's `app/consapp/rnx2rtkp/gcc/makefile`,
  run with both programs and compared byte for byte.
* pos2kml: the C `pos2kml` and `python -m pyrtklib pos2kml` with the same
  options on the same solution files, compared with `cmp`.
* convbin: the C `convbin` and `python -m pyrtklib convbin -od -os` on the
  RTKLIB sample logs in `test/data/rcvraw` (and RTCM 3 files), comparing
  the RINEX files without the `PGM / RUN BY / DATE` line. All identical.
