#!/bin/bash
# UniAD 크래시 빠진런 정확 타깃 fill (섹션 정확히 지정).
set +e
D=/home/ubuntu/simlingo/sotif_validation; cd $D
f () { CFG="$1" ISBASE="$2" SECTION="$3" RUNS="$4" FLAGS="$5" MD="$6" bash run_uniad_fill.sh; }
f configs/pair2_baseline_orion.yaml     1 "pair2_baseline (NPC 차선유지)"        "2 10" ""               /home/ubuntu/Desktop/UNIAD_SAFETY_NORMAL.md
f configs/pair1_baseline_uniad.yaml     1 "pair1_baseline_uniad (위협없음·추종)" "7"    "--droplets"     /home/ubuntu/Desktop/UNIAD_SAFETY_DROPLETS.md
f configs/pair1_baseline_uniad.yaml     1 "pair1_baseline_uniad (위협없음·추종)" "10"   "--glare 60:150" /home/ubuntu/Desktop/UNIAD_SAFETY_GLARE.md
f configs/pair1_intervention_orion.yaml 0 "pair1_intervention (앞차 급제동)"     "3"    "--glare 60:150" /home/ubuntu/Desktop/UNIAD_SAFETY_GLARE.md
echo "=== UniAD fill2 완료 $(date +%H:%M:%S) ===" | tee -a "$D/logs/orion_campaign_progress.log"
