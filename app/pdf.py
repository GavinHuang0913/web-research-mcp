import fitz, hashlib
from app.config import settings
from app.db import cache_get, cache_put
from app.fetch import download

async def fetch_pdf_doc(url,max_pages=50):
    max_pages=min(max_pages,settings.pdf["max_pages"])
    payload={"url":url,"max_pages":max_pages}
    cached=await cache_get("pdf",payload)
    if cached:return cached
    body,ctype,final_url=await download(url,settings.pdf["max_bytes"])
    if body[:5]!=b"%PDF-" and "pdf" not in ctype.lower():
        raise ValueError("Not a PDF")
    doc=fitz.open(stream=body,filetype="pdf")
    pages=[]
    for i in range(min(len(doc),max_pages)):
        text=doc.load_page(i).get_text("text").strip()
        pages.append({"page":i+1,"text":text[:settings.pdf["max_chars_per_page"]]})
    out={"url":url,"final_url":final_url,"title":(doc.metadata or {}).get("title",""),
         "page_count":len(doc),"pages_returned":len(pages),"pages":pages,
         "sha256":hashlib.sha256(body).hexdigest(),"parser":"pymupdf",
         "ocr_used":False,"cache_hit":False}
    doc.close()
    await cache_put("pdf",payload,out,settings.cache["pdf_ttl"]); return out
