import { useEffect, useMemo } from "react";
import { AlertTriangle, ArrowUpRight, Banknote, Building2, Clock, Download, GraduationCap, MapPin, RotateCw, Search, Sparkles, Square } from "lucide-react";
import { useStore } from "../lib/store";
import { profileTags, useOpps, visibleOpps, type Opportunity, type OppSort } from "../lib/opps";
import { api, ApiError } from "../lib/api";
import { fmtDate } from "../lib/format";
import { draftFromOpp } from "../lib/marks";
import { MarkButton } from "./MarkForm";
import { ViewHeader } from "./Header";
import { Programmes } from "./Programmes";
import { Segmented, TagInput } from "./ui";

const TAG_IDEAS = ["Python", "React", "Machine learning", "Data science", "Web development", "Java", "UI/UX", "Cyber security", "Flutter", "Cloud"];

/** Internships and entry-level roles matched to the student's own tags, read live with TinyFish. */
export function Opportunities() {
  const o = useOpps();
  const configured = useStore((x) => !!x.health?.tinyfish_configured);
  const notify = useStore.getState().notify;
  const tags = o.tags ?? profileTags();
  const shown = useMemo(() => visibleOpps(o), [o.items, o.mode, o.paidOnly, o.offerOnly, o.source, o.sort]); // eslint-disable-line react-hooks/exhaustive-deps
  const running = o.phase === "running";
  const dirty = o.phase !== "idle" && tags.join("|").toLowerCase() !== o.searchedTags.join("|").toLowerCase();

  // The profile is already in hand, so the first visit starts the search.
  useEffect(() => {
    o.seedTags();
    if (useOpps.getState().phase === "idle" && configured) o.run();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [configured]);

  const exportCsv = async () => {
    if (!o.summary) return;
    try {
      const url = URL.createObjectURL(await api.opportunitiesCsv(o.summary.search_id));
      const a = document.createElement("a");
      a.href = url;
      a.download = "sidedoor-opportunities.csv";
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 10000);
      notify("Spreadsheet downloaded.", "ok");
    } catch (e) {
      notify(e instanceof ApiError ? e.message : "The server did not answer. Check that it is running, then try again.", "err");
    }
  };
  const missed = o.sources.filter((s) => s.state === "blocked" || s.state === "failed");

  return (
    <section className="op" aria-label="Internships and opportunities">
      <ViewHeader title="Opportunities">
        <button className="btn btn-default btn-sm" onClick={exportCsv} disabled={!o.summary || running} title="Download this list as a spreadsheet">
          <Download size={13} /> Export
        </button>
        {running ? (
          <button className="btn btn-default btn-sm" onClick={o.stop}>
            <Square size={11} fill="currentColor" /> Stop
          </button>
        ) : (
          <button className={`btn btn-sm ${dirty || o.phase === "idle" ? "btn-primary" : "btn-default"}`} onClick={() => o.run()} disabled={!tags.length}>
            {o.phase === "idle" ? <Search size={13} /> : <RotateCw size={13} />} {o.phase === "idle" ? "Find internships" : dirty ? "Search with these tags" : "Search again"}
          </button>
        )}
      </ViewHeader>
      <p className="op-lead">Read live by TinyFish for the tags below. Edit them and search again.</p>

      <div className="op-tags">
        <span className="op-tags-label">
          <Sparkles size={13} /> Your tags
        </span>
        <TagInput value={tags} onChange={(v) => o.setTags(v)} suggestions={TAG_IDEAS} placeholder="Add a skill or interest and press Enter" max={8} />
      </div>

      <div className="op-bar">
        <div className="op-sources">
          {o.sources.map((s) => (
            <button
              key={s.source}
              className={`op-src ${s.state} ${o.source === s.source ? "on" : ""}`}
              onClick={() => o.set({ source: o.source === s.source ? null : s.source })}
              disabled={s.state === "running" || !s.kept}
              title={s.reason ?? s.method}
            >
              <span className={`dot ${s.state === "running" ? "dot-accent pulse" : s.state === "ok" ? "dot-green" : s.state === "failed" || s.state === "blocked" ? "dot-red" : "dot-amber"}`} />
              {s.label}
              <i>{s.state === "running" ? "reading…" : s.state === "failed" || s.state === "blocked" ? s.state : s.kept}</i>
            </button>
          ))}
        </div>
        <span className="grow" />
        <Segmented
          value={o.mode}
          onChange={(v) => o.set({ mode: v })}
          label="Work mode"
          options={[
            { value: "any", label: "Any" },
            { value: "remote", label: "Remote" },
            { value: "on-site", label: "In office" },
          ]}
        />
        <label className="op-check">
          <input type="checkbox" checked={o.paidOnly} onChange={(e) => o.set({ paidOnly: e.target.checked })} /> Paid only
        </label>
        <label className="op-check">
          <input type="checkbox" checked={o.offerOnly} onChange={(e) => o.set({ offerOnly: e.target.checked })} /> Job offer possible
        </label>
        <select className="op-sort" value={o.sort} onChange={(e) => o.set({ sort: e.target.value as OppSort })} aria-label="Sort by">
          <option value="match">Most tags matched</option>
          <option value="stipend">Highest stipend</option>
          <option value="closing">Closing soonest</option>
        </select>
      </div>

      <div className="op-body">
        <Programmes />
        <h3 className="prog-h">Internships for your tags</h3>
        {o.error && o.items.length > 0 && (
          <div className="op-note err">
            <AlertTriangle size={13} /> {o.error}
          </div>
        )}
        {missed.length > 0 && (
          <div className="op-note" role="status">
            <AlertTriangle size={13} />
            <span>
              {missed.map((s) => (s.state === "blocked" ? `${s.label} blocked the read, and SideDoor does not work around a block.` : `${s.label} could not be read this time.`)).join(" ")} {missed.length > 1 ? "Their" : "Its"} roles are missing from this list.
            </span>
          </div>
        )}
        {o.summary && (
          <p className="op-summary">
            <b>{shown.length}</b> of {o.summary.shown} matches shown · {o.summary.paid} paid · {o.summary.remote} remote · {o.summary.job_offer} with a possible job offer ·{" "}
            {o.summary.found} listings read in {o.summary.duration_s}s
            {o.cost ? ` · ${o.cost.calls} TinyFish calls, $${o.cost.total_cost_usd.toFixed(2)}` : ""}
          </p>
        )}
        {shown.length > 0 && (
          <div className="op-grid">
            {shown.map((x) => (
              <Card key={x.id} o={x} />
            ))}
          </div>
        )}
        {running && (
          <div className="d-wait more">
            <span className="mini-spinner" />
            <div>
              <b>{o.items.length ? "More on the way" : "Reading internship listings live"}</b>
              <span>
                {o.sources.filter((s) => s.state !== "running").length} of {o.sources.length || 3} sources done · searching for {o.searchedTags.slice(0, 4).join(", ")}
              </span>
            </div>
          </div>
        )}
        {!running && shown.length === 0 && (
          <div className="d-empty">
            <div className="d-empty-icon">{o.phase === "error" ? <AlertTriangle size={20} /> : <GraduationCap size={20} />}</div>
            {o.phase === "error" ? (
              <>
                <b>The search could not finish</b>
                <p>{o.error}</p>
                <div className="d-empty-actions">
                  <button className="btn btn-primary btn-md" onClick={() => o.run()}>
                    <RotateCw size={13} /> Try again
                  </button>
                </div>
              </>
            ) : o.phase === "idle" ? (
              <>
                <b>Find internships that match your skills</b>
                <p>SideDoor reads Unstop, Internshala and company careers boards live and keeps only the roles that match your tags.</p>
                <div className="d-empty-actions">
                  <button className="btn btn-primary btn-md" onClick={() => o.run()} disabled={!tags.length}>
                    <Search size={13} /> Find internships
                  </button>
                </div>
              </>
            ) : o.items.length > 0 ? (
              <>
                <b>Nothing matches these filters</b>
                <p>Loosen a filter to see the {o.items.length} matches that were found.</p>
                <div className="d-empty-actions">
                  <button className="btn btn-default btn-md" onClick={() => o.set({ mode: "any", paidOnly: false, offerOnly: false, source: null })}>
                    Clear filters
                  </button>
                </div>
              </>
            ) : (
              <>
                <b>{missed.length ? "No matching roles in the sources that could be read" : "No open roles match these tags right now"}</b>
                <p>Try a broader tag such as “Web development” or “Data science”, then search again.</p>
              </>
            )}
          </div>
        )}
      </div>
    </section>
  );
}

