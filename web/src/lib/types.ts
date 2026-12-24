// Mirrors backend/sidedoor/models.py. Field names follow the bounty's output schema.

export type EligibilityLabel = "eligible" | "likely eligible" | "not eligible" | "unclear";
export type Status = "open" | "closed" | "cancelled" | "unverified";
export type Mode = "online" | "hybrid" | "on-site" | "not stated";
export type Lane = "all" | "hired";
export type Method = "search" | "fetch" | "agent" | "browser" | "derived";

export interface Receipt {
  field: string;
  url: string;
  method: Method;
  snippet: string;
  at: string;
}

export interface Role {
  title: string;
  url?: string;
  location?: string;
  skills?: string[];
  match?: string[];
}

export interface Sponsor {
  name: string;
  careers_url?: string | null;
  ats?: string | null;
  open_intern_roles?: number | null;
  matched_roles: Role[];
  checked_at?: string | null;
  note?: string | null;
}

export interface Door {
  level: number;
  label: string;
  quote?: string | null;
  source_url?: string | null;
  sponsors: Sponsor[];
}

/** Where an event sits for this student, and why. Facts only: there is no score. */
export interface Fit {
  topic: "match" | "open" | "off";
  matched: string[];
  reasons: string[];
  /** Place in the default order of each tab, 1 first; null when the event is not in Get hired. */
  order_all: number;
  order_hired: number | null;
}

/** How the list is ordered, in words, as the server applies it (GET /api/ordering). */
export interface OrderStep {
  rule: string;
  detail: string;
}
export interface Ordering {
  summary: string;
  all: { title: string; steps: OrderStep[] };
  hired: { title: string; steps: OrderStep[] };
  sorting: string;
  door: { summary: string; levels: { level: number; label: string; earned_by: string }[] };
  eligibility: { summary: string; labels: { label: string; when: string }[] };
  limits: string[];
}

export interface HackEvent {
  id: string;
  event_name: string;
  organiser?: string | null;
  type: string;
  start_date?: string | null;
  end_date?: string | null;
  registration_deadline?: string | null;
  /** What the source calls that date: "Registration closes", "Submissions close", "Ends"... */
  deadline_label?: string | null;
  /** The source gave a day and no time: the clock part is filler, never show it. */
  deadline_day_only?: boolean;
  /** The time was worked out from a countdown: show it with "about". */
  deadline_approximate?: boolean;
  mode: Mode;
  venue?: string | null;
  region?: string | null;
  eligibility_text?: string | null;
  eligibility_label: EligibilityLabel;
  eligibility_reason: string;
  team_size?: string | null;
  fee?: string | null;
  prize_pool?: string | null;
  prize_lines: string[];
  career_lines: string[];
  themes: string[];
  event_url: string;
  registration_url?: string | null;
  sources: string[];
  source_urls: string[];
  retrieved_at: string;
  status: Status;
  /** Null when no deadline is known. */
  days_left?: number | null;
  register_count?: number | null;
  /** The prize pool in rupees when a figure is stated (other currencies are converted). */
  prize_pool_inr?: number | null;
  is_hiring_challenge: boolean;
  is_paid?: boolean | null;
  door: Door;
  bait_flags: string[];
  fit: Fit;
  receipts: Receipt[];
}

export interface Profile {
  institution: string;
  year_of_study: number;
  team_size: number;
  interests: string[];
  skills: string[];
  window_days: number;
  mode: "any" | "online" | "hybrid" | "on-site";
  region: string;
  gender?: string | null;
  sources?: string[] | null;
  lane: Lane;
}

export type SourceState = "queued" | "running" | "ok" | "partial" | "blocked" | "failed" | "skipped";

export interface SourceReport {
  source: string;
  state: SourceState;
  method: string;
  events: number;
  reason?: string | null;
  url?: string | null;
  duration_s?: number | null;
}

export interface LedgerProduct {
  calls: number;
  units: number;
  cost_usd: number;
  failed: number;
}

export interface Ledger {
  products: Record<string, LedgerProduct>;
  total_cost_usd: number;
  calls: number;
  free_share: number | null;
  cache_hits: number;
}

export interface Summary {
  search_id: string;
  started_at: string;
  finished_at?: string | null;
  events: number;
  open: number;
  hiring_lane: number;
  sources_with_events: string[];
  merged_duplicates: number;
  filtered_out: Record<string, number>;
  sponsors_checked: number;
  open_by_page?: number;
  open_by_feed?: number;
}

export interface AgentTile {
  key: string;
  source: string;
  label: string;
  url?: string;
  streaming_url?: string;
  progress: string[];
  status: "running" | "done" | "failed";
  steps?: number;
  duration_s?: number;
  stealth?: boolean;
}

export interface LogLine {
  t: string;
  kind: string;
  text: string;
  tone?: "ok" | "warn" | "err" | "info" | "agent";
}

export interface Check {
  key: string;
  title: string;
  ok: boolean;
  detail: string;
  rows?: { event: string; url: string; live: boolean; name_match: number }[];
}

export interface Health {
  ok: boolean;
  version: string;
  tinyfish_configured: boolean;
  agent_concurrency: number;
  sources: string[];
  usd_inr_rate: number;
  busy?: boolean;
  receipts_available?: boolean;
  budget?: { daily_budget_usd: number; spent_today_usd: number; agent_allowed: boolean; reason?: string | null };
  problems?: { level: string; code: string; message: string }[];
}

/** One line of a prep brief, in the page's own words. `sub` marks a sub-heading on the page. */
export interface PrepItem {
  text: string;
  sub: boolean;
}
export interface PrepSection {
  key: "problem" | "judging" | "rounds" | "submission" | "team" | "rules";
  title: string;
  heading: string;
  items: PrepItem[];
  truncated: boolean;
}
export interface PastEdition {
  title: string;
  url: string;
  relation: "same series" | "same organiser";
  dates: string | null;
  organiser: string | null;
  registrations: number | null;
  prize: string | null;
  winners_announced: boolean;
  gallery_url: string | null;
  /** Projects Devpost marks as winners, for the one edition whose gallery was read. */
  winners?: { title: string; tagline: string | null; url: string }[];
  winners_more?: boolean;
  winners_error?: string;
}
export interface PrepBrief {
  event_id: string;
  event_name: string;
  page: { url: string; read: "search" | "now" | "failed"; at: string; error: string | null };
  sections: PrepSection[];
  not_stated: string[];
  past: { source: string; searched: string[]; editions: PastEdition[]; error: string | null };
}

export interface Milestone {
  when: string;
  what: string;
  date: string;
}
export interface Programme {
  id: string;
  name: string;
  url: string;
  error: string | null;
  about: string | null;
  timeline: Milestone[];
  next: Milestone | null;
}
export interface ProgrammesAnswer {
  programmes: Programme[];
  read_at: string;
  cached: boolean;
}
