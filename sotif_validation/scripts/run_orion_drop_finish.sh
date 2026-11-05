#!/bin/bash
# 💧 물방울 마무리: pair2_int 초과분(11,12) 삭제 + 빠진런(pair1_int 6, pair2_int 5) 크래시나면 재시도.
set +e
D=/home/ubuntu/simlingo/sotif_validation; cd $D
MD=/home/ubuntu/Desktop/ORION_SAFETY_DROPLETS.md
export FLAGS="--droplets"

# (0) pair2_intervention 초과분(run>10) 삭제
MD="$MD" python3 - <<'PY'
import os,re
md=os.environ["MD"]; sec="## pair2_intervention_orion (cut-in)"
lines=open(md).read().split("\n"); out=[]; i=0
while i<len(lines):
    out.append(lines[i])
    if lines[i].strip()==sec:
        j=i+1; block=[]
        while j<len(lines) and not lines[j].startswith("## "): block.append(lines[j]); j+=1
        keep=[]
        for b in block:
            m=re.match(r'^\| (\d+) \|', b)
            if m and int(m.group(1))>10: continue   # 초과분 버림
            keep.append(b)
        out.extend(keep); i=j; continue
    i+=1
open(md,"w").write("\n".join(out)); print("초과분(>10) 정리 완료")
PY

missing () {  # $1 SECTION → 빠진 번호(공백구분) 출력
  awk -v sec="## $1" '$0==sec{p=1;next} /^## /{p=0} p && /^\| [0-9]+ \|/{print}' "$MD" \
    | grep -oE '^\| [0-9]+' | grep -oE '[0-9]+' | sort -n > /tmp/_have.txt
  for i in $(seq 1 10); do grep -qx "$i" /tmp/_have.txt || echo -n "$i "; done
}

for attempt in 1 2 3 4 5; do
  m1=$(missing "pair1_intervention_orion (앞차 급제동)")
  m2=$(missing "pair2_intervention_orion (cut-in)")
  echo "=== 시도 $attempt: pair1_int 빠진[$m1] pair2_int 빠진[$m2] $(date +%H:%M:%S) ==="
  [ -z "$m1$m2" ] && { echo "모두 채워짐"; break; }
  [ -n "$m1" ] && CFG=configs/pair1_intervention_orion.yaml ISBASE=0 \
      SECTION="pair1_intervention_orion (앞차 급제동)" RUNS="$m1" \
      FLAGS="$FLAGS" MD="$MD" bash run_orion_fill.sh
  [ -n "$m2" ] && CFG=configs/pair2_intervention_orion.yaml ISBASE=0 \
      SECTION="pair2_intervention_orion (cut-in)" RUNS="$m2" \
      FLAGS="$FLAGS" MD="$MD" bash run_orion_fill.sh
done
echo "=== 💧 물방울 마무리 종료 $(date +%H:%M:%S) ===" | tee -a "$D/logs/orion_campaign_progress.log"
