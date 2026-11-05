"""OpenDriveVLAAgent — OpenDriveVLA 를 CARLA closed-loop 로 굴리는 어댑터.

구조가 다른 어댑터들과 다른 이유:
  OpenDriveVLA 는 **카메라를 직접 보지 않는다.** UniAD 가 뽑은 쿼리(track/scene/map)를
  먹는 구조라, CARLA 에서 돌리려면 **UniAD 를 먼저 돌려야** 한다. 그런데
  UniAD(torch2.4 컴파일 CUDA 확장) 와 OpenDriveVLA(torch2.1.2) 는 한 프로세스에
  공존할 수 없다(`undefined symbol: _ZNK3c105Error4whatEv` 실측).
  → **2-프로세스 파일 브리지**:
      [A: 이 어댑터 = uniad env]  CARLA + UniAD → uniad_pth 저장 → 궤적 수신 → 제어
      [B: odvla_server.py = odvla env]  상주하며 궤적 생성
  CARLA sync 모드라 응답 대기 중 시뮬 시간이 멈춰 실시간성 손해가 없다.

좌표 규약(실험으로 확정): 프롬프트·출력 모두 **(횡, 전방)** 순서.
  전방을 첫 성분에 넣으면 모델이 (0,0) 축퇴 출력을 낸다.

실행 전제: `odvla_server.py` 가 같은 --bridge-dir 로 먼저 떠 있어야 한다
  (`run_odvla_smoke.sh` 가 자동으로 띄운다).
"""
import json
import math
import os
import time

import carla
import numpy as np

from uniad_agent import UniadAgent, B2DZOO_ROOT   # UniAD 구동부를 그대로 재사용


