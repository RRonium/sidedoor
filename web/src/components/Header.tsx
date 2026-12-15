import { useEffect, useRef, useState, type ReactNode } from "react";
import { PanelLeft } from "lucide-react";
import { useStore } from "../lib/store";

/** The bar at the top of every page: where you are, then that page's own actions. */
export function ViewHeader({ title, count, note, children }: { title: string; count?: number | null; note?: ReactNode; children?: ReactNode }) {
  const sidebarOpen = useStore((s) => s.sidebarOpen);
  return (
    <header className="vh">
      {!sidebarOpen && (
        <button className="icon-btn" onClick={() => useStore.getState().toggleSidebar()} title="Show sidebar (⌘B)" aria-label="Show sidebar">
          <PanelLeft size={15} />
        </button>
      )}
      <h1 className="vh-title">{title}</h1>
      {count !== null && count !== undefined && <span className="vh-count">{count}</span>}
      {note}
      <div className="vh-actions">{children}</div>
    </header>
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
