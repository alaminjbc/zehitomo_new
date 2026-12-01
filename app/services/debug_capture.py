"""Save Chrome screenshots for later review (captcha / failures on VPS)."""

from __future__ import annotations

import base64
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import SCREENSHOTS_DIR

# Set by scraper before agent.run so report_captcha can name files usefully.
_context: dict[str, str] = {}
_saved_this_run: bool = False


def set_capture_context(
    *,
    profile: str = "",
    service: str = "",
    combination_id: str = "",
) -> None:
    global _saved_this_run
    _context.clear()
    _saved_this_run = False
    if profile:
        _context["profile"] = _safe(profile)
    if service:
        _context["service"] = _safe(service)
    if combination_id:
        _context["combination"] = _safe(combination_id)


def clear_capture_context() -> None:
    global _saved_this_run
    _context.clear()
    _saved_this_run = False


def screenshot_saved_this_run() -> bool:
    return _saved_this_run


def _safe(text: str, max_len: int = 40) -> str:
    # Keep ASCII + CJK so Japanese service names stay readable in filenames.
    cleaned = re.sub(
        r"[^\w\-]+",
        "_",
        (text or "").strip(),
        flags=re.UNICODE,
    ).strip("_")
    return (cleaned or "x")[:max_len]


def screenshot_path(tag: str = "capture") -> Path:
    SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    parts = [stamp, _safe(tag)]
    for key in ("profile", "combination", "service"):
        if _context.get(key):
            parts.append(_context[key])
    return SCREENSHOTS_DIR / ("_".join(parts) + ".png")


async def save_browser_screenshot(
    browser_or_session: Any,
    *,
    tag: str = "capture",
    force: bool = False,
) -> Path | None:
    """
    Capture the current Chrome page to screenshots/.

    Accepts browser-use BrowserSession (Browser) or anything with
    take_screenshot(path=...) / get_current_page()+screenshot().
    Skips a second capture in the same run unless force=True (avoids
    CDP errors after the browser has already started shutting down).
    """
    global _saved_this_run
    if _saved_this_run and not force:
        return None

    out = screenshot_path(tag)
    try:
        take = getattr(browser_or_session, "take_screenshot", None)
        if callable(take):
            await take(path=str(out), full_page=False)
            if out.is_file() and out.stat().st_size > 0:
                _saved_this_run = True
                print(f"[screenshot] saved {out}")
                return out

        get_page = getattr(browser_or_session, "get_current_page", None)
        if callable(get_page):
            page = await get_page()
            shot = getattr(page, "screenshot", None)
            if callable(shot):
                raw = await shot(format="png")
                data = raw if isinstance(raw, (bytes, bytearray)) else base64.b64decode(raw)
                out.write_bytes(data)
                _saved_this_run = True
                print(f"[screenshot] saved {out}")
                return out
    except Exception as e:
        print(f"[screenshot] failed ({tag}): {type(e).__name__}: {e}")
        return None

    print(f"[screenshot] no screenshot API on {type(browser_or_session).__name__}")
    return None
