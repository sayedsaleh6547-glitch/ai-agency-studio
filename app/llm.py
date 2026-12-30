"""Smart model routing: parallel race, fallback chain, response cache, local brain."""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time

import httpx

from . import store

SYSTEM_CORE = (
    "أنت «ميزان»، مساعد ذكي مصري بيشتغل مع صاحب بيزنس صغير في الخليج ومصر. "
    "بتكلم بالمصري البسيط، ردودك قصيرة ومحددة وعملية، بتحط خطوات قابلة للتنفيذ، "
    "وبتتكلم بأرقام وأمثلة. ممنوع أي حشو أو كلام فلسفي. لو الطلب ناقص، افترض أفضل افتراض وكمّل. "
    "الأسواق: السعودية، الإمارات، الكويت، قطر، مصر. اللهجات: مصري وخليجي وإنجليزي."
)

TASK_SYSTEM = {
    "chat": SYSTEM_CORE,
    "ad": SYSTEM_CORE + " مهمتك كتابة إعلانات فيديو قصيرة: هوك ٣ ثواني، مشكلة، حل، دعوة للطلب.",
    "shotlist": SYSTEM_CORE + " مهمتك إخراج: تقسيم الفيديو لمشاهد بكاميرا وإضاءة ونص شاشة وتعليق صوتي.",
    "outreach": SYSTEM_CORE + " مهمتك كتابة رسالة واتساب أولى قصيرة ومحترمة بلهجة العميل، بدون سبام.",
    "plan": SYSTEM_CORE + " مهمتك تحويل الطلب إلى خطة خطوات تنفيذية مرقمة.",
}

# provider -> (kind, model setter)
PROVIDERS = ("groq", "gemini", "openrouter", "cloudflare", "custom")


def _keys() -> dict:
    return {
        "groq": store.get_setting("GROQ_API_KEY"),
        "gemini": store.get_setting("GEMINI_API_KEY"),
        "openrouter": store.get_setting("OPENROUTER_API_KEY"),
        "cloudflare": store.get_setting("CLOUDFLARE_API_TOKEN"),
        "custom": store.get_setting("CUSTOM_API_KEY"),
    }


def provider_status() -> dict:
    k = _keys()
    return {
        "groq": bool(k["groq"]),
        "gemini": bool(k["gemini"]),
        "openrouter": bool(k["openrouter"]),
        "cloudflare": bool(k["cloudflare"]) and bool(store.get_setting("CLOUDFLARE_ACCOUNT_ID")),
        "custom": bool(k["custom"]) and bool(store.get_setting("CUSTOM_BASE_URL")),
    }


def _candidates(tier: str) -> list[tuple[str, str]]:
    st = provider_status()
    fast = store.get_setting("MODEL_FAST", "llama-3.1-8b-instant")
    smart = store.get_setting("MODEL_SMART", "llama-3.3-70b-versatile")
    gem = store.get_setting("GEMINI_MODEL", "gemini-2.0-flash")
    orm = store.get_setting("OPENROUTER_MODEL", "meta-llama/llama-3.3-70b-instruct:free")
    cfm = store.get_setting("CLOUDFLARE_MODEL", "@cf/meta/llama-3.1-8b-instruct")
    order = []
    if tier == "fast":
        order = [("groq", fast), ("gemini", gem), ("openrouter", orm), ("cloudflare", cfm), ("custom", "auto")]
    else:
        order = [("groq", smart), ("gemini", gem), ("openrouter", orm), ("cloudflare", cfm), ("custom", "auto")]
    return [(p, m) for p, m in order if st.get(p)]


async def _call_groq(key: str, model: str, messages: list, temperature: float, max_tokens: int) -> str:
    async with httpx.AsyncClient(timeout=45) as cl:
        r = await cl.post("https://api.groq.com/openai/v1/chat/completions",
                          headers={"Authorization": f"Bearer {key}"},
                          json={"model": model, "messages": messages,
                                "temperature": temperature, "max_tokens": max_tokens})
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]


async def _call_openrouter(key: str, model: str, messages: list, temperature: float, max_tokens: int) -> str:
    async with httpx.AsyncClient(timeout=60) as cl:
        r = await cl.post("https://openrouter.ai/api/v1/chat/completions",
                          headers={"Authorization": f"Bearer {key}", "HTTP-Referer": "https://mizan.studio",
                                   "X-Title": "Mizan Studio"},
                          json={"model": model, "messages": messages,
                                "temperature": temperature, "max_tokens": max_tokens})
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]


