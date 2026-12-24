# Deploy SideDoor (Render, about 10 minutes)

SideDoor deploys as **one web service**: the Dockerfile builds the web app, then runs the API, and
the API serves the web app. One URL, one container, one secret (`TINYFISH_API_KEY`).

## Steps
1. Make sure `Dockerfile`, `.dockerignore` and `render.yaml` are in the repo root (next to
   `backend/` and `web/`) and pushed to GitHub.
2. Go to render.com and sign in with GitHub.
3. **New → Blueprint**, pick this repository. Render reads `render.yaml`.
4. Render asks for `TINYFISH_API_KEY`. Paste your key. Apply.
5. Wait for the first build (a few minutes). Open the service URL.
6. Check `https://<your-service>.onrender.com/api/ready`: it should say `"ready": true`, and the
   foot of the app's index drawer (⌘B) should read "Powered by TinyFish" with a green dot (it says "TinyFish key
   missing" when the key is not set). After the first search, `/api/ready` also turns not ready if
   TinyFish refuses the key as invalid or expired.

## The API key
- It lives only in Render (service → Environment). It is never in the repo; `.env` is git-ignored.
- To change it: service → Environment → edit `TINYFISH_API_KEY` → save. Render redeploys.
- If a key was ever committed or pasted somewhere public, create a new one in TinyFish and delete the old one.

## Accounts (optional)
Students can sign in with an email and password so their saved hackathons and calendar entries follow
them. The browser talks to Supabase directly; SideDoor's server is not involved. Without the two values
below the app has no account controls and everything stays in the browser.

1. Create a Supabase project and run `supabase/schema.sql` in its SQL editor, once.
2. In Render (service → Environment) set `VITE_SUPABASE_URL` and `VITE_SUPABASE_PUBLISHABLE_KEY`
   (Supabase → Project Settings → API keys, the one starting `sb_publishable_`). Never use a secret key: both
   values are part of the public page. They are read while the image is built, so changing one needs a new build.
3. In Supabase → Authentication → URL Configuration, set the Site URL to the site's address and add the same
   address to the redirect URLs, without a slash at the end. Links in emails lead there.
4. Set up an email sender (Authentication → Emails → SMTP). Supabase's own sender only reaches the project's
   team members, so without this a student cannot confirm an address or reset a password.
5. Keep "Confirm email" on (Authentication → Sign In / Providers). With it off, anyone can sign up with an
   address that is not theirs.

Before a public launch, also add a way to delete an account and a privacy notice. Neither exists yet.
A free Supabase project is paused after a week without use; signing in and syncing fail until it is restored.

## Good to know
- **Free plan sleeps.** After 15 minutes without visitors the service stops; the next visit takes
  about a minute to wake it. Open the site a couple of minutes before a demo, or move the service
  to a paid instance for the day.
- **A public link spends your credits.** Anyone with the URL can run searches. `render.yaml` sets
  `DAILY_BUDGET_USD=2` (paid TinyFish calls stop for the day at that amount; free Search and Fetch
  continue), and only one search runs at a time. The "Watch" command creates one daily TinyMonitor on
  your account. Before creating it, SideDoor looks for its monitor in your TinyFish account, so a restart does not
  make a second one. Delete it in the TinyFish dashboard if you do not want it.
- **One instance only.** Search results and the one-at-a-time lock live in memory, so keep it at a
  single instance (the default).
- **Disk is temporary.** Playbooks and the cost ledger start empty after each restart. Before the first
  paid agent run, SideDoor reads today's runs back from TinyFish, so the daily cap still counts them.
- **Screenshots are off until you ask for them.** The image has what they need (Playwright's client, no
  browser download). Set `ENABLE_BROWSER_RECEIPTS=true` under service → Environment to show the "Screenshot"
  button. Each one opens a TinyBrowser session, a paid call counted against `DAILY_BUDGET_USD`.
- **Render asks for secrets once.** `sync: false` values are asked for only when the Blueprint is first created. On a
  service that already exists, add new ones (such as `TELEGRAM_WEBHOOK_URL`) by hand under
  service → Environment.
- **Only the built site is public.** The route that serves the web app resolves every path and
  serves nothing outside `web/dist`. If you deployed a build from before 0.4.0, redeploy and rotate
  your TinyFish key: that build could be made to return other files from the server.

## Other hosts
Any host that runs a Dockerfile works (Railway, Fly.io, a VM). Set `TINYFISH_API_KEY`; the image
listens on `0.0.0.0:$PORT` (default 10000).

## Run the same image locally
```bash
docker build -t sidedoor .
docker run --rm -p 10000:10000 -e TINYFISH_API_KEY=your-key sidedoor
# open http://localhost:10000
```
