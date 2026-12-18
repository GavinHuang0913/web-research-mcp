from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any
from urllib.parse import urlparse


DOCUMENT_TYPE_RULES: dict[str, tuple[str, ...]] = {
    "monthly_revenue": (
        "monthly revenue announcement",
        "monthly revenue",
        "monthly sales",
        "net consolidated operating revenue",
        "月度收入公告",
        "每月收益公告",
        "月度收益公告",
        "月營收",
        "單月營收",
        "累計營收",
        "經營收益淨額",
    ),
    "earnings_release": (
        "earnings release",
        "financial results",
        "quarterly results",
        "full year results",
        "reports fiscal",
        "業績公告",
        "季度業績",
        "全年業績",
        "財務業績",
        "財報新聞稿",
    ),
    "earnings_call_transcript": (
        "earnings call transcript",
        "conference call transcript",
        "earnings conference call",
        "results conference call",
        "財報電話會議",
        "法說會逐字稿",
        "法說會紀錄",
    ),
    "annual_report": (
        "annual report",
        "form 10-k",
        "10-k",
        "年度報告",
        "年報",
    ),
    "quarterly_report": (
        "quarterly report",
        "form 10-q",
        "10-q",
        "季度報告",
        "季報",
    ),
    "investor_presentation": (
        "investor presentation",
        "results presentation",
        "earnings presentation",
        "investor day",
        "投資人簡報",
        "法說簡報",
        "業績簡報",
    ),
    "stock_change_notice": (
        "movement in issued share capital",
        "issued shares",
        "treasury shares",
        "share capital",
        "已發行股份",
        "庫存股份",
        "股本變動",
        "股份變動",
    ),
    "press_release": (
        "press release",
        "news release",
        "新聞稿",
        "公司新聞",
    ),
    "news_article": (
        "news",
        "reported by",
        "記者",
        "新聞",
    ),
}


OFFICIAL_DOMAIN_RULES: dict[str, str] = {
    "hkexnews.hk": "official_exchange",
    "www1.hkexnews.hk": "official_exchange",
    "sec.gov": "official_regulator",
    "www.sec.gov": "official_regulator",
    "mops.twse.com.tw": "official_exchange",
    "openapi.twse.com.tw": "official_exchange",
    "investor.yueyuen.com": "official_ir",
    "yueyuen.com": "official_ir",
    "www.yueyuen.com": "official_ir",
    "investors.nike.com": "official_ir",
    "adidas-group.com": "official_ir",
    "report.adidas-group.com": "official_ir",
}


COMPANY_RULES: dict[str, tuple[str, ...]] = {
    "yue_yuen": (
        "裕元",
        "裕元工業",
        "yue yuen",
        "yue yuen industrial",
        "00551",
        "0551",
    ),
    "pou_chen": (
        "寶成",
        "寶成工業",
        "pou chen",
        "9904",
    ),
    "feng_tay": (
        "豐泰",
        "豐泰企業",
        "feng tay",
        "9910",
    ),
    "evatech": (
        "鈺齊",
        "鈺齊-ky",
        "yu chi",
        "9802",
    ),
    "lai_yih": (
        "來億",
        "來億-ky",
        "lai yih",
        "6890",
    ),
    "sports_gear": (
        "志強",
        "志強-ky",
        "sports gear",
        "6768",
    ),
    "zhongjie": (
        "中傑",
        "中傑-ky",
        "zhongjie",
        "6965",
    ),
    "nike": (
        "nike",
        "nke",
    ),
    "adidas": (
        "adidas",
        "addyy",
    ),
}


MONTH_NAMES: dict[str, int] = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}


@dataclass
class ClassificationResult:
    status: str
    document_type: str
    company_id: str | None
    period: str | None
    language: str
    is_official: bool
    official_source_type: str | None
    confidence: float
    reasons: list[str]
    matched_keywords: list[str]
    domain: str | None
    url: str | None
    title: str | None

    # 有預設值的欄位必須全部放最後
    period_type: str | None = None
    published_date: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

def determine_period_type(
    document_type: str,
    period: str | None,
) -> str | None:
    if not period:
        return None

    mapping = {
        "monthly_revenue": "revenue_month",
        "stock_change_notice": "reporting_month",
        "earnings_release": "fiscal_period",
        "earnings_call_transcript": "fiscal_period",
        "annual_report": "fiscal_year",
        "quarterly_report": "fiscal_quarter",
        "investor_presentation": "fiscal_period",
    }

    return mapping.get(
        document_type,
        "document_period",
    )

