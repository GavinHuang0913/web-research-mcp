from __future__ import annotations

import csv
import io
import logging
from datetime import date, datetime, timedelta
from typing import  Any, Literal, Optional

import httpx

import asyncio
from bs4 import BeautifulSoup
from app.browser_fetcher import browser_fetch

from playwright.async_api import (
    async_playwright,
)

logger = logging.getLogger(__name__)


# --
QuoteSession = Literal[
    "business",
    "opening",
    "closing",
    "latest",
]

# --
BOT_BASE_URL = "https://rate.bot.com.tw"

# --
SUPPORTED_CURRENCIES = {
    "USD",
    "CNY",
    "HKD",
    "GBP",
    "AUD",
    "CAD",
    "SGD",
    "CHF",
    "JPY",
    "ZAR",
    "SEK",
    "NZD",
    "THB",
    "PHP",
    "IDR",
    "EUR",
    "KRW",
    "VND",
    "MYR",
}

# --
BOT_CHALLENGE_MARKERS = (
    "challenge validation",
    "cp_clge_done",
    "sec-cpt-if",
    "verify-url",
    "challenge content",
)


# --
class BotExchangeRateError(RuntimeError):
    pass


# --
def parse_bot_datetime(
    value: str,
) -> datetime | None:
    normalized = str(value).strip()

    formats = (
        "%Y/%m/%d %H:%M:%S",
        "%Y-%m-%d %H:%M:%S",
        "%Y/%m/%d %H:%M",
        "%Y-%m-%d %H:%M",
    )

    for fmt in formats:
        try:
            return datetime.strptime(
                normalized,
                fmt,
            )
        except ValueError:
            continue

    return None

# --
def is_bot_challenge_html(
    html: str,
) -> bool:
    value = (html or "").lower()

    return any(
        marker in value
        for marker in BOT_CHALLENGE_MARKERS
    )

# --
async def wait_for_bot_challenge_completion(
    page,
    *,
    timeout_seconds: int = 60,
    polling_interval_seconds: float = 2.0,
) -> dict[str, Any]:
    loop = asyncio.get_running_loop()
    started_at = loop.time()
    deadline = started_at + timeout_seconds

    last_title = ""
    last_html = ""
    last_url = page.url

    while loop.time() < deadline:
        try:
            last_title = await page.title()
        except Exception:
            last_title = ""

        try:
            last_html = await page.content()
        except Exception:
            last_html = ""

        last_url = page.url

        challenge_active = (
            is_bot_challenge_html(last_html)
            or last_title.strip().lower()
            == "challenge validation"
        )

        if not challenge_active:
            elapsed_seconds = round(
                loop.time() - started_at,
                2,
            )

            #
            # Challenge 結束後可能正在重新載入，
            # 再等待正式頁面的 DOM 穩定。
            #
            try:
                await page.wait_for_load_state(
                    "domcontentloaded",
                    timeout=15000,
                )
            except Exception:
                pass

            try:
                await page.wait_for_selector(
                    "table tbody tr",
                    timeout=15000,
                )
            except Exception:
                #
                # selector 不存在時交給 parser
                # 做更精確的錯誤判斷。
                #
                pass

            try:
                last_html = await page.content()
            except Exception:
                pass

            return {
                "status": "completed",
                "elapsed_seconds": (
                    elapsed_seconds
                ),
                "title": last_title,
                "final_url": page.url,
                "html": last_html,
            }

        await page.wait_for_timeout(
            int(
                polling_interval_seconds
                * 1000
            )
        )

    return {
        "status": "timeout",
        "elapsed_seconds": round(
            loop.time() - started_at,
            2,
        ),
        "title": last_title,
        "final_url": last_url,
        "html": last_html,
    }

