#!/bin/bash
# Remaining experiments, unattended, in the order fixed by the research team (16th reply §4):
#   B' (already running) -> D' r06 fill -> G-2 frame diagnostic (21st reply) -> A' -> E1 (SimLingo 360, then ORION 360)
#   -> [stop before E4] -> C'
# v2 (21st reply): main_runner.py with --log-frames (G-1, logging only) is deployed AFTER the D' fill, so the fill
# runs with the same main_runner as D'. The deploy checks that the diff to the running copy is exactly the G-1 patch.
# Each step starts only if the previous one ended normally (no STOP line). Before every campaign:
#   environment check (hold list / driver / egg md5) + diagnostic 10x (0 errors, 70.00 deg) in that campaign's python.
# A' also gets the A-1 instrumentation check (1 run, not part of the campaign); E1 gets 2 monitor-only smokes +
# tools/check_monitor_only.py PASS. Every campaign is packed (results zip + raw zip + env) when it ends.
# Scripts are deployed only after B' has ended (bash reads a running script incrementally).
set +e
D=/home/ubuntu/simlingo/sotif_validation; R=/home/ubuntu/SafeVLA-Guard/sotif_validation
CF=/home/ubuntu/campaign_fix; L=$CF/pipeline.log
PYS=/home/ubuntu/miniconda3/envs/simlingo/bin/python; PYO=/home/ubuntu/miniconda3/envs/orion/bin/python
EGG=/home/ubuntu/carla-src-fix/PythonAPI/carla/dist/carla-0.9.15-py3.8-linux-x86_64.egg
ORION_PP_PRE=/home/ubuntu/carla-src-fix/PythonAPI/carla
ORION_PP_SUF=/home/ubuntu:/home/ubuntu/simlingo/leaderboard:/home/ubuntu/simlingo/scenario_runner:/home/ubuntu/Orion
log () { echo "$(date -u +%FT%TZ) $*" | tee -a $L; }
die () { log "STOP: $*"; exit 1; }

start_carla () {  # logfile
  pkill -9 -f CarlaUE4; sleep 4
  ( cd ~/software/carla0915 && ./CarlaUE4.sh -carla-rpc-port=2000 -quality-level=Epic -RenderOffScreen > $1 2>&1 & )
  for _w in $(seq 1 90); do PYTHONPATH=$EGG $PYS -c "import carla; carla.Client('localhost',2000).get_server_version()" 2>/dev/null && return 0; sleep 2; done
  return 1
}
campaign_running () { pgrep -f '^bash .*campaigns/run_campaign_fix.sh' > /dev/null; }
ended_ok () { grep -q "$1' end:" $CF/$1/progress.log && ! grep -q "STOP" $CF/$1/progress.log; }

