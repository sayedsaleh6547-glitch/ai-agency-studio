"""General agent: planner + real hands (shell, files, browser, web) + skills + memory + approvals.

Design notes
------------
* A *run* is one goal. It owns a plan (list of steps) and an event log.
* Tools are plain async callables registered in ``TOOLS``; each declares a risk level.
  ``safe`` runs immediately, ``approval`` pauses the run until the owner approves
  (money, deletion, publishing, git push).
* Steps may share a ``group``; steps of the same group run concurrently (parallel sub-agents).
* Browser hands use Playwright with the system chromium on a single dedicated thread,
  because the sync API is thread-affine.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import json
import os
import re
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from . import llm, store

WORKSPACE = store.DATA / "workspace"
WORKSPACE.mkdir(parents=True, exist_ok=True)
RUNS_DIR = store.OUT

store.execute("""CREATE TABLE IF NOT EXISTS agent_runs(
    id TEXT PRIMARY KEY, ts REAL, goal TEXT, status TEXT, plan TEXT, result TEXT,
    error TEXT, parent TEXT, depth INT DEFAULT 0, finished REAL DEFAULT 0)""")
store.execute("""CREATE TABLE IF NOT EXISTS agent_events(
    id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, ts REAL, kind TEXT, step INT,
    tool TEXT, args TEXT, out TEXT, ms INT, status TEXT)""")

RISKY = re.compile(
    r"\b(rm\s+-rf|rm\s+-r|drop\s+table|delete\s+from|truncate|shutdown|reboot|mkfs|dd\s+if=|"
    r"git\s+push|npm\s+publish|pip\s+upload|stripe|paypal|checkout|bank|transfer|"
    r"publish|deploy|post\s+to|send\s+money)\b", re.I)

# --------------------------------------------------------------------------- shell / files


def is_risky(cmd: str) -> bool:
    return bool(RISKY.search(cmd or ""))


def sh(cmd: str, timeout: int = 120, cwd: str | None = None) -> dict:
    t0 = time.time()
    try:
        p = subprocess.run(cmd, shell=True, cwd=cwd or str(WORKSPACE), capture_output=True,
                           text=True, timeout=timeout)
        return {"cmd": cmd, "code": p.returncode, "out": p.stdout[-6000:], "err": p.stderr[-3000:],
                "ms": int((time.time() - t0) * 1000)}
    except subprocess.TimeoutExpired:
        return {"cmd": cmd, "code": -1, "out": "", "err": "timeout", "ms": timeout * 1000}
    except Exception as e:  # noqa: BLE001
        return {"cmd": cmd, "code": -1, "out": "", "err": str(e), "ms": int((time.time() - t0) * 1000)}


def _safe_path(rel: str) -> Path:
    p = (WORKSPACE / rel).resolve()
    if not str(p).startswith(str(WORKSPACE.resolve())):
        raise ValueError("مسار خارج مساحة العمل")
    return p


# --------------------------------------------------------------------------- browser hands

_BROWSER_POOL = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="hands")
_BROWSER: dict[str, Any] = {"pw": None, "browser": None, "page": None, "shots": 0}


def _ensure_page():
    from playwright.sync_api import sync_playwright

    if _BROWSER["browser"] is None:
        pw = sync_playwright().start()
        exe = "/usr/bin/chromium"
        browser = pw.chromium.launch(
            executable_path=exe if os.path.exists(exe) else None,
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu", "--lang=ar"],
        )
        ctx = browser.new_context(
            viewport={"width": 390, "height": 844}, locale="ar-SA",
            user_agent=("Mozilla/5.0 (Linux; Android 12; SM-A105F) AppleWebKit/537.36 "
                        "(KHTML, like Gecko) Chrome/120 Mobile Safari/537.36"))
        _BROWSER.update(pw=pw, browser=browser, page=ctx.new_page())
    return _BROWSER["page"]


def _page_text(page, limit: int = 5000) -> str:
    try:
        return page.inner_text("body")[:limit]
    except Exception:  # noqa: BLE001
        return ""


def _links(page, limit: int = 25) -> list[dict]:
    try:
        items = page.eval_on_selector_all(
            "a[href]", "els => els.slice(0,60).map(e => ({t:(e.innerText||'').trim().slice(0,80), h:e.href}))")
        return [i for i in items if i["t"] and i["h"].startswith("http")][:limit]
    except Exception:  # noqa: BLE001
        return []


def _browse(url: str, run_id: str, selector: str = "", screenshot: bool = False) -> dict:
    page = _ensure_page()
    if not url.startswith("http"):
        url = "https://duckduckgo.com/html/?q=" + url.replace(" ", "+")
    page.goto(url, timeout=45000, wait_until="domcontentloaded")
    try:
        page.wait_for_load_state("networkidle", timeout=6000)
    except Exception:  # noqa: BLE001
        pass
    text = _page_text(page, 20000)
    d = RUNS_DIR / run_id
    d.mkdir(parents=True, exist_ok=True)
    tf = d / f"page_{int(time.time()*1000) % 100000}.txt"
    tf.write_text(text, encoding="utf-8")
    out: dict[str, Any] = {"url": page.url, "title": page.title(), "text": text[:400],
                           "text_file": str(tf), "chars": len(text), "links": _links(page, 10)}
    if selector:
        try:
            out["selected"] = page.inner_text(selector)[:3000]
        except Exception as e:  # noqa: BLE001
            out["selected_error"] = str(e)[:200]
    if screenshot:
        _BROWSER["shots"] += 1
        d = RUNS_DIR / run_id
        d.mkdir(parents=True, exist_ok=True)
        f = d / f"shot_{_BROWSER['shots']}.png"
        page.screenshot(path=str(f), full_page=False)
        out["screenshot"] = f"/files/{run_id}/{f.name}"
    return out


def _click(selector: str) -> dict:
    page = _ensure_page()
    page.click(selector, timeout=15000)
    try:
        page.wait_for_load_state("domcontentloaded", timeout=8000)
    except Exception:  # noqa: BLE001
        pass
    return {"clicked": selector, "url": page.url, "title": page.title(), "text": _page_text(page, 2000)}


def _type(selector: str, text: str, enter: bool = True) -> dict:
    page = _ensure_page()
    page.fill(selector, text, timeout=15000)
    if enter:
        page.press(selector, "Enter")
        try:
            page.wait_for_load_state("domcontentloaded", timeout=8000)
        except Exception:  # noqa: BLE001
            pass
    return {"typed": text, "into": selector, "url": page.url, "title": page.title(),
            "text": _page_text(page, 2000)}


# --------------------------------------------------------------------------- tools

ToolFn = Callable[..., Any]


async def _t_shell(cmd: str = "", timeout: int = 120, **_) -> dict:
    return await asyncio.to_thread(sh, cmd, int(timeout))


async def _t_python(code: str = "", **_) -> dict:
    def run():
        p = subprocess.run(["python3", "-c", code], capture_output=True, text=True,
                           timeout=120, cwd=str(WORKSPACE))
        return {"code": p.returncode, "out": p.stdout[-4000:], "err": p.stderr[-2000:]}
    return await asyncio.to_thread(run)


async def _t_write_file(path: str = "", content: str = "", **_) -> dict:
    p = _safe_path(path or f"note_{int(time.time())}.txt")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content or "", encoding="utf-8")
    return {"path": str(p.relative_to(WORKSPACE)), "bytes": p.stat().st_size}


async def _t_read_file(path: str = "", **_) -> dict:
    p = _safe_path(path)
    return {"path": path, "content": p.read_text(encoding="utf-8", errors="replace")[:6000]}


async def _t_list_files(path: str = ".", **_) -> dict:
    p = _safe_path(path)
    rows = []
    for c in sorted(p.iterdir())[:80]:
        rows.append({"name": c.name, "dir": c.is_dir(), "size": c.stat().st_size if c.is_file() else 0})
    return {"path": path, "items": rows}


async def _t_browse(url: str = "", selector: str = "", screenshot: bool = False, run_id: str = "", **_) -> dict:
    if url in ("first", "first_result", ""):
        for e in reversed(run_events(run_id)):
            if e["tool"] == "search_web":
                try:
                    res = json.loads(e["out"] or "{}").get("results") or []
                except Exception:  # noqa: BLE001
                    res = []
                if res:
                    url = res[0]["url"]
                    break
        url = url or "https://ar.wikipedia.org/wiki/الرياض"
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_BROWSER_POOL, lambda: _browse(url, run_id, selector, bool(screenshot)))


async def _t_click(selector: str = "", **_) -> dict:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_BROWSER_POOL, lambda: _click(selector))


async def _t_type(selector: str = "", text: str = "", enter: bool = True, **_) -> dict:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_BROWSER_POOL, lambda: _type(selector, text, bool(enter)))


async def _t_search_web(query: str = "", **_) -> dict:
    """Keyless web search with fallbacks: DDG lite -> DDG html -> Wikipedia API."""
    def run():
        import urllib.parse
        import urllib.request

        ua = {"User-Agent": "Mozilla/5.0 (Linux; Android 12; SM-A105F) AppleWebKit/537.36 Chrome/120 Mobile"}
        q = urllib.parse.quote_plus(query)
        out: list[dict] = []

        def fetch(url: str) -> str:
            try:
                return urllib.request.urlopen(urllib.request.Request(url, headers=ua), timeout=20).read().decode("utf-8", "replace")
            except Exception:  # noqa: BLE001
                return ""

        clean = lambda s: re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s)).strip()  # noqa: E731

        def real_url(u: str) -> str:
            if "uddg=" in u:
                from urllib.parse import parse_qs, unquote, urlparse

                q = parse_qs(urlparse(u if u.startswith("http") else "https:" + u).query)
                if q.get("uddg"):
                    return unquote(q["uddg"][0])
            return u if u.startswith("http") else "https:" + u

        html = fetch(f"https://lite.duckduckgo.com/lite/?q={q}")
        for u, t in re.findall(r'<a[^>]+class="result-link"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', html, re.S)[:8]:
            out.append({"title": clean(t)[:120], "url": real_url(u)})
        if not out:
            html = fetch(f"https://html.duckduckgo.com/html/?q={q}")
            for u, t in re.findall(r'result__a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', html, re.S)[:8]:
                out.append({"title": clean(t)[:120], "url": real_url(u)})
        if not out:  # wikipedia search API always works, no key
            api = ("https://ar.wikipedia.org/w/api.php?action=query&list=search&format=json&srlimit=5&srsearch="
                   + urllib.parse.quote(query))
            try:
                data = json.loads(fetch(api) or "{}")
                for it in (data.get("query", {}).get("search") or []):
                    out.append({"title": it.get("title", "")[:120],
                                "url": "https://ar.wikipedia.org/wiki/" + urllib.parse.quote(it.get("title", "").replace(" ", "_")),
                                "snippet": clean(it.get("snippet", ""))[:160]})
            except Exception:  # noqa: BLE001
                pass
        return {"query": query, "results": out, "engine": "ddg" if out else "none"}
    return await asyncio.to_thread(run)


async def _t_write_report(title: str = "", content: str = "", run_id: str = "", **_) -> dict:
    """Compose a markdown report; if content is empty, summarise this run's tool outputs."""
    if not content:
        lines = [f"# {title or 'تقرير الوكيل'}", "", f"_التشغيل: {run_id}_", ""]
        for e in run_events(run_id):
            if e["kind"] not in ("tool", "parallel", "start"):
                continue
            try:
                out = json.loads(e["out"] or "{}")
            except Exception:  # noqa: BLE001
                out = {}
            if e["tool"] == "browse":
                body = out.get("text") or ""
                if out.get("text_file") and Path(out["text_file"]).is_file():
                    body = Path(out["text_file"]).read_text(encoding="utf-8")[:1500]
                lines += [f"## {out.get('title', 'صفحة')}", f"<{out.get('url', '')}>", "", body, ""]
                if out.get("screenshot"):
                    lines.append(f"![لقطة]({out['screenshot']})")
            elif e["tool"] == "search_web":
                lines.append("## نتائج البحث")
                for r in (out.get("results") or [])[:6]:
                    lines.append(f"- [{r.get('title', '')}]({r.get('url', '')})")
                lines.append("")
            elif e["tool"] == "find_leads":
                lines.append("## عملاء")
                for l in (out.get("leads") or [])[:10]:
                    lines.append(f"- {l.get('name', '')} — {l.get('phone', '')} ({l.get('score', '')}%)")
                lines.append("")
        content = "\n".join(lines)
    name = f"report_{int(time.time())}.md"
    p = _safe_path(name)
    p.write_text(content, encoding="utf-8")
    return {"path": name, "bytes": p.stat().st_size, "preview": content[:400]}


