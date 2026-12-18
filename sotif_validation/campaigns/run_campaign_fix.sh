#!/bin/bash
# Re-run of the paper campaigns with the RSS max-steer fix (research 2026-12-08 12th reply, A1-A3).
# Settings are those of the original campaign scripts; only three things differ:
#   (1) client egg = ~/carla-src-fix build (fix.patch only)   (2) P0 instrumentation (sidecar, --execution-id,
#   --log-proposed, as in P0)   (3) F3 validity gate after every run.
# Usage: CAMP=D|B|A|C|E1S|E1O bash campaigns/run_campaign_fix.sh
#        fill one empty run (research 16th reply §3): CAMP=D FILL='p1i|droplets|6|<eid of last failed attempt>|<reason>'
#        (single attempt, no retry, ledger note fill_of:<eid>;reason=..., appended to the same campaign folder)
#        subset of runs (21st reply G-2 diagnostic): RUNS='p1i|normal|10;p2b|glare|10' (cell|cond|n runs, r01..rNN)
#        LOGFRAMES=1 adds --log-frames (21st reply G-1; default on for A, C, E1S, E1O; off for D, B as run)
#        EIDPFX overrides the execution-id prefix (default <CAMP>p)
#        every OK run also passes tools/frame_offset_check.py (40th reply Q-s), else verdict FRAME_OFFSET -> stop
#        CAMP=A20M (34th reply): SimLingo ~20 m/s monitor-only, A' settings, p1i+p2i x4x30 = 240, lks_enabled=OFF in its master
#        E1O_P1B=1 RUNS='p1b|glare|30' (30th reply Q-q): E1O pair1_baseline glare subset, same folder/ledger
#        E4 (research 25th reply §2): CAMP=E4A Layer A dummy 4 configs x30 (--rss, no condition, --failsafe-brake 0.30)
#          CAMP=E4F fault injection pair1_int + pair2_int x30 (--fault-tick 50); CAMP=E4RS / E4RO fixed-action replay of
#          the E1 r01 pair1_int normal run (proposed_*), REPLAY_LOG=<source log> REPLAY_NOTE=<ledger note>, conditions
#          rsson / rssoff. rssoff runs have no supervisor, so the checker can only say UNCHECKED; they run only with
#          E4_RSSOFF_NA_OK=1 (research approval, 27th reply) and are recorded as NA_RSS_OFF only if: nothing checkable, no RSS
#          console error, no sidecar, tick log consecutive with the source's tick count, applied_* == source proposed_* (1e-6).
#          All E4 modes: Epic, server restart per run (Q-k/Q-n), same gate and stop rules.
#
# Gate (10th research reply §4, fixed before the re-run):
#   every run is judged right after it ends by tools/rss_validity_check.py and recorded in the ledger.
#   RSS_INVALID / STEER_ANOMALY / UNCHECKED on the fix build -> STOP before any re-run and report.
# Stop conditions (12th reply §3): any invalid run; >= 3 failed attempts (exit != 0) in one cell
#   (cell = scenario x condition); free disk < 20 GB. Nothing else removes or re-runs a run.
# A failed attempt (exit != 0 / no log) is kept and retried once with a new execution_id (P0 rule).
# Restart-safe: runs already OK in the ledger are skipped.
set +e
CAMP=${CAMP:?set CAMP=D}
D=/home/ubuntu/simlingo/sotif_validation; cd $D
PY=/home/ubuntu/miniconda3/envs/simlingo/bin/python      # checker / CSV tools always run here
EGG=/home/ubuntu/carla-src-fix/PythonAPI/carla/dist/carla-0.9.15-py3.8-linux-x86_64.egg
export CARLA_PORT=2000
OUT=${OUT:-/home/ubuntu/campaign_fix/$CAMP}; mkdir -p $OUT/json $OUT/out $OUT/validity
export PYTHON_EGG_CACHE=$OUT/../egg_cache_fix
N=${N:-30}
MODEFLAG=""; LOGMID=""     # monitor-only (E1): MODEFLAG=--monitor-only, log name .rss.monitoronly.<agent>.
LEDGER=$OUT/ledger.tsv; PROG=$OUT/progress.log

ORION_CELLS=( "configs/pair1_baseline_orion.yaml|pair1_lead_brake_baseline_orion|p1b"
              "configs/pair1_intervention_orion.yaml|pair1_lead_brake_intervention_orion|p1i"
              "configs/pair2_baseline_orion.yaml|pair2_cut_in_baseline_orion|p2b"
              "configs/pair2_intervention_orion.yaml|pair2_cut_in_intervention_orion|p2i" )
