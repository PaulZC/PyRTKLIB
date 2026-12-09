#!/bin/bash
# usage: run_gen.sh gen ext fmt seed n [opt]
D=$(cd "$(dirname "$0")" && pwd); W=${WORK:-/tmp/pyrtklib_fz}; mkdir -p "$W"
g=$1; e=$2; f=$3; s=$4; n=$5; o=${6:-}
cd "$W" && python3 "$D/$g" x$s.$e $s $n || exit 1
cd "$W" && timeout 120 "$W/h" $W/x$s.$e $f - "$o" > $W/cx$s.txt 2>&1; c=$?; sed -i "s/-nan/nan/g" $W/cx$s.txt
timeout 900 python3 "$D/h.py" $W/x$s.$e $f - "$o" > $W/px$s.txt 2>$W/pex$s.txt; p=$?
if cmp -s $W/cx$s.txt $W/px$s.txt; then echo "$e seed $s SAME ($(wc -l < $W/cx$s.txt) lines) c=$c p=$p"; else echo "$e seed $s DIFF c=$c p=$p"; diff $W/cx$s.txt $W/px$s.txt | head -6 | cut -c1-300; tail -3 $W/pex$s.txt; fi
