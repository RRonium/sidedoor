import { create } from "zustand";
import { asMark } from "./marks";
import { useMine, type Saved, type Synced } from "./mine";
import { supabase } from "./supabase";

/** Keeps saved hackathons and calendar marks the same on every device of a signed-in student.
 *  Each item carries the time it last changed; the newest copy wins, and a removal is kept as a row
 *  marked deleted so that other devices learn of it. */

type Kind = "saved" | "mark";
interface Stamp {
  at: string;
  deleted?: true;
  dirty?: true; // changed here, not uploaded yet
  local?: true; // the student chose to keep it out of the account
}
interface Meta {
  user: string | null;
  stamps: Record<string, Stamp>; // "saved:<id>" or "mark:<id>"
}
interface Row {
  id: string;
  kind: Kind;
  data: unknown;
  updated_at: string;
  deleted: boolean;
}

interface SyncState {
  status: "off" | "syncing" | "synced" | "error";
  error: string | null;
  /** Items made before signing in that are waiting for the student's answer. */
  ask: number;
}
export const useSync = create<SyncState>(() => ({ status: "off", error: null, ask: 0 }));

const KEY = "sidedoor.sync.v1";
const PAGE = 500;
const MAX_BYTES = 12_000; // the table refuses rows over 16 KB as Postgres stores them

function readMeta(): Meta {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) ?? "{}");
    return { user: typeof raw.user === "string" ? raw.user : null, stamps: raw.stamps && typeof raw.stamps === "object" ? raw.stamps : {} };
  } catch {
    return { user: null, stamps: {} };
  }
}
let meta = readMeta();
function keep() {
  try {
    localStorage.setItem(KEY, JSON.stringify(meta));
  } catch {
    /* private mode or a full disk: syncing still works for this visit */
  }
}

const split = (key: string): [Kind, string] => [key.slice(0, key.indexOf(":")) as Kind, key.slice(key.indexOf(":") + 1)];
/** Everything here that an account can hold, by key. */
function here(): Record<string, unknown> {
  const { saved, marks, ticks } = useMine.getState();
  const out: Record<string, unknown> = {};
  for (const s of Object.values(saved)) out[`saved:${s.id}`] = { ...s, ticks: ticks[s.id] ?? [] };
  for (const m of Object.values(marks)) out[`mark:${m.id}`] = m;
  return out;
}
let askLater = false; // the question was closed without an answer: not again in this visit
const waiting = () => Object.keys(here()).filter((k) => !meta.stamps[k]);
const asking = () => (askLater || !meta.user ? 0 : waiting().length);
const dirty = () => Object.keys(meta.stamps).filter((k) => meta.stamps[k].dirty);
export const unsynced = () => dirty().length;

/** Now, or just after the copy it replaces when this device's clock runs behind. */
function touch(key: string, deleted: boolean) {
  const before = Date.parse(meta.stamps[key]?.at ?? "") || 0;
  meta.stamps[key] = { at: new Date(Math.max(Date.now(), before + 1)).toISOString(), dirty: true, ...(deleted ? { deleted: true as const } : {}) };
}

const copy = (): Synced => {
  const { saved, marks, ticks } = useMine.getState();
  return { saved: { ...saved }, marks: { ...marks }, ticks: { ...ticks } };
};
function drop(from: Synced, key: string) {
  const [kind, id] = split(key);
  if (kind === "saved") {
    delete from.saved[id];
    delete from.ticks[id];
  } else delete from.marks[id];
}
let applying = false; // a change that came from the account, not from the student
function replace(next: Synced) {
  applying = true;
  try {
    useMine.getState().replace(next);
  } finally {
    applying = false;
  }
}

useMine.subscribe((now, before) => {
  if (!meta.user || applying || (now.saved === before.saved && now.marks === before.marks && now.ticks === before.ticks)) return;
  let changed = false;
  const note = (key: string, was: unknown, is: unknown) => {
    const stamp = meta.stamps[key];
    if (stamp?.local) {
      if (is) return;
      delete meta.stamps[key];
    } else if (stamp || !was) touch(key, !is);
    else return; // still waiting for the student's answer: no stamp until then
    changed = true;
  };
  for (const id of new Set([...Object.keys(now.saved), ...Object.keys(before.saved)]))
    if (now.saved[id] !== before.saved[id] || (now.saved[id] && now.ticks[id] !== before.ticks[id])) note(`saved:${id}`, before.saved[id], now.saved[id]);
  for (const id of new Set([...Object.keys(now.marks), ...Object.keys(before.marks)]))
    if (now.marks[id] !== before.marks[id]) note(`mark:${id}`, before.marks[id], now.marks[id]);
  useSync.setState({ ask: asking() });
  if (!changed) return;
  keep();
  soon();
});

const asSaved = (v: unknown): (Saved & { ticks?: unknown }) | null => {
  const s = v as Saved;
  return s && typeof s === "object" && [s.id, s.name, s.url, s.stage, s.savedAt].every((x) => typeof x === "string") && /^https?:/i.test(s.url) ? s : null;
};

