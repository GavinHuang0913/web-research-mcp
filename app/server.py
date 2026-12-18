from __future__ import annotations

import os
from contextlib import asynccontextmanager

import re
from urllib.parse import urlparse

import httpx

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from fastapi import FastAPI

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

# --
from app.config import settings
from app.db import Audit, init_db
from app.search import search as run_search
from app.fetch import fetch_page, browse_page
from app.pdf import fetch_pdf_doc
from app.research import research_question
from app.browser_fetcher import browser_fetch as run_browser_fetch
from app.fetch_classifier import classify_fetch_result
from app.pdf_fetcher import fetch_pdf as run_fetch_pdf
from app.official_document_search import build_queries, rank_results
from app.document_classifier import classify_document as run_document_classifier
from app.financial_document_discovery import discover_financial_documents as run_financial_document_discovery
from app.bot_exchange_rate import get_bot_exchange_rate as run_get_bot_exchange_rate
from app.xlsx_upload_api import router as xlsx_upload_router
from app.xlsx_store import (
    get_xlsx_sheet_layout
    as run_get_xlsx_sheet_layout,
    inspect_xlsx_workbook
    as run_inspect_xlsx_workbook,
    read_xlsx_range
    as run_read_xlsx_range,
)


# --- MCP service ---
mcp = FastMCP(
    "Web Research MCP",
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=[
            "localhost:*",
            "127.0.0.1:*",
            "172.16.1.174:*",
        ],
        allowed_origins=[
            "http://localhost:*",
            "http://127.0.0.1:*",
            "http://172.16.1.174:*",
        ],
    ),
)

# ---
DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "image/avif,image/webp,*/*;q=0.8"
    ),
    "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.7",
}

#
def _validate_public_url(url: str) -> None:
    parsed = urlparse(url)

    if parsed.scheme not in {"http", "https"}:
        raise ValueError(
            "Only http:// and https:// URLs are supported"
        )

    if not parsed.hostname:
        raise ValueError("URL hostname is missing")

# --
def _query_language(query: str) -> str:
    has_cjk = any(
        "\u3400" <= char <= "\u9fff"
        for char in query
    )

    return "zh-TW" if has_cjk else "en"

#
def _extract_basic_text(html: str) -> str:
    if not html:
        return ""

    # 第一版沿用簡易抽取。
    # 若專案已有 BeautifulSoup/readability extractor，
    # 請改用既有 extractor。
    html = re.sub(
        r"(?is)<script.*?>.*?</script>",
        " ",
        html,
    )
    html = re.sub(
        r"(?is)<style.*?>.*?</style>",
        " ",
        html,
    )
    html = re.sub(r"(?s)<[^>]+>", " ", html)
    html = re.sub(r"\s+", " ", html)

    return html.strip()


# ---
@mcp.tool()
async def inspect_xlsx_workbook(
    workbook_id: str,
) -> dict:
    """
    Inspect an uploaded XLSX workbook.

    Returns sheet names, dimensions,
    formulas, merged ranges, hidden rows,
    hidden columns and basic layout data.
    """

    return run_inspect_xlsx_workbook(
        workbook_id=workbook_id,
    )


@mcp.tool()
async def read_xlsx_range(
    workbook_id: str,
    sheet_name: str,
    cell_range: str,
    include_formulas: bool = True,
    include_styles: bool = False,
    max_cells: int = 2000,
) -> dict:
    """
    Read a bounded cell range from an
    uploaded XLSX workbook.

    Example range: A1:N40.
    """

    return run_read_xlsx_range(
        workbook_id=workbook_id,
        sheet_name=sheet_name,
        cell_range=cell_range,
        include_formulas=(
            include_formulas
        ),
        include_styles=(
            include_styles
        ),
        max_cells=max_cells,
    )


@mcp.tool()
async def get_xlsx_sheet_layout(
    workbook_id: str,
    sheet_name: str,
) -> dict:
    """
    Get worksheet layout and formatting
    metadata, including merged cells,
    widths, heights and print settings.
    """

    return run_get_xlsx_sheet_layout(
        workbook_id=workbook_id,
        sheet_name=sheet_name,
    )

