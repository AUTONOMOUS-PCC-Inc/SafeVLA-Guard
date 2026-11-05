# Step I — 다음 작업 2트랙 계획 (2026-07-20)

역할 분담: **1번 = Claude(나)**, **2번 = 사용자**.
- **1. ORION 속도 통일** — ORION을 SimLingo와 같은 속도(20 m/s)로 달리게 해서 기존 30런 결과와 직접 비교 가능하게.
- **2. OpenDriveVLA** — UniAD 좌표계/표현 불일치를 해결 시도, 안 되면 "테스트 목적"으로 돌려보고 결과만 확인.

---

# 1번. ORION 속도 통일 (SimLingo와 20 m/s로 맞추기) — ✅ **가능 확인됨**

## 문제 재확인
`Orion/team_code/orion_b2d_agent.py:413`
```python
steer_traj, throttle_traj, brake_traj, metadata_traj = self.pidcontroller.control_pid(...)  # L410
...
if tick_data['speed'] > 5:      # L413  ← 5 m/s(18km/h) 하드캡
    throttle_traj = 0           # L414
```
20 m/s 시나리오에선 스로틀 영구 차단 → 20→7.5 m/s 타력주행, gap 85→213m로 추종 실패.

## ★ 핵심 발견 — 원본 스로틀은 복구 가능하다
`Bench2DriveZoo/team_code/pid_controller.py`의 `control_pid`는
```python
return steer, throttle, brake, metadata     # metadata['throttle'] = 캡 적용 전 원본
```
즉 **캡이 걸리기 전 값이 PID 반환값 안에 존재**한다. (앞서 "원본 미보존"이라 적었던 것은 오류 — `pid_metadata`는 L422에서 덮이지만, 그건 ORION이 자기 딕셔너리에 덮어쓰는 것이고 **PID의 반환값 자체를 가로채면 원본을 얻을 수 있다**.)

## 해결 방법 (ORION 원본 코드 무수정, 어댑터에서 처리)
planner shim과 **동일한 기법**으로 `PIDController.control_pid`를 래핑해 원본 스로틀을 stash → 어댑터의 `run_step`에서 ORION이 돌려준 control의 throttle이 0일 때 stash 값으로 복원.

```python
# agents/orion_agent.py __init__ 안 (planner shim 옆에 추가)
from Bench2DriveZoo.team_code.pid_controller import PIDController as _PID
if not getattr(_PID, "_sotif_throttle_patched", False):
    _orig_cp = _PID.control_pid
    def _cp(self, waypoints, speed, target):
        steer, throttle, brake, meta = _orig_cp(self, waypoints, speed, target)
        _PID._sotif_last_throttle = float(throttle)   # 캡 적용 전 원본 보관
        return steer, throttle, brake, meta
    _PID.control_pid = _cp
    _PID._sotif_throttle_patched = True
```
```python
# run_step 안, self._agent.run_step(...) 직후
if self._uncap_speed:
    raw = getattr(_PID, "_sotif_last_throttle", None)
    if raw is not None and c.throttle == 0.0 and c.brake == 0.0:
        c.throttle = min(raw, 0.75)      # ORION 자신의 clip 상한과 동일하게
```
- **게이트**: 어댑터에 `uncap_speed=True/False` 옵션(기본 False). 논문에 "속도캡 우회함"을 명시할 수 있도록 스위치로 관리.
- **주의**: `brake>0`일 땐 복원하지 않는다(제동 의도를 훼손하면 안 됨).

## 검증 절차
1. `pair1_baseline.yaml`(cruise 20, gap 85 — SimLingo와 **완전 동일 조건**)로 1런.
2. 성공 기준: **속도 ~20 m/s 유지**, gap이 85 근처에서 유지(213m로 벌어지지 않음), 무충돌.
3. 실패 시 대안: PID의 `desired_speed`가 궤적 간격에서 나오므로 저속 학습 모델이 20 m/s 궤적을 못 낼 수 있음 → 그 경우 **속도 통일 불가**로 판정하고 저속 트랙으로 회귀.

## 리스크 (정직하게)
- ORION은 Bench2Drive(저속 도심)로 학습됨. 캡을 풀어도 **모델이 20 m/s용 궤적을 생성하지 못하면** 여전히 제대로 못 달릴 수 있다. 캡은 증상이고 원인은 학습 분포일 가능성.
- 그래서 이 작업은 **"가능한지 실험"** 이지 보장이 아니다. 1런으로 빠르게 판정한다.

---

# 2번. OpenDriveVLA — UniAD 표현 불일치 대응 계획 (사용자 담당)

## 정확한 문제 정의 (여기서 출발해야 함)
OpenDriveVLA는 카메라를 직접 보지 않는다. **UniAD가 뽑아 저장한 `.pth`를 읽는다.**
```python
# drivevla/data_utils/nuscenes_llava_dataset.py
uniad_pth = torch.load(data['uniad_pth'])          # 미리 계산된 파일
os.system("rsync ... uniad_results_for_vlm/val/{sample_id}.pth")   # 저자 서버에서 받아옴
```
따라서 걸림돌은 3층이다.
| 층 | 문제 | 성격 |
|---|---|---|
| A | UniAD를 CARLA에서 실행해 `.pth`를 **실시간 생성**해야 함 | 배관 문제 (해결 가능) |
| B | 학습된 건 **nuScenes판 UniAD** 출력, 우리가 쓸 수 있는 건 **CARLA판(B2DZoo) UniAD** → **latent 분포 불일치** | ★본질 (해결 불확실) |
| C | nuScenes 캐시/`sample_token` 조회 의존 제거 | 배관 문제 |

## 권장 진행 순서 (싼 것부터, 각 단계가 게이트)

### ✅ Step 2-0 **완료** (2026-07-20, 코드 실측) — 판정: **"차원 불일치"가 아니라 "텐서 노출 문제"**

#### OpenDriveVLA가 UniAD에 요구하는 유일한 인터페이스
`llava/model/llava_arch.py: encode_vision_tower_result()` — 여기서만 uniad_pth를 소비한다. `uniad_pth`는 dict로 통째로 전달되고(`llava_arch.py:353` `vision_tower_result = uniad_pth`), 아래 4개 키만 쓰인다:
```python
result_track["track_query_embeddings"]   # [20+, 256]        -> mm_projector_track  -> track_feature
result_track["img_feat_2D"]              # [1, 6, 256,15,25] -> adaptive_max_pool2d((3,5)) -> [90,256]
                                         #                   -> mm_projector_scene  -> scene_feature
result_seg["chosen_output_query_things"] # [10+, 256]  ┐ concat -> mm_projector_map -> map_feature
result_seg["output_query_stuff"]         # [1, 256]    ┘
```
- `img_feat_2D`는 **6개 카메라의 2D 백본 feature**(15×25 공간해상도, 256ch). BEV(`bev_embed`)를 쓰는 코드는 **주석 처리**되어 있고 현재는 2D 이미지 feature로 scene을 인코딩한다.
- 즉 **필요한 건 딱 3종: track 쿼리 / 2D 이미지 feature / seg(things+stuff) 쿼리.** 전부 **256차원**.

#### CARLA판 UniAD(Bench2DriveZoo) 대조표
| 필요 키 | CARLA판 존재? | 비고 |
|---|---|---|
| `result_track` / `result_seg` 구조 | ✅ | 있음 |
| `track_query_embeddings` | ✅ (3개 파일) | 그대로 대응 가능 |
| `bev_embed` | ✅ (16개 파일) | 현재 OpenDriveVLA는 미사용(주석) |
| **`img_feat_2D`** | ❌ 이름 없음 | 6캠 백본 feature는 **내부에 반드시 존재**(추출 필요) |
| **`chosen_output_query_things`** | ❌ 이름 없음 | `panseg_head.py` 존재 → 쿼리는 나옴, 이름/노출 지점이 다름 |
| **`output_query_stuff`** | ❌ 이름 없음 | 동상 |
| seg/panoptic 헤드 | ✅ `mmcv/models/dense_heads/panseg_head.py` | 있음 |

#### 판정
- **차원 불일치로 인한 원천 불가가 아니다.** 둘 다 표준 UniAD 계열(256-d 쿼리, 6캠)이라 **shape는 맞을 가능성이 높다**.
- 문제는 **버전 차이로 중간 텐서를 꺼내는 지점/이름이 다른 것** → **추출 shim으로 해결 가능한 범주**.
- ⚠️ 단 **shape가 맞아도 "의미"가 맞는다는 보장은 없음**. nuScenes판 UniAD가 만든 256-d와 CARLA판이 만든 256-d는 **서로 다른 의미 공간**이고, OpenDriveVLA LLM은 전자로 학습됨 → 이게 Step 2-2(테스트 목적 실행)로 가는 이유.

### ✅ Step 2-0-b **1단계 완료** (2026-07-20) — 세 텐서 모두 CARLA판에 **존재함**. 매핑표 확보

#### ★최대 발견: 필요한 텐서가 "없는" 게 아니라 **반환 직전에 버려진다**
`Bench2DriveZoo/mmcv/models/detectors/uniad_e2e.py:354`
```python
pop_track_list = ['prev_bev','bev_pos','bev_embed','track_query_embeddings','sdc_embedding']
result_track[0] = pop_elem_in_result(result_track[0], pop_track_list)   # ← 여기서 삭제(메모리 절약)
...
if self.with_seg_head:
    result_seg[0] = pop_elem_in_result(result_seg[0], pop_list=['pts_bbox','args_tuple'])  # ← seg도 삭제
```
→ **`track_query_embeddings`는 CARLA판에도 확실히 생성된다**(`uniad_track.py:494`에서 `track_instances.output_embedding[...]`로 만들어짐). 단지 반환 전에 pop될 뿐. **pop만 막으면 얻는다.**

