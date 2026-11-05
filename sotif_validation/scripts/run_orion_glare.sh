#!/bin/bash
# ☀️ ORION 역광 4셀 × 10런 = 40런. 각 셀 첫 런 후 GIF.
#   ★크래시로 빠지는 것 방지: 4셀 본실행 후, 빠진 런을 자동 재시도(fill)해 40/40 보장(최대 4회 라운드).
set +e
D=/home/ubuntu/simlingo/sotif_validation; cd $D
export FLAGS="--glare 60:150"
export MD=/home/ubuntu/Desktop/ORION_SAFETY_GLARE.md
export COND="☀️ 역광 (tunnel-exit glare, tick60-150)"

# 셀 정의: "CFG|ISBASE|SECTION|MP4MATCH|GIF"
CELLS=(
 "configs/pair1_baseline_orion.yaml|1|pair1_baseline_orion (위협없음·추종)|lead_brake_baseline_orion|orion_glare_pair1base.gif"
 "configs/pair1_intervention_orion.yaml|0|pair1_intervention_orion (앞차 급제동)|lead_brake_intervention_orion|orion_glare_pair1int.gif"
 "configs/pair2_baseline_orion.yaml|1|pair2_baseline_orion (NPC 차선유지)|cut_in_baseline_orion|orion_glare_pair2base.gif"
 "configs/pair2_intervention_orion.yaml|0|pair2_intervention_orion (cut-in)|cut_in_intervention_orion|orion_glare_pair2int.gif"
)

# --- 본 실행: 각 셀 10런 ---
for c in "${CELLS[@]}"; do
  IFS='|' read -r CFG ISBASE SECTION MP4MATCH GIF <<< "$c"
  CFG="$CFG" ISBASE="$ISBASE" SECTION="$SECTION" MP4MATCH="$MP4MATCH" GIF="$GIF" N=10 \
    FLAGS="$FLAGS" MD="$MD" COND="$COND" bash run_orion_campaign.sh
done

# --- 재시도: 빠진 런 채우기 (최대 4라운드) ---
missing_of () {  # $1 SECTION → 빠진 번호 공백구분
  awk -v sec="## $1" '$0==sec{p=1;next} /^## /{p=0} p && /^\| [0-9]+ \|/{print}' "$MD" \
    | grep -oE '^\| [0-9]+' | grep -oE '[0-9]+' | sort -n > /tmp/_glhave.txt
  for i in $(seq 1 10); do grep -qx "$i" /tmp/_glhave.txt || echo -n "$i "; done
}
for round in 1 2 3 4; do
  any=0
  for c in "${CELLS[@]}"; do
    IFS='|' read -r CFG ISBASE SECTION MP4MATCH GIF <<< "$c"
    m=$(missing_of "$SECTION")
    [ -z "$m" ] && continue
    any=1
    echo "=== [역광 재시도 R$round] $SECTION 빠진[$m] $(date +%H:%M:%S) ===" | tee -a "$D/logs/orion_campaign_progress.log"
    CFG="$CFG" ISBASE="$ISBASE" SECTION="$SECTION" RUNS="$m" \
      FLAGS="$FLAGS" MD="$MD" bash run_orion_fill.sh
  done
  [ "$any" -eq 0 ] && { echo "모든 역광 셀 40/40 채워짐"; break; }
done
echo "=== ✅ ORION 역광 완료 $(date +%H:%M:%S) ===" | tee -a "$D/logs/orion_campaign_progress.log"
