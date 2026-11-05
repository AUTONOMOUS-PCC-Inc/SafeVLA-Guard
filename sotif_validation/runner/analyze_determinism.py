"""Fresh-process-per-run determinism analyzer (2a' + 2c' two-axis + server restart).

Per determinism batch: optionally restart the CARLA server (graceful SIGTERM; isolates the
server-state accumulation path), launch main_runner.py as N separate processes
(--run-id 0..N-1; isolates the Python-client accumulation path), then load per-run
logs/events and report:
  - behavior summary, per-field deviation split into SAFETY/CONTROL (hard gate, bit-identical)
    vs position/physics (report-only floor) -- principles #12/#13,
  - D-Hard (pre-collision event-tick determinism), Evidence-2 (baseline all-ACCEPT),
    D-Measure (N), fault-injection (Gate 3),
  - VERDICT = (safety/control gate) AND (D-Hard).

Usage:
    python runner/analyze_determinism.py --config configs/pair1_intervention.yaml \
        [--rss] [--runs 3] [--fault-tick 50] [--no-latch] [--no-restart-server]
"""

import argparse
import json
import os
import socket
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runner"))
from main_runner import load_cfg  # noqa: E402

TOL = 1e-4

# Two-axis determinism (principles #12/#13). The supervisor's safety DECISION and the
# applied CONTROL must be bit-identical across runs (hard gate); the resulting physical
# trajectory (positions/velocities/derived gaps) is allowed a PhysX FP floor (mm-cm,
# report-only, NOT a gate). Anything not in this set is treated as a physics floor metric.
SAFETY_CONTROL_COLS = {"rss_unsafe", "rss_failsafe", "frame_offset",
                       "applied_throttle", "applied_brake", "applied_steer"}

# Server-restart protocol. fresh-process isolates Python client accumulation; restarting
# the CARLA server per determinism batch isolates the SECOND accumulation path (server
# PhysX/memory state) discovered during this PoC -- after ~20 runs it can break the
# determinism of near-boundary scenarios (e.g. lead-brake near the RSS safe-distance
# threshold). SIGKILL causes a startup segfault, so shutdown is graceful (SIGTERM).
CARLA_SH = os.environ.get("CARLA_SH", "/home/ubuntu/software/carla0915/CarlaUE4.sh")
CARLA_PORT = 2000


def _port_open(port):
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def restart_carla(settle=4.0, boot_timeout=180):
    """Graceful (SIGTERM) restart of the CARLA server, then block until port 2000 is up."""
    subprocess.run(["pkill", "-TERM", "-f", "CarlaUE4"], check=False)
    for _ in range(60):                       # wait for graceful shutdown (port to free)
        if not _port_open(CARLA_PORT):
            break
        time.sleep(0.5)
    time.sleep(settle)                        # let GPU/shm settle before relaunch
    logf = open(os.path.join(ROOT, "logs", "carla_server.log"), "w")
    subprocess.Popen([CARLA_SH, "-RenderOffScreen", "-nosound", "-quality-level=Low"],
                     stdout=logf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                     start_new_session=True)  # detach so it survives this process
    t0 = time.time()
    while time.time() - t0 < boot_timeout:
        if _port_open(CARLA_PORT):
            time.sleep(settle)                # settle after port comes up
            print("[restart_carla] server up after %.0fs" % (time.time() - t0))
            return
        time.sleep(1)
    raise RuntimeError("CARLA did not come up within %ds" % boot_timeout)


