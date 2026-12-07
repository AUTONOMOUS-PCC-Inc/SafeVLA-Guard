"""P0 instrumentation (2026-11-10 추가실험지시서 §3, 2026-12-07 P0 결정 A·B·C).

Observation only. Every function here READS state after the tick's decision is made; nothing writes
to the world, the ego, the agent or the supervisor. main_runner calls:

  header_meta(...)         once, after actors/agent/supervisor exist -> dict for log header + sidecar
  tick_columns(...)        once per logged tick -> dict of new per-tick columns (appended after the
                           existing ones; existing columns keep their names, order and format)
  RssSidecar               gzip JSONL, one line per tick with the full ad_rss structures

Column definitions (sign conventions):
  rel_speed_ms  = (v_ego - v_npc) . f_ego   approach speed of ego toward NPC along ego heading
                  (m/s, > 0 = closing). v_* are CARLA world velocity vectors, f_ego the ego forward
                  unit vector at the same tick.
  ttc_s         = gap_lon_m_harness / rel_speed_ms when rel_speed_ms > 0, else NaN (not closing).
                  gap is the existing harness bumper gap column gap_lon (main_runner.lon_gap).
  gap_lon_m / d_safe_lon_m / d_safe_lat_{l,r}_m / gap_lat_{l,r}_m are RSS's OWN numbers
                  (rss_state_snapshot.individualResponses[obj1].*.rssStateInformation).
  rss_in_obj{n}_* : what RSS received for object n (lane coordinates, ad_rss world model).
  gt_obj{n}_*     : the same object's CARLA actor state at the same tick (world frame).
  obj1 = scenario NPC 0 (lead / cut-in vehicle), obj2 = NPC 1 if present. Mapping is written once
  in the header (ad_rss objectId == CARLA actor id).
"""
import gzip
import json
import math

SCHEMA_VERSION = "p0-1"
RSS_IN_SOURCE = "ground_truth"   # CARLA 0.9.15 RssSensor.cpp:308, RssCheck.cpp:422/454-455/886
BRAKE_SOURCES = ("rss_reject_hard_brake", "reject_latched_safety", "reject_latched_speed")
NAN = float("nan")
MAX_OBJ = 2


def _f(x):
    """ad_rss / ad_map scalar -> float (they implement __float__); NaN if unavailable."""
    try:
        return float(x)
    except Exception:
        return NAN


def ser(o, depth=0):
    """Generic, unselective serializer for boost-python ad_rss/carla structures (decision C:
    store everything, select later). Scalars -> float/int/bool/str, vectors -> list, structs ->
    dict of public non-callable attributes."""
    if depth > 12:
        return repr(o)
    if isinstance(o, int) and type(o) not in (int, bool):   # boost-python enum (int subclass)
        return str(o)
    if o is None or isinstance(o, (bool, int, str)):
        return o
    if isinstance(o, float):
        return o if math.isfinite(o) else repr(o)
    t = type(o).__name__
    # enums (boost-python enums subclass int; also expose .name)
    if hasattr(o, "name") and hasattr(o, "real") and not hasattr(o, "__dict__"):
        return str(o)
    try:                                           # ad physics/map scalars
        if hasattr(o, "getMin") or t in ("Speed", "Distance", "Acceleration", "Duration",
                                         "Angle", "AngularVelocity", "ENUHeading", "TimeIndex"):
            v = float(o)
            return v if math.isfinite(v) else repr(v)
    except Exception:
        pass
    if hasattr(o, "__len__") and hasattr(o, "__getitem__") and not isinstance(o, dict):
        try:
            return [ser(e, depth + 1) for e in o]
        except Exception:
            pass
    out = {}
    for a in dir(o):
        if a.startswith("_") or a in ("assign", "name", "names", "values", "real", "imag",
                                      "numerator", "denominator"):
            continue
        try:
            v = getattr(o, a)
        except Exception:
            continue
        if callable(v):
            continue
        out[a] = ser(v, depth + 1)
    if out:
        return out
    try:
        v = float(o)
        return v if math.isfinite(v) else repr(v)
    except Exception:
        return str(o)


def rss_params(sensor):
    """RSS parameters actually in effect on the sensor (read once at run start)."""
    out = {}
    for a in ("ego_vehicle_dynamics", "other_vehicle_dynamics", "pedestrian_dynamics",
              "road_boundaries_mode", "routing_targets"):
        try:
            out[a] = ser(getattr(sensor, a))
        except Exception as e:                      # property absent in this build
            out[a] = "unavailable: %s" % type(e).__name__
    return out


