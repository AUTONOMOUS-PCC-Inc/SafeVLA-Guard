#!/bin/bash
# P0 pilot (2026-11-10 instruction §3(3), approved 2026-12-07 "P0 착수 승인"):
#   campaign D settings unchanged -- SimLingo via launchers/simlingo_unified (governor 7.8/9.5 + LKA),
#   ORION yaml, normal condition, --rss (active) --log-proposed, fresh CARLA per run.
#   pair1_intervention_orion x 10 + pair2_baseline_orion x 10.
# Rules: unique execution_id per attempt; failed attempts are kept and retried ONCE with a new
#   execution_id (note=retry_of:<id>); 3 consecutive failed attempts -> stop and report.
# Usage: bash campaigns/run_p0.sh            (from anywhere; runs in the execution folder)
set +e
D=/home/ubuntu/simlingo/sotif_validation; cd $D
PY=/home/ubuntu/miniconda3/envs/simlingo/bin/python
OUT=${OUT:-/home/ubuntu/p0_runs}
# EGG/PFX overrides exist only for the research 2026-12-08 §3-3 check (diagnostic egg); defaults = P0 as run.
[ -n "$EGG" ] && export PYTHON_EGG_CACHE=$OUT/egg_cache
EGG=${EGG:-/home/ubuntu/carla-src/PythonAPI/carla/dist/carla-0.9.15-py3.8-linux-x86_64.egg}
PFX=${PFX:-P0}
export PYTHONPATH="$EGG"; export CARLA_PORT=2000
LAUNCH=$D/launchers/simlingo_unified/run_unified.py
OUT=${OUT:-/home/ubuntu/p0_runs}; mkdir -p $OUT/json $OUT/out
LEDGER=$OUT/p0_ledger.tsv; PROG=$OUT/p0_progress.log
N=${N:-10}
CELLS=("pair1_intervention_orion|pair1_int" "pair2_baseline_orion|pair2_base")
[ -f $LEDGER ] || printf 'execution_id\tconfig\tcell\tcondition\trun\tattempt_start_utc\tattempt_end_utc\twall_s\texit\tnote\tlog\n' > $LEDGER

start_carla () {
  pkill -9 -f CarlaUE4 2>/dev/null; sleep 4
  ( cd ~/software/carla0915 && ./CarlaUE4.sh -carla-rpc-port=2000 -quality-level=Epic -RenderOffScreen > $OUT/carla.log 2>&1 & )
  for i in $(seq 1 90); do $PY -c "import carla; carla.Client('localhost',2000).get_server_version()" 2>/dev/null && return 0; sleep 2; done
  return 1
}

consec_fail=0
attempt () {  # cfg cell n note -> sets LAST_OK
  local cfg=$1 cell=$2 n=$3 note=$4
  local eid=$PFX-$cell-normal-r$(printf %02d $n)-$(date -u +%Y%m%dT%H%M%S)
  local t0=$(date -u +%FT%TZ) s=$(date +%s) rc
  echo "--- $eid ($t0) ---" | tee -a $PROG
  if start_carla; then
    $PY $LAUNCH run -- --config configs/$cfg.yaml --rss --log-proposed --agent simlingo \
        --run-id $n --tag $eid --execution-id $eid --result-json $OUT/json/$eid.json \
        > $OUT/out/$eid.out 2>&1
    rc=$?
  else
    rc=99; note="${note:+$note;}carla_start_failed"
  fi
  pkill -9 -f CarlaUE4 2>/dev/null
  local t1=$(date -u +%FT%TZ) w=$(( $(date +%s) - s ))
  local log=$(ls logs/*.$eid.r$n.log 2>/dev/null | head -1)
  [ $rc -ne 0 ] && note="${note:+$note;}exit=$rc"
  [ -z "$log" ] && [ $rc -eq 0 ] && { note="${note:+$note;}no_log"; rc=98; }
  printf '%s\t%s\t%s\tnormal\t%d\t%s\t%s\t%d\t%d\t%s\t%s\n' $eid $cfg $cell $n $t0 $t1 $w $rc "${note:-}" "${log:-}" >> $LEDGER
  echo "$eid exit=$rc wall=${w}s note=${note:-}" | tee -a $PROG
  LAST_EID=$eid
  if [ $rc -eq 0 ]; then consec_fail=0; LAST_OK=1; else consec_fail=$((consec_fail+1)); LAST_OK=0; fi
  if [ $consec_fail -ge 3 ]; then
    echo "STOP: 3 consecutive failed attempts $(date -u +%FT%TZ)" | tee -a $PROG; exit 3
  fi
}

echo "$PFX start $(date -u +%FT%TZ) commit=$(git -C ~/SafeVLA-Guard rev-parse HEAD) egg_md5=$(md5sum < $EGG | cut -c1-32) instance=$(curl -s -m 2 -H "X-aws-ec2-metadata-token: $(curl -s -m 2 -X PUT http://169.254.169.254/latest/api/token -H 'X-aws-ec2-metadata-token-ttl-seconds: 60')" http://169.254.169.254/latest/meta-data/instance-type)" | tee -a $PROG
for c in "${CELLS[@]}"; do
  IFS='|' read -r CFG CELL <<< "$c"
  for n in $(seq 1 $N); do
    attempt $CFG $CELL $n ""
    [ $LAST_OK -eq 1 ] || attempt $CFG $CELL $n "retry_of:$LAST_EID"
  done
done
echo "P0 end $(date -u +%FT%TZ)" | tee -a $PROG
