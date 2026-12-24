import type { EligibilityLabel, HackEvent, Status } from "./types";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "2027-01-29" -> "29 Jan 2027". Dates are already IST from the backend. */
export function fmtDate(iso?: string | null, withYear = true): string {
  if (!iso) return "not stated";
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  if (!y || !m || !d) return iso;
  return `${d} ${MONTHS[m - 1]}${withYear ? ` ${y}` : ""}`;
}

export function fmtRange(e: HackEvent): string {
  if (!e.start_date && e.end_date) return `ends ${fmtDate(e.end_date)}`;
  if (!e.start_date) return "dates not stated";
  if (!e.end_date || e.end_date === e.start_date) return fmtDate(e.start_date);
  const sameYear = e.start_date.slice(0, 4) === e.end_date.slice(0, 4);
  return `${fmtDate(e.start_date, !sameYear)} – ${fmtDate(e.end_date)}`;
}

type Deadline = Pick<HackEvent, "registration_deadline" | "deadline_label" | "deadline_day_only" | "deadline_approximate">;

/** What the date is, in the source's terms. Never assumed to be registration closing. */
export const deadlineLabel = (e: Deadline): string => e.deadline_label || "Deadline";

/** The day, and the time only when the source gave one ("about" when it was worked out). */
export function fmtDeadline(e: Deadline): string {
  if (!e.registration_deadline) return "deadline not stated";
  const time = e.deadline_day_only || e.registration_deadline.length <= 10 ? "" : `${e.deadline_approximate ? ", about" : ""} ${e.registration_deadline.slice(11, 16)} IST`;
  return `${fmtDate(e.registration_deadline)}${time}`;
}

export function daysLabel(d?: number | null): { text: string; tone: "red" | "amber" | "green" | "muted" } {
  if (d === null || d === undefined) return { text: "no deadline", tone: "muted" };
  if (d < 0) return { text: "closed", tone: "muted" };
  if (d === 0) return { text: "today", tone: "red" };
  if (d <= 3) return { text: `${d}d left`, tone: "red" };
  if (d <= 10) return { text: `${d}d left`, tone: "amber" };
  return { text: `${d}d left`, tone: "green" };
}

export function fmtTime(iso?: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  return d.toLocaleString("en-IN", { timeZone: "Asia/Kolkata", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hour12: false });
}

export const ELIG_TONE: Record<EligibilityLabel, "green" | "blue" | "amber" | "red"> = {
  eligible: "green",
  "likely eligible": "blue",
  unclear: "amber",
  "not eligible": "red",
};

export const STATUS_TONE: Record<Status, "green" | "amber" | "red" | "muted"> = {
  open: "green",
  unverified: "amber",
  closed: "muted",
  cancelled: "red",
};

export const SOURCE_LABEL: Record<string, string> = {
  unstop: "Unstop",
  devfolio: "Devfolio",
  luma: "Luma",
  devpost: "Devpost",
  mlh: "MLH",
  reskilll: "Reskilll",
  hackerearth: "HackerEarth",
  hack2skill: "Hack2skill",
  college: "College sites",
  verify: "Verify",
  sponsors: "Sponsors",
  "prove-it": "Prove it",
};

export const usd = (n?: number | null) => (n === null || n === undefined ? "$0.00" : `$${n.toFixed(n < 1 ? 3 : 2)}`);

export function hostOf(url?: string | null): string {
  if (!url) return "";
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

/** What is wrong with the server's TinyFish key, in a few words; null when nothing is known to be. */
export function keyProblem(health: { tinyfish_configured: boolean; problems?: { code: string }[] } | null | undefined): string | null {
  if (!health) return null;
  if (!health.tinyfish_configured) return "TinyFish key missing";
  return health.problems?.some((p) => p.code === "api_key_rejected") ? "TinyFish key refused" : null;
}