# ---
@mcp.tool()
async def discover_financial_documents(
    url: str,
    year: int,
    period: str,
    company_name: str | None = None,
    purpose: str = "summary",
    timeout_seconds: int = 30,
    use_search_fallback: bool = True,
) -> dict:
    return await run_financial_document_discovery(
        url=url,
        year=year,
        period=period,
        company_name=company_name,
        purpose=purpose,
        timeout_seconds=timeout_seconds,
        use_search_fallback=(
            use_search_fallback
        ),
    )

# ---
@mcp.tool()
def classify_document(
    url: str | None = None,
    title: str | None = None,
    text: str | None = None,
    company_hint: str | None = None,
    period_hint: str | None = None,
) -> dict:
    """
    根據 URL、標題與正文辨識文件類型。

    回傳：
    - document_type
    - company_id
    - period
    - language
    - is_official
    - official_source_type
    - confidence
    - reasons

    適用於：
    - 月度收入公告
    - 財報新聞稿
    - 法說逐字稿
    - 年報／季報
    - 投資人簡報
    - 股份變動公告
    """

    if not any([
        url,
        title,
        text,
    ]):
        raise ValueError(
            "At least one of url, title, "
            "or text is required"
        )

    if text and len(text) > 100000:
        text = text[:100000]

    return run_document_classifier(
        url=url,
        title=title,
        text=text,
        company_hint=company_hint,
        period_hint=period_hint,
    )


# --
@mcp.tool()
async def search_official_documents(
    company_name_zh: str,
    company_name_en: str,
    symbol: str,
    year: int,
    month: int,
    document_type: str = "monthly_revenue",
    official_domains: list[str] | None = None,
    disclosure_domains: list[str] | None = None,
    max_results_per_query: int = 10,
    language: str = "zh-TW",
) -> dict:
    """
    搜尋公司官方 IR、交易所披露與正式 PDF。

    適合：
    - 月度收入公告
    - 公司公告
    - 財報
    - 交易所披露文件
    """

    if month < 1 or month > 12:
        raise ValueError(
            "month must be between 1 and 12"
        )

    official_domains = official_domains or []
    disclosure_domains = (
        disclosure_domains or []
    )

    queries = build_queries(
        company_name_zh=company_name_zh,
        company_name_en=company_name_en,
        symbol=symbol,
        year=year,
        month=month,
        official_domains=official_domains,
        disclosure_domains=disclosure_domains,
    )

    all_results: list[dict] = []
    attempts: list[dict] = []

    for query in queries:
        try:
            query_language = language
            # 改成你現有 search_web 的內部函式。
            #result = await run_search_web(
            if not query_language:
                query_language = _query_language(query)

            result = await run_search(
                query=query,
                max_results=max_results_per_query,
                #language=language,
                language=_query_language(query),
                category="general",
                time_range=None,
            )

            #rows = (
            #    result.get("results", [])
            #    if isinstance(result, dict)
            #    else []
            #)
            rows = result.get("results", [])

            attempts.append({
                "query": query,
                "status": result.get(
                "status",
                "ok",
                ),
                "result_count": len(rows),
            })

            for row in rows:
                all_results.append({
                    **row,
                    "query": query,
                })

        except Exception as exc:
            attempts.append({
                "query": query,
                "status": "error",
                "error_type": type(exc).__name__,
                "error": str(exc),
            })

    required_terms = [
        company_name_en,
        str(year),
        "monthly revenue",
    ]

    candidates = rank_results(
        results=all_results,
        official_domains=official_domains,
        disclosure_domains=disclosure_domains,
        #required_terms=required_terms,
        required_terms=[
            company_name_en,
            str(year),
            "monthly revenue",
        ],
    )

    official_candidates = [
        item
        for item in candidates
        if item["source_type"] in {
            "official_ir",
            "official_disclosure",
        }
    ]

    if official_candidates:
        status = "ok"
    elif candidates:
        status = "no_official_match"
    else:
        status = "no_results"

    return {
        #"status": (
        #    "ok"
        #    if official_candidates
        #    else "no_official_match"
        #),
        "status": status,
        "company": company_name_zh,
        "symbol": symbol,
        "period": f"{year:04d}-{month:02d}",
        "document_type": document_type,
        "queries": queries,
        "attempts": attempts,
        "candidate_count": len(candidates),
        "official_candidate_count": len(
            official_candidates
        ),
        "candidates": candidates[:30],
        "official_candidates": official_candidates[:20],
        "limitations": (
            []
            if official_candidates
            else [
                "No official-domain result matched"
            ]
        ),
    }

