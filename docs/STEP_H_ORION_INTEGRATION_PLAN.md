# Step H — ORION VLM 스위칭 통합 계획 (2026-07-18)

**목적**: Simlingo 하나만 쓰던 SOTIF 검증틀에 **두 번째 VLM인 ORION**을 붙여, `--agent {simlingo|orion}`로 스위칭 가능하게 만든다. 궁극 목표 = **"RSS 안전감독이 서로 다른 VLM(느린 Simlingo vs ORION)에 모두 통하는가"** 비교.

## 왜 ORION인가 (다른 후보 탈락 이유)
- DriveVLM/DriveMLM: 가중치 미공개 → 불가. LMDrive/InterFuser/TransFuser++: **LiDAR 필요**(사용자가 라이다 못 줌) → 탈락. CarLLaVA=Simlingo(동일 repo) → 무의미. TCP: 카메라 전용·공개지만 **VLM 아님**(사용자 VLM 필수).
- **ORION** ([xiaomi-mlab/Orion](https://github.com/xiaomi-mlab/Orion), ICCV2025): 카메라 전용 ✅ · 가중치 공개 ✅ · VLM(LLM+QT-Former+생성플래너) ✅ · **Bench2Drive=CARLA closed-loop**(Simlingo와 동일 계열→버전마찰 최소) ✅ · 다른 팀/구조 ✅. **유일하게 전 조건 충족.**

## 핵심 사실 (ORION repo 확인분)
- env: `conda create -n orion python=3.8`, `torch==2.4.1+cu118`, CUDA 11.8, `pip install -v -e .` + requirements. (mmcv/mmdet3d 계열, OmniDrive/PETR lineage=EVA02 비전인코더)
- 가중치: QFormer(HF exiawsh/pretrain_qformer)·EVA02 vision+projector(OmniDrive eva02_petr_proj.pth)·**Orion.pth**(HF poleyzdk/Orion). `ckpts/`에 배치.
- closed-loop: Bench2Drive 평가툴 + `TEAM_AGENT`/`TEAM_CONFIG=adzoo/orion/configs/orion_stage3_agent.py+<ckpt>` (= leaderboard AutonomousAgent 규약, SimLingo와 동일 패턴).
- 출력: 궤적("action space") → **closed-loop면 내부에서 control 변환할 가능성 높음**(B2D 리더보드는 VehicleControl 요구). Phase2에서 확인.
- GPU: FP32 32GB / FP16 17GB → L40S 46GB OK.

## 현재 프레임워크의 에이전트 계약 (ORION 어댑터가 구현할 것)
`runner/main_runner.py`: `--agent {dummy|simlingo}` → `_make_agent()` 팩토리 → 매 틱 `agent.run_step(input_data, tick) -> carla.VehicleControl`. 계약 4개:
1. `__init__(world, ego, ...)` 모델 로드  2. `sensor_specs`(스폰할 카메라 리스트)  3. `run_step(input_data, tick)->VehicleControl`  4. `cleanup()`.
RSS·시나리오·SOTIF·집계는 에이전트와 완전 분리 → **에이전트만 갈아끼우면 됨**. `agents/simlingo_agent.py`가 정확한 참고 템플릿.

---

## 단계별 계획

## ✅ 실행 결과 (2026-07-20) — Phase 0·1·3·4 완료

### Phase 0 통과 — 환경·가중치·모델로드
- env `orion`(py3.8) + torch2.4.1+cu118 + **CUDA 11.8 툴킷(conda, nvcc)** + `pip install -e .` + requirements.
- 가중치: `ckpts/` 에 eva02_petr_proj.pth(1.2GB) · pretrain_qformer(14GB) · **Orion.pth(35.8GB)**.
- **스모크 통과**: 모델 빌드+가중치 로드 성공, **7.51B 파라미터**, 로드 150초, **peak RSS 50.6GB**.
- ★막힌 곳 2개와 해결:
  1. **flash-attn 스펙 오류(레포 버그)** — `requirements.txt`는 `0.2.8` 핀인데 번들 mmcv 코드는 **2.x API**(`flash_attn_varlen_kvpacked_func`, `bert_padding`)를 import. → **prebuilt 휠 2.6.3**(`cu118torch2.4cxx11abiFALSE-cp38`)로 교체해 해결. requirements 설치 시 이 줄을 반드시 제외할 것.
  2. **OOM** — fp32는 모델28GB+ckpt36GB=64GB > 시스템 61GB로 커널이 죽임(`oom_reaper` 확인). → **fp16 config(`orion_stage3_fp16.py`) + `half()`** 로 peak 50.6GB.
- 함의: **fp16 필수**, 모델 로드 ~4분(런마다 로드하면 비쌈), RAM 여유 확보 필요.

### Phase 1 통과 — env 공존(옵션 A 성립, 서버 분리 불필요)
CARLA와 ORION 에이전트가 **한 프로세스에서 임포트됨**. 의존성 사슬을 순서대로 해결:
`leaderboard.autonomous_agent` → `srunner` 필요 → `agents.navigation`(CARLA PythonAPI) 필요.
**확정 경로 조합**(어댑터 `_ensure_orion_importable()`에 반영):
```
/home/ubuntu/carla-src/PythonAPI/carla   ← agents 패키지(순서 중요, 마지막에 넣어 sys.path 앞으로)
.../dist/carla-0.9.15-py3.8-linux-x86_64.egg
/home/ubuntu                              ← Bench2DriveZoo (namespace pkg, git clone 완료)
/home/ubuntu/simlingo/leaderboard
/home/ubuntu/simlingo/scenario_runner
/home/ubuntu/Orion  (+ cwd 여기여야 config의 'ckpts/...' 상대경로 유효)
```

### Phase 2 추가 실측 — ORION 레포의 함정 3가지(어댑터에서 처리함)
1. **`now` NameError** — `IS_BENCH2DRIVE` 미설정 시 `setup()`이 정의 안 된 `now` 참조. → **import 전에 `IS_BENCH2DRIVE=1`** 설정(덤으로 `sensors()`에 bev 포함되어 `tick()`의 무조건적 `input_data['bev']`도 충족). 이때 `save_name=conf.split('+')[-1]`이라 **"cfg+ckpt+name" 3토막**으로 넘겨야 함.
2. **`get_metric_info` 미정의** — `run_step`이 호출하는데 클래스에 없음 → **몽키패치**(SimLingo와 동일).
3. **`SAVE_PATH`** 설정 시 `mkdir(exist_ok=False)`라 2회차부터 죽음 → **설정하지 않음**.
- 센서 실측: RGB **6개 서라운드 1600×900** + IMU + GNSS + speedometer(+bev 512×512). **LiDAR 없음**. 우리 `_spawn_agent_sensors`가 rgb/gnss/imu를 이미 지원하고 speedometer는 스킵·합성하므로 `sensors()`를 그대로 사용 가능.
- **키 불일치**: 러너는 `speed`(소문자) 합성, ORION은 `SPEED`(대문자) 읽음 → 어댑터에서 리맵.
- `run_step`이 궤적→PID→**`carla.VehicleControl` 직접 반환** → 어댑터에 제어 변환 불필요.

### Phase 3·4 완료 — 어댑터 + 배선
- **`agents/orion_agent.py` 신규**: 계약 4개(`__init__`/`sensor_specs`/`run_step`/`cleanup`) 구현. 위 함정 3종 처리, SOTIF 열화(glare/droplets)를 6개 카메라에 적용, NaN 가드, 직진 전역플랜(`_straight_global_plan`, 맵 geoReference 기반 gps 변환으로 RoutePlanner 기준계 일치).
- **`runner/main_runner.py`**: `_make_agent`에 `orion` 분기 + `--agent` choices에 `"orion"` 추가(계획대로 최소 수정).
- **검증 통과**: 어댑터 임포트·경로·좌표변환 helper 정상(`ADAPTER_IMPORT_PASS`).
- **실행 방법**: `orion` env에서 위 PYTHONPATH로 `main_runner.py --agent orion` (simlingo env 아님).

### ✅ Phase 5 1차 통과 — ORION closed-loop 완주 (2026-07-20)
`--agent orion` 으로 **pair1_baseline 250틱 완주**(exit 0, 크래시 없음).
```json
{"collision": false, "intervention": false, "min_gap_lon": 84.99,
 "peak_decel": 4.13, "mean_decel": 3.91, "wall": 365.4}
```
- 조향 안정(±0.003, 직선 유지). **런당 365초** = SimLingo(155s)의 2.4배(6캠 1600×900 + 7.5B 추론).
- **통합 자체는 성공**. RSS·시나리오·SOTIF·집계 전부 무수정으로 ORION에 그대로 적용됨.

#### 도달까지 우회한 ORION 레포 불일치 **7종** (원본 코드는 한 줄도 수정 안 함)
| # | 증상 | 원인 | 우회 |
|---|---|---|---|
| 1 | flash-attn import 실패 | requirements 핀 0.2.8 vs 코드가 2.x API | prebuilt 휠 2.6.3 |
| 2 | OOM | fp32 모델28GB+ckpt36GB > RAM 61GB | fp16 config |
| 3 | `now` NameError | IS_BENCH2DRIVE 미설정 분기 | env 설정(+bev 자동 포함) |
| 4 | `get_metric_info` 없음 | 클래스에 미정의인데 호출 | 몽키패치 |
| 5 | planner 언패킹 TypeError | ORION은 2노드 기대, B2DZoo는 1노드 반환 | run_step shim |
| 6 | `gt_attr_labels` KeyError | fp16_eval=True가 GT 평가블록 활성화 | fp16_eval=False |
| 7 | `speed.astype` AttributeError | PID가 numpy 기대, float 전달 | np.float64 래핑 |

### ⚠️ Phase 5 남은 쟁점 — ORION의 하드 속도 캡 (연구설계 판단 필요)
`orion_b2d_agent.py:413` 에 **`if speed > 5: throttle_traj = 0`** (5 m/s = 18 km/h 캡).
우리 시나리오는 cruise 20 m/s로 시작 → 스로틀 영구 차단 → 20→7.5 m/s로 타력주행, 앞차와 gap이 85→213m로 벌어짐(추종 실패).
- 차단 전 스로틀 값은 보존되지 않음(line 425가 0으로 덮은 뒤 저장) → 우회하려면 `PIDController.control_pid`를 패치해 raw 값을 stash해야 함.
- **선택지**: (A) 시나리오 속도를 ORION 설계영역(≤5 m/s)으로 낮춤 — 단 SimLingo 20 m/s 결과와 비교 불가 / (B) 캡을 우회해 고속 주행 허용 — 에이전트 의도 변경 / (C) ORION은 저속 전용으로 두고 별도 시나리오로 비교.
- → **사용자 판단 필요**. 이 결정이 "SimLingo vs ORION 비교"의 성립 여부를 좌우함.

### ✅ Phase 5-2 — 저속 시나리오로 해결 (사용자 결정: "시나리오를 저속으로")
속도캡 대응으로 **시나리오를 ORION 설계영역(≤5 m/s)으로 낮추는** 안을 채택. 신규 `configs/pair1_baseline_lowspeed.yaml`:
| 파라미터 | 기존(20m/s) | 저속 | 근거 |
|---|---|---|---|
| cruise_speed_ms | 20.0 | **4.5** | 캡이 `speed>5`라 5.0이면 경계 진동 → 살짝 아래 |
| initial_gap_m | 85.0 | **25.0** | v=4.5 RSS 안전거리 추정 ~12m 초과 |
| trigger_distance_m | 66.19 | **22.5** | 같은 tick(~100) 트리거되도록 거리 스케일 |

**결과 — ORION이 저속에서 정상 주행 확인** ✅ (고속 실패와 극명히 대비)
| tick | 속도 | gap | | 고속(20m/s)일 때 |
|---|---|---|---|---|
| 27 | 5.02 | 24.3m | | 12.3 m/s, gap 92 |
| 147 | 5.04 | 20.8m | | 7.7, gap 163 |
| 237 | 5.27 | 20.8m | | 7.5, **gap 213 (추종 실패)** |
- 스로틀 정상 사용(thr=0.75 관측), 속도 ~5 유지, **gap 25→20m로 추종 성립**, 무충돌.
- ⚠️ 다만 `intervention: true, tick 184, min_gap 19.6` — **baseline인데 RSS 개입(FP)**. SimLingo 때 gap 50→85로 올려 TN 만든 것과 동일하게 **저속에서도 initial_gap 상향 필요**(25→35 등). ← 다음 작업.

### 📋 추가 VLM 후보 조사 최종 결론 (2026-07-20)
"ORION 말고 다른 VLM"을 재조사한 결과, **여전히 붙일 수 있는 건 SimLingo·ORION 둘뿐**.
| 후보 | VLM? | 카메라전용 | 가중치 | CARLA closed-loop 에이전트 | 학습 도메인 | 판정 |
|---|---|---|---|---|---|---|
| **SimLingo** | ✅ | ✅ | ✅ | ✅ | **CARLA**(PDM-lite expert 직접수집, carla_garage 기반) | ✅ 사용중 |
| **ORION** | ✅ | ✅ | ✅ | ✅ | **CARLA**(Bench2Drive) | ✅ 연동완료 |
| UniAD / VAD | ❌ 비-VLM | ✅ | ✅ | ✅ (Bench2DriveZoo에 보유) | CARLA(B2D) | △ VLM 아니나 즉시 가능 |
| **OpenDriveVLA(=DriveVLA)** | ✅ | — | ✅ 0.5B | ❌ **없음**(레포에 CARLA 단어 0건) | **nuScenes** + **nuScenes판 UniAD 출력 의존** | ❌ |
| AutoVLA | ✅ | ✅ | ✅ | ❌ 없음(closed-loop은 nuPlan/Navsim) | nuPlan/nuScenes/Waymo/CARLA | △ 에이전트 자작 필요 |
| Bench2Drive-VL | (범용VLM 프롬프팅) | ✅ | ❌ 주행전용 가중치 없음 | ✅ (CARLA 0.9.15) | — | △ 성격 다름 |
| DriveVLM · DriveMLM | ✅ | — | ❌ **미공개** | — | — | ❌ |
| LMDrive · InterFuser · TransFuser++ | ❌/✅ | ❌ **LiDAR 필요** | ✅ | ✅ | CARLA | ❌ (라이다 불가) |
| TCP | ❌ | ✅ | ✅ | ✅ | CARLA | △ VLM 아님 |

**★ 이름 혼동 정리**: `DriveVLA` = `OpenDriveVLA` **동일 모델**(레포 `github.com/DriveVLA/OpenDriveVLA`, 내부 문서·체크포인트·폴더명이 전부 DriveVLA, 논문명만 OpenDriveVLA). `DriveVLM`은 별개(미공개).

**★ OpenDriveVLA가 부적합한 진짜 이유 3가지** (단순 "nuScenes 학습" 문제가 아님):
1. **카메라를 직접 보지 않음** — `use_uniad_pth`/`_get_uniad_pth_data()`가 보여주듯 **UniAD가 뽑아둔 `.pth` 요약본을 읽는 구조**. UniAD를 실행조차 안 하고 저자 서버에서 rsync로 받아옴.
2. **잠재표현 불일치(치명)** — 학습 때 쓴 건 **nuScenes판 UniAD** 출력. 우리가 CARLA에서 쓸 수 있는 건 **CARLA판 UniAD**(Bench2DriveZoo) → 같은 "UniAD"지만 다른 데이터로 학습된 다른 모델이라 토큰 분포가 다름. 인터페이스가 픽셀이 아니라 **학습된 latent**라 이미지 도메인갭보다 더 나쁨.
3. **CARLA 코드 부재** — 레포 전체에 CARLA 언급 0건. 에이전트를 처음부터 자작 + nuScenes 캐시(`cached_nuscenes_info.pkl`, sample_token 조회) 의존 제거 필요.
→ **"UniAD를 붙이면 해결"이 아님**: 2번이 그대로 남음. 논문에선 "RSS가 고장난 운전자를 구조했다"는 반론에 취약 → **RSS 안전성 논문의 비교군으로 부적합**(쓰려면 별개의 도메인전이 논문 주제).

**★ 핵심 선별 기준(재확인)**: "VLM이냐"보다 **"CARLA에서 학습됐냐"가 먼저**. nuScenes 학습 모델은 CARLA에 넣어도 OOD.

### 남은 것
- **Phase 5-3**: 저속 baseline의 RSS 과개입(FP) 제거 — `initial_gap_m` 25→35 등 상향 후 무개입 TN 확보. 이어서 저속 intervention 설정 보정.
- **비교 기준선 재수립**: 저속으로 가면 **기존 SimLingo 30런(20m/s) 결과는 비교 불가** → SimLingo도 동일 저속 조건으로 재실행 필요.
- **Phase 6**: SOTIF 매트릭스. 단 ORION 런당 **365초**라 4조건×30런은 비현실(12시간+) → **조건당 5~10런으로 축소 설계**.
- (선택) **UniAD 연동** — Bench2DriveZoo에 에이전트+가중치 보유, ORION 패턴 재사용으로 빠름. VLM은 아니지만 "RSS가 비-VLM 정책에도 통하나" 축 확보.

---

### Phase 0 — 타당성 게이트 (환경 + 단독 추론) ★막히면 재검토
- [ ] ORION clone, `orion` conda env 생성, torch2.4.1+cu118 + `-e .` + requirements 설치
- [ ] 가중치 3종 다운로드·배치(`ckpts/`)
- [ ] ORION **단독** 추론 스모크: 제공 평가/데모로 한 스텝 forward 성공 확인 (모델이 로드되고 궤적 뱉는지)
- **게이트 판정**: mmcv/mmdet3d 빌드 성공? cu118 vs 시스템 드라이버(535) 호환? GPU 메모리? → 하나라도 막히면 여기서 멈추고 대안 재검토.
- 리스크: mmdet3d 컴파일 실패(가장 흔함), HF 다운로드 용량/권한.

### Phase 1 — 실행 아키텍처 결정 (두 VLM env 공존)
문제: ORION env(torch2.4/mmcv) ≠ simlingo env. main_runner은 simlingo env+carla egg에서 돎. 한 프로세스에 둘 다 import 불가.
- **옵션 A (우선 시도)**: `orion` env에 carla 0.9.15 egg + srunner/leaderboard 설치 → **main_runner를 orion env에서 실행**, ORION 직접 import. 가장 깔끔. 리스크=carla/srunner 의존성 vs mmdet3d 충돌.
- **옵션 B (폴백)**: ORION을 **추론 서버**(orion env, 예: localhost HTTP/소켓)로 띄우고, 어댑터(simlingo env)는 이미지 보내고 궤적/제어 받는 **클라이언트**. 비실시간·sync모드라 라운드트립 latency 무관. env 완전 격리로 가장 견고, 대신 IPC 코드 추가.
- **결정 기준**: Phase0에서 orion env에 carla egg import + world.tick 되면 A, 충돌나면 B.

### ✅ Phase 2 확정분 — ORION 에이전트 인터페이스 (repo 실물 확인, 2026-07-18)
`team_code/orion_b2d_agent.py`의 **`OrionAgent(autonomous_agent.AutonomousAgent)`** = CARLA Bench2Drive 리더보드 에이전트. 계약이 SimLingo와 동일 계열:
- `get_entry_point()->'OrionAgent'`, `setup(conf)`(모델로드), `sensors()`, `run_step(input_data, timestamp)->carla.VehicleControl` ✅(**궤적→제어는 내부 `pid_controller.py`+`planner.py`가 처리, VehicleControl 직접 반환** — 어댑터 단순), `destroy()`.
- **센서**: RGB 카메라 **6개 서라운드**(CAM_FRONT/FRONT_LEFT/FRONT_RIGHT/BACK/BACK_LEFT/BACK_RIGHT) + **BEV 카메라 1개**(top-down RGB, `input_data['bev']`). **라이다 없음**. intrinsics/extrinsics(lidar2img/lidar2cam)는 nuScenes 리그로 하드코딩됨.
- **`tick()`가 읽는 입력**(→ 어댑터가 input_data에 넣어줘야): `input_data[cam]`(6+bev), `GPS`(ego 위치), `SPEED`(`{'speed':v}`), `IMU`(compass=[-1], accel=[:3], angvel=[3:6]). 그리고 `self._route_planner.run_step(pos)` → 네비 command(curr/near) → **전역 플랜 필요**(우리 직진 시나리오는 LANEFOLLOW).
- **제어주기**: `timestamp=step/20` → 20Hz 가정(우리 0.05s와 일치 ✅).
- **어댑터 함의**: SimlingoAgent 패턴 재사용 가능. 차이=①카메라 7개 스폰(6서라운드+BEV, 모두 RGB) ②SPEED/IMU/GPS를 tick()이 읽는 정확한 포맷으로 제공(main_runner 합성+stub) ③minimal global plan으로 LANEFOLLOW command 공급(SimLingo `_minimal_global_plan`과 동일). BEV가 모델에 실제 쓰이는지(viz-only 가능성)만 Phase3서 확인 — 안 쓰면 stub, 쓰면 top-down 카메라 스폰.

### Phase 2 (잔여) — ORION 에이전트 인터페이스 해부
- [ ] `orion_stage3_agent.py`가 leaderboard `AutonomousAgent`인지, `sensors()`/`run_step()` 시그니처, **반환이 VehicleControl인지 궤적인지** 확인
- [ ] 카메라 **리그**(개수·위치·intrinsics·해상도) = Bench2Drive 학습 리그 확인 → 반드시 동일하게 스폰(불일치 시 입력이 OOD→garbage)
- [ ] ego state/can-bus/과거프레임(QT-Former 시계열) 요구사항, 제어 주기(B2D=10Hz? 우리=20Hz/0.05s) 확인 → 주기 정합
- 산출물: ORION I/O 명세서(어댑터 설계 입력).

### Phase 3 — 어댑터 작성 `agents/orion_agent.py`
- [ ] `OrionAgent` 클래스, 계약 4개 구현 (SimlingoAgent 구조 재사용: sys.path/cwd/env 처리, 모델 로드, NaN 가드)
- [ ] 입력 매핑: 우리 `_build_input_data`(leaderboard 포맷) → ORION 기대 포맷(멀티캠+ego). 카메라 id/키 정합
- [ ] 출력: **궤적이면** traj→control 컨트롤러(종방향 PID + 횡방향 pure-pursuit/Stanley) 추가; **이미 control이면** 그대로 통과
- [ ] 제어 주기 정합(20Hz), 이미지 전처리(리사이즈/정규화) ORION 규격 맞춤

### Phase 4 — 프레임워크 배선 (최소 수정)
- [ ] `_make_agent`에 `orion` 분기 1줄 + `--agent` choices에 `"orion"` 추가 (main_runner.py:198, :397)
- [ ] 실행 태그(main_runner.py:453)는 `--agent` 값 자동 반영 → 결과파일이 `.orion`으로 구분됨

### Phase 5 — closed-loop 스모크 + 거동 보정
- [ ] `--agent orion`으로 pair1_baseline 정상조건 1런: ORION이 **차선 유지·전진**하는지(garbage/정지/이탈 아닌지) 확인
- [ ] Simlingo에서 겪은 이슈들의 ORION판 점검·보정: 차선 이탈, target/route 입력, 좌표계, 카메라 FOV
- [ ] GIF 녹화(헤드리스+ffmpeg)로 눈으로 검증

### Phase 6 — SOTIF 비교 연구 (본 목적)
- [ ] `--agent orion`으로 4조건(정상·안개·물방울·역광)×4시나리오×N런 = Simlingo와 **동일 틀**. RSS·SOTIF토글·집계·매트릭스 무수정 재사용
- [ ] Simlingo vs ORION 충돌률/FP 매트릭스 비교 → **"RSS 감독이 다른 VLM에도 일반화되나"** 결론

---

## 리스크 & 결정 포인트 요약
1. **최대 난관 = 두 VLM 환경 공존**(Phase1). A(공용 env) 실패 시 B(추론 서버)로. 
2. **Phase0 게이트**(mmdet3d 빌드·가중치·단독추론) 통과 못하면 전체 재검토.
3. **카메라 리그 정합**(Phase2) 필수 — 틀리면 ORION 입력이 OOD라 결과 무의미.
4. 궤적→제어 변환은 ORION이 이미 closed-loop 에이전트라 **내부 처리일 가능성 높음**(확인 후 확정).

## 노력/순서 감각
- Phase 0~2(타당성+인터페이스)=리스크 대부분, 여기 집중. 3~4(어댑터+배선)=인터페이스 확정되면 기계적. 5(보정)=가변. 6(런)=기존과 동일한 시간(컴퓨트).
- **다음 액션**: Phase 0 시작 — ORION clone + orion env + 가중치 + 단독 추론 스모크.