def header_meta(execution_id, supervisor_mode, agent, npcs, supervisor, extra=None):
    meta = {"schema_version": SCHEMA_VERSION, "execution_id": execution_id,
            "supervisor_mode": supervisor_mode, "rss_in_source": RSS_IN_SOURCE,
            "obj_map": {"obj%d" % (i + 1): {"carla_actor_id": a.id, "type_id": a.type_id}
                        for i, a in enumerate(npcs[:MAX_OBJ])},
            "agent_meta": getattr(agent, "sotif_meta", None)}
    if supervisor is not None:
        meta["rss_params"] = rss_params(supervisor._sensor)
    if extra:
        meta.update(extra)
    return meta


def _vec(v):
    return (v.x, v.y, v.z)


def _actor_state(a):
    tf, v, acc = a.get_transform(), a.get_velocity(), a.get_acceleration()
    f = tf.get_forward_vector()
    spd = math.sqrt(v.x * v.x + v.y * v.y + v.z * v.z)
    acc_lon = acc.x * f.x + acc.y * f.y + acc.z * f.z
    return {"x": tf.location.x, "y": tf.location.y, "yaw": tf.rotation.yaw, "speed": spd,
            "accel": acc_lon}


def _rss_obj(resp, actor_id):
    """Object as RSS saw it: first scene whose object.objectId == actor id."""
    try:
        for sc in resp.world_model.scenes:
            ob = sc.object
            if int(ob.objectId) == int(actor_id):
                vel = ob.velocity
                regs = list(ob.occupiedRegions)
                r0 = regs[0] if regs else None
                return {"speed_lon_min": _f(vel.speedLonMin), "speed_lon_max": _f(vel.speedLonMax),
                        "speed_lat_min": _f(vel.speedLatMin), "speed_lat_max": _f(vel.speedLatMax),
                        "lon_range_min": _f(r0.lonRange.minimum) if r0 else NAN,
                        "lon_range_max": _f(r0.lonRange.maximum) if r0 else NAN,
                        "lat_range_min": _f(r0.latRange.minimum) if r0 else NAN,
                        "lat_range_max": _f(r0.latRange.maximum) if r0 else NAN,
                        "n_regions": float(len(regs)), "in_world_model": 1.0}
    except Exception:
        pass
    return {"speed_lon_min": NAN, "speed_lon_max": NAN, "speed_lat_min": NAN,
            "speed_lat_max": NAN, "lon_range_min": NAN, "lon_range_max": NAN,
            "lat_range_min": NAN, "lat_range_max": NAN, "n_regions": NAN, "in_world_model": 0.0}


def _rss_state(resp, actor_id):
    """RSS's own distances for the object (lon + lat left/right)."""
    out = {"d_safe_lon_m": NAN, "gap_lon_m": NAN, "d_safe_lat_l_m": NAN, "d_safe_lat_r_m": NAN,
           "gap_lat_l_m": NAN, "gap_lat_r_m": NAN, "rss_obj_lon_safe": NAN,
           "rss_obj_lat_l_safe": NAN, "rss_obj_lat_r_safe": NAN}
    try:
        for st in resp.rss_state_snapshot.individualResponses:
            if int(st.objectId) != int(actor_id):
                continue
            lo, ll, lr = st.longitudinalState, st.lateralStateLeft, st.lateralStateRight
            out.update(d_safe_lon_m=_f(lo.rssStateInformation.safeDistance),
                       gap_lon_m=_f(lo.rssStateInformation.currentDistance),
                       d_safe_lat_l_m=_f(ll.rssStateInformation.safeDistance),
                       d_safe_lat_r_m=_f(lr.rssStateInformation.safeDistance),
                       gap_lat_l_m=_f(ll.rssStateInformation.currentDistance),
                       gap_lat_r_m=_f(lr.rssStateInformation.currentDistance),
                       rss_obj_lon_safe=float(bool(lo.isSafe)),
                       rss_obj_lat_l_safe=float(bool(ll.isSafe)),
                       rss_obj_lat_r_safe=float(bool(lr.isSafe)))
            break
    except Exception:
        pass
    g = [v for v in (out["gap_lat_l_m"], out["gap_lat_r_m"]) if not math.isnan(v)]
    out["gap_lat_m"] = min(g) if g else NAN
    return out


