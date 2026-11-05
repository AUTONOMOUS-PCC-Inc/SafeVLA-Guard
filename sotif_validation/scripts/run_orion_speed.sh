#!/bin/bash
# Step I-1: ORION 속도캡 해제 실험.
#   ORION 은 orion_b2d_agent.py:413 에서 speed>5 m/s 면 스로틀을 0으로 만든다.
#   → 20 m/s 시나리오에서 앞차를 못 따라감(gap 85→213m). SimLingo 와 속도를 맞추려
#     캡을 풀고(NOCAP=1) 필요하면 목표속도 게인(GAIN)을 준다.
# 반드시 orion env. 한 번에 한 조건씩 순차 실행(병렬 금지 — GPU 경합이 결과를 바꾼다).
#
#   NOCAP=1 GAIN=1.0 bash run_orion_speed.sh
set +e
D=/home/ubuntu/simlingo/sotif_validation
cd $D
PY=/home/ubuntu/miniconda3/envs/orion/bin/python
EGG=/home/ubuntu/carla-src/PythonAPI/carla/dist/carla-0.9.15-py3.8-linux-x86_64.egg
CARLA_API=/home/ubuntu/carla-src/PythonAPI/carla
export PYTHONPATH="$CARLA_API:$EGG:/home/ubuntu:/home/ubuntu/simlingo/leaderboard:/home/ubuntu/simlingo/scenario_runner:/home/ubuntu/Orion"
export CARLA_PORT=2000

export SOTIF_ORION_NO_SPEED_CAP=${NOCAP:-0}
export SOTIF_ORION_SPEED_GAIN=${GAIN:-1.0}
CFG=${CFG:-configs/pair1_baseline.yaml}
TAG=${TAG:-orionspd_nocap${SOTIF_ORION_NO_SPEED_CAP}_g${SOTIF_ORION_SPEED_GAIN}}

mkdir -p logs
echo "=== 조건: NO_SPEED_CAP=$SOTIF_ORION_NO_SPEED_CAP  GAIN=$SOTIF_ORION_SPEED_GAIN  cfg=$CFG ==="
echo "=== CARLA 기동 (헤드리스) $(date +%H:%M:%S) ==="
pkill -9 -f CarlaUE4 2>/dev/null; sleep 4
( cd ~/software/carla0915 && ./CarlaUE4.sh -carla-rpc-port=2000 -quality-level=Epic -RenderOffScreen > "$D/logs/carla_2000.log" 2>&1 & )
for i in $(seq 1 60); do $PY -c "import carla; carla.Client('localhost',2000).get_server_version()" 2>/dev/null && { echo "CARLA 준비됨"; break; }; sleep 2; done

echo "=== ORION 1런 시작 $(date +%H:%M:%S) (모델 로드 ~4분 + 주행) ==="
s=$(date +%s)
$PY runner/main_runner.py --config "$CFG" --rss --agent orion \
    --run-id 1 --tag "$TAG" --result-json /tmp/orion_${TAG}.json 2>&1 | tee logs/${TAG}.log
echo "=== wall=$(( $(date +%s)-s ))s $(date +%H:%M:%S) ==="
echo "--- result ---"; cat /tmp/orion_${TAG}.json 2>/dev/null; echo
pkill -9 -f CarlaUE4 2>/dev/null
echo "[done] $TAG"
