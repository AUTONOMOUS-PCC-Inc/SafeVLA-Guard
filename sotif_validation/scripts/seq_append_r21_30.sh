#!/bin/bash
# 4조건 × 4시나리오 × run21~30 추가(각 10런 더 → 30런). 매 런 fresh CARLA. per-tick 로그 축적(r21~r30).
set +e
D=/home/ubuntu/simlingo/sotif_validation
cd $D
export PYTHONPATH=/home/ubuntu/carla-src/PythonAPI/carla/dist/carla-0.9.15-py3.8-linux-x86_64.egg
export CARLA_PORT=2000
PY=/home/ubuntu/miniconda3/envs/simlingo/bin/python
PROG=$D/logs/seq_append_progress.log   # 같은 로그에 이어 기록
echo ">>>>>> [r21~30 확장] 시작" >> $PROG

start_carla () {
  pkill -9 -f CarlaUE4 2>/dev/null; sleep 4
  ( cd ~/software/carla0915 && ./CarlaUE4.sh -carla-rpc-port=2000 -quality-level=Epic -RenderOffScreen > "$D/logs/carla_2000.log" 2>&1 & )
  for i in $(seq 1 60); do $PY -c "import carla; carla.Client('localhost',2000).get_server_version()" 2>/dev/null && return 0; sleep 2; done
  return 1
}

SCN_CFG=(configs/pair1_baseline.yaml configs/pair1_intervention.yaml configs/pair2_baseline.yaml configs/pair2_intervention.yaml)
SCN_T=(p1base p1int p2base p2int)

run_cond () {  # $1 조건명  $2 태그접두  $3 플래그
  local cname="$1" pre="$2" flags="$3"
  echo ">>>> 조건 시작: $cname (r21~r30)" | tee -a $PROG
  for i in 0 1 2 3; do
    local cfg="${SCN_CFG[$i]}" tag="${pre}${SCN_T[$i]}"
    echo ">>> $cname / $tag (10런: r21~r30)" | tee -a $PROG
    for n in $(seq 21 30); do
      start_carla || { echo "[$tag $n] CARLA실패" | tee -a $PROG; continue; }
      local s=$(date +%s)
      rm -f /tmp/app_res.json
      $PY runner/main_runner.py --config "$cfg" --rss --agent simlingo $flags --run-id $n \
          --tag "$tag" --result-json /tmp/app_res.json > "$D/logs/_app_${tag}_$n.out" 2>&1
      local wall=$(( $(date +%s) - s ))
      $PY - "$tag" "$n" "$wall" "$PROG" <<'PY'
import json,sys,os
tag,n,wall,prog=sys.argv[1:5]
try:
    assert os.path.exists("/tmp/app_res.json"),"no json(crash)"
    d=json.load(open("/tmp/app_res.json"))
    coll="💥" if d["collision"] else "무"
    open(prog,"a").write(f"[{tag} {n}] {coll} 개입={'O' if d['intervention'] else 'X'} gap={d['min_gap_lon']} {wall}s\n")
except Exception as e:
    open(prog,"a").write(f"[{tag} {n}] 실패 {e} {wall}s\n")
PY
    done
  done
  echo ">>>> 조건 완료: $cname" | tee -a $PROG
}

run_cond "정상"   ""   ""
run_cond "안개"   "f_" "--fog 70"
run_cond "물방울" "d_" "--droplets"
run_cond "역광"   "g_" "--glare 60:150"

pkill -9 -f CarlaUE4 2>/dev/null
echo "[done] r21~30 확장 160런 완료 (총 30런)" | tee -a $PROG
