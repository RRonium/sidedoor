# Changelog

## Unreleased

### Accounts and your own calendar entries
- **Mark on calendar** on hackathon details and internship cards. The date SideDoor read is filled in under the
  source's label; one you type or change is labelled "your date".
- **Add entry** in the Calendar, with edit and remove, a switch between all dates and only yours, and an `.ics` download
  of your entries. The Calendar opens without a search.
- Optional accounts (email and password, held by Supabase): saved hackathons, submission ticks and calendar entries
  sync between devices. The newest change wins and removals travel. Items made before signing in are uploaded only if you say so,
  and signing out clears the account's items from that browser. Hidden until configured (`docs/DEPLOY.md`).
- `make ui-check` also runs `tests/ui_accounts_check.py`, against a made-up Supabase. The web build now uses Node 22.

### Google Calendar reminders removed
- The optional Google Calendar reminders described below are shelved and their code, settings and tests are
  gone. They can be brought back from commit `83a74bb`. SideDoor's own calendar and `.ics` downloads are unchanged.

### Restarts, keys and leftovers
- "Watch" looks for its monitor in the TinyFish account before creating one, so a server that lost its disk
  does not create a second paid monitor.
- The daily cap counts today's agent runs again after a restart that lost the ledger.
- Stopping the server ends open searches after five seconds and cancels their agent runs. It used to wait until
  the host killed it, and the run went on.
- `/api/health` and `/api/ready` report a TinyFish key that was refused as invalid or expired.
- "Final year only" is "unclear" for a third-year student, whose degree may be three years long.
- Time limits without a `.env` file are now the documented ones: 240 s a source, 480 s a search, 45 s for sponsors.
- Every event date has a receipt, end dates included.

### Redesigned interface
- A long-scroll "editions" layout: each view opens on a large title in its own place in a 3D scene
  (WebGL 2, no library), and the facts sit over that place gone quiet. It replaces the sidebar layout;
  structure and motion follow shopify.com/editions/spring2026, the code and art are SideDoor's own
  (`docs/DESIGN.md`).
- A top bar, a floating section switcher, an index drawer (⌘B) and a sliding details panel.
- A welcome page in chapters (your profile, how it works, TinyFish), and a next-chapter band at the
  foot of every view.
- On a phone the calendar grid counts each day, and a list below it names the events.
- A deadline is named as its source names it ("Submissions close", "Challenge ends"), not always
  "Registration closes".
- Internship sources that block or fail a read are shown as such, with a note that their roles are missing.
- Schibsted Grotesk for headings. Reduced motion is respected.
- Web dependencies added: `motion` and `@fontsource-variable/schibsted-grotesk`.

### Backend bug fixes
- Past Luma events are no longer dated a year ahead or shown as open.
- Different events (other state, track, year, audience or organiser) are no longer merged.
- Year-of-study and college-only rules are read more carefully; what cannot be told is "unclear".
- A start date is no longer reported as the registration deadline.
- Closed and cancelled wording is read as a sentence; prizes come only from prize lines; more date
  formats are read, and a number without a month is not a date.
- Interests match whole words.
- A blocked, partly read or failed source says so, and nothing retries past a bot check.
- What a student typed is no longer written to the ledger, and old notes are cleared.
- An internship export needs the id of its own search.
- Repeated "Watch" clicks create one monitor, and a failing one is rate limited.
- The `mcp` extra is held below version 2.

### Google Calendar reminders (optional)
- A student can connect a Google account at first run or later, and add a reminder for one hackathon or
  internship with a click. Hidden unless the server has Google settings; skipping it changes nothing.
- SideDoor writes to a calendar it creates and cannot see the others. The access token stays in server
  memory for at most an hour.
- `make ui-check` also covers this, and finds Chrome on macOS (or set `CHROME_PATH`).

## 0.8.0 (15 December 2026)

### New sources, read for real through TinyFish
- **Hack2skill** is the ninth hackathon source: the first page of its public listing (name, free
  or paid, virtual / hybrid / in person, the day registration ends, open or closed). Names and
  links are paired only when the page has exactly one link per hackathon; otherwise the source
  reports a failure instead of guessing.
