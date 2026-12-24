"""Browser test of Google Calendar reminders, against the harness and its stand-in for Google (no
real account or calendar is touched). Run by `make ui-check` after tests/ui_check.py.

Walks: optional connect step -> skip it -> search -> remind me, not connected -> connect -> still
nothing added -> add -> update -> internship -> disconnect. Finds things by role and by the `gc-`
classes of components/GoogleCalendar.tsx only, so it survives a redesign that re-mounts them."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from tests.ui_check import launch

URL = os.environ.get("UI_URL", "http://127.0.0.1:8010/")


def main(out: Path) -> int:
    out.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []
    posts: list[str] = []
    with sync_playwright() as p:
        browser = launch(p)
        page = browser.new_context(viewport={"width": 1600, "height": 1000}).new_page()
        page.on("console", lambda m: m.type == "error" and errors.append(f"console: {m.text}"))
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on("request", lambda r: r.url.endswith("/api/calendar/reminders") and posts.append(r.url))
        page.goto(URL)

        # The step is offered, says it is optional, and skipping it changes nothing.
        step = page.get_by_role("region", name="Google Calendar")
        expect(step).to_contain_text("optional")
        step.scroll_into_view_if_needed()
        page.wait_for_timeout(500)
        page.screenshot(path=str(out / "g1-connect-step.png"))
        page.get_by_placeholder("Your college or university").fill("Anna University")
        page.get_by_role("button", name="Start the radar").click()
        expect(page.locator(".ev").first).to_be_visible(timeout=30000)
        expect(page.locator(".d-live")).to_have_count(0, timeout=60000)

        # Not connected: the dates and their source show, and the button connects rather than adds.
        page.locator(".ev", has_text="Hacktron 2026").first.click()
        page.get_by_role("button", name="Remind me").click()
        panel = page.get_by_role("group", name="Add a Google Calendar reminder")
        expect(panel).to_contain_text("Registration closes")
        expect(panel).to_contain_text("read ")
        page.wait_for_timeout(300)
        page.screenshot(path=str(out / "g2-not-connected.png"))
        with page.expect_popup():
            panel.get_by_role("button", name="Connect Google Calendar").click()
        add = panel.get_by_role("button", name="Add to Google Calendar")
        expect(add).to_be_visible(timeout=10000)
        page.wait_for_timeout(500)
        assert not posts, "connecting must never add anything"

        add.click()
        expect(panel.locator(".gc-ok")).to_contain_text("Added for")
        expect(panel.locator(".gc-ok")).to_contain_text("Google will notify you on")
        page.wait_for_timeout(300)
        page.screenshot(path=str(out / "g3-added.png"))
        panel.get_by_role("button", name="Update the reminder").click()
        expect(panel.locator(".gc-ok")).to_contain_text("Updated for")
        assert len(posts) == 2, posts
        kept = page.evaluate("JSON.stringify(localStorage) + document.cookie")
        assert "ya29" not in kept and "sd_gcal" not in kept, "no token or session id is readable by the page"

        # A day the student picks is labelled as theirs.
        panel.get_by_role("radio", name="A day I pick").check()
        panel.get_by_label("Day for the reminder").fill("2026-12-30")
        panel.get_by_role("button", name="Update the reminder").click()
        expect(panel.locator(".gc-ok")).to_contain_text("the day you picked")

        # Internships.
        page.keyboard.press("Escape")
        page.evaluate("document.activeElement?.blur()")  # so that shortcuts work
        page.keyboard.press("4")
        expect(page.locator(".oc").first).to_be_visible(timeout=30000)
        expect(page.locator(".op-summary")).to_be_visible(timeout=30000)
        card = page.locator(".oc", has_text="Closes in").first
        card.get_by_role("button", name="Remind me").click()
        expect(card.locator(".gc-panel")).to_contain_text("Applications close")
        card.get_by_role("button", name="Add to Google Calendar").click()
        expect(card.locator(".gc-ok")).to_contain_text("Added for")
        page.wait_for_timeout(300)
        page.screenshot(path=str(out / "g4-internship.png"))

        # Connected later, and disconnected, from the profile sheet.
        page.keyboard.press("1")
        page.evaluate("document.activeElement?.blur()")  # so that shortcuts work
        page.keyboard.press("p")
        step = page.get_by_role("dialog").get_by_role("region", name="Google Calendar")
        expect(step).to_contain_text("Connected")
        step.get_by_role("button", name="Disconnect").click()
        expect(step.get_by_role("button", name="Connect Google Calendar")).to_be_visible()
        browser.close()
    if errors:
        print("UI ERRORS:\n" + "\n".join(errors))
        return 1
    print(f"Calendar UI OK, screenshots in {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/sidedoor-ui")))
