"""Mizan Studio - FastAPI app (single process, free stack)."""
from __future__ import annotations

import asyncio
import io
import json
import os
import shutil
import time
import uuid
import zipfile
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import agent, factories, leads, llm, media, store, tts, video
from .outreach import SECTORS

ROOT = store.ROOT
WEB = ROOT / "web"
UPLOADS = store.DATA / "uploads"
UPLOADS.mkdir(exist_ok=True)

app = FastAPI(title="Mizan Studio", docs_url="/api/docs", openapi_url="/api/openapi.json")
app.mount("/web", StaticFiles(directory=WEB), name="web")
app.mount("/assets", StaticFiles(directory=ROOT / "assets"), name="assets")
app.mount("/files", StaticFiles(directory=store.OUT), name="files")
app.mount("/media", StaticFiles(directory=store.MEDIA), name="media")


@app.on_event("startup")
async def _startup():
    agent.start_scheduler()


@app.get("/", response_class=HTMLResponse)
async def index():
    return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-store, must-revalidate"})


@app.get("/manifest.json")
async def manifest():
    return JSONResponse({
        "name": "ميزان ستوديو", "short_name": "ميزان", "start_url": "/", "display": "standalone",
        "background_color": "#0b0e14", "theme_color": "#d9a15b", "dir": "rtl", "lang": "ar",
        "icons": [{"src": "/web/icon.svg", "sizes": "any", "type": "image/svg+xml"}],
    })


@app.get("/sw.js")
async def sw():
    return Response("self.addEventListener('install',()=>self.skipWaiting());"
                    "self.addEventListener('fetch',e=>{});", media_type="application/javascript")


# ---------------- status ----------------
@app.get("/api/status")
async def status():
    st = store.cache_stats()
    return {
        "ok": True, "brand": store.get_setting("BRAND_NAME"),
        "providers": llm.provider_status(),
        "brain": "cloud" if any(llm.provider_status().values()) else "local",
        "cache": st,
        "counts": {
            "leads": len(store.row_dicts("SELECT id FROM leads")),
            "jobs": len(store.row_dicts("SELECT id FROM jobs")),
            "skills": len(store.row_dicts("SELECT id FROM skills")),
            "clients": len(store.row_dicts("SELECT id FROM clients")),
        },
        "sectors": {k: v["label"] for k, v in SECTORS.items()},
        "countries": {k: {"name": v["name"], "cities": v["cities"]} for k, v in leads.COUNTRIES.items()},
        "tts": tts.info(),
        "time": time.time(),
    }


# ---------------- chat ----------------
@app.post("/api/chat")
async def chat(payload: dict):
    text = (payload.get("text") or "").strip()
    if not text:
        raise HTTPException(400, "نص فارغ")
    want_voice = bool(payload.get("voice"))
    dialect = payload.get("dialect") or store.get_setting("DIALECT", "eg")
    hist = [{"role": m["role"], "content": m["content"]} for m in store.history(12)]
    store.save_message("user", text)
    res = await llm.complete(hist + [{"role": "user", "content": text}], task="chat", tier="fast")
    store.save_message("assistant", res["text"], {"provider": res.get("provider")})
    if len(text) > 25:
        store.remember("chat", text[:200])
    out = {"reply": res["text"], "provider": res.get("provider"), "model": res.get("model"),
           "ms": res.get("ms"), "cached": res.get("cached", False)}
    if want_voice:
        try:
            p = await tts.say_cached(res["text"][:600], store.MEDIA, tts.DIALECT_VOICES.get(dialect, {}).get("f", ""))
            out["audio"] = f"/media/{Path(p).name}"
        except Exception as e:
            out["audio_error"] = str(e)
    return out


@app.get("/api/history")
async def get_history():
    return {"messages": store.history(60)}


@app.post("/api/tts")
async def api_tts(payload: dict):
    text = (payload.get("text") or "").strip()[:1500]
    if not text:
        raise HTTPException(400, "نص فارغ")
    p = await tts.say_cached(text, store.MEDIA, payload.get("voice", ""))
    return {"audio": f"/media/{Path(p).name}", "voice": tts.pick_voice(payload.get("voice", ""))}


# ---------------- settings ----------------
@app.get("/api/settings")
async def get_settings():
    return store.public_settings()


