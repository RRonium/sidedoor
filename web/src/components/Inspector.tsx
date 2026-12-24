import { useState } from "react";
import { AlertTriangle, Bookmark, BookmarkCheck, Building2, Camera, Columns3, ExternalLink, FileText, Quote, X } from "lucide-react";
import { useShallow } from "zustand/react/shallow";
import { progressText, useStore } from "../lib/store";
import { api } from "../lib/api";
import { daysLabel, deadlineLabel, ELIG_TONE, fmtDeadline, fmtRange, fmtTime, hostOf, SOURCE_LABEL, STATUS_TONE } from "../lib/format";
import { STAGES, useMine, type Stage } from "../lib/mine";
import { AddReminder } from "./GoogleCalendar";
import { Prep } from "./Prep";
import { Resizer } from "./Resizer";
import { Button, DoorMeter, Pill } from "./ui";

export function Inspector() {
  const e = useStore((x) => x.events.find((ev) => ev.id === x.selectedId));
  const s = useStore(
    useShallow((x) => ({
      searchId: x.searchId,
      phase: x.phase,
      provisional: x.provisional,
      receipts: !!x.health?.receipts_available,
      sources: x.sources,
      stage: x.stage,
    })),
  );
  const { searchId, phase } = s;
  const [shot, setShot] = useState<{ id: string; url?: string; err?: string; busy?: boolean } | null>(null);
  const [tab, setTab] = useState<"overview" | "prep">("overview");
  const mine = useMine((m) => (e ? m.saved[e.id] : undefined));
  const comparing = useMine((m) => !!e && m.compare.includes(e.id));
  const compareCount = useMine((m) => m.compare.length);
  const preview = phase === "running" || !!s.provisional;
  const bar = (
    <header className="pane-bar">
      <span className="pane-title">Details</span>
      <span className="grow" />
      <button className="icon-btn sm" onClick={() => useStore.getState().toggleInspector()} title="Hide details (⌘I)" aria-label="Hide details">
        <X size={14} />
      </button>
    </header>
  );

  if (!e) {
    return (
      <aside className="d-insp" aria-label="Event details">
        <Resizer target="insp" edge="left" label="Resize details" />
        {bar}
        <div className="d-empty">
          <div className="d-empty-icon">{phase === "running" ? <span className="mini-spinner" /> : <FileText size={20} />}</div>
          <b>{phase === "running" ? "Searching the live web" : "Select a hackathon"}</b>
          <p>{phase === "running" ? progressText(s) : "Details, the hiring evidence and where every fact came from show up here."}</p>
        </div>
      </aside>
    );
  }
  const reg = e.registration_url || e.event_url;
  const takeShot = async () => {
    if (!searchId) return;
    setShot({ id: e.id, busy: true });
    try {
      const r = await api.receipt(searchId, e.id);
      setShot({ id: e.id, url: r.url });
    } catch (err) {
      setShot({ id: e.id, err: (err as Error).message });
    }
  };
  const d = daysLabel(e.days_left);
  const facts: [string, string][] = [
    [deadlineLabel(e), fmtDeadline(e)],
    ["Event dates", fmtRange(e)],
    ["Mode", e.mode],
    ["Venue", e.venue || "not stated"],
    ["Team size", e.team_size || "not stated"],
    ["Fee", e.fee || "not stated"],
    ["Prize pool", e.prize_pool || "not stated"],
    ["Registered so far", e.register_count ? e.register_count.toLocaleString("en-IN") : "not stated"],
    ["Organiser", e.organiser || "not stated"],
    ["Themes", e.themes.length ? e.themes.slice(0, 6).join(", ") : "not stated"],
  ];
  const unknown = (v: string) => v.includes("not stated");

  return (
    <aside className="d-insp" aria-label="Event details">
      <Resizer target="insp" edge="left" label="Resize details" />
      {bar}
      <div className="d-insp-scroll" key={e.id}>
        <header className="i-head">
          <div className="i-title">
            <h2>{e.event_name}</h2>
          </div>
          <p className="i-sub">{[e.organiser, e.type, e.sources.map((x) => SOURCE_LABEL[x] ?? x).join(", ")].filter(Boolean).join(" · ")}</p>
          <div className="i-pills">
            {preview && e.status === "unverified" ? (
              <Pill tone="amber">checking link</Pill>
            ) : (
              <Pill tone={STATUS_TONE[e.status]}>{e.status === "open" ? "checked open" : e.status}</Pill>
            )}
            <Pill tone={ELIG_TONE[e.eligibility_label]}>{e.eligibility_label}</Pill>
            {e.registration_deadline && e.days_left !== null && e.days_left !== undefined && <Pill tone={d.tone === "green" ? "muted" : d.tone}>{e.days_left === 0 ? `${deadlineLabel(e)} today` : d.text}</Pill>}
            {e.themes.slice(0, 2).map((t, i) => (
              <Pill key={`${i}-${t}`}>{t}</Pill>
            ))}
          </div>
          <div className="i-actions">
            <a className="btn btn-primary btn-md" href={reg} target="_blank" rel="noreferrer">
              Open registration page <ExternalLink size={13} />
            </a>
            {s.receipts && !preview && (
              <Button onClick={takeShot} disabled={shot?.busy} title="Take a screenshot receipt with TinyBrowser (about $0.002)">
                <Camera size={13} /> {shot?.busy && shot.id === e.id ? "Capturing…" : "Screenshot"}
              </Button>
            )}
            <button className={"btn btn-default btn-md" + (mine ? " on" : "")} onClick={() => useMine.getState().toggleSave(e)} aria-pressed={!!mine} title={mine ? "Remove from My hackathons" : "Keep this in My hackathons, in this browser"}>
              {mine ? <BookmarkCheck size={13} /> : <Bookmark size={13} />} {mine ? "Saved" : "Save"}
            </button>
            <button className={"btn btn-default btn-md" + (comparing ? " on" : "")} onClick={() => useMine.getState().toggleCompare(e.id)} aria-pressed={comparing} title={comparing ? "Remove from the comparison" : "Put this side by side with up to two others"}>
              <Columns3 size={13} /> {comparing ? "Comparing" : "Compare"}
            </button>
            {compareCount >= 2 && (
              <button className="link-btn" onClick={() => useStore.getState().setView("compare")}>
                See the {compareCount} side by side
              </button>
            )}
            {mine && (
              <select className="i-stage" value={mine.stage} onChange={(ev) => useMine.getState().setStage(e.id, ev.target.value as Stage)} aria-label="Where you are with this hackathon">
                {STAGES.map((st) => (
                  <option key={st.id} value={st.id}>
                    {st.label}
                  </option>
                ))}
              </select>
            )}
            {!preview && searchId && <AddReminder key={e.id} item={{ kind: "hackathon", id: e.id, searchId }} />}
          </div>
          <p className="i-note">SideDoor never registers for you. Confirm on the official page before you register.</p>
          {shot?.id === e.id && shot.url && <img className="i-shot" src={shot.url} alt={`Screenshot of ${hostOf(reg)}`} />}
          {shot?.id === e.id && shot.err && <p className="i-err">{shot.err}</p>}
          <div className="segmented i-tabs" role="tablist" aria-label="Details">
            <button role="tab" aria-selected={tab === "overview"} className={tab === "overview" ? "on" : ""} onClick={() => setTab("overview")}>
              Overview
            </button>
            <button role="tab" aria-selected={tab === "prep"} className={tab === "prep" ? "on" : ""} onClick={() => setTab("prep")}>
              Prep brief
            </button>
          </div>
        </header>

        {tab === "prep" ? (
          <Prep event={e} searchId={searchId} ready={!preview} />
        ) : (
          <>

        <section className="i-sec">
          <h3>
            Door Strength
            <DoorMeter level={e.door.level} />
            <em>{e.door.label}</em>
          </h3>
          {e.door.quote ? (
            <blockquote className="i-quote">
              <Quote size={13} />
              <div>
                <p>{e.door.quote}</p>
                {e.door.source_url && (
                  <a href={e.door.source_url} target="_blank" rel="noreferrer">
                    {hostOf(e.door.source_url)} ↗
                  </a>
                )}
              </div>
            </blockquote>
          ) : (
            <p className="i-muted">No line on any source mentions an internship, a pre-placement offer or a job.</p>
          )}
          {e.bait_flags.length > 0 && (
            <ul className="i-bait">
              {e.bait_flags.map((f, i) => (
                <li key={`${i}-${f}`}>
                  <AlertTriangle size={12} /> <span>{f}</span>
                </li>
              ))}
            </ul>
          )}
          {(e.door.sponsors ?? []).map((sp, si) => (
            <div className="i-sponsor" key={`${si}-${sp.name}`}>
              <div className="i-sponsor-head">
                <Building2 size={13} /> <b>{sp.name}</b>
                {sp.open_intern_roles !== null && sp.open_intern_roles !== undefined && (
                  <Pill tone={sp.open_intern_roles ? "green" : "muted"}>
                    {sp.open_intern_roles} intern role{sp.open_intern_roles === 1 ? "" : "s"} open
                  </Pill>
                )}
              </div>
              {sp.note && <p className="i-muted">{sp.note}</p>}
              {(sp.matched_roles ?? []).slice(0, 4).map((r, ri) => (
                <a key={`${ri}-${r.url ?? r.title}`} className="i-role" href={r.url ?? sp.careers_url ?? undefined} target="_blank" rel="noreferrer">
                  <span>{r.title}</span>
                  {r.match && r.match.length > 0 && <Pill tone="accent">matches {r.match.join(", ")}</Pill>}
                </a>
              ))}
            </div>
          ))}
        </section>

        <section className="i-sec">
          <h3>Key facts</h3>
          <dl className="i-facts">
            {facts.map(([k, v]) => (
              <div key={k}>
                <dt>{k}</dt>
                <dd className={unknown(v) ? "dim" : ""}>{v}</dd>
              </div>
            ))}
          </dl>
          {e.prize_lines.length > 0 && (
            <>
              <h4>Prizes, as listed</h4>
              <ul className="i-list">
                {e.prize_lines.slice(0, 5).map((p, i) => (
                  <li key={`${i}-${p}`}>{p}</li>
                ))}
              </ul>
            </>
          )}
        </section>

        <section className="i-sec">
          <h3>
            Eligibility <Pill tone={ELIG_TONE[e.eligibility_label]}>{e.eligibility_label}</Pill>
          </h3>
          <p>{e.eligibility_reason}</p>
          {e.eligibility_text && <p className="i-quoted">“{e.eligibility_text}”</p>}
        </section>

        <section className="i-sec">
          <h3>
            Why it is listed here
            <em className="num">
              #{e.fit.order_all} of all{e.fit.order_hired ? ` · #${e.fit.order_hired} in Get hired` : ""}
            </em>
          </h3>
          <ul className="i-list">
            {(e.fit.reasons ?? []).map((r, i) => (
              <li key={`${i}-${r}`}>{r}</li>
            ))}
          </ul>
          <p className="i-muted">
            There is no score: the list follows one plain rule, built from these facts.{" "}
            <button className="link-btn" onClick={() => useStore.getState().setPanel("order")}>
              How the order works
            </button>
          </p>
        </section>

        <details className="i-sec i-receipts">
          <summary>
            <h3>Receipts</h3>
            <em>{preview ? "ready when the search finishes" : `${e.receipts.length} · where every fact came from`}</em>
          </summary>
          <ul>
            {e.receipts.map((r, i) => (
              <li key={`${r.field}-${i}`}>
                <div className="r-top">
                  <span className={`r-method m-${r.method}`}>{r.method}</span>
                  <b>{r.field.replace(/_/g, " ")}</b>
                  <span className="r-time">{fmtTime(r.at)}</span>
                </div>
                {r.snippet && <p>{r.snippet}</p>}
                <a href={r.url} target="_blank" rel="noreferrer">
                  {hostOf(r.url)} ↗
                </a>
              </li>
            ))}
          </ul>
          <p className="i-muted">
            Found on {e.sources.map((x) => SOURCE_LABEL[x] ?? x).join(", ")} · retrieved {fmtTime(e.retrieved_at)} IST
          </p>
        </details>
          </>
        )}
      </div>
    </aside>
  );
}
