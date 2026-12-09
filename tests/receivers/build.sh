#!/bin/bash
# Build the C reference harnesses against an RTKLIB 2.5.1 source tree.
# usage: RTKLIB=/path/to/RTKLIB-2.5.1 ./build.sh   (outputs go to $WORK, default /tmp/pyrtklib_fz)
set -e
D=$(cd "$(dirname "$0")" && pwd); W=${WORK:-/tmp/pyrtklib_fz}; mkdir -p "$W"
: "${RTKLIB:?set RTKLIB to the RTKLIB-2.5.1 source folder}"
S=$RTKLIB/src
CF=$(sed "s#\$RTKLIB#$RTKLIB#" "$D/common/cflags")
RCV=$(ls $S/rcv/*.c | grep -v -e tersus -e comnav)
gcc $CF -w -o "$W/h"   "$D/raw/h.c"  $S/*.c $RCV -lm -lpthread        # raw decoders
gcc $CF -w -o "$W/g"   "$D/raw/g.c"  $S/*.c $RCV -lm -lpthread        # gen_ubx/gen_stq/gen_nvs
gcc $CF -w -o "$W/hr"  "$D/rtcm/hr.c" $S/*.c $RCV "$D/common/stubs.c" -lm -lpthread  # RTCM 2
gcc $CF -w -o "$W/h3"  "$D/rtcm/h3.c" $S/*.c $RCV "$D/common/stubs.c" -lm -lpthread  # RTCM 3 SSR
gcc $CF -w -o "$W/ht"  "$D/tle/ht.c" $S/tle.c $S/rtkcmn.c $S/trace.c "$D/common/stubs.c" -lm -lpthread
gcc $CF -w -o "$W/hg"  "$D/gis/hg.c" $S/gis.c $S/rtkcmn.c $S/trace.c "$D/common/stubs.c" -lm -lpthread
gcc $CF -w -o "$W/hd"  "$D/datum/hd.c" $S/datum.c $S/rtkcmn.c $S/trace.c "$D/common/stubs.c" -lm -lpthread
gcc $CF -w -o "$W/hdl" "$D/download/hdl.c" $S/download.c $S/rtkcmn.c $S/trace.c -lm -lpthread
echo "built in $W"
