# Architecture

## One search, step by step
1. **Admission.** `POST /api/search` validates the `Profile` (422 with field errors if not) and takes a
   lease from the `SearchGate`. If another search holds it: `429 search_busy` + `Retry-After`.
2. **Discovery.** The orchestrator starts every adapter at once. Each gets the same deadline
   (`SOURCE_TIMEOUT_S`) through `SearchContext.deadline`; `asyncio.wait_for` is the backstop.
3. **Extraction.** Inside an adapter: `ctx.ladder.read()` for a listing (cheapest tier first),
   `fetch_pages()` for many pages in parallel batches of 10, cut at the deadline.
4. **Live list.** When a source answers with events, two things happen at once. Its links that
   nothing has checked yet are re-opened in the background (`_prefetch`, ttl=0, into
   `ctx.live_pages`). And the orchestrator ranks copies of everything so far (window → dedupe →
   eligibility → door → status from the evidence in hand) and streams `partial_results` with true
   counts (`total`, `hired_total`, `verified_open`, `checking`). A new list is sent again whenever a
   batch of checks lands. The final pipeline never sees those copies.
5. **Normalise and enrich.** Window filter, dedupe (fuzzy names with date and organiser guards),
   eligibility, Door Strength. Sponsor careers boards were already looked up in the background when
   all but the slowest source had answered, so the real sponsor check reads the session cache.
6. **Verify.** `verify.resolve()` decides each event from live evidence of this search, strongest
   first: its page re-opened with ttl=0 (by an adapter or the prefetch), else its source's live
   feed stating registration is open (Unstop `regn_open`/`status`, Devpost `open_state`). Only what
   is still undecided is fetched now, in parallel, time-boxed (`VERIFY_BUDGET_S`); what cannot be
   checked is `unverified`. Sponsor checks run alongside.
7. **Present.** Rank, store the result for re-rank/export/Prove-it, stream `results`, then `done`.

When the server is told to stop it gives open streams five seconds, then ends them the same way, so agent
runs are cancelled before the process exits.

A hard deadline (`SEARCH_DEADLINE_S`) ends any stream with `search_timeout`. If the client leaves,
`SSEResponse` sees `http.disconnect` at once, closes the generator, and the orchestrator cancels the
pipeline; the client cancels any agent run on TinyFish.

## Network layers (all in `TinyFishClient`)
```
call ─► budget (paid only) ─► product breaker ─► single-flight ─► cache ─► site breaker filter
     ─► fetch semaphore + per-site politeness ─► HTTP with retries (429/5xx/transport, jitter, Retry-After)
     ─► per-site health recorded ─► ledger entry (estimated cost)
```

## SSE protocol
Every message is `event: <type>` + `data: <json>`. Heartbeats are SSE comments (`: keep-alive`).

| type | when | key fields |
|---|---|---|
| `search_started` | first | `search_id`, `sources[]`, `budget`, `limits` |
| `source_started` / `source_done` | per source | `source`, `state` (ok, partial, blocked, failed), `events`, `method`, `reason`, `duration_s` |
| `ladder_step` | per tier tried | `source`, `tier`, `from_playbook` |
| `agent_started` / `agent_streaming_url` / `agent_progress` / `agent_done` | agent runs | `label`, `streaming_url`, `purpose`, `steps`, `ok` |
| `partial_results` | after each source with events | `events[]` (provisional), `sources_done`, `sources_total`, `total` |
| `stage` | normalise, dedupe, sponsors, verify | `stage`, `message` |
| `results` | once | `events[]`, `summary`, `sources[]`, `ledger`, `budget` |
| `error` | on failure | `code` (`search_busy`, `search_timeout`, `pipeline_failed`, `stream_failed`), `message` |
| `done` | last | `search_id`, `ok` |

## Time budgets (defaults)
| Budget | Default | On expiry |
|---|---|---|
| Per source | 240 s | Late page batches cut; the source returns what it has (`partial`) or reports `timeout` |
| Sponsor checks | 45 s | Unfinished companies simply not shown as checked |
| Verification | 90 s | Late links `unverified` with a note |
| Whole search | 480 s | `search_timeout` error, stream ends |
| Heartbeat | 15 s | SSE comment keeps proxies open |

## State
- SQLite (`.sidedoor/sidedoor.sqlite3`, WAL): `playbooks` (tier per domain), `ledger` (calls and
  estimated cost) and `monitors` (the one "Watch" monitor). No personal data. The file may be lost on a restart:
  the monitor is then found again in the TinyFish account, and today's agent runs are read back for the daily cap.
- Memory: the last 20 search results (for re-rank, exports, Prove-it), the session cache, breakers.

- Memory, only if a student connects Google Calendar: their access token, for at most an hour, under a
  random id held in an HttpOnly cookie. A restart forgets it. This is another reason for one instance.

## Google Calendar reminders (optional)
`google_calendar.py` makes every call to Google; `api/calendar.py` holds the routes and connections;
`pipeline/reminders.py` (pure) decides which dates are offered and what the entry says. In the web app
`lib/calendar.ts` has the logic and `components/GoogleCalendar.tsx` two free-standing pieces.
1. `GET /api/calendar/connect`, in a pop-up, redirects to Google with a one-use `state` tied to a cookie,
   and PKCE. Scope: `calendar.app.created`. Access type: online, so there is no refresh token.
2. `GET /api/calendar/callback` exchanges the code, checks that the permission was really granted, sets
   the session cookie, tells the app over a `BroadcastChannel`, and closes.
3. `GET /api/calendar/options` lists the dates SideDoor read for one item, with their sources.
4. `POST /api/calendar/reminders` adds one entry to the "SideDoor" calendar (made on first use). Facts
   come from the server's own results, not the request. The entry's id is fixed per item and date kind,
   so a repeat updates it. The browser keeps the calendar's id for next time.
5. `POST /api/calendar/disconnect` forgets the token and revokes the permission at Google.

## Observability
`LOG_FORMAT=json` writes one object per line with `search_id` and `request_id`. `/api/metrics` has
counters (`searches_ok`, `searches_rejected_busy`, `source_<name>_<state>`, `http_2xx`…), stage
durations (avg, p95, last), cache hits, breaker states, pages in flight, budget and running searches.

## Opportunities (internships for the student's tags)
`POST /api/opportunities` takes `{tags, kinds, mode, paid_only}`. `OpportunityFinder` runs three
sources at once, each time-boxed (50 s) and isolated, and streams `opp_started`, one `opp_source`
per source, an `opp_partial` ranked list after each source, then `opp_results`.

| Source | TinyFish calls | What is read |
|---|---|---|
| `unstop` | 1 Fetch (up to 10 URLs) | Public search feed, one URL per tag: title, organisation, skills, stipend, locations, deadline |
| `internshala` | 1 Fetch (up to 3 URLs, `include_selectors: [".individual_internship"]`, `links: true`) | Listing cards: title, company, location, stipend, duration, skills, posted, perks; detail links by position |
| `careers` | 2 Search + 1 Fetch | Greenhouse, Lever and Ashby job feeds of boards found for the tags; entry-level titles in India or remote |

`refine()` keeps a role only if a tag matches its title, skills or description (a specific skill
matches literally; a broad interest also matches its field's usual names), removes duplicates and
closed listings, and orders what is left by how many of the student's tags a role matches, then
whether a tag is in its title, then pay and closing date. There is no score. It has
its own one-at-a-time gate, separate from hackathon searches.
