# CARLA 0.9.15 RssSensor max steering angle — dangling temporary (research 2026-12-08 §2)

`LibCarla/source/carla/rss/RssSensor.cpp:65` (public tag 0.9.15) iterates
`vehicle->GetPhysicsControl().GetWheels()`. `GetPhysicsControl()` returns by value and
`GetWheels()` returns a reference into that temporary, which is destroyed before the loop body
runs (pre-C++23), so the loop reads freed memory.

| file | use |
|---|---|
| `fix.patch` | the fix proposed by the research team: hold the PhysicsControl in a local. No behaviour change otherwise. Candidate for the campaign build **only after research approval**. |
| `diag_control.patch` | 3-1 control build: original code + `RSSDIAG` stderr lines (wheel values as read, wheel count, resulting max angle). Diagnostic tree only. |
| `diag_fix.patch` | 3-2 fix build: `fix.patch` + the same `RSSDIAG` lines. Diagnostic tree only. |

All three apply to the server's `~/carla-src` RssSensor.cpp (byte-identical to public d7b45c1).
They are applied only in `~/carla-src-diag` by `tools/build_rss_diag.sh`.
