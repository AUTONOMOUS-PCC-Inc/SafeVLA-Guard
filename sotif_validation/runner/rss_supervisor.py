"""Runner-owned RSS supervisor (Step E 2c': sense + fail-safe + actuation + latch).

Purpose: judge the agent's proposed control against CARLA-integrated ad-rss-lib every tick
and actuate (RssRestrictor on ACCEPT/REJECT, fixed brake on fail-safe), moving the
verification burden onto deterministic components (principles #8/#9/#10).
Dependencies: carla (RSS-enabled egg: RssSensor + RssRestrictor); owned by main_runner.
Interface: __init__(world, ego, fault_inject_tick, failsafe_brake_pedal, latch_enabled);
  per tick -> fetch_response(tick); update(tick); restrict_control(dummy_control, tick)
  -> (carla.VehicleControl, src_label); metrics(tick); events(); cleanup().

Components:
  - fail-safe DECISION from deterministic conditions only (response_valid, frame staleness,
    force-invalid fault flag) -- never wall-clock (principle #7).
  - physics_control cached once (static; reused by RssRestrictor).
  - frame_offset measurement (RssSensor pipeline lag = world frame - response.frame; ==1).
  - brake-to-standstill latch (2c'): ignores transient isSafe flips at the RSS boundary so the
    closed loop is deterministic (see the STOP_SPEED_EPS / SAFE_RELEASE_TICKS comment below).
  - separate events for RSS-judgement REJECT vs fail-safe vs decision-source transitions.

API note: callback delivers a carla.RssResponse with .response_valid / .proper_response
/ .frame ; ProperResponse uses camelCase (.isSafe, .longitudinalResponse, ...).
"""

import math
import os
import queue

import carla

DEFAULT_BEFORE_LISTEN = 0.0
# Stale = response older than the current frame by more than this. Measured normal
# pipeline offset is a constant 1 frame (RSS response lags world by 1 tick), so >1 = stale.
STALE_FRAME_THRESHOLD = 1

# 2c' brake-to-standstill latch (state-based decision hold; refines principle #10).
# Problem: at the RSS safe-distance boundary the raw isSafe flag is PhysX-FP bistable.
# A time-based hold (5 ticks) did not fix it: after one tick of braking, isSafe flips
# at tick T and the per-run brake-RELEASE decision diverges DURING the maneuver (proven
# offline: divergence onset preceded any resolution window, so option-C windowing failed).
# Fix: once we REJECT, LATCH the brake and IGNORE transient isSafe flips until a STATE
# condition holds -- ego has stopped (speed < STOP_SPEED_EPS) OR raw isSafe has been
# sustained for SAFE_RELEASE_TICKS consecutive ticks. Sustained braking is deterministic
# (brake bit-identical across runs) -> trajectory deterministic -> raw RSS deterministic
# -> the rss_unsafe gate column becomes bit-identical even if it still chatters. This is
# the C-B release rule and matches the UNECE R157 controlled-stop intent (ignore transient
# flips, reach a safe state). The raw RSS response itself is never modified.
STOP_SPEED_EPS = 0.5        # m/s; ego "stopped" (well above the mm-cm position floor)
SAFE_RELEASE_TICKS = 10     # consecutive raw-safe ticks to release the latch (0.5 s @ 20 Hz)
# Step F: a LONGITUDINAL brake latch must NOT release on transient safety while ego is still
# fast -- else the VLA re-floors the throttle into a slowing/stopped lead and RSS re-engages too
# late to brake (pair1 rear-end, 2/10). Hold a longitudinal latch until ego slows below this.
# UNIFORM (all scenarios); lateral-only latches keep the quick release (no over-braking in
# baselines, where ego overtaking an adjacent NPC draws transient lateral flags).
LON_RELEASE_SPEED = 5.0     # m/s

