import { useMine } from "./mine";
import { create } from "zustand";
import { api, ApiError } from "./api";
import type {
  AgentTile,
  Check,
  HackEvent,
  Health,
  Lane,
  Ledger,
  LogLine,
  Profile,
  Ordering,
  SourceReport,
  Summary,
} from "./types";

export type View = "radar" | "calendar" | "opps" | "mine" | "insights" | "compare";
export type PanelTab = "agents" | "output" | "tinyfish" | "prove" | "order";

/** How the list is sorted. "best" is the server's default order; the rest are real columns. */
export type SortKey = "best" | "closing" | "prize" | "registered" | "door";
export interface Sort {
  key: SortKey;
  /** true reverses the column's natural direction (soonest, biggest, most, strongest first). */
  reversed: boolean;
}
export type Phase = "onboarding" | "running" | "ready" | "error";
export type ToastTone = "ok" | "err" | "info";

export interface Filters {
  mode: "any" | "online" | "hybrid" | "on-site";
  /** "forme" hides what the student cannot enter; "eligible" keeps only clear yeses. */
  eligibility: "forme" | "eligible" | "all";
  /** Case studies, quizzes and other contests whose themes do not match the student's interests. */
  offTopic: boolean;
  minDoor: number;
  sources: string[]; // empty = all
  hideAbroad: boolean;
  /** 0 = any; otherwise only events whose registration closes within this many days. */
  closingDays: 0 | 7 | 14 | 30;
  /** Only events that state a prize amount. */
  prizeOnly: boolean;
  /** Only events whose stated team size includes the student's team. */
  teamFits: boolean;
  query: string;
}

export const DEFAULT_FILTERS: Filters = { mode: "any", eligibility: "forme", offTopic: false, minDoor: 0, sources: [], hideAbroad: true, closingDays: 0, prizeOnly: false, teamFits: false, query: "" };

export const DEFAULT_PROFILE: Profile = {
  institution: "",
  year_of_study: 3,
  team_size: 3,
  interests: ["AI and machine learning"],
  skills: [],
  window_days: 60,
  mode: "any",
  region: "India",
  gender: null,
  sources: null,
  lane: "all",
};

const PROFILE_KEY = "sidedoor.profile.v1";
const THEME_KEY = "sidedoor.theme";
const LAYOUT_KEY = "sidedoor.layout.v1";

/** Widths of the sidebar and the details pane, in pixels. Dragging an edge changes them. */
export interface Layout {
  side: number;
  insp: number;
  panel: number;
}
export const DEFAULT_LAYOUT: Layout = { side: 292, insp: 404, panel: 248 };
export const LAYOUT_LIMITS: Record<keyof Layout, [number, number]> = { side: [232, 440], insp: [320, 620], panel: [132, 520] };

function loadLayout(): Layout {
  try {
    const raw = JSON.parse(localStorage.getItem(LAYOUT_KEY) ?? "{}") as Partial<Layout>;
    const out = { ...DEFAULT_LAYOUT };
    for (const k of Object.keys(out) as (keyof Layout)[]) {
      const v = Number(raw[k]);
      if (Number.isFinite(v)) out[k] = Math.min(LAYOUT_LIMITS[k][1], Math.max(LAYOUT_LIMITS[k][0], v));
    }
    return out;
  } catch {
    return DEFAULT_LAYOUT;
  }
}

function loadProfile(): Profile | null {
  try {
    const raw = localStorage.getItem(PROFILE_KEY);
    return raw ? { ...DEFAULT_PROFILE, ...JSON.parse(raw) } : null;
  } catch {
    return null;
  }
}

function saveProfile(p: Profile) {
  try {
    // Stored only in this browser, for convenience. The server never stores it.
    localStorage.setItem(PROFILE_KEY, JSON.stringify(p));
  } catch {
    /* private mode */
  }
}

const now = () => new Date().toLocaleTimeString("en-IN", { hour12: false });
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