async def _call_gemini(key: str, model: str, messages: list, temperature: float, max_tokens: int) -> str:
    system = "\n".join(m["content"] for m in messages if m["role"] == "system")
    contents = [{"role": "user" if m["role"] == "user" else "model", "parts": [{"text": m["content"]}]}
                for m in messages if m["role"] != "system"]
    body = {"contents": contents, "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens}}
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    async with httpx.AsyncClient(timeout=60) as cl:
        r = await cl.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}",
                          json=body)
        r.raise_for_status()
        return r.json()["candidates"][0]["content"]["parts"][0]["text"]


async def _call_cloudflare(key: str, model: str, messages: list, temperature: float, max_tokens: int) -> str:
    acct = store.get_setting("CLOUDFLARE_ACCOUNT_ID")
    async with httpx.AsyncClient(timeout=60) as cl:
        r = await cl.post(f"https://api.cloudflare.com/client/v4/accounts/{acct}/ai/run/{model}",
                          headers={"Authorization": f"Bearer {key}"},
                          json={"messages": messages, "max_tokens": max_tokens, "temperature": temperature})
        r.raise_for_status()
        return r.json()["result"]["response"]


async def _call_custom(key: str, model: str, messages: list, temperature: float, max_tokens: int) -> str:
    base = store.get_setting("CUSTOM_BASE_URL").rstrip("/")
    async with httpx.AsyncClient(timeout=60) as cl:
        r = await cl.post(f"{base}/chat/completions",
                          headers={"Authorization": f"Bearer {key}"},
                          json={"model": model if model != "auto" else store.get_setting("MODEL_FAST"),
                                "messages": messages, "temperature": temperature, "max_tokens": max_tokens})
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]


CALLERS = {"groq": _call_groq, "gemini": _call_gemini, "openrouter": _call_openrouter,
           "cloudflare": _call_cloudflare, "custom": _call_custom}


def _cache_key(system: str, messages: list, tier: str, temperature: float) -> str:
    norm = " ".join((json.dumps(messages, ensure_ascii=False) + system + tier).split()).lower()
    return "llm:" + hashlib.sha256(norm.encode()).hexdigest()


async def complete(messages: list, task: str = "chat", tier: str = "fast",
                   temperature: float = 0.6, max_tokens: int = 900, use_cache: bool = True) -> dict:
    system = TASK_SYSTEM.get(task, SYSTEM_CORE)
    full = [{"role": "system", "content": system}] + messages
    ck = _cache_key(system, messages, tier, temperature)
    if use_cache:
        hit = store.cache_get(ck)
        if hit:
            return {**hit, "cached": True}
    cands = _candidates(tier)
    t0 = time.time()
    if not cands:
        text = local_answer(messages, task)
        res = {"text": text, "provider": "local", "model": "mizan-local", "ms": int((time.time() - t0) * 1000)}
        store.cache_set(ck, res, 300)
        return {**res, "cached": False}
    keys = _keys()
    tasks = []
    for p, m in cands[:3]:
        tasks.append(asyncio.create_task(CALLERS[p](keys[p], m, full, temperature, max_tokens)))
    try:
        pending = set(tasks)
        while pending:
            done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
            for d in done:
                try:
                    text = d.result()
                except Exception:
                    continue
                if text and text.strip():
                    idx = tasks.index(d)
                    p, m = cands[idx]
                    res = {"text": text.strip(), "provider": p, "model": m,
                           "ms": int((time.time() - t0) * 1000)}
                    if use_cache:
                        store.cache_set(ck, res, 3600)
                    return {**res, "cached": False}
        raise RuntimeError("all providers failed")
    except Exception:
        text = local_answer(messages, task)
        return {"text": text, "provider": "local", "model": "mizan-local",
                "ms": int((time.time() - t0) * 1000), "cached": False}
    finally:
        for t in tasks:
            if not t.done():
                t.cancel()


def complete_sync(messages: list, task: str = "chat", tier: str = "fast", **kw) -> dict:
    """Blocking helper that is safe to call from inside a running event loop."""
    def _work():
        return asyncio.run(complete(messages, task=task, tier=tier, **kw))
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return _work()
    import concurrent.futures
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
        return ex.submit(_work).result()