# --
async def fetch_bot_rate_with_browser(
    *,
    quote_date: date,
    currency: str,
    timeout_seconds: int = 75,
    quote_session: str = "business",
) -> dict[str, Any]:
    currency = normalize_currency(
        currency
    )

    url = build_quote_page_url(
        quote_date=quote_date,
        currency=currency,
        quote_session=quote_session,
    )

    browser = None
    context = None

    try:
        async with async_playwright() as playwright:
            browser = (
                await playwright.chromium.launch(
                    headless=True,
                    args=[
                        "--no-sandbox",
                        "--disable-setuid-sandbox",
                        "--disable-dev-shm-usage",
                        (
                            "--disable-blink-features="
                            "AutomationControlled"
                        ),
                    ],
                )
            )

            context = await browser.new_context(
                user_agent=(
                    "Mozilla/5.0 "
                    "(Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 "
                    "(KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36"
                ),
                locale="zh-TW",
                timezone_id="Asia/Taipei",
                viewport={
                    "width": 1440,
                    "height": 1000,
                },
                java_script_enabled=True,
                ignore_https_errors=True,
            )

            page = await context.new_page()

            response = await page.goto(
                url,
                wait_until="commit",
                timeout=min(
                    timeout_seconds * 1000,
                    30000,
                ),
            )

            wait_result = (
                await wait_for_bot_challenge_completion(
                    page,
                    timeout_seconds=max(
                        timeout_seconds - 10,
                        45,
                    ),
                    polling_interval_seconds=2,
                )
            )

            html = (
                wait_result.get("html")
                or ""
            )

            if (
                wait_result.get("status")
                != "completed"
            ):
                return {
                    "status": "challenge_timeout",
                    "requested_date": (
                        quote_date.isoformat()
                    ),
                    "currency": currency,
                    "quote_session": (
                        quote_session
                    ),
                    "source": "Bank of Taiwan",
                    "source_url": url,
                    "http_status": (
                        response.status
                        if response
                        else None
                    ),
                    "challenge_elapsed_seconds": (
                        wait_result.get(
                            "elapsed_seconds"
                        )
                    ),
                    "title": wait_result.get(
                        "title"
                    ),
                    "html_length": len(html),
                    "error": (
                        "Bank of Taiwan browser "
                        "validation did not finish "
                        "within the timeout."
                    ),
                    "limitations": [
                        "Official website browser "
                        "validation timed out."
                    ],
                }

            #
            # 防止頁面剛好離開 Challenge，
            # 但正式內容還沒完整寫入 DOM。
            #
            if is_bot_challenge_html(html):
                return {
                    "status": (
                        "challenge_not_completed"
                    ),
                    "requested_date": (
                        quote_date.isoformat()
                    ),
                    "currency": currency,
                    "quote_session": (
                        quote_session
                    ),
                    "source_url": url,
                    "html_length": len(html),
                    "error": (
                        "Challenge markers remained "
                        "after browser validation."
                    ),
                }

            try:
                rates = parse_bot_quote_html(
                    html=html,
                    currency=currency,
                )
            except Exception as exc:
                logger.exception(
                    "Failed to parse BOT browser "
                    "page: date=%s currency=%s",
                    quote_date,
                    currency,
                )

                try:
                    text = await page.locator(
                        "body"
                    ).inner_text(
                        timeout=5000
                    )
                except Exception:
                    text = ""

                return {
                    "status": "parse_error",
                    "requested_date": (
                        quote_date.isoformat()
                    ),
                    "currency": currency,
                    "quote_session": (
                        quote_session
                    ),
                    "source_url": page.url,
                    "error_type": (
                        type(exc).__name__
                    ),
                    "error": str(exc),
                    "title": (
                        wait_result.get("title")
                    ),
                    "html_length": len(html),
                    "text_length": len(text),
                    "text_preview": text[:1000],
                    "challenge_elapsed_seconds": (
                        wait_result.get(
                            "elapsed_seconds"
                        )
                    ),
                }

            selection_method = (
                "last_posted_quote_"
                "of_business_session"
                if quote_session == "business"
                else
                "last_posted_quote_"
                "of_after_hours_session"
            )

            return {
                "status": "ok",
                "requested_date": (
                    quote_date.isoformat()
                ),
                "effective_date": (
                    quote_date.isoformat()
                ),
                "currency": currency,
                "quote_session": quote_session,
                "http_status": (
                    response.status
                    if response
                    else None
                ),
                "source": "Bank of Taiwan",
                "source_url": page.url,
                "fetch_method": (
                    "playwright_challenge_fallback"
                ),
                "challenge_elapsed_seconds": (
                    wait_result.get(
                        "elapsed_seconds"
                    )
                ),
                "selection_method": (
                    selection_method
                ),
                "quoted_at": rates.get(
                    "quoted_at"
                ),
                "quote_count": rates.get(
                    "quote_count"
                ),
                "rates": {
                    "cash_buying": rates.get(
                        "cash_buying"
                    ),
                    "cash_selling": rates.get(
                        "cash_selling"
                    ),
                    "spot_buying": rates.get(
                        "spot_buying"
                    ),
                    "spot_selling": rates.get(
                        "spot_selling"
                    ),
                },
                "limitations": [
                    "Direct HTTP access required "
                    "browser validation. Rates "
                    "were parsed from the official "
                    "Bank of Taiwan page."
                ],
            }

    except Exception as exc:
        logger.exception(
            "BOT browser fetch failed: "
            "date=%s currency=%s",
            quote_date,
            currency,
        )

        return {
            "status": "browser_error",
            "requested_date": (
                quote_date.isoformat()
            ),
            "currency": currency,
            "quote_session": quote_session,
            "source_url": url,
            "error_type": (
                type(exc).__name__
            ),
            "error": str(exc),
        }

    finally:
        if context is not None:
            try:
                await context.close()
            except Exception:
                pass

        if browser is not None:
            try:
                await browser.close()
            except Exception:
                pass
