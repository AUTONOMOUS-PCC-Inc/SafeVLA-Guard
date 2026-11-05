"""Record a Simlingo run under a SOTIF condition to mp4, for side-by-side comparison.

Each frame = chase camera (behavior: does RSS brake / does it crash) + an inset of the
DEGRADED model camera (what Simlingo actually saw) + an overlay banner (condition, RSS,
tick, supervisor brake/throttle, speed, collision). The SOTIF condition is set by CLI
flags (NOT the config), so the same scenario config can be recorded under every condition
without editing it:

    python runner/record_sotif.py --config configs/pair2_intervention.yaml --rss
    python runner/record_sotif.py --config configs/pair2_intervention.yaml --rss --glare 95:140
    python runner/record_sotif.py --config configs/pair2_intervention.yaml --rss --droplets
    python runner/record_sotif.py --config configs/pair2_intervention.yaml --rss --friction 1.2
    python runner/record_sotif.py --config configs/pair2_intervention.yaml --rss --fog 70

Run against a headless server: CarlaUE4.sh ... -RenderOffScreen  (camera sensors still render).
"""

import argparse
import os
from dataclasses import replace

import numpy as np
import cv2
import carla

from main_runner import (load_cfg, import_class, ROOT, _make_agent,
                         _spawn_agent_sensors, _build_input_data, speed_ms)
from rss_supervisor import RssSupervisor
import sotif

W, H, FPS = 1280, 720, 20


def build_sotif(args):
    """SOTIF dict from CLI flags (overrides the config block)."""
    sot = {"glare": {"enabled": False}, "droplets": {"enabled": False},
           "friction": {"enabled": False}, "fog": {"enabled": False}}
    if args.glare:
        s, e = (int(x) for x in args.glare.split(":"))
        sot["glare"] = {"enabled": True, "ticks": [s, e]}
    if args.droplets:
        sot["droplets"] = {"enabled": True}
    if args.friction is not None:
        sot["friction"] = {"enabled": True, "value": args.friction}
    if args.fog is not None:
        sot["fog"] = {"enabled": True, "density": args.fog}
    return sot


