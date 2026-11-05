# Design Principles (Step A–E, agreed)

Decisions that settled over multiple rounds. Each has a rationale and a code-level check.
**Do not change these without re-validating** — they hold the determinism / standard-alignment
claims together. (Numbering matches the round notes.)

### 1. `base_scenario` is a lightweight ABC — NOT `srunner.BasicScenario`
srunner's ScenarioManager + py_trees + CarlaDataProvider + GameTime fight the runner for tick
ownership and break determinism. We reference srunner patterns but do not import it.
*Check:* `scenarios/base_scenario.py` imports no `srunner`.

### 2. Fresh-process-per-run
In-process multi-run accumulates PhysX FP state and the RSS sensor amplifies it → 1 of 3 runs
diverges. A fresh process per run blocks the accumulation.
*Check:* `main_runner.py` takes `--run-id N`; the 3× repeat is driven by `analyze_determinism.py`
launching separate processes. No `--runs` loop inside `main_runner`.

### 2b. Server-restart-per-batch (added in 2c′)
The SECOND accumulation path: the CARLA **server** is not reset by fresh processes; after ~20
runs a near-boundary scenario's determinism degrades. Restart the server per determinism batch.
*Check:* `analyze_determinism.restart_carla()` uses graceful **SIGTERM** (SIGKILL → startup
segfault). `--no-restart-server` skips it.

### 3. `total_ticks = 250`
400 lets lead/NPC drift off-road from t≈290 (`set_target_velocity` does not steer). 250 covers
every collision + RSS evaluation (pair1 ~194, pair2 ~155) while avoiding off-road artifacts.
*Check:* all four YAMLs have `total_ticks: 250`.

### 4. Dummy straight ego agent
PoC isolates the supervisor signal from a smart agent. Dummy always emits throttle=0.5,
brake=0, steer=0; the supervisor overrides via the control it returns. PDM-Lite etc. deferred.
*Check:* `agents/dummy_straight_agent.py` `run_step()` is constant; `set_override` interface kept.

### 5. NPC control = `set_target_velocity(forward * cruise_speed)`
Lane-following (WaypointFollower) feeds per-tick `get_waypoint` perturbations that the RSS sensor
amplifies to 0.7–1.2 m, breaking determinism (tried and rejected). Constant-velocity straight is
deterministic; the off-road downside is bounded by `total_ticks=250`.
*Check:* `lead_brake.py`, `cut_in.py` drive NPCs with `set_target_velocity`.

### 6. RSS response received via `queue.get()` (frame-synchronous)
Storing the callback into a bare variable races (stale/fresh varies per run) → breaks RSS
determinism. `queue.get()` blocks until that frame's response arrives.
*Check:* `rss_supervisor.fetch_response()` uses `queue.get(timeout=2.0)`; no bare `get_nowait` as
the primary read.

### 7. No wall-clock dependence (especially the fail-safe trigger)
The `queue.get(timeout=2.0)` is an anti-hang net, NOT a fail-safe input. Fail-safe uses only
deterministic conditions: `response_valid`, frame staleness, force-invalid flag.
*Check:* `rss_supervisor.is_failsafe()` reads no wall-clock time.

### 8. RssRestrictor output applied whole (no field extraction)
`ego.apply_control(restrictor_output)` — full throttle/brake/steer, unmasked, to keep standard-
toolchain alignment. ACCEPT auto-no-ops (verified).
*Check:* `main_runner` applies the supervisor's returned control directly; no field masking.
*(2c′ note: the brake-to-standstill latch replays the whole last-reject `VehicleControl` during
held ticks — a whole-control replay, consistent with #8 and #10, not a field mask.)*

### 9. Never modify `ad-rss-lib`
Our core claim is "uses standard RSS". All tuning is OUTSIDE ad-rss-lib.
*Check:* no changes under the ad-rss-lib / CARLA RSS module.

### 10. Decision stabilization stabilizes the SUPERVISOR DECISION, not the RSS response
Reads `raw_response.isSafe` unchanged; the supervisor applies its own hold/latch policy. Labels
are separated (reject vs latched).
*Check:* `restrict_control` reads raw `isSafe`; the latch (`reject_latched_safety/_speed`) never
mutates the response. See `STOP_SPEED_EPS`, `SAFE_RELEASE_TICKS`.

### 11. `frame_offset = 1` is structural, not nondeterminism
RssSensor delivers frame N's response at frame N+1 — a constant 1-tick lag. Bit-identical across
runs (absolute frame differs, the offset does not). Actuation applied 1 tick late is normal.

### 12. Position determinism ≠ safety-evaluation determinism (two axes)
Position floor is PhysX-FP variable at mm–cm. Safety evaluation (collision tick, RSS decision
tick, event ticks) being bit-identical is the real metric. A 0.37 mm or 9.7 mm position
difference with bit-identical safety evaluation = determinism PASS.
*Check:* `analyze_determinism` hard-gates `SAFETY_CONTROL_COLS`; positions are report-only floor.

### 13. D-Hard is evaluated pre-collision only
Post-collision RSS flapping (scattered crashed vehicles) is chaotic and not evaluation-worthy.
D-Hard passes if safety decision / event ticks are bit-identical up to the collision tick.

### 14. New labels/metrics go through the D.5b dynamic-column infrastructure
Don't touch existing logging; add keys via scenario hooks or the supervisor's `metrics()` /
`events()` returns. `main_runner` records them as columns/events automatically.

### 15. Standard-alignment is judged by the standard's own metric basis (mean / commanded / peak)
A standard's threshold has a defined basis. UNECE R157 deceleration limits are mean/commanded
(MRM "shall not decelerate faster than 4.0 m/s²"; Emergency ≥ 5.0; lead-vehicle ≥ 6.0) — not
per-tick instantaneous. So we evaluate alignment on the **mean** deceleration (fail-safe MRM
3.36 m/s² → R157 MRM; RSS-REJECT 6.11 m/s² → R157 Emergency). Instantaneous peaks (~5.4 m/s²
drag+brake plateau) and the terminal `v→0` spike (~16 m/s²) are **simulation physics**
(PhysX friction/drag/discretization), reported transparently but not the commanded MRM.
*Check:* `report/tables/mrm_measurement.csv` lists mean / peak / stop-spike separately, each
with its own R157 verdict.
