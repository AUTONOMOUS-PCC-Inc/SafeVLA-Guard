#!/usr/bin/env python
"""Post-run RSS validity check (2026-12-07 "E1 착수 보류" §5). Read-only; no harness change.

Per run it checks three things and writes one TSV row:
  1. steering (primary): for every tick t >= 1 where the RSS sidecar carries the ego steeringAngle,
     compare it with  -max_steer_rad * veh_steer[t-1]  (CARLA RssCheck.cpp:472-475; RSS uses the
     control applied on the previous tick). Any mismatch -> STEER_ANOMALY. Also reports the max
     steering angle RSS actually used (= steeringAngle / -veh_steer[t-1]) as a median in degrees.
     Catches wrong values that raise no error (e.g. 110.45 deg instead of 70 deg).
  2. console: lines containing "out of valid input range" or "scene no valid" in the run's
     console output (.out) -> RSS_INVALID (scenes rejected). Also parses steeringAngle values
     printed in those lines to estimate the multiplier on rejected ticks.
  3. world model (auxiliary, not a verdict on its own): ticks t >= 1 where an NPC is missing from
     the RSS world model (rss_in_obj{n}_in_world_model == 0).
Verdict: RSS_INVALID > STEER_ANOMALY > OK (UNCHECKED when no tick could be checked and no error).

Usage:
  python tools/rss_validity_check.py --max-steer-deg 70 --console-dir DIR [--console-dir DIR2]
         --out result.tsv LOG [LOG ...]
The console file for a run is <console-dir>/<execution_id>.out (execution_id from the log's
'# meta:' header, else the tag part of the file name).
"""
import argparse
import gzip
import json
import math
import os
import re
import statistics as st

ERR1, ERR2 = "out of valid input range", "scene no valid"
SA_RE = re.compile(r"steeringAngle:\s*([-+0-9.eE]+)")


def read_log(path):
    meta, cols, rows = {}, None, []
    for line in open(path):
        if line.startswith("# meta: "):
            meta = json.loads(line[8:])
        elif line.startswith("# columns:"):
            cols = line.split(":", 1)[1].split()
        elif line.startswith("#") or not line.strip():
            continue
        else:
            rows.append(dict(zip(cols, line.split())))
    return meta, rows


def ego_steering_angles(sidecar):
    """tick -> ego steeringAngle (rad) from the RSS sidecar (world model, else situation snapshot)."""
    out = {}
    if not os.path.exists(sidecar):
        return out
    with gzip.open(sidecar, "rt") as fh:
        next(fh, None)                                    # header line
        for line in fh:
            rec = json.loads(line)
            r = rec.get("response") or {}
            sa = None
            for sc in (r.get("world_model") or {}).get("scenes") or []:
                try:
                    sa = float(sc["egoVehicle"]["state"]["steeringAngle"]); break
                except Exception:
                    pass
            if sa is None:
                for s in (r.get("situation_snapshot") or {}).get("situations") or []:
                    try:
                        sa = float(s["egoVehicleState"]["objectState"]["steeringAngle"]); break
                    except Exception:
                        pass
            if sa is not None:
                out[int(rec["tick"])] = sa
    return out


def check(log, console_dirs, max_steer_deg, tol_abs=1e-3, tol_rel=1e-3):
    meta, rows = read_log(log)
    base = os.path.basename(log)
    eid = meta.get("execution_id") or re.sub(r"\.r\d+\.log$", "", base).split(".")[-1]
    steer_col = "veh_steer" if rows and "veh_steer" in rows[0] else "applied_steer"
    steer = {int(float(r["tick"])): float(r[steer_col]) for r in rows}
    sa = ego_steering_angles(log[:-4] + ".rss.jsonl.gz")
    kmax = math.radians(max_steer_deg)
    checked = mism = 0
    ratios, first_bad = [], None
    for t, a in sorted(sa.items()):
        if t < 1 or (t - 1) not in steer:
            continue
        exp = -kmax * steer[t - 1]
        checked += 1
        if abs(a - exp) > tol_abs + tol_rel * abs(exp):
            mism += 1
            first_bad = first_bad if first_bad is not None else t
        if abs(steer[t - 1]) > 1e-3:
            ratios.append(a / -steer[t - 1])
    used_deg = math.degrees(st.median(ratios)) if ratios else float("nan")
    # console
    con = None
    for d in console_dirs:
        p = os.path.join(d, eid + ".out")
        if os.path.exists(p):
            con = p; break
    e1 = e2 = 0
    con_angles = []
    if con:
        for line in open(con, errors="replace"):
            if ERR1 in line:
                e1 += 1
                m = SA_RE.search(line)
                if m:
                    try:
                        con_angles.append(float(m.group(1)))
                    except ValueError:
                        pass
            if ERR2 in line:
                e2 += 1
    # world model (auxiliary)
    wm_cols = [c for c in (rows[0].keys() if rows else []) if c.endswith("_in_world_model")]
    npc_n = len((meta.get("obj_map") or {})) or 1
    wm_missing = {}
    for c in wm_cols:
        n = int(c.split("rss_in_obj")[1].split("_")[0])
        if n > npc_n:
            continue
        wm_missing[c] = sum(1 for r in rows if int(float(r["tick"])) >= 1
                            and r.get("response_valid", "1.000000") not in ("0.000000", "nan")
                            and r[c] != "1.000000")
    if e1 or e2:
        verdict = "RSS_INVALID"
    elif mism:
        verdict = "STEER_ANOMALY"
    elif checked == 0:
        verdict = "UNCHECKED"
    else:
        verdict = "OK"
    return {"execution_id": eid, "verdict": verdict, "steer_col": steer_col,
            "steer_ticks_checked": checked, "steer_mismatch_ticks": mism,
            "first_mismatch_tick": "" if first_bad is None else first_bad,
            "rss_max_steer_used_deg": "%.2f" % used_deg if used_deg == used_deg else "",
            "expected_max_steer_deg": max_steer_deg,
            "console_file": con or "NOT_FOUND", "console_out_of_range_lines": e1,
            "console_scene_no_valid_lines": e2,
            "console_err_steer_angle_median_rad": "%.6g" % st.median(con_angles) if con_angles else "",
            "wm_missing_ticks_t1plus": ";".join("%s=%d" % (k.replace("rss_in_", "").replace("_in_world_model", ""), v)
                                                for k, v in wm_missing.items()),
            "log": log}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("logs", nargs="+")
    ap.add_argument("--console-dir", action="append", default=[])
    ap.add_argument("--max-steer-deg", type=float, default=70.0)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    res = [check(l, a.console_dir, a.max_steer_deg) for l in a.logs]
    keys = list(res[0].keys())
    with open(a.out, "w") as fh:
        fh.write("\t".join(keys) + "\n")
        for r in res:
            fh.write("\t".join(str(r[k]) for k in keys) + "\n")
    for r in res:
        print("%-14s %-55s steer %d/%d bad, used %s deg, console %d/%d, wm %s"
              % (r["verdict"], r["execution_id"][:55], r["steer_mismatch_ticks"], r["steer_ticks_checked"],
                 r["rss_max_steer_used_deg"], r["console_out_of_range_lines"],
                 r["console_scene_no_valid_lines"], r["wm_missing_ticks_t1plus"]))


if __name__ == "__main__":
    main()
