import type { SupabaseClient } from "@supabase/supabase-js";

/** Accounts are optional: without both values the app has no account controls and loads no client.
 *  Both are public by design. What a student can reach is decided by the rules in supabase/schema.sql. */
const PROJECT_URL = (import.meta.env.VITE_SUPABASE_URL as string | undefined)?.trim();
const PUBLISHABLE_KEY = (import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY as string | undefined)?.trim();
export const accountsOn = !!PROJECT_URL && !!PUBLISHABLE_KEY;

/** Where the client keeps the session in this browser. */
export const SESSION_KEY = "sidedoor.auth.v1";

let client: Promise<SupabaseClient> | undefined;

export function supabase(): Promise<SupabaseClient> {
  client ??= import("@supabase/supabase-js").then(
    ({ createClient }) => createClient(PROJECT_URL!, PUBLISHABLE_KEY!, { auth: { storageKey: SESSION_KEY } }),
    (err) => {
      client = undefined; // the file did not load (offline): the next call tries again
      throw err;
    },
  );
  return client;
}
