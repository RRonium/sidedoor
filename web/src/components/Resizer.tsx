import { useRef, useState } from "react";
import { DEFAULT_LAYOUT, LAYOUT_LIMITS, useStore, type Layout } from "../lib/store";

/** A divider between two panes. Drag to resize, double-click to reset, arrow keys to nudge.
 *  `edge` is the side of its pane the divider sits on, which decides the drag direction. */
export function Resizer({ target, edge, label }: { target: keyof Layout; edge: "right" | "left" | "top"; label: string }) {
  const size = useStore((s) => s.layout[target]);
  const setLayout = useStore((s) => s.setLayout);
  const start = useRef<{ at: number; size: number } | null>(null);
  const [dragging, setDragging] = useState(false);
  const vertical = edge === "top";
  const sign = edge === "right" ? 1 : -1; // dragging towards the pane's far side grows it
  const [min, max] = LAYOUT_LIMITS[target];

  return (
    <div
      className={`rz rz-${edge}${dragging ? " on" : ""}`}
      role="separator"
      tabIndex={0}
      aria-label={label}
      aria-orientation={vertical ? "horizontal" : "vertical"}
      aria-valuemin={min}
      aria-valuemax={max}
      aria-valuenow={size}
      title="Drag to resize · double-click to reset"
      onPointerDown={(e) => {
        if (e.button !== 0) return;
        e.preventDefault();
        e.currentTarget.setPointerCapture(e.pointerId);
        start.current = { at: vertical ? e.clientY : e.clientX, size };
        setDragging(true);
        document.body.classList.add(vertical ? "resizing-v" : "resizing-h");
      }}
      onPointerMove={(e) => {
        if (!start.current) return;
        const delta = (vertical ? e.clientY : e.clientX) - start.current.at;
        setLayout({ [target]: start.current.size + sign * delta });
      }}
      onLostPointerCapture={() => {
        start.current = null;
        setDragging(false);
        document.body.classList.remove("resizing-v", "resizing-h");
      }}
      onDoubleClick={() => setLayout({ [target]: DEFAULT_LAYOUT[target] })}
      onKeyDown={(e) => {
        const grow = vertical ? "ArrowUp" : sign === 1 ? "ArrowRight" : "ArrowLeft";
        const shrink = vertical ? "ArrowDown" : sign === 1 ? "ArrowLeft" : "ArrowRight";
        if (e.key !== grow && e.key !== shrink) return;
        e.preventDefault();
        setLayout({ [target]: size + (e.key === grow ? 16 : -16) });
      }}
    />
  );
}