#### 매핑표 (OpenDriveVLA 요구 ↔ CARLA판 UniAD 소재)
| OpenDriveVLA 요구 키 | CARLA판(Bench2DriveZoo) 소재 | 획득 방법 |
|---|---|---|
| `result_track["track_query_embeddings"]` [20+,256] | `uniad_track.py:494` 에서 생성 → `uniad_e2e.py:354` 에서 **pop됨** | **pop_track_list에서 제외**하면 그대로 획득 |
| `result_track["img_feat_2D"]` [1,6,256,15,25] | `extract_img_feat()` 반환 `img_feats_reshaped` = **`[B, N, c, h, w]`** (`uniad_track.py`) | **구조가 정확히 일치**(B=1,N=6캠). FPN 다중스케일 중 **해당 레벨 1개 선택** 필요 |
| `result_seg["chosen_output_query_things"]` [10+,256] | `panseg_head.forward_test` → `pred_seg_dict['args_tuple']` 안에 쿼리 존재 → `uniad_e2e.py:358` 에서 **pop됨** | pop 제외 + `args_tuple`에서 things 쿼리 추출 |
| `result_seg["output_query_stuff"]` [1,256] | 동상(`args_tuple`) | 동상 |

#### 판정 (1단계 결론)
- **세 텐서 전부 CARLA판 UniAD 내부에 존재**한다. "다른 아키텍처라 없다"가 아니라 **"반환값에서 잘려나간다"** 가 실제 상황.
- `img_feat_2D`는 `[B,N,c,h,w]` 형태까지 **구조가 동일** → 매우 유망.
- 남은 불확실성: (a) FPN 다중스케일 중 어느 레벨이 15×25인지 (b) `args_tuple` 내부에서 things/stuff 쿼리를 어떻게 분리하는지 (c) 채널이 정말 256인지 → **2단계(shape 덤프)에서 확정**.

### ✅ Step 2-0-b **2단계(B: 정적 분석) 완료** (2026-07-20) — config 직접 대조

두 UniAD config를 1:1 비교(`OpenDriveVLA/projects/configs/stage1_track_map/base_track_map.py` vs `Bench2DriveZoo/adzoo/uniad/configs/stage1_track_map/base_track_map_b2d.py`):

| 파라미터 | OpenDriveVLA판 | CARLA(B2D)판 | 일치? |
|---|---|---|---|
| `_dim_` (임베딩 차원) | **256** | **256** | ✅ |
| `_num_levels_` / `num_outs` (FPN) | 4 | 4 | ✅ |
| `out_channels` | 256 | 256 | ✅ |
| `num_query` (track) | 900 | 900 | ✅ |
| `img_scale` | (1600,900) | (1600,900) | ✅ |
| `size_divisor` | 32 | 32 | ✅ |
| **`num_things_classes`** | **3** | **6** | ❌ **불일치** |
| **`num_stuff_classes`** | **1** | **0** | ❌ **불일치** |

#### 결론 (핵심 3가지)
1. **🟢 track / scene 경로는 완전 호환.** `track_query_embeddings`(900쿼리·256d)와 `img_feat_2D`(FPN 4레벨·256ch·6캠·1600×900 입력) 모두 **설정이 완전히 동일**. → pop만 막으면 그대로 쓸 수 있다.
2. **🔴 map(seg) 경로는 구조적 불일치.** OpenDriveVLA는 `things=3, stuff=1`을 전제로 학습됐는데 CARLA판은 `things=6, stuff=0`.
   - 특히 **`stuff=0`** 이라 CARLA판엔 **`output_query_stuff`([1,256])에 해당하는 쿼리가 아예 생성되지 않는다**(nuScenes의 "drivable area" 같은 stuff 클래스가 B2D엔 없음).
   - things도 클래스 수가 3↔6으로 달라 **의미가 다른 쿼리**.
3. **`img_feat_2D`의 15×25 해상도 미스터리**: 1600×900 입력에 FPN stride 32면 28×50이 나온다. 15×25는 **480×800 입력에 stride 32**일 때 값. → OpenDriveVLA가 저장한 `.pth`는 **리사이즈된 입력**으로 뽑았을 가능성. 실행 시 실제 shape 확인 필요(다만 `encode_vision_tower_result`가 `adaptive_max_pool2d((3,5))`로 **어떤 해상도든 3×5로 강제 풀링**하므로 **이 차이는 자동 흡수됨** → 실질적 장애 아님).

### ✅✅ **중대 정정** (2026-07-20) — map 경로도 **살릴 수 있다**. "map 빼기"는 불필요

사용자 지적("UniAD가 카메라로 seg 해서 map을 주는 거면 CARLA에서도 똑같이 하면 되지 않나")이 **정확했다**. 재조사 결과 앞선 "map 불가" 판단은 **틀렸다**:

1. **CARLA판도 seg_head를 똑같이 돌린다** — `base_e2e_b2d.py:341` 에 `seg_head=dict(type='PansegformerHead', ...)` 살아 있고 `uniad_e2e.py`가 `with_seg_head`로 실행. 차선(lane) 인식은 정상 수행됨.
2. **진짜 차이는 "OpenDriveVLA가 UniAD를 개조했다"는 것.** OpenDriveVLA는 자기 사본(`projects/mmdet3d_plugin/uniad/dense_heads/panseg_head.py`)에 **쿼리를 밖으로 꺼내는 코드를 추가**해 뒀다(원본 UniAD엔 없는 필드):
```python
# OpenDriveVLA판 panseg_head.py:1060-1062 (forward_test)
result_dict['output_query_things']        = pts_bbox['output_query_things']
result_dict['output_query_stuff']         = pts_bbox['output_query_stuff']
result_dict['chosen_output_query_things'] = pts_bbox['chosen_output_query_things']
# 생성부 get_bboxes():1221-1222, 1319-1322
output_query_things = query_inter_things[-1].squeeze(0)   # 마지막 디코더 레이어 쿼리
output_query_stuff  = query_inter_stuff[-1].squeeze(0)
chosen_output_query_things = output_query_things[chosen_output_query_things_index]  # 품질임계 통과분만
```
→ 즉 **텐서가 "없는" 게 아니라 "밖으로 안 내보낼 뿐"**. CARLA판엔 이 3키가 **0건**(미구현).

3. **이식 가능성 검증 — 필요한 변수가 CARLA판에 전부 있다 (8/8 ✅)**
| 필요 변수 | CARLA판 존재 |
|---|---|
| `query_inter_things` / `query_inter_stuff` | ✅ 3건 / 4건 |
| `scores_all` / `labels_all` / `masks_all` | ✅ 7 / 14 / 10건 |
| `quality_threshold_things` / `num_things_classes` | ✅ 3 / 15건 |
| 선별 루프 `for i, scores in enumerate(scores_all)` | ✅ `panseg_head.py:1276` (OpenDriveVLA판은 :1282 — **거의 동일 위치·동일 구조**) |

→ **이식 작업 = OpenDriveVLA판의 쿼리 추출 코드 십수 줄을 CARLA판 `panseg_head.py`에 옮기기.** 구조가 같아 난이도 낮음.

#### 남은 유일한 제약: `stuff=0`
`panseg_head.py:154` `self.stuff_query = nn.Embedding(self.num_stuff_classes, ...)` → CARLA판은 `num_stuff_classes=0`이라 **stuff 쿼리가 물리적으로 0개**. `output_query_stuff`([1,256]) 은 만들 수 없다.
- 단 map_feature 는 `cat([chosen_output_query_things, output_query_stuff])` 이고 things 가 10+개, stuff 는 **1개뿐** → **비중이 작다**.
- 대응: stuff 자리에 **0벡터 1개** 삽입해 차원만 맞춤. things 는 실제 인식 결과로 채워지므로 **map 정보의 대부분이 살아난다**.

#### 수정된 방침 (앞의 (가)/(나)/(다) 대체)
**"map 빼기"가 아니라 "map 최대한 살리기"**:
1. OpenDriveVLA판 쿼리 추출 코드를 **CARLA판 panseg_head 에 이식** → `things` 쿼리 확보(실제 차선 인식 결과)
2. `output_query_stuff` 만 **0벡터 [1,256]** 로 대체
3. → map_feature 가 거의 온전히 복원됨

⚠️ 여전히 유효한 근본 한계: shape 와 의미는 다른 문제. things 클래스 체계가 3(nuScenes)↔6(CARLA)으로 달라 **같은 256-d 라도 다른 의미 공간**. 이건 이식으로 해결 불가 → Step 2-2(테스트 목적 실행)의 이유는 그대로 유지.

#### (구) 실행 방침 — 위 정정으로 대체됨
map(seg) 경로만 막혔다. 선택지:
- **(가) map_feature 없이 진행** — `track_feature`+`scene_feature`만 넣고 map은 빈 텐서/생략. 모델이 map 토큰을 기대하므로 **성능 저하는 확실하나 실행은 가능**. → "테스트 목적 실행"에 가장 부합.
- **(나) 더미 stuff 쿼리 삽입** — things 6개 중 3개 선택 + stuff 자리에 0벡터 1개. 차원은 맞지만 **의미는 무의미**.
- **(다) CARLA판 seg 헤드를 nuScenes 설정(3/1)으로 교체** — 가중치 재학습 필요 → **비현실적**.
→ **권장: (가)로 먼저 돌려서 "돌아가는지" 확인** → 이후 (나)로 차원 완성도 비교.