function merge(rows: Row[]) {
  const next = copy();
  const local = here();
  let changed = false;
  for (const row of rows) {
    const [kind, id] = split(row.id);
    const stamp = meta.stamps[row.id];
    const have = row.id in local;
    if (stamp?.local) continue;
    if (!stamp && have && row.deleted) continue; // made here while signed out: the student is asked
    if (stamp && Date.parse(row.updated_at) <= Date.parse(stamp.at)) {
      if (stamp.deleted) {
        if (have) { drop(next, row.id); changed = true; }
        continue;
      }
      if (have) continue; // this device agrees, or has a later change to upload
    }
    if (row.deleted) drop(next, row.id);
    else if (kind === "saved") {
      const s = asSaved(row.data);
      if (!s || s.id !== id) continue;
      const { ticks, ...rest } = s;
      next.saved[id] = rest;
      next.ticks[id] = Array.isArray(ticks) ? ticks.filter((t): t is string => typeof t === "string") : [];
    } else {
      const m = asMark(row.data);
      if (!m || m.id !== id) continue;
      next.marks[id] = m;
    }
    meta.stamps[row.id] = { at: row.updated_at, ...(row.deleted ? { deleted: true as const } : {}) };
    changed = true;
  }
  if (!changed) return;
  replace(next);
  keep();
}

let running: Promise<void> | null = null;
let again = false;
let timer: ReturnType<typeof setTimeout> | undefined;
let lastRun = 0;

/** One round: read the account, take what is newer, then upload what changed here. */
async function round(user: string) {
  const db = await supabase();
  const gone = () => meta.user !== user; // signed out, or someone else signed in, while waiting
  const rows: Row[] = [];
  for (let from = 0; ; from += PAGE) {
    const { data, error } = await db.from("items").select("id,kind,data,updated_at,deleted").eq("user_id", user).order("id").range(from, from + PAGE - 1);
    if (gone()) return;
    if (error) throw error;
    rows.push(...(data as Row[]));
    if (data.length < PAGE) break;
  }
  merge(rows);

  const local = here();
  const out: (Row & { user_id: string })[] = [];
  let tooBig = 0;
  for (const key of dirty()) {
    const stamp = meta.stamps[key];
    if (!stamp.deleted && !(key in local)) continue;
    const data = stamp.deleted ? {} : local[key];
    if (new Blob([JSON.stringify(data)]).size > MAX_BYTES) tooBig++;
    else out.push({ user_id: user, id: key, kind: split(key)[0], data, updated_at: stamp.at, deleted: !!stamp.deleted });
  }
  for (let i = 0; i < out.length; i += PAGE) {
    const part = out.slice(i, i + PAGE);
    const { error } = await db.from("items").upsert(part, { onConflict: "user_id,id" });
    if (gone()) return;
    if (error) throw error;
    for (const r of part) if (meta.stamps[r.id]?.at === r.updated_at) delete meta.stamps[r.id].dirty; // not if it changed again meanwhile
    keep();
  }
  const one = tooBig === 1;
  useSync.setState({
    ask: asking(),
    status: tooBig ? "error" : "synced",
    error: tooBig ? `${tooBig} item${one ? " is" : "s are"} too long to sync and stay${one ? "s" : ""} in this browser. Shorten the notes to sync ${one ? "it" : "them"}.` : null,
  });
}

export function syncNow(): Promise<void> {
  clearTimeout(timer);
  if (!meta.user) return Promise.resolve();
  if (running) {
    again = true;
    return running;
  }
  lastRun = Date.now();
  useSync.setState({ status: "syncing" });
  running = (async () => {
    try {
      do {
        again = false;
        if (meta.user) await round(meta.user);
      } while (again);
    } catch {
      if (meta.user) useSync.setState({ status: "error", error: "Not synced. Your changes are kept in this browser and are sent when the connection is back." });
    } finally {
      running = null;
      if (!meta.user) useSync.setState({ status: "off", error: null, ask: 0 });
      else if (again) soon();
    }
  })();
  return running;
}
function soon() {
  clearTimeout(timer);
  timer = setTimeout(() => void syncNow(), 800);
}

window.addEventListener("online", () => void syncNow());
// Another device may have changed something while this page was in the background.
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && Date.now() - lastRun > 15_000) void syncNow();
});

export function startSync(user: string) {
  if (meta.user === user && useSync.getState().status !== "off") return; // the client repeats "signed in" on focus
  if (meta.user && meta.user !== user) stopSync();
  if (meta.user !== user) askLater = false;
  meta.user = user;
  keep();
  void syncNow();
}

/** Signed out: what belongs to the account leaves this browser. What was never in it stays. */
export function stopSync() {
  clearTimeout(timer);
  if (meta.user) {
    const next = copy();
    for (const [key, stamp] of Object.entries(meta.stamps)) {
      if (stamp.local) continue;
      drop(next, key);
      delete meta.stamps[key];
    }
    meta.user = null;
    replace(next);
    keep();
  }
  useSync.setState({ status: "off", error: null, ask: 0 });
}

/** The answer about items made before signing in: add them to the account, keep them in this
 *  browser only, or ask again on another visit. */
export function answerAsk(answer: "add" | "keep" | "later") {
  if (answer === "later") askLater = true;
  else
    for (const key of waiting()) {
      if (answer === "add") touch(key, false);
      else meta.stamps[key] = { at: new Date().toISOString(), local: true };
    }
  keep();
  useSync.setState({ ask: 0 });
  if (answer === "add") void syncNow();
}