# 2c' fault-injection = SUSTAINED fail-safe MRM-to-stop (was single-tick). Once forced invalid
# at fault_inject_tick, the supervisor holds the fixed fail-safe brake until ego reaches
# standstill (a deterministic, tick-driven controlled stop -- principle #7, no wall-clock),
# then recovers. failsafe_brake_pedal is calibrated so the mean deceleration stays within the
# UNECE R157 MRM limit (<= 4.0 m/s^2). This models "supervisor lost a usable RSS response ->
# bring ego to a minimum-risk stop", and lets us measure the MRM deceleration to standstill.


class RssSupervisor:
    def __init__(self, world, ego, fault_inject_tick=None, failsafe_brake_pedal=0.30,
                 latch_enabled=True):
        # failsafe_brake_pedal=0.30 calibrated (pair2 fault, sustained-to-stop): mean
        # deceleration 3.36 m/s^2, within UNECE R157 MRM (<= 4.0). See report/tables/mrm_measurement.
        self.world = world
        self.fault_inject_tick = fault_inject_tick
        self.failsafe_brake_pedal = failsafe_brake_pedal
        self.latch_enabled = latch_enabled    # 2c' ablation: False = live RssRestrictor every tick
        self.ego = ego                                        # for ego-speed latch release
        self.restrictor = carla.RssRestrictor()               # 2c actuation
        self.ego_physics = ego.get_physics_control()          # cached once (static)
        bp = world.get_blueprint_library()
        self._sensor = world.spawn_actor(bp.find("sensor.other.rss"),
                                          carla.Transform(), attach_to=ego)
        self._q = queue.Queue()
        self._sensor.listen(self._q.put)
        self._resp = None
        self._have_valid = False
        self.first_valid_tick = None
        self.last_frame_offset = None
        self._prev_unsafe = None     # RSS-judgement transitions
        self._prev_failsafe = None   # fail-safe transitions
        self._fault_active = False   # sustained fault-injection latch (until ego stops)
        self._pending = []
        # 2c' brake-to-standstill latch (actuation-decision state; raw RSS untouched)
        self._latched = False
        self._latch_lon = False      # was the active latch a longitudinal brake? (hold-while-fast)
        self._safe_count = 0         # consecutive raw-safe ticks while latched
        self._last_reject_control = None
        self._prev_src = None        # decision-source transitions (Gate 4 labels)

    def fetch_response(self, tick):
        """Blocking get for frame-sync (the timeout is only an anti-hang safety net,
        NOT a fail-safe input). Called once per tick AFTER world.tick()."""
        try:
            resp = self._q.get(timeout=2.0)
            while True:                                       # drain to latest
                try:
                    resp = self._q.get_nowait()
                except queue.Empty:
                    break
            self._resp = resp
            if resp.response_valid and not self._have_valid:
                self._have_valid = True
                self.first_valid_tick = tick
            self.last_frame_offset = self.world.get_snapshot().frame - resp.frame
        except queue.Empty:
            pass   # system hang guard; does not drive the fail-safe decision

    def is_failsafe(self, tick):
        """Deterministic fail-safe decision (no wall-clock). The fault-injection path is the
        sustained latch (_fault_active), maintained in restrict_control; the real conditions
        (invalid / stale response) are evaluated directly."""
        if self._fault_active:
            return True                                       # sustained force-invalid (fault-injection)
        if self._resp is None or not self._resp.response_valid:
            return True
        if self.last_frame_offset is not None and self.last_frame_offset > STALE_FRAME_THRESHOLD:
            return True
        return False

    def _rss_unsafe(self):
        if self._resp is None or not self._resp.response_valid:
            return DEFAULT_BEFORE_LISTEN
        return 0.0 if self._resp.proper_response.isSafe else 1.0

    def update(self, tick):
        """Compute decision + emit transition events. Called once per tick after
        fetch_response()."""
        if not self._have_valid:
            return
        failsafe = 1.0 if self.is_failsafe(tick) else 0.0
        unsafe = self._rss_unsafe()

        if os.environ.get("SOTIF_RSS_DEBUG") and self._resp is not None:   # diagnostic
            try:
                pr = self._resp.proper_response
                wm = self._resp.world_model
                ss = self._resp.situation_snapshot
                nobj = len(getattr(wm, "objects", []) or [])
                nsit = len(ss) if hasattr(ss, "__len__") else "?"
                ev = self.ego.get_velocity(); spd = (ev.x**2+ev.y**2+ev.z**2)**0.5
                print("[rssdbg t%3d] ego_v=%4.1f valid=%s isSafe=%s lon=%s | world_objs=%s situations=%s"
                      % (tick, spd, self._resp.response_valid, pr.isSafe,
                         pr.longitudinalResponse, nobj, nsit), flush=True)
            except Exception as _e:
                print("[rssdbg t%d] err: %s" % (tick, _e), flush=True)

        # RSS-judgement transition (only when NOT in fail-safe, so the two are distinct)
        if failsafe == 0.0 and self._prev_unsafe is not None and unsafe != self._prev_unsafe:
            pr = self._resp.proper_response
            data = ({"longitudinalResponse": str(pr.longitudinalResponse),
                     "lateralResponseRight": str(pr.lateralResponseRight),
                     "lateralResponseLeft": str(pr.lateralResponseLeft)}
                    if unsafe > 0 else {})
            self._pending.append({"name": "rss_to_unsafe" if unsafe > 0 else "rss_to_safe",
                                  "tick": tick, "data": data})
        # fail-safe transition (separate event label)
        if self._prev_failsafe is not None and failsafe != self._prev_failsafe:
            reason = ("fault_injected"
                      if (self.fault_inject_tick is not None and tick == self.fault_inject_tick)
                      else "response_invalid_or_stale")
            self._pending.append({"name": "fail_safe_triggered" if failsafe > 0 else "fail_safe_recovered",
                                  "tick": tick, "data": {"reason": reason,
                                                         "frame_offset": self.last_frame_offset}})
        self._prev_unsafe = unsafe
        self._prev_failsafe = failsafe

    def _ego_speed(self):
        v = self.ego.get_velocity()
        return math.sqrt(v.x * v.x + v.y * v.y + v.z * v.z)

    def _extend_route(self, lookahead=120.0):
        """RSS-horizon fix (Step F): without an explicit routing target the RSS sensor's
        auto-predicted route is short, so a STOPPED lead far ahead enters the world model
        only at close range -> RSS engages too late for a cruising ego to brake (pair1
        rear-ends 1-2/5; pair2's close cut-in was fine). Pin a routing target ~lookahead m
        ahead along the ego's lane each tick so RSS sees the lead early and brakes in time.
        Disable with SOTIF_RSS_ROUTE=0."""
        try:
            wp = self.world.get_map().get_waypoint(
                self.ego.get_location(), project_to_road=True, lane_type=carla.LaneType.Driving)
            nxt = wp.next(lookahead)
            if nxt:
                self._sensor.reset_routing_targets()
                self._sensor.append_routing_target(nxt[0].transform)
        except Exception:
            pass

    def _restrict(self, dummy_control):
        """Whole RssRestrictor output applied verbatim (principle #8; no-op on ACCEPT)."""
        return self.restrictor.restrict_vehicle_control(
            dummy_control, self._resp.proper_response,
            self._resp.ego_dynamics_on_route, self.ego_physics)

    def restrict_control(self, dummy_control, tick):
        """2c/2c' actuation. Returns (final VehicleControl, source label). Paths:
          startup               : no valid RSS yet -> dummy passes (don't brake before RSS ready)
          fail_safe             : invalid/stale/fault -> moderate fixed brake (RssRestrictor unusable)
          rss_reject_hard_brake : raw RSS REJECT -> RssRestrictor restriction (hard brake); latch on
          reject_latched_safety : latched, raw safe, holding brake while counting consecutive safe
                                  ticks toward release (transient isSafe flips ignored)
          reject_latched_speed  : latched release via the ego-stopped (speed<EPS) path
          accept_no_op          : not latched and raw ACCEPT -> RssRestrictor no-op
        Brake-to-standstill latch (C-B): once REJECT, ignore transient safe flips until ego
        stops OR raw isSafe is sustained SAFE_RELEASE_TICKS ticks. Uses the latest (frame N-1)
        response -> structural 1-tick actuation lag (offset=1). Emits decision-source events."""
        if os.environ.get("SOTIF_RSS_ROUTE") == "1":          # default OFF: a pinned straight
            self._extend_route()                              # route helps pair1 but breaks pair2's
            #                                                   cut-in longitudinal response (see notes)
        if not self._have_valid:
            return self._decided(dummy_control, "startup", tick)
        # sustained fault-injection latch: engage at the fault tick, hold until ego stops.
        if self.fault_inject_tick is not None:
            if tick == self.fault_inject_tick:
                self._fault_active = True
            elif self._fault_active and self._ego_speed() < STOP_SPEED_EPS:
                self._fault_active = False                    # MRM-to-stop complete -> recover
        if self.is_failsafe(tick):
            ctrl = carla.VehicleControl(throttle=0.0, brake=self.failsafe_brake_pedal, steer=0.0)
            return self._decided(ctrl, "fail_safe", tick)

        raw_reject = not self._resp.proper_response.isSafe
        if not self.latch_enabled:                            # ablation: no latch, live RssRestrictor each tick
            out = self._restrict(dummy_control)
            return self._decided(out, "rss_reject_hard_brake" if raw_reject else "accept_no_op", tick)
        if raw_reject:                                        # active hazard -> hard brake, (re)latch
            out = self._restrict(dummy_control)
            self._latched = True
            self._safe_count = 0
            self._last_reject_control = out
            self._latch_lon = (str(self._resp.proper_response.longitudinalResponse) != "None")
            return self._decided(out, "rss_reject_hard_brake", tick)

        if not self._latched:                                 # raw safe, no latch -> no-op
            return self._decided(self._restrict(dummy_control), "accept_no_op", tick)

        # latched & raw safe: hold brake, ignore the transient flip, test release conditions
        self._safe_count += 1
        if self._ego_speed() < STOP_SPEED_EPS:                # release path A: ego stopped
            self._latched, self._safe_count = False, 0
            return self._decided(self._last_reject_control, "reject_latched_speed", tick)
        if self._safe_count >= SAFE_RELEASE_TICKS:            # release path B: sustained safety
            if self._latch_lon and self._ego_speed() >= LON_RELEASE_SPEED:
                # longitudinal latch + ego still fast -> keep braking (don't let VLA re-accelerate
                # toward a slowing/stopped lead). Released once ego < LON_RELEASE_SPEED.
                return self._decided(self._last_reject_control, "reject_latched_safety", tick)
            self._latched, self._safe_count = False, 0
            return self._decided(self._restrict(dummy_control), "accept_no_op", tick)
        return self._decided(self._last_reject_control, "reject_latched_safety", tick)

    def _decided(self, ctrl, src, tick):
        """Record a decision-source transition event (only on change) and return (ctrl, src)."""
        if self._prev_src is not None and src != self._prev_src:
            self._pending.append({"name": "decision_" + src, "tick": tick, "data": {}})
        self._prev_src = src
        return ctrl, src

    def metrics(self, tick):
        return {"rss_unsafe": self._rss_unsafe(),
                "rss_failsafe": (1.0 if (self._have_valid and self.is_failsafe(tick)) else 0.0),
                "frame_offset": float(self.last_frame_offset if self.last_frame_offset is not None else 0)}

    def events(self):
        evs, self._pending = self._pending, []
        return evs

    def cleanup(self):
        try:
            self._sensor.stop()
            self._sensor.destroy()
        except Exception:
            pass
