#!/usr/bin/env python
"""Acceptance check for --monitor-only / --log-proposed logs (E1 gate, P0).

For every tick of a main_runner log it compares three records of the control:
  proposed_*  agent output, snapshotted before the supervisor saw it   (%.17g)
  veh_*       what CARLA reports as the ego's control after the tick   (%.17g)
  applied_*   the control the runner passed to apply_control           (%.6f, legacy format)

Expected:
  monitor-only run : proposed == veh exactly, and "%.6f" % proposed == applied text
  --rss --log-proposed (supervisor active) : sup == veh exactly (the supervisor's command reached
                                             the car); proposed may differ (that is the intervention)

Usage: python tools/check_monitor_only.py LOG [LOG ...]
Exit code 0 = all logs pass, 1 = at least one mismatch (details printed).
"""
import sys

AX = ("throttle", "brake", "steer")


def read_log(path):
    names, rows, monitor = None, [], ".monitoronly" in path
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.rstrip("\n")
            if line.startswith("# columns:"):
                names = line[len("# columns:"):].split()
            elif line.startswith("#") or not line.strip():
                continue
            else:
                rows.append(dict(zip(names, line.split())))
    return names, rows, monitor


def check(path):
    names, rows, monitor = read_log(path)
    need = [p + a for p in ("proposed_", "veh_", "applied_", "sup_") for a in AX]
    missing = [c for c in need if c not in names]
    if missing:
        return False, "missing columns %s" % missing
    ref = "proposed_" if monitor else "sup_"
    bad = []
    for r in rows:
        for a in AX:
            if float(r[ref + a]) != float(r["veh_" + a]):
                bad.append((r["tick"], a, "%s=%s veh=%s" % (ref + a, r[ref + a], r["veh_" + a])))
            want = "%.6f" % float(r[ref + a])
            if want != r["applied_" + a]:
                bad.append((r["tick"], a, "applied=%s expected %s" % (r["applied_" + a], want)))
    mode = "monitor-only" if monitor else "supervisor-active"
    if bad:
        head = "; ".join("t=%s %s %s" % b for b in bad[:5])
        return False, "%s: %d mismatches over %d ticks (first: %s)" % (mode, len(bad), len(rows), head)
    return True, "%s: %d ticks, %s == veh == applied on all ticks" % (mode, len(rows), ref.rstrip("_"))


def main(paths):
    ok_all = True
    for p in paths:
        ok, msg = check(p)
        ok_all &= ok
        print("%s  %s  %s" % ("PASS" if ok else "FAIL", p, msg))
    return 0 if ok_all else 1


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1:]))
