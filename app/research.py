from __future__ import annotations
import asyncio, hashlib
from urllib.parse import urlparse
from app.search import search
from app.fetch import fetch_page
from app.pdf import fetch_pdf_doc

AUTHORITATIVE = {
    "sec.gov": 1.0, "data.sec.gov": 1.0, "hkexnews.hk": 1.0,
    "twse.com.tw": 1.0, "openapi.twse.com.tw": 1.0,
    "tpex.org.tw": 1.0, "mops.twse.com.tw": 1.0, "cninfo.com.cn": 1.0,
}
MAJOR_MEDIA = {"reuters.com":0.92, "bloomberg.com":0.92, "ft.com":0.90,
               "wsj.com":0.90, "cnbc.com":0.82}

def source_score(url: str) -> float:
    host=(urlparse(url).hostname or "").lower()
    for domain,score in {**AUTHORITATIVE,**MAJOR_MEDIA}.items():
        if host==domain or host.endswith("."+domain): return score
    return 0.60

def fingerprint(title: str, url: str) -> str:
    host=(urlparse(url).hostname or "").lower()
    normalized=" ".join(title.lower().split())
    return hashlib.sha256(f"{host}:{normalized}".encode()).hexdigest()[:24]

async def research_question(question:str, news:bool=False, max_sources:int=10,
                            language:str="zh-TW", time_range:str|None=None):
    variants=[question]
    if news:
        variants += [f"{question} latest", f"{question} 最新"]
    else:
        variants += [f"{question} official", f"{question} documentation"]
    variants=list(dict.fromkeys(variants))[:4]
    category="news" if news else "general"
    found=await asyncio.gather(*[
        search(q,max_sources,language,category,time_range or ("month" if news else None))
        for q in variants
    ],return_exceptions=True)
    candidates=[]; seen=set()
    for result in found:
        if isinstance(result,Exception): continue
        for item in result.get("results",[]):
            fp=fingerprint(item.get("title",""),item.get("url",""))
            if fp in seen: continue
            seen.add(fp)
            item["source_quality"]=source_score(item["url"])
            item["fingerprint"]=fp
            candidates.append(item)
    candidates.sort(key=lambda x:(x["source_quality"],-(x.get("rank") or 999)),reverse=True)
    candidates=candidates[:max_sources]

    sem=asyncio.Semaphore(4)
    async def read(item):
        async with sem:
            try:
                if urlparse(item["url"]).path.lower().endswith(".pdf"):
                    doc=await fetch_pdf_doc(item["url"],30)
                    evidence="\n\n".join(
                        f"[page {p['page']}] {p['text']}" for p in doc["pages"]
                    )[:30000]
                    title=doc.get("title") or item["title"]
                else:
                    page=await fetch_page(item["url"],30000)
                    evidence=page["text"]
                    title=page.get("title") or item["title"]
                return {**item,"title":title,"fetched":True,"evidence":evidence}
            except Exception as e:
                return {**item,"fetched":False,"evidence":"","fetch_error":str(e)}
    sources=await asyncio.gather(*[read(x) for x in candidates])
    for i,s in enumerate(sources,1):
        s["source_id"]=f"S{i}"; s["rank"]=i
    return {"question":question,"news":news,"queries":variants,
            "source_count":len(sources),"sources":sources}
