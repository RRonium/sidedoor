import { deadlineLabel, fmtDate } from "./format";
import type { Opportunity } from "./opps";
import type { HackEvent } from "./types";

/** A date the student put on their calendar: one SideDoor read on a page, or one they typed. */
export interface Mark {
  id: string;
  kind: "hackathon" | "internship" | "own";
  /** The event or role it was made from; absent on the student's own entries. */
  sourceId?: string;
  title: string;
  date: string; // YYYY-MM-DD
  end?: string; // YYYY-MM-DD, later than `date`
  time?: string; // HH:MM, IST like every other time in the app
  /** What the date is, in the source's terms, or YOUR_DATE once the student typed or changed it. */
  label: string;
  url?: string;
  note?: string;
  addedAt: string;
}
export type Draft = Omit<Mark, "addedAt">;

export const YOUR_DATE = "your date";
const LIMITS = { title: 200, url: 2000, note: 2000 };

export const eventMarkId = (e: Pick<HackEvent, "id">) => `h-${e.id}`;
export const oppMarkId = (o: Pick<Opportunity, "id">) => `i-${o.id}`;

/** The deadline when one was read, otherwise the event's own days, otherwise an empty date. */
export function draftFromEvent(e: HackEvent): Draft {
  const base = { id: eventMarkId(e), kind: "hackathon" as const, sourceId: e.id, title: e.event_name.slice(0, LIMITS.title), url: e.registration_url || e.event_url };
  const due = e.registration_deadline;
  if (due) {
    // A time that was not stated, or was worked out from a countdown, is not filled in as exact.
    const exact = due.length > 10 && !e.deadline_day_only && !e.deadline_approximate;
    return { ...base, date: due.slice(0, 10), time: exact ? due.slice(11, 16) : undefined, label: deadlineLabel(e) };
  }
  if (e.start_date) return { ...base, date: e.start_date.slice(0, 10), end: e.end_date && e.end_date > e.start_date ? e.end_date.slice(0, 10) : undefined, label: e.end_date ? "Event dates" : "Starts" };
  return { ...base, date: "", label: YOUR_DATE };
}

export function draftFromOpp(o: Opportunity): Draft {
  const title = (o.company ? `${o.title}, ${o.company}` : o.title).slice(0, LIMITS.title);
  return { id: oppMarkId(o), kind: "internship", sourceId: o.id, title, url: o.url, date: o.deadline?.slice(0, 10) ?? "", label: o.deadline ? "Closes" : YOUR_DATE };
}

export function ownDraft(date = ""): Draft {
  const id = `o-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
  return { id, kind: "own", title: "", date, label: YOUR_DATE };
}

const realDay = (d: string) => {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(d)) return false;
  const t = new Date(`${d}T00:00:00Z`);
  return !Number.isNaN(t.getTime()) && t.toISOString().slice(0, 10) === d;
};
const webLink = (u: string) => {
  try {
    return ["http:", "https:"].includes(new URL(u).protocol);
  } catch {
    return false;
  }
};

export type DraftErrors = Partial<Record<"title" | "date" | "end" | "time" | "url" | "note", string>>;

export function checkDraft(d: Draft): DraftErrors {
  const out: DraftErrors = {};
  if (!d.title.trim()) out.title = "Enter a title.";
  else if (d.title.trim().length > LIMITS.title) out.title = `Keep the title under ${LIMITS.title} characters.`;
  if (!realDay(d.date)) out.date = "Pick a date.";
  if (d.end && (!realDay(d.end) || d.end < d.date)) out.end = "The end must be on or after the date.";
  if (d.time && !/^([01]\d|2[0-3]):[0-5]\d$/.test(d.time)) out.time = "Enter a time such as 18:30.";
  if (d.url?.trim() && (!webLink(d.url.trim()) || d.url.trim().length > LIMITS.url)) out.url = "Enter a full web address, starting with https://.";
  if (d.note && d.note.length > LIMITS.note) out.note = `Keep the note under ${LIMITS.note} characters.`;
  return out;
}

/** The mark to keep. The source's label survives only while its date, end and time are untouched. */
export function finishDraft(d: Draft, offered: Draft, addedAt = new Date().toISOString()): Mark {
  const end = d.end && d.end !== d.date ? d.end : undefined;
  const same = d.date === offered.date && end === offered.end && (d.time || undefined) === offered.time;
  return {
    ...d,
    title: d.title.trim(),
    end,
    time: d.time || undefined,
    url: d.url?.trim() || undefined,
    note: d.note?.trim() || undefined,
    label: same ? offered.label : YOUR_DATE,
    addedAt,
  };
}

/** A stored or synced mark, or null when it does not have the shape the app draws. */
export function asMark(v: unknown): Mark | null {
  if (!v || typeof v !== "object") return null;
  const m = v as Mark;
  const text = [m.id, m.title, m.date, m.label, m.addedAt].every((x) => typeof x === "string");
  const optional = [m.end, m.time, m.url, m.note, m.sourceId].every((x) => x === undefined || typeof x === "string");
  if (!text || !optional || !["hackathon", "internship", "own"].includes(m.kind)) return null;
  return Object.keys(checkDraft(m)).length ? null : m;
}

export const fmtMark = (m: Pick<Mark, "date" | "end" | "time">) =>
  `${fmtDate(m.date)}${m.end ? ` – ${fmtDate(m.end)}` : ""}${m.time ? `, ${m.time} IST` : ""}`;