- **Open-source programmes** on the page now called **Opportunities**: Google Summer of Code,
  Outreachy and MLH Fellowship, each read from its own page (`GET /api/programmes`). Dates are
  listed only from a section the page titles "<year> Timeline".
- **What won before** now lists the projects Devpost marks as winners for the latest earlier
  edition, read from its public gallery.

### Fixed, because real pages showed it
- The prep brief read a Devpost page's **Judges** (people) as its judging criteria. It now reads
  "Judging Criteria" and passes the panel over.
- Prize names such as "Track 1: 1st place" under **Prizes** were read as problem tracks, and
  "Bonus Prizes" as a problem statement. Sub-headings of a part the brief does not copy are now
  passed over with it.
- The replay used in tests now returns real Devpost pages, with their real titles, for two events.

### Looked at and not added
- **Smart India Hackathon**: the site refused the read (`target_http_error`).
- **Kaggle**: the listing gives only "17 days to go" to the final deadline, not when entry closes.
  Showing a closing date would be a guess.
- **LFX Mentorship**, **DoraHacks**: the listings were not in the page that came back.

264 tests (9 new), on responses recorded from the live web.

## 0.7.0 (15 December 2026)

### More of the dashboard
- **Insights** (key 6): nine panels of counts over the hackathons listed for you: closing within
  7, 14 and 30 days, format, prize money (how many state one, the largest, the median), whether
  your team size fits, entry fee, path to a job, the themes named most, sources, and registrations.
  A bar with a filter behind it opens the list with that filter, and is counted with that same
  filter, so the list shows exactly that many rows.
- **Compare**: add up to three hackathons from their details and see them side by side across 13
  stated facts. Nothing is ranked or highlighted as better.
- **Workspace** in My hackathons: notes, repository, demo and submission links, and your own
  to-dos, per hackathon.
- **Add to my calendar** in My hackathons: a calendar file with each saved deadline (reminder the
  day before) and each event's dates, built in the browser.
- **New since your last search**: rows that were not in your previous search with the same profile
  carry a "new" tag, and the header counts them. A first search marks nothing.
- Days left in My hackathons are counted by calendar day in IST, the same way the list counts them.
- The browser walkthrough now covers all of the above: a screenshot of every step, the clipboard text, the
  calendar file's contents, and bar counts against list rows.

## 0.6.0 (14 December 2026)

### A hackathon dashboard: find, prepare, track
The pitch changes from "hackathons that get you hired" to a dashboard for hackathons themselves.
Get hired stays, as one list among several.

- **Prep brief** for every event (`POST /api/prep/{search_id}/{event_id}`, the "Prep brief" tab in
  the details pane): problem statements and themes, how it is judged, rounds and timeline, what to
  submit, who can enter, and rules. Each line is copied from under a heading on the organiser's
  page; nothing is summarised or written by SideDoor, and a test checks that. What has no heading
  is reported as not found.
- **What won before**: earlier editions of the same hackathon from Devpost's public search of
  ended hackathons, with dates, registrations, prize total, whether winners were announced, and a
  link to the project gallery. Matching needs the series name and the same organiser.
- **My hackathons**: save events, set a stage, tick off submission items, and get a warning when
  the dates of two saved events overlap. Stored in the browser only. Reachable from the welcome
  page, so it needs no search.
- **HackerEarth** is the eighth source: its hackathons and company hiring challenges, from the
  public JSON feed its browser extension reads. A hiring challenge there is Door Strength 4, as on
  Unstop. Coding contests are left out. An empty feed is reported as "nothing listed", not as a
  failure.
- `make live-check` now also builds a prep brief for one Unstop and one Devpost event from the
  real web and prints the sections it found.
- 255 tests (42 new), on responses recorded from the live web.

### Not in this release, and why
- Hack2skill, Smart India Hackathon, Kaggle, open-source programmes and the list of winning
  projects from Devpost galleries are not added yet. TinyFish's free Fetch allowance for the day
  ran out before their real responses could be read, and no reader is shipped for a site whose
  real response has not been seen.

## 0.5.0 (14 December 2026)

### Interface: Linear's structure, Apple's controls
The IDE-style workbench is gone. Nothing changed in what the app reads, checks or lists.

- One navigation sidebar and one header bar control the page. The title bar, the tool-window
  stripes, the bottom panel and the status bar are removed.
