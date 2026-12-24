import { Fragment, memo, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { AlertTriangle, ArrowDown, ArrowUp, Briefcase, CalendarPlus, CircleCheck, CircleDashed, PanelRight, Square, ClipboardCopy, Download, FileJson, FileSpreadsheet, Info, Radar, RotateCw, UserRound } from "lucide-react";
import { useShallow } from "zustand/react/shallow";
import { activeFilterCount, progressText, useStore, visibleEvents, type Sort, type SortKey } from "../lib/store";
import { daysLabel, deadlineLabel, ELIG_TONE, fmtDate, fmtDeadline, fmtRange, SOURCE_LABEL } from "../lib/format";
import { useMine } from "../lib/mine";
import type { HackEvent } from "../lib/types";
import { ViewHeader } from "./Header";
import { DisplayMenu, FilterChips, FilterMenu } from "./Sidebar";
import { DoorMeter, MenuList } from "./ui";

export function EventList() {
  // Only what this list shows: a new log line or agent step elsewhere does not re-render it.
  const s = useStore(
    useShallow((x) => ({
      events: x.events,
      filters: x.filters,
      lane: x.lane,
      phase: x.phase,
      provisional: x.provisional,
      selectedId: x.selectedId,
      summary: x.summary,
      proving: x.proving,
      error: x.error,
      sources: x.sources,
      stage: x.stage,
      sort: x.sort,
      team: x.profile.team_size,
      inspectorOpen: x.inspectorOpen,
    })),
  );
  const { select, setLane, setFilters, resetFilters, startSearch, stopSearch, setProfileOpen, setPanel, setSort } = useStore.getState();
  const { events, filters, lane, phase, provisional, selectedId, sort, team, inspectorOpen } = s;
  const toggleInspector = useStore.getState().toggleInspector;
  const shown = useMemo(() => visibleEvents(events, filters, lane, sort, team), [events, filters, lane, sort, team]);
  const all = useMemo(() => visibleEvents(events, filters, "all", undefined, team), [events, filters, team]);
  const hiredCount = useMemo(() => all.filter((e) => e.door.level >= 1).length, [all]);
  const listRef = useRef<HTMLDivElement>(null);
  const [showAll, setShowAll] = useState(false);
  const PAGE = 60; // the best matches first; the rest are one click away
  const rows = showAll ? shown : shown.slice(0, PAGE);
  const hiddenOff = useMemo(() => (filters.offTopic ? 0 : visibleEvents(events, { ...filters, offTopic: true }, lane, undefined, team).length - shown.length), [events, filters, lane, team, shown.length]);
  const running = phase === "running";
  const preview = running || !!provisional;

  const groupCount = useMemo(() => {
    const c: Record<string, number> = {};
    for (const e of shown) c[e.eligibility_label] = (c[e.eligibility_label] ?? 0) + 1;
    return c;
  }, [shown]);

  // Figures for what is listed right now. Each one is a count or a sum of facts read from the pages.
  const kpi = useMemo(() => {
    const open = shown.filter((e) => e.status === "open").length;
    const week = shown.filter((e) => e.days_left !== null && e.days_left !== undefined && e.days_left >= 0 && e.days_left <= 7).length;
    const strong = shown.filter((e) => e.door.level >= 4).length;
    const checking = shown.filter((e) => e.status === "unverified").length;
    const online = shown.filter((e) => e.mode === "online").length;
    const withPrize = shown.filter((e) => e.prize_pool_inr);
    const prize = withPrize.reduce((n, e) => n + (e.prize_pool_inr ?? 0), 0);
    return { open, week, strong, checking, online, prize, withPrize: withPrize.length };
  }, [shown]);

  // J/K and the arrow keys move through the list.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      const field = t?.closest("input, textarea, select, [contenteditable]") as HTMLInputElement | null;
      if (field && !["range", "checkbox"].includes(field.type ?? "")) return;
      const now = useStore.getState();
      if (e.metaKey || e.ctrlKey || e.altKey || now.paletteOpen || now.profileOpen || now.view !== "radar") return;
      if (!["j", "k", "ArrowDown", "ArrowUp"].includes(e.key)) return;
      if (field?.type === "range" && e.key.startsWith("Arrow")) return; // arrows belong to the slider
      e.preventDefault();
      const idx = rows.findIndex((x) => x.id === selectedId);
      const next = e.key === "j" || e.key === "ArrowDown" ? Math.min(idx + 1, rows.length - 1) : Math.max(idx - 1, 0);
      const ev = rows[next];
      if (!ev) return;
      select(ev.id);
      const row = listRef.current?.querySelector<HTMLElement>(`[data-id="${ev.id}"]`);
      if (row) {
        // Move only the page's own scroll, keeping the row clear of the bars at the top and foot.
        const r = row.getBoundingClientRect();
        const root = document.documentElement;
        // Measured, not assumed: the bars differ by order (groups or none) and by width.
        const clear = [".top", ".vh", ".d-cols", ".d-group"].reduce((n, c) => n + (document.querySelector<HTMLElement>(c)?.offsetHeight ?? 0), 8);
        if (r.top < clear) root.scrollTop += r.top - clear;
        else if (r.bottom > window.innerHeight - 80) root.scrollTop += r.bottom - window.innerHeight + 80;
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [rows, selectedId, select]);

  const nFilters = activeFilterCount(filters);

  const freshMap = useMine((m) => m.fresh);
  const freshCount = shown.reduce((a, e) => a + (freshMap[e.id] ? 1 : 0), 0);
  const down = Object.values(s.sources).filter((r) => r.state === "failed" || r.state === "blocked").length;
  return (
    <section className="d-list" aria-label="Events">
      <ViewHeader
        title={lane === "hired" ? "Get hired" : "All hackathons"}
        count={events.length ? shown.length : null}
        note={
          preview && events.length > 0 ? (
            <span className="d-live" title="Listed from the sources that have answered so far. Links are checked live as they arrive; the list is final when every source has answered.">
              <span className="d-live-dot" /> Live, {provisional ? `${provisional.done} of ${provisional.total} sources` : "starting"}
            </span>
          ) : freshCount > 0 && down === 0 && s.phase === "ready" ? (
            <span className="d-new" title="Hackathons that were not in your last search with this profile, in this browser">
              {freshCount} new since your last search
            </span>
          ) : down > 0 && s.phase === "ready" ? (
            <button className="d-warn" onClick={() => useStore.getState().setPanel("agents")} title="Open Live activity to see what happened">
              <AlertTriangle size={12} /> {down} source{down === 1 ? "" : "s"} could not be read
            </button>
          ) : null
        }
      >
        <FilterMenu />
        <DisplayMenu />
        <ExportMenu disabled={!s.summary || preview} />
        {running ? (
          <button className="btn btn-quiet btn-sm" onClick={stopSearch} title="Stop this search" aria-label="Stop this search">
            <Square size={10} fill="currentColor" /> Stop
          </button>
        ) : (
          <button className="btn btn-quiet btn-sm" onClick={(e) => startSearch({ fresh: e.shiftKey })} title="Run the search again (R). Shift-click re-reads every source and reuses nothing." aria-label="Run search again">
            <RotateCw size={13} /> Run again
          </button>
        )}
        <button className={`icon-btn${inspectorOpen ? " on" : ""}`} onClick={toggleInspector} title="Show or hide details (⌘I)" aria-label="Toggle details" aria-pressed={inspectorOpen}>
          <PanelRight size={15} />
        </button>
      </ViewHeader>
      <FilterChips />

      {events.length > 0 && (
        <div className="d-kpis" role="group" aria-label="Summary">
          <Kpi label={lane === "hired" ? "Can get you hired" : preview ? "Found so far" : "Listed for you"} value={shown.length} />
          <Kpi
            label="Checked open"
            note={preview && kpi.checking ? `${kpi.checking} still checking` : kpi.checking ? `${kpi.checking} not checked` : undefined}
            value={kpi.open}
            tone="ok"
            title={s.summary ? `${s.summary.open_by_page ?? 0} by re-opening the page, ${s.summary.open_by_feed ?? 0} from the source's live feed` : "Each link is checked live: its page is re-opened, or its source's live feed states that registration is open."}
          />
          <Kpi label="Closing this week" value={kpi.week} tone={kpi.week ? "warn" : undefined} />
          <Kpi label={lane === "hired" ? "Named offer or challenge" : "Path to a job"} value={lane === "hired" ? kpi.strong : hiredCount} tone="door" />
          <Kpi label="Online" value={kpi.online} />
          <Kpi
            label="Prize money listed"
            text={kpi.prize ? rupees(kpi.prize) : "—"}
            title={`The sum of the prize pools of the ${kpi.withPrize} listed event${kpi.withPrize === 1 ? "" : "s"} that state an amount. Other currencies are converted; events that state no amount are not counted.`}
          />
        </div>
      )}

      {shown.length > 0 && (
        <div className="d-cols" role="row">
          <span className="c-name">
            Hackathon
            <button className="c-info" onClick={() => setPanel("order")} title="How the list is ordered. There is no score." aria-label="How the list is ordered">
              <Info size={11} /> {sort.key === "best" ? "best for you first" : "sorted by a column"}
            </button>
          </span>
          <Col k="closing" label="Closes" title="Sort by deadline, soonest first" sort={sort} onSort={setSort} />
          <Col k="prize" label="Prize" title="Sort by prize pool, biggest first" sort={sort} onSort={setSort} />
          <Col k="registered" label="Registered" title="Sort by registrations so far, most first" sort={sort} onSort={setSort} />
          <Col k="door" label="Path to a job" title="Sort by Door Strength, strongest evidence first" sort={sort} onSort={setSort} />
        </div>
      )}

      <div className="d-rows" ref={listRef} role="listbox" aria-label="Events">
        {rows.map((e, i) => (
          <Fragment key={e.id}>
            {/* In the default order the first step is "can you enter", so the list is grouped by it. */}
            {sort.key === "best" && (i === 0 || rows[i - 1].eligibility_label !== e.eligibility_label) && (
              <div className="d-group" role="presentation">
                <span className={`dot dot-${ELIG_TONE[e.eligibility_label] === "blue" ? "accent" : ELIG_TONE[e.eligibility_label]}`} />
                <b>{GROUP_NAME[e.eligibility_label]}</b>
                <i>{groupCount[e.eligibility_label] ?? 0}</i>
              </div>
            )}
            <Row e={e} selected={e.id === selectedId} preview={preview} onSelect={select} />
          </Fragment>
        ))}
        {(shown.length > rows.length || hiddenOff > 0) && (
          <div className="d-more">
            {shown.length > rows.length && (
              <button className="btn btn-default btn-sm" onClick={() => setShowAll(true)}>
                Show all {shown.length}
              </button>
            )}
            {hiddenOff > 0 && (
              <span>
                {hiddenOff} contest{hiddenOff === 1 ? "" : "s"} outside your interests hidden ·{" "}
                <button className="link-btn" onClick={() => setFilters({ offTopic: true })}>
                  show
                </button>
              </span>
            )}
          </div>
        )}

        {running && (
          <div className={`d-wait ${events.length ? "more" : ""}`}>
            <span className="mini-spinner" />
            <div>
              <b>{events.length ? "More on the way" : "Reading the live web"}</b>
              <span>{progressText(s)}</span>
            </div>
            <button className="btn btn-ghost btn-sm" onClick={stopSearch}>
              Stop
            </button>
          </div>
        )}
        {running && events.length === 0 && <Skeleton />}

        {!running && shown.length === 0 && (
          <div className="d-empty">
            <div className="d-empty-icon">{phase === "error" ? <AlertTriangle size={20} /> : <Radar size={20} />}</div>
            {phase === "error" ? (
              <>
                <b>The search could not finish</b>
                <p>{s.error ?? "Something went wrong."}</p>
                <div className="d-empty-actions">
                  <button className="btn btn-primary btn-md" onClick={() => startSearch()}>
                    <RotateCw size={13} /> Try again
                  </button>
                  <button className="btn btn-default btn-md" onClick={() => setProfileOpen(true)}>
                    <UserRound size={13} /> Edit profile
                  </button>
                </div>
              </>
            ) : events.length > 0 ? (
              <>
                <b>{lane === "hired" && all.length > 0 && nFilters === 0 ? "No hackathon in this search mentions a path to a job" : "Nothing matches these filters"}</b>
                <p>{lane === "hired" && nFilters === 0 ? "Try the All hackathons lane, or widen the time window in your profile." : "Loosen a filter to see more."}</p>
                <div className="d-empty-actions">
                  {nFilters > 0 && (
                    <button className="btn btn-default btn-md" onClick={resetFilters}>
                      Clear filters
                    </button>
                  )}
                  {lane === "hired" && (
                    <button className="btn btn-default btn-md" onClick={() => setLane("all")}>
                      Show all hackathons
                    </button>
                  )}
                </div>
              </>
            ) : (
              <>
                <b>No open hackathons found for this profile</b>
                <p>Widen the time window or add an interest, then run the search again.</p>
                <div className="d-empty-actions">
                  <button className="btn btn-primary btn-md" onClick={() => setProfileOpen(true)}>
                    <UserRound size={13} /> Edit profile
                  </button>
                </div>
              </>
            )}
          </div>
        )}
      </div>
    </section>
  );
}

function Kpi({ label, note, value, text, tone, title }: { label: string; note?: string; value?: number; text?: string; tone?: "ok" | "warn" | "door"; title?: string }) {
  return (
    <div className={`d-kpi ${tone ?? ""}`} title={title ?? label}>
      <b>{text ?? value}</b>
      <span>{label}</span>
      {note && <small>{note}</small>}
    </div>
  );
}

/** A column heading that sorts the list. The arrow shows the direction; choosing it again reverses it. */
function Col({ k, label, title, sort, onSort, className }: { k: SortKey; label: string; title: string; sort: Sort; onSort: (k: SortKey) => void; className?: string }) {
  const on = sort.key === k;
  return (
    <button className={`c-sort${on ? " on" : ""}${className ? ` ${className}` : ""}`} onClick={() => onSort(k)} title={title} aria-pressed={on}>
      {label}
      {on && k !== "best" && (sort.reversed ? <ArrowUp size={11} /> : <ArrowDown size={11} />)}
    </button>
  );
}

/** ₹12,50,000 -> "₹12.5 lakh"; ₹2,30,00,000 -> "₹2.3 crore". Rounded, for a summary figure only. */
export function rupees(n: number): string {
  const trim = (v: number) => (v >= 100 ? Math.round(v).toString() : v.toFixed(1).replace(/\.0$/, ""));
  if (n >= 1e7) return `₹${trim(n / 1e7)} crore`;
  if (n >= 1e5) return `₹${trim(n / 1e5)} lakh`;
  return `₹${Math.round(n).toLocaleString("en-IN")}`;
}

const GROUP_NAME: Record<string, string> = {
  eligible: "You can enter",
  "likely eligible": "Likely, one thing to confirm",
  unclear: "Eligibility not stated",
  "not eligible": "You cannot enter",
};

/** One event. The glyph is its link status; the pills are facts; the columns are sortable facts. */
const Row = memo(function Row({ e, selected, preview, onSelect }: { e: HackEvent; selected: boolean; preview: boolean; onSelect: (id: string) => void }) {
  const d = daysLabel(e.days_left);
  const hasDeadline = !!e.registration_deadline;
  const checking = preview && e.status === "unverified";
  const sources = e.sources.map((x) => SOURCE_LABEL[x] ?? x).join(", ");
  const fresh = useMine((m) => !preview && !!m.fresh[e.id]);
  return (
    <div className={`ev ${selected ? "sel" : ""}`} data-id={e.id} role="option" aria-selected={selected} tabIndex={0} onClick={() => onSelect(e.id)} onKeyDown={(k) => k.key === "Enter" && onSelect(e.id)}>
      <span className={`ev-state s-${checking ? "checking" : e.status}`} title={checking ? "Checking this link now" : e.status === "open" ? "Checked open in this search" : e.status === "unverified" ? "Could not be checked: confirm on the page" : e.status}>
        {e.status === "open" ? <CircleCheck size={15} /> : checking ? <span className="mini-spinner" /> : <CircleDashed size={15} />}
      </span>
      <div className="ev-main">
        <div className="ev-title">
          <span className="ev-name" title={e.event_name}>
            {e.event_name}
          </span>
          {fresh && (
            <span className="tagp new" title="Not in your last search with this profile, in this browser">
              new
            </span>
          )}
          {e.door.level >= 1 && (
            <span className="tagp door" title={e.door.quote ? `“${e.door.quote}”` : e.door.label}>
              <Briefcase size={10} /> {e.door.label}
            </span>
          )}
          {e.bait_flags.length > 0 && (
            <span className="ev-warn" title={`Check the offer:\n${e.bait_flags.join("\n")}`} aria-label="Check the offer">
              <AlertTriangle size={12} />
            </span>
          )}
        </div>
        <div className="ev-meta">
          <span className={`ev-elig t-${ELIG_TONE[e.eligibility_label]}`} title={e.eligibility_reason}>
            {e.eligibility_label}
          </span>
          {e.organiser && <span className="ev-org">{e.organiser}</span>}
          {e.mode !== "not stated" && <span>{e.mode}</span>}
          {e.team_size && <span>team {e.team_size}</span>}
          <span className="ev-src">{sources}</span>
        </div>
        {e.door.level >= 1 && e.door.quote && (
          <div className="ev-why" title={e.door.quote}>
            “{e.door.quote}”
          </div>
        )}
      </div>
      <div className="ev-when" title={hasDeadline ? `${deadlineLabel(e)}: ${fmtDeadline(e)}` : undefined}>
        <b className={`t-${hasDeadline ? d.tone : "muted"}`}>{hasDeadline ? d.text : "No deadline"}</b>
        <span>{hasDeadline ? fmtDate(e.registration_deadline, false) : fmtRange(e)}</span>
      </div>
      <div className="ev-num" title={e.prize_lines.slice(0, 3).join("\n") || undefined}>
        {e.prize_pool ?? <i>not stated</i>}
      </div>
      <div className="ev-num">{e.register_count ? e.register_count.toLocaleString("en-IN") : <i>—</i>}</div>
      <div className="ev-door" title={e.door.level ? `${e.door.label}${e.door.quote ? `: “${e.door.quote}”` : ""}` : "No line on any source mentions an internship, an offer or a job"}>
        <DoorMeter level={e.door.level} size="sm" />
      </div>
    </div>
  );
});

function ExportMenu({ disabled }: { disabled: boolean }) {
  const { exportFile, copyDigest } = useStore.getState();
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const shut = () => { setOpen(false); box.current?.querySelector("button")?.focus(); };
  useEffect(() => {
    if (!open) return;
    const close = (e: Event) => {
      if (e instanceof KeyboardEvent) {
        if (e.key === "Escape") shut();
      } else if (!box.current?.contains(e.target as Node)) setOpen(false);
    };
    window.addEventListener("mousedown", close);
    window.addEventListener("keydown", close);
    return () => {
      window.removeEventListener("mousedown", close);
      window.removeEventListener("keydown", close);
    };
  }, [open]);
  const item = (icon: ReactNode, label: string, hint: string, run: () => void) => (
    <button
      role="menuitem"
      onClick={() => {
        shut();
        run();
      }}
    >
      {icon}
      <span>
        <b>{label}</b>
        <small>{hint}</small>
      </span>
    </button>
  );
  return (
    <div className="d-menu" ref={box}>
      <button className={"btn btn-quiet btn-sm" + (open ? " on" : "")} onClick={() => setOpen(!open)} onKeyDown={(e) => { if (e.key === "ArrowDown") { e.preventDefault(); e.stopPropagation(); setOpen(true); } }} disabled={disabled} aria-haspopup="menu" aria-expanded={open} title={disabled ? "Ready when the search finishes" : "Export this list"}>
        <Download size={13} /> Export
      </button>
      {open && (
        <MenuList className="d-menu-pop" label="Export" onClose={shut}>
          {item(<CalendarPlus size={15} />, "Calendar (.ics)", "Every deadline, with a reminder the day before", () => exportFile("ics"))}
          {item(<FileSpreadsheet size={15} />, "Spreadsheet (.csv)", "One row per hackathon", () => exportFile("csv"))}
          {item(<FileJson size={15} />, "JSON", "Full records with receipts", () => exportFile("json"))}
          {item(<ClipboardCopy size={15} />, "Copy digest", "Plain text for your class group", () => copyDigest())}
        </MenuList>
      )}
    </div>
  );
}

function Skeleton() {
  return (
    <div className="d-skel" aria-hidden>
      {Array.from({ length: 6 }).map((_, i) => (
        <div key={i} className="d-skel-row" style={{ animationDelay: `${i * 90}ms` }}>
          <span style={{ width: `${34 + ((i * 17) % 30)}%` }} />
          <span style={{ width: `${50 + ((i * 11) % 25)}%` }} />
        </div>
      ))}
    </div>
  );
}