async def _t_find_leads(city: str = "", sector: str = "restaurant", limit: int = 10, country: str = "", **_) -> dict:
    from . import leads

    if not country:
        country = {"الرياض": "SA", "جدة": "SA", "دبي": "AE", "الكويت": "KW", "الدوحة": "QA",
                   "القاهرة": "EG", "Riyadh": "SA", "Dubai": "AE", "Cairo": "EG"}.get(city, "SA")
    r = await leads.search(country, city or "Riyadh", sector, int(limit))
    return {"count": r["count"], "source": r["source"],
            "leads": [{"name": l["name"], "phone": l.get("phone", ""), "score": l["score"]}
                      for l in r["leads"][:int(limit)]]}


async def _t_make_video(idea: str = "", shots: int = 5, brand: str = "", **_) -> dict:
    from . import video

    jid = "v" + uuid.uuid4().hex[:6]
    store.job_new(jid, "video", idea)
    await video.render(jid, idea, {"shots": int(shots), "brand": brand or store.get_setting("BRAND_NAME", "")})
    row = store.job_get(jid)
    return {"job": jid, "status": row["status"], "file": f"/files/{jid}/{jid}.mp4"}


async def _t_remember(text: str = "", **_) -> dict:
    store.remember("agent", text)
    return {"remembered": text[:200]}


