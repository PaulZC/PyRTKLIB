# Porting status (RTKLIB 2.5.1 src/ and app/consapp)

## Library (`src/*.c` -> `src/pyrtklib/rtklib/*.py`)

| C source | Python module | Status |
|---|---|---|
| rtklib.h | rtklib_h.py | constants and structs |
| rtkcmn.c, trace.c | rtkcmn.py | complete, including the trace/tracet functions (sofa-based precise Earth rotation not used by default) |
| options.c | options.py | complete (sysopts table, load/save, get/set) |
| rtcm.c | rtcm.py | complete (init/free, RTCM 2 and 3 input, gen_rtcm2/gen_rtcm3) |
| rtcm3.c | rtcm3.py | complete, including SSR 1057-1068, 1240-1270 (VTEC 1264) and IGS SSR 4076. Randomised SSR streams identical to C, including VTEC messages with several layers |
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
| tle.c | tle.py | complete (SGP4). RTKLIB sample TLE files identical to C |
| gis.c | gis.py | complete. Generated point/multipoint/polyline/polygon shapefiles read identically to C |
| convkml.c | convkml.py | complete (KML and CSV) |
| convgpx.c | convgpx.py | complete |
| download.c | download.py | complete. Download log, files and local-file test identical to C; Python HTTP/FTP fallback when wget is missing |
| sofa.c | - | not ported: only compiled in with the non-default `SUNPOS_SOFA`/`MOONPOS_SOFA` flags; no RTKLIB tool uses it |

## Fixes added after RTKLIB 2.5.1

These fixes were made in rtklibexplorer's RTKLIB after version 2.5.1, or are
proposed there in pull requests. In these places PyRTKLIB differs from the 2.5.1
release on purpose. For C comparisons, first apply
`tests/receivers/common/rtklib-2.5.1-fixes.patch` to the 2.5.1 source.

| Fix | Original | Contributor |
|---|---|---|
| Unicore: GPS L2C and L2P(Y) no longer overwrite each other. New `-GL2L` receiver option | [7b1f428](https://github.com/rtklibexplorer/RTKLIB/commit/7b1f428) | @rtklibexplorer |
| RINEX 2 GPS navigation files convert again. Before, they gave no ephemerides | [#986](https://github.com/rtklibexplorer/RTKLIB/pull/986) | @daoyyy7777 |
| RINEX 4 navigation files: ionosphere records are read, and message types that RTKLIB can't decode (such as CNAV) are skipped instead of read as wrong ephemerides | [#982](https://github.com/rtklibexplorer/RTKLIB/pull/982) | @yonitenna |
| Septentrio: ephemerides for GLONASS satellites above slot 24, the GLONASS B1 clock value and SBAS fast corrections | [#978](https://github.com/rtklibexplorer/RTKLIB/pull/978) | @uncommonRaum |
| u-blox: the QZSS L1C/B signal is kept when the `-MULTICODE` receiver option is set | [#894](https://github.com/rtklibexplorer/RTKLIB/pull/894) | @ourairquality |
| Doppler velocity: the Earth rotation correction had the wrong sign | [#981](https://github.com/rtklibexplorer/RTKLIB/pull/981) | @yonitenna |
| The solution time is right when no GPS satellite is used, for example GLONASS only | [#979](https://github.com/rtklibexplorer/RTKLIB/pull/979) | @yonitenna |
| Real time RTK pairs each rover epoch with the closest base epoch, instead of the first one received. The reference station number and a satellite clock variance are also corrected | [#964](https://github.com/rtklibexplorer/RTKLIB/pull/964) | @vkitor |
| DGPS solutions report the right number of satellites, and a rejected RTK epoch keeps the single solution and its accuracy | [#957](https://github.com/rtklibexplorer/RTKLIB/pull/957) | @tony-baburoni |
| PPP: a satellite's ionosphere delay is set up again after a long outage | [#949](https://github.com/rtklibexplorer/RTKLIB/pull/949) | @AndreHauschild |
| PPP: rounding can no longer stop the satellite attitude calculation | [#958](https://github.com/rtklibexplorer/RTKLIB/pull/958) | @tony-baburoni |
| SSR code biases use the right satellite, and missing carrier phase stays missing when phase biases are applied | [e1e13a6](https://github.com/rtklibexplorer/RTKLIB/commit/e1e13a6) | @rtklibexplorer |
| GLONASS: an unknown L1/L2 delay in RINEX 3.05 and later is read as 0, instead of 999999999.999 | [#971](https://github.com/rtklibexplorer/RTKLIB/pull/971) | @zhaodingjia-Justin , tested by @yonitenna |
| SSR ionosphere (VTEC): several layers, the full range of degrees and the IGS message (4076 subtype 201) are decoded, and the model is corrected. PPP no longer uses it for its first ionosphere estimate, as in RTKLIB | [755e637](https://github.com/rtklibexplorer/RTKLIB/commit/755e637), [50886e2](https://github.com/rtklibexplorer/RTKLIB/commit/50886e2), based on [#851](https://github.com/rtklibexplorer/RTKLIB/pull/851) | @rtklibexplorer , @ourairquality |
| SBAS: corrections stay with their satellite when the satellite list changes | [#983](https://github.com/rtklibexplorer/RTKLIB/pull/983) | @gmann14 |
| RTCM 3 encoder: a signal without carrier phase no longer gets a false one | [#980](https://github.com/rtklibexplorer/RTKLIB/pull/980) | @gmann14 |
| TLE orbits: the higher order drag terms are used for the right satellites, and an orbit with zero eccentricity works | [#985](https://github.com/rtklibexplorer/RTKLIB/pull/985) | @Nezhinskiy , @JRusak |
| NTRIP server: the mountpoint is sent with a leading `/`, which some casters need | [#967](https://github.com/rtklibexplorer/RTKLIB/pull/967) | @SJuhl75 |
| NTRIP caster: a client that sends no request is disconnected after 10 seconds | [#953](https://github.com/rtklibexplorer/RTKLIB/pull/953) | @ThomasWagnerJKU |
| `convbin -v`: versions such as 4.02 are no longer rounded down to 4.01 | [#896](https://github.com/rtklibexplorer/RTKLIB/pull/896) | @ourairquality |

## Differences from C for security

Program output is not affected by these.

* External programs (`wget`, `gzip`, `crx2rnx`) are started without a command
  shell. In C, shell characters in a URL or in a file name can run other
  commands.
* `download.py` ignores names in an FTP file list that contain a folder, so a
  server cannot direct a file to another folder. The FTPS client that is used
  when `wget` is missing checks the server certificate.
* A tar archive is refused if it would write outside the output folder.
* Passwords are not written to the trace file.
* The remote console of `rtkrcv` (`-p port`) starts only with a password from
  `-w`. In C, the password is `admin` unless it is changed, and
  `console-passwd` in the options file replaces the one from `-w`. PyRTKLIB
  does not use `console-passwd` for the login.
* RTKGET does not save the FTP password in its settings file.

As in C, the remote console of `rtkrcv` is unencrypted and listens on all
network interfaces.

## Differences from C in the windows

* In RTKNAVI and RTKPOST, an `llh` antenna position of 0,0,0 means "not set".
  In C, it is converted to a position near the centre of the earth or on the
  equator. The command-line tools behave as in C.
* RTKNAVI and RTKPOST do not start if the positioning mode needs a base station
  position and none is entered.
* RTKCONV shows a warning when signals are left out because the RINEX version
  does not have them. In C, they are left out without a message. `convert` and
  `convbin` print the same warning to stderr. The output files are the same as
  in C.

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
