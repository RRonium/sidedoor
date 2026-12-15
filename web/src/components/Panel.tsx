import { useEffect, useRef, useState } from "react";
import { ArrowLeft, CheckCircle2, CircleDashed, ExternalLink, Eye, XCircle } from "lucide-react";
import { useShallow } from "zustand/react/shallow";
import { useStore } from "../lib/store";
import { api } from "../lib/api";
import { SOURCE_LABEL, usd } from "../lib/format";
import type { PanelTab } from "../lib/store";
import type { OrderStep } from "../lib/types";
import { ViewHeader } from "./Header";
import { DoorMeter, Empty, Pill } from "./ui";

const TABS: { key: PanelTab; label: string }[] = [
  { key: "agents", label: "Agent wall" },
  { key: "output", label: "Output" },
  { key: "tinyfish", label: "TinyFish" },
  { key: "prove", label: "Prove it" },
  { key: "order", label: "How the order works" },
];

const PAGE_TITLE: Record<PanelTab, string> = { agents: "Live activity", output: "Live activity", tinyfish: "TinyFish usage", prove: "Prove it", order: "How the order works" };

/** The evidence pages: what TinyFish is doing, what it cost, the acceptance checks, the order. */
export function Panel() {
  const { panelTab, logs, agents } = useStore(useShallow((s) => ({ panelTab: s.panelTab, logs: s.logs.length, agents: Object.keys(s.tiles).length })));
  const setPanel = useStore.getState().setPanel;
  const activity = panelTab === "agents" || panelTab === "output";
  return (
    <section className="page" aria-label={PAGE_TITLE[panelTab]}>
      <ViewHeader title={PAGE_TITLE[panelTab]}>
        <button className="btn btn-quiet btn-sm" onClick={() => setPanel(null)}>
          <ArrowLeft size={13} /> Back to the list
        </button>
      </ViewHeader>
      {activity && (
        <div className="panel-tabs" role="tablist">
          {TABS.filter((t) => t.key === "agents" || t.key === "output").map((t) => (
            <button key={t.key} role="tab" aria-selected={panelTab === t.key} className={panelTab === t.key ? "on" : ""} onClick={() => setPanel(t.key)}>
              {t.label}
              {t.key === "output" && logs > 0 && <span className="tab-count">{logs}</span>}
              {t.key === "agents" && agents > 0 && <span className="tab-count">{agents}</span>}
            </button>
          ))}
        </div>
      )}
      <div className="panel-body">
        {panelTab === "agents" && <AgentWall />}
        {panelTab === "output" && <Output />}
        {panelTab === "tinyfish" && <TinyFishPanel />}
        {panelTab === "prove" && <ProveIt />}
        {panelTab === "order" && <OrderPanel />}
      </div>
    </section>
  );
}

function Steps({ title, steps }: { title: string; steps: OrderStep[] }) {
  return (
    <div className="sc-part">
      <div className="sc-part-head">
        <b>{title}</b>
        <span>compared in this order</span>
      </div>
      <ol className="sc-steps">
        {steps.map((st, i) => (
          <li key={st.rule}>
            <i>{i + 1}</i>
            <div>
              <b>{st.rule}</b>
              <span>{st.detail}</span>
            </div>
          </li>
        ))}
      </ol>
    </div>
  );
}