async def _t_recall(query: str = "", **_) -> dict:
    rows = store.row_dicts("SELECT ts,kind,text FROM memory ORDER BY id DESC LIMIT 400")
    words = [w for w in re.split(r"\W+", query) if len(w) > 2]
    hits = [r for r in rows if any(w in r["text"] for w in words)][:8] or rows[:5]
    return {"query": query, "hits": [r["text"][:200] for r in hits]}


TOOLS: dict[str, dict] = {
    "shell": {"fn": _t_shell, "risk": "approval", "desc": "أمر شل على السيرفر (الخطير يستنى موافقتك)",
              "schema": {"cmd": "string", "timeout": "int"}},
    "python": {"fn": _t_python, "risk": "safe", "desc": "تنفيذ كود بايثون سريع", "schema": {"code": "string"}},
    "write_file": {"fn": _t_write_file, "risk": "safe", "desc": "كتابة ملف في مساحة العمل",
                   "schema": {"path": "string", "content": "string"}},
    "read_file": {"fn": _t_read_file, "risk": "safe", "desc": "قراءة ملف", "schema": {"path": "string"}},
    "list_files": {"fn": _t_list_files, "risk": "safe", "desc": "عرض محتويات مجلد", "schema": {"path": "string"}},
    "browse": {"fn": _t_browse, "risk": "safe", "desc": "فتح صفحة ويب وقراءتها (متصفح حقيقي)",
               "schema": {"url": "string", "selector": "string", "screenshot": "bool"}},
    "click": {"fn": _t_click, "risk": "safe", "desc": "الضغط على عنصر في المتصفح", "schema": {"selector": "string"}},
    "type": {"fn": _t_type, "risk": "safe", "desc": "الكتابة في خانة + Enter",
             "schema": {"selector": "string", "text": "string", "enter": "bool"}},
    "search_web": {"fn": _t_search_web, "risk": "safe", "desc": "بحث في الويب بدون مفتاح",
                   "schema": {"query": "string"}},
    "find_leads": {"fn": _t_find_leads, "risk": "safe", "desc": "صيد عملاء حقيقيين من الخريطة",
                   "schema": {"city": "string", "sector": "string", "limit": "int"}},
    "make_video": {"fn": _t_make_video, "risk": "safe", "desc": "إنتاج فيديو كامل",
                   "schema": {"idea": "string", "shots": "int"}},
    "write_report": {"fn": _t_write_report, "risk": "safe", "desc": "تجميع تقرير Markdown من نتائج التشغيل",
                     "schema": {"title": "string", "content": "string"}},
    "remember": {"fn": _t_remember, "risk": "safe", "desc": "حفظ معلومة في الذاكرة الطويلة",
                 "schema": {"text": "string"}},
    "recall": {"fn": _t_recall, "risk": "safe", "desc": "استرجاع من الذاكرة", "schema": {"query": "string"}},
}

