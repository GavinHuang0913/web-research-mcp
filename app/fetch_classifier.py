from __future__ import annotations

import re
from typing import Any


# ---
ACCESS_RESTRICTED_STATUS_CODES = {
    401,
    403,
    407,
    429,
}

# ---
BROWSER_RETRY_STATUS_CODES = {
    401,
    403,
    407,
    408,
    409,
    423,
    425,
    429,
    503,
}

# ---
JS_INDICATORS = (
    "enable javascript",
    "javascript is required",
    "javascript required",
    "please turn javascript on",
    "please enable javascript",
    "requires javascript",
    "you need to enable javascript",
    "this site requires javascript",
    "請啟用 javascript",
    "請開啟 javascript",
    "需要啟用 javascript",
    "__next_data__",
    "__nuxt__",
    "webpack",
)

# ---
BLOCK_INDICATORS = (
    "access denied",
    "forbidden",
    "request blocked",
    "temporarily blocked",
    "unusual traffic",
    "verify you are human",
    "checking your browser",
    "just a moment",
    "attention required",
    "cloudflare",
    "captcha",
    "robot check",
    "bot detection",
    "拒絕存取",
    "存取遭拒",
    "請驗證您是真人",
)

# ---
EMPTY_PAGE_INDICATORS = (
    "<div id=\"root\"></div>",
    "<div id=\"app\"></div>",
    "<div id=\"__next\"></div>",
)

# ---
def normalize_text(value: str | None) -> str:
    if not value:
        return ""

    value = value.replace("\u00a0", " ")
    value = re.sub(r"\s+", " ", value)

    return value.strip()

# ---
def visible_text_length(text: str | None) -> int:
    normalized = normalize_text(text)
    return len(normalized)


def contains_any(
    value: str | None,
    indicators: tuple[str, ...],
) -> bool:
    lower = (value or "").lower()
    return any(indicator in lower for indicator in indicators)


def detect_js_required(
    *,
    html: str | None,
    text: str | None,
    content_type: str | None,
) -> bool:
    combined = f"{html or ''}\n{text or ''}".lower()

    if contains_any(combined, JS_INDICATORS):
        return True

    if any(
        indicator.lower() in combined
        for indicator in EMPTY_PAGE_INDICATORS
    ):
        if visible_text_length(text) < 300:
            return True

    content_type_lower = (content_type or "").lower()

    if "text/html" in content_type_lower:
        html_length = len(html or "")
        text_length = visible_text_length(text)

        # HTML 有大量框架程式碼，但幾乎沒有可讀內容。
        if html_length > 3000 and text_length < 100:
            return True

        # 正常 HTML 太短，也可能是只有 shell 的 SPA。
        if 0 < html_length < 1500 and text_length < 80:
            return True

    return False


def detect_access_block(
    *,
    status_code: int | None,
    html: str | None,
    text: str | None,
) -> bool:
    if status_code in ACCESS_RESTRICTED_STATUS_CODES:
        return True

    combined = f"{html or ''}\n{text or ''}"

    return contains_any(combined, BLOCK_INDICATORS)


def classify_fetch_result(
    *,
    status_code: int | None,
    content_type: str | None,
    html: str | None = None,
    text: str | None = None,
    error_type: str | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    """
    將一般 HTTP fetch 結果分類，告訴呼叫端是否應改用 browser_fetch。

    這個函式不啟動 Playwright，只回傳下一步建議。
    """

    limitations: list[str] = []

    if error_type:
        retryable_errors = {
            "ReadTimeout",
            "ConnectTimeout",
            "TimeoutException",
        }

        retryable_with_browser = error_type in retryable_errors

        if error:
            limitations.append(error)

        return {
            "status": "fetch_error",
            "retryable_with_browser": retryable_with_browser,
            "recommended_tool": (
                "browser_fetch"
                if retryable_with_browser
                else None
            ),
            "reason": error_type,
            "limitations": limitations,
        }

    if detect_access_block(
        status_code=status_code,
        html=html,
        text=text,
    ):
        limitations.append(
            "Direct HTTP access was restricted or blocked"
        )

        if status_code is not None:
            limitations.append(
                f"Direct HTTP returned status {status_code}"
            )

        return {
            "status": "access_restricted",
            #"retryable_with_browser": (
            #    status_code in BROWSER_RETRY_STATUS_CODES
            #    or status_code is None
            #),
            "retryable_with_browser": True,
            "recommended_tool": "browser_fetch",
            "reason": "http_access_restricted",
            "limitations": limitations,
        }

    if status_code is not None and status_code >= 400:
        limitations.append(
            f"Direct HTTP returned status {status_code}"
        )

        return {
            "status": "http_error",
            "retryable_with_browser": (
                status_code in BROWSER_RETRY_STATUS_CODES
            ),
            "recommended_tool": (
                "browser_fetch"
                if status_code in BROWSER_RETRY_STATUS_CODES
                else None
            ),
            "reason": f"http_{status_code}",
            "limitations": limitations,
        }

    if detect_js_required(
        html=html,
        text=text,
        content_type=content_type,
    ):
        limitations.append(
            "The page appears to require JavaScript rendering"
        )

        return {
            "status": "js_render_required",
            "retryable_with_browser": True,
            "recommended_tool": "browser_fetch",
            "reason": "insufficient_rendered_content",
            "limitations": limitations,
        }

    if visible_text_length(text) < 50:
        limitations.append(
            "Direct HTTP fetch returned little or no readable text"
        )

        return {
            "status": "empty_content",
            "retryable_with_browser": True,
            "recommended_tool": "browser_fetch",
            "reason": "readable_text_too_short",
            "limitations": limitations,
        }

    return {
        "status": "ok",
        "retryable_with_browser": False,
        "recommended_tool": None,
        "reason": None,
        "limitations": [],
    }
