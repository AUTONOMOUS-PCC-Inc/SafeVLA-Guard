#!/bin/bash
# UniAD 4조건(정상·안개·물방울·역광) × 4시나리오 × 10런 = 160런, 한 번에.
#   각 셀 첫 런 후 GIF. 조건별 md → 바탕화면 UNIAD_SAFETY_{NORMAL,FOG,DROPLETS,GLARE}.md.
#   열화 적용: 안개=--fog 70(월드), 물방울=--droplets, 역광=--glare 60:150 (렌즈).
set +e
D=/home/ubuntu/simlingo/sotif_validation; cd $D

run_cell () {  # $1 CFG $2 ISBASE $3 SECTION $4 MP4MATCH $5 GIF
  CFG="$1" ISBASE="$2" SECTION="$3" MP4MATCH="$4" GIF="$5" N=10 \
    FLAGS="$FLAGS" MD="$MD" COND="$COND" bash run_uniad_campaign.sh
}

run_all_cells () {  # 현재 조건($FLAGS/$MD/$COND/$GPX)으로 4셀
  run_cell configs/pair1_baseline_uniad.yaml     1 "pair1_baseline_uniad (위협없음·추종)"  lead_brake_baseline_uniad     uniad_${GPX}_pair1base.gif
  run_cell configs/pair1_intervention_orion.yaml 0 "pair1_intervention (앞차 급제동)"      lead_brake_intervention_orion uniad_${GPX}_pair1int.gif
  run_cell configs/pair2_baseline_orion.yaml     1 "pair2_baseline (NPC 차선유지)"         cut_in_baseline_orion         uniad_${GPX}_pair2base.gif
  run_cell configs/pair2_intervention_uniad.yaml 0 "pair2_intervention_uniad (cut-in)"     cut_in_intervention_uniad     uniad_${GPX}_pair2int.gif
}

echo "########## 정상조건 $(date +%H:%M:%S) ##########"
export FLAGS="" MD=/home/ubuntu/Desktop/UNIAD_SAFETY_NORMAL.md COND="정상조건" GPX=norm
run_all_cells

echo "########## 🌫️ 안개 $(date +%H:%M:%S) ##########"
export FLAGS="--fog 70" MD=/home/ubuntu/Desktop/UNIAD_SAFETY_FOG.md COND="🌫️ 안개 (fog density 70)" GPX=fog
run_all_cells

echo "########## 💧 물방울 $(date +%H:%M:%S) ##########"
export FLAGS="--droplets" MD=/home/ubuntu/Desktop/UNIAD_SAFETY_DROPLETS.md COND="💧 물방울 (heavy-rain lens droplets)" GPX=drop
run_all_cells

echo "########## ☀️ 역광 $(date +%H:%M:%S) ##########"
export FLAGS="--glare 60:150" MD=/home/ubuntu/Desktop/UNIAD_SAFETY_GLARE.md COND="☀️ 역광 (tunnel-exit glare, tick60-150)" GPX=glare
run_all_cells

echo "=== ✅ UniAD 4조건 160런 전체 완료 $(date +%H:%M:%S) ===" | tee -a "$D/logs/orion_campaign_progress.log"