# --
def parse_bot_quote_html(
    *,
    html: str,
    currency: str,
) -> dict[str, Any]:
    soup = BeautifulSoup(
        html,
        "html.parser",
    )

    quotes: list[dict[str, Any]] = []

    for row in soup.select("table tbody tr"):
        cells = [
            cell.get_text(
                " ",
                strip=True,
            )
            for cell in row.select("td")
        ]

        if len(cells) < 6:
            continue

        quoted_at = parse_bot_datetime(
            cells[0]
        )

        if quoted_at is None:
            continue

        currency_text = cells[1].upper()

        if currency.upper() not in currency_text:
            continue

        rates = [
            parse_rate(value)
            for value in cells[2:6]
        ]

        if not any(
            value is not None
            for value in rates
        ):
            continue

        quotes.append({
            "quoted_at": (
                quoted_at.isoformat()
            ),
            "cash_buying": rates[0],
            "cash_selling": rates[1],
            "spot_buying": rates[2],
            "spot_selling": rates[3],
        })

    if not quotes:
        page_text = soup.get_text(
            " ",
            strip=True,
        ).lower()

        if (
            "challenge validation"
            in page_text
            or "challenge content"
            in page_text
        ):
            raise BotExchangeRateError(
                "Bank of Taiwan challenge "
                "was not completed"
            )

        raise BotExchangeRateError(
            f"No valid {currency} quote rows "
            "found in Bank of Taiwan HTML"
        )

    quotes.sort(
        key=lambda item: item["quoted_at"]
    )

    closing_quote = quotes[-1]

    return {
        "cash_buying": (
            closing_quote["cash_buying"]
        ),
        "cash_selling": (
            closing_quote["cash_selling"]
        ),
        "spot_buying": (
            closing_quote["spot_buying"]
        ),
        "spot_selling": (
            closing_quote["spot_selling"]
        ),
        "quoted_at": (
            closing_quote["quoted_at"]
        ),
        "quote_count": len(quotes),
        "selection_method": (
            "last_posted_quote_of_day"
        ),
    }

# --
def normalize_date(
    value: str | date | datetime,
) -> date:
    if isinstance(value, datetime):
        return value.date()

    if isinstance(value, date):
        return value

    normalized = str(value).strip()

    formats = (
        "%Y-%m-%d",
        "%Y/%m/%d",
        "%Y%m%d",
    )

    for fmt in formats:
        try:
            return datetime.strptime(
                normalized,
                fmt,
            ).date()
        except ValueError:
            continue

    raise ValueError(
        "date must use YYYY-MM-DD, "
        "YYYY/MM/DD or YYYYMMDD"
    )


def build_quote_page_url(
    *,
    quote_date: date,
    currency: str,
    quote_session: str = "business",
) -> str:
    
    # --
    currency = normalize_currency( currency )
    
    if quote_session not in {
        "business",
        "after_hours",
    }:
        raise ValueError(
            "quote_session must be "
            "'business' or 'after_hours'"
        )

    url = (
        f"{BOT_BASE_URL}/xrt/quote/"
        f"{quote_date.isoformat()}/"
        f"{currency}/cash"
    )

    if quote_session == "after_hours":
        return url + "/1"

    return url

