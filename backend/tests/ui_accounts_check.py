"""Browser test of accounts and the student's own calendar entries, against a made-up Supabase.
`make ui-check` builds the web app for http://supabase.test and runs this after tests.ui_check.

Walks: marks while signed out -> own entry -> sign up -> the question about earlier items -> sync ->
a second browser sees them -> a removal travels -> offline changes are kept -> sign-out clears the
browser -> password reset -> a wrong password. TEST ONLY; no request leaves the machine."""

from __future__ import annotations

import base64
import json
import sys
import time
import uuid
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import expect, sync_playwright

from tests.ui_check import URL, launch

CORS = {"access-control-allow-origin": "*", "access-control-allow-headers": "*", "access-control-allow-methods": "*",
        "access-control-expose-headers": "X-Supabase-Api-Version", "x-supabase-api-version": "2024-01-01"}
EMAIL, PASSWORD = "student@example.com", "a-test-only-password"


class FakeSupabase:
    """The few answers the app needs, with rows kept apart by user as the table's policy does."""

    def __init__(self) -> None:
        self.users: dict[str, dict] = {}
        self.rows: dict[tuple[str, str], dict] = {}
        self.down = False
        self.recover: list[str] = []

    def session(self, user: dict) -> dict:
        def part(x: dict) -> str:
            return base64.urlsafe_b64encode(json.dumps(x).encode()).decode().rstrip("=")

        exp = int(time.time()) + 3600
        token = f"{part({'alg': 'HS256', 'typ': 'JWT'})}.{part({'sub': user['id'], 'exp': exp})}.c2ln"
        public = {"id": user["id"], "email": user["email"], "aud": "authenticated", "app_metadata": {}, "user_metadata": {},
                  "created_at": "2026-12-14T00:00:00Z"}
        return {"access_token": token, "refresh_token": uuid.uuid4().hex, "token_type": "bearer", "expires_in": 3600,
                "expires_at": exp, "user": public}

    def handle(self, route) -> None:
        req = route.request
        if req.method == "OPTIONS":
            return route.fulfill(status=204, headers=CORS)
        if self.down:
            return route.abort()
        path, query = urlparse(req.url).path, parse_qs(urlparse(req.url).query)

        def answer(body, status: int = 200) -> None:
            route.fulfill(status=status, headers=CORS, content_type="application/json", body=json.dumps(body))

        body = json.loads(req.post_data) if req.post_data else {}
        who = None
        token = req.headers.get("authorization", "").removeprefix("Bearer ").split(".")
        if len(token) == 3:
            who = json.loads(base64.urlsafe_b64decode(token[1] + "=" * (-len(token[1]) % 4)))["sub"]
        if path == "/auth/v1/signup":
            if body["email"] in self.users:
                return answer({"code": "user_already_exists", "message": "User already registered"}, 422)
            user = self.users[body["email"]] = {"id": str(uuid.uuid4()), "email": body["email"], "password": body["password"]}
            return answer(self.session(user))
        if path == "/auth/v1/token":
            user = self.users.get(body.get("email", ""))
            if not user or user["password"] != body["password"]:
                return answer({"code": "invalid_credentials", "message": "Invalid login credentials"}, 400)
            return answer(self.session(user))
        if path == "/auth/v1/recover":
            self.recover.append(query["redirect_to"][0])
            return answer({})
        if path == "/auth/v1/user":
            user = next(u for u in self.users.values() if u["id"] == who)
            user["password"] = body.get("password", user["password"])
            return answer(self.session(user)["user"])
        if path == "/auth/v1/logout":
            return route.fulfill(status=204, headers=CORS)
        if path == "/rest/v1/items" and who:
            if req.method == "GET":
                return answer(sorted((r for (u, _), r in self.rows.items() if u == who), key=lambda r: r["id"]))
            for r in body:
                assert r["user_id"] == who, "a row for someone else"
                self.rows[(who, r["id"])] = r
            return route.fulfill(status=201, headers=CORS)
        answer({"message": f"unexpected {req.method} {path}"}, 500)