# --------------------------------------------------------------------------- runs


def _dump_small(obj: Any, limit: int) -> str:
    """Always return valid JSON, even when the payload is too big."""
    if obj is None:
        return ""
    try:
        txt = json.dumps(obj, ensure_ascii=False)
    except Exception:  # noqa: BLE001
        txt = json.dumps({"repr": str(obj)[:limit]}, ensure_ascii=False)
    if len(txt) <= limit:
        return txt
    preview = txt[: limit - 60]
    return json.dumps({"truncated": True, "preview": preview}, ensure_ascii=False)


def _event(run_id: str, kind: str, step: int = 0, tool: str = "", args: Any = None, out: Any = None,
           ms: int = 0, status: str = "ok") -> None:
    store.execute(
        "INSERT INTO agent_events(run_id,ts,kind,step,tool,args,out,ms,status) VALUES(?,?,?,?,?,?,?,?,?)",
        (run_id, time.time(), kind, step, tool, _dump_small(args, 1200), _dump_small(out, 3000), ms, status))


def run_get(run_id: str) -> dict | None:
    rows = store.row_dicts("SELECT * FROM agent_runs WHERE id=?", (run_id,))
    return rows[0] if rows else None


def run_events(run_id: str, after: int = 0) -> list[dict]:
    return store.row_dicts("SELECT * FROM agent_events WHERE run_id=? AND id>? ORDER BY id", (run_id, after))


