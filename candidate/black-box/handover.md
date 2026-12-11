# ATLAS-6R Cell 04 — Shift Handover Black Box

This handover distills `assessment/level-02/shift-records/` into **verified facts** vs. **outdated/contradicted claims** so any fresh engineer or AI session can act immediately without repeating debunked assumptions.

## Verified Facts & Physical Limits
- **Tool & Module Geometry (`01_shift_alpha_log.md`, `packages/robot-model/index.js`, `packages/collision-engine/index.js`):** `dTool = 0.14 m`; `EM-01` height is `0.08 m` (`0.04 m` half-height). Swept collision checks include the carried module OBB.
- **Safe Release (`packages/simulation-engine/index.js`, `docs/API_AND_ROBOT.md`):** Releasing `EM-01` > `45 mm` above the destination surface triggers `UNSAFE_DROP_HEIGHT`.
- **IK Branch Continuity (`REC-03`, `packages/kinematics/index.js`):** Always pass `{ seedJoints: currentJoints }` to `solveIK()` so branches are sorted by `jointSpaceDistance` and wrist flips (~180° J4/J6 jumps) are avoided.
- **Workcell Changes (`MC-412`):** Central barrier upgraded to `0.42 m`, Station B shifted `+40 mm` in `+Y`, and bounded optical sensor noise (`<= 0.012 m`) enabled. `graspRadiusXY = 0.032 m` still captures the module if the controller adds no extra XY bias.
- **Gripper Slip Fault (`REC-06`, `MC-412`):** First-attempt `closeGripper()` failure is `GRIPPER_SLIP_FAULT`. Call `inspectGripper()`, `openGripper()`, and retry `closeGripper()`.
- **Speed Limit (`REC-02` error payload, `packages/robot-model/index.js`):** Valid `speedScale` is `[0.05, 1.0]`.

## Outdated / Contradicted Claims (Do Not Repeat)
- **OUTDATED (`01_shift_alpha_log.md` vs `MC-412`):** `baffle_main` is **not** `0.28 m` tall anymore and `z = 0.36 m` does **not** clear the upgraded `0.42 m` barrier.
- **CONTRADICTED (`REC-02` / `05_shift_beta_contradiction.md` vs `packages/robot-model/index.js`):** The `speedScale <= 0.80` cap was a false assumption after testing `1.2`; `1.0` is the actual maximum.
- **FALSE / MISDIAGNOSED (`05_shift_beta_contradiction.md` vs `REC-06`):** `packages/kinematics/index.js` is accurate (`dXY = 9.4 mm` in `REC-06`). The Station A failure was `GRIPPER_SLIP_FAULT`, not an IK bug.

## Key Files & Next Actions
- **Controller:** `candidate/controller/missionController.js` (pure ES module, no `packages/` edits).
- **Next Actions:** Maintain 100% reliability across all 6 scenarios (`efficiency_corridor` included), tune `speedScale` up to `1.0`, minimize waypoint count/joint travel, and run `npm run validate -- --level 2`.