SIM_CELLS=( "configs/pair1_baseline.yaml|pair1_lead_brake_baseline|p1b"
            "configs/pair1_intervention.yaml|pair1_lead_brake_intervention|p1i"
            "configs/pair2_baseline.yaml|pair2_cut_in_baseline|p2b"
            "configs/pair2_intervention.yaml|pair2_cut_in_intervention|p2i" )
ALL_CONDS=( "정상|normal|" "안개|fog|--fog 70" "물방울|droplets|--droplets" "역광|glare|--glare 60:150" )
CC_D="/home/ubuntu/Desktop/캠페인D_480_2026-08-19/compute_columns_c.py"     # = C's copy (md5 5add2178…)
ORION_PYPATH="/home/ubuntu/carla-src-fix/PythonAPI/carla:$EGG:/home/ubuntu:/home/ubuntu/simlingo/leaderboard:/home/ubuntu/simlingo/scenario_runner:/home/ubuntu/Orion"
case $CAMP in
  A|C|E1S|E1O|A20M) LOGFRAMES=${LOGFRAMES:-1} ;;
esac
GENLOG=0; BASENOTE=""   # E4: log found by execution id (dummy/replay/fault names differ); note prefix on every row
case $CAMP in
  D)  # original: ~/Desktop/캠페인D_480_2026-08-19/run_Dfull.sh (SimLingo LKS ON ~7.7 m/s governor, ORION configs)
      AGENT=simlingo
      RPY=$PY
      export PYTHONPATH="$EGG"
      LAUNCH=$D/launchers/simlingo_unified/run_unified.py
      RUN=( $RPY $LAUNCH run -- )
      CC_SRC="/home/ubuntu/Desktop/캠페인D_480_2026-08-19/compute_columns_c.py"
      CSV=$OUT/campaignDp_480_SimLingo_lowspeed_LKSon_master.csv
      CONDS=( "정상|normal|" "안개|fog|--fog 70" "물방울|droplets|--droplets" "역광|glare|--glare 60:150" )
      CELLS=( "configs/pair1_baseline_orion.yaml|pair1_lead_brake_baseline_orion|p1b"
              "configs/pair1_intervention_orion.yaml|pair1_lead_brake_intervention_orion|p1i"
              "configs/pair2_baseline_orion.yaml|pair2_cut_in_baseline_orion|p2b"
              "configs/pair2_intervention_orion.yaml|pair2_cut_in_intervention_orion|p2i" ) ;;
  B)  # research 14th reply §2: settings of original campaign B (run_orion_campaign.sh / run_orion_fill.sh, all wrappers
      # route through these two and set the same values). ORION + LKA, ORION configs, uncapped speed, gain 1.0.
      AGENT=orion
      RPY=/home/ubuntu/miniconda3/envs/orion/bin/python
      # original: CARLA_API=~/carla-src/PythonAPI/carla (pure-python 'agents' pkg) + campaign egg -> fix tree for both
      export PYTHONPATH="/home/ubuntu/carla-src-fix/PythonAPI/carla:$EGG:/home/ubuntu:/home/ubuntu/simlingo/leaderboard:/home/ubuntu/simlingo/scenario_runner:/home/ubuntu/Orion"
      export SOTIF_ORION_NO_SPEED_CAP=1 SOTIF_ORION_SPEED_GAIN=1.0 SOTIF_ORION_LKA=1
      LAUNCH=$D/runner/main_runner.py
      RUN=( $RPY $LAUNCH )
      CC_SRC="/home/ubuntu/Desktop/캠페인D_480_2026-08-19/compute_columns_c.py"
      CSV=$OUT/campaignBp_480_ORION_LKSon_master.csv
      CONDS=( "정상|normal|" "안개|fog|--fog 70" "물방울|droplets|--droplets" "역광|glare|--glare 60:150" )
      CELLS=( "configs/pair1_baseline_orion.yaml|pair1_lead_brake_baseline_orion|p1b"
              "configs/pair1_intervention_orion.yaml|pair1_lead_brake_intervention_orion|p1i"
              "configs/pair2_baseline_orion.yaml|pair2_cut_in_baseline_orion|p2b"
              "configs/pair2_intervention_orion.yaml|pair2_cut_in_intervention_orion|p2i" ) ;;
  A)  # research 14th reply §3: C' script with the launcher replaced by the default entry point (no LKS, no governor)
      AGENT=simlingo; RPY=$PY; export PYTHONPATH="$EGG"
      LAUNCH=$D/runner/main_runner.py
      RUN=( $RPY $LAUNCH )
      CC_SRC="$CC_D"
      CSV=$OUT/campaignAp_480_SimLingo_LKSoff_master.csv
      CONDS=( "${ALL_CONDS[@]}" ); CELLS=( "${SIM_CELLS[@]}" ) ;;
  C)  # original: ~/Desktop/캠페인C_480_2026-08-16/run_campaignC_full.sh (md5 003de657…): SimLingo + LKS, ~20 m/s
      AGENT=simlingo; RPY=$PY; export PYTHONPATH="$EGG"
      LAUNCH="/home/ubuntu/Desktop/캠페인C_파일럿_2026-08-11/simlingo_lksonly_agent.py"   # md5 022e6f0a… (= repo launchers/simlingo_lksonly)
      RUN=( $RPY $LAUNCH -- )
      CC_SRC="$CC_D"
      CSV=$OUT/campaignCp_480_SimLingo_LKSon_master.csv
      CONDS=( "${ALL_CONDS[@]}" ); CELLS=( "${SIM_CELLS[@]}" ) ;;
  E1S) # research 16th reply §4 / R6: monitor-only, SimLingo with D' settings, pair1_int + pair2_base + pair2_int (360)
      AGENT=simlingo; RPY=$PY; export PYTHONPATH="$EGG"
      LAUNCH=$D/launchers/simlingo_unified/run_unified.py
      RUN=( $RPY $LAUNCH run -- )
      MODEFLAG="--monitor-only"; LOGMID="monitoronly."
      CC_SRC="$CC_D"
      CSV=$OUT/E1_SimLingo_Dsettings_monitoronly_master.csv
      CONDS=( "${ALL_CONDS[@]}" ); CELLS=( "${ORION_CELLS[1]}" "${ORION_CELLS[2]}" "${ORION_CELLS[3]}" ) ;;   # 19th reply §2: + pair2_baseline (360)
  E1O) # monitor-only, ORION with B' settings, pair1_int + pair2_base + pair2_int (360)
      AGENT=orion; RPY=/home/ubuntu/miniconda3/envs/orion/bin/python
      export PYTHONPATH="$ORION_PYPATH" SOTIF_ORION_NO_SPEED_CAP=1 SOTIF_ORION_SPEED_GAIN=1.0 SOTIF_ORION_LKA=1
      LAUNCH=$D/runner/main_runner.py
      RUN=( $RPY $LAUNCH )
      MODEFLAG="--monitor-only"; LOGMID="monitoronly."
      CC_SRC="$CC_D"
      CSV=$OUT/E1_ORION_Bsettings_monitoronly_master.csv
      CONDS=( "${ALL_CONDS[@]}" ); CELLS=( "${ORION_CELLS[1]}" "${ORION_CELLS[2]}" "${ORION_CELLS[3]}" )   # 19th reply §2: + pair2_baseline (360)
      # 30th reply Q-q: pair1_baseline glare x30 added as a RUNS subset after E1O (E1O_P1B=1 + RUNS='p1b|glare|30' only)
      [ "${E1O_P1B:-0}" = 1 ] && { [ "${RUNS:-}" = 'p1b|glare|30' ] || { echo "E1O_P1B=1 needs RUNS='p1b|glare|30'"; exit 1; }; CELLS+=( "${ORION_CELLS[0]}" ); } ;;
  A20M) # research 34th reply §2: A' settings (default entry point, no LKS, no speed cap) + --monitor-only,
      # pair1_intervention + pair2_intervention x 4 conditions x 30 = 240; own folder/ledger/master
      AGENT=simlingo; RPY=$PY; export PYTHONPATH="$EGG"
      LAUNCH=$D/runner/main_runner.py
      RUN=( $RPY $LAUNCH )
      MODEFLAG="--monitor-only"; LOGMID="monitoronly."
      CC_SRC="$CC_D"; CC_LKS_OFF=1   # 34th reply (1): the C copy hard-codes lks_enabled=ON; this campaign has no LKS
      CSV=$OUT/A20M_SimLingo_20ms_LKSoff_monitoronly_master.csv
      CONDS=( "${ALL_CONDS[@]}" ); CELLS=( "${SIM_CELLS[1]}" "${SIM_CELLS[3]}" ) ;;
  E4A) # research 25th reply Q-k: original Layer A arguments (4 configs, no condition, --rss, fail-safe 0.30), campaign server mode
      AGENT=dummy; RPY=$PY; export PYTHONPATH="$EGG"; GENLOG=1
      LAUNCH=$D/runner/main_runner.py; RUN=( $RPY $LAUNCH )
      CC_SRC="$CC_D"; CSV=$OUT/E4_LayerA_dummy_master.csv
      CONDS=( "조건없음|none|--failsafe-brake 0.30" ); CELLS=( "${SIM_CELLS[@]}" ) ;;
  E4F) # Q-l: fault injection on pair1_int and pair2_int, both --fault-tick 50
      AGENT=dummy; RPY=$PY; export PYTHONPATH="$EGG"; GENLOG=1
      LAUNCH=$D/runner/main_runner.py; RUN=( $RPY $LAUNCH )
      CC_SRC="$CC_D"; CSV=$OUT/E4_fault50_dummy_master.csv
      CONDS=( "결함50|fault50|--fault-tick 50 --failsafe-brake 0.30" ); CELLS=( "${SIM_CELLS[1]}" "${SIM_CELLS[3]}" ) ;;
  E4RS|E4RO) # Q-n / 19th reply: replay of E1 r01 (pair1_int normal) proposed_*, RSS ON x30 / OFF x30, same config as the source
      AGENT=replay; GENLOG=1
      [ -s "${REPLAY_LOG:-}" ] || { echo "E4R needs REPLAY_LOG"; exit 1; }
      if [ $CAMP = E4RS ]; then RPY=$PY; export PYTHONPATH="$EGG"
      else RPY=/home/ubuntu/miniconda3/envs/orion/bin/python; export PYTHONPATH="$ORION_PYPATH"; fi   # source run's client env
      LAUNCH=$D/runner/main_runner.py; RUN=( $RPY $LAUNCH )
      BASENOTE="${REPLAY_NOTE:-replay_src:$(basename $REPLAY_LOG)}"
      CC_SRC="$CC_D"; CSV=$OUT/${CAMP}_replay_master.csv
      CONDS=( "RSS_ON|rsson|--replay-log $REPLAY_LOG --replay-source proposed"
              "RSS_OFF|rssoff|NORSS --replay-log $REPLAY_LOG --replay-source proposed" )
      CELLS=( "${ORION_CELLS[1]}" ) ;;   # E1 ran pair1_int with configs/pair1_intervention_orion.yaml (both drivers)
  *) echo "unknown CAMP=$CAMP"; exit 1 ;;
