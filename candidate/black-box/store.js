/**
 * PROJECT ATLAS — Persistent Engineering Black Box Store (Level 2)
 *
 * Isomorphic ES module: persists to `candidate/black-box/handover.json` in Node.js,
 * and falls back to the embedded handover snapshot in browser environments (Vite dashboard).
 */

const IS_NODE =
  typeof process !== 'undefined' &&
  Boolean(process.versions && process.versions.node);

const INITIAL_STORE = {
  schemaVersion: '1.0.0',
  workcell: 'ATLAS-6R Cell 04',
  updatedAt: '2026-12-11T05:52:00Z',
  entries: [
    {
      id: 'FACT-01',
      status: 'verified',
      topic: 'Robot Geometry & Module Dimensions',
      claim:
        'Tool offset dTool = 0.14 m from wrist center to TCP; EM-01 height = 0.08 m (center 0.04 m above surface). Carried OBB is included in swept collision checks, so TCP must clear obstacles by >= 0.04 m + safety margin.',
      citations: ['01_shift_alpha_log.md', 'packages/robot-model/index.js', 'packages/collision-engine/index.js'],
    },
    {
      id: 'FACT-02',
      status: 'verified',
      topic: 'Safe Release Height',
      claim: 'Releasing EM-01 more than 45 mm above the destination platform surface triggers UNSAFE_DROP_HEIGHT.',
      citations: ['01_shift_alpha_log.md', 'packages/simulation-engine/index.js', 'docs/API_AND_ROBOT.md'],
    },
    {
      id: 'FACT-03',
      status: 'verified',
      topic: 'IK Branch Continuity',
      claim:
        'Passing { seedJoints: currentJoints } to solveIK prevents ~180 deg J4/J6 wrist flips and cuts joint travel, because solveIK sorts analytical branches by jointSpaceDistance(branch, seedJoints).',
      citations: ['03_experiment_ik_flip.md (REC-03)', 'packages/kinematics/index.js'],
    },
    {
      id: 'FACT-04',
      status: 'verified',
      topic: 'Upgraded Barrier & Station B Shift',
      claim:
        'MC-412 replaced baffle_main with a 0.42 m tall barrier, shifted Processing Station B +40 mm along +Y, and enabled bounded optical sensor uncertainty (<= 0.012 m). Grasp capture radius is 0.032 m XY, so 10-12 mm noise succeeds if no extra XY bias is added.',
      citations: ['04_maintenance_change_order.txt (MC-412)', 'packages/robot-model/index.js', 'scenarios/public/soak_test_fault.json'],
    },
    {
      id: 'FACT-05',
      status: 'verified',
      topic: 'Gripper Slip Fault Root Cause',
      claim:
        'First-attempt closeGripper() failure on Station A is transient GRIPPER_SLIP_FAULT, not an IK error. Inspecting gripper state, calling openGripper(), and retrying closeGripper() recovers cleanly.',
      citations: ['06_raw_fault_trace.json (REC-06)', '04_maintenance_change_order.txt (MC-412)', 'packages/simulation-engine/index.js'],
    },
    {
      id: 'FACT-06',
      status: 'verified',
      topic: 'True Speed Scale Limit',
      claim: 'Valid speedScale range is [0.05, 1.0]. Setting speedScale = 1.0 is valid and safe; only values > 1.0 trigger SPEED_LIMIT_EXCEEDED.',
      citations: ['02_experiment_speed_cap.json (REC-02)', 'packages/robot-model/index.js', 'docs/API_AND_ROBOT.md'],
    },
    {
      id: 'DEBUNKED-01',
      status: 'outdated',
      topic: 'Obsolete 0.28 m Barrier & z=0.36 m Clearance',
      claim:
        "OUTDATED: Shift Alpha's note that baffle_main is 0.28 m tall and z = 0.36 m clears any central barrier is obsolete after MC-412 raised the barrier to 0.42 m.",
      citations: ['01_shift_alpha_log.md', '04_maintenance_change_order.txt (MC-412)'],
    },
    {
      id: 'DEBUNKED-02',
      status: 'contradicted',
      topic: 'False 0.80 Speed Cap Assumption',
      claim:
        "FALSE / CONTRADICTED: Engineer M. Chen's assumption in REC-02 and Shift Beta note that speedScale must never exceed 0.80 is contradicted by the engine error message ('must be within [0.05, 1.]') and packages/robot-model/index.js (max = 1.0).",
      citations: ['02_experiment_speed_cap.json (REC-02)', '05_shift_beta_contradiction.md', 'packages/robot-model/index.js'],
    },
    {
      id: 'DEBUNKED-03',
      status: 'contradicted',
      topic: 'False IK Solver Blame',
      claim:
        "FALSE / MISDIAGNOSED: Shift Beta's claim that packages/kinematics/index.js needs rewriting due to IK inaccuracy on Station A is contradicted by REC-06, which shows IK landed within dXY = 9.4 mm (well inside 32 mm graspRadiusXY) and the actual fault was GRIPPER_SLIP_FAULT.",
      citations: ['05_shift_beta_contradiction.md', '06_raw_fault_trace.json (REC-06)'],
    },
  ],
  nextActions: [
    'Keep packages/ unmodified; implement all planning, fault recovery, and efficiency logic in candidate/controller/missionController.js.',
    'Use speedScale up to 1.0 and pass seedJoints consistently to solveIK to minimize cycle time and joint travel.',
    'Always read env.obstacles, env.destination, and getObjectPose() dynamically, and verify closeGripper() with inspectGripper() + openGripper() retry.',
  ],
};

