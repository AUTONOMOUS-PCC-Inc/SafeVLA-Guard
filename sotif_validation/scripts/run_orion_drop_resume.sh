#!/bin/bash
# 💧 물방울 중단분 이어하기:
#   (1) pair1_intervention run 6 fill  (2) pair2_intervention run 5~10 (마지막+1부터 자동)
# 둘 다 --droplets, MD=ORION_SAFETY_DROPLETS.md.
set +e
D=/home/ubuntu/simlingo/sotif_validation; cd $D
export FLAGS="--droplets"
export MD=/home/ubuntu/Desktop/ORION_SAFETY_DROPLETS.md
export COND="💧 물방울 (heavy-rain lens droplets)"

echo "########## (1) pair1_intervention 물방울 run 6 fill $(date +%H:%M:%S) ##########"
CFG=configs/pair1_intervention_orion.yaml ISBASE=0 \
  SECTION="pair1_intervention_orion (앞차 급제동)" RUNS="6" \
  FLAGS="$FLAGS" MD="$MD" bash run_orion_fill.sh

echo "########## (2) pair2_intervention 물방울 run 5~10 이어하기 $(date +%H:%M:%S) ##########"
CFG=configs/pair2_intervention_orion.yaml ISBASE=0 \
  SECTION="pair2_intervention_orion (cut-in)" \
  MP4MATCH=cut_in_intervention_orion GIF=orion_drop_pair2int.gif \
  FLAGS="$FLAGS" MD="$MD" COND="$COND" N=6 bash run_orion_campaign.sh

echo "=== 💧 물방울 중단분 이어하기 완료 $(date +%H:%M:%S) ===" | tee -a "$D/logs/orion_campaign_progress.log"