/** How the list is ordered, in the server's own words (GET /api/ordering). There is no score. */
function OrderPanel() {
  const how = useStore((s) => s.ordering);
  if (!how) return <Empty title="The ordering rules could not be loaded">Check that the API is running, then reload the page.</Empty>;
  return (
    <div className="sc">
      <section className="sc-col">
        <h3>How the list is ordered</h3>
        <p className="sc-tip">{how.summary}</p>
        <p>{how.sorting}</p>
        <h4>What this cannot tell you</h4>
        <ul className="sc-limits">
          {how.limits.map((l) => (
            <li key={l}>{l}</li>
          ))}
        </ul>
      </section>
      <section className="sc-col">
        <h3>The default order</h3>
        <Steps title={how.all.title} steps={how.all.steps} />
        <Steps title={how.hired.title} steps={how.hired.steps} />
      </section>
      <section className="sc-col">
        <h3>Door Strength</h3>
        <p>{how.door.summary}</p>
        <table className="sc-levels">
          <tbody>
            {how.door.levels.map((l) => (
              <tr key={l.level}>
                <td>
                  <DoorMeter level={l.level} size="sm" />
                </td>
                <td>
                  <b>
                    {l.level} · {l.label}
                  </b>
                  <span>{l.earned_by}</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <h3>Eligibility</h3>
        <p>{how.eligibility.summary}</p>
        <table className="sc-levels">
          <tbody>
            {how.eligibility.labels.map((l) => (
              <tr key={l.label}>
                <td colSpan={2}>
                  <b>{l.label}</b>
                  <span>{l.when}</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}

function AgentWall() {
  const { sources, sourceOrder, tiles, phase } = useStore(useShallow((s) => ({ sources: s.sources, sourceOrder: s.sourceOrder, tiles: s.tiles, phase: s.phase })));
  const agentTiles = Object.values(tiles);
  if (!sourceOrder.length) return <Empty title={phase === "running" ? "Starting the sources…" : "The agent wall lights up when a search starts"} />;
  return (
    <div className="w-wall">
      {agentTiles.map((t) => {
        const live = t.status === "running";
        return (
          <div key={t.key} className={`w-agent ${t.status}`}>
            <div className="w-head">
              <span className={`dot ${live ? "dot-accent pulse" : t.status === "done" ? "dot-green" : "dot-red"}`} />
              <b title={t.label}>{t.label}</b>
              <Pill tone="accent">TinyAgent{t.stealth ? " · stealth" : ""}</Pill>
              {t.streaming_url && live && (
                <a href={t.streaming_url} target="_blank" rel="noreferrer" className="icon-btn sm" title="Open the live browser in a new tab">
                  <ExternalLink size={12} />
                </a>
              )}
            </div>
            {live ? (
              <div className="w-live">
                {t.streaming_url ? (
                  <iframe src={t.streaming_url} title={`Live browser: ${t.label}`} sandbox="allow-scripts allow-same-origin" />
                ) : (
                  <div className="w-live-wait">
                    <Eye size={15} /> Waiting for the live browser…
                  </div>
                )}
              </div>
            ) : (
              <div className={`w-done ${t.status}`}>
                {t.status === "done" ? <CheckCircle2 size={14} /> : <XCircle size={14} />}
                {t.status === "done" ? "Finished" : "Did not finish"}
                {t.steps !== undefined && <span className="mono"> · {t.steps} steps · {t.duration_s}s</span>}
              </div>
            )}
            <ol className="w-ticker">
              {t.progress.slice(live ? -3 : -2).map((p, i) => (
                <li key={`${i}-${p}`}>{p}</li>
              ))}
            </ol>
          </div>
        );
      })}
      <div className="w-sources">
        {sourceOrder.map((s) => {
          const r = sources[s];
          const waiting = r.state === "running" || r.state === "queued";
          const tone = r.state === "ok" ? "green" : r.state === "partial" ? "amber" : waiting ? (r.state === "running" ? "accent" : "muted") : "red";
          const free = !waiting && r.state !== "failed" && r.state !== "blocked" && !!r.method && !r.method.includes("agent");
          return (
            <div key={s} className={`w-src ${r.state}`} title={r.reason ?? undefined}>
              <div className="w-src-top">
                <span className={`dot dot-${tone} ${r.state === "running" ? "pulse" : ""}`} />
                <b>{SOURCE_LABEL[s] ?? s}</b>
                <span className="w-src-n">{waiting ? "" : r.events}</span>
              </div>
              <div className="w-src-sub">
                {r.state === "running" ? "reading the live web…" : r.state === "queued" ? "queued" : r.state === "failed" || r.state === "blocked" ? `${r.state}${r.reason ? ` · ${r.reason}` : ""}` : r.method}
              </div>
              <div className="w-src-foot">
                {free && <span className="w-free">free</span>}
                {!waiting && r.method?.includes("agent") && <span className="w-paid">agent</span>}
                {r.duration_s ? <span className="mono">{r.duration_s}s</span> : null}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function Output() {
  const logs = useStore((s) => s.logs);
  const box = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  // Follow new lines only while the reader is at the bottom; never scroll anything but this box.
  useEffect(() => {
    if (box.current && stick.current) box.current.scrollTop = box.current.scrollHeight;
  }, [logs.length]);
  return (
    <div
      className="output mono"
      ref={box}
      onScroll={(e) => {
        const el = e.currentTarget;
        stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
      }}
    >
      {logs.length === 0 && <div className="log info"><span className="log-x">Every step of a search is logged here.</span></div>}
      {logs.map((l, i) => (
        <div key={i} className={`log ${l.tone}`}>
          <span className="log-t">{l.t}</span>
          <span className="log-k">{l.kind}</span>
          <span className="log-x">{l.text}</span>
        </div>
      ))}
    </div>
  );
}

function TinyFishPanel() {
  const { ledger, health } = useStore(useShallow((s) => ({ ledger: s.ledger, health: s.health })));
  const [playbooks, setPlaybooks] = useState<{ domain: string; tier: string; successes: number; failures: number }[]>([]);
  useEffect(() => {
    api.playbooks().then((p) => setPlaybooks(p.playbooks)).catch(() => undefined);
  }, [ledger]);
  const rows = Object.entries(ledger?.products ?? {});
  return (
    <div className="tf-grid">
      <div className="tf-card">
        <div className="tf-stat">
          <span>Estimated spend this search</span>
          <b>{usd(ledger?.total_cost_usd)}</b>
        </div>
        <div className="tf-stat">
          <span>Reads done with free tools</span>
          <b>{ledger?.free_share !== null && ledger?.free_share !== undefined ? `${Math.round(ledger.free_share * 100)}%` : "—"}</b>
        </div>
        <div className="tf-stat">
          <span>Reads reused from this session (15 min)</span>
          <b>{ledger?.cache_hits ?? 0}</b>
        </div>
        <div className="tf-stat">
          <span>Agent runs at a time</span>
          <b>{health?.agent_concurrency ?? "—"}</b>
        </div>
      </div>
      <table className="tf-table">
        <thead>
          <tr>
            <th>Product</th>
            <th className="r">Calls</th>
            <th className="r">Units</th>
            <th className="r">Failed</th>
            <th className="r">Est. cost</th>
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 && (
            <tr>
              <td colSpan={5} className="muted">
                No calls yet
              </td>
            </tr>
          )}
          {rows.map(([k, v]) => (
            <tr key={k}>
              <td>{k === "cache" ? "Session cache" : `Tiny${k[0].toUpperCase()}${k.slice(1)}`}</td>
              <td className="r mono">{v.calls}</td>
              <td className="r mono">{Math.round(v.units * 100) / 100}</td>
              <td className="r mono">{v.failed}</td>
              <td className="r mono">{usd(v.cost_usd)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="tf-card">
        <div className="tf-title">Playbooks: what the ladder learned</div>
        {playbooks.length === 0 && <p className="muted small">After the first search, each domain remembers the cheapest tier that worked.</p>}
        <ul className="playbooks">
          {playbooks.map((p) => (
            <li key={p.domain}>
              <span className="mono">{p.domain}</span>
              <Pill tone={p.tier === "fetch" ? "green" : "accent"}>{p.tier}</Pill>
              <span className="muted small">
                {p.successes} ok · {p.failures} failed
              </span>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

function ProveIt() {
  const { checks, proving, searchId, phase } = useStore(useShallow((s) => ({ checks: s.checks, proving: s.proving, searchId: s.searchId, phase: s.phase })));
  const proveIt = useStore.getState().proveIt;
  if (!checks.length && !proving)
    return (
      <Empty title="Run the bounty's acceptance checks live">
        <button className="btn btn-primary btn-md" onClick={proveIt} disabled={!searchId || phase === "running"}>
          Prove it
        </button>
      </Empty>
    );
  return (
    <ul className="checks">
      {checks.map((c) => (
        <li key={c.key} className={c.ok ? "ok" : "bad"}>
          {c.ok ? <CheckCircle2 size={15} /> : <XCircle size={15} />}
          <div>
            <b>{c.title}</b>
            <p>{c.detail}</p>
          </div>
        </li>
      ))}
      {proving && (
        <li className="pending">
          <CircleDashed size={15} className="spin" /> <div>Running the next check live…</div>
        </li>
      )}
    </ul>
  );
}
