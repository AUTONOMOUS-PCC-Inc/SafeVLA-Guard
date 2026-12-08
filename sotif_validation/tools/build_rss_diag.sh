#!/bin/bash
# Separate diagnostic build tree for the RSS max-steer defect (research 2026-12-08 §3, Q1 approved).
# Builds two PythonAPI eggs from ~/carla-src-diag (a copy of ~/carla-src):
#   control = original source + RSSDIAG prints   (patches/carla_rss_maxsteer/diag_control.patch)
#   fix     = fix.patch       + RSSDIAG prints   (patches/carla_rss_maxsteer/diag_fix.patch)
# Never writes to ~/carla-src, ~/software/carla0915 or the campaign egg (md5 checked before/after).
set -eo pipefail
SRC=/home/ubuntu/carla-src
D=/home/ubuntu/carla-src-diag
B=${B:-/home/ubuntu/diag_build}
P=/home/ubuntu/SafeVLA-Guard/sotif_validation/patches/carla_rss_maxsteer
EGGN=carla-0.9.15-py3.8-linux-x86_64.egg
CEGG=$SRC/PythonAPI/carla/dist/$EGGN
export PATH=/home/ubuntu/miniconda3/envs/simlingo/bin:$PATH   # python3.8 used for the original egg
mkdir -p $B
log () { echo "$(date -u +%FT%TZ) $*" | tee -a $B/build.log; }

log "build_rss_diag start commit=$(git -C /home/ubuntu/SafeVLA-Guard rev-parse --short HEAD)"
md5sum $CEGG $SRC/LibCarla/source/carla/rss/RssSensor.cpp | tee $B/campaign_md5_before.txt
if [ ! -d $D ]; then log "copy $SRC -> $D"; cp -a $SRC $D; fi
cd $D
# build dirs carry CMake caches with absolute paths of the original tree -> remove so nothing installs into ~/carla-src
rm -rf Build/libcarla-client-build.* PythonAPI/carla/build PythonAPI/carla/dist
grep -rIl --exclude-dir=.git --exclude-dir=Build -F "$SRC/" Util LibCarla PythonAPI/carla/setup.py CMakeLists.txt cmake 2>/dev/null \
  > $B/abs_paths_to_campaign_tree.txt || true
log "files referring to $SRC/: $(wc -l < $B/abs_paths_to_campaign_tree.txt)"
[ -s $B/abs_paths_to_campaign_tree.txt ] && { log "STOP: diag tree refers to campaign tree"; exit 3; }

build_variant () {
  local name=$1 patch=$2
  # the copied tree's git index does not track the sources, so restore from the campaign file (read-only) instead
  cp $SRC/LibCarla/source/carla/rss/RssSensor.cpp LibCarla/source/carla/rss/RssSensor.cpp
  patch -p1 --no-backup-if-mismatch < $P/$patch
  diff -u $SRC/LibCarla/source/carla/rss/RssSensor.cpp LibCarla/source/carla/rss/RssSensor.cpp > $B/$name.applied.diff || true
  log "build $name ($patch)"
  rm -rf PythonAPI/carla/build PythonAPI/carla/dist
  ( Util/BuildTools/BuildLibCarla.sh --client --release --rss \
    && Util/BuildTools/BuildPythonAPI.sh --rss --python-version=3.8 ) > $B/$name.build.log 2>&1
  mkdir -p $B/$name
  cp PythonAPI/carla/dist/$EGGN $B/$name/
  local n=$(unzip -p $B/$name/$EGGN 'carla/libcarla*.so' | grep -c -a RSSDIAG || true)
  log "$name egg md5=$(md5sum < $B/$name/$EGGN | cut -c1-32) RSSDIAG_strings=$n"
  [ "$n" -gt 0 ] || { log "STOP: $name egg has no RSSDIAG"; exit 4; }
}
build_variant control diag_control.patch
build_variant fix diag_fix.patch

md5sum $CEGG $SRC/LibCarla/source/carla/rss/RssSensor.cpp | tee $B/campaign_md5_after.txt
cmp <(cut -c1-32 $B/campaign_md5_before.txt) <(cut -c1-32 $B/campaign_md5_after.txt) \
  && log "campaign egg + source unchanged" || { log "STOP: campaign tree changed"; exit 5; }
log "build_rss_diag end"