env_check () {
  cmp -s <(apt-mark showhold) $CF/env_lock_20261208/2-3_showhold.txt || die "hold list changed"
  [ "$(nvidia-smi --query-gpu=driver_version --format=csv,noheader)" = "580.196.07" ] || die "driver changed"
  [ "$(md5sum < $EGG | cut -c1-32)" = "b7c69bf1aace3254623966f111bfee98" ] || die "egg changed"
  log "env check OK ($1)"
}
diag10 () {  # name python [orion]
  local O=$CF/diag10_$1
  if [ "$3" = orion ]; then
    EGG=$EGG PYBIN=$2 PYPATH_PREFIX=$ORION_PP_PRE PYPATH_SUFFIX=$ORION_PP_SUF OUT=$O N_BASE=10 N_TICK=0 bash $D/tools/diag_rss_max_steer.sh > /dev/null
  else
    EGG=$EGG PYBIN=$2 OUT=$O N_BASE=10 N_TICK=0 bash $D/tools/diag_rss_max_steer.sh > /dev/null
  fi
  local res=$($PYS - $O/diag_results.tsv <<'PY'
import csv, json, sys
rows = list(csv.DictReader(open(sys.argv[1]), delimiter="\t")); bad = []
for r in rows:
    try: u = json.loads(r["diag_json"])["rss_max_steer_used_deg"]
    except Exception: u = None
    if r["exit"] != "0" or int(r["out_of_range_lines"]) or int(r["scene_no_valid_lines"]) or u is None or abs(u - 70.0) >= 0.005:
        bad.append((r["iter"], r["exit"], r["out_of_range_lines"], u))
print(("PASS" if len(rows) == 10 and not bad else "FAIL") + f" runs={len(rows)} bad={bad}")
PY
)
  log "diag10 $1: $res"; case "$res" in PASS*) ;; *) die "diag10 $1 failed";; esac
}
pack () {  # CAMP
  local C=$CF/$1 Z=/home/ubuntu/p0_delivery/${1}_RESULTS_$(date -u +%Y%m%dT%H%M) Rw=/home/ubuntu/p0_delivery/${1}_RAW_$(date -u +%Y%m%dT%H%M)
  { date -u; uname -r; nvidia-smi; apt-mark showhold; } > $C/env_at_completion.txt 2>&1
  rm -rf $Z $Rw; mkdir -p $Z $Rw/runs
  cp $C/ledger.tsv $C/*master*.csv $C/progress.log $C/env_at_completion.txt $C/compute_columns_c.py $Z/ 2>/dev/null
  cp -r $C/validity $Z/; cat $C/validity/*.tsv | awk -F'\t' 'NR==1 || $1!="execution_id"' > $Z/validity_all.tsv
  for e in $(awk -F'\t' 'NR>1{print $1}' $C/ledger.tsv); do mkdir -p $Rw/runs/$e
    cp $C/out/$e.out $C/json/$e.json $Rw/runs/$e/ 2>/dev/null; cp $D/logs/*.$e.* $Rw/runs/$e/ 2>/dev/null; done
  for d in $Z $Rw; do (cd $d && find . -type f ! -name MD5SUMS.txt -print0 | sort -z | xargs -0 md5sum > MD5SUMS.txt); done
  (cd /home/ubuntu/p0_delivery && zip -qr $(basename $Z).zip $(basename $Z) && zip -qr $(basename $Rw).zip $(basename $Rw) && md5sum $(basename $Z).zip $(basename $Rw).zip) | tee -a $L
}
run_camp () {  # CAMP [extra env]
  log "start $1'"; env CAMP=$1 "${@:2}" bash $D/campaigns/run_campaign_fix.sh > /dev/null
  log "$1' script ended: $(tail -1 $CF/$1/progress.log)"
  pack $1
  ended_ok $1 || die "$1' did not end normally"
}

log "pipeline start (waiting for B')"
while campaign_running; do sleep 60; done
ended_ok B || die "B' did not end normally"
pack B
cp $R/campaigns/run_campaign_fix.sh $D/campaigns/ && cp $R/tools/diag_rss_max_steer.sh $D/tools/ \
  && log "deployed run_campaign_fix+diag commit=$(git -C /home/ubuntu/SafeVLA-Guard rev-parse --short HEAD)" || die "deploy"

# 1) D' r06 fill (16th reply §3)
env_check fill
CAMP=D FILL='p1i|droplets|6|Dp-p1i-droplets-r06-20261208T225737|both attempts (225737, retry 225812) ended at tick 0 with KeyError rgb_0' \
  bash $D/campaigns/run_campaign_fix.sh > /dev/null
log "fill: $(grep 'FILL end' $CF/D/progress.log | tail -1)"
pack D

# 1b) deploy main_runner with G-1 (--log-frames); refuse if the diff touches anything but the G-1 lines
diff -u $D/runner/main_runner.py $R/runner/main_runner.py > $CF/G1_main_runner.diff
[ "$(md5sum < $D/runner/main_runner.py | cut -c1-32)" = "10f6adbe4024098a107e3e7a3e00677d" ] || die "running main_runner not the D'/B' copy"
added=$(grep -c '^+[^+]' $CF/G1_main_runner.diff); removed=$(grep -c '^-[^-]' $CF/G1_main_runner.diff)
[ "$removed" -eq 0 ] && [ "$added" -eq 16 ] || die "G-1 diff not as reviewed (added=$added removed=$removed)"
cp $D/runner/main_runner.py $CF/main_runner_DB_10f6adbe.py && cp $R/runner/main_runner.py $D/runner/main_runner.py
log "deployed main_runner G-1 md5=$(md5sum < $D/runner/main_runner.py | cut -c1-32) (diff: $CF/G1_main_runner.diff)"

# 1c) G-2 frame diagnostic (21st reply): separate folders/ledgers, not campaign data; do not wait for analysis
env_check G2
OUT=$CF/G2_SimLingo_Dsettings EIDPFX=G2S LOGFRAMES=1 RUNS='p1i|normal|10;p2b|normal|10;p2b|glare|10' CAMP=D \
  bash $D/campaigns/run_campaign_fix.sh > /dev/null
log "G-2 SimLingo: $(tail -1 $CF/G2_SimLingo_Dsettings/progress.log)"
grep -q "STOP" $CF/G2_SimLingo_Dsettings/progress.log && die "G-2 SimLingo stopped"
OUT=$CF/G2_ORION_Bsettings EIDPFX=G2O LOGFRAMES=1 RUNS='p1i|normal|6;p2b|normal|6' CAMP=B \
  bash $D/campaigns/run_campaign_fix.sh > /dev/null
log "G-2 ORION: $(tail -1 $CF/G2_ORION_Bsettings/progress.log)"
grep -q "STOP" $CF/G2_ORION_Bsettings/progress.log && die "G-2 ORION stopped"
for g in G2_SimLingo_Dsettings G2_ORION_Bsettings; do
  mkdir -p /home/ubuntu/p0_delivery/$g/runs; cp $CF/$g/ledger.tsv $CF/$g/progress.log /home/ubuntu/p0_delivery/$g/
  cp -r $CF/$g/validity /home/ubuntu/p0_delivery/$g/
  for e in $(awk -F'\t' 'NR>1{print $1}' $CF/$g/ledger.tsv); do mkdir -p /home/ubuntu/p0_delivery/$g/runs/$e
    cp $CF/$g/out/$e.out $CF/$g/json/$e.json /home/ubuntu/p0_delivery/$g/runs/$e/ 2>/dev/null; cp $D/logs/*.$e.* /home/ubuntu/p0_delivery/$g/runs/$e/ 2>/dev/null; done
  (cd /home/ubuntu/p0_delivery/$g && find . -type f ! -name MD5SUMS.txt -print0 | sort -z | xargs -0 md5sum > MD5SUMS.txt)
  (cd /home/ubuntu/p0_delivery && zip -qr $g.zip $g && md5sum $g.zip) | tee -a $L
done

# 2) A' with A-1 check
env_check A; diag10 A $PYS
A1=$CF/A1_check; mkdir -p $A1; EID=A1check-p1i-normal-r01-$(date -u +%Y%m%dT%H%M%S)
( cd $D; start_carla $A1/carla.log
  PYTHONPATH=$EGG PYTHON_EGG_CACHE=$CF/egg_cache_fix CARLA_PORT=2000 $PYS runner/main_runner.py --config configs/pair1_intervention.yaml \
    --rss --log-proposed --log-frames --agent simlingo --run-id 1 --tag $EID --execution-id $EID --result-json $A1/$EID.json > $A1/$EID.out 2>&1
  echo "exit=$?" > $A1/exit.txt; pkill -9 -f CarlaUE4 )
AL=$(ls $D/logs/pair1_lead_brake_intervention.rss.simlingo.$EID.r1.log 2>/dev/null)
cols=$(grep -h '^# columns:' $AL 2>/dev/null)
ok=1; for c in proposed_steer proposed_throttle proposed_brake veh_steer cam_frame_ref world_frame_after_tick; do echo "$cols" | grep -qw $c || ok=0; done
[ -s "${AL%.log}.rss.jsonl.gz" ] || ok=0
$PYS $D/tools/rss_validity_check.py --max-steer-deg 70 --console-dir $A1 --out $A1/validity.tsv $AL >> $L 2>&1
log "A-1 check: $(cat $A1/exit.txt) columns+sidecar=$ok verdict=$(awk -F'\t' 'NR==2{print $2}' $A1/validity.tsv)"
[ $ok -eq 1 ] && [ "$(awk -F'\t' 'NR==2{print $2}' $A1/validity.tsv)" = OK ] || die "A-1 check failed"
run_camp A

# 3) E1: SimLingo 240 then ORION 240, after 2 monitor-only smokes
env_check E1; diag10 E1S $PYS; diag10 E1O $PYO orion
SM=$CF/E1_smoke; mkdir -p $SM
for who in simlingo orion; do
  EID=E1smoke-$who-p1i-normal-r01-$(date -u +%Y%m%dT%H%M%S)
  ( cd $D; start_carla $SM/carla_$who.log
    if [ $who = simlingo ]; then
      PYTHONPATH=$EGG PYTHON_EGG_CACHE=$CF/egg_cache_fix CARLA_PORT=2000 $PYS launchers/simlingo_unified/run_unified.py run -- \
        --config configs/pair1_intervention_orion.yaml --rss --monitor-only --log-proposed --log-frames --agent simlingo \
        --run-id 1 --tag $EID --execution-id $EID --result-json $SM/$EID.json > $SM/$EID.out 2>&1
    else
      PYTHONPATH=$ORION_PP_PRE:$EGG:$ORION_PP_SUF PYTHON_EGG_CACHE=$CF/egg_cache_fix CARLA_PORT=2000 \
      SOTIF_ORION_NO_SPEED_CAP=1 SOTIF_ORION_SPEED_GAIN=1.0 SOTIF_ORION_LKA=1 $PYO runner/main_runner.py \
        --config configs/pair1_intervention_orion.yaml --rss --monitor-only --log-proposed --log-frames --agent orion \
        --run-id 1 --tag $EID --execution-id $EID --result-json $SM/$EID.json > $SM/$EID.out 2>&1
    fi
    pkill -9 -f CarlaUE4 )
  SL=$(ls $D/logs/pair1_lead_brake_intervention_orion.rss.monitoronly.$who.$EID.r1.log 2>/dev/null)
  $PYS $D/tools/check_monitor_only.py $SL 2>&1 | tee -a $SM/check_monitor_only.txt | tee -a $L
  $PYS $D/tools/rss_validity_check.py --max-steer-deg 70 --console-dir $SM --out $SM/validity_$who.tsv $SL >> $L 2>&1
  grep -q '^PASS' <(tail -1 $SM/check_monitor_only.txt) || die "E1 smoke $who: check_monitor_only not PASS"
  [ "$(awk -F'\t' 'NR==2{print $2}' $SM/validity_$who.tsv)" = OK ] || die "E1 smoke $who: validity not OK"
done
run_camp E1S
env_check E1O
run_camp E1O

# 4) E4 needs the research answers Q-e / Q-f (17th reply) -> stop here and report; C' follows E4.
log "pipeline paused before E4 (awaiting Q-e/Q-f). C' follows E4 per 16th reply §4."
