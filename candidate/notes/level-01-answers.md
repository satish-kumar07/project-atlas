# Level 1 Engineering Answers

1. **Language & Routing Approach**:
   I chose JavaScript (`js-module` mode in `candidate/controller/missionController.js`) so the exact same pure ES module runs in both the headless CLI validator and the 3D browser dashboard. The controller dynamically reads `env.objects`, `env.destination`, and `env.obstacles`, then plans collision-free joint-space paths using `solveIK` and swept `checkCollision({ fromJoints, toJoints })` by testing direct segments first, then ranked 1–2 waypoint Cartesian arcs (overhead, inner, outer, lateral), and finally a deterministic seeded Joint-Space RRT-Connect with path shortcutting for arbitrary layouts.

2. **Physical Limits & Swept Collisions**:
   Swept collision checking including the carried `0.07 × 0.07 × 0.08 m` box and platform contact clearance mattered most. When solving IK for the final `placePos` on Station B, applying an extra `4 mm` safety margin caused false-positive platform collisions because the module bottom sits directly on `surfaceZ`, whereas solving contact IK at `safetyMargin = 0` with a `2 mm` release offset (`surfaceZ + objHeight/2 + 0.002`) satisfies both zero-collision checks and the `45 mm` safe release height limit.

3. **Fault & Uncertainty Recovery**:
   In `soak_test_fault`, `closeGripper()` returns `GRIPPER_SLIP_FAULT` on the first grasp attempt, and `getObjectPose()` includes `±10 mm` bounded XY sensor noise. The controller inspects both `closeGripper()` and `inspectGripper().data.holdingObjectId`, calls `openGripper()` to reset the jaws on slip, and retries cleanly without adding artificial XY bias (keeping `dXY = 2.05 mm` well inside the `25 mm` tolerance).

4. **Custom Scenario & Verification**:
   I created `candidate/experiments/custom_dual_gate.json`, which combines a `0.84 m` tall inner cylinder at `[0.34, 0.0, 0.42]` with an outer `0.32 m` box baffle at `[0.58, 0.0, 0.16]`. An obstacle layout that forms a completely enclosed cage or narrow tunnel smaller than the `0.008 m` transit safety margin around the carried box could still fail to find a path within 400 RRT-Connect iterations. I directly verified `solveIK`'s `allSolutions` return shape in `packages/robot-tools/index.js` (`{ joints, branch, ... }` objects rather than raw arrays) and tested all 5 public scenarios plus the custom scenario via `npm run sim`.
