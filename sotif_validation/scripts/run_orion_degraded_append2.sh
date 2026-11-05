#!/bin/bash
# ORION 열화 3조건(안개·물방울·역광) 각 4셀 × 10런 추가 → 20→30런/셀. 총 120런 append.
#   (완료 시 ORION 전 조건 30런/셀 = 480런, SimLingo 와 동일 분모.)
#   기존 md에 append(campaign 섹션삽입 수정본). GIF 재녹화 스킵(NOGIF=1).
#   빠짐 방지: 3조건 본실행 후, 각 셀 1..30 빠진 런 자동 재시도(최대 4라운드).
set +e
D=/home/ubuntu/simlingo/sotif_validation; cd $D
export NOGIF=1
TARGET=30

# 조건: "FLAGS|MD|COND"
CONDS=(
 "--fog 70|/home/ubuntu/Desktop/ORION_SAFETY_FOG.md|🌫️ 안개 (fog density 70)"
 "--droplets|/home/ubuntu/Desktop/ORION_SAFETY_DROPLETS.md|💧 물방울 (heavy-rain lens droplets)"
 "--glare 60:150|/home/ubuntu/Desktop/ORION_SAFETY_GLARE.md|☀️ 역광 (tunnel-exit glare, tick60-150)"
)
# 셀: "CFG|ISBASE|SECTION|MP4MATCH"
CELLS=(
 "configs/pair1_baseline_orion.yaml|1|pair1_baseline_orion (위협없음·추종)|lead_brake_baseline_orion"
 "configs/pair1_intervention_orion.yaml|0|pair1_intervention_orion (앞차 급제동)|lead_brake_intervention_orion"
 "configs/pair2_baseline_orion.yaml|1|pair2_baseline_orion (NPC 차선유지)|cut_in_baseline_orion"
 "configs/pair2_intervention_orion.yaml|0|pair2_intervention_orion (cut-in)|cut_in_intervention_orion"
)

missing_of () {  # $1 MD  $2 SECTION → 1..TARGET 빠진 번호
  awk -v sec="## $2" '$0==sec{p=1;next} /^## /{p=0} p && /^\| [0-9]+ \|/{print}' "$1" \
    | grep -oE '^\| [0-9]+' | grep -oE '[0-9]+' | sort -n > /tmp/_da2have.txt
  for i in $(seq 1 $TARGET); do grep -qx "$i" /tmp/_da2have.txt || echo -n "$i "; done
}

# --- 본 실행: 조건별 4셀 append(21~30) ---
for cd in "${CONDS[@]}"; do
  IFS='|' read -r FLAGS MD COND <<< "$cd"
  echo "########## $COND 본실행 $(date +%H:%M:%S) ##########" | tee -a "$D/logs/orion_campaign_progress.log"
  for c in "${CELLS[@]}"; do
    IFS='|' read -r CFG ISBASE SECTION MP4MATCH <<< "$c"
    CFG="$CFG" ISBASE="$ISBASE" SECTION="$SECTION" MP4MATCH="$MP4MATCH" N=10 NOGIF=1 \
      FLAGS="$FLAGS" MD="$MD" COND="$COND" bash run_orion_campaign.sh
  done
done

# --- 재시도: 조건×셀 빠진 런(1..30) 채우기 ---
for round in 1 2 3 4; do
  any=0
  for cd in "${CONDS[@]}"; do
    IFS='|' read -r FLAGS MD COND <<< "$cd"
    for c in "${CELLS[@]}"; do
      IFS='|' read -r CFG ISBASE SECTION MP4MATCH <<< "$c"
      m=$(missing_of "$MD" "$SECTION"); [ -z "$m" ] && continue; any=1
      echo "=== [열화 append2 재시도 R$round] $COND / $SECTION 빠진[$m] $(date +%H:%M:%S) ===" | tee -a "$D/logs/orion_campaign_progress.log"
      CFG="$CFG" ISBASE="$ISBASE" SECTION="$SECTION" RUNS="$m" FLAGS="$FLAGS" MD="$MD" bash run_orion_fill.sh
    done
  done
  [ "$any" -eq 0 ] && { echo "열화 3조건 전 셀 30/30 채워짐"; break; }
done
echo "=== ✅ ORION 열화 3조건 append2(→30런/셀) 완료 $(date +%H:%M:%S) ===" | tee -a "$D/logs/orion_campaign_progress.log"
