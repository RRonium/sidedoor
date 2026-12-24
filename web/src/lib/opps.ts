import { create } from "zustand";
import { ApiError, streamPost } from "./api";
import { useStore } from "./store";

export interface Opportunity {
  id: string;
  title: string;
  company?: string | null;
  kind: "internship" | "job";
  location?: string | null;
  work_mode: "remote" | "on-site" | "hybrid" | "not stated";
  stipend?: string | null;
  stipend_inr_month?: number | null;
  paid?: boolean | null;
  duration?: string | null;
  deadline?: string | null;
  days_left?: number | null;
  posted?: string | null;
  audience?: string | null;
  applicants?: number | null;
  tags: string[];
  matched: string[];
  perks: string[];
  snippet: string;
  url: string;
  source: string;
  /** One of the student's tags is in the role's title. */
  in_title?: boolean;
  reasons: string[];
  retrieved_at: string;
}

export interface OppSource {
  source: string;
  label: string;
  state: "running" | "ok" | "partial" | "blocked" | "failed";
  count: number;
  kept: number;
  method: string;
  reason?: string | null;
  duration_s?: number | null;
}

export type OppSort = "match" | "stipend" | "closing";

interface OppState {
  phase: "idle" | "running" | "ready" | "error";
  tags: string[] | null; // null until first opened: then seeded from the profile
  items: Opportunity[];
  sources: OppSource[];
  summary: { search_id: string; found: number; shown: number; paid: number; remote: number; job_offer: number; duration_s: number; retrieved_at: string } | null;
  cost: { total_cost_usd: number; calls: number } | null;
  error: string | null;
  searchedTags: string[];
  mode: "any" | "remote" | "on-site";
  paidOnly: boolean;
  offerOnly: boolean;
  source: string | null;
  sort: OppSort;
  setTags: (tags: string[]) => void;
  seedTags: () => string[];
  set: (p: Partial<Pick<OppState, "mode" | "paidOnly" | "offerOnly" | "source" | "sort">>) => void;
  run: () => Promise<void>;
  stop: () => void;
}

let seq = 0;
let abort: AbortController | undefined;
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** Skills first (they are the most specific), then interests. */
export function profileTags(): string[] {
  const p = useStore.getState().profile;
  const out: string[] = [];
  for (const t of [...p.skills, ...p.interests]) if (t.trim() && !out.some((x) => x.toLowerCase() === t.toLowerCase())) out.push(t.trim());
  return out.slice(0, 8);
}

export const useOpps = create<OppState>((set, get) => ({
  phase: "idle",
  tags: null,
  items: [],
  sources: [],
  summary: null,
  cost: null,
  error: null,
  searchedTags: [],
  mode: "any",
  paidOnly: false,
  offerOnly: false,
  source: null,
  sort: "match",

  setTags: (tags) => set({ tags }),
  seedTags: () => {
    const cur = get().tags;
    if (cur) return cur;
    const tags = profileTags();
    set({ tags });
    return tags;
  },
  set: (p) => set(p),

  stop: () => {
    if (get().phase !== "running") return;
    seq++;
    abort?.abort();
    set({ phase: get().items.length ? "ready" : "idle" });
  },

  run: async () => {
    const tags = get().seedTags();
    if (!tags.length) {
      set({ phase: "error", error: "Add at least one skill or interest to search for." });
      return;
    }
    const mine = ++seq;
    const live = () => mine === seq;
    const replacing = get().phase === "running";
    abort?.abort();
    const ctl = new AbortController();
    abort = ctl;
    set({ phase: "running", error: null, items: [], sources: [], summary: null, cost: null, searchedTags: tags, source: null });
    const profile = useStore.getState().profile;
    const body = { tags, kinds: profile.year_of_study >= 4 ? ["internship", "job"] : ["internship"], year_of_study: profile.year_of_study };
    const onMessage = (m: Record<string, any>) => {
      if (!live()) return;
      if (m.type === "opp_started") set({ sources: m.sources.map((s: any) => ({ ...s, state: "running", count: 0, kept: 0, method: "" })) });
      else if (m.type === "opp_source") set({ sources: get().sources.map((s) => (s.source === m.source ? { ...s, ...m } : s)) });
      else if (m.type === "opp_partial") set({ items: m.items });
      else if (m.type === "opp_results") set({ items: m.items, summary: m.summary, cost: m.ledger, phase: "ready" });
      else if (m.type === "error") set({ error: m.message, phase: get().items.length ? "ready" : "error" });
    };
    try {
      for (let attempt = 0; ; attempt++) {
        try {
          await streamPost("/api/opportunities", body, onMessage, ctl.signal);
          break;
        } catch (e) {
          const busy = e instanceof ApiError && e.status === 429;
          if (!busy || !live() || attempt >= (replacing ? 10 : 4)) throw e;
          await sleep(500);
        }
      }
      if (live() && get().phase === "running") set({ phase: get().items.length ? "ready" : "error", error: get().items.length ? null : "The search ended before any results arrived. Try again." });
    } catch (e) {
      if (!live() || (e as Error).name === "AbortError") return;
      const msg = e instanceof TypeError ? "The SideDoor API is not reachable. Check that it is running, then try again." : (e as Error).message;
      set({ phase: get().items.length ? "ready" : "error", error: msg });
    }
  },
}));

export function visibleOpps(s: Pick<OppState, "items" | "mode" | "paidOnly" | "offerOnly" | "source" | "sort">): Opportunity[] {
  const out = s.items.filter((o) => {
    if (s.mode === "remote" && o.work_mode !== "remote") return false;
    if (s.mode === "on-site" && o.work_mode === "remote") return false;
    if (s.paidOnly && !o.paid) return false;
    if (s.offerOnly && !o.perks.some((p) => /job offer/i.test(p))) return false;
    if (s.source && o.source !== s.source) return false;
    return true;
  });
  if (s.sort === "stipend") return [...out].sort((a, b) => (b.stipend_inr_month ?? -1) - (a.stipend_inr_month ?? -1) || b.matched.length - a.matched.length);
  if (s.sort === "closing") return [...out].sort((a, b) => (a.days_left ?? 9999) - (b.days_left ?? 9999) || b.matched.length - a.matched.length);
  return out;
}
