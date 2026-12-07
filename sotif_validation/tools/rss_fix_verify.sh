#!/bin/bash
# Research 2026-12-08 §3 verification, unattended, in order:
#   build  : tools/build_rss_diag.sh (separate tree ~/carla-src-diag, control + fix eggs)
#   3-1    : control egg, diag_rss_max_steer x N31 (50), fresh CARLA each  -> must reproduce (stop if 0 errors)
#   3-2    : fix egg, diag_rss_max_steer x N32 (120 >= 100), never stopped early
#   3-3    : fix egg, campaigns/run_p0.sh layout (pair1_intervention 10 + pair2_baseline 10) + rss_validity_check
#            (skipped if 3-2 showed any error or a max steer other than 70.00 deg)
# CARLA server binary (~/software/carla0915) is the campaign one; only the client egg differs.
set +e
D=/home/ubuntu/simlingo/sotif_validation
T=$D/tools
PY=/home/ubuntu/miniconda3/envs/simlingo/bin/python
B=/home/ubuntu/diag_build
R=${R:-/home/ubuntu/rss_fix_verify}; mkdir -p $R
EGGN=carla-0.9.15-py3.8-linux-x86_64.egg
log () { echo "$(date -u +%FT%TZ) $*" | tee -a $R/verify.log; }

log "verify start commit=$(git -C /home/ubuntu/SafeVLA-Guard rev-parse --short HEAD)"
if [ ! -f $B/fix/$EGGN ]; then
  B=$B bash $T/build_rss_diag.sh || { log "STOP: build failed (see $B/build.log)"; exit 1; }
fi

# deg value of each iteration; '-' when missing
summ () { $PY - "$1" <<'EOF'
import csv, json, sys
rows = list(csv.DictReader(open(sys.argv[1]), delimiter="\t"))
err = [r for r in rows if int(r["out_of_range_lines"]) > 0 or r["exit"] != "0"]
bad = []
for r in rows:
    try:
        u = json.loads(r["diag_json"])["rss_max_steer_used_deg"]
    except Exception:
        u = None
    if u is None or abs(u - 70.0) > 0.005:
        bad.append((r["iter"], u))
print(f"runs={len(rows)} err_runs={len(err)} used_deg_not_70={len(bad)} {bad[:10]}")
EOF
}

log "3-1 control start"
EGG=$B/control/$EGGN OUT=$R/3-1_control N_BASE=${N31:-50} N_TICK=0 bash $T/diag_rss_max_steer.sh > /dev/null
s31=$(summ $R/3-1_control/diag_results.tsv); log "3-1 $s31"
e31=$(echo "$s31" | sed -E 's/.*err_runs=([0-9]+).*/\1/')
if [ "$e31" -eq 0 ]; then log "STOP: 3-1 did not reproduce the error (research §3: stop and report)"; exit 2; fi

log "3-2 fix start"
EGG=$B/fix/$EGGN OUT=$R/3-2_fix N_BASE=${N32:-120} N_TICK=0 bash $T/diag_rss_max_steer.sh > /dev/null
s32=$(summ $R/3-2_fix/diag_results.tsv); log "3-2 $s32"
if ! echo "$s32" | grep -q 'err_runs=0 used_deg_not_70=0 '; then
  log "STOP before 3-3: 3-2 not clean (research §3: report per-iteration values)"; exit 3
fi

log "3-3 real runs start"
EGG=$B/fix/$EGGN OUT=$R/3-3_runs PFX=V33 bash $D/campaigns/run_p0.sh > /dev/null
cd $D
LOGS=$(awk -F'\t' 'NR>1 && $9==0 {print $11}' $R/3-3_runs/p0_ledger.tsv)
$PY tools/rss_validity_check.py --max-steer-deg 70 --console-dir $R/3-3_runs/out \
    --out $R/3-3_runs/rss_validity.tsv $LOGS 2>&1 | tee -a $R/verify.log
for f in $R/3-3_runs/out/*.out; do
  printf '%s\t%d\t%d\n' $(basename $f .out) $(grep -c 'out of valid input range' $f) $(grep -c '^RSSDIAG listen' $f)
done > $R/3-3_runs/console_counts.tsv
log "3-3 console files with RSS range errors: $(awk -F'\t' '$2>0' $R/3-3_runs/console_counts.tsv | wc -l)"
log "verify end"