def is_bot_challenge_page(
    *,
    content: bytes,
    content_type: str = "",
) -> bool:
    preview = content[:10000].lower()

    markers = (
        b"challenge validation",
        b"challenge message",
        b"challenge content",
        b"cp_clge_done",
        b"verify-url",
        b"sec-cpt-if",
    )

    return (
        "text/html" in content_type.lower()
        and any(
            marker in preview
            for marker in markers
        )
    )

def normalize_currency(
    currency: str,
) -> str:
    value = str(currency).strip().upper()

    if value not in SUPPORTED_CURRENCIES:
        raise ValueError(
            f"Unsupported currency: {value}"
        )

    return value


def parse_rate(
    value: Any,
) -> float | None:
    if value is None:
        return None

    normalized = (
        str(value)
        .strip()
        .replace(",", "")
        .replace('"', "")
    )

    if normalized in {
        "",
        "-",
        "--",
        "N/A",
        "None",
    }:
        return None

    try:
        return float(normalized)
    except ValueError:
        return None


def decode_bot_csv(
    content: bytes,
) -> str:
    encodings = (
        "utf-8-sig",
        "big5",
        "cp950",
        "utf-8",
    )

    for encoding in encodings:
        try:
            text = content.decode(encoding)

            if (
                "幣別" in text
                or "USD" in text
            ):
                return text

        except UnicodeDecodeError:
            continue

    raise BotExchangeRateError(
        "Unable to decode Bank of Taiwan CSV"
    )


def build_csv_url(
    *,
    quote_date: date,
    currency: str,
    # rate_session: int = 1,
) -> str:
    """
    rate_session:
      0/1 的實際意義由臺銀端點定義。
      此工具使用 1 作為歷史牌告查詢預設。
    """
    currency = (
        normalize_currency(currency)
        .strip("/")
    )

    return (
        f"{BOT_BASE_URL}/xrt/flcsv/0/"
        f"{quote_date.isoformat()}/"
        f"{currency}"
    )




def _find_currency_row(
    rows: list[list[str]],
    currency: str,
) -> list[str] | None:
    target = currency.upper()

    for row in rows:
        normalized = [
            str(item).strip()
            for item in row
        ]

        if target in normalized:
            return normalized

        joined = ",".join(
            normalized
        ).upper()

        if (
            f"({target})" in joined
            or joined.startswith(target + ",")
        ):
            return normalized

    return None


def parse_bot_csv(
    *,
    content: bytes,
    currency: str,
) -> dict[str, float | None]:
    text = decode_bot_csv(content)

    reader = csv.reader(
        io.StringIO(text)
    )

    rows = [
        [
            str(cell).strip()
            for cell in row
        ]
        for row in reader
        if row
    ]

    if not rows:
        raise BotExchangeRateError(
            "Bank of Taiwan CSV is empty"
        )

    currency_row = _find_currency_row(
        rows,
        currency,
    )

    if not currency_row:
        raise BotExchangeRateError(
            f"Currency {currency} "
            "not found in Bank of Taiwan CSV"
        )

    #
    # 臺銀 CSV 常見的單一幣別欄位排列：
    #
    # 幣別,
    # 本行買入,現金,即期,
    # 本行賣出,現金,即期
    #
    # 實際下載內容有時會攤平成：
    #
    # USD,本行買入,30.1,30.5,
    # 本行賣出,30.9,30.7
    #
    row = currency_row

    upper_row = [
        item.upper()
        for item in row
    ]

    try:
        buy_index = next(
            index
            for index, item in enumerate(row)
            if "本行買入" in item
        )

        sell_index = next(
            index
            for index, item in enumerate(row)
            if "本行賣出" in item
        )

    except StopIteration as exc:
        raise BotExchangeRateError(
            "Unexpected Bank of Taiwan "
            "CSV column layout"
        ) from exc

    cash_buying = (
        parse_rate(row[buy_index + 1])
        if len(row) > buy_index + 1
        else None
    )

    spot_buying = (
        parse_rate(row[buy_index + 2])
        if len(row) > buy_index + 2
        else None
    )

    cash_selling = (
        parse_rate(row[sell_index + 1])
        if len(row) > sell_index + 1
        else None
    )

    spot_selling = (
        parse_rate(row[sell_index + 2])
        if len(row) > sell_index + 2
        else None
    )

    if not any(
        value is not None
        for value in (
            cash_buying,
            cash_selling,
            spot_buying,
            spot_selling,
        )
    ):
        raise BotExchangeRateError(
            "No numeric exchange rate "
            "found in Bank of Taiwan CSV"
        )

    return {
        "cash_buying": cash_buying,
        "cash_selling": cash_selling,
        "spot_buying": spot_buying,
        "spot_selling": spot_selling,
    }


