#!/bin/bash
# 열화 3조건 pair2_intervention 셀의 빠진 런만 채운다(오버슈트 없음).
#   안개#29, 물방울#29, 역광#29·#30 → 각 셀 30/30. 크래시 대비 재시도(최대 5라운드).
set +e
D=/home/ubuntu/simlingo/sotif_validation; cd $D
CFG=configs/pair2_intervention_orion.yaml
ISBASE=0
SECTION="pair2_intervention_orion (cut-in)"

# "FLAGS|MD" (열화별)
TARGETS=(
 "--fog 70|/home/ubuntu/Desktop/ORION_SAFETY_FOG.md"
 "--droplets|/home/ubuntu/Desktop/ORION_SAFETY_DROPLETS.md"
 "--glare 60:150|/home/ubuntu/Desktop/ORION_SAFETY_GLARE.md"
)

missing_of () {  # $1 MD → SECTION 에서 1..30 빠진 번호
  awk -v sec="## $SECTION" '$0==sec{p=1;next} /^## /{p=0} p && /^\| [0-9]+ \|/{print}' "$1" \
    | grep -oE '^\| [0-9]+' | grep -oE '[0-9]+' | sort -n > /tmp/_rem_have.txt
  for i in $(seq 1 30); do grep -qx "$i" /tmp/_rem_have.txt || echo -n "$i "; done
}

for round in 1 2 3 4 5; do
  any=0
  for t in "${TARGETS[@]}"; do
    IFS='|' read -r FLAGS MD <<< "$t"
    m=$(missing_of "$MD"); [ -z "$m" ] && continue; any=1
    echo "=== [잔여채움 R$round] $MD 빠진[$m] $(date +%H:%M:%S) ===" | tee -a "$D/logs/orion_campaign_progress.log"
    CFG="$CFG" ISBASE="$ISBASE" SECTION="$SECTION" RUNS="$m" FLAGS="$FLAGS" MD="$MD" bash run_orion_fill.sh
  done
  [ "$any" -eq 0 ] && { echo "=== ✅ 열화 3조건 pair2_int 30/30 전부 채워짐 $(date +%H:%M:%S) ===" | tee -a "$D/logs/orion_campaign_progress.log"; break; }
done