def parse_json(text: str):
    text = text.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    m = re.search(r"[\[{].*[\]}]", text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        try:
            return json.loads(m.group(0).replace("،", ",").replace("“", '"').replace("”", '"'))
        except Exception:
            return None


# ---------------- local brain (works with zero API keys) ----------------
_AD_HOOKS = [
    "لو لسه بتفكر… الناس اللي جربوك مش بيفكروا.",
    "٣ ثواني بس… وبعدها هتحب المكان.",
    "في {city}، في حاجة أحلى بكتير من اللي إنت شايفها.",
    "سؤال واحد: آخر مرة جربت {sector} حسّيت بفرق؟",
]
_AD_CTA = ["احجز دلوقتي، العرض لآخر الأسبوع.", "ابعت رسالة وخذ أول تجربة هدية.",
           "اضغط الرابط، والخصم في انتظارك."]


SECTOR_AR = {"مطعم": "مطاعم", "كافيه": "كافيهات", "عيادة": "عيادات", "أسنان": "عيادات أسنان",
             "متجر": "متاجر", "ملابس": "متاجر ملابس", "عقار": "عقارات", "شقة": "عقارات", "سيارة": "سيارات",
             "صالون": "صالونات", "جيم": "جيم", "مدرسة": "تعليم", "كورس": "تعليم", "فندق": "فنادق"}


def _sector_of(text: str) -> str:
    for k, v in SECTOR_AR.items():
        if k in text:
            return v
    return "مشروعك"


def local_answer(messages: list, task: str = "chat") -> str:
    last = ""
    for m in reversed(messages):
        if m.get("role") == "user":
            last = m.get("content", "")
            break
    q = last.lower()
    dialect = store.get_setting("DIALECT", "eg")
    if task == "shotlist":
        return json.dumps(_local_shotlist(last), ensure_ascii=False)
    if task == "outreach":
        from .outreach import build_message
        return build_message(business=last or "العميل", sector="general", city="", dialect=dialect)
    sector = _sector_of(last)
    if task == "ad" or any(w in q for w in ("اعلان", "إعلان", "برومو", "promo", "ريل", "reel", "كامبين")):
        return (f"**إعلان ١٥ ثانية — {sector}**\n\n"
                "**٠–٣ث (هوك):** «لو لسه بتفكر… في ناس جربت وقررت.»\n"
                "**٣–٧ث:** لقطة قريبة على أحلى تفصيلة عندك + نص على الشاشة: «الجودة تبان من أول نظرة»\n"
                "**٧–١١ث:** رأي عميل حقيقي (فيديو موبايل عمودي، ٣ ثواني).\n"
                "**١١–١٥ث:** العرض + «احجز دلوقتي» + رقم واتساب.\n\n"
                "**الصوت:** تعليق هادي بلهجة البلد، موسيقى خفيفة.\n"
                "**الخطوة الجاية:** افتح «استوديو الفيديو»، الصق الفكرة، واضغط أنتج — هيطلعلك MP4 جاهز.")
    if any(w in q for w in ("عميل", "عملاء", "lead", "leads", "زبون")):
        return ("روح لصفحة «العملاء» → اختار البلد والمدينة والمجال → ابحث.\n"
                "هتجيب أسماء حقيقية من الخريطة مع أرقام ومواقع ورسالة واتساب جاهزة بلهجة البلد.\n"
                "نصيحة: ابدأ بـ ٢٠ رسالة في اليوم، ورد على أي حد يرد في نفس الساعة.")
    if any(w in q for w in ("فيديو", "video", "أنتج", "انترج")) or task == "chat" and "فيديو" in last:
        return ("افتح «استوديو الفيديو» → اكتب جملة واحدة → اضغط «شوف خطة المشاهد» الأول.\n"
                "بعد كده «أنتج الفيديو»: هيعمل صوت عربي + مونتاج + موسيقى + ترجمة SRT، والملف ينزل على تليفونك.")
    if any(w in q for w in ("سعر", "بكام", "تكلفة", "price", "فلوس")):
        return ("كل حاجة هنا مجانية: الأدوات مفتوحة المصدر والاستضافة مجانية.\n"
                "لو عايز ذكاء أقوى، مفتاح Groq أو Google AI Studio مجاني بدون بطاقة بنك — ضيفه من الإعدادات.")
    if any(w in q for w in ("ازيك", "إزيك", "أهلا", "اهلا", "هاي", "hello", "hi ", "سلام", "صباح")):
        return ("أهلاً بيك 👋 أنا ميزان.\nأقدر أعمل لك: إعلان فيديو، قائمة عملاء حقيقية بلهجة بلدهم، هوية بصرية، "
                "امتحانات، بودكاست، وكيل واتساب، أو أنفّذ مهمة على السيرفر.\nاكتب طلبك أو اختار من القائمة تحت.")
    if any(w in q for w in ("بتعرف تعمل", "تقدر تعمل", "help", "مساعدة", "ممكن تعمل")):
        return ("أقدر أعمل: \n• فيديو إعلاني MP4 بصوت وترجمة\n• قائمة عملاء حقيقية + رسالة واتساب بلهجة البلد\n"
                "• هوية بصرية (شعار وألوان وكابشن)\n• خطة محتوى ٣٠ يوم\n• امتحانات وكتب صوتية وبودكاست\n"
                "• وكيل واتساب للمبيعات\n• تنفيذ أوامر ومهام على السيرفر\nقول بس اللي عايزه.")
    return (f"فهمت إنك بتسأل عن «{last[:60]}».\n"
            "أنا دلوقتي بالدماغ المحلي (بدون مفتاح AI) فمش هقدر أجاوب بدقة على كل حاجة.\n"
            "لكن الأدوات شغالة ١٠٠٪: صيّاد العملاء، استوديو الفيديو، المصانع، والوكيل.\n"
            "لو تضيف مفتاح Groq المجاني من الإعدادات هبقى أذكى بكتير.")


EN_HINT = {
    "مطعم": "restaurant food", "مشويات": "grilled meat", "كافيه": "coffee shop", "قهوة": "coffee cup",
    "حلوى": "dessert", "بيتزا": "pizza", "عيادة": "clinic", "أسنان": "dental clinic", "اسنان": "dental clinic",
    "تجميل": "beauty clinic", "متجر": "boutique store", "ملابس": "clothing store", "عطر": "perfume bottle",
    "عقار": "apartment building", "شقة": "apartment interior", "فيلا": "villa",
    "سيارة": "luxury car", "عربية": "car showroom", "صالون": "hair salon", "حلاق": "barber shop",
    "جيم": "gym fitness", "مدرسة": "school classroom", "كورس": "laptop online course",
    "فندق": "hotel room", "سفر": "travel destination", "توصيل": "delivery rider",
    "أطفال": "kids toys", "مكياج": "makeup", "ساعات": "watches store",
    "موبايل": "smartphone", "إلكترونيات": "electronics store", "بقالة": "grocery store",
}


def en_hint(idea: str) -> str:
    hits = [v for k, v in EN_HINT.items() if k in (idea or "")]
    latin = re.findall(r"[A-Za-z][A-Za-z ]{2,}", idea or "")
    return " ".join(hits[:2]) or (latin[0].strip() if latin else "business lifestyle")


def _local_shotlist(idea: str) -> dict:
    idea = (idea or "منتج").strip()
    hint = en_hint(idea)
    beats = [
        ("hook", "لقطة قريبة جدًا على التفاصيل اللي بتلفت النظر", "كاميرا ثابتة مع دفع بطيء للداخل",
         "ضوء دافئ جانبي", hint, "خليك واقف ٣ ثواني…", "خليك معايا تلات ثواني."),
        ("context", "لقطة واسعة للمكان أو المنتج في بيئته", "بانوراما أفقية بطيئة", "ضوء طبيعي ناعم",
         f"{hint} interior", idea, f"ده {idea}."),
        ("detail", "ماكرو على التفاصيل: خامة، لون، حركة", "دولي إن مع تركيز ضحل", "ضوء خلفي Rim light",
         f"{hint} close up", "التفاصيل هي الفرق", "كل تفصيلة معمولة بمزاج."),
        ("proof", "ناس بتستخدم المنتج وبتتبسم", "كاميرا محمولة باليد", "ضوء نهار منتشر",
         "happy customer portrait", "تجربة حقيقية", "والناس جربت وحبت."),
        ("cta", "لقطة ختامية نظيفة مع مساحة للنص", "كاميرا ثابتة", "إضاءة استوديو ناعمة",
         f"{hint} product", "احجز دلوقتي", "احجز دلوقتي وخد تجربتك."),
    ]
    shots = []
    for i, (kind, subject, camera, light, query, text, narration) in enumerate(beats, 1):
        shots.append({
            "index": i, "kind": kind, "duration": 5,
            "subject": f"{subject} — حول: {idea}",
            "camera": camera, "lighting": light, "image_query": query,
            "text": text, "narration": narration,
        })
    return {"title": idea, "aspect": "9:16", "style": "cinematic warm", "shots": shots}
