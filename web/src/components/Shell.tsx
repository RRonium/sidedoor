import { Fragment, useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from "react";
import {
  BarChart3,
  Bookmark,
  Columns3,
  Activity,
  Briefcase,
  CalendarDays,
  ChevronDown,
  CircleDollarSign,
  Command,
  FileJson,
  GraduationCap,
  ListOrdered,
  Moon,
  PanelLeft,
  PanelRight,
  Radar,
  RefreshCw,
  Search,
  ShieldCheck,
  Square,
  X,
  Menu as MenuIcon,
  Sun,
  UserRound,
} from "lucide-react";
import { useShallow } from "zustand/react/shallow";
import { DEFAULT_LAYOUT, useStore, visibleEvents, type PanelTab, type View } from "../lib/store";
import { api } from "../lib/api";
import { SOURCE_LABEL, keyProblem, usd } from "../lib/format";
import { useMine } from "../lib/mine";
import { scrollPage, underBar } from "../lib/motion";
import { AccountButton } from "./Account";
import { Resizer } from "./Resizer";
import { Kbd, MenuList } from "./ui";

const STATE_TONE: Record<string, string> = { queued: "muted", running: "accent", ok: "green", partial: "amber", blocked: "red", failed: "red", skipped: "muted" };

function NavItem({ on, onClick, icon, label, trailing, title }: { on: boolean; onClick: () => void; icon: ReactNode; label: string; trailing?: ReactNode; title?: string }) {
  return (
    <button className={`nav-item${on ? " on" : ""}`} onClick={onClick} aria-current={on ? "page" : undefined} title={title}>
      <span className="nav-icon">{icon}</span>
      <span className="nav-label">{label}</span>
      {trailing !== undefined && trailing !== null && <span className="nav-trail">{trailing}</span>}
    </button>
  );
}

/** The index drawer (⌘B, and the whole menu on a phone): every chapter, the evidence pages, the
 *  sources with their counts, and at the foot your profile and TinyFish. */
export function NavSidebar() {
  const savedCount = useMine((m) => Object.keys(m.saved).length);
  const compareCount = useMine((m) => m.compare.length);
  const s = useStore(
    useShallow((x) => ({
      view: x.view,
      lane: x.lane,
      panelOpen: x.panelOpen,
      panelTab: x.panelTab,
      running: x.phase === "running",
      events: x.events,
      filters: x.filters,
      sources: x.sources,
      sourceOrder: x.sourceOrder,
      institution: x.profile.institution,
      year: x.profile.year_of_study,
      team: x.profile.team_size,
      health: x.health,
      apiDown: x.apiDown,
      cost: x.ledger?.total_cost_usd ?? null,
      checks: x.checks.length,
      passed: x.checks.filter((c) => c.ok).length,
    })),
  );
  const { setView, setLane, setPanel, setProfileOpen, setFilters, toggleSidebar } = useStore.getState();
  const all = useMemo(() => visibleEvents(s.events, s.filters, "all", undefined, s.team).length, [s.events, s.filters, s.team]);
  const hired = useMemo(() => visibleEvents(s.events, s.filters, "hired", undefined, s.team).length, [s.events, s.filters, s.team]);
  const perSource = useMemo(() => {
    const c: Record<string, number> = {};
    for (const e of s.events) for (const src of e.sources) c[src] = (c[src] ?? 0) + 1;
    return c;
  }, [s.events]);
  const page = s.panelOpen && s.view === "radar" ? s.panelTab : null; // an evidence page is showing
  const list = (lane: "all" | "hired") => () => { setPanel(null); setView("radar"); setLane(lane); };
  const open = (tab: PanelTab) => () => { setView("radar"); setPanel(tab); };
  const keyIssue = keyProblem(s.health);
  const connected = !!s.health && !keyIssue && !s.apiDown;
  const has = s.events.length > 0;
  return (
    <aside
      className="nav"
      aria-label="Navigation"
      onClick={(e) => {
        // Any choice closes it, also the one for the chapter you are already in.
        if ((e.target as HTMLElement).closest(".nav-item") && useStore.getState().sidebarOpen) toggleSidebar();
      }}
    >
      <div className="nav-top">
        <b>Index</b>
        <button className="icon-btn" autoFocus onClick={toggleSidebar} title="Close (⌘B)" aria-label="Close index">
          <X size={16} />
        </button>
      </div>

      <div className="nav-scroll">
        <nav className="nav-group" aria-label="Lists">
          <NavItem on={!page && s.view === "radar" && s.lane === "all"} onClick={list("all")} icon={<Radar size={15} />} label="All hackathons" trailing={has ? all : null} />
          <NavItem on={!page && s.view === "radar" && s.lane === "hired"} onClick={list("hired")} icon={<Briefcase size={15} />} label="Get hired" trailing={has ? hired : null} />
          <NavItem on={s.view === "calendar"} onClick={() => { setPanel(null); setView("calendar"); }} icon={<CalendarDays size={15} />} label="Calendar" />
          <NavItem on={s.view === "opps"} onClick={() => { setPanel(null); setView("opps"); }} icon={<GraduationCap size={15} />} label="Opportunities" />
          <NavItem on={s.view === "mine"} onClick={() => { setPanel(null); setView("mine"); }} icon={<Bookmark size={15} />} label="My hackathons" trailing={savedCount || null} />
          <NavItem on={s.view === "insights"} onClick={() => { setPanel(null); setView("insights"); }} icon={<BarChart3 size={15} />} label="Insights" />
          {compareCount > 0 && (
            <NavItem on={s.view === "compare"} onClick={() => { setPanel(null); setView("compare"); }} icon={<Columns3 size={15} />} label="Compare" trailing={compareCount} />
          )}
        </nav>

        <nav className="nav-group" aria-label="Evidence">
          <div className="nav-heading">Evidence</div>
          <NavItem on={page === "agents" || page === "output"} onClick={open("agents")} icon={<Activity size={15} />} label="Live activity" trailing={s.running ? <span className="mini-spinner" aria-label="A search is running" /> : null} />
          <NavItem on={page === "tinyfish"} onClick={open("tinyfish")} icon={<CircleDollarSign size={15} />} label="TinyFish usage" trailing={s.cost !== null ? usd(s.cost) : null} />
          <NavItem on={page === "prove"} onClick={open("prove")} icon={<ShieldCheck size={15} />} label="Prove it" trailing={s.checks ? `${s.passed}/${s.checks}` : null} />
          <NavItem on={page === "order"} onClick={open("order")} icon={<ListOrdered size={15} />} label="How the order works" />
        </nav>

        {s.sourceOrder.length > 0 && (
          <nav className="nav-group" aria-label="Sources">
            <div className="nav-heading">Sources</div>
            {s.sourceOrder.map((src) => {
              const r = s.sources[src];
              const on = s.filters.sources.includes(src);
              return (
                <button
                  key={src}
                  className={`nav-item source-row${on ? " on" : ""}`}
                  onClick={() => setFilters({ sources: on ? s.filters.sources.filter((x) => x !== src) : [...s.filters.sources, src] })}
                  title={`${r?.reason ?? r?.method ?? ""}${on ? " · showing only this source" : " · click to show only this source"}`}
                  aria-pressed={on}
                >
                  <span className="nav-icon">
                    <span className={`dot dot-${STATE_TONE[r?.state ?? "queued"]}${r?.state === "running" ? " pulse" : ""}`} />
                  </span>
                  <span className="nav-label">{SOURCE_LABEL[src] ?? src}</span>
                  <span className={`nav-trail${r?.state === "failed" || r?.state === "blocked" ? " t-red" : ""}`}>
                    {r?.state === "running" ? "reading" : r?.state === "failed" ? "failed" : r?.state === "blocked" ? "blocked" : s.running && !perSource[src] ? "" : (perSource[src] ?? 0)}
                  </span>
                </button>
              );
            })}
          </nav>
        )}
      </div>

      <div className="nav-foot">
        <a className={`nav-tf${connected ? "" : " warn"}`} href="https://www.tinyfish.ai" target="_blank" rel="noreferrer" title="Every page SideDoor reads is read live by TinyFish: Search, Fetch, Agent, Browser and Monitor.">
          <span className={`dot ${connected ? "dot-green" : "dot-amber"}`} />
          <span>
            {s.apiDown || !s.health ? (s.apiDown ? (import.meta.env.DEV ? "API offline · run make dev" : "Server not reachable") : "Connecting…") : connected ? <>Powered by <b>TinyFish</b></> : keyIssue}
          </span>
        </a>
        <div className="nav-me">
          <button className="nav-profile" onClick={() => setProfileOpen(true)} title="Edit profile (P)">
            <span className="avatar" aria-hidden>
              {(s.institution.trim()[0] ?? "S").toUpperCase()}
            </span>
            <span className="nav-profile-text">
              <b>{s.institution || "Student profile"}</b>
              <small>
                Year {s.year}, team of {s.team}
              </small>
            </span>
          </button>
        </div>
      </div>
      <Resizer target="side" edge="right" label="Resize sidebar" />
    </aside>
  );
}

/** The bar across the top: the name, a menu, search, then TinyFish, the theme and your profile. */
export function TopBar({ welcome }: { welcome: boolean }) {
  const s = useStore(useShallow((x) => ({ theme: x.theme, apiDown: x.apiDown, health: x.health, institution: x.profile.institution, open: x.sidebarOpen })));
  const { setPalette, setProfileOpen, toggleTheme, toggleSidebar, setView, setPanel } = useStore.getState();
  const [menu, setMenu] = useState(false);
  const [solid, setSolid] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const opener = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    // Clear over a chapter's title, solid while its text passes beneath.
    const onScroll = () => setSolid(underBar()?.calm ?? false);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);
  useEffect(() => {
    if (!menu) return;
    const close = (e: Event) => {
      if (e instanceof KeyboardEvent) {
        if (e.key === "Escape") closeMenu();
      } else if (!box.current?.contains(e.target as Node)) setMenu(false);
    };
    window.addEventListener("mousedown", close);
    window.addEventListener("keydown", close);
    return () => {
      window.removeEventListener("mousedown", close);
      window.removeEventListener("keydown", close);
    };
  }, [menu]);
  const keyIssue = keyProblem(s.health);
  const connected = !!s.health && !keyIssue && !s.apiDown;
  const closeMenu = () => { setMenu(false); opener.current?.focus(); };
  const item = (label: string, hint: string, run: () => void) => (
    <button role="menuitem" onClick={() => { closeMenu(); run(); }}>
      <b>{label}</b>
      <small>{hint}</small>
    </button>
  );
  const evidence = (tab: PanelTab) => () => { setView("radar"); setPanel(tab); };
  return (
    <header className={`top${solid ? " solid" : ""}`}>
      <button className="top-brand" onClick={() => { useStore.getState().goHome(); scrollPage(0); }} title="Home">
        <span className="brand-mark" aria-hidden />
        <b>SideDoor</b>
      </button>
      {!welcome && (
        <>
          <div className="top-menu" ref={box}>
            <button ref={opener} className={`top-link${menu ? " on" : ""}`} onClick={() => setMenu((v) => !v)} onKeyDown={(e) => { if (e.key === "ArrowDown") { e.preventDefault(); e.stopPropagation(); setMenu(true); } }} aria-haspopup="menu" aria-expanded={menu}>
              Evidence <ChevronDown size={14} aria-hidden />
            </button>
            {menu && (
              <MenuList className="top-pop" label="Evidence" onClose={closeMenu}>
                {item("Live activity", "What is being read now", evidence("agents"))}
                {item("TinyFish usage", "Calls and estimated cost", evidence("tinyfish"))}
                {item("Prove it", "Run the acceptance checks", evidence("prove"))}
                {item("How the order works", "One rule, no score", evidence("order"))}
                {item("Index and sources", "Everything in one drawer (⌘B)", toggleSidebar)}
              </MenuList>
            )}
          </div>
          <button className="top-link" onClick={() => setPalette(true)} title="Search and commands (⌘K)" aria-label="Search">
            Search <Search size={14} aria-hidden />
          </button>
        </>
      )}
      <span className="grow" />
      <a className={`top-link top-tf${connected ? "" : " warn"}`} href="https://www.tinyfish.ai" target="_blank" rel="noreferrer" title="Every page SideDoor reads is read live by TinyFish.">
        <span className={`dot ${connected ? "dot-green" : "dot-amber"}`} />
        {s.apiDown ? "API offline" : !s.health ? "Connecting…" : connected ? "TinyFish" : keyIssue}
      </a>
      <AccountButton />
      <button className="icon-btn" onClick={toggleTheme} title="Toggle theme" aria-label="Toggle theme">
        {s.theme === "dark" ? <Sun size={15} /> : <Moon size={15} />}
      </button>
      {welcome ? (
        <button className="btn btn-primary btn-md top-cta" onClick={() => scrollPage((document.getElementById("profile-card")?.getBoundingClientRect().top ?? 0) + window.scrollY - 20)}>
          Set up profile
        </button>
      ) : (
        <button className="btn btn-primary btn-md top-cta" onClick={() => setProfileOpen(true)} title={`Edit profile and search again (P)${s.institution ? `: ${s.institution}` : ""}`} aria-label="Edit profile">
          <UserRound size={14} /> <span>Profile</span>
        </button>
      )}
      {!welcome && (
        <button className="icon-btn top-burger" onClick={toggleSidebar} aria-label="Open the index" aria-expanded={s.open}>
          <MenuIcon size={18} />
        </button>
      )}
    </header>
  );
}