def runs(limit: int = 20) -> list[dict]:
    return store.row_dicts("SELECT * FROM agent_runs ORDER BY ts DESC LIMIT ?", (limit,))


# --------------------------------------------------------------------------- planning

LOCAL_RULES = [
    (re.compile(r"(فيديو|إعلان|اعلان|ريلز|video)", re.I), "video"),
    (re.compile(r"(صيد|عملاء|عميل|leads|قائمة عملاء)", re.I), "leads"),
    (re.compile(r"(افتح|اقرأ|ابحث|دور|موقع|صفحة|browse|search|ويكيبيديا)", re.I), "web"),
    (re.compile(r"(ملف|تقرير|اكتب|csv|report)", re.I), "file"),
]


def _local_plan(goal: str) -> dict:
    m_shell = re.match(r"^شغّل\s*[:：]\s*(.+)$", goal.strip(), re.S)
    if m_shell:
        return {"goal": goal, "provider": "local",
                "steps": [{"n": 1, "what": "تنفيذ أمر شل", "tool": "shell",
                           "args": {"cmd": m_shell.group(1).strip()}, "group": ""}]}
    steps: list[dict] = []
    tags = {tag for rx, tag in LOCAL_RULES if rx.search(goal)}
    n = 0

    def add(tool: str, args: dict, what: str, group: str = "") -> None:
        nonlocal n
        n += 1
        steps.append({"n": n, "what": what, "tool": tool, "args": args, "group": group})

    if "leads" in tags:
        city = next((c for c in ["الرياض", "جدة", "دبي", "الكويت", "الدوحة", "القاهرة", "Riyadh", "Dubai"]
                     if c in goal), "Riyadh")
        sector = next((s for s, k in [("restaurant", "مطاعم"), ("clinic", "عياد"), ("store", "متجر"),
                                      ("realestate", "عقار"), ("salon", "صالون")] if k in goal), "restaurant")
        add("find_leads", {"city": city, "sector": sector, "limit": 10}, f"صيد عملاء {sector} في {city}")
    if "web" in tags:
        topic = goal
        m = re.search(r"(?:عن|على|صفحة|wiki)\s+([\w\s\u0600-\u06FF]{2,30})", goal)
        if m:
            topic = m.group(1).strip()
        add("search_web", {"query": topic[:80]}, "بحث في الويب", "web")
        add("browse", {"url": "first", "screenshot": True}, "فتح أول نتيجة وقراءتها + صورة شاشة", "")
    if "video" in tags:
        add("make_video", {"idea": goal[:160], "shots": 4}, "إنتاج فيديو")
    add("write_report", {"title": goal[:80]}, "كتابة تقرير بالنتيجة")
    return {"goal": goal, "steps": steps, "provider": "local"}