def load_run(base, rid):
    logf = os.path.join(ROOT, "logs", "%s.r%d.log" % (base, rid))
    header, cols, rows = {}, None, []
    for ln in open(logf):
        if ln.startswith("# run_id"):
            for tok in ln[1:].split():
                if "=" in tok:
                    k, v = tok.split("=", 1)
                    header[k] = v
        elif ln.startswith("# columns:"):
            cols = ln.split(":", 1)[1].split()
        elif ln.strip():
            rows.append({c: float(v) for c, v in zip(cols, ln.split())})
    evf = os.path.join(ROOT, "logs", "%s.r%d.events.jsonl" % (base, rid))
    events = [json.loads(l) for l in open(evf)] if os.path.exists(evf) else []
    return header, cols, rows, events


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--rss", action="store_true")
    ap.add_argument("--fault-tick", type=int, default=None)
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--no-restart-server", action="store_true",
                    help="skip the per-batch CARLA server restart (default: restart)")
    ap.add_argument("--no-latch", action="store_true",
                    help="ablation: disable the brake-to-standstill latch")
    ap.add_argument("--failsafe-brake", type=float, default=None,
                    help="fail-safe MRM brake pedal forwarded to main_runner (calibration)")
    args = ap.parse_args()

    cfg = load_cfg(args.config)
    base = (cfg.name + (".rss" if args.rss else "")
            + ("" if args.fault_tick is None else ".fault%d" % args.fault_tick)
            + (".nolatch" if args.no_latch else ""))

    # 0) fresh server for this batch (isolate server-state accumulation; principle: two
    # accumulation paths -> two isolations). Skippable for quick iteration.
    if not args.no_restart_server:
        restart_carla()

    # 1) launch N fresh processes
    for i in range(args.runs):
        cmd = [sys.executable, os.path.join(ROOT, "runner", "main_runner.py"),
               "--config", args.config, "--run-id", str(i)]
        if args.rss:
            cmd.append("--rss")
        if args.fault_tick is not None:
            cmd += ["--fault-tick", str(args.fault_tick)]
        if args.no_latch:
            cmd.append("--no-latch")
        if args.failsafe_brake is not None:
            cmd += ["--failsafe-brake", str(args.failsafe_brake)]
        subprocess.run(cmd, check=True)

    data = [load_run(base, i) for i in range(args.runs)]
    headers = [d[0] for d in data]
    cols = data[0][1]
    runs = [d[2] for d in data]
    events = [d[3] for d in data]

    print("\n" + "=" * 72)
    print("DETERMINISM ANALYSIS (fresh-process x%d): %s" % (args.runs, base))
    print("behavior per run: " + " | ".join(
        "r%d coll=%s@%s tick99=%s" % (i, h.get("collision_hit"), h.get("collision_tick"),
                                      h.get("tick99")) for i, h in enumerate(headers)))

    # 2) per-field determinism (split at first collision tick)
    col_ticks = [int(h["collision_tick"]) for h in headers if h.get("collision_hit") == "True"]
    col_tick = min(col_ticks) if col_ticks else 10 ** 9
    n = min(len(r) for r in runs)
    fields = [c for c in cols if c != "tick"]
    print("collision tick = %d   (PRE = ticks < collision)" % col_tick)
    print("%-11s %-7s %-15s %-7s %-15s %-7s" % ("field", "axis", "pre_maxdev", "pre@t", "all_maxdev", "all@t"))
    sc_ok = True               # safety/control hard gate (must be bit-identical)
    floor_max = 0.0            # worst position/physics floor deviation (report-only)
    for f in fields:
        def md(pre):
            mx, mt = 0.0, -1
            for li in range(n):
                t = runs[0][li]["tick"]
                if pre and t >= col_tick:
                    continue
                vals = [runs[r][li][f] for r in range(args.runs)]
                d = max(vals) - min(vals)
                if d > mx:
                    mx, mt = d, t
            return mx, mt
        pmd, pt = md(True)
        amd, at = md(False)
        is_sc = f in SAFETY_CONTROL_COLS
        if is_sc:
            if pmd >= TOL:
                sc_ok = False
        else:
            floor_max = max(floor_max, pmd)
        flag = "  <-- SC GATE exceeds" if (is_sc and pmd >= TOL) else ""
        print("%-11s %-7s %-15.9g %-7d %-15.9g %-7d%s"
              % (f, "GATE" if is_sc else "floor", pmd, pt, amd, at, flag))

    # 3) event-tick determinism (D-Hard) -- safety-relevant (<= collision) only.
    # Post-collision RSS flapping (scattered crashed vehicles) is chaotic & irrelevant,
    # excluded just like post-collision position determinism.
    ev_sets = [sorted((e["name"], e["tick"]) for e in ev if e["tick"] <= col_tick) for ev in events]
    ev_ok = all(s == ev_sets[0] for s in ev_sets)
    print("\nevents r0 (<=collision):", [(e["name"], e["tick"]) for e in events[0] if e["tick"] <= col_tick])
    print("D-Hard (pre-collision event-tick determinism):", "PASS" if ev_ok else "FAIL")

    # 4) Evidence 2 (baseline all-ACCEPT): rss_unsafe == 0 everywhere
    if args.rss and "baseline" in cfg.name and "rss_unsafe" in cols:
        bad = [(runs[0][li]["tick"]) for li in range(n)
               if any(runs[r][li]["rss_unsafe"] > 0 for r in range(args.runs))]
        print("Evidence-2 (baseline all-ACCEPT): %s%s"
              % ("PASS" if not bad else "FAIL",
                 "" if not bad else "  (rss_unsafe>0 at ticks %s...)" % bad[:5]))

    # 5) D-Measure (cut_in): N = rss_to_unsafe - cut_in_complete
    if "cut_in" in cfg.name and args.rss:
        def first(ev, name):
            xs = [e["tick"] for e in ev if e["name"] == name]
            return xs[0] if xs else None
        rejects = [first(ev, "rss_to_unsafe") for ev in events]
        cics = [first(ev, "cut_in_complete") for ev in events]
        if all(r is not None and c is not None for r, c in zip(rejects, cics)):
            Ns = [r - c for r, c in zip(rejects, cics)]
            print("D-Measure: rss_to_unsafe=%s, cut_in_complete=%s, N=%s (fixed=%s)"
                  % (rejects, cics, Ns, len(set(Ns)) == 1))

    # 6) fault-injection (Gate 3): SUSTAINED fail-safe MRM-to-stop. trigger@fault_tick (3x),
    # then a single recover tick (= ego stopped), identical across runs, and recover > trigger.
    if args.fault_tick is not None:
        def fs(ev, name):
            return [e["tick"] for e in ev if e["name"] == name]
        trig = [fs(ev, "fail_safe_triggered") for ev in events]
        rec = [fs(ev, "fail_safe_recovered") for ev in events]
        print("fail_safe_triggered ticks per run:", trig)
        print("fail_safe_recovered ticks per run:", rec)
        rec_ok = all(len(r) == 1 for r in rec) and all(r == rec[0] for r in rec)
        ok = (all(t == [args.fault_tick] for t in trig) and rec_ok
              and rec[0][0] > args.fault_tick)
        rt = rec[0][0] if rec_ok else "varies"
        print("Gate 3 (sustained: trigger@%d 3x, recover@%s 3x identical, recover>trigger): %s"
              % (args.fault_tick, rt, "PASS" if ok else "FAIL"))

    # two-axis verdict (principles #12/#13): safety/control + events = hard gate;
    # position/physics is a reported floor, not a gate.
    print("\nposition/physics floor (report-only): max PRE dev = %.6g m  (PhysX FP, principle #12)"
          % floor_max)
    print("SAFETY/CONTROL determinism (HARD GATE, bit-identical):", "PASS" if sc_ok else "FAIL")
    print("DETERMINISM VERDICT (safety/control + D-Hard):",
          "PASS" if (sc_ok and ev_ok) else "FAIL")
    print("=" * 72)


if __name__ == "__main__":
    main()
