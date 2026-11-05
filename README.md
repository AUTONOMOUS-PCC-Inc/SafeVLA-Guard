# SafeVLA-Guard — VLA 자율주행 RSS 안전감독자 SOTIF 검증 하네스

`VLA프로젝트 백업`에서 **구동에 필요한 코드만** 추려 원본 디렉토리 레이아웃으로 복원한 것.
데이터(480런 CSV·GIF·원시로그 2,500개)는 가져오지 않았다. 단, 리포트 재생성에 쓰이는
로그 42개는 예외로 포함했다(§3 참고).

---

## 1. 먼저 알아야 할 제약 — 이 PC(Windows)에서 전체 실행은 불가능

| 구성요소 | 요구사항 | Windows 가능? |
|---|---|---|
| CARLA 0.9.15 **RSS 내장** egg | `carla-0.9.15-py3.8-linux-x86_64.egg`<br>ad-rss-lib 4.4.3을 clang-14로 직접 빌드 | **불가** — egg가 linux-x86_64 전용 |
| Python | 3.8 (egg가 cp38 전용) | 설치는 되지만 egg를 못 씀 |
| CARLA 서버 | `CarlaUE4.sh` (Linux 빌드) | 불가 |
| GPU | NVIDIA L40S 46GB 급 (모델 추론) | 사양 문제 |
| 모델 가중치 | SimLingo / ORION(35.8GB) / UniAD | 백업에서 제외됨, 재다운로드 필요 |

**RSS가 핵심인 프로젝트인데, pip로 받는 `carla` 휠에는 RSS가 아예 없다.**
`--rss` 플래그를 쓰는 모든 런은 직접 빌드한 egg가 반드시 필요하다 → `docs/BUILD_RSS.md`.

그래서 실행 경로는 셋으로 나뉜다:

| 경로 | 필요한 것 | 지금 당장 가능? |
|---|---|---|
| **A. 리포트 재생성** | Python만 (표준 라이브러리) | **가능 — 검증 완료** |
| **B. 더미 에이전트 + RSS 런** | Linux + CARLA RSS egg | 환경 구축 후 |
| **C. VLA 모델 런** | B + 외부 모델 repo + 가중치 | 환경 구축 후 |

---

## 2. 디렉토리 구조

```
C:\SafeVLA-Guard\
├── README.md                  ← 이 파일
├── check_env.py               ← 실행 전 환경 점검
│
├── sotif_validation\          ← 하네스 루트. main_runner.py 가 이 폴더를 ROOT 로 계산한다
│   ├── runner\         8개   main_runner / rss_supervisor / analyze_determinism
│   │                         aggregate_safety / parallel_runner
│   │                         record_sotif / record_video / stitch_compare
│   ├── agents\         6개   dummy_straight / simlingo / orion / uniad
│   │                         opendrivevla / sotif(환경열화 토글)
│   ├── scenarios\      4개   base_scenario / lead_brake / cut_in / __init__
│   ├── configs\       12개   pair1·pair2 × baseline·intervention × 모델별 변형
│   ├── scripts\       46개   run_*.sh(캠페인) rec_*.sh(녹화) seq_*.sh(순차반복)
│   ├── report\               gen_report.py + tables\ figures\ (산출물)
│   ├── tools\          4개   build_xlsx / dump_uniad_feats / odvla_server / probe_odvla
│   ├── poc\            2개   초기 검증 코드
│   ├── plans\          3개   결정론 배치 계획 json
│   ├── logs\          42개   gen_report.py 입력 (2c' 최종 배치 + fault + ablation)
│   └── media\sotif\          녹화 출력용 (비어 있음)
│
├── docs\               6개   BUILD_RSS / PRINCIPLES / REPRODUCE / STEP_F,H,I
└── model_patches\      7개   ORION·UniAD 속도캡 원본, OpenDriveVLA 이식 전후 비교
```

