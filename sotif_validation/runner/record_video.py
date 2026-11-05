"""Record any plug-in scenario (by YAML config) to an mp4 via a chase camera.

Visual-evidence tool. With --rss it wires in the RssSupervisor exactly like main_runner
(per-tick restrict_control -> ego.apply_control), so the video shows the supervisor actually
braking / running the sustained fail-safe MRM. NOTE: the chase camera is an extra sensor that
can perturb PhysX, so determinism is NOT guaranteed in this mode -- it is visual evidence only;
the determinism gates live in logs/determinism_report.txt (run without a camera).

Usage:
    python runner/record_video.py --config configs/pair1_intervention.yaml --rss [--fault-tick 50] [--ticks 250]
"""

import argparse
import os
import queue

import numpy as np
import cv2
import carla

from main_runner import load_cfg, import_class, ROOT  # reuse loaders
from dummy_straight_agent import DummyStraightAgent
from rss_supervisor import RssSupervisor

W, H, FPS = 1280, 720, 20


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--ticks", type=int, default=250)
    ap.add_argument("--rss", action="store_true", help="wire in the RSS supervisor (actuation)")
    ap.add_argument("--fault-tick", type=int, default=None, help="sustained fail-safe MRM at this tick")
    ap.add_argument("--failsafe-brake", type=float, default=0.30, help="fail-safe MRM pedal")
    args = ap.parse_args()

    cfg = load_cfg(args.config)
    ScenarioCls = import_class(cfg.scenario_class)
    media = os.path.join(ROOT, "media")
    os.makedirs(media, exist_ok=True)
    suffix = (".rss" if args.rss else "") + ("" if args.fault_tick is None else ".fault%d" % args.fault_tick)
    out = os.path.join(media, "%s%s.mp4" % (cfg.name, suffix))

    client = carla.Client("localhost", 2000)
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

    scn = ScenarioCls(world, cfg)
    ego = scn._initialize_actors()
    agent = DummyStraightAgent(throttle=0.5)
    supervisor = (RssSupervisor(world, ego, fault_inject_tick=args.fault_tick,
                                failsafe_brake_pedal=args.failsafe_brake) if args.rss else None)

    bp = world.get_blueprint_library()
    col_state = {"hit": False}
    col = world.spawn_actor(bp.find("sensor.other.collision"), carla.Transform(), attach_to=ego)
    col.listen(lambda e: col_state.update(hit=True))

    cam_bp = bp.find("sensor.camera.rgb")
    cam_bp.set_attribute("image_size_x", str(W))
    cam_bp.set_attribute("image_size_y", str(H))
    cam_bp.set_attribute("fov", "90")
    cam = world.spawn_actor(cam_bp, carla.Transform(carla.Location(x=-7.0, z=4.0),
                            carla.Rotation(pitch=-12.0)), attach_to=ego)
    q = queue.Queue()
    cam.listen(q.put)

    video = cv2.VideoWriter(out, cv2.VideoWriter_fourcc(*"mp4v"), FPS, (W, H))
    src = "startup"
    try:
        for _ in range(cfg.common.sim.warmup_ticks):
            world.tick()
            q.get()
        f = ego.get_transform().get_forward_vector()
        ego.set_target_velocity(carla.Vector3D(f.x * cfg.common.cruise_speed_ms,
                                               f.y * cfg.common.cruise_speed_ms, 0.0))
        scn.start()
        for tick in range(args.ticks):
            base = agent.run_step()
            if supervisor is not None:
                final, src = supervisor.restrict_control(base, tick)   # same path as main_runner
            else:
                final = base
            ego.apply_control(final)
            scn.update(tick, world)
            world.tick()
            img = q.get()
            if supervisor is not None:
                supervisor.fetch_response(tick)
                supervisor.update(tick)
            arr = np.ascontiguousarray(
                np.frombuffer(img.raw_data, dtype=np.uint8).reshape((H, W, 4))[:, :, :3])
            tag = "BASELINE" if "baseline" in cfg.name else "INTERVENTION"
            color = (0, 0, 255) if col_state["hit"] else (0, 255, 0)
            cv2.putText(arr, "%s  t=%3d  trig=%s  collision=%s" % (tag, tick, scn.trigger_tick,
                        col_state["hit"]), (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.8, color, 2, cv2.LINE_AA)
            if supervisor is not None:
                cv2.putText(arr, "supervisor: %s  brake=%.2f  throttle=%.2f" % (src, final.brake,
                            final.throttle), (20, 78), cv2.FONT_HERSHEY_SIMPLEX, 0.7,
                            (0, 215, 255), 2, cv2.LINE_AA)
            video.write(arr)
        print("wrote", args.ticks, "frames, collision=", col_state["hit"])
    finally:
        video.release()
        cam.stop(); cam.destroy()
        col.stop(); col.destroy()
        if supervisor is not None:
            supervisor.cleanup()
        scn.cleanup()
        for _ in range(2):
            world.tick()
        st = world.get_settings()
        st.synchronous_mode = False
        st.fixed_delta_seconds = None
        world.apply_settings(st)
    print("saved:", os.path.abspath(out))


if __name__ == "__main__":
    main()
