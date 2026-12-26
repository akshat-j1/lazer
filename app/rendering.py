"""Lazy, policy-enforced Playwright rendering fallback for dynamic HTML pages.

Cross-platform (macOS, Windows, Linux). Only imported/launched when explicitly
enabled (LAZER_RENDER=1) and static HTML yields empty or JS-shell content.
"""

from __future__ import annotations

import asyncio
from urllib.parse import urlsplit

import httpx

from .acquisition import DestinationPolicy, Download
from .diagnostics import signal
from .parsing import Snapshot
from .schemas import EngineError

MAX_RENDER_BYTES = 5 * 1024 * 1024
DEFAULT_RENDER_TIMEOUT_MS = 8000


def needs_rendering(download: Download, snapshot: Snapshot) -> bool:
    """Return True when static HTML likely requires JavaScript execution."""
    if download.media_type not in {"text/html", "application/xhtml+xml"}:
        return False
    has_script = b"<script" in download.body[:200_000].lower()
    if not snapshot.blocks:
        return has_script
    text_chars = sum(len(block.text) for block in snapshot.blocks[:8])
    return has_script and text_chars < 180


def _url_origin(value: str) -> tuple[str, str, int] | None:
    try:
        parsed = urlsplit(value)
        scheme = parsed.scheme.lower()
        host = (parsed.hostname or "").lower()
        port = parsed.port if parsed.port is not None else (443 if scheme == "https" else 80)
        return (scheme, host, port) if scheme in {"http", "https"} and host else None
    except ValueError:
        return None


async def render_html(
    url: str,
    policy: DestinationPolicy,
    *,
    cookie: str | None = None,
    allowed_origin: tuple[str, str, int] | None = None,
    timeout_ms: int = DEFAULT_RENDER_TIMEOUT_MS,
) -> Download:
    """Render one page in an ephemeral headless Chromium context with strict egress checks."""
    validated = policy.validate(url)
    try:
        from playwright.async_api import TimeoutError as PlaywrightTimeout, async_playwright
    except ImportError:
        signal("render_unavailable")
        raise EngineError("unsupported", "Dynamic rendering is unavailable.", 501) from None

    origin_tuple = allowed_origin or _url_origin(str(validated))
    if cookie and (any(ord(ch) < 32 or ord(ch) == 127 for ch in cookie) or origin_tuple is None):
        raise EngineError("blocked", "Invalid session cookie scope.", 403)

    async def route_guard(route):
        request = route.request
        if request.method not in {"GET", "HEAD"}:
            await route.abort()
            return
        req_url = request.url
        if req_url.startswith(("data:", "about:", "blob:")):
            await route.continue_() if request.resource_type in {"image", "font"} else await route.abort()
            return
        try:
            policy.validate(req_url)
        except EngineError:
            await route.abort()
            return
        # Never forward credentials or cookies off the authorized origin.
        headers = dict(request.headers)
        if cookie and _url_origin(req_url) == origin_tuple:
            headers["cookie"] = cookie
        else:
            headers.pop("cookie", None)
            headers.pop("authorization", None)
        await route.continue_(headers=headers)

    try:
        async with asyncio.timeout(timeout_ms / 1000 + 4.0):
            async with async_playwright() as pw:
                browser = await pw.chromium.launch(headless=True)
                try:
                    context = await browser.new_context(
                        accept_downloads=False,
                        ignore_https_errors=False,
                        java_script_enabled=True,
                        service_workers="block",
                    )
                    try:
                        await context.route("**/*", route_guard)
                        page = await context.new_page()
                        page.set_default_timeout(timeout_ms)
                        await page.goto(str(validated), wait_until="domcontentloaded", timeout=timeout_ms)
                        try:
                            await page.wait_for_load_state("networkidle", timeout=min(2500, timeout_ms))
                        except PlaywrightTimeout:
                            pass
                        final_url = page.url
                        policy.validate(final_url)
                        content = await page.content()
                    finally:
                        await context.close()
                finally:
                    await browser.close()
    except EngineError:
        signal("render_failed")
        raise
    except Exception:
        signal("render_failed")
        raise EngineError("internal", "Dynamic rendering failed.", 502) from None

    encoded = content.encode("utf-8", errors="replace")
    if len(encoded) > MAX_RENDER_BYTES:
        raise EngineError("unsupported", "Rendered page exceeds size limit.", 413)
    signal("rendered_playwright")
    return Download(final_url, "text/html", "utf-8", encoded)
