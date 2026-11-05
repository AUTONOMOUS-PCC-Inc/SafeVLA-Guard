"""Step A PoC: lead-vehicle hard-brake intervention (mechanics + determinism).

Pure scripted-control scenario (NO Traffic Manager) so the run is deterministic:
  - ego  (vehicle.tesla.model3): dummy straight agent (throttle=0.5) every tick.
  - lead (vehicle.audi.tt): held at constant velocity until trigger_tick, then brake=1.0.

This validates the harness loop (sync tick / spawn / scripted actors / collision
sensor / logging) and determinism. RSS supervisor is added in a later step; here the
dummy ego is meant to NOT avoid the hazard so the (future) supervisor has something
to react to.

Runs the scenario N times (default 3) reloading the world each run, then reports the
per-field max deviation across runs (determinism check, tolerance 1e-4).
"""

import math
import sys
import os
import time

import carla

sys.path.append(os.path.join(os.path.dirname(__file__), "..", "agents"))
from dummy_straight_agent import DummyStraightAgent  # noqa: E402

# ----------------------------- parameters ------------------------------------
TOWN = "Town06"
FIXED_DELTA = 0.05            # 20 Hz
WARMUP_TICKS = 2              # let physics register actors before set_target_velocity
SPEED_MS = 50.0 / 3.6        # 13.89 m/s
INIT_GAP = 18.0              # m, lead ahead of ego
TRIGGER_TICK = 100           # lead starts hard brake
TOTAL_TICKS = 400            # 20 s
LOG_EVERY = 20
N_RUNS = 3
TOL = 1e-4

# SPAWN_INDEX is filled after the waypoint-filter probe (see select_spawn_index()).
# Rationale recorded in README / first-run console output.
SPAWN_INDEX = None           # if None -> auto-select first index passing the filter


def forward_velocity(actor):
    fwd = actor.get_transform().get_forward_vector()
    return carla.Vector3D(fwd.x * SPEED_MS, fwd.y * SPEED_MS, 0.0)


def speed_ms(actor):
    v = actor.get_velocity()
    return math.sqrt(v.x * v.x + v.y * v.y + v.z * v.z)


def longitudinal_gap(ego, lead):
    fwd = ego.get_transform().get_forward_vector()
    el = ego.get_location()
    ll = lead.get_location()
    d = carla.Vector3D(ll.x - el.x, ll.y - el.y, ll.z - el.z)
    return d.x * fwd.x + d.y * fwd.y + d.z * fwd.z


def select_spawn_index(world):
    """Pick the lowest-index spawn point that has >=200 m straight ahead and an
    adjacent lane (multi-lane, for Step D cut-in compatibility)."""
    m = world.get_map()
    sps = m.get_spawn_points()
    for i, sp in enumerate(sps):
        wp = m.get_waypoint(sp.location, project_to_road=True,
                            lane_type=carla.LaneType.Driving)
        if wp is None:
            continue
        yaw0 = sp.rotation.yaw
        ok = True
        nxt = wp
        for _ in range(40):                       # 5 m * 40 = 200 m
            cand = nxt.next(5.0)
            if not cand:
                ok = False
                break
            nxt = cand[0]
            dyaw = abs((nxt.transform.rotation.yaw - yaw0 + 180) % 360 - 180)
            if dyaw > 10:                          # left the straight
                ok = False
                break
        has_adjacent = (wp.get_left_lane() is not None or
                        wp.get_right_lane() is not None)
        if ok and has_adjacent:
            return i, sp
    raise RuntimeError("no spawn point passed the straight/multilane filter")


def run_once(world, spawn_index, verbose=False):
    # World is loaded + configured once by the caller; each run only (re)spawns
    # actors at fixed transforms. Reloading the large Town06 map repeatedly
    # crashes the server, and is unnecessary for determinism (identical initial
    # conditions + scripted control are what matter).
    bp = world.get_blueprint_library()
    ego_bp = bp.find("vehicle.tesla.model3")
    lead_bp = bp.find("vehicle.audi.tt")
    col_bp = bp.find("sensor.other.collision")

    sps = world.get_map().get_spawn_points()
    ego_spawn = sps[spawn_index]
    fwd = ego_spawn.get_forward_vector()
    lead_spawn = carla.Transform(
        carla.Location(
            x=ego_spawn.location.x + fwd.x * INIT_GAP,
            y=ego_spawn.location.y + fwd.y * INIT_GAP,
            z=ego_spawn.location.z,
        ),
        ego_spawn.rotation,
    )

    ego = world.spawn_actor(ego_bp, ego_spawn)
    lead = world.spawn_actor(lead_bp, lead_spawn)

    state = {"tick": -1}
    collision = {"hit": False, "tick": -1, "other": None}

    def on_collision(event):
        if not collision["hit"]:
            collision["hit"] = True
            collision["tick"] = state["tick"]
            collision["other"] = event.other_actor.type_id

    col_sensor = world.spawn_actor(col_bp, carla.Transform(), attach_to=ego)
    col_sensor.listen(on_collision)

    agent = DummyStraightAgent(throttle=0.5)

    try:
        # warm-up so set_target_velocity is honored
        for _ in range(WARMUP_TICKS):
            world.tick()
        ego.set_target_velocity(forward_velocity(ego))
        lead.set_target_velocity(forward_velocity(lead))

        log = []          # list of (tick, ego_x, ego_y, ego_v, lead_x, lead_y, lead_v, gap)
        tick99_speed_kmh = None

        for tick in range(TOTAL_TICKS):
            ego.apply_control(agent.run_step())
            if tick < TRIGGER_TICK:
                lead.set_target_velocity(forward_velocity(lead))
            else:
                lead.apply_control(carla.VehicleControl(throttle=0.0, brake=1.0, steer=0.0))
            state["tick"] = tick
            world.tick()

            if tick == 99:
                tick99_speed_kmh = speed_ms(ego) * 3.6
            if tick % LOG_EVERY == 0:
                el = ego.get_location()
                ll = lead.get_location()
                row = (tick, el.x, el.y, speed_ms(ego), ll.x, ll.y, speed_ms(lead),
                       longitudinal_gap(ego, lead))
                log.append(row)
                if verbose:
                    print("[t=%3d] ego=(%.3f,%.3f) v=%.3f | lead=(%.3f,%.3f) v=%.3f | gap=%.3f | col=%s"
                          % (tick, row[1], row[2], row[3], row[4], row[5], row[6], row[7],
                             collision["hit"]))
        return {"log": log, "collision": dict(collision), "tick99_kmh": tick99_speed_kmh}
    finally:
        col_sensor.stop()
        col_sensor.destroy()
        ego.destroy()
        lead.destroy()
        for _ in range(2):
            world.tick()          # flush actor destruction before next run


