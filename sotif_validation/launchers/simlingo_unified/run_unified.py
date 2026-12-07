"""
런처: simlingo_unified_agent 를 먼저 import(몽키패치) 한 뒤 main_runner/record_sotif 실행.
  사용: python run_unified.py run    -- --config ... --rss --agent simlingo ...   (데이터 런)
        python run_unified.py record -- --config ... --rss --agent simlingo ...   (GIF 녹화)
기존 코드 무수정. --agent simlingo 로 호출하면 패치된 통일 에이전트가 쓰인다.
"""
import sys
import os

D = "/home/ubuntu/simlingo/sotif_validation"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # 이 폴더(통일 에이전트)
sys.path.insert(0, D)                       # scenarios/ 등
sys.path.insert(0, os.path.join(D, "agents"))
sys.path.insert(0, os.path.join(D, "runner"))
os.chdir(D)                                 # 원래 SimLingo 실행과 동일하게 cwd=$D

import simlingo_unified_agent   # noqa: F401  ← import 시 몽키패치 적용

mode = sys.argv[1]
# '--' 이후를 실제 러너 argv 로 전달
if "--" in sys.argv:
    passthru = sys.argv[sys.argv.index("--") + 1:]
else:
    passthru = sys.argv[2:]

if mode == "record":
    import record_sotif as R
    sys.argv = ["record_sotif.py"] + passthru
    R.main()
else:
    import main_runner as M
    sys.argv = ["main_runner.py"] + passthru
    M.main()
