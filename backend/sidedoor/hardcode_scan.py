"""Scans the shipped code for event data that should only ever come from the live web.

Used by Prove-it and by the test suite. Test fixtures (recorded API responses under
backend/tests/fixtures) are excluded on purpose and never loaded at run time."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCAN_DIRS = [ROOT / "backend" / "sidedoor", ROOT / "web" / "src"]
SCAN_EXT = {".py", ".ts", ".tsx", ".js", ".json", ".css", ".html"}


# Words that appear in search queries, comments and docs. A name made only of these words is too
# generic to prove anything, so it is not scanned for.
GENERIC = {"hackathon", "hackathons", "hack", "hacks", "techfest", "india", "national", "national-level",
           "online", "open", "ai", "ml", "challenge", "college", "students", "student", "the", "of", "and",
           "for", "edition", "build", "summit", "2025", "2026", "2027", "2028", "&", "-", "|", ":"}


# Platforms and programmes SideDoor itself reads or labels. A listing may name one as its organiser,
# and the code naming it is not hardcoded event data.
OWN_NAMES = {"hackerearth", "major league hacking", "hack2skill", "devfolio", "devpost", "unstop", "reskilll",
             "google summer of code", "company careers boards"}


def scanned() -> str:
    """The folders that exist here: the container image holds the built web app, not web/src."""
    return " and ".join(str(d.relative_to(ROOT)) for d in SCAN_DIRS if d.exists())


def _own(name: str) -> bool:
    return re.sub(r"^www\.|\.(com|co|io|in)$", "", name.lower()) in OWN_NAMES


def _specific(name: str) -> bool:
    tokens = [t for t in re.split(r"[\s,()]+", name.lower()) if t]
    return len(name) >= 8 and any(t not in GENERIC and not t.replace(".", "").isdigit() for t in tokens)


def scan(needles: list[str], dirs: list[Path] | None = None) -> list[dict]:
    """Returns [{"needle", "file", "line"}] for every exact, case-insensitive hit."""
    clean = sorted({n.strip() for n in needles if n and _specific(n.strip()) and not _own(n.strip())}, key=len, reverse=True)
    hits: list[dict] = []
    for base in dirs or SCAN_DIRS:
        if not base.exists():
            continue
        for path in base.rglob("*"):
            if path.suffix not in SCAN_EXT or not path.is_file() or "node_modules" in path.parts:
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="ignore").lower()
            except OSError:
                continue
            for n in clean:
                idx = text.find(n.lower())
                if idx >= 0:
                    hits.append({"needle": n, "file": str(path.relative_to(ROOT)),
                                 "line": text.count("\n", 0, idx) + 1})
    return hits