interface State {
  health: Health | null;
  /** How the list is ordered, in the server's own words. Loaded once. */
  ordering: Ordering | null;
  apiDown: boolean;
  phase: Phase;
  error: string | null;
  profile: Profile;
  hasProfile: boolean;
  searchId: string | null;
  events: HackEvent[];
  /** Set while results are a live preview (sources still answering or links being verified). */
  provisional: { done: number; total: number; found: number; checking: number } | null;
  summary: Summary | null;
  sources: Record<string, SourceReport & { kind?: string; url?: string }>;
  sourceOrder: string[];
  tiles: Record<string, AgentTile>;
  logs: LogLine[];
  stage: string;
  ledger: Ledger | null;
  checks: Check[];
  proving: boolean;
  selectedId: string | null;
  /** True once the user picks a row; until then the inspector follows the top result. */
  picked: boolean;
  view: View;
  home: boolean; // the landing page was asked for; results stay where they are
  goHome: () => void;
  lane: Lane;
  panelTab: PanelTab;
  panelOpen: boolean;
  sidebarOpen: boolean;
  inspectorOpen: boolean;
  layout: Layout;
  paletteOpen: boolean;
  profileOpen: boolean;
  theme: "dark" | "light";
  filters: Filters;
  sort: Sort;
  toast: { id: number; text: string; tone: ToastTone } | null;

  init: () => Promise<void>;
  checkHealth: () => Promise<void>;
  setProfile: (p: Partial<Profile>) => void;
  startSearch: (opts?: { fresh?: boolean }) => Promise<void>;
  stopSearch: () => void;
  /** Sort by a column; choosing the same column again reverses it. */
  setSort: (key: SortKey) => void;
  setLane: (lane: Lane) => void;
  select: (id: string | null) => void;
  setView: (v: View) => void;
  setPanel: (tab: PanelTab | null) => void;
  toggleSidebar: () => void;
  toggleInspector: () => void;
  setLayout: (patch: Partial<Layout>) => void;
  setPalette: (open: boolean) => void;
  setProfileOpen: (open: boolean) => void;
  toggleTheme: () => void;
  setFilters: (f: Partial<Filters>) => void;
  resetFilters: () => void;
  proveIt: () => Promise<void>;
  refreshLedger: () => Promise<void>;
  exportFile: (fmt: "csv" | "json" | "ics") => void;
  copyDigest: () => Promise<void>;
  notify: (text: string, tone?: ToastTone) => void;
  log: (kind: string, text: string, tone?: LogLine["tone"]) => void;
}

// Module-level, not state: none of these should cause a render.
let runSeq = 0; // every search gets a number; messages from an older search are ignored
let abort: AbortController | undefined;
let toastTimer: ReturnType<typeof setTimeout> | undefined;
let toastSeq = 0;
let healthTimer: ReturnType<typeof setInterval> | undefined;

/** Keep the user's pick if it is still listed; otherwise follow the top result. */
function nextSelection(s: State, events: HackEvent[]): Pick<State, "selectedId" | "picked"> {
  if (s.picked && s.selectedId && events.some((e) => e.id === s.selectedId)) return { selectedId: s.selectedId, picked: true };
  const top = visibleEvents(events, s.filters, s.lane)[0] ?? events[0];
  return { selectedId: top?.id ?? null, picked: false };
}

