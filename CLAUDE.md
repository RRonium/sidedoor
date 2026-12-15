# CLAUDE.md: working in the SideDoor repo

Read this before changing code (people and AI assistants alike). The rules in
[GUARDRAILS.md](GUARDRAILS.md) are not optional.

## What this is
A live hackathon radar for students, built on TinyFish. Profile in, ranked and verified hackathons
out, in two lanes: all hackathons, and the ones that can get you hired (Door Strength 0–5).

## Commands
```bash
make setup        # venv + backend deps + web deps
make dev          # API :8000 + Vite :5173
make test         # ruff + pytest (offline, ~5 s) + web type-check and build
make ui-check     # Playwright walkthrough (needs Chrome); screenshots in /tmp/sidedoor-ui
make build        # build web/dist; the API then serves the UI on :8000
```
Run backend tests from `backend/`: `python -m pytest -q`. Lint: `ruff check sidedoor tests`.

## Map
| Path | Owns |
|---|---|
| `backend/sidedoor/tinyfish/client.py` | Every network call: timeouts, retries, breakers, politeness, single-flight, cache, budget, ledger, SSE, run cancel |
| `backend/sidedoor/tinyfish/ladder.py` | Cheapest tier first (playbook → Fetch → Agent lite → Agent stealth), remembers per domain |
| `backend/sidedoor/adapters/` | One file per source. `base.py` holds the contract and `fetch_pages` (parallel, deadline-aware) |
| `backend/sidedoor/pipeline/` | Pure functions: dates, text, dedupe, eligibility, door, bait, rank, verify, sponsors, export |
| `backend/sidedoor/orchestrator.py` | One search end to end: gate, deadlines, live previews, stages, results |
| `backend/sidedoor/opportunities.py` | Internships for the student's tags: three sources, parsers, tag matching, ranking, SSE |
| `backend/sidedoor/resilience.py` | Backoff, breakers, politeness, LRU, credit guard, search gate |
| `backend/sidedoor/api/` | FastAPI app, error envelope, request-context middleware, SSE response |
| `backend/sidedoor/obs.py` | Structured logs (search_id, request_id) and metrics |
| `backend/tests/conftest.py` | `ReplayTinyFish`: recorded live responses; tests only |
| `web/src/lib/store.ts` | Hackathon search state and its SSE handler (every search has a run number; stale messages are dropped) |
| `web/src/lib/opps.ts` | Opportunities state, tags and filters |
| `web/src/lib/mine.ts` | Browser-only state: saved hackathons, stages, submission ticks, loaded prep briefs |
| `backend/sidedoor/pipeline/prep.py` | Prep brief extraction (headings to sections, pure) and Devpost past-edition matching |
| `backend/sidedoor/programmes.py` | Open-source programme pages: first sentence and dated timeline, read live, kept six hours |
| `backend/sidedoor/brief.py` | Builds a prep brief: reads the page if the search did not, asks Devpost for ended editions, caches per search |
| `web/src/components/` | Shell (navigation sidebar, command menu, toast), Header (page header, header menus), Sidebar (Filter and Display menus, filter chips), Resizer, EventList, Inspector (Overview and Prep brief tabs), Prep, Mine (My hackathons), Insights, Compare, Panel (evidence pages), Calendar, Opportunities |
| `web/src/styles/app.css` | The whole interface in one file: tokens first, then controls, frame and sidebar, page header and menus, the list, details, evidence pages, welcome, internships, calendar, overlays, small screens |

## Invariants (break one and the PR is wrong)
1. **No fake data.** No event names, dates or prizes in `sidedoor/` code. The hardcode scan enforces it.
   Test data lives in `backend/tests/fixtures/` only.
2. **Every displayed fact has a receipt** (`Event.add_receipt(field, url, method, snippet, at)`).
3. **Never bypass** a login, CAPTCHA, paywall or bot check. A block is reported as `blocked`.
4. **Never act for the user**: no registering, applying, submitting or buying.
5. **No personal data at rest.** The profile lives in the request and the browser's localStorage. Never log it.
6. **All network goes through `TinyFishClient`.** Do not add raw `httpx` calls to adapters.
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
- Messages to the UI are `{"type": ...}` dicts; add a case in `web/src/lib/store.ts` when you add one.
- UI: Linear's structure with Apple's controls (see `docs/DESIGN.md`). Design tokens at the top of `web/src/styles/app.css`; shared controls in `ui.tsx`; no new colours outside tokens, no glows or gradients, fills before outlines, radii from the `--r-*` tokens only, sentence case.
- UI state: subscribe with a selector (`useStore(useShallow(...))`) and call actions through `useStore.getState()`; never `useStore()` bare, which re-renders on every log line.
- Prep brief lines are the page's own words under the page's own headings. Never summarise, reorder into claims, or fill a missing section; `test_every_line_of_a_brief_is_on_the_page` enforces it.
- Insights are counts. A bar that can be clicked must be counted with `visibleEvents` and the filter its click applies; never with a second definition of the same thing.
- A new source needs a real recorded response in `tests/fixtures` before its adapter is written.
- No scores. Do not add a blended or weighted number for events or roles. The order is the rule in `pipeline/rank.py` (stated in `rank.explain()`); anything else the student sorts by is a real column.
- UI layout rule: every flex or grid child that holds text gets `min-width: 0` and either wraps or
  ends in an ellipsis. New views use their own class prefix (`d-`, `i-`, `w-`, `op-`, `oc-`, `sc-`).
- Scroll containers by setting `scrollTop`; `scrollIntoView` can shift the whole app.
- Copy is plain, calm and specific. Say what is true; never oversell a feature in the UI or the README.

## Before you push
`make test` green, `make ui-check` green if you touched the UI, README "Claims vs reality" still true.