# --
@mcp.tool()
async def browser_fetch(
    url: str,
    wait_until: str = "domcontentloaded",
    timeout_seconds: int = 30,
    extract_mode: str = "text",
    include_html: bool = False,
    post_load_wait_ms: int = 1500,
) -> dict:
    """
    使用 Chromium/Playwright 載入網頁並擷取渲染後內容。

    適用情境：
    - 一般 HTTP fetch 回傳 401、403 或空白內容
    - 網頁需要 JavaScript 才能顯示內容
    - 頁面資料為動態載入
    - fetch_url 回傳 retryable_with_browser=true

    此工具不能保證突破登入限制、付費牆、CAPTCHA
    或網站的自動化瀏覽器封鎖。
    """
    return await run_browser_fetch(
        url=url,
        wait_until=wait_until,
        timeout_seconds=timeout_seconds,
        extract_mode=extract_mode,
        include_html=include_html,
        post_load_wait_ms=post_load_wait_ms,
    )

# --
@mcp.tool()
async def search_web(
    query:str,
    max_results:int=10,
    language:str="zh-TW",
    time_range:str|None=None
) -> dict:
    """
    使用 SearXNG 執行一般網頁搜尋。
    Search the public web and return metadata/snippets."""

    #a=Audit("search_web",query)
    #try:
    #    r=await search(query,max_results,language,"general",time_range)
    #    await a.finish("ok",r["result_count"],r["cache_hit"]); return r
    #except Exception as e: await a.finish("error",error=e); raise
    if not query.strip():
        raise ValueError("query cannot be empty")

    if max_results < 1 or max_results > 50:
        raise ValueError(
            "max_results must be between 1 and 50"
        )

    return await run_search(
        query=query,
        max_results=max_results,
        language=language,
        category="general",
        time_range=time_range,
    )

@mcp.tool()
async def search_recent_footwear_news(
    query:str,
    max_results:int=10,
    language:str="zh-TW",
    time_range:str="month"
) -> dict:
    """
    使用 SearXNG 新聞分類搜尋。
    Search recent news."""
    #a=Audit("search_news",query)
    #try:
    #    r=await search(query,max_results,language,"news",time_range)
    #    await a.finish("ok",r["result_count"],r["cache_hit"]); return r
    #except Exception as e: await a.finish("error",error=e); raise
    if not query.strip():
        raise ValueError("query cannot be empty")

    return await run_search(
        query=query,
        max_results=max_results,
        language=language,
        category="news",
        time_range=time_range,
    )

