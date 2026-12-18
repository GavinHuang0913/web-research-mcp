from __future__ import annotations

# import io
from datetime import datetime
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import httpx

# from pypdf import PdfReader
from playwright.async_api import async_playwright

from app.document_classifier import classify_document
from app.pdf_parser import parse_pdf_bytes

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": (
        "application/pdf,text/html,application/xhtml+xml,"
        "application/xml;q=0.9,*/*;q=0.8"
    ),
    "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.7",
}

# ---
def validate_url(url: str) -> None:
    parsed = urlparse(url)

    if parsed.scheme not in {"http", "https"}:
        raise ValueError("Only http:// and https:// URLs are supported")

    if not parsed.hostname:
        raise ValueError("URL hostname is missing")

# ---
def is_pdf_response(
    *,
    content_type: str,
    content: bytes,
) -> bool:
    if "application/pdf" in (content_type or "").lower():
        return True

    return content.startswith(b"%PDF-")

# --- disable ---
def extract_pdf_text(
    content: bytes,
    *,
    max_pages: int = 100,
    max_chars_per_page: int = 20000,
) -> dict[str, Any]:
    reader = PdfReader(io.BytesIO(content))

    pages: list[dict[str, Any]] = []

    total_pages = len(reader.pages)
    processed_pages = min(total_pages, max_pages)

    for index in range(processed_pages):
        page = reader.pages[index]

        try:
            text = page.extract_text() or ""
        except Exception as exc:
            pages.append({
                "page": index + 1,
                "text": "",
                "status": "extract_error",
                "error": str(exc),
            })
            continue

        pages.append({
            "page": index + 1,
            "text": text[:max_chars_per_page],
            "text_length": len(text),
            "status": "ok",
        })

    full_text = "\n\n".join(
        item["text"]
        for item in pages
        if item.get("text")
    )

    return {
        "total_pages": total_pages,
        "processed_pages": processed_pages,
        "pages": pages,
        "text": full_text,
        "text_length": len(full_text),
        "truncated": total_pages > max_pages,
    }


# ---
async def direct_download(
    url: str,
    *,
    timeout_seconds: int,
    headers: dict[str, str] | None = None,
    cookies: dict[str, str] | None = None,
) -> dict[str, Any]:
    request_headers = dict(DEFAULT_HEADERS)

    if headers:
        request_headers.update(headers)

    timeout = httpx.Timeout(
        connect=min(timeout_seconds, 15),
        read=timeout_seconds,
        write=timeout_seconds,
        pool=timeout_seconds,
    )

    async with httpx.AsyncClient(
        headers=request_headers,
        cookies=cookies,
        timeout=timeout,
        follow_redirects=True,
        verify=True,
    ) as client:
        response = await client.get(url)

    return {
        "status_code": response.status_code,
        "final_url": str(response.url),
        "content_type": response.headers.get("content-type", ""),
        "headers": dict(response.headers),
        "content": response.content,
    }

# ----
async def browser_assisted_download(
    url: str,
    *,
    timeout_seconds: int,
) -> dict[str, Any]:
    timeout_ms = timeout_seconds * 1000

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(
            headless=True,
            args=[
                "--disable-dev-shm-usage",
                "--no-sandbox",
                "--disable-setuid-sandbox",
            ],
        )

        context = await browser.new_context(
            user_agent=DEFAULT_HEADERS["User-Agent"],
            locale="zh-TW",
            timezone_id="Asia/Taipei",
        )

        page = await context.new_page()

        response = await page.goto(
            url,
            wait_until="domcontentloaded",
            timeout=timeout_ms,
        )

        await page.wait_for_timeout(1500)

        cookies_list = await context.cookies()

        cookies = {
            item["name"]: item["value"]
            for item in cookies_list
        }

        final_url = page.url

        referer = ""

        try:
            referer = await page.evaluate("document.referrer")
        except Exception:
            referer = ""

        browser_status = (
            response.status if response is not None else None
        )

        await context.close()
        await browser.close()

    headers = {}

    if referer:
        headers["Referer"] = referer
    else:
        parsed = urlparse(final_url)
        headers["Referer"] = (
            f"{parsed.scheme}://{parsed.netloc}/"
        )

    result = await direct_download(
        final_url,
        timeout_seconds=timeout_seconds,
        headers=headers,
        cookies=cookies,
    )

    result["browser_status"] = browser_status
    result["cookies_count"] = len(cookies)
    result["referer"] = headers.get("Referer")
    result["browser_final_url"] = final_url

    return result

# ---
def classify_pdf_result(
    *,
    url: str,
    parsed: dict[str, Any],
    title: str | None = None,
    company_hint: str | None = None,
    period_hint: str | None = None,
) -> dict[str, Any] | None:
    if parsed.get("status") != "ok":
        return None

    quality_score = float(
        parsed.get("quality_score") or 0
    )

    if quality_score < 0.50:
        return None

    text = str(parsed.get("text") or "")

    if not text.strip():
        return None

    return classify_document(
        url=url,
        title=title,
        text=text[:100000],
        company_hint=company_hint,
        period_hint=period_hint,
    )

