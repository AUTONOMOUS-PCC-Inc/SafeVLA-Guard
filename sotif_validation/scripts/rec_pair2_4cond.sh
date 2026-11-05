#!/bin/bash
# pair2_baseline 4조건(기본/안개/물방울/역광) 헤드리스 녹화 → GIF → 바탕화면
set +e
D=/home/ubuntu/simlingo/sotif_validation
cd $D
export PYTHONPATH=/home/ubuntu/carla-src/PythonAPI/carla/dist/carla-0.9.15-py3.8-linux-x86_64.egg
export CARLA_PORT=2000
PY=/home/ubuntu/miniconda3/envs/simlingo/bin/python
OUTDIR=/home/ubuntu/Desktop/sotif_gifs
PROG=$D/logs/rec_pair2_progress.log
mkdir -p $OUTDIR
: > $PROG

start_carla () {
  pkill -9 -f CarlaUE4 2>/dev/null; sleep 4
  ( cd ~/software/carla0915 && ./CarlaUE4.sh -carla-rpc-port=2000 -quality-level=Epic -RenderOffScreen > "$D/logs/carla_2000.log" 2>&1 & )
  for i in $(seq 1 60); do $PY -c "import carla; carla.Client('localhost',2000).get_server_version()" 2>/dev/null && return 0; sleep 2; done
  return 1
}

mp4_to_gif () {  # $1 mp4  $2 gif
  local pal=/tmp/pal.png
  ffmpeg -y -i "$1" -vf "fps=12,scale=720:-1:flags=lanczos,palettegen" "$pal" >/dev/null 2>&1
  ffmpeg -y -i "$1" -i "$pal" -lavfi "fps=12,scale=720:-1:flags=lanczos[x];[x][1:v]paletteuse" "$2" >/dev/null 2>&1
}

# 조건: 라벨 | record_sotif 플래그 | mp4파일명조각 | GIF이름
record_one () {  # $1 desc  $2 flags  $3 mp4label  $4 gifname
  echo ">>> 녹화시작: $1" | tee -a $PROG
  start_carla || { echo "[$1] CARLA 실패" | tee -a $PROG; return; }
  local s=$(date +%s)
  $PY runner/record_sotif.py --config configs/pair2_baseline.yaml --rss $2 --ticks 240 > "$D/logs/rec_$4.out" 2>&1
  local mp4="$D/media/sotif/pair2_cut_in_baseline.$3.rss.mp4"
  if [ -f "$mp4" ]; then
    mp4_to_gif "$mp4" "$OUTDIR/$4.gif"
    local col=$(grep -oE "collision=(True|False)" "$D/logs/rec_$4.out" | tail -1)
    echo "[$1] 완료 $(( $(date +%s)-s ))s, $col, GIF=$OUTDIR/$4.gif ($(du -h "$OUTDIR/$4.gif" 2>/dev/null|cut -f1))" | tee -a $PROG
  else
    echo "[$1] mp4 미생성: $mp4" | tee -a $PROG
    tail -3 "$D/logs/rec_$4.out" | tee -a $PROG
  fi
}

record_one "기본(맑음)"  ""                "dry"      "pair2_baseline_1_기본"
record_one "안개"        "--fog 70"        "fog70"    "pair2_baseline_2_안개"
record_one "물방울"      "--droplets"      "droplets" "pair2_baseline_3_물방울"
record_one "역광"        "--glare 60:150"  "glare"    "pair2_baseline_4_역광"

pkill -9 -f CarlaUE4 2>/dev/null
echo "[done] pair2_baseline 4조건 GIF 완료" | tee -a $PROG
ls -la $OUTDIR/pair2_baseline_*.gif | tee -a $PROG
