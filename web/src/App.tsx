import { useEffect, type CSSProperties } from "react";
import { useShallow } from "zustand/react/shallow";
import { useStore } from "./lib/store";
import { useOpps } from "./lib/opps";
import { CommandPalette, NavSidebar, Toast } from "./components/Shell";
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
  if (e.key === "Escape") { s.setPalette(false); s.setProfileOpen(false); return; }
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
  const { phase, view, sidebarOpen, inspectorOpen, panelOpen, profileOpen, layout, error, hasEvents } = useStore(
    useShallow((s) => ({
      phase: s.phase,
      view: s.view,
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

  // On a small screen the sidebar lies over the page, so it closes once you have chosen where to go.
  const panelTab = useStore((s) => s.panelTab);
  useEffect(() => {
    if (window.innerWidth <= 860 && useStore.getState().sidebarOpen) useStore.setState({ sidebarOpen: false });
  }, [view, panelOpen, panelTab]);

  const onboarding = phase === "onboarding" && view !== "mine"; // My hackathons needs no search
  const page = panelOpen && view === "radar"; // an evidence page (activity, usage, checks, order) replaces the list
  const sizes = { "--side-w": `${layout.side}px`, "--insp-w": `${layout.insp}px` } as CSSProperties;

  return (
    <div className={`app${onboarding ? " app-welcome" : ""}`} style={sizes}>
      {!onboarding && sidebarOpen && <NavSidebar />}
      <main className="main">
        {onboarding ? (
          <Onboarding />
        ) : (
          <>
            {error && hasEvents && (
              <div className="banner err" role="alert">
                <b>Search problem.</b> <span>{error}</span>
                <button className="link-btn" onClick={() => useStore.getState().startSearch()}>
                  Try again
                </button>
              </div>
            )}
            <div className="main-split">
              <div className="main-view">{view === "opps" ? <Opportunities /> : view === "calendar" ? <CalendarView /> : view === "mine" ? <Mine /> : view === "insights" ? <Insights /> : view === "compare" ? <Compare /> : page ? <Panel /> : <EventList />}</div>
              {inspectorOpen && view === "radar" && !page && <Inspector />}
            </div>
          </>
        )}
      </main>
      <CommandPalette />
      {profileOpen && <Onboarding asSheet />}
      <Toast />
    </div>
  );
}