async def fetch_bot_rate_for_date(
    *,
    quote_date: date,
    currency: str,
    timeout_seconds: int = 30,
) -> dict[str, Any]:
    currency = normalize_currency(currency)

    url = build_csv_url(
        quote_date=quote_date,
        currency=currency,
    )

    headers = {
        "User-Agent": (
            "Mozilla/5.0 "
            "(Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 "
            "Chrome/131 Safari/537.36"
        ),
        "Accept": (
            "text/csv,text/plain,"
            "application/octet-stream,"
            "*/*"
        ),
        "Accept-Language": (
            "zh-TW,zh;q=0.9,en;q=0.8"
        ),
    }

    timeout = httpx.Timeout(
        connect=min(timeout_seconds, 15),
        read=timeout_seconds,
        write=timeout_seconds,
        pool=timeout_seconds,
    )

    async with httpx.AsyncClient(
        timeout=timeout,
        headers=headers,
        follow_redirects=True,
    ) as client:
        response = await client.get(url)

    content_type = (
        response.headers.get(
            "content-type",
            "",
        )
        .lower()
    )

    final_url = str(response.url)

    if response.status_code != 200:
        return {
            "status": "http_error",
            "requested_date": (
                quote_date.isoformat()
            ),
            "currency": currency,
            "http_status": (
                response.status_code
            ),
            "source_url": final_url,
            "error": (
                "Bank of Taiwan returned "
                f"HTTP {response.status_code}"
            ),
        }

    #
    # 臺銀維護時可能將 CSV URL
    # 轉向 HTML 維護頁。
    #
#    if (
#        "text/html" in content_type
#        and b"<html" in response.content[:500].lower()
#    ):
#        return {
#            "status": "service_unavailable",
#            "requested_date": (
#                quote_date.isoformat()
#            ),
#            "currency": currency,
#            "http_status": (
#                response.status_code
#            ),
#            "source_url": final_url,
#            "error": (
#                "Bank of Taiwan returned "
#                "an HTML page instead of CSV"
#            ),
#        }

    if is_bot_challenge_page(
        content=response.content,
        content_type=content_type,
    ):
        logger.warning(
            "BOT direct request returned "
            "challenge: date=%s currency=%s",
            quote_date,
            currency,
        )
        browser_result = (
            await fetch_bot_rate_with_browser(
                quote_date=quote_date,
                currency=currency,
                timeout_seconds=max(
                    timeout_seconds,
                    60,
                ),
            )
        )

        browser_result[
            "direct_http_status"
        ] = response.status_code

        browser_result[
            "direct_http_result"
        ] = "challenge_required"

        return browser_result

        #return {
        #    "status": "challenge_required",
        #    "requested_date": (
        #        quote_date.isoformat()
        #    ),
        #    "currency": currency,
        #    "http_status": response.status_code,
        #    "source_url": final_url,
        #    "error": (
        #        "Bank of Taiwan returned "
        #        "a browser validation challenge"
        #    ),
        #    "limitations": [
        #        "Direct HTTP access was blocked "
        #        "by browser validation."
        #    ],
        #}

    if "text/html" in content_type:
        return {
            "status": "unexpected_html",
            "requested_date": (
                quote_date.isoformat()
            ),
            "currency": currency,
            "http_status": response.status_code,
            "source_url": final_url,
            "error": (
                "Bank of Taiwan returned HTML "
                "instead of the expected CSV"
             ),
        }
    
    try:
        rates = parse_bot_csv(
            content=response.content,
            currency=currency,
        )

    except Exception as exc:
        logger.exception(
            "Failed to parse BOT rate: "
            "date=%s currency=%s",
            quote_date,
            currency,
        )

        return {
            "status": "parse_error",
            "requested_date": (
                quote_date.isoformat()
            ),
            "currency": currency,
            "http_status": (
                response.status_code
            ),
            "source_url": final_url,
            "error_type": (
                type(exc).__name__
            ),
            "error": str(exc),
            "content_type": content_type,
            "content_preview": (
                response.text[:500]
                if "text" in content_type
                else None
            ),
        }

    return {
        "status": "ok",
        "requested_date": (
            quote_date.isoformat()
        ),
        "effective_date": (
            quote_date.isoformat()
        ),
        "currency": currency,
        "http_status": (
            response.status_code
        ),
        "source": "Bank of Taiwan",
        "source_url": final_url,
        "rate_type": "official_posted_rate",
        "rates": rates,
        "limitations": [
            "Bank of Taiwan states that "
            "posted rates are for reference "
            "and may differ from actual "
            "transaction rates."
        ],
    }

