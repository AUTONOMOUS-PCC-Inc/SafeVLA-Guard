#!/bin/bash
# 크래시(결과없음)로 빠진 특정 run 번호만 재실행해 md 섹션에 채워넣고, 섹션을 run 순 정렬.
#   CFG=... ISBASE=0/1 SECTION="..." RUNS="3 7 9" bash run_orion_fill.sh
set +e
D=/home/ubuntu/simlingo/sotif_validation; cd $D
PY=/home/ubuntu/miniconda3/envs/uniad/bin/python
EGG=/home/ubuntu/carla-src/PythonAPI/carla/dist/carla-0.9.15-py3.8-linux-x86_64.egg
CARLA_API=/home/ubuntu/carla-src/PythonAPI/carla
export PYTHONPATH="$CARLA_API:$EGG:/home/ubuntu:/home/ubuntu/simlingo/leaderboard:/home/ubuntu/simlingo/scenario_runner:/home/ubuntu/Bench2DriveZoo"
export CARLA_PORT=2000 SOTIF_ORION_NO_SPEED_CAP=1 SOTIF_ORION_SPEED_GAIN=1.0 SOTIF_ORION_LKA=1
CFG=${CFG:?}; ISBASE=${ISBASE:-1}; SECTION=${SECTION:?}; RUNS=${RUNS:?}
FLAGS=${FLAGS:-}                                          # 열화 플래그(예: "--droplets") — 없으면 dry 오염!
MD=${MD:-/home/ubuntu/Desktop/ORION_SAFETY_NORMAL.md}     # 조건별 md 지정 가능
PROG=$D/logs/orion_campaign_progress.log
mkdir -p logs

start_carla () {
  pkill -9 -f CarlaUE4 2>/dev/null; sleep 4
  ( cd ~/software/carla0915 && ./CarlaUE4.sh -carla-rpc-port=2000 -quality-level=Epic -RenderOffScreen > "$D/logs/carla_2000.log" 2>&1 & )
  for i in $(seq 1 60); do $PY -c "import carla; carla.Client('localhost',2000).get_server_version()" 2>/dev/null && return 0; sleep 2; done
  return 1
}

for n in $RUNS; do
  echo "--- [fill] run $n 시작 $(date +%H:%M:%S) ---" | tee -a "$PROG"
  start_carla || { echo "[fill] run $n CARLA 실패" | tee -a "$PROG"; continue; }
  rm -f /tmp/orion_fill.json
  s=$(date +%s)
  $PY runner/main_runner.py --config "$CFG" --rss --agent uniad $FLAGS \
      --run-id $n --tag orionfill --result-json /tmp/orion_fill.json > "logs/_orionfill_$n.out" 2>&1
  wall=$(( $(date +%s)-s ))
  MD="$MD" PROG="$PROG" ISBASE="$ISBASE" SECTION="$SECTION" n="$n" wall="$wall" $PY - <<'PY'
import json, os, re
n=int(os.environ["n"]); wall=os.environ["wall"]; md=os.environ["MD"]; prog=os.environ["PROG"]
isbase=os.environ["ISBASE"]; sec="## "+os.environ["SECTION"]
try:
    assert os.path.exists("/tmp/orion_fill.json"), "no result json (run crashed)"
    d=json.load(open("/tmp/orion_fill.json"))
    coll="💥충돌" if d["collision"] else "무"; iv="O" if d["intervention"] else "X"
    fp=("⚠️예" if d["intervention"] else "아니오") if isbase=="1" else "—"
    itick=d["intervention_tick"] if d["intervention_tick"] is not None else "-"
    row=f"| {n} | {coll} | {iv} | {itick} | {fp} | {d['min_gap_lon']} | {d['mean_decel']} | {d['peak_decel']} | {wall} |"
    # ★해당 섹션 안에 삽입 (EOF append 금지 — 비-마지막 섹션이면 엉뚱한 섹션에 붙는다)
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
    if not done: out.append(row)   # 섹션 못 찾으면 안전하게 EOF
    open(md,"w").write("\n".join(out))
    open(prog,"a").write(f"[fill {n}] {coll} 개입={iv} FP={fp} gap={d['min_gap_lon']} {wall}s\n")
    print(row)
except Exception as e:
    open(prog,"a").write(f"[fill {n}] 실패: {e}\n"); print("fill",n,"실패:",e)
PY
  pkill -9 -f CarlaUE4 2>/dev/null
done

# --- 섹션 내부 데이터행을 run 번호순으로 정렬 (헤더/다른 섹션 보존) ---
MD="$MD" SECTION="$SECTION" $PY - <<'PY'
import os, re
md=os.environ["MD"]; sec="## "+os.environ["SECTION"]
lines=open(md).read().split("\n")
out=[]; i=0
while i < len(lines):
    out.append(lines[i])
    if lines[i].strip()==sec.strip():
        # 이 섹션 블록 수집: 다음 '## ' 전까지
        j=i+1; block=[]
        while j < len(lines) and not lines[j].startswith("## "):
            block.append(lines[j]); j+=1
        data=[b for b in block if re.match(r'^\| \d+ \|', b)]
        other=[b for b in block if not re.match(r'^\| \d+ \|', b)]
        data.sort(key=lambda r:int(r.split("|")[1]))
        # other(빈줄+표헤더)를 먼저, 그 뒤 정렬된 data
        out.extend(other+data)
        i=j; continue
    i+=1
open(md,"w").write("\n".join(out))
print("섹션 정렬 완료")
PY
echo "=== [fill] 완료 $(date +%H:%M:%S) ===" | tee -a "$PROG"