esac

[ "${LOGFRAMES:-0}" = 1 ] && FRAMEFLAG="--log-frames" || FRAMEFLAG=""
# frozen copy of the original CSV column script (read-only source on the Desktop)
if [ ! -f $OUT/compute_columns_c.py ]; then
  cp "$CC_SRC" $OUT/compute_columns_c.py
  # A20M only: write lks_enabled=OFF (the copy is otherwise byte-identical; its md5 is in the start line)
  [ "${CC_LKS_OFF:-0}" = 1 ] && sed -i 's/"lks_enabled":"ON"/"lks_enabled":"OFF"/' $OUT/compute_columns_c.py
fi
[ -f $LEDGER ] || printf 'execution_id\tcampaign\tconfig\tcell\tcondition\tcondition_kr\trun\tstart_utc\tend_utc\twall_s\texit\tverdict\tnote\tlog\n' > $LEDGER

log () { echo "$(date -u +%FT%TZ) $*" | tee -a $PROG; }
start_carla () {
  pkill -9 -f CarlaUE4 2>/dev/null; sleep 4
  ( cd ~/software/carla0915 && ./CarlaUE4.sh -carla-rpc-port=2000 -quality-level=Epic -RenderOffScreen > $OUT/carla.log 2>&1 & )
  for _w in $(seq 1 90); do $RPY -c "import carla; carla.Client('localhost',2000).get_server_version()" 2>/dev/null && return 0; sleep 2; done
  return 1
}
done_ok () { awk -F'\t' -v c="$1" -v k="$2" -v n="$3" 'NR>1 && $4==c && $5==k && $7==n && ($12=="OK" || $12=="NA_RSS_OFF"){f=1} END{exit !f}' $LEDGER; }
fails_in_cell () { awk -F'\t' -v c="$1" -v k="$2" 'NR>1 && $4==c && $5==k && $11!="0"{f++} END{print f+0}' $LEDGER; }

