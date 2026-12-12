"""Main runner: load map once, run a plug-in scenario (from YAML) under a
deterministic synchronous tick loop, log results, and check determinism over N runs.

Usage:
    python runner/main_runner.py --config configs/pair1_intervention.yaml [--runs 3]
"""

import argparse
import datetime
import importlib
import json
import math
import os
import sys
import time
from dataclasses import dataclass, field

import numpy as np
import yaml
import carla

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # sotif_validation/
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "agents"))
from dummy_straight_agent import DummyStraightAgent  # noqa: E402
from rss_supervisor import RssSupervisor  # noqa: E402  (runner/ is on sys.path)
import p0_trace  # noqa: E402  P0 instrumentation (observation only)

TOL = 1e-4
LOG_APPLIED = False  # 27th reply Q-o: --log-applied writes applied_* also when the supervisor is OFF (logging only)
LOG_FRAMES = False   # 21st reply G-1: --log-frames adds camera/world frame numbers to the tick log (logging only)
# D.5b: log columns are dynamic. Common columns below are always logged; each scenario
# adds its own via extra_scalar_metrics() (e.g. cut_in -> gap_lat). lane_drift is kept as a
# common confound metric (ego steer=0 drift). Raw yaw columns (D-1) were dropped since
# gap_lat now comes from the scenario hook.
# control-value columns written at full precision (bit-exact float32 round trip)
FULL_PRECISION = ("proposed_", "sup_", "veh_", "rss_restrict_", "model_", "post_gov_", "post_lks_",
                  "lks_corr_")
BASE_COLS = ["ego_x", "ego_y", "ego_v", "lead_x", "lead_y", "lead_v", "gap_lon", "lane_drift"]


@dataclass
class SimCfg:
    fixed_delta: float
    warmup_ticks: int
    total_ticks: int
    max_substep_delta_time: float
    max_substeps: int


@dataclass
class CommonCfg:
    """Fields the runner + base_scenario share across all scenarios."""
    town: str
    spawn_index: int
    ego_blueprint: str
    cruise_speed_ms: float
    trigger_distance_m: float
    log_every: int
    sim: SimCfg


@dataclass
class Cfg:
    name: str
    scenario_class: str
    common: CommonCfg
    params: dict          # scenario-specific, free-form (scenario pulls the keys it needs)
    sotif: dict = field(default_factory=dict)   # Step G: optional env-degradation toggles (off if absent)


def load_cfg(path):
    with open(path) as fh:
        d = yaml.safe_load(fh)
    common = d["common"]
    common["sim"] = SimCfg(**common["sim"])
    return Cfg(name=d["name"], scenario_class=d["scenario_class"],
               common=CommonCfg(**common), params=d.get("params", {}),
               sotif=d.get("sotif", {}))


def import_class(dotted):
    mod, cls = dotted.rsplit(".", 1)
    return getattr(importlib.import_module(mod), cls)


def speed_ms(a):
    v = a.get_velocity()
    return math.sqrt(v.x * v.x + v.y * v.y + v.z * v.z)


def lon_gap(ego, lead):
    f = ego.get_transform().get_forward_vector()
    e, l = ego.get_location(), lead.get_location()
    return (l.x - e.x) * f.x + (l.y - e.y) * f.y + (l.z - e.z) * f.z


def right_vec(yaw_deg):
    y = math.radians(yaw_deg)
    return (-math.sin(y), math.cos(y))


def lane_drift(mp, ego):
    """Signed lateral offset of ego from its current lane centerline (right +)."""
    loc = ego.get_location()
    wp = mp.get_waypoint(loc, project_to_road=True, lane_type=carla.LaneType.Driving)
    rx, ry = right_vec(wp.transform.rotation.yaw)
    c = wp.transform.location
    return (loc.x - c.x) * rx + (loc.y - c.y) * ry


# ---- Simlingo-agent sensor wiring ----------------------------------------
# Reproduces the slice of leaderboard plumbing that LingoAgent depends on:
# spawn the camera/IMU/GNSS sensors it asks for, parse callbacks into the
# leaderboard input_data shape ((frame, data) per sensor id), and synthesize
# the pseudo speedometer from ego state. Only used in --agent simlingo mode.

def _forward_speed_ms(ego):
    """Leaderboard SpeedometerReader convention: dot(velocity, forward_unit).
    Important to mirror exactly because Simlingo was trained on this signal."""
    v = ego.get_velocity()
    r = ego.get_transform().rotation
    pitch = math.radians(r.pitch)
    yaw = math.radians(r.yaw)
    fx = math.cos(pitch) * math.cos(yaw)
    fy = math.cos(pitch) * math.sin(yaw)
    fz = math.sin(pitch)
    return v.x * fx + v.y * fy + v.z * fz


