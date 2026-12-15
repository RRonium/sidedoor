import { Check, ListFilter, SlidersHorizontal, X } from "lucide-react";
import { useShallow } from "zustand/react/shallow";
import { activeFilterCount, useStore, type Filters, type SortKey } from "../lib/store";
import { SOURCE_LABEL } from "../lib/format";
import { Menu } from "./Header";
import { Scrub, Segmented } from "./ui";

const SORTS: { key: SortKey; label: string; note: string }[] = [
  { key: "best", label: "Best for you", note: "Can you enter, on your topics, then closing sooner" },
  { key: "closing", label: "Closing soonest", note: "By registration deadline" },
  { key: "prize", label: "Biggest prize", note: "By stated prize pool" },
  { key: "registered", label: "Most registered", note: "By registrations so far" },
  { key: "door", label: "Strongest path to a job", note: "By Door Strength" },
];

/** The Filter button and its panel: every way to narrow the list. */
export function FilterMenu() {
  const { filters, team, offCount } = useStore(
    useShallow((s) => ({ filters: s.filters, team: s.profile.team_size, offCount: s.events.filter((e) => e.fit.topic === "off").length })),
  );
  const { setFilters, resetFilters } = useStore.getState();
  const n = activeFilterCount(filters);
  return (
    <Menu label="Filter" icon={<ListFilter size={13} />} badge={n} width={332} title="Narrow the list">
      {() => (
        <div className="pop-form">
          <label className="pop-field">
            <span>Search</span>
            <input autoFocus value={filters.query} onChange={(e) => setFilters({ query: e.target.value })} placeholder="Name, organiser, theme" />
          </label>
          <div className="pop-field">
            <span>Format</span>
            <Segmented
              value={filters.mode}
              onChange={(v) => setFilters({ mode: v })}
              label="Format"
              options={[
                { value: "any", label: "Any" },
                { value: "online", label: "Online" },
                { value: "hybrid", label: "Hybrid" },
                { value: "on-site", label: "On-site" },
              ]}
            />
          </div>
          <div className="pop-field">
            <span>Eligibility</span>
            <Segmented
              value={filters.eligibility}
              onChange={(v) => setFilters({ eligibility: v })}
              label="Eligibility"
              options={[
                { value: "forme", label: "Open to me", title: "Hides hackathons you cannot enter" },
                { value: "eligible", label: "Sure", title: "Only those that clearly accept you" },
                { value: "all", label: "All", title: "Includes hackathons you cannot enter" },
              ]}
            />
          </div>
          <div className="pop-field">
            <span>Registration closes</span>
            <Segmented
              value={String(filters.closingDays)}
              onChange={(v) => setFilters({ closingDays: Number(v) as 0 | 7 | 14 | 30 })}
              label="Registration closes within"
              options={[
                { value: "0", label: "Any time" },
                { value: "7", label: "7 days" },
                { value: "14", label: "14 days" },
                { value: "30", label: "30 days" },
              ]}
            />
          </div>
          <div className="pop-field">
            <span>Minimum Door Strength</span>
            <Scrub label="Door" ariaLabel="Minimum door strength" min={0} max={5} ticks={4} value={filters.minDoor} format={(v) => (v === 0 ? "Any" : `${v}+`)} onChange={(v) => setFilters({ minDoor: v })} />
          </div>
          <div className="pop-switches">
            <label className="toggle">
              <input type="checkbox" checked={filters.prizeOnly} onChange={(e) => setFilters({ prizeOnly: e.target.checked })} />
              <span>Only with a prize amount stated</span>
            </label>
            <label className="toggle">
              <input type="checkbox" checked={filters.teamFits} onChange={(e) => setFilters({ teamFits: e.target.checked })} />
              <span>Only where a team of {team} fits</span>
            </label>
            <label className="toggle">
              <input type="checkbox" checked={filters.hideAbroad} onChange={(e) => setFilters({ hideAbroad: e.target.checked })} />
              <span>Hide on-site events outside India</span>
            </label>
            <label className="toggle">
              <input type="checkbox" checked={filters.offTopic} onChange={(e) => setFilters({ offTopic: e.target.checked })} />
              <span>Include contests outside my interests{offCount ? ` (${offCount})` : ""}</span>
            </label>
          </div>
          {n > 0 && (
            <button className="btn btn-quiet btn-sm pop-clear" onClick={resetFilters}>
              Clear all filters
            </button>
          )}
        </div>
      )}
    </Menu>
  );
}

