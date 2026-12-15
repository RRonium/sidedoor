import { useMemo, type ReactNode } from "react";
import { useShallow } from "zustand/react/shallow";
import { DEFAULT_FILTERS, useStore, visibleEvents, type Filters } from "../lib/store";
import { SOURCE_LABEL } from "../lib/format";
import type { HackEvent } from "../lib/types";
import { rupees } from "./EventList";
import { ViewHeader } from "./Header";

const DOOR = ["No career signal", "Career mention", "Sponsor is hiring", "Internship promised", "Hiring challenge", "Named offer"];

function median(xs: number[]): number {
  const s = [...xs].sort((a, b) => a - b);
  return s.length % 2 ? s[(s.length - 1) / 2] : (s[s.length / 2 - 1] + s[s.length / 2]) / 2;
}

/** Counts over the hackathons listed for you in this search. Every figure is a count or a stated
 *  amount; nothing is weighted or scored. A bar with a filter behind it opens the list filtered. */
export function Insights() {
  const { events, team, ready } = useStore(useShallow((s) => ({ events: s.events, team: s.profile.team_size, ready: s.events.length > 0 })));
  const listed = useMemo(() => visibleEvents(events, DEFAULT_FILTERS, "all", undefined, team), [events, team]);
  const n = listed.length;
  const show = (f: Partial<Filters>) => {
    const st = useStore.getState();
    st.resetFilters();
    st.setFilters(f);
    st.setPanel(null);
    st.setLane("all");
    st.setView("radar");
  };
  // A bar you can click is counted with the very filter the click applies, so the list always
  // shows exactly that many rows.
  const stats = useMemo(() => {
    const count = (f: Partial<Filters>) => visibleEvents(events, { ...DEFAULT_FILTERS, ...f }, "all", undefined, team).length;
    return { ...build(listed, team), count };
  }, [events, listed, team]);

  return (
    <section className="page insights" aria-label="Insights">
      <ViewHeader title="Insights" count={n || null} />
      {!ready ? (
        <div className="d-empty">
          <b>Nothing to count yet</b>
          <p>Run a search first. This page counts what the search listed for you.</p>
        </div>
      ) : (
        <div className="panel-body">
          <p className="mine-lead">
            Counts over the {n} hackathons listed for you in this search. Each figure is a count or an amount a page states. Click a bar to see
            those hackathons.
          </p>
          <div className="ins-grid">
            <Card title="Closing">
              {([7, 14, 30] as const).map((d) => (
                <Bar key={d} label={`Within ${d} days`} n={stats.count({ closingDays: d })} total={n} onClick={() => show({ closingDays: d })} />
              ))}
              <Bar label="Later, or no date stated" n={n - stats.count({ closingDays: 30 })} total={n} />
            </Card>
            <Card title="Format">
              {(["online", "hybrid", "on-site"] as const).map((m) => (
                <Bar key={m} label={m === "on-site" ? "On-site" : m[0].toUpperCase() + m.slice(1)} n={stats.count({ mode: m })} total={n} onClick={() => show({ mode: m })} />
              ))}
              <Bar label="Not stated" n={stats.mode["not stated"] ?? 0} total={n} />
            </Card>
            <Card title="Prize money">
              <Bar label="State an amount" n={stats.count({ prizeOnly: true })} total={n} onClick={() => show({ prizeOnly: true })} />
              <Bar label="State none" n={n - stats.count({ prizeOnly: true })} total={n} />
              {stats.prizes.length > 0 && (
                <dl className="ins-facts">
                  <div>
                    <dt>Largest stated</dt>
                    <dd>{rupees(Math.max(...stats.prizes))}</dd>
                  </div>
                  <div>
                    <dt>Median of those stated</dt>
                    <dd>{rupees(median(stats.prizes))}</dd>
                  </div>
                </dl>
              )}
              <p className="i-muted">Amounts in other currencies are converted at a fixed rate to compare them.</p>
            </Card>
            <Card title={`Your team of ${team}`}>
              <Bar label="Stated team size fits" n={stats.count({ teamFits: true })} total={n} onClick={() => show({ teamFits: true })} />
              <Bar label="Does not fit, or not stated" n={n - stats.count({ teamFits: true })} total={n} />
            </Card>
            <Card title="Entry fee">
              <Bar label="Marked free" n={stats.free} total={n} />
              <Bar label="Marked paid" n={stats.paid} total={n} />
              <Bar label="Not stated" n={n - stats.free - stats.paid} total={n} />
            </Card>
            <Card title="Path to a job">
              {[5, 4, 3, 2, 1, 0].map((lvl) => (
                <Bar key={lvl} label={DOOR[lvl]} n={stats.door[lvl] ?? 0} total={n} />
              ))}
              <button className="link-btn" onClick={() => show({ minDoor: 1 })}>
                Show the {stats.count({ minDoor: 1 })} with any signal
              </button>
            </Card>
            <Card title="Themes named most">
              {stats.themes.length === 0 && <p className="i-muted">No page in this list names a theme.</p>}
              {stats.themes.map(([t]) => (
                <Bar key={t} label={t} n={stats.count({ query: t })} total={n} onClick={() => show({ query: t })} title="Searches the list for this theme" />
              ))}
              {stats.themes.length > 0 && <p className="i-muted">The ten themes pages name most. Each count is the listings that mention it in their name, organiser or themes.</p>}
            </Card>
            <Card title="Sources">
              {stats.sources.map(([s]) => (
                <Bar key={s} label={SOURCE_LABEL[s] ?? s} n={stats.count({ sources: [s] })} total={n} onClick={() => show({ sources: [s] })} />
              ))}
              <p className="i-muted">A hackathon listed on two sources counts under both.</p>
            </Card>
            <Card title="Registered so far">
              {stats.registered.length === 0 ? (
                <p className="i-muted">No source in this list states registrations.</p>
              ) : (
                <>
                  <dl className="ins-facts">
                    <div>
                      <dt>Across {stats.registered.length} that state it</dt>
                      <dd>{stats.registered.reduce((a, e) => a + (e.register_count ?? 0), 0).toLocaleString("en-IN")}</dd>
                    </div>
                  </dl>
                  {stats.registered.slice(0, 5).map((e) => (
                    <Bar key={e.id} label={e.event_name} n={e.register_count ?? 0} total={stats.registered[0].register_count ?? 1} onClick={() => { useStore.getState().select(e.id); show({}); }} />
                  ))}
                </>
              )}
            </Card>
          </div>
        </div>
      )}
    </section>
  );
}

