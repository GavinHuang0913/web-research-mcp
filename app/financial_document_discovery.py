from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from app.search import search

# -- document labels
DOCUMENT_LABELS = {
    "quarterly results release": (
        "quarterly_results_release",
        100,
    ),
    "quarterly results": (
        "quarterly_results_release",
        95,
    ),
    "fact sheet": (
        "fact_sheet",
        80,
    ),
    "presentation": (
        "presentation",
        70,
    ),
    "financial supplement": (
        "financial_supplement",
        90,
    ),
    "consensus": (
        "consensus",
        40,
    ),
    "annual & half-year report": (
        "annual_half_year_report",
        85,
    ),
    "annual report": (
        "annual_report",
        85,
    ),
    "webcast": (
        "webcast",
        50,
    ),
    "alternative performance measures": (
        "alternative_performance_measures",
        45,
    ),
}

# -- profile alias
PERIOD_ALIASES = {
    "Q1": {
        "q1",
        "first quarter",
        "1st quarter",
    },
    "H1": {
        "h1",
        "first half",
        "1st half",
        "half year",
    },
    "9M": {
        "9m",
        "nine months",
        "first nine months",
    },
    "FY": {
        "fy",
        "full year",
        "annual",
    },
}


# -- financial search labels
FINANCIAL_SEARCH_LABELS = {
    "quarterly_results_release": [
        '"Quarterly Results Release"',
        '"quarterly results"',
        "results release",
    ],
    "financial_supplement": [
        '"Financial Supplement"',
        "financial supplement",
    ],
    "fact_sheet": [
        '"Fact Sheet"',
        "factsheet",
    ],
    "presentation": [
        "presentation",
        "investor presentation",
    ],
}

# -- financial document class
@dataclass
class FinancialDocument:
    title: str
    url: str
    document_type: str
    period: str
    year: int
    priority: int
    content_hint: str
    source_domain: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

# --
def infer_company_from_url(
    url: str,
) -> str | None:
    domain = (
        urlparse(url).hostname
        or ""
    ).lower()

    if "adidas-group.com" in domain:
        return "adidas"

    return None

# --
def choose_recommended_document(
    documents: list[dict[str, Any]],
    purpose: str = "summary",
) -> dict[str, Any] | None:
    priorities = {
        "summary": [
            "quarterly_results_release",
            "financial_supplement",
            "fact_sheet",
            "presentation",
        ],
        "financial_metrics": [
            "financial_supplement",
            "quarterly_results_release",
            "fact_sheet",
        ],
        "strategy": [
            "presentation",
            "quarterly_results_release",
        ],
    }

    preferred_types = priorities.get(
        purpose,
        priorities["summary"],
    )

    for preferred_type in preferred_types:
        for document in documents:
            if (
                document.get("document_type")
                == preferred_type
            ):
                return document

    return documents[0] if documents else None