# ---
async def fetch_pdf(
    url: str,
    *,
    timeout_seconds: int = 45,
    max_pages: int = 100,
    max_chars_per_page: int = 20000,
    use_browser_fallback: bool = True,
    classify_document_result: bool = True,
    title_hint: str | None = None,
    company_hint: str | None = None,
    period_hint: str | None = None,
) -> dict[str, Any]:

    # ---
    validate_url(url)

    if timeout_seconds < 5 or timeout_seconds > 180:
        raise ValueError(
            "timeout_seconds must be between 5 and 180"
        )

    if max_pages < 1 or max_pages > 500:
        raise ValueError(
            "max_pages must be between 1 and 500"
        )

    retrieved_at = datetime.now(
        ZoneInfo("Asia/Taipei")
    ).isoformat()

    attempts: list[dict[str, Any]] = []

    try:
        direct = await direct_download(
            url,
            timeout_seconds=timeout_seconds,
        )

        attempts.append({
            "method": "direct_http",
            "http_status": direct["status_code"],
            "content_type": direct["content_type"],
            "final_url": direct["final_url"],
        })

    except httpx.TimeoutException as exc:
        direct = None

        attempts.append({
            "method": "direct_http",
            "status": "timeout",
            "error": str(exc),
        })

    except httpx.RequestError as exc:
        direct = None

        attempts.append({
            "method": "direct_http",
            "status": "request_error",
            "error": str(exc),
        })

    if direct is not None:
        if (
            direct["status_code"] == 200
            and is_pdf_response(
                content_type=direct["content_type"],
                content=direct["content"],
            )
        ):
            #parsed = extract_pdf_text(
            parsed = parse_pdf_bytes(
                direct["content"],
                max_pages=max_pages,
                max_chars_per_page=max_chars_per_page,
            )
            document = None

            if classify_document_result:
                document = classify_pdf_result(
                url=direct["final_url"],
                parsed=parsed,
                title=title_hint,
                company_hint=company_hint,
                period_hint=period_hint,
                )

            return {
                #"status": "ok",
                "status": parsed["status"],
                "url": url,
                "final_url": direct["final_url"],
                "http_status": direct["status_code"],
                "content_type": direct["content_type"],
                "fetch_method": "direct_http",
                "retrieved_at": retrieved_at,
                "attempts": attempts,
                **parsed,
                "document": document,
                # "limitations": [],
            }

        if direct["status_code"] == 200:
            return {
                "status": "not_pdf",
                "url": url,
                "final_url": direct["final_url"],
                "http_status": direct["status_code"],
                "content_type": direct["content_type"],
                "fetch_method": "direct_http",
                "retrieved_at": retrieved_at,
                "attempts": attempts,
                "retryable_with_browser": True,
                "recommended_tool": "browser_fetch",
                "limitations": [
                    "The URL returned HTTP 200 but the content was not a PDF"
                ],
            }

        if direct["status_code"] not in {
            401,
            403,
            408,
            423,
            429,
            503,
        }:
            return {
                "status": "http_error",
                "url": url,
                "final_url": direct["final_url"],
                "http_status": direct["status_code"],
                "content_type": direct["content_type"],
                "fetch_method": "direct_http",
                "retrieved_at": retrieved_at,
                "attempts": attempts,
                "retryable_with_browser": False,
                "limitations": [
                    f"Direct PDF download returned HTTP "
                    f"{direct['status_code']}"
                ],
            }

    if not use_browser_fallback:
        return {
            "status": "access_restricted",
            "url": url,
            "retrieved_at": retrieved_at,
            "attempts": attempts,
            "retryable_with_browser": True,
            "recommended_tool": "fetch_pdf",
            "limitations": [
                "Direct PDF download failed and browser fallback was disabled"
            ],
        }

    try:
        browser_result = await browser_assisted_download(
            url,
            timeout_seconds=timeout_seconds,
        )

        attempts.append({
            "method": "browser_cookie_retry",
            "browser_status": browser_result.get(
                "browser_status"
            ),
            "http_status": browser_result["status_code"],
            "content_type": browser_result["content_type"],
            "final_url": browser_result["final_url"],
            "cookies_count": browser_result.get(
                "cookies_count",
                0,
            ),
            "referer": browser_result.get("referer"),
        })

        if (
            browser_result["status_code"] == 200
            and is_pdf_response(
                content_type=browser_result[
                    "content_type"
                ],
                content=browser_result["content"],
            )
        ):
            # parsed = extract_pdf_text(
            parsed = parse_pdf_bytes(
                browser_result["content"],
                max_pages=max_pages,
                max_chars_per_page=max_chars_per_page,
            )

            document = None

            if classify_document_result:
                document = classify_pdf_result(
                    url=browser_result["final_url"],
                    parsed=parsed,
                    title=title_hint,
                    company_hint=company_hint,
                    period_hint=period_hint,
                )

            return {
                #"status": "ok",
                "status": parsed["status"],
                "url": url,
                "final_url": browser_result["final_url"],
                "http_status": browser_result[
                    "status_code"
                ],
                "content_type": browser_result[
                    "content_type"
                ],
                "fetch_method": "browser_cookie_retry",
                "retrieved_at": retrieved_at,
                "attempts": attempts,
                **parsed,
                "document": document,
                #"limitations": [],
            }

        return {
            "status": "access_restricted",
            "url": url,
            "final_url": browser_result["final_url"],
            "http_status": browser_result[
                "status_code"
            ],
            "content_type": browser_result[
                "content_type"
            ],
            "fetch_method": "browser_cookie_retry",
            "retrieved_at": retrieved_at,
            "attempts": attempts,
            "retryable_with_browser": False,
            "limitations": [
                "Direct HTTP and browser-assisted PDF download both failed"
            ],
        }

    except Exception as exc:
        attempts.append({
            "method": "browser_cookie_retry",
            "status": "error",
            "error_type": type(exc).__name__,
            "error": str(exc),
        })

        return {
            "status": "error",
            "url": url,
            "retrieved_at": retrieved_at,
            "attempts": attempts,
            "retryable_with_browser": False,
            "limitations": [
                "Browser-assisted PDF download failed"
            ],
            "error_type": type(exc).__name__,
            "error": str(exc),
        }
