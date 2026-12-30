"""SQLite storage: settings, secrets, memory, leads, clients, skills, jobs, cache."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import sqlite3
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("MIZAN_DATA", ROOT / "data"))
OUT = DATA / "outputs"
MEDIA = DATA / "media"
DATA.mkdir(parents=True, exist_ok=True)
OUT.mkdir(exist_ok=True)
MEDIA.mkdir(exist_ok=True)
DB_PATH = DATA / "mizan.db"

_lock = threading.Lock()

SECRET_KEYS = {
    "GROQ_API_KEY", "OPENROUTER_API_KEY", "GEMINI_API_KEY", "CUSTOM_API_KEY",
    "CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", "HF_TOKEN", "PEXELS_API_KEY", "PIXABAY_API_KEY",
}

DEFAULTS = {
    "BRAND_NAME": "ميزان",
    "DIALECT": "eg",            # eg | sa | ae | kw | qa | en
    "LANG": "ar",
    "MODEL_FAST": "llama-3.1-8b-instant",
    "MODEL_SMART": "llama-3.3-70b-versatile",
    "GEMINI_MODEL": "gemini-2.0-flash",
    "OPENROUTER_MODEL": "meta-llama/llama-3.3-70b-instruct:free",
    "CLOUDFLARE_MODEL": "@cf/meta/llama-3.1-8b-instruct",
    "CUSTOM_BASE_URL": "",
    "VIDEO_SHOTS": "5",
    "VIDEO_VOICE": "ar-EG-SalmaNeural",
    "CITY_DEFAULT": "Riyadh",
    "AUTO_APPROVE": "0",
    "STOCK_IMAGES": "0",
}

SAMPLE_ROWS = {
    "memory": "long term notes the studio must remember",
}


def _secret_file() -> bytes:
    key = DATA / ".key"
    if not key.exists():
        key.write_bytes(os.urandom(32))
        os.chmod(key, 0o600)
    return key.read_bytes()


def _keystream(key: bytes, n: int) -> bytes:
    out = b""
    i = 0
    while len(out) < n:
        out += hashlib.sha256(key + i.to_bytes(4, "big")).digest()
        i += 1
    return out[:n]


def encrypt(value: str) -> str:
    raw = value.encode()
    ks = _keystream(_secret_file(), len(raw))
    return base64.urlsafe_b64encode(bytes(a ^ b for a, b in zip(raw, ks))).decode()


def decrypt(value: str) -> str:
    try:
        raw = base64.urlsafe_b64decode(value.encode())
        ks = _keystream(_secret_file(), len(raw))
        return bytes(a ^ b for a, b in zip(raw, ks)).decode()
    except Exception:
        return ""


def conn() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    return c


SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT, secret INT DEFAULT 0);
CREATE TABLE IF NOT EXISTS cache(k TEXT PRIMARY KEY, v TEXT, exp REAL);
CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, role TEXT, content TEXT, meta TEXT);
CREATE TABLE IF NOT EXISTS memory(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, kind TEXT, text TEXT);
CREATE TABLE IF NOT EXISTS leads(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, country TEXT, city TEXT, sector TEXT,
  name TEXT, category TEXT, phone TEXT, website TEXT, instagram TEXT, facebook TEXT,
  address TEXT, score INTEGER, reason TEXT, message TEXT, status TEXT DEFAULT 'new',
  source TEXT, oid TEXT, UNIQUE(oid));
CREATE TABLE IF NOT EXISTS clients(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, name TEXT,
  country TEXT, city TEXT, phone TEXT, email TEXT, note TEXT, stage TEXT DEFAULT 'lead');
CREATE TABLE IF NOT EXISTS invoices(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, client TEXT,
  number TEXT, amount REAL, currency TEXT DEFAULT 'SAR', status TEXT DEFAULT 'unpaid',
  due TEXT, items TEXT);
CREATE TABLE IF NOT EXISTS skills(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, name TEXT,
  description TEXT, steps TEXT, uses INT DEFAULT 0);
CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, ts REAL, kind TEXT, title TEXT,
  status TEXT, progress INT DEFAULT 0, result TEXT, error TEXT);
CREATE TABLE IF NOT EXISTS approvals(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, kind TEXT,
  title TEXT, payload TEXT, status TEXT DEFAULT 'pending');
CREATE TABLE IF NOT EXISTS schedule(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, name TEXT,
  every_min INT, task TEXT, channel TEXT, last_run REAL DEFAULT 0, enabled INT DEFAULT 1);
CREATE TABLE IF NOT EXISTS posts(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, platform TEXT,
  text TEXT, media TEXT, at TEXT, status TEXT DEFAULT 'planned');
"""


