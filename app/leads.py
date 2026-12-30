"""Client hunter: real businesses from OpenStreetMap (free, no key) + scoring + outreach."""
from __future__ import annotations

import asyncio
import json
import time

import httpx

from . import store
from .outreach import SECTORS, build_message, dialect_for, sample_script, score_lead, wa_link

MIRRORS = [
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass.osm.ch/api/interpreter",
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]

COUNTRIES = {
    "SA": {"name": "السعودية", "dialect": "sa", "cities": ["Riyadh", "Jeddah", "Dammam", "Khobar", "Makkah", "Madinah"]},
    "AE": {"name": "الإمارات", "dialect": "ae", "cities": ["Dubai", "Abu Dhabi", "Sharjah", "Ajman"]},
    "KW": {"name": "الكويت", "dialect": "kw", "cities": ["Kuwait City", "Hawalli", "Salmiya", "Al Ahmadi"]},
    "QA": {"name": "قطر", "dialect": "qa", "cities": ["Doha", "Al Rayyan", "Al Wakrah"]},
    "EG": {"name": "مصر", "dialect": "eg", "cities": ["Cairo", "Giza", "Alexandria", "Mansoura", "Tanta"]},
    "BH": {"name": "البحرين", "dialect": "sa", "cities": ["Manama", "Riffa", "Muharraq"]},
    "OM": {"name": "عمان", "dialect": "sa", "cities": ["Muscat", "Salalah", "Sohar"]},
    "JO": {"name": "الأردن", "dialect": "eg", "cities": ["Amman", "Irbid", "Zarqa"]},
    "MA": {"name": "المغرب", "dialect": "eg", "cities": ["Casablanca", "Rabat", "Marrakesh"]},
}

CITY_AR = {
    "Riyadh": "الرياض", "Jeddah": "جدة", "Dammam": "الدمام", "Khobar": "الخبر", "Makkah": "مكة",
    "Madinah": "المدينة", "Dubai": "دبي", "Abu Dhabi": "أبوظبي", "Sharjah": "الشارقة", "Ajman": "عجمان",
    "Kuwait City": "مدينة الكويت", "Hawalli": "حولي", "Salmiya": "السالمية", "Al Ahmadi": "الأحمدي",
    "Doha": "الدوحة", "Al Rayyan": "الريان", "Al Wakrah": "الوكرة",
    "Cairo": "القاهرة", "Giza": "الجيزة", "Alexandria": "الإسكندرية", "Mansoura": "المنصورة", "Tanta": "طنطا",
    "Manama": "المنامة", "Riffa": "الرفاع", "Muharraq": "المحرق",
    "Muscat": "مسقط", "Salalah": "صلالة", "Sohar": "صحار",
    "Amman": "عمّان", "Irbid": "إربد", "Zarqa": "الزرقاء",
    "Casablanca": "الدار البيضاء", "Rabat": "الرباط", "Marrakesh": "مراكش",
}


CITY_GEO = {
    "Riyadh": (24.7136, 46.6753, 22000), "Jeddah": (21.4858, 39.1925, 22000),
    "Dammam": (26.4207, 50.0888, 15000), "Khobar": (26.2794, 50.2083, 12000),
    "Makkah": (21.3891, 39.8579, 15000), "Madinah": (24.5247, 39.5692, 15000),
    "Dubai": (25.2048, 55.2708, 26000), "Abu Dhabi": (24.4539, 54.3773, 22000),
    "Sharjah": (25.3463, 55.4209, 15000), "Ajman": (25.4052, 55.5136, 10000),
    "Kuwait City": (29.3759, 47.9774, 16000), "Hawalli": (29.3326, 48.0287, 10000),
    "Salmiya": (29.3339, 48.0780, 8000), "Al Ahmadi": (29.0769, 48.0838, 12000),
    "Doha": (25.2854, 51.5310, 18000), "Al Rayyan": (25.2919, 51.4244, 12000),
    "Al Wakrah": (25.1659, 51.5985, 10000),
    "Cairo": (30.0444, 31.2357, 26000), "Giza": (30.0131, 31.2089, 18000),
    "Alexandria": (31.2001, 29.9187, 20000), "Mansoura": (31.0409, 31.3785, 12000),
    "Tanta": (30.7865, 31.0004, 10000),
    "Manama": (26.2285, 50.5860, 10000), "Riffa": (26.1300, 50.5550, 10000),
    "Muharraq": (26.2572, 50.6119, 8000),
    "Muscat": (23.5880, 58.3829, 24000), "Salalah": (17.0151, 54.0924, 15000),
    "Sohar": (24.3419, 56.7094, 12000),
    "Amman": (31.9539, 35.9106, 20000), "Irbid": (32.5556, 35.8500, 12000),
    "Zarqa": (32.0728, 36.0880, 12000),
    "Casablanca": (33.5731, -7.5898, 25000), "Rabat": (34.0209, -6.8416, 15000),
    "Marrakesh": (31.6295, -7.9811, 12000),
}


def _query(city: str, sector: str, limit: int) -> str:
    osm = SECTORS.get(sector, SECTORS["general"])["osm"]
    geo = CITY_GEO.get(city)
    if geo:
        lat, lon, rad = geo
        sel = f"(around:{rad},{lat},{lon})"
    else:
        sel = f'(area["name:en"="{city}"];area["name"="{city}"];)->.a;'
    body = f"(nwr[{osm}]{sel};);" if geo else f"(nwr[{osm}](area.a););"
    return f"[out:json][timeout:45];{body}out tags center {int(limit)};"