function build(listed: HackEvent[], _team: number) {
  const mode: Record<string, number> = {};
  const door: Record<number, number> = {};
  const themes: Record<string, number> = {};
  const label: Record<string, string> = {};
  const sources: Record<string, number> = {};
  let free = 0, paid = 0;
  for (const e of listed) {
    mode[e.mode] = (mode[e.mode] ?? 0) + 1;
    door[e.door.level] = (door[e.door.level] ?? 0) + 1;
    for (const s of e.sources) sources[s] = (sources[s] ?? 0) + 1;
    for (const t of new Set(e.themes.map((x) => x.trim()).filter(Boolean))) {
      const k = t.toLowerCase();
      themes[k] = (themes[k] ?? 0) + 1;
      label[k] ??= t;
    }
    if (e.is_paid === true) paid++;
    else if (e.is_paid === false) free++;
  }
  const top = (r: Record<string, number>) => Object.entries(r).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  return {
    mode, door, free, paid,
    prizes: listed.map((e) => e.prize_pool_inr).filter((v): v is number => typeof v === "number" && v > 0),
    themes: top(themes).slice(0, 10).map(([k, c]) => [label[k], c] as [string, number]),
    sources: top(sources),
    registered: listed.filter((e) => (e.register_count ?? 0) > 0).sort((a, b) => (b.register_count ?? 0) - (a.register_count ?? 0)),
  };
}

function Card({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="ins-card">
      <h3>{title}</h3>
      {children}
    </section>
  );
}

function Bar({ label, n, total, onClick, title }: { label: string; n: number; total: number; onClick?: () => void; title?: string }) {
  const body = (
    <>
      <span className="bar-label">{label}</span>
      <b className="num">{n.toLocaleString("en-IN")}</b>
      <i className="bar-track" aria-hidden>
        <i style={{ width: `${total > 0 ? Math.max(n > 0 ? 2 : 0, Math.round((n / total) * 100)) : 0}%` }} />
      </i>
    </>
  );
  return onClick && n > 0 ? (
    <button className="bar-row" onClick={onClick} title={title ?? "Show these in the list"}>
      {body}
    </button>
  ) : (
    <div className="bar-row">{body}</div>
  );
}
