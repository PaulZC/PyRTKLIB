#!/bin/bash
# usage: run_sbf.sh seed n [opt]
D=$(cd "$(dirname "$0")" && pwd); W=${WORK:-/tmp/pyrtklib_fz}; mkdir -p "$W"
s=$1; n=$2; o=${3:-}
cd "$W" && python3 "$D/fz_sbf.py" s$s.sbf $s $n
cd "$W" && timeout 120 "$W/h" $W/s$s.sbf 12 - "$o" > $W/cs$s.txt 2>&1; c=$?; sed -i "s/-nan/nan/g" $W/cs$s.txt
timeout 900 python3 "$D/h.py" $W/s$s.sbf 12 - "$o" > $W/ps$s.txt 2>$W/pe$s.txt; p=$?
if cmp -s $W/cs$s.txt $W/ps$s.txt; then echo "seed $s SAME ($(wc -l < $W/cs$s.txt) lines) c=$c p=$p"; else echo "seed $s DIFF c=$c p=$p"; diff $W/cs$s.txt $W/ps$s.txt | head -6 | cut -c1-300; tail -3 $W/pe$s.txt; fi
