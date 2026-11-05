<div align="center">

<img src="docs/assets/banner.svg" alt="SafeVLA-Guard — VLA 운전 모델이 내는 제어값을 독립 RSS 감독자가 매 틱 판정하는 CARLA 검증 하네스" width="100%">

### VLA가 운전하고, RSS가 판정한다. 이 저장소가 그 판정대다.

카메라만 보고 운전하는 대형 모델(**VLA**)에, 모델과 상관없는 **표준 안전감독자(RSS)** 를 붙여<br>
안개·렌즈 물방울·역광 속에서 정말 더 안전해지는지, 헛브레이크는 얼마나 밟는지를 재는 코드입니다.

![CARLA](https://img.shields.io/badge/CARLA-0.9.15-1E6FD9?style=for-the-badge)
![RSS](https://img.shields.io/badge/ad--rss--lib-4.4.3-1E6FD9?style=for-the-badge)
![Python](https://img.shields.io/badge/Python-3.8-16A34A?style=for-the-badge)
![OS](https://img.shields.io/badge/실행환경-Ubuntu_22.04-0B1B33?style=for-the-badge)
![Standard](https://img.shields.io/badge/ISO_21448-SOTIF-EAB308?style=for-the-badge)
![Visibility](https://img.shields.io/badge/Private-내부용-A3A3A3?style=for-the-badge)

[**지금 해볼 것**](#지금-바로-해볼-것) · [**하는 일**](#이-코드가-하는-일) · [**Linux 실행**](#linux에서-실제로-돌리기) · [**용어**](#처음-보는-말들) · [**안 될 때**](#잘-안-될-때) · [**출처**](#이-저장소에-대해)

</div>

---

## 지금 바로 해볼 것

CARLA도 GPU도 없이 **Windows에서 지금 돌아가는 건 두 가지**입니다.

```powershell
cd SafeVLA-Guard
python check_env.py --no-carla          # 1. 환경 점검

cd sotif_validation
python report\gen_report.py             # 2. 리포트 재생성
```

`gen_report.py`는 표준 라이브러리만 씁니다. `logs\`에 같이 들어 있는 로그 42개를 읽어서
`report\tables\` 표 6종과 `report\figures\` 그림 데이터 5종을 만듭니다.
산출물 17개는 원래 연구 때 만든 파일과 **바이트 단위로 같습니다.** 확인을 마쳤습니다.

`wrote report\tables\...` 줄이 쭉 나오고 `done.`으로 끝나면 성공입니다.

> 실제 주행 실험(CARLA 런)은 **Linux에서만** 됩니다. 이유는 [어디까지 돌아가나](#어디까지-돌아가나)에 있습니다.

---

## 이 코드가 하는 일

시뮬레이션 한 틱은 다섯 단계로 돕니다. 핵심은 3번 단계입니다. **모델이 낸 제어값을 그대로 믿지 않습니다.**

<div align="center">
<img src="docs/assets/tick-loop.svg" alt="한 틱의 다섯 단계: 센서 입력과 지각 열화, 모델의 제어 제안, RSS 판정, 차량 적용, 월드 틱과 로그" width="100%">
</div>

모델이 무엇이든(SimLingo, ORION, UniAD, 직진만 하는 더미) RSS는 똑같은 잣대로
"이 제어값이면 안전거리를 지키는가"를 봅니다. 안 지키면 브레이크를 겁니다.
그래서 **모델을 바꿔 끼워도 같은 기준으로 비교할 수 있습니다.**

### 이 하네스로 확인한 것

| 발견 | 숫자 |
|---|---|
| 지각 열화가 심할수록 앞차 급제동을 못 피한다 | 충돌 **3 → 3 → 4 → 8** / 30 (정상·안개·물방울·역광) |
| ORION의 "과개입 0%"는 모델이 뛰어나서가 아니라 **느리게 달려서**다 | 같은 속도로 맞추자 SimLingo 과개입 **67.5% → 0.8%** |
| RSS가 실제로 개입한 런에서는 두 모델의 남은 충돌 위험이 같다 | 둘 다 **1.1%**. 차이는 감독자가 개입하지 않은 런에서 난다 |

RSS 안전거리는 속도의 제곱에 비례합니다. 빠르게 달리는 모델은 같은 상황에서도
RSS가 더 자주 개입합니다. 두 번째 결론이 바로 이 효과입니다.

---

## 어디까지 돌아가나

| 경로 | 필요한 것 | 지금 가능? |
|---|---|---|
| **A. 리포트 재생성** | Python만 | **됩니다** (위에서 확인) |
| **B. 더미 에이전트 + RSS 런** | Linux · CARLA · RSS 내장 egg | 환경 구축 후. **모델 가중치는 필요 없습니다** |
| **C. VLA 모델 런** | B + 외부 모델 저장소 + 가중치 + GPU | 환경 구축 후 |

Windows에서 B·C가 안 되는 이유는 하나입니다. **RSS가 들어간 CARLA 파이썬 모듈은 직접 빌드해야 하고,
그 결과물(`carla-0.9.15-py3.8-linux-x86_64.egg`)이 Linux 전용입니다.**
`pip install carla`로 받는 모듈에는 RSS가 아예 없습니다. 빌드법은 [`docs/BUILD_RSS.md`](docs/BUILD_RSS.md)에 있습니다.

B가 생각보다 쓸모 있습니다. 가중치 없이도 RSS 감독자의 동작, latch, fail-safe,
결정론 게이트를 전부 돌려 볼 수 있습니다.

---

## Linux에서 실제로 돌리기

### 1. 환경

```
OS        Ubuntu 22.04.5 LTS
GPU       NVIDIA L40S 46GB · 드라이버 580.173.02   (C 경로만)
CARLA     0.9.15 서버 + RSS 내장 egg (직접 빌드)
RSS       intel ad-rss-lib 4.4.3 (clang-14, 클라이언트 전용 빌드)
Python    3.8
conda     simlingo · orion · uniad · odvla  (모델별 4개)
```

### 2. egg가 제대로 붙었는지 확인

**이게 통과해야 나머지가 의미 있습니다.**

```bash
conda activate simlingo
export PYTHONPATH=<carla-src>/PythonAPI/carla/dist/carla-0.9.15-py3.8-linux-x86_64.egg
python -c "import carla; print(carla.RssSensor, carla.RssRestrictor)"
python check_env.py                     # --no-carla 없이
```

클래스 이름 두 개가 찍히면 됩니다. `AttributeError`가 나면 RSS 없는 carla가 잡힌 것입니다.

### 3. 경로부터 고치기

원래 코드는 `/home/ubuntu/...`에 맞춰져 있어서 **그대로는 안 돕니다.**
`$HOME` 아래에 `simlingo/` `Orion/` `Bench2DriveZoo/` `carla-src/`를 같은 이름으로 두면 한 번에 거의 맞습니다.

```bash
cd SafeVLA-Guard/sotif_validation
grep -rl '/home/ubuntu' scripts/ agents/ runner/ tools/ \
  | xargs sed -i 's|/home/ubuntu/simlingo/sotif_validation|'"$PWD"'|g; s|/home/ubuntu|'"$HOME"'|g'
```

고칠 곳의 전체 목록은 [고쳐야 하는 경로](#고쳐야-하는-경로)에 있습니다.

### 4. 서버 띄우고 한 번 달려 보기

```bash
cd <carla0915> && ./CarlaUE4.sh -carla-rpc-port=2000 -RenderOffScreen -nosound -quality-level=Low &

cd SafeVLA-Guard/sotif_validation
python runner/main_runner.py --config configs/pair1_intervention.yaml --rss --run-id 1
```

`--agent`를 안 주면 직진만 하는 **더미 에이전트**로 달립니다. 앞차가 급제동하고,
RSS가 브레이크를 거는지 보는 가장 단순한 시험입니다.

### 5. 결정론 게이트 전체

```bash
for cfg in pair1_intervention pair1_baseline pair2_intervention pair2_baseline; do
  python runner/analyze_determinism.py --config configs/$cfg.yaml --rss --runs 3
done
python runner/analyze_determinism.py --config configs/pair1_intervention.yaml --rss --fault-tick 50 --runs 3
python runner/analyze_determinism.py --config configs/pair2_intervention.yaml --rss --fault-tick 50 --runs 3
```

각 배치가 런마다 새 프로세스를 띄우고, 배치마다 서버도 새로 띄웁니다. 기대 결과는 [`docs/REPRODUCE.md`](docs/REPRODUCE.md)에 있습니다.

### 자주 쓰는 플래그

| 플래그 | 뜻 |
|---|---|
| `--rss` | 감독자 켜기. 이게 없으면 모델 제어값이 그대로 나갑니다 |
| `--agent` | `dummy`(기본) · `simlingo` · `orion` · `uniad` · `opendrivevla` |
| `--fog 70` · `--droplets` · `--glare 90:130` · `--friction 2.2` | 지각·노면 열화 |
| `--fault-tick N` | N틱에서 RSS 응답을 강제로 무효화해 fail-safe를 시험합니다 |
| `--no-latch` | latch를 끄는 대조 실험(ablation)용 |
| `--result-json <path>` | 런 결과를 기계가 읽을 JSON으로 남깁니다. 캠페인 스크립트가 이걸 씁니다 |

---

## 폴더 구조

```
SafeVLA-Guard/
├── check_env.py            실행 전 환경 점검
├── sotif_validation/       ← 하네스 루트. 이름을 바꾸지 마세요
│   ├── runner/             main_runner · rss_supervisor · analyze_determinism · 녹화·집계·병렬
│   ├── agents/             모델 어댑터 5종 + sotif.py(열화 토글)
│   ├── scenarios/          lead_brake(앞차 급제동) · cut_in(끼어들기)
│   ├── configs/            시나리오 × 모델별 YAML 12개
│   ├── scripts/            캠페인·녹화·순차반복 셸 스크립트 46개
│   ├── report/             gen_report.py + 산출물
│   ├── logs/               gen_report.py 입력 로그 42개
│   ├── tools/ poc/ plans/  보조 스크립트 · 초기 검증 코드 · 배치 계획
│   └── media/sotif/        녹화 출력 자리 (비어 있음)
├── docs/                   BUILD_RSS · REPRODUCE · PRINCIPLES · 단계별 인계 문서
│   └── assets/             README 그림
└── model_patches/          ORION·UniAD 속도캡 원본, OpenDriveVLA 이식 전후 비교본
```

`runner` `agents` `scenarios` `configs` 이름은 **고정**입니다.
`main_runner.py`가 자기 위치에서 한 칸 위를 루트로 잡고, 설정 파일이
`scenarios.lead_brake.LeadBrakeScenario` 같은 **점 경로**로 시나리오를 부르기 때문입니다.

---

## 고쳐야 하는 경로

| 어디 | 무엇 |
|---|---|
| `agents/simlingo_agent.py` | `SIMLINGO_REPO_ROOT` · `CARLA_SRC_PYTHONAPI` |
| `agents/orion_agent.py` | `ORION_ROOT` · `BENCH2DRIVEZOO_PARENT` · `LEADERBOARD` · `SCENARIO_RUNNER` · `CARLA_SRC_PYTHONAPI` |
| `agents/uniad_agent.py` | `B2DZOO_ROOT` |
| `runner/analyze_determinism.py` · `runner/parallel_runner.py` | CARLA 서버 위치 `~/software/carla0915` |
| `tools/` 3개 | 입출력 경로 |
| `scripts/*.sh` **46개 전부** | 맨 위의 `D=` `PY=` `EGG=` `CARLA_API=` `MD=` 와 서버 기동 줄 |

Python 쪽은 8개 파일에 21군데입니다. 셸 스크립트는 결과표를 `/home/ubuntu/Desktop/*.md`에 쓰니
`MD=` 값도 꼭 바꾸세요.

---

## 동작을 바꾸는 환경변수

코드를 안 고치고 실험 조건을 바꿀 때 씁니다.

| 변수 | 효과 |
|---|---|
| `CARLA_PORT` | 서버 포트 (기본 2000) |
| `SOTIF_ORION_NO_SPEED_CAP=1` | ORION의 5 m/s 속도 제한을 풉니다. **67.5% → 0.8% 실험의 스위치**입니다 |
| `SOTIF_ORION_SPEED_GAIN` | ORION 속도 배율 |
| `SOTIF_ORION_LKA=1` | 차선유지보조 켜기 |
| `SOTIF_DETERMINISTIC` | torch 결정론 모드 (`CUBLAS_WORKSPACE_CONFIG`와 같이) |
| `SOTIF_ODVLA_BRIDGE_DIR` | OpenDriveVLA 브리지 폴더 (기본 `/tmp/odvla_bridge`) |
| `SOTIF_MODEL_PROBE=1` | 모델 입출력 들여다보기 |

ORION의 속도 제한은 [`model_patches/ORION_orion_b2d_agent.py_속도캡413행`](model_patches/) 413행에 원본 그대로 있습니다.

```python
if tick_data['speed']>5:
    throttle_traj = 0
```

---

## 처음 보는 말들

| 말 | 뜻 |
|---|---|
| **VLA** | Vision-Language-Action. 카메라 영상(과 말)을 받아 운전 제어값을 내는 대형 모델 |
| **RSS** | Responsibility-Sensitive Safety. "이 거리면 안전한가"를 수식으로 판정하는 규칙. 여기서는 Intel `ad-rss-lib`를 **고치지 않고** 씁니다 |
| **SOTIF** | ISO 21448. 고장이 아니라 **성능 한계**(안 보임, 오판) 때문에 생기는 위험을 다루는 표준 |
| **pair1 / pair2** | 앞차 급제동(종방향 위협) / 옆 차선 끼어들기(횡방향 위협) |
| **baseline / intervention** | 위협이 **없는** 셀 / **있는** 셀. baseline에서 브레이크를 밟으면 과개입입니다 |
| **과개입 (FP)** | 위험이 없는데 RSS가 브레이크를 건 것. 헛브레이크 |
| **latch** | RSS가 한 번 브레이크를 걸면 차가 충분히 느려질 때까지 풀지 않는 장치. 안전거리 경계에서 판정이 깜빡이는 것을 막습니다 |
| **fail-safe** | RSS 응답이 없거나 낡았을 때 고정 브레이크(페달 0.30)로 세우는 동작 |
| **fresh** | 런마다 새 프로세스, 배치마다 새 서버. 물리엔진 상태가 쌓여 결과가 흔들리는 걸 막습니다 |
| **R157** | UNECE 자동 차로유지 시스템(ALKS) 규정. fail-safe 감속이 이 기준 안에 드는지 잽니다 |

---

## 잘 안 될 때

| 증상 | 원인과 해결 |
|---|---|
| `ModuleNotFoundError: No module named 'carla'` | `PYTHONPATH`에 egg를 안 넣었습니다. [2단계](#2-egg가-제대로-붙었는지-확인)의 `export`를 같은 셸에서 먼저 하세요. |
| `carla`는 되는데 `RssSensor`가 없다 | **pip로 받은 carla가 잡혔습니다.** 그건 RSS가 없는 버전입니다. `pip uninstall carla` 후 직접 빌드한 egg만 남기세요. |
| CARLA 서버가 뜨자마자 segfault | 강제 종료(`kill -9`) 직후 바로 다시 띄워서입니다. `pkill -9 -f CarlaUE4; sleep 15` 하고 다시 띄우세요. GPU·공유메모리가 정리될 시간이 필요합니다. |
| `ModuleNotFoundError: No module named 'scenarios'` | 폴더 이름을 바꿨거나 `scenarios/__init__.py`가 없습니다. 이름은 고정입니다. |
| `bash: $'\r': command not found` | Windows에서 고친 스크립트에 CRLF가 섞였습니다. `sed -i 's/\r$//' scripts/*.sh`. 저장소에는 `.gitattributes`로 LF를 고정해 두었습니다. |
| `gen_report.py`가 `FileNotFoundError ... report\tables` | 출력 폴더가 없습니다. 이 스크립트는 폴더를 만들지 않습니다. `mkdir report/tables report/figures`. |
| 같은 설정인데 3번 중 1번 결과가 다르다 | 한 프로세스에서 여러 번 돌렸거나 서버를 안 껐다 켰습니다. `analyze_determinism.py`로 돌리면 둘 다 알아서 합니다. |
| 내 결과가 문서 숫자와 다르다 | 10런 **파일럿** 숫자와 비교하지 않았는지 보세요. 파일럿 수치 중 30런에서 뒤집힌 게 있습니다. 확정값은 항상 n=30 표입니다. |

---

## 하지 말 것

- **`ad-rss-lib` 수정 금지.** 이 연구의 주장은 "표준 RSS를 그대로 썼다"입니다. 조정은 전부 감독자 바깥에서 합니다.
- **공식 수치를 병렬 실행으로 내지 말 것.** `parallel_runner.py`는 탐색용입니다. 같은 시나리오가 병렬에서 2/7, 순차에서 0/10으로 갈렸습니다. 논문·보고용 충돌률은 순차+fresh 서버로 냅니다.
- **`kill -9` 직후 서버 재기동 금지.** 위에 적은 segfault가 납니다. `analyze_determinism.py`는 SIGTERM을 씁니다.
- **`min_euclid_m` 3.5 m를 "부딪힐 뻔했다"로 읽지 말 것.** pair2 baseline에서 그 값은 옆 차선과의 **간격 상수**입니다.
- **`ttc_min_s`로 제동을 판단했다고 쓰지 말 것.** 판단은 RSS가 했고, TTC는 나중에 기록만 한 값입니다.
- **하네스 루트 폴더 이름 변경 금지.** 위에 적은 이유로 import가 깨집니다.

---

## 이 저장소에 대해

2026-05-22 ~ 2026-09-02에 진행한 연구 프로젝트의 백업(2026-09-27, 3,707개 파일 · 1.5 GB)에서
**돌리는 데 필요한 코드만** 추려 원래 폴더 배치로 되살린 것입니다. 하네스 코드는 손대지 않았고,
이 README·`check_env.py`·그림·`.gitignore`·`.gitattributes`만 새로 썼습니다.

480런 결과 CSV, 주행 영상, 원시 로그 2,500여 개, 연구팀 교신은 **여기 없습니다.** 원래 백업에 그대로 있습니다.
모델 가중치(ORION만 35.8 GB)와 CARLA 설치본(19 GB)도 용량 때문에 뺐습니다. 모두 공개 배포본이라 다시 받을 수 있습니다.

### 따로 받아야 하는 것

| 구성요소 | 원본 | 라이선스 |
|---|---|---|
| CARLA 시뮬레이터 | [`carla-simulator/carla`](https://github.com/carla-simulator/carla) | MIT |
| RSS 라이브러리 | [`intel/ad-rss-lib`](https://github.com/intel/ad-rss-lib) | LGPL-2.1 (보관 처리된 저장소) |
| SimLingo | [`RenzKa/simlingo`](https://github.com/RenzKa/simlingo) | Apache-2.0 |
| ORION | [`xiaomi-mlab/Orion`](https://github.com/xiaomi-mlab/Orion) | Apache-2.0 |
| UniAD (Bench2Drive 판) | [`Thinklab-SJTU/Bench2DriveZoo`](https://github.com/Thinklab-SJTU/Bench2DriveZoo) | GitHub에 명시 없음, 확인 필요 |
| OpenDriveVLA | [`DriveVLA/OpenDriveVLA`](https://github.com/DriveVLA/OpenDriveVLA) | Apache-2.0 |

### 라이선스

이 저장소의 라이선스는 **아직 정하지 않았습니다.** 그래서 비공개로 둡니다.

`model_patches/`에는 ORION과 Bench2DriveZoo 원본 코드의 일부 사본이 들어 있습니다. 이 파일들은
각 원본의 라이선스를 따릅니다. 공개로 바꾸기 전에 특히 **Bench2DriveZoo의 라이선스를 먼저 확인**하세요.

---

<div align="center">
<sub><strong>AUTONOMOUS PCC, Inc.</strong> · (주)오토노머스피씨씨 — VLA 자율주행 SOTIF 검증 연구</sub><br>
<sub><a href="https://github.com/AUTONOMOUS-PCC-Inc">github.com/AUTONOMOUS-PCC-Inc</a></sub>
</div>