# --
@mcp.tool()
async def fetch_url(
    url: str,
    timeout_seconds: int = 30,
    max_chars: int = 30000,
) -> dict:
    """
    使用一般 HTTP 讀取 URL。

    若結果需要 JavaScript、遭遇 403、內容空白，
    本工具會回傳 retryable_with_browser=true，
    呼叫端應接著使用 browser_fetch。
    """

    _validate_public_url(url)

    if timeout_seconds < 5 or timeout_seconds > 120:
        raise ValueError(
            "timeout_seconds must be between 5 and 120"
        )

    if max_chars < 1000 or max_chars > 200000:
        raise ValueError(
            "max_chars must be between 1000 and 200000"
        )

    try:
        timeout = httpx.Timeout(
            connect=min(timeout_seconds, 15),
            read=timeout_seconds,
            write=timeout_seconds,
            pool=timeout_seconds,
        )

        async with httpx.AsyncClient(
            headers=DEFAULT_HEADERS,
            timeout=timeout,
            follow_redirects=True,
            verify=True,
        ) as client:
            response = await client.get(url)

        content_type = response.headers.get(
            "content-type",
            "",
        )

        html = ""

        if "application/pdf" in content_type.lower():
            return {...}

        if (
            "text/" in content_type.lower()
            or "html" in content_type.lower()
            or "json" in content_type.lower()
        ):
            html = response.text

        text = _extract_basic_text(html)

        classification = classify_fetch_result(
            status_code=response.status_code,
            content_type=content_type,
            html=html,
            text=text,
        )

        return {
            "status": classification["status"],
            "url": url,
            "final_url": str(response.url),
            "http_status": response.status_code,
            "content_type": content_type,
            "fetch_method": "http",
            "text": text[:max_chars],
            "text_length": len(text),
            "retryable_with_browser": (
                classification[
                    "retryable_with_browser"
                ]
            ),
            "recommended_tool": (
                classification["recommended_tool"]
            ),
            "reason": classification["reason"],
            "limitations": (
                classification["limitations"]
            ),
        }

    except httpx.TimeoutException as exc:
        classification = classify_fetch_result(
            status_code=None,
            content_type=None,
            error_type=type(exc).__name__,
            error=str(exc),
        )

        return {
            "status": classification["status"],
            "url": url,
            "final_url": None,
            "http_status": None,
            "content_type": None,
            "fetch_method": "http",
            "text": "",
            "text_length": 0,
            "retryable_with_browser": (
                classification[
                    "retryable_with_browser"
                ]
            ),
            "recommended_tool": (
                classification["recommended_tool"]
            ),
            "reason": classification["reason"],
            "limitations": (
                classification["limitations"]
            ),
        }

    except httpx.RequestError as exc:
        classification = classify_fetch_result(
            status_code=None,
            content_type=None,
            error_type=type(exc).__name__,
            error=str(exc),
        )

        return {
            "status": classification["status"],
            "url": url,
            "final_url": None,
            "http_status": None,
            "content_type": None,
            "fetch_method": "http",
            "text": "",
            "text_length": 0,
            "retryable_with_browser": False,
            "recommended_tool": None,
            "reason": classification["reason"],
            "limitations": (
                classification["limitations"]
            ),
        }


# ---
@mcp.tool()
async def browse_url(url:str,max_chars:int=30000):
    """Render a JavaScript page with Playwright."""
    a=Audit("browse_url",url)
    try:
        r=await browse_page(url,max_chars); await a.finish("ok",1); return r
    except Exception as e: await a.finish("error",error=e); raise

#---
@mcp.tool()
async def research(question:str,news:bool=False,max_sources:int=10,
                   language:str="zh-TW",time_range:str|None=None):
    """Search multiple queries, rank sources, fetch evidence, and return citation-ready source IDs."""
    a=Audit("research",question)
    try:
        r=await research_question(question,news,max_sources,language,time_range)
        await a.finish("ok",r["source_count"]); return r
    except Exception as e: await a.finish("error",error=e); raise

# ---
@mcp.tool()
async def fetch_pdf(
    url: str,
    timeout_seconds: int = 45,
    max_pages: int = 100,
    max_chars_per_page: int = 20000,
    use_browser_fallback: bool = True,
    classify_document_result: bool = True,
    title_hint: str | None = None,
    company_hint: str | None = None,
    period_hint: str | None = None,
) -> dict:
    """
    下載並解析 PDF。

    流程：
    1. 直接 HTTP 下載。
    2. 若回 401、403、429 或其他可重試狀態，
       使用 Playwright 取得 Cookie 與 Referer。
    3. 重新下載 PDF。
    4. 按頁解析文字。

    不執行 OCR；掃描型 PDF 可能無法取得文字。
    """
    return await run_fetch_pdf(
        url=url,
        timeout_seconds=timeout_seconds,
        max_pages=max_pages,
        max_chars_per_page=max_chars_per_page,
        use_browser_fallback=use_browser_fallback,
        classify_document_result=(
            classify_document_result
        ),
        title_hint=title_hint,
        company_hint=company_hint,
        period_hint=period_hint,
    )