def main(out: Path) -> int:
    out.mkdir(parents=True, exist_ok=True)
    fake, errors = FakeSupabase(), []
    with sync_playwright() as p:
        browser = launch(p)

        def visit(**kw):
            context = browser.new_context(viewport={"width": 1600, "height": 1000}, **kw)
            context.route("http://supabase.test/**", fake.handle)
            page = context.new_page()
            # The refused password and the time offline are errors on purpose.
            page.on("console", lambda m: m.type == "error" and "Failed to load resource" not in m.text and errors.append(f"console: {m.text}"))
            page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
            page.goto(URL)
            return page

        def mine(page) -> dict:
            return page.evaluate("JSON.parse(localStorage.getItem('sidedoor.mine.v1') ?? '{}')")

        def search(page) -> None:
            page.get_by_placeholder("Your college or university").fill("Anna University")
            page.get_by_role("button", name="Start the radar").click()
            expect(page.locator(".ev").first).to_be_visible(timeout=30000)
            page.wait_for_function("!document.querySelector('.d-wait, .mini-spinner')", timeout=60000)

        def sign(page, email: str, password: str) -> None:
            page.locator(".ac-top").click()
            page.get_by_label("Email").fill(email)
            page.locator("input[type=password]").fill(password)
            page.locator(".ac-sheet .btn-primary").click()

        def synced(page) -> None:
            page.get_by_role("button", name="Account").click()
            expect(page.locator(".ac-menu")).to_contain_text("are synced", timeout=8000)
            page.keyboard.press("Escape")

        def rows() -> dict:
            return {k: r for (_, k), r in fake.rows.items()}

        # Signed out: a hackathon's date is offered with the source's own label.
        page = visit()
        search(page)
        page.locator(".ev").first.click()
        page.get_by_role("button", name="Mark on calendar").click()
        sheet = page.locator(".ac-sheet")
        note = sheet.locator("[data-label]")
        label, day = note.get_attribute("data-label"), sheet.locator("input[type=date]").first.input_value()
        assert label and label != "your date" and day, (label, day)
        page.wait_for_timeout(500)
        page.screenshot(path=str(out / "20-mark.png"))
        # A changed date is the student's, never the source's; changed back, it is the source's again.
        sheet.locator("input[type=date]").first.fill("2027-01-09")
        expect(note).to_have_attribute("data-label", "your date")
        sheet.locator("input[type=date]").first.fill(day)
        expect(note).to_have_attribute("data-label", label)
        sheet.get_by_role("button", name="Cancel").focus()
        page.keyboard.press("3")  # a shortcut must not run behind the dialog
        expect(page.locator(".calendar")).to_have_count(0)
        sheet.get_by_role("button", name="Add to calendar").click()
        expect(page.get_by_role("button", name="On calendar")).to_be_visible()
        (first,) = mine(page)["marks"].values()
        assert first["label"] == label and first["date"] == day, first

        # An internship can be marked from its card.
        page.keyboard.press("4")
        page.get_by_role("button", name="Mark on calendar").first.click(timeout=30000)
        if not sheet.locator("input[type=date]").first.input_value():
            sheet.locator("input[type=date]").first.fill("2027-01-20")
        sheet.get_by_role("button", name="Add to calendar").click()
        expect(sheet).to_have_count(0)

        # The student's own entry, checked before it is kept.
        page.keyboard.press("3")
        page.get_by_role("button", name="Add entry").click()
        sheet.get_by_role("button", name="Add to calendar").click()
        expect(sheet).to_contain_text("Enter a title.")
        sheet.get_by_label("Title").fill("Team practice")
        sheet.locator("input[type=date]").first.fill(time.strftime("%Y-%m-15"))
        sheet.get_by_label("Link").fill("javascript:alert(1)")
        expect(sheet).to_contain_text("Enter a full web address")
        sheet.get_by_label("Link").fill("")
        sheet.get_by_label("Time").fill("18:30")
        sheet.get_by_role("button", name="Add to calendar").click()
        expect(page.locator(".cal-chip.mine", has_text="Team practice")).to_be_visible()
        page.get_by_role("radio", name="Only mine").click()
        assert page.locator(".cal-chip:not(.mine)").count() == 0
        with page.expect_download() as d:
            page.get_by_role("button", name="Download my dates").click()
        ics = Path(d.value.path()).read_text()
        assert ics.count("BEGIN:VEVENT") == 3 and "T130000Z" in ics and "SUMMARY:Team practice" in ics, ics
        page.screenshot(path=str(out / "21-calendar-mine.png"))

        # Creating an account asks before anything made earlier is uploaded.
        page.locator(".ac-top").click()
        page.get_by_role("button", name="Create an account").click()
        page.get_by_label("Email").fill(EMAIL)
        page.locator("input[type=password]").fill("short")
        page.locator(".ac-sheet .btn-primary").click()
        expect(sheet).to_contain_text("Use at least 8 characters.")
        page.locator("input[type=password]").fill(PASSWORD)
        page.screenshot(path=str(out / "22-sign-up.png"))
        page.locator(".ac-sheet .btn-primary").click()
        expect(sheet).to_contain_text("Add these 3 items to your account?", timeout=8000)
        assert not fake.rows, "uploaded before the student answered"
        page.screenshot(path=str(out / "23-ask.png"))
        page.get_by_role("button", name="Add to my account").click()
        page.wait_for_timeout(800)
        synced(page)
        assert len(fake.rows) == 3, fake.rows.keys()

        # A second browser gets them, with no search, and still has them after a reload.
        other = visit()
        sign(other, EMAIL, PASSWORD)
        other.locator(".w-links button", has_text="Calendar").click(timeout=8000)
        expect(other.locator(".cal-chip.mine", has_text="Team practice")).to_be_visible()
        other.reload()
        other.wait_for_timeout(1200)
        assert len(mine(other)["marks"]) == 3
        # It removes one; the first browser drops it too.
        other.locator(".w-links button", has_text="Calendar").click()
        other.locator(".cal-chip.mine", has_text="Team practice").click()
        other.get_by_role("button", name="Remove").click()
        other.wait_for_timeout(1800)
        assert sum(r["deleted"] for r in fake.rows.values()) == 1
        page.reload()
        page.wait_for_timeout(1500)
        assert len(mine(page)["marks"]) == 2, "the removal did not travel"

        # Offline: the change stays here, sign-out warns first, and it is sent once the service answers.
        fake.down = True
        page.locator(".w-links button", has_text="Calendar").click()
        page.get_by_role("button", name="Add entry").click()
        sheet.get_by_label("Title").fill("Made offline")
        sheet.locator("input[type=date]").first.fill("2027-02-02")
        sheet.get_by_role("button", name="Add to calendar").click()
        page.wait_for_timeout(1500)
        page.get_by_role("button", name="Account").click()
        page.get_by_role("button", name="Sign out").click()
        expect(page.locator(".ac-menu")).to_contain_text("1 change has not reached your account", timeout=30000)
        assert len(mine(page)["marks"]) == 3
        fake.down = False
        page.get_by_role("button", name="Try again").click()
        expect(page.locator(".ac-menu")).to_contain_text("are synced", timeout=8000)
        assert any(r["data"].get("title") == "Made offline" for r in fake.rows.values())

        # Signing out clears the account's items from this browser, and only from this browser.
        page.get_by_role("button", name="Sign out").click()
        expect(page.locator(".ac-top")).to_be_visible()
        assert mine(page)["marks"] == {} and mine(page)["saved"] == {}
        assert page.evaluate("localStorage.getItem('sidedoor.auth.v1')") is None
        assert sum(not r["deleted"] for r in rows().values()) == 3

        # A wrong password says so; another account sees nothing of the first.
        sign(page, EMAIL, "not-the-password")
        expect(sheet).to_contain_text("do not match an account")
        page.get_by_role("button", name="Forgot password").click()
        page.locator(".ac-sheet .btn-primary").click()
        expect(sheet).to_contain_text("is on its way")
        assert fake.recover == [URL.rstrip("/")], fake.recover
        page.get_by_role("button", name="Close").click()
        page.locator(".ac-top").click()
        page.get_by_role("button", name="Create an account").click()
        page.get_by_label("Email").fill("other@example.com")
        page.locator("input[type=password]").fill(PASSWORD)
        page.locator(".ac-sheet .btn-primary").click()
        page.wait_for_timeout(1500)
        assert mine(page)["marks"] == {}

        # The link in a reset email opens "choose a new password".
        s = fake.session(fake.users[EMAIL])
        back = visit()
        back.goto(f"{URL}#access_token={s['access_token']}&refresh_token={s['refresh_token']}&expires_in=3600"
                  f"&expires_at={s['expires_at']}&token_type=bearer&type=recovery")
        back.reload()
        expect(back.locator(".ac-sheet")).to_contain_text("Choose a new password", timeout=8000)
        assert "access_token" not in back.url
        back.locator("input[type=password]").fill("another-test-password")
        back.locator(".ac-sheet .btn-primary").click()
        expect(back.locator(".ac-sheet")).to_have_count(0)
        assert fake.users[EMAIL]["password"] == "another-test-password"

        # A phone: the button, the form and the list of days fit.
        phone = visit()
        phone.set_viewport_size({"width": 390, "height": 844})
        sign(phone, EMAIL, "another-test-password")
        phone.locator(".w-links button", has_text="Calendar").click(timeout=8000)
        phone.get_by_role("button", name="Add entry").click()
        phone.wait_for_timeout(500)
        phone.screenshot(path=str(out / "24-phone-entry.png"))
        assert phone.evaluate("document.documentElement.scrollWidth <= innerWidth"), "the page scrolls sideways"
        browser.close()

    if errors:
        print("UI ERRORS:\n" + "\n".join(errors))
        return 1
    print("ACCOUNTS OK")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/sidedoor-ui")))
