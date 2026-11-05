#!/bin/bash
set +e
D=/home/ubuntu/simlingo/sotif_validation; cd $D
fill () {  # $1 CFG $2 ISBASE $3 SECTION $4 RUNS $5 FLAGS $6 MD
  CFG="$1" ISBASE="$2" SECTION="$3" RUNS="$4" FLAGS="$5" MD="$6" \
    PY_ENV=uniad bash run_uniad_fill.sh
}
# 정상
fill configs/pair1_baseline_uniad.yaml 1 "pair1_baseline_uniad (위협없음·추종)" "5" "" /home/ubuntu/Desktop/UNIAD_SAFETY_NORMAL.md
fill configs/pair2_baseline_orion.yaml 1 "pair2_baseline (NPC 차선유지)" "2 10" "" /home/ubuntu/Desktop/UNIAD_SAFETY_NORMAL.md
# 물방울
fill configs/pair2_intervention_uniad.yaml 0 "pair2_intervention_uniad (cut-in)" "7" "--droplets" /home/ubuntu/Desktop/UNIAD_SAFETY_DROPLETS.md
# 역광
fill configs/pair2_intervention_uniad.yaml 0 "pair2_intervention_uniad (cut-in)" "10" "--glare 60:150" /home/ubuntu/Desktop/UNIAD_SAFETY_GLARE.md
fill configs/pair1_intervention_orion.yaml 0 "pair1_intervention (앞차 급제동)" "3" "--glare 60:150" /home/ubuntu/Desktop/UNIAD_SAFETY_GLARE.md
echo "=== UniAD fill 완료 $(date +%H:%M:%S) ===" | tee -a "$D/logs/orion_campaign_progress.log"
