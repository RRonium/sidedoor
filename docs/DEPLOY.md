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
   foot of the app's sidebar should read "Powered by TinyFish" with a green dot (it says "TinyFish key
   missing in .env" when the key is not set).

## The API key
- It lives only in Render (service → Environment). It is never in the repo; `.env` is git-ignored.
- To change it: service → Environment → edit `TINYFISH_API_KEY` → save. Render redeploys.
- If a key was ever committed or pasted somewhere public, create a new one in TinyFish and delete the old one.

## Good to know
- **Free plan sleeps.** After 15 minutes without visitors the service stops; the next visit takes
  about a minute to wake it. Open the site a couple of minutes before a demo, or move the service
  to a paid instance for the day.
- **A public link spends your credits.** Anyone with the URL can run searches. `render.yaml` sets
  `DAILY_BUDGET_USD=2` (paid TinyFish calls stop for the day at that amount; free Search and Fetch
  continue), and only one search runs at a time. The "Watch" command creates a daily TinyMonitor on
  your account; delete monitors you do not want in the TinyFish dashboard.
- **One instance only.** Search results and the one-at-a-time lock live in memory, so keep it at a
  single instance (the default).
- **Disk is temporary.** Playbooks and the cost ledger start empty after each restart. Nothing else is stored.
- **Screenshots work in the image.** The Dockerfile installs the `[browser]` extra (Playwright's
  client, no browser download), so the "Screenshot" button is available. Each one opens a TinyBrowser
  session, which is a paid call counted against `DAILY_BUDGET_USD`.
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
