import { useEffect, useId, useState } from "react";
import { CalendarPlus, Check, ExternalLink } from "lucide-react";
import { useShallow } from "zustand/react/shallow";
import { itemKey, LEADS, useCalendar, type DateKey, type LeadDays, type ReminderItem, type ReminderOptions } from "../lib/calendar";
import { fmtTime, hostOf } from "../lib/format";
import "../styles/calendar.css";

/* Two pieces, both free-standing and both empty when the server has no Google settings:
   <CalendarConnect /> in the profile step, <AddReminder item={...} /> on a hackathon or internship.
   All behaviour is in lib/calendar.ts. */

function useLoaded() {
  useEffect(() => void useCalendar.getState().load(), []);
}

function ConnectButton({ primary = false }: { primary?: boolean }) {
  const { connecting, linked } = useCalendar(useShallow((c) => ({ connecting: c.connecting, linked: c.linked })));
  const { connect, cancelConnect } = useCalendar.getState();
  if (connecting)
    return (
      <button type="button" className="btn btn-default btn-md" onClick={cancelConnect}>
        <span className="mini-spinner" /> Waiting for Google. Cancel
      </button>
    );
  return (
    <button type="button" className={`btn btn-${primary ? "primary" : "default"} btn-md`} onClick={connect}>
      <CalendarPlus size={13} /> {linked ? "Reconnect Google Calendar" : "Connect Google Calendar"}
    </button>
  );
}

/** The optional step at first run, and in the profile sheet afterwards. */
export function CalendarConnect() {
  useLoaded();
  const c = useCalendar(useShallow((x) => ({ available: x.available, connected: x.connected, linked: x.linked, message: x.message })));
  if (!c.available) return null;
  return (
    <section className="ob-section gc-connect" aria-label="Google Calendar">
      <div className="ob-label">
        <span>
          <CalendarPlus size={13} /> Google Calendar
        </span>
        <em>optional · skip it and everything else works the same</em>
      </div>
      <p className="gc-text">
        Connect your Google account to add reminders for hackathons and internships you choose. SideDoor makes its own “SideDoor” calendar in your account and cannot see your other
        events. Nothing is added until you click on an item. The connection lasts about an hour, then you reconnect when you next need it.
      </p>
      <div className="gc-row">
        {c.connected ? (
          <span className="gc-ok" role="status">
            <Check size={13} /> Connected
          </span>
        ) : (
          <ConnectButton />
        )}
        {(c.connected || c.linked) && (
          <button type="button" className="link-btn" onClick={() => void useCalendar.getState().disconnect()}>
            Disconnect
          </button>
        )}
      </div>
      {c.message && <p className="gc-msg" role="status">{c.message}</p>}
    </section>
  );
}

/** "Remind me" on one hackathon or internship. Give it `key={id}` where the item can change in place. */
export function AddReminder({ item }: { item: ReminderItem }) {
  useLoaded();
  const { available, added } = useCalendar(useShallow((c) => ({ available: c.available, added: c.added[itemKey(item)] })));
  const [open, setOpen] = useState(false);
  if (!available) return null;
  return (
    <>
      <button type="button" className={`btn btn-default btn-md gc-open${added ? " on" : ""}`} onClick={() => setOpen(!open)} aria-expanded={open}>
        {added ? <Check size={13} /> : <CalendarPlus size={13} />} {added ? "Reminder added" : "Remind me"}
      </button>
      {open && <ReminderForm item={item} />}
    </>
  );
}

function ReminderForm({ item }: { item: ReminderItem }) {
  const id = useId();
  const { connected, message, added } = useCalendar(useShallow((c) => ({ connected: c.connected, message: c.message, added: c.added[itemKey(item)] })));
  const [opts, setOpts] = useState<ReminderOptions | null>(null);
  const [date, setDate] = useState<DateKey>("own");
  const [ownDate, setOwnDate] = useState("");
  const [lead, setLead] = useState<LeadDays>(1);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    useCalendar
      .getState()
      .options(item)
      .then((o) => {
        if (!live) return;
        setOpts(o);
        setDate(o.dates[0]?.key ?? "own");
      })
      .catch((e: Error) => live && setError(e.message));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [item.kind, item.id, item.searchId]);
  useEffect(() => {
    if (connected) setError(null); // reconnecting answers "connect again"
  }, [connected]);

  if (!opts) return <div className="gc-panel">{error ? <p className="gc-msg err" role="alert">{error}</p> : <span className="mini-spinner" aria-label="Loading" />}</div>;
  if (opts.blocked) return <div className="gc-panel"><p className="gc-text">{opts.blocked}</p></div>;

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      await useCalendar.getState().add(item, { date, ownDate, leadDays: lead });
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
  };

  return (
    <div className="gc-panel" role="group" aria-label="Add a Google Calendar reminder">
      {opts.dates.length === 0 && <p className="gc-text">The source gives no upcoming date that SideDoor could read. You can pick a day yourself.</p>}
      <div className="gc-dates">
        {opts.dates.map((d) => (
          <label key={d.key} className="gc-date">
            <input type="radio" name={id} checked={date === d.key} onChange={() => setDate(d.key)} />
            <span>
              <b>{d.label}</b> {d.when}
              {d.source_url && (
                <small>
                  from{" "}
                  <a href={d.source_url} target="_blank" rel="noreferrer">
                    {hostOf(d.source_url)}
                  </a>
                  {d.read_at && `, read ${fmtTime(d.read_at)} IST`}
                </small>
              )}
            </span>
          </label>
        ))}
        <label className="gc-date">
          <input type="radio" name={id} checked={date === "own"} onChange={() => setDate("own")} />
          <span>
            <b>A day I pick</b>
            <small>your own date, not the organiser’s</small>
          </span>
        </label>
        {date === "own" && <input className="gc-own" type="date" value={ownDate} onChange={(e) => setOwnDate(e.target.value)} aria-label="Day for the reminder" />}
      </div>
      <p className="gc-text">{opts.note}</p>
      <div className="gc-row">
        <select value={lead} onChange={(e) => setLead(Number(e.target.value) as LeadDays)} aria-label="When to remind me">
          {LEADS.map((n) => (
            <option key={n} value={n}>
              {n === 7 ? "1 week" : `${n} day${n === 1 ? "" : "s"}`} before
            </option>
          ))}
        </select>
        {connected ? (
          <button type="button" className="btn btn-primary btn-md" onClick={() => void submit()} disabled={busy || (date === "own" && !ownDate)}>
            {busy ? "Adding…" : added ? "Update the reminder" : "Add to Google Calendar"}
          </button>
        ) : (
          <ConnectButton primary />
        )}
      </div>
      {(error || (!connected && message)) && <p className="gc-msg err" role="alert">{error ?? message}</p>}
      {added && !error && (
        <p className="gc-ok" role="status">
          <Check size={13} />
          <span>
            {added.created ? "Added" : "Updated"} for {added.when}
            {added.own_date ? ", the day you picked" : ""}.{" "}
            {added.notify_at ? `Google will notify you on ${fmtTime(added.notify_at)} IST.` : "It is too close for a notification."}{" "}
            {added.link && (
              <a href={added.link} target="_blank" rel="noreferrer">
                Open it <ExternalLink size={11} />
              </a>
            )}
          </span>
        </p>
      )}
    </div>
  );
}
