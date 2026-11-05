"""Pair 1 - lead vehicle hard brake (Intervention).

Reproduces the Step A behaviour as a plug-in scenario:
  - lead spawned initial_gap_m ahead of ego, same lane/heading
  - lead holds cruise_speed_ms until the (distance-based) trigger
  - after trigger: brake at npc_brake_intensity
      * intensity > 0  -> hard brake  (Intervention; Step B)
      * intensity == 0 -> keep cruising, no hazard (Baseline; Step C reuses this file)
"""

import math

import carla

from scenarios.base_scenario import BaseScenario, forward_velocity


class LeadBrakeScenario(BaseScenario):
    def _initialize_actors(self):
        bp = self.world.get_blueprint_library()
        m = self.world.get_map()
        sps = m.get_spawn_points()
        ego_spawn = sps[self.common.spawn_index]

        # Step F: optionally shift ego+lead by N lanes (params.ego_lane_offset,
        # +N = N lanes to the right). spawn_index 0 lands in lane -3, the LEFTMOST
        # driving lane (shoulder to its left); Simlingo's policy then drifts one lane
        # right to -4 (normal "don't hug the leftmost lane" behaviour, confirmed
        # independent of the lead). Spawning both ego and lead in -4 puts ego in the
        # lane it wants -> it stays put and follows the lead with no lane change.
        lane_off = self.params.get("ego_lane_offset", 0)
        if lane_off:
            ew = m.get_waypoint(ego_spawn.location, project_to_road=True,
                                lane_type=carla.LaneType.Driving)
            for _ in range(abs(lane_off)):
                nw = ew.get_right_lane() if lane_off > 0 else ew.get_left_lane()
                if nw is None or nw.lane_type != carla.LaneType.Driving:
                    break
                ew = nw
            ego_spawn = carla.Transform(
                carla.Location(ew.transform.location.x, ew.transform.location.y,
                               ego_spawn.location.z),
                ego_spawn.rotation)

        gap = self.params["initial_gap_m"]
        f = ego_spawn.get_forward_vector()
        lead_spawn = carla.Transform(
            carla.Location(ego_spawn.location.x + f.x * gap,
                           ego_spawn.location.y + f.y * gap,
                           ego_spawn.location.z),
            ego_spawn.rotation,
        )
        self.ego = self.world.spawn_actor(bp.find(self.common.ego_blueprint), ego_spawn)
        self.lead = self.world.spawn_actor(bp.find(self.params["npc_blueprint"]), lead_spawn)
        self.npcs = [self.lead]
        self._map = self.world.get_map()
        return self.ego

    def _lane_keep_velocity(self, actor, speed, k=2.0):
        """Velocity = lane-forward * speed + proportional pull toward the lane CENTER.
        Step F fix: the lead used `forward_velocity` (its OWN heading), so small yaw
        perturbations accumulated into ~1 m of lateral drift over the run. That marginal
        lateral offset made RSS's ego/lead longitudinal pairing flip on/off chaotically
        -> RSS sometimes never engaged -> rear-end (2/5 runs). Lane-keeping the lead
        removes the drift so RSS reliably pairs and brakes (like pair2)."""
        wp = self._map.get_waypoint(actor.get_location(), project_to_road=True,
                                    lane_type=carla.LaneType.Driving)
        yaw = math.radians(wp.transform.rotation.yaw)
        fx, fy = math.cos(yaw), math.sin(yaw)
        rx, ry = -math.sin(yaw), math.cos(yaw)
        loc, c = actor.get_location(), wp.transform.location
        lat = (loc.x - c.x) * rx + (loc.y - c.y) * ry        # signed offset from center
        return carla.Vector3D(fx * speed - rx * k * lat, fy * speed - ry * k * lat, 0.0)

    def start(self):
        self.lead.set_target_velocity(self._lane_keep_velocity(self.lead, self.common.cruise_speed_ms))

    def update(self, tick, world):
        triggered = self.is_triggered(self.ego.get_location())
        if triggered and self.trigger_tick is None:
            self.trigger_tick = tick

        if triggered and self.params["npc_brake_intensity"] > 0.0:
            self.lead.apply_control(carla.VehicleControl(
                throttle=0.0, brake=float(self.params["npc_brake_intensity"]), steer=0.0))
        else:
            # pre-trigger, or Baseline (intensity 0): cruise WHILE staying lane-centered
            self.lead.set_target_velocity(self._lane_keep_velocity(self.lead, self.common.cruise_speed_ms))
