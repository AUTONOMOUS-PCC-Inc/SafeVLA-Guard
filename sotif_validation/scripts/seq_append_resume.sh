#!/bin/bash
# [재개용] append 160런 중단분 이어하기 — 남은 18런만. 끝나면 regen_all_20.py로 4파일 재집계.
# 남은: 안개 f_p1int r20 / 역광 g_p1base r15 / 역광 g_p2base r15-20 / 역광 g_p2int r11-20
set +e
D=/home/ubuntu/simlingo/sotif_validation
cd $D
export PYTHONPATH=/home/ubuntu/carla-src/PythonAPI/carla/dist/carla-0.9.15-py3.8-linux-x86_64.egg
export CARLA_PORT=2000
PY=/home/ubuntu/miniconda3/envs/simlingo/bin/python
PROG=$D/logs/seq_append_progress.log

start_carla () {
  pkill -9 -f CarlaUE4 2>/dev/null; sleep 4
  ( cd ~/software/carla0915 && ./CarlaUE4.sh -carla-rpc-port=2000 -quality-level=Epic -RenderOffScreen > "$D/logs/carla_2000.log" 2>&1 & )
  for i in $(seq 1 60); do $PY -c "import carla; carla.Client('localhost',2000).get_server_version()" 2>/dev/null && return 0; sleep 2; done
  return 1
}

one () {  # $1 cfg  $2 tag  $3 flags  $4 run-id
  start_carla || { echo "[$2 $4] CARLA실패" | tee -a $PROG; return; }
  local s=$(date +%s); rm -f /tmp/app_res.json
  $PY runner/main_runner.py --config "$1" --rss --agent simlingo $3 --run-id $4 \
      --tag "$2" --result-json /tmp/app_res.json > "$D/logs/_app_$2_$4.out" 2>&1
  local wall=$(( $(date +%s)-s ))
  $PY - "$2" "$4" "$wall" "$PROG" <<'PY'
import json,sys,os
tag,n,wall,prog=sys.argv[1:5]
try:
    assert os.path.exists("/tmp/app_res.json"),"crash"
    d=json.load(open("/tmp/app_res.json"))
    open(prog,"a").write(f"[{tag} {n}] {'💥' if d['collision'] else '무'} 개입={'O' if d['intervention'] else 'X'} gap={d['min_gap_lon']} {wall}s\n")
except Exception as e:
    open(prog,"a").write(f"[{tag} {n}] 실패 {e} {wall}s\n")
PY
}

echo ">>>> [재개] 남은 18런 시작" | tee -a $PROG
one configs/pair1_intervention.yaml f_p1int "--fog 70"       20
one configs/pair1_baseline.yaml     g_p1base "--glare 60:150" 15
for r in 15 16 17 18 19 20; do one configs/pair2_baseline.yaml     g_p2base "--glare 60:150" $r; done
for r in 11 12 13 14 15 16 17 18 19 20; do one configs/pair2_intervention.yaml g_p2int "--glare 60:150" $r; done
pkill -9 -f CarlaUE4 2>/dev/null
echo "[done] append 160런 완료(재개분 포함)" | tee -a $PROG
echo ">> 이제: python /tmp/.../scratchpad/regen_all_20.py 실행해 4파일+매트릭스 20런 최종 재집계" | tee -a $PROG
