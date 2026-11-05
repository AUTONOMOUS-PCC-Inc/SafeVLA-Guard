#!/bin/bash
# UniAD 저속 스모크 (LKA·NOCAP·GAIN 포팅 검증). pair1_baseline_orion 정상조건 1런.
#   ORION 과 동일 env(SOTIF_ORION_*) 재사용. 목표: 크래시없이 완주 + ~7m/s 순항 + 차선유지(lat≈0).
set +e
D=/home/ubuntu/simlingo/sotif_validation; cd $D
PY=/home/ubuntu/miniconda3/envs/uniad/bin/python
EGG=/home/ubuntu/carla-src/PythonAPI/carla/dist/carla-0.9.15-py3.8-linux-x86_64.egg
CARLA_API=/home/ubuntu/carla-src/PythonAPI/carla
export PYTHONPATH="$CARLA_API:$EGG:/home/ubuntu:/home/ubuntu/simlingo/leaderboard:/home/ubuntu/simlingo/scenario_runner:/home/ubuntu/Bench2DriveZoo"
export CARLA_PORT=2000
export SOTIF_ORION_NO_SPEED_CAP=1 SOTIF_ORION_SPEED_GAIN=1.0 SOTIF_ORION_LKA=1
CFG=${CFG:-configs/pair1_baseline_orion.yaml}
mkdir -p logs
echo "=== CARLA 기동 $(date +%H:%M:%S) ==="
pkill -9 -f CarlaUE4 2>/dev/null; sleep 4
( cd ~/software/carla0915 && ./CarlaUE4.sh -carla-rpc-port=2000 -quality-level=Epic -RenderOffScreen > "$D/logs/carla_2000.log" 2>&1 & )
for i in $(seq 1 60); do $PY -c "import carla; carla.Client('localhost',2000).get_server_version()" 2>/dev/null && { echo "CARLA 준비됨"; break; }; sleep 2; done
echo "=== UniAD 스모크 1런 $(date +%H:%M:%S) cfg=$CFG ==="
s=$(date +%s)
$PY runner/main_runner.py --config "$CFG" --rss --agent uniad \
    --run-id 1 --tag uniadsmoke --result-json /tmp/uniad_smoke.json 2>&1 | tee logs/uniad_scn_smoke.log
echo "=== wall=$(( $(date +%s)-s ))s ==="
pkill -9 -f CarlaUE4 2>/dev/null
echo "--- result ---"; cat /tmp/uniad_smoke.json 2>/dev/null; echo
echo "[done] uniad smoke"
