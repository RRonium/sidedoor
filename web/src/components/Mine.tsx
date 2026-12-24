import { useMemo, useState } from "react";
import { AlertTriangle, ArrowUpRight, Bookmark, CalendarPlus, Plus, Trash2, X } from "lucide-react";
import { clashes, savedDeadline, savedIcs, STAGES, useMine, type Saved, type Stage } from "../lib/mine";
import { useStore } from "../lib/store";
import { daysLabel, deadlineLabel, fmtDeadline, fmtRange, SOURCE_LABEL } from "../lib/format";
import type { HackEvent } from "../lib/types";
import { ViewHeader } from "./Header";

const DAY = 86_400_000;

const IST = 5.5 * 3_600_000;
const istDay = (t: number) => Math.floor((t + IST) / DAY);

/** Calendar days from today to an ISO date or datetime, both taken in IST, the way the list counts
 *  them ("closes today" is 0); null when there is no date. */
function daysLeft(iso: string | null): number | null {
  if (!iso) return null;
  const t = Date.parse(iso);
  return Number.isNaN(t) ? null : istDay(t) - istDay(Date.now());
}

/** The hackathons you saved, where you are with each, and what needs attention. Lives in this browser. */
export function Mine() {
  const saved = useMine((m) => m.saved);
  const ticks = useMine((m) => m.ticks);
  const inResults = useStore((s) => s.events);
  const rows = useMemo(
    () => Object.values(saved).sort((a, b) => (a.stage === "done" ? 1 : 0) - (b.stage === "done" ? 1 : 0) || (a.deadline ?? "9999").localeCompare(b.deadline ?? "9999") || a.name.localeCompare(b.name)),
    [saved],
  );
  const clash = useMemo(() => clashes(rows), [rows]);
  const open = (id: string) => {
    const st = useStore.getState();
    st.select(id);
    st.setPanel(null);
    st.setView("radar");
  };
  const active = rows.filter((r) => r.stage !== "done").length;

  return (
    <section className="page mine" aria-label="My hackathons">
      <ViewHeader title="My hackathons" count={rows.length || null}>
        {rows.length > 0 && (
          <button className="btn btn-quiet btn-sm" onClick={() => download(rows)} title="A calendar file with each deadline (reminder the day before) and each event's dates">
            <CalendarPlus size={13} /> Add to my calendar
          </button>
        )}
      </ViewHeader>
      {rows.length === 0 ? (
        <div className="d-empty">
          <div className="d-empty-icon">
            <Bookmark size={18} />
          </div>
          <b>Nothing saved yet</b>
          <p>Open a hackathon and press Save. It stays here with its deadline, your stage and your submission ticks: in this browser, and in your account when you are signed in.</p>
          <div className="d-empty-actions">
            <button className="btn btn-primary btn-md" onClick={() => useStore.getState().setView("radar")}>
              Go to all hackathons
            </button>
          </div>
        </div>
      ) : (
        <div className="panel-body">
          <p className="mine-lead">
            {active} in progress{rows.length - active ? `, ${rows.length - active} done` : ""}. Dates are as they were when you saved each one; open the
            official page to confirm.
          </p>
          <ul className="mine-list">
            {rows.map((r) => {
              const left = daysLeft(r.deadline);
              const closed = left !== null && left < 0;
              const d = left !== null && !closed ? daysLabel(left) : null;
              const here = inResults.some((e) => e.id === r.id);
              const ticked = ticks[r.id]?.length ?? 0;
              return (
                <li key={r.id} className={"mine-row" + (r.stage === "done" ? " done" : "")}>
                  <div className="mine-top">
                  <div className="mine-main">
                    <div className="mine-name">
                      {here ? (
                        <button className="link-btn" onClick={() => open(r.id)} title="Open its details and prep brief">
                          {r.name}
                        </button>
                      ) : (
                        <span title="Not in the current search. Run a search to open its details and prep brief.">{r.name}</span>
                      )}
                    </div>
                    <p className="mine-meta">{[r.organiser, r.mode !== "not stated" ? r.mode : null, SOURCE_LABEL[r.source] ?? r.source, r.start ? fmtRange({ start_date: r.start, end_date: r.end } as HackEvent) : null].filter(Boolean).join(" · ")}</p>
                    {clash[r.id] && (
                      <p className="mine-warn">
                        <AlertTriangle size={12} /> Event dates overlap with {clash[r.id].join(" and ")}
                      </p>
                    )}
                    {ticked > 0 && <p className="mine-meta">{ticked} submission item{ticked === 1 ? "" : "s"} ticked</p>}
                  </div>
                  <div className="mine-when">
                    {r.deadline ? (
                      <>
                        <b className={closed ? "t-muted" : d ? `t-${d.tone === "green" ? "muted" : d.tone}` : ""}>{closed ? "passed" : d?.text}</b>
                        <span>{deadlineLabel(savedDeadline(r))}</span>
                        <span>{fmtDeadline(savedDeadline(r))}</span>
                      </>
                    ) : (
                      <span>no closing date stated</span>
                    )}
                  </div>
                  <select className="i-stage" value={r.stage} onChange={(ev) => useMine.getState().setStage(r.id, ev.target.value as Stage)} aria-label={`Stage for ${r.name}`}>
                    {STAGES.map((st) => (
                      <option key={st.id} value={st.id}>
                        {st.label}
                      </option>
                    ))}
                  </select>
                  <a className="icon-btn" href={r.url} target="_blank" rel="noreferrer" title="Open the official page" aria-label={`Open the official page for ${r.name}`}>
                    <ArrowUpRight size={15} />
                  </a>
                  <button className="icon-btn" onClick={() => useMine.getState().remove(r.id)} title="Remove from My hackathons" aria-label={`Remove ${r.name}`}>
                    <Trash2 size={14} />
                  </button>
                  </div>
                  <Workspace r={r} />
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </section>
  );
}

function download(rows: Saved[]) {
  const url = URL.createObjectURL(new Blob([savedIcs(rows)], { type: "text/calendar" }));
  const a = Object.assign(document.createElement("a"), { href: url, download: "my-hackathons.ics" });
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

const LINKS: [keyof Pick<Saved, "repo" | "demo" | "submission">, string][] = [["repo", "Repository"], ["demo", "Demo"], ["submission", "Submission"]];

/** Your own working space for one hackathon: notes, links and to-dos. Yours, kept in this browser. */
function Workspace({ r }: { r: Saved }) {
  const [todo, setTodo] = useState("");
  const patch = useMine.getState().patch;
  const todos = r.todos ?? [];
  const used = (r.notes ? 1 : 0) + LINKS.filter(([k]) => r[k]).length + todos.length;
  const add = () => {
    const text = todo.trim();
    if (!text) return;
    patch(r.id, { todos: [...todos, { text: text.slice(0, 200), done: false }] });
    setTodo("");
  };
  return (
    <details className="mine-work">
      <summary>
        Your workspace <span>{used ? `${todos.filter((t) => t.done).length} of ${todos.length} to-dos done${r.notes ? " · notes" : ""}` : "notes, links and to-dos"}</span>
      </summary>
      <div className="mine-work-grid">
        <label className="field">
          <span>Idea and notes</span>
          <textarea value={r.notes ?? ""} onChange={(e) => patch(r.id, { notes: e.target.value.slice(0, 4000) })} rows={4} placeholder="What you are building, who does what, things to ask the organiser" />
        </label>
        <div className="mine-links">
          {LINKS.map(([k, label]) => (
            <label className="field" key={k}>
              <span>{label} link</span>
              <input type="text" inputMode="url" value={r[k] ?? ""} onChange={(e) => patch(r.id, { [k]: e.target.value.trim().slice(0, 500) })} placeholder="https://" />
            </label>
          ))}
        </div>
        <div className="mine-todos">
          <span className="pop-label">To-dos</span>
          <ul>
            {todos.map((t, i) => (
              <li key={i}>
                <label>
                  <input type="checkbox" className="tick" checked={t.done} onChange={() => patch(r.id, { todos: todos.map((x, j) => (j === i ? { ...x, done: !x.done } : x)) })} />
                  <span>{t.text}</span>
                </label>
                <button className="icon-btn sm" onClick={() => patch(r.id, { todos: todos.filter((_, j) => j !== i) })} aria-label={`Remove to-do: ${t.text}`}>
                  <X size={12} />
                </button>
              </li>
            ))}
          </ul>
          <form className="mine-add" onSubmit={(e) => { e.preventDefault(); add(); }}>
            <input type="text" value={todo} onChange={(e) => setTodo(e.target.value)} placeholder="Add a to-do, then press Enter" aria-label={`Add a to-do for ${r.name}`} />
            <button className="icon-btn" type="submit" aria-label="Add to-do" disabled={!todo.trim()}>
              <Plus size={14} />
            </button>
          </form>
        </div>
      </div>
    </details>
  );
}
