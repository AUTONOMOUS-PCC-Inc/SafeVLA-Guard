#!/bin/bash
set +e
D=/home/ubuntu/simlingo/sotif_validation; cd $D
PY=/home/ubuntu/miniconda3/envs/orion/bin/python
EGG=/home/ubuntu/carla-src/PythonAPI/carla/dist/carla-0.9.15-py3.8-linux-x86_64.egg
CARLA_API=/home/ubuntu/carla-src/PythonAPI/carla
export PYTHONPATH="$CARLA_API:$EGG:/home/ubuntu:/home/ubuntu/simlingo/leaderboard:/home/ubuntu/simlingo/scenario_runner:/home/ubuntu/Orion"
export CARLA_PORT=2000 SOTIF_ORION_NO_SPEED_CAP=1 SOTIF_ORION_SPEED_GAIN=1.0 SOTIF_ORION_LKA=1
CFG=configs/pair2_intervention_orion.yaml
OUT_GIF=/home/ubuntu/Desktop/orion_scenario_pair2int_noCollision.gif
mkdir -p logs media/sotif
echo "=== CARLA 기동 $(date +%H:%M:%S) ==="
pkill -9 -f CarlaUE4 2>/dev/null; sleep 4
( cd ~/software/carla0915 && ./CarlaUE4.sh -carla-rpc-port=2000 -quality-level=Epic -RenderOffScreen > "$D/logs/carla_2000.log" 2>&1 & )
for i in $(seq 1 60); do $PY -c "import carla; carla.Client('localhost',2000).get_server_version()" 2>/dev/null && { echo "CARLA 준비됨"; break; }; sleep 2; done
echo "=== 녹화 시작 $(date +%H:%M:%S) ==="
$PY runner/record_sotif.py --config "$CFG" --rss --agent orion --ticks 250 > logs/rec_orion_p2int.log 2>&1
pkill -9 -f CarlaUE4 2>/dev/null
MP4=$(ls -t $D/media/sotif/*cut_in_intervention_orion*.mp4 2>/dev/null | head -1)
[ -z "$MP4" ] && { echo "[ERR] mp4 없음"; exit 1; }
pal=/tmp/p2int_v2_pal.png
ffmpeg -y -i "$MP4" -vf "fps=8,scale=480:-1:flags=lanczos,palettegen" "$pal" >/dev/null 2>&1
ffmpeg -y -i "$MP4" -i "$pal" -lavfi "fps=8,scale=480:-1:flags=lanczos[x];[x][1:v]paletteuse" "$OUT_GIF" >/dev/null 2>&1
ls -lh "$OUT_GIF"; echo "[done] $OUT_GIF"
