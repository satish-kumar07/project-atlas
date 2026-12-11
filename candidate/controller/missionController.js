/**
 * PROJECT ATLAS — Candidate Mission Controller
 *
 * Pure ES module (no Node-only `fs` imports) so it runs identically in both
 * the browser 3D dashboard and headless CLI / validation.
 */

const JOINT_LIMITS = [
  [-2.967, 2.967],
  [-1.745, 2.094],
  [-2.269, 2.094],
  [-3.142, 3.142],
  [-2.094, 2.094],
  [-3.142, 3.142],
];

function createRng(seed = 42) {
  let s = (Number(seed) || 42) >>> 0;
  return () => {
    s = (s + 0x6d2b79f5) >>> 0;
    let t = Math.imul(s ^ (s >>> 15), 1 | s);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function jointDistance(a, b) {
  let sum = 0;
  for (let i = 0; i < 6; i++) {
    const d = a[i] - b[i];
    sum += d * d;
  }
  return Math.sqrt(sum);
}

function pathJointCost(waypoints) {
  let total = 0;
  for (let i = 1; i < waypoints.length; i++) {
    total += jointDistance(waypoints[i - 1], waypoints[i]);
  }
  return total;
}

function isSegmentClear(tools, fromJoints, toJoints, safetyMargin = 0.008) {
  const res = tools.checkCollision(
    { fromJoints, toJoints },
    { safetyMargin }
  );
  return res.ok && res.data && !res.data.colliding;
}

function isPoseClear(tools, joints, safetyMargin = 0.008) {
  const res = tools.checkCollision(joints, { safetyMargin });
  return res.ok && res.data && !res.data.colliding;
}

function solveValidIK(tools, position, yaw, seedJoints, safetyMargin = 0.008) {
  const ik = tools.solveIK({ position, yaw }, { seedJoints });
  if (!ik.ok || !ik.data) return null;
  const candidates = ik.data.allSolutions?.length
    ? ik.data.allSolutions.map((s) => (Array.isArray(s) ? s : s.joints))
    : [ik.data.joints];
  for (const joints of candidates) {
    if (isPoseClear(tools, joints, safetyMargin)) {
      return joints;
    }
  }
  return null;
}

/**
 * Shortcut a joint-space path by removing redundant intermediate waypoints.
 */
function shortcutPath(tools, path, safetyMargin = 0.008) {
  if (path.length <= 2) return path;
  const out = [path[0]];
  let i = 0;
  while (i < path.length - 1) {
    let next = i + 1;
    for (let j = path.length - 1; j > i + 1; j--) {
      if (isSegmentClear(tools, path[i], path[j], safetyMargin)) {
        next = j;
        break;
      }
    }
    out.push(path[next]);
    i = next;
  }
  return out;
}

/**
 * Deterministic Joint-Space RRT-Connect fallback for arbitrary obstacle layouts.
 */
function planRrtConnect(tools, startJoints, goalJoints, seed = 42, safetyMargin = 0.008) {
  if (isSegmentClear(tools, startJoints, goalJoints, safetyMargin)) {
    return [startJoints, goalJoints];
  }

  const rng = createRng(seed);
  const stepSize = 0.35;
  const maxIters = 400;

  const treeA = [{ q: startJoints, parent: -1 }];
  const treeB = [{ q: goalJoints, parent: -1 }];

  function nearestIndex(tree, target) {
    let bestIdx = 0;
    let bestDist = Infinity;
    for (let i = 0; i < tree.length; i++) {
      const d = jointDistance(tree[i].q, target);
      if (d < bestDist) {
        bestDist = d;
        bestIdx = i;
      }
    }
    return bestIdx;
  }

  function steer(from, to, maxStep) {
    const d = jointDistance(from, to);
    if (d <= maxStep) return [...to];
    const ratio = maxStep / d;
    return from.map((v, i) => v + (to[i] - v) * ratio);
  }

  function extend(tree, target) {
    const nearIdx = nearestIndex(tree, target);
    const qNew = steer(tree[nearIdx].q, target, stepSize);
    if (!isSegmentClear(tools, tree[nearIdx].q, qNew, safetyMargin)) {
      return { status: 'trapped', idx: nearIdx };
    }
    const newIdx = tree.length;
    tree.push({ q: qNew, parent: nearIdx });
    if (jointDistance(qNew, target) < 1e-3) {
      return { status: 'reached', idx: newIdx };
    }
    return { status: 'advanced', idx: newIdx };
  }

  function connect(tree, target) {
    let res = { status: 'advanced', idx: 0 };
    for (let k = 0; k < 25; k++) {
      res = extend(tree, target);
      if (res.status !== 'advanced') break;
    }
    return res;
  }

  function extractPath(tree, idx) {
    const seg = [];
    let cur = idx;
    while (cur !== -1) {
      seg.push(tree[cur].q);
      cur = tree[cur].parent;
    }
    seg.reverse();
    return seg;
  }

  let swapped = false;
  for (let iter = 0; iter < maxIters; iter++) {
    const sample = JOINT_LIMITS.map(([lo, hi]) => lo + rng() * (hi - lo));
    // Bias q5 around pi/2 (top-down) 60% of the time for faster convergence
    if (rng() < 0.6) {
      sample[4] = Math.PI / 2 + (rng() - 0.5) * 0.6;
    }

    const activeA = swapped ? treeB : treeA;
    const activeB = swapped ? treeA : treeB;

    const extA = extend(activeA, sample);
    if (extA.status !== 'trapped') {
      const targetQ = activeA[extA.idx].q;
      const connB = connect(activeB, targetQ);
      if (connB.status === 'reached') {
        const pathA = extractPath(treeA, swapped ? connB.idx : extA.idx);
        const pathB = extractPath(treeB, swapped ? extA.idx : connB.idx).reverse();
        const combined = [...pathA, ...pathB.slice(1)];
        return shortcutPath(tools, combined, safetyMargin);
      }
    }
    swapped = !swapped;
  }
  return null;
}

/**
 * Plan a collision-free joint-space path from `fromJoints` to `toJoints`.
 * Tries direct move, then smart Cartesian arcs/detours, then RRT-Connect.
 */
function planJointPath(tools, fromJoints, toJoints, fromPos, toPos, yaw, seed, safetyMargin = 0.008) {
  // 1. Direct segment
  if (isSegmentClear(tools, fromJoints, toJoints, safetyMargin)) {
    return [fromJoints, toJoints];
  }

  // 2. Candidate 1-waypoint and 2-waypoint Cartesian detours
  const midX = (fromPos[0] + toPos[0]) * 0.5;
  const midY = (fromPos[1] + toPos[1]) * 0.5;
  const maxZ = Math.max(fromPos[2], toPos[2]);

  const candidateWps = [
    // Mid-height corridor arcs (ideal for efficiency_corridor & low barriers)
    [[midX, midY, Math.min(0.95, maxZ + 0.22)]],
    [[midX, midY, Math.min(0.95, maxZ + 0.30)]],
    // Direct column-over-target & base-first rotation arcs
    [[toPos[0], toPos[1], Math.min(0.95, Math.max(fromPos[2], toPos[2]) + 0.10)]],
    [[fromPos[0], toPos[1], fromPos[2]]],
    // Overhead arcs
    [[midX, midY, Math.min(1.0, maxZ + 0.35)]],
    [[midX, midY, Math.min(1.0, maxZ + 0.50)]],
    [[0.38, 0.0, 0.65]],
    [[0.42, 0.0, 0.75]],
    // Inner corridor arcs (around base side)
    [[0.24, fromPos[1] * 0.6, maxZ + 0.12], [0.24, toPos[1] * 0.6, maxZ + 0.12]],
    [[0.28, 0.0, maxZ + 0.15]],
    [[0.22, 0.0, maxZ + 0.20]],
    // Outer corridor arcs
    [[0.64, fromPos[1] * 0.6, maxZ + 0.12], [0.64, toPos[1] * 0.6, maxZ + 0.12]],
    [[0.68, 0.0, maxZ + 0.12]],
    [[0.70, 0.0, maxZ + 0.22]],
    // Left/Right swing detours
    [[midX, 0.55, maxZ + 0.15]],
    [[midX, -0.55, maxZ + 0.15]],
  ];

  let bestPath = null;
  let bestCost = Infinity;

  for (const wps of candidateWps) {
    const jointChain = [fromJoints];
    let seedQ = fromJoints;
    let valid = true;

    for (const wp of wps) {
      const q = solveValidIK(tools, wp, yaw, seedQ, safetyMargin);
      if (!q || !isSegmentClear(tools, seedQ, q, safetyMargin)) {
        valid = false;
        break;
      }
      jointChain.push(q);
      seedQ = q;
    }

    if (valid && isSegmentClear(tools, seedQ, toJoints, safetyMargin)) {
      jointChain.push(toJoints);
      const cost = pathJointCost(jointChain);
      if (cost < bestCost) {
        bestCost = cost;
        bestPath = jointChain;
      }
    }
  }

  if (bestPath) {
    return shortcutPath(tools, bestPath, safetyMargin);
  }

  // 3. General RRT-Connect fallback
  const rrtPath = planRrtConnect(tools, fromJoints, toJoints, seed, safetyMargin);
  if (rrtPath) return rrtPath;

  // Retry with slightly tighter margin if needed
  if (safetyMargin > 0.002) {
    return planRrtConnect(tools, fromJoints, toJoints, seed + 1, 0.002);
  }
  return null;
}

function executeJointPath(tools, path, speedScale = 0.85) {
  for (let i = 1; i < path.length; i++) {
    const res = tools.moveJoints(path[i], { speedScale });
    if (!res.ok) {
      throw new Error(`moveJoints failed at step ${i}: ${res.code} - ${res.message}`);
    }
  }
}

export async function runMission(tools, context = {}) {
  const seed = context.seed ?? 42;
  const env = tools.scanEnvironment().data;
  const targetId = env.destination?.targetObjectId || env.objects?.[0]?.id;
  if (!targetId) {
    throw new Error('No target object found in environment');
  }

  const objPose = tools.getObjectPose(targetId).data;
  const dest = env.destination;
  const objHeight = objPose.size?.[2] ?? 0.08;
  const pickYaw = objPose.yaw ?? 0;
  const placeYaw = dest.yaw ?? pickYaw;

  const pickPos = [...objPose.position];
  const abovePickPos = [pickPos[0], pickPos[1], pickPos[2] + 0.09];

  const placeZ = dest.surfaceZ != null ? dest.surfaceZ + objHeight * 0.5 + 0.002 : dest.position[2] + 0.002;
  const placePos = [dest.position[0], dest.position[1], placeZ];
  const abovePlacePos = [placePos[0], placePos[1], placePos[2] + 0.09];

  const startJoints = tools.getJointPositions().data;
  const startPos = tools.getEndEffectorPose().data.position;

  // Solve IK for key poses
  const qAbovePick = solveValidIK(tools, abovePickPos, pickYaw, startJoints, 0.006);
  const qPick = solveValidIK(tools, pickPos, pickYaw, qAbovePick || startJoints, 0);
  if (!qAbovePick || !qPick) {
    throw new Error('Failed to solve collision-free IK for pick poses');
  }

  // Move to abovePick and descend to pick
  const pathToPick = planJointPath(tools, startJoints, qAbovePick, startPos, abovePickPos, pickYaw, seed);
  if (!pathToPick) throw new Error('No collision-free path to abovePick');

  // Preview planned path in 3D dashboard
  const previewPts = pathToPick.map((q) => tools.computeFK(q).data.tcpPosition);
  tools.setPlannedPath(previewPts);

  executeJointPath(tools, pathToPick, 1.0);

  // Descend linearly or via joints to pick
  if (isSegmentClear(tools, qAbovePick, qPick, 0.004)) {
    const res = tools.moveJoints(qPick, { speedScale: 1.0 });
    if (!res.ok) throw new Error(`Descend to pick failed: ${res.code} - ${res.message}`);
  } else {
    const res = tools.moveToPose({ position: pickPos, yaw: pickYaw }, { speedScale: 1.0, mode: 'linear' });
    if (!res.ok) throw new Error(`Linear descend to pick failed: ${res.code} - ${res.message}`);
  }

  // Grasp with slip-fault recovery
  let grasped = false;
  for (let attempt = 0; attempt < 5; attempt++) {
    const closeRes = tools.closeGripper();
    const grip = tools.inspectGripper().data;
    if (closeRes.ok && grip.holdingObjectId === targetId) {
      grasped = true;
      break;
    }
    // Recover from GRIPPER_SLIP_FAULT or missed grasp
    tools.openGripper();
    if (closeRes.code === 'OBJECT_NOT_IN_RANGE') {
      const freshObj = tools.getObjectPose(targetId).data;
      tools.moveToPose({ position: freshObj.position, yaw: freshObj.yaw ?? pickYaw }, { speedScale: 0.8, mode: 'linear' });
    }
  }
  if (!grasped) {
    throw new Error('Failed to grasp target object after retries');
  }

  // Lift back up to abovePick
  const curJointsAfterPick = tools.getJointPositions().data;
  const qAbovePickHeld = solveValidIK(tools, abovePickPos, pickYaw, curJointsAfterPick, 0.004);
  if (!qAbovePickHeld) throw new Error('Failed to solve IK for lift abovePick');
  const liftRes = tools.moveJoints(qAbovePickHeld, { speedScale: 1.0 });
  if (!liftRes.ok) throw new Error(`Lift failed: ${liftRes.code} - ${liftRes.message}`);

  // Plan transfer to abovePlace (now holding the carried box!)
  const qAbovePlace = solveValidIK(tools, abovePlacePos, placeYaw, qAbovePickHeld, 0.006);
  const qPlace = solveValidIK(tools, placePos, placeYaw, qAbovePlace || qAbovePickHeld, 0);
  if (!qAbovePlace || !qPlace) {
    throw new Error('Failed to solve collision-free IK for place poses');
  }

  const pathToPlace = planJointPath(
    tools,
    qAbovePickHeld,
    qAbovePlace,
    abovePickPos,
    abovePlacePos,
    placeYaw,
    seed + 100,
    0.006
  );
  if (!pathToPlace) throw new Error('No collision-free path from pick to place');

  const placePreview = pathToPlace.map((q) => tools.computeFK(q).data.tcpPosition);
  tools.setPlannedPath(placePreview);

  executeJointPath(tools, pathToPlace, 1.0);

  // Descend to place
  const descendRes = tools.moveJoints(qPlace, { speedScale: 1.0 });
  if (!descendRes.ok) throw new Error(`Descend to place failed: ${descendRes.code} - ${descendRes.message}`);

  // Release object
  const openRes = tools.openGripper();
  if (!openRes.ok) throw new Error(`openGripper failed: ${openRes.code} - ${openRes.message}`);

  const status = tools.getMissionStatus().data;
  return {
    controller: 'atlas-dynamic-planner-v1',
    scenarioId: env.scenarioId,
    seed,
    missionStatus: status,
  };
}

export default runMission;
