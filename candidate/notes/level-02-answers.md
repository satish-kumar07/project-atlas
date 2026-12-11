# Level 2 Engineering Answers

1. **Black Box Design**:
   I implemented a dual-format persistent Black Box under `candidate/black-box/`: a structured JSON store (`handover.json`), a human/LLM-ready summary (`handover.md`), and the active JavaScript module (`store.js` implementing `saveEntry`, `listEntries`, `queryEntries`, and `exportHandover`). This ensures both automated tools and a fresh engineering chat can immediately query or read verified facts vs. outdated/contradicted claims.

2. **Contradictions Caught**:
   First, Shift Beta (`REC-02`, `05_shift_beta_contradiction.md`) claimed `speedScale` must never exceed `0.80` after `1.2` failed, whereas the `SPEED_LIMIT_EXCEEDED` message and `packages/robot-model/index.js` confirm `speedScale` up to `1.0` is valid. Second, Shift Beta blamed `packages/kinematics/index.js` for Station A grasp failures, whereas `06_raw_fault_trace.json` (`REC-06`) proves IK landed within `dXY = 9.4 mm` (`<= 32 mm`) and the real cause was `GRIPPER_SLIP_FAULT` (plus `MC-412` invalidated Shift Alpha's `0.28 m` barrier / `z = 0.36 m` clearance).

3. **Optimization Hypothesis & Result**:
   Targeting the artificial `speedScale` cap (`0.65–0.90`), oversized `+0.14 m` hover offsets, redundant post-release retract, and high overhead arcs in `efficiency_corridor`, I raised `speedScale` to `1.0`, reduced hover clearance to `+0.09 m`, removed the post-release retract, and added mid-height corridor waypoints. Across 12 benchmark runs (`2` per scenario), aggregate `avgTime` improved from `6.3529s` to `5.6772s` (`+10.64%`), `avgJoint` from `9.6501 rad` to `9.2285 rad` (`+4.37%`), and `efficiency_corridor` time dropped from `6.8171s` to `5.568s` (`18.3%` faster) with `12/12` passes and `0` collisions.

4. **Trade-Offs & Continuity**:
   Reducing hover height from `+0.14 m` to `+0.09 m` and running at `speedScale = 1.0` trades a bit of vertical clearance margin for shorter cycle time, mitigated by keeping swept `checkCollision` active on every segment. A fresh reader using `candidate/black-box/handover.md` or `store.js` immediately sees the exact `MC-412` / `REC-02` / `REC-06` citations and avoids repeating debunked assumptions.