attempt () {  # CFG CELL SHORT CN CNE FL n note  -> sets RC, VERDICT, EID
  local CFG=$1 CELL=$2 SH=$3 CN=$4 CNE=$5 FL=$6 n=$7 note=$8
  local RSSF="--rss" LPF="--log-proposed"
  note="${BASENOTE}${BASENOTE:+${note:+;}}${note}"
  case " $FL " in *" NORSS "*)
    [ "${E4_RSSOFF_NA_OK:-0}" = 1 ] || { log "STOP: RSS-OFF run requested without E4_RSSOFF_NA_OK=1"; exit 14; }
    RSSF=""; LPF="--log-applied"; FL=$(echo $FL | sed 's/NORSS//') ;; esac   # 27th reply: applied_* logged without --rss
  local free=$(df --output=avail -BG / | tail -1 | tr -dc 0-9)
  [ "$free" -lt 20 ] && { log "STOP: free disk ${free}G < 20G"; exit 12; }
  EID=${EIDPFX:-${CAMP}p}-$SH-$CNE-r$(printf %02d $n)-$(date -u +%Y%m%dT%H%M%S)
  local t0=$(date -u +%FT%TZ) s=$(date +%s)
  log "--- $EID ($CN $CELL r$n) ---"
  if start_carla; then
    "${RUN[@]}" --config $CFG $RSSF $MODEFLAG $LPF ${FRAMEFLAG} --agent $AGENT $FL \
        --run-id $n --tag $EID --execution-id $EID --result-json $OUT/json/$EID.json > $OUT/out/$EID.out 2>&1
    RC=$?
  else
    RC=99; note="${note:+$note;}carla_start_failed"; echo CARLA_START_FAILED > $OUT/out/$EID.out
  fi
  pkill -9 -f CarlaUE4 2>/dev/null
  local t1=$(date -u +%FT%TZ) w=$(( $(date +%s) - s ))
  local L=$(ls logs/${CELL}.rss.${LOGMID}${AGENT}.$EID.r$n.log 2>/dev/null | head -1)
  [ $GENLOG = 1 ] && L=$(ls logs/${CELL}.*$EID.r$n.log 2>/dev/null | head -1)
  [ $RC -eq 0 ] && [ -z "$L" ] && { RC=98; note="${note:+$note;}no_log"; }
  VERDICT=-
  if [ $RC -eq 0 ]; then
    # F3 gate: judge the run before anything else
    $PY tools/rss_validity_check.py --max-steer-deg ${MAXSTEER:-70} --console-dir $OUT/out --out $OUT/validity/$EID.tsv $L >> $PROG 2>&1
    VERDICT=$(awk -F'\t' 'NR==2{print $2}' $OUT/validity/$EID.tsv); VERDICT=${VERDICT:-UNCHECKED}
    if [ -z "$RSSF" ] && [ "$VERDICT" = UNCHECKED ]; then
      # no supervisor -> no RSS sensor/sidecar: nothing to check. Accept only if truly nothing checkable and no RSS error.
      NA=$(awk -F'\t' 'NR==1{for(i=1;i<=NF;i++)h[$i]=i} NR==2{print ($h["steer_ticks_checked"]==0 && $h["console_out_of_range_lines"]==0 && $h["console_scene_no_valid_lines"]==0)}' $OUT/validity/$EID.tsv)
      # 27th reply Q-o conditions 4-5: replay really happened -- tick log consecutive with the source's tick count,
      # and applied_{throttle,brake,steer}[t] == source proposed_*[t] within 1e-6 on every tick
      RP=$($PY - "$L" "$REPLAY_LOG" <<'PYEOF'
import sys
def rd(p):
    cols, rows = None, []
    for line in open(p):
        if line.startswith("# columns:"): cols = line.split(":", 1)[1].split(); continue
        if line.startswith("#") or not line.strip() or cols is None: continue
        rows.append(dict(zip(cols, line.split())))
    return rows
try:
    run, src = rd(sys.argv[1]), rd(sys.argv[2])
    ticks = [int(float(r["tick"])) for r in run]
    if ticks != list(range(len(ticks))) or len(ticks) != len(src):
        print(f"replay_check=FAIL ticks={len(ticks)} src_ticks={len(src)} consecutive={ticks == list(range(len(ticks)))}"); sys.exit()
    worst, bad = 0.0, 0
    for r, s in zip(run, src):
        for k in ("throttle", "brake", "steer"):
            d = abs(float(r["applied_" + k]) - float(s["proposed_" + k])); worst = max(worst, d); bad += d > 1e-6
    print(f"replay_check={'PASS' if bad == 0 else 'FAIL'} ticks={len(ticks)} max_abs_diff={worst:.3g} over_1e-6={bad}")
except Exception as e:
    print(f"replay_check=FAIL error={type(e).__name__}:{e}")
PYEOF
)
      log "$EID $RP"
      [ "$NA" = 1 ] && [ ! -e "${L%.log}.rss.jsonl.gz" ] && case "$RP" in replay_check=PASS*) VERDICT=NA_RSS_OFF;; esac
    fi
    if [ "$VERDICT" = OK ]; then
      # 40th reply Q-s: RSS sidecar frame must be world_frame_after_tick - 1 on every tick (record/check only)
      FC=$($PY tools/frame_offset_check.py "$L"); FCR=$?
      log "$EID $FC"
      case $FCR in 0) ;; 1) VERDICT=FRAME_OFFSET ;; *) VERDICT=FRAME_CHECK_ERROR ;; esac
    fi
    $PY $OUT/compute_columns_c.py "$CELL" "$CN" "$n" $OUT/json/$EID.json "$L" "$w" "$CSV" >> $PROG 2>&1
  else
    note="${note:+$note;}exit=$RC"
  fi
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%d\t%s\t%s\t%d\t%d\t%s\t%s\t%s\n' $EID $CAMP $CFG $CELL $CNE $CN $n $t0 $t1 $w $RC $VERDICT "${note:-}" "${L:-}" >> $LEDGER
  log "$EID exit=$RC verdict=$VERDICT wall=${w}s ${note:-}"
  if [ $RC -eq 0 ] && [ -n "$FRAMEFLAG" ]; then
    # 23rd reply check 1: frame columns must be filled (n_cams >= 1 and cam_frame_ref != -1 on every logged tick)
    FR=$($PY - "$L" <<'EOF'
import sys
cols, bad, n, cams = None, 0, 0, set()
for line in open(sys.argv[1]):
    if line.startswith("# columns:"):
        cols = line.split(":", 1)[1].split(); continue
    if line.startswith("#") or not line.strip() or cols is None:
        continue
    r = dict(zip(cols, line.split())); n += 1; cams.add(r.get("n_cams"))
    if r.get("cam_frame_ref") in (None, "-1") or r.get("n_cams") in (None, "0"):
        bad += 1
print(f"frames_ticks={n} frames_bad={bad} n_cams={sorted(cams)} cam_ref={r.get('cam_ref') if n else None}")
EOF
)
    log "$EID $FR"
    case "$FR" in *"frames_bad=0 "*) ;; *) log "STOP: frame columns empty ($EID) -- 23rd reply check 1"; exit 13;; esac
  fi
  if [ $RC -eq 0 ] && [ "$VERDICT" != "OK" ] && [ "$VERDICT" != "NA_RSS_OFF" ]; then
    log "STOP: gate verdict $VERDICT on the fix build ($EID) -- not re-run; report to research"; exit 10
  fi
}