def _spawn_agent_sensors(world, ego, sensor_specs):
    """Spawn the CARLA sensors a SimlingoAgent requested, attach callbacks
    that parse the raw data into the leaderboard array shapes, and return
    (sensors_list, buckets). buckets[sid] = (frame, parsed_data) — last write
    wins, which is correct in synchronous mode (one callback per tick)."""
    bp_lib = world.get_blueprint_library()
    sensors, buckets = [], {}

    def make_cb(sid, stype):
        def cb(data):
            if stype == "sensor.camera.rgb":
                arr = np.frombuffer(data.raw_data, dtype=np.uint8)
                arr = np.reshape(arr, (data.height, data.width, 4)).copy()
                buckets[sid] = (data.frame, arr)
            elif stype == "sensor.other.gnss":
                buckets[sid] = (data.frame, np.array(
                    [data.latitude, data.longitude, data.altitude], dtype=np.float64))
            elif stype == "sensor.other.imu":
                buckets[sid] = (data.frame, np.array(
                    [data.accelerometer.x, data.accelerometer.y, data.accelerometer.z,
                     data.gyroscope.x, data.gyroscope.y, data.gyroscope.z,
                     data.compass], dtype=np.float64))
        return cb

    SKIP_KEYS = {"type", "id", "x", "y", "z", "roll", "pitch", "yaw",
                 "reading_frequency"}
    # Camera spec uses 'width'/'height' but the CARLA blueprint attributes are
    # 'image_size_x'/'image_size_y'. Without this rename CARLA silently spawns
    # the camera at its default 800x600 / FOV 90 (because bp.has_attribute
    # returns False on 'width'), and Simlingo -- trained on 1024x512 / FOV 110 --
    # receives an out-of-distribution image and produces wobbly steering.
    # Leaderboard's agent_wrapper_local._preprocess_sensor_spec does the same
    # rename; we replicate it here. See agent_simlingo.config_simlingo.GlobalConfig
    # for the expected camera dimensions.
    CAMERA_ATTR_RENAME = {"width": "image_size_x", "height": "image_size_y"}
    for spec in sensor_specs:
        stype = spec["type"]
        if stype == "sensor.speedometer":
            continue  # pseudo; synthesized per tick from ego state
        bp = bp_lib.find(stype)
        for k, v in spec.items():
            if k in SKIP_KEYS:
                continue
            attr = (CAMERA_ATTR_RENAME[k]
                    if (stype == "sensor.camera.rgb" and k in CAMERA_ATTR_RENAME)
                    else k)
            if bp.has_attribute(attr):
                bp.set_attribute(attr, str(v))
        loc = carla.Location(x=spec.get("x", 0.0), y=spec.get("y", 0.0), z=spec.get("z", 0.0))
        rot = carla.Rotation(pitch=spec.get("pitch", 0.0),
                             roll=spec.get("roll", 0.0),
                             yaw=spec.get("yaw", 0.0))
        s = world.spawn_actor(bp, carla.Transform(loc, rot), attach_to=ego)
        s.listen(make_cb(spec["id"], stype))
        sensors.append(s)
    return sensors, buckets


def _copy_control(c):
    """Field-by-field copy of a carla.VehicleControl. monitor-only hands the supervisor a copy so
    that nothing it does (even an in-place edit) can reach the control applied to the vehicle."""
    return carla.VehicleControl(throttle=c.throttle, steer=c.steer, brake=c.brake,
                                hand_brake=c.hand_brake, reverse=c.reverse,
                                manual_gear_shift=c.manual_gear_shift, gear=c.gear)


def _build_input_data(buckets, ego, frame_counter):
    """Leaderboard-format dict {sensor_id: (frame, data)}. Real sensors come
    from buckets (latest callback); the speedometer pseudo-sensor is
    synthesized from ego state at call time (mirrors SpeedometerReader)."""
    d = dict(buckets)
    d["speed"] = (frame_counter, {"speed": _forward_speed_ms(ego)})
    return d