def normalize_text(value: str | None) -> str:
    value = value or ""
    value = value.lower()
    value = value.replace("－", "-")
    value = value.replace("–", "-")
    value = value.replace("—", "-")
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def detect_language(text: str) -> str:
    if not text:
        return "unknown"

    cjk_count = len(
        re.findall(r"[\u3400-\u9fff]", text)
    )
    latin_count = len(
        re.findall(r"[a-zA-Z]", text)
    )

    total = cjk_count + latin_count

    if total == 0:
        return "unknown"

    cjk_ratio = cjk_count / total

    if cjk_ratio >= 0.6:
        return "zh"

    if cjk_ratio >= 0.2:
        return "mixed"

    return "en"


def detect_domain(
    url: str | None,
) -> str | None:
    if not url:
        return None

    try:
        return (
            urlparse(url).hostname
            or None
        )
    except Exception:
        return None


def classify_official_source(
    domain: str | None,
) -> tuple[bool, str | None]:
    if not domain:
        return False, None

    normalized = domain.lower().removeprefix(
        "www."
    )

    for configured_domain, source_type in (
        OFFICIAL_DOMAIN_RULES.items()
    ):
        configured = (
            configured_domain
            .lower()
            .removeprefix("www.")
        )

        if (
            normalized == configured
            or normalized.endswith(
                "." + configured
            )
        ):
            return True, source_type

    return False, None


def detect_company(
    combined_text: str,
    company_hint: str | None = None,
) -> tuple[str | None, list[str]]:
    matched: list[str] = []

    hint = normalize_text(company_hint)

    if hint:
        for company_id, aliases in (
            COMPANY_RULES.items()
        ):
            for alias in aliases:
                if normalize_text(alias) == hint:
                    return company_id, [
                        f"company_hint:{alias}"
                    ]

    scores: dict[str, int] = {}

    for company_id, aliases in (
        COMPANY_RULES.items()
    ):
        for alias in aliases:
            normalized_alias = normalize_text(
                alias
            )

            if normalized_alias in combined_text:
                scores[company_id] = (
                    scores.get(company_id, 0)
                    + max(
                        1,
                        len(normalized_alias),
                    )
                )

                matched.append(
                    f"{company_id}:{alias}"
                )

    if not scores:
        return None, []

    company_id = max(
        scores,
        key=scores.get,
    )

    company_matches = [
        item
        for item in matched
        if item.startswith(
            company_id + ":"
        )
    ]

    return company_id, company_matches


def detect_document_type(
    combined_text: str,
) -> tuple[str, float, list[str]]:
    scores: dict[str, float] = {}
    matches: dict[str, list[str]] = {}

    for document_type, keywords in (
        DOCUMENT_TYPE_RULES.items()
    ):
        for keyword in keywords:
            normalized_keyword = normalize_text(
                keyword
            )

            if normalized_keyword in combined_text:
                weight = max(
                    1.0,
                    min(
                        5.0,
                        len(normalized_keyword)
                        / 6.0,
                    ),
                )

                scores[document_type] = (
                    scores.get(
                        document_type,
                        0.0,
                    )
                    + weight
                )

                matches.setdefault(
                    document_type,
                    [],
                ).append(keyword)

    if not scores:
        return "unknown", 0.0, []

    document_type = max(
        scores,
        key=scores.get,
    )

    max_score = scores[document_type]

    confidence = min(
        0.95,
        0.45 + max_score * 0.08,
    )

    return (
        document_type,
        round(confidence, 4),
        matches.get(document_type, []),
    )


