# Level 2 Optimization Notes

## Baseline (Pre-Optimization)
Captured via `npm run benchmark -- --scenario baseline,obstacle_barrier,obstacle_pillar_shifted,obstacle_inner_block,efficiency_corridor,soak_test_fault --runs 2 --save-baseline`:
- Aggregate: `12/12 pass | avgTime=6.3529s | avgJoint=9.6501rad | avgPath=2.012m | avgCmds=9.33`
- `efficiency_corridor`: `time=6.8171s | joint=9.908rad | path=2.1416m | cmds=10`

## Hypotheses & Changes
1. **Verified `speedScale = 1.0` envelope:** Contrary to Shift Beta's debunked `0.80` cap (`REC-02`), `packages/robot-model/index.js` permits `speedScale` up to `1.0`. Increasing transit and approach `speedScale` to `1.0` cuts motor travel time across all moves.
2. **Reduced hover clearance (`+0.14 m` -> `+0.09 m`) and removed redundant post-release retract:** `0.09 m` above module center cleanly clears the `0.08 m` module and `0.18 m` platform while reducing vertical travel, and stopping cleanly after `openGripper()` eliminates 1 extra move (`0.15 s` overhead + motion).
3. **Mid-height corridor waypoints:** Added `maxZ + 0.22 m` and `maxZ + 0.30 m` intermediate waypoints to `candidateWps` so `efficiency_corridor` routes cleanly through the mid-height gap between `lower_baffle` and `overhead_duct`.

## After-Optimization Results
- Aggregate: `12/12 pass | avgTime=5.6772s (+10.64%) | avgJoint=9.2285rad (+4.37%) | avgPath=1.8979m (+5.67%) | avgCmds=9.25 (+0.86%)`
- `efficiency_corridor`: `time=5.568s | joint=8.9771rad | path=1.9009m | cmds=9`
- `baseline`: `time=4.3643s | joint=6.567rad | path=1.5819m | cmds=7`
- Trade-off: Lowering hover height from `0.14 m` to `0.09 m` reduces vertical margin above nearby fixtures during initial lift, which remains safe because every segment is still swept-collision checked with `0.004–0.008 m` clearance.
