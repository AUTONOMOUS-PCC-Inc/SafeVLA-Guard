#!/usr/bin/env python3
"""RSS sidecar frame alignment check (research 40th reply Q-s). Reads only; touches no control path.

Every tick of a run must have its RSS response from the frame just before the tick's world frame:
    sidecar frame == world_frame_after_tick - 1
Logs without world_frame_after_tick (runs without --log-frames, e.g. D'/B' or the E4 dummy/replay runs):
    sidecar frame - tick must be the same on every tick (equivalent test: it holds for every run that passes
    the first rule, and fails for the run that stopped E1O).
Prints one line and exits 0 = PASS, 1 = FAIL, 2 = N/A (no sidecar, e.g. RSS OFF), 3 = error.
usage: frame_offset_check.py <tick log>
"""
import collections
import gzip
import json
import os
import sys


def read_ticks(path):
    cols, out = None, {}
    for line in open(path):
        if line.startswith("# columns:"):
            cols = line.split(":", 1)[1].split()
            continue
        if line.startswith("#") or not line.strip() or cols is None:
            continue
        r = dict(zip(cols, line.split()))
        wf = r.get("world_frame_after_tick")
        out[int(float(r["tick"]))] = int(float(wf)) if wf not in (None, "nan") else None
    return out


def sidecar_frame(d):
    f = d.get("frame") or d.get("sensor_frame") or (d.get("response") or {}).get("frame")
    return None if f is None else int(f)


def check(log):
    sc = log[:-4] + ".rss.jsonl.gz"
    if not os.path.exists(sc):
        return 2, "frame_check=NA no_sidecar"
    wf = read_ticks(log)
    has_wf = bool(wf) and all(v is not None for v in wf.values())
    offs, n, first_bad = collections.Counter(), 0, None
    base = None
    for line in gzip.open(sc, "rt"):
        d = json.loads(line)
        t = d.get("tick")
        f = sidecar_frame(d)
        if t is None or f is None or t not in wf:
            continue
        n += 1
        if has_wf:
            o = f - wf[t]                      # must be -1
            ok = o == -1
        else:
            base = f - t if base is None else base
            o = f - t - base - 1               # -1 when constant, same scale as above
            ok = o == -1
        offs[o] += 1
        if not ok and first_bad is None:
            first_bad = t
    if n == 0:
        return 3, "frame_check=ERROR no_ticks_matched"
    mode = "wf" if has_wf else "const"
    msg = "mode=%s ticks=%d offsets=%s first_bad_tick=%s" % (mode, n, dict(sorted(offs.items())), first_bad)
    return (0, "frame_check=PASS " + msg) if set(offs) == {-1} else (1, "frame_check=FAIL " + msg)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(3)
    try:
        rc, line = check(sys.argv[1])
    except Exception as e:                       # report, never guess
        rc, line = 3, "frame_check=ERROR %s: %s" % (type(e).__name__, e)
    print(line)
    sys.exit(rc)