def init() -> None:
    with _lock, conn() as c:
        c.executescript(SCHEMA)
        for k, v in DEFAULTS.items():
            c.execute("INSERT OR IGNORE INTO settings(k,v) VALUES(?,?)", (k, v))
    for name in ("memory",):
        _ = name


def get_setting(key: str, default: str = "") -> str:
    env = os.environ.get(key)
    if env:
        return env
    with conn() as c:
        row = c.execute("SELECT v,secret FROM settings WHERE k=?", (key,)).fetchone()
    if not row:
        return default
    return decrypt(row["v"]) if row["secret"] else row["v"]


def set_setting(key: str, value: str) -> None:
    secret = 1 if key in SECRET_KEYS else 0
    stored = encrypt(value) if secret and value else ("" if secret else value)
    with _lock, conn() as c:
        c.execute(
            "INSERT INTO settings(k,v,secret) VALUES(?,?,?) "
            "ON CONFLICT(k) DO UPDATE SET v=excluded.v, secret=excluded.secret",
            (key, stored, secret),
        )


def public_settings() -> dict:
    with conn() as c:
        rows = c.execute("SELECT k,v,secret FROM settings").fetchall()
    out = dict(DEFAULTS)
    for r in rows:
        if r["secret"]:
            val = decrypt(r["v"]) if r["v"] else ""
            out[r["k"]] = (val[:4] + "…" + val[-4:]) if len(val) > 10 else ("set" if val else "")
            out[r["k"] + "__set"] = bool(val)
        else:
            out[r["k"]] = r["v"]
    return out


# ---------- cache ----------
def cache_get(key: str):
    with conn() as c:
        r = c.execute("SELECT v,exp FROM cache WHERE k=?", (key,)).fetchone()
    if not r:
        return None
    if r["exp"] and r["exp"] < time.time():
        return None
    try:
        return json.loads(r["v"])
    except Exception:
        return None


def cache_set(key: str, value, ttl: int = 3600) -> None:
    with _lock, conn() as c:
        c.execute("INSERT OR REPLACE INTO cache(k,v,exp) VALUES(?,?,?)",
                  (key, json.dumps(value, ensure_ascii=False), time.time() + ttl))


def cache_stats() -> dict:
    with conn() as c:
        n = c.execute("SELECT COUNT(*) FROM cache").fetchone()[0]
        size = DB_PATH.stat().st_size if DB_PATH.exists() else 0
    return {"entries": n, "db_bytes": size}


# ---------- memory & messages ----------
def remember(kind: str, text: str) -> None:
    with _lock, conn() as c:
        c.execute("INSERT INTO memory(ts,kind,text) VALUES(?,?,?)", (time.time(), kind, text))


def memories(limit: int = 50) -> list:
    with conn() as c:
        rows = c.execute("SELECT * FROM memory ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def save_message(role: str, content: str, meta=None) -> None:
    with _lock, conn() as c:
        c.execute("INSERT INTO messages(ts,role,content,meta) VALUES(?,?,?,?)",
                  (time.time(), role, content, json.dumps(meta or {}, ensure_ascii=False)))


def history(limit: int = 40) -> list:
    with conn() as c:
        rows = c.execute("SELECT * FROM messages ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in reversed(rows)]


# ---------- jobs ----------
def job_new(job_id: str, kind: str, title: str) -> None:
    with _lock, conn() as c:
        c.execute("INSERT OR REPLACE INTO jobs(id,ts,kind,title,status,progress) VALUES(?,?,?,?,?,0)",
                  (job_id, time.time(), kind, title, "running"))


def job_update(job_id: str, **kw) -> None:
    if not kw:
        return
    cols = ", ".join(f"{k}=?" for k in kw)
    with _lock, conn() as c:
        c.execute(f"UPDATE jobs SET {cols} WHERE id=?", (*kw.values(), job_id))


def job_get(job_id: str):
    with conn() as c:
        r = c.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    return dict(r) if r else None


def jobs_list(limit: int = 20) -> list:
    with conn() as c:
        rows = c.execute("SELECT * FROM jobs ORDER BY ts DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def row_dicts(sql: str, args: tuple = ()) -> list:
    with conn() as c:
        return [dict(r) for r in c.execute(sql, args).fetchall()]


def execute(sql: str, args: tuple = ()) -> int:
    with _lock, conn() as c:
        cur = c.execute(sql, args)
        return cur.lastrowid


init()
