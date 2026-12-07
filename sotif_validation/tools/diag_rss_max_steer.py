#!/usr/bin/env python
"""Diagnostic for the RSS max-steering-angle defect (2026-12-07 "E1 착수 보류" §4, steps 2-1/2-2).

Reproduces main_runner.run_once's order up to the RSS sensor Listen, without any model:
  world settings as main() -> scenario._initialize_actors() (ego + NPC spawned, no tick)
  -> [read wheels max_steer_angle: A]  -> RssSupervisor(...) (caches ego physics, spawns
  sensor.other.rss, Listen)  -> [read: B, and the supervisor's cached copy: S]
  -> warmup ticks -> N ticks with a FIXED control (throttle, steer) applied directly
  -> [read: C]. Each tick the RSS ego steeringAngle is read from the response and divided by
  -steer[t-1] to get the max steering angle RSS actually used.
Read-only with respect to the harness: imports runner/scenario code, changes nothing.
Optional --tick-before-rss N inserts N world.tick() between spawn and the supervisor (a candidate
fix, for comparison only; the campaign code path is N=0).
Prints one JSON line prefixed 'DIAG ' on stdout. Console errors from the RSS library go to the
same process output; the wrapper counts them.
"""
import argparse
import json
import math
import os
import statistics as st
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "runner"), os.path.join(ROOT, "agents")]
import carla  # noqa: E402
import main_runner as M  # noqa: E402
from rss_supervisor import RssSupervisor  # noqa: E402


def wheels(pc):
    return [round(w.max_steer_angle, 6) for w in pc.wheels]


def ego_sa(resp):
    try:
        for sc in resp.world_model.scenes:
            return float(sc.egoVehicle.state.steeringAngle)
    except Exception:
        pass
    try:
        for s in resp.situation_snapshot.situations:
            return float(s.egoVehicleState.objectState.steeringAngle)
    except Exception:
        pass
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/pair1_intervention_orion.yaml")
    ap.add_argument("--ticks", type=int, default=40)
    ap.add_argument("--steer", type=float, default=0.1)
    ap.add_argument("--throttle", type=float, default=0.3)
    ap.add_argument("--tick-before-rss", type=int, default=0)
    ap.add_argument("--iter", type=int, default=0)
    a = ap.parse_args()
    os.chdir(ROOT)
    cfg = M.load_cfg(a.config)
    client = carla.Client("localhost", int(os.environ.get("CARLA_PORT", 2000)))
    client.set_timeout(120.0)
    world = client.get_world()
    if cfg.common.town not in world.get_map().name:
        world = client.load_world(cfg.common.town)
    s = world.get_settings()
    s.synchronous_mode = True
    s.fixed_delta_seconds = cfg.common.sim.fixed_delta
    s.substepping = True
    s.max_substep_delta_time = cfg.common.sim.max_substep_delta_time
    s.max_substeps = cfg.common.sim.max_substeps
    world.apply_settings(s)
    scn = M.import_class(cfg.scenario_class)(world, cfg)
    ego = scn._initialize_actors()
    for _ in range(a.tick_before_rss):
        world.tick()
    A = wheels(ego.get_physics_control())
    sup = RssSupervisor(world, ego, fault_inject_tick=None, failsafe_brake_pedal=0.3, latch_enabled=True)
    B = wheels(ego.get_physics_control())
    S = wheels(sup.ego_physics)
    out = {"iter": a.iter, "tick_before_rss": a.tick_before_rss, "ego": ego.type_id,
           "wheels_max_steer_A_before_rss": A, "wheels_max_steer_B_after_rss": B,
           "wheels_max_steer_S_supervisor_cached": S}
    ratios, valid, n_resp, n_ego = [], 0, 0, 0
    prev = 0.0
    try:
        for _ in range(cfg.common.sim.warmup_ticks):
            world.tick()
        ego.set_target_velocity(carla.Vector3D(0, 0, 0))
        for t in range(a.ticks):
            ego.apply_control(carla.VehicleControl(throttle=a.throttle, steer=a.steer))
            world.tick()
            sup.fetch_response(t)
            r = sup._resp
            if r is None:
                continue
            n_resp += 1
            valid += bool(r.response_valid)
            sa = ego_sa(r)
            if sa is not None:
                n_ego += 1
                if abs(prev) > 1e-6:
                    ratios.append(sa / -prev)
            prev = ego.get_control().steer
        C = wheels(ego.get_physics_control())
    finally:
        sup.cleanup()
        scn.cleanup()
        for _ in range(2):
            world.tick()
        s.synchronous_mode = False
        s.fixed_delta_seconds = None
        world.apply_settings(s)
    used = st.median(ratios) if ratios else float("nan")
    out.update({"wheels_max_steer_C_after_ticks": C, "responses": n_resp, "valid": valid,
                "ego_state_ticks": n_ego,
                "rss_max_steer_used_rad": used if used == used else None,
                "rss_max_steer_used_deg": math.degrees(used) if used == used else None,
                "expected_deg": max(A) if A else None})
    print("DIAG " + json.dumps(out), flush=True)


if __name__ == "__main__":
    main()
