#!/bin/bash
# OpenDriveVLA closed-loop 스모크 (2-프로세스 파이프라인).
#   [B] odvla_server.py  (odvla env)  — 모델 상주, 궤적 생성
#   [A] main_runner      (uniad env)  — CARLA + UniAD, 궤적 수신 → 제어
# 두 모델은 torch 버전이 달라 한 프로세스에 못 올린다(실측: undefined symbol).
set +e
D=/home/ubuntu/simlingo/sotif_validation
cd $D
BRIDGE=${BRIDGE:-/tmp/odvla_bridge}
CFG=${CFG:-configs/pair1_baseline_lowspeed.yaml}
TAG=${TAG:-odvlasmoke}

rm -rf "$BRIDGE"; mkdir -p "$BRIDGE"; rm -f "$BRIDGE/STOP" "$BRIDGE/READY"
mkdir -p logs

echo "=== [B] OpenDriveVLA 서버 기동 $(date +%H:%M:%S) ==="
PYTHONPATH=/home/ubuntu/OpenDriveVLA \
/home/ubuntu/miniconda3/envs/odvla/bin/python $D/odvla_server.py \
    --bridge-dir "$BRIDGE" > $D/logs/odvla_server.log 2>&1 &
SERVER_PID=$!
echo "  서버 PID=$SERVER_PID (모델 로드 대기)"

echo "=== [A] CARLA 기동 ==="
pkill -9 -f CarlaUE4 2>/dev/null; sleep 4
PY=/home/ubuntu/miniconda3/envs/uniad/bin/python
EGG=/home/ubuntu/carla-src/PythonAPI/carla/dist/carla-0.9.15-py3.8-linux-x86_64.egg
CARLA_API=/home/ubuntu/carla-src/PythonAPI/carla
export PYTHONPATH="$CARLA_API:$EGG:/home/ubuntu:/home/ubuntu/simlingo/leaderboard:/home/ubuntu/simlingo/scenario_runner:/home/ubuntu/Bench2DriveZoo"
export CARLA_PORT=2000
export SOTIF_ODVLA_BRIDGE_DIR="$BRIDGE"
export SOTIF_KEEP_UNIAD_FEATS=1
( cd ~/software/carla0915 && ./CarlaUE4.sh -carla-rpc-port=2000 -quality-level=Epic -RenderOffScreen > "$D/logs/carla_2000.log" 2>&1 & )
for i in $(seq 1 60); do $PY -c "import carla; carla.Client('localhost',2000).get_server_version()" 2>/dev/null && { echo "  CARLA 준비됨"; break; }; sleep 2; done

echo "=== [A] OpenDriveVLA closed-loop 1런 시작 $(date +%H:%M:%S) ==="
s=$(date +%s)
$PY runner/main_runner.py --config "$CFG" --rss --agent opendrivevla \
    --run-id 1 --tag "$TAG" --result-json /tmp/odvla_res.json
echo "=== exit=$? wall=$(( $(date +%s)-s ))s $(date +%H:%M:%S) ==="
echo "--- result ---"; cat /tmp/odvla_res.json 2>/dev/null

touch "$BRIDGE/STOP"
sleep 2; kill $SERVER_PID 2>/dev/null
pkill -9 -f CarlaUE4 2>/dev/null
echo "[done] OpenDriveVLA 스모크 종료"