# ---
@mcp.tool()
async def get_bot_exchange_rate(
    date: str,
    currencies: list[str] | None = None,
    quote_session: str = "business",
    fallback_to_previous_business_day: bool = True,
    max_fallback_days: int = 7,
    timeout_seconds: int = 75,
) -> dict:
    """
    Get official historical posted exchange
    rates from Bank of Taiwan.

    Returns cash buying, cash selling,
    spot buying and spot selling rates.
    """

    return await run_get_bot_exchange_rate(
        requested_date=date,
        currencies=(
            currencies
            or ["USD", "CNY"]
        ),
        quote_session=quote_session,
        fallback_to_previous_business_day=(
            fallback_to_previous_business_day
        ),
        max_fallback_days=max_fallback_days,
        timeout_seconds=timeout_seconds,
    )

# ---
async def health(_):
    return JSONResponse({"status":"ok","service":"web-research-mcp","version":"3.0.0"})

# ---
async def helper_search_web(req):
    body=await req.json()
    return JSONResponse(await search(body["query"],body.get("max_results",10),
                                     body.get("language","zh-TW"),"general",body.get("time_range")))

# ---
async def helper_search_news(req):
    body=await req.json()
    return JSONResponse(await search(body["query"],body.get("max_results",10),
                                     body.get("language","zh-TW"),"news",body.get("time_range","month")))
# --
async def helper_fetch_url(req):
    body=await req.json()
    return JSONResponse(await fetch_page(body["url"],body.get("max_chars",30000)))

# --
class Auth(BaseHTTPMiddleware):
    async def dispatch(
        self,
        request,
        call_next
    ):
        path = request.url.path

        if path.startswith(
            "/internal/xlsx/"
        ):
            return await call_next(
                request
            )

        if request.url.path=="/health":
            return await call_next(request)

        token=os.getenv(settings.server["token_env"],"")

        if token and request.headers.get("authorization")!=f"Bearer {token}":
            return JSONResponse({"error":"unauthorized"},status_code=401)
        return await call_next(request)

@asynccontextmanager
async def lifespan(app):
    os.makedirs(os.path.dirname(settings.cache["database"]),exist_ok=True)
    os.makedirs(os.path.dirname(settings.audit["database"]),exist_ok=True)
    await init_db()
    async with mcp.session_manager.run(): yield

#app = mcp.streamable_http_app()
# 先建立 MCP 子應用
mcp_app = mcp.streamable_http_app()

xlsx_api = FastAPI(
    title="XLSX Internal Upload API",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

xlsx_api.include_router(
    xlsx_upload_router
)

#app.mount(
#    "/internal/xlsx",
#    xlsx_api,
#)

#app=Starlette(routes=[Route("/health",health),Route("/helper/search_web",helper_search_web,methods=["POST"]),Route("/helper/search_news",helper_search_news,methods=["POST"]),Route("/helper/fetch_url",helper_fetch_url,methods=["POST"]),Mount("/mcp",app=mcp.streamable_http_app())],
#              middleware=[Middleware(Auth)],lifespan=lifespan)

app = Starlette(
    routes=[
        Route(
            "/health",
            health,
        ),
        Route(
            "/helper/search_web",
            helper_search_web,
            methods=["POST"],
        ),
        Route(
            "/helper/search_news",
            helper_search_news,
            methods=["POST"],
        ),
        Route(
            "/helper/fetch_url",
            helper_fetch_url,
            methods=["POST"],
        ),

        Mount(
            "/mcp",
            app=mcp_app,
        ),

        Mount(
            "/internal/xlsx",
            app=xlsx_api,
        ),
    ],
    middleware=[
        Middleware(Auth),
    ],
    lifespan=lifespan,
)
