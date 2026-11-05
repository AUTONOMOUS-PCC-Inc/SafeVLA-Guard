#!/bin/bash
# OpenDriveVLA closed-loop 주행을 영상으로 녹화 → GIF.
#
# GUI 라이브 창은 이 장비에서 불가(:0 이 llvmpipe 소프트웨어 렌더러, Vulkan WSI 없음 —
# 4회 시도 모두 크래시). 대신 헤드리스로 돌리며 chase 카메라를 프레임 단위로 받아
# mp4 로 굽고 GIF 로 변환한다. SimLingo/ORION GIF 8개를 만든 것과 동일한 방식.
#
# 2-프로세스 구조는 run_odvla_smoke.sh 와 같다:
#   [B] odvla_server.py (odvla env) — 모델 상주
#   [A] record_sotif.py (uniad env) — CARLA + UniAD + 녹화
set +e
D=/home/ubuntu/simlingo/sotif_validation
cd $D
BRIDGE=${BRIDGE:-/tmp/odvla_bridge}
CFG=${CFG:-configs/pair1_baseline_lowspeed.yaml}
TICKS=${TICKS:-250}
OUT_GIF=${OUT_GIF:-/home/ubuntu/Desktop/opendrivevla_closedloop.gif}

rm -rf "$BRIDGE"; mkdir -p "$BRIDGE"
mkdir -p logs media/sotif

echo "=== [B] OpenDriveVLA 서버 기동 $(date +%H:%M:%S) ==="
PYTHONPATH=/home/ubuntu/OpenDriveVLA \
/home/ubuntu/miniconda3/envs/odvla/bin/python $D/odvla_server.py \
    --bridge-dir "$BRIDGE" > $D/logs/odvla_rec_server.log 2>&1 &
SERVER_PID=$!
echo "  서버 PID=$SERVER_PID (모델 로드 대기)"

echo "=== [A] CARLA 기동(헤드리스) ==="
pkill -9 -f CarlaUE4 2>/dev/null; sleep 4
PY=/home/ubuntu/miniconda3/envs/uniad/bin/python
EGG=/home/ubuntu/carla-src/PythonAPI/carla/dist/carla-0.9.15-py3.8-linux-x86_64.egg
CARLA_API=/home/ubuntu/carla-src/PythonAPI/carla
export PYTHONPATH="$CARLA_API:$EGG:/home/ubuntu:/home/ubuntu/simlingo/leaderboard:/home/ubuntu/simlingo/scenario_runner:/home/ubuntu/Bench2DriveZoo"
export CARLA_PORT=2000
export SOTIF_ODVLA_BRIDGE_DIR="$BRIDGE"
export SOTIF_KEEP_UNIAD_FEATS=1
export SOTIF_ODVLA_SCALE=${SOTIF_ODVLA_SCALE:-1.0}
( cd ~/software/carla0915 && ./CarlaUE4.sh -carla-rpc-port=2000 -quality-level=Epic -RenderOffScreen > "$D/logs/carla_2000.log" 2>&1 & )
for i in $(seq 1 60); do $PY -c "import carla; carla.Client('localhost',2000).get_server_version()" 2>/dev/null && { echo "  CARLA 준비됨"; break; }; sleep 2; done

echo "=== [A] 녹화 시작 $(date +%H:%M:%S) ==="
s=$(date +%s)
$PY runner/record_sotif.py --config "$CFG" --rss --agent opendrivevla --ticks "$TICKS" \
    2>&1 | tee $D/logs/odvla_record.log
echo "=== wall=$(( $(date +%s)-s ))s $(date +%H:%M:%S) ==="

touch "$BRIDGE/STOP"; sleep 2; kill $SERVER_PID 2>/dev/null
pkill -9 -f CarlaUE4 2>/dev/null

MP4=$(ls -t $D/media/sotif/*opendrivevla*.mp4 2>/dev/null | head -1)
if [ -z "$MP4" ]; then echo "[ERR] mp4 없음 — logs/odvla_record.log 확인"; exit 1; fi
echo "=== GIF 변환: $MP4 ==="
pal=/tmp/odvla_pal.png
ffmpeg -y -i "$MP4" -vf "fps=8,scale=480:-1:flags=lanczos,palettegen" "$pal" >/dev/null 2>&1
ffmpeg -y -i "$MP4" -i "$pal" -lavfi "fps=8,scale=480:-1:flags=lanczos[x];[x][1:v]paletteuse" "$OUT_GIF" >/dev/null 2>&1
ls -lh "$OUT_GIF"
echo "[done] $OUT_GIF"