# --
async def discover_financial_documents_via_search(
    *,
    company_name: str,
    year: int,
    period: str,
    purpose: str = "summary",
) -> dict[str, Any]:
    # 若檔案頂端沒有 import，可在這裡延遲 import。
    from app.search import search

    queries = build_financial_document_queries(
        company_name=company_name,
        year=year,
        period=period,
    )

    all_results: list[dict[str, Any]] = []
    attempts: list[dict[str, Any]] = []

    for query in queries:
        try:
            response = await search(
                query=query,
                max_results=20,
                language="en",
                category="general",
                time_range=None,
            )

            results = (
                response.get("results", [])
                if isinstance(response, dict)
                else []
            )

            attempts.append({
                "query": query,
                "status": "ok",
                "result_count": len(results),
                "provider": (
                    response.get("provider")
                    if isinstance(response, dict)
                    else None
                ),
                "cache_hit": (
                    response.get("cache_hit")
                    if isinstance(response, dict)
                    else None
                ),
            })

            for item in results:
                copied = dict(item)
                copied["query"] = query
                all_results.append(copied)

        except Exception as exc:
            attempts.append({
                "query": query,
                "status": "error",
                "error_type": (
                    type(exc).__name__
                ),
                "error": str(exc),
            })

    documents = (
        financial_documents_from_search_results(
            results=all_results,
            year=year,
            period=period,
        )
    )

    recommended = choose_recommended_document(
        documents,
        purpose=purpose,
    )

    return {
        "status": (
            "ok"
            if documents
            else "no_matching_documents"
        ),
        "year": year,
        "period": normalize_period(period),
        "purpose": purpose,
        "discovery_method": (
            "official_search_fallback"
        ),
        "attempts": attempts,
        "candidate_count": len(all_results),
        "document_count": len(documents),
        "documents": documents,
        "recommended_document": recommended,
        "limitations": (
            [
                "Investor landing page could not "
                "be accessed; official documents "
                "were discovered through SearXNG."
            ]
            if documents
            else [
                "Investor landing page could not "
                "be accessed and no matching "
                "official PDF was found."
            ]
        ),
    }

# --
def financial_documents_from_search_results(
    *,
    results: list[dict[str, Any]],
    year: int,
    period: str,
) -> list[dict[str, Any]]:
    target_period = normalize_period(period)

    documents: list[dict[str, Any]] = []
    seen_urls: set[str] = set()

    for result in results:
        url = str(
            result.get("url")
            or result.get("link")
            or ""
        ).strip()

        if not url or url in seen_urls:
            continue

        title = str(
            result.get("title")
            or ""
        ).strip()

        snippet = str(
            result.get("content")
            or result.get("snippet")
            or ""
        ).strip()

        combined = normalize_text(
            f"{title} {snippet} {url}"
        )

        if str(year) not in combined:
            continue

        aliases = period_tokens(
            target_period
        )

        if not any(
            alias.lower() in combined
            for alias in aliases
        ):
            continue

        if ".pdf" not in url.lower():
            continue

        official, source_type = (
            is_official_financial_asset(
                url
            )
        )

        if not official:
            continue

        document_type, priority = (
            classify_document_label(
                combined
            )
        )

        if document_type == "other":
            continue

        seen_urls.add(url)

        documents.append({
            "title": title or url.rsplit("/", 1)[-1],
            "url": url,
            "document_type": document_type,
            "period": target_period,
            "year": year,
            "priority": priority,
            "content_hint": infer_content_hint(
                document_type
            ),
            "source_domain": (
                urlparse(url).hostname
                or ""
            ),
            "source_type": source_type,
            "discovery_method": (
                "official_search"
            ),
        })

    documents.sort(
        key=lambda item: item["priority"],
        reverse=True,
    )

    return documents

# --
def build_financial_document_queries(
    *,
    company_name: str,
    year: int,
    period: str,
) -> list[str]:
    target_period = normalize_period(period)

    queries = [
        (
            f'site:adidas-group.com '
            f'"{company_name}" '
            f'"{target_period}" "{year}" '
            f'"Quarterly Results Release" filetype:pdf'
        ),
        (
            f'site:adidas-group.com '
            f'"{company_name}" '
            f'"{target_period}" "{year}" '
            f'"Financial Supplement" filetype:pdf'
        ),
        (
            f'site:res.cloudinary.com '
            f'"adidas-group" '
            f'"{target_period}" "{year}" '
            f'results filetype:pdf'
        ),
        (
            f'site:res.cloudinary.com '
            f'"adidas-group" '
            f'"{target_period}" "{year}" '
            f'supplement filetype:pdf'
        ),
    ]

    return queries

# --
def is_official_financial_asset(
    url: str,
) -> tuple[bool, str | None]:
    parsed = urlparse(url)
    domain = (
        parsed.hostname or ""
    ).lower()
    path = parsed.path.lower()

    if (
        domain == "adidas-group.com"
        or domain.endswith(
            ".adidas-group.com"
        )
    ):
        return True, "official_ir"

    if (
        domain == "res.cloudinary.com"
        and (
            "/adidas-group/" in path
            or "adidasag_" in path
            or "/financial-publications/" in path
        )
    ):
        return True, "official_cdn"

    return False, None
