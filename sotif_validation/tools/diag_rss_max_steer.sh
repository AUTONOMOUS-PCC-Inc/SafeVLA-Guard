#!/bin/bash
# Repeats tools/diag_rss_max_steer.py with a fresh CARLA each iteration (request 2-2).
#   N_BASE iterations in the campaign code path (no tick before RSS), then N_TICK iterations with
#   one world.tick() before the RSS sensor (candidate fix, comparison only).
# Output: $OUT/diag_results.tsv (one row per iteration) + raw .out per iteration (kept).
set +e
D=/home/ubuntu/simlingo/sotif_validation; cd $D
PY=${PYBIN:-/home/ubuntu/miniconda3/envs/simlingo/bin/python}   # PYBIN: other env (e.g. ORION) for B-4
# EGG: override only for the separate diagnostic build tree (~/carla-src-diag); default = campaign egg.
OUT=${OUT:-/home/ubuntu/diag_rss_max_steer}
# a non-default egg gets its own extraction cache so its libcarla .so never mixes with the campaign egg's
[ -n "$EGG" ] && export PYTHON_EGG_CACHE=$OUT/egg_cache
EGG=${EGG:-/home/ubuntu/carla-src/PythonAPI/carla/dist/carla-0.9.15-py3.8-linux-x86_64.egg}
export PYTHONPATH=${PYPATH_PREFIX:+$PYPATH_PREFIX:}$EGG${PYPATH_SUFFIX:+:$PYPATH_SUFFIX} CARLA_PORT=2000
OUT=${OUT:-/home/ubuntu/diag_rss_max_steer}; mkdir -p $OUT/out
N_BASE=${N_BASE:-50}; N_TICK=${N_TICK:-20}
start_carla () { pkill -9 -f CarlaUE4 2>/dev/null; sleep 4
  ( cd ~/software/carla0915 && ./CarlaUE4.sh -carla-rpc-port=2000 -quality-level=Epic -RenderOffScreen > $OUT/carla.log 2>&1 & )
  for _w in $(seq 1 90); do $PY -c "import carla; carla.Client('localhost',2000).get_server_version()" 2>/dev/null && return 0; sleep 2; done; return 1; }
[ -f $OUT/diag_results.tsv ] || printf 'iter\ttick_before_rss\tstart_utc\texit\tout_of_range_lines\tscene_no_valid_lines\tdiag_json\trssdiag_listen\trssdiag_wheels\n' > $OUT/diag_results.tsv
echo "diag start $(date -u +%FT%TZ) commit=$(git -C ~/SafeVLA-Guard rev-parse --short HEAD) egg=$EGG md5=$(md5sum < $EGG | cut -c1-32) python=$PY carla_module=$($PY -c 'import carla; print(carla.__file__)' 2>&1 | tail -1)" | tee -a $OUT/progress.log
run () { local i=$1 tb=$2; local t0=$(date -u +%FT%TZ) f=$OUT/out/iter$(printf %03d $i)_tb$tb.out
  if start_carla; then $PY tools/diag_rss_max_steer.py --iter $i --tick-before-rss $tb > $f 2>&1; rc=$?; else rc=99; echo CARLA_START_FAILED > $f; fi
  pkill -9 -f CarlaUE4 2>/dev/null
  printf '%d\t%d\t%s\t%d\t%d\t%d\t%s\t%s\t%s\n' $i $tb $t0 $rc $(grep -c 'out of valid input range' $f) $(grep -c 'scene no valid' $f) "$(grep '^DIAG ' $f | cut -c6-)" "$(grep -m1 '^RSSDIAG listen' $f | cut -c16-)" "$(grep '^RSSDIAG wheel' $f | head -8 | sed 's/^RSSDIAG wheel //' | paste -sd';')" >> $OUT/diag_results.tsv
  echo "iter $i tb=$tb exit=$rc $(grep -c 'out of valid input range' $f)" | tee -a $OUT/progress.log; }
i=0
for k in $(seq 1 $N_BASE); do i=$((i+1)); run $i 0; done
for k in $(seq 1 $N_TICK); do i=$((i+1)); run $i 1; done
echo "diag end $(date -u +%FT%TZ)" | tee -a $OUT/progress.log