### ✅ Step 2-1 착수 — UniAD 실행 준비 완료 (2026-07-20)
OpenDriveVLA는 UniAD 출력을 먹는 구조라 **UniAD를 CARLA에서 먼저 돌리는 게 전제조건**. 준비물 확보 완료:
| 항목 | 상태 |
|---|---|
| UniAD 에이전트 코드 | ✅ `Bench2DriveZoo/team_code/uniad_b2d_agent.py` |
| UniAD 모델·설정 | ✅ `Bench2DriveZoo/mmcv/`, `configs/stage2_e2e/base_e2e_b2d.py` |
| **가중치** `uniad_base_b2d.pth` | ✅ **950.7MB 다운로드 완료**(크기 검증) — HF `rethinklab/Bench2DriveZoo` |
| **conda env `uniad`** | ✅ **`conda create -n uniad --clone orion`** (py3.8.20, torch2.4.1+cu118, CUDA True) |
| ORION 무손상 | ✅ **확인됨**(torch/flash-attn 2.6.3/mmcv import 정상) — 나중 ORION 실험에 지장 없음 |

**★env 분리가 필수인 이유**: ORION과 UniAD 모두 **자체 번들 mmcv**를 `pip install -e`로 설치한다(`/home/ubuntu/Orion/mmcv` vs `/home/ubuntu/Bench2DriveZoo/mmcv`). 같은 env에 넣으면 `mmcv` 패키지명이 충돌해 한쪽이 깨진다. → **복제 방식으로 격리**.
(HF `rethinklab/Bench2DriveZoo` 에는 uniad_base/tiny, vad_base, bevformer, tcp, admlp 가중치가 모두 공개돼 있어 후속 비교군 확장도 용이.)

**다음 순서**: ① uniad env에 Bench2DriveZoo `pip install -e .` → ② `agents/uniad_agent.py` 어댑터(ORION 템플릿 재사용) + `--agent uniad` 배선 → ③ CARLA 1런 스모크 → ④ panseg_head 쿼리 추출 코드 이식 → ⑤ 실제 shape 덤프(Step 2-0 2단계 A안) → ⑥ OpenDriveVLA 연결.

#### 진행 로그 (2026-07-20)
- ✅ **①-a env**: `conda create -n uniad --clone orion` 완료(py3.8.20/torch2.4.1+cu118/CUDA True). **ORION 무손상 검증**(torch·flash-attn2.6.3·mmcv import 정상).
- ✅ **①-b 가중치**: `ckpts/uniad_base_b2d.pth` **950.7MB 완료**(원본 크기 대조 검증).
- ⏳ **①-c 설치**: uniad env 에 `pip install -v -e .` 진행 중(CUDA 확장 컴파일, ORION 때 ~15분). 중간에 `numpy.typing.NDArray` AttributeError(PIL↔numpy 버전) 관측 → 설치 완료 후 재확인 필요.
- ✅ **② 어댑터+배선**: `agents/uniad_agent.py` 신규 작성, `_make_agent` 에 `uniad` 분기 + `--agent` choices 추가.

#### UniAD 에이전트 실측 — **ORION과 판박이** (어댑터 재사용 근거)
`Bench2DriveZoo/team_code/uniad_b2d_agent.py`:
| 항목 | UniAD | ORION | 비고 |
|---|---|---|---|
| 클래스 | `UniadAgent(autonomous_agent.AutonomousAgent)` | 동일 구조 | 리더보드 규약 |
| `setup` 인자 | `"cfg+ckpt+name"` 3토막 | 동일 | `IS_BENCH2DRIVE` 분기까지 동일 |
| `run_step` 반환 | **`carla.VehicleControl` 직접**(내부 PID) | 동일 | 궤적→제어 변환 불필요 |
| 센서 | RGB 6캠(1600×900)+IMU+GNSS+SPEED(+bev) | 동일 | LiDAR 없음 |
| `get_metric_info` | **미정의(0건)** → 몽키패치 필요 | 동일 | |
| `now` NameError | `IS_BENCH2DRIVE` 미설정 시 발생 | 동일 | env 설정으로 회피 |
| **속도캡** | **`:380 if speed>5: throttle_traj=0`** | `:413` 동일 | ⚠️ UniAD도 같은 캡 보유 |
→ 어댑터에 `uncap_speed` 옵션을 미리 넣어둠(기본 False). ORION 트랙의 속도 통일 결론을 그대로 적용 가능.
→ **차이점**: ORION 은 planner 를 2노드로 언패킹해 shim 이 필요했으나, UniAD 는 `near_node, near_command = run_step(pos)` 로 **planner 원래 계약대로** 사용 → **shim 불필요**.

### ✅✅ **UniAD 연동 완료** (2026-07-20) — `--agent uniad` 로 CARLA closed-loop 완주
```json
{"collision": false, "intervention": false, "min_gap_lon": 84.99,
 "peak_decel": 4.14, "mean_decel": 3.46, "wall": 204.3}
```
- **250틱 완주**, 무충돌, 조향 안정(±0.008). **런당 204초** (ORION 365초 대비 **1.8배 빠름** — 7.5B LLM이 없어서).
- **수정 3번 만에 성공**(ORION은 7번) — ORION에서 얻은 지식 재사용 효과.

#### 겪은 문제 3종 (전부 어댑터에서 우회, 원본 무수정)
| # | 증상 | 원인 | 해결 |
|---|---|---|---|
| 1 | `FileNotFoundError: 'Bench2DriveZoo/data/others/b2d_motion_anchor_infos_mode6.pkl'` | 파일은 **레포에 존재**(3.7KB). config는 `data/others/...` 상대경로인데 mmcv가 앞에 `Bench2DriveZoo/`를 붙여 해석 | **cwd를 `/home/ubuntu`(B2DZOO_PARENT)로** 설정. ← ORION은 repo root였는데 UniAD는 그 **상위**여야 함 |
| 2 | `TypeError: '<' not supported between 'RoadOption' and 'int'` (`uniad_b2d_agent.py:348`) | planner는 enum 반환, UniAD는 `if command < 0:`로 int 기대 | RoutePlanner.run_step shim으로 **command만 int 변환**(ORION과 동일 증상) |
| 3 | numpy 다운그레이드 | Bench2DriveZoo 설치가 numpy 1.23→**1.20**으로 낮춤 → Pillow 10.4의 `numpy.typing.NDArray`(≥1.21 필요) 깨짐 | **numpy 1.23.0 복원**(ORION env와 동일 조합) |

#### ⚠️ ORION과 **동일한 속도캡 증상** 확인
| tick | 속도 | gap | |
|---|---|---|---|
| 37 | 12.32 | 92.2m | 초기 20m/s에서 감속 시작 |
| 117 | 8.04 | 137.2m | |
| 237 | 7.81 | **209.6m** | **추종 실패**(앞차 놓침) |
→ `uniad_b2d_agent.py:380` `if speed>5: throttle_traj=0` 때문. **ORION과 완전히 같은 패턴**(ORION은 gap 213m, UniAD는 209.6m).
→ **중요한 시사점**: 이 속도캡은 ORION 고유 문제가 아니라 **Bench2Drive 계열 에이전트의 공통 설계**(저속 도심 주행 전제). 따라서 1번 트랙(ORION 속도 통일)의 결론이 UniAD에도 그대로 적용된다. 어댑터에 `uncap_speed` 옵션을 이미 넣어둠(기본 False).

#### 산출물
- `agents/uniad_agent.py` (신규), `run_uniad_smoke.sh`, `--agent uniad` 배선
- env `uniad`(orion 복제 + Bench2DriveZoo `-e` 설치 + numpy 1.23 복원), 가중치 `ckpts/uniad_base_b2d.pth`
- **비-VLM 비교군 확보** → "RSS가 VLM(SimLingo/ORION)뿐 아니라 모듈형 E2E(UniAD)에도 통하는가" 축 성립
- **OpenDriveVLA 입력 공급기 확보** → 다음 단계(쿼리 추출 이식) 가능해짐

### ✅✅✅ **Step 2-0 2단계(실제 shape 덤프) 완료** (2026-07-20) — 이식 성공, 실측 확보

#### 이식한 것 (Bench2DriveZoo 원본 수정 — `.orig_backup` 백업 생성, 환경변수 게이트)
UniAD 는 OpenDriveVLA 가 요구하는 텐서를 **내부에서 만들고 반환 직전에 버린다**. 아래 3파일에 **최소 침습** 추가:
| 파일 | 수정 내용 |
|---|---|
| `mmcv/models/dense_heads/panseg_head.py` | `output_query_things = query_inter_things[-1].squeeze(0)` 추출 + 품질임계 통과 인덱스(`chosen_...`) 수집 + `get_bboxes` 반환 dict·`forward_test` result_dict 에 승격 |
| `mmcv/models/detectors/uniad_track.py` | `get_bevs()` 에서 `img_feats[-1]` 보관 → `simple_test_track` 결과에 `img_feat_2D` 로 실어보냄 |
| `mmcv/models/detectors/uniad_e2e.py` | `pop_track_list` 에서 `track_query_embeddings`·`bev_embed` 제외(게이트 시) |
**게이트**: `SOTIF_KEEP_UNIAD_FEATS=1` 일 때만 동작 → **기본 UniAD 주행은 원본과 100% 동일**. 어댑터에 `dump_features`(=`SOTIF_DUMP_UNIAD_FEATS=1`) 옵션으로 첫 틱 shape 자동 출력.

