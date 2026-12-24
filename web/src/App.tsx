import { useEffect, useRef, useState, type CSSProperties } from "react";
import { AnimatePresence, MotionConfig, motion } from "motion/react";
import { useShallow } from "zustand/react/shallow";
import { useStore } from "./lib/store";
import { useOpps } from "./lib/opps";
import { CommandPalette, NavSidebar, SectionPill, Toast, TopBar } from "./components/Shell";
import { Backdrop } from "./components/Backdrop";
import { NextChapter } from "./components/Header";
import { watchEntrances } from "./lib/motion";
import type { Tone } from "./scene/worlds";
import { Onboarding } from "./components/Onboarding";
import { EventList } from "./components/EventList";
import { Inspector } from "./components/Inspector";
import { CalendarView } from "./components/CalendarView";
import { Panel } from "./components/Panel";
import { Opportunities } from "./components/Opportunities";
import { Mine } from "./components/Mine";
import { Insights } from "./components/Insights";
import { Compare } from "./components/Compare";
import { AccountDialogs } from "./components/Account";
import { useSheets } from "./components/Sheet";
import { startAuth } from "./lib/auth";

/** Wide enough for the details to sit beside the page instead of over it (as in app.css). */
const BESIDE = window.matchMedia("(min-width: 1320px)");
const PHONE = window.matchMedia("(max-width: 760px)");

function useMatch(q: MediaQueryList) {
  const [on, set] = useState(q.matches);
  useEffect(() => {
    const f = () => set(q.matches);
    q.addEventListener("change", f);
    return () => q.removeEventListener("change", f);
  }, [q]);
  return on;
}

/** Global shortcuts. Reads the store at the moment of the key press, so the listener is bound
 *  once and nothing here re-renders the app. */
function onKey(e: KeyboardEvent) {
  const s = useStore.getState();
  // Sliders and checkboxes are inputs too, but nobody types into them: shortcuts stay live.
  const el = e.target as HTMLElement | null;
  const field = el?.closest("input, textarea, select, [contenteditable]") as HTMLInputElement | null;
  const typing = !!field && !["range", "checkbox", "radio", "button"].includes(field.type ?? "");
  const mod = e.metaKey || e.ctrlKey;
  const key = e.key.toLowerCase();
  if (mod && key === "k") { e.preventDefault(); s.setPalette(!s.paletteOpen); return; }
  if (mod && key === "b") { e.preventDefault(); s.toggleSidebar(); return; }
  if (mod && key === "j") { e.preventDefault(); s.setView("radar"); s.setPanel(s.panelOpen ? null : "agents"); return; }
  if (mod && key === "i") { e.preventDefault(); s.toggleInspector(); return; }
  if (e.key === "Escape") {
    // One layer at a time, the topmost first. An open menu closes itself.
    if (s.paletteOpen) s.setPalette(false);
    else if (s.profileOpen) s.setProfileOpen(false);
    else if (s.sidebarOpen) s.toggleSidebar();
    else if (document.querySelector("[aria-haspopup][aria-expanded='true'], .pill-nav.open")) return;
    else if (s.inspectorOpen && s.view === "radar" && !s.panelOpen && s.phase !== "onboarding" && !BESIDE.matches) s.toggleInspector();
    return;
  }
  if (typing || mod || e.altKey || s.phase === "onboarding" || s.paletteOpen || s.profileOpen) return;
  if (e.key === "1") { s.setPanel(null); s.setView("radar"); s.setLane("all"); }
  if (e.key === "2") { s.setPanel(null); s.setView("radar"); s.setLane("hired"); }
  if (e.key === "3") { s.setPanel(null); s.setView("calendar"); }
  if (e.key === "4") { s.setPanel(null); s.setView("opps"); }
  if (e.key === "5") { s.setPanel(null); s.setView("mine"); }
  if (e.key === "6") { s.setPanel(null); s.setView("insights"); }
  if (key === "p") s.setProfileOpen(true);
  if (key === "r") {
    // R re-runs whatever is on screen: the internship search in that view, otherwise the radar.
    if (s.view === "opps") useOpps.getState().run();
    else if (s.phase !== "running") s.startSearch({ fresh: e.shiftKey });
  }
}

