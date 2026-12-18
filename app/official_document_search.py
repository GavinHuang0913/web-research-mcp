from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse


@dataclass
class DocumentCandidate:
    title: str
    url: str
    snippet: str
    domain: str
    score: float
    source_type: str
    query: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "url": self.url,
            "snippet": self.snippet,
            "domain": self.domain,
            "score": self.score,
            "source_type": self.source_type,
            "query": self.query,
        }


def normalize_domain(value: str) -> str:
    value = (value or "").lower().strip()
    return value.removeprefix("www.")


def classify_source(
    domain: str,
    official_domains: list[str],
    disclosure_domains: list[str],
) -> tuple[str, float]:
    normalized = normalize_domain(domain)

    for item in official_domains:
        official = normalize_domain(item)

        if (
            normalized == official
            or normalized.endswith("." + official)
        ):
            return "official_ir", 100.0

    for item in disclosure_domains:
        disclosure = normalize_domain(item)

        if (
            normalized == disclosure
            or normalized.endswith(
                "." + disclosure
            )
        ):
            return "official_disclosure", 95.0

    return "other", 20.0


def build_queries(
    *,
    company_name_zh: str,
    company_name_en: str,
    symbol: str,
    year: int,
    month: int,
    official_domains: list[str],
    disclosure_domains: list[str],
) -> list[str]:
    month_name = [
        "",
        "January",
        "February",
        "March",
        "April",
        "May",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
    ][month]

    period_en = f"{month_name} {year}"
    period_zh = f"{year}年{month}月"

    base_queries = [
        (
            f'"{company_name_en}" '
            f'"monthly revenue announcement" '
            f'"{period_en}"'
        ),
        (
            f'"{company_name_en}" '
            f'"monthly revenue" '
            f'"{period_en}"'
        ),
        (
            f'"{company_name_zh}" '
            f'"{period_zh}" 月度收入'
        ),
        (
            f'"{company_name_zh}" '
            f'"{period_zh}" 營收'
        ),
        (
            f'"{symbol}" '
            f'"monthly revenue announcement" '
            f'"{period_en}"'
        ),
    ]

    queries = list(base_queries)

    for domain in [
        *official_domains,
        *disclosure_domains,
    ]:
        for query in base_queries[:3]:
            queries.append(
                f"site:{domain} {query}"
            )

    # 公告 PDF 常以發布月份命名，
    # 不一定含查詢月份文字。
    publish_month = month + 1
    publish_year = year

    if publish_month == 13:
        publish_month = 1
        publish_year += 1

    queries.append(
        f'site:hkexnews.hk "{symbol}" '
        f'"MONTHLY REVENUE ANNOUNCEMENT" '
        f'{publish_year}'
    )

    return list(dict.fromkeys(queries))


def rank_results(
    *,
    results: list[dict[str, Any]],
    official_domains: list[str],
    disclosure_domains: list[str],
    required_terms: list[str],
) -> list[dict[str, Any]]:
    candidates: list[DocumentCandidate] = []

    seen_urls: set[str] = set()

    for result in results:
        url = str(result.get("url", "")).strip()

        if not url or url in seen_urls:
            continue

        seen_urls.add(url)

        domain = urlparse(url).hostname or ""

        source_type, score = classify_source(
            domain,
            official_domains,
            disclosure_domains,
        )

        title = str(result.get("title", ""))
        snippet = str(
            result.get("snippet")
            or result.get("content")
            or ""
        )

        combined = f"{title} {snippet}".lower()

        matched_terms = sum(
            1
            for term in required_terms
            if term.lower() in combined
        )

        score += matched_terms * 10

        if url.lower().endswith(".pdf"):
            score += 8

        if "monthly revenue" in combined:
            score += 15

        candidates.append(
            DocumentCandidate(
                title=title,
                url=url,
                snippet=snippet,
                domain=domain,
                score=score,
                source_type=source_type,
                query=str(result.get("query", "")),
            )
        )

    candidates.sort(
        key=lambda item: item.score,
        reverse=True,
    )

    return [
        item.to_dict()
        for item in candidates
    ]
