"""OrionAgent — main_runner에서 ORION(team_code/orion_b2d_agent.OrionAgent)로 가는 브리지.

SimlingoAgent와 동일한 계약을 구현한다:
    run_step(input_data, tick) -> carla.VehicleControl
그래서 RSS 감독자/시나리오/SOTIF 토글/집계는 하나도 안 바뀌고 --agent 로만 스위칭된다.

ORION 쪽 사실(레포 실측):
- `OrionAgent(autonomous_agent.AutonomousAgent)` = Bench2Drive 리더보드 에이전트.
  run_step 이 궤적(ego_fut_preds)을 뽑고 **내부 PIDController가 carla.VehicleControl로 변환**해 반환.
  → 우리 어댑터는 궤적→제어 변환을 따로 만들 필요가 없다.
- 센서: RGB 6개 서라운드(1600x900) + IMU + GNSS + speedometer (+ IS_BENCH2DRIVE 시 bev 512x512).
  LiDAR 없음. main_runner._spawn_agent_sensors 가 rgb/gnss/imu 를 이미 지원하고
  speedometer 는 스킵 후 합성하므로 sensors() 를 그대로 sensor_specs 로 넘길 수 있다.
- tick() 이 읽는 키: 각 CAM_*, 'bev', 'GPS', 'SPEED', 'IMU' + self._route_planner.

여기서 처리하는 ORION 레포의 함정 3가지:
1) IS_BENCH2DRIVE 미설정 시 setup() 이 정의되지 않은 `now` 를 참조해 NameError.
   → import 전에 IS_BENCH2DRIVE=1 설정. 덤으로 sensors() 에 bev 가 포함되어
   tick() 의 무조건적인 input_data['bev'] 접근도 자연히 충족된다.
   (IS_BENCH2DRIVE 이면 save_name = conf.split('+')[-1] 이라 "cfg+ckpt+name" 3토막으로 넘긴다.)
2) run_step 이 self.get_metric_info() 를 호출하는데 클래스에 정의가 없다 → 몽키패치.
3) SAVE_PATH 를 설정하면 mkdir(exist_ok=False) 라 2회차부터 죽는다 → 설정하지 않는다(저장 비활성).

메모리: 7.51B 파라미터. fp16 config(orion_stage3_fp16.py) 사용을 기본값으로 한다
(fp32 는 모델+체크포인트 동시적재가 시스템 RAM 61GB 를 넘겨 OOM 확인됨).
"""
import math
import os
import sys

import carla
import numpy as np


ORION_ROOT = "/home/ubuntu/Orion"
BENCH2DRIVEZOO_PARENT = "/home/ubuntu"                 # Bench2DriveZoo 를 네임스페이스 패키지로
LEADERBOARD = "/home/ubuntu/simlingo/leaderboard"
SCENARIO_RUNNER = "/home/ubuntu/simlingo/scenario_runner"
CARLA_SRC_PYTHONAPI = "/home/ubuntu/carla-src/PythonAPI/carla"

# 에이전트용 설정 = orion_stage3_agent.py(inference_only_pipeline 보유) + fp16 플래그 병합본.
#  - agent 설정만 쓰면 fp32라 모델28GB+ckpt36GB로 OOM(시스템 61GB)
#  - fp16 설정만 쓰면 setup()이 요구하는 inference_only_pipeline 이 없어 AttributeError
# 그래서 fp16 설정에 inference_only_pipeline 블록을 이식한 병합 설정을 쓴다.
DEFAULT_CFG = ORION_ROOT + "/adzoo/orion/configs/orion_stage3_agent_fp16.py"
DEFAULT_CKPT = ORION_ROOT + "/ckpts/Orion.pth"

EARTH_RADIUS_EQUA = 6378137.0


def _ensure_orion_importable():
    """ORION + 리더보드 + Bench2DriveZoo + CARLA PythonAPI 를 sys.path 에 넣는다(멱등).

    Phase 1 에서 의존성 사슬을 실측으로 확인했다:
      leaderboard.autoagents.autonomous_agent -> srunner(scenario_runner)
                                              -> agents.navigation(CARLA PythonAPI)
    CARLA PythonAPI 가 리스트 마지막에 있어야 insert(0,...) 루프 뒤 sys.path 앞쪽에 온다.
    srunner 가 `from agents.navigation...` 로 CARLA 의 진짜 agents 패키지를 찾아야 하기 때문
    (우리 sotif_validation/agents 디렉토리와 이름이 겹친다).
    """
    for p in [ORION_ROOT,
              ORION_ROOT + "/team_code",
              BENCH2DRIVEZOO_PARENT,
              LEADERBOARD,
              SCENARIO_RUNNER,
              CARLA_SRC_PYTHONAPI]:
        if p not in sys.path:
            sys.path.insert(0, p)


