#!/bin/bash
# Phase 5 스모크: ORION으로 CARLA closed-loop 1런 (정상조건 pair1_baseline).
# 반드시 orion env로 실행. simlingo env 아님.
set +e
D=/home/ubuntu/simlingo/sotif_validation
cd $D
PY=/home/ubuntu/miniconda3/envs/orion/bin/python
EGG=/home/ubuntu/carla-src/PythonAPI/carla/dist/carla-0.9.15-py3.8-linux-x86_64.egg
CARLA_API=/home/ubuntu/carla-src/PythonAPI/carla
# Phase1에서 확정한 경로 조합 (CARLA PythonAPI가 앞쪽에 와야 srunner의 agents import가 맞음)
export PYTHONPATH="$CARLA_API:$EGG:/home/ubuntu:/home/ubuntu/simlingo/leaderboard:/home/ubuntu/simlingo/scenario_runner:/home/ubuntu/Orion"
export CARLA_PORT=2000

echo "=== CARLA 기동 (헤드리스) $(date +%H:%M:%S) ==="
pkill -9 -f CarlaUE4 2>/dev/null; sleep 4
( cd ~/software/carla0915 && ./CarlaUE4.sh -carla-rpc-port=2000 -quality-level=Epic -RenderOffScreen > "$D/logs/carla_2000.log" 2>&1 & )
for i in $(seq 1 60); do $PY -c "import carla; carla.Client('localhost',2000).get_server_version()" 2>/dev/null && { echo "CARLA 준비됨"; break; }; sleep 2; done

echo "=== ORION 1런 시작 $(date +%H:%M:%S) (모델 로드 ~4분 + 주행) ==="
s=$(date +%s)
$PY runner/main_runner.py --config configs/pair1_baseline_lowspeed.yaml --rss --agent orion \
    --run-id 1 --tag orionlow --result-json /tmp/orion_low_res.json
echo "=== exit=$? wall=$(( $(date +%s)-s ))s $(date +%H:%M:%S) ==="
echo "--- result ---"; cat /tmp/orion_low_res.json 2>/dev/null
pkill -9 -f CarlaUE4 2>/dev/null
echo "[done] ORION 스모크 종료"
