"""UniadAgent — main_runner에서 UniAD(Bench2DriveZoo/team_code/uniad_b2d_agent.UniadAgent)로 가는 브리지.

SimlingoAgent / OrionAgent 와 동일한 계약을 구현한다:
    run_step(input_data, tick) -> carla.VehicleControl

역할이 둘이다:
 (1) **비-VLM 비교군** — "RSS 감독이 VLM(SimLingo/ORION)뿐 아니라 모듈형 E2E(UniAD)에도 통하는가".
 (2) **OpenDriveVLA의 입력 공급기** — OpenDriveVLA 는 카메라가 아니라 *UniAD 출력*(track/scene/map 쿼리)을
     먹는 구조라, CARLA 에서 UniAD 를 돌리는 것이 OpenDriveVLA 이식의 전제조건이다.

ORION 어댑터와 거의 동일한 구조인 이유: 둘 다 Bench2Drive 리더보드 에이전트라 인터페이스가 같다.
실측으로 확인한 공통점 —
  - `UniadAgent(autonomous_agent.AutonomousAgent)`, `setup("cfg+ckpt+name")`, `sensors()`,
    `run_step(input_data, timestamp) -> carla.VehicleControl`(내부 PIDController가 궤적→제어 변환), `destroy()`
  - 센서: RGB 6캠(1600x900) + IMU + GNSS + speedometer (+IS_BENCH2DRIVE 시 bev). LiDAR 없음.
  - 같은 함정: `now` NameError / `get_metric_info` 미정의 / `SAVE_PATH` mkdir(exist_ok=False)
  - 같은 속도캡: `uniad_b2d_agent.py:380` `if speed>5: throttle_traj=0`

**env 주의**: ORION 과 UniAD 는 각자 자체 번들 mmcv 를 `pip install -e` 로 설치한다
(`/home/ubuntu/Orion/mmcv` vs `/home/ubuntu/Bench2DriveZoo/mmcv`). 같은 env 에 넣으면 `mmcv`
패키지명이 충돌하므로 **uniad 전용 env(`conda create -n uniad --clone orion`)에서 실행**할 것.
"""
import math
import os
import sys

import carla
import numpy as np


B2DZOO_ROOT = "/home/ubuntu/Bench2DriveZoo"
B2DZOO_PARENT = "/home/ubuntu"                          # Bench2DriveZoo 를 네임스페이스 패키지로
LEADERBOARD = "/home/ubuntu/simlingo/leaderboard"
SCENARIO_RUNNER = "/home/ubuntu/simlingo/scenario_runner"
CARLA_SRC_PYTHONAPI = "/home/ubuntu/carla-src/PythonAPI/carla"

DEFAULT_CFG = B2DZOO_ROOT + "/adzoo/uniad/configs/stage2_e2e/base_e2e_b2d.py"
DEFAULT_CKPT = B2DZOO_ROOT + "/ckpts/uniad_base_b2d.pth"

EARTH_RADIUS_EQUA = 6378137.0


