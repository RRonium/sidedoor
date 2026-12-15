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

export function fmtDeadline(e: HackEvent): string {
  if (!e.registration_deadline) return "deadline not stated";
  const time = e.registration_deadline.length > 10 ? ` ${e.registration_deadline.slice(11, 16)} IST` : "";
  return `${fmtDate(e.registration_deadline)}${time}`;
}

export function daysLabel(d?: number | null): { text: string; tone: "red" | "amber" | "green" | "muted" } {
  if (d === null || d === undefined) return { text: "no deadline", tone: "muted" };
  if (d < 0) return { text: "closed", tone: "muted" };
  if (d === 0) return { text: "closes today", tone: "red" };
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