export const useStore = create<State>((set, get) => ({
  health: null,
  ordering: null,
  apiDown: false,
  phase: "onboarding",
  error: null,
  profile: loadProfile() ?? DEFAULT_PROFILE,
  hasProfile: loadProfile() !== null,
  searchId: null,
  events: [],
  provisional: null,
  summary: null,
  sources: {},
  sourceOrder: [],
  tiles: {},
  logs: [],
  stage: "",
  ledger: null,
  checks: [],
  proving: false,
  selectedId: null,
  picked: false,
  view: "radar",
  home: false,
  goHome: () => set({ home: true, panelOpen: false, sidebarOpen: false }),
  lane: "all",
  panelTab: "agents",
  panelOpen: false,
  sidebarOpen: false, // the index drawer: opens over the page (⌘B)
  // On a narrower window the details pane slides over the list, so it starts closed there.
  inspectorOpen: typeof window === "undefined" || window.innerWidth >= 1320, // only where it fits beside the list
  layout: loadLayout(),
  paletteOpen: false,
  profileOpen: false,
  theme: ((): "dark" | "light" => {
    try {
      return localStorage.getItem(THEME_KEY) === "light" ? "light" : "dark";
    } catch {
      return "dark";
    }
  })(),
  filters: DEFAULT_FILTERS,
  sort: { key: "best", reversed: false },
  toast: null,

  log: (kind, text, tone = "info") =>
    set((s) => ({ logs: [...s.logs.slice(-499), { t: now(), kind, text, tone }] })),

  notify: (text, tone = "info") => {
    const id = ++toastSeq;
    clearTimeout(toastTimer);
    set({ toast: { id, text, tone } });
    toastTimer = setTimeout(() => get().toast?.id === id && set({ toast: null }), tone === "err" ? 6000 : 3200);
  },

  checkHealth: async () => {
    try {
      const health = await api.health();
      set({ health, apiDown: false });
    } catch {
      set({ apiDown: true });
    }
  },

  init: async () => {
    document.documentElement.dataset.theme = get().theme;
    await get().checkHealth();
    api.ordering().then((ordering) => set({ ordering })).catch(() => undefined); // explanatory only; never blocks
    clearInterval(healthTimer);
    healthTimer = setInterval(() => get().phase !== "running" && get().checkHealth(), 20000);
  },

  setProfile: (p) => {
    const profile = { ...get().profile, ...p };
    saveProfile(profile);
    set({ profile, hasProfile: true });
  },

  startSearch: async (opts) => {
    const run = ++runSeq;
    const live = () => run === runSeq; // false once a newer search (or a stop) has taken over
    const replacing = get().phase === "running";
    abort?.abort();
    const mine = new AbortController();
    abort = mine;
    const { profile, log } = get();
    set({
      phase: "running",
      error: null,
      searchId: null,
      events: [],
      summary: null,
      provisional: null,
      sources: {},
      sourceOrder: [],
      tiles: {},
      logs: [],
      checks: [],
      ledger: null,
      stage: "",
      selectedId: null,
      picked: false,
      profileOpen: false,
      paletteOpen: false,
      view: "radar",
      home: false,
      panelOpen: false, // stay on the list: results stream into it; Live activity is one click away
      panelTab: "agents",
      lane: profile.lane,
      filters: { ...DEFAULT_FILTERS, mode: profile.mode },
    });
    log("search", `Searching for ${profile.institution}, year ${profile.year_of_study}, team of ${profile.team_size}: ${profile.interests.join(", ")}`);

    const onMessage = (m: Record<string, any>) => {
      if (!live()) return;
      const s = get();
      switch (m.type) {
        case "search_started": {
          const sources: State["sources"] = {};
          for (const src of m.sources) sources[src.source] = { source: src.source, state: "queued", method: "", events: 0, kind: src.kind, url: src.url };
          set({ searchId: m.search_id, sources, sourceOrder: m.sources.map((x: any) => x.source) });
          break;
        }
        case "source_started":
          set({ sources: { ...s.sources, [m.source]: { ...s.sources[m.source], state: "running" } } });
          log(m.source, "started", "info");
          break;
        case "source_done":
          set({ sources: { ...s.sources, [m.source]: { ...s.sources[m.source], ...m } } });
          log(m.source, `${m.state} · ${m.events} events · ${m.method}${m.reason ? ` · ${m.reason}` : ""}${m.duration_s ? ` · ${m.duration_s}s` : ""}`,
            m.state === "ok" ? "ok" : m.state === "partial" ? "warn" : "err");
          break;
        case "ladder_step":
          log(m.source, `ladder → ${m.tier}${m.from_playbook ? " (playbook)" : ""}`, "info");
          break;
        case "agent_started": {
          const key = `${m.source}:${m.label}`;
          set({ tiles: { ...s.tiles, [key]: { key, source: m.source, label: m.label, url: m.url, progress: [], status: "running", stealth: m.stealth } } });
          log(m.source, `TinyAgent started${m.stealth ? " (stealth)" : ""} on ${m.url}`, "agent");
          break;
        }
        case "agent_streaming_url": {
          const key = `${m.source}:${m.label}`;
          const t = s.tiles[key];
          if (t) set({ tiles: { ...s.tiles, [key]: { ...t, streaming_url: m.streaming_url } } });
          break;
        }
        case "agent_progress": {
          const key = `${m.source}:${m.label}`;
          const t = s.tiles[key];
          if (t) set({ tiles: { ...s.tiles, [key]: { ...t, progress: [...t.progress.slice(-30), m.purpose] } } });
          log(m.source, m.purpose, "agent");
          break;
        }
        case "agent_done": {
          const key = `${m.source}:${m.label}`;
          const t = s.tiles[key];
          if (t) set({ tiles: { ...s.tiles, [key]: { ...t, status: m.ok ? "done" : "failed", steps: m.steps, duration_s: m.duration_s } } });
          log(m.source, `TinyAgent ${m.ok ? "finished" : "failed"} · ${m.steps} steps · ${m.duration_s}s${m.error ? ` · ${m.error}` : ""}`, m.ok ? "ok" : "err");
          break;
        }
        case "partial_results":
          set({
            events: m.events,
            provisional: { done: m.sources_done, total: m.sources_total, found: m.total ?? m.events.length, checking: m.checking ?? 0 },
            ...nextSelection(s, m.events),
          });
          log("preview", `${m.total} hackathons so far from ${m.sources_done} of ${m.sources_total} sources · ${m.verified_open ?? 0} checked open, ${m.checking ?? 0} still being checked`, "info");
          break;
        case "stage":
          set({ stage: m.message });
          log(m.stage, m.message, "info");
          break;
        case "results": {
          set({
            events: m.events,
            provisional: null,
            summary: m.summary,
            ledger: m.ledger,
            phase: "ready",
            error: null,
            stage: "",
            ...nextSelection(s, m.events),
          });
          {
            const p = get().profile; // what is new is judged against the last search with the same profile
            const key = [p.institution.trim().toLowerCase(), p.year_of_study, p.team_size, [...p.interests].sort().join("+"), p.window_days].join("|");
            useMine.getState().markSeen(key, (m.events as HackEvent[]).map((e) => e.id));
          }
          log("results", `${m.summary.events} events · ${m.summary.open} verified open · ${m.summary.hiring_lane} in the Get hired lane`, "ok");
          break;
        }
        case "error":
          set({ error: m.message, phase: get().events.length ? "ready" : "error", provisional: null, stage: "" });
          log("error", m.message, "err");
          break;
      }
    };

    try {
      // If we just replaced our own running search, the server needs a moment to notice the old
      // stream closed and free its lock, so a "busy" answer is retried briefly.
      for (let attempt = 0; ; attempt++) {
        try {
          await api.search({ ...profile, lane: "all" }, onMessage, mine.signal, opts?.fresh); // lanes are filtered here, instantly
          break;
        } catch (e) {
          const busy = e instanceof ApiError && e.status === 429;
          if (!busy || !live() || attempt >= (replacing ? 12 : 4)) throw e;
          if (attempt === 1) set({ stage: "Waiting for the previous search to stop" });
          await sleep(500);
        }
      }
      if (!live()) return;
      if (get().phase === "running") {
        // The stream ended without a result.
        const have = get().events.length > 0;
        set({ phase: have ? "ready" : "error", provisional: null, stage: "", error: get().error ?? (have ? null : "The search ended before any results arrived. Try again.") });
      }
      await get().refreshLedger();
    } catch (e) {
      if (!live()) return; // a newer search owns the screen now
      if ((e as Error).name === "AbortError") return;
      const offline = e instanceof TypeError;
      const msg = offline ? "The SideDoor API is not reachable. Check that it is running, then try again." : (e as Error).message;
      const have = get().events.length > 0;
      set({ phase: have ? "ready" : "error", error: msg, provisional: null, stage: "", apiDown: offline || get().apiDown });
      get().log("error", msg, "err");
    }
  },

  stopSearch: () => {
    if (get().phase !== "running") return;
    runSeq++; // anything still arriving from the stopped search is ignored
    abort?.abort();
    const have = get().events.length > 0;
    set({ phase: have ? "ready" : "onboarding", provisional: null, stage: "", error: null });
    get().log("search", "Stopped", "warn");
    get().notify(have ? "Search stopped. Showing what had arrived; these links are not verified." : "Search stopped.");
  },

  setSort: (key) => set((s) => ({ sort: { key, reversed: s.sort.key === key && key !== "best" ? !s.sort.reversed : false } })),

  setLane: (lane) => {
    // Lanes filter on the client (instant, works during the live preview).
    get().setProfile({ lane });
    set((s) => {
      const next = { ...s, lane };
      return { lane, ...nextSelection(next as State, s.events) };
    });
  },
  // Picking a row always shows it: the details pane re-opens if it was hidden.
  select: (id) => set((s) => ({ selectedId: id, picked: id !== null, inspectorOpen: id !== null ? true : s.inspectorOpen })),
  setView: (view) => set({ view, home: false }),
  setPanel: (tab) => {
    if (!tab) return set({ panelOpen: false });
    set({ panelTab: tab, panelOpen: true });
  },
  toggleSidebar: () => set((s) => ({ sidebarOpen: !s.sidebarOpen })),
  toggleInspector: () => set((s) => ({ inspectorOpen: !s.inspectorOpen })),
  setLayout: (patch) => {
    const layout = { ...get().layout };
    for (const k of Object.keys(patch) as (keyof Layout)[]) {
      const v = patch[k];
      if (typeof v === "number" && Number.isFinite(v)) layout[k] = Math.round(Math.min(LAYOUT_LIMITS[k][1], Math.max(LAYOUT_LIMITS[k][0], v)));
    }
    set({ layout });
    try {
      localStorage.setItem(LAYOUT_KEY, JSON.stringify(layout));
    } catch {
      /* private mode */
    }
  },
  setPalette: (paletteOpen) => set({ paletteOpen }),
  setProfileOpen: (profileOpen) => set({ profileOpen }),
  toggleTheme: () => {
    const theme = get().theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = theme;
    try {
      localStorage.setItem(THEME_KEY, theme);
    } catch {
      /* ignore */
    }
    set({ theme });
  },
  setFilters: (f) => set((s) => ({ filters: { ...s.filters, ...f } })),
  resetFilters: () => set({ filters: DEFAULT_FILTERS }),

  proveIt: async () => {
    const { searchId, proving, phase } = get();
    if (!searchId || proving || phase === "running") return;
    set({ proving: true, checks: [], panelOpen: true, panelTab: "prove" });
    get().log("prove-it", "Running the Hackathon Radar acceptance checks live", "info");
    try {
      await api.proveIt(searchId, (m) => {
        if (m.type === "check" && get().searchId === searchId) {
          set((s) => ({ checks: [...s.checks.filter((c) => c.key !== m.key), m] }));
          get().log("prove-it", `${m.ok ? "PASS" : "FAIL"} ${m.title} · ${m.detail}`, m.ok ? "ok" : "err");
        }
      });
    } catch (e) {
      const expired = e instanceof ApiError && e.status === 404;
      get().notify(expired ? "This search has expired on the server. Run it again, then press Prove it." : `Prove it failed: ${(e as Error).message}`, "err");
      get().log("prove-it", (e as Error).message, "err");
    } finally {
      set({ proving: false });
      get().refreshLedger();
    }
  },

  refreshLedger: async () => {
    const id = get().searchId;
    try {
      const l = await api.ledger(id ?? undefined);
      if (get().searchId === id) set({ ledger: l.search ?? l.lifetime });
    } catch {
      /* ignore */
    }
  },

  exportFile: (fmt) => {
    const { searchId, lane, provisional } = get();
    if (!searchId || provisional) return get().notify("Exports are ready when the search finishes.");
    // A plain download link: no blank tab, the browser saves the file.
    const a = document.createElement("a");
    a.href = api.exportUrl(searchId, fmt, lane);
    a.download = "";
    document.body.appendChild(a);
    a.click();
    a.remove();
    get().notify(fmt === "ics" ? "Calendar file downloaded. Open it to add every deadline." : `${fmt.toUpperCase()} downloaded.`, "ok");
  },

  copyDigest: async () => {
    const { searchId, lane, provisional } = get();
    if (!searchId || provisional) return get().notify("The digest is ready when the search finishes.");
    const text = api.digest(searchId, lane);
    try {
      // Start the write inside the click and hand it a promise: Safari rejects a write that
      // begins after an awaited request.
      if (typeof ClipboardItem !== "undefined" && navigator.clipboard?.write) {
        await navigator.clipboard.write([new ClipboardItem({ "text/plain": text.then((t) => new Blob([t], { type: "text/plain" })) })]);
      } else {
        await navigator.clipboard.writeText(await text);
      }
      get().notify("Digest copied. Paste it into your class group.", "ok");
    } catch {
      text.catch(() => undefined);
      get().notify("Copying was blocked by the browser. Use Export for a file instead.", "err");
    }
  },
}));

