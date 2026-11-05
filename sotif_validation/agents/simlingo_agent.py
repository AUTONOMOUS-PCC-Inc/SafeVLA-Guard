"""SimlingoAgent — minimal bridge from main_runner to
team_code.agent_simlingo.LingoAgent.

ROLE: only what is essential to let Simlingo decide a carla.VehicleControl from
a real RGB camera image. Mirrors DummyStraightAgent's interface
(run_step(input_data, tick) -> carla.VehicleControl).

WHAT WAS REMOVED (existed in earlier drafts, NOT needed for the PoC scenarios):
- GPS / IMU / GNSS sensors. Dummy didn't use them; we don't either. Inputs are
  stubbed inside run_step so LingoAgent.tick reads them without crashing, then
  the values are ignored because the target_point that Simlingo sees is
  patched to a fixed straight-ahead vector (see PATCH 1 below).
- Route plan in real CARLA coords + lat_ref/lon_ref override + RoutePlanner
  reconstruction. A trivial placeholder plan is provided only so LingoAgent._init
  doesn't crash; the runtime target_point is patched.
- UKF live tuning, fsolve GPS-reference estimation. Pre-Simlingo dummy didn't
  use these; their drift was a source of steer oscillation.
- Per-tick deep debug prints.

KEPT (the actually-needed bridge):
- LingoAgent.setup() to load the model + tokenizer.
- get_metric_info monkey-patch (referenced but undefined in team_code).
- inverse_conversion_2d monkey-patch -> always (50, 0) in ego frame. Verified
  via grep that it's only called for target_point + next_target_point inside
  agent_simlingo.tick, so this is the minimum-surface override that makes
  Simlingo see "drive 50 m straight ahead" regardless of GPS / compass / route.
- Camera spawn (real, via main_runner) -- vision is Simlingo's actual input.
- Speed (synthesized in main_runner from ego.get_velocity, mirrors leaderboard
  SpeedometerReader's forward-projection formula).
- NaN / inf guard on the returned VehicleControl.

The supervisor (runner/rss_supervisor.py) is unchanged; it still judges every
control Simlingo returns. If Simlingo's output is unsafe, RSS REJECTs and
brakes -- the safety claim is preserved.
"""
import math
import os
import sys

import carla
import numpy as np


SIMLINGO_REPO_ROOT = "/home/ubuntu/simlingo"
CARLA_SRC_PYTHONAPI = "/home/ubuntu/carla-src/PythonAPI/carla"
DEFAULT_CKPT = (SIMLINGO_REPO_ROOT
                + "/checkpoints/simlingo/checkpoints/epoch=013.ckpt/pytorch_model.pt")


def _ensure_simlingo_importable():
    """Add simlingo's package roots to sys.path (idempotent). CARLA's PythonAPI
    must come LAST in this list so it sits at the FRONT of sys.path after the
    insert(0, ...) loop: srunner does
    `from agents.navigation.global_route_planner import ...` which needs
    CARLA's real `agents` package, not our sotif_validation/agents/ dir."""
    for p in [SIMLINGO_REPO_ROOT,
              SIMLINGO_REPO_ROOT + "/team_code",
              SIMLINGO_REPO_ROOT + "/leaderboard",
              SIMLINGO_REPO_ROOT + "/scenario_runner",
              CARLA_SRC_PYTHONAPI]:
        if p not in sys.path:
            sys.path.insert(0, p)


def _minimal_global_plan(world, ego_transform):
    """A 3-waypoint placeholder route in the format LingoAgent._init expects.
    Values are intentionally trivial: the target_point Simlingo actually sees
    is patched in __init__ to a fixed (50, 0) in ego frame, so the contents of
    this route do not affect agent behavior. The plan exists only to keep
    agent._init / route_planner from crashing on empty data."""
    from srunner.tests.carla_mocks.agents.navigation.local_planner import RoadOption
    cmap = world.get_map()
    wp = cmap.get_waypoint(ego_transform.location, project_to_road=True,
                            lane_type=carla.LaneType.Driving)
    gps_plan, world_plan = [], []
    for d in (50.0, 100.0, 150.0):
        nxt = wp.next(d)
        if not nxt:
            break
        gps_plan.append(({"lat": 0.0, "lon": 0.0, "z": 0.0}, RoadOption.LANEFOLLOW))
        world_plan.append((nxt[0].transform, RoadOption.LANEFOLLOW))
    if len(world_plan) < 2:
        raise RuntimeError("could not build minimal route plan (lane.next() empty)")
    return gps_plan, world_plan