def tick_columns(tick, execution_id, world, ego, npcs, agent, supervisor, sup_control, src,
                 collision, gap_lon_harness, lane_drift_m):
    """New per-tick columns. Called after world.tick() and supervisor.update() for this tick."""
    c = {"execution_id": execution_id}
    try:
        c["sim_time_s"] = world.get_snapshot().timestamp.elapsed_seconds
    except Exception:
        c["sim_time_s"] = NAN
    resp = getattr(supervisor, "_resp", None) if supervisor is not None else None
    valid = bool(resp is not None and resp.response_valid)

    # --- RSS input: ego as RSS used it (ego_dynamics_on_route) ---
    e = resp.ego_dynamics_on_route if resp is not None else None
    c["rss_in_ego_x"] = _f(e.ego_center.x) if e is not None else NAN
    c["rss_in_ego_y"] = _f(e.ego_center.y) if e is not None else NAN
    c["rss_in_ego_yaw"] = _f(e.ego_heading) if e is not None else NAN      # ENU heading, rad
    c["rss_in_ego_speed"] = _f(e.ego_speed) if e is not None else NAN
    c["rss_in_ego_accel"] = _f(e.route_accel_lon) if e is not None else NAN
    c["rss_in_source"] = RSS_IN_SOURCE
    # --- RSS input objects (lane coords) + CARLA ground truth (world frame) ---
    for i in range(MAX_OBJ):
        n = i + 1
        a = npcs[i] if i < len(npcs) else None
        ro = _rss_obj(resp, a.id) if (resp is not None and a is not None) else _rss_obj(None, -1)
        for k, v in ro.items():
            c["rss_in_obj%d_%s" % (n, k)] = v
        gs = _actor_state(a) if a is not None else dict.fromkeys(("x", "y", "yaw", "speed", "accel"), NAN)
        for k, v in gs.items():
            c["gt_obj%d_%s" % (n, k)] = v
    # --- RSS output ---
    c.update(_rss_state(resp, npcs[0].id) if (resp is not None and npcs) else _rss_state(None, -1))
    if resp is not None:
        pr = resp.proper_response
        c["longitudinal_response"] = str(pr.longitudinalResponse)
        c["lateral_response_l"] = str(pr.lateralResponseLeft)
        c["lateral_response_r"] = str(pr.lateralResponseRight)
    else:
        c["longitudinal_response"] = c["lateral_response_l"] = c["lateral_response_r"] = "NA"
    c["response_valid"] = float(valid)
    # --- control chain ---
    t = getattr(agent, "sotif_trace", None) or {}
    for k in ("model_steer", "model_throttle", "model_brake", "post_gov_throttle",
              "post_gov_brake", "lks_corr_steer", "post_lks_steer"):
        c[k] = float(t[k]) if k in t else NAN
    c["lks_ok"] = float(t["lks_ok"]) if "lks_ok" in t else NAN
    if sup_control is not None:
        c["rss_restrict_steer"] = sup_control.steer
        c["rss_restrict_throttle"] = sup_control.throttle
        c["rss_restrict_brake"] = sup_control.brake
    else:
        c["rss_restrict_steer"] = c["rss_restrict_throttle"] = c["rss_restrict_brake"] = NAN
    off = getattr(supervisor, "last_frame_offset", None) if supervisor is not None else None
    c["frame_offset_ticks"] = float(off) if off is not None else NAN
    c["rss_decision_src"] = src if src else "NA"
    # --- state / events ---
    ve, f = ego.get_velocity(), ego.get_transform().get_forward_vector()
    c["ego_speed_ms"] = math.sqrt(ve.x * ve.x + ve.y * ve.y + ve.z * ve.z)
    if npcs:
        vn = npcs[0].get_velocity()
        c["npc_speed_ms"] = math.sqrt(vn.x * vn.x + vn.y * vn.y + vn.z * vn.z)
        rel = (ve.x - vn.x) * f.x + (ve.y - vn.y) * f.y + (ve.z - vn.z) * f.z
    else:
        c["npc_speed_ms"], rel = NAN, NAN
    c["rel_speed_ms"] = rel
    c["ttc_s"] = (gap_lon_harness / rel) if (rel == rel and rel > 0 and gap_lon_harness == gap_lon_harness) else NAN
    c["lane_drift_m"] = lane_drift_m
    c["collision"] = float(bool(collision["hit"]) and collision["tick"] <= tick)
    c["intervention"] = float(src in BRAKE_SOURCES)        # monitor-only: would-have-intervened
    c["failsafe_active"] = float(src == "fail_safe")
    return c


class RssSidecar:
    """gzip JSONL: line 1 = header (execution_id, supervisor_mode, schema, rss params, obj map);
    then one line per tick with the full, unselected ad_rss structures of the RSS response."""

    def __init__(self, path, header):
        self.path = path
        self.fh = gzip.open(path, "wt", encoding="utf-8")
        self.fh.write(json.dumps({"header": header}, ensure_ascii=False) + "\n")

    def write(self, tick, sim_time_s, supervisor):
        resp = getattr(supervisor, "_resp", None)
        rec = {"tick": tick, "sim_time_s": sim_time_s}
        if resp is None:
            rec["response"] = None
        else:
            rec["response"] = {"frame": resp.frame, "response_valid": bool(resp.response_valid),
                               "proper_response": ser(resp.proper_response),
                               "rss_state_snapshot": ser(resp.rss_state_snapshot),
                               "situation_snapshot": ser(resp.situation_snapshot),
                               "world_model": ser(resp.world_model),
                               "ego_dynamics_on_route": ser(resp.ego_dynamics_on_route)}
        self.fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def close(self):
        try:
            self.fh.close()
        except Exception:
            pass
