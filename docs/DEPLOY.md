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

## Google Calendar reminders (optional)
Without these settings the feature is hidden and everything else works.
1. In [Google Cloud Console](https://console.cloud.google.com), create or pick a project. Under **APIs &
   Services → Library**, enable **Google Calendar API**.
2. Under **Google Auth Platform**: fill in **Branding** (app name, support email; for a public app also the
   home page, a privacy policy link and the domain) and choose **External** under **Audience**.
3. Under **Data Access**, add only `https://www.googleapis.com/auth/calendar.app.created`. Note which group
   the console puts it in: if it is listed as sensitive, Google must verify the app (step 6).
4. Under **Clients**, create a client of type **Web application**. Authorised redirect URIs, exactly:
   `http://localhost:5173/api/calendar/callback` for development and
   `https://<your-service>.onrender.com/api/calendar/callback` for the live site. No JavaScript origins are needed.
5. Set `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` and `GOOGLE_REDIRECT_URI` in `.env` locally, and in Render
   under service → Environment. The redirect address must be on the address students open.
6. While the app's publishing status is **Testing**, only the test users you list (up to 100) can connect.
   To open it to everyone, press **Publish app**. If the scope is sensitive, an unverified app shows a
   warning and is limited to 100 users in total until Google has verified it.

A restart or a sleeping free instance forgets connections; the student connects again.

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
  service that already exists, add new ones (such as `GOOGLE_*` or `TELEGRAM_WEBHOOK_URL`) by hand under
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
