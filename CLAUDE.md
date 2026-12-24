# CLAUDE.md: working in the SideDoor repo

SideDoor is a hackathon and internship finder for students, built on TinyFish.
A student enters a short profile and gets checked hackathons they can enter, including a
separate list of those that can lead to a job, and internships matched to their skills.
It also helps them prepare for and keep track of the events they choose.
The hackathon SideDoor won was organised by
GDG On Campus VIT Vellore x TinyFish.

Read this before changing code (people and AI assistants alike). The rules in
[GUARDRAILS.md](GUARDRAILS.md) are not optional.

## Google Calendar reminders (built; tested offline only, never run against real Google)
Optional. Hidden unless `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` and `GOOGLE_REDIRECT_URI` are all
set (setup in `docs/DEPLOY.md`). Connecting is offered in the profile step; a click on a hackathon or
internship then adds one reminder to a "SideDoor" calendar in the student's account. Dates and titles
come from the server's own results, never from the request. Tests use a stand-in for Google written
from its documentation (`tests/fake_google.py`). The Calendar view and `.ics` downloads are separate.

## Commands
```bash
make setup        # venv + backend deps + web deps; creates .env (add TINYFISH_API_KEY)
make dev          # API :8000 + Vite :5173
make test         # ruff + pytest (offline, under 10 s) + web type-check and build
make ui-check     # Playwright walkthroughs (app, then calendar) on recorded data; screenshots in /tmp/sidedoor-ui
make build        # build web/dist; the API then serves the UI on :8000
make api          # API only (`make web`: Vite only)
make lint         # ruff only
make live-check   # read every source from the real web (free calls; AGENT=1 adds one paid run)
```
Run backend tests from `backend/`: `.venv/bin/python -m pytest -q`. Lint: `.venv/bin/ruff check sidedoor tests`.
CI (`.github/workflows/ci.yml`) runs ruff, pytest and the web build, not `ui-check`.
`ui-check` needs Playwright (not installed by `make setup`; `backend/.venv/bin/pip install playwright`)
and Chrome. It runs on Linux and macOS: `CHROME_PATH` if set, else `/usr/bin/google-chrome` if it
exists, else the installed Chrome that Playwright finds.

