# Reproduce — Step E 2c′

## 0. Prerequisites
- CARLA 0.9.15 server build at `~/software/carla0915`.
- RSS-enabled Python egg (the conda env's pip `carla` has **no** RSS):
  `/home/ubuntu/carla-src/PythonAPI/carla/dist/carla-0.9.15-py3.8-linux-x86_64.egg`
- conda env `simlingo` (Python 3.8).

```bash
conda activate simlingo
export PYTHONPATH=/home/ubuntu/carla-src/PythonAPI/carla/dist/carla-0.9.15-py3.8-linux-x86_64.egg
python -c "import carla; print(carla.RssSensor, carla.RssRestrictor)"   # must print the classes
cd ~/simlingo/sotif_validation
```

## 1. Start the CARLA server
`analyze_determinism.py` restarts it per batch, but it must exist once first:
```bash
cd ~/software/carla0915 && ./CarlaUE4.sh -RenderOffScreen -nosound -quality-level=Low &
```
If startup segfaults after a hard kill: `pkill -9 -f CarlaUE4; sleep 15` (GPU/shm settle), relaunch.
**Never** SIGKILL then immediately relaunch — use SIGTERM (the analyzer does this).

## 2. One determinism batch (3 fresh processes + fresh server)
```bash
python runner/analyze_determinism.py --config configs/<cfg>.yaml --rss --runs 3
```
Verdict block reports: per-field deviation tagged `GATE` (safety/control, must be bit-identical)
vs `floor` (position/physics, report-only), `D-Hard`, and `DETERMINISM VERDICT = SC ∧ D-Hard`.

## 3. The full 2c′ gate suite (6 batches)
```bash
for cfg in pair1_intervention pair1_baseline pair2_intervention pair2_baseline; do
  python runner/analyze_determinism.py --config configs/$cfg.yaml --rss --runs 3
done
python runner/analyze_determinism.py --config configs/pair1_intervention.yaml --rss --fault-tick 50 --runs 3
python runner/analyze_determinism.py --config configs/pair2_intervention.yaml --rss --fault-tick 50 --runs 3
```
Expected: pair1_base / pair2_int / pair2_base / FAULT pair2_int fully PASS; FAULT pair1_int Gate-3
mechanism PASS; pair1_int safety-deterministic with a documented profile floor (see README).

## 4. Ablation (latch on vs off)
```bash
python runner/analyze_determinism.py --config configs/pair1_intervention.yaml --rss --no-latch --runs 3
```
Compare to the latched pair1_int batch (see report/evidence/ablation_comparison.txt).

## 5. Regenerate report tables + figure data (no CARLA)
```bash
python report/gen_report.py        # -> report/tables/*.csv(.md), report/figures/*.csv
```

## Flags
- `--rss` enable supervisor; `--fault-tick N` force-invalid fail-safe at tick N; `--no-latch`
  ablation; `--no-restart-server` skip the per-batch server restart; `--runs N` (default 3).

## Known gaps (need a fine-grained re-run if required)
- pair1 uses `log_every: 20`, so sub-20-tick rows (e.g. the t=50 fault pulse, fine trajectories)
  are absent. For pair1 MRM / fine figures, re-run pair1 with `log_every: 1`.
- The fault is a **single-tick** force-invalid (tick==N only). For a sustained MRM deceleration
  profile within R157, a fault *window* would be needed (see report/tables/mrm_measurement.csv).
