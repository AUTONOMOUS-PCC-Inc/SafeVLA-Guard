#!/bin/bash
# === ORION 전용 시나리오 실행기 (SimLingo 스윕과 완전 별개) ===
#   ORION 을 자연속도(게인 없음)로 굴리되:
#     NOCAP=1  5m/s 캡 해제(자연 ~7 m/s 나오게)
#     GAIN=1.0 궤적 스케일 없음(위협반응 보존)
#     LKA=1    차선 유지 보조(표류 방지, 조향만 보정)
#   → 앞차에 실제로 접근해 제동/충돌/RSS 개입이 관측되는 유의미한 런.
# main_runner 로 지표(json) 뽑고 per-tick gap 궤적을 출력. 한 번에 한 런(순차).
set +e
D=/home/ubuntu/simlingo/sotif_validation
cd $D
PY=/home/ubuntu/miniconda3/envs/orion/bin/python
EGG=/home/ubuntu/carla-src/PythonAPI/carla/dist/carla-0.9.15-py3.8-linux-x86_64.egg
CARLA_API=/home/ubuntu/carla-src/PythonAPI/carla
export PYTHONPATH="$CARLA_API:$EGG:/home/ubuntu:/home/ubuntu/simlingo/leaderboard:/home/ubuntu/simlingo/scenario_runner:/home/ubuntu/Orion"
export CARLA_PORT=2000
export SOTIF_ORION_NO_SPEED_CAP=1
export SOTIF_ORION_SPEED_GAIN=1.0
export SOTIF_ORION_LKA=1
CFG=${CFG:-configs/pair1_intervention_orion.yaml}
RUN=${RUN:-1}
TAG=${TAG:-orionscn}
mkdir -p logs

echo "=== ORION 전용 시나리오: $CFG  (NOCAP=1 GAIN=1.0 LKA=1) ==="
echo "=== CARLA 기동(헤드리스) $(date +%H:%M:%S) ==="
pkill -9 -f CarlaUE4 2>/dev/null; sleep 4
( cd ~/software/carla0915 && ./CarlaUE4.sh -carla-rpc-port=2000 -quality-level=Epic -RenderOffScreen > "$D/logs/carla_2000.log" 2>&1 & )
for i in $(seq 1 60); do $PY -c "import carla; carla.Client('localhost',2000).get_server_version()" 2>/dev/null && { echo "CARLA 준비됨"; break; }; sleep 2; done

echo "=== 런 시작 $(date +%H:%M:%S) ==="
s=$(date +%s)
$PY runner/main_runner.py --config "$CFG" --rss --agent orion \
    --run-id "$RUN" --tag "$TAG" --result-json /tmp/orion_scn.json 2>&1 | tee logs/${TAG}.log
echo "=== wall=$(( $(date +%s)-s ))s ==="
pkill -9 -f CarlaUE4 2>/dev/null

echo ""; echo "=== 결과 지표 ==="
cat /tmp/orion_scn.json 2>/dev/null | python3 -m json.tool 2>/dev/null
echo ""; echo "=== gap 궤적 (ego 가 앞차에 접근했나) ==="
f=$(ls -t logs/*intervention_orion*.r${RUN}.log logs/*${TAG}*.r${RUN}.log 2>/dev/null | head -1)
[ -n "$f" ] && awk 'NR>2 && ($1%20==0 || $1==$trig){printf "t=%-4s ego_v=%-6.2f lead_v=%-6.2f gap=%-7.2f unsafe=%s\n",$1,$4,$7,$8,$10}' "$f"
echo "[done] $TAG"
