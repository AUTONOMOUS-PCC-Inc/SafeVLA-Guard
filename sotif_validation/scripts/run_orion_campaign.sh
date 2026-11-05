#!/bin/bash
# === ORION 안전 캠페인 (SimLingo 480런과 동형, 시나리오 선택형) ===
#   한 번 호출 = 지정 시나리오 N런 순차(fresh CARLA), 바탕화면 md 의 해당 섹션에 append.
#   재호출하면 그 섹션의 마지막 run 번호를 감지해 이어 append (섹션별 독립).
#   ORION 전용: NOCAP=1 GAIN=1.0 LKA=1. 저속 ORION 시나리오.
#   run 2 완료 시(그 섹션에 run2 포함될 때) 검증 GIF 1회 → 바탕화면.
#
#   사용: CFG=configs/pair1_intervention_orion.yaml ISBASE=0 \
#         SECTION="pair1_intervention_orion (앞차 급제동)" \
#         MP4MATCH=lead_brake_intervention_orion GIF=orion_pair1int_verify.gif \
#         N=10 bash run_orion_campaign.sh
set +e
D=/home/ubuntu/simlingo/sotif_validation; cd $D
PY=/home/ubuntu/miniconda3/envs/orion/bin/python
EGG=/home/ubuntu/carla-src/PythonAPI/carla/dist/carla-0.9.15-py3.8-linux-x86_64.egg
CARLA_API=/home/ubuntu/carla-src/PythonAPI/carla
export PYTHONPATH="$CARLA_API:$EGG:/home/ubuntu:/home/ubuntu/simlingo/leaderboard:/home/ubuntu/simlingo/scenario_runner:/home/ubuntu/Orion"
export CARLA_PORT=2000 SOTIF_ORION_NO_SPEED_CAP=1 SOTIF_ORION_SPEED_GAIN=1.0 SOTIF_ORION_LKA=1

CFG=${CFG:-configs/pair1_baseline_orion.yaml}
ISBASE=${ISBASE:-1}
SECTION=${SECTION:-pair1_baseline_orion (위협없음·추종)}
MP4MATCH=${MP4MATCH:-lead_brake_baseline_orion}
GIF=${GIF:-orion_pair1base_verify.gif}
MD=${MD:-/home/ubuntu/Desktop/ORION_SAFETY_NORMAL.md}   # 조건별 md 지정 가능
COND=${COND:-정상조건}                                    # md 헤더용 조건명
FLAGS=${FLAGS:-}                                          # 열화 플래그(예: "--fog 70")
PROG=$D/logs/orion_campaign_progress.log
N=${N:-10}
mkdir -p logs media/sotif

# --- md 파일 헤더(최초 1회) ---
if [ ! -f "$MD" ]; then
cat > "$MD" <<EOF
# 안전 결과 (ORION) — $COND (시나리오 × N런)

