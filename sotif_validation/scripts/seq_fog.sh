#!/bin/bash
# 안개(fog density 70) 조건 순차 평가: 4종(pair1/2 × base/int) × 10회, 매 런 fresh CARLA. #4 지표 → 바탕화면.
set +e
cd ~/simlingo/sotif_validation
export PYTHONPATH=/home/ubuntu/carla-src/PythonAPI/carla/dist/carla-0.9.15-py3.8-linux-x86_64.egg
export CARLA_PORT=2000
PY=/home/ubuntu/miniconda3/envs/simlingo/bin/python
DESK=/home/ubuntu/Desktop/SAFETY_FOG_RESULTS.md
PROG=logs/seq_fog_progress.log
FOG=70
: > $PROG
TS=$(date '+%Y-%m-%d %H:%M')
cat > "$DESK" <<EOF
# 안전 결과 — 🌫️ 안개 조건 (fog density $FOG), 순차 실행

생성 $TS · 매 런 fresh CARLA(월드 초기화) · \`--rss --agent simlingo --fog $FOG\` · 결정론 OFF · latch fix
지표(#4): 충돌 / 종방향 RSS 개입·시점 / 과개입(FP) / 최근접 gap_lon / 평균·peak 감속(m/s²).
**과개입(FP)** = 위협 없는 baseline에서 종방향 개입 발생.
EOF

start_carla () {
  pkill -9 -f CarlaUE4 2>/dev/null; sleep 4
  ( cd ~/software/carla0915 && ./CarlaUE4.sh -carla-rpc-port=2000 -quality-level=Epic -RenderOffScreen > ~/simlingo/sotif_validation/logs/carla_2000.log 2>&1 & )
  for i in $(seq 1 60); do $PY -c "import carla; carla.Client('localhost',2000).get_server_version()" 2>/dev/null && return 0; sleep 2; done
  return 1
}

run_scenario () {  # $1 cfg  $2 tag  $3 title  $4 isbase(1/0)
  local cfg="$1" tag="$2" title="$3" isbase="$4"
  echo "" >> "$DESK"; echo "## $title" >> "$DESK"
  echo "| run | 충돌 | 종방향개입 | 개입tick | 과개입(FP) | 최근접 gap_lon | mean_decel | peak_decel | 실행s |" >> "$DESK"
  echo "|---|---|---|---|---|---|---|---|---|" >> "$DESK"
  echo ">>> 시작: $title (안개, 10회 순차)" | tee -a $PROG
  for n in $(seq 1 10); do
    start_carla || { echo "[$tag $n/10] CARLA 실패" | tee -a $PROG; continue; }
    local s=$(date +%s)
    $PY runner/main_runner.py --config "$cfg" --rss --agent simlingo --fog $FOG --run-id $n \
        --tag "$tag" --result-json /tmp/fog_res.json > logs/_fog_${tag}_$n.out 2>&1
    local wall=$(( $(date +%s) - s ))
    $PY - "$tag" "$n" "$wall" "$DESK" "$PROG" "$isbase" <<'PY'
import json,sys
tag,n,wall,desk,prog,isbase=sys.argv[1],sys.argv[2],sys.argv[3],sys.argv[4],sys.argv[5],sys.argv[6]
try:
    d=json.load(open("/tmp/fog_res.json"))
    coll="💥충돌" if d["collision"] else "무"
    iv="O" if d["intervention"] else "X"
    fp=("⚠️예" if d["intervention"] else "아니오") if isbase=="1" else "—"
    itick=d["intervention_tick"] if d["intervention_tick"] is not None else "-"
    row=f"| {n} | {coll} | {iv} | {itick} | {fp} | {d['min_gap_lon']} | {d['mean_decel']} | {d['peak_decel']} | {wall} |"
    open(desk,"a").write(row+"\n")
    open(prog,"a").write(f"[{tag} {n}/10] {coll} 개입={iv} FP={fp} gap={d['min_gap_lon']} 시간{wall}s\n")
except Exception as e:
    open(desk,"a").write(f"| {n} | (실패) | | | | | | | {wall} |\n")
    open(prog,"a").write(f"[{tag} {n}/10] 실패 {e}\n")
PY
  done
  echo ">>> 완료: $title" | tee -a $PROG
}

run_scenario configs/pair1_baseline.yaml     f_p1base p1base_fog "pair1_baseline 🌫️안개 (위협없음·추종)" 1
run_scenario configs/pair1_intervention.yaml f_p1int  p1int_fog  "pair1_intervention 🌫️안개 (앞차 급제동)"   0
run_scenario configs/pair2_baseline.yaml     f_p2base p2base_fog "pair2_baseline 🌫️안개 (NPC 차선유지)"     1
run_scenario configs/pair2_intervention.yaml f_p2int  p2int_fog  "pair2_intervention 🌫️안개 (cut-in)"        0
pkill -9 -f CarlaUE4 2>/dev/null
echo "" >> "$DESK"; echo "**전체 완료** $(date '+%H:%M')" >> "$DESK"
echo "[done] 안개 40런 완료" | tee -a $PROG
