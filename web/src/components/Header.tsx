import { useEffect, useRef, useState, type ReactNode } from "react";
import type { Tone } from "../scene/worlds";
import { useStore } from "../lib/store";

/** One plain line under each chapter title. */
const LEADS: Record<string, string> = {
  "All hackathons": "Every hackathon this search found for you, ordered by facts you can read.",
  "Get hired": "Hackathons and hiring challenges where a page mentions a path to a job.",
  Calendar: "Event days and registration deadlines, month by month.",
  Opportunities: "Internships matched to your tags, and open-source programmes.",
  "My hackathons": "What you saved, where you are with each, and what closes next.",
  Insights: "Counts over this search. Nothing is weighted or scored.",
  Compare: "Stated facts side by side. No winner is picked.",
  "Live activity": "What TinyFish is reading, and what each source answered.",
  "TinyFish usage": "Every call made, and what it is estimated to cost.",
  "Prove it": "Acceptance checks, run live against this search.",
  "How the order works": "One plain rule. There is no score.",
};

/** The place behind each chapter. */
const PLACE: Record<string, Tone> = {
  "All hackathons": "all",
  "Get hired": "hired",
  Calendar: "calendar",
  Opportunities: "opps",
  "My hackathons": "mine",
  Insights: "insights",
  Compare: "compare",
};

/** The top of every page: a large title standing in the chapter's own place, then that page's
 *  toolbar, which stays at the top once the title has gone. */
export function ViewHeader({ title, count, note, children }: { title: string; count?: number | null; note?: ReactNode; children?: ReactNode }) {
  const bar = useRef<HTMLDivElement>(null);
  const [stuck, setStuck] = useState(false);

  useEffect(() => {
    const check = () => bar.current && setStuck(bar.current.getBoundingClientRect().top <= 51);
    check();
    window.addEventListener("scroll", check, { passive: true });
    return () => window.removeEventListener("scroll", check);
  }, []);

  return (
    <>
      <header className="ch-hero" data-scene={PLACE[title] ?? "evidence"}>
        {/* keyed by the title so a new chapter comes in fresh */}
        <div className="ch-in" key={title}>
          <div data-shade>
            <div className="ch-title">
              <h1 className="vh-title">{title}</h1>
              {count !== null && count !== undefined && <span className="vh-count">{count}</span>}
            </div>
            {LEADS[title] && <p className="ch-lead">{LEADS[title]}</p>}
          </div>
        </div>
      </header>
      <div data-calm />
      <div className={`vh${stuck ? " stuck" : ""}`} ref={bar}>
        <div className="vh-in">
          <span className="vh-name" aria-hidden>
            {title}
          </span>
          {note}
          <div className="vh-actions">{children}</div>
        </div>
      </div>
    </>
  );
}

const ORDER = ["All hackathons", "Get hired", "Calendar", "Opportunities", "My hackathons", "Insights"];

/** The foot of every chapter: the next one's place comes up from below, with its name to go there. */
export function NextChapter({ after }: { after: string }) {
  const next = ORDER[(ORDER.indexOf(after) + 1) % ORDER.length];
  const go = () => {
    const s = useStore.getState();
    s.setPanel(null);
    if (next === "All hackathons" || next === "Get hired") {
      s.setView("radar");
      s.setLane(next === "Get hired" ? "hired" : "all");
    } else s.setView(({ Calendar: "calendar", Opportunities: "opps", "My hackathons": "mine", Insights: "insights" } as const)[next as "Calendar"]);
  };
  return (
    <div className="nx" data-scene={PLACE[next]}>
      <button className="nx-go" onClick={go} aria-label={`Next chapter: ${next}`} data-shade>
        <span className="nx-title">{next}</span>
        <span className="ch-lead">{LEADS[next]}</span>
      </button>
    </div>
  );
}

/** A button that opens a small panel beneath it. Closes on Escape or a click outside. */
export function Menu({ label, icon, badge, title, align = "right", width = 300, children }: { label: string; icon: ReactNode; badge?: number; title?: string; align?: "left" | "right"; width?: number; children: (close: () => void) => ReactNode }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const down = (e: MouseEvent) => !ref.current?.contains(e.target as Node) && setOpen(false);
    const key = (e: KeyboardEvent) => e.key === "Escape" && (e.stopPropagation(), setOpen(false));
    document.addEventListener("mousedown", down);
    document.addEventListener("keydown", key, true);
    return () => {
      document.removeEventListener("mousedown", down);
      document.removeEventListener("keydown", key, true);
    };
  }, [open]);
  return (
    <div className="menu" ref={ref}>
      <button className={`btn btn-quiet btn-sm${open || badge ? " on" : ""}`} onClick={() => setOpen((v) => !v)} aria-haspopup="dialog" aria-expanded={open} title={title}>
        {icon} {label}
        {!!badge && <i className="btn-badge">{badge}</i>}
      </button>
      {open && (
        <div className={`pop pop-${align}`} style={{ width }} role="dialog" aria-label={label}>
          {children(() => setOpen(false))}
        </div>
      )}
    </div>
  );
}