class SimlingoAgent:
    def __init__(self, world, ego, ckpt_path=None, save_path=None,
                 route_label="sotif_run", sotif=None):
        _ensure_simlingo_importable()

        # Step G: optional SOTIF image degradations (glare/droplets) applied to the
        # camera frames BEFORE Simlingo sees them. All off unless the scenario
        # config has a `sotif:` block. (friction/fog are CARLA-side, in main_runner.)
        from sotif import Droplets        # agents/ is on sys.path
        self._sotif = sotif or {}
        d = self._sotif.get("droplets", {})
        self._droplets = Droplets(**{k: v for k, v in d.items() if k != "enabled"}) \
            if d.get("enabled") else None

        # LingoAgent uses relative paths ("pretrained/...", "arial.ttf"); chdir
        # to the simlingo repo BEFORE importing team_code. We restore cwd in cleanup().
        self._original_cwd = os.getcwd()
        os.chdir(SIMLINGO_REPO_ROOT)

        ckpt = ckpt_path or DEFAULT_CKPT
        if not os.path.isfile(ckpt):
            raise FileNotFoundError(f"Simlingo checkpoint not found: {ckpt}")
        save_path = save_path or "/tmp/simlingo_eval"
        os.makedirs(save_path, exist_ok=True)
        os.environ["SAVE_PATH"] = save_path
        os.environ.setdefault("ROUTES", "sotif_validation/none")

        # Import after sys.path / cwd / env are ready.
        from team_code.agent_simlingo import LingoAgent

        # Determinism control (env-gated; default OFF = Simlingo's fast non-det config).
        # agent_simlingo sets cudnn.benchmark=True / deterministic=False (+ bf16) at import.
        #   SOTIF_DETERMINISTIC=1      -> cudnn deterministic + seed, use_deterministic(warn_only)
        #   SOTIF_DETERMINISTIC=strict -> same but warn_only=False (errors name any op lacking a
        #                                 deterministic kernel = concrete "why we can't" evidence)
        _det = os.environ.get("SOTIF_DETERMINISTIC")
        if _det in ("1", "strict"):
            import torch
            torch.backends.cudnn.benchmark = False
            torch.backends.cudnn.deterministic = True
            try:
                torch.use_deterministic_algorithms(True, warn_only=(_det != "strict"))
            except Exception as _e:
                print("[det] use_deterministic_algorithms:", _e, flush=True)
            torch.manual_seed(0); np.random.seed(0)
            print("[det] forced determinism (%s); CUBLAS_WORKSPACE_CONFIG=%s"
                  % (_det, os.environ.get("CUBLAS_WORKSPACE_CONFIG")), flush=True)

        # PATCH 1 (Step F rewrite): give Simlingo a REAL lane-center target
        # waypoint each tick, in ego frame, instead of the previous constant
        # (50, 0).
        #
        # WHY the constant was wrong: Simlingo's target point is trained as a
        # "carrot" fixed to the ROAD (world/lane coords). A constant (50, 0) is
        # fixed to the EGO frame, so it rotates WITH the car: any yaw error
        # points the target off-lane -> model steers further off -> target
        # rotates more -> positive feedback. That is the growing wobble, the
        # 2-lane excursions, and the eventual reverse-driving seen in the
        # 2026-06-26 GUI runs. A road-fixed target restores the lane-centering
        # restoring force the model depends on. (inverse_conversion_2d is only
        # called for target_point + next_target_point in LingoAgent.tick.)
        #
        # We compute it directly from the ego's CARLA transform + the map
        # (bypassing the stubbed GPS), reusing the ORIGINAL convention
        # (x = forward, y = lateral):  converted = R(yaw).T @ (tgt - ego).
        import team_code.transfuser_utils as _tu
        _carla_map = world.get_map()
        LANE_LOOKAHEAD_M = 25.0   # aim point distance along the lane centerline (tunable)
        LAT_SIGN = 1.0            # set to -1.0 if a test run shows inverted steering
        # Step F (wobble fix, 2026-06-28): the raw nearest-lane target below
        # (get_waypoint -> NEAREST lane center) FLIPS between adjacent lanes while
        # ego straddles the lane boundary mid-overtake; each flip jumps the target
        # ~3.5 m laterally -> the model's predicted path swings -> the ~1 m lane-to-
        # lane WEAVE seen in the GUI (pair1_int: ego_y -13.8 -> -12.7 -> -13.8 over
        # t100..160). Fix is on the TARGET INPUT, NOT the controller (rate-limiter
        # and PID-soften both FAILED -> see notes below): latch the committed lane
        # and only switch once ego is clearly (HYST past the boundary) into the new
        # lane. Unlike lane-LOCK (which forced one lane forever and collided), this
        # holds the *current* lane only through the crossing and releases into the
        # new one, so it never fights the model's overtake decision -- it only kills
        # the boundary flip-flop. Keeps the maneuver DECISIVE.
        LANE_SWITCH_HYST_M = 1.0
        _lane_state = {"lane_id": None}     # committed lane (closure-held across ticks)

        def _lat_off(_wp, _loc):
            """abs lateral distance (m) from _loc to _wp's lane centerline."""
            lt = _wp.transform.location
            wyaw = math.radians(_wp.transform.rotation.yaw)
            rx, ry = -math.sin(wyaw), math.cos(wyaw)
            return abs((_loc.x - lt.x) * rx + (_loc.y - lt.y) * ry)

        def _committed_wp(_near, _loc):
            """Lane to aim at, with hysteresis: hold the committed lane unless an
            adjacent same-direction lane is closer to ego by more than HYST."""
            cands = [_near]
            for nb in (_near.get_left_lane(), _near.get_right_lane()):
                if (nb is not None and nb.lane_type == carla.LaneType.Driving
                        and nb.lane_id * _near.lane_id > 0):     # same travel direction
                    cands.append(nb)
            prev = None
            if _lane_state["lane_id"] is not None:
                for w in cands:
                    if w.lane_id == _lane_state["lane_id"]:
                        prev = w
                        break
            if prev is None:                       # first tick, or lane lost across a
                _lane_state["lane_id"] = _near.lane_id   # road/junction -> (re)commit
                return _near
            if (_near.lane_id != prev.lane_id and
                    _lat_off(prev, _loc) - _lat_off(_near, _loc) > LANE_SWITCH_HYST_M):
                _lane_state["lane_id"] = _near.lane_id   # ego clearly moved into new lane
                return _near
            return prev                            # hold the committed lane

        # NOTE (Step F): a LANE-LOCK variant (force the target onto the ego's
        # starting lane via get_left/right_lane) was tried to force behavior B
        # (stay in lane 1, stop behind). It COLLIDED (tick 129): the locked
        # target pulling to lane 1 fought the model's overtake intent, ego ended
        # up half-committed between lanes and clipped the lead (the same failure
        # mode as the over-softened PID). Conclusion: this VLA's overtake instinct
        # cannot be safely overridden into pure lane-keeping. Reverted to the
        # nearest-lane target -- now with lane hysteresis (see _committed_wp below)
        # to remove the boundary flip-flop weave while keeping the maneuver free.
        def _lane_target_ego_frame(point=None, translation=None, yaw=None):
            tf = ego.get_transform()
            loc = tf.location
            ego_yaw = math.radians(tf.rotation.yaw)
            near = _carla_map.get_waypoint(loc, project_to_road=True,
                                           lane_type=carla.LaneType.Driving)
            if near is None:
                return np.array([LANE_LOOKAHEAD_M, 0.0])
            wp = _committed_wp(near, loc)
            nxt = wp.next(LANE_LOOKAHEAD_M)
            tgt = nxt[0].transform.location if nxt else loc
            dx = tgt.x - loc.x
            dy = tgt.y - loc.y
            fwd = math.cos(ego_yaw) * dx + math.sin(ego_yaw) * dy
            lat = (-math.sin(ego_yaw) * dx + math.cos(ego_yaw) * dy) * LAT_SIGN
            return np.array([fwd, lat])

        _tu.inverse_conversion_2d = _lane_target_ego_frame

        # AutonomousAgent.__init__ takes (carla_host, carla_port, debug); host/port
        # are unused by LingoAgent (it never opens its own carla.Client) but the
        # base ctor stores them.
        self._agent = LingoAgent(carla_host="localhost", carla_port=2000)

        # PATCH 2: get_metric_info is referenced but never defined in team_code
        # (likely a carla_garage leftover). Affects only metric logging.
        self._agent.get_metric_info = lambda: {}

        # "ckpt+label" form triggers LingoAgent.setup's branch that assigns
        # save_path_root = label, avoiding the None-concat that the
        # (route_index=None, no '+') branch would produce.
        self._agent.setup(f"{ckpt}+{route_label}")

        # Model-isolation determinism probe (env-gated SOTIF_MODEL_PROBE=1): on the first
        # model call, run the SAME model_input through self.model K extra times and report
        # the spread of pred_route (waypoints). Spread>0 => the model is non-deterministic on
        # IDENTICAL input (isolates the model from the closed loop / camera / chaos).
        if os.environ.get("SOTIF_MODEL_PROBE") == "1":
            import torch
            _orig_model = self._agent.model
            _pstate = {"done": False}

            def _probed(model_input, *a, **kw):
                out = _orig_model(model_input, *a, **kw)
                if not _pstate["done"]:
                    _pstate["done"] = True
                    try:
                        routes = []
                        for _ in range(5):
                            o = _orig_model(model_input, *a, **kw)
                            routes.append(o[1].float().detach().cpu().numpy())
                        R = np.stack(routes)
                        sp = np.abs(R.max(0) - R.min(0))
                        print("[model-probe] pred_route over 5 identical-input calls: "
                              "max|spread|=%.3e mean|spread|=%.3e dtype=%s"
                              % (sp.max(), sp.mean(), str(o[1].dtype)), flush=True)
                    except Exception as _e:
                        print("[model-probe] error:", _e, flush=True)
                return out
            self._agent.model = _probed

        # NOTE (Step F): tried turn_controller.inference_mode=True here to "fix"
        # the wobble; it made it WORSE (True -> ~2.4 m near-lookahead -> twitchy;
        # False -> farthest predicted point -> smoother). Reverted. The wobble is
        # NOT a lookahead-mode issue. Left at the setup() default (False).

        # NOTE (Step F): tried softening the lateral PID (k_p 3.118->1.6,
        # k_i 0.640->0.2) to gentle the lane change. It over-softened: ego could
        # no longer COMPLETE the overtake, ended up half-offset (y=-10.6 vs lead
        # -11.1), RSS read it as a side-pass (rss_unsafe=0 while closing at 7 m/s
        # on a STOPPED lead) and did not sustain braking -> corner collision at
        # tick 248. A half-committed maneuver is the worst case: neither a clean
        # overtake nor a clean stop-behind. Reverted to stock gains. The fix must
        # keep the maneuver DECISIVE (fully change lane, or fully stop behind).

        # Step F (chosen behavior = stay-in-lane + stop behind the lead):
        # instead of touching the controller, change the VLA's DECISION via the
        # instruction-following path Simlingo was trained on. With user_flag=1
        # and a custom_prompt, LingoAgent.tick builds the exact training format
        #   "<INSTRUCTION_FOLLOWING> Current speed: V m/s. Target waypoint: <TP>. {instr}"
        # (agent_simlingo.py:539-547). This suppresses the model's default
        # overtake instinct: keep the lane and decelerate to a stop behind the
        # vehicle ahead. Staying lane-centered also lets RSS see a true in-lane
        # lead and brake reliably (no half-offset blind spot). Wording uses
        # Simlingo's trained dreamer vocabulary ("Slow down", "come to a full
        # stop", lane keeping). user_flag/custom_prompt are plain attrs read
        # every tick; set once here after construction.
        # NOTE: an earlier instruction ended with "Slow down and come to a full
        # stop behind the vehicle in front." -> the model stopped IMMEDIATELY at
        # t=0 (brake=1.0, never moved) because "come to a full stop" reads as
        # "stop now", ignoring that the lead was 50 m ahead and moving. Dropped
        # the stop clause: keep a POSITIVE lane-keeping instruction only and let
        # normal car-following (the model brakes for obstacles) + RSS produce the
        # stop behind the lead naturally. "Follow the road" is Simlingo's trained
        # lane-follow command (map_command[4]).
        self._agent.user_flag = 1
        # Chosen behavior (2026-06-28 revision) = LANE-KEEPING + FOLLOW, no overtake.
        # WHY changed from the earlier "smooth overtake" prompt: Simlingo does not
        # hold the scenario cruise (13.9 m/s) -- it accelerates to ~20, so even the
        # NON-braking baseline lead (13.9 cruise, 50 m ahead) looks "slow", and the
        # overtake clause made ego change lanes + hunt speed in the baseline (which
        # should just follow straight). Dropping the overtake clause makes every
        # scenario stay in lane and let RSS brake for real hazards: baseline =
        # clean straight follow; pair1_int lead-brake & pair2 cut-in = stay in lane,
        # RSS hard-brakes (the stop-behind branch). More deterministic, RSS-centric;
        # removes the overtake weave too. (Trade-off: no overtake demo.)
        # CRITICAL FINDING (kept): the model does NOT understand negation -- ANY
        # prompt with the word "stop" froze the car (brake=1.0 from t=0), even
        # "Do NOT come to a stop". So the wording is PURELY POSITIVE, no "stop"/
        # "halt"/"slow down": follow the road, keep your lane, hold a safe gap.
        self._agent.custom_prompt = ("Follow the road and stay in your lane, keeping "
                                     "a steady speed and a safe distance behind the "
                                     "vehicle ahead.")

        # Placeholder route just so _init doesn't crash; values are not used
        # for actual navigation (target_point is patched above).
        gp_gps, gp_world = _minimal_global_plan(world, ego.get_transform())
        self._agent._global_plan = gp_gps
        self._agent._global_plan_world_coord = gp_world
        self._agent._init()

        # LingoAgent.tick reads self.control inside the UKF block. The first-tick
        # branch of LingoAgent.run_step would have set this, but _init() above
        # set self.initialized = True so that branch is skipped. Seed it manually.
        self._agent.control = carla.VehicleControl(steer=0.0, throttle=0.0, brake=1.0)

        # Only the RGB cameras Simlingo asks for get spawned. GPS / IMU /
        # speedometer are stubbed inside run_step (they exist in input_data so
        # LingoAgent.tick doesn't KeyError, but their values are ignored because
        # the target_point is patched).
        self.sensor_specs = [s for s in self._agent.sensors()
                              if s["type"] == "sensor.camera.rgb"]
        self._world = world
        self._ego = ego

        # NOTE (Step F): a steering RATE LIMITER was tried here to soften the
        # lane-change steer. It made things WORSE (ego pushed into a 3rd lane):
        # the model's raw output already self-corrects (+0.887 then -0.79 a few
        # ticks later), and capping |Δsteer| LAGGED that correction by several
        # ticks -> larger overshoot. Rate-limiting a closed loop adds phase lag.
        # Reverted. If the lane change still needs softening, do it WITHOUT loop
        # lag (e.g. lateral-PID damping, or a farther target lookahead).

    def run_step(self, input_data, tick):
        # Stub the sensor entries LingoAgent.tick reads but our pipeline ignores
        # downstream. (gps -> ukf state -> passed as 'translation' to the patched
        # inverse_conversion_2d -- ignored. imu -> compass -> same. speed comes
        # from main_runner's synthesized speedometer.)
        stubbed = dict(input_data)
        stubbed.setdefault("gps", (tick, np.array([0.0, 0.0, 0.0])))
        stubbed.setdefault("imu", (tick, np.array([0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0])))

        # Step G: degrade the camera frames (glare/droplets) before the model sees
        # them. Replaces entries in `stubbed` only (buckets untouched). No-op when
        # the sotif block is absent/disabled.
        if self._sotif and (self._sotif.get("glare", {}).get("enabled")
                            or self._droplets is not None):
            from sotif import degrade_image
            for spec in self.sensor_specs:
                sid = spec.get("id")
                if sid in stubbed and isinstance(stubbed[sid], tuple):
                    frame, arr = stubbed[sid]
                    stubbed[sid] = (frame, degrade_image(arr, tick, self._sotif, self._droplets))

        c = self._agent.run_step(stubbed, tick * 0.05)  # 20 Hz fixed dt

        # NaN / inf guard so a bad model output never reaches ego.apply_control
        # (or downstream RSS, which then complains about steeringAngle ~1e15).
        def _safe(x, lo, hi, default):
            try:
                f = float(x)
            except Exception:
                return default
            if math.isnan(f) or math.isinf(f):
                return default
            return max(lo, min(hi, f))

        steer = _safe(c.steer, -1.0, 1.0, 0.0)
        throttle = _safe(c.throttle, 0.0, 1.0, 0.0)
        brake = _safe(c.brake, 0.0, 1.0, 1.0)
        if tick % 5 == 0 or tick < 10:
            print(f"[sim] t={tick:3d} steer={steer:+.3f} thr={throttle:.2f} br={brake:.2f}",
                  flush=True)
        return carla.VehicleControl(steer=steer, throttle=throttle, brake=brake)

    def cleanup(self):
        try:
            self._agent.destroy()
        except Exception:
            pass
        try:
            os.chdir(self._original_cwd)
        except Exception:
            pass
