#!/bin/bash
# (가) 저속 시나리오 패밀리의 **관문 테스트**.
#
# 핵심 위험: `cruise_speed_ms` 는 ego 의 **초기 속도만** 정한다(set_target_velocity 1회).
# 그 뒤 속도는 전적으로 에이전트가 정한다. 그런데 pair2_intervention.yaml 주석에 기록된
# Step F 실측대로 **SimLingo 는 cruise 를 안 지키고 ~20 m/s 로 가속**한다.
# 그렇다면 저속(4.5 m/s) 시나리오에서 앞차는 4.5 로 가는데 SimLingo 만 20 으로 달려
# 매 런 추돌하거나 추월해 버려 (가) 자체가 성립하지 않는다.
#
# 이 스크립트는 그 한 가지만 확인한다: **SimLingo 가 저속 앞차를 추종하는가?**
#   추종하면 (가) 진행 가능 / 가속·추월하면 (가) 폐기.
set +e
D=/home/ubuntu/simlingo/sotif_validation
cd $D
export PYTHONPATH=/home/ubuntu/carla-src/PythonAPI/carla/dist/carla-0.9.15-py3.8-linux-x86_64.egg
export CARLA_PORT=2000
PY=/home/ubuntu/miniconda3/envs/simlingo/bin/python
CFG=${CFG:-configs/pair1_baseline_lowspeed.yaml}
TAG=${TAG:-simlingo_lowspeed_gate}
mkdir -p logs

echo "=== CARLA 기동 (헤드리스) $(date +%H:%M:%S) ==="
pkill -9 -f CarlaUE4 2>/dev/null; sleep 4
( cd ~/software/carla0915 && ./CarlaUE4.sh -carla-rpc-port=2000 -quality-level=Epic -RenderOffScreen > "$D/logs/carla_2000.log" 2>&1 & )
for i in $(seq 1 60); do $PY -c "import carla; carla.Client('localhost',2000).get_server_version()" 2>/dev/null && { echo "CARLA 준비됨"; break; }; sleep 2; done

echo "=== SimLingo 저속 관문 1런 $(date +%H:%M:%S) cfg=$CFG ==="
s=$(date +%s)
$PY runner/main_runner.py --config "$CFG" --rss --agent simlingo \
    --run-id 1 --tag "$TAG" --result-json /tmp/simlingo_gate.json 2>&1 | tee logs/${TAG}.log
echo "=== wall=$(( $(date +%s)-s ))s ==="
echo "--- result ---"; cat /tmp/simlingo_gate.json 2>/dev/null; echo
pkill -9 -f CarlaUE4 2>/dev/null
echo "[done] $TAG"