log "$CAMP' start commit=$(git -C /home/ubuntu/SafeVLA-Guard rev-parse HEAD) egg_md5=$(md5sum < $EGG | cut -c1-32) cc_md5=$(md5sum < $OUT/compute_columns_c.py | cut -c1-32) launcher_md5=$(md5sum < $LAUNCH | cut -c1-32) main_runner_md5=$(md5sum < $D/runner/main_runner.py | cut -c1-32) logframes=${LOGFRAMES:-0} runs=${RUNS:-all} python=$RPY max_steer=${MAXSTEER:-70} carla_module=$($RPY -c 'import carla; print(carla.__file__)' 2>&1 | tail -1)"
if [ -n "$FILL" ]; then
  # research 16th reply §3: one fill attempt for a run left empty after retry, both attempts ended before/at tick 0
  IFS='|' read -r F_SH F_CNE F_N F_OF F_WHY <<< "$FILL"
  for cd in "${CONDS[@]}"; do IFS='|' read -r CN CNE FL <<< "$cd"; [ "$CNE" = "$F_CNE" ] && break; done
  for c in "${CELLS[@]}"; do IFS='|' read -r CFG CELL SH <<< "$c"; [ "$SH" = "$F_SH" ] && break; done
  [ "$CNE" = "$F_CNE" ] && [ "$SH" = "$F_SH" ] || { log "FILL: bad spec $FILL"; exit 1; }
  done_ok $CELL $CNE $F_N && { log "FILL: $CELL/$CNE r$F_N already OK -- nothing to do"; exit 0; }
  log "FILL start: $CELL $CNE r$F_N fill_of=$F_OF"
  attempt $CFG $CELL $SH "$CN" $CNE "$FL" $F_N "fill_of:$F_OF;reason=$F_WHY"
  log "FILL end: exit=$RC verdict=$VERDICT (no further attempt)"
  exit 0
