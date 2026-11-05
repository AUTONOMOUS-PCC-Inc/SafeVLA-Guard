"""Record the Step A lead-brake scenario to an mp4 (chase camera behind ego).

Headless-friendly: captures an RGB camera sensor each tick and writes frames with
OpenCV (no ffmpeg / no display needed).
"""

import os
import queue

import numpy as np
import cv2
import carla

TOWN = "Town06"
FIXED_DELTA = 0.05
WARMUP_TICKS = 2
SPEED_MS = 50.0 / 3.6
INIT_GAP = 18.0
TRIGGER_TICK = 100
RECORD_TICKS = 200          # 10 s, covers approach + collision (~tick147) + settle
SPAWN_INDEX = 0
W, H, FPS = 1280, 720, 20
OUT = os.path.join(os.path.dirname(__file__), "..", "media", "step_a_lead_brake.mp4")


def fwd_vel(actor):
    f = actor.get_transform().get_forward_vector()
    return carla.Vector3D(f.x * SPEED_MS, f.y * SPEED_MS, 0.0)


def main():
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    client = carla.Client("localhost", 2000)
    client.set_timeout(120.0)
    # Reloading the large Town06 map on a server that already has it segfaults this
    # build, so only load if the current map isn't already Town06.
    world = client.get_world()
    if TOWN not in world.get_map().name:
        world = client.load_world(TOWN)
    s = world.get_settings()
    s.synchronous_mode = True
    s.fixed_delta_seconds = FIXED_DELTA
    s.substepping = True
    s.max_substep_delta_time = 0.005
    s.max_substeps = 10
    world.apply_settings(s)

    bp = world.get_blueprint_library()
    sps = world.get_map().get_spawn_points()
    ego_spawn = sps[SPAWN_INDEX]
    f = ego_spawn.get_forward_vector()
    lead_spawn = carla.Transform(
        carla.Location(ego_spawn.location.x + f.x * INIT_GAP,
                       ego_spawn.location.y + f.y * INIT_GAP,
                       ego_spawn.location.z),
        ego_spawn.rotation)

    ego = world.spawn_actor(bp.find("vehicle.tesla.model3"), ego_spawn)
    lead = world.spawn_actor(bp.find("vehicle.audi.tt"), lead_spawn)

    cam_bp = bp.find("sensor.camera.rgb")
    cam_bp.set_attribute("image_size_x", str(W))
    cam_bp.set_attribute("image_size_y", str(H))
    cam_bp.set_attribute("fov", "90")
    cam_tf = carla.Transform(carla.Location(x=-7.0, z=4.0), carla.Rotation(pitch=-12.0))
    cam = world.spawn_actor(cam_bp, cam_tf, attach_to=ego)
    q = queue.Queue()
    cam.listen(q.put)

    video = cv2.VideoWriter(OUT, cv2.VideoWriter_fourcc(*"mp4v"), FPS, (W, H))

    try:
        for _ in range(WARMUP_TICKS):
            world.tick()
            q.get()
        ego.set_target_velocity(fwd_vel(ego))
        lead.set_target_velocity(fwd_vel(lead))

        for tick in range(RECORD_TICKS):
            ego.apply_control(carla.VehicleControl(throttle=0.5, steer=0.0, brake=0.0))
            if tick < TRIGGER_TICK:
                lead.set_target_velocity(fwd_vel(lead))
            else:
                lead.apply_control(carla.VehicleControl(throttle=0.0, brake=1.0, steer=0.0))
            world.tick()
            img = q.get()
            arr = np.frombuffer(img.raw_data, dtype=np.uint8).reshape((H, W, 4))[:, :, :3]
            arr = np.ascontiguousarray(arr)  # BGRA -> BGR (drop alpha)
            label = "t=%3d  brake@%d  ego throttle=0.5 (no avoid)" % (tick, TRIGGER_TICK)
            cv2.putText(arr, label, (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.8,
                        (0, 255, 0), 2, cv2.LINE_AA)
            video.write(arr)
        print("wrote", RECORD_TICKS, "frames")
    finally:
        video.release()
        cam.stop()
        cam.destroy()
        ego.destroy()
        lead.destroy()
        s = world.get_settings()
        s.synchronous_mode = False
        s.fixed_delta_seconds = None
        world.apply_settings(s)
    print("saved:", os.path.abspath(OUT))


if __name__ == "__main__":
    main()
