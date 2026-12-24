import { useMemo, useState } from "react";
import { CalendarPlus, ChevronLeft, ChevronRight, Plus } from "lucide-react";
import { useShallow } from "zustand/react/shallow";
import { useStore, visibleEvents } from "../lib/store";
import { api } from "../lib/api";
import { deadlineLabel, fmtDate, fmtDeadline } from "../lib/format";
import { eventMarkId, fmtMark, ownDraft, type Draft, type Mark } from "../lib/marks";
import { savedIcs, useMine } from "../lib/mine";
import type { HackEvent } from "../lib/types";
import { ViewHeader } from "./Header";
import { MarkForm } from "./MarkForm";
import { Segmented } from "./ui";

const DOW = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

const ymd = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

type Day = { starts: HackEvent[]; deadlines: HackEvent[]; marks: Mark[] };

function download(marks: Mark[]) {
  const url = URL.createObjectURL(new Blob([savedIcs([], marks)], { type: "text/calendar" }));
  const a = Object.assign(document.createElement("a"), { href: url, download: "sidedoor-my-dates.ics" });
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Month grid: event spans in accent, deadlines as red markers, the student's own entries in amber. */
export function CalendarView() {
  const { events, filters, searchId, lane } = useStore(useShallow((x) => ({ events: x.events, filters: x.filters, searchId: x.searchId, lane: x.lane })));
  const { select, setView } = useStore.getState();
  const marks = useMine((m) => m.marks);
  const [only, setOnly] = useState<"all" | "mine">("mine");
  const [form, setForm] = useState<Draft | null>(null);
  const shown = useMemo(() => (only === "mine" ? [] : visibleEvents(events, filters, lane)), [events, filters, lane, only]);
  const [cursor, setCursor] = useState(() => {
    const d = new Date();
    return new Date(d.getFullYear(), d.getMonth(), 1);
  });

  const byDay = useMemo(() => {
    const map = new Map<string, Day>();
    const at = (k: string) => map.get(k) ?? map.set(k, { starts: [], deadlines: [], marks: [] }).get(k)!;
    for (const m of Object.values(marks)) {
      const end = new Date((m.end ?? m.date) + "T00:00:00");
      for (let d = new Date(m.date + "T00:00:00"), n = 0; d <= end && n < 31; d.setDate(d.getDate() + 1), n++) at(ymd(d)).marks.push(m);
    }
    for (const e of shown) {
      if (e.start_date) {
        const start = new Date(e.start_date + "T00:00:00");
        const end = new Date((e.end_date ?? e.start_date) + "T00:00:00");
        for (let d = new Date(start), n = 0; d <= end && n < 14; d.setDate(d.getDate() + 1), n++) at(ymd(d)).starts.push(e);
      }
      // A deadline that is marked on the same day is shown once, as the student's entry.
      if (e.registration_deadline && marks[eventMarkId(e)]?.date !== e.registration_deadline.slice(0, 10)) at(e.registration_deadline.slice(0, 10)).deadlines.push(e);
    }
    return map;
  }, [shown, marks]);

  const first = new Date(cursor);
  const offset = (first.getDay() + 6) % 7;
  const gridStart = new Date(first);
  gridStart.setDate(first.getDate() - offset);
  const days = Array.from({ length: 42 }, (_, i) => {
    const d = new Date(gridStart);
    d.setDate(gridStart.getDate() + i);
    return d;
  });
  const today = ymd(new Date());
  // Each event once: on the day it starts, or on the 1st if it began before this month.
  const agenda = days
    .filter((d) => d.getMonth() === cursor.getMonth())
    .map((d) => ({ d, deadlines: byDay.get(ymd(d))?.deadlines ?? [], starts: (byDay.get(ymd(d))?.starts ?? []).filter((e) => e.start_date === ymd(d) || d.getDate() === 1), marks: (byDay.get(ymd(d))?.marks ?? []).filter((m) => m.date === ymd(d) || d.getDate() === 1) }))
    .filter((x) => x.deadlines.length + x.starts.length + x.marks.length > 0);

  return (
    <section className="calendar" aria-label="Calendar">
      <ViewHeader title="Calendar">
        <Segmented value={only} options={[{ value: "mine", label: "Only mine" }, { value: "all", label: "All hackathons" }]} onChange={setOnly} label="Which dates to show" />
        <button className="btn btn-default btn-sm" onClick={() => setForm(ownDraft())}>
          <Plus size={13} /> Add entry
        </button>
        {only === "mine" && Object.keys(marks).length > 0 && (
          <button className="btn btn-default btn-sm" onClick={() => download(Object.values(marks))} title="A calendar file with your entries, each with a reminder the day before">
            <CalendarPlus size={13} /> Download my dates
          </button>
        )}
        {only === "all" && searchId && (
          <a className="btn btn-default btn-sm" href={api.exportUrl(searchId, "ics", lane)}>
            <CalendarPlus size={13} /> Add all to my calendar
          </a>
        )}
      </ViewHeader>
      <div className="cal-bar">
        <button className="icon-btn" onClick={() => setCursor(new Date(cursor.getFullYear(), cursor.getMonth() - 1, 1))} aria-label="Previous month">
          <ChevronLeft size={15} />
        </button>
        <h2 className="cal-title">
          {MONTHS[cursor.getMonth()]} {cursor.getFullYear()}
        </h2>
        <button className="icon-btn" onClick={() => setCursor(new Date(cursor.getFullYear(), cursor.getMonth() + 1, 1))} aria-label="Next month">
          <ChevronRight size={15} />
        </button>
        <button className="btn btn-ghost btn-sm" onClick={() => { const d = new Date(); setCursor(new Date(d.getFullYear(), d.getMonth(), 1)); }}>
          Today
        </button>
        <span className="grow" />
        <span className="cal-legend">
          <i className="lg-event" /> event days <i className="lg-hired" /> strong path to a job <i className="lg-deadline" /> deadline <i className="lg-mine" /> yours
        </span>
      </div>
      <div className="cal-grid">
        {DOW.map((d) => (
          <div key={d} className="cal-dow">
            {d}
          </div>
        ))}
        {days.map((d) => {
          const k = ymd(d);
          const cell = byDay.get(k);
          const total = cell ? cell.starts.length + cell.deadlines.length + cell.marks.length : 0;
          const drawn = cell ? Math.min(3, cell.marks.length) + Math.min(2, cell.deadlines.length) + Math.min(3, cell.starts.length) : 0;
          const other = d.getMonth() !== cursor.getMonth();
          return (
            <div key={k} className={`cal-cell ${other ? "other" : ""} ${k === today ? "today" : ""}`}>
              <span className="cal-num">{d.getDate()}</span>
              <div className="cal-items">
                {cell?.marks.slice(0, 3).map((m) => (
                  <button key={`m-${m.id}`} className="cal-chip mine" onClick={() => setForm(m)} title={`${m.title} (${m.label}: ${fmtMark(m)})`}>
                    {m.title}
                  </button>
                ))}
                {cell?.deadlines.slice(0, 2).map((e) => (
                  <button key={`d-${e.id}`} className="cal-chip deadline" onClick={() => { select(e.id); setView("radar"); }} title={`${deadlineLabel(e)}: ${e.event_name}`}>
                    {e.event_name}
                  </button>
                ))}
                {cell?.starts.slice(0, 3).map((e) => (
                  <button key={`s-${e.id}`} className={`cal-chip ${e.door.level >= 3 ? "hired" : ""}`} onClick={() => { select(e.id); setView("radar"); }} title={e.event_name}>
                    {e.event_name}
                  </button>
                ))}
                {cell && <span className="cal-count" aria-hidden>{total}</span>}
                {total > drawn && <span className="cal-more">+{total - drawn} more</span>}
              </div>
            </div>
          );
        })}
      </div>
      {/* On a phone a day is too narrow for names: the grid counts, and this list names. */}
      <ol className="cal-agenda" aria-label={`${MONTHS[cursor.getMonth()]}, day by day`}>
        {agenda.map(({ d, deadlines, starts, marks: own }) => (
          <li key={ymd(d)}>
            <h3>
              {DOW[(d.getDay() + 6) % 7]} {d.getDate()}
            </h3>
            {own.map((m) => (
              <button key={`m-${m.id}`} className="cal-line mine" onClick={() => setForm(m)}>
                <b>{m.title}</b>
                <small>{m.label.toLowerCase()} · {fmtMark(m)}</small>
              </button>
            ))}
            {deadlines.map((e) => (
              <button key={`d-${e.id}`} className="cal-line deadline" onClick={() => { select(e.id); setView("radar"); }}>
                <b>{e.event_name}</b>
                <small>
                  {deadlineLabel(e).toLowerCase()}
                  {fmtDeadline(e).slice(fmtDate(e.registration_deadline).length)}
                </small>
              </button>
            ))}
            {starts.map((e) => (
              <button key={`s-${e.id}`} className={`cal-line${e.door.level >= 3 ? " hired" : ""}`} onClick={() => { select(e.id); setView("radar"); }}>
                <b>{e.event_name}</b>
                <small>{e.start_date === ymd(d) ? "starts" : "already running"}</small>
              </button>
            ))}
          </li>
        ))}
        {agenda.length === 0 && <li className="muted">No dates this month.</li>}
      </ol>
      {form && <MarkForm key={form.id} offered={form} onClose={() => setForm(null)} />}
    </section>
  );
}