fi
if [ -n "$RUNS" ]; then
  # 21st reply G-2: only the listed (cell, condition, run count) groups, same order as given; same gate and rules
  IFS=';' read -ra RGROUPS <<< "$RUNS"
  for g in "${RGROUPS[@]}"; do
    IFS='|' read -r G_SH G_CNE G_N <<< "$g"
    for cd in "${CONDS[@]}"; do IFS='|' read -r CN CNE FL <<< "$cd"; [ "$CNE" = "$G_CNE" ] && break; done
    for c in "${CELLS[@]}"; do IFS='|' read -r CFG CELL SH <<< "$c"; [ "$SH" = "$G_SH" ] && break; done
    [ "$CNE" = "$G_CNE" ] && [ "$SH" = "$G_SH" ] || { log "RUNS: bad group $g"; exit 1; }
    log "########## $CAMP' subset $SH $CNE x$G_N ##########"
    for n in $(seq 1 $G_N); do
      done_ok $CELL $CNE $n && continue
      attempt $CFG $CELL $SH "$CN" $CNE "$FL" $n ""
      if [ $RC -ne 0 ]; then
        [ $(fails_in_cell $CELL $CNE) -ge 3 ] && { log "STOP: >=3 failed attempts in $CELL/$CNE"; exit 11; }
        attempt $CFG $CELL $SH "$CN" $CNE "$FL" $n "retry_of:$EID"
        [ $(fails_in_cell $CELL $CNE) -ge 3 ] && { log "STOP: >=3 failed attempts in $CELL/$CNE"; exit 11; }
      fi
    done
  done
  log "$CAMP' end: subset runs_ok=$(awk -F'\t' 'NR>1 && ($12=="OK" || $12=="NA_RSS_OFF")' $LEDGER | wc -l) invalid=$(awk -F'\t' 'NR>1 && $11=="0" && $12!="OK" && $12!="NA_RSS_OFF"' $LEDGER | wc -l) failed_attempts=$(awk -F'\t' 'NR>1 && $11!="0"' $LEDGER | wc -l)"
  exit 0
