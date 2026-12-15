import { useEffect } from "react";
import { ArrowUpRight, Copy, RotateCw, Trophy } from "lucide-react";
import { useMine } from "../lib/mine";
import { useStore } from "../lib/store";
import { fmtTime, hostOf } from "../lib/format";
import type { HackEvent, PrepBrief, PrepSection } from "../lib/types";

/** What the event's own page says about what to build, how it is judged, how it runs and what to
 *  submit, and earlier editions on Devpost. Every line is the organiser's wording, not SideDoor's. */
export function Prep({ event, searchId, ready }: { event: HackEvent; searchId: string | null; ready: boolean }) {
  const key = `${searchId}:${event.id}`;
  const brief = useMine((m) => m.briefs[key]);
  const load = useMine.getState().loadBrief;

  useEffect(() => {
    if (searchId && ready) void load(searchId, event.id);
  }, [searchId, event.id, ready, load]);

  if (!searchId || !ready)
    return (
      <section className="i-sec">
        <p className="i-muted">The prep brief is ready when the search finishes.</p>
      </section>
    );
  if (!brief || brief.state === "loading")
    return (
      <section className="i-sec pb-wait" aria-busy="true">
        <span className="mini-spinner" /> Reading what the page says, and looking for earlier editions…
      </section>
    );
  if (brief.state === "error")
    return (
      <section className="i-sec">
        <p className="i-err">{brief.error}</p>
        <button className="btn btn-sm" onClick={() => void load(searchId, event.id, true)}>
          <RotateCw size={12} /> Try again
        </button>
      </section>
    );
  return <Brief brief={brief.data} event={event} retry={() => void load(searchId, event.id, true)} />;
}

/** The brief as plain text for a team chat: the same lines, their source and when it was read. */
export function briefText(brief: PrepBrief, event: HackEvent): string {
  const out = [`${event.event_name}: prep brief`, `From ${brief.page.url} (read ${fmtTime(brief.page.at)} IST, via SideDoor). The organiser's own words.`];
  for (const sec of brief.sections) {
    out.push("", sec.title.toUpperCase());
    for (const it of sec.items) out.push(it.sub ? `\n${it.text}` : `- ${it.text}`);
    if (sec.truncated) out.push("(the page has more under this heading)");
  }
  if (brief.not_stated.length) out.push("", `No heading found on the page for: ${brief.not_stated.join(", ").toLowerCase()}.`);
  if (brief.past.editions.length) {
    out.push("", "EARLIER EDITIONS ON DEVPOST");
    for (const p of brief.past.editions) out.push(`- ${p.title}${p.dates ? ` (${p.dates})` : ""}${p.winners_announced ? ", winners announced" : ""}: ${p.gallery_url ?? p.url}`);
  }
  out.push("", "Confirm on the official page before you rely on any of this.");
  return out.join("\n");
}

async function copyBrief(brief: PrepBrief, event: HackEvent) {
  const notify = useStore.getState().notify;
  try {
    await navigator.clipboard.writeText(briefText(brief, event));
    notify("Prep brief copied. Paste it in your team chat.", "ok");
  } catch {
    notify("This browser did not allow copying. Select the text and copy it by hand.", "err");
  }
}

