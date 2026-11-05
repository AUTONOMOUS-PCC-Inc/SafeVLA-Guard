"""Run many simulations across N parallel headless CARLA servers, aggregate results.

Foundation for experiment sweeps (e.g. Monte-Carlo collision rate: condition x RSS on/off x N).
Each task is a fresh `main_runner.py` subprocess bound to one server via --carla-port; one worker
thread per server pulls tasks from a shared queue; a dead/timed-out server is restarted and the task
retried. Results come back via main_runner's --result-json.

Usage:
    PYTHONPATH=<carla-egg> python runner/parallel_runner.py --plan plans/sotif_sweep.json
    python runner/parallel_runner.py --plan - <<'JSON'      # or inline
    {"n_servers":4,"jobs":[{"label":"p2_dry_rss","config":"configs/pair2_intervention.yaml",
                            "rss":true,"agent":"simlingo","runs":10}]}
    JSON

Plan job fields: label, config, rss(bool), agent(default simlingo), runs(int),
                 glare("a:b"), droplets(bool), friction(float), fog(float).
Servers are headless (-RenderOffScreen) on ports base_port + i*port_step (default 2000, step 4).
"""
import argparse
import json
import os
import subprocess
import sys
import threading
import time
import queue

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CARLA_DIR = os.path.expanduser("~/software/carla0915")
CARLA_SH = os.path.join(CARLA_DIR, "CarlaUE4.sh")
PY = sys.executable
RESULT_DIR = "/tmp/parallel_results"


def carla_ready(port, timeout=2.0):
    try:
        import carla
        c = carla.Client("localhost", port); c.set_timeout(timeout)
        c.get_server_version(); return True
    except Exception:
        return False


def kill_carla(port):
    subprocess.run(["pkill", "-9", "-f", "carla-rpc-port=%d" % port],
                   stderr=subprocess.DEVNULL)


def start_carla(port, wait=140):
    kill_carla(port); time.sleep(2)
    logf = open(os.path.join(ROOT, "logs", "carla_%d.log" % port), "w")
    subprocess.Popen([CARLA_SH, "-carla-rpc-port=%d" % port, "-quality-level=Epic",
                      "-RenderOffScreen"], cwd=CARLA_DIR, stdout=logf, stderr=logf)
    t0 = time.time()
    while time.time() - t0 < wait:
        if carla_ready(port):
            print("[pool] CARLA ready on %d" % port, flush=True); return True
        time.sleep(2)
    print("[pool] CARLA FAILED on %d" % port, flush=True); return False


def build_cmd(task, port):
    c = [PY, os.path.join(ROOT, "runner", "main_runner.py"),
         "--config", task["config"], "--run-id", str(task["run_id"]),
         "--agent", task.get("agent", "simlingo"), "--carla-port", str(port),
         "--tag", task["label"], "--result-json", task["result_json"]]
    if task.get("rss"):
        c.append("--rss")
    if task.get("glare"):
        c += ["--glare", str(task["glare"])]
    if task.get("droplets"):
        c.append("--droplets")
    if task.get("friction") is not None:
        c += ["--friction", str(task["friction"])]
    if task.get("fog") is not None:
        c += ["--fog", str(task["fog"])]
    return c


def worker(port, q, results, env, lock, run_timeout, max_retries=2):
    while True:
        try:
            task = q.get_nowait()
        except queue.Empty:
            return
        ok = False
        for attempt in range(max_retries + 1):
            try:
                if not carla_ready(port):
                    start_carla(port)
                e = dict(env); e["CARLA_PORT"] = str(port)
                r = subprocess.run(build_cmd(task, port), env=e, cwd=ROOT,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   timeout=run_timeout)
                if r.returncode == 0 and os.path.exists(task["result_json"]):
                    with open(task["result_json"]) as fh:
                        res = json.load(fh)
                    res["label"] = task["label"]
                    with lock:
                        results.append(res)
                        print("[%d] %-22s run%-3d collision=%s gap=%.1f (%d left)"
                              % (port, task["label"], task["run_id"], res["collision"],
                                 res.get("min_gap_lon") or -1, q.qsize()), flush=True)
                    ok = True
                    break
                raise RuntimeError("rc=%s no-result" % r.returncode)
            except Exception as ex:
                print("[%d] %s run%d attempt%d FAILED: %s -> restart"
                      % (port, task["label"], task["run_id"], attempt, ex), flush=True)
                start_carla(port)
        if not ok:
            with lock:
                results.append({"label": task["label"], "run_id": task["run_id"],
                                "collision": None, "error": True})
        q.task_done()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", required=True, help="JSON plan file, or '-' for stdin")
    ap.add_argument("--base-port", type=int, default=2000)
    ap.add_argument("--port-step", type=int, default=4)
    ap.add_argument("--run-timeout", type=int, default=600)
    ap.add_argument("--out", default=os.path.join(ROOT, "logs", "parallel_results.csv"))
    args = ap.parse_args()

    plan = json.load(sys.stdin if args.plan == "-" else open(args.plan))
    n = plan.get("n_servers", 4)
    os.makedirs(RESULT_DIR, exist_ok=True)
    os.makedirs(os.path.join(ROOT, "logs"), exist_ok=True)

    # expand jobs -> tasks with unique run-ids + result paths
    tasks, rid = [], 0
    for job in plan["jobs"]:
        for _ in range(job.get("runs", 1)):
            t = dict(job)
            t["run_id"] = rid
            t["result_json"] = os.path.join(RESULT_DIR, "res_%d.json" % rid)
            if os.path.exists(t["result_json"]):
                os.remove(t["result_json"])
            tasks.append(t); rid += 1
    print("[pool] %d tasks across %d servers" % (len(tasks), n), flush=True)

    ports = [args.base_port + i * args.port_step for i in range(n)]
    for p in ports:                       # sequential startup (avoid GPU spike)
        start_carla(p)

    q = queue.Queue()
    for t in tasks:
        q.put(t)
    results, lock = [], threading.Lock()
    env = dict(os.environ)
    threads = [threading.Thread(target=worker, args=(p, q, results, env, lock, args.run_timeout))
               for p in ports]
    t0 = time.time()
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    for p in ports:
        kill_carla(p)

    # aggregate
    import csv
    keys = sorted({k for r in results for k in r})
    with open(args.out, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=keys); w.writeheader()
        for r in sorted(results, key=lambda r: (r.get("label", ""), r.get("run_id", 0))):
            w.writerow(r)
    print("\n=== COLLISION-RATE SUMMARY (wall %.0fs) ===" % (time.time() - t0))
    by = {}
    for r in results:
        by.setdefault(r["label"], []).append(r)
    print("%-26s %5s %10s %12s" % ("label", "N", "collide", "mean_min_gap"))
    for lbl in sorted(by):
        rs = by[lbl]
        valid = [r for r in rs if r.get("collision") is not None]
        nc = sum(1 for r in valid if r["collision"])
        gaps = [r["min_gap_lon"] for r in valid if r.get("min_gap_lon") is not None]
        print("%-26s %5d %10s %12.1f"
              % (lbl, len(valid), "%d/%d" % (nc, len(valid)), (sum(gaps)/len(gaps) if gaps else -1)))
    print("\ncsv:", args.out)


if __name__ == "__main__":
    main()