#
async def get_bot_exchange_rate(
    *,
    requested_date: str | date | datetime,
    currencies: list[str],
    quote_session: QuoteSession = "business",
    fallback_to_previous_business_day: bool = True,
    max_fallback_days: int = 7,
    timeout_seconds: int = 30,
) -> dict[str, Any]:
    '''
    get exchange rate. 
    '''
    target_date = normalize_date(requested_date)

    normalized_quote_session = (
        str(quote_session or "business")
        .strip()
        .lower()
    )

    allowed_quote_sessions = {
        "business",
        "opening",
        "closing",
        "latest",
    }

    if normalized_quote_session not in allowed_quote_sessions:
        return {
            "status": "invalid_request",
            "requested_date": target_date.isoformat(),
            "effective_date": None,
            "fallback_used": False,
            "source": "Bank of Taiwan",
            "currencies": {},
            "error": "invalid_quote_session",
            "message": (
                "quote_session must be one of: "
                "business, opening, closing, latest"
            ),
        }

    normalized_currencies = list(
        dict.fromkeys(
            normalize_currency(item)
            for item in currencies
        )
    )

    attempts: list[dict[str, Any]] = []

    for offset in range(0,max_fallback_days + 1,):
        candidate_date = (target_date - timedelta(days=offset))

        if (offset > 0 and not fallback_to_previous_business_day):
            break

        daily_results: dict[
            str,
            dict[str, Any],
        ] = {}

        all_ok = True

        for currency in normalized_currencies:
            result = (
                await fetch_bot_rate_for_date(
                    quote_date=candidate_date,
                    currency=currency,
                    timeout_seconds=(
                        timeout_seconds
                    ),
                )
            )

            daily_results[currency] = result

            if result.get("status") != "ok":
                all_ok = False

        attempts.append({
            "date": (
                candidate_date.isoformat()
            ),
            "results": {
                currency: {
                    "status": result.get(
                        "status"
                    ),
                    "http_status": result.get(
                        "http_status"
                    ),
                    "error": result.get(
                        "error"
                    ),
                }
                for currency, result
                in daily_results.items()
            },
        })

        if all_ok:
            return {
                "status": "ok",
                "requested_date": (
                    target_date.isoformat()
                ),
                "effective_date": (
                    candidate_date.isoformat()
                ),
                "fallback_used": (
                    candidate_date
                    != target_date
                ),
                "fallback_days": offset,
                "source": "Bank of Taiwan",
                "currencies": {
                    currency: {
                        "currency": currency,
                        "rates": result[
                            "rates"
                        ],
                        "source_url": (
                            result[
                                "source_url"
                            ]
                        ),
                    }
                    for currency, result
                    in daily_results.items()
                },
                "attempts": attempts,
                "limitations": [
                    "Rates are official posted "
                    "Bank of Taiwan reference "
                    "rates, not guaranteed "
                    "transaction prices."
                ],
            }

        #
        # 如果是臺銀整站維護，不需要一直
        # 向前嘗試七天。
        #
        statuses = {
            result.get("status")
            for result
            in daily_results.values()
        }

        if "service_unavailable" in statuses:
            return {
                "status": "service_unavailable",
                "requested_date": (
                    target_date.isoformat()
                ),
                "effective_date": None,
                "fallback_used": False,
                "source": "Bank of Taiwan",
                "currencies": {},
                "attempts": attempts,
                "limitations": [
                    "Bank of Taiwan service "
                    "returned a maintenance or "
                    "non-CSV page."
                ],
            }

    return {
        "status": "no_rate_found",
        "requested_date": (
            target_date.isoformat()
        ),
        "effective_date": None,
        "fallback_used": False,
        "quote_session": normalized_quote_session,
        "source": "Bank of Taiwan",
        "currencies": {},
        "attempts": attempts,
        "limitations": [
            "No complete rate set was found "
            "within the permitted fallback "
            "window."
        ],
    }