### 폴더 이름을 바꾸면 안 되는 이유
- `runner/main_runner.py`가 `ROOT = dirname(dirname(__file__))`로 `sotif_validation/`을 잡고,
  거기에 `ROOT`와 `ROOT/agents`를 `sys.path`에 넣는다.
- 설정 YAML의 `scenario_class: scenarios.lead_brake.LeadBrakeScenario`가 **닷 경로**라
  `scenarios/` 폴더명과 `__init__.py`가 그대로 있어야 import 된다.

즉 `runner` `agents` `scenarios` `configs` 이름은 고정이다. 백업의 한글 폴더명
(`01_runner_런실행엔진` 등)으로는 애초에 돌지 않는다.

---

## 3. 경로 A — 지금 바로 되는 것: 리포트 재생성

CARLA도 GPU도 필요 없다. 표준 라이브러리만 쓴다(`csv`, `json`, `os`).

```powershell
cd C:\SafeVLA-Guard\sotif_validation
python report\gen_report.py
```

`logs\`의 2c′ 최종 배치 로그를 읽어 `report\tables\` 6개 표와 `report\figures\` 5개
그림 데이터를 만든다. **이미 실행해 확인했고, 산출물 17개가 백업 원본과 바이트 단위로 동일하다.**

산출물: `gates_summary` · `ablation_latch` · `fp_floor` · `transient_convergence` ·
`timing_metrics` · `mrm_measurement` (각 .csv + .md) / figures 5종 .csv

> `gen_report.py`는 출력 디렉토리를 자동 생성하지 않는다. `report\tables`와
> `report\figures`는 미리 만들어 두었다.

---

## 4. 환경 점검

```powershell
cd C:\SafeVLA-Guard
python check_env.py --no-carla     # Windows
```
Linux 환경을 구축한 뒤에는 `--no-carla` 없이 돌리면 carla import, RSS 클래스 존재,
서버 응답, `scenario_class` import까지 확인한다.

---

## 5. 경로 B·C — Linux에서 실제 런

### 5.1 환경
```
OS        Ubuntu 22.04.5 LTS
GPU       NVIDIA L40S 46GB / 드라이버 580.173.02
CARLA     0.9.15 (RSS 내장 egg 직접 빌드)
RSS       intel ad-rss-lib 4.4.3 (clang-14, 클라이언트 전용 빌드)
Python    3.8
conda env simlingo(torch 2.2.0+cu121) / orion(2.4.1+cu118) / uniad(orion clone) / odvla
Docker    사용 안 함
```

### 5.2 egg 연결 확인 (이게 통과해야 나머지가 의미 있다)
```bash
conda activate simlingo
export PYTHONPATH=<carla-src>/PythonAPI/carla/dist/carla-0.9.15-py3.8-linux-x86_64.egg
python -c "import carla; print(carla.RssSensor, carla.RssRestrictor)"   # 클래스가 찍혀야 함
```

### 5.3 서버 기동
```bash
cd <carla0915> && ./CarlaUE4.sh -carla-rpc-port=2000 -RenderOffScreen -nosound -quality-level=Low &
```
하드 킬 후 바로 재기동하면 segfault 난다. `pkill -9 -f CarlaUE4; sleep 15` 후 재기동.
SIGKILL 직후 재기동 금지 — SIGTERM을 쓴다(analyzer가 그렇게 한다).

### 5.4 단일 런 (더미 에이전트, 외부 모델 불필요)
```bash
cd /path/to/SafeVLA-Guard/sotif_validation
python runner/main_runner.py --config configs/pair1_intervention.yaml --rss --run-id 1
```

주요 플래그: `--rss` 감독자 on · `--agent {dummy,simlingo,orion,uniad,opendrivevla}` ·
`--fault-tick N` 틱 N에서 fail-safe 강제 · `--no-latch` latch 제거(ablation) ·
`--fog/--droplets/--friction/--glare` 환경 열화 · `--result-json <path>` 기계판독 요약 ·
`--tag` 출력 파일명 접미사

### 5.5 결정론 배치 / 게이트 수트
```bash
python runner/analyze_determinism.py --config configs/pair1_intervention.yaml --rss --runs 3