def plan(goal: str) -> dict:
    """LLM plan when a provider is configured, deterministic plan otherwise."""
    if not any(llm.provider_status().values()):
        return _local_plan(goal)
    prompt = ("أنت مدير تنفيذ. عندك الأدوات التالية: " +
              ", ".join(f"{k} ({v['desc']})" for k, v in TOOLS.items()) +
              f"\nالمهمة: {goal}\n"
              "قسّمها لخطوات. رد JSON فقط بالشكل: "
              '{"goal":"...","steps":[{"n":1,"what":"...","tool":"browse","args":{"url":"..."},"group":""}]}\n'
              "group: حط نفس الاسم للخطوات اللي تنفع تتوازى. لا تخترع أدوات.")
    try:
        res = llm.complete_sync([{"role": "user", "content": prompt}], task="plan", tier="smart",
                                temperature=0.3, max_tokens=1000)
        data = llm.parse_json(res["text"])
        if isinstance(data, dict) and data.get("steps"):
            for i, s in enumerate(data["steps"], 1):
                s["n"] = i
                s.setdefault("tool", "shell")
                s.setdefault("args", {})
                s.setdefault("group", "")
                if s["tool"] not in TOOLS:
                    s["tool"] = "shell"
                    s["args"] = {"cmd": s.get("cmd", "echo noop")}
            data["provider"] = res.get("provider", "cloud")
            return data
    except Exception:  # noqa: BLE001
        pass
    return _local_plan(goal)


# --------------------------------------------------------------------------- execution

ACTIVE: dict[str, asyncio.Task] = {}


def start_run(goal: str, parent: str = "", depth: int = 0) -> str:
    rid = "r" + uuid.uuid4().hex[:8]
    p = plan(goal)
    store.execute("INSERT INTO agent_runs(id,ts,goal,status,plan,parent,depth) VALUES(?,?,?,?,?,?,?)",
                  (rid, time.time(), goal, "running", json.dumps(p, ensure_ascii=False), parent, depth))
    _event(rid, "start", 0, "", None, {"goal": goal, "steps": len(p["steps"]), "provider": p.get("provider")})
    ACTIVE[rid] = asyncio.create_task(_execute(rid, goal, p, depth))
    return rid


def _compact_step(r: dict) -> dict:
    out = r.get("out")
    summary = ""
    if isinstance(out, dict):
        summary = str(out.get("title") or out.get("path") or out.get("url") or out.get("count")
                      or out.get("clicked") or out.get("typed") or out.get("out") or "")[:160]
    return {k: r[k] for k in ("n", "what", "tool", "ok", "ms", "error", "pending_approval") if k in r} | \
           ({"summary": summary} if summary else {})


def _finish(rid: str, status: str, result: Any = None, error: str = "") -> None:
    payload = ""
    if result is not None:
        if isinstance(result, dict) and isinstance(result.get("steps"), list):
            result = dict(result, steps=[_compact_step(r) for r in result["steps"]])
        payload = _dump_small(result, 5000)
    store.execute("UPDATE agent_runs SET status=?, result=?, error=?, finished=? WHERE id=?",
                  (status, payload, error[:1000], time.time(), rid))
    ACTIVE.pop(rid, None)


async def _run_step(rid: str, step: dict, depth: int, allow: bool = False) -> dict:
    tool = step.get("tool", "shell")
    args = dict(step.get("args") or {})
    spec = TOOLS.get(tool)
    if not spec:
        return {"n": step["n"], "error": f"أداة غير معروفة: {tool}"}
    args.setdefault("run_id", rid)
    risk = spec["risk"]
    if tool == "shell" and not is_risky(args.get("cmd", "")):
        risk = "safe"
    if risk == "approval" and not allow and not int(store.get_setting("AUTO_APPROVE", "0")):
        aid = request_approval("agent", f"{step.get('what', '')} — {tool}",
                               {"run_id": rid, "step": step, "depth": depth})
        _event(rid, "approval", step["n"], tool, args, {"approval_id": aid, "what": step.get("what")}, 0, "waiting")
        return {"n": step["n"], "what": step.get("what"), "pending_approval": aid}
    t0 = time.time()
    try:
        out = await spec["fn"](**args)
        ms = int((time.time() - t0) * 1000)
        _event(rid, "tool", step["n"], tool, args, out, ms)
        return {"n": step["n"], "what": step.get("what"), "tool": tool, "ok": True, "ms": ms, "out": out}
    except Exception as e:  # noqa: BLE001
        ms = int((time.time() - t0) * 1000)
        _event(rid, "tool", step["n"], tool, args, {"error": str(e)[:400]}, ms, "error")
        return {"n": step["n"], "what": step.get("what"), "tool": tool, "ok": False, "error": str(e)[:400], "ms": ms}


