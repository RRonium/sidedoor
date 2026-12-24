import { useEffect, useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { create } from "zustand";

/** How many are open. While one is, App rests the scene and takes the page beneath out of reach. */
export const useSheets = create<{ open: number }>(() => ({ open: 0 }));

/** A small dialog over the page: focus starts on its first field, Tab stays inside, Escape or a press
 *  outside closes it, and focus goes back to where it was. Drawn on the body, because the details
 *  pane it can be opened from is moved with a transform. */
export function Sheet({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    const all = () => [...(ref.current?.querySelectorAll<HTMLElement>("a[href], button:not(:disabled), input:not(:disabled), textarea:not(:disabled)") ?? [])];
    (ref.current?.querySelector<HTMLElement>("input, textarea") ?? all()[0])?.focus({ preventScroll: true });
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation(); // the page behind closes its own panels on Escape
        close.current();
      } else if (e.key === "Tab") {
        const items = all();
        const last = items[items.length - 1];
        const at = document.activeElement;
        const inside = at !== ref.current && ref.current?.contains(at);
        if (e.shiftKey ? !inside || at === items[0] : !inside || at === last) {
          e.preventDefault();
          (e.shiftKey ? last : items[0])?.focus();
        }
      }
    };
    document.addEventListener("keydown", key, true);
    useSheets.setState((s) => ({ open: s.open + 1 }));
    return () => {
      useSheets.setState((s) => ({ open: s.open - 1 }));
      document.removeEventListener("keydown", key, true);
      if (before?.isConnected) before.focus({ preventScroll: true });
    };
  }, []);
  return createPortal(
    // The page's one-key shortcuts must not run from inside the dialog.
    <div className="sheet-backdrop" onKeyDown={(e) => e.stopPropagation()} onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="ac-sheet" role="dialog" aria-modal="true" aria-label={title} tabIndex={-1} ref={ref}>
        <h2>{title}</h2>
        {children}
      </div>
    </div>,
    document.body,
  );
}
