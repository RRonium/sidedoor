import { create } from "zustand";
import { api, ApiError } from "./api";
import { deadlineLabel, fmtDeadline } from "./format";
import { asMark, fmtMark, YOUR_DATE, type Mark } from "./marks";
import type { HackEvent, PrepBrief } from "./types";

/** Things that belong to you rather than to a search: the hackathons you saved, where you are with
 *  each one, the submission items you ticked and the dates you put on your calendar. Kept in this
 *  browser; SideDoor's server never sees them. Signed in, lib/sync.ts also keeps them in your account. */

export type Stage = "saved" | "registered" | "building" | "submitted" | "done";
export const STAGES: { id: Stage; label: string }[] = [
  { id: "saved", label: "Saved" },
  { id: "registered", label: "Registered" },
  { id: "building", label: "Building" },
  { id: "submitted", label: "Submitted" },
  { id: "done", label: "Done" },
];

/** A copy of the facts shown for a saved hackathon, so the list still reads after the search is gone. */
export interface Saved {
  id: string;
  name: string;
  url: string;
  organiser: string | null;
  deadline: string | null;
  /** What that date is and how exactly it is known. Missing on copies saved before SideDoor kept it. */
  deadlineLabel?: string | null;
  deadlineDayOnly?: boolean;
  deadlineApproximate?: boolean;
  start: string | null;
  end: string | null;
  mode: string;
  source: string;
  stage: Stage;
  savedAt: string;
  /** Your own working notes for this hackathon. */
  notes?: string;
  repo?: string;
  demo?: string;
  submission?: string;
  todos?: { text: string; done: boolean }[];
}

export type BriefState = { state: "loading" } | { state: "ready"; data: PrepBrief } | { state: "error"; error: string };

interface Mine {
  saved: Record<string, Saved>;
  marks: Record<string, Mark>; // dates put on the calendar, by mark id
  ticks: Record<string, string[]>; // event id -> submission lines ticked
  briefs: Record<string, BriefState>; // "<search id>:<event id>"; not kept between visits
  compare: string[]; // up to three event ids, for this visit
  seen: Record<string, string[]>; // profile key -> event ids in the last finished search with that profile
  fresh: Record<string, true>; // event ids in the current results that were not in the search before
  toggleCompare: (id: string) => void;
  clearCompare: () => void;
  patch: (id: string, change: Partial<Saved>) => void;
  markSeen: (profileKey: string, ids: string[]) => void;
  toggleSave: (e: HackEvent) => void;
  setStage: (id: string, stage: Stage) => void;
  remove: (id: string) => void;
  toggleTick: (id: string, text: string) => void;
  setMark: (m: Mark) => void;
  removeMark: (id: string) => void;
  /** Everything an account syncs, replaced at once (lib/sync.ts). */
  replace: (next: Synced) => void;
  loadBrief: (searchId: string, eventId: string, again?: boolean) => Promise<void>;
}

const KEY = "sidedoor.mine.v1";
export const MAX_COMPARE = 3;

export type Synced = Pick<Mine, "saved" | "marks" | "ticks">;
type Kept = Synced & Pick<Mine, "seen">;
const obj = (v: unknown) => (v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, never>) : {});

function read(): Kept {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) ?? "{}");
    const marks = Object.fromEntries(Object.entries(obj(raw.marks)).filter(([, m]) => asMark(m)));
    return { saved: obj(raw.saved), marks, ticks: obj(raw.ticks), seen: obj(raw.seen) };
  } catch {
    return { saved: {}, marks: {}, ticks: {}, seen: {} };
  }
}

function write(s: Kept) {
  try {
    localStorage.setItem(KEY, JSON.stringify({ saved: s.saved, marks: s.marks, ticks: s.ticks, seen: s.seen }));
  } catch {
    /* private mode or a full disk: the list still works for this visit */
  }
}