const SOURCE_NAME: Record<string, string> = { unstop: "Unstop", internshala: "Internshala", careers: "Company careers" };

function Card({ o }: { o: Opportunity }) {
  const closing = o.days_left !== null && o.days_left !== undefined;
  const urgent = closing && (o.days_left as number) <= 3;
  const others = o.tags.filter((t) => !o.matched.some((m) => m.toLowerCase() === t.toLowerCase())).slice(0, 4);
  const offer = o.perks.find((p) => /job offer/i.test(p));
  return (
    <article className="oc">
      <header>
        <div className="oc-title">
          <h3 title={o.title}>{o.title}</h3>
          <p>
            <Building2 size={12} /> <span>{o.company ?? "Company not stated"}</span>
          </p>
        </div>
        <span className="oc-score" title={o.reasons.join("\n")}>
          {o.matched.length}
          <small>
            tag{o.matched.length === 1 ? "" : "s"} matched
          </small>
        </span>
      </header>
      <ul className="oc-facts">
        <li>
          <MapPin size={12} /> <span>{o.location ?? (o.work_mode === "remote" ? "Work from home" : "Location not stated")}</span>
          {o.work_mode !== "not stated" && o.work_mode !== "on-site" && <em>{o.work_mode}</em>}
        </li>
        <li className={o.paid === false ? "dim" : ""}>
          <Banknote size={12} /> <span>{o.stipend ?? "Stipend not stated"}</span>
          {o.duration && <em>{o.duration.toLowerCase()}</em>}
        </li>
        <li className={urgent ? "urgent" : ""}>
          <Clock size={12} />{" "}
          <span>
            {closing
              ? o.days_left === 0
                ? "Closes today"
                : `Closes in ${o.days_left} day${o.days_left === 1 ? "" : "s"} · ${fmtDate(o.deadline, false)}`
              : o.posted
                ? `Posted ${o.posted.toLowerCase()}`
                : "Open now"}
          </span>
        </li>
      </ul>
      <div className="oc-tags">
        {o.matched.map((t, i) => (
          <span key={`m-${i}-${t}`} className="hit">
            {t}
          </span>
        ))}
        {others.map((t, i) => (
          <span key={`${i}-${t}`}>{t}</span>
        ))}
      </div>
      {offer && <p className="oc-offer">{offer}</p>}
      <footer>
        <span className="oc-src">{SOURCE_NAME[o.source] ?? o.source}</span>
        <MarkButton size="sm" offer={() => draftFromOpp(o)} />
        <a className="btn btn-default btn-sm" href={o.url} target="_blank" rel="noreferrer">
          View and apply <ArrowUpRight size={13} />
        </a>
      </footer>
    </article>
  );
}
