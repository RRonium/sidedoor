import { create } from "zustand";
import { useStore } from "./store";
import { SESSION_KEY, accountsOn, supabase } from "./supabase";
import { startSync, stopSync, syncNow, unsynced } from "./sync";

export type AccountView = "signin" | "signup" | "forgot" | "reset";
export const MIN_PASSWORD = 8;

interface Auth {
  ready: boolean; // the stored session has been looked at
  user: { id: string; email: string } | null;
  view: AccountView | null; // which account dialog is open
  open: (view: AccountView | null) => void;
}
export const useAuth = create<Auth>((set) => ({ ready: false, user: null, view: null, open: (view) => set({ view }) }));

/** What went wrong, in plain words. Null means it worked. */
type Outcome = string | null;
const MESSAGES: Record<string, string> = {
  invalid_credentials: "That email and password do not match an account.",
  email_not_confirmed: "Confirm your email first: open the link we sent you, then sign in.",
  user_already_exists: "There is already an account with this email. Sign in instead.",
  email_exists: "There is already an account with this email. Sign in instead.",
  email_address_invalid: "That email address is not accepted. Check it for typing mistakes.",
  weak_password: "That password is too easy to guess. Use a longer one.",
  same_password: "That is already your password. Choose a different one.",
  signup_disabled: "New accounts are switched off at the moment.",
  over_request_rate_limit: "Too many tries. Wait a few minutes, then try again.",
  over_email_send_rate_limit: "Too many emails were sent. Wait a while, then try again.",
  session_not_found: "This link has expired. Ask for a new one.",
};
function explain(err: unknown): string {
  const e = err as { code?: string; name?: string };
  if (e.code && MESSAGES[e.code]) return MESSAGES[e.code];
  if (e.name === "AuthSessionMissingError") return MESSAGES.session_not_found;
  if (e.name === "AuthRetryableFetchError" || err instanceof TypeError) return "The account service did not answer. Check your connection, then try again.";
  return "That did not work. Try again in a minute.";
}
async function attempt(run: (auth: Awaited<ReturnType<typeof supabase>>["auth"]) => Promise<{ error: unknown }>): Promise<Outcome> {
  try {
    const { error } = await run((await supabase()).auth);
    return error ? explain(error) : null;
  } catch (err) {
    return explain(err);
  }
}

export const signIn = (email: string, password: string) => attempt((a) => a.signInWithPassword({ email, password }));

/** `confirm` is true when the project wants the address confirmed before the first sign-in. */
export async function signUp(email: string, password: string): Promise<{ error: Outcome; confirm: boolean }> {
  let confirm = false;
  const error = await attempt(async (a) => {
    const r = await a.signUp({ email, password, options: { emailRedirectTo: window.location.origin } });
    confirm = !r.error && !r.data.session;
    return r;
  });
  return { error, confirm };
}

export const sendReset = (email: string) => attempt((a) => a.resetPasswordForEmail(email, { redirectTo: window.location.origin }));
export const setPassword = (password: string) => attempt((a) => a.updateUser({ password }));

/** Signs out of this browser. Returns how many changes are not uploaded yet, and stops there unless
 *  `anyway`, because signing out clears them. */
export async function signOut(anyway = false): Promise<number> {
  if (!anyway) {
    if (unsynced()) await syncNow();
    if (unsynced()) return unsynced();
  }
  await attempt((a) => a.signOut({ scope: "local" })); // clears this browser even when offline
  return 0;
}

let started = false;
/** Call once when the app starts. Does nothing when accounts are not configured. */
export async function startAuth() {
  if (!accountsOn || started) return;
  started = true;
  // A used or expired email link comes back with the reason in the address.
  const badLink = /[#&]error_code=/.test(window.location.hash);
  try {
    const { auth } = await supabase();
    auth.onAuthStateChange((event, session) => {
      const user = session?.user ? { id: session.user.id, email: session.user.email ?? "" } : null;
      const was = useAuth.getState().user;
      if (was?.id !== user?.id || was?.email !== user?.email) useAuth.setState({ user });
      useAuth.setState({ ready: true });
      if (event === "PASSWORD_RECOVERY") useAuth.setState({ view: "reset" });
      if (user) startSync(user.id);
      // No session at start can also mean the refresh could not reach the server: then the stored
      // session is still there, and nothing is cleared.
      else if (event === "SIGNED_OUT" || !localStorage.getItem(SESSION_KEY)) stopSync();
    });
    if (badLink) {
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
      useStore.getState().notify("That link has expired or was already used.", "err");
      useAuth.setState({ view: "forgot" });
    }
  } catch {
    started = false; // the client did not load; the app works signed out, and signing in tries again
    useAuth.setState({ ready: true });
  }
}