class OpenDriveVLAAgent(UniadAgent):
    """UniAD 어댑터를 상속해 UniAD 는 그대로 돌리고, 제어만 OpenDriveVLA 궤적으로 대체."""

    def __init__(self, world, ego, bridge_dir=None, wait_timeout=120.0, **kw):
        self._bridge = bridge_dir or os.environ.get("SOTIF_ODVLA_BRIDGE_DIR", "/tmp/odvla_bridge")
        os.makedirs(self._bridge, exist_ok=True)
        # 이전 런이 남긴 STOP 을 지운다. 남아 있으면 새로 띄운 서버가 즉시 종료해
        # 첫 요청부터 응답 타임아웃이 난다(실측).
        # ★READY 는 절대 지우면 안 된다 — 서버가 먼저 떠서 만들어 둔 것을 어댑터가
        #   지워버리면 준비 감지가 영원히 실패한다(실측: "READY 없음" 타임아웃).
        try:
            os.remove(os.path.join(self._bridge, "STOP"))
        except OSError:
            pass
        # UniAD 쪽 텐서 보존 게이트 필수(없으면 pop 되어 사라진다).
        os.environ["SOTIF_KEEP_UNIAD_FEATS"] = "1"
        # 부모의 자체 브리지 저장은 끈다(우리가 req/resp 프로토콜로 직접 관리).
        os.environ.pop("SOTIF_UNIAD_BRIDGE_DIR", None)

        super().__init__(world, ego, **kw)

        self._wait_timeout = float(wait_timeout)
        self._odvla_tick = 0
        self._last_uniad_result = None
        self._last_traj = None
        self._n_fail = 0

        # 서버 준비 대기 (모델 로드에 수십 초 걸린다)
        ready = os.path.join(self._bridge, "READY")
        t0 = time.time()
        while not os.path.exists(ready):
            if time.time() - t0 > 600:
                raise RuntimeError(f"odvla_server READY 없음: {self._bridge}")
            time.sleep(0.5)
        print(f"[odvla] 서버 준비 확인 ({time.time()-t0:.0f}s)", flush=True)

        # UniAD 모델 forward 결과를 가로채 저장 (uniad_pth 조립에 필요)
        _m = getattr(self._agent, "model", None)
        if _m is not None:
            _orig = _m.forward

            def _fwd(*a, **kwargs):
                r = _orig(*a, **kwargs)
                self._last_uniad_result = r
                return r

            _m.forward = _fwd

        # 궤적 → 제어 변환용 PID (UniAD/ORION 과 동일 컨트롤러)
        from Bench2DriveZoo.team_code.pid_controller import PIDController
        self._pid = PIDController()

    # ------------------------------------------------------------------ #

    def _request_traj(self, tick):
        """uniad_pth + ego 이력을 서버에 넘기고 궤적을 받는다."""
        import torch
        if self._last_uniad_result is None:
            return None
        pth = self.build_uniad_pth(self._last_uniad_result, device="cpu")

        req = os.path.join(self._bridge, f"{tick:05d}.req.pth")
        tmp = req + ".tmp"
        torch.save({"uniad_pth": pth,
                    "ego_hist": list(self._ego_hist),
                    "mission": "keep forward"}, tmp)
        os.replace(tmp, req)                       # 원자적 교체(서버의 부분 읽기 방지)

        resp = os.path.join(self._bridge, f"{tick:05d}.resp.json")
        t0 = time.time()
        while not os.path.exists(resp):
            if time.time() - t0 > self._wait_timeout:
                print(f"[odvla] t={tick} 응답 타임아웃", flush=True)
                return None
            time.sleep(0.005)
        try:
            with open(resp) as f:
                d = json.load(f)
            os.remove(resp)
            traj = [(float(a), float(b)) for a, b in d.get("traj", [])]
            return traj if len(traj) >= 4 else None
        except Exception as e:
            print(f"[odvla] 응답 파싱 실패: {e}", flush=True)
            return None

    @staticmethod
    def _to_waypoints(traj):
        """OpenDriveVLA 궤적을 PIDController 입력 형식으로.

        ★PID 는 waypoint 를 **(횡, 전방)** 순서로 기대한다. 조향 공식이
            angle = degrees(pi/2 - arctan2(aim[1], aim[0])) / 90
        인데, 이는 **aim[1](=두 번째 성분)이 전방**일 때 직진에서 angle≈0 이 되는 형태다.
        (전방을 첫 성분에 넣으면 직진인데도 angle≈1 이 되어 조향이 +1.0 으로 포화된다 — 실측)
        OpenDriveVLA 출력이 이미 (횡, 전방)이므로 **그대로** 넘기면 된다.
        """
        return np.array([[lat, fwd] for lat, fwd in traj], dtype=np.float64)

    def run_step(self, input_data, tick):
        # 1) UniAD 를 정상 구동 (부모 구현이 센서 처리·모델 forward 를 수행).
        #    부모는 UniAD 자체 제어를 반환하지만 우리는 버리고 OpenDriveVLA 궤적을 쓴다.
        uniad_control = super().run_step(input_data, tick)

        # 2) OpenDriveVLA 에 궤적 요청
        traj = self._request_traj(self._odvla_tick)
        self._odvla_tick += 1

        if traj is None:
            self._n_fail += 1
            if self._n_fail <= 3:
                print(f"[odvla] t={tick} 궤적 없음 → UniAD 제어로 폴백", flush=True)
            return uniad_control                      # 안전 폴백
        self._last_traj = traj

        # 3) 궤적 → 제어 (PID). speed 는 UniAD 가 쓰는 것과 동일한 소스.
        try:
            wp = self._to_waypoints(traj)
            # 저속 강제(테스트용): 궤적을 SOTIF_ODVLA_SCALE 배. desired_speed=mean(|Δwp|)*2 라
            # 선형으로 속도만 줄고, 조향각 arctan2(aim[1],aim[0]) 은 스케일 불변 → 방향(차선유지
            # 거동)은 그대로. "저속에서도 차선을 못 잡는가" 를 보기 위한 knob. 기본 1.0.
            _scale = float(os.environ.get("SOTIF_ODVLA_SCALE", "1.0"))
            if _scale != 1.0:
                wp = wp * _scale
            speed = np.float64(self._forward_speed())
            target = wp[min(2, len(wp) - 1)]          # 중간 지점을 조향 타깃으로
            steer, throttle, brake, _meta = self._pid.control_pid(wp, speed, target)
            steer = float(np.clip(steer, -1.0, 1.0))
            throttle = float(np.clip(throttle, 0.0, 0.75))
            brake = float(np.clip(brake, 0.0, 1.0))
            if brake < 0.05:
                brake = 0.0
            if throttle > brake:
                brake = 0.0
        except Exception as e:
            print(f"[odvla] PID 실패({e}) → UniAD 제어로 폴백", flush=True)
            return uniad_control

        for v, lo, hi in ((steer, -1, 1), (throttle, 0, 1), (brake, 0, 1)):
            if math.isnan(v) or math.isinf(v):
                return uniad_control

        if tick % 5 == 0 or tick < 10:
            print(f"[odvla] t={tick:3d} steer={steer:+.3f} thr={throttle:.2f} br={brake:.2f} "
                  f"fwd3s={traj[-1][1]:.1f}m", flush=True)
        return carla.VehicleControl(steer=steer, throttle=throttle, brake=brake)

    def _forward_speed(self):
        v = self._ego.get_velocity()
        return (v.x ** 2 + v.y ** 2 + v.z ** 2) ** 0.5

    def cleanup(self):
        try:
            with open(os.path.join(self._bridge, "STOP"), "w") as f:
                f.write("1")                          # 서버 종료 신호
        except Exception:
            pass
        super().cleanup()
