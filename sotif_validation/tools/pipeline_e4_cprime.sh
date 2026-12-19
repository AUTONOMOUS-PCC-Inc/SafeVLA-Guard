#!/bin/bash
# E4 -> C' continuation (research 25th reply: Q-k..Q-n answered, stop before E4 lifted; E4 = 300 runs).
# Waits for pipeline_after_bprime.sh to reach "pipeline paused before E4" (= E1O ended normally), then:
#   deploy run_campaign_fix.sh and runner/main_runner.py from commit $E4C (the copies they replace must be the 00fdd1f ones;
#   main_runner only gains --log-applied, 27th reply: +10/-1 lines)
#   E1O + pair1_baseline glare x30 (30th reply Q-q, same E1O folder/ledger, repacked)
#   -> E4A Layer A dummy 120 -> E4F fault 60 -> replay RSS ON (SimLingo 30, ORION 30)
#   -> replay RSS OFF (SimLingo 30, ORION 30) only after $CF/E4_RSSOFF_APPROVED exists (research 27th reply approved the
#      NA_RSS_OFF verdict with conditions 1-5) -> A20M 240 (34th reply) -> C'.
# Same rules as before: env check + diag 10x before each block (30th reply (2): also before E4F and the RSS OFF block), every block packed, any STOP ends the pipeline.
# Run from a copy outside the checkout:  E4C=<commit> bash $CF/pipeline_e4_cprime.sh
set +e
E4C=${E4C:?set E4C=<commit with the E4 modes>}
D=/home/ubuntu/simlingo/sotif_validation; REPO=/home/ubuntu/SafeVLA-Guard
CF=/home/ubuntu/campaign_fix; L=$CF/pipeline_e4.log; P2=$CF/pipeline.log
PYS=/home/ubuntu/miniconda3/envs/simlingo/bin/python; PYO=/home/ubuntu/miniconda3/envs/orion/bin/python
EGG=/home/ubuntu/carla-src-fix/PythonAPI/carla/dist/carla-0.9.15-py3.8-linux-x86_64.egg
ORION_PP_PRE=/home/ubuntu/carla-src-fix/PythonAPI/carla
ORION_PP_SUF=/home/ubuntu:/home/ubuntu/simlingo/leaderboard:/home/ubuntu/simlingo/scenario_runner:/home/ubuntu/Orion
log () { echo "$(date -u +%FT%TZ) $*" | tee -a $L; }
die () { log "STOP: $*"; exit 1; }
campaign_running () { pgrep -f '^bash .*campaigns/run_campaign_fix.sh' > /dev/null; }
# 30th reply (1): folders run more than once (E1O subset, E4RS/E4RO ON+OFF) -> the LAST line must be the end line
# 32nd reply: and that end line must have been written by THIS run (lines after the count taken before it started)
N0=0
ended_ok () { tail -n +$((N0 + 1)) $CF/$1/progress.log 2>/dev/null | grep -q "$1' end:" && tail -1 $CF/$1/progress.log | grep -q "$1' end:" \
  && ! tail -n +$((N0 + 1)) $CF/$1/progress.log | grep -q "STOP"; }   # 40th: E1O keeps its old STOP line