- The sidebar holds the four lists, the evidence pages, the sources and the profile. It is dim on
  purpose; only the current item is lit.
- Filter and Display are menus in the header. Active filters show as chips you can remove one at a
  time.
- The list is grouped by whether you can enter. A row is a status mark, the name with one fact pill,
  a meta line and the quoted hiring evidence, then closing date, prize, registrations and Door
  Strength.
- The list and the details are separate cards on a near-black window. Fills carry the structure;
  outlines are kept for dividing rows.
- Live activity, TinyFish usage, Prove it and How the order works are full pages with "Back to the
  list". A search no longer takes you away from the list; ⌘J opens Live activity.
- A source that fails is named: the header says how many could not be read and the sidebar marks
  each one "failed" or "blocked" in red.
- White is the primary action. Green is kept for evidence of a path to a job and for a link
  verified open. Plain "eligible" is no longer green.
- The system font comes first (San Francisco on Apple devices, Inter elsewhere).
- The list responds to its own width. On a small screen the sidebar opens over the page and closes
  when you choose where to go.
- `web/src/styles/app.css` replaces `ide.css`; `components/Header.tsx` replaces `Tabs.tsx`. Delete
  the two old files when you apply this over 0.4.0.
- References and rules are in `docs/DESIGN.md`.

## 0.4.0 (14 December 2026)

### The score is gone
- The 0 to 100 score and the hiring slider are removed. The weights were guesses never checked
  against outcomes, so the number claimed a precision it did not have. The internships "match"
  score is removed for the same reason.
- The list follows one plain order built from facts (can you enter, on your topics, format, closes
  sooner, bigger prize; Get hired leads with Door Strength). Each event lists the facts behind its
  place. `GET /api/ordering` states the rule; `GET /api/scoring` no longer exists.
- Sort by a real column instead: closing date, prize, registrations, path to a job.
- More figures: online events and the prize money listed. More filters: closing within 7, 14 or
  30 days, a prize amount stated, a team of your size fits. The table shows prize and
  registrations for every event.
- `make live-check` reads every source from the real web through TinyFish and prints what it
  found, so "it works" can be checked on the day rather than taken on trust.

### Security
- The route that serves the web app could be made to return files outside `web/dist` with an
  encoded `..` in the URL. Paths are now resolved and checked first. If an earlier build was
  publicly reachable, rotate the TinyFish key.
- Unknown `/api/...` paths answer 404 in the API's error format instead of the web page.
- `/api/watch` accepts only `https://` webhooks and never creates the same monitor twice.

### Correctness
- College-restricted events: "Only for students of Delhi University" no longer counts as a match
  for "Anna University". Names are compared on the words that identify them; a shorter form of the
  same name ("VIT" for "VIT Vellore") is labelled "likely eligible" and says so.
- Unstop and Devpost feeds are read live (`ttl=0`). An event is shown as open on a feed's word, so
  the feed is no longer allowed to come from a cache.
- A sponsor's job board is counted only when the board belongs to that sponsor. A search for one
  company that returns another employer's board no longer credits its roles to the wrong company.
- Prove it and listing-only events looked for an event's name in the first 80 characters of its
  page. They now search the whole page.
- Unstop: further pages are read when the first ones come back full. One malformed row no longer
  costs the whole feed (Unstop, Devpost, Devfolio's agent output).
- A reused agent result no longer counts against the search's limit of agent runs.

### Robustness and speed
- Per-site page slots are first come first served and cannot leak when a search is cancelled.
- When the caller that owns a shared request is cancelled, a waiter makes the request itself.
  Identical searches in flight share one call. A blocked page is never served again from cache.
- Creating a monitor or a browser session is never retried (a retry could create it twice).
- Previews are paced: a burst of sources and link checks produces one more preview, not one each.
- Sponsor checks and background link checks stop when a search fails or the client leaves.
- Finished searches no longer keep page text in memory.
- Ranking builds the student's interest terms once per profile; name keys are cached for dedupe.
- Static assets are served with a one-year immutable cache header.

### Interface
- Rebuilt as an IDE-style workbench on one stylesheet. Replaced in 0.5.0.
- Components subscribe only to what they show, so a new log line does not re-render the list.

### Deploy
- The Docker image installs the `[browser]` extra, so screenshot receipts work when deployed.