def _make_agent(agent_type, world, ego, simlingo_ckpt=None, simlingo_save_path=None,
                sotif=None, replay_log=None, replay_source="proposed", replay_extra_warmup=10):
    """Agent factory. 'dummy' is the Step E reference; 'simlingo' wraps
    team_code.agent_simlingo.LingoAgent via the SimlingoAgent adapter."""
    if agent_type == "dummy":
        return DummyStraightAgent(throttle=0.5)
    if agent_type == "replay":
        # E4: feed a recorded control sequence back, no model in the loop (harness-only variance).
        if not replay_log:
            raise ValueError("--agent replay requires --replay-log")
        from replay_agent import ReplayAgent
        return ReplayAgent(replay_log, source=replay_source, extra_warmup=replay_extra_warmup)
    if agent_type == "simlingo":
        from simlingo_agent import SimlingoAgent  # late import: heavy deps
        return SimlingoAgent(world, ego, ckpt_path=simlingo_ckpt,
                             save_path=simlingo_save_path, sotif=sotif)
    if agent_type == "orion":
        # Step H: 두 번째 VLM. ORION(Bench2Drive 리더보드 에이전트)을 같은 계약으로 감싼다.
        # 별도 conda env(orion)에서 실행해야 한다 — deps(torch2.4/mmcv/flash-attn)가 simlingo와 다름.
        from orion_agent import OrionAgent  # late import: heavy deps
        return OrionAgent(world, ego, ckpt_path=simlingo_ckpt,
                          save_path=simlingo_save_path, sotif=sotif)
    if agent_type == "uniad":
        # Step I: 비-VLM 비교군(모듈형 E2E) + OpenDriveVLA 의 입력 공급기.
        # 별도 conda env 'uniad' 에서 실행해야 한다(ORION 과 mmcv 패키지명이 충돌).
        from uniad_agent import UniadAgent  # late import: heavy deps
        return UniadAgent(world, ego, ckpt_path=simlingo_ckpt,
                          save_path=simlingo_save_path, sotif=sotif)
    if agent_type == "opendrivevla":
        # Step I: UniAD 를 구동해 그 쿼리를 OpenDriveVLA(별도 프로세스)에 넘겨 궤적을 받는다.
        # 'uniad' env 에서 실행하고, odvla_server.py 가 'odvla' env 로 먼저 떠 있어야 한다.
        from opendrivevla_agent import OpenDriveVLAAgent  # late import: heavy deps
        return OpenDriveVLAAgent(world, ego, sotif=sotif)
    raise ValueError("unknown --agent: %r (expected dummy|replay|simlingo|orion|uniad|opendrivevla)"
                     % agent_type)