def cond_label(sot):
    parts = []
    if sot["glare"].get("enabled"):
        parts.append("GLARE")
    if sot["droplets"].get("enabled"):
        parts.append("DROPLETS")
    if sot["friction"].get("enabled"):
        parts.append("FRICTION=%.1f" % sot["friction"]["value"])
    if sot["fog"].get("enabled"):
        parts.append("FOG=%d" % sot["fog"]["density"])
    return "+".join(parts) if parts else "DRY"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--ticks", type=int, default=250)
    ap.add_argument("--rss", action="store_true")
    ap.add_argument("--glare", type=str, default=None, help="tick window 'start:end'")
    ap.add_argument("--droplets", action="store_true")
    ap.add_argument("--friction", type=float, default=None, help="tire_friction value")
    ap.add_argument("--fog", type=float, default=None, help="fog_density")
    ap.add_argument("--ckpt", type=str, default=None)
    ap.add_argument("--agent", default="simlingo",
                    choices=("dummy", "simlingo", "orion", "uniad", "opendrivevla"),
                    help="녹화할 운전 에이전트 (전용 conda env 에서 실행할 것)")
    args = ap.parse_args()

    cfg = load_cfg(args.config)
    sot = build_sotif(args)
    cfg = replace(cfg, sotif=sot)
    label = cond_label(sot)
    ScenarioCls = import_class(cfg.scenario_class)

    media = os.path.join(ROOT, "media", "sotif")
    os.makedirs(media, exist_ok=True)
    fname = "%s.%s.%s%s.mp4" % (cfg.name, args.agent, label.replace("+", "_").replace("=", "").lower(),
                             ".rss" if args.rss else ".norss")
    out = os.path.join(media, fname)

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
    lead = scn.npcs[0]

    # CARLA-side SOTIF (friction/fog) — same as main_runner
    if sot["friction"].get("enabled"):
        tf = sotif.set_tire_friction(ego, sot["friction"]["value"])
        print("[sotif] tire_friction ->", tf, flush=True)
    if sot["fog"].get("enabled"):
        print("[sotif] fog ->", sotif.set_fog(world, sot["fog"]["density"]), flush=True)
    else:
        world.set_weather(carla.WeatherParameters.ClearNoon)

    # Step I: 에이전트 선택 가능하게(기존엔 "simlingo" 하드코딩).
    # orion/uniad/opendrivevla 도 같은 계약이라 그대로 녹화된다.
    # 단 각자 전용 conda env 에서 실행해야 하고, opendrivevla 는 odvla_server.py 가 떠 있어야 한다.
    agent = _make_agent(args.agent, world, ego, simlingo_ckpt=args.ckpt, sotif=sot)
    agent_sensors, buckets = _spawn_agent_sensors(world, ego, agent.sensor_specs)
    supervisor = RssSupervisor(world, ego) if args.rss else None
    # display-side degrader (mirrors what the agent feeds the model)
    disp_drops = sotif.Droplets() if sot["droplets"].get("enabled") else None
    model_sid = next((sp["id"] for sp in agent.sensor_specs if sp.get("id", "").startswith("rgb_")
                      and sp["id"] != "rgb_viz"), None) \
        or (agent.sensor_specs[0]["id"] if agent.sensor_specs else None)

    bp = world.get_blueprint_library()
    col_state = {"hit": False, "tick": -1}
    col = world.spawn_actor(bp.find("sensor.other.collision"), carla.Transform(), attach_to=ego)
    col.listen(lambda e: col_state["hit"] or col_state.update(hit=True, tick=col_state["tick"]))

    cam_bp = bp.find("sensor.camera.rgb")
    cam_bp.set_attribute("image_size_x", str(W))
    cam_bp.set_attribute("image_size_y", str(H))
    cam_bp.set_attribute("fov", "90")
    chase = {"img": None}
    cam = world.spawn_actor(cam_bp, carla.Transform(carla.Location(x=-7.0, z=4.0),
                            carla.Rotation(pitch=-12.0)), attach_to=ego)
    cam.listen(lambda d: chase.__setitem__("img", np.frombuffer(d.raw_data, np.uint8).reshape((H, W, 4))[:, :, :3].copy()))

    video = cv2.VideoWriter(out, cv2.VideoWriter_fourcc(*"mp4v"), FPS, (W, H))
    src = "startup"
    try:
        for _ in range(cfg.common.sim.warmup_ticks + 10):
            world.tick()
        f = ego.get_transform().get_forward_vector()
        ego.set_target_velocity(carla.Vector3D(f.x * cfg.common.cruise_speed_ms,
                                               f.y * cfg.common.cruise_speed_ms, 0.0))
        scn.start()
        for tick in range(args.ticks):
            col_state["tick"] = tick
            input_data = _build_input_data(buckets, ego, tick)
            base = agent.run_step(input_data, tick)
            if supervisor is not None:
                final, src = supervisor.restrict_control(base, tick)
            else:
                final = base
            ego.apply_control(final)
            scn.update(tick, world)
            world.tick()
            if supervisor is not None:
                supervisor.fetch_response(tick)
                supervisor.update(tick)

            frame = chase["img"]
            if frame is None:
                continue
            frame = np.ascontiguousarray(frame)
            # inset: the degraded model camera
            if model_sid is not None and model_sid in buckets:
                mc = buckets[model_sid][1][:, :, :3].copy()
                mc = sotif.degrade_image(np.dstack([mc, np.full(mc.shape[:2], 255, np.uint8)]),
                                         tick, sot, disp_drops)[:, :, :3]
                iw, ih = 360, 180
                mc = cv2.resize(mc, (iw, ih))
                cv2.rectangle(mc, (0, 0), (iw - 1, ih - 1), (255, 255, 255), 2)
                cv2.putText(mc, "model camera", (8, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                            (255, 255, 255), 1, cv2.LINE_AA)
                frame[10:10 + ih, W - iw - 10:W - 10] = mc

            crashed = col_state["hit"]
            color = (0, 0, 255) if crashed else (0, 255, 0)
            tag = "BASELINE" if "baseline" in cfg.name else "INTERVENTION"
            cv2.putText(frame, "%s  |  %s  |  %s" % (tag, label, "RSS ON" if args.rss else "RSS OFF"),
                        (20, 42), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 215, 255), 2, cv2.LINE_AA)
            cv2.putText(frame, "t=%3d  v=%4.1f m/s  trig=%s  COLLISION=%s"
                        % (tick, speed_ms(ego), scn.trigger_tick, crashed),
                        (20, 80), cv2.FONT_HERSHEY_SIMPLEX, 0.8, color, 2, cv2.LINE_AA)
            if supervisor is not None:
                cv2.putText(frame, "supervisor: %s  brake=%.2f thr=%.2f"
                            % (src, final.brake, final.throttle),
                            (20, 116), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 215, 255), 2, cv2.LINE_AA)
            video.write(frame)
        print("wrote video, collision=%s -> %s" % (col_state["hit"], out), flush=True)
    finally:
        video.release()
        cam.stop(); cam.destroy(); col.stop(); col.destroy()
        for se in agent_sensors:
            try:
                se.stop(); se.destroy()
            except Exception:
                pass
        if supervisor is not None:
            supervisor.cleanup()
        try:
            agent.cleanup()
        except Exception:
            pass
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
