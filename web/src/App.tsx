import { useEffect, type CSSProperties } from "react";
import { AnimatePresence, MotionConfig, motion } from "motion/react";
import { useShallow } from "zustand/react/shallow";
import { useStore } from "./lib/store";
import { useOpps } from "./lib/opps";
import { CommandPalette, NavSidebar, SectionPill, Toast, TopBar } from "./components/Shell";
import { Backdrop, type ChapterTone } from "./components/Backdrop";
import { Onboarding } from "./components/Onboarding";
import { EventList } from "./components/EventList";
import { Inspector } from "./components/Inspector";
import { CalendarView } from "./components/CalendarView";
import { Panel } from "./components/Panel";
import { Opportunities } from "./components/Opportunities";
import { Mine } from "./components/Mine";
import { Insights } from "./components/Insights";
import { Compare } from "./components/Compare";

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
  if (e.key === "Escape") { s.setPalette(false); s.setProfileOpen(false); if (s.sidebarOpen) s.toggleSidebar(); return; }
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
  const { phase, view, lane, sidebarOpen, inspectorOpen, panelOpen, profileOpen, layout, error, hasEvents, theme } = useStore(
    useShallow((s) => ({
      phase: s.phase,
      view: s.view,
      lane: s.lane,
      theme: s.theme,
      sidebarOpen: s.sidebarOpen,
      inspectorOpen: s.inspectorOpen,
      panelOpen: s.panelOpen,
      profileOpen: s.profileOpen,
      layout: s.layout,
      error: s.error,
      hasEvents: s.events.length > 0,
    })),
  );

  useEffect(() => {
    useStore.getState().init();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // The index lies over the page, so it closes once you have chosen where to go. A new chapter
  // starts at its title.
  const panelTab = useStore((s) => s.panelTab);
  useEffect(() => {
    if (useStore.getState().sidebarOpen) useStore.setState({ sidebarOpen: false });
  }, [view, panelOpen, panelTab]);
  const onboarding = phase === "onboarding" && view !== "mine"; // My hackathons needs no search
  const page = panelOpen && view === "radar"; // an evidence page (activity, usage, checks, order) replaces the list
  const chapter: ChapterTone = onboarding ? "welcome" : page ? "evidence" : view === "radar" ? (lane === "hired" ? "hired" : "all") : view;
  useEffect(() => {
    document.documentElement.scrollTop = 0;
  }, [chapter, panelTab]);

  const side = inspectorOpen && view === "radar" && !page && !onboarding;
  const sizes = { "--side-w": `${layout.side}px`, "--insp-w": `${layout.insp}px` } as CSSProperties;

  return (
    <MotionConfig reducedMotion="user">
      <div className={`app${onboarding ? " app-welcome" : ""}${side ? " with-insp" : ""}`} style={sizes}>
        <Backdrop tone={chapter} theme={theme} />
        <TopBar welcome={onboarding} />
        <AnimatePresence>
          {sidebarOpen && !onboarding && (
            <motion.div key="drawer" className="drawer" initial={{ x: "-100%" }} animate={{ x: 0 }} exit={{ x: "-100%" }} transition={{ duration: 0.36, ease: [0.16, 1, 0.3, 1] }}>
              <NavSidebar />
            </motion.div>
          )}
        </AnimatePresence>
        {sidebarOpen && !onboarding && <div className="drawer-scrim" onClick={() => useStore.getState().toggleSidebar()} />}
        <main className="main">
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
              <footer className="foot">
                <span>SideDoor reads and reports only. Confirm on the official page before you register.</span>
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
        {!onboarding && <SectionPill />}
        <CommandPalette />
        {profileOpen && <Onboarding asSheet />}
        <Toast />
      </div>
    </MotionConfig>
  );
}