async def _fetch(city: str, sector: str, limit: int) -> list[dict]:
    q = _query(city, sector, limit)
    headers = {"User-Agent": "MizanStudio/1.0 (free client hunter)"}
    async with httpx.AsyncClient(timeout=60) as cl:
        for m in MIRRORS:
            try:
                r = await cl.post(m, data={"data": q}, headers=headers)
                if r.status_code == 200 and r.text.strip().startswith("{"):
                    return r.json().get("elements", [])
            except Exception:
                continue
    return []


DIAL = {"SA": "966", "AE": "971", "KW": "965", "QA": "974", "EG": "20",
        "BH": "973", "OM": "968", "JO": "962", "MA": "212"}


def _clean_phone(phone: str, country: str) -> str:
    digits = "".join(c for c in (phone or "") if c.isdigit() or c == "+")
    if not digits:
        return ""
    if digits.startswith("+"):
        code = DIAL.get(country.upper(), "")
        if code and not digits[1:].startswith(code):
            return ""
    return digits


def _pick(tags: dict, *keys, default=""):
    for k in keys:
        if tags.get(k):
            return tags[k]
    return default


def _parse(el: dict, country: str, city: str, sector: str) -> dict | None:
    t = el.get("tags") or {}
    name = _pick(t, "name:ar", "name:en", "name", "brand")
    if not name:
        return None
    phone = _clean_phone(_pick(t, "contact:phone", "phone", "mobile", "contact:mobile"), country)
    website = _pick(t, "contact:website", "website", "url")
    insta = _pick(t, "contact:instagram", "instagram")
    fb = _pick(t, "contact:facebook", "facebook")
    cat = _pick(t, "cuisine", "amenity", "shop", "tourism", "leisure", "office", "healthcare", "craft", default=sector)
    addr = " ".join(x for x in [_pick(t, "addr:street"), _pick(t, "addr:district"), _pick(t, "addr:city")] if x)
    center = el.get("center") or {}
    lat, lon = center.get("lat"), center.get("lon")
    if not addr and lat:
        addr = f"{lat:.4f},{lon:.4f}"
    dialect = dialect_for(country, city)
    row = {
        "country": country, "city": city, "sector": sector, "name": name, "category": cat,
        "phone": phone, "website": website, "instagram": insta, "facebook": fb, "address": addr,
        "source": "openstreetmap", "oid": f"osm:{el.get('type')}/{el.get('id')}",
    }
    row["score"], row["reason"] = score_lead(row)
    row["message"] = build_message(name, sector, CITY_AR.get(city, city), dialect)
    return row


async def search(country: str, city: str, sector: str, limit: int = 40, refresh: bool = False) -> dict:
    country = (country or "SA").upper()
    city = city or (COUNTRIES.get(country, COUNTRIES["SA"])["cities"][0])
    limit = max(5, min(int(limit or 40), 120))
    elements = await _fetch(city, sector, limit * 3)
    rows = [r for r in (_parse(e, country, city, sector) for e in elements) if r]
    seen, uniq = set(), []
    for r in rows:
        key = (r["name"].strip().lower(), (r["phone"] or "")[-7:])
        if key in seen:
            continue
        seen.add(key)
        uniq.append(r)
    if not uniq:
        uniq = _fallback(city, sector)
    uniq.sort(key=lambda r: r["score"], reverse=True)
    uniq = uniq[:limit]
    _save(uniq)
    return {
        "count": len(uniq), "country": country, "city": city, "sector": sector,
        "city_ar": CITY_AR.get(city, city),
        "dialect": dialect_for(country, city),
        "leads": [{**r, "wa": wa_link(r["phone"], r["message"])} for r in uniq],
        "source": uniq[0]["source"] if uniq else "none",
        "ts": time.time(),
    }


def _save(rows: list[dict]) -> None:
    with store.conn() as c:
        for r in rows:
            c.execute(
                "INSERT OR IGNORE INTO leads(ts,country,city,sector,name,category,phone,website,instagram,"
                "facebook,address,score,reason,message,source,oid) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (time.time(), r["country"], r["city"], r["sector"], r["name"], r["category"], r["phone"],
                 r["website"], r["instagram"], r["facebook"], r["address"], r["score"], r["reason"],
                 r["message"], r["source"], r["oid"]))


def _fallback(city: str, sector: str) -> list[dict]:
    path = store.DATA / "sample_leads.json"
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = [r for r in data if r.get("city") == city and r.get("sector") == sector]
    rows = rows or [r for r in data if r.get("sector") == sector]
    return rows[:40]


def saved_leads(country: str = "", sector: str = "", limit: int = 100) -> list[dict]:
    sql = "SELECT * FROM leads WHERE 1=1"
    args: list = []
    if country:
        sql += " AND country=?"
        args.append(country)
    if sector:
        sql += " AND sector=?"
        args.append(sector)
    sql += " ORDER BY score DESC, id DESC LIMIT ?"
    args.append(limit)
    rows = store.row_dicts(sql, tuple(args))
    return [{**r, "wa": wa_link(r["phone"] or "", r["message"] or "")} for r in rows]


def to_csv(rows: list[dict]) -> str:
    cols = ["name", "category", "country", "city", "phone", "website", "instagram", "address", "score", "message"]
    head = ",".join(cols)
    out = [head]
    for r in rows:
        vals = []
        for c in cols:
            v = str(r.get(c) or "").replace('"', "''").replace("\n", " ")
            vals.append(f'"{v}"')
        out.append(",".join(vals))
    return "\n".join(out)


def brief_for_lead(lead: dict) -> dict:
    dialect = dialect_for(lead.get("country", "SA"))
    return {
        "script": sample_script(lead.get("sector", "general"), lead.get("name", ""),
                                CITY_AR.get(lead.get("city", ""), lead.get("city", "")), dialect),
        "message": lead.get("message", ""),
        "wa": wa_link(lead.get("phone", ""), lead.get("message", "")),
    }