export default function App() {
  const { phase, home, view, lane, sidebarOpen, inspectorOpen, panelOpen, profileOpen, paletteOpen, layout, error, hasEvents, theme } = useStore(
    useShallow((s) => ({
      phase: s.phase,
      view: s.view,
      lane: s.lane,
      theme: s.theme,
      sidebarOpen: s.sidebarOpen,
      inspectorOpen: s.inspectorOpen,
      panelOpen: s.panelOpen,
      profileOpen: s.profileOpen,
      paletteOpen: s.paletteOpen,
      layout: s.layout,
      error: s.error,
      home: s.home,
      hasEvents: s.events.length > 0,
    })),
  );

  useEffect(() => {
    useStore.getState().init();
    void startAuth();
    window.addEventListener("keydown", onKey);
    const stop = watchEntrances(document.getElementById("root")!);
    return () => {
      window.removeEventListener("keydown", onKey);
      stop();
    };
  }, []);

  // The index lies over the page, so it closes once you have chosen where to go. A new chapter
  // starts at its title.
  const panelTab = useStore((s) => s.panelTab);
  useEffect(() => {
    if (useStore.getState().sidebarOpen) useStore.setState({ sidebarOpen: false });
  }, [view, lane, panelOpen, panelTab]);

  // While something lies over the page, the page beneath takes no focus or clicks; afterwards the
  // focus goes back to where it was.
  const sheet = useSheets((s) => s.open > 0);
  const over = sidebarOpen || profileOpen || paletteOpen || sheet;
  const before = useRef<HTMLElement | null>(null);
  useEffect(() => {
    if (!over) return;
    // autoFocus has already moved it into the layer; the last place outside is kept by onFocus below
    const under = [...document.querySelectorAll<HTMLElement>(".top, .pill-nav, .main, .insp-slide")];
    under.forEach((el) => (el.inert = true));
    const back = before.current;
    return () => {
      under.forEach((el) => (el.inert = false));
      // Not within this key press: Enter would go on to press the button that gets the focus.
      requestAnimationFrame(() => {
        // The index is still sliding out with the focus in it, and would take it along.
        const at = document.activeElement;
        if (at && at !== document.body && !at.closest(".drawer")) return;
        const to = back?.isConnected && back.checkVisibility() ? back : document.querySelector<HTMLElement>(".main");
        if (to && !to.closest("[inert]")) to.focus({ preventScroll: true });
      });
    };
  }, [over]);
  const onboarding = home || (phase === "onboarding" && view !== "mine" && view !== "calendar"); // what is yours needs no search
  const page = panelOpen && view === "radar"; // an evidence page (activity, usage, checks, order) replaces the list
  const chapter: Tone = onboarding ? "welcome" : page ? "evidence" : view === "radar" ? (lane === "hired" ? "hired" : "all") : view;
  useEffect(() => {
    document.documentElement.scrollTop = 0;
  }, [chapter, panelTab]);

  const side = inspectorOpen && view === "radar" && !page && !onboarding;
  const beside = useMatch(BESIDE);
  const phone = useMatch(PHONE);
  const title = view === "radar" ? (lane === "hired" ? "Get hired" : "All hackathons") : ({ calendar: "Calendar", opps: "Opportunities", mine: "My hackathons", insights: "Insights", compare: "Compare" } as const)[view];
  const sizes = { "--side-w": `${layout.side}px`, "--insp-w": `${layout.insp}px` } as CSSProperties;

  return (
    <MotionConfig reducedMotion="user">
      <div className={`app${onboarding ? " app-welcome" : ""}${side ? " with-insp" : ""}`} style={sizes} onFocus={(e) => { if (!(e.target as HTMLElement).closest(".drawer, .sheet-backdrop, .palette-backdrop")) before.current = e.target as HTMLElement; }}>
        <Backdrop tone={chapter} theme={theme} covered={over || (phone && side)} shift={side || !beside ? 0 : 0.13} />
        <TopBar welcome={onboarding} />
        {/* before the page in tab order: the way between chapters should not be past every row */}
        {!onboarding && <SectionPill />}
        <AnimatePresence>
          {sidebarOpen && !onboarding && (
            <motion.div key="drawer" className="drawer" initial={{ x: "-100%" }} animate={{ x: 0 }} exit={{ x: "-100%" }} transition={{ duration: 0.36, ease: [0.16, 1, 0.3, 1] }}>
              <NavSidebar />
            </motion.div>
          )}
        </AnimatePresence>
        {sidebarOpen && !onboarding && <div className="drawer-scrim" onClick={() => useStore.getState().toggleSidebar()} />}
        <main className="main" tabIndex={-1}>
          {onboarding ? (
            <Onboarding />
          ) : (
            <div className="main-view">
              {error && hasEvents && (
                <div className="banner err" role="alert">
                  <b>Search problem.</b> <span>{error}</span>
                  <button className="link-btn" onClick={() => useStore.getState().startSearch()}>
                    Try again
                  </button>
                </div>
              )}
              {view === "opps" ? <Opportunities /> : view === "calendar" ? <CalendarView /> : view === "mine" ? <Mine /> : view === "insights" ? <Insights /> : view === "compare" ? <Compare /> : page ? <Panel /> : <EventList />}
              {phase !== "onboarding" && <NextChapter after={page ? "" : title} />}
              <footer className="foot" data-calm>
                <span>SideDoor never registers or applies for you. Confirm on the official page before you register.</span>
                <a href="https://www.tinyfish.ai" target="_blank" rel="noreferrer">Powered by TinyFish</a>
              </footer>
            </div>
          )}
        </main>
        <AnimatePresence>
          {side && (
            <motion.div key="insp" className="insp-slide" initial={{ x: "100%" }} animate={{ x: 0 }} exit={{ x: "100%" }} transition={{ duration: 0.36, ease: [0.16, 1, 0.3, 1] }}>
              <Inspector />
            </motion.div>
          )}
        </AnimatePresence>
        <CommandPalette />
        {profileOpen && <Onboarding asSheet />}
        <AccountDialogs />
        <Toast />
      </div>
    </MotionConfig>
  );
}