async def _execute(rid: str, goal: str, p: dict, depth: int = 0, allow: bool = False) -> None:
    results: list[dict] = []
    try:
        groups: dict[str, list[dict]] = {}
        order: list[str] = []
        for s in p["steps"]:
            g = s.get("group") or f"_solo_{s['n']}"
            if g not in groups:
                groups[g] = []
                order.append(g)
            groups[g].append(s)
        for g in order:
            steps = groups[g]
            if len(steps) > 1:
                _event(rid, "parallel", steps[0]["n"], "", None, {"group": g, "count": len(steps)})
                results.extend(await asyncio.gather(*[_run_step(rid, s, depth, allow) for s in steps]))
            else:
                results.append(await _run_step(rid, steps[0], depth, allow))
        pending = [r for r in results if r.get("pending_approval")]
        status = "waiting_approval" if pending else "done"
        _finish(rid, status, {"steps": results, "pending": pending})
        if status == "done":
            store.remember("agent", f"{goal} → تم في {len(results)} خطوة")
            _maybe_skill(goal, p["steps"])
    except Exception as e:  # noqa: BLE001
        _event(rid, "error", 0, "", None, {"error": str(e)[:400]}, 0, "error")
        _finish(rid, "failed", {"steps": results}, str(e))


def _maybe_skill(goal: str, steps: list[dict]) -> None:
    """Save a successful plan as a reusable skill (deduplicated by name)."""
    name = goal[:60]
    exists = store.row_dicts("SELECT id FROM skills WHERE name=?", (name,))
    if exists:
        store.execute("UPDATE skills SET uses=uses+1 WHERE id=?", (exists[0]["id"],))
        return
    save_skill(name, "مهارة محفوظة من تشغيل ناجح", steps)


# --------------------------------------------------------------------------- approvals


def request_approval(kind: str, title: str, payload: dict) -> int:
    return store.execute("INSERT INTO approvals(ts,kind,title,payload) VALUES(?,?,?,?)",
                         (time.time(), kind, title, json.dumps(payload, ensure_ascii=False)))


def approvals(status: str = "pending") -> list[dict]:
    return store.row_dicts("SELECT * FROM approvals WHERE status=? ORDER BY id DESC LIMIT 50", (status,))


def approve(aid: int) -> dict:
    rows = store.row_dicts("SELECT * FROM approvals WHERE id=?", (aid,))
    if not rows:
        return {"error": "not found"}
    a = rows[0]
    payload = json.loads(a["payload"] or "{}")
    store.execute("UPDATE approvals SET status='approved' WHERE id=?", (aid,))
    if a["kind"] == "shell":
        return sh(payload.get("cmd", ""))
    if a["kind"] == "agent" and payload.get("run_id"):
        step = payload.get("step") or {}
        rid2 = "r" + uuid.uuid4().hex[:8]
        store.execute("INSERT INTO agent_runs(id,ts,goal,status,plan,parent,depth) VALUES(?,?,?,?,?,?,?)",
                      (rid2, time.time(), f"موافقة: {step.get('what', '')}", "running",
                       json.dumps({"steps": [step]}, ensure_ascii=False), payload["run_id"], 0))
        ACTIVE[rid2] = asyncio.create_task(_execute(rid2, "approved step", {"steps": [step]}, 0, True))
        return {"approved": True, "run": rid2}
    return {"approved": True, "payload": payload}


# --------------------------------------------------------------------------- skills


def save_skill(name: str, description: str, steps: list[dict]) -> int:
    return store.execute("INSERT INTO skills(ts,name,description,steps) VALUES(?,?,?,?)",
                         (time.time(), name, description, json.dumps(steps, ensure_ascii=False)))


def skills() -> list[dict]:
    return store.row_dicts("SELECT * FROM skills ORDER BY id DESC LIMIT 100")


def run_skill(sid: int, auto: bool = False) -> dict:
    rows = store.row_dicts("SELECT * FROM skills WHERE id=?", (sid,))
    if not rows:
        return {"error": "not found"}
    sk = rows[0]
    store.execute("UPDATE skills SET uses=uses+1 WHERE id=?", (sid,))
    rid = "r" + uuid.uuid4().hex[:8]
    steps = json.loads(sk["steps"] or "[]")
    store.execute("INSERT INTO agent_runs(id,ts,goal,status,plan,parent,depth) VALUES(?,?,?,?,?,?,?)",
                  (rid, time.time(), f"مهارة: {sk['name']}", "running",
                   json.dumps({"steps": steps}, ensure_ascii=False), "", 0))
    ACTIVE[rid] = asyncio.create_task(_execute(rid, sk["name"], {"steps": steps}))
    return {"run": rid}


