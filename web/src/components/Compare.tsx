import type { ReactNode } from "react";
import { X } from "lucide-react";
import { useShallow } from "zustand/react/shallow";
import { MAX_COMPARE, useMine } from "../lib/mine";
import { useStore } from "../lib/store";
import { daysLabel, deadlineLabel, fmtDeadline, fmtRange, SOURCE_LABEL } from "../lib/format";
import type { HackEvent } from "../lib/types";
import { ViewHeader } from "./Header";
import { DoorMeter } from "./ui";

const none = <span className="dim">not stated</span>;

/** Up to three hackathons side by side, fact by fact. No winner is picked: the rows are what the
 *  pages state, in the same words as the details pane. */
export function Compare() {
  const ids = useMine((m) => m.compare);
  const events = useStore(useShallow((s) => ids.map((id) => s.events.find((e) => e.id === id)).filter((e): e is HackEvent => !!e)));
  const open = (id: string) => {
    const st = useStore.getState();
    st.select(id);
    st.setView("radar");
  };
  const rows: [string, (e: HackEvent) => ReactNode][] = [
    ["Deadline", (e) => (e.registration_deadline ? <><b>{daysLabel(e.days_left).text}</b><br />{deadlineLabel(e)}<br />{fmtDeadline(e)}</> : none)],
    ["Event dates", (e) => (e.start_date || e.end_date ? fmtRange(e) : none)],
    ["Format", (e) => (e.mode !== "not stated" ? e.mode : none)],
    ["Venue", (e) => e.venue || none],
    ["Team size", (e) => e.team_size || none],
    ["Entry fee", (e) => e.fee || (e.is_paid === false ? "marked free" : e.is_paid ? "marked paid" : none)],
    ["Prize pool", (e) => e.prize_pool || none],
    ["Registered so far", (e) => (e.register_count ? e.register_count.toLocaleString("en-IN") : none)],
    ["Can you enter", (e) => <><b>{e.eligibility_label}</b><br />{e.eligibility_reason}</>],
    ["Path to a job", (e) => <><DoorMeter level={e.door.level} /> {e.door.label}{e.door.quote && <><br />“{e.door.quote}”</>}</>],
    ["Themes", (e) => (e.themes.length ? e.themes.join(", ") : none)],
    ["Link checked", (e) => (e.status === "open" ? "checked open" : e.status)],
    ["Listed on", (e) => e.sources.map((s) => SOURCE_LABEL[s] ?? s).join(", ")],
  ];
  return (
    <section className="page compare" aria-label="Compare">
      <ViewHeader title="Compare" count={events.length || null}>
        {events.length > 0 && (
          <button className="btn btn-quiet btn-sm" onClick={() => useMine.getState().clearCompare()}>
            Clear
          </button>
        )}
      </ViewHeader>
      {events.length === 0 ? (
        <div className="d-empty">
          <b>Nothing to compare yet</b>
          <p>Open a hackathon and press Compare. Up to {MAX_COMPARE} can sit side by side.</p>
          <div className="d-empty-actions">
            <button className="btn btn-primary btn-md" onClick={() => useStore.getState().setView("radar")}>
              Go to all hackathons
            </button>
          </div>
        </div>
      ) : (
        <div className="panel-body">
          <table className="cmp">
            <thead>
              <tr>
                <td />
                {events.map((e) => (
                  <th key={e.id} scope="col">
                    <button className="link-btn" onClick={() => open(e.id)} title="Open its details">
                      {e.event_name}
                    </button>
                    <span>{e.organiser ?? "organiser not stated"}</span>
                    <button className="icon-btn sm" onClick={() => useMine.getState().toggleCompare(e.id)} aria-label={`Remove ${e.event_name} from the comparison`}>
                      <X size={13} />
                    </button>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map(([name, cell]) => (
                <tr key={name}>
                  <th scope="row">{name}</th>
                  {events.map((e) => (
                    <td key={e.id}>{cell(e)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mine-lead">Each cell is what the hackathon's page or feed states. SideDoor does not pick one for you.</p>
        </div>
      )}
    </section>
  );
}