def _ensure_uniad_importable():
    """UniAD + 리더보드 + CARLA PythonAPI 를 sys.path 에 넣는다(멱등).

    ORION 에서 실측한 의존성 사슬과 동일:
      leaderboard.autoagents.autonomous_agent -> srunner(scenario_runner)
                                              -> agents.navigation(CARLA PythonAPI)
    CARLA PythonAPI 가 리스트 마지막이어야 insert(0,...) 루프 뒤 sys.path 앞쪽에 온다
    (srunner 가 CARLA 의 진짜 `agents` 패키지를 찾아야 하며, 우리 sotif_validation/agents 와 이름이 겹친다).
    """
    for p in [B2DZOO_ROOT,
              B2DZOO_ROOT + "/team_code",
              B2DZOO_PARENT,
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
    UniAD `_init()` 이 이 변환의 역을 fsolve 로 풀어 기준계를 복원하므로 맵 geoReference 를 그대로 쓴다."""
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
    UniAD `_init()` 이 plan[0] 의 (월드좌표, lat/lon) 쌍으로 기준계를 역산한 뒤 RoutePlanner 에 넣는다.
    그 결과인 command_near_xy 가 PID 횡방향 제어에 쓰이므로 진행방향으로 뻗어 있어야 한다."""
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
        raise RuntimeError("UniAD 전역 플랜 생성 실패 (lane.next() 비었음)")
    return gps_plan, world_plan


class UniadAgent:
    def __init__(self, world, ego, ckpt_path=None, config_path=None,
                 save_path=None, route_label="sotif_run", sotif=None,
                 uncap_speed=False, dump_features=False):
        # --- SOTIF 이미지 열화 (다른 어댑터와 동일 규약) ---
        from sotif import Droplets                      # agents/ 가 sys.path 에 있음
        self._sotif = sotif or {}
        d = self._sotif.get("droplets", {})
        self._droplets = Droplets(**{k: v for k, v in d.items() if k != "enabled"}) \
            if d.get("enabled") else None
        self._uncap_speed = bool(uncap_speed)
        # dump_features: OpenDriveVLA 가 요구하는 텐서(track/scene/map 쿼리)를 UniAD 가 실제로
        # 내보내는지 + 그 shape 가 무엇인지 첫 틱에 한 번 출력한다. Step 2-0 "실제 shape 덤프"용.
        # 환경변수 SOTIF_DUMP_UNIAD_FEATS=1 로도 켤 수 있다.
        self._dump_features = bool(dump_features) or os.environ.get("SOTIF_DUMP_UNIAD_FEATS") == "1"
        self._dumped = False
        # C방식(파일 브리지): UniAD 출력을 OpenDriveVLA 형식(`uniad_pth`)으로 매 틱 저장한다.
        # OpenDriveVLA 는 원래 설계가 "미리 뽑아둔 .pth 를 읽는 것"이라(rsync 로 받아오는 코드까지 있음)
        # 이 방식이 가장 코드 수정이 적다. torch 2.4(UniAD) vs 2.1.2(OpenDriveVLA) 충돌도 회피된다.
        self._bridge_dir = os.environ.get("SOTIF_UNIAD_BRIDGE_DIR")
        self._bridge_tick = 0
        self._ego_hist = []          # [(x, y, yaw, speed), ...] — 프롬프트의 과거궤적 생성용
        if self._bridge_dir:
            os.makedirs(self._bridge_dir, exist_ok=True)
            os.environ["SOTIF_KEEP_UNIAD_FEATS"] = "1"   # 텐서 보존 게이트 필수
        if self._dump_features:
            # 이식한 보존 게이트를 함께 켠다(안 켜면 텐서가 pop 되어 사라진다).
            os.environ["SOTIF_KEEP_UNIAD_FEATS"] = "1"

        # --- 함정 1: 모듈 import 전에 env 세팅 ---
        # uniad_b2d_agent 는 IS_BENCH2DRIVE / SAVE_PATH 를 모듈 로드 시점에 읽는다.
        # IS_BENCH2DRIVE 를 켜야 setup() 의 `now` NameError 를 피하고 bev 센서가 포함된다.
        # SAVE_PATH 는 켜면 mkdir(exist_ok=False) 로 2회차에 죽으므로 건드리지 않는다.
        os.environ["IS_BENCH2DRIVE"] = "1"
        os.environ.pop("SAVE_PATH", None)

        _ensure_uniad_importable()

        # cwd 는 **B2DZOO_PARENT(/home/ubuntu)** 여야 한다.
        # config 는 상대경로 `data/others/b2d_motion_anchor_infos_mode6.pkl` 를 쓰지만,
        # mmcv 가 plugin_dir 기준으로 앞에 `Bench2DriveZoo/` 를 붙여 해석하므로
        # (실측 에러: "No such file: 'Bench2DriveZoo/data/others/...'")
        # cwd=/home/ubuntu 여야 최종 경로가 맞아떨어진다.
        self._original_cwd = os.getcwd()
        os.chdir(B2DZOO_PARENT)

        cfg = config_path or DEFAULT_CFG
        ckpt = ckpt_path or DEFAULT_CKPT
        for p, what in ((cfg, "config"), (ckpt, "checkpoint")):
            if not os.path.isfile(p):
                raise FileNotFoundError(f"UniAD {what} 없음: {p}")

        # --- 함정 2: command 타입 불일치 (ORION 과 동일 증상) ---
        # planner 내부는 RoadOption enum 을 요구하지만(run_step 이 cmd.value 를 씀),
        # UniAD 의 run_step 은 `if command < 0:` 로 **int** 를 기대한다
        #   -> TypeError: '<' not supported between 'RoadOption' and 'int' (uniad_b2d_agent.py:348)
        # 경로에는 enum 을 유지하고 에이전트에 건네는 값만 int 로 바꾼다.
        # (UniAD 는 ORION 과 달리 노드 1개만 반환받으므로 2노드 shim 은 불필요 — 타입만 변환.)
        from Bench2DriveZoo.team_code.planner import RoutePlanner as _RP
        if not getattr(_RP, "_sotif_cmdint_patched", False):
            _orig_run_step = _RP.run_step

            def _run_step_intcmd(self, gps):
                node = _orig_run_step(self, gps)      # (pos, cmd) 또는 (pos, cmd, pos_world)
                pos, cmd = node[0], node[1]
                cmd_i = cmd.value if hasattr(cmd, "value") else int(cmd)
                return (pos, cmd_i) if len(node) == 2 else (pos, cmd_i, node[2])

            _RP.run_step = _run_step_intcmd
            _RP._sotif_cmdint_patched = True

        import uniad_b2d_agent as _ua
        # 리더보드 AutonomousAgent 규약: __init__(carla_host, carla_port) 후 setup() 별도 호출.
        self._agent = _ua.UniadAgent(carla_host="localhost",
                                     carla_port=int(os.environ.get("CARLA_PORT", "2000")))

        # --- 함정 3: run_step 이 부르는데 클래스에 정의가 없다 ---
        self._agent.get_metric_info = lambda: {}

        # IS_BENCH2DRIVE 이므로 save_name = split('+')[-1] → 3토막으로 넘긴다.
        self._agent.setup(f"{cfg}+{ckpt}+{route_label}")

        # --- 전역 플랜: _init() 이 첫 run_step 에서 이걸 읽어 RoutePlanner 를 만든다 ---
        gps_plan, world_plan = _straight_global_plan(world, ego.get_transform())
        self._agent._global_plan = gps_plan
        self._agent._global_plan_world_coord = world_plan

        # --- 훅: 모델 forward 를 감싸 (a) 첫 틱 shape 출력 (b) uniad_pth 파일 저장 ---
        if self._dump_features or self._bridge_dir:
            _m = getattr(self._agent, "model", None)
            if _m is not None:
                _orig_fwd = _m.forward

                def _fwd(*a, **kw):
                    r = _orig_fwd(*a, **kw)
                    if self._dump_features and not self._dumped:
                        self._dumped = True
                        self._dump_result(r)
                    if self._bridge_dir:
                        self._save_bridge(r)
                    return r

                _m.forward = _fwd

        self.sensor_specs = self._agent.sensors()
        self._cam_ids = [s["id"] for s in self.sensor_specs
                         if s["type"] == "sensor.camera.rgb" and s["id"] != "bev"]

        self._world = world
        self._ego = ego

        # --- 속도 통일: ORION 과 동일한 PIDController 패치(gain + 캡 전 throttle 저장) ---
        # UniAD 도 ORION 과 같은 Bench2DriveZoo PIDController·5m/s 캡(uniad_b2d_agent.py:380)을 쓴다.
        # SOTIF_ORION_* env 를 그대로 재사용(캠페인 인프라 공유). 궤적 g배 → desired_speed 선형 스케일,
        # 조향각은 스케일 불변. 캡은 control_pid 밖에서 걸리므로 캡 전 throttle 을 클래스에 저장해 복원.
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
                _PID._sotif_last = {"throttle": float(throttle), "brake": float(brake),
                                    "desired_speed": float(meta.get("desired_speed", 0.0))}
                return steer, throttle, brake, meta

            _PID.control_pid = _control_pid_scaled
            _PID._sotif_speed_patched = True

    def _forward_speed(self):
        v = self._ego.get_velocity()
        return (v.x ** 2 + v.y ** 2 + v.z ** 2) ** 0.5

    def run_step(self, input_data, tick):
        # ego 이력 기록 — 브리지/서브클래스(OpenDriveVLA)가 프롬프트의 "과거 궤적 2초"를
        # 만들 때 쓴다. 브리지 사용 여부와 무관하게 **항상** 쌓아야 한다.
        try:
            tf = self._ego.get_transform()
            v = self._ego.get_velocity()
            spd = (v.x ** 2 + v.y ** 2 + v.z ** 2) ** 0.5
            self._ego_hist.append((tf.location.x, tf.location.y, tf.rotation.yaw, spd))
            if len(self._ego_hist) > 60:            # 최근 3초분(20Hz)
                self._ego_hist.pop(0)
        except Exception:
            pass

        d = dict(input_data)

        # --- 키/타입 불일치 (ORION 과 동일) ---
        # main_runner 는 speedometer 를 'speed'(소문자)로 합성하지만 UniAD 는 'SPEED' 를 읽고,
        # PIDController.control_pid 가 `speed.astype(np.float64)` 를 호출하므로 numpy 스칼라여야 한다.
        if "SPEED" not in d and "speed" in d:
            _fr, _sd = d["speed"]
            _v = _sd["speed"] if isinstance(_sd, dict) else _sd
            d["SPEED"] = (_fr, {"speed": np.float64(_v)})
        if "GPS" not in d:
            d["GPS"] = (tick, np.array([0.0, 0.0, 0.0]))
        if "IMU" not in d:
            d["IMU"] = (tick, np.array([0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]))
        if "bev" not in d:
            d["bev"] = (tick, np.zeros((512, 512, 4), np.uint8))

        # --- SOTIF 열화: 모델이 보기 직전 6개 서라운드 카메라를 훼손 ---
        if self._sotif and (self._sotif.get("glare", {}).get("enabled")
                            or self._droplets is not None):
            from sotif import degrade_image
            for sid in self._cam_ids:
                if sid in d and isinstance(d[sid], tuple):
                    frame, arr = d[sid]
                    d[sid] = (frame, degrade_image(arr, tick, self._sotif, self._droplets))

        c = self._agent.run_step(d, tick * 0.05)   # 20 Hz 고정 dt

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

        # --- 5 m/s 캡 되돌리기 (SOTIF_ORION_NO_SPEED_CAP=1) — ORION 과 동일 ---
        _v = self._forward_speed()
        _last = getattr(self._PID, "_sotif_last", None)
        _des = _last["desired_speed"] if _last else float("nan")
        _uncapped = False
        if (os.environ.get("SOTIF_ORION_NO_SPEED_CAP") == "1" and _last
                and throttle == 0.0 and _last["throttle"] > 0.0 and _v > 5.0):
            throttle = min(_last["throttle"], 0.75); brake = 0.0; _uncapped = True

        # --- 차선 유지 보조 LKA (SOTIF_ORION_LKA=1) — ORION 과 동일 ---
        _lat = _head = 0.0
        if os.environ.get("SOTIF_ORION_LKA") == "1":
            try:
                tf = self._ego.get_transform()
                wp = self._world.get_map().get_waypoint(
                    tf.location, project_to_road=True, lane_type=carla.LaneType.Driving)
                lt = wp.transform; rv = lt.get_right_vector()
                dx = tf.location.x - lt.location.x; dy = tf.location.y - lt.location.y
                _lat = dx * rv.x + dy * rv.y
                _head = math.radians((tf.rotation.yaw - lt.rotation.yaw + 180.0) % 360.0 - 180.0)
                corr = -(0.35 * _lat + 0.55 * _head)
                steer = _safe(steer + max(-0.4, min(0.4, corr)), -1.0, 1.0, steer)
            except Exception as e:
                if tick < 3:
                    print(f"[uniad] LKA 실패: {e}", flush=True)

        if tick % 5 == 0 or tick < 10:
            _lka = f" lat={_lat:+.2f}" if os.environ.get("SOTIF_ORION_LKA") == "1" else ""
            print(f"[uniad] t={tick:3d} steer={steer:+.3f} thr={throttle:.2f} br={brake:.2f} "
                  f"v={_v:.1f} des={_des:.1f}{' UNCAP' if _uncapped else ''}{_lka}", flush=True)
        return carla.VehicleControl(steer=steer, throttle=throttle, brake=brake)

    def _save_bridge(self, result):
        """C방식 파일 브리지: uniad_pth + ego 상태를 틱별로 저장.

        OpenDriveVLA 는 UniAD 쿼리(uniad_pth)뿐 아니라 프롬프트에 넣을
        **과거 궤적 4점(2초)** 과 **mission goal** 도 필요하다(build_llava_conversation 참조).
        UniAD 런은 CARLA 를 들고 있으므로 ego 위치 이력을 여기서 함께 기록한다.
        """
        import torch
        try:
            tick = getattr(self, "_bridge_tick", 0)
            pth = self.build_uniad_pth(result, device="cpu")
            torch.save({
                "uniad_pth": pth,
                "tick": tick,
                "ego_xy_yaw_speed": self._ego_hist[-1],
                "ego_hist": list(self._ego_hist),   # 최근 3초분(20Hz 기준 60틱)
            }, os.path.join(self._bridge_dir, f"{tick:05d}.pth"))
            self._bridge_tick = tick + 1
        except Exception as e:
            if getattr(self, "_bridge_err_once", False) is False:
                self._bridge_err_once = True
                print(f"[uniad-bridge] 저장 실패(이후 생략): {type(e).__name__} {e}", flush=True)

    @staticmethod
    def build_uniad_pth(result, device="cpu"):
        """UniAD 결과 dict -> OpenDriveVLA 가 기대하는 `uniad_pth` 구조로 재포장.

        OpenDriveVLA `llava_arch.encode_vision_tower_result()` 가 읽는 키만 담는다:
            result_track.track_query_embeddings   [N,256]  -> mm_projector_track
            result_track.img_feat_2D              [1,6,256,H,W] -> mm_projector_scene
            result_seg.chosen_output_query_things [M,256]  ┐ concat -> mm_projector_map
            result_seg.output_query_stuff         [1,256]  ┘

        CARLA판 UniAD 는 `num_stuff_classes=0` 이라 stuff 쿼리가 물리적으로 없다
        (`panseg_head.py` 의 `nn.Embedding(0, ...)`). map_feature 는
        `cat([chosen_things, stuff])` 이고 things 가 50+개, stuff 는 1개뿐이라
        **0벡터 1개로 대체해도 map 정보의 대부분(98%+)이 실제 인식 결과**로 유지된다.
        """
        import torch
        d = result[0] if isinstance(result, (list, tuple)) else result

        def _get(k):
            v = d.get(k, None)
            return v.detach().to(device) if hasattr(v, "detach") else v

        track_q = _get("track_query_embeddings")
        img2d = _get("img_feat_2D")
        chosen = _get("chosen_output_query_things")

        # 차원 추론: 실측상 전부 256. chosen 이 비어도 안전하게 폭을 잡는다.
        dim = 256
        for t in (chosen, track_q):
            if t is not None and hasattr(t, "shape") and len(t.shape) == 2:
                dim = int(t.shape[-1]); break
        ref = chosen if chosen is not None else track_q
        dtype = ref.dtype if hasattr(ref, "dtype") else torch.float32

        stuff = torch.zeros((1, dim), dtype=dtype, device=device)   # CARLA엔 stuff 없음 → 0벡터
        if track_q is None:
            track_q = torch.zeros((0, dim), dtype=dtype, device=device)
        if chosen is None:
            chosen = torch.zeros((0, dim), dtype=dtype, device=device)

        return {
            "result_track": {"track_query_embeddings": track_q, "img_feat_2D": img2d},
            "result_seg": {"chosen_output_query_things": chosen, "output_query_stuff": stuff},
        }

    @staticmethod
    def _dump_result(r):
        """OpenDriveVLA 가 요구하는 4개 텐서가 실제로 나오는지 + shape 를 출력.
        기대치(OpenDriveVLA llava_arch.encode_vision_tower_result 기준):
            track_query_embeddings      [20+, 256]
            img_feat_2D                 [1, 6, 256, H, W]
            chosen_output_query_things  [10+, 256]
            output_query_stuff          [1, 256]   ← CARLA판은 num_stuff_classes=0 이라 없음(0벡터로 대체)
        """
        WANT = ["track_query_embeddings", "img_feat_2D",
                "output_query_things", "chosen_output_query_things",
                "output_query_stuff", "bev_embed"]
        print("\n" + "=" * 72, flush=True)
        print("[DUMP] UniAD → OpenDriveVLA 인터페이스 텐서 실측", flush=True)
        try:
            d = r[0] if isinstance(r, (list, tuple)) else r
            if not isinstance(d, dict):
                print("  결과가 dict 아님:", type(d).__name__, flush=True)
            else:
                for k in WANT:
                    if k in d and d[k] is not None:
                        v = d[k]
                        shp = tuple(v.shape) if hasattr(v, "shape") else type(v).__name__
                        dt = getattr(v, "dtype", "")
                        print(f"  ✅ {k:30s} {str(shp):26s} {dt}", flush=True)
                    else:
                        print(f"  ❌ {k:30s} 없음", flush=True)
                print(f"\n  [전체 키 {len(d)}개] {sorted(d.keys())}", flush=True)
        except Exception as e:
            print("  덤프 실패:", type(e).__name__, e, flush=True)
        print("=" * 72 + "\n", flush=True)

    def cleanup(self):
        try:
            self._agent.destroy()
        except Exception:
            pass
        try:
            os.chdir(self._original_cwd)
        except Exception:
            pass
