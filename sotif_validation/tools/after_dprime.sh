#!/bin/bash
# Runs unattended after D' (research 14th reply): waits for the D' script to end, then
#   (1) D' completion snapshot (env: nvidia-smi, uname -r, apt-mark showhold)
#   (2) deploys the B-ready scripts (not copied earlier: bash reads a running script incrementally)
#   (3) B-4: fix egg in the ORION python env, diag 10x (0 errors, expected steer) + B-3 ego model/wheels
#   (4) starts B' only if D' ended normally (no STOP) and B-4 passed.
set +e
D=/home/ubuntu/simlingo/sotif_validation; R=/home/ubuntu/SafeVLA-Guard/sotif_validation
L=/home/ubuntu/campaign_fix/after_dprime.log
log () { echo "$(date -u +%FT%TZ) $*" | tee -a $L; }
log "waiting for D' to end"
while pgrep -f 'run_campaign_fix.sh' > /dev/null; do sleep 60; done
P=/home/ubuntu/campaign_fix/D/progress.log
log "D' script ended: $(tail -1 $P)"
E=/home/ubuntu/campaign_fix/D/env_at_completion.txt
{ date -u; uname -r; nvidia-smi; apt-mark showhold; } > $E 2>&1
cmp <(apt-mark showhold) /home/ubuntu/campaign_fix/env_lock_20261208/2-3_showhold.txt && log "hold list unchanged" || log "WARN hold list changed"
grep -q "D' end:" $P && ! grep -q "STOP" $P || { log "STOP: D' did not end normally -> B' not started"; exit 1; }
cp $R/campaigns/run_campaign_fix.sh $D/campaigns/ && cp $R/tools/diag_rss_max_steer.sh $D/tools/ && cp $R/agents/orion_agent.py $D/agents/
log "deployed scripts commit=$(git -C /home/ubuntu/SafeVLA-Guard rev-parse --short HEAD)"
B4=/home/ubuntu/campaign_fix/B4_orion_env_accept
EGG=/home/ubuntu/carla-src-fix/PythonAPI/carla/dist/carla-0.9.15-py3.8-linux-x86_64.egg \
PYBIN=/home/ubuntu/miniconda3/envs/orion/bin/python PYPATH_PREFIX=/home/ubuntu/carla-src-fix/PythonAPI/carla \
PYPATH_SUFFIX=/home/ubuntu:/home/ubuntu/simlingo/leaderboard:/home/ubuntu/simlingo/scenario_runner:/home/ubuntu/Orion \
OUT=$B4 N_BASE=10 N_TICK=0 bash $D/tools/diag_rss_max_steer.sh > /dev/null
res=$(/home/ubuntu/miniconda3/envs/simlingo/bin/python - $B4/diag_results.tsv <<'PY'
import csv, json, sys
rows = list(csv.DictReader(open(sys.argv[1]), delimiter="\t")); bad = []; info = set()
for r in rows:
    try:
        j = json.loads(r["diag_json"]); u = j["rss_max_steer_used_deg"]; info.add((j.get("ego"), str(j.get("wheels_max_steer_A_before_rss"))))
    except Exception:
        u = None
    if r["exit"] != "0" or int(r["out_of_range_lines"]) or int(r["scene_no_valid_lines"]) or u is None or abs(u - 70.0) >= 0.005:
        bad.append((r["iter"], r["exit"], r["out_of_range_lines"], u))
print(("PASS" if len(rows) == 10 and not bad else "FAIL") + f" runs={len(rows)} bad={bad} ego/wheels={sorted(info)}")
PY
)
log "B-4 $res"
case "$res" in PASS*) ;; *) log "STOP: B-4 failed -> B' not started"; exit 2;; esac
log "starting B'"
CAMP=B bash $D/campaigns/run_campaign_fix.sh
log "B' script ended: $(tail -1 /home/ubuntu/campaign_fix/B/progress.log)"
