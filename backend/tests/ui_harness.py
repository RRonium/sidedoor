"""UI test harness: serves the built web app against the replay transport, so the browser tests in
tests/ui_check.py can drive the real UI end to end without a TinyFish key.

TEST ONLY. Never used to run SideDoor for real; the app itself refuses to search without a key.

    python -m tests.ui_harness            # http://127.0.0.1:8010
    SLOW=1 python -m tests.ui_harness     # live-like latency (a search takes ~25 s)
    CHAOS=mlh_down,devpost_blocked,luma_empty python -m tests.ui_harness   # failing sources
    PORT=8011 python -m tests.ui_harness
"""

from __future__ import annotations

import os
import tempfile

import uvicorn

from sidedoor.api.main import create_app
from sidedoor.config import Settings
from sidedoor.google_calendar import GoogleCalendar
from sidedoor.pipeline import dates
from sidedoor.store import Store
from sidedoor.tinyfish import TinyFishClient
from tests.conftest import FROZEN, ReplayTinyFish
from tests.fake_google import FakeGoogle


class ReplayGoogle(GoogleCalendar):
    """Skips Google's own consent page: the pop-up goes straight to our callback, as if allowed."""

    def auth_url(self, *, state: str, challenge: str) -> str:
        return f"{self.s.google_redirect_uri}?state={state}&code=replay"


def build():
    dates.freeze(FROZEN)
    port = os.environ.get("PORT", "8010")
    settings = Settings(tinyfish_api_key="replay-only", data_dir=tempfile.mkdtemp(), cors_origins="*",
                        google_client_id="replay-only", google_client_secret="replay-only",
                        google_redirect_uri=f"http://127.0.0.1:{port}/api/calendar/callback")
    slow = float(os.environ.get("SLOW", "0") or 0)
    latency = {"search": 0.7 * slow, "fetch": 2.2 * slow, "agent_step": 1.3 * slow} if slow else None
    chaos = {c.strip() for c in os.environ.get("CHAOS", "").split(",") if c.strip()}
    client = TinyFishClient(settings, Store(":memory:"), transport=ReplayTinyFish(latency=latency, chaos=chaos))
    return create_app(settings, client=client, google=ReplayGoogle(settings, transport=FakeGoogle()))


if __name__ == "__main__":
    uvicorn.run(build(), host="127.0.0.1", port=int(os.environ.get("PORT", "8010")), log_level="warning")