def detect_period(
    combined_text: str,
    document_type: str,
    period_hint: str | None = None,
) -> tuple[str | None, list[str]]:
    reasons: list[str] = []

    if period_hint:
        normalized_hint = (
            period_hint.strip().upper()
        )

        if re.fullmatch(
            r"20\d{2}-(0[1-9]|1[0-2])",
            normalized_hint,
        ):
            return normalized_hint, [
                "period_hint:month"
            ]

        if re.fullmatch(
            r"FY20\d{2}Q[1-4]",
            normalized_hint,
        ):
            return normalized_hint, [
                "period_hint:fiscal_quarter"
            ]

        if re.fullmatch(
            r"20\d{2}Q[1-4]",
            normalized_hint,
        ):
            return normalized_hint, [
                "period_hint:quarter"
            ]

        if re.fullmatch(
            r"FY20\d{2}",
            normalized_hint,
        ):
            return normalized_hint, [
                "period_hint:fiscal_year"
            ]

    zh_month = re.search(
        r"(20\d{2})\s*年\s*"
        r"(1[0-2]|0?[1-9])\s*月",
        combined_text,
    )

    if zh_month:
        year = int(zh_month.group(1))
        month = int(zh_month.group(2))

        return (
            f"{year:04d}-{month:02d}",
            ["period_detected:zh_month"],
        )

    for month_name, month in (
        MONTH_NAMES.items()
    ):
        match = re.search(
            rf"\b{month_name}\s+(20\d{{2}})\b",
            combined_text,
            re.IGNORECASE,
        )

        if match:
            year = int(match.group(1))

            return (
                f"{year:04d}-{month:02d}",
                ["period_detected:en_month"],
            )


    fy_quarter_first = re.search(
        r"\bq([1-4])\s*[-/]?\s*"
        r"fy\s*(20\d{2})\b",
        combined_text,
        re.IGNORECASE,
    )

    if fy_quarter_first:
        quarter_number = int(
            fy_quarter_first.group(1)
        )
        year = int(
            fy_quarter_first.group(2)
        )

        return (
            f"FY{year}Q{quarter_number}",
            [
                "period_detected:"
                "fy_quarter_before_year"
            ],
        )

    fy_quarter = re.search(
        r"\bfy\s*(20\d{2})\s*q([1-4])\b",
        combined_text,
        re.IGNORECASE,
    )

    if fy_quarter:
        year = int(fy_quarter.group(1))
        quarter = int(fy_quarter.group(2))

        return (
            f"FY{year}Q{quarter}",
            ["period_detected:fy_quarter"],
        )

    quarter_first = re.search(
        r"\bq([1-4])\s*[-/]?\s*(20\d{2})\b",
        combined_text,
        re.IGNORECASE,
    )

    if quarter_first:
        quarter_number = int(
            quarter_first.group(1)
        )
        year = int(
            quarter_first.group(2)
        )

        return (
            f"{year}Q{quarter_number}",
            [
                "period_detected:"
                "quarter_before_year"
            ],
        )
    # --
    quarter = re.search(
        r"\b(20\d{2})\s*q([1-4])\b",
        combined_text,
        re.IGNORECASE,
    )

    if quarter:
        year = int(quarter.group(1))
        quarter_number = int(
            quarter.group(2)
        )

        return (
            f"{year}Q{quarter_number}",
            ["period_detected:quarter"],
        )

    fy = re.search(
        r"\bfy\s*(20\d{2})\b",
        combined_text,
        re.IGNORECASE,
    )

    if fy:
        year = int(fy.group(1))

        return (
            f"FY{year}",
            ["period_detected:fy"],
        )

    year_only = re.search(
        r"\b(20\d{2})\b",
        combined_text,
    )

    if (
        year_only
        and document_type
        in {
            "annual_report",
            "earnings_release",
        }
    ):
        year = int(year_only.group(1))

        return (
            str(year),
            ["period_detected:year"],
        )

    return None, reasons


def calculate_final_confidence(
    *,
    document_confidence: float,
    company_id: str | None,
    period: str | None,
    is_official: bool,
) -> float:
    score = document_confidence

    if company_id:
        score += 0.10

    if period:
        score += 0.10

    if is_official:
        score += 0.10

    return round(
        min(score, 0.99),
        4,
    )


def classify_document(
    *,
    url: str | None = None,
    title: str | None = None,
    text: str | None = None,
    company_hint: str | None = None,
    period_hint: str | None = None,
) -> dict[str, Any]:
    combined_text = normalize_text(
        " ".join(
            part
            for part in [
                title,
                url,
                text,
            ]
            if part
        )
    )

    domain = detect_domain(url)

    (
        is_official,
        official_source_type,
    ) = classify_official_source(domain)

    (
        document_type,
        document_confidence,
        matched_keywords,
    ) = detect_document_type(
        combined_text
    )

    (
        company_id,
        company_reasons,
    ) = detect_company(
        combined_text,
        company_hint=company_hint,
    )

    (
        period,
        period_reasons,
    ) = detect_period(
        combined_text,
        document_type,
        period_hint=period_hint,
    )

    language = detect_language(
        f"{title or ''}\n{text or ''}"
    )

    reasons: list[str] = []

    reasons.extend(
        f"document_keyword:{keyword}"
        for keyword in matched_keywords
    )

    reasons.extend(company_reasons)
    reasons.extend(period_reasons)

    if is_official:
        reasons.append(
            f"official_domain:{domain}"
        )

    confidence = calculate_final_confidence(
        document_confidence=(
            document_confidence
        ),
        company_id=company_id,
        period=period,
        is_official=is_official,
    )

    status = "classified"

    if document_type == "unknown":
        status = "unknown_document_type"

    period_type = determine_period_type(
        document_type,
        period,
    )

    result = ClassificationResult(
        status=status,
        document_type=document_type,
        company_id=company_id,
        period=period,
        language=language,
        is_official=is_official,
        official_source_type=(
            official_source_type
        ),
        confidence=confidence,
        reasons=reasons,
        matched_keywords=matched_keywords,
        domain=domain,
        url=url,
        title=title,
        period_type=period_type,
        published_date=None,
        )

    return result.to_dict()
