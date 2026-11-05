#!/bin/bash
# 🌫️ 안개 조건 (fog density 70) — ORION 4시나리오 × 10런 순차.
#   각 시나리오 첫 런 후 GIF 1회. 결과 → 바탕화면 ORION_SAFETY_FOG.md.
#   SimLingo 와 동일하게 --fog 70.
set +e
D=/home/ubuntu/simlingo/sotif_validation; cd $D
export FLAGS="--fog 70"
export MD=/home/ubuntu/Desktop/ORION_SAFETY_FOG.md
export COND="🌫️ 안개 (fog density 70)"

run_cell () {  # $1 CFG  $2 ISBASE  $3 SECTION  $4 MP4MATCH  $5 GIF
  CFG="$1" ISBASE="$2" SECTION="$3" MP4MATCH="$4" GIF="$5" N=10 \
    FLAGS="$FLAGS" MD="$MD" COND="$COND" bash run_orion_campaign.sh
}

run_cell configs/pair1_baseline_orion.yaml     1 "pair1_baseline_orion (위협없음·추종)" lead_brake_baseline_orion     orion_fog_pair1base.gif
run_cell configs/pair1_intervention_orion.yaml 0 "pair1_intervention_orion (앞차 급제동)" lead_brake_intervention_orion orion_fog_pair1int.gif
run_cell configs/pair2_baseline_orion.yaml     1 "pair2_baseline_orion (NPC 차선유지)" cut_in_baseline_orion         orion_fog_pair2base.gif
run_cell configs/pair2_intervention_orion.yaml 0 "pair2_intervention_orion (cut-in)" cut_in_intervention_orion     orion_fog_pair2int.gif

echo "=== 🌫️ 안개 4시나리오 전체 완료 $(date +%H:%M:%S) ===" | tee -a "$D/logs/orion_campaign_progress.log"