env_check () {
  cmp -s <(apt-mark showhold) $CF/env_lock_20261208/2-3_showhold.txt || die "hold list changed"
  [ "$(nvidia-smi --query-gpu=driver_version --format=csv,noheader)" = "580.196.07" ] || die "driver changed"
  [ "$(md5sum < $EGG | cut -c1-32)" = "b7c69bf1aace3254623966f111bfee98" ] || die "egg changed"
  log "env check OK ($1)"
}
diag10 () {  # name python [orion]
  local O=$CF/diag10_$1_$(date -u +%Y%m%dT%H%M%S)   # 49th: new folder per call (diag script appends to an existing tsv)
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
pack () {  # CAMP  (E4 packs also carry the analysis scripts (25th reply §3) and, for replay, the source logs)
  local C=$CF/$1 Z=/home/ubuntu/p0_delivery/${1}_RESULTS_$(date -u +%Y%m%dT%H%M) Rw=/home/ubuntu/p0_delivery/${1}_RAW_$(date -u +%Y%m%dT%H%M)
  { date -u; uname -r; nvidia-smi; apt-mark showhold; } > $C/env_at_completion.txt 2>&1
  rm -rf $Z $Rw; mkdir -p $Z $Rw/runs
  cp $C/ledger.tsv $C/*master*.csv $C/progress.log $C/env_at_completion.txt $C/compute_columns_c.py $Z/ 2>/dev/null
  cp -r $C/validity $Z/; cat $C/validity/*.tsv | awk -F'\t' 'NR==1 || $1!="execution_id"' > $Z/validity_all.tsv
  cp $L $Z/pipeline_e4.log; cp $CF/pipeline.log $Z/pipeline_after_bprime.log 2>/dev/null   # 30th reply (3): deployed commit/md5
  case $1 in E4*) mkdir -p $Z/analysis; cp $D/runner/analyze_determinism.py $D/report/gen_report.py $Z/analysis/ ;; esac
  case $1 in E4R*) mkdir -p $Rw/replay_source; cp $C/source/* $Rw/replay_source/ ;; esac
  # 38th reply §2: the monitor-only smoke (own folder, not in the A20M ledger) goes into the A20M results zip
  case $1 in A20M) mkdir -p $Z/smoke; cp -r $SMO/ledger.tsv $SMO/progress.log $SMO/check_monitor_only.txt $SMO/json $SMO/validity $SMO/out $Z/smoke/ 2>/dev/null
                   cp $D/logs/*.$SE.* $Z/smoke/ 2>/dev/null ;; esac
  for e in $(awk -F'\t' 'NR>1{print $1}' $C/ledger.tsv); do mkdir -p $Rw/runs/$e
    cp $C/out/$e.out $C/json/$e.json $Rw/runs/$e/ 2>/dev/null; cp $D/logs/*.$e.* $Rw/runs/$e/ 2>/dev/null; done
  for d in $Z $Rw; do (cd $d && find . -type f ! -name MD5SUMS.txt -print0 | sort -z | xargs -0 md5sum > MD5SUMS.txt); done
  (cd /home/ubuntu/p0_delivery && zip -qr $(basename $Z).zip $(basename $Z) && zip -qr $(basename $Rw).zip $(basename $Rw) && md5sum $(basename $Z).zip $(basename $Rw).zip) | tee -a $L
}
camp () {  # CAMP [extra env] -- run (no pack), die on STOP
  N0=$(cat $CF/$1/progress.log 2>/dev/null | wc -l)
  log "start $1' ${*:2} (progress.log lines before: $N0)"; env CAMP=$1 "${@:2}" bash $D/campaigns/run_campaign_fix.sh > /dev/null
  log "$1' script ended: $(tail -1 $CF/$1/progress.log)"
  ended_ok $1 || { pack $1; die "$1' did not end normally"; }
}
replay_source () {  # CAMP E1CAMP -> sets SRC, SRCNOTE (E1 r01 of pair1_int normal, verdict OK; copied into $CF/<CAMP>/source)
  local row=$(awk -F'\t' 'NR>1 && $4=="pair1_lead_brake_intervention_orion" && $5=="normal" && $7==1 && $12=="OK"' $CF/$2/ledger.tsv | tail -1)
  [ -n "$row" ] || die "$1: no OK r01 for pair1_int normal in $2"
  local eid=$(echo "$row" | cut -f1) lg=$(echo "$row" | cut -f14)
  mkdir -p $CF/$1/source; cp $D/$lg $CF/$1/source/ || die "$1: source log copy"
  SRC=$CF/$1/source/$(basename $lg); local m=$(md5sum < $SRC | cut -c1-32)
  [ "$m" = "$(md5sum < $D/$lg | cut -c1-32)" ] || die "$1: source copy md5 mismatch"
  PYTHONPATH=$EGG:$D/agents $PYS -c "from replay_agent import load_control_sequence as f; s=f('$SRC'); print(len(s))" > $CF/$1/source/n_ticks.txt 2>&1 \
    || die "$1: source log not replayable ($(tail -1 $CF/$1/source/n_ticks.txt))"
  SRCNOTE="replay_src:$eid;src_log_md5:$m"
  log "$1 source: $eid md5=$m ticks=$(cat $CF/$1/source/n_ticks.txt)"
}

STOPPED_EID=E1Op-p2b-glare-r02-20261217T083358
if [ "${RESUME_E1O:-0}" = 1 ]; then
  # 40th reply Q-r (ga): E1O stopped at $STOPPED_EID (STEER_ANOMALY, sidecar frame offset). Resume: keep that row,
  # fill the same cell once, run the remaining E1O runs, then continue below. Nothing may be running.
  log "E4/C' pipeline start, E4C=$E4C, RESUME_E1O=1 (40th reply)"
  campaign_running && die "a campaign is running"
  # 46th reply §2: only two start states are allowed
  #  (i)  last line of E1O progress.log = the STOP line of $STOPPED_EID (nothing deployed yet)
  #  (ii) the fill attempt $INTERRUPTED_EID was cut by the dev autostop shutdown (12-18 13:18Z): last line = its
  #       "--- <eid> (" line right after "FILL start ... fill_of=$STOPPED_EID", ledger = 302 rows ending with
  #       $STOPPED_EID, no tick log / sidecar for that eid (the 3 approved files are already deployed)
  INTERRUPTED_EID=E1Op-p2b-glare-r02-20261218T131609
  RL=$(awk 'NR>1' $CF/E1O/ledger.tsv | wc -l); RLAST=$(tail -1 $CF/E1O/ledger.tsv | cut -f1)
  if tail -1 $CF/E1O/progress.log | grep -q "STOP: gate verdict STEER_ANOMALY on the fix build ($STOPPED_EID)"; then
    RESUME_STATE=i
  elif tail -1 $CF/E1O/progress.log | grep -q -- "--- $INTERRUPTED_EID (" \
     && tail -2 $CF/E1O/progress.log | head -1 | grep -q "FILL start: pair2_cut_in_baseline_orion glare r2 fill_of=$STOPPED_EID" \
     && [ "$RL" -eq 302 ] && [ "$RLAST" = "$STOPPED_EID" ] \
     && ! ls $D/logs/*.$INTERRUPTED_EID.* > /dev/null 2>&1; then
    RESUME_STATE=ii
  else
    die "E1O resume: start state is neither (i) nor (ii) (ledger rows=$RL last=$RLAST; last line: $(tail -1 $CF/E1O/progress.log | cut -c1-120))"
  fi
  log "E1O resume start state ($RESUME_STATE)"
else
  log "E4/C' pipeline start, E4C=$E4C (waiting for pipeline_after_bprime to pause before E4)"
  until grep -q "pipeline paused before E4" $P2 2>/dev/null; do
    grep -q "STOP" $P2 2>/dev/null && die "pipeline_after_bprime stopped: $(grep STOP $P2 | tail -1)"
    sleep 300
  done
  while campaign_running; do sleep 60; done
  ended_ok E1O || die "E1O did not end normally"
fi

# deploy: the copy replaced must be the reviewed 00fdd1f one; the new one adds only the E4 modes
if [ "${RESUME_STATE:-}" = ii ]; then
  # 46th reply §2: keep the 3 files deployed at 12-18 13:11:47Z; only verify the approved md5s (44th reply §2)
  for pair in "campaigns/run_campaign_fix.sh f261a9278eaf1cebc5665a07d7005c11" "runner/main_runner.py e5575319e364547a8304614cd0dd0d3a" \
              "tools/frame_offset_check.py 59341aca7833ec9f91343a3adbf0b58f"; do
    set -- $pair; m=$(md5sum < $D/$1 | cut -c1-32)
    [ "$m" = "$2" ] || die "deployed $1 md5=$m != approved $2"
    log "verified deployed $1 md5=$m (approved, not re-deployed)"
  done
else
NEW=$CF/run_campaign_fix_$E4C.sh
git -C $REPO show $E4C:sotif_validation/campaigns/run_campaign_fix.sh > $NEW || die "git show $E4C"
[ "$(md5sum < $D/campaigns/run_campaign_fix.sh)" = "$(git -C $REPO show 00fdd1f:sotif_validation/campaigns/run_campaign_fix.sh | md5sum)" ] \
  || die "deployed run_campaign_fix.sh is not the 00fdd1f copy"
diff -u $D/campaigns/run_campaign_fix.sh $NEW > $CF/E4_run_campaign_fix.diff
cp $D/campaigns/run_campaign_fix.sh $CF/run_campaign_fix_00fdd1f.sh && cp $NEW $D/campaigns/run_campaign_fix.sh || die "deploy"
log "deployed run_campaign_fix.sh @$E4C md5=$(md5sum < $D/campaigns/run_campaign_fix.sh | cut -c1-32) (diff: $CF/E4_run_campaign_fix.diff)"
NEWM=$CF/main_runner_$E4C.py
git -C $REPO show $E4C:sotif_validation/runner/main_runner.py > $NEWM || die "git show main_runner"
[ "$(md5sum < $D/runner/main_runner.py)" = "$(git -C $REPO show 00fdd1f:sotif_validation/runner/main_runner.py | md5sum)" ] \
  || die "deployed main_runner.py is not the 00fdd1f (G-1) copy"
diff -u $D/runner/main_runner.py $NEWM > $CF/E4_main_runner.diff
added=$(grep -c '^+[^+]' $CF/E4_main_runner.diff); removed=$(grep -c '^-[^-]' $CF/E4_main_runner.diff)
[ "$added" -eq 10 ] && [ "$removed" -eq 1 ] || die "main_runner diff not as reviewed (added=$added removed=$removed)"
cp $D/runner/main_runner.py $CF/main_runner_G1_00fdd1f.py && cp $NEWM $D/runner/main_runner.py || die "deploy main_runner"
log "deployed main_runner.py @$E4C md5=$(md5sum < $D/runner/main_runner.py | cut -c1-32) (diff: $CF/E4_main_runner.diff)"
# 40th reply Q-s: frame alignment checker used by the gate (new file)
[ -e $D/tools/frame_offset_check.py ] && die "tools/frame_offset_check.py already exists in the execution folder"
git -C $REPO show $E4C:sotif_validation/tools/frame_offset_check.py > $D/tools/frame_offset_check.py || die "deploy frame_offset_check.py"
log "deployed tools/frame_offset_check.py @$E4C md5=$(md5sum < $D/tools/frame_offset_check.py | cut -c1-32)"
fi

if [ "${RESUME_E1O:-0}" = 1 ]; then
  env_check E1O-resume; diag10 E1O_resume $PYO orion
  # one fill of the stopped cell (p2b, glare, r02), new execution id; the stopped row stays in the ledger
  N0=$(wc -l < $CF/E1O/progress.log)
  WHY="sidecar frame offset 0 from tick 7"
  [ "$RESUME_STATE" = ii ] && WHY="$WHY;prior_fill_attempt=$INTERRUPTED_EID interrupted before tick 0 by dev autostop shutdown"
  env CAMP=E1O FILL="p2b|glare|2|$STOPPED_EID|$WHY" bash $D/campaigns/run_campaign_fix.sh > /dev/null
  tail -n +$((N0 + 1)) $CF/E1O/progress.log | grep -q "FILL end: exit=0 verdict=OK" \
    || die "E1O fill did not end OK: $(tail -n +$((N0 + 1)) $CF/E1O/progress.log | grep 'FILL end' | tail -1)"
  log "E1O fill: $(tail -n +$((N0 + 1)) $CF/E1O/progress.log | grep 'FILL end' | tail -1)"
  camp E1O                                   # remaining runs; done_ok skips the 301 OK + the fill
  k=$(awk -F'\t' 'NR>1 && $12=="OK" && $4!="pair1_lead_brake_baseline_orion"' $CF/E1O/ledger.tsv | wc -l)
  [ "$k" -eq 360 ] || die "E1O: valid runs before p1b $k != 360"
  log "E1O 360 valid (incl. 1 fill); invalid row kept: $STOPPED_EID"
fi

# E1O + pair1_baseline glare x30 (30th reply Q-q): ORION, B' settings, monitor-only, subset in the E1O folder
env_check E1O-p1b; diag10 E1O_p1b $PYO orion
camp E1O E1O_P1B=1 RUNS='p1b|glare|30'
pack E1O
k=$(awk -F'\t' 'NR>1 && $4=="pair1_lead_brake_baseline_orion" && $5=="glare" && $12=="OK"' $CF/E1O/ledger.tsv | wc -l)   # 32nd reply §2
[ "$k" -eq 30 ] || die "E1O p1b: valid runs $k != 30"
k=$(awk -F'\t' 'NR>1 && $12=="OK"' $CF/E1O/ledger.tsv | wc -l)   # 40th reply: 390 (360 + glare 30)
[ "$k" -eq 390 ] || die "E1O: valid runs $k != 390"
log "E1O end (incl. p1b glare): $(tail -1 $CF/E1O/progress.log | cut -d' ' -f2-)"

# E4 Layer A (120) + fault (60), dummy agent, simlingo python
env_check E4A; diag10 E4 $PYS
camp E4A; pack E4A
env_check E4F; diag10 E4F $PYS
camp E4F; pack E4F

# E4 replay, RSS ON
env_check E4R; diag10 E4RO $PYO orion
replay_source E4RS E1S; SRC_S=$SRC; NOTE_S=$SRCNOTE
replay_source E4RO E1O; SRC_O=$SRC; NOTE_O=$SRCNOTE
camp E4RS REPLAY_LOG=$SRC_S REPLAY_NOTE=$NOTE_S RUNS='p1i|rsson|30'
camp E4RO REPLAY_LOG=$SRC_O REPLAY_NOTE=$NOTE_O RUNS='p1i|rsson|30'

# E4 replay, RSS OFF: needs research approval of the NA_RSS_OFF verdict (approved in the 27th reply, conditions 1-5)
if [ ! -e $CF/E4_RSSOFF_APPROVED ]; then
  log "waiting for $CF/E4_RSSOFF_APPROVED (RSS-OFF replay verdict rule)"
  until [ -e $CF/E4_RSSOFF_APPROVED ]; do sleep 300; done
  log "approval found: $(head -1 $CF/E4_RSSOFF_APPROVED)"
fi
env_check E4R-off; diag10 E4Roff_S $PYS; diag10 E4Roff_O $PYO orion
camp E4RS E4_RSSOFF_NA_OK=1 REPLAY_LOG=$SRC_S REPLAY_NOTE=$NOTE_S RUNS='p1i|rssoff|30'
camp E4RO E4_RSSOFF_NA_OK=1 REPLAY_LOG=$SRC_O REPLAY_NOTE=$NOTE_O RUNS='p1i|rssoff|30'
pack E4RS; pack E4RO
for c in E4RS E4RO; do
  k=$(awk -F'\t' 'NR>1 && ($12=="OK" || $12=="NA_RSS_OFF")' $CF/$c/ledger.tsv | wc -l)
  log "$c final: $(tail -1 $CF/$c/progress.log | cut -d' ' -f2-) valid_rows=$k"
  [ "$k" -eq 60 ] || die "$c: valid runs $k != 60"
done
log "E4 done: E4A $(tail -1 $CF/E4A/progress.log | cut -d' ' -f3-) | E4F $(tail -1 $CF/E4F/progress.log | cut -d' ' -f3-)"

# A20M: SimLingo ~20 m/s monitor-only 240 runs (34th reply §2), after E4, before C'
env_check A20M; diag10 A20M $PYS
# 36th reply §3: 1-run smoke in its own folder (not in the A20M ledger): same script/args as A20M, then require
# JSON monitor_only=true + supervisor_mode=monitor_only, check_monitor_only.py PASS and validity OK
SMO=$CF/A20M_smoke
env CAMP=A20M OUT=$SMO EIDPFX=A20Msmoke RUNS='p1i|normal|1' bash $D/campaigns/run_campaign_fix.sh > /dev/null
SE=$(awk -F'\t' 'NR>1 && $12=="OK"{print $1}' $SMO/ledger.tsv | tail -1); [ -n "$SE" ] || die "A20M smoke: no OK run"
SJ=$($PYS -c "import json; d=json.load(open('$SMO/json/$SE.json')); print(d.get('monitor_only'), d.get('supervisor_mode'))")
SL=$(awk -F'\t' -v e=$SE '$1==e{print $14}' $SMO/ledger.tsv)
$PYS $D/tools/check_monitor_only.py $D/$SL > $SMO/check_monitor_only.txt 2>&1
log "A20M smoke $SE: json=($SJ) check_monitor_only=$(tail -1 $SMO/check_monitor_only.txt | cut -c1-80)"
[ "$SJ" = "True monitor_only" ] || die "A20M smoke: JSON not monitor-only ($SJ)"
grep -q '^PASS' <(tail -1 $SMO/check_monitor_only.txt) || die "A20M smoke: check_monitor_only not PASS"
camp A20M; pack A20M
# 36th reply §2: exactly 240 valid runs, 30 in each of the 8 cells (2 cells x 4 conditions)
chk=$(awk -F'\t' 'NR>1 && $11=="0" && $12=="OK"{n++; c[$4"|"$5]++} END{bad=0; k=0; for (x in c) {k++; if (c[x]!=30) bad++}; print n+0, k, bad}' $CF/A20M/ledger.tsv)
log "A20M count: valid cells cells_not_30 = $chk"
[ "$chk" = "240 8 0" ] || die "A20M: count check failed ($chk)"

# C' (16th reply §4: after E4)
env_check C; diag10 C $PYS
camp C; pack C
log "pipeline end: all campaigns done (E4 300, A20M 240, C' 480 planned)"
