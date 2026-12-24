import { useState, type FormEvent } from "react";
import { CircleUser } from "lucide-react";
import { useShallow } from "zustand/react/shallow";
import { MIN_PASSWORD, sendReset, setPassword, signIn, signOut, signUp, startAuth, useAuth, type AccountView } from "../lib/auth";
import { useStore } from "../lib/store";
import { accountsOn } from "../lib/supabase";
import { answerAsk, syncNow, useSync } from "../lib/sync";
import { Menu } from "./Header";
import { Sheet } from "./Sheet";
import { Button } from "./ui";

/** Top bar: "Sign in", or the account menu. Absent when accounts are not configured. */
export function AccountButton() {
  const { user, ready } = useAuth(useShallow((a) => ({ user: a.user, ready: a.ready })));
  if (!accountsOn || !ready) return null;
  if (!user)
    return (
      <button className="btn btn-quiet btn-sm ac-top" onClick={() => { void startAuth(); useAuth.getState().open("signin"); }}>
        <CircleUser size={14} /> Sign in
      </button>
    );
  return (
    <Menu label="Account" icon={<CircleUser size={14} />} title={user.email} width={290}>
      {(close) => <AccountMenu email={user.email} close={close} />}
    </Menu>
  );
}

function AccountMenu({ email, close }: { email: string; close: () => void }) {
  const { status, error } = useSync(useShallow((s) => ({ status: s.status, error: s.error })));
  const [left, setLeft] = useState(0);
  const [busy, setBusy] = useState(false);
  const leave = async (anyway: boolean) => {
    setBusy(true);
    const n = await signOut(anyway);
    setBusy(false);
    setLeft(n);
    if (n) return;
    close();
    useStore.getState().notify("Signed out. The items in your account were cleared from this browser.");
  };
  return (
    <div className="ac-menu">
      <b className="ac-email">{email}</b>
      <p className="ac-note" role="status">
        {status === "error" ? error : status === "syncing" ? "Syncing…" : "Saved hackathons and calendar entries are synced."}
      </p>
      {left > 0 && (
        <p className="warn-note">
          {left} change{left === 1 ? " has" : "s have"} not reached your account. Signing out now loses {left === 1 ? "it" : "them"}.
        </p>
      )}
      <div className="ac-foot">
        {status === "error" && <Button size="sm" onClick={() => void syncNow()}>Try again</Button>}
        <span className="grow" />
        <Button size="sm" variant={left ? "danger" : "default"} disabled={busy} onClick={() => void leave(left > 0)}>
          {left ? "Sign out anyway" : "Sign out"}
        </Button>
      </div>
    </div>
  );
}

const TITLES: Record<AccountView, string> = { signin: "Sign in", signup: "Create an account", forgot: "Reset your password", reset: "Choose a new password" };

/** The account dialogs, and the question about items made before signing in. Mounted once in App. */
export function AccountDialogs() {
  const { view, user } = useAuth(useShallow((a) => ({ view: a.view, user: a.user })));
  const { ask, status } = useSync(useShallow((s) => ({ ask: s.ask, status: s.status })));
  if (!accountsOn) return null;
  if (view) return <AccountForm view={view} />;
  if (user && ask > 0 && status === "synced") return <AskUpload count={ask} email={user.email} />;
  return null;
}

function AskUpload({ count, email }: { count: number; email: string }) {
  const one = count === 1;
  return (
    <Sheet title={`Add ${one ? "this item" : `these ${count} items`} to your account?`} onClose={() => answerAsk("later")}>
      <p className="ac-note">
        {one ? "One saved hackathon or calendar entry was" : `${count} saved hackathons and calendar entries were`} made in this browser before you signed in. Adding {one ? "it" : "them"} to {email} shows {one ? "it" : "them"} on your other devices.
      </p>
      <div className="ac-foot">
        <span className="grow" />
        <Button variant="ghost" onClick={() => answerAsk("keep")}>Keep in this browser only</Button>
        <Button variant="primary" onClick={() => answerAsk("add")}>Add to my account</Button>
      </div>
    </Sheet>
  );
}

function AccountForm({ view }: { view: AccountView }) {
  const [email, setEmail] = useState("");
  const [password, setPass] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sent, setSent] = useState<string | null>(null);
  const go = (to: AccountView | null) => {
    setError(null);
    useAuth.getState().open(to);
  };
  const close = () => go(null);
  const done = (text: string) => {
    close();
    useStore.getState().notify(text, "ok");
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    const to = email.trim();
    if (view !== "reset" && !/^\S+@\S+\.\S+$/.test(to)) return setError("Enter your email address.");
    if (view === "signin" && !password) return setError("Enter your password.");
    if ((view === "signup" || view === "reset") && password.length < MIN_PASSWORD) return setError(`Use at least ${MIN_PASSWORD} characters.`);
    setBusy(true);
    setError(null);
    let failed: string | null = null;
    if (view === "signin") {
      failed = await signIn(to, password);
      if (!failed) done("Signed in.");
    } else if (view === "signup") {
      const r = await signUp(to, password);
      failed = r.error;
      if (r.confirm) setSent(`Open the link we sent to ${to} to finish. If you already have an account, sign in instead.`);
      else if (!failed) done("Account created. You are signed in.");
    } else if (view === "forgot") {
      failed = await sendReset(to);
      if (!failed) setSent(`If ${to} has an account, a link to choose a new password is on its way.`);
    } else {
      failed = await setPassword(password);
      if (!failed) done("Password changed.");
    }
    setBusy(false);
    setError(failed);
  };

  return (
    <Sheet title={sent ? "Check your email" : TITLES[view]} onClose={close}>
      {sent ? (
        <>
          <p className="ac-note" role="status">{sent}</p>
          <div className="ac-foot">
            <span className="grow" />
            <Button variant="primary" onClick={close}>Close</Button>
          </div>
        </>
      ) : (
        <>
          {view === "signup" && <p className="ac-note">An account keeps your saved hackathons and calendar entries on every device you sign in on. Your email and those items are stored with Supabase. Your student profile is not.</p>}
          {view === "forgot" && <p className="ac-note">We email you a link to choose a new password.</p>}
          <form className="ac-form" onSubmit={(e) => void submit(e)} noValidate>
            {view !== "reset" && (
              <label className="field">
                <span>Email</span>
                <input type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} />
              </label>
            )}
            {view !== "forgot" && (
              <label className="field">
                <span>{view === "signin" ? "Password" : `Password, at least ${MIN_PASSWORD} characters`}</span>
                <input type="password" autoComplete={view === "signin" ? "current-password" : "new-password"} value={password} onChange={(e) => setPass(e.target.value)} />
              </label>
            )}
            {error && <small className="err" role="alert">{error}</small>}
            <div className="ac-foot">
              {view === "signin" && <button type="button" className="ac-link" onClick={() => go("forgot")}>Forgot password</button>}
              {(view === "signup" || view === "forgot") && <button type="button" className="ac-link" onClick={() => go("signin")}>Sign in instead</button>}
              <span className="grow" />
              {view === "signin" && <Button variant="ghost" onClick={() => go("signup")}>Create an account</Button>}
              <Button variant="primary" type="submit" disabled={busy}>
                {{ signin: "Sign in", signup: "Create account", forgot: "Send link", reset: "Save password" }[view]}
              </Button>
            </div>
          </form>
        </>
      )}
    </Sheet>
  );
}
