import type React from "react";
import { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { X } from "lucide-react";

type Tone = "green" | "amber" | "red" | "blue" | "accent" | "muted";

export function Pill({ tone = "muted", children, title }: { tone?: Tone; children: ReactNode; title?: string }) {
  return (
    <span className={`pill pill-${tone}`} title={title}>
      {children}
    </span>
  );
}

export function Dot({ tone = "muted" }: { tone?: Tone }) {
  return <span className={`dot dot-${tone}`} aria-hidden />;
}

export function Kbd({ children }: { children: ReactNode }) {
  return <kbd className="kbd">{children}</kbd>;
}

export function Button({
  children,
  onClick,
  variant = "default",
  disabled,
  title,
  type = "button",
  size = "md",
}: {
  children: ReactNode;
  onClick?: () => void;
  variant?: "default" | "primary" | "ghost" | "danger";
  disabled?: boolean;
  title?: string;
  type?: "button" | "submit";
  size?: "sm" | "md" | "lg";
}) {
  return (
    <button type={type} className={`btn btn-${variant} btn-${size}`} onClick={onClick} disabled={disabled} title={title}>
      {children}
    </button>
  );
}

export function Segmented<T extends string>({
  value,
  options,
  onChange,
  label,
}: {
  value: T;
  options: { value: T; label: ReactNode; title?: string }[];
  onChange: (v: T) => void;
  label?: string;
}) {
  return (
    <div className="segmented" role="radiogroup" aria-label={label}>
      {options.map((o) => (
        <button
          key={o.value}
          role="radio"
          aria-checked={value === o.value}
          className={value === o.value ? "on" : ""}
          onClick={() => onChange(o.value)}
          title={o.title}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

/** Door Strength 0-5: five ticks, filled to the level. */
export function DoorMeter({ level, size = "md" }: { level: number; size?: "sm" | "md" }) {
  return (
    <span className={`door-meter door-${size}`} aria-label={`Door Strength ${level} of 5`} title={`Door Strength ${level} of 5`}>
      {[1, 2, 3, 4, 5].map((i) => (
        <i key={i} className={i <= level ? `on l${level}` : ""} />
      ))}
    </span>
  );
}

export function TagInput({
  value,
  onChange,
  suggestions = [],
  placeholder,
  max = 12,
}: {
  value: string[];
  onChange: (v: string[]) => void;
  suggestions?: string[];
  placeholder?: string;
  max?: number;
}) {
  const [draft, setDraft] = useState("");
  const add = (t: string) => {
    const tag = t.trim();
    if (!tag || value.some((v) => v.toLowerCase() === tag.toLowerCase()) || value.length >= max) return;
    onChange([...value, tag]);
    setDraft("");
  };
  const onKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter" || e.key === ",") {
      e.preventDefault();
      add(draft);
    } else if (e.key === "Backspace" && !draft && value.length) {
      onChange(value.slice(0, -1));
    }
  };
  const rest = suggestions.filter((s) => !value.some((v) => v.toLowerCase() === s.toLowerCase()));
  return (
    <div className="taginput">
      <div className="taginput-box">
        {value.map((t) => (
          <span key={t} className="tag">
            {t}
            <button aria-label={`Remove ${t}`} onClick={() => onChange(value.filter((x) => x !== t))}>
              <X size={11} />
            </button>
          </span>
        ))}
        <input value={draft} onChange={(e) => setDraft(e.target.value)} onKeyDown={onKey} onBlur={() => add(draft)} placeholder={value.length ? "" : placeholder} />
      </div>
      {rest.length > 0 && (
        <div className="taginput-suggest">
          {rest.map((s) => (
            <button key={s} className="chip" onClick={() => add(s)}>
              + {s}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export function Empty({ icon, title, children }: { icon?: ReactNode; title: string; children?: ReactNode }) {
  return (
    <div className="empty">
      {icon && <div className="empty-icon">{icon}</div>}
      <div className="empty-title">{title}</div>
      {children && <div className="empty-body">{children}</div>}
    </div>
  );
}

/** A scrub slider: the filled part is the value, the label sits inside it, ticks mark the range, a
 *  white handle sits at the edge and the value reads on the right. Press or drag anywhere on it.
 *  A native range input sits underneath for the keyboard and for screen readers. */
export function Scrub({
  label,
  value,
  min,
  max,
  step = 1,
  ticks = 10,
  format = (v) => String(v),
  onChange,
  ariaLabel,
}: {
  label: string;
  value: number;
  min: number;
  max: number;
  step?: number;
  ticks?: number;
  format?: (v: number) => string;
  onChange: (v: number) => void;
  ariaLabel?: string;
}) {
  const root = useRef<HTMLDivElement>(null);
  const labelEl = useRef<HTMLSpanElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [lw, setLw] = useState(label.length * 7.5 + 30);
  const VW = 58; // room for the value on the right

  useLayoutEffect(() => {
    const measure = () => labelEl.current && setLw(Math.ceil(labelEl.current.offsetWidth) + 30);
    measure();
    document.fonts?.ready.then(measure).catch(() => undefined);
  }, [label]);

  const p = max === min ? 0 : Math.min(1, Math.max(0, (value - min) / (max - min)));
  const setFromX = (clientX: number) => {
    const el = root.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    const x0 = r.left + lw;
    const x1 = r.right - VW;
    const t = x1 > x0 ? Math.min(1, Math.max(0, (clientX - x0) / (x1 - x0))) : 0;
    const next = Math.min(max, Math.max(min, min + Math.round((t * (max - min)) / step) * step));
    if (next !== value) onChange(next);
  };

  return (
    <div
      ref={root}
      className={`sld${dragging ? " dragging" : ""}`}
      style={{ "--p": p, "--lw": `${lw}px`, "--vw": `${VW}px` } as React.CSSProperties}
      onPointerDown={(e) => {
        if (e.button !== 0) return;
        e.currentTarget.setPointerCapture(e.pointerId);
        setDragging(true);
        setFromX(e.clientX);
        input.current?.focus({ preventScroll: true });
      }}
      onPointerMove={(e) => dragging && setFromX(e.clientX)}
      onPointerUp={() => setDragging(false)}
      onPointerCancel={() => setDragging(false)}
      onLostPointerCapture={() => setDragging(false)}
    >
      <span className="sld-fill" aria-hidden />
      <span className="sld-ticks" aria-hidden>
        {Array.from({ length: ticks }, (_, i) => (
          <i key={i} />
        ))}
      </span>
      <span className="sld-label" ref={labelEl} aria-hidden>
        {label}
      </span>
      <span className="sld-handle" aria-hidden />
      <span className="sld-value" aria-hidden>
        {format(value)}
      </span>
      <input
        ref={input}
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        aria-label={ariaLabel ?? label}
        aria-valuetext={format(value)}
        onChange={(e) => onChange(Number(e.target.value))}
      />
    </div>
  );
}

/** The list of a menu button: focus starts on its first item, the arrow keys, Home and End move
 *  through it, and Tab leaves it. Its items carry role="menuitem". */
export function MenuList({ className, label, onClose, children }: { className: string; label: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  const items = () => [...(ref.current?.querySelectorAll<HTMLElement>("[role=menuitem]") ?? [])];
  useEffect(() => items()[0]?.focus({ preventScroll: true }), []); // eslint-disable-line react-hooks/exhaustive-deps
  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key === "Tab") return onClose(); // the focus is back on the button, and Tab goes on from there
    const all = items();
    const at = all.indexOf(document.activeElement as HTMLElement);
    const to = { ArrowDown: (at + 1) % all.length, ArrowUp: (at - 1 + all.length) % all.length, Home: 0, End: all.length - 1 }[e.key];
    if (to === undefined) return;
    e.preventDefault();
    e.stopPropagation(); // the list behind uses the arrows too
    all[to].focus();
  };
  return (
    <div className={className} role="menu" aria-label={label} ref={ref} onKeyDown={onKeyDown}>
      {children}
    </div>
  );
}
