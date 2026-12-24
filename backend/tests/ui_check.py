"""Browser test of the whole UI flow with Playwright. Run the harness first:

    python -m tests.ui_harness &      # serves web/dist on :8010 with the replay transport
    python -m tests.ui_check [out_dir]

Walks: profile step -> validation -> search with live agent wall -> results -> inspector ->
switcher and index drawer -> Get hired lane -> sorting and filters -> calendar -> command palette ->
Prove it -> export menu -> opportunities -> light theme -> phone width -> reduced motion.
Also checks the scene behind the page (drawn, moving, still when asked), the focus and Escape rules.
Fails on any console error or failed request, and saves a screenshot of every step."""

from __future__ import annotations

import csv
import io
import json
import os
import re
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

URL = "http://127.0.0.1:8010/"


def launch(p):
    """Chrome from CHROME_PATH, else the usual Linux path, else wherever Playwright finds it installed."""
    path = os.environ.get("CHROME_PATH") or "/usr/bin/google-chrome"
    where = {"executable_path": path} if os.environ.get("CHROME_PATH") or Path(path).exists() else {"channel": "chrome"}
    return p.chromium.launch(args=["--no-sandbox"], **where)


def has_scene(page) -> bool:
    """The canvas shows a picture, not one flat colour. Read inside a frame, before it is cleared."""
    return page.evaluate("""() => new Promise((done) => requestAnimationFrame(() => {
        const c = document.querySelector(".backdrop"), t = document.createElement("canvas");
        if (c.hidden) return done(false);
        window.dispatchEvent(new Event("scroll"));  // asks a still page for a fresh frame
        t.width = 64; t.height = 40;
        const x = t.getContext("2d");
        let tries = 0;
        const look = () => {
            x.drawImage(c, 0, 0, 64, 40);
            const d = x.getImageData(0, 0, 64, 40).data, seen = new Set();
            for (let i = 0; i < d.length; i += 4) seen.add((d[i] >> 3) + "," + (d[i + 1] >> 3) + "," + (d[i + 2] >> 3));
            if (seen.size > 40) return done(true);
            if (++tries > 60) return done(false);
            window.dispatchEvent(new Event("scroll"));
            requestAnimationFrame(look);
        };
        look();
    }))""")