# --
def build_financial_document_queries(
    *,
    company_name: str,
    year: int,
    period: str,
) -> list[str]:
    target_period = normalize_period(period)

    return [
        (
            f'{company_name} {target_period} {year} '
            f'"Quarterly Results Release" PDF'
        ),
        (
            f'{company_name} {target_period} {year} '
            f'"Financial Supplement" PDF'
        ),
        (
            f'site:adidas-group.com '
            f'{company_name} {target_period} {year} '
            f'financial results PDF'
        ),
        (
            f'site:res.cloudinary.com '
            f'"adidas-group" '
            f'{target_period} {year} results PDF'
        ),
        (
            f'site:res.cloudinary.com '
            f'"adidas-group" '
            f'{target_period} {year} supplement PDF'
        ),
    ]

# --
def normalize_text(value: str | None) -> str:
    value = (value or "").lower()
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def normalize_period(period: str) -> str:
    value = normalize_text(period).upper()

    mapping = {
        "Q1": "Q1",
        "1Q": "Q1",
        "H1": "H1",
        "1H": "H1",
        "9M": "9M",
        "FY": "FY",
        "FULL YEAR": "FY",
    }

    if value not in mapping:
        raise ValueError(
            "period must be one of Q1, H1, 9M, FY"
        )

    return mapping[value]


def classify_document_label(
    label: str,
) -> tuple[str, int]:
    normalized = normalize_text(label)

    for keyword, result in DOCUMENT_LABELS.items():
        if keyword in normalized:
            return result

    return "other", 10


def infer_content_hint(
    document_type: str,
) -> str:
    hints = {
        "quarterly_results_release": (
            "Management commentary, headline KPIs, "
            "market and channel performance, outlook"
        ),
        "financial_supplement": (
            "Detailed financial statements, segments, "
            "channels, balance sheet and comparison tables"
        ),
        "fact_sheet": (
            "Condensed company and investor metrics"
        ),
        "presentation": (
            "Management presentation and visual highlights"
        ),
        "annual_half_year_report": (
            "Formal statutory financial report"
        ),
        "annual_report": (
            "Formal annual financial report"
        ),
        "consensus": (
            "Analyst consensus estimates"
        ),
        "webcast": (
            "Management webcast or analyst call"
        ),
    }

    return hints.get(
        document_type,
        "Supporting investor document",
    )


def period_tokens(
    period: str,
) -> set[str]:
    return PERIOD_ALIASES[
        normalize_period(period)
    ]