/** True when the event's stated team size ("2-4") includes a team of `size`; unknown sizes pass. */
export function teamFits(e: HackEvent, size: number): boolean {
  const m = /(\d+)\s*(?:-|–|to)\s*(\d+)/.exec(e.team_size ?? "");
  return !m || (size >= Number(m[1]) && size <= Number(m[2]));
}

const SORT_VALUE: Record<Exclude<SortKey, "best">, (e: HackEvent) => number | null> = {
  closing: (e) => (e.days_left !== null && e.days_left !== undefined && e.days_left >= 0 ? e.days_left : null),
  prize: (e) => (e.prize_pool_inr ? -e.prize_pool_inr : null),
  registered: (e) => (e.register_count ? -e.register_count : null),
  door: (e) => -e.door.level,
};

/** The list for a tab: filtered, then in the server's default order or sorted by a real column.
 *  Events with no value for the chosen column (no deadline, no prize stated) always come last. */
export function visibleEvents(events: HackEvent[], f: Filters, lane: Lane = "all", sort?: Sort, teamSize?: number): HackEvent[] {
  const q = f.query.trim().toLowerCase();
  const out = events.filter((e) => {
    if (lane === "hired" && e.door.level < 1) return false;
    if (f.mode !== "any" && e.mode !== f.mode) return false;
    if (f.eligibility === "eligible" && e.eligibility_label !== "eligible") return false;
    if (f.eligibility === "forme" && e.eligibility_label === "not eligible") return false;
    if (!f.offTopic && e.fit.topic === "off") return false;
    if (e.door.level < f.minDoor) return false;
    if (f.sources.length && !e.sources.some((s) => f.sources.includes(s))) return false;
    if (f.hideAbroad && e.mode === "on-site" && e.region && !/india/i.test(e.region)) return false;
    if (f.closingDays && !(e.days_left !== null && e.days_left !== undefined && e.days_left >= 0 && e.days_left <= f.closingDays)) return false;
    if (f.prizeOnly && !e.prize_pool_inr) return false;
    if (f.teamFits && teamSize && !teamFits(e, teamSize)) return false;
    if (q && !`${e.event_name} ${e.organiser ?? ""} ${e.themes.join(" ")}`.toLowerCase().includes(q)) return false;
    return true;
  });
  const place = (e: HackEvent) => (lane === "hired" ? (e.fit.order_hired ?? e.fit.order_all + 100000) : e.fit.order_all);
  if (!sort || sort.key === "best") return out.sort((a, b) => place(a) - place(b));
  const value = SORT_VALUE[sort.key];
  const dir = sort.reversed ? -1 : 1;
  return out.sort((a, b) => {
    const x = value(a);
    const y = value(b);
    if (x === null || y === null) return x === y ? place(a) - place(b) : x === null ? 1 : -1;
    return (x - y) * dir || place(a) - place(b);
  });
}

export function activeFilterCount(f: Filters): number {
  return (
    (f.mode !== "any" ? 1 : 0) + (f.eligibility !== "forme" ? 1 : 0) + (f.offTopic ? 1 : 0) + (f.minDoor > 0 ? 1 : 0) + (f.sources.length ? 1 : 0) +
    (f.query.trim() ? 1 : 0) + (f.hideAbroad ? 0 : 1) + (f.closingDays ? 1 : 0) + (f.prizeOnly ? 1 : 0) + (f.teamFits ? 1 : 0)
  );
}

/** One plain line for what a running search is doing right now. */
export function progressText(s: Pick<State, "sources" | "stage" | "provisional">): string {
  if (s.stage) return s.stage;
  const all = Object.values(s.sources);
  if (!all.length) return "Starting the search";
  const done = all.filter((x) => !["queued", "running"].includes(x.state)).length;
  const reading = all.filter((x) => x.state === "running").map((x) => x.source);
  if (done < all.length) return `Reading ${all.length} sources live · ${done} done${reading.length && reading.length <= 2 ? ` · waiting on ${reading.join(" and ")}` : ""}`;
  return "Checking links and sorting";
}
