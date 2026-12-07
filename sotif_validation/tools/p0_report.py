#!/usr/bin/env python
"""P0 report builder (read-only over run outputs).

Inputs : campaigns/run_p0.sh outputs (ledger, result JSONs, per-tick logs, RSS sidecars)
Outputs (in --out):
  p0_dstyle.csv        campaign-D master schema, computed by the ORIGINAL D script
                       (compute_columns_c.py, passed via --cc) for like-for-like comparison
  p0_per_run.csv       one row per attempt: ledger + D-style columns + P0 result fields
  p0_nan_ratio.csv     NaN/NA ratio per per-tick column over all successful runs
  p0_compare.csv       P0 vs campaign D (pilot n10 / D480 normal) distributions per cell
  p0_md5.txt           md5 of every file delivered
Usage:
  python tools/p0_report.py --runs /home/ubuntu/p0_runs --logs logs --cc <compute_columns_c.py>
         --dpilot <D pilot csv> --d480 <D480 master csv> --out /home/ubuntu/p0_runs/report
"""
import argparse
import csv
import glob
import hashlib
import json
import os
import statistics as st
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_monitor_only as cmo  # noqa: E402

COND = "정상"   # "정상" (campaign D condition label)
P0_FIELDS = ["execution_id", "supervisor_mode", "started_utc", "collision", "collision_tick",
             "intervention", "intervention_tick", "n_long_unsafe", "unsafe_any", "unsafe_any_tick",
             "n_unsafe_ticks", "first_valid_unsafe", "unsafe_any_event", "n_rss_to_unsafe_events",
             "min_gap_lon", "trigger_tick", "wall"]


def md5(p):
    h = hashlib.md5()
    with open(p, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def read_csv(p):
    with open(p, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def read_log(p):
    cols, rows = None, []
    for line in open(p):
        if line.startswith("# columns:"):
            cols = line.split(":", 1)[1].split()
        elif line.startswith("#") or not line.strip():
            continue
        else:
            rows.append(line.split())
    return cols, rows


def dist(vals):
    v = [float(x) for x in vals if x not in ("", None)]
    if not v:
        return "n=0"
    return "n=%d min=%.2f med=%.2f max=%.2f" % (len(v), min(v), st.median(v), max(v))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", required=True)
    ap.add_argument("--logs", required=True)
    ap.add_argument("--cc", required=True)
    ap.add_argument("--dpilot", required=True)
    ap.add_argument("--d480", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    ledger = read_csv_tsv(os.path.join(a.runs, "p0_ledger.tsv"))

    dstyle = os.path.join(a.out, "p0_dstyle.csv")
    if os.path.exists(dstyle):
        os.remove(dstyle)
    per_run, ok_logs = [], []
    for r in ledger:
        row = dict(r)
        js = os.path.join(a.runs, "json", r["execution_id"] + ".json")
        res = json.load(open(js)) if os.path.exists(js) else {}
        for k in P0_FIELDS:
            row["p0_" + k] = res.get(k, "")
        log = r["log"]
        if log and not os.path.isabs(log):
            log = os.path.join(os.path.dirname(os.path.abspath(a.logs)), log)
        if r["exit"] == "0" and log and os.path.exists(log):
            ok_logs.append(log)
            cell = res.get("config", r["config"])
            subprocess.run([sys.executable, a.cc, cell, COND, r["run"], js, log, r["wall_s"], dstyle],
                           check=False, stdout=subprocess.DEVNULL)
            ok, msg = cmo.check(log)
            row["check_monitor_only"] = ("PASS " if ok else "FAIL ") + msg
            sc = log[:-4] + ".rss.jsonl.gz"
            row["sidecar_bytes"] = os.path.getsize(sc) if os.path.exists(sc) else ""
            row["sidecar_path"] = sc if os.path.exists(sc) else ""
        per_run.append(row)

    ds = read_csv(dstyle) if os.path.exists(dstyle) else []
    by_eid = {}
    for d, r in zip(ds, [r for r in per_run if r.get("check_monitor_only")]):
        by_eid[r["execution_id"]] = d
    for r in per_run:
        for k, v in by_eid.get(r["execution_id"], {}).items():
            r["d_" + k] = v
    keys = []
    for r in per_run:
        for k in r:
            if k not in keys:
                keys.append(k)
    write_csv(os.path.join(a.out, "p0_per_run.csv"), keys, per_run)

    # NaN ratio per column over all successful runs
    tot, nan, order = {}, {}, []
    for lg in ok_logs:
        cols, rows = read_log(lg)
        for i, c in enumerate(cols):
            if c not in tot:
                order.append(c)
                tot[c] = nan[c] = 0
            for rw in rows:
                tot[c] += 1
                nan[c] += rw[i] in ("nan", "NA")   # "None" is a valid RSS response value
    write_csv(os.path.join(a.out, "p0_nan_ratio.csv"), ["column", "cells", "nan_or_na", "ratio"],
              [{"column": c, "cells": tot[c], "nan_or_na": nan[c],
                "ratio": "%.4f" % (nan[c] / tot[c] if tot[c] else 0)} for c in order])

    # comparison vs campaign D
    pilot = read_csv(a.dpilot)
    d480 = [r for r in read_csv(a.d480) if r.get("condition") == COND]
    refs = [("D_pilot_2026-08-11", "pair1_lead_brake_intervention_orion", pilot)]
    for cell in sorted({r["cell"] for r in d480}):
        refs.append(("D480_2026-08-19", cell, [r for r in d480 if r["cell"] == cell]))
    comp = []
    metrics = ["min_euclid_m", "min_gap_lon_signed", "intervention_tick", "trigger_tick",
               "ttc_min_s", "ego_speed_kmh_mean", "ego_speed_kmh_max", "wall_s"]
    p0_cells = sorted({d["cell"] for d in ds})
    for src, cell, rows in refs + [("P0", c, [d for d in ds if d["cell"] == c]) for c in p0_cells]:
        if src != "P0" and cell not in p0_cells:
            continue
        rec = {"source": src, "cell": cell, "n": len(rows),
               "collisions": sum(r.get("collision") == "Y" for r in rows),
               "interventions": sum(r.get("intervention") == "Y" for r in rows)}
        for m in metrics:
            rec[m] = dist([r.get(m) for r in rows])
        comp.append(rec)
    write_csv(os.path.join(a.out, "p0_compare.csv"),
              ["source", "cell", "n", "collisions", "interventions"] + metrics, comp)

    # md5 of everything delivered
    files = [os.path.join(a.runs, "p0_ledger.tsv"), os.path.join(a.runs, "p0_progress.log")]
    files += sorted(glob.glob(os.path.join(a.runs, "json", "*.json")))
    files += sorted(glob.glob(os.path.join(a.runs, "out", "*.out")))
    for lg in ok_logs:
        base = lg[:-4]
        files += [p for p in (lg, base + ".events.jsonl", base + ".rss.jsonl.gz") if os.path.exists(p)]
    files += sorted(glob.glob(os.path.join(a.out, "p0_*.csv")))
    with open(os.path.join(a.out, "p0_md5.txt"), "w") as fh:
        for p in files:
            if os.path.exists(p):
                fh.write("%s  %s\n" % (md5(p), p))
    print("runs=%d ok=%d -> %s" % (len(per_run), len(ok_logs), a.out))


def read_csv_tsv(p):
    with open(p, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def write_csv(p, keys, rows):
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=keys, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)


if __name__ == "__main__":
    main()