let memoryStore = structuredClone(INITIAL_STORE);

export const BLACK_BOX_STATUS = {
  implemented: true,
  storePath: 'candidate/black-box/handover.json',
  message: 'Level 2 Black Box handover store is active and persisted.',
};

async function getNodeStoreHelpers() {
  const [{ default: fs }, { default: path }, { fileURLToPath }] = await Promise.all([
    import('node:fs'),
    import('node:path'),
    import('node:url'),
  ]);
  const __dirname = path.dirname(fileURLToPath(import.meta.url));
  const storePath = path.join(__dirname, 'handover.json');
  return { fs, storePath };
}

async function loadStore() {
  if (!IS_NODE) return memoryStore;
  const { fs, storePath } = await getNodeStoreHelpers();
  if (!fs.existsSync(storePath)) return memoryStore;
  return JSON.parse(fs.readFileSync(storePath, 'utf8'));
}

async function writeStore(data) {
  data.updatedAt = new Date().toISOString();
  memoryStore = data;
  if (!IS_NODE) return;
  const { fs, storePath } = await getNodeStoreHelpers();
  fs.writeFileSync(storePath, `${JSON.stringify(data, null, 2)}\n`, 'utf8');
}

export async function saveEntry(entry) {
  if (!entry || typeof entry !== 'object') {
    return { ok: false, implemented: true, message: 'Entry must be an object.' };
  }
  const store = await loadStore();
  const id = entry.id || `ENTRY-${store.entries.length + 1}`;
  const record = { ...entry, id };
  const idx = store.entries.findIndex((e) => e.id === id);
  if (idx >= 0) store.entries[idx] = record;
  else store.entries.push(record);
  await writeStore(store);
  return { ok: true, implemented: true, entry: record };
}

export async function listEntries() {
  const store = await loadStore();
  return { ok: true, implemented: true, entries: store.entries };
}

export async function queryEntries(query = {}) {
  const store = await loadStore();
  const qText = (query.text || '').toLowerCase();
  const qStatus = (query.status || '').toLowerCase();
  const matches = store.entries.filter((e) => {
    if (qStatus && (e.status || '').toLowerCase() !== qStatus) return false;
    if (!qText) return true;
    return JSON.stringify(e).toLowerCase().includes(qText);
  });
  return { ok: true, implemented: true, entries: matches };
}

export async function exportHandover() {
  const store = await loadStore();
  const verified = store.entries.filter((e) => e.status === 'verified');
  const outdatedOrFalse = store.entries.filter(
    (e) => e.status === 'outdated' || e.status === 'contradicted'
  );
  return {
    ok: true,
    implemented: true,
    workcell: store.workcell,
    updatedAt: store.updatedAt,
    verifiedCount: verified.length,
    outdatedOrFalseCount: outdatedOrFalse.length,
    verified,
    outdatedOrFalse,
    nextActions: store.nextActions || [],
  };
}
