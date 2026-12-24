import type { Check, Health, Ledger, Ordering, PrepBrief, Profile, ProgrammesAnswer } from "./types";

export const BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? "";

export class ApiError extends Error {
  constructor(public status: number, message: string, public code?: string, public details?: Record<string, unknown>) {
    super(message);
  }
}

export async function json<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(BASE + path, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  if (!res.ok) {
    let msg = res.statusText || `Request failed (${res.status})`;
    let code: string | undefined;
    let details: Record<string, unknown> | undefined;
    try {
      const body = await res.json();
      code = body.error?.code;
      details = body.error;
      msg = body.error?.message ?? (typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail ?? body));
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, msg, code, details);
  }
  return res.json() as Promise<T>;
}

/**
 * POST + Server-Sent Events. EventSource cannot POST, so we read the stream ourselves.
 * Calls onMessage for every `data:` payload; resolves when the stream ends or `done` arrives.
 */
export async function streamPost(
  path: string,
  body: unknown,
  onMessage: (msg: Record<string, any>) => void,
  signal?: AbortSignal,
): Promise<void> {
  const res = await fetch(BASE + path, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
    body: body === undefined ? undefined : JSON.stringify(body),
    signal,
  });
  if (!res.ok || !res.body) {
    let msg = res.statusText || `Request failed (${res.status})`;
    let code: string | undefined;
    try {
      const b = await res.json();
      code = b.error?.code;
      msg = b.error?.message ?? (typeof b.detail === "string" ? b.detail : JSON.stringify(b.detail ?? b));
    } catch {
      /* ignore */
    }
    throw new ApiError(res.status, msg, code);
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let idx: number;
    while ((idx = buffer.indexOf("\n\n")) >= 0) {
      const chunk = buffer.slice(0, idx);
      buffer = buffer.slice(idx + 2);
      const data = chunk
        .split("\n")
        .filter((l) => l.startsWith("data:"))
        .map((l) => l.slice(5).trimStart())
        .join("\n");
      if (!data) continue;
      try {
        const msg = JSON.parse(data);
        onMessage(msg);
        if (msg.type === "done" || msg.type === "check_done") return;
      } catch {
        /* skip malformed chunk */
      }
    }
  }
}

export const api = {
  health: () => json<Health>("/api/health"),
  ledger: (searchId?: string) =>
    json<{ search: Ledger | null; lifetime: Ledger; rates: Record<string, number> }>(
      `/api/ledger${searchId ? `?search_id=${searchId}` : ""}`,
    ),
  ordering: () => json<Ordering>("/api/ordering"),
  playbooks: () => json<{ playbooks: { domain: string; tier: string; successes: number; failures: number }[] }>("/api/playbooks"),
  programmes: () => json<ProgrammesAnswer>("/api/programmes"),
  prep: (searchId: string, eventId: string) => json<PrepBrief>(`/api/prep/${searchId}/${eventId}`, { method: "POST" }),
  receipt: (searchId: string, eventId: string) =>
    json<{ url: string; page: string }>(`/api/receipts/${searchId}/${eventId}`, { method: "POST" }),
  watch: () => json<{ monitor: unknown }>("/api/watch", { method: "POST" }),
  opportunitiesCsv: async (searchId: string) => {
    const res = await fetch(`${BASE}/api/opportunities/export.csv?search_id=${encodeURIComponent(searchId)}`);
    if (res.status === 404) throw new ApiError(404, "This list has expired on the server. Search again, then export it.");
    if (!res.ok) throw new ApiError(res.status, "The spreadsheet could not be made. Try again.");
    return res.blob();
  },
  exportUrl: (searchId: string, fmt: "csv" | "json" | "ics" | "txt", lane = "all") =>
    `${BASE}/api/export/${searchId}.${fmt}?lane=${lane}`,
  digest: async (searchId: string, lane = "all") => {
    const res = await fetch(`${BASE}/api/export/${searchId}.txt?lane=${lane}`);
    if (!res.ok) throw new ApiError(res.status, "The digest could not be loaded.");
    return res.text();
  },
  /** `fresh` makes the server forget its 15-minute session cache first and re-read every source. */
  search: (profile: Profile, onMessage: (m: Record<string, any>) => void, signal?: AbortSignal, fresh = false) =>
    streamPost(`/api/search${fresh ? "?fresh=true" : ""}`, profile, onMessage, signal),
  proveIt: (searchId: string, onMessage: (m: Check & { type: string }) => void) =>
    streamPost(`/api/prove-it/${searchId}`, undefined, onMessage as (m: Record<string, any>) => void),
};