/** The floating section switcher at the foot of the window. It shows where you are; open, it grows
 *  upwards into every chapter. The label types itself in when the chapter changes. */
export function SectionPill() {
  const savedCount = useMine((m) => Object.keys(m.saved).length);
  const compareCount = useMine((m) => m.compare.length);
  const s = useStore(useShallow((x) => ({ view: x.view, lane: x.lane, panelOpen: x.panelOpen, panelTab: x.panelTab, events: x.events, filters: x.filters, team: x.profile.team_size, running: x.phase === "running" })));
  const { setView, setLane, setPanel } = useStore.getState();
  const all = useMemo(() => visibleEvents(s.events, s.filters, "all", undefined, s.team).length, [s.events, s.filters, s.team]);
  const hired = useMemo(() => visibleEvents(s.events, s.filters, "hired", undefined, s.team).length, [s.events, s.filters, s.team]);
  const page = s.panelOpen && s.view === "radar";
  const list = (lane: "all" | "hired") => () => { setPanel(null); setView("radar"); setLane(lane); };
  const go = (view: View) => () => { setPanel(null); setView(view); };
  const has = s.events.length > 0;
  const items: { label: string; on: boolean; run: () => void; n?: number | null }[] = [
    { label: "All hackathons", on: !page && s.view === "radar" && s.lane === "all", run: list("all"), n: has ? all : null },
    { label: "Get hired", on: !page && s.view === "radar" && s.lane === "hired", run: list("hired"), n: has ? hired : null },
    { label: "Calendar", on: s.view === "calendar", run: go("calendar") },
    { label: "Opportunities", on: s.view === "opps", run: go("opps") },
    { label: "My hackathons", on: s.view === "mine", run: go("mine"), n: savedCount || null },
    { label: "Insights", on: s.view === "insights", run: go("insights") },
    ...(compareCount > 0 ? [{ label: "Compare", on: s.view === "compare", run: go("compare"), n: compareCount }] : []),
    { label: "Live activity", on: page && (s.panelTab === "agents" || s.panelTab === "output"), run: () => { setView("radar"); setPanel("agents"); } },
  ];
  const current = page && s.panelTab === "tinyfish" ? "TinyFish usage" : page && s.panelTab === "prove" ? "Prove it" : page && s.panelTab === "order" ? "How the order works" : (items.find((i) => i.on)?.label ?? "SideDoor");

  return <PillNav items={items} current={current} busy={s.running} />;
}

