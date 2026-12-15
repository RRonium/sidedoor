# Team workflow

Two people, staged code freezes, one demo. This is how we split the work, keep `main` demo-ready,
and spend credits carefully.

## Roles
| Who | Owns | Day-of duties |
|---|---|---|
| **Backend lead** | `backend/` (adapters, pipeline, TinyFish client, orchestrator, API), tests, budget | Runs the demo machine, watches `/api/metrics` and the ledger |
| **Frontend + story lead** | `web/`, README, docs, demo script, screenshots | Drives the demo and narrates, owns the Q&A sheet |

Both of you can fix anything; the owner reviews.

## Branches and PRs
- `main` is always demo-ready. Never push to it directly.
- Branch per task: `feat/<thing>`, `fix/<thing>`, `docs/<thing>`.
- A PR needs `make test` green (CI runs it too). If you touched the UI, run `make ui-check` and attach one screenshot.
- Keep PRs small (under ~300 lines). Merge with squash. The title says what the user sees ("Show sponsor roles in the inspector").
- Never commit `.env`, keys, `.sidedoor/` data or `node_modules/`.

## Daily loop (each work block)
1. `git pull` → `make test` (2 minutes; catches a broken main early).
2. Pick the top card from the board (below). Say it out loud.
3. Build → test → PR → the other person reviews within 15 minutes.
4. Every 2 hours: run one **live** search together and check the ledger cost.

## Board (columns: Next · Doing · Review · Done)
Priority order for the remaining stages:
1. Demo stability: live search on venue Wi-Fi, fallback plan, rehearsal ×3.
2. Anything a judge would click: inspector receipts, Prove-it, exports, Get hired lane.
3. New sources or features: only before the second freeze.

## Code freezes
| Freeze | What is allowed after it |
|---|---|
| **Freeze 1** (features) | Bug fixes, copy, styling, docs, tests. No new sources or endpoints. |
| **Freeze 2** (release) | Only fixes for a broken demo path, each one tested and reviewed. Tag `demo-v1`. |
| **Demo** | Nothing. Run the tagged build. |

## Credits (TinyFish)
- Search and Fetch are free; Agent costs ~$0.016 per step. A normal search makes **one** agent run (~$0.2–0.3).
- The app caps paid spend at `DAILY_BUDGET_USD` (default $3). Don't raise it without telling the other person.
- Develop with `make test` (offline replay, $0). Run live searches on purpose, not in loops.
- Check `GET /api/ledger` or the TinyFish usage page after each live run.

## Demo-day runbook
**T−60 min:** `git checkout demo-v1 && make setup && make build`. Put the key in `.env`. Run one live search.
**T−30 min:** Open `http://127.0.0.1:8000` (single port). Hard-refresh. Close other heavy apps. Phone hotspot ready.
**T−5 min:** `curl localhost:8000/api/ready` must say `"ready": true`. Profile filled in. Know where Live activity is (⌘J).
**If Wi-Fi dies:** switch to the hotspot; if a source fails, say so: the UI shows it honestly; Prove-it still runs on the results you have.
**After:** no pushes until results are announced.

## Q&A cheat sheet
- *Is any of this hardcoded?* No. Click **Prove it**: the hardcode scan and live link checks run in front of you.
- *How do you know it gets you hired?* Door Strength needs a quoted line or the platform's own flag; open the inspector receipt.
- *What does it cost?* Open TinyFish usage in the sidebar: about $0.03–0.30 per search, over 90% free calls.
- *What if a site blocks you?* It's reported as blocked. We never get around CAPTCHAs or logins.
- *Does anything bypass TinyFish?* No. A test fails if any module opens a web connection outside the TinyFish client.
- *Why TinyFish?* Search finds pages, Fetch reads them free, Agent handles the one client-rendered site, Monitor watches for new hiring challenges.