def _geo_reference(world):
    """맵 OpenDRIVE 헤더의 lat_0/lon_0. CARLA 타운은 보통 0/0."""
    lat_ref, lon_ref = 0.0, 0.0
    try:
        xodr = world.get_map().to_opendrive()
        i = xodr.find("geoReference")
        if i > 0:
            seg = xodr[i:i + 400]
            for key, name in (("+lat_0=", "lat"), ("+lon_0=", "lon")):
                j = seg.find(key)
                if j > 0:
                    val = float(seg[j + len(key):].split()[0])
                    if name == "lat":
                        lat_ref = val
                    else:
                        lon_ref = val
    except Exception:
        pass
    return lat_ref, lon_ref


def _location_to_gps(lat_ref, lon_ref, location):
    """CARLA 월드좌표 -> (lat, lon, z). 리더보드 route_manipulation 과 동일 공식.

    ORION `_init()` 이 이 변환의 역을 fsolve 로 풀어 lat_ref/lon_ref 를 복원하므로,
    실제 GNSS 센서와 같은 기준계를 쓰도록 맵의 geoReference 를 그대로 사용한다.
    """
    scale = math.cos(lat_ref * math.pi / 180.0)
    mx = scale * lon_ref * math.pi * EARTH_RADIUS_EQUA / 180.0
    my = scale * EARTH_RADIUS_EQUA * math.log(math.tan((90.0 + lat_ref) * math.pi / 360.0))
    mx += location.x
    my -= location.y
    lon = mx * 180.0 / (math.pi * EARTH_RADIUS_EQUA * scale)
    lat = 360.0 * math.atan(math.exp(my / (EARTH_RADIUS_EQUA * scale))) / math.pi - 90.0
    return {"lat": lat, "lon": lon, "z": location.z}


def _straight_global_plan(world, ego_transform):
    """차선을 따라 앞으로 뻗는 전역 플랜 (gps_plan, world_plan).

    ORION `_init()` 은 plan[0] 의 (월드좌표, lat/lon) 쌍으로 기준계를 역산한 뒤
    RoutePlanner 에 gps 플랜을 넣는다. 그 결과인 command_near_xy 가 PID 횡방향
    제어에 쓰이므로(run_step 의 local_command_xy), 플랜은 반드시 진행방향으로
    뻗어 있어야 한다. 우리 시나리오는 직진이므로 lane.next() 로 충분하다.
    """
    from srunner.tests.carla_mocks.agents.navigation.local_planner import RoadOption
    lat_ref, lon_ref = _geo_reference(world)
    cmap = world.get_map()
    wp = cmap.get_waypoint(ego_transform.location, project_to_road=True,
                           lane_type=carla.LaneType.Driving)
    gps_plan, world_plan = [], []
    for d in (10.0, 25.0, 50.0, 100.0, 150.0, 200.0):
        nxt = wp.next(d)
        if not nxt:
            break
        tf = nxt[0].transform
        gps_plan.append((_location_to_gps(lat_ref, lon_ref, tf.location), RoadOption.LANEFOLLOW))
        world_plan.append((tf, RoadOption.LANEFOLLOW))
    if len(world_plan) < 2:
        raise RuntimeError("ORION 전역 플랜 생성 실패 (lane.next() 비었음)")
    return gps_plan, world_plan


