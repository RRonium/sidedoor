"""Screenshot receipts through TinyBrowser. TinyAgent screenshots have not shipped, so SideDoor
opens a TinyBrowser session (about $0.002 a minute), drives it with Playwright over CDP, takes one
screenshot and closes the session. On demand only, one page at a time.

Requires the optional extra: pip install 'sidedoor[browser]' (Playwright). No browser binary is
needed locally; the browser runs in TinyFish's cloud."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

from .client import TinyFishClient, TinyFishError


class ReceiptsUnavailable(RuntimeError):
    pass


async def screenshot(client: TinyFishClient, url: str, out_dir: Path, name: str, *, search_id: str | None) -> Path:
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:  # optional dependency
        raise ReceiptsUnavailable("Install the browser extra: pip install 'sidedoor[browser]'") from exc
    out_dir.mkdir(parents=True, exist_ok=True)
    started = time.time()
    session = await client.browser_create(url=url, timeout_seconds=90)
    sid, cdp = session.get("session_id"), session.get("cdp_url")
    if not sid or not cdp:
        if sid:
            await client.browser_close(sid)
        raise TinyFishError("browser", "bad_session", str(session)[:200])
    path = out_dir / f"{name}.png"
    try:
        async with async_playwright() as p:
            browser = await p.chromium.connect_over_cdp(cdp)
            ctx = browser.contexts[0] if browser.contexts else await browser.new_context()
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()
            if page.url in ("about:blank", ""):
                await page.goto(url, wait_until="domcontentloaded", timeout=45000)
            else:
                await asyncio.sleep(1.5)
                await page.wait_for_load_state("domcontentloaded", timeout=45000)
            await page.screenshot(path=str(path), full_page=False)
            await browser.close()
    finally:
        await client.browser_close(sid)
        minutes = max(1.0, (time.time() - started) / 60)
        client._log(search_id, "browser", "receipt", round(minutes, 2), path.exists(), url[:120])
    return path
