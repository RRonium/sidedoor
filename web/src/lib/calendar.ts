import { create } from "zustand";
import { ApiError, BASE, json } from "./api";

/** Google Calendar reminders: all the logic, no markup. Any interface can be put on top of it.
 *
 *  The connection lives on the server, in memory, for about an hour; this browser holds only an
 *  HttpOnly cookie it cannot read. What is kept here is whether you have connected before, and the
 *  address of the "SideDoor" calendar, so that the next reminder goes to the same one.
 *
 *  Connecting never adds anything. `add` runs only from the student's click on one item. */

export interface ReminderItem {
  kind: "hackathon" | "internship";
  id: string;
  /** Needed for a hackathon: the search that found it. */
  searchId?: string;
}
export type DateKey = "deadline" | "start" | "own";
/** A date SideDoor read from a source. */
export interface DateChoice {
  key: DateKey;
  label: string;
  date: string;
  when: string;
  source_url: string | null;
  read_at: string | null;
}
export interface ReminderOptions {
  dates: DateChoice[];
  note: string;
  /** Why no reminder is offered, e.g. the event is cancelled. */
  blocked: string | null;
}
export interface Added {
  created: boolean;
  title: string;
  when: string;
  date: string;
  own_date: boolean;
  /** When Google will notify; null when it is too late for a notification. */
  notify_at: string | null;
  link: string | null;
  calendar_id: string;
}
export const LEADS = [1, 3, 7] as const;
export type LeadDays = (typeof LEADS)[number];

interface CalendarState {
  /** False until the server says it has Google settings; show nothing until then. */
  available: boolean;
  connected: boolean;
  connecting: boolean;
  /** Connected at some point in this browser and not disconnected since. */
  linked: boolean;
  /** Set when the last connect or disconnect did not go as asked. */
  message: string | null;
  added: Record<string, Added>;
  load: () => Promise<void>;
  /** Opens Google in a pop-up. Call it directly from a click, or the browser blocks the pop-up. */
  connect: () => void;
  cancelConnect: () => void;
  disconnect: () => Promise<void>;
  options: (item: ReminderItem) => Promise<ReminderOptions>;
  add: (item: ReminderItem, choice: { date: DateKey; ownDate?: string; leadDays: LeadDays }) => Promise<Added>;
}

const KEY = "sidedoor.calendar.v1";
const HEADERS = { "X-Requested-With": "sidedoor" };
const FAILED: Record<string, string> = {
  declined: "Google Calendar was not connected.",
  no_permission: "The calendar permission was not allowed, so nothing was connected.",
  expired: "The sign-in took too long. Try again.",
  failed: "Google did not complete the connection. Try again.",
};

export const itemKey = (i: ReminderItem) => `${i.kind}:${i.id}`;
const errorText = (e: unknown) => (e instanceof ApiError ? e.message : "The server did not answer. Try again.");

function read(): { linked: boolean; calendarId: string | null } {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) ?? "{}") ?? {};
    return { linked: raw.linked === true, calendarId: typeof raw.calendarId === "string" ? raw.calendarId : null };
  } catch {
    return { linked: false, calendarId: null };
  }
}
function keep(change: Partial<ReturnType<typeof read>>) {
  try {
    localStorage.setItem(KEY, JSON.stringify({ ...read(), ...change }));
  } catch {
    /* private mode: works for this visit */
  }
}

let origin: string | null = null;
let loading: Promise<void> | null = null;
let popup: Window | null = null;
let expiry: number | undefined;

export const useCalendar = create<CalendarState>((set, get) => {
  const refresh = async () => {
    const s = await json<{ available: boolean; connected: boolean; expires_in_s: number | null; origin: string | null }>("/api/calendar/status");
    origin = s.origin;
    window.clearTimeout(expiry);
    if (s.connected && s.expires_in_s) expiry = window.setTimeout(() => set({ connected: false }), s.expires_in_s * 1000);
    set({ available: s.available, connected: s.connected });
    return s.connected;
  };

  const settle = async (result: string) => {
    if (result === "connected" && (await refresh().catch(() => false))) {
      keep({ linked: true });
      set({ connecting: false, linked: true, message: null });
    } else set({ connecting: false, message: FAILED[result] ?? FAILED.failed });
  };

  if (typeof BroadcastChannel !== "undefined") new BroadcastChannel("sidedoor-calendar").onmessage = (e) => void settle(String(e.data));
  // If the pop-up was closed by hand no message comes, so look again when the student is back here.
  window.addEventListener("focus", () => {
    if (!get().connecting) return;
    window.setTimeout(async () => {
      if (!get().connecting) return;
      if (await refresh().catch(() => false)) await settle("connected");
      else if (popup?.closed) set({ connecting: false });
    }, 800);
  });

  return {
    available: false,
    connected: false,
    connecting: false,
    linked: read().linked,
    message: null,
    added: {},
    load: () =>
      (loading ??= refresh().then(
        () => undefined,
        () => {
          loading = null; // the server was not up yet: the next component to mount asks again
        },
      )),
    connect: () => {
      if (origin && origin !== window.location.origin) {
        set({ message: `Open SideDoor at ${origin} to connect Google Calendar.` });
        return;
      }
      popup = window.open(`${BASE}/api/calendar/connect`, "sidedoor-google", "popup,width=520,height=680");
      set(popup ? { connecting: true, message: null } : { message: "The browser blocked the Google window. Allow pop-ups for SideDoor, then try again." });
    },
    cancelConnect: () => {
      popup?.close();
      set({ connecting: false });
    },
    disconnect: async () => {
      try {
        const r = await json<{ revoked: boolean }>("/api/calendar/disconnect", { method: "POST", headers: HEADERS });
        window.clearTimeout(expiry);
        keep({ linked: false });
        set({
          connected: false,
          linked: false,
          added: {}, // the next person at this computer should not see them
          message: r.revoked ? null : "Disconnected here. To remove the permission as well, open your Google Account, then Third-party apps and services.",
        });
      } catch (e) {
        set({ message: errorText(e) });
      }
    },
    options: (item) => {
      const q = new URLSearchParams({ kind: item.kind, item_id: item.id, ...(item.searchId ? { search_id: item.searchId } : {}) });
      return json<ReminderOptions>(`/api/calendar/options?${q}`);
    },
    add: async (item, { date, ownDate, leadDays }) => {
      try {
        const done = await json<Added>("/api/calendar/reminders", {
          method: "POST",
          headers: HEADERS,
          body: JSON.stringify({
            kind: item.kind,
            item_id: item.id,
            search_id: item.searchId ?? null,
            date,
            own_date: date === "own" ? ownDate : null,
            lead_days: leadDays,
            calendar_id: read().calendarId,
          }),
        });
        keep({ calendarId: done.calendar_id });
        set({ added: { ...get().added, [itemKey(item)]: done } });
        return done;
      } catch (e) {
        const calendarId = e instanceof ApiError ? e.details?.calendar_id : null;
        if (typeof calendarId === "string") keep({ calendarId });
        if (e instanceof ApiError && e.code === "google_session_expired") set({ connected: false });
        throw new Error(errorText(e));
      }
    },
  };
});
