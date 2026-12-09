"""
캠페인 C용: SimLingo + LKS(차선유지) ON, 속도는 원래대로(~20 m/s, governor 없음).
  (기존 파일 무수정 — import 시 simlingo_agent.SimlingoAgent 를 런타임 서브클래스로 교체)

캠페인 A(LKS OFF) 대비 유일한 차이 = LKS ON. 속도·config 그대로.
  LKS = ORION과 동일한 기하 차선중심 보정(k_lat=0.35, k_head=0.55, ±0.4). steer 에만 더함.
  ★ governor 없음 → SimLingo 모델의 native 속도(~20 m/s) 유지.

이 파일을 직접 실행하면 런처로 동작(하단 __main__).
"""
import os, sys, math

_HERE = os.path.dirname(os.path.abspath(__file__))
_D = "/home/ubuntu/simlingo/sotif_validation"
for p in (_HERE, _D, os.path.join(_D, "agents"), os.path.join(_D, "runner")):
    sys.path.insert(0, p)

import carla
import simlingo_agent as _sa

LKA_K_LAT, LKA_K_HEAD, LKA_CLIP = 0.35, 0.55, 0.40
_Base = _sa.SimlingoAgent


class SimlingoLksOnAgent(_Base):
    """SimLingo 원본 + LKS(LKA)만. 속도 미조정(native ~20 m/s)."""

    def run_step(self, input_data, tick):
        ctrl = super().run_step(input_data, tick)
        steer, throttle, brake = ctrl.steer, ctrl.throttle, ctrl.brake
        try:
            tf = self._ego.get_transform()
            wp = self._world.get_map().get_waypoint(
                tf.location, project_to_road=True, lane_type=carla.LaneType.Driving)
            lt = wp.transform; rv = lt.get_right_vector()
            lat = (tf.location.x - lt.location.x) * rv.x + (tf.location.y - lt.location.y) * rv.y
            head = math.radians((tf.rotation.yaw - lt.rotation.yaw + 180.0) % 360.0 - 180.0)
            corr = -(LKA_K_LAT * lat + LKA_K_HEAD * head)
            corr = max(-LKA_CLIP, min(LKA_CLIP, corr))
            steer = max(-1.0, min(1.0, steer + corr))
        except Exception:
            pass
        return carla.VehicleControl(steer=steer, throttle=throttle, brake=brake)


_sa.SimlingoAgent = SimlingoLksOnAgent
print("[lkson] SimLingo → LKS(LKA) ON, 속도 미조정(native ~20 m/s)", flush=True)


if __name__ == "__main__":
    os.chdir(_D)
    passthru = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    import main_runner as M
    sys.argv = ["main_runner.py"] + passthru
    M.main()