def run_once(world, cfg, ScenarioCls, verbose=False, use_rss=False, fault_tick=None,
             failsafe_brake=0.5, latch_enabled=True,
             agent_type="dummy", simlingo_ckpt=None, simlingo_save_path=None,
             spectator_follow=False, monitor_only=False, log_proposed=False,
             replay_log=None, replay_source="proposed", replay_extra_warmup=10,
             trace=True, execution_id=None, supervisor_mode="off", sidecar_path=None,
             header_extra=None):
    # trace (P0, observation only): append the 11-10 instruction columns to every logged row,
    #   and with a supervisor write the per-tick ad_rss sidecar (gzip JSONL) to sidecar_path.
    # monitor_only: the RSS supervisor runs in full (sensor, verdicts, latch, fail-safe
    #   decision, events) but its output is NOT applied -- the agent's own control reaches
    #   the vehicle. Gives the pre-mitigation collision rate without losing the RSS record.
    #   Requires use_rss=True. Note: latch/fail-safe state still evolves from the supervisor's
    #   own would-be decisions, so "sup_*" columns are the counterfactual supervisor command.
    # log_proposed: also log the agent's pre-supervisor control (proposed_*) and the
    #   supervisor's command (sup_*, decision source) -- needed for a fixed-action replay.
    if monitor_only and not use_rss:
        raise ValueError("monitor_only requires use_rss=True")
    mp = world.get_map()
    scn = ScenarioCls(world, cfg)
    ego = scn._initialize_actors()
    lead = scn.npcs[0]

    # Step G: apply CARLA-side SOTIF degradations (dynamics + visibility) before
    # the run. Image-side ones (glare/droplets) are handled inside the agent.
    sot = getattr(cfg, "sotif", {}) or {}
    fr, fg = sot.get("friction", {}), sot.get("fog", {})
    if fr.get("enabled") or fg.get("enabled"):
        import sotif as _sot                                 # agents/ on sys.path
        if fr.get("enabled"):
            tf = _sot.set_tire_friction(ego, fr.get("value", 2.2))
            print(f"[sotif] tire_friction -> {tf}", flush=True)
        if fg.get("enabled"):
            wf = _sot.set_fog(world, fg.get("density", 60.0), fg.get("distance", 15.0))
            print(f"[sotif] fog -> {wf}", flush=True)

    agent = _make_agent(agent_type, world, ego,
                        simlingo_ckpt=simlingo_ckpt,
                        simlingo_save_path=simlingo_save_path,
                        sotif=sot, replay_log=replay_log, replay_source=replay_source,
                        replay_extra_warmup=replay_extra_warmup)
    # Spawn the agent's requested sensors only if it exposes a sensor spec
    # (Simlingo path); dummy needs none. Owned by run_once and torn down in
    # the finally block BEFORE ego.destroy (same lifetime rule as RssSensor).
    agent_sensors, sensor_buckets = ([], {})
    if hasattr(agent, "sensor_specs"):
        agent_sensors, sensor_buckets = _spawn_agent_sensors(world, ego, agent.sensor_specs)
    supervisor = (RssSupervisor(world, ego, fault_inject_tick=fault_tick,
                                failsafe_brake_pedal=failsafe_brake,
                                latch_enabled=latch_enabled) if use_rss else None)

    state = {"tick": -1}
    collision = {"hit": False, "tick": -1, "other": None}

    def on_collision(ev):
        if not collision["hit"]:
            collision.update(hit=True, tick=state["tick"], other=ev.other_actor.type_id)

    bp = world.get_blueprint_library()
    col = world.spawn_actor(bp.find("sensor.other.collision"), carla.Transform(), attach_to=ego)
    col.listen(on_collision)

    log, events, tick99 = [], [], None
    trace_meta, sidecar = None, None
    if trace:
        trace_meta = p0_trace.header_meta(execution_id, supervisor_mode, agent, scn.npcs,
                                          supervisor, header_extra)
        if supervisor is not None and sidecar_path:
            sidecar = p0_trace.RssSidecar(sidecar_path, trace_meta)
    try:
        # Sensor warmup. Real CARLA sensors miss data on the first ~few ticks
        # (CARLA convention; leaderboard uses 10). cfg.warmup_ticks (2) is the
        # scenario warmup tuned for the dummy path; add 10 extra ticks only
        # when agent sensors exist so their buckets are populated by tick 0.
        # Ego is stationary until set_target_velocity below, so extra ticks
        # do not change trigger_distance_m timing.
        extra_warmup = 10 if agent_sensors else getattr(agent, "extra_warmup", 0)  # replay: match source run
        for _ in range(cfg.common.sim.warmup_ticks + extra_warmup):
            world.tick()
        f = ego.get_transform().get_forward_vector()
        ego.set_target_velocity(carla.Vector3D(f.x * cfg.common.cruise_speed_ms,
                                               f.y * cfg.common.cruise_speed_ms, 0.0))
        scn.start()

        spectator = world.get_spectator() if spectator_follow else None
        for tick in range(cfg.common.sim.total_ticks):
            # Build leaderboard-format input_data from the latest sensor callbacks
            # (only used by SimlingoAgent; dummy ignores it). At tick 0 the
            # callbacks have already fired during warmup_ticks, so buckets are
            # populated before this first call.
            input_data = _build_input_data(sensor_buckets, ego, tick)
            base_control = agent.run_step(input_data, tick)
            # snapshot of the agent's output BEFORE the supervisor touches it (proposed_* source)
            proposed = (base_control.throttle, base_control.brake, base_control.steer)
            if spectator is not None:
                tf = ego.get_transform()
                fwd = tf.get_forward_vector()
                cam_loc = carla.Location(x=tf.location.x - fwd.x * 6.0,
                                         y=tf.location.y - fwd.y * 6.0,
                                         z=tf.location.z + 3.0)
                cam_rot = carla.Rotation(pitch=-15.0, yaw=tf.rotation.yaw, roll=0.0)
                spectator.set_transform(carla.Transform(cam_loc, cam_rot))
            if supervisor is not None:                       # 2c: supervisor overrides dummy
                sup_control, _src = supervisor.restrict_control(
                    _copy_control(base_control) if monitor_only else base_control, tick)
                final_control = base_control if monitor_only else sup_control
            else:
                sup_control, _src = None, None
                final_control = base_control
            ego.apply_control(final_control)
            scn.update(tick, world)
            state["tick"] = tick
            world.tick()
            if tick == 99:
                tick99 = speed_ms(ego) * 3.6
            if supervisor is not None:                       # frame-synced RSS read + decision
                supervisor.fetch_response(tick)
                supervisor.update(tick)
                events.extend(supervisor.events())           # rss_to_* / fail_safe_*
                if sidecar is not None:                      # P0: full ad_rss structures, every tick
                    sidecar.write(tick, world.get_snapshot().timestamp.elapsed_seconds, supervisor)
            events.extend(scn.extra_events(tick))            # hook: per-tick events
            if tick % cfg.common.log_every == 0:
                el, ll = ego.get_location(), lead.get_location()
                row = {"tick": tick, "ego_x": el.x, "ego_y": el.y, "ego_v": speed_ms(ego),
                       "lead_x": ll.x, "lead_y": ll.y, "lead_v": speed_ms(lead),
                       "gap_lon": lon_gap(ego, lead), "lane_drift": lane_drift(mp, ego)}
                row.update(scn.extra_scalar_metrics())       # hook: scenario scalars
                if supervisor is not None:
                    row.update(supervisor.metrics(tick))     # rss_unsafe, rss_failsafe, frame_offset
                    row["applied_throttle"] = final_control.throttle
                    row["applied_brake"] = final_control.brake
                    row["applied_steer"] = final_control.steer
                    if monitor_only or log_proposed:          # appended last: existing columns unchanged
                        row["proposed_throttle"], row["proposed_brake"], row["proposed_steer"] = proposed
                        row["sup_throttle"] = sup_control.throttle
                        row["sup_brake"] = sup_control.brake
                        row["sup_steer"] = sup_control.steer
                        # independent check: the control CARLA reports for the ego after the tick
                        vc = ego.get_control()
                        row["veh_throttle"], row["veh_brake"], row["veh_steer"] = (
                            vc.throttle, vc.brake, vc.steer)
                elif LOG_APPLIED:                            # no supervisor: control sent to the ego = agent output
                    row["applied_throttle"] = final_control.throttle
                    row["applied_brake"] = final_control.brake
                    row["applied_steer"] = final_control.steer
                if trace:                                    # P0 columns, appended after all others
                    row.update(p0_trace.tick_columns(
                        tick, execution_id, world, ego, scn.npcs, agent, supervisor, sup_control,
                        _src, collision, row["gap_lon"], row["lane_drift"]))
                if LOG_FRAMES:                               # G-1: frames of the images handed to run_step this tick
                    cams = {k: v[0] for k, v in input_data.items()   # input_data = copy made before run_step
                            if isinstance(v, tuple) and getattr(v[1], "ndim", 0) == 3}
                    ref = "rgb_0" if "rgb_0" in cams else (sorted(cams)[0] if cams else "")
                    row["cam_ref"] = ref
                    row["cam_frame_ref"] = cams.get(ref, -1)
                    row["cam_frame_min"] = min(cams.values()) if cams else -1
                    row["cam_frame_max"] = max(cams.values()) if cams else -1
                    row["n_cams"] = len(cams)
                    row["world_frame_after_tick"] = world.get_snapshot().frame   # = build-time frame + 1
                log.append(row)
                if verbose:
                    extra = {k: row[k] for k in row if k not in BASE_COLS and k != "tick"}
                    print("[t=%3d] ego=(%.3f,%.3f) v=%.3f | lead=(%.3f,%.3f) v=%.3f | gap=%.3f | %s | trig=%s col=%s"
                          % (tick, row["ego_x"], row["ego_y"], row["ego_v"], row["lead_x"], row["lead_y"],
                             row["lead_v"], row["gap_lon"], extra, scn.trigger_tick, collision["hit"]))
        if collision["hit"]:                              # runner-level event
            events.append({"name": "collision", "tick": collision["tick"],
                           "data": {"other": collision["other"]}})
        return {"log": log, "events": events, "collision": dict(collision), "tick99_kmh": tick99,
                "trace_meta": trace_meta,
                "trigger_tick": scn.trigger_tick,
                "rss_first_valid_tick": supervisor.first_valid_tick if supervisor else None}
    finally:
        if sidecar is not None:
            sidecar.close()
        col.stop()
        col.destroy()
        if supervisor is not None:
            supervisor.cleanup()                          # destroy RSS sensor before ego
        # Tear down agent-owned sensors BEFORE the scenario cleans up the ego
        # (sensors are attached to ego; destroying ego first orphans them).
        for s in agent_sensors:
            try:
                s.stop()
                s.destroy()
            except Exception:
                pass
        if hasattr(agent, "cleanup"):
            try:
                agent.cleanup()
            except Exception:
                pass
        scn.cleanup()
        for _ in range(2):
            world.tick()