export interface PillEntry {
  label: string;
  on: boolean;
  run: () => void;
  n?: number | null;
}

/** The pill itself: a white capsule that grows upwards into its list. */
export function PillNav({ items, current, busy, away }: { items: PillEntry[]; current: string; busy?: boolean; away?: boolean }) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLElement>(null);
  const summary = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: Event) => {
      if (e instanceof KeyboardEvent) {
        // The rows are about to be hidden: take the focus back to the button that opened them.
        if (e.key === "Escape") { setOpen(false); summary.current?.focus(); }
      } else if (!root.current?.contains(e.target as Node)) setOpen(false);
    };
    window.addEventListener("mousedown", close);
    window.addEventListener("keydown", close);
    return () => {
      window.removeEventListener("mousedown", close);
      window.removeEventListener("keydown", close);
    };
  }, [open]);
  // Where text passes beneath, a strip like the top bar carries the pill, so no row or button is half covered.
  const [bed, setBed] = useState(false);
  useEffect(() => {
    const look = () => setBed(underBar(window.innerHeight - 56)?.calm ?? false);
    look();
    const grown = new ResizeObserver(look);
    grown.observe(document.body);
    window.addEventListener("scroll", look, { passive: true });
    window.addEventListener("resize", look);
    return () => {
      grown.disconnect();
      window.removeEventListener("scroll", look);
      window.removeEventListener("resize", look);
    };
  }, []);
  return (
    <>
    <div className={`pill-bed${bed && !away ? " on" : ""}`} aria-hidden />
    <nav className={`pill-nav${open ? " open" : ""}${away ? " away" : ""}`} ref={root} aria-label="Chapters">
      <div className="pill-rows">
        <ul>
          {items.map((i, n) => (
            <li key={i.label} style={{ "--n": items.length - n } as CSSProperties}>
              <button className={`pill-item${i.on ? " on" : ""}`} aria-current={i.on ? "page" : undefined} onClick={() => { setOpen(false); summary.current?.focus(); i.run(); }}>
                <span>{i.label}</span>
                {i.n !== null && i.n !== undefined && <em>{i.n}</em>}
              </button>
            </li>
          ))}
        </ul>
      </div>
      <button ref={summary} className="pill-summary" onClick={() => setOpen((v) => !v)} aria-expanded={open} aria-label={`Chapter: ${current}. ${open ? "Close" : "Open"} the list`}>
        <span className="pill-label" key={current} aria-hidden>
          {[...current].map((c, i) => (
            <i key={i} style={{ animationDelay: `${60 + i * 22}ms` }}>
              {c}
            </i>
          ))}
        </span>
        {busy && <span className="mini-spinner" aria-hidden />}
        <span className="pill-burger" aria-hidden />
      </button>
    </nav>
    </>
  );
}

