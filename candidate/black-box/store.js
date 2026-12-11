/**
 * PROJECT ATLAS — Persistent Engineering Black Box Store (Level 2)
 */

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const STORE_PATH = path.join(__dirname, 'handover.json');

export const BLACK_BOX_STATUS = {
  implemented: true,
  storePath: 'candidate/black-box/handover.json',
  message: 'Level 2 Black Box handover store is active and persisted.',
};

function loadStore() {
  if (!fs.existsSync(STORE_PATH)) {
    return { schemaVersion: '1.0.0', workcell: 'ATLAS-6R Cell 04', entries: [], nextActions: [] };
  }
  return JSON.parse(fs.readFileSync(STORE_PATH, 'utf8'));
}

function writeStore(data) {
  data.updatedAt = new Date().toISOString();
  fs.writeFileSync(STORE_PATH, `${JSON.stringify(data, null, 2)}\n`, 'utf8');
}

export async function saveEntry(entry) {
  if (!entry || typeof entry !== 'object') {
    return { ok: false, implemented: true, message: 'Entry must be an object.' };
  }
  const store = loadStore();
  const id = entry.id || `ENTRY-${store.entries.length + 1}`;
  const record = { ...entry, id };
  const idx = store.entries.findIndex((e) => e.id === id);
  if (idx >= 0) store.entries[idx] = record;
  else store.entries.push(record);
  writeStore(store);
  return { ok: true, implemented: true, entry: record };
}

export async function listEntries() {
  const store = loadStore();
  return { ok: true, implemented: true, entries: store.entries };
}

export async function queryEntries(query = {}) {
  const store = loadStore();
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
  const store = loadStore();
  const verified = store.entries.filter((e) => e.status === 'verified');
  const outdatedOrFalse = store.entries.filter((e) => e.status === 'outdated' || e.status === 'contradicted');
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
