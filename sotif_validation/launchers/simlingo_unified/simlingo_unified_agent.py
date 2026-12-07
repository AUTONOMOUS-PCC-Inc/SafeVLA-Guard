"""
=================================================================================
 SimLingo를 ORION 환경과 '동일 조건'으로 통일하는 단일 파라미터/래퍼 파일.
 (기존 코드 무수정 — import 시 simlingo_agent.SimlingoAgent 를 런타임 서브클래스로 교체)
=================================================================================

[통일 파라미터] — ORION 환경 실측/설정에서 도출. 여기 한 곳에서만 관리한다.

  1. EGO 속도 governor
       ORION pair2_baseline 실측(30런): 평균 7.82 m/s, 최고 ~9.5 m/s.
       → TARGET_MS=7.8 (평균 매칭), HARD_MS=9.5 (최고 매칭).
       SimLingo 모델 출력(throttle/brake)을 후처리로 캡. RSS/개입은 별개로 측정.

  2. LKA (차선유지) ON
       ORION orion_agent 와 '동일' 기하 보정: 맵 차선중심 기준 횡·헤딩오차에
       corr = -(0.35*lat + 0.55*head), ±0.4 클립 → steer 에 더함. throttle/brake 불변.

  3. 앞차(NPC) 속도·offset·trigger, town, spawn, 250tick, warmup, delta
       → ORION config(configs/pair2_baseline_orion.yaml 등)로 실행하여 자동 통일.
       (pair2_baseline_orion: npc 14km/h=3.9m/s, offset 12m, trigger 8m, 초기속도 7.0)

  4. RSS on, 결정론 OFF, fresh CARLA, Town06 sync 20Hz
       → 원래부터 양쪽 동일.

[SimLingo에 무의미해 governor로 등가 대체한 ORION 전용 knob]
  - SOTIF_ORION_NO_SPEED_CAP : ORION 내부 5m/s 캡 해제용 → SimLingo엔 그런 캡 없음.
  - SOTIF_ORION_SPEED_GAIN   : ORION 궤적 스케일용 → SimLingo 속도는 governor로 통일.

사용: 이 모듈을 import 하면 즉시 몽키패치가 적용된다(모듈 최하단).
      런처(run_unified.py)가 main_runner/record_sotif 보다 먼저 이걸 import 한다.
"""
import os
import math
import carla
import simlingo_agent as _sa

# ===== 통일 파라미터 (한 곳에서 관리; env로 override 가능) =====
TARGET_MS  = float(os.environ.get("UNI_TARGET_MS", "7.8"))   # ORION 평균 7.82 m/s
HARD_MS    = float(os.environ.get("UNI_HARD_MS",   "9.5"))   # ORION 최고 ~9.5 m/s
LKA_K_LAT  = 0.35
LKA_K_HEAD = 0.55
LKA_CLIP   = 0.40

_BaseSimlingo = _sa.SimlingoAgent   # 원본 클래스 캡처(패치 전)


class SimlingoUnifiedAgent(_BaseSimlingo):
    """SimLingo 원본 + (1)속도 governor + (2)LKA. ORION 환경과 동일화."""

    def run_step(self, input_data, tick):
        ctrl = super().run_step(input_data, tick)        # SimLingo 원본 제어
        steer, throttle, brake = ctrl.steer, ctrl.throttle, ctrl.brake
        _m_st, _m_th, _m_br = steer, throttle, brake      # [P0 기록] 모델 출력

        # 현재 ego 속도
        try:
            v = self._ego.get_velocity()
            spd = math.sqrt(v.x * v.x + v.y * v.y + v.z * v.z)
        except Exception:
            spd = 0.0

        # --- (1) 속도 governor: ORION 속도대로 캡 ---
        if spd > HARD_MS:
            throttle = 0.0
            brake = max(brake, 0.4)
        elif spd > TARGET_MS:
            throttle = 0.0            # coast down (throttle 차단)
        _g_th, _g_br = throttle, brake                    # [P0 기록] governor 후

        # --- (2) LKA: ORION과 동일 기하 보정 (steer에만) ---
        _corr, _lks_ok = 0.0, 0                           # [P0 기록] LKA 보정량
        try:
            tf = self._ego.get_transform()
            wp = self._world.get_map().get_waypoint(
                tf.location, project_to_road=True, lane_type=carla.LaneType.Driving)
            lt = wp.transform
            rv = lt.get_right_vector()
            lat = (tf.location.x - lt.location.x) * rv.x + (tf.location.y - lt.location.y) * rv.y
            head = math.radians((tf.rotation.yaw - lt.rotation.yaw + 180.0) % 360.0 - 180.0)
            corr = -(LKA_K_LAT * lat + LKA_K_HEAD * head)
            corr = max(-LKA_CLIP, min(LKA_CLIP, corr))
            steer = max(-1.0, min(1.0, steer + corr))
            _corr, _lks_ok = corr, 1                      # [P0 기록]
        except Exception:
            pass

        # [P0 기록] 제어값 계산이 끝난 뒤 값만 남긴다 (반환값에 영향 없음)
        self.sotif_trace = {"model_steer": _m_st, "model_throttle": _m_th, "model_brake": _m_br,
                            "post_gov_throttle": _g_th, "post_gov_brake": _g_br,
                            "lks_corr_steer": _corr, "lks_ok": _lks_ok, "post_lks_steer": steer}
        return carla.VehicleControl(steer=steer, throttle=throttle, brake=brake)


# ===== 몽키패치: import 만으로 적용 (기존 파일 무수정) =====
SimlingoUnifiedAgent.sotif_meta = {"launcher": "simlingo_unified", "governor_target_ms": TARGET_MS,
                                   "governor_hard_ms": HARD_MS, "lka_k_lat": LKA_K_LAT,
                                   "lka_k_head": LKA_K_HEAD, "lka_clip": LKA_CLIP}   # [P0 기록]
_sa.SimlingoAgent = SimlingoUnifiedAgent
print("[unified] SimLingo → ORION환경 통일 적용: "
      "governor(TARGET=%.1f HARD=%.1f m/s) + LKA(k_lat=%.2f k_head=%.2f)"
      % (TARGET_MS, HARD_MS, LKA_K_LAT, LKA_K_HEAD), flush=True)