# --------------------------------------------------------------------------- scheduler

_loop_task: asyncio.Task | None = None


def schedules() -> list[dict]:
    return store.row_dicts("SELECT * FROM schedule ORDER BY id DESC")


def add_schedule(name: str, every_min: int, task: str, channel: str = "local") -> int:
    return store.execute("INSERT INTO schedule(ts,name,every_min,task,channel) VALUES(?,?,?,?,?)",
                         (time.time(), name, max(5, int(every_min)), task, channel))


def toggle_schedule(sid: int, enabled: bool) -> None:
    store.execute("UPDATE schedule SET enabled=? WHERE id=?", (1 if enabled else 0, sid))


async def _scheduler_loop() -> None:
    while True:
        try:
            now = time.time()
            for s in store.row_dicts("SELECT * FROM schedule WHERE enabled=1"):
                if now - (s["last_run"] or 0) >= s["every_min"] * 60:
                    store.execute("UPDATE schedule SET last_run=? WHERE id=?", (now, s["id"]))
                    start_run(s["task"])
                    store.remember("schedule", f"تشغيل مجدول: {s['name']}")
        except Exception:  # noqa: BLE001
            pass
        await asyncio.sleep(60)


def start_scheduler() -> None:
    global _loop_task
    if _loop_task is None or _loop_task.done():
        _loop_task = asyncio.create_task(_scheduler_loop())


# --------------------------------------------------------------------------- monitor


def monitor() -> dict:
    st: dict[str, Any] = {}
    try:
        st["cpu_load"] = round(os.getloadavg()[0], 2)
        mem = {}
        for line in Path("/proc/meminfo").read_text().splitlines():
            k, v = line.split(":", 1)
            mem[k] = int(v.strip().split()[0])
        st["mem_used_pct"] = round(100 * (1 - mem["MemAvailable"] / mem["MemTotal"]), 1)
        total = sum(f.stat().st_size for f in store.DATA.rglob("*") if f.is_file())
        st["data_size"] = f"{total / 1048576:.1f} MB"
    except Exception:  # noqa: BLE001
        pass
    counts = {
        "runs": len(store.row_dicts("SELECT id FROM agent_runs")),
        "events": len(store.row_dicts("SELECT id FROM agent_events")),
        "skills": len(store.row_dicts("SELECT id FROM skills")),
        "memory": len(store.row_dicts("SELECT id FROM memory")),
        "schedules": len(store.row_dicts("SELECT id FROM schedule WHERE enabled=1")),
    }
    usage = store.row_dicts("SELECT tool,count(*) c FROM agent_events WHERE kind='tool' "
                            "GROUP BY tool ORDER BY c DESC LIMIT 8")
    return {"system": st, "counts": counts, "active": list(ACTIVE.keys()),
            "tools": [{"tool": k, "risk": v["risk"], "desc": v["desc"]} for k, v in TOOLS.items()],
            "tool_usage": usage, "runs": runs(10)}


def files_overview() -> list[dict]:
    out = []
    for p in sorted(store.OUT.glob("*"), key=lambda x: x.stat().st_mtime, reverse=True)[:30]:
        if p.is_dir():
            mp4 = p / f"{p.name}.mp4"
            if not mp4.exists():
                mp4 = next(p.glob("*.mp4"), None)
            out.append({"job": p.name, "video": f"/files/{p.name}/{mp4.name}" if mp4 else "",
                        "mtime": int(p.stat().st_mtime)})
    return out


def workspace_files(path: str = ".") -> list[dict]:
    base = _safe_path(path)
    rows = []
    for c in sorted(base.rglob("*"))[:120]:
        if c.is_file():
            rows.append({"path": str(c.relative_to(WORKSPACE)), "size": c.stat().st_size})
    return rows


async def run_task(task: str, auto: bool = False) -> dict:
    """Backward-compatible wrapper: run a goal and return the transcript."""
    rid = start_run(task)
    await ACTIVE[rid]
    return {"run": run_get(rid), "events": run_events(rid)}