def determinism(runs):
    col_ticks = [r["collision"]["tick"] for r in runs if r["collision"]["hit"]]
    col_tick = min(col_ticks) if col_ticks else 10 ** 9
    n = len(runs[0]["log"])
    fields = [k for k in runs[0]["log"][0].keys() if k != "tick"]  # dynamic, per-scenario

    def maxdev(field, pre):
        md, mt = 0.0, -1
        for li in range(n):
            t = runs[0]["log"][li]["tick"]
            if pre and t >= col_tick:
                continue
            vals = [runs[r]["log"][li][field] for r in range(len(runs))]
            dev = max(vals) - min(vals)
            if dev > md:
                md, mt = dev, t
        return md, mt

    print("\nDETERMINISM: max abs deviation across %d runs (tol %.0e). collision tick=%d"
          % (len(runs), TOL, col_tick))
    print("%-10s %-15s %-7s %-15s %-7s" % ("field", "pre_maxdev", "pre@t", "all_maxdev", "all@t"))
    pre_ok = True
    for fn in fields:
        pmd, pt = maxdev(fn, True)
        amd, at = maxdev(fn, False)
        if pmd >= TOL:
            pre_ok = False
        print("%-10s %-15.9g %-7d %-15.9g %-7d%s"
              % (fn, pmd, pt, amd, at, "" if pmd < TOL else "  <-- PRE exceeds"))
    # event-tick determinism: event (name->tick) sets must match across runs
    ev_sets = [sorted((e["name"], e["tick"]) for e in r.get("events", [])) for r in runs]
    ev_ok = all(s == ev_sets[0] for s in ev_sets)
    print("events per run:", [[(e["name"], e["tick"]) for e in r.get("events", [])] for r in runs])
    print("event-tick determinism:", "PASS" if ev_ok else "FAIL")
    return pre_ok and ev_ok


