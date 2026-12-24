import { useState, type FormEvent } from "react";
import { CalendarCheck, CalendarPlus } from "lucide-react";
import { checkDraft, finishDraft, YOUR_DATE, type Draft, type Mark } from "../lib/marks";
import { useMine } from "../lib/mine";
import { useStore } from "../lib/store";
import { Sheet } from "./Sheet";
import { Button } from "./ui";

/** "Mark on calendar" on a hackathon or an internship; once marked, it opens the entry to edit. */
export function MarkButton({ offer, size = "md" }: { offer: () => Draft; size?: "sm" | "md" }) {
  const [open, setOpen] = useState<Draft | null>(null);
  const id = offer().id;
  const mark = useMine((m) => m.marks[id]);
  return (
    <>
      <button className={`btn btn-default btn-${size}${mark ? " on" : ""}`} onClick={() => setOpen(offer())} title={mark ? "Edit or remove the calendar entry" : "Put the date on your SideDoor calendar"}>
        {mark ? <CalendarCheck size={13} /> : <CalendarPlus size={13} />} {mark ? "On calendar" : "Mark on calendar"}
      </button>
      {open && <MarkForm offered={open} onClose={() => setOpen(null)} />}
    </>
  );
}

/** Add or change one calendar entry. `offered` is what SideDoor read, or an empty entry. */
export function MarkForm({ offered, onClose }: { offered: Draft; onClose: () => void }) {
  const [mark] = useState<Mark | undefined>(() => useMine.getState().marks[offered.id]);
  const [d, setD] = useState<Draft>(mark ?? offered);
  const [touched, setTouched] = useState(false);
  const errors = touched ? checkDraft(d) : {};
  const set = (p: Partial<Draft>) => setD((x) => ({ ...x, ...p }));
  // Untouched dates of an existing entry keep its own label, so editing a note does not relabel it.
  const base = mark && mark.date === d.date && mark.end === (d.end || undefined) && mark.time === (d.time || undefined) ? mark : offered;
  const label = finishDraft(d, base).label;

  const submit = (e: FormEvent) => {
    e.preventDefault();
    setTouched(true);
    if (Object.keys(checkDraft(d)).length) return;
    useMine.getState().setMark(finishDraft(d, base, mark?.addedAt));
    useStore.getState().notify(mark ? "Calendar entry changed." : "Added to your SideDoor calendar.", "ok");
    onClose();
  };
  const remove = () => {
    useMine.getState().removeMark(offered.id);
    useStore.getState().notify("Removed from your SideDoor calendar.");
    onClose();
  };
  const field = (key: "title" | "date" | "end" | "time" | "url", name: string, type: string, placeholder?: string) => (
    <label className={`field${key === "title" || key === "url" ? " ac-wide" : ""}`}>
      <span>{name}</span>
      <input type={type} value={d[key] ?? ""} onChange={(e) => set({ [key]: e.target.value })} placeholder={placeholder} aria-invalid={!!errors[key]} />
      {errors[key] && <small className="err">{errors[key]}</small>}
    </label>
  );

  return (
    <Sheet title={mark ? "Edit calendar entry" : d.kind === "own" ? "Add calendar entry" : "Mark on calendar"} onClose={onClose}>
      <form className="ac-form ac-grid" onSubmit={submit} noValidate>
        {field("title", "Title", "text")}
        {field("date", "Date", "date")}
        {field("end", "Ends (optional)", "date")}
        {field("time", "Time, IST (optional)", "time")}
        {d.kind !== "own" && (
          <p className="ac-note ac-wide" data-label={label}>
            {label !== YOUR_DATE ? (
              <><b>{label}</b>, as SideDoor read it. Confirm it on the official page.</>
            ) : offered.date ? (
              <>You changed the date, so it is labelled <b>your date</b>.</>
            ) : (
              <>SideDoor has no date for this. The one you pick is labelled <b>your date</b>.</>
            )}
          </p>
        )}
        {field("url", "Link (optional)", "url", "https://")}
        <label className="field ac-wide">
          <span>Note (optional)</span>
          <textarea rows={3} value={d.note ?? ""} onChange={(e) => set({ note: e.target.value })} aria-invalid={!!errors.note} />
          {errors.note && <small className="err">{errors.note}</small>}
        </label>
        <div className="ac-foot ac-wide">
          {mark && <Button variant="danger" onClick={remove}>Remove</Button>}
          <span className="grow" />
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button variant="primary" type="submit">{mark ? "Save changes" : "Add to calendar"}</Button>
        </div>
      </form>
    </Sheet>
  );
}
