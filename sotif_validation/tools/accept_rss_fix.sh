#!/bin/bash
# Step 2-1 build + 2-2 acceptance test of the campaign fix egg (research 2026-12-08 12th reply).
# Pass: 50/50 iterations with 0 RSS range-error lines and used max steer 70.00 deg. Writes PASS/FAIL to accept.log.
set +e
T=/home/ubuntu/simlingo/sotif_validation/tools
PY=/home/ubuntu/miniconda3/envs/simlingo/bin/python
EGG=/home/ubuntu/carla-src-fix/PythonAPI/carla/dist/carla-0.9.15-py3.8-linux-x86_64.egg
R=${R:-/home/ubuntu/fix_accept}; mkdir -p $R
log () { echo "$(date -u +%FT%TZ) $*" | tee -a $R/accept.log; }
log "accept start commit=$(git -C /home/ubuntu/SafeVLA-Guard rev-parse --short HEAD)"
if [ ! -f $EGG ]; then bash $T/build_rss_fix.sh || { log "FAIL: build"; exit 1; }; fi
EGG=$EGG OUT=$R N_BASE=${N:-50} N_TICK=0 bash $T/diag_rss_max_steer.sh > /dev/null
res=$($PY - $R/diag_results.tsv <<'EOF'
import csv, json, sys
rows = list(csv.DictReader(open(sys.argv[1]), delimiter="\t"))
bad = []
for r in rows:
    try:
        u = json.loads(r["diag_json"])["rss_max_steer_used_deg"]
    except Exception:
        u = None
    if r["exit"] != "0" or int(r["out_of_range_lines"]) or int(r["scene_no_valid_lines"]) or u is None or abs(u - 70.0) >= 0.005:
        bad.append((r["iter"], r["exit"], r["out_of_range_lines"], u))
print(("PASS" if len(rows) >= 50 and not bad else "FAIL") + f" runs={len(rows)} bad={len(bad)} {bad[:10]}")
EOF
)
log "2-2 $res"
case "$res" in PASS*) exit 0;; *) exit 3;; esac