def extract_financial_documents(
    *,
    html: str,
    base_url: str,
    year: int,
    period: str,
) -> list[dict[str, Any]]:
    target_period = normalize_period(period)
    soup = BeautifulSoup(html, "html.parser")

    documents: list[FinancialDocument] = []
    seen_urls: set[str] = set()

    def add_document(
        *,
        url: str,
        context: str,
        title: str | None = None,
    ) -> None:
        absolute_url = urljoin(base_url, url).strip()

        if not absolute_url:
            return

        if absolute_url in seen_urls:
            return

        url_lower = absolute_url.lower()
        context_normalized = normalize_text(context)

        # 年度可能出現在網址或鄰近文字中。
        year_matched = (
            str(year) in context_normalized
            or f"/{year}/" in url_lower
            or f"_{year}_" in url_lower
            or f"-{year}-" in url_lower
            or f"{year}" in url_lower
        )

        if not year_matched:
            return

        aliases = period_tokens(target_period)

        period_matched = any(
            alias.lower() in context_normalized
            or f"/{alias.lower()}/" in url_lower
            or f"_{alias.lower()}_" in url_lower
            or f"-{alias.lower()}-" in url_lower
            for alias in aliases
        )

        # 處理 Q1、H1、9M、FY 直接出現在 URL 的情況。
        if target_period.lower() in url_lower:
            period_matched = True

        if not period_matched:
            return

        document_type, priority = classify_document_label(
            context_normalized
        )

        # 如果鄰近文字不足，從檔名推斷文件類型。
        if document_type == "other":
            filename_context = (
                url_lower
                .replace("_", " ")
                .replace("-", " ")
                .replace("/", " ")
            )

            document_type, priority = classify_document_label(
                filename_context
            )

        is_pdf = (
            ".pdf" in url_lower
            or document_type == "webcast"
        )

        if not is_pdf:
            return

        seen_urls.add(absolute_url)

        document_title = (
            normalize_text(title)
            if title
            else ""
        )

        if not document_title:
            document_title = context_normalized[:300]

        if not document_title:
            document_title = (
                absolute_url
                .split("?", 1)[0]
                .rsplit("/", 1)[-1]
            )

        documents.append(
            FinancialDocument(
                title=document_title,
                url=absolute_url,
                document_type=document_type,
                period=target_period,
                year=year,
                priority=priority,
                content_hint=infer_content_hint(
                    document_type
                ),
                source_domain=(
                    urlparse(absolute_url).hostname
                    or ""
                ),
            )
        )

    # adidas 類型頁面通常會把年度及季度欄位
    # 直接渲染在 HTML，連結文字本身可能只有 PDF 大小，
    # 因此需使用鄰近文字判斷文件類型。
    for link in soup.find_all("a", href=True):
        href = str(link.get("href", "")).strip()

        if not href:
            continue

        #absolute_url = urljoin(base_url, href)

        #if absolute_url in seen_urls:
        #    continue

        link_text = normalize_text(
            link.get_text(" ", strip=True)
        )

        nearby_parts: list[str] = [
            link_text,
        ]

        parent = link.parent

        if parent is not None:
            parent_text = normalize_text(
                parent.get_text(" ", strip=True)
            )

            if parent_text:
                nearby_parts.append(parent_text)

        # 向前抓最多幾個標籤，尋找
        # Quarterly Results Release / Fact Sheet 等列名。
        previous = link.find_previous(
            [
                "td",
                "th",
                "div",
                "p",
                "span",
                "h2",
                "h3",
                "h4",
                "h5",
                "li",
            ]
        )

        if previous is not None:
            previous_text = normalize_text(
                previous.get_text(
                    " ",
                    strip=True,
                )
            )

            if previous_text:
                nearby_parts.append(previous_text)

        # 再向上取得較完整的卡片或區塊上下文。
        container = link.find_parent(
            [
                "article",
                "section",
                "li",
                "tr",
                "div",
            ]
        )

        if container is not None:
            container_text = normalize_text(
                container.get_text(
                    " ",
                    strip=True,
                )
            )

            if container_text:
                # 避免把整頁內容塞入 context。
                nearby_parts.append(
                    container_text[:1500]
                )

        context = " ".join(
            part
            for part in nearby_parts
            if part
        )

        add_document(
            url=href,
            context=context,
            title=link_text,
        )

    # 第二階段：掃描 HTML／hydration JSON 裡的完整 PDF URL。
    pdf_url_pattern = re.compile(
        r'https?://[^"\'<>\s\\]+?\.pdf'
        r'(?:\?[^"\'<>\s\\]*)?',
        re.IGNORECASE,
    )

    normalized_html = (
        html
        .replace("\\u002F", "/")
        .replace("\\/", "/")
        .replace("&amp;", "&")
    )

    for matched_url in pdf_url_pattern.findall(
        normalized_html
    ):
        add_document(
            url=matched_url,
            context=matched_url,
            title=None,
        )

    # 第三階段：解析可能經 HTML escape 的相對 PDF URL。
    relative_pdf_pattern = re.compile(
        r'["\']([^"\']+\.pdf'
        r'(?:\?[^"\']*)?)["\']',
        re.IGNORECASE,
    )

    for relative_url in relative_pdf_pattern.findall(
        normalized_html
    ):
        add_document(
            url=relative_url,
            context=relative_url,
            title=None,
        )

    documents.sort(
        key=lambda item: (
            item.priority,
            item.document_type,
            item.title,
        ),
        reverse=True,
    )

    return [
        document.to_dict()
        for document in documents
    ]