interface Cmd {
  id: string;
  label: string;
  group: string;
  hint?: string;
  run: () => void;
  icon?: ReactNode;
  disabled?: boolean;
}

export function CommandPalette() {
  const open = useStore((s) => s.paletteOpen);
  return open ? <PaletteBody /> : null; // mounted per opening, so it always starts empty
}

function PaletteBody() {
  const st = useStore(useShallow((x) => ({ phase: x.phase, summary: x.summary, theme: x.theme, events: x.events })));
  const [q, setQ] = useState("");
  const [i, setI] = useState(0);
  const cmds: Cmd[] = useMemo(() => {
    const s = useStore.getState;
    const idle = st.phase !== "running" && st.phase !== "onboarding";
    return [
      { id: "run", group: "Search", label: "Run search again", hint: "R", run: () => s().startSearch(), icon: <RefreshCw size={14} />, disabled: !idle },
      { id: "fresh", group: "Search", label: "Fresh search: re-read every source, reuse nothing", hint: "⇧R", run: () => s().startSearch({ fresh: true }), icon: <RefreshCw size={14} />, disabled: !idle },
      { id: "stop", group: "Search", label: "Stop this search", run: () => s().stopSearch(), icon: <Square size={13} />, disabled: st.phase !== "running" },
      { id: "prove", group: "Search", label: "Prove it: run the acceptance checks", run: () => s().proveIt(), icon: <ShieldCheck size={14} />, disabled: !st.summary || st.phase === "running" },
      { id: "profile", group: "Search", label: "Edit student profile", hint: "P", run: () => s().setProfileOpen(true), icon: <UserRound size={14} /> },
      { id: "all", group: "Go to", label: "Show all hackathons", hint: "1", run: () => { s().setPanel(null); s().setView("radar"); s().setLane("all"); }, icon: <Radar size={14} /> },
      { id: "hired", group: "Go to", label: "Show the Get hired lane", hint: "2", run: () => { s().setPanel(null); s().setView("radar"); s().setLane("hired"); }, icon: <Briefcase size={14} /> },
      { id: "cal", group: "Go to", label: "Open calendar", hint: "3", run: () => s().setView("calendar"), icon: <CalendarDays size={14} /> },
      { id: "opps", group: "Go to", label: "Opportunities: internships and open-source programmes", hint: "4", run: () => s().setView("opps"), icon: <GraduationCap size={14} /> },
      { id: "insights", group: "Go to", label: "Insights: counts over this search", hint: "6", run: () => { s().setPanel(null); s().setView("insights"); }, icon: <BarChart3 size={14} /> },
      { id: "mine", group: "Go to", label: "My hackathons: saved, with stages and deadlines", hint: "5", run: () => { s().setPanel(null); s().setView("mine"); }, icon: <Bookmark size={14} /> },
      { id: "order", group: "Go to", label: "How the list is ordered (there is no score)", run: () => s().setPanel("order"), icon: <ListOrdered size={14} /> },
      { id: "agents", group: "Go to", label: "Show agent wall", run: () => s().setPanel("agents"), icon: <Activity size={14} /> },
      { id: "tf", group: "Go to", label: "Show TinyFish usage and playbooks", run: () => s().setPanel("tinyfish"), icon: <CircleDollarSign size={14} /> },
      ...(["csv", "json", "ics"] as const).map((f) => ({
        id: `export-${f}`,
        group: "Export",
        label: f === "ics" ? "Export calendar (.ics)" : `Export ${f.toUpperCase()}`,
        run: () => s().exportFile(f),
        icon: <FileJson size={14} />,
        disabled: !st.summary,
      })),
      { id: "export-txt", group: "Export", label: "Copy shareable digest", run: () => s().copyDigest(), icon: <FileJson size={14} />, disabled: !st.summary },
      {
        id: "watch",
        group: "TinyFish",
        label: "Watch for new hiring challenges every morning (TinyMonitor)",
        run: () =>
          api
            .watch()
            .then(() => s().notify("TinyMonitor is set: Unstop's hiring challenges are checked every morning at 9:17 IST.", "ok"))
            .catch((e: Error) => s().notify(`The monitor could not be created: ${e.message}`, "err")),
        icon: <Activity size={14} />,
      },
      { id: "filters", group: "View", label: "Clear all filters", run: () => s().resetFilters(), icon: <Search size={14} /> },
      { id: "theme", group: "View", label: `Switch to ${st.theme === "dark" ? "light" : "dark"} theme`, run: () => s().toggleTheme(), icon: st.theme === "dark" ? <Sun size={14} /> : <Moon size={14} /> },
      { id: "sidebar", group: "View", label: "Toggle the index", hint: "⌘B", run: () => s().toggleSidebar(), icon: <PanelLeft size={14} /> },
      { id: "panel", group: "Go to", label: "Show live activity", hint: "⌘J", run: () => s().setPanel(s().panelOpen ? null : "agents"), icon: <Activity size={14} /> },
      { id: "details", group: "View", label: "Toggle details", hint: "⌘I", run: () => s().toggleInspector(), icon: <PanelRight size={14} /> },
      { id: "layout", group: "View", label: "Reset pane sizes", run: () => s().setLayout(DEFAULT_LAYOUT), icon: <PanelLeft size={14} /> },
      ...st.events.slice(0, 80).map((e) => ({ id: `ev-${e.id}`, group: "Hackathons", label: e.event_name, hint: e.organiser ?? "", run: () => { s().setView("radar"); s().select(e.id); }, icon: <Command size={14} /> })),
    ];
  }, [st]);
  const needle = q.trim().toLowerCase();
  const shown = cmds.filter((c) => !c.disabled && (needle ? c.label.toLowerCase().includes(needle) : c.group !== "Hackathons")).slice(0, 14);
  const close = () => useStore.getState().setPalette(false);
  const run = (c?: Cmd) => {
    if (!c) return;
    close();
    c.run();
  };
  return (
    <div className="palette-backdrop" onMouseDown={close}>
      <div className="palette" onMouseDown={(e) => e.stopPropagation()} role="dialog" aria-label="Command palette">
        <div className="palette-input">
          <Search size={15} />
          <input
            autoFocus
            value={q}
            placeholder="Search everywhere: actions and hackathons"
            aria-label="Command"
            onChange={(e) => { setQ(e.target.value); setI(0); }}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") { e.preventDefault(); setI((x) => Math.min(x + 1, shown.length - 1)); }
              if (e.key === "ArrowUp") { e.preventDefault(); setI((x) => Math.max(x - 1, 0)); }
              if (e.key === "Enter") { e.preventDefault(); run(shown[i]); }
              if (e.key === "Escape") close();
            }}
          />
          <Kbd>esc</Kbd>
        </div>
        <ul className="palette-list" role="listbox">
          {shown.map((c, idx) => (
            <Fragment key={c.id}>
              {(idx === 0 || shown[idx - 1].group !== c.group) && (
                <li className="palette-group" role="presentation">
                  {c.group}
                </li>
              )}
              <li role="option" aria-selected={idx === i} className={idx === i ? "sel" : ""} onMouseEnter={() => setI(idx)} onClick={() => run(c)}>
                <span className="pi-icon">{c.icon}</span>
                <span className="pi-label">{c.label}</span>
                {c.hint && <span className="pi-hint">{c.hint}</span>}
              </li>
            </Fragment>
          ))}
          {shown.length === 0 && <li className="palette-empty">No matches</li>}
        </ul>
        <footer className="palette-foot">
          <span>
            <Kbd>↑</Kbd>
            <Kbd>↓</Kbd> move
          </span>
          <span>
            <Kbd>↵</Kbd> run
          </span>
          <span className="grow" />
          <span>Powered by TinyFish</span>
        </footer>
      </div>
    </div>
  );
}

export function Toast() {
  const toast = useStore((s) => s.toast);
  if (!toast) return null;
  return (
    <div className={`toast ${toast.tone}`} role="status" key={toast.id}>
      {toast.text}
    </div>
  );
}