@app.post("/api/settings")
async def set_settings(payload: dict):
    changed = []
    for k, v in (payload or {}).items():
        if k.endswith("__set") or not isinstance(v, (str, int, float, bool)):
            continue
        store.set_setting(k, str(v))
        changed.append(k)
    return {"ok": True, "changed": changed}


@app.post("/api/memory")
async def add_memory(payload: dict):
    store.remember(payload.get("kind", "note"), (payload.get("text") or "")[:2000])
    return {"ok": True}


@app.get("/api/memory")
async def get_memory():
    return {"memory": store.memories(80)}


# ---------------- client hunter ----------------
@app.post("/api/leads/search")
async def leads_search(payload: dict):
    res = await leads.search(payload.get("country", "SA"), payload.get("city", "Riyadh"),
                             payload.get("sector", "restaurant"), int(payload.get("limit", 30)))
    return res


@app.get("/api/leads")
async def leads_saved(country: str = "", sector: str = "", limit: int = 100):
    return {"leads": leads.saved_leads(country, sector, limit)}


@app.get("/api/leads.csv")
async def leads_csv(country: str = "", sector: str = ""):
    rows = leads.saved_leads(country, sector, 500)
    csv = leads.to_csv(rows)
    return Response("\ufeff" + csv, media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=mizan-leads.csv"})


@app.get("/api/leads/{lid}/brief")
async def lead_brief(lid: int):
    rows = store.row_dicts("SELECT * FROM leads WHERE id=?", (lid,))
    if not rows:
        raise HTTPException(404, "not found")
    return leads.brief_for_lead(rows[0])


# ---------------- video ----------------
@app.post("/api/video/plan")
async def video_plan(payload: dict):
    idea = (payload.get("idea") or "").strip()
    if not idea:
        raise HTTPException(400, "اكتب فكرة")
    plan = await asyncio.get_running_loop().run_in_executor(
        None, lambda: video.shotlist(idea, int(payload.get("shots", 5)),
                                     payload.get("dialect", "eg"), payload.get("style", "cinematic"),
                                     payload.get("brand", ""), payload.get("aspect", "9:16")))
    return plan


@app.post("/api/video/render")
async def video_render(payload: dict):
    idea = (payload.get("idea") or "").strip()
    if not idea:
        raise HTTPException(400, "اكتب فكرة")
    jid = f"v{uuid.uuid4().hex[:7]}"
    store.job_new(jid, payload.get("kind", "video"), idea)

    async def _bg():
        try:
            await video.render(jid, idea, payload)
        except Exception as e:
            store.job_update(jid, status="failed", error=str(e)[:500], progress=100)

    asyncio.create_task(_bg())
    return {"job": jid}


@app.get("/api/job/{jid}")
async def job_status(jid: str):
    j = store.job_get(jid)
    if not j:
        raise HTTPException(404, "not found")
    if j.get("result"):
        try:
            j["result_obj"] = json.loads(j["result"])
        except Exception:
            pass
    return j


@app.get("/api/jobs")
async def jobs():
    return {"jobs": store.jobs_list(25)}


@app.post("/api/upload")
async def upload(files: list[UploadFile] = File(...)):
    saved = []
    for f in files:
        ext = Path(f.filename or "img.jpg").suffix.lower() or ".jpg"
        p = UPLOADS / f"{uuid.uuid4().hex[:10]}{ext}"
        with p.open("wb") as out:
            shutil.copyfileobj(f.file, out)
        saved.append(str(p))
    return {"paths": saved}


@app.post("/api/slideshow")
async def slideshow(payload: dict):
    paths = [p for p in (payload.get("images") or []) if os.path.exists(p)]
    if not paths:
        raise HTTPException(400, "ارفع صور الأول")
    jid = f"s{uuid.uuid4().hex[:7]}"
    store.job_new(jid, "slideshow", payload.get("title", "ذكريات"))

    async def _bg():
        try:
            path = await asyncio.get_running_loop().run_in_executor(
                None, lambda: video.slideshow(jid, paths, payload.get("title", ""),
                                              payload.get("narration", ""),
                                              payload.get("voice", ""), payload.get("aspect", "9:16")))
            return path
        except Exception as e:
            store.job_update(jid, status="failed", error=str(e)[:500], progress=100)

    asyncio.create_task(_bg())
    return {"job": jid}


@app.post("/api/dub")
async def dub(payload: dict):
    vpath = payload.get("video_path") or ""
    if not (vpath and os.path.exists(vpath)):
        raise HTTPException(400, "ارفع فيديو الأول")
    jid = f"d{uuid.uuid4().hex[:7]}"
    store.job_new(jid, "dub", payload.get("lang", "en"))

    async def _bg():
        try:
            await asyncio.get_running_loop().run_in_executor(
                None, lambda: video.dub_video(jid, vpath, payload.get("text", ""),
                                              payload.get("lang", "en"), payload.get("voice", "")))
        except Exception as e:
            store.job_update(jid, status="failed", error=str(e)[:400], progress=100)

    asyncio.create_task(_bg())
    return {"job": jid}


# ---------------- factories ----------------
@app.post("/api/factory/{name}")
async def factory(name: str, payload: dict):
    fn = factories.FACTORY_INDEX.get(name)
    if not fn:
        raise HTTPException(404, "مصنع غير معروف")
    import inspect
    kwargs = {k: v for k, v in payload.items()}
    sig = inspect.signature(fn)
    kwargs = {k: v for k, v in kwargs.items() if k in sig.parameters}
    if inspect.iscoroutinefunction(fn):
        return await fn(**kwargs)
    return await asyncio.get_running_loop().run_in_executor(None, lambda: fn(**kwargs))


@app.get("/api/money/ideas")
async def money_ideas():
    return {"ideas": factories.money_ideas()}


@app.post("/api/rights/check")
async def rights(payload: dict):
    return factories.rights_check(payload.get("text", ""))


# ---------------- agent ----------------
@app.post("/api/agent/sh")
async def agent_sh(payload: dict):
    cmd = (payload.get("cmd") or "").strip()
    if not cmd:
        raise HTTPException(400, "أمر فارغ")
    if agent.is_risky(cmd) and not payload.get("force"):
        aid = agent.request_approval("shell", cmd[:80], {"cmd": cmd})
        return {"pending": True, "approval_id": aid, "message": "الأمر ده حساس — محتاج موافقتك"}
    return agent.sh(cmd)


@app.post("/api/agent/run")
async def agent_run(payload: dict):
    goal = (payload.get("goal") or payload.get("task") or "").strip()
    if not goal:
        raise HTTPException(400, "اكتب المهمة الأول")
    rid = agent.start_run(goal)
    return {"run": rid}


@app.post("/api/agent/parallel")
async def agent_parallel(payload: dict):
    goals = [g.strip() for g in (payload.get("goals") or []) if str(g).strip()][:4]
    if not goals:
        raise HTTPException(400, "مفيش مهام")
    return {"runs": [agent.start_run(g) for g in goals]}


@app.get("/api/agent/run/{rid}")
async def agent_run_get(rid: str, after: int = 0):
    row = agent.run_get(rid)
    if not row:
        raise HTTPException(404, "تشغيل غير موجود")
    def _j(txt):
        try:
            return json.loads(txt or "{}")
        except Exception:
            return {}
    row["plan_obj"] = _j(row.get("plan"))
    row["result_obj"] = _j(row.get("result"))
    return {"run": row, "events": agent.run_events(rid, after)}


@app.get("/api/agent/runs")
async def agent_runs(limit: int = 20):
    return {"runs": agent.runs(limit)}


@app.get("/api/agent/monitor")
async def agent_monitor():
    return agent.monitor()


@app.get("/api/agent/workspace/file")
async def agent_workspace_file(path: str):
    from fastapi.responses import FileResponse as FR
    base = (agent.WORKSPACE / path).resolve()
    if not str(base).startswith(str(agent.WORKSPACE.resolve())) or not base.is_file():
        raise HTTPException(404, "ملف غير موجود")
    return FR(base, filename=base.name)


@app.get("/api/agent/workspace")
async def agent_workspace(path: str = "."):
    return {"files": agent.workspace_files(path)}


@app.post("/api/agent/task")
async def agent_task(payload: dict):
    task = (payload.get("task") or "").strip()
    if not task:
        raise HTTPException(400, "مهمة فارغة")
    return await agent.run_task(task, auto=bool(payload.get("auto")))


@app.get("/api/agent/approvals")
async def get_approvals(status: str = "pending"):
    return {"approvals": agent.approvals(status)}


@app.post("/api/agent/approve/{aid}")
async def post_approve(aid: int):
    return agent.approve(aid)


@app.get("/api/agent/skills")
async def get_skills():
    return {"skills": agent.skills()}


@app.post("/api/agent/skills")
async def post_skill(payload: dict):
    sid = agent.save_skill(payload.get("name", "skill"), payload.get("description", ""),
                           payload.get("steps", []))
    return {"id": sid}


@app.post("/api/agent/skills/{sid}/run")
async def run_skill(sid: int, payload: dict | None = None):
    return agent.run_skill(sid, auto=bool((payload or {}).get("auto")))


@app.get("/api/agent/schedules")
async def get_schedules():
    return {"schedules": agent.schedules()}


@app.post("/api/agent/schedules")
async def post_schedule(payload: dict):
    sid = agent.add_schedule(payload.get("name", "مهمة"), int(payload.get("every_min", 60)),
                             payload.get("task", ""), payload.get("channel", "local"))
    return {"id": sid}


@app.post("/api/agent/schedules/{sid}/toggle")
async def toggle_schedule(sid: int, payload: dict):
    agent.toggle_schedule(sid, bool(payload.get("enabled")))
    return {"ok": True}


@app.get("/api/agent/files")
async def agent_files():
    return {"outputs": agent.files_overview()}


@app.get("/api/crm")
async def crm_list():
    return {"clients": store.row_dicts("SELECT * FROM clients ORDER BY id DESC LIMIT 200"),
            "invoices": store.row_dicts("SELECT * FROM invoices ORDER BY id DESC LIMIT 200")}


@app.post("/api/crm/clients")
async def crm_add_client(payload: dict):
    cid = store.execute(
        "INSERT INTO clients(ts,name,country,city,phone,email,note,stage) VALUES(?,?,?,?,?,?,?,?)",
        (time.time(), payload.get("name", ""), payload.get("country", ""), payload.get("city", ""),
         payload.get("phone", ""), payload.get("email", ""), payload.get("note", ""),
         payload.get("stage", "lead")))
    return {"id": cid}


@app.post("/api/crm/invoices")
async def crm_add_invoice(payload: dict):
    iid = store.execute(
        "INSERT INTO invoices(ts,client,number,amount,currency,status,due,items) VALUES(?,?,?,?,?,?,?,?)",
        (time.time(), payload.get("client", ""), payload.get("number", f"INV-{int(time.time())}"),
         float(payload.get("amount", 0)), payload.get("currency", "SAR"),
         payload.get("status", "unpaid"), payload.get("due", ""), json.dumps(payload.get("items", []))))
    return {"id": iid}


@app.post("/api/crm/invoices/{iid}/status")
async def crm_invoice_status(iid: int, payload: dict):
    store.execute("UPDATE invoices SET status=? WHERE id=?", (payload.get("status", "paid"), iid))
    return {"ok": True}


# ---------------- backup ----------------
@app.get("/api/backup")
async def backup():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p in (store.DATA / "mizan.db",):
            if p.exists():
                z.write(p, "mizan.db")
        for p in store.DATA.glob("*.json"):
            z.write(p, p.name)
        mem = json.dumps({"memory": store.memories(500), "settings": store.public_settings()},
                         ensure_ascii=False, indent=2)
        z.writestr("memory.json", mem)
    buf.seek(0)
    return StreamingResponse(buf, media_type="application/zip",
                             headers={"Content-Disposition": "attachment; filename=mizan-backup.zip"})


@app.get("/api/download/source.zip")
async def source_zip():
    """Free direct download of the whole project source (no git needed)."""
    buf = io.BytesIO()
    include = ["app", "web", "assets", "deploy", "tools"]
    files = ["README.md", "AGENTS.md", "DECISIONS.md", "requirements.txt", "run.sh", ".gitignore"]
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for folder in include:
            base = ROOT / folder
            for p in base.rglob("*"):
                if p.is_file() and "__pycache__" not in str(p) and not p.name.endswith(".pyc"):
                    z.write(p, p.relative_to(ROOT))
        for f in files:
            p = ROOT / f
            if p.exists():
                z.write(p, f)
        sample = store.DATA / "sample_leads.json"
        if sample.exists():
            z.write(sample, "data/sample_leads.json")
    buf.seek(0)
    return StreamingResponse(buf, media_type="application/zip",
                             headers={"Content-Disposition": "attachment; filename=mizan-studio-source.zip"})


@app.get("/api/health")
async def health():
    return {"ok": True, "t": time.time()}
