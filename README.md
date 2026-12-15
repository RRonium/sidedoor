# SideDoor

**The hackathon dashboard: find them, prepare for them, track them.** A live dashboard for student
hackathons, with hiring challenges and internships alongside, **powered by
[TinyFish](https://www.tinyfish.ai)**. It started as an entry for the TinyFish × GDG Build Day
**Hackathon Radar** bounty.

> **Every web read in SideDoor goes through TinyFish**: TinySearch finds pages, TinyFetch reads
> them, TinyAgent browses the one site that needs clicking, TinyBrowser takes screenshot receipts
> and TinyMonitor watches for new hiring challenges. SideDoor has no scraper of its own, and a test
> (`test_every_web_read_goes_through_the_tinyfish_client`) fails if any module opens a connection
> outside the TinyFish client.

You start with your student profile. SideDoor reads nine sources live, verifies every link, labels
your eligibility, and lists what you can actually enter in the next N days.

- **All hackathons**: every upcoming event you can enter, in one plain order built from facts.
- **Prep brief**, for each hackathon: the problem statements, judging criteria, rounds and
  submission rules, copied from under the organiser's own headings, plus earlier editions of the
  same hackathon on Devpost, with the projects Devpost marks as winners.
- **My hackathons**: save the ones you are entering, set a stage (saved, registered, building,
  submitted, done), tick off submission items, keep notes, links and to-dos, download a calendar
  file of the deadlines, and see when two of them overlap. Kept in your browser only.
- **Insights**: counts over the list (closing soon, format, prize money, team fit, entry fee, path
  to a job, themes, sources, registrations). Every bar is a count; a bar you can click opens
  exactly that many rows.
- **Compare**: up to three hackathons side by side, fact by fact. No winner is picked.
- **New since your last search**: a hackathon that was not in your previous search with the same
  profile is marked "new".
- **Get hired**: hackathons and company hiring challenges that can lead to an internship, a
  pre-placement offer (PPO/PPI) or an interview. Each one has a **Door Strength** from 0 to 5 and
  the exact sentence it is based on.
- **Opportunities**: open-source programmes (Google Summer of Code, Outreachy, MLH Fellowship), each
  read from its own page with its dated timeline where the page has one; and internships, for which
  SideDoor turns your skills and interests into search tags and reads Unstop, Internshala and
  company careers boards live, keeping only the roles that match your tags.

Nothing is invented. Every fact on screen has a receipt: the URL it came from, how it was read
(Search, Fetch or Agent) and when. If a source is down, SideDoor says so instead of filling gaps.

---

## Contents

1. [Quick start](#quick-start)
2. [What the bounty asks, and where it is answered](#what-the-bounty-asks-and-where-it-is-answered)
3. [How it works](#how-it-works)
4. [TinyFish at the core](#tinyfish-at-the-core)
5. [Door Strength, bait check and the order](#door-strength-bait-check-and-the-order)
6. [Claims vs reality](#claims-vs-reality)
7. [Backend robustness](#backend-robustness)
8. [API](#api)
9. [Configuration](#configuration)
10. [Testing](#testing)
11. [Project layout](#project-layout)
12. [Limits](#limits)

**New here on a Mac? Start with [docs/MAC_SETUP.md](docs/MAC_SETUP.md).**

More: [CLAUDE.md](CLAUDE.md) (how to work in this repo) ·
[GUARDRAILS.md](GUARDRAILS.md) (the rules and where they are enforced) ·
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · [docs/TEAM_WORKFLOW.md](docs/TEAM_WORKFLOW.md) ·
[docs/DEMO.md](docs/DEMO.md) · [docs/DESIGN.md](docs/DESIGN.md)

---

## Quick start

Requirements: Python 3.11+, Node 18+, a TinyFish API key (agent.tinyfish.ai → API keys).

```bash
cp .env.example .env              # then put your key in TINYFISH_API_KEY
make setup                        # Python venv + backend deps + web deps
make dev                          # API on :8000, web on :5173 (opens the UI)
```

Without `make`:

```bash
cd backend && python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
sidedoor-api                      # http://127.0.0.1:8000

cd ../web && npm install && npm run dev   # http://localhost:5173 (proxies /api to :8000)
```

For a single-port demo, build the web app once (`make build`) and open http://127.0.0.1:8000: the API
serves the built UI.

**Deploying:** one Dockerfile, one web service, one secret. See [docs/DEPLOY.md](docs/DEPLOY.md)
(Render Blueprint included in `render.yaml`).

> SideDoor refuses to search without a real `TINYFISH_API_KEY`. There is no demo mode with made-up
> data. The offline replay used by the tests lives only in `backend/tests/`.

---

## What the bounty asks, and where it is answered

| Bounty requirement (Hackathon Radar) | Where |
|---|---|
| Student profile first: institution, year, team size, interests, time window | Onboarding form; `models.Profile` validates it. Nothing runs before it. |
| Optional: skills, mode, region, degree, branch, gender | Same form; used for eligibility and skill fit. |
| Devfolio, Unstop, Luma + 3 or more community / college sources | 9 adapters: Unstop, Devfolio, Luma, Devpost, HackerEarth, Hack2skill, MLH, Reskilll, college sites found live by TinySearch. |
| Eligibility per student | `pipeline/eligibility.py`: eligible / likely / unclear / not eligible, with the quoted reason. |
| Only events still open in the window | Window filter, date checks, and a **live check of every link** in the search: the page is re-opened (ttl=0), or the source's own live feed states that registration is open (`pipeline/verify.py`). |
| Ranked list with reasons | `pipeline/rank.py`: one plain order per list, and every event lists the facts behind its place. No score. |
| Deduplicated across sources | `pipeline/dedupe.py` (fuzzy name + date guards); merged rows keep every source and receipt. |
| Exports | CSV, JSON, calendar (.ics with a reminder a day before the deadline), shareable digest. |
| Beyond the brief: internships | **Internships for you** (key `4`): tag-matched internships from three live sources, on free TinyFish calls. |
| Show TinyFish working | Agent wall with the live browser view, step log, per-search TinyFish ledger, playbooks. |
| No fake data; claims match the demo | "Prove it" runs 7 acceptance checks live in the UI; a hardcode scan runs in tests. |

---

## How it works

```
 Profile ──► Orchestrator ──► 9 adapters in parallel (each time-boxed)
                 │              Unstop · Devfolio · Luma · Devpost · HackerEarth · Hack2skill · MLH · Reskilll · College sites
                 │                   │
                 │                   └─► Escalation ladder per page:  playbook → Fetch (free)
                 │                        → Agent lite → Agent stealth + IN proxy
                 │
                 ├─► as each source answers: a ranked live list with true counts, while its
                 │    links are checked in the background (page re-opened, or live feed status)
                 ├─► window filter → dedupe → eligibility → Door Strength
                 ├─► side by side: sponsor careers boards (Greenhouse, Lever, Ashby) and any
                 │    link checks still open, time-boxed
                 ├─► bait check → rank (interest fit, urgency, prize, effort, door) → results
                 └─► SSE stream to the UI; exports and Prove-it on demand
```

The **escalation ladder** is how SideDoor stays cheap and fast. It always tries the cheapest
TinyFish tier first and remembers, per domain, which tier worked. Run 2 against the same site starts
at the tier that worked last time (a "playbook hit"). A site that blocks is reported as blocked;
SideDoor never tries to get around a CAPTCHA or a login.

---

## TinyFish at the core

| TinyFish product | Used for | Cost on our plan |
|---|---|---|
| **TinySearch** | Finding Luma event pages; discovering college fest hackathon pages; finding sponsors' careers boards | free |
| **TinyFetch** | Reading Unstop's, Devpost's and HackerEarth's public JSON, MLH and Reskilll listings, every event page, every careers board; re-opening every link live with `ttl=0`; the prep brief's page read and Devpost's search of ended hackathons | free, within TinyFish's daily allowance |
| **TinyAgent** (run-sse) | Devfolio's listing, which is a client-rendered app; any page the ladder escalates; live browser view on the Agent wall | ~$0.016 per step |
| **Runs API** | Step counts, recovery when a stream drops, **cancelling an abandoned run** | — |
| **TinyBrowser** | Optional screenshot receipts of an event page (`pip install ".[browser]"`) | ~$0.002 per minute |
| **TinyMonitor** | "Watch" button: a daily monitor on Unstop's hiring-challenge feed, optional webhook | ~$0.005 per run |

The **Internships for you** section uses only the free tiers: one TinyFetch call reads Unstop's
internship search for every tag at once, one reads Internshala's listing pages (scoped to the
listing cards with `include_selectors`), and TinySearch finds company careers boards whose job feeds
a third TinyFetch call reads. About five calls and a few seconds per search, $0.

Not used: TinyResearch and TinySet (we did not need them, and we do not claim them).

A typical search makes about 30–50 TinyFish calls, of which over 90% are free Search and Fetch
calls, plus **one** Agent run for Devfolio. The only paid run we have made while building cost
about **$0.21** (13 steps, 94 s, 20 hackathons). A second search in the same session reuses that
agent listing (and says so on the Devfolio tile), so it costs $0; **Shift+R** forces a fresh read of
everything.

**Speed.** In a replay at live-like scale (about 250 listings, simulated network latency;
`python -m tests.scale_check`) the first rows appear in about 2 s, nearly every link is checked
within 10 s, and the list is final the moment the slowest source answers. A repeat search takes
under 10 s. Live timings depend on the sites and on the Devfolio agent run (about 90 s when we
measured it); everything else is shown and checked while that run is still going.

---

## Door Strength, bait check and the order

**Door Strength** (0–5) says how directly a hackathon leads to a job:

| Level | Meaning | Example evidence |
|---|---|---|
| 5 | A named offer: PPO, PPI, or "internship at <company>" in the prizes | Unstop's `pre_placement_*` flag, or a quoted prize line |
| 4 | A hiring challenge run by an employer | Listed in Unstop's hiring-challenges feed |
| 3 | An internship is mentioned in the prizes, employer not named | "Top teams get internship opportunities" |
| 2 | A sponsor has open intern roles on its careers board right now | Greenhouse / Lever board read live |
| 1 | Hiring is mentioned somewhere on the page | "Recruiters will be present" |
| 0 | Nothing about jobs | — |

**Bait check** adds neutral flags, never verdicts: a promise with no employer named, an organiser
running three or more hiring challenges at once, a paid listing, no prize amount, postponed or
cancelled.

**The order, and why there is no score.** SideDoor used to blend interest, urgency, prize, effort and
Door Strength into a number out of 100. It is gone. The weights were guesses that were never checked
against outcomes, missing data moved the number for reasons unrelated to quality, and two events a
point apart were not different in any way a student could act on.

The list now follows one rule built only from facts, compared one step at a time:

| List | Order |
|---|---|
| All hackathons | Can you enter → on your topics → in the format you asked for → closes sooner → bigger prize |
| Get hired | Can you enter → stronger evidence of a path to a job → on your topics → format → closes sooner → bigger prize |

Every event shows the facts behind its place ("You can enter.", "Matches your interests: ai.",
"Registration closes in 6 days."), and a click on a column heading sorts by a real metric instead:
closing date, prize, registrations so far, or path to a job. The "How the order works" page
shows the rule as the server applies it (`GET /api/ordering`).

**What Door Strength is, and is not.** It is a label for what a page promises, backed by the exact
line. It is evidence of an offer; it is not a forecast that anyone will be hired.

**Staying on topic.** Every event gets a topic: *match* (its name or themes match your interests),
*open* (a hackathon that takes any idea or names no theme) or *off* (a case study, quiz or other
contest about something else). A hackathon is never *off*. Off-topic contests are hidden unless you
tick "Include contests outside my interests". Hackathons you cannot enter are hidden too ("Open to
me"), and the list shows the first 60, with the rest one click away.

**Internships** are ordered the same way: by how many of your tags a role matches, then whether a
tag is in its title, then pay and closing date. The card says "2 tags matched", not a score.

---

## Claims vs reality

| We say | What is true, and how you can check |
|---|---|
| "Live data" | No event data in the code. The hardcode scan (`hardcode_scan.py`) runs in Prove-it and in the tests. The app refuses to search without an API key. |
| "Every link checked live" | In each search, every listing gets a status from a live read made in that search: its page re-opened with `ttl=0`, or, for Unstop and Devpost, the source's own live feed stating that registration is open (`regn_open`, `open_state`). The results say how many were checked each way, and each receipt says which. A link that could not be checked is shown as **unverified**, never as open. Prove it re-opens ten random links in front of you. |
| Counts on screen | The live list and its counts cover everything found so far; nothing is capped or estimated. |
| "Every claim quoted" | Door Strength 3–5 needs a quoted line; the inspector shows the receipt (URL, method, time). |
| "Nine sources" | Nine adapters. Hack2skill is read from the first page of its listing (nine hackathons); it prints the closing day in its reader's time zone, which for TinyFish's browser is not India's, so the day shown can be one day early and the receipt says so. |
| "A source that fails" | Each source can fail on its own. A source that fails is reported as failed in the UI; it is never silently dropped or back-filled. HackerEarth's feed lists only what is running, and states no prize, team size or organiser, so those read "not stated". |
| "Prep brief" | Rule-based extraction, no model. A line is shown only if it sits under a heading on the organiser's page that names the section (for example "Judging Criteria"); a test checks that every line is a run of the page's own words. When no such heading is found the brief says "not found", which can also mean the organiser worded it differently. Checked on recorded Unstop pages and on two real Devpost pages read through TinyFish; those pages exposed three mistakes (the judging panel read as judging criteria, prize names read as tracks, "Bonus Prizes" read as a problem statement), now fixed and tested. Other sites' pages are read the same way; `make live-check` prints what was found on one Unstop and one Devpost event. |
| "What won before" | Devpost's public search of ended hackathons, nothing else. An earlier edition is listed only when its name contains the series name and Devpost names the same organiser (or one side names none and the name is distinctive). Registrations, prizes and "winners announced" are Devpost's own fields. For the latest earlier edition of the same series that has announced winners, SideDoor reads the first page of its public gallery and lists the projects carrying Devpost's "Winner" ribbon (title, tagline, link); it does not say which prize each won, because the gallery does not. People's names on the cards are not read. |
| "Open-source programmes" | Three pages, read live: Google Summer of Code's timeline, Outreachy's apply page, MLH Fellowship's home page. The description is the page's first full sentence. Dates are listed only from a section the page itself titles "<year> Timeline"; the other two pages state no dates and are shown as stating none. |
| "Insights" | Counts and stated amounts only; nothing is weighted. A clickable bar is counted with the same filter its click applies, and the walkthrough test checks that the list then shows that many rows. The median prize is over the events that state one, with other currencies converted at the fixed rate. |
| "New" | Means the event's id was not in the last finished search made with the same profile in this browser. A first search marks nothing. It does not mean the hackathon was announced recently. |
| "My hackathons" | Saved in your browser (`localStorage`). The server never receives the list. Dates are a copy from the moment you saved; the page says so. |
| "Cheap" | The ledger shows the estimated cost of each search; a daily budget caps paid calls (default $3). |
| "Watches for new hiring challenges" | Creates a real TinyMonitor (`/api/watch`). Alerts go to a webhook only if you set one. |
| "Screenshot receipts" | Needs the optional `browser` extra (Playwright). Without it the button reports that it is unavailable. |
| "Internships matched to your profile" | A role is listed only if one of your tags (or, for a broad interest, a close synonym) appears in its title, skills or description. Each card names the tags it matched. Stipends, locations and deadlines are shown as the source lists them. SideDoor links to the listing; it never applies for you. |
| "Company careers boards" | Only boards on Greenhouse, Lever or Ashby that TinySearch finds for your tags, and only roles in India or remote with an entry-level title. Often this finds nothing; the UI says so. |
| Eligibility | Rule-based on the event's own text. "Likely" and "unclear" are shown as such. Always confirm on the official page. |

---

## Backend robustness

Built for a live demo on conference Wi-Fi against sites we do not control.

- **Streaming first.** The UI gets a ranked live list with true counts as each source answers, with
  each link's status filled in as its check lands, then the final list. A heartbeat keeps the
  stream open through proxies.
- **No waiting twice.** Links are checked in the background while slower sources are still working;
  a page an adapter already read live is not fetched again; sponsor boards are looked up early so
  the final step is instant.
- **Everything is time-boxed.** Each source has a deadline (150 s); page reads inside a source run in
  parallel and whatever is late is cut so the source still returns what it has; sponsor checks
  (25 s) and verification (90 s) are bounded; a hard search deadline (300 s) always ends the stream.
- **Retries only where they help.** 429, 5xx and dropped connections are retried with full-jitter
  backoff and `Retry-After`; a 4xx is an answer and is never retried. An agent run is never re-posted
  after it started (that would bill twice); its run is polled instead.
- **Circuit breakers.** One per TinyFish product and one per target site. A site that keeps blocking
  is paused for two minutes; other sites carry on.
- **Politeness.** Pages in flight per site are capped and request starts are spaced; verification
  batches are interleaved across sites.
- **Single-flight and a bounded cache.** Identical reads in flight share one call; the session cache
  is an LRU with a TTL.
- **Credit guardrails.** A daily budget for paid calls (reservations for runs in flight), a cap on
  agent runs per search, one heavy search at a time (`429 search_busy` with `Retry-After`). If the
  client goes away, the search is cancelled and so are its agent runs on TinyFish.
- **Operable.** Structured logs (`LOG_FORMAT=json`) carrying `search_id` and `request_id`;
  `/api/health`, `/api/ready`, `/api/metrics`; one error envelope with stable codes; validated
  configuration; security headers; a 64 KB request cap. No profile data is ever logged or stored.

---

## API

| Method | Path | What |
|---|---|---|
| GET | `/api/health` | Liveness, version, configured sources, budget, configuration problems |
| GET | `/api/ready` | Readiness: database, API key, TinyFish breakers (503 when not ready) |
| GET | `/api/programmes` | Open-source programmes read from their own pages (kept six hours) |
| POST | `/api/prep/{search_id}/{event_id}` | Prep brief for one event: sections from its page, what was not found, earlier editions on Devpost. Built once per search |
| GET | `/api/metrics` | Counters, stage durations, cache, breakers, budget, running searches |
| POST | `/api/search` | Profile → Server-Sent Events (see [ARCHITECTURE.md](docs/ARCHITECTURE.md#sse-protocol)); `?fresh=true` forgets the session cache first |
| POST | `/api/rerank/{search_id}` | Profile → re-ranked events, no TinyFish calls |
| GET | `/api/searches/{search_id}` | Stored summary and source reports |
| GET | `/api/export/{search_id}.{csv,json,ics,txt}` | Exports; `?lane=hired` for the Get hired lane |
| POST | `/api/prove-it/{search_id}` | SSE stream of the 7 acceptance checks |
| GET | `/api/ledger` | TinyFish usage and estimated cost (`?search_id=`) |
| GET | `/api/ordering` | How the list is ordered, in words: the steps for each list, Door levels, eligibility labels |
| GET | `/api/playbooks` | What the ladder has learned per domain |
| POST | `/api/receipts/{search_id}/{event_id}` | TinyBrowser screenshot of one event page |
| POST | `/api/watch` | Create a TinyMonitor on Unstop's hiring-challenge feed |
| POST | `/api/opportunities` | `{tags, kinds, mode, paid_only}` → SSE stream of matched internships (`opp_started`, `opp_source`, `opp_partial`, `opp_results`) |
| GET | `/api/opportunities/export.csv` | The last opportunity list as a spreadsheet |

Errors always look like
`{"error": {"code": "search_busy", "message": "…", "request_id": "…"}, "detail": "…"}`.

MCP: `pip install -e ".[mcp]" && sidedoor-mcp` exposes `find_hackathons` and `explain_event` to any
MCP host.

---

## Configuration

All settings come from the environment or `.env` (see [.env.example](.env.example)). The important ones:

| Variable | Default | Meaning |
|---|---|---|
| `TINYFISH_API_KEY` | — | Required. Never commit it. |
| `DAILY_BUDGET_USD` | `3.0` | Cap on paid TinyFish calls per day (IST). `0` switches Agent off. |
| `MAX_AGENT_RUNS_PER_SEARCH` | `6` | Agent runs one search may start. |
| `AGENT_CONCURRENCY` | `2` | Your account's concurrent agent runs. |
| `SOURCE_TIMEOUT_S` / `SEARCH_DEADLINE_S` | `150` / `300` | Per-source and whole-search limits. |
| `VERIFY_BUDGET_S` / `SPONSOR_BUDGET_S` | `90` / `25` | Time boxes for verification and sponsor checks. |
| `MAX_CONCURRENT_SEARCHES` | `1` | Heavy searches at once; more get `429`. |
| `LOG_FORMAT` / `LOG_LEVEL` | `text` / `INFO` | `json` for one JSON object per line. |
| `ENABLE_DEVFOLIO` / `ENABLE_COLLEGE_SITES` | `true` | Switch sources off. |

Bad values fail at start-up with a clear message (for example `PROXY_COUNTRY must be a two-letter
country code`).

---

## Testing

```bash
make test        # ruff + 264 pytest tests (about 10 s, offline) + web type-check and build
make live-check  # reads every source from the real web through TinyFish and prints what it found (free calls)
make ui-check    # Playwright walkthrough of the whole UI, a screenshot of every step in /tmp/sidedoor-ui

# See the UI the way a live search feels (a search takes ~25 s), or with sources failing:
cd backend && SLOW=1 python -m tests.ui_harness
cd backend && CHAOS=mlh_down,devpost_blocked,luma_empty python -m tests.ui_harness
```

The tests replay TinyFish responses recorded from the live web on 14 Dec 2026, through an httpx
transport that only exists in `backend/tests/`. They cover parsing for every source, the pipeline
end to end, the bounty's acceptance criteria, the API, the opportunity finder (including a recorded
Internshala listing), and the failure paths: retries, breakers, politeness, budgets, run
cancellation, deadlines, the search gate and the error envelope.

---

## Project layout

```
backend/
  sidedoor/
    api/            FastAPI app, error envelope, request-context middleware
    adapters/       one file per source, plus the shared contract and parallel page reader
    pipeline/       dates, text, dedupe, eligibility, door, bait, rank, verify, sponsors, export
    tinyfish/       TinyFish client (retries, breakers, budget, SSE), escalation ladder, receipts
    orchestrator.py one search end to end, streamed
    opportunities.py tag-matched internships from Unstop, Internshala and careers boards
    resilience.py   backoff, breakers, politeness, LRU cache, credit guard, search gate
    obs.py          structured logging and metrics
    prove_it.py     the 7 live acceptance checks
    config.py       validated settings
  tests/            replay transport, fixtures, unit, end-to-end, hardening and ops tests, UI walkthrough
web/                Vite + React + TypeScript UI (Linear's structure, Apple's controls, keyboard-first)
docs/               architecture, team workflow, demo script, design notes
```

---

## Limits

- Eligibility is read from the event's own words. When a page says nothing, the label is "unclear".
- Devfolio's listing needs one Agent run per search unless the playbook already knows a cheaper tier.
- Croma-style client-rendered pages that Fetch cannot read escalate to Agent and cost money; the
  daily budget stops that cleanly.
- USD prizes are converted at a fixed rate (`USD_INR_RATE`, default 85) **only** to rank them next to
  INR prizes; the converted number is never shown as a price.
- Internships: Internshala's page layout can change; if its cards stop parsing, that source reports
  "nothing listed" and the other two carry on. Tag matching is by words, so a role that never names
  your skill will not show.
- Prep brief: it reads headings, so a page that states its judging criteria in a sentence with no
  heading is reported as "not found". It never fills that gap.
- Not added, and why: **Smart India Hackathon** (its site refused the read: `target_http_error`); **Kaggle** (its
  listing says only "17 days to go" to the final deadline, not when entry closes, so a closing date would
  be a guess); **LFX Mentorship** and **DoraHacks** (the listings did not come back in the page that was read).
- Earlier editions are looked for on Devpost only. A hackathon that ran elsewhere last year shows none.
- TinyFish's free Fetch allowance is per day. When it runs out, sources and prep briefs report the
  failure with TinyFish's own error until it resets (00:00 UTC).
- Information is time-stamped. Always confirm on the official page before you register.

MIT licensed. See [LICENSE](LICENSE).