## Map
| Path | Owns |
|---|---|
| `backend/sidedoor/tinyfish/client.py` | Every network call: timeouts, retries, breakers, politeness, single-flight, cache, budget, ledger, SSE, run cancel |
| `backend/sidedoor/tinyfish/ladder.py` | Cheapest tier first (playbook → Fetch → Agent lite → Agent stealth), remembers per domain |
| `backend/sidedoor/adapters/` | One file per source (nine). `base.py` holds the contract and `fetch_pages` (parallel, deadline-aware); `common.py` holds `make_event`; `__init__.py` the list of sources |
| `backend/sidedoor/pipeline/` | Pure functions: dates, text, dedupe, eligibility, door, bait, rank, verify, sponsors, export |
| `backend/sidedoor/orchestrator.py` | One search end to end: gate, deadlines, live previews, stages, results |
| `backend/sidedoor/opportunities.py` | Internships for the student's tags: three sources, parsers, tag matching, ranking, SSE |
| `backend/sidedoor/resilience.py` | Backoff, breakers, politeness, LRU, credit guard, search gate |
| `backend/sidedoor/api/` | FastAPI app, error envelope, request-context middleware, SSE response |
| `backend/sidedoor/api/calendar.py` | `/api/calendar/*`: OAuth sign-in, in-memory sessions, one reminder per request |
| `backend/sidedoor/google_calendar.py` | Every call to Google, and nothing else |
| `backend/sidedoor/pipeline/reminders.py` | What a reminder may say and which dates are offered (pure) |
| `backend/sidedoor/obs.py` | Structured logs (search_id, request_id) and metrics |
| `backend/sidedoor/models.py` | `Profile`, events, receipts, status values |
| `backend/sidedoor/config.py` | `Settings`: everything read from the environment or `.env` |
| `backend/sidedoor/store.py` | SQLite: per-domain playbooks and the cost ledger, no personal data |
| `backend/sidedoor/tinyfish/browser_receipts.py` | On-demand page screenshots through TinyBrowser (optional `browser` extra) |
| `backend/sidedoor/prove_it.py`, `hardcode_scan.py` | The live acceptance checks, and the scan for hardcoded event data |
| `backend/sidedoor/live_check.py`, `mcp_server.py` | Command-line check against the real web; SideDoor as MCP tools |
| `backend/tests/conftest.py` | `ReplayTinyFish`: recorded live responses; tests only |
| `backend/tests/ui_harness.py`, `ui_check.py`, `ui_calendar_check.py` | The app served on recorded data, and the browser walkthroughs over it |
| `backend/tests/test_calendar.py`, `fake_google.py` | Calendar tests and the stand-in for Google |
| `web/src/App.tsx` | Which view is on screen, the index drawer and details slide, and global keyboard shortcuts |
| `web/src/lib/api.ts`, `types.ts`, `format.ts` | API calls, shared types, labels and date formatting |
| `web/src/lib/calendar.ts` | All Google Calendar logic, no markup; keeps only "connected before" and the calendar id in localStorage |
| `web/src/components/GoogleCalendar.tsx` | `CalendarConnect` (profile step) and `AddReminder` (on a hackathon or internship); classes `gc-` |
| `web/src/components/Backdrop.tsx` | React wrapper round the scene: owns the canvas, passes it chapter and theme, tints bars and panels |
| `web/src/scene/` | The 3D scene behind the page (WebGL 2, no library): `engine.ts` draws it, `shaders.ts`, `worlds.ts` (each chapter's place, palette and camera), `build.worker.ts` (points, off the main thread). Decoration only |
| `web/src/lib/motion.ts` | Page scrolling, the chapter under the top bar, and how elements enter; respects reduced motion |
| `web/src/lib/store.ts` | Hackathon search state and its SSE handler (every search has a run number; stale messages are dropped) |
| `web/src/lib/opps.ts` | Opportunities state, tags and filters |
| `web/src/lib/mine.ts` | Browser-only state: saved hackathons, stages, notes and to-dos, submission ticks, compare picks, new-since-last-search, loaded prep briefs |
| `backend/sidedoor/pipeline/prep.py` | Prep brief extraction (headings to sections, pure) and Devpost past-edition matching |
| `backend/sidedoor/programmes.py` | Open-source programme pages: first sentence and dated timeline, read live, kept six hours |
| `backend/sidedoor/brief.py` | Builds a prep brief: reads the page if the search did not, asks Devpost for ended editions, caches per search |
| `web/src/components/` | Shell (top bar, floating section pill, index drawer, command menu, toast), Header (chapter title, sticky toolbar, header menus), Sidebar (Filter and Display menus, filter chips), Resizer, EventList, Inspector (details panel: Overview and Prep brief tabs), Prep, Mine (My hackathons), Insights, Compare, Panel (evidence pages), Onboarding (welcome page, profile form and profile sheet), CalendarView, Opportunities, Programmes (open-source programmes), `ui.tsx` (shared controls) |
| `web/src/styles/app.css`, `calendar.css` | The interface in `app.css`, numbered sections listed at its top: tokens, base, controls, top bar and drawer, chapter title, list, details, chapters, welcome and profile, overlays, narrow windows. `calendar.css`: layout of the Google Calendar controls |
| `docs/` | Architecture, design, demo, deploy, Mac setup, team workflow |
| `Dockerfile`, `render.yaml` | One container, API serving the built UI; deployed on Render |

## Invariants (break one and the PR is wrong)
1. **No fake data.** No event names, dates or prizes in `backend/sidedoor/` or `web/src/` code. The hardcode scan enforces it.
   Test data lives in `backend/tests/fixtures/` only.
2. **Every displayed fact has a receipt** (`Event.add_receipt(field, url, method, snippet, at)`).
   Call it after the event has its dates: a `registration_deadline`, `start_date` or `dates` receipt is
   recorded as the source of each date it covers and the event holds at that moment (a calendar reminder
   offers only dates recorded this way). Pass `deadline_is=` when the deadline is not registration
   closing, `day_only=True` when the source gives no time of day, and `approximate=True` when a time was
   worked out rather than stated (from a countdown, for example).
3. **Never bypass** a login, CAPTCHA, paywall or bot check. A block is reported as `blocked`.
4. **Never act for the user**: no registering, applying, submitting or buying. One exception:
   an event is added to the student's own Google Calendar, only on their explicit click on
   that item. Connecting an account is not that click. Nothing is added automatically, in bulk or in
   the background.
5. **No personal data at rest.** The profile lives in the request and the browser's localStorage. Never log it.
   A Google access token may be held in the server's process memory for up to an hour: never on disk,
   in logs or sent to the browser. No refresh token is requested.
6. **All network goes through `TinyFishClient`.** Do not add raw `httpx` calls to adapters. The only
   other module allowed to open a connection is `backend/sidedoor/google_calendar.py`, and it calls
   `accounts.google.com`, `oauth2.googleapis.com` and `www.googleapis.com` only: to connect,
   disconnect and write the clicked reminder (creating SideDoor's own calendar for it). It never
   reads event or job data. `test_every_web_read_goes_through_the_tinyfish_client` enforces this;
   the two other Google hosts it lists are accepted only as links back to the event.
7. **An unverified event is never shown as open.** Late or failed verification means `unverified`.
8. **Adapters never raise for ordinary failures**: they return an `AdapterResult` with a `failed`,
   `partial` or `blocked` report and a reason.

## Adding a source
1. `backend/sidedoor/adapters/<name>.py`: subclass `Adapter`; set `name`, `kind`, `home_url`.
2. In `collect(ctx)`: use `ctx.ladder.read(...)` for a listing, `fetch_pages(ctx, urls, source=...)`
   for many pages, `make_event(...)` for records, `ev.add_receipt(...)` for every field you parse.
3. Respect `ctx.time_left()`; return partial results rather than nothing.
4. Register it in `adapters/__init__.py:default_adapters`.
5. Record a real response into `tests/fixtures/`, route it in `ReplayTinyFish`, and add parser tests.

## Conventions
- Python 3.11+, type hints, `from __future__ import annotations`, ruff clean. Async everywhere on the network path.
- Pure functions in `pipeline/`; side effects in adapters, client and orchestrator.
- Messages to the UI are `{"type": ...}` dicts; add a case in `web/src/lib/store.ts` (hackathons) or `opps.ts` (internships) when you add one.
- UI: a long-scroll "editions" layout: each view is a chapter with a large title standing in its own place in one 3D scene, and the facts over the same place gone quiet (no solid sheet). Read `docs/DESIGN.md` before changing it. Tokens are at the top of `web/src/styles/app.css`; shared controls in `ui.tsx`; fonts are Schibsted Grotesk (display) and Inter (text).
- Colour in the interface carries meaning (see `docs/DESIGN.md`), so no new colours outside tokens; the scene's palettes in `scene/worlds.ts` are the exception. Radii come from the `--r-*` tokens; round buttons and pills are deliberate. Sentence case.
- Motion uses CSS and the `motion` package (`motion/react`), with the `--ease`, `--enter`, `--out` and `--drawer` easings. Anything new that moves must respect `prefers-reduced-motion`.
- Name a hackathon's deadline with `deadlineLabel` and write it with `fmtDeadline` (`web/src/lib/format.ts`). Never hardcode "Registration closes": the source may mean submissions, applications or the event's end.
- A new menu of actions (a button that drops a list) uses `MenuList` in `ui.tsx`, with `role="menuitem"` on its items, for focus and arrow keys. `Menu` in `Header.tsx` is for panels of controls (Filter, Display).
- The background scene rests: it stops animating once text fills the window and the page is still, and while a layer is open (index, profile sheet, command search, or details on a phone). A new layer that covers the page belongs in that condition in `App.tsx` (`over`).
- UI state: subscribe with a selector (`useStore(useShallow(...))`) and call actions through `useStore.getState()`; never `useStore()` bare, which re-renders on every log line.
- Prep brief lines are the page's own words under the page's own headings. Never summarise, reorder into claims, or fill a missing section; `test_every_line_of_a_brief_is_on_the_page` enforces it.
- Insights are counts. A bar that can be clicked must be counted with `visibleEvents` and the filter its click applies; never with a second definition of the same thing.
- A new source needs a real recorded response in `tests/fixtures` before its adapter is written.
- No scores. Do not add a blended or weighted number for events or roles. The order is the rule in `pipeline/rank.py` (stated in `rank.explain()`); anything else the student sorts by is a real column.
- UI layout rule: every flex or grid child that holds text gets `min-width: 0` and either wraps or
  ends in an ellipsis. New views use their own class prefix (such as `d-`, `i-`, `w-`, `op-`, `oc-`, `sc-`, `gc-`).
- The window is what scrolls: move it with `window.scrollTo` or `scrollTop`, not `scrollIntoView`, which ignores the fixed bars and can shift the whole app.
- Copy is plain, calm and specific. Say what is true; never oversell a feature in the UI or the README.

## Before you push
`make test` green, `make ui-check` green if you touched the UI and can run it (say so if you could not),
and every claim in the README still true.