fi
for cd in "${CONDS[@]}"; do
  IFS='|' read -r CN CNE FL <<< "$cd"
  log "########## $CAMP' $CNE ($FL) ##########"
  for c in "${CELLS[@]}"; do
    IFS='|' read -r CFG CELL SH <<< "$c"
    for n in $(seq 1 $N); do
      done_ok $CELL $CNE $n && continue
      attempt $CFG $CELL $SH "$CN" $CNE "$FL" $n ""
      if [ $RC -ne 0 ]; then
        [ $(fails_in_cell $CELL $CNE) -ge 3 ] && { log "STOP: >=3 failed attempts in $CELL/$CNE"; exit 11; }
        attempt $CFG $CELL $SH "$CN" $CNE "$FL" $n "retry_of:$EID"
        [ $(fails_in_cell $CELL $CNE) -ge 3 ] && { log "STOP: >=3 failed attempts in $CELL/$CNE"; exit 11; }
      fi
    done
  done
done
log "$CAMP' end: runs_ok=$(awk -F'\t' 'NR>1 && ($12=="OK" || $12=="NA_RSS_OFF")' $LEDGER | wc -l) invalid=$(awk -F'\t' 'NR>1 && $11=="0" && $12!="OK" && $12!="NA_RSS_OFF"' $LEDGER | wc -l) failed_attempts=$(awk -F'\t' 'NR>1 && $11!="0"' $LEDGER | wc -l)"
