| path | brake_pedal | ego_v_before | ego_v_after | measured_decel_ms2 | r157_check |
|---|---|---|---|---|---|
| fail-safe sustained MEAN (50->stop) | 0.3 | 13.1087 | 0.00 | 3.361 | R157 MRM (mean/commanded <=4.0): PASS |
| fail-safe sustained PEAK inst (excl stop-snap) | 0.3 |  |  | 5.447 | instantaneous; sim physics (high-speed drag+brake friction), NOT commanded MRM |
| fail-safe sustained STOP spike (v->0 tick) | 0.3 |  |  | 15.905 | PhysX v->0 discretization artifact, NOT physical |
| pair1_int_fault50 (mean) | 0.3 | n/a | n/a | ~3.36 (= pair2; same policy) | log_every=20: no fine ticks; identical fail-safe policy/pedal |
| RSS-REJECT brake=1.0 sustained (pair2) | 1.0 | 13.6566 | 2.9597 | -6.112 | R157 Emergency Maneuver (mean >=5.0): aligned; within physical ~8 |
