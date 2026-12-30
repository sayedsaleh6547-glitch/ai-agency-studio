"""One-off: snapshot real OSM leads into data/sample_leads.json (offline fallback)."""
import asyncio
import json

from app import leads, store

COMBOS = [
    ("SA", "Riyadh", "restaurant"), ("SA", "Jeddah", "store"), ("SA", "Riyadh", "clinic"),
    ("AE", "Dubai", "restaurant"), ("AE", "Dubai", "realestate"), ("AE", "Abu Dhabi", "cars"),
    ("KW", "Kuwait City", "salon"), ("QA", "Doha", "hotel"), ("EG", "Cairo", "restaurant"),
    ("EG", "Cairo", "education"),
]


async def main():
    rows = []
    for country, city, sector in COMBOS:
        try:
            r = await leads.search(country, city, sector, 20, refresh=True)
            for l in r["leads"]:
                l.pop("wa", None)
                rows.append(l)
            print(country, city, sector, r["count"], r["source"])
        except Exception as e:
            print("skip", city, sector, e)
    out = store.DATA / "sample_leads.json"
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print("saved", len(rows), out)


asyncio.run(main())