class OrionAgent:
    def __init__(self, world, ego, ckpt_path=None, config_path=None,
                 save_path=None, route_label="sotif_run", sotif=None):
        # --- SOTIF 이미지 열화 (SimlingoAgent 와 동일 규약) ---
        from sotif import Droplets                      # agents/ 가 sys.path 에 있음
        self._sotif = sotif or {}
        d = self._sotif.get("droplets", {})
        self._droplets = Droplets(**{k: v for k, v in d.items() if k != "enabled"}) \
            if d.get("enabled") else None

        # --- 함정 1: 모듈 import 전에 env 를 세팅해야 한다 ---
        # orion_b2d_agent 는 IS_BENCH2DRIVE / SAVE_PATH 를 "모듈 로드 시점"에 읽는다.
        # IS_BENCH2DRIVE 를 켜야 setup() 의 `now` NameError 를 피하고 bev 센서가 포함된다.
        # SAVE_PATH 는 켜면 mkdir(exist_ok=False) 로 2회차에 죽으므로 건드리지 않는다.
        os.environ["IS_BENCH2DRIVE"] = "1"
        os.environ.pop("SAVE_PATH", None)

        _ensure_orion_importable()

        # config 의 상대경로('ckpts/pretrain_qformer/')가 유효하려면 cwd 가 ORION 루트여야 한다.
        self._original_cwd = os.getcwd()
        os.chdir(ORION_ROOT)

        cfg = config_path or DEFAULT_CFG
        ckpt = ckpt_path or DEFAULT_CKPT
        for p, what in ((cfg, "config"), (ckpt, "checkpoint")):
            if not os.path.isfile(p):
                raise FileNotFoundError(f"ORION {what} 없음: {p}")

        # --- 함정 4: RoutePlanner 반환 형태 불일치 (ORION 레포 버그) ---
        # Bench2DriveZoo 의 RoutePlanner.run_step 은 노드 1개를 준다:
        #     near_node, near_command = run_step(pos)      (UniAD/VAD 에이전트가 이렇게 씀)
        # 그런데 ORION 의 tick() 은 노드 2개로 언패킹한다:
        #     (_, curr_command), (near_node, near_command) = run_step(pos)
        #   -> TypeError: cannot unpack non-iterable RoadOption object
        # ORION 이 다른 버전의 planner 를 전제로 쓰였다. 우리 시나리오는 전 구간 LANEFOLLOW
        # 직진이라 curr 와 near 를 같은 노드로 돌려주면 의미상 문제가 없다.
        from Bench2DriveZoo.team_code.planner import RoutePlanner as _RP
        if not getattr(_RP, "_sotif_2node_patched", False):
            _orig_run_step = _RP.run_step

            def _run_step_2node(self, gps):
                node = _orig_run_step(self, gps)      # (pos, cmd) 또는 (pos, cmd, pos_world)
                pos, cmd = node[0], node[1]
                # --- 함정 5: command 타입 불일치 ---
                # planner 내부는 RoadOption enum 을 요구하지만(run_step 이 cmd.value 를 씀),
                # ORION 의 command2nohot 은 int 를 요구한다(`if command < 0` → TypeError).
                # 경로에는 enum 을 유지하고 ORION 에 건네는 값만 int 로 바꾼다.
                # (RoadOption.LANEFOLLOW.value == 4 → command2nohot 이 3 을 돌려줌)
                cmd_i = cmd.value if hasattr(cmd, "value") else int(cmd)
                return (pos, cmd_i), (pos, cmd_i)     # (curr, near)

            _RP.run_step = _run_step_2node
            _RP._sotif_2node_patched = True

        # --- 함정 6(Step I-1): 5 m/s 속도캡 ---------------------------------
        # orion_b2d_agent.py:413  `if tick_data['speed']>5: throttle_traj = 0`
        # 속도가 5 m/s 를 넘으면 **스로틀을 0으로 만든다**. Bench2Drive 계열(UniAD/VAD)
        # 공통 설계라 20 m/s 시나리오에서 앞차를 못 따라간다(gap 85→213m 실측).
        # SimLingo 와 속도를 맞추려면 두 가지를 다 풀어야 한다:
        #   ① 캡 자체     → SOTIF_ORION_NO_SPEED_CAP=1
        #   ② 목표속도    → SOTIF_ORION_SPEED_GAIN=g  (캡을 풀어도 모델이 예측한
        #                    변위가 짧으면 desired_speed 가 낮아 여전히 못 따라간다)
        # 캡은 control_pid **밖**에서 걸리므로 control_pid 가 돌려준 스로틀이 곧
        # "캡 이전 값"이다. 그런데 호출자가 metadata['throttle'] 을 제자리에서
        # 덮어쓰므로(orion_b2d_agent.py:422) 여기서 복사해 두어야 한다.
        # 궤적 스케일이 안전한 이유: desired_speed = mean(|Δwp|)*2 로 **선형**이고,
        # 조향각 arctan2(wp[1], wp[0]) 은 **스케일 불변**이다. aim 선택 거리만 함께
        # 늘어나는데, 고속에서 더 멀리 보는 것은 오히려 맞는 방향이다.
        # target(경로 명령점)은 실제 좌표이므로 스케일하지 않는다.
        from Bench2DriveZoo.team_code.pid_controller import PIDController as _PID
        self._PID = _PID
        if not getattr(_PID, "_sotif_speed_patched", False):
            _orig_cp = _PID.control_pid

            def _control_pid_scaled(self, waypoints, speed, target):
                g = float(os.environ.get("SOTIF_ORION_SPEED_GAIN", "1.0"))
                wp = np.asarray(waypoints, dtype=np.float64)
                if g != 1.0:
                    wp = wp * g
                steer, throttle, brake, meta = _orig_cp(self, wp, speed, target)
                _PID._sotif_last = {"throttle": float(throttle),
                                    "brake": float(brake),
                                    "desired_speed": float(meta.get("desired_speed", 0.0))}
                return steer, throttle, brake, meta

            _PID.control_pid = _control_pid_scaled
            _PID._sotif_speed_patched = True

        # --- 함정 7(Step I-1): 프롬프트 주입 ------------------------------
        # ORION 은 VLA(=VLM 백본 + <waypoint_ego> 토큰 → VAE → 궤적)라, 계획 궤적을
        # 만드는 human 지시문에 자연어를 끼워 넣으면 궤적(=행동)에 영향을 줄 수 있다.
        # 지시문은 transforms_3d.LoadAnnoatationCriticalVQATest 가 preprocess() 로
        # 토크나이즈하기 직전에 조립된다. 그 preprocess 심볼을 모듈 네임스페이스에서
        # 감싸, 첫 human 턴 value 뒤에 SOTIF_ORION_PROMPT 를 덧붙인다(레포 무수정).
        # ⚠️ 이 모델은 고정 템플릿으로만 학습됨 → 속도 지시가 먹힐지는 실험으로만 앎.
        _inj = os.environ.get("SOTIF_ORION_PROMPT")
        if _inj:
            import mmcv.datasets.pipelines.transforms_3d as _t3d
            if not getattr(_t3d, "_sotif_prompt_patched", False):
                _orig_pre = _t3d.preprocess
                _plog = {"done": False}

                def _pre_inject(sources, tokenizer, *a, **kw):
                    try:
                        for conv in sources:                 # 대화 목록
                            for turn in conv:
                                if turn.get("from") == "human":
                                    turn["value"] = turn["value"].rstrip() + " " + _inj
                                    break                    # 첫 human 턴만
                        if not _plog["done"]:
                            print(f"[orion] 주입 프롬프트: {_inj!r}", flush=True)
                            _plog["done"] = True
                    except Exception as e:
                        print(f"[orion] 프롬프트 주입 실패: {e}", flush=True)
                    return _orig_pre(sources, tokenizer, *a, **kw)

                _t3d.preprocess = _pre_inject
                _t3d._sotif_prompt_patched = True

        import orion_b2d_agent as _oa
        # 리더보드 AutonomousAgent 규약: __init__(carla_host, carla_port) 후 setup() 별도 호출.
        # (host/port 는 ORION 이 직접 클라이언트를 열지는 않지만 베이스 클래스가 요구한다.)
        self._agent = _oa.OrionAgent(carla_host="localhost",
                                     carla_port=int(os.environ.get("CARLA_PORT", "2000")))

        # --- 함정 2: run_step 이 부르는데 클래스에 없다 ---
        self._agent.get_metric_info = lambda: {}

        # IS_BENCH2DRIVE 이므로 save_name = split('+')[-1] → 3토막으로 넘긴다.
        self._agent.setup(f"{cfg}+{ckpt}+{route_label}")

        # --- 전역 플랜: _init() 이 첫 run_step 에서 이걸 읽어 RoutePlanner 를 만든다 ---
        gps_plan, world_plan = _straight_global_plan(world, ego.get_transform())
        self._agent._global_plan = gps_plan
        self._agent._global_plan_world_coord = world_plan

        # --- 센서: ORION 이 요구하는 것을 그대로 넘긴다 ---
        # main_runner._spawn_agent_sensors 가 rgb/gnss/imu 를 스폰하고 speedometer 는 스킵한다.
        self.sensor_specs = self._agent.sensors()
        self._cam_ids = [s["id"] for s in self.sensor_specs
                         if s["type"] == "sensor.camera.rgb" and s["id"] != "bev"]

        self._world = world
        self._ego = ego

    def run_step(self, input_data, tick):
        d = dict(input_data)

        # --- 함정 3: 키 이름 + 타입 불일치 ---
        # (a) main_runner 는 speedometer 를 'speed' 로 합성하지만 ORION 은 'SPEED' 를 읽는다.
        # (b) Bench2DriveZoo PIDController.control_pid 가 `speed.astype(np.float64)` 를 호출한다
        #     → 파이썬 float 를 넘기면 AttributeError. numpy 스칼라로 감싸서 넘긴다.
        _v = 0.0
        if "speed" in d:
            _fr, _sd = d["speed"]
            _v = _sd["speed"] if isinstance(_sd, dict) else _sd
            if "SPEED" not in d:
                d["SPEED"] = (_fr, {"speed": np.float64(_v)})

        # 센서 워밍업 중 아직 콜백이 안 온 키를 안전하게 채운다(첫 틱 KeyError 방지).
        if "GPS" not in d:
            d["GPS"] = (tick, np.array([0.0, 0.0, 0.0]))
        if "IMU" not in d:
            d["IMU"] = (tick, np.array([0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]))
        if "bev" not in d:
            d["bev"] = (tick, np.zeros((512, 512, 4), np.uint8))

        # 6개 서라운드 카메라 워밍업 레이스 방어: 어떤 카메라 콜백이 아직 안 왔으면
        # (첫 몇 틱에 비결정적으로 발생 → ORION tick() 의 KeyError: 'CAM_BACK_LEFT')
        # 직전 프레임을 재사용하고, 그것도 없으면 검은 프레임으로 채운다.
        if not hasattr(self, "_last_cam"):
            self._last_cam = {}
        for sid in self._cam_ids:
            if sid in d and isinstance(d[sid], tuple):
                self._last_cam[sid] = d[sid]
            elif sid in self._last_cam:
                d[sid] = self._last_cam[sid]
            else:
                d[sid] = (tick, np.zeros((900, 1600, 4), np.uint8))

        # --- SOTIF 열화: 모델이 보기 직전에 6개 서라운드 카메라를 훼손 ---
        if self._sotif and (self._sotif.get("glare", {}).get("enabled")
                            or self._droplets is not None):
            from sotif import degrade_image
            for sid in self._cam_ids:
                if sid in d and isinstance(d[sid], tuple):
                    frame, arr = d[sid]
                    d[sid] = (frame, degrade_image(arr, tick, self._sotif, self._droplets))

        c = self._agent.run_step(d, tick * 0.05)   # 20 Hz 고정 dt (ORION 도 step/20 가정)

        # 모델의 이상 출력이 ego/RSS 로 새어나가지 않도록 가드 (SimlingoAgent 와 동일)
        def _safe(x, lo, hi, default):
            try:
                f = float(x)
            except Exception:
                return default
            if math.isnan(f) or math.isinf(f):
                return default
            return max(lo, min(hi, f))

        steer = _safe(c.steer, -1.0, 1.0, 0.0)
        throttle = _safe(c.throttle, 0.0, 1.0, 0.0)
        brake = _safe(c.brake, 0.0, 1.0, 1.0)
        _m_st, _m_th, _m_br = steer, throttle, brake      # [P0 기록] ORION+PID 출력

        # --- 5 m/s 캡 되돌리기 (SOTIF_ORION_NO_SPEED_CAP=1 일 때만) ---
        # 캡은 "speed>5 이면 throttle=0" 이므로, 캡 이전 스로틀이 양수인데 지금 0 이고
        # 실제 속도가 5 를 넘었다면 그건 캡이 지운 것이다. 그 값을 그대로 복원한다.
        # 브레이크는 건드리지 않는다 — 원본이 캡 **이전에** `throttle>brake 면 brake=0`
        # 을 이미 적용했으므로 스로틀을 되돌려도 둘이 동시에 걸리지 않는다.
        _last = getattr(self._PID, "_sotif_last", None)
        _des = _last["desired_speed"] if _last else float("nan")
        _uncapped = False
        if (os.environ.get("SOTIF_ORION_NO_SPEED_CAP") == "1" and _last
                and throttle == 0.0 and _last["throttle"] > 0.0 and float(_v) > 5.0):
            throttle = min(_last["throttle"], 0.75)
            brake = 0.0
            _uncapped = True
        _g_th, _g_br = throttle, brake                    # [P0 기록] 속도 knob(NOCAP) 후
        # --- 차선 유지 보조 LKA (SOTIF_ORION_LKA=1 일 때만) ---------------
        # ORION+PID 스택엔 차선중앙 복원 기능이 없다(PID 조향이 "더 작은 각"인 ORION
        # 직진을 택해 route 보정을 무시 → 헤딩오차 누적으로 표류). CARLA 맵에서 현재
        # 차선 중앙을 읽어 횡오차·헤딩오차에 비례하는 보정을 ORION 조향에 **더한다**.
        # 스로틀·브레이크(속도·위협반응)는 손대지 않아 속도 분석과 완전 분리된다.
        # ⚠️ 조향이 순수 ORION 이 아니게 되므로 논문에 "기하 LKA 부가"로 명시할 것.
        _lat = _head = 0.0
        _corr, _lks_ok = 0.0, 0                           # [P0 기록] LKA 보정량
        if os.environ.get("SOTIF_ORION_LKA") == "1":
            try:
                tf = self._ego.get_transform()
                wp = self._world.get_map().get_waypoint(
                    tf.location, project_to_road=True,
                    lane_type=carla.LaneType.Driving)
                lt = wp.transform
                rv = lt.get_right_vector()
                dx = tf.location.x - lt.location.x
                dy = tf.location.y - lt.location.y
                _lat = dx * rv.x + dy * rv.y            # +면 ego 가 차선 오른쪽
                _head = math.radians((tf.rotation.yaw - lt.rotation.yaw + 180.0)
                                     % 360.0 - 180.0)   # [-pi,pi]
                # 오른쪽으로 치우치면(+lat) 왼쪽으로(-steer), 헤딩도 같은 규약
                k_lat, k_head = 0.35, 0.55
                corr = -(k_lat * _lat + k_head * _head)
                corr = max(-0.4, min(0.4, corr))
                steer = _safe(steer + corr, -1.0, 1.0, steer)
                _corr, _lks_ok = corr, 1                  # [P0 기록]
            except Exception as e:
                if tick < 3:
                    print(f"[orion] LKA 실패: {e}", flush=True)

        if tick % 5 == 0 or tick < 10:
            _lka = f" lat={_lat:+.2f} head={_head:+.2f}" if os.environ.get("SOTIF_ORION_LKA") == "1" else ""
            print(f"[orion] t={tick:3d} steer={steer:+.3f} thr={throttle:.2f} br={brake:.2f} "
                  f"v={float(_v):.1f} des={_des:.1f}{' UNCAP' if _uncapped else ''}{_lka}",
                  flush=True)
        # [P0 기록] 제어값 계산이 끝난 뒤 값만 남긴다 (반환값에 영향 없음)
        self.sotif_trace = {"model_steer": _m_st, "model_throttle": _m_th, "model_brake": _m_br,
                            "post_gov_throttle": _g_th, "post_gov_brake": _g_br,
                            "lks_corr_steer": _corr, "lks_ok": _lks_ok, "post_lks_steer": steer,
                            "orion_uncapped": int(_uncapped)}
        return carla.VehicleControl(steer=steer, throttle=throttle, brake=brake)

    def cleanup(self):
        try:
            self._agent.destroy()
        except Exception:
            pass
        try:
            os.chdir(self._original_cwd)
        except Exception:
            pass


# [P0 기록 · 연구팀 14차 회신 B-2] 속도·LKA 환경 변수를 런 meta(agent_meta)에 남긴다.
# 제어 동작에는 영향 없음(값을 읽어 기록만 함). import 시점의 환경 = 런 시작 시 환경.
OrionAgent.sotif_meta = {
    "agent": "orion",
    "SOTIF_ORION_NO_SPEED_CAP": os.environ.get("SOTIF_ORION_NO_SPEED_CAP"),
    "SOTIF_ORION_SPEED_GAIN": os.environ.get("SOTIF_ORION_SPEED_GAIN"),
    "SOTIF_ORION_LKA": os.environ.get("SOTIF_ORION_LKA"),
    "SOTIF_ORION_PROMPT": os.environ.get("SOTIF_ORION_PROMPT"),
    "lka_k_lat": 0.35, "lka_k_head": 0.55, "lka_clip": 0.4,
}