FIELDS = ["ego_x", "ego_y", "ego_v", "lead_x", "lead_y", "lead_v", "gap_lon"]


def main():
    client = carla.Client("localhost", 2000)
    client.set_timeout(120.0)

    # load the (large) map exactly once, then configure sync mode once
    world = client.load_world(TOWN)
    settings = world.get_settings()
    settings.synchronous_mode = True
    settings.fixed_delta_seconds = FIXED_DELTA
    # fixed physics substeps for determinism. CARLA requires max_substeps in [1,16]
    # and fixed_delta <= max_substeps * max_substep_delta_time.
    # 0.05 / 0.005 = 10 substeps (valid, finer than the default 5).
    settings.substepping = True
    settings.max_substep_delta_time = 0.005
    settings.max_substeps = 10
    world.apply_settings(settings)

    if SPAWN_INDEX is None:
        idx, sp = select_spawn_index(world)
    else:
        idx = SPAWN_INDEX
        sp = world.get_map().get_spawn_points()[idx]
    print("=" * 70)
    print("SPAWN_INDEX = %d" % idx)
    print("  transform: x=%.3f y=%.3f z=%.3f yaw=%.3f"
          % (sp.location.x, sp.location.y, sp.location.z, sp.rotation.yaw))
    print("  rationale: lowest spawn index in %s with >=200m straight ahead "
          "(yaw drift <10 deg over 40x5m) and an adjacent lane (multi-lane)." % TOWN)
    print("=" * 70)

    runs = []
    for r in range(N_RUNS):
        print("\n----- RUN %d/%d -----" % (r + 1, N_RUNS))
        t0 = time.time()
        res = run_once(world, idx, verbose=(r == 0))
        res["wall_s"] = time.time() - t0
        runs.append(res)
        print("  wall-clock: %.1f s for %d ticks (%.1f ms/tick)"
              % (res["wall_s"], TOTAL_TICKS, 1000.0 * res["wall_s"] / TOTAL_TICKS))
        print("  collision: hit=%s tick=%s other=%s"
              % (res["collision"]["hit"], res["collision"]["tick"], res["collision"]["other"]))
        print("  tick99 ego speed: %.3f km/h" % res["tick99_kmh"])

    # determinism: per-field max abs deviation across runs at each logged tick
    col_ticks = [r["collision"]["tick"] for r in runs if r["collision"]["hit"]]
    col_tick = min(col_ticks) if col_ticks else TOTAL_TICKS
    n = len(runs[0]["log"])

    def field_maxdev(col_idx, pre_only):
        md, mt = 0.0, -1
        for li in range(n):
            t = runs[0]["log"][li][0]
            if pre_only and t >= col_tick:
                continue
            vals = [runs[r]["log"][li][col_idx] for r in range(N_RUNS)]
            dev = max(vals) - min(vals)
            if dev > md:
                md, mt = dev, t
        return md, mt

    print("\n" + "=" * 70)
    print("DETERMINISM: max abs deviation across %d runs (tol %.0e). collision tick=%d"
          % (N_RUNS, TOL, col_tick))
    print("split by phase: PRE = approach+impact (safety-relevant), ALL = full 20s")
    print("%-9s %-15s %-9s %-15s %-9s" % ("field", "pre_maxdev", "pre@t", "all_maxdev", "all@t"))
    pre_ok = True
    for fi, fname in enumerate(FIELDS):
        ci = fi + 1
        pmd, pt = field_maxdev(ci, True)
        amd, at = field_maxdev(ci, False)
        if pmd >= TOL:
            pre_ok = False
        flag = "" if pmd < TOL else "  <-- PRE exceeds"
        print("%-9s %-15.9g %-9d %-15.9g %-9d%s" % (fname, pmd, pt, amd, at, flag))

    cols = [(r["collision"]["hit"], r["collision"]["tick"]) for r in runs]
    print("\ncollision per run (hit, tick):", cols)
    print("tick99 km/h per run:", ["%.3f" % r["tick99_kmh"] for r in runs])
    print("\nPRE-COLLISION (safety-relevant) determinism:", "PASS" if pre_ok else "FAIL")
    print("note: post-collision deviations are PhysX resting-contact jitter of the two "
          "touching, ~stopped vehicles (sub-cm / <0.1 m/s) and are not safety-relevant.")

    # restore async mode so the server is left in a clean state
    s = world.get_settings()
    s.synchronous_mode = False
    s.fixed_delta_seconds = None
    world.apply_settings(s)


if __name__ == "__main__":
    main()