export const useMine = create<Mine>((set, get) => ({
  ...read(),
  briefs: {},
  compare: [],
  fresh: {},
  toggleCompare: (id) => {
    const cur = get().compare;
    set({ compare: cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id].slice(-MAX_COMPARE) });
  },
  clearCompare: () => set({ compare: [] }),
  patch: (id, change) => {
    const cur = get().saved[id];
    if (!cur) return;
    set({ saved: { ...get().saved, [id]: { ...cur, ...change } } });
    write(get());
  },
  markSeen: (profileKey, ids) => {
    const before = get().seen[profileKey];
    const known = new Set(before ?? []);
    // The first search with a profile has nothing to compare with, so nothing is marked new.
    const fresh: Record<string, true> = {};
    if (before) for (const id of ids) if (!known.has(id)) fresh[id] = true;
    const seen = { ...get().seen, [profileKey]: ids.slice(0, 600) };
    for (const k of Object.keys(seen).slice(0, -8)) delete seen[k]; // keep the last few profiles only
    set({ seen, fresh });
    write(get());
  },
  toggleSave: (e) => {
    const saved = { ...get().saved };
    if (saved[e.id]) delete saved[e.id];
    else
      saved[e.id] = {
        id: e.id,
        name: e.event_name,
        url: e.registration_url || e.event_url,
        organiser: e.organiser ?? null,
        deadline: e.registration_deadline ?? null,
        deadlineLabel: e.deadline_label ?? null,
        deadlineDayOnly: !!e.deadline_day_only,
        deadlineApproximate: !!e.deadline_approximate,
        start: e.start_date ?? null,
        end: e.end_date ?? null,
        mode: e.mode,
        source: e.sources[0] ?? "",
        stage: "saved",
        savedAt: new Date().toISOString(),
      };
    set({ saved });
    write(get());
  },
  setStage: (id, stage) => {
    const cur = get().saved[id];
    if (!cur) return;
    set({ saved: { ...get().saved, [id]: { ...cur, stage } } });
    write(get());
  },
  remove: (id) => {
    const saved = { ...get().saved };
    const ticks = { ...get().ticks };
    delete saved[id];
    delete ticks[id];
    set({ saved, ticks });
    write(get());
  },
  toggleTick: (id, text) => {
    const cur = get().ticks[id] ?? [];
    const next = cur.includes(text) ? cur.filter((t) => t !== text) : [...cur, text];
    set({ ticks: { ...get().ticks, [id]: next } });
    write(get());
  },
  setMark: (m) => {
    set({ marks: { ...get().marks, [m.id]: m } });
    write(get());
  },
  removeMark: (id) => {
    const marks = { ...get().marks };
    delete marks[id];
    set({ marks });
    write(get());
  },
  replace: (next) => {
    set(next);
    write(get());
  },
  loadBrief: async (searchId, eventId, again = false) => {
    const key = `${searchId}:${eventId}`;
    const have = get().briefs[key];
    if (have && (have.state === "loading" || (have.state === "ready" && !again))) return;
    set({ briefs: { ...get().briefs, [key]: { state: "loading" } } });
    try {
      const data = await api.prep(searchId, eventId);
      set({ briefs: { ...get().briefs, [key]: { state: "ready", data } } });
    } catch (err) {
      const error = err instanceof ApiError ? err.message : "The server did not answer. Check that it is running, then try again.";
      set({ briefs: { ...get().briefs, [key]: { state: "error", error } } });
    }
  },
}));

/** Pairs of saved hackathons whose event dates overlap: id -> names of the ones it clashes with. */
export function clashes(saved: Saved[]): Record<string, string[]> {
  const out: Record<string, string[]> = {};
  const dated = saved.filter((s) => s.start && s.stage !== "done");
  for (let i = 0; i < dated.length; i++)
    for (let j = i + 1; j < dated.length; j++) {
      const a = dated[i], b = dated[j];
      if (a.start! <= (b.end ?? b.start!) && b.start! <= (a.end ?? a.start!)) {
        (out[a.id] ??= []).push(b.name);
        (out[b.id] ??= []).push(a.name);
      }
    }
  return out;
}

