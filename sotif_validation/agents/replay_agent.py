"""Fixed-action replay agent (IEEE Access review R2-1 / E4).

Purpose: separate HARNESS variation from DRIVER variation. A VLA run is non-deterministic
(GPU inference), so repeating it mixes both. This agent feeds the *recorded* per-tick control
sequence of an earlier run back into the harness, with no model in the loop; any remaining
run-to-run deviation (closest approach, collision tick, speed trace) comes from the harness
(CARLA physics + RSS sensor + runner) alone.

Source = a log written by main_runner.py with per-tick control columns:
  - proposed_{throttle,brake,steer}  : the agent's control BEFORE the supervisor
                                       (written with --monitor-only or --log-proposed; full
                                       float precision) -- the intended source.
  - applied_{throttle,brake,steer}   : control AFTER the supervisor (older logs, 6 decimals).
                                       Replay it with the supervisor OFF to reproduce that run's
                                       vehicle input; do not feed it to an active supervisor.

Requirements on the source log: log_every == 1 (one row per tick, consecutive from tick 0).

Interface parity with the other agents: run_step(input_data, tick) -> carla.VehicleControl.
`extra_warmup` mirrors main_runner's +10 sensor-warmup ticks that sensor-based agents
(SimLingo/ORION/UniAD) get; keep the default (10) when replaying a VLA run so the world has
ticked the same number of times before tick 0. A dummy-agent source run had NO extra warmup:
replay it with --replay-extra-warmup 0.
"""

import carla

_COLS = {
    "proposed": ("proposed_throttle", "proposed_brake", "proposed_steer"),
    "applied": ("applied_throttle", "applied_brake", "applied_steer"),
}


def load_control_sequence(path, source="proposed"):
    """Parse a main_runner log -> list of (throttle, brake, steer) indexed by tick."""
    if source not in _COLS:
        raise ValueError("source must be 'proposed' or 'applied', got %r" % (source,))
    names = None
    rows = []
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.rstrip("\n")
            if line.startswith("# columns:"):
                names = line[len("# columns:"):].split()
            elif line.startswith("#") or not line.strip():
                continue
            else:
                if names is None:
                    raise ValueError("%s: data row before '# columns:' header" % path)
                parts = line.split()
                if len(parts) != len(names):
                    raise ValueError("%s: row has %d fields, header has %d" % (path, len(parts), len(names)))
                rows.append(dict(zip(names, parts)))
    if not rows:
        raise ValueError("%s: no data rows" % path)
    missing = [c for c in _COLS[source] if c not in rows[0]]
    if missing:
        hint = (" (re-run the source with --monitor-only or --log-proposed)"
                if source == "proposed" else "")
        raise ValueError("%s: missing columns %s%s" % (path, missing, hint))
    ticks = [int(r["tick"]) for r in rows]
    if ticks != list(range(len(ticks))):
        raise ValueError("%s: ticks are not 0..N-1 consecutive (source must use log_every=1)" % path)
    t, b, s = _COLS[source]
    return [(float(r[t]), float(r[b]), float(r[s])) for r in rows]


class ReplayAgent:
    def __init__(self, log_path, source="proposed", extra_warmup=10):
        self.seq = load_control_sequence(log_path, source)
        self.source = source
        self.extra_warmup = int(extra_warmup)   # read by main_runner (see run_once)
        self._warned = False

    def run_step(self, input_data=None, tick=None):
        i = int(tick)
        if i >= len(self.seq):                  # source ended early (e.g. fewer total_ticks)
            if not self._warned:
                print("[replay] tick %d beyond recorded %d ticks; holding last control"
                      % (i, len(self.seq)), flush=True)
                self._warned = True
            i = len(self.seq) - 1
        th, br, st = self.seq[i]
        return carla.VehicleControl(throttle=th, brake=br, steer=st)
