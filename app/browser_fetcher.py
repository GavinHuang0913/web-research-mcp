from __future__ import annotations

import asyncio
import re
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from playwright.async_api import (
    Browser,
    BrowserContext,
    Page,
    TimeoutError as PlaywrightTimeoutError,
    async_playwright,
)

import logging

logger = logging.getLogger(__name__)

# --- for browser ---
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

ALLOWED_WAIT_UNTIL = {
    "commit",
    "domcontentloaded",
    "load",
    "networkidle",
}


@dataclass
class BrowserFetchResult:
    status: str
    url: str
    final_url: str | None = None
    title: str | None = None
    text: str | None = None
    html: str | None = None
    http_status: int | None = None
    content_type: str | None = None
    fetch_method: str = "playwright"
    retrieved_at: str | None = None
    error_type: str | None = None
    error: str | None = None
    limitations: list[str] | None = None

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)

        if result["limitations"] is None:
            result["limitations"] = []

        return result


def validate_url(url: str) -> None:
    parsed = urlparse(url)

    if parsed.scheme not in {"http", "https"}:
        raise ValueError("Only http:// and https:// URLs are supported")

    if not parsed.hostname:
        raise ValueError("URL hostname is missing")


def normalize_wait_until(value: str) -> str:
    normalized = (value or "domcontentloaded").strip().lower()

    if normalized not in ALLOWED_WAIT_UNTIL:
        raise ValueError(
            f"Unsupported wait_until={value!r}; "
            f"allowed values: {sorted(ALLOWED_WAIT_UNTIL)}"
        )

    return normalized


def clean_page_text(text: str) -> str:
    text = text.replace("\u00a0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n[ \t]+", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)

    return text.strip()


async def dismiss_common_overlays(page: Page) -> None:
    selectors = [
        'button:has-text("Accept")',
        'button:has-text("Accept all")',
        'button:has-text("同意")',
        'button:has-text("接受全部")',
        'button:has-text("關閉")',
        '[aria-label="Close"]',
        '[aria-label="關閉"]',
    ]

    for selector in selectors:
        try:
            locator = page.locator(selector).first

            if await locator.is_visible(timeout=500):
                await locator.click(timeout=1000)
                await asyncio.sleep(0.2)
        except Exception:
            continue


async def extract_readable_text(page: Page) -> str:
    body_text = await page.locator("body").inner_text(timeout=10000)
    return clean_page_text(body_text)


async def browser_fetch(
    url: str,
    *,
    wait_until: str = "domcontentloaded",
    timeout_seconds: int = 30,
    extract_mode: str = "text",
    include_html: bool = False,
    post_load_wait_ms: int = 1500,
) -> dict[str, Any]:
    validate_url(url)

    wait_until = normalize_wait_until(wait_until)

    if timeout_seconds < 5 or timeout_seconds > 120:
        raise ValueError("timeout_seconds must be between 5 and 120")

    if extract_mode not in {"text", "html", "both"}:
        raise ValueError(
            "extract_mode must be one of: text, html, both"
        )

    timeout_ms = timeout_seconds * 1000

    retrieved_at = datetime.now(
        ZoneInfo("Asia/Taipei")
    ).isoformat()

    try:
        async with async_playwright() as playwright:
            browser: Browser = await playwright.chromium.launch(
                headless=True,
                args=[
                    "--disable-dev-shm-usage",
                    "--no-sandbox",
                    "--disable-setuid-sandbox",
                ],
            )

            context: BrowserContext = await browser.new_context(
                user_agent=DEFAULT_USER_AGENT,
                locale="zh-TW",
                timezone_id="Asia/Taipei",
                viewport={
                    "width": 1440,
                    "height": 1000,
                },
                ignore_https_errors=False,
            )

            page = await context.new_page()

            response = await page.goto(
                url,
                wait_until=wait_until,
                timeout=timeout_ms,
            )

            if post_load_wait_ms > 0:
                await page.wait_for_timeout(
                    min(post_load_wait_ms, 10000)
                )

            await dismiss_common_overlays(page)

            title = await page.title()
            final_url = page.url

            http_status = (
                response.status if response is not None else None
            )

            content_type = None

            if response is not None:
                content_type = response.headers.get("content-type")

            text = None
            html = None

            if extract_mode in {"text", "both"}:
                text = await extract_readable_text(page)

            if include_html or extract_mode in {"html", "both"}:
                html = await page.content()

            limitations: list[str] = []

            if http_status is not None and http_status >= 400:
                limitations.append(
                    f"Browser navigation returned HTTP {http_status}"
                )

            if text is not None and len(text) < 100:
                limitations.append(
                    "Extracted page text is very short"
                )

            status = "ok"

            if http_status in {401, 403, 429}:
                status = "access_restricted"
            elif http_status is not None and http_status >= 400:
                status = "http_error"
            elif not text and not html:
                status = "empty_content"

            result = BrowserFetchResult(
                status=status,
                url=url,
                final_url=final_url,
                title=title,
                text=text,
                html=html,
                http_status=http_status,
                content_type=content_type,
                retrieved_at=retrieved_at,
                limitations=limitations,
            )

            await context.close()
            await browser.close()

            return result.to_dict()

    except PlaywrightTimeoutError as exc:
        return BrowserFetchResult(
            status="timeout",
            url=url,
            retrieved_at=retrieved_at,
            error_type="playwright_timeout",
            error=str(exc),
            limitations=[
                f"Navigation exceeded {timeout_seconds} seconds"
            ],
        ).to_dict()

    except ValueError:
        raise

    except Exception as exc:
        logger.exception(
            "browser_fetch failed for url=%s",
            url,
        )

        return BrowserFetchResult(
            status="error",
            url=url,
            retrieved_at=retrieved_at,
            error_type=type(exc).__name__,
            error=str(exc),
            limitations=[
                "Browser rendering failed before content extraction"
            ],
        ).to_dict()