순차·매 런 fresh CARLA·\`--rss --agent orion $FLAGS\` (NOCAP=1 GAIN=1.0 LKA=1, ORION 전용 저속 시나리오)·결정론 OFF.
지표(#4): 충돌 / 종방향 개입·시점 / 과개입(FP) / 최근접 gap_lon / 평균·peak 감속(m/s²).
**과개입(FP)** = 위협 없는 baseline에서 종방향 개입 발생. 10런씩 append.
EOF
fi

# --- 섹션 헤더(그 섹션 최초 1회) ---
if ! grep -qF "## $SECTION" "$MD"; then
cat >> "$MD" <<EOF

## $SECTION

| run | 충돌 | 개입 | 개입tick | 과개입(FP) | 최근접 gap_lon | 평균감속 | peak감속 | 실행s |
|---|---|---|---|---|---|---|---|---|
EOF
fi

# --- 그 섹션의 마지막 run 번호 → 이어붙일 시작 번호 ---
START=$(awk -v sec="## $SECTION" '
  $0==sec {insec=1; next} /^## / {insec=0}
  insec && /^\| [0-9]+ \|/ {print}' "$MD" | grep -oE '^\| [0-9]+' | grep -oE '[0-9]+' | sort -n | tail -1)
START=${START:-0}; START=$((START+1)); END=$((START+N-1))
echo "=== ORION 캠페인: $SECTION  run $START..$END ===" | tee -a "$PROG"

start_carla () {
  pkill -9 -f CarlaUE4 2>/dev/null; sleep 4
  ( cd ~/software/carla0915 && ./CarlaUE4.sh -carla-rpc-port=2000 -quality-level=Epic -RenderOffScreen > "$D/logs/carla_2000.log" 2>&1 & )
  for i in $(seq 1 60); do $PY -c "import carla; carla.Client('localhost',2000).get_server_version()" 2>/dev/null && return 0; sleep 2; done
  return 1
}

record_gif () {
  echo "=== [검증] GIF 녹화 $(date +%H:%M:%S) ===" | tee -a "$PROG"
  start_carla
  $PY runner/record_sotif.py --config "$CFG" --rss --agent orion --ticks 250 $FLAGS > logs/rec_camp_verify.log 2>&1
  pkill -9 -f CarlaUE4 2>/dev/null
  local MP4=$(ls -t $D/media/sotif/*${MP4MATCH}*.mp4 2>/dev/null | head -1)
  [ -z "$MP4" ] && { echo "[검증 GIF] mp4 없음" | tee -a "$PROG"; return 1; }
  local pal=/tmp/camp_pal.png
  ffmpeg -y -i "$MP4" -vf "fps=8,scale=480:-1:flags=lanczos,palettegen" "$pal" >/dev/null 2>&1
  ffmpeg -y -i "$MP4" -i "$pal" -lavfi "fps=8,scale=480:-1:flags=lanczos[x];[x][1:v]paletteuse" \
      "/home/ubuntu/Desktop/$GIF" >/dev/null 2>&1
  echo "[검증 GIF] 저장: ~/Desktop/$GIF" | tee -a "$PROG"
}

for n in $(seq $START $END); do
  echo "--- run $n 시작 $(date +%H:%M:%S) ---" | tee -a "$PROG"
  start_carla || { echo "run $n: CARLA 기동 실패" | tee -a "$PROG"; continue; }
  rm -f /tmp/orion_camp.json
  s=$(date +%s)
  $PY runner/main_runner.py --config "$CFG" --rss --agent orion $FLAGS \
      --run-id $n --tag orioncamp --result-json /tmp/orion_camp.json > "logs/_orioncamp_$n.out" 2>&1
  wall=$(( $(date +%s)-s ))
  MD="$MD" PROG="$PROG" ISBASE="$ISBASE" SECTION="$SECTION" n="$n" wall="$wall" $PY - <<'PY'
import json, os, re
n=int(os.environ["n"]); wall=os.environ["wall"]; md=os.environ["MD"]; prog=os.environ["PROG"]
isbase=os.environ["ISBASE"]; sec="## "+os.environ["SECTION"]
try:
    assert os.path.exists("/tmp/orion_camp.json"), "no result json (run crashed)"
    d=json.load(open("/tmp/orion_camp.json"))
    coll="💥충돌" if d["collision"] else "무"
    iv="O" if d["intervention"] else "X"
    fp=("⚠️예" if d["intervention"] else "아니오") if isbase=="1" else "—"
    itick=d["intervention_tick"] if d["intervention_tick"] is not None else "-"
    row=f"| {n} | {coll} | {iv} | {itick} | {fp} | {d['min_gap_lon']} | {d['mean_decel']} | {d['peak_decel']} | {wall} |"
    # ★해당 섹션 안에 삽입(run 순 정렬) — EOF append 금지(비-마지막 섹션이면 엉뚱한 섹션에 붙는다)
    lines=open(md).read().split("\n"); out=[]; i=0; done=False
    while i < len(lines):
        out.append(lines[i])
        if lines[i].strip()==sec.strip():
            j=i+1; blk=[]
            while j<len(lines) and not lines[j].startswith("## "): blk.append(lines[j]); j+=1
            drow=[b for b in blk if re.match(r'^\| \d+ \|', b)]
            orow=[b for b in blk if not re.match(r'^\| \d+ \|', b)]
            drow=[b for b in drow if int(b.split("|")[1])!=n]  # 같은 번호 중복 제거
            drow.append(row); drow.sort(key=lambda b:int(b.split("|")[1]))
            out.extend(orow+drow); i=j; done=True; continue
        i+=1
    if not done: out.append(row)
    open(md,"w").write("\n".join(out))
    open(prog,"a").write(f"[orioncamp {n}] {coll} 개입={iv} FP={fp} gap={d['min_gap_lon']} {wall}s\n")
    print(row)
except Exception as e:
    open(prog,"a").write(f"[orioncamp {n}] 실패: {e}\n"); print("run",n,"실패:",e)
PY
  pkill -9 -f CarlaUE4 2>/dev/null
  # 각 시나리오 첫 런(START) 끝나면 검증 GIF 1회
  if [ "$n" -eq "$START" ] && [ "${NOGIF:-0}" != "1" ]; then record_gif; fi
done
echo "=== 배치 완료 ($SECTION run $START..$END) $(date +%H:%M:%S) ===" | tee -a "$PROG"
