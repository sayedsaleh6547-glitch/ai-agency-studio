# AGENTS.md — project memory for AI agents

Mizan Studio (ميزان ستوديو): a free, mobile-first Arabic AI business studio that runs on a
single Python process with no paid services. Read `DECISIONS.md` first: it holds the owner's
constraints (Android phone only, no bank card, free-only, Egyptian Arabic replies, Gulf-first markets).

## Run
```bash
pip install -r requirements.txt
python3 -m uvicorn app.main:app --host 0.0.0.0 --port 12000
```
Data lives in `data/` (SQLite `mizan.db`, generated media in `data/outputs/<job>/`).

## Layout
- `app/store.py` — SQLite schema, settings (+XOR-obfuscated secrets in `data/.key`), cache, memory, jobs.
- `app/llm.py` — provider routing (groq/gemini/openrouter/cloudflare/custom), parallel race, cache, **local brain** fallback.
- `app/outreach.py` — sector hooks, Gulf/Egyptian message templates, lead scoring, wa.me links.
- `app/leads.py` — Overpass (OSM) client hunter, mirror fallback, geo-radius city queries, CSV export.
- `app/media.py` — image sources (Pexels → Pixabay → Wikimedia → Picsum), generated brand art, Arabic captions (PIL+raqm).
- `app/tts.py` — edge-tts voices (ar-EG/SA/AE/KW/QA + 12 languages for dubbing).
- `app/video.py` — shotlist (LLM or local director), image->Ken Burns segment, xfade assembly, music bed, QC + retry, SRT.
- `app/factories.py` — the "money" factories, each returns real files.
- `app/agent.py` — shell hands (risky-command approvals), task planning, skills, cron scheduler.
- `app/agent.py` — general agent: planner (`plan`), tool registry (`TOOLS`), run engine
  (`start_run`/`_execute`), browser hands (Playwright + /usr/bin/chromium, single thread pool),
  approvals (`request_approval`/`approve`), skills, scheduler, monitor.
  Tables: `agent_runs`, `agent_events`. Risky tools (`shell`) pause the run until approved.
  Steps sharing a `group` run concurrently; `/api/agent/parallel` starts several runs at once.
- `app/main.py` — all HTTP routes. No Telegram integration: the owner cancelled it (do not re-add). `web/` — the SPA (vanilla JS, RTL, Cairo font).

## Gotchas learned the hard way
- **No root, no apt.** FFmpeg comes from the `imageio-ffmpeg` pip package; call `imageio_ffmpeg.get_ffmpeg_exe()`.
- PIL needs `raqm` for Arabic shaping (present here). Use `direction="rtl", language="ar"` and `anchor="ma"` to center.
- `-t` must be an **output** option for zoompan segments, otherwise looped images blow up the duration.
- Overpass main endpoint returns 406 from this network; use `maps.mail.ru/osm/tools/overpass` or `overpass.osm.ch`.
  Area-name lookups are unreliable — query by `around:radius,lat,lon` (`CITY_GEO`).
- Wikimedia search intermittently returns `cirrussearch-too-busy-error`; cache results and fall back.
- Pollinations image gen is 402 now; do not rely on it. Pexels/Pixabay keys are optional, free, no card.
- Local brain must stay useful with zero API keys — it is the default experience.

## Conventions
- Arabic UI strings, Egyptian dialect, short sentences. Code comments in English, minimal.
- Never expose stored secrets: `/api/settings` returns masked values only.
- Risky shell commands go through `agent.request_approval()` unless `AUTO_APPROVE=1`.
- Every new factory must produce downloadable artifacts under `data/outputs/<job>/` and be listed in
  `factories.money_ideas()` so it shows up in the UI.
