# GUARDRAILS.md

The rules SideDoor lives by, from the bounty brief and from us, and **where each one is enforced**.
If a change weakens one of these, it does not ship.

## 1. Data honesty
| Rule | Enforced by |
|---|---|
| No fake, sample or hardcoded event data at run time | `hardcode_scan.py` (runs in Prove-it and `test_no_event_data_hardcoded_in_code`); the API refuses to search without `TINYFISH_API_KEY` |
| Every shown fact has a source URL, method and time | `Event.receipts`; inspector "Receipts" section; Prove-it "links" check |
| Only events still open in the window | `in_window()`, `verify.status_from_dates()`, live re-open with `ttl=0` |
| Never call an event open without a live check made in this search | `verify.resolve()`: the page re-opened with ttl=0, or the source's live feed stating registration is open; anything else is `unverified` (`test_a_link_that_cannot_be_opened_is_unverified_not_open`, `test_verify_marks_late_links_unverified_never_open`) |
| Counts are never capped or estimated | The live list carries everything found so far with true totals (`test_preview_counts_are_never_capped`) |
| All web access goes through TinyFish | `test_every_web_read_goes_through_the_tinyfish_client` bans network imports outside `tinyfish/client.py` and checks every endpoint is a tinyfish.ai host. One file is excepted by name: `google_calendar.py`, which may talk to Google only and reads no event or job data |
| Hiring claims are quoted, not inferred | `pipeline/door.py` levels 3–5 require a quoted line or Unstop's own flag |
| Bait flags are neutral observations, never accusations | `pipeline/bait.py` wording |
| A failed source is shown as failed | Source reports in the UI; never back-filled (`test_every_source_reports_a_block_as_blocked`) |
| Time-stamped; users told to confirm on the official page | Inspector note, exports, digest footer |

| Internships are listed only when they match the student's tags | `opportunities.refine()` drops anything with no matched tag; each card shows the matches |
| Stipends, locations and deadlines are shown as listed | Parsers keep the source's own wording; nothing is estimated |

## 2. Access and conduct on the web
| Rule | Enforced by |
|---|---|
| Never bypass logins, CAPTCHAs, paywalls or bot checks | `looks_blocked()`; the ladder stops at the refusal and reports `blocked`, never moving on to a stealth browser or a proxy (`test_nothing_climbs_past_a_bot_check`); no solver anywhere |
| Never register, apply, submit or buy | No such code path exists; agent goals are read-only; internship cards only link out ("View and apply") |
| A calendar reminder is added only by the student's click on that item | `POST /api/calendar/reminders` takes one item, needs the app's own header and a live connection; connecting adds nothing (`test_connecting_asks_for_the_narrow_scope_only_and_adds_nothing`) |
| A reminder never overstates | Only dates with a receipt are offered; a day the student picked is labelled as theirs; "open" is written only when it was checked (`tests/test_calendar.py`) |
| Read public listing pages only, lightly | Internships: at most 3 Internshala listing pages and 10 search feeds per search, cached 15 minutes, no sign-in pages |
| Be polite to sites | `SitePoliteness` (pages in flight per site, spaced starts), per-site circuit breakers, interleaved verification, session cache |
| Retry only transient failures | `TinyFishClient._request`: 429/5xx/transport only, jittered backoff, `Retry-After` |

## 3. Credits
| Rule | Enforced by |
|---|---|
| Cheapest TinyFish tier first | Escalation ladder + per-domain playbooks |
| Daily cap on paid calls | `CreditGuard` (`DAILY_BUDGET_USD`, default $3), reservations for runs in flight |
| The cap survives a restart | Today's runs are read back from TinyFish before the first paid run (`test_the_daily_cap_counts_runs_a_lost_ledger_has_forgotten`) |
| One monitor per account | `POST /api/watch` looks in the TinyFish account first and creates nothing if it cannot (`tests/test_restarts.py`) |
| Cap per search | `MAX_AGENT_RUNS_PER_SEARCH` (default 6) via `SearchContext.agent_budget_ok` |
| One heavy search at a time | `SearchGate` → `429 search_busy` with `Retry-After` |
| Abandoned work stops costing | Client leaves → pipeline cancelled → agent runs cancelled on TinyFish (`POST /v1/runs/{id}/cancel`) |
| Never re-post an agent run that started | `_stream_run` polls the run instead |
| The tracker stays local | My hackathons (saved events, stages, ticks) is kept in the browser's `localStorage`; no endpoint receives it |
| Spend is visible | Ledger per search and lifetime; the index drawer shows the search's estimated cost and the TinyFish usage page shows the free share |

## 4. Privacy and secrets
| Rule | Enforced by |
|---|---|
| Profile never stored server-side | Not written to SQLite, search queries and addresses included (`test_interests_and_tags_are_never_written_to_disk`); kept in the request and the browser only |
| Profile never logged | Logs carry counts only; `test_logs_are_json_and_carry_the_search_id` checks the institution never appears |
| Keys only in the environment | `config.py` reads env/.env; `.env` is git-ignored; `.env.example` has no secrets |
| Google access is as small and short as possible | Scope `calendar.app.created` (SideDoor's own calendar only), no refresh token; the access token stays in server memory for at most an hour, never on disk, in logs or in the browser (`test_nothing_private_is_logged_or_written_to_disk`) |
| No secrets in errors | Error envelope returns codes and messages, never tracebacks |

## 5. Claims match the system
The README's **Claims vs reality** table is part of the product. Prove-it runs seven checks live in
the UI: count, links, profiles, eligibility, expired, hardcode, exports. If a check fails, say so in
the demo instead of hiding it.

## 6. Abuse resistance of our own API
Request bodies over 64 KB get 413; inputs are validated with field-level errors; one server-wide
monitor on a fixed schedule, with no webhook from a request; an internship export needs its search's own id; CORS is an
allow-list; security headers on every response; request ids on every response and log line.
