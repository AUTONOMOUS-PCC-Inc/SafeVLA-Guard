#!/bin/bash
# UniAD 정상조건 4셀 × 10런. 각 셀 첫 런 후 GIF. 결과 → 바탕화면 UNIAD_SAFETY_NORMAL.md.
#   config: baseline·pair2_int 은 UniAD 매칭(속도 8), intervention·pair2_base 는 ORION 재사용(속도 무관).
set +e
D=/home/ubuntu/simlingo/sotif_validation; cd $D
export FLAGS="" MD=/home/ubuntu/Desktop/UNIAD_SAFETY_NORMAL.md COND="정상조건"

run_cell () {  # $1 CFG  $2 ISBASE  $3 SECTION  $4 MP4MATCH  $5 GIF
  CFG="$1" ISBASE="$2" SECTION="$3" MP4MATCH="$4" GIF="$5" N=10 \
    FLAGS="$FLAGS" MD="$MD" COND="$COND" bash run_uniad_campaign.sh
}

run_cell configs/pair1_baseline_uniad.yaml     1 "pair1_baseline_uniad (위협없음·추종)"   lead_brake_baseline_uniad     uniad_norm_pair1base.gif
run_cell configs/pair1_intervention_orion.yaml 0 "pair1_intervention (앞차 급제동)"       lead_brake_intervention_orion uniad_norm_pair1int.gif
run_cell configs/pair2_baseline_orion.yaml     1 "pair2_baseline (NPC 차선유지)"          cut_in_baseline_orion         uniad_norm_pair2base.gif
run_cell configs/pair2_intervention_uniad.yaml 0 "pair2_intervention_uniad (cut-in)"      cut_in_intervention_uniad     uniad_norm_pair2int.gif

echo "=== UniAD 정상조건 4시나리오 전체 완료 $(date +%H:%M:%S) ===" | tee -a "$D/logs/orion_campaign_progress.log"