def main():
    # 2a': fresh-process-per-run. One run per invocation (--run-id); a wrapper
    # (analyze_determinism.py) launches 3 separate processes and compares their logs.
    # In-process multi-run reuse + the RSS sensor accumulated state across runs (nondet);
    # fresh processes restore bit-determinism (proven).
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--run-id", type=int, required=True)
    ap.add_argument("--rss", action="store_true", help="enable RSS supervisor (sense+log only)")
    ap.add_argument("--monitor-only", action="store_true",
                    help="run the RSS supervisor in full but do NOT apply its output (agent control "
                         "goes to the vehicle); implies --rss. Pre-mitigation baseline with the RSS "
                         "record intact. Adds proposed_*/sup_* columns; log name gets '.monitoronly'.")
    ap.add_argument("--log-proposed", action="store_true",
                    help="with --rss: also log the agent's pre-supervisor control (proposed_*) and "
                         "the supervisor command (sup_*) per tick (for fixed-action replay)")
    ap.add_argument("--log-frames", action="store_true",
                    help="log per tick the frame number of each camera image handed to the agent and the "
                         "world frame after the tick (21st reply G-1). Observation only.")
    ap.add_argument("--log-applied", action="store_true",
                    help="without --rss: also log applied_{throttle,brake,steer} (the control sent to the ego) "
                         "per tick (27th reply Q-o, RSS-OFF replay check). Logging only; with --rss they are always logged.")
    ap.add_argument("--fault-tick", type=int, default=None,
                    help="force-invalid fail-safe at this tick (fault-injection test)")
    ap.add_argument("--failsafe-brake", type=float, default=0.30,
                    help="fail-safe MRM brake pedal; 0.30 -> mean decel 3.36 m/s2 (R157 MRM <=4.0)")
    ap.add_argument("--no-latch", action="store_true",
                    help="ablation: disable brake-to-standstill latch (live RssRestrictor each tick)")
    ap.add_argument("--replay-log", default=None,
                    help="with --agent replay: a main_runner log (log_every=1) whose recorded per-tick "
                         "control is fed back (use a log made with --monitor-only/--log-proposed)")
    ap.add_argument("--replay-source", choices=("proposed", "applied"), default="proposed",
                    help="which recorded control to replay: proposed (agent, pre-supervisor; default) "
                         "or applied (post-supervisor; replay with the supervisor OFF)")
    ap.add_argument("--replay-extra-warmup", type=int, default=10,
                    help="with --agent replay: extra warmup ticks before tick 0. Must equal the SOURCE "
                         "run's: 10 for sensor agents (simlingo/orion/uniad), 0 for a dummy-agent source")
    ap.add_argument("--execution-id", type=str, default=None,
                    help="unique run key written to the log file name, the log header, a per-tick "
                         "column, the RSS sidecar and the result JSON (default: generated)")
    ap.add_argument("--no-trace", action="store_true",
                    help="disable the P0 instrumentation columns and the RSS sidecar")
    ap.add_argument("--agent", choices=("dummy", "replay", "simlingo", "orion", "uniad", "opendrivevla"), default="dummy",
                    help="candidate driver: dummy (Step E baseline) / simlingo (VLA) / "
                         "orion (2nd VLM; 'orion' env) / uniad (non-VLM E2E; 'uniad' env) / "
                         "opendrivevla (VLA on UniAD queries; 'uniad' env + odvla_server.py)")
    ap.add_argument("--simlingo-ckpt", default=None,
                    help="checkpoint (.pt) for simlingo; default = simlingo/checkpoints/.../pytorch_model.pt")
    ap.add_argument("--simlingo-save-path", default=None,
                    help="debug/viz save dir for simlingo (default /tmp/simlingo_eval)")
    ap.add_argument("--spectator-follow", action="store_true",
                    help="per-tick reposition the CARLA spectator to a chase view of ego "
                         "(visual evidence; small PhysX perturbation possible)")
    # --- parallel/experiment support ---
    ap.add_argument("--carla-port", type=int, default=int(os.environ.get("CARLA_PORT", 2000)),
                    help="CARLA RPC port (parallel servers use 2000/2004/...). Env: CARLA_PORT.")
    ap.add_argument("--glare", type=str, default=None, help="SOTIF glare window 'start:end' (overrides config)")
    ap.add_argument("--droplets", action="store_true", help="SOTIF heavy-rain lens droplets")
    ap.add_argument("--friction", type=float, default=None, help="SOTIF wet-road tire_friction value")
    ap.add_argument("--fog", type=float, default=None, help="SOTIF fog_density")
    ap.add_argument("--tag", type=str, default=None, help="suffix appended to output base name (self-describing logs)")
    ap.add_argument("--result-json", type=str, default=None, help="write a machine-readable result summary here")
    args = ap.parse_args()
    global LOG_FRAMES, LOG_APPLIED
    LOG_FRAMES = bool(args.log_frames)
    LOG_APPLIED = bool(args.log_applied)
    if args.monitor_only:
        args.rss = True                                   # monitor-only needs the supervisor running
    if args.log_proposed and not args.rss:
        ap.error("--log-proposed requires --rss")
    if args.agent == "replay" and not args.replay_log:
        ap.error("--agent replay requires --replay-log")

    cfg = load_cfg(args.config)
    # SOTIF condition from CLI overrides the config's sotif block (for sweeps).
    from sotif import cli_sotif
    _sot, _any = cli_sotif(args.glare, args.droplets, args.friction, args.fog)
    if _any:
        cfg.sotif = _sot
    ScenarioCls = import_class(cfg.scenario_class)

    client = carla.Client("localhost", args.carla_port)
    client.set_timeout(120.0)
    world = client.get_world()
    if cfg.common.town not in world.get_map().name:     # load large map only once
        world = client.load_world(cfg.common.town)
    s = world.get_settings()
    s.synchronous_mode = True
    s.fixed_delta_seconds = cfg.common.sim.fixed_delta
    s.substepping = True
    s.max_substep_delta_time = cfg.common.sim.max_substep_delta_time
    s.max_substeps = cfg.common.sim.max_substeps
    world.apply_settings(s)

    base = (cfg.name + (".rss" if args.rss else "")
            + (".monitoronly" if args.monitor_only else "")
            + ("" if args.fault_tick is None else ".fault%d" % args.fault_tick)
            + (".nolatch" if args.no_latch else "")
            + ("" if args.agent == "dummy" else (".%s" % args.agent))
            + ("" if not args.tag else (".%s" % args.tag)))
    supervisor_mode = "monitor_only" if args.monitor_only else ("active" if args.rss else "off")
    execution_id = args.execution_id or "%s-r%02d-%s" % (
        cfg.name, args.run_id, datetime.datetime.utcnow().strftime("%Y%m%dT%H%M%SZ"))
    if execution_id not in base:                          # file name always carries the id
        base += "." + execution_id
    os.makedirs(os.path.join(ROOT, "logs"), exist_ok=True)
    sidecar_path = os.path.join(ROOT, "logs", "%s.r%d.rss.jsonl.gz" % (base, args.run_id))
    started_utc = datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
    t0 = time.time()
    res = run_once(world, cfg, ScenarioCls, verbose=False, use_rss=args.rss,
                   fault_tick=args.fault_tick, failsafe_brake=args.failsafe_brake,
                   latch_enabled=not args.no_latch,
                   agent_type=args.agent,
                   simlingo_ckpt=args.simlingo_ckpt,
                   simlingo_save_path=args.simlingo_save_path,
                   spectator_follow=args.spectator_follow,
                   monitor_only=args.monitor_only, log_proposed=args.log_proposed,
                   replay_log=args.replay_log, replay_source=args.replay_source,
                   replay_extra_warmup=args.replay_extra_warmup,
                   trace=not args.no_trace, execution_id=execution_id,
                   supervisor_mode=supervisor_mode, sidecar_path=sidecar_path,
                   header_extra={"config": cfg.name, "run_id": args.run_id, "agent": args.agent,
                                 "tag": args.tag, "started_utc": started_utc})
    wall = time.time() - t0

    os.makedirs(os.path.join(ROOT, "logs"), exist_ok=True)
    cols = list(res["log"][0].keys())
    logf = os.path.join(ROOT, "logs", "%s.r%d.log" % (base, args.run_id))
    c = res["collision"]
    with open(logf, "w") as fh:
        fh.write("# run_id=%d trigger=%s collision_hit=%s collision_tick=%s tick99=%.6f "
                 "rss_first_valid=%s wall=%.2f\n"
                 % (args.run_id, res["trigger_tick"], c["hit"], c["tick"], res["tick99_kmh"],
                    res.get("rss_first_valid_tick"), wall))
        if res.get("trace_meta"):
            fh.write("# meta: " + json.dumps(res["trace_meta"], ensure_ascii=False) + "\n")
        fh.write("# columns: " + " ".join(cols) + "\n")
        for row in res["log"]:
            # proposed_*/sup_*/veh_* are written at full precision so a replay reproduces the exact
            # float32 control values (everything else keeps the legacy %.6f format)
            fh.write(" ".join(("%.17g" if k.startswith(FULL_PRECISION) else "%.6f") % row[k]
                              if isinstance(row[k], float) else str(row[k])
                              for k in cols) + "\n")
    with open(os.path.join(ROOT, "logs", "%s.r%d.events.jsonl" % (base, args.run_id)), "w") as fh:
        for ev in res.get("events", []):
            fh.write(json.dumps(ev) + "\n")

    print("run_id=%d %s collision=%s tick99=%.3f trigger=%s rss_first_valid=%s wall=%.1fs"
          % (args.run_id, base, res["collision"], res["tick99_kmh"], res["trigger_tick"],
             res.get("rss_first_valid_tick"), wall))

    if args.result_json:                                  # machine-readable summary (parallel harness)
        rows = res["log"]
        gaps = [r["gap_lon"] for r in rows if "gap_lon" in r]
        # deceleration profile from logged ego_v (m/s^2; positive = braking)
        vt = [(r["tick"], r["ego_v"]) for r in rows if "ego_v" in r]
        decels = [(v1 - v2) / ((t2 - t1) * 0.05) for (t1, v1), (t2, v2) in zip(vt, vt[1:])
                  if t2 > t1]
        braking = [d for d in decels if d > 0.1]
        # longitudinal RSS intervention (occurrence + first tick) from events
        evs = res.get("events", [])
        long_unsafe = [e for e in evs if e["name"] == "rss_to_unsafe"
                       and e.get("data", {}).get("longitudinalResponse", "None") != "None"]
        any_unsafe = [e for e in evs if e["name"] == "rss_to_unsafe"]   # incl. lateral-only verdicts
        # Tick-based count of RSS "unsafe" verdicts (isSafe == False on a valid response; lateral-only
        # included). The rss_to_unsafe EVENT misses two cases -- the first valid verdict is already
        # unsafe (rss_supervisor.update: _prev_unsafe is None on its first call), and a safe->unsafe
        # change on a fail-safe (stale) tick -- so unsafe_any is taken from the per-tick column.
        unsafe_ticks = [r["tick"] for r in rows if r.get("rss_unsafe") == 1.0]
        fvt = res.get("rss_first_valid_tick")
        fv_row = next((r for r in rows if r["tick"] == fvt), None) if fvt is not None else None
        result = {"run_id": args.run_id, "base": base, "config": cfg.name,
                  "execution_id": execution_id, "supervisor_mode": supervisor_mode,
                  "started_utc": started_utc,
                  "rss_sidecar": (sidecar_path if (args.rss and not args.no_trace) else None),
                  "rss": bool(args.rss), "monitor_only": bool(args.monitor_only),
                  "tag": args.tag, "carla_port": args.carla_port,
                  "collision": bool(c["hit"]), "collision_tick": c["tick"],
                  # in monitor-only runs "intervention" = WOULD-have-intervened (never applied)
                  "unsafe_any": bool(unsafe_ticks),
                  "unsafe_any_tick": (unsafe_ticks[0] if unsafe_ticks else None),
                  "n_unsafe_ticks": len(unsafe_ticks),
                  "first_valid_unsafe": (bool(fv_row.get("rss_unsafe") == 1.0) if fv_row else None),
                  # legacy event-based flag kept for comparison with earlier campaigns
                  "unsafe_any_event": bool(any_unsafe),
                  "n_rss_to_unsafe_events": len(any_unsafe),
                  "intervention": bool(long_unsafe),
                  "intervention_tick": (long_unsafe[0]["tick"] if long_unsafe else None),
                  "n_long_unsafe": len(long_unsafe),
                  "min_gap_lon": round(min(gaps), 2) if gaps else None,
                  "peak_decel": round(max(decels), 2) if decels else 0.0,
                  "mean_decel": round(sum(braking) / len(braking), 2) if braking else 0.0,
                  "trigger_tick": res["trigger_tick"], "wall": round(wall, 1)}
        if args.agent == "replay":
            result.update(replay_log=os.path.abspath(args.replay_log),
                          replay_source=args.replay_source,
                          replay_extra_warmup=args.replay_extra_warmup)
        with open(args.result_json, "w") as fh:
            json.dump(result, fh)

    s = world.get_settings()
    s.synchronous_mode = False
    s.fixed_delta_seconds = None
    world.apply_settings(s)


if __name__ == "__main__":
    main()
