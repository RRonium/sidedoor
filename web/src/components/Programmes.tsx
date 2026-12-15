import { useEffect, useState } from "react";
import { ArrowUpRight } from "lucide-react";
import { api, ApiError } from "../lib/api";
import { fmtDate, fmtTime } from "../lib/format";
import type { ProgrammesAnswer } from "../lib/types";

/** Open-source programmes, each read from its own page: the page's first descriptive sentence and,
 *  where the page has a dated timeline, its milestones in the page's own words. */
export function Programmes() {
  const [state, setState] = useState<{ data?: ProgrammesAnswer; error?: string }>({});
  useEffect(() => {
    let on = true;
    api
      .programmes()
      .then((data) => on && setState({ data }))
      .catch((err) => on && setState({ error: err instanceof ApiError ? err.message : "The server did not answer." }));
    return () => {
      on = false;
    };
  }, []);
  return (
    <section className="prog" aria-label="Open-source programmes">
      <h3>Open-source programmes</h3>
      {state.error ? (
        <p className="i-err">{state.error}</p>
      ) : !state.data ? (
        <p className="pb-wait">
          <span className="mini-spinner" /> Reading each programme's page…
        </p>
      ) : (
        <>
          <div className="prog-grid">
            {state.data.programmes.map((p) => (
              <article className="oc prog-card" key={p.id}>
                <header>
                  <div className="oc-title">
                    <h3>{p.name}</h3>
                  </div>
                </header>
                {p.error ? (
                  <p className="i-err">TinyFish could not read this page just now ({p.error}).</p>
                ) : (
                  <>
                    {p.about && <p className="prog-about">“{p.about}”</p>}
                    {p.next ? (
                      <dl className="prog-next">
                        <dt>Next on its timeline</dt>
                        <dd>
                          <b>{p.next.when}</b> ({fmtDate(p.next.date)})
                        </dd>
                        <dd>{p.next.what}</dd>
                      </dl>
                    ) : (
                      <p className="i-muted">{p.timeline.length ? "Every date on its timeline has passed." : "This page states no dates. Open it for the current round."}</p>
                    )}
                    {p.timeline.length > 0 && (
                      <details className="prog-all">
                        <summary>All {p.timeline.length} dates on the page</summary>
                        <ul>
                          {p.timeline.map((m, i) => (
                            <li key={i}>
                              <b>{m.when}</b> {m.what}
                            </li>
                          ))}
                        </ul>
                      </details>
                    )}
                  </>
                )}
                <footer>
                  <span className="oc-src">its own page</span>
                  <a className="btn btn-default btn-sm" href={p.url} target="_blank" rel="noreferrer">
                    Open the page <ArrowUpRight size={12} />
                  </a>
                </footer>
              </article>
            ))}
          </div>
          <p className="i-muted">
            Read through TinyFish at {fmtTime(state.data.read_at)}. These are the pages' own words and dates; confirm on each page before you plan around them.
          </p>
        </>
      )}
    </section>
  );
}