def main(out: Path) -> int:
    out.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []
    with sync_playwright() as p:
        browser = launch(p)
        context = browser.new_context(viewport={"width": 1600, "height": 1000}, device_scale_factor=1,
                                      permissions=["clipboard-read", "clipboard-write"])
        page = context.new_page()
        page.on("console", lambda m: m.type == "error" and errors.append(f"console: {m.text}"))
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on("requestfailed", lambda r: "streaming" not in r.url and errors.append(f"requestfailed: {r.url}"))

        page.goto(URL)
        expect(page.get_by_text("Start with your student profile")).to_be_visible()
        page.wait_for_timeout(900)
        expect(page.get_by_text("Every web read runs through TinyFish")).to_be_visible()
        page.wait_for_timeout(2500)
        assert has_scene(page), "the scene was not drawn"
        one = page.screenshot(path=str(out / "00-home.png"))
        page.wait_for_timeout(400)
        assert page.screenshot() != one, "the scene should be moving"
        for i, at in enumerate((1.0, 1.6, 2.2)):  # the edge between two chapters, a title, its text
            page.evaluate(f"scrollTo(0, {at} * innerHeight)")
            page.wait_for_timeout(1200)
            page.screenshot(path=str(out / f"01-scroll-{i}.png"))

        # Validation: the institution is required and starts empty.
        page.get_by_role("button", name="Start the radar").click()
        expect(page.get_by_text("Enter your institution.")).to_be_visible()
        page.get_by_placeholder("Your college or university").fill("Anna University")

        # Validation: removing every interest blocks the search.
        while page.locator(".tag button").count():
            page.locator(".tag button").first.click()
        expect(page.get_by_text("Add at least one interest.")).to_be_visible()
        expect(page.get_by_role("button", name="Start the radar")).to_be_disabled()
        page.get_by_role("button", name="+ AI and machine learning").click()
        page.get_by_role("button", name="+ Python").click()
        page.screenshot(path=str(out / "02-profile-valid.png"))

        page.get_by_role("button", name="Start the radar").click()
        expect(page.locator(".pill-nav")).to_be_visible()
        expect(page.locator(".vh-title")).to_have_text("All hackathons")  # the list stays in view while it fills
        page.wait_for_timeout(150)
        page.screenshot(path=str(out / "03-running.png"))
        expect(page.locator(".ev").first).to_be_visible(timeout=30000)
        if page.locator(".d-live").count():
            page.screenshot(path=str(out / "03b-live-preview.png"))
        # Final, verified results replace the live preview.
        expect(page.locator(".d-live")).to_have_count(0, timeout=60000)
        page.wait_for_timeout(900)
        page.screenshot(path=str(out / "04-results.png"))
        rows = page.locator(".ev").count()
        assert rows >= 15, f"expected 15+ rows, got {rows}"

        # Inspector shows receipts and door evidence for a selected row.
        page.locator(".ev").nth(1).click()
        expect(page.locator(".d-insp h2")).to_be_visible()
        expect(page.locator(".i-receipts summary")).to_be_visible()
        page.screenshot(path=str(out / "05-inspector.png"))

        # Prep brief: the page's own words, under the page's own headings.
        page.locator(".ev", has_text="Hacktron 2026").first.click()
        page.get_by_role("tab", name="Prep brief").click()
        expect(page.locator(".pb-sec[data-key='problem'] h3")).to_contain_text("Problem statements and themes")
        expect(page.locator(".pb-sec[data-key='judging'] .pb-items li").first).to_have_text("Innovation & Creativity – 25%")
        expect(page.locator(".d-insp")).to_contain_text("No heading was found for: rounds and timeline, what to submit")
        expect(page.locator(".d-insp")).to_contain_text("Devpost lists no ended hackathon with this name")
        page.get_by_role("button", name="Copy for my team").click()
        expect(page.locator(".toast")).to_contain_text("Prep brief copied")
        copied = page.evaluate("navigator.clipboard.readText()")
        assert copied.startswith("Hacktron 2026: prep brief") and "- Innovation & Creativity – 25%" in copied and "HOW IT IS JUDGED" in copied, copied[:300]
        page.wait_for_timeout(300)
        page.screenshot(path=str(out / "05c-prep-brief.png"))

        # What won before: earlier editions, as Devpost states them, with a link to the winners.
        page.locator(".ev", has_text="Codegeist 2026").first.click()
        expect(page.locator(".pb-past > li")).to_have_count(4, timeout=15000)
        latest = page.locator(".pb-past > li").first
        expect(latest).to_contain_text("Codegeist 2024")
        expect(latest).to_contain_text("3,704 registered")
        assert latest.locator(".pb-gallery").get_attribute("href") == "https://codegeist.devpost.com/project-gallery"
        expect(latest.locator(".pb-winners li")).to_have_count(3)  # the projects Devpost marks as winners
        expect(latest.locator(".pb-winners li").first).to_contain_text("Capable Images for Confluence")
        assert page.locator(".pb-past > li").nth(1).locator(".pb-winners").count() == 0
        # this event's own page was read just now: its criteria are listed, not its judges
        expect(page.locator(".pb-sec[data-key='judging'] .pb-items li").first).to_have_text("Technological Implementation - 20%")
        page.wait_for_timeout(300)
        page.screenshot(path=str(out / "05d-what-won-before.png"))

        # Submission lines can be ticked; ticks and saved hackathons live in this browser.
        page.locator(".ev", has_text="ASIA Hackathon").first.click()
        first_tick = page.locator(".pb-sec[data-key='submission'] input.tick").first
        first_tick.check()
        page.get_by_role("button", name="Save", exact=True).click()
        expect(page.locator(".pill-item", has_text="My hackathons")).to_contain_text("1")
        page.locator(".i-actions .i-stage").select_option("registered")
        page.locator(".ev", has_text="Hacktron 2026").first.click()
        page.get_by_role("button", name="Save", exact=True).click()
        page.keyboard.press("5")
        expect(page.locator(".mine-row")).to_have_count(2)
        row = page.locator(".mine-row", has_text="ASIA Hackathon")
        expect(row.locator(".i-stage")).to_have_value("registered")
        expect(row).to_contain_text("1 submission item ticked")
        page.wait_for_timeout(300)
        page.screenshot(path=str(out / "05e-my-hackathons.png"))
        # Workspace: notes, links and to-dos are yours and stay in this browser.
        row.locator(".mine-work summary").click()
        row.locator("textarea").fill("Voice-first triage bot. Ask about the dataset licence.")
        row.get_by_placeholder("Add a to-do, then press Enter").fill("Record the demo video")
        row.get_by_placeholder("Add a to-do, then press Enter").press("Enter")
        row.locator(".mine-todos input.tick").check()
        expect(row.locator(".mine-work summary")).to_contain_text("1 of 1 to-dos done · notes")
        page.wait_for_timeout(200)
        page.screenshot(path=str(out / "05f-workspace.png"))
        with page.expect_download() as dl:
            page.get_by_role("button", name="Add to my calendar").click()
        ics = Path(dl.value.path()).read_text()
        assert ics.startswith("BEGIN:VCALENDAR") and ics.rstrip().endswith("END:VCALENDAR"), ics[:200]
        assert "SUMMARY:Registration closes: ASIA Hackathon" in ics and "SUMMARY:Registration closes: Hacktron 2026" in ics
        assert "TRIGGER:-P1D" in ics and ics.count("BEGIN:VEVENT") == ics.count("END:VEVENT") >= 2
        stored = page.evaluate("JSON.parse(localStorage.getItem('sidedoor.mine.v1'))")
        assert stored["saved"][row.get_attribute("data-id") or next(k for k, v in stored["saved"].items() if v["name"] == "ASIA Hackathon")]["todos"] == [{"text": "Record the demo video", "done": True}]
        assert len(stored["saved"]) == 2 and len(next(iter(stored["ticks"].values()))) == 1, stored
        page.locator(".mine-row", has_text="Hacktron 2026").get_by_role("button", name="Remove Hacktron 2026").click()
        expect(page.locator(".mine-row")).to_have_count(1)
        page.locator(".mine-row .link-btn").click()  # back to its details, from the tracker
        expect(page.locator(".d-insp h2")).to_have_text("ASIA Hackathon")
        page.get_by_role("tab", name="Prep brief").click()
        expect(page.locator(".pb-sec[data-key='submission'] input.tick").first).to_be_checked()
        page.get_by_role("tab", name="Overview").click()

        # Insights: every bar is a count over the list, and a bar with a filter opens exactly that many rows.
        page.keyboard.press("6")
        expect(page.locator(".ins-card")).to_have_count(9)
        listed = int(page.locator(".insights .vh-count").inner_text())
        week = page.locator(".bar-row", has_text="Within 7 days")
        n7 = int(week.locator("b").inner_text())
        page.wait_for_timeout(200)
        page.screenshot(path=str(out / "05g-insights.png"))
        week.click()
        expect(page.locator(".fchip")).to_have_count(1)
        assert page.locator(".ev").count() == n7 > 0, (page.locator(".ev").count(), n7)
        for label, in (("Within 30 days",), ("Online",), ("State an amount",), ("Stated team size fits",), ("Unstop",)):
            page.keyboard.press("6")
            bar = page.locator(".bar-row", has_text=label).first
            want = int(bar.locator("b").inner_text().replace(",", ""))
            bar.click()
            assert page.locator(".ev").count() == want > 0, (label, page.locator(".ev").count(), want)
        page.keyboard.press("6")
        parts = [int(b.replace(",", "")) for b in page.locator(".ins-card", has_text="Entry fee").locator(".bar-row b").all_inner_texts()]
        assert sum(parts) == listed, f"every hackathon is in exactly one entry-fee bar: {parts} vs {listed}"
        doors = [int(b) for b in page.locator(".ins-card", has_text="Path to a job").locator(".bar-row b").all_inner_texts()]
        assert sum(doors) == listed, (doors, listed)
        page.keyboard.press("1")
        page.locator(".chips-clear").click()

        # Compare: up to three side by side, fact by fact, and no winner picked.
        page.locator(".ev").nth(0).click()
        page.get_by_role("button", name="Compare", exact=True).click()
        page.locator(".ev").nth(1).click()
        page.get_by_role("button", name="Compare", exact=True).click()
        page.get_by_role("button", name="See the 2 side by side").click()
        expect(page.locator(".cmp thead th")).to_have_count(2)
        expect(page.locator(".cmp tbody tr")).to_have_count(13)
        expect(page.locator(".cmp tbody tr").first).to_contain_text("Registration closes")
        page.wait_for_timeout(200)
        page.screenshot(path=str(out / "05h-compare.png"))
        page.locator(".cmp thead th .icon-btn").first.click()
        expect(page.locator(".cmp thead th")).to_have_count(1)
        page.get_by_role("button", name="Clear").click()
        expect(page.locator(".compare")).to_contain_text("Nothing to compare yet")
        assert page.locator(".pill-item", has_text="Compare").count() == 0
        page.keyboard.press("1")
        page.locator(".ev").nth(1).click()

        # There is no score anywhere: the details pane gives plain reasons and the event's place.
        assert page.locator(".ev-score, .calc-table, .hire-slider").count() == 0
        expect(page.locator(".d-insp")).to_contain_text("Why it is listed here")
        expect(page.locator(".d-insp")).to_contain_text("There is no score")
        page.locator(".c-info").click()
        expect(page.locator(".sc-tip")).to_contain_text("There is no score")
        expect(page.locator(".sc-steps").first.locator("li")).to_have_count(5)
        expect(page.locator(".sc-levels").first.locator("tr")).to_have_count(6)
        page.wait_for_timeout(300)
        page.screenshot(path=str(out / "05b-order.png"))

        # "How the order works" is a page; the list is one click back.
        page.get_by_role("button", name="Back to the list").click()
        expect(page.locator(".ev").first).to_be_visible()

        # The floating switcher grows into every chapter and takes you there.
        page.locator(".pill-summary").click()
        expect(page.locator(".pill-item", has_text="Insights")).to_be_visible()
        page.screenshot(path=str(out / "05i-switcher.png"))
        page.locator(".pill-item", has_text="Calendar").click()
        expect(page.locator(".cal-grid")).to_be_visible()
        expect(page.locator(".pill-rows")).to_be_hidden()
        page.keyboard.press("1")

        # The index drawer resizes by dragging its edge, and a double-click resets it.
        page.keyboard.press("Control+b")
        expect(page.locator(".nav")).to_be_visible()
        expect(page.locator(".nav-item", has_text="My hackathons")).to_contain_text("1")
        expect(page.locator(".source-row").first).to_be_visible()
        page.wait_for_timeout(500)  # it slides in
        page.screenshot(path=str(out / "05j-index.png"))
        before = page.locator(".nav").bounding_box()["width"]
        box = page.locator(".nav .rz").bounding_box()
        page.mouse.move(box["x"] + 4, box["y"] + 200)
        page.mouse.down()
        page.mouse.move(box["x"] + 64, box["y"] + 200, steps=4)
        page.mouse.up()
        after = page.locator(".nav").bounding_box()["width"]
        assert 50 <= after - before <= 70, f"sidebar should grow by the drag (was {before}, now {after})"
        page.locator(".nav .rz").dblclick()
        assert abs(page.locator(".nav").bounding_box()["width"] - before) < 2, "double-click resets the size"
        # While it is open the page beneath takes no focus; closing gives the focus back.
        assert page.evaluate("[...document.querySelectorAll('.main, .top, .pill-nav')].every((e) => e.inert)")
        page.keyboard.press("Escape")
        expect(page.locator(".nav")).to_have_count(0)
        assert not page.evaluate("document.querySelector('.main').inert")
        # It closes on any choice, also the lane you are already in.
        for label in ("All hackathons", "Get hired", "Get hired", "All hackathons"):
            page.keyboard.press("Control+b")
            page.locator(".nav-item", has_text=label).click()
            expect(page.locator(".nav")).to_have_count(0)

        # The switcher comes before the page in tab order, and Escape gives the focus back to it.
        order = page.evaluate("""() => { const a = [...document.querySelectorAll('a[href], button, input, [tabindex="0"]')]
            .filter((e) => e.checkVisibility({ checkVisibilityCSS: true })); return a.indexOf(document.querySelector('.pill-summary')); }""")
        assert 0 <= order < 12, f"the switcher is {order} stops away"
        page.locator(".pill-summary").focus()
        page.keyboard.press("Enter")
        page.locator(".pill-item").nth(2).focus()
        page.keyboard.press("Escape")
        assert page.evaluate("document.activeElement.className") == "pill-summary"

        # J and K keep the chosen row clear of every bar that sticks to the top.
        page.evaluate("document.activeElement?.blur()")
        for key in ["j"] * 14 + ["k"] * 12:
            page.keyboard.press(key)
            hidden = page.evaluate("""() => { const r = document.querySelector('.ev.sel').getBoundingClientRect();
                const bars = ['.top', '.vh', '.d-cols'].reduce((n, s) => Math.max(n, document.querySelector(s).getBoundingClientRect().bottom), 0);
                const g = [...document.querySelectorAll('.d-group')].map((e) => e.getBoundingClientRect()).filter((b) => b.top < bars + 2 && b.bottom > bars);
                return r.top < Math.max(bars, ...g.map((b) => b.bottom)) - 1 || r.bottom > innerHeight; }""")
            assert not hidden, f"the selected row is hidden after {key}"
        page.evaluate("scrollTo(0, 0)")

        # The list is grouped by whether you can enter, with a count on each group.
        groups = page.locator(".d-group").all_inner_texts()
        assert groups and groups[0].startswith("You can enter"), groups
        # Get hired lane.
        page.keyboard.press("2")
        page.wait_for_timeout(600)
        hired_rows = page.locator(".ev").count()
        assert 0 < hired_rows < rows, f"hired lane should be a non-empty subset ({hired_rows} of {rows})"
        page.locator(".ev").first.click()
        page.wait_for_timeout(300)
        page.screenshot(path=str(out / "06-get-hired.png"))

        # Sorting by a real column. "Closes" puts the soonest deadline first; again reverses it.
        page.keyboard.press("1")
        page.wait_for_timeout(400)

        def days_left() -> list[int]:
            return [int(t.split("d")[0]) for t in page.locator(".ev .ev-when b").all_inner_texts() if t.endswith("d left")]

        page.locator(".c-sort", has_text="Closes").click()
        page.wait_for_timeout(300)
        soonest = days_left()
        assert len(soonest) >= 5 and soonest == sorted(soonest), f"closing soonest first: {soonest[:8]}"
        page.locator(".c-sort", has_text="Closes").click()
        page.wait_for_timeout(300)
        latest = days_left()
        assert latest == sorted(latest, reverse=True), f"reversed: {latest[:8]}"
        page.locator(".c-sort", has_text="Prize").click()
        page.wait_for_timeout(300)
        assert "not stated" not in page.locator(".ev .ev-num").first.inner_text(), "biggest prize first, unknown last"
        page.screenshot(path=str(out / "07-sorted-by-prize.png"))
        assert page.locator(".d-group").count() == 0, "groups belong to the default order only"
        page.get_by_role("button", name="Display").click()
        page.locator(".pop-list button", has_text="Best for you").click()
        page.keyboard.press("Escape")
        page.wait_for_timeout(300)
        expect(page.locator(".c-info")).to_contain_text("best for you first")

        # The new filters narrow the list and say how many are on.
        before_filter = page.locator(".ev").count()
        page.get_by_role("button", name="Filter").click()
        page.locator(".toggle", has_text="Only with a prize amount stated").click()
        page.wait_for_timeout(300)
        page.screenshot(path=str(out / "07b-filter-menu.png"))
        page.keyboard.press("Escape")
        expect(page.locator(".fchip")).to_have_count(1)
        with_prize = page.locator(".ev").count()
        assert 0 < with_prize < before_filter and page.locator(".ev .ev-num i", has_text="not stated").count() == 0
        page.locator(".chips-clear").click()
        page.wait_for_timeout(300)
        assert page.locator(".ev").count() == before_filter

        # The name is the way home, and home keeps the results.
        rows = page.locator(".ev").count()
        page.locator(".top-brand").click()
        expect(page.locator(".w-intro")).to_be_visible()
        page.get_by_role("button", name="Back to results").click()
        expect(page.locator(".ev")).to_have_count(rows)

        # Calendar view.
        page.keyboard.press("3")
        expect(page.locator(".cal-grid")).to_be_visible()
        # Your own dates come first; every hackathon date is one click away.
        expect(page.get_by_role("radio", name="Only mine")).to_be_checked()
        page.get_by_role("radio", name="All hackathons").click()
        page.locator("button[aria-label='Next month']").click()
        page.wait_for_timeout(400)
        page.screenshot(path=str(out / "08-calendar.png"))
        page.keyboard.press("1")

        # Command palette.
        page.get_by_role("button", name="Search", exact=True).click()
        expect(page.locator(".palette")).to_be_visible()
        page.keyboard.type("prove")
        page.wait_for_timeout(250)
        page.screenshot(path=str(out / "09-palette.png"))
        page.keyboard.press("Enter")

        # Prove it streams seven checks; all must pass.
        expect(page.locator(".checks li.ok, .checks li.bad")).to_have_count(7, timeout=30000)
        bad = page.locator(".checks li.bad").count()
        page.wait_for_timeout(300)
        page.screenshot(path=str(out / "10-prove-it.png"))
        assert bad == 0, f"{bad} Prove-it checks failed"

        # TinyFish panel.
        page.get_by_role("button", name="Evidence").click()
        page.get_by_role("menuitem", name="TinyFish usage").click()
        page.wait_for_timeout(400)
        page.screenshot(path=str(out / "11-tinyfish.png"))

        expect(page.locator(".tf-grid")).to_be_visible()

        # Profile sheet re-opens over the workbench.
        page.keyboard.press("p")
        expect(page.get_by_text("Edit student profile")).to_be_visible()
        page.wait_for_timeout(500)
        page.screenshot(path=str(out / "12-profile-sheet.png"))
        page.keyboard.press("Escape")

        # Export menu opens and lists four formats.
        page.keyboard.press("1")
        page.locator(".d-menu > button").click()
        expect(page.locator(".d-menu-pop button")).to_have_count(4)
        page.wait_for_timeout(300)
        page.screenshot(path=str(out / "12b-export.png"))
        page.keyboard.press("Escape")

        # A deadline is called what the source calls it, with a time only when the source gave one.
        for name, label, when in (("Hacktron 2026", "Registration closes", r"20 Dec 2026 23:53 IST$"),
                                  ("QNX Global Hackathon", "Submissions close", r"15 Dec 2026$"),
                                  ("Innerve 11.0", "Applications close", r"30 Dec 2026, about \d\d:\d\d IST$")):
            page.evaluate("document.activeElement?.blur()")
            page.keyboard.press("Control+k")
            page.keyboard.type(name)
            page.locator(".palette-list li", has_text=name).first.click()
            expect(page.locator(".d-insp h2")).to_have_text(name)
            said = page.locator(".d-insp").inner_text()
            assert re.search(rf"^{label}\s*\n{when}", said, re.M), f"{name}: {said[:900]}"
        # The same words go into the saved copy and its calendar file; a day with no time is a whole day.
        page.locator(".d-insp").get_by_role("button", name="Save", exact=True).click()
        page.keyboard.press("5")
        expect(page.locator(".mine-row", has_text="Innerve 11.0")).to_contain_text("Applications close")
        expect(page.locator(".mine-row", has_text="Innerve 11.0")).to_contain_text("about")
        with page.expect_download() as dl:
            page.get_by_role("button", name="Add to my calendar").click()
        ics = Path(dl.value.path()).read_text()
        assert "SUMMARY:Applications close: Innerve 11.0" in ics and "DTSTART;VALUE=DATE:20261230" in ics
        page.locator(".mine-row", has_text="Innerve 11.0").get_by_role("button", name="Remove").click()

        # Opportunities: internships matched to the profile's tags.
        page.keyboard.press("4")
        # Open-source programmes, each read from its own page.
        expect(page.locator(".prog-card")).to_have_count(3, timeout=15000)
        gsoc = page.locator(".prog-card", has_text="Google Summer of Code")
        expect(gsoc).to_contain_text("Next on its timeline")
        expect(gsoc).to_contain_text("January 18 - 18:00 UTC")
        expect(page.locator(".prog-card", has_text="Outreachy")).to_contain_text("This page states no dates")
        expect(page.locator(".oc").first).to_be_visible(timeout=30000)
        expect(page.locator(".op-summary")).to_be_visible(timeout=30000)
        cards = page.locator(".oc").count()
        assert cards >= 5, f"expected 5+ opportunity cards, got {cards}"
        assert page.locator(".oc .oc-tags .hit").count() >= cards, "every card shows the tags it matched"
        assert "matched" in page.locator(".oc .oc-score").first.inner_text(), "cards show tags matched, not a score"
        page.wait_for_timeout(500)
        page.screenshot(path=str(out / "12c-opportunities.png"))
        with page.expect_download() as dl:
            page.locator(".op").get_by_role("button", name="Export").click()
        sheet = list(csv.DictReader(io.StringIO(Path(dl.value.path()).read_text())))
        roles = page.locator(".oc:not(.prog-card) h3").all_inner_texts()
        assert sorted(r["title"] for r in sheet) == sorted(roles), "the spreadsheet holds the roles on the page"
        page.locator(".op-check", has_text="Paid only").click()
        page.wait_for_timeout(300)
        assert 0 < page.locator(".oc").count() <= cards
        page.keyboard.press("1")
        expect(page.locator(".ev").first).to_be_visible()

        # Light theme renders.
        page.locator("button[title='Toggle theme']").click()
        page.wait_for_timeout(400)
        page.screenshot(path=str(out / "13-light.png"))

        # Narrow window still usable.
        page.set_viewport_size({"width": 1100, "height": 800})
        page.wait_for_timeout(300)
        page.screenshot(path=str(out / "14-narrow.png"))
        # Here the details lie over the page, so Escape closes them.
        if page.locator(".d-insp").count() == 0:
            page.locator(".ev").first.click()
        expect(page.locator(".d-insp")).to_be_visible()
        page.keyboard.press("Escape")
        expect(page.locator(".d-insp")).to_have_count(0)
        page.locator(".ev").first.click()

        # New since the last search: forget one listed hackathon, search again, and only that one is marked new.
        page.set_viewport_size({"width": 1600, "height": 1000})
        assert page.locator(".tagp.new").count() == 0 and page.locator(".d-new").count() == 0, "a first search marks nothing as new"
        forgotten = page.locator(".ev").nth(2).get_attribute("data-id")
        page.evaluate("""(id) => { const k = 'sidedoor.mine.v1'; const m = JSON.parse(localStorage.getItem(k));
            for (const key of Object.keys(m.seen)) m.seen[key] = m.seen[key].filter((x) => x !== id);
            localStorage.setItem(k, JSON.stringify(m)); }""", forgotten)
        page.reload()
        expect(page.get_by_role("button", name="My hackathons")).to_be_visible()  # saved ones are one click from the welcome page
        page.get_by_role("button", name="Start the radar").click()
        expect(page.locator(".ev").first).to_be_visible(timeout=30000)
        expect(page.locator(".d-live")).to_have_count(0, timeout=60000)
        expect(page.locator(".tagp.new")).to_have_count(1)
        assert page.locator(".ev", has=page.locator(".tagp.new")).get_attribute("data-id") == forgotten
        expect(page.locator(".d-new")).to_have_text("1 new since your last search")
        page.wait_for_timeout(300)
        page.screenshot(path=str(out / "15-new-since-last-search.png"))
        # A phone: the menu button replaces the switcher, and nothing scrolls sideways.
        page.set_viewport_size({"width": 390, "height": 844})
        page.evaluate("scrollTo(0, 0)")
        expect(page.locator(".pill-nav")).to_be_hidden()
        page.get_by_role("button", name="Hide details").click()  # left open from the wide window
        expect(page.locator(".d-insp")).to_have_count(0)

        def fits(name: str) -> None:
            page.wait_for_timeout(700)
            wide = page.evaluate("document.documentElement.scrollWidth - innerWidth")
            assert wide <= 0, f"{name}: the page is {wide}px wider than the phone"
            page.screenshot(path=str(out / f"16-phone-{name}.png"))

        fits("list")
        page.locator(".ev").first.click()
        expect(page.locator(".d-insp h2")).to_be_visible()
        fits("details")
        page.get_by_role("button", name="Hide details").click()
        for key, name in (("3", "calendar"), ("4", "opportunities"), ("6", "insights")):
            page.evaluate("document.activeElement?.blur()")
            page.keyboard.press(key)
            if name == "calendar":
                page.get_by_role("radio", name="All hackathons").click()
            fits(name)
            if name == "calendar":  # days too narrow for names are counted, and named in a list below
                assert page.locator(".cal-chip:visible").count() == 0
                expect(page.locator(".cal-count:visible").first).to_have_text(re.compile(r"^\d+$"))
                assert page.locator(".cal-line:visible b").first.inner_text().strip()
                expect(page.locator(".cal-line", has_text="QNX Global Hackathon").first).to_contain_text("submissions close")
        page.get_by_role("button", name="Open the index").click()
        expect(page.locator(".nav")).to_be_visible()
        fits("menu")
        page.locator(".nav-item", has_text="How the order works").click()
        expect(page.locator(".nav")).to_have_count(0)
        fits("order")
        context.close()

        # What the scene costs, where the focus goes, and what the pill and messages may cover.
        rest = browser.new_context(viewport={"width": 1100, "height": 800})
        page = rest.new_page()
        page.on("console", lambda m: m.type == "error" and errors.append(f"console: {m.text}"))
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.add_init_script("""(() => { const p = WebGL2RenderingContext.prototype, f = p.bindFramebuffer; window.frames_ = 0;
            p.bindFramebuffer = function (t, b) { if (b === null) window.frames_++; return f.call(this, t, b); }; })()""")
        page.goto(URL)
        page.get_by_placeholder("Your college or university").fill("Anna University")
        page.get_by_role("button", name="Start the radar").click()
        expect(page.locator(".ev").first).to_be_visible(timeout=30000)
        expect(page.locator(".d-live")).to_have_count(0, timeout=60000)

        def drawn() -> int:
            page.wait_for_timeout(1200)
            before = page.evaluate("frames_")
            page.wait_for_timeout(700)
            return page.evaluate("frames_") - before

        assert drawn() > 5, "the scene moves behind a title"
        for key, layer in (("p", ".sheet-backdrop"), ("Control+k", ".palette-backdrop"), ("Control+b", ".drawer")):
            page.locator(".pill-summary").focus()
            page.keyboard.press(key)
            expect(page.locator(layer)).to_be_visible()
            assert drawn() == 0, f"the scene is drawn under {layer}"
            page.keyboard.press("Escape")
            expect(page.locator(layer)).to_have_count(0)
            assert page.evaluate("document.activeElement.className") == "pill-summary", f"{layer} lost the focus"
            assert drawn() > 5, f"the scene did not wake after {layer}"
        page.get_by_role("button", name="Evidence").click()
        for key, name in (("ArrowDown", "TinyFish usage"), ("End", "Index and sources"), ("ArrowDown", "Live activity")):
            page.keyboard.press(key)
            expect(page.locator(".top-pop :focus")).to_contain_text(name)
        page.keyboard.press("Tab")
        expect(page.locator(".top-pop")).to_have_count(0)
        assert page.evaluate("document.activeElement.getAttribute('aria-label')") == "Search"
        page.keyboard.press("Control+k")
        page.keyboard.type("digest")
        page.keyboard.press("Enter")
        toast, cols = page.locator(".toast").bounding_box(), page.locator(".d-cols").bounding_box()
        assert toast["y"] >= cols["y"] + cols["height"] or toast["y"] + toast["height"] <= cols["y"], (toast, cols)
        page.evaluate("scrollTo(0, 1500)")
        assert drawn() == 0, "the scene is drawn behind resting text"
        for y in range(1200, 2400, 170):  # nothing readable is half under the pill
            page.evaluate(f"scrollTo(0, {y})")
            page.wait_for_timeout(120)
            assert page.locator(".pill-bed.on").count() == 1
            assert page.locator(".pill-nav").bounding_box()["y"] > page.locator(".pill-bed").bounding_box()["y"]
        rest.close()

        # A source that blocks the read is named as blocked, not as having nothing to list.
        shut = browser.new_context(viewport={"width": 1440, "height": 900})
        page = shut.new_page()
        page.on("console", lambda m: m.type == "error" and errors.append(f"console: {m.text}"))
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        said = {"source": "internshala", "label": "Internshala", "state": "blocked", "count": 0, "kept": 0, "method": "",
                "reason": "bot_blocked"}
        summary = {"search_id": "opp-test", "found": 0, "shown": 0, "paid": 0, "remote": 0, "job_offer": 0,
                   "duration_s": 1.0, "retrieved_at": "2026-12-14T12:00:00+05:30"}
        messages = [{"type": "opp_started", "search_id": "opp-test", "sources": [{"source": "internshala", "label": "Internshala"}]},
                    {"type": "opp_source", **said}, {"type": "opp_results", "items": [], "summary": summary, "sources": [said], "ledger": None},
                    {"type": "done", "ok": True}]
        page.route("**/api/opportunities", lambda r: r.fulfill(
            content_type="text/event-stream", body="".join(f"data: {json.dumps(m)}\n\n" for m in messages)))
        page.goto(URL)
        page.get_by_placeholder("Your college or university").fill("Anna University")
        page.get_by_role("button", name="Start the radar").click()
        expect(page.locator(".ev").first).to_be_visible(timeout=30000)
        page.keyboard.press("4")
        expect(page.locator(".op-src")).to_contain_text("blocked")
        expect(page.locator(".op-note")).to_contain_text("Internshala blocked the read")
        expect(page.locator(".op")).not_to_contain_text("No open roles match")
        page.screenshot(path=str(out / "12d-source-blocked.png"))
        shut.close()

        # Reduced motion: the same front page, standing still.
        calm = browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
        page = calm.new_page()
        page.on("console", lambda m: m.type == "error" and errors.append(f"console: {m.text}"))
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.goto(URL)
        expect(page.get_by_text("Start with your student profile")).to_be_visible()
        page.wait_for_timeout(2500)  # the scene's points are worked out off the main thread
        first = page.screenshot(path=str(out / "17-reduced-motion.png"))
        assert has_scene(page), "the scene was not drawn"
        page.wait_for_timeout(1200)
        assert page.screenshot() == first, "the scene moves despite reduced motion"
        page.locator(".w-links button", has_text="How it works").click()
        assert page.evaluate("scrollY") > 1500, "links must jump at once, not glide, with reduced motion"
        assert page.locator("[data-rv]").count() == 0, "nothing may wait to slide in with reduced motion"
        browser.close()

    if errors:
        print("UI ERRORS:\n" + "\n".join(errors))
        return 1
    print(f"UI OK: {rows} rows, {hired_rows} in Get hired, Prove-it 7/7, screenshots in {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/sidedoor-ui")))