function Brief({ brief, event, retry }: { brief: PrepBrief; event: HackEvent; retry: () => void }) {
  const { page, sections, not_stated, past } = brief;
  const host = hostOf(page.url);
  return (
    <>
      <section className="i-sec pb-source">
        {page.read === "failed" ? (
          <>
            <p className="i-err">TinyFish could not read {host} just now ({page.error}). Nothing is shown in its place.</p>
            <button className="btn btn-sm" onClick={retry}>
              <RotateCw size={12} /> Try again
            </button>
          </>
        ) : (
          <p className="i-muted">
            In the organiser's own words, from{" "}
            <a href={page.url} target="_blank" rel="noreferrer">
              {host}
            </a>
            , read {page.read === "search" ? "during this search" : "just now"} at {fmtTime(page.at)}. SideDoor copies the lines under the page's
            own headings; it does not summarise or add to them.
          </p>
        )}
        {(sections.length > 0 || past.editions.length > 0) && (
          <button className="btn btn-sm" onClick={() => void copyBrief(brief, event)} title="Copy the brief as plain text for your team">
            <Copy size={12} /> Copy for my team
          </button>
        )}
      </section>

      {sections.map((sec) => (
        <Section key={sec.key} sec={sec} eventId={event.id} url={page.url} />
      ))}

      {page.read !== "failed" && not_stated.length > 0 && (
        <section className="i-sec">
          <h3>Not found on the page</h3>
          <p className="pb-none">
            No heading was found for: <b>{not_stated.join(", ").toLowerCase()}</b>. The organiser may word it differently, publish it later, or
            show it only after you register. Open the page to check.
          </p>
        </section>
      )}

      <section className="i-sec">
        <h3>
          <Trophy size={12} /> What won before <em>{past.source}</em>
        </h3>
        {past.error ? (
          <>
            <p className="i-err">Devpost's search could not be read just now ({past.error}).</p>
            <button className="btn btn-sm" onClick={retry}>
              <RotateCw size={12} /> Try again
            </button>
          </>
        ) : past.editions.length === 0 ? (
          <p className="pb-none">
            {past.searched.length
              ? "Devpost lists no ended hackathon with this name or by this organiser. That says nothing about editions held elsewhere."
              : "This name has nothing distinctive to search Devpost for."}
          </p>
        ) : (
          <ul className="pb-past">
            {past.editions.map((p) => (
              <li key={p.url}>
                <div className="pb-past-top">
                  <a href={p.url} target="_blank" rel="noreferrer">
                    {p.title}
                  </a>
                  <span className="tagp">{p.relation}</span>
                </div>
                <p>{[p.dates, p.organiser, p.registrations !== null ? `${p.registrations.toLocaleString("en-IN")} registered` : null, p.prize ? `${p.prize} in prizes` : null].filter(Boolean).join(" · ")}</p>
                {p.winners && p.winners.length > 0 && (
                  <div className="pb-winners">
                    <span>Projects Devpost marks as winners</span>
                    <ul>
                      {p.winners.map((w) => (
                        <li key={w.url}>
                          <a href={w.url} target="_blank" rel="noreferrer">
                            {w.title}
                          </a>
                          {w.tagline && <p>{w.tagline}</p>}
                        </li>
                      ))}
                    </ul>
                    {p.winners_more && <p>The gallery has more winners than are listed here.</p>}
                  </div>
                )}
                {p.winners_error && <p className="i-err">The gallery could not be read just now ({p.winners_error}).</p>}
                {p.gallery_url && (
                  <a className="pb-gallery" href={p.gallery_url} target="_blank" rel="noreferrer">
                    {p.winners_announced ? "Winners announced. See the projects that won" : "See the submitted projects (winners not marked by Devpost)"} <ArrowUpRight size={12} />
                  </a>
                )}
              </li>
            ))}
          </ul>
        )}
        <p className="i-muted">Only Devpost is searched for earlier editions. Counts and prizes are as Devpost states them.</p>
      </section>
    </>
  );
}

function Section({ sec, eventId, url }: { sec: PrepSection; eventId: string; url: string }) {
  const ticks = useMine((m) => m.ticks[eventId]);
  const tickable = sec.key === "submission";
  return (
    <section className="i-sec pb-sec" data-key={sec.key}>
      <h3>
        {sec.title} {sec.heading.toLowerCase() !== sec.title.toLowerCase() && <em>on the page: “{sec.heading}”</em>}
      </h3>
      <ul className={tickable ? "pb-items pb-ticks" : "pb-items"}>
        {sec.items.map((it, i) =>
          it.sub ? (
            <li key={i} className="pb-sub">
              {it.text}
            </li>
          ) : tickable ? (
            <li key={i}>
              <label>
                <input type="checkbox" className="tick" checked={!!ticks?.includes(it.text)} onChange={() => useMine.getState().toggleTick(eventId, it.text)} />
                <span>{it.text}</span>
              </label>
            </li>
          ) : (
            <li key={i}>{it.text}</li>
          ),
        )}
      </ul>
      {sec.truncated && (
        <a className="pb-gallery" href={url} target="_blank" rel="noreferrer">
          The page has more under this heading <ArrowUpRight size={12} />
        </a>
      )}
      {tickable && <p className="i-muted">Ticks are yours, kept in this browser.</p>}
    </section>
  );
}