/** The Display button and its panel: the order of the list. */
export function DisplayMenu() {
  const sort = useStore((s) => s.sort);
  const { setSort, setPanel } = useStore.getState();
  return (
    <Menu label="Display" icon={<SlidersHorizontal size={13} />} width={300} title="Choose the order of the list">
      {(close) => (
        <div className="pop-form">
          <div className="pop-label">Ordering</div>
          <ul className="pop-list" role="listbox" aria-label="Ordering">
            {SORTS.map((o) => (
              <li key={o.key}>
                <button role="option" aria-selected={sort.key === o.key} className={sort.key === o.key ? "on" : ""} onClick={() => sort.key !== o.key && setSort(o.key)}>
                  <span>
                    <b>{o.label}</b>
                    <small>{o.note}</small>
                  </span>
                  {sort.key === o.key && <Check size={14} />}
                </button>
              </li>
            ))}
          </ul>
          <p className="pop-note">
            There is no score. “Best for you” is one plain rule; every other order is a real column.{" "}
            <button className="link-btn" onClick={() => { close(); setPanel("order"); }}>
              How the order works
            </button>
          </p>
        </div>
      )}
    </Menu>
  );
}

/** The filters that are on, each one removable, in a slim bar under the header. */
export function FilterChips() {
  const { f, team } = useStore(useShallow((s) => ({ f: s.filters, team: s.profile.team_size })));
  const { setFilters, resetFilters } = useStore.getState();
  if (!activeFilterCount(f)) return null;
  const chips: { key: string; text: string; off: Partial<Filters> }[] = [];
  if (f.query.trim()) chips.push({ key: "q", text: `“${f.query.trim()}”`, off: { query: "" } });
  if (f.mode !== "any") chips.push({ key: "mode", text: `Format is ${f.mode}`, off: { mode: "any" } });
  if (f.eligibility !== "forme") chips.push({ key: "elig", text: f.eligibility === "eligible" ? "Clearly eligible only" : "Including ones I cannot enter", off: { eligibility: "forme" } });
  if (f.closingDays) chips.push({ key: "close", text: `Closes within ${f.closingDays} days`, off: { closingDays: 0 } });
  if (f.minDoor > 0) chips.push({ key: "door", text: `Door Strength ${f.minDoor}+`, off: { minDoor: 0 } });
  if (f.prizeOnly) chips.push({ key: "prize", text: "Prize amount stated", off: { prizeOnly: false } });
  if (f.teamFits) chips.push({ key: "team", text: `A team of ${team} fits`, off: { teamFits: false } });
  if (f.offTopic) chips.push({ key: "off", text: "Including off-topic contests", off: { offTopic: false } });
  if (!f.hideAbroad) chips.push({ key: "abroad", text: "Including on-site events abroad", off: { hideAbroad: true } });
  for (const src of f.sources) chips.push({ key: `src-${src}`, text: `Source is ${SOURCE_LABEL[src] ?? src}`, off: { sources: f.sources.filter((x) => x !== src) } });
  return (
    <div className="chips" role="group" aria-label="Active filters">
      {chips.map((c) => (
        <span className="fchip" key={c.key}>
          {c.text}
          <button onClick={() => setFilters(c.off)} aria-label={`Remove filter: ${c.text}`}>
            <X size={11} />
          </button>
        </span>
      ))}
      <button className="link-btn chips-clear" onClick={resetFilters}>
        Clear
      </button>
    </div>
  );
}
