import aiosqlite, hashlib, json, time, uuid
from app.config import settings

def make_key(kind, payload):
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(f"{kind}:{raw}".encode()).hexdigest()

async def init_db():
    async with aiosqlite.connect(settings.cache["database"]) as db:
        await db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS cache_entries(
          cache_key TEXT PRIMARY KEY,
          kind TEXT NOT NULL,
          response_json TEXT NOT NULL,
          expires_at INTEGER NOT NULL,
          hit_count INTEGER NOT NULL DEFAULT 0
        );
        """)
        await db.commit()
    async with aiosqlite.connect(settings.audit["database"]) as db:
        await db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS request_log(
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          request_id TEXT NOT NULL,
          tool_name TEXT NOT NULL,
          query_text TEXT,
          status TEXT NOT NULL,
          result_count INTEGER DEFAULT 0,
          cache_hit INTEGER DEFAULT 0,
          duration_ms INTEGER,
          error_message TEXT,
          created_at INTEGER NOT NULL
        );
        """)
        await db.commit()

async def cache_get(kind, payload):
    key = make_key(kind, payload)
    async with aiosqlite.connect(settings.cache["database"]) as db:
        row = await (await db.execute(
            "SELECT response_json FROM cache_entries WHERE cache_key=? AND expires_at>?",
            (key, int(time.time()))
        )).fetchone()
        if not row:
            return None
        await db.execute("UPDATE cache_entries SET hit_count=hit_count+1 WHERE cache_key=?", (key,))
        await db.commit()
    out = json.loads(row[0]); out["cache_hit"] = True
    return out

async def cache_put(kind, payload, value, ttl):
    key = make_key(kind, payload)
    async with aiosqlite.connect(settings.cache["database"]) as db:
        await db.execute("""
        INSERT INTO cache_entries(cache_key,kind,response_json,expires_at)
        VALUES(?,?,?,?)
        ON CONFLICT(cache_key) DO UPDATE SET
          response_json=excluded.response_json,
          expires_at=excluded.expires_at
        """, (key, kind, json.dumps(value, ensure_ascii=False), int(time.time()) + ttl))
        await db.commit()

class Audit:
    def __init__(self, tool, query=""):
        self.id = str(uuid.uuid4()); self.tool = tool; self.query = query
        self.started = time.perf_counter()
    async def finish(self, status, count=0, cache_hit=False, error=None):
        async with aiosqlite.connect(settings.audit["database"]) as db:
            await db.execute("""
            INSERT INTO request_log(request_id,tool_name,query_text,status,result_count,
            cache_hit,duration_ms,error_message,created_at)
            VALUES(?,?,?,?,?,?,?,?,?)
            """, (self.id,self.tool,self.query,status,count,int(cache_hit),
                  int((time.perf_counter()-self.started)*1000),
                  str(error)[:2000] if error else None,int(time.time())))
            await db.commit()
