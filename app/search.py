from urllib.parse import urlparse
import httpx
from app.config import settings
from app.db import cache_get, cache_put

# --
def normalize_time_range(value):
    """Convert common time-range formats to SearXNG-supported values.

    SearXNG accepts: day, week, month, year.
    """
    if value is None:
        return None

    raw = str(value).strip().lower()

    mapping = {
        # Day
        "1": "day",
        "1d": "day",
        "24h": "day",
        "day": "day",
        "today": "day",

        # Week
        "7": "week",
        "7d": "week",
        "1w": "week",
        "week": "week",

        # Month
        "30": "month",
        "30d": "month",
        "31d": "month",
        "1m": "month",
        "month": "month",

        # Year
        "365": "year",
        "365d": "year",
        "1y": "year",
        "year": "year",
    }

    if raw in mapping:
        return mapping[raw]

    # Handle arbitrary numeric day forms such as 3d, 14d, 90d.
    if raw.endswith("d") and raw[:-1].isdigit():
        days = int(raw[:-1])

        if days <= 1:
            return "day"
        if days <= 7:
            return "week"
        if days <= 31:
            return "month"
        return "year"

    # Preserve already-valid values only.
    if raw in {"day", "week", "month", "year"}:
        return raw

    # Unknown values are omitted instead of causing SearXNG HTTP 400.
    return None

# -- search
async def search(
    query,
    max_results=10,
    language=None,
    category="general",
    time_range=None
):
    language = language or settings.search["language"]
    max_results = min(max_results, settings.search["max_results"])
    payload = dict(query=query, max_results=max_results, language=language,
                   category=category, time_range=time_range)
    kind = "news" if category == "news" else "search"
    cached = await cache_get(kind, payload)
    if cached: return cached
    params = {"q":query,"format":"json","language":language,
              "safesearch":settings.search["safe_search"],"categories":category}
    normalized_time_range = normalize_time_range(time_range)
    if normalized_time_range:
        params["time_range"] = normalized_time_range
    async with httpx.AsyncClient(timeout=settings.search["timeout_seconds"]) as c:
        r = await c.get(settings.search["searxng_url"].rstrip("/") + "/search", params=params)
        r.raise_for_status(); raw = r.json()
    seen=set(); results=[]
    for item in raw.get("results",[]):
        url=item.get("url") or ""
        if not url or url in seen: continue
        seen.add(url)
        results.append({
          "source_id":f"S{len(results)+1}",
          "rank":len(results)+1,
          "title":(item.get("title") or "").strip(),
          "url":url,
          "domain":urlparse(url).hostname or "",
          "snippet":(item.get("content") or "").strip(),
          "published_at":item.get("publishedDate"),
          "engine":item.get("engine") or ",".join(item.get("engines") or [])
        })
        if len(results)>=max_results: break
    out={"query":query,"provider":"searxng","category":category,
         "result_count":len(results),"cache_hit":False,"results":results}
    await cache_put(kind,payload,out,settings.cache["news_ttl" if kind=="news" else "search_ttl"])
    return out
