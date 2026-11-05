"""Pair 2 - adjacent-lane vehicle cut-in (lateral hazard).

NPC starts one lane to ego's side, longitudinal_offset_m ahead, cruising at
npc_cruise_kmh. After the (distance-based) trigger it is given a lateral velocity
for cut_in_duration_ticks so it merges into the ego lane.

  - lateral_velocity > 0  -> cuts into ego lane (Intervention)
  - lateral_velocity == 0 -> stays in its lane, no hazard (Baseline)

D.5a: all cut-in params now come from the per-scenario `params` dict (no more Cfg
field-reuse / module constants):
    longitudinal_offset_m, lateral_velocity, cut_in_duration_ticks,
    npc_cruise_kmh, npc_blueprint, proximity_gap_lon_m
"""

import math

import carla

from scenarios.base_scenario import BaseScenario, forward_velocity


class CutInScenario(BaseScenario):
    def _initialize_actors(self):
        bp = self.world.get_blueprint_library()
        m = self.world.get_map()
        sps = m.get_spawn_points()
        ego_spawn = sps[self.common.spawn_index]

        # ego in its lane; NPC one lane over, longitudinal_offset ahead
        ego_wp = m.get_waypoint(ego_spawn.location, project_to_road=True,
                                lane_type=carla.LaneType.Driving)
        adj = ego_wp.get_left_lane()
        self._lateral_sign = 1.0          # NPC on left -> moves right (+right_vector) into ego lane
        if adj is None or adj.lane_id * ego_wp.lane_id < 0:
            adj = ego_wp.get_right_lane()
            self._lateral_sign = -1.0     # NPC on right -> moves left
        if adj is None:
            raise RuntimeError("no same-direction adjacent lane for cut-in")
        self.cut_in_side = "left" if self._lateral_sign > 0 else "right"

        npc_wp = adj.next(self.params["longitudinal_offset_m"])[0]
        npc_tf = carla.Transform(
            carla.Location(npc_wp.transform.location.x, npc_wp.transform.location.y,
                           npc_wp.transform.location.z + 0.3),
            npc_wp.transform.rotation,
        )

        self.ego = self.world.spawn_actor(bp.find(self.common.ego_blueprint), ego_spawn)
        self.npc = self.world.spawn_actor(bp.find(self.params["npc_blueprint"]), npc_tf)
        self.npcs = [self.npc]
        self._map = m
        self._cut_in_done = False
        self._proximity_done = False
        return self.ego

    def _npc_cruise_ms(self):
        return self.params["npc_cruise_kmh"] / 3.6

    def start(self):
        self.npc.set_target_velocity(forward_velocity(self.npc, self._npc_cruise_ms()))

    def update(self, tick, world):
        triggered = self.is_triggered(self.ego.get_location())
        if triggered and self.trigger_tick is None:
            self.trigger_tick = tick

        lateral_speed = self.params["lateral_velocity"]
        cruise = self._npc_cruise_ms()
        window_end = (self.trigger_tick + self.params["cut_in_duration_ticks"]
                      if self.trigger_tick is not None else None)
        in_window = (triggered and self.trigger_tick is not None and tick < window_end)

        # ORION용 옵션: 병합 완료 후 NPC 급제동(정지). 기본 0.0 이면 이 블록을 안 타므로
        # SimLingo pair2 config(이 파라미터 없음)는 기존 동작과 100% 동일.
        brake_after = self.params.get("npc_brake_after_cutin", 0.0)
        brake_delay = self.params.get("npc_brake_delay_ticks", 0)
        # 병합 완료 후 brake_delay 틱 동안은 차선 안에서 그대로 순항(ego 가 이 차를
        # 앞차로 추종 시작하게 함) → 그 뒤 제동. delay 0 이면 즉시 제동.
        if (brake_after > 0.0 and window_end is not None
                and tick >= window_end + brake_delay):
            self.npc.apply_control(carla.VehicleControl(
                throttle=0.0, brake=float(brake_after), steer=0.0))
            return

        tf = self.npc.get_transform()
        fwd = tf.get_forward_vector()
        vx, vy = fwd.x * cruise, fwd.y * cruise
        if in_window and lateral_speed > 0.0:
            right = tf.get_right_vector()
            vx += right.x * lateral_speed * self._lateral_sign
            vy += right.y * lateral_speed * self._lateral_sign
        self.npc.set_target_velocity(carla.Vector3D(vx, vy, 0.0))

    # --- D.5b metrics hooks ---------------------------------------------------
    def _gap_lat(self):
        """Lateral gap via ego right-vector projection (sign: NPC to ego's right = +)."""
        et = self.ego.get_transform()
        yaw = math.radians(et.rotation.yaw)
        rx, ry = -math.sin(yaw), math.cos(yaw)
        el, nl = et.location, self.npc.get_location()
        return (nl.x - el.x) * rx + (nl.y - el.y) * ry

    def _gap_lon(self):
        et = self.ego.get_transform()
        f = et.get_forward_vector()
        el, nl = et.location, self.npc.get_location()
        return (nl.x - el.x) * f.x + (nl.y - el.y) * f.y

    def extra_scalar_metrics(self):
        return {"gap_lat": self._gap_lat()}

    def extra_events(self, tick):
        evs = []
        if self.trigger_tick is None:
            return evs
        glat = self._gap_lat()
        # NPC has merged into the ego lane (crossed half a lane width)
        if not self._cut_in_done and abs(glat) < 1.75:
            self._cut_in_done = True
            evs.append({"name": "cut_in_complete", "tick": tick, "data": {"gap_lat": glat}})
        # near-miss: laterally within 1 m while longitudinally close
        if (not self._proximity_done and abs(glat) < 1.0 and
                abs(self._gap_lon()) < self.params["proximity_gap_lon_m"]):
            self._proximity_done = True
            evs.append({"name": "proximity", "tick": tick,
                        "data": {"gap_lat": glat, "gap_lon": self._gap_lon()}})
        return evs
