#!/bin/bash
# ORION 정상조건(기본) 4셀 × 10런 추가 → 기존 ORION_SAFETY_NORMAL.md 에 append (run 11~20, 각 셀 20런).
#   빠짐 방지: 본실행 후 빠진 런 자동 재시도(최대 4라운드). ★append 라 재시도 범위 1..TARGET(=20).
set +e
D=/home/ubuntu/simlingo/sotif_validation; cd $D
export FLAGS=""                                    # 정상조건(열화 없음)
export MD=/home/ubuntu/Desktop/ORION_SAFETY_NORMAL.md
export COND="정상조건"
TARGET=20                                          # 기존 10 + 신규 10

CELLS=(
 "configs/pair1_baseline_orion.yaml|1|pair1_baseline_orion (위협없음·추종)|lead_brake_baseline_orion|orion_norm_append_pair1base.gif"
 "configs/pair1_intervention_orion.yaml|0|pair1_intervention_orion (앞차 급제동)|lead_brake_intervention_orion|orion_norm_append_pair1int.gif"
 "configs/pair2_baseline_orion.yaml|1|pair2_baseline_orion (NPC 차선유지)|cut_in_baseline_orion|orion_norm_append_pair2base.gif"
 "configs/pair2_intervention_orion.yaml|0|pair2_intervention_orion (cut-in)|cut_in_intervention_orion|orion_norm_append_pair2int.gif"
)

# 본 실행: 각 셀 10런 (START=11 자동감지 → 11~20 append)
for c in "${CELLS[@]}"; do
  IFS='|' read -r CFG ISBASE SECTION MP4MATCH GIF <<< "$c"
  CFG="$CFG" ISBASE="$ISBASE" SECTION="$SECTION" MP4MATCH="$MP4MATCH" GIF="$GIF" N=10 \
    FLAGS="$FLAGS" MD="$MD" COND="$COND" bash run_orion_campaign.sh
done

# 재시도: 1..TARGET 범위 빠진 런 채우기
missing_of () {  # $1 SECTION → 1..TARGET 중 빠진 번호
  awk -v sec="## $1" '$0==sec{p=1;next} /^## /{p=0} p && /^\| [0-9]+ \|/{print}' "$MD" \
    | grep -oE '^\| [0-9]+' | grep -oE '[0-9]+' | sort -n > /tmp/_nahave.txt
  for i in $(seq 1 $TARGET); do grep -qx "$i" /tmp/_nahave.txt || echo -n "$i "; done
}
for round in 1 2 3 4; do
  any=0
  for c in "${CELLS[@]}"; do
    IFS='|' read -r CFG ISBASE SECTION MP4MATCH GIF <<< "$c"
    m=$(missing_of "$SECTION"); [ -z "$m" ] && continue; any=1
    echo "=== [정상 append 재시도 R$round] $SECTION 빠진[$m] $(date +%H:%M:%S) ===" | tee -a "$D/logs/orion_campaign_progress.log"
    CFG="$CFG" ISBASE="$ISBASE" SECTION="$SECTION" RUNS="$m" FLAGS="$FLAGS" MD="$MD" bash run_orion_fill.sh
  done
  [ "$any" -eq 0 ] && { echo "정상 4셀 $TARGET/$TARGET 채워짐"; break; }
done
echo "=== ✅ ORION 정상조건 append(→20런/셀) 완료 $(date +%H:%M:%S) ===" | tee -a "$D/logs/orion_campaign_progress.log"
