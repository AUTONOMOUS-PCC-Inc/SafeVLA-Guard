#!/bin/bash
# Campaign build with the RSS max-steer fix (research 2026-12-08 12th reply, A1 / step 2-1).
# New tree ~/carla-src-fix = copy of ~/carla-src + patches/carla_rss_maxsteer/fix.patch only (no RSSDIAG prints).
# ~/carla-src, its egg and ~/software/carla0915 are left untouched (md5 checked before/after).
set -eo pipefail
SRC=/home/ubuntu/carla-src
D=/home/ubuntu/carla-src-fix
B=/home/ubuntu/fix_build
P=/home/ubuntu/SafeVLA-Guard/sotif_validation/patches/carla_rss_maxsteer/fix.patch
EGGN=carla-0.9.15-py3.8-linux-x86_64.egg
CEGG=$SRC/PythonAPI/carla/dist/$EGGN
F=LibCarla/source/carla/rss/RssSensor.cpp
export PATH=/home/ubuntu/miniconda3/envs/simlingo/bin:$PATH
mkdir -p $B
log () { echo "$(date -u +%FT%TZ) $*" | tee -a $B/build.log; }

log "build_rss_fix start commit=$(git -C /home/ubuntu/SafeVLA-Guard rev-parse HEAD)"
md5sum $CEGG $SRC/$F | tee $B/campaign_md5_before.txt
[ -e $D ] && { log "STOP: $D already exists"; exit 2; }
log "copy $SRC -> $D"; cp -a $SRC $D
cd $D
rm -rf Build/libcarla-client-build.* PythonAPI/carla/build PythonAPI/carla/dist
grep -rIl --exclude-dir=.git --exclude-dir=Build -F "$SRC/" Util LibCarla PythonAPI/carla/setup.py CMakeLists.txt cmake 2>/dev/null \
  > $B/abs_paths_to_campaign_tree.txt || true
[ -s $B/abs_paths_to_campaign_tree.txt ] && { log "STOP: tree refers to $SRC"; exit 3; }
cmp $SRC/$F $F
patch -p1 --no-backup-if-mismatch < $P
diff -u $SRC/$F $F > $B/applied.diff || true
# the applied change must be exactly fix.patch (compare hunks, ignore the ---/+++ header lines)
cmp <(grep -v '^\(---\|+++\) ' $B/applied.diff) <(grep -v '^\(---\|+++\) ' $P) \
  && log "applied diff == fix.patch" || { log "STOP: applied diff differs from fix.patch"; exit 4; }
grep -c RSSDIAG $F && { log "STOP: RSSDIAG found"; exit 5; } || true
log "build"
( Util/BuildTools/BuildLibCarla.sh --client --release --rss \
  && Util/BuildTools/BuildPythonAPI.sh --rss --python-version=3.8 ) > $B/build_output.log 2>&1
n=$(unzip -p PythonAPI/carla/dist/$EGGN 'carla/libcarla*.so' | grep -c -a RSSDIAG || true)
[ "$n" -eq 0 ] || { log "STOP: egg contains RSSDIAG"; exit 6; }
md5sum PythonAPI/carla/dist/$EGGN | tee $B/egg_md5.txt
log "fix egg $D/PythonAPI/carla/dist/$EGGN md5=$(cut -c1-32 $B/egg_md5.txt)"
md5sum $CEGG $SRC/$F | tee $B/campaign_md5_after.txt
cmp <(cut -c1-32 $B/campaign_md5_before.txt) <(cut -c1-32 $B/campaign_md5_after.txt) \
  && log "campaign egg + source unchanged" || { log "STOP: campaign tree changed"; exit 7; }
log "build_rss_fix end"