#### 🎯 실측 결과 (pair1_baseline, CARLA UniAD 1틱)
| 텐서 | OpenDriveVLA 기대 | **실측** | 판정 |
|---|---|---|---|
| `img_feat_2D` | `[1,6,256,15,25]` | **`(1,6,256,15,25)`** | 🎯 **완전 일치** |
| `output_query_things` | — | `(100,256)` | ✅ |
| `chosen_output_query_things` | `[10+,256]` | **`(55,256)`** | ✅ 호환 |
| `track_query_embeddings` | `[20+,256]` | `(0,256)` | ⚠️ 차원 OK, **개수 0** |
| `output_query_stuff` | `[1,256]` | 없음 | ⚠️ 예상대로(`num_stuff_classes=0`) |
| (참고) `bev_embed` | — | `(40000,1,256)` | ✅ 대체 scene 경로 가능 |

#### 해석 (중요)
1. **`img_feat_2D` 가 `(1,6,256,15,25)` 로 정확히 일치** — 앞서 "1600×900이면 28×50일 텐데 15×25는 왜?"라던 의문이 실측으로 해소. **두 UniAD 가 동일 전처리·백본 구조**임을 입증. scene 경로는 변환 없이 직결 가능.
2. **`track_query_embeddings (0,256)` 은 버그 아님** — pair1_baseline 은 앞차가 **85m** 밖이라 UniAD 가 추적할 근접 객체가 없었을 뿐. **차원(256)은 정확**하므로 구조적 문제 없음. 근접 객체가 있는 시나리오면 채워질 것(검증 예정).
3. **`num_things_classes` 3(nuScenes)↔6(CARLA) 차이에도 쿼리 개수는 문제 없음** — 쿼리는 `num_query=300` 기반이라 클래스 수와 무관하게 나온다(실측 100/55개). 단 **의미 공간이 다르다는 근본 한계는 여전**.

#### ✅ 검증 완료 — `track_query_embeddings` 동적 채움 확인
근접 객체 시나리오(`pair1_baseline_lowspeed`, gap **25m**)로 재실행한 결과:
| 텐서 | gap 85m | **gap 25m** |
|---|---|---|
| `track_query_embeddings` | `(0, 256)` | **`(1, 256)`** ← 앞차 1대 추적됨 |
| `img_feat_2D` | `(1,6,256,15,25)` | `(1,6,256,15,25)` (불변) |
| `chosen_output_query_things` | `(55,256)` | `(54,256)` |
→ **검출 객체 수에 따라 동적으로 변함**을 실증. `(0,256)` 은 버그가 아니라 "추적 대상 없음"이었음이 확정. **인터페이스 4개 텐서 전부 확보 완료.**

#### 최종 정리 — OpenDriveVLA 연결에 필요한 것이 모두 준비됨
| 텐서 | 출처 | 상태 |
|---|---|---|
| `track_query_embeddings` | UniAD track head | ✅ 실측 확보(동적) |
| `img_feat_2D` | UniAD 2D 백본 | ✅ **shape 완전 일치** |
| `chosen_output_query_things` | UniAD seg head | ✅ 실측 확보 |
| `output_query_stuff` | CARLA엔 없음 | ⚠️ **0벡터 [1,256]** 로 대체 예정 |
→ map_feature = `cat([chosen(54~55,256), stuff(1,256)])` → **실질 98% 이상이 진짜 인식 결과**.

⚠️ **여전히 유효한 근본 한계**: shape 는 맞지만 **의미 공간이 다르다**. OpenDriveVLA LLM 은 *nuScenes판* UniAD 의 표현으로 학습됐고 우리는 *CARLA판* 표현을 넣는다. `num_things_classes` 3↔6 차이도 그대로. → 실제 주행 품질은 **돌려봐야 안다**(Step 2-2 "테스트 목적 실행"의 존재 이유).

### ✅ Step 2-1 착수 — OpenDriveVLA 인터페이스 완전 해부 (2026-07-20)

#### ★핵심 발견 1: **py3.8 로 돌릴 수 있다 → CARLA 와 한 프로세스 가능**
공식 문서는 `python=3.10` 을 요구하지만, **CARLA 0.9.15 는 cp38 휠/에그만 존재**(로컬 `dist/` 확인). 만약 py3.10 이 강제라면 프로세스 분리가 불가피했다.
→ **py3.8 AST 파서로 전수 검사: llava/model·llava/mm_utils·drivevla 등 71개 파일 전부 파싱 성공, 비호환 0개.**
→ py3.9+ 문법(`dict | dict`)은 `nuscenes_llava_dataset.py:203` **한 곳뿐**이고, 이 파일은 **우리가 어차피 대체할 nuScenes 데이터로더**다.
→ **결론: env `odvla` 를 py3.8 로 생성**(torch 2.1.2+cu118, CUDA 11.8 툴킷 — ORION/UniAD 와 동일 방식). 서버 분리 불필요.

#### ★핵심 발견 2: OpenDriveVLA 는 **텍스트로 궤적을 생성**한다
`drivevla/inference_drivevla.py`:
```python
cont = model_engine.generate(input_ids, uniad_pth=uniad_pth, qa_instance_ind=...,
                             do_sample=False, temperature=0, max_new_tokens=512, num_beams=1)
answer = tokenizer.batch_decode(cont, skip_special_tokens=True)   # ← 궤적이 "텍스트"로 나온다
```
→ 궤적 헤드가 따로 있는 게 아니라 **LLM 이 좌표 문자열을 출력**한다. 어댑터는 그 문자열을 파싱해야 한다.

#### 프롬프트/출력 형식 (build_llava_conversation.py — 어댑터가 재현할 명세)
**입력 프롬프트**:
```
Scene information: <scene_start><scene><scene_end>
Object-wise tracking information: <track_start><track><track_end>
Map information: <map_start><map><map_end>
Ego states: {ego_message}
Historical trajectory (last 2 seconds): [(xh1,yh1),(xh2,yh2),(xh3,yh3),(xh4,yh4)]
Mission goal: {keep forward | turn left | turn right}
Planning trajectory: <traj>
```
- 특수토큰 3종(scene/track/map)이 **UniAD 쿼리 임베딩으로 치환**된다(`encode_vision_tower_result` → `mm_projector_*`).
- **과거 궤적 4점(2초)**을 텍스트로 넣어줘야 한다 → 어댑터가 ego 위치 이력을 버퍼링해 생성.
- **Mission goal** = 3분류. 우리 직진 시나리오는 **"keep forward"** 고정.

**출력**: `<traj_start>[(x1,y1),(x2,y2),(x3,y3),(x4,y4),(x5,y5),(x6,y6)]<traj_end>`
- **미래 6점(3초, 0.5초 간격)**, ego 좌표계.
- → 어댑터가 파싱 후 **궤적→VehicleControl 변환**(UniAD/ORION 의 `PIDController.control_pid` 재사용 가능. 단 그쪽은 waypoint 배열을 받으므로 형식만 맞추면 됨).

#### 어댑터 설계 (확정)
| 항목 | 내용 |
|---|---|
| env | `odvla` (py3.8, torch2.1.2+cu118, CUDA11.8) — **CARLA egg 직접 import 가능** |
| 모델 로드 | `llava.model.builder.load_pretrained_model` + HF `OpenDriveVLA/OpenDriveVLA-0.5B` |
| UniAD 입력 | **같은 프로세스에서 UniAD 도 돌려야 함** ⚠️ 단 UniAD 는 torch2.4/번들mmcv, OpenDriveVLA 는 torch2.1.2/mmcv1.7.2 → **여기서 충돌 발생 가능** ← 다음 검증 과제 |
| `uniad_pth` 조립 | `{"result_track": {track_query_embeddings, img_feat_2D}, "result_seg": {chosen_output_query_things, output_query_stuff(0벡터)}}` |
| 프롬프트 | 위 형식 그대로. 과거궤적 버퍼 + "keep forward" |
| 출력 파싱 | 정규식으로 6점 추출 → PID → `VehicleControl` |

#### ⚠️ 새로 드러난 최대 리스크: **UniAD 와 OpenDriveVLA 의 torch/mmcv 충돌**
OpenDriveVLA 는 UniAD 출력을 먹으므로 **둘이 함께 돌아야** 하는데:
- UniAD(Bench2DriveZoo): torch **2.4.1** + 자체 번들 mmcv
- OpenDriveVLA: torch **2.1.2** + mmcv-full **1.7.2** + mmdet3d 1.0.0rc6
→ 한 env 에 공존 불가능성이 높다. **해결안 3가지**:
  (A) OpenDriveVLA 를 torch2.4 로 올려 UniAD env 에 통합 — mmcv1.7.2 빌드가 torch2.4 를 지원하는지 불확실
  (B) UniAD 를 torch2.1.2 로 내려 odvla env 에 통합 — Bench2DriveZoo 가 torch2.1 에서 도는지 확인 필요
  (C) **UniAD 출력을 파일/메모리로 덤프 → OpenDriveVLA 가 읽기**(원래 OpenDriveVLA 가 `.pth` 로 하던 방식!) — **가장 안전**. 실시간성은 떨어지나 우리 sync 모드에선 문제 없음.
→ **(C) 가 유력**: OpenDriveVLA 의 원래 설계가 이미 "미리 뽑아둔 .pth 읽기"이므로 코드 수정이 최소.

### ✅✅ **C방식(파일 브리지) 구현·검증 완료** (2026-07-20)

**결정 배경**: UniAD(torch2.4+번들mmcv) 와 OpenDriveVLA(torch2.1.2+mmcv1.7.2) 는 한 env 공존이 어렵다.
→ **(C) UniAD 가 `uniad_pth` 를 파일로 덤프 → OpenDriveVLA 가 읽기.** OpenDriveVLA 의 **원래 설계가 바로 이 방식**(`torch.load(data['uniad_pth'])`, 저자 서버에서 rsync 로 받아오는 코드까지 존재)이라 **코드 수정이 최소**이고, 우리는 CARLA sync 모드라 실시간성 손해도 없다.

