# Porting status (RTKLIB 2.5.1 src/ and app/consapp)

## Library (src/*.c -> src/pyrtklib/rtklib/*.py)

| C source | Python module | Status |
|---|---|---|
| rtklib.h | rtklib_h.py | constants and structs |
| rtkcmn.c, trace.c | rtkcmn.py | complete, including the trace/tracet functions (sofa-based precise Earth rotation not used by default) |
| options.c | options.py | complete (sysopts table, load/save, get/set) |
| rtcm.c | rtcm.py | complete (init/free, RTCM 2 and 3 input, gen_rtcm2/gen_rtcm3) |
| rtcm3.c | rtcm3.py | complete, including SSR 1057-1068, 1240-1270 (VTEC 1264) and IGS SSR 4076. Randomised SSR streams identical to C, including the C memory layout for VTEC degree/order 16 |
| rtcm2.c | rtcm2.py | complete (types 1, 3, 9, 14, 16, 17, 18, 19, 22). Test file and randomised streams identical to C |
| rtcm3e.c | rtcm3e.py | complete (RTCM 3 encoder for str2str/STRSVR conversion) |
| rcvraw.c | rcvraw.py | complete (navigation subframe decoders, init_raw/input_raw/input_rawf dispatch) |
| rcv/ublox.c | rcv/ublox.py | complete, identical to C (file, stream, receiver options, generator commands) |
| rcv/novatel.c | rcv/novatel.py | complete, identical to C (OEM4/6/7; OEM3 decoder too) |
| rcv/septentrio.c | rcv/septentrio.py | complete, identical to C |
| rcv/unicore.c | rcv/unicore.py | complete, identical to C |
| rcv/crescent.c | rcv/crescent.py | complete, identical to C |
| rcv/javad.c | rcv/javad.py | complete, identical to C |
| rcv/binex.c | rcv/binex.py | complete, identical to C |
| rcv/skytraq.c | rcv/skytraq.py | complete, identical to C (incl. gen_stq commands) |
| rcv/nvs.c | rcv/nvs.py | complete, identical to C (incl. gen_nvs commands) |
| rcv/swiftnav.c | rcv/swiftnav.py | complete, identical to C (binary SBP and SBP JSON) |
| rcv/rt17.c | rcv/rt17.py | complete, identical to C |
| rcv/comnav.c, rcv/tersus.c | - | not ported: disabled in the C 2.5.1 build and dispatch (`RTK_DISABLED`) |
| ephemeris.c | ephemeris.py | complete (broadcast, precise via preceph, SBAS, SSR) |
| preceph.c | preceph.py | complete (SP3, clock, DCB/bias, satellite antenna) |
| pntpos.c | pntpos.py | complete |
| rtkpos.c | rtkpos.py | complete (single, DGPS, kinematic, static, moving base, fixed) |
| ppp.c, ppp_ar.c | ppp.py | complete |
| lambda.c | lambda_.py | complete |
| postpos.c | postpos.py | complete |
| solution.c | solution.py | complete (read/write all solution formats, status) |
| rinex.c | rinex.py | complete (readers, writers, rnxctr) |
| convrnx.c | convrnx.py | complete for every input format |
| sbas.c | sbas.py | complete |
| ionex.c | ionex.py | complete |
| tides.c | tides.py | complete |
| geoid.c | geoid.py | complete (embedded model and external EGM96/EGM2008/GSI files) |
| stream.c | stream.py | complete (serial needs pyserial; ftp/http download via urllib) |
| streamsvr.c | streamsvr.py | complete, including RTCM 3 conversion |
| rtksvr.c | rtksvr.py | complete, including raw receiver input |
| datum.c | datum.py | complete. 3,000 Tokyo/JGD2000 transformations identical to C |
| tle.c | tle.py | complete (SGP4). 143,302 output lines for the RTKLIB TLE data files identical to C |
| gis.c | gis.py | complete. Generated point/multipoint/polyline/polygon shapefiles read identically to C |
| convkml.c | convkml.py | complete (KML and CSV) |
| convgpx.c | convgpx.py | complete |
| download.c | download.py | complete. Download log, files and local-file test identical to C; Python HTTP/FTP fallback when wget is missing |
| sofa.c | - | not ported: only compiled in with the non-default `SUNPOS_SOFA`/`MOONPOS_SOFA` flags; no RTKLIB tool uses it |

## Applications

| C application | Python | Checked against C |
|---|---|---|
| app/consapp/rnx2rtkp | rnx2rtkp_cli.py | all 25 makefile tests byte-identical |
| app/consapp/convbin | convbin_cli.py | RTCM 3, RINEX and the RTKLIB sample receiver logs (`test/data/rcvraw`: u-blox, NovAtel OEMV, Hemisphere, Javad) identical. In C, a long `OBSERVER / AGENCY` name overflows into the receiver field; Python writes the field correctly |
| app/consapp/str2str | str2str_cli.py | relays tested (file, TCP, NTRIP, UDP) |
| app/consapp/pos2kml | pos2kml_cli.py | KML, GPX, CSV identical for 14 option sets |
| app/consapp/rtkrcv (rtkrcv.c, vt.c) | rtkrcv_cli.py, vt.py | `.pos` and `rtkrcv.nav` byte-identical. Console output the same apart from timing-dependent values |
| RTKLAUNCH | ui/rtklaunch.py | |
| RTKCONV | ui/rtkconv_dialog.py, ui/convopt_dialog.py | output identical to RTKCONV-EX |
| RTKPOST | ui/rtkpost_dialog.py, ui/procopt_dialog.py | uses postpos, as rnx2rtkp does |
| RTKPLOT | ui/rtkplot_dialog.py, ui/rtkplot_data.py | |
| STRSVR | ui/strsvr_dialog.py | |
| RTKNAVI | ui/rtknavi_dialog.py | same solutions as rtkrcv |
| RTKGET | ui/rtkget_dialog.py, rtkget_cli.py | backend identical to C download.c |
| NTRIP browser | ui/ntrip_dialog.py | tested against a local caster; Qt map view (needs WebEngine) not provided |

C builds used for comparison: `NFREQ=6 NEXOBS=3` (MAXSAT=208), the same
sizes as the Python port. NFREQ=6 is what the rtklibexplorer RTKCONV and
RTKPLOT builds use (`rtkconv.cbproj`), so every signal those keep is kept
here too. The environment variable `PYRTKLIB_NFREQ` (1 to 6) sets another
value, as the C compile-time define does. Compare positioning against C
built with `-O0`: gcc's optimised builds round some covariance values
differently in the last printed digit, whatever the NFREQ. Values that depend on processing speed differ
between C and Python, and only those: run time, CPU time, how far a fast
file replay has got.