const pad = (n: number) => String(n).padStart(2, "0");
const icsText = (t: string) => t.replace(/\\/g, "\\\\").replace(/([,;])/g, "\\$1").replace(/\r?\n/g, "\\n");
const icsDay = (iso: string, plus = 0) => {
  const d = new Date(`${iso.slice(0, 10)}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + plus);
  return `${d.getUTCFullYear()}${pad(d.getUTCMonth() + 1)}${pad(d.getUTCDate())}`;
};
const icsStamp = (d: Date) => `${d.getUTCFullYear()}${pad(d.getUTCMonth() + 1)}${pad(d.getUTCDate())}T${pad(d.getUTCHours())}${pad(d.getUTCMinutes())}${pad(d.getUTCSeconds())}Z`;

/** The deadline of a saved copy, for the shared formatters. An older copy does not say whether its
 *  time was stated, so only its day is shown. */
export const savedDeadline = (s: Saved) => ({
  registration_deadline: s.deadline,
  deadline_label: s.deadlineLabel,
  deadline_day_only: s.deadlineDayOnly ?? true,
  deadline_approximate: s.deadlineApproximate,
});

/** A calendar file for saved hackathons: each deadline with a reminder the day
 *  before, and each event's dates as an all-day entry; then the calendar entries given. Only what
 *  was stated, or typed by the student, is written. */
export function savedIcs(saved: Saved[], marks: Mark[] = [], now = new Date()): string {
  const out = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//SideDoor//My hackathons//EN", "CALSCALE:GREGORIAN"];
  for (const s of saved) {
    const note = icsText(`${s.url}\nSaved in SideDoor on ${s.savedAt.slice(0, 10)}. Confirm the date on the official page.`);
    const due = s.deadline ? new Date(s.deadline) : null;
    const d = savedDeadline(s);
    const label = deadlineLabel(d);
    if (s.deadline && due && !Number.isNaN(due.getTime()))
      out.push("BEGIN:VEVENT", `UID:${s.id}-closes@sidedoor`, `DTSTAMP:${icsStamp(now)}`, ...(d.deadline_day_only || d.deadline_approximate
          ? [`DTSTART;VALUE=DATE:${icsDay(s.deadline)}`, `DTEND;VALUE=DATE:${icsDay(s.deadline, 1)}`] // no exact time to write
          : [`DTSTART:${icsStamp(due)}`, `DTEND:${icsStamp(due)}`]),
        `SUMMARY:${icsText(`${label}: ${s.name}`)}`, `URL:${s.url}`, `DESCRIPTION:${icsText(`${label}: ${fmtDeadline(d)}.\n`)}${note}`,
        "BEGIN:VALARM", "ACTION:DISPLAY", `DESCRIPTION:${icsText(`Tomorrow: ${label} (${s.name})`)}`, "TRIGGER:-P1D", "END:VALARM", "END:VEVENT");
    if (s.start)
      out.push("BEGIN:VEVENT", `UID:${s.id}-event@sidedoor`, `DTSTAMP:${icsStamp(now)}`, `DTSTART;VALUE=DATE:${icsDay(s.start)}`,
        `DTEND;VALUE=DATE:${icsDay(s.end ?? s.start, 1)}`, `SUMMARY:${icsText(s.name)}`, `URL:${s.url}`, `DESCRIPTION:${note}`, "END:VEVENT");
  }
  for (const m of marks) {
    const start = new Date(`${m.date}T${m.time ?? "00:00"}:00+05:30`);
    // A time on an entry of several days belongs to its first day, so the entry stays all-day.
    const timed = m.time && !m.end;
    const note = [`${m.label === YOUR_DATE ? "Your date" : m.label}: ${fmtMark(m)}.`, m.note, m.url, m.label === YOUR_DATE ? "" : "Confirm the date on the official page."].filter(Boolean).join("\n");
    out.push("BEGIN:VEVENT", `UID:${m.id}-mark@sidedoor`, `DTSTAMP:${icsStamp(now)}`, ...(timed
        ? [`DTSTART:${icsStamp(start)}`, `DTEND:${icsStamp(start)}`]
        : [`DTSTART;VALUE=DATE:${icsDay(m.date)}`, `DTEND;VALUE=DATE:${icsDay(m.end ?? m.date, 1)}`]),
      `SUMMARY:${icsText(m.label === YOUR_DATE ? m.title : `${m.label}: ${m.title}`)}`, ...(m.url ? [`URL:${m.url}`] : []), `DESCRIPTION:${icsText(note)}`,
      "BEGIN:VALARM", "ACTION:DISPLAY", `DESCRIPTION:${icsText(`Tomorrow: ${m.title}`)}`, "TRIGGER:-P1D", "END:VALARM", "END:VEVENT");
  }
  out.push("END:VCALENDAR");
  return out.join("\r\n") + "\r\n";
}
