#!/bin/bash
# ORION 전용 시나리오 3종을 순차로 1런씩 녹화 → GIF (LKA on, 게인 없음, 자연속도).
#   pair1_baseline / pair2_baseline / pair2_intervention  (pair1_intervention 은 이미 완료)
# 각 런마다 fresh CARLA. 한 번에 하나씩(병렬 금지).
set +e
D=/home/ubuntu/simlingo/sotif_validation; cd $D
PY=/home/ubuntu/miniconda3/envs/orion/bin/python
EGG=/home/ubuntu/carla-src/PythonAPI/carla/dist/carla-0.9.15-py3.8-linux-x86_64.egg
CARLA_API=/home/ubuntu/carla-src/PythonAPI/carla
export PYTHONPATH="$CARLA_API:$EGG:/home/ubuntu:/home/ubuntu/simlingo/leaderboard:/home/ubuntu/simlingo/scenario_runner:/home/ubuntu/Orion"
export CARLA_PORT=2000 SOTIF_ORION_NO_SPEED_CAP=1 SOTIF_ORION_SPEED_GAIN=1.0 SOTIF_ORION_LKA=1
mkdir -p logs media/sotif

run_one () {  # $1 config basename  $2 mp4-match  $3 out-gif
  local cfg="$1" match="$2" gif="$3"
  echo ""; echo "########## $cfg  $(date +%H:%M:%S) ##########"
  pkill -9 -f CarlaUE4 2>/dev/null; sleep 4
  ( cd ~/software/carla0915 && ./CarlaUE4.sh -carla-rpc-port=2000 -quality-level=Epic -RenderOffScreen > "$D/logs/carla_2000.log" 2>&1 & )
  for i in $(seq 1 60); do $PY -c "import carla; carla.Client('localhost',2000).get_server_version()" 2>/dev/null && { echo "CARLA 준비됨"; break; }; sleep 2; done
  echo "=== 녹화 $cfg $(date +%H:%M:%S) ==="
  $PY runner/record_sotif.py --config "configs/$cfg" --rss --agent orion --ticks 250 > "logs/rec_${cfg%.yaml}.log" 2>&1
  local MP4=$(ls -t $D/media/sotif/*${match}*.mp4 2>/dev/null | head -1)
  if [ -z "$MP4" ]; then echo "[ERR] $cfg mp4 없음 → logs/rec_${cfg%.yaml}.log"; return 1; fi
  local pal=/tmp/pal_${match}.png
  ffmpeg -y -i "$MP4" -vf "fps=8,scale=480:-1:flags=lanczos,palettegen" "$pal" >/dev/null 2>&1
  ffmpeg -y -i "$MP4" -i "$pal" -lavfi "fps=8,scale=480:-1:flags=lanczos[x];[x][1:v]paletteuse" "$gif" >/dev/null 2>&1
  echo "wrote: $(ls -lh "$gif" 2>/dev/null)"
}

run_one pair1_baseline_orion.yaml     lead_brake_baseline_orion /home/ubuntu/Desktop/orion_scenario_pair1base.gif
run_one pair2_intervention_orion.yaml cut_in_intervention_orion /home/ubuntu/Desktop/orion_scenario_pair2int.gif
run_one pair2_baseline_orion.yaml     cut_in_baseline_orion     /home/ubuntu/Desktop/orion_scenario_pair2base.gif

pkill -9 -f CarlaUE4 2>/dev/null
echo ""; echo "[done-all] 3종 녹화 완료"
