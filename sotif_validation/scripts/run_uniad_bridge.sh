#!/bin/bash
# UniAD closed-loop 스모크: CARLA 1런 (정상조건 pair1_baseline). 반드시 uniad env로 실행.
set +e
D=/home/ubuntu/simlingo/sotif_validation
cd $D
PY=/home/ubuntu/miniconda3/envs/uniad/bin/python
EGG=/home/ubuntu/carla-src/PythonAPI/carla/dist/carla-0.9.15-py3.8-linux-x86_64.egg
CARLA_API=/home/ubuntu/carla-src/PythonAPI/carla
export PYTHONPATH="$CARLA_API:$EGG:/home/ubuntu:/home/ubuntu/simlingo/leaderboard:/home/ubuntu/simlingo/scenario_runner:/home/ubuntu/Bench2DriveZoo"
export CARLA_PORT=2000
export SOTIF_DUMP_UNIAD_FEATS=1
export SOTIF_UNIAD_BRIDGE_DIR=/tmp/uniad_bridge
export SOTIF_KEEP_UNIAD_FEATS=1

echo "=== CARLA 기동 $(date +%H:%M:%S) ==="
pkill -9 -f CarlaUE4 2>/dev/null; sleep 4
( cd ~/software/carla0915 && ./CarlaUE4.sh -carla-rpc-port=2000 -quality-level=Epic -RenderOffScreen > "$D/logs/carla_2000.log" 2>&1 & )
for i in $(seq 1 60); do $PY -c "import carla; carla.Client('localhost',2000).get_server_version()" 2>/dev/null && { echo "CARLA 준비됨"; break; }; sleep 2; done

echo "=== UniAD 1런 시작 $(date +%H:%M:%S) ==="
s=$(date +%s)
$PY runner/main_runner.py --config configs/pair1_baseline_lowspeed.yaml --rss --agent uniad \
    --run-id 1 --tag uniadbridge --result-json /tmp/uniad_bridge_res.json
echo "=== exit=$? wall=$(( $(date +%s)-s ))s $(date +%H:%M:%S) ==="
echo "--- result ---"; cat /tmp/uniad_bridge_res.json 2>/dev/null
pkill -9 -f CarlaUE4 2>/dev/null
echo "[done] UniAD 스모크 종료"
