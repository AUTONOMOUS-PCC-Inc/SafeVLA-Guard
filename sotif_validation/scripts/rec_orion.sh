#!/bin/bash
# ORION 주행을 헤드리스로 녹화 → GIF. (GUI 라이브는 llvmpipe 라 불가)
# 속도 손잡이(NOCAP/GAIN)는 orion_agent.py 가 os.environ 에서 읽으므로 export 만 하면 된다.
#   CFG=configs/pair1_baseline.yaml NOCAP=1 GAIN=2.6 bash rec_orion.sh
set +e
D=/home/ubuntu/simlingo/sotif_validation
cd $D
PY=/home/ubuntu/miniconda3/envs/orion/bin/python
EGG=/home/ubuntu/carla-src/PythonAPI/carla/dist/carla-0.9.15-py3.8-linux-x86_64.egg
CARLA_API=/home/ubuntu/carla-src/PythonAPI/carla
export PYTHONPATH="$CARLA_API:$EGG:/home/ubuntu:/home/ubuntu/simlingo/leaderboard:/home/ubuntu/simlingo/scenario_runner:/home/ubuntu/Orion"
export CARLA_PORT=2000
export SOTIF_ORION_NO_SPEED_CAP=${NOCAP:-1}
export SOTIF_ORION_SPEED_GAIN=${GAIN:-2.6}
CFG=${CFG:-configs/pair1_baseline.yaml}
TICKS=${TICKS:-250}
OUT_GIF=${OUT_GIF:-/home/ubuntu/Desktop/orion_pair1_baseline_g${SOTIF_ORION_SPEED_GAIN}.gif}
mkdir -p logs media/sotif

echo "=== 조건: NOCAP=$SOTIF_ORION_NO_SPEED_CAP GAIN=$SOTIF_ORION_SPEED_GAIN cfg=$CFG ==="
echo "=== CARLA 기동(헤드리스) $(date +%H:%M:%S) ==="
pkill -9 -f CarlaUE4 2>/dev/null; sleep 4
( cd ~/software/carla0915 && ./CarlaUE4.sh -carla-rpc-port=2000 -quality-level=Epic -RenderOffScreen > "$D/logs/carla_2000.log" 2>&1 & )
for i in $(seq 1 60); do $PY -c "import carla; carla.Client('localhost',2000).get_server_version()" 2>/dev/null && { echo "CARLA 준비됨"; break; }; sleep 2; done

echo "=== 녹화 시작 $(date +%H:%M:%S) ==="
s=$(date +%s)
$PY runner/record_sotif.py --config "$CFG" --rss --agent orion --ticks "$TICKS" 2>&1 | tee logs/rec_orion.log
echo "=== wall=$(( $(date +%s)-s ))s ==="
pkill -9 -f CarlaUE4 2>/dev/null

MP4=$(ls -t $D/media/sotif/*orion*.mp4 2>/dev/null | head -1)
if [ -z "$MP4" ]; then echo "[ERR] mp4 없음"; exit 1; fi
echo "=== GIF 변환: $MP4 ==="
pal=/tmp/orion_pal.png
ffmpeg -y -i "$MP4" -vf "fps=8,scale=480:-1:flags=lanczos,palettegen" "$pal" >/dev/null 2>&1
ffmpeg -y -i "$MP4" -i "$pal" -lavfi "fps=8,scale=480:-1:flags=lanczos[x];[x][1:v]paletteuse" "$OUT_GIF" >/dev/null 2>&1
ls -lh "$OUT_GIF"
echo "[done] $OUT_GIF"