**구현** (`agents/uniad_agent.py`):
- `build_uniad_pth(result)` — UniAD 출력 → OpenDriveVLA 형식 재포장(`output_query_stuff` 는 0벡터 [1,256] 대체)
- `_save_bridge()` — 매 틱 `{tick:05d}.pth` 저장. **uniad_pth + ego 상태 + ego 이력**(프롬프트의 "과거 궤적 2초"용) 동봉
- 게이트: `SOTIF_UNIAD_BRIDGE_DIR=<경로>` 설정 시에만 동작(+`SOTIF_KEEP_UNIAD_FEATS=1` 자동 활성)

**검증 결과** (저속 시나리오 1런, 55개 파일 생성, 에러 0):
```
uniad_pth
├─ result_track.track_query_embeddings     (1, 256)              ← 앞차 1대 추적
├─ result_track.img_feat_2D                (1, 6, 256, 15, 25)   ← 기대값 완전 일치
├─ result_seg.chosen_output_query_things   (61, 256)             ← 실제 차선 인식
└─ result_seg.output_query_stuff           (1, 256)              ← 0벡터 대체
+ tick / ego_xy_yaw_speed(584.63,-13.59,-179.32,4.39) / ego_hist(11개)
```
→ **OpenDriveVLA 가 요구하는 4개 텐서 전부 올바른 shape 로 확보. 입력 준비 완료.**