#
async def discover_financial_documents(
    *,
    url: str,
    year: int,
    period: str,
    company_name: str | None = None,
    purpose: str = "summary",
    timeout_seconds: int = 30,
    use_search_fallback: bool = True,
) -> dict[str, Any]:
    target_period = normalize_period(period)

    timeout = httpx.Timeout(
        connect=min(timeout_seconds, 15),
        read=timeout_seconds,
        write=timeout_seconds,
        pool=timeout_seconds,
    )

    headers = {
        "User-Agent": (
            "Mozilla/5.0 "
            "(Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 "
            "Chrome/131 Safari/537.36"
        ),
        "Accept": (
            "text/html,application/xhtml+xml,"
            "application/xml;q=0.9,*/*;q=0.8"
        ),
        "Accept-Language": (
            "en-US,en;q=0.9,zh-TW;q=0.7"
        ),
    }

    page_attempts: list[dict[str, Any]] = []

    try:
        async with httpx.AsyncClient(
            timeout=timeout,
            headers=headers,
            follow_redirects=True,
        ) as client:
            response = await client.get(url)

        page_attempts.append({
            "method": "direct_http",
            "status": (
                "ok"
                if response.is_success
                else "error"
            ),
            "http_status": response.status_code,
            "final_url": str(response.url),
        })

        if response.is_success:
            documents = (
                extract_financial_documents(
                    html=response.text,
                    base_url=str(response.url),
                    year=year,
                    period=target_period,
                )
            )

            if documents:
                recommended = (
                    choose_recommended_document(
                        documents,
                        purpose=purpose,
                    )
                )

                return {
                    "status": "ok",
                    "source_url": url,
                    "final_url": str(response.url),
                    "http_status": (
                        response.status_code
                    ),
                    "year": year,
                    "period": target_period,
                    "purpose": purpose,
                    "discovery_method": (
                        "landing_page"
                    ),
                    "document_count": len(
                        documents
                    ),
                    "documents": documents,
                    "recommended_document": (
                        recommended
                    ),
                    "fetch_metadata": {
                        "fetch_method": (
                            "direct_http"
                        ),
                        "page_fetch_attempts": (
                            page_attempts
                        ),
                    },
                    "limitations": [],
                }

    except Exception as exc:
        page_attempts.append({
            "method": "direct_http",
            "status": "error",
            "error_type": type(exc).__name__,
            "error": str(exc),
        })

    if use_search_fallback:
        resolved_company = (
            company_name
            or infer_company_from_url(url)
        )

        if resolved_company:
            fallback = (
                await discover_financial_documents_via_search(
                    company_name=resolved_company,
                    year=year,
                    period=target_period,
                    purpose=purpose,
                )
            )

            fallback["source_url"] = url
            fallback["fetch_metadata"] = {
                "fetch_method": (
                    "official_search_fallback"
                ),
                "page_fetch_attempts": (
                    page_attempts
                ),
            }

            return fallback

    return {
        "status": "fetch_failed",
        "source_url": url,
        "year": year,
        "period": target_period,
        "purpose": purpose,
        "document_count": 0,
        "documents": [],
        "recommended_document": None,
        "fetch_metadata": {
            "fetch_method": None,
            "page_fetch_attempts": (
                page_attempts
            ),
        },
        "limitations": [
            "Investor landing page could not "
            "be accessed and search fallback "
            "was unavailable or disabled."
        ],
    }
