import hashlib, re
from urllib.parse import urljoin
import httpx, trafilatura
from bs4 import BeautifulSoup
from app.config import settings
from app.db import cache_get, cache_put
from app.security import validate_public_url

def clean(text):
    return re.sub(r"\n{3,}","\n\n",re.sub(r"\r\n?","\n",text)).strip()

async def download(url, max_bytes):
    headers={"User-Agent":settings.fetch["user_agent"]}
    current=url
    async with httpx.AsyncClient(timeout=settings.fetch["timeout_seconds"],
                                 follow_redirects=False,headers=headers) as c:
        for _ in range(settings.fetch["max_redirects"]+1):
            await validate_public_url(current)
            async with c.stream("GET",current) as r:
                if r.is_redirect:
                    current=urljoin(current,r.headers["location"]); continue
                r.raise_for_status()
                chunks=[]; total=0
                async for chunk in r.aiter_bytes():
                    total += len(chunk)
                    if total>max_bytes: raise ValueError("Response too large")
                    chunks.append(chunk)
                return b"".join(chunks),r.headers.get("content-type",""),str(r.url)
    raise ValueError("Too many redirects")

async def fetch_page(url,max_chars=30000):
    max_chars=min(max_chars,settings.fetch["max_text_chars"])
    payload={"url":url,"max_chars":max_chars}
    cached=await cache_get("page",payload)
    if cached:return cached
    body,ctype,final_url=await download(url,settings.fetch["max_bytes"])
    if "pdf" in ctype.lower() or body[:5]==b"%PDF-":
        raise ValueError("Use fetch_pdf")
    html=body.decode("utf-8",errors="replace")
    soup=BeautifulSoup(html,"html.parser")
    extracted=trafilatura.extract(html,include_comments=False,include_tables=True,
                                  output_format="txt") or soup.get_text("\n",strip=True)
    text=clean(extracted)[:max_chars]
    title=soup.title.string.strip() if soup.title and soup.title.string else ""
    out={"url":url,"final_url":final_url,"title":title,"content_type":ctype,
         "text":text,"text_chars":len(text),
         "sha256":hashlib.sha256(body).hexdigest(),"cache_hit":False}
    await cache_put("page",payload,out,settings.cache["page_ttl"]); return out

async def browse_page(url,max_chars=30000):
    if not settings.browser["enabled"]: raise ValueError("Browser disabled")
    await validate_public_url(url)
    from playwright.async_api import async_playwright
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(headless=True,args=["--no-sandbox","--disable-dev-shm-usage"])
        page=await browser.new_page(user_agent=settings.fetch["user_agent"])
        if settings.browser["block_resources"]:
            async def route_handler(route):
                if route.request.resource_type in {"image","media","font","websocket"}:
                    await route.abort()
                else: await route.continue_()
            await page.route("**/*",route_handler)
        await page.goto(url,wait_until="domcontentloaded",
                        timeout=settings.browser["timeout_seconds"]*1000)
        await page.wait_for_timeout(1200)
        final_url=page.url; await validate_public_url(final_url)
        title=await page.title(); text=clean(await page.locator("body").inner_text())
        await browser.close()
    text=text[:min(max_chars,settings.browser["max_text_chars"])]
    return {"url":url,"final_url":final_url,"title":title,"text":text,
            "text_chars":len(text),"rendered_by":"playwright","cache_hit":False}