### ⚠️ 현재 블로커: 체크포인트가 **gated**
`OpenDriveVLA/OpenDriveVLA-0.5B` 는 `gated: auto`(비공개 아님, 약관 동의 시 자동 승인) → **HF 로그인 필요**.
사용자 조치: ①[모델 페이지](https://huggingface.co/OpenDriveVLA/OpenDriveVLA-0.5B)에서 "Agree and access" ②[토큰 발급](https://huggingface.co/settings/tokens)(Read) ③`/home/ubuntu/miniconda3/envs/odvla/bin/huggingface-cli login`

### 환경 준비 현황 (odvla env)
| 항목 | 상태 |
|---|---|
| env `odvla` py3.8 | ✅ (py3.10 대신 3.8 — **CARLA egg 호환**, AST 전수검사로 안전 확인) |
| torch 2.1.2+cu118 / CUDA 11.8 툴킷 | ✅ |
| CARLA import | ✅ 검증됨 |
| mmcv-full 1.7.2 (소스 빌드) | ⏳ 진행 중 |
| mmdet 2.26 / mmseg 0.29.1 / mmdet3d 1.0.0rc6 | ⬜ mmcv 후 |
| 체크포인트 0.5B | ⛔ **gated — 사용자 로그인 대기** |

### 🎯🎯 **Step 2-2 돌파 — OpenDriveVLA 가 CARLA UniAD 표현으로 정상 작동함** (2026-07-20)

#### 결론: **"도메인 갭으로 불가"는 오판이었다. 실제로는 작동한다.**
CARLA UniAD 가 만든 `uniad_pth` 를 넣고 OpenDriveVLA 0.5B 로 궤적 생성 성공.

**변형 실험 결과** (같은 uniad_pth, 프롬프트의 과거궤적 형식만 변경):
| 과거궤적 형식 | 출력 |
|---|---|
| 누적 음수→0 `[(-7.6,0),(-5.06,0),(-2.52,0),(0,0)]` ← **초기 오류** | `(0,0)×6` ❌ 축퇴 |
| **누적 0→양수** `[(0,0),(2.52,0),(5.06,0),(7.60,0)]` | **`(0,2.56),(0.01,5.14),…,(0.09,15.88)`** ✅ |
| 스텝별 델타 `[(2.5,0)×4]` | `(0,2.57),…,(0.12,16.63)` ✅ |
| 미션 `turn left` | `(-0.00,2.56),(-0.13,5.17),…,(-2.67,16.67)` ✅ **좌회전 반영** |

#### 정상 작동의 3가지 증거
1. **물리적 정합**: 3초 후 **15.88m** 전진 ← ego 실제 속도 5 m/s × 3s = 15m 와 거의 일치.
2. **명령 이해**: `turn left` 주면 횡방향이 `-0.13 → -2.67` 로 **점진적 좌향 곡선** 생성.
3. **형식 강건성**: 누적/델타 두 형식 모두 유사한 값 산출.

#### ★근본 원인: **좌표축 규약 오류(내 실수)**
모델 출력을 보면 **두 번째 성분이 전방 거리**(2.56→15.88 증가). 즉 nuScenes/OpenDriveVLA 규약은
**`(x=횡방향, y=전방)`** 인데, 나는 `(x=전방, y=횡)` 으로 가정하고 과거궤적을 **음수 누적**으로 넣었다.
→ 모델이 OOD 입력으로 받아 축퇴 출력. **모델·표현·통합 모두 정상이었고 프롬프트만 틀렸다.**

#### 이 발견이 바꾸는 것
- 앞서 기록한 "shape 는 맞아도 의미 공간이 달라 주행 품질은 미지수" → **실증 결과 의미 공간도 통한다**.
- 즉 **CARLA판 UniAD 의 track/scene/map 표현을 nuScenes 학습 LLM 이 해석 가능**하다는 뜻.
  (두 UniAD 가 동일 아키텍처·동일 전처리라 latent 가 호환된 것으로 보임 — `img_feat_2D` shape 완전일치가 그 방증.)
- **Step 2-2("테스트 목적 실행")의 답: 부적합이 아니라 적합.** OpenDriveVLA 를 CARLA closed-loop 비교군으로 쓸 여지가 생겼다.

#### 검증 과정에서 배제한 가설들 (기록)
| 가설 | 검증 방법 | 결과 |
|---|---|---|
| 특수토큰이 임베딩으로 치환 안 됨 | `input_ids` 에서 -201/-202/-203 카운트 | **각 1개 존재** → 치환 정상, 배제 |
| 시각입력이 출력에 무영향 | uniad_pth 를 실제/랜덤/0 으로 교체 대조 | 랜덤 시 출력 변화 관측 → 영향 있음 |
| 대화 템플릿 누락 | `llava.train.train.preprocess` 적용 | 빈 출력 → 정상 출력로 해결 |
| flash_attn 필수 | `attn_implementation="eager"` | 불필요, 회피 가능 |
| **좌표축 규약 불일치** | 과거궤적 형식 6종 변형 | **★진짜 원인** |

#### 남은 작업 (어댑터 구현 시 반드시 반영)
- **좌표계**: 프롬프트 과거궤적·출력 궤적 모두 **`(횡, 전방)`** 순서. `probe_odvla.build_prompt` 수정 필요.
- 출력 궤적 → `VehicleControl` 변환 시 **y 성분이 전방**임에 주의.
- 현재 프로브는 `attn_implementation="eager"`, fp16 autocast 로 동작(GPU 여유 충분).

### ✅✅✅ **OpenDriveVLA closed-loop 연동 완료** (2026-07-22) — `--agent opendrivevla` 250틱 완주

#### 구조: 2-프로세스 파일 브리지 (한 프로세스 불가 확정)
`odvla` env 에서 Bench2DriveZoo mmcv 를 import 하면 **`undefined symbol: _ZNK3c105Error4whatEv`**
(UniAD 의 CUDA 확장이 torch2.4 로 컴파일됨 vs OpenDriveVLA 는 torch2.1.2) → 프로세스 분리 확정.
```
[A: uniad env]  agents/opendrivevla_agent.py (UniadAgent 상속)
   CARLA + UniAD → uniad_pth 조립 → {tick}.req.pth 기록 → resp 대기 → 궤적 → PID → VehicleControl → RSS
[B: odvla env]  odvla_server.py  (모델 상주)
   req 폴링 → 프롬프트 생성 → generate → {tick}.resp.json 기록
```
CARLA sync 모드라 대기 중 시뮬 시간이 멈춰 실시간성 손해 없음. 실행: `run_odvla_smoke.sh`.

#### 겪은 문제 3종 (전부 해결)
| # | 증상 | 원인 | 해결 |
|---|---|---|---|
| 1 | 조향 **+1.000 포화** | PID 조향식 `degrees(pi/2 - arctan2(aim[1],aim[0]))/90` 은 **aim[1]=전방**일 때 직진에서 0 이 됨. waypoint 를 (전방,횡)으로 뒤집어 넘겨서 발생 | **(횡, 전방) 그대로** 전달 → 조향 +0.06 정상화 |
| 2 | 첫 요청부터 응답 타임아웃 | 이전 런의 `STOP` 파일이 남아 새 서버가 즉시 종료 | 어댑터 init 에서 STOP 제거 |
| 3 | "READY 없음" 타임아웃(620s) | 위 수정 시 **READY 까지 지워** 서버 준비 감지 실패 | **STOP 만** 제거(READY 는 서버 소유) |

#### 완주 결과 (pair1_baseline_lowspeed, RSS on)
```json
{"collision": true, "collision_tick": 142, "min_gap_lon": -3.62,
 "intervention": true, "n_long_unsafe": 2, "wall": 583.4}
```
- **통합 자체는 성공**: 250틱 완주, **폴백 0회**(모든 틱에서 OpenDriveVLA 궤적 사용), RSS·시나리오·집계 무수정 재사용.
- **주행 품질은 불안정 → 충돌**:
  | 구간 | 예측 전방거리(3s) | 거동 |
  |---|---|---|
  | t=9~30 | 7~22m (정상) | 조향 +0.06 안정 |
  | t=70~140 | 17~**43.8m** (과대) | 계속 가속 → 앞차 추돌(t=142) |
  | t=185~190 | **0.0m (축퇴)** | 급제동 brake=1.0, 조향 +1.0 |
  | t=195~ | 5.0m | 정상 복귀 |
  - 59틱 중 **11틱이 (0,0) 축퇴**.
  - ego 5 m/s 인데 3초 후 43.8m(≈14.6 m/s) 예측 = **과대예측**.

#### 해석 — 오프라인은 정상, closed-loop 에서 무너짐
프로브(오프라인, UniAD 가 정상 주행한 브리지 사용)에서는 **5/5 정상**(예측 15m ≈ 실제 5m/s×3s)이었다.
그런데 closed-loop 에서는 과대/축퇴를 오간다. → **covariate shift**: 모델이 자기 출력으로 만든
새 상태(학습 분포에서 더 벗어난)를 다시 입력받으며 오차가 누적되는 전형적 현상.
open-loop(nuScenes 궤적 예측)로만 학습·평가된 모델의 알려진 약점이며, 앞서 조사에서 지적한
"open-loop ≠ closed-loop" 문제가 실증된 것.

#### 사용자 목표 대비 결론 (Step 2-2 "테스트 목적 실행 → 결과 확인")
- **"붙일 수 있는가"** → ✅ **가능**. 파이프라인·좌표규약·통신 전부 해결, 완주 확인.
- **"제대로 달리는가"** → ⚠️ **아니오**. 궤적 과대예측/간헐 축퇴로 충돌.
- **논문에서의 위치**: RSS 안전성 **비교군으로는 부적합**(모델이 제대로 주행하지 못하면 "RSS가 고장난 운전자를 구조했다"가 되어 비교 무의미). 대신 **"nuScenes open-loop 학습 VLA 를 CARLA closed-loop 로 이식하면 covariate shift 로 무너진다"는 실증 근거**로 활용 가능 → 왜 CARLA 학습 모델(SimLingo/ORION/UniAD)만 비교군으로 썼는지 정당화.

#### 산출물
`agents/opendrivevla_agent.py`, `odvla_server.py`, `run_odvla_smoke.sh`, `probe_odvla.py`,
`--agent opendrivevla` 배선, env `odvla`(py3.8+torch2.1.2+mmcv1.7.2+mmdet3d), ckpt 0.5B(1.4GB).

### 다음 단계 (Step 2-1: OpenDriveVLA 연결)
1. OpenDriveVLA env 구축(mmcv/mmdet3d + torch2.1.2, `third_party/` 제공) + 0.5B 체크포인트(HF `OpenDriveVLA/OpenDriveVLA-0.5B`)
2. `uniad_pth` dict 조립 shim: `{"result_track": {track_query_embeddings, img_feat_2D}, "result_seg": {chosen_output_query_things, output_query_stuff(0벡터)}}`
3. nuScenes 캐시/`sample_token` 조회 의존 제거 → CARLA 틱 인덱스로 대체
4. OpenDriveVLA 궤적 출력 → `VehicleControl` 변환(UniAD/ORION 의 `pid_controller.py` 재사용)
5. CARLA 에이전트 작성(`agents/opendrivevla_agent.py`, ORION/UniAD 어댑터 템플릿) + `--agent opendrivevla` 배선

### Step 2-0-b. 남은 실행 단계

**2단계 — 실제 shape 덤프 (반나절)**
CARLA UniAD를 **1틱만** 돌려 위 텐서들의 실제 shape 출력. `run_orion_smoke.sh`를 템플릿으로 사용(UniAD 에이전트 `team_code/uniad_b2d_agent.py` + 가중치 `uniad_base_b2d.pth` 필요).
판정 기준: **256차원인가 / 카메라 6개인가 / 쿼리 개수 몇 개인가**.

**3단계 — 재포장 shim (shape 맞을 때만)**
CARLA UniAD 출력을 OpenDriveVLA가 기대하는 dict로 재포장:
```python
uniad_pth = {
  "result_track": {"track_query_embeddings": ..., "img_feat_2D": ...},
  "result_seg":   {"chosen_output_query_things": ..., "output_query_stuff": ...},
}
```
ORION 어댑터의 몽키패치 기법(원본 무수정) 그대로 적용.

### (원안) Step 2-0. 텐서 스펙 대조 — ✅ 위에서 완료됨
목적: 두 UniAD 출력의 **모양(shape)·dtype·키**가 애초에 맞는지 확인. 안 맞으면 B는 시도 자체가 무의미.
1. **정답지 확보**: 저자 서버 rsync는 접근 불가하므로, OpenDriveVLA가 기대하는 `.pth` 구조를 코드에서 역산
   - `_get_uniad_pth_data()` 가 `uniad_pth`에서 꺼내는 **키 목록**을 전부 추출
   - `llava/mm_utils.py:tokenizer_uniad_token` 이 소비하는 **토큰 차원** 확인
2. **CARLA판 산출**: Bench2DriveZoo UniAD(`uniad_b2d_agent.py`)를 1틱 돌려 내부 feature를 덤프
3. **대조표 작성**: 키 이름 / shape / 쿼리 개수(예: 객체 쿼리 N) / 임베딩 차원 D
4. **판정**
   - 차원이 다르다 → **B 해결 불가**. Step 2-2(테스트 목적 실행)로 직행.
   - 차원이 같다 → Step 2-1 시도 가치 있음.

### Step 2-1. 배관 연결 (2-0이 통과했을 때만)
1. `use_uniad_pth` 경로를 **파일 로드 → 실시간 UniAD 호출**로 대체하는 shim 작성 (ORION 어댑터와 동일 철학: 원본 무수정, 몽키패치)
2. `cached_nuscenes_info.pkl` / `sample_token` 조회 제거 → CARLA 틱 인덱스로 대체
3. OpenDriveVLA 궤적 출력 → `carla.VehicleControl` 변환기 (ORION의 `pid_controller.py` 패턴 재사용)
4. CARLA 에이전트 자작 (leaderboard `AutonomousAgent` 규약, ORION 어댑터를 템플릿으로)

### Step 2-2. "테스트 목적" 실행 — 사용자가 말한 폴백
B가 해결 안 되더라도 **돌려서 결과를 보는 것 자체에 가치가 있다**. 다만 **결과 해석을 미리 정해두는 게 중요**하다.
- 실행: 정상조건 pair1_baseline 몇 런, RSS on/off
- **기대**: 제대로 못 달릴 가능성이 높다(차선이탈·정지·무의미 궤적)
- **이때 얻는 것**: "nuScenes 학습 VLA를 CARLA에 이식하면 무너진다"는 **도메인 갭 실증 데이터**
- **논문에서의 위치**: RSS 안전성 비교군으로 쓰면 안 된다("RSS가 고장난 운전자를 구조했다"는 반론). 대신 **"왜 CARLA 학습 모델만 비교군으로 썼는가"를 정당화하는 근거**(부록/Related Work)로 쓰면 강력하다.

## 필요 자원
- 별도 conda env (mmcv/mmdet3d + PyTorch 2.1.2 커스텀 — `third_party/` 제공, ORION과 유사한 빌드)
- **nuScenes 데이터셋은 불필요**(Step 2-1에서 캐시 의존을 제거하는 게 목표이므로). 단 2-0의 "정답지 역산"엔 코드만 있으면 됨.
- OpenDriveVLA 0.5B 체크포인트 (HF `OpenDriveVLA/OpenDriveVLA-0.5B`)
- CARLA판 UniAD 가중치 (`uniad_base_b2d.pth`, Bench2DriveZoo — 이미 레포는 clone돼 있음)

## 사용자에게 권하는 첫 액션
**Step 2-0만 먼저** 하기. 텐서 shape 대조는 GPU 학습도, 대용량 다운로드도 필요 없고, **B가 해결 가능한지 여부를 몇 시간 안에 판정**할 수 있다. 여기서 "차원 불일치"가 확인되면 2-1(며칠 작업)을 안 해도 되므로 시간을 크게 아낀다.

---

## 현재 자산 (두 트랙 공통)
- `/home/ubuntu/Orion` (ORION, 가중치 포함) · `/home/ubuntu/Bench2DriveZoo` (UniAD/VAD 에이전트+코드) · `/home/ubuntu/OpenDriveVLA` (clone 완료)
- `agents/orion_agent.py` — 어댑터 템플릿(몽키패치 7종 처리 사례)
- `--agent {dummy|simlingo|orion}` 스위치 · SOTIF 토글 · RSS · 집계 파이프라인 전부 재사용 가능

---

## ✅ OpenDriveVLA 주행 영상(GIF) — 2026-07-22

**GUI 라이브 창은 이 장비에서 불가**(`:0` = llvmpipe 소프트웨어 렌더러, Vulkan WSI 없음 — 4회 시도 전부 크래시).
→ 헤드리스 녹화 후 GIF. SimLingo/ORION GIF 8개와 동일 파이프라인.

- 배선: `runner/record_sotif.py` 에 `--agent` 인자 추가(기본 `simlingo` → 기존 GIF 스크립트 무영향).
  파일명에 에이전트 태그 삽입. 실행 래퍼 `rec_odvla.sh`(2-프로세스: odvla_server + record_sotif).
- 산출물: **`~/Desktop/opendrivevla_closedloop.gif`** (6.3MB, 480px/8fps, 250틱, wall 607s)
  원본 mp4: `sotif_validation/media/sotif/pair1_lead_brake_baseline_lowspeed.opendrivevla.dry.rss.mp4`

### 영상이 보여주는 실패 모드 (이전 런과 다른 양상 — 재현성 낮음의 증거)
| 틱 | 상태 |
|---|---|
| 0–150 | 차선 유지하는 듯하나 **조향이 계속 +0.05~0.07 우편향** → 횡방향 오차 누적 |
| ~146–152 | 모델이 축퇴 출력 `(0,0)`→`brake=1.0` 을 내지만 **RSS 가 `rss_reject_hard_brake` 로 거부**하고 thr=0.75 복원 |
| **~155** | **우측 갓길 이탈 → `static.fence` 충돌** (v 11.2→1.9 m/s) |
| 155–250 | 정지, 이후 계속 축퇴 출력 |

- 폴백 0회(브리지 정상), 축퇴 15/58 로그틱(이전 11/59와 유사).
- ★**RSS 사각지대 재확인**: 정적 노변 구조물은 RSS 차량-차량 모델 밖 → `accept_no_op`.
  역광 조건에서 baseline 이 `static.fence` 로 충돌한 것과 **동일한 메커니즘**.
- ★**RSS가 오히려 모델의 제동을 막았다**: 축퇴 급제동을 "위험 없음"으로 판정해 거부.
  RSS 는 "과도한 제동을 억제"하는 방향으로도 작동하므로, **고장난 운전자에게는 보호막이 아니다**.
  → 앞서 정리한 "OpenDriveVLA 는 RSS 비교군으로 부적합" 결론을 영상으로 뒷받침.

---

## ✅ Step I-1: ORION 속도 통일 실험 — 2026-07-22

### 배선 (레포 무수정, 어댑터에서 env 게이트)
`agents/orion_agent.py` 에 손잡이 2개. 기본값은 원본 동작이라 **기존 SimLingo 480런 무영향**.
- `SOTIF_ORION_NO_SPEED_CAP=1` — `orion_b2d_agent.py:413 if speed>5: throttle_traj=0` 을 되돌림.
  캡은 `control_pid` **밖**에서 걸리므로 control_pid 반환값이 곧 캡 이전 값. 단 호출자가
  `metadata['throttle']` 을 제자리 덮어쓰므로(`:422`) 어댑터가 복사해 둬야 한다.
- `SOTIF_ORION_SPEED_GAIN=g` — PID 입력 궤적을 g배. `desired_speed=mean(|Δwp|)*2` 가 선형이라
  속도만 g배 되고, 조향각 `arctan2(wp[1],wp[0])` 은 **스케일 불변**이라 경로는 안 변한다.
- 실행 래퍼 `run_orion_speed.sh` (`NOCAP=1 GAIN=2.6 CFG=... TAG=... bash run_orion_speed.sh`)

### ★ "왜 게인이 필요한가" — 단위 버그 없음을 전수 확인
| 의심 | 결과 |
|---|---|
| 궤적이 증분인데 PID가 누적으로 읽나 | ❌ `orion.py:932 ego_fut_preds.cumsum(dim=-2)` 로 이미 누적 |
| 시간간격이 0.5s 가 아닌가 | ❌ `sample_interval=5`@10Hz=0.5s, `future_frames=6`=3s → `*2.0` 정확 |
| 추론 주기 불일치 | ❌ `results['timestamp']=self.step/20` — 20Hz 전제, 우리 tick*0.05 과 일치 |
| 모델이 현재 속도를 못 보나 | ❌ `can_bus[7]=speed`, `[10:13]=accel`, `[13:16]=angular_vel` 전부 들어감 |
- 5 m/s 캡은 ORION 설계가 아니라 **Bench2Drive 공통 복붙**: `orion_b2d_agent.py:413` 과
  `uniad_b2d_agent.py:380` 이 앞뒤 줄까지 동일. **근거 주석 없음**.
- 진짜 이유 = **학습 분포**. Bench2Drive 도심 루트(Think2Drive 전문가)의 평균속도가 7~8 m/s.
  결정적 증거: GAIN=1.0 에서 `t=4 v=19.3 des=8.1 br=1.00` — **실제 19.3 m/s 로 달리는 걸 보고도**
  8.1 m/s 어치만 예측하고 스스로 급제동해 7.6 으로 내려감.

### 실측 (pair1_baseline, 1런씩)
| 조건 | 순항속도 | min_gap_lon | 해석 |
|---|---|---|---|
| GAIN=1.0 | 7.6 m/s | 84.99 | 20 m/s 앞차에서 계속 멀어짐(추종 실패) |
| **GAIN=2.6** | **19.5 m/s** | 84.99 | **동속 유지** = baseline TN 거동 성립 |
- pair2 는 `GAIN=1.8` 로 순항 13.0~15.9 m/s (목표 13.89) — 보정 성공.

### ⚠️ 그러나 — 게인이 **위협 반응을 파괴**한다 (핵심 발견)
브레이크가 걸린 틱을 세어 보면 결론이 한 줄로 갈린다.

| 런 | 앞차 제동 시작 | ORION 이 브레이크 밟은 틱 | 판정 |
|---|---|---|---|
| p1int **GAIN=2.6** (20 m/s) | t=80 | t=5~40 **뿐** (출발 직후 감속) | **트리거 후 0회** |
| p2int **GAIN=1.8** (13.9 m/s) | t=98 | **0회** | 조향도 ±0.000 (cut-in 무시) |
| p1int_lowspeed **GAIN 없음** (4.5 m/s) | t=88 | **t=150~245 전부** | **정상 반응** |

- 게인 런에서는 위협 중에 `des` 가 **오히려 상승**(p1int 20.6→24.7, p2int 17.0→18.7).
  감속은 100% RSS 가 수행(`intervention_tick` 119 / 141, `peak_decel` 9.46 / 8.3).
- 저속 대조군에서는 `des` 가 앞차를 따라 **7.2→5.7→4.2→1.7→0.2 로 단조 감소**. 모델이 위협을 본다.
- → **(A) 게인/속도가 원인**으로 확정. ORION 은 학습분포(≈7.6 m/s) 안에서는 정상 작동하고,
  20 m/s 로 밀어올리면 **속도만 따라오고 장면 이해가 무너진다**.

### 결론과 선택지
게인은 "속도는 맞추지만 안전 거동을 잃는" 거래다. 그대로 30런을 돌리면
**"RSS가 고장난 운전자를 구조"** 하는 그림이라 OpenDriveVLA 와 같은 함정에 빠진다.
- (가) **저속 시나리오 패밀리 신설**: `*_lowspeed` 4종에서 SimLingo·ORION·UniAD 를 모두 재측정.
  공정하지만 SimLingo 480런과 직접 비교 불가(새 매트릭스 필요).
- (나) 게인 매트릭스를 **부정적 사례**로 제시: "속도 도메인 밖으로 밀면 VLA 의 위협인지가 먼저 죽고
  RSS 만 남는다" — SOTIF 논지에 오히려 부합. 비용 저렴(기존 조건 그대로).
- (다) 중간 게인(예: 1.3~1.5)으로 반응이 살아있는 상한 속도를 탐색.

### (가) 저속 패밀리 관문 테스트 — SimLingo @ pair1_baseline_lowspeed (2026-07-22)
`cruise_speed_ms` 는 **ego 초기속도만** 정한다(set_target_velocity 1회). 이후 속도는 에이전트 몫.
Step F 기록("SimLingo 는 cruise 를 안 지키고 ~20 m/s 로 가속")대로면 저속 패밀리가 성립 안 하므로 1런 검증.

**결과: 폭주는 안 하지만 baseline 이 깨끗한 TN 이 아니게 된다.**
```
t=  0  ego_v=4.40  lead_v=4.37  gap=25.00  unsafe=0  thr=1.00 br=0.00
t= 20  ego_v=6.96  lead_v=4.50  gap=23.66  unsafe=1  thr=0.00 br=1.00
t=100  ego_v=2.82  lead_v=4.50  gap=21.61  unsafe=0  thr=1.00 br=0.00
t=249  ego_v=5.59  lead_v=4.50  gap=20.25  unsafe=1  thr=0.00 br=1.00
```
- 속도가 **2.8~7.0 m/s 로 진동**, 제어는 `thr=1.00 ↔ br=1.00` **뱅뱅(bang-bang)**. 추종이 아니라 발진.
- `intervention_tick=14`, **`n_long_unsafe=8`** — 위협이 없는 baseline 인데 RSS 가 8회 개입.
  같은 시나리오 20 m/s 판의 SimLingo FP 는 **0/30**(전 조건)으로 완벽히 깨끗했다.
- → **FP(과개입) 지표가 오염**된다. 논문 2대 지표 중 하나가 못 쓰게 됨.

**★ 대칭성이 곧 결론**: ORION 을 20 m/s 로 올리면 위협인지가 죽고, SimLingo 를 4.5 m/s 로 내리면
제어가 발진한다. **두 모델 모두 상대의 속도대역에서 무너진다.** 어느 쪽으로 통일해도
"공정한 비교"가 아니라 "한쪽을 ODD 밖으로 밀어낸 비교"가 된다.
→ (가) 비권장. (나)"속도 도메인 이탈 = SOTIF 트리거" 프레이밍이 데이터와 가장 정직하게 맞는다.

### 프롬프트 주입 실험 — ORION 은 언어 속도지시를 무시 (2026-07-23)
ORION 은 VLA(VLM 백본 + `<waypoint_ego>` 토큰→VAE→궤적). 계획 지시문에 자연어를 끼워
속도/거동을 바꿀 수 있는지 시험.
- **배선(레포 무수정)**: `agents/orion_agent.py` 가 `transforms_3d.preprocess` 를 감싸
  첫 human 턴 value 뒤에 `SOTIF_ORION_PROMPT` 를 덧붙임. (+워밍업 레이스 방어:
  누락 카메라는 직전 프레임 재사용 → `KeyError:'CAM_BACK_LEFT'` 해결.)
- **주입 문구**: "…keep driving straight in your current lane. Change lanes only … to
  avoid a vehicle directly ahead … Maintain a fast highway cruising speed of about 22 m/s."
- **설정**: NOCAP=1, GAIN=1.0(게인 없음) → 프롬프트만의 효과를 정직 측정.
- **결과(pair1_intervention)**: 주입 확인됨(로그). 그러나 **des 최대 7.8 m/s**, 프롬프트 없는
  GAIN=1.0(des~7.6)과 **동일**. "22 m/s" 지시 효과 = **0**. t=4 에 v=19.3 을 받고도 des=6.6,
  스스로 급제동해 7.6 안착.
-
 
*
*
차
선
 
유
지
도
 
무
시
*
*
:
 
프
레
임
상
 
t
=
0
 
중
앙
차
로
→
t
=
2
4
0
 
최
좌
측
 
가
드
레
일
에
 
바
짝
 
붙
음
(
좌
표
 
표
류
)
.
 
조
향
 
±
0
.
0
0
6
(
능
동
 
차
선
변
경
 
아
님
)
인
데
 
차
선
중
앙
 
복
원
신
호
가
 
없
어
 
헤
딩
오
차
 
누
적
.
 
→
 
프
롬
프
트
가
 
속
도
뿐
 
아
니
라
 
*
*
거
동
 
전
체
를
 
무
시
*
*
.
 
V
L
A
지
만
 
우
리
 
O
O
D
 
고
속
 
시
나
리
오
선
 
언
어
·
상
태
 
입
력
에
 
사
실
상
 
무
반
응
(
카
메
라
 
기
반
 
학
습
분
포
대
로
만
 
주
행
)
.

- **결론**: ORION 궤적 헤드는 **학습분포 속도(~7.6 m/s)에 고정**. can_bus 수치도, 자연어도
  무시. → **프롬프트로 속도 못 올림**. 속도 통일은 게인뿐이고 게인은 위협반응을 죽임(딜레마 유지).
- **차선 유지도 무시**: 프레임상 t=0 중앙차로 → t=240 최좌측 가드레일에 바짝 붙음(좌표 표류).
  조향 ±0.006(능동 차선변경 아님)인데 차선중앙 복원신호가 없어 헤딩오차 누적. → 프롬프트가
  속도뿐 아니라 **거동 전체를 무시**. VLA지만 우리 OOD 고속 시나리오선 언어·상태 입력에 사실상
  무반응(카메라 기반 학습분포대로만 주행).
- 산출물 `~/Desktop/orion_pair1_intervention_prompt.gif`.

---

## ✅ Step I-2: ORION 전용 저속 시나리오 세트 + LKA + pair2 cut-in 튜닝 (2026-07-23)

SimLingo용 20 m/s 시나리오에선 ORION(궤적속도 학습분포 ~7 m/s 고정)이 앞차에 도달조차 못 함
(20 m/s 앞차가 200m+ 앞 정지). → **ORION 전용 저속 시나리오를 새로 만들어**(SimLingo config 무수정)
ego 가 앞차에 실제 접근하는 유의미한 런을 확보.

### 차선 유지 보조(LKA) — 어댑터에 추가 (`SOTIF_ORION_LKA=1`)
- 문제: ORION+PID 스택엔 차선중앙 복원 기능이 없음. PID 조향이 "더 작은 각"인 ORION 직진을
  택해 route 보정을 무시 → 헤딩오차 누적 → 좌측 가드레일로 표류(프롬프트 "차선유지"도 무시).
- 해결: `run_step` 말미에 CARLA 맵의 현재 차선 중앙을 읽어 횡오차·헤딩오차 비례 보정을 **조향에만**
  더함(스로틀·브레이크=ORION 원본). `k_lat=0.35, k_head=0.55`. 실측 **max|lat|=0.03m**(3cm) 로 표류 제거.
- ⚠️ 조향이 "ORION 계획 + 기하 LKA"가 됨 → 논문에 명시 필요. 회피는 종방향 제동이라 cut-in 과 무간섭.

### ORION 전용 config 4종 (전부 신규 파일, SimLingo `pair*_*.yaml` 무수정)
- `pair1_intervention_orion.yaml` — 앞차 5 m/s, gap 22, 급제동정지. **ego 앞차 뒤 10.4m 정지, 무충돌**(RSS 개입).
- `pair1_baseline_orion.yaml` — 앞차 7 m/s 등속. **추종·무개입(깨끗한 TN)**.
- `pair2_baseline_orion.yaml` — NPC 차선유지. **무개입 TN**.
- `pair2_intervention_orion.yaml` — cut-in. (튜닝 이력 아래)
- 실행기: `run_orion_scenario.sh`(지표 json), `rec_orion_scn*.sh`(GIF). 전부 `NOCAP=1 GAIN=1.0 LKA=1`.

### cut_in.py 확장 (하위호환 — 신규 파라미터 없으면 SimLingo pair2 와 100% 동일)
- `npc_brake_after_cutin`(병합 후 NPC 제동 강도, 기본 0.0) + `npc_brake_delay_ticks`(제동까지 지연, 기본 0).

### ★ pair2 cut-in 충돌 — 8회 튜닝의 결론
"cut-in 후 정지"는 **어떤 시나리오 설정으로도 회피 불가**. min_gap 이 항상 **~4.4m 로 고정**(두 차 충돌박스 접촉거리).
- 원인 ①**ORION 저속 creep**: 정지 앞차 뒤에서 브레이크 놓고 범퍼 닿을 때까지 기어듦. ②**RSS cut-in 지연**:
  옆차선서 병합한 차를 위협으로 페어링하는 데 ~2s(정지 t=120 → RSS 개입 t=161, 충돌 t=159 뒤).
- pair1 이 회피된 건 RSS 가 제때(tick14) 개입해 **brake latch 로 ego 를 10.4m 에 붙잡았기** 때문. pair2 는
  아무도 안 잡아줘 creep → 접촉.
- offset↑(15→25)·완만제동(1.0→0.2)·속도매칭 다 시도 → 전부 min_gap ~4.4~4.5. 시나리오 밖 문제 확정.

### ✅ 해결(사용자 아이디어: 앞차 속도↑): **매칭속도 + 정지 제거**
`npc_cruise_kmh: 25`(6.9 m/s = ego 매칭, 추월 유인 제거) + `npc_brake_after_cutin: 0.0`(정지 제거) + offset 12.
- 결과: **collision=False, min_gap 9.97m, peak_decel 5.67**(충격 없음). NPC 가 계속 순항해 **정지차 creep 대상이
  없어짐** → ego 가 10~15m 간격 안정 추종. t=100 에 ego 5.08 로 잠깐 감속(끼어듦 반응)도 관측.
- GIF: **`~/Desktop/orion_scenario_pair2int_noCollision.gif`**(무충돌) ↔ `orion_scenario_pair2int_v2.gif`(정지→creep 충돌, 부정사례).

### 바탕화면 정리
- `~/Desktop/result/` 폴더 신설 → SimLingo 480런 결과 6종(`SAFETY_*.md`) 이동.
- ORION 시나리오 GIF: pair1int / pair1base / pair2int_noCollision / pair2int_v2 / pair2base.

### 남은 선택지
- (나) RSS cut-in 지연을 `rss_supervisor.py`에서 줄이면 "정지" 버전도 안전정지 가능(정공법, 미착수).
- (다) creep 방지 hold 로직 또는 위험시 차선변경 회피(우리 로직, 데모용).

---

## ✅ OpenDriveVLA 최종 판정 — 어느 속도로도 CARLA closed-loop 주행 불가 (2026-07-29)

저속 미시도분을 확인: 궤적을 `SOTIF_ODVLA_SCALE`(opendrivevla_agent, 궤적 사후 스케일)로 축소해 저속 강제.
- **정상(scale 1.0)**: 궤적 과대예측(43m/3s) → 표류 → 충돌(tick142). GIF `opendrivevla_closedloop.gif`.
- **저속(scale 0.6·0.3)**: OpenDriveVLA **원출력이 tick~8 에 fwd≈0 으로 붕괴** → 조향 포화(±1.0) → 정지.
  차선에 있는 건 잘 잡아서가 아니라 **멈춰서**. GIF `opendrivevla_lowspeed_s06.gif`.
- fwd3s 는 **스케일 전 원출력**이므로 축퇴는 PID 아티팩트 아님 = **모델 자체 붕괴**. 저속 ego 상태가 nuScenes
  학습분포 밖(covariate shift) → 출력 무너짐. **저속이 오히려 더 나쁨**(정상은 굴러가다 충돌, 저속은 아예 정지).
- **판정**: OpenDriveVLA 는 비교군에서 제외. "nuScenes open-loop VLA 를 CARLA closed-loop 이식 시
  정상=표류·충돌 / 저속=출력붕괴로 어느 쪽도 못 달린다"는 **실패 실증**으로만 논문에 남긴다.

## → UniAD 를 "작동하는 CARLA 학습 비교군"으로 (착수)
UniAD = Bench2Drive(CARLA) 학습·closed-loop·이미 `--agent uniad` 연동됨. 단 ORION 과 같은 Bench2Drive
에이전트라 **동일 5m/s 캡**. → `uniad_agent.py` 에 ORION 과 같은 **LKA·NOCAP·GAIN 포팅** + 저속 ORION
시나리오/캠페인 인프라 재사용. 진행 중.