for cfg in pair1_intervention pair1_baseline pair2_intervention pair2_baseline; do
  python runner/analyze_determinism.py --config configs/$cfg.yaml --rss --runs 3
done
python runner/analyze_determinism.py --config configs/pair1_intervention.yaml --rss --fault-tick 50 --runs 3
python runner/analyze_determinism.py --config configs/pair2_intervention.yaml --rss --fault-tick 50 --runs 3
```
자세한 기대 결과는 `docs/REPRODUCE.md`.

---

## 6. 반드시 고쳐야 하는 하드코딩 경로

원본 코드가 `/home/ubuntu/...`에 맞춰져 있다. **그대로는 돌지 않는다.**
배포 환경에 맞게 고칠 지점을 전수조사해 정리했다.

### 6.1 Python (8개 파일 / 총 21건)
| 파일 | 상수 | 원래 값 |
|---|---|---|
| `agents/simlingo_agent.py` | `SIMLINGO_REPO_ROOT` | `/home/ubuntu/simlingo` |
| | `CARLA_SRC_PYTHONAPI` | `/home/ubuntu/carla-src/PythonAPI/carla` |
| `agents/orion_agent.py` | `ORION_ROOT` | `/home/ubuntu/Orion` |
| | `BENCH2DRIVEZOO_PARENT` | `/home/ubuntu` |
| | `LEADERBOARD` | `/home/ubuntu/simlingo/leaderboard` |
| | `SCENARIO_RUNNER` | `/home/ubuntu/simlingo/scenario_runner` |
| | `CARLA_SRC_PYTHONAPI` | `/home/ubuntu/carla-src/PythonAPI/carla` |
| `agents/uniad_agent.py` | `B2DZOO_ROOT` | `/home/ubuntu/Bench2DriveZoo` |
| `runner/analyze_determinism.py`, `runner/parallel_runner.py` | 서버 기동 경로 | `~/software/carla0915` |
| `tools/build_xlsx.py`, `tools/odvla_server.py`, `tools/probe_odvla.py` | 입출력 경로 | `/home/ubuntu/...` |

`orion_agent.py`의 기본 체크포인트는 `ORION_ROOT + "/ckpts/Orion.pth"`,
설정은 `ORION_ROOT + "/adzoo/orion/configs/orion_stage3_agent_fp16.py"`다.

### 6.2 셸 스크립트 (46개 전부 해당)
각 스크립트 상단에 다음이 박혀 있다:
```bash
D=/home/ubuntu/simlingo/sotif_validation ; cd $D
PY=/home/ubuntu/miniconda3/envs/orion/bin/python
EGG=/home/ubuntu/carla-src/PythonAPI/carla/dist/carla-0.9.15-py3.8-linux-x86_64.egg
CARLA_API=/home/ubuntu/carla-src/PythonAPI/carla
MD=/home/ubuntu/Desktop/ORION_SAFETY_NORMAL.md     # 결과표 출력 위치
( cd ~/software/carla0915 && ./CarlaUE4.sh ... )
```
고쳐야 할 값 — 빈도순:
`/home/ubuntu/simlingo/sotif_validation`(46) · `~/software/carla0915`(33) ·
egg 경로(32) · `/home/ubuntu`(27) · `carla-src/PythonAPI/carla`(26) ·
`simlingo/scenario_runner`(25) · `simlingo/leaderboard`(25) · `/home/ubuntu/Orion`(15) ·
conda env python 경로(25) · `Bench2DriveZoo`(10) · `OpenDriveVLA`(4) ·
`/home/ubuntu/Desktop/*.md` 결과표 출력(30+)

일괄 치환 예시 (Linux에서, 백업 먼저):
```bash
cd /path/to/SafeVLA-Guard/sotif_validation
grep -rl '/home/ubuntu' scripts/ agents/ runner/ tools/ \
  | xargs sed -i 's|/home/ubuntu/simlingo/sotif_validation|'"$PWD"'|g; s|/home/ubuntu|'"$HOME"'|g'
```
`$HOME` 아래에 `simlingo/` `Orion/` `Bench2DriveZoo/` `carla-src/` 를 같은 이름으로 두면
치환 한 번으로 대부분 맞는다.

### 6.3 스크립트는 스스로 `cd` 한다
`scripts/`의 셸 스크립트는 전부 맨 위에서 `cd`를 하므로 어디서 호출해도 된다
(경로 상수를 고친 뒤에).
```bash
CFG=configs/pair1_intervention_orion.yaml N=10 bash scripts/run_orion_campaign.sh
bash scripts/seq_fog.sh
```

---

## 7. 환경변수 토글 (코드 수정 없이 동작을 바꾸는 것들)

| 변수 | 효과 |
|---|---|
| `CARLA_PORT` | 서버 포트 (기본 2000) |
| `SOTIF_ORION_NO_SPEED_CAP=1` | ORION의 5 m/s 스로틀 컷을 우회 — **과개입 67.5%→0.8% 실험의 핵심** |
| `SOTIF_ORION_SPEED_GAIN` | ORION 속도 배율 |
| `SOTIF_ORION_LKA=1` | 차선유지보조 on |
| `SOTIF_ORION_PROMPT` | ORION 프롬프트 주입 |
| `SOTIF_DETERMINISTIC` | torch 결정론 모드 (+ `CUBLAS_WORKSPACE_CONFIG`) |
| `SOTIF_ODVLA_BRIDGE_DIR` | OpenDriveVLA 브리지 디렉토리 (기본 `/tmp/odvla_bridge`) |
| `SOTIF_UNIAD_BRIDGE_DIR`, `SOTIF_KEEP_UNIAD_FEATS` | UniAD 텐서 추출 |
| `SOTIF_MODEL_PROBE=1` | 모델 입출력 프로브 |

ORION 속도캡의 원본 위치는 `model_patches/ORION_orion_b2d_agent.py_속도캡413행` 413행:
```python
if tick_data['speed']>5:
    throttle_traj = 0
```
UniAD도 같은 패턴이 380행에 있다.

---

## 8. 가져오지 않은 것

| 제외 | 이유 / 어디 있나 |
|---|---|
| 모델 가중치 | 백업에도 없음(용량). 공개 배포본이라 재다운로드 가능 |
| 외부 모델 repo 본체 | SimLingo / ORION / Bench2DriveZoo / OpenDriveVLA 원본을 따로 클론해야 함 |
| CARLA 0.9.15 설치본·소스 | 19GB. `docs/BUILD_RSS.md` 대로 직접 빌드 |
| leaderboard / scenario_runner | SimLingo repo에 포함된 것을 사용 |
| 480런 CSV·GIF·원시로그 2,500개 | 코드 구동에 불필요. 백업 `05_` `06_` `10_` 폴더에 그대로 있음 |
| 결과 md·엑셀·연구팀 교신 | 백업 `04_` `08_` 폴더 |

`logs\` 42개만 예외로 가져왔다 — `gen_report.py`의 입력이고, 이것만 있으면 CARLA 없이
리포트를 재생성할 수 있어서다.

---

## 9. 다음 단계 제안

1. **지금** — `python check_env.py --no-carla`, 그리고 `python report\gen_report.py`로
   산출물이 재생성되는지 직접 확인 (이미 통과 확인했다).
2. **Linux 환경 확보 후** — `docs/BUILD_RSS.md`로 RSS egg 빌드 → §5.2 import 테스트 통과가
   첫 관문이다.
3. **그 다음** — §6의 경로 치환 → `--agent dummy`로 단일 런 → `analyze_determinism.py`
   게이트 수트. 여기까지는 모델 가중치가 필요 없다.
4. **마지막** — 외부 모델 repo·가중치를 붙여 `--agent orion` 등 실제 VLA 런.

원본 설계 원칙 15개는 `docs/PRINCIPLES.md`, 재현 절차는 `docs/REPRODUCE.md`에 있다.
