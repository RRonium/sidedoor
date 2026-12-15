# Run SideDoor on a Mac (the simple version)

You need about 10 minutes the first time. After that, it's one command.

## 1. Install the tools (first time only)
Open **Terminal** (press ⌘ Space, type "Terminal", press Enter) and paste these one at a time.

```bash
# Homebrew, the Mac app installer for developers (skip if you have it: run `brew -v` to check)
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"

# Python and Node
brew install python@3.12 node
```
If it asks for your Mac password, type it (nothing shows while you type; that's normal) and press Enter.
If Homebrew prints "Next steps: run these commands", run them, then close and reopen Terminal.

## 2. Get the project
Unzip `sidedoor.zip` (double-click it in Downloads). Then in Terminal:
```bash
cd ~/Downloads/sidedoor
```

## 3. Set it up (first time only)
```bash
make setup
```
This installs everything and creates a file called `.env`.

## 4. Add your TinyFish key
```bash
open -e .env
```
TextEdit opens. Find the line `TINYFISH_API_KEY=` and paste your key right after the `=` (no spaces).
Save (⌘ S) and close.

## 5. Run it
```bash
make dev
```
Your browser opens **http://localhost:5173**. Fill in your profile → **Start the radar**.

To stop: click the Terminal window and press **Control + C**.
Next time, just do steps 2 (the `cd` line) and 5.

## If something goes wrong
| You see | Do this |
|---|---|
| `make: command not found` | `xcode-select --install`, then try again |
| `Python 3.11+ needed` | `brew install python@3.12`, close and reopen Terminal |
| `npm: command not found` | `brew install node` |
| `Put your TinyFish key in .env first` | Do step 4 again; make sure the line has no spaces |
| `address already in use` | `lsof -ti:8000 -ti:5173 \| xargs kill` then `make dev` |
| The page says a search is already running | Wait for it to finish, or refresh; a closed tab frees it within a second |
| A source shows "failed" or "blocked" | That site didn't answer or refused bots. The rest still work. Try again later. |

## Handy extras
```bash
make test        # run all checks (about 30 seconds)
make build       # then `make api` and open http://127.0.0.1:8000: everything on one port
```
