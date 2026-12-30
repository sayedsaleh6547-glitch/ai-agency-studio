"""Money factories: each one returns real files (video / audio / html / text), no promises."""
from __future__ import annotations

import asyncio
import hashlib
import html
import json
import random
import re
import time
import uuid
from pathlib import Path

from . import llm, media, store, tts, video, outreach

PALETTES = [
    ("#0E1116", "#D9A15B", "#F5EFE6"), ("#0B1B22", "#3FBFA8", "#EAF7F4"),
    ("#141021", "#C084FC", "#F6EEFF"), ("#101A12", "#8FD06A", "#F2FBEC"),
    ("#1A0F14", "#F0708A", "#FFF0F3"), ("#0F1424", "#6AA8FF", "#EDF3FF"),
]


def _dir(job_id: str | None = None) -> tuple[str, Path]:
    jid = job_id or f"f{uuid.uuid4().hex[:8]}"
    d = store.OUT / jid
    d.mkdir(parents=True, exist_ok=True)
    return jid, d


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:8]


# ---------------- 1. brand identity kit ----------------
def brand_kit(name: str, sector: str = "", city: str = "", dialect: str = "eg") -> dict:
    jid, d = _dir()
    seed = _hash(name + sector)
    rnd = random.Random(seed)
    bg, accent, light = rnd.choice(PALETTES)
    words = [w for w in re.split(r"\s+", name.strip()) if w]
    initials = "".join(w[0] for w in words[:2]) or name[:2]
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="600" height="600" viewBox="0 0 600 600">
<rect width="600" height="600" rx="120" fill="{bg}"/>
<circle cx="300" cy="300" r="196" fill="none" stroke="{accent}" stroke-width="10"/>
<circle cx="300" cy="300" r="150" fill="{accent}" opacity="0.12"/>
<text x="300" y="352" font-family="Cairo, sans-serif" font-size="150" font-weight="700"
 text-anchor="middle" fill="{light}">{html.escape(initials)}</text>
<rect x="210" y="412" width="180" height="10" rx="5" fill="{accent}"/>
</svg>"""
    (d / "logo.svg").write_text(svg, encoding="utf-8")
    tagline = {
        "restaurant": "طعم يفضل في الذاكرة", "clinic": "ثقة واطمئنان", "store": "جودة تستاهل",
        "realestate": "بيتك القادم", "cars": "أداء ورفاهية", "salon": "جمالك أولويتنا",
    }.get(sector, "شغل يستاهل")
    html_doc = f"""<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8">
<title>هوية {html.escape(name)}</title>
<style>body{{background:{bg};color:{light};font-family:Cairo,system-ui,sans-serif;padding:32px;max-width:900px;margin:auto}}
h1{{font-size:40px;margin:0}} .grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:16px;margin:24px 0}}
.card{{border:1px solid {accent}55;border-radius:18px;padding:18px;background:#ffffff0a}}
.sw{{height:80px;border-radius:14px;display:flex;align-items:flex-end;padding:8px;font-size:12px}}
ul{{line-height:1.9}}</style>
<h1>{html.escape(name)}</h1><p style="color:{accent};font-size:22px">{tagline}</p>
<div class="grid">
<div class="card"><div class="sw" style="background:{bg};color:{light}">BG {bg}</div></div>
<div class="card"><div class="sw" style="background:{accent}">Accent {accent}</div></div>
<div class="card"><div class="sw" style="background:{light};color:#000">Light {light}</div></div>
</div>
<div class="grid"><div class="card"><h3>الشعار</h3><img src="logo.svg" style="width:170px"></div>
<div class="card"><h3>الخطوط</h3><p>Cairo — للعناوين<br>Tajawal — للنصوص</p></div>
<div class="card"><h3>نبرة الصوت</h3><p>ودودة، واثقة، بلهجة {dialect}. جمل قصيرة.</p></div></div>
<div class="card"><h3>٣ كابشن جاهزين</h3><ul>
<li>{html.escape(name)} — {tagline}. اطلب دلوقتي.</li>
<li>جربت {html.escape(name)}؟ قول لنا رأيك 👇</li>
<li>عرض هذا الأسبوع في {html.escape(city or 'مدينتك')} — الكمية محدودة.</li></ul>
<h3>هاشتاجات</h3><p>{' '.join('#' + w for w in [name.replace(' ', ''), city or 'السوق', sector or 'جودة'])}</p></div>
"""
    (d / "brand.html").write_text(html_doc, encoding="utf-8")
    png = d / "logo.png"
    img = media.generate_art(name, 600, 600)
    from PIL import ImageDraw
    dr = ImageDraw.Draw(img)
    f = media.font(170, bold=True)
    dr.text((300, 300), initials, font=f, fill=(255, 255, 255), anchor="mm")
    img.save(png)
    return {"job": jid, "files": {"logo": f"/files/{jid}/logo.png", "svg": f"/files/{jid}/logo.svg",
                                  "sheet": f"/files/{jid}/brand.html"},
            "palette": [bg, accent, light], "tagline": tagline}


# ---------------- 2. exam generator ----------------
def exam(topic: str, n: int = 10, level: str = "متوسط", subject: str = "") -> dict:
    jid, d = _dir()
    n = max(3, min(int(n or 10), 30))
    prompt = (f"اكتب امتحان {subject or topic} لمستوى {level}، {n} سؤال. JSON فقط: "
              '{"title":"...","questions":[{"q":"...","options":["أ","ب","ج","د"],"answer":"أ","why":"شرح قصير"}]}')
    res = llm.complete_sync([{"role": "user", "content": prompt}], task="chat", tier="smart", max_tokens=2500)
    data = llm.parse_json(res["text"])
    if not isinstance(data, dict) or not data.get("questions"):
        data = {"title": f"امتحان {topic}", "questions": [
            {"q": f"اشرح مفهوم {topic} في سطرين.", "options": [], "answer": "إجابة مفتوحة", "why": ""},
            {"q": f"اذكر ٣ تطبيقات عملية لـ {topic}.", "options": [], "answer": "إجابة مفتوحة", "why": ""},
            {"q": f"ما أهم خطأ شائع في {topic}؟", "options": [], "answer": "إجابة مفتوحة", "why": ""},
        ] * max(1, n // 3), "provider": "local"}
    rows = []
    for i, q in enumerate(data["questions"][:n], 1):
        opts = q.get("options") or []
        rows.append(f"""<div class="q"><b>{i}. {html.escape(str(q.get('q','')))}</b>
{'<ol>' + ''.join(f'<li>{html.escape(str(o))}</li>' for o in opts) + '</ol>' if opts else ''}
<details><summary>الإجابة</summary><p>{html.escape(str(q.get('answer','')))} — {html.escape(str(q.get('why','')))}</p></details></div>""")
    doc = f"""<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8"><title>{html.escape(str(data.get('title','امتحان')))}</title>
<style>body{{font-family:Cairo,sans-serif;max-width:820px;margin:auto;padding:28px;background:#faf8f4;color:#1b1b1b}}
h1{{font-size:28px}} .q{{background:#fff;border-radius:14px;padding:16px;margin:12px 0;box-shadow:0 2px 10px #0001}}
details{{margin-top:8px;color:#066}} ol{{margin:8px 20px}}</style>
<h1>{html.escape(str(data.get('title', 'امتحان ' + topic)))}</h1>
<p>المستوى: {html.escape(level)} — عدد الأسئلة: {len(rows)}</p>{''.join(rows)}
<hr><small>تم التوليد بواسطة ميزان — {time.strftime('%Y-%m-%d')}</small></html>"""
    (d / "exam.html").write_text(doc, encoding="utf-8")
    (d / "exam.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"job": jid, "files": {"html": f"/files/{jid}/exam.html", "json": f"/files/{jid}/exam.json"},
            "count": len(rows), "provider": res.get("provider")}


# ---------------- 3. invoice chaser ----------------
def invoice_chaser(client: str, amount: float, days: int = 7, currency: str = "SAR",
                   dialect: str = "sa", note: str = "") -> dict:
    jid, d = _dir()
    amt = f"{amount:,.0f} {currency}"
    msgs = {
        "reminder": outreach.build_message(client, "general", "", dialect).split("\n\n")[0] +
        f"\n\nتذكير بسيط بخصوص فاتورة {amt} — إذا تم السداد، تجاهل الرسالة 🙏",
        "firm": f"أهلاً {client}،\nفاتورة {amt} متأخرة {max(15, days)} يوم. "
                f"نحتاج ترتيب السداد هذا الأسبوع{(' — ' + note) if note else ''}.\nشكرًا لتفهمك.",
        "final": f"{client}،\nفاتورة {amt} متأخرة {days + 15} يوم. "
                 "لو في أي ظرف، اقترح جدولة على دفعتين. غير كذا سيتم إيقاف الخدمة مؤقتًا.\nنقدّر تعاونك.",
    }
    doc = "<!doctype html><html lang='ar' dir='rtl'><meta charset='utf-8'>" \
          "<style>body{font-family:Cairo,sans-serif;max-width:760px;margin:auto;padding:24px;background:#0f1117;color:#eee}" \
          ".m{background:#1a1f2b;border-radius:14px;padding:16px;margin:14px 0;white-space:pre-wrap;line-height:1.8}" \
          "h2{color:#e0b070}</style>"
    doc += f"<h2>رسائل تحصيل — {html.escape(client)}</h2>"
    for k, v in msgs.items():
        doc += f"<div class='m'><b>{ {'reminder':'١ · تذكير','firm':'٢ · جاد','final':'٣ · نهائي'}[k] }</b>\n{html.escape(v)}</div>"
    doc += "</html>"
    (d / "messages.html").write_text(doc, encoding="utf-8")
    return {"job": jid, "files": {"html": f"/files/{jid}/messages.html"}, "messages": msgs}


# ---------------- 4. content calendar ----------------
def content_calendar(sector: str = "general", city: str = "", days: int = 30, dialect: str = "sa") -> dict:
    jid, d = _dir()
    hooks = {
        "restaurant": ["وراء الكواليس في المطبخ", "طبق اليوم", "رأي زبون", "عرض الغداء", "قصة الشيف"],
        "clinic": ["سؤال وجواب طبي", "قبل وبعد", "تعرف على الطبيب", "٥ نصائح", "حجز سريع"],
        "store": ["منتج الأسبوع", "طريقة الاستخدام", "تغليف الطلب", "عرض محدود", "تقييم عميل"],
        "realestate": ["جولة في العقار", "معلومة تمويل", "حي مميز", "قبل وبعد تشطيب", "سؤال للمشتري"],
        "cars": ["مواصفات", "تجربة قيادة", "صيانة", "مقارنة", "عرض تمويل"],
    }.get(sector, ["قصة العميل", "خلف الكواليس", "نصيحة", "عرض", "سؤال وجواب"])
    fmts = ["ريل ١٥ث", "ستوري", "كاروسيل", "بث قصير", "صورة + كابشن"]
    ctas = ["احجز الآن", "ابعت رسالة واتساب", "زر الموقع", "احفظ المنشور", "شارك صديق"]
    rows = []
    for i in range(max(7, min(days, 90))):
        rows.append({"day": i + 1, "hook": hooks[i % len(hooks)], "format": fmts[i % len(fmts)],
                     "cta": ctas[(i * 3) % len(ctas)], "city": city})
    csv = "اليوم,الفكرة,الفورمات,الدعوة,المدينة\n" + "\n".join(
        f'{r["day"]},"{r["hook"]}","{r["format"]}","{r["cta"]}","{r["city"]}"' for r in rows)
    (d / "calendar.csv").write_text("\ufeff" + csv, encoding="utf-8")
    doc = "<!doctype html><html lang='ar' dir='rtl'><meta charset='utf-8'><style>" \
          "body{font-family:Cairo,sans-serif;padding:24px;background:#0f1117;color:#eee;max-width:900px;margin:auto}" \
          "table{width:100%;border-collapse:collapse}td,th{padding:10px;border-bottom:1px solid #2a3140;text-align:right}" \
          "th{color:#e0b070}</style><h2>خطة محتوى " + str(len(rows)) + " يوم</h2><table><tr><th>اليوم</th><th>الفكرة</th><th>الفورمات</th><th>الدعوة</th></tr>"
    for r in rows:
        doc += f"<tr><td>{r['day']}</td><td>{html.escape(r['hook'])}</td><td>{html.escape(r['format'])}</td><td>{html.escape(r['cta'])}</td></tr>"
    doc += "</table></html>"
    (d / "calendar.html").write_text(doc, encoding="utf-8")
    return {"job": jid, "files": {"html": f"/files/{jid}/calendar.html", "csv": f"/files/{jid}/calendar.csv"},
            "days": len(rows)}


# ---------------- 5. whatsapp sales agent ----------------
def whatsapp_agent(business: str, products: str = "", tone: str = "ودود", phone: str = "") -> dict:
    jid, d = _dir()
    items = [x.strip() for x in re.split(r"[,،\n]", products) if x.strip()]
    rules = [
        "رد في أول ٥ ثواني دائمًا.",
        "اسأل سؤال واحد بس في كل رسالة.",
        "لو العميل سأل عن السعر، اعطي سعر + قيمة + عرض محدود.",
        "لو متردد، اعرض حجز/تجربة صغيرة.",
        "لو طلب شكوى، اعتذر وحدد وقت حل.",
        "اجمع الاسم + الطلب + الرقم قبل إنهاء المحادثة.",
    ]
    prompt = (f"اكتب برومبت نظام لوكيل مبيعات واتساب لمشروع «{business}» بنبرة {tone}.\n"
              f"المنتجات: {items or 'غير محددة'}\nشامل: سيناريو ترحيب، ٥ اعتراضات وردود، إغلاق.")
    res = llm.complete_sync([{"role": "user", "content": prompt}], task="chat", tier="smart", max_tokens=1200)
    doc = f"""<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8">
<style>body{{font-family:Cairo,sans-serif;max-width:800px;margin:auto;padding:24px;background:#0f1117;color:#eee;line-height:1.9}}
pre{{background:#1a1f2b;padding:16px;border-radius:12px;white-space:pre-wrap}}li{{margin:6px 0}}</style>
<h2>وكيل واتساب — {html.escape(business)}</h2>
<h3>قواعد الرد</h3><ul>{''.join(f'<li>{html.escape(r)}</li>' for r in rules)}</ul>
<h3>برومبت الوكيل</h3><pre>{html.escape(res['text'])}</pre>
<h3>المنتجات</h3><p>{html.escape(', '.join(items) or '—')}</p>
{'<p>رابط واتساب: ' + html.escape('https://wa.me/' + re.sub(r'\D', '', phone)) + '</p>' if phone else ''}
</html>"""
    (d / "whatsapp_agent.html").write_text(doc, encoding="utf-8")
    return {"job": jid, "files": {"html": f"/files/{jid}/whatsapp_agent.html"},
            "rules": rules, "prompt": res["text"], "provider": res.get("provider")}


# ---------------- 6. podcast factory ----------------
def podcast(topic: str, turns: int = 8) -> dict:
    jid, d = _dir()
    prompt = (f"اكتب حوار بودكاست عربي قصير عن «{topic}» بين مذيع (أ) وضيف (ب)، {turns} مداخلة. "
              'JSON فقط: {"title":"...","lines":[{"who":"أ","text":"..."}]}')
    res = llm.complete_sync([{"role": "user", "content": prompt}], task="chat", tier="smart", max_tokens=1800)
    data = llm.parse_json(res["text"])
    if not isinstance(data, dict) or not data.get("lines"):
        data = {"title": topic, "lines": [
            {"who": "أ", "text": f"أهلاً بيك. النهاردة هنتكلم عن {topic}."},
            {"who": "ب", "text": f"شكراً. {topic} موضوع مهم جدًا لصاحب أي مشروع صغير."},
            {"who": "أ", "text": "إيه أول خطوة عملية؟"},
            {"who": "ب", "text": "ابدأ بحاجة صغيرة، قيس النتيجة، وبعدها كبّر."},
            {"who": "أ", "text": "وفي الآخر؟"},
            {"who": "ب", "text": "التنفيذ أهم من الكمال. شكراً ليكم."},
        ], "provider": "local"}
    files = []
    for i, line in enumerate(data["lines"]):
        voice = "ar-EG-ShakirNeural" if line.get("who") == "أ" else "ar-EG-SalmaNeural"
        p = store.MEDIA / f"pod_{jid}_{i}.mp3"
        try:
            asyncio.run(tts.say(line.get("text", ""), str(p), voice))
            files.append(str(p))
        except Exception:
            continue
    if not files:
        raise RuntimeError("خدمة الصوت مشغولة دلوقتي — جرّب تاني بعد دقيقة")
    out = d / f"{jid}.mp3"
    lst = d / "list.txt"
    lst.write_text("\n".join(f"file '{Path(f).as_posix()}'" for f in files), encoding="utf-8")
    video._run(["-f", "concat", "-safe", "0", "-i", str(lst), "-c:a", "libmp3lame", "-b:a", "128k", str(out)])
    (d / "script.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"job": jid, "files": {"mp3": f"/files/{jid}/{jid}.mp3", "script": f"/files/{jid}/script.json"},
            "title": data.get("title", topic), "lines": len(data["lines"]),
            "duration": video.duration_of(str(out))}


# ---------------- 7. audiobook ----------------
def audiobook(text: str, title: str = "كتابي", voice: str = "ar-EG-SalmaNeural") -> dict:
    jid, d = _dir()
    chunks = [c.strip() for c in re.split(r"\n\s*\n", text) if len(c.strip()) > 20] or [text]
    chapters, files = [], []
    cur = ""
    for c in chunks:
        if len(cur) + len(c) > 1400 and cur:
            chapters.append(cur)
            cur = c
        else:
            cur = f"{cur}\n\n{c}".strip()
    if cur:
        chapters.append(cur)
    for i, ch in enumerate(chapters, 1):
        p = d / f"ch{i:02d}.mp3"
        asyncio.run(tts.say(ch, str(p), voice))
        files.append(str(p))
    out = d / f"{jid}.mp3"
    lst = d / "list.txt"
    lst.write_text("\n".join(f"file '{Path(f).as_posix()}'" for f in files), encoding="utf-8")
    video._run(["-f", "concat", "-safe", "0", "-i", str(lst), "-c:a", "libmp3lame", "-b:a", "128k", str(out)])
    return {"job": jid, "files": {"mp3": f"/files/{jid}/{jid}.mp3"}, "title": title,
            "chapters": len(chapters), "duration": video.duration_of(str(out))}


# ---------------- 8. kids story video ----------------
async def story_video(idea: str, hero: str = "أرنوب", dialect: str = "eg") -> dict:
    jid, d = _dir()
    store.job_new(jid, "story", idea)
    prompt = (f"اكتب قصة أطفال قصيرة ({hero}) باللهجة {dialect}، ٥ مشاهد. "
              'JSON فقط: {"title":"...","shots":[{"text":"نص على الشاشة","narration":"سرد","image_query":"english keywords"}]}')
    res = await llm.complete([{"role": "user", "content": prompt}], task="chat", tier="smart", max_tokens=1500)
    data = llm.parse_json(res["text"])
    if not isinstance(data, dict) or not data.get("shots"):
        data = {"title": idea, "shots": [
            {"text": f"{hero} بيصحى الصبح", "narration": f"في يوم جميل، {hero} صحي من النوم.", "image_query": "cute rabbit morning"},
            {"text": "لقى صديق جديد", "narration": "لقى صديق جديد في الحديقة.", "image_query": "rabbit friend park"},
            {"text": "اتعلم حاجة جديدة", "narration": "اتعلم إن المشاركة أحلى حاجة.", "image_query": "rabbit sharing food"},
            {"text": "نام مبسوط", "narration": "رجع بيته ونام وهو مبسوط.", "image_query": "rabbit sleeping cozy"},
        ], "provider": "local"}
    plan = {"title": data.get("title", idea), "aspect": "9:16", "style": "clean", "music": "warm", "shots": [
        {"index": i + 1, "kind": "story", "duration": 5, "subject": s.get("text", ""),
         "camera": "ثابتة", "lighting": "نهار ناعم", "image_query": s.get("image_query", "kids story"),
         "text": s.get("text", ""), "narration": s.get("narration", "")} for i, s in enumerate(data["shots"])]}
    (d / "story.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    res2 = await _render_plan(jid, plan, {"brand": hero, "dialect": dialect})
    res2["story"] = f"/files/{jid}/story.json"
    return res2


async def _render_plan(jid: str, plan: dict, opts: dict) -> dict:
    import types
    orig = video.shotlist

    def _fixed(*a, **k):
        return plan
    video.shotlist = _fixed
    try:
        return await video.render(jid, plan["title"], opts)
    finally:
        video.shotlist = orig


# ---------------- 9. virtual influencer / persona ----------------
def persona(name: str, niche: str = "مطاعم", city: str = "الرياض") -> dict:
    jid, d = _dir()
    pillars = [f"تجارب {niche} في {city}", "أسرار المهنة", "أسئلة المتابعين",
               "مقارنات صريحة", "نصائح شراء", "كواليس اليوم"]
    doc = f"""<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8">
<style>body{{font-family:Cairo,sans-serif;max-width:760px;margin:auto;padding:24px;background:#0b0e14;color:#eee;line-height:1.9}}
h1{{color:#e0b070}}li{{margin:6px 0}}</style>
<h1>{html.escape(name)}</h1><p>مؤثر افتراضي — {html.escape(niche)} — {html.escape(city)}</p>
<h3>النبذة</h3><p>أنا {html.escape(name)}، بجرب كل جديد في {html.escape(city)} وأقولك الصراحة بدون مجاملة.</p>
<h3>محاور المحتوى</h3><ul>{''.join(f'<li>{html.escape(p)}</li>' for p in pillars)}</ul>
<h3>٦ أفكار منشورات</h3><ul>{''.join(f'<li>{html.escape(p)} — {html.escape(name)}</li>' for p in pillars)}</ul>
<h3>جدول نشر</h3><p>٣ ريلات أسبوعيًا (سبت/اثنين/أربع) + ستوري يومي.</p></html>"""
    (d / "persona.html").write_text(doc, encoding="utf-8")
    return {"job": jid, "files": {"html": f"/files/{jid}/persona.html"}, "pillars": pillars}


# ---------------- 10. rights safety check ----------------
WD = r"\b(microsoft|apple|samsung|nike|adidas|netflix|disney|marvel|coca[- ]?cola|pepsi|apple\s*store|google)\b"
RISK = (r"(guaranteed|best\s*price|free\s*money|risk\s*free|100%\s*(safe|profit)|"
        r"مضمون|علاج\s*نهائي|شفاء\s*تام|أرخص\s*سعر|ارخص\s*سعر|ربح\s*مضمون|بدون\s*مخاطر|١٠٠\s*٪|100\s*٪|100%)")


def rights_check(text: str) -> dict:
    t = (text or "").lower()
    brands = sorted(set(re.findall(WD, t)))
    risky = sorted({(m[0] if isinstance(m, tuple) else m) for m in re.findall(RISK, t, re.I)})
    flags = []
    if brands:
        flags.append("علامات تجارية مذكورة: استخدم «متوافق مع» بدل اسم الماركة، أو احذف الاسم.")
    if risky:
        flags.append("وعود قوية/طبية: ممنوع في إعلانات الخليج. غيّرها لصيغة واقعية.")
    if "موسيقى" in t or "music" in t:
        flags.append("تأكد إن الموسيقى CC0 أو مرخّصة (استخدم مولّد الموسيقى الداخلي = آمن).")
    if not flags:
        flags.append("مفيش مخاطر واضحة. راجع حقوق الصور: صور ويكيميديا تحتاج ذكر المصدر لو CC-BY.")
    return {"ok": not brands and not risky, "brands": brands, "claims": risky, "flags": flags}


def money_ideas() -> list[dict]:
    return [
        {"id": "ugc", "name": "وكالة إعلانات UGC", "why": "أسرع دخل: فيديو ١٥ث لكل عميل", "factory": "story_video / video"},
        {"id": "dub", "name": "دبلجة ولهجات", "why": "فيديو واحد -> ٦ لغات", "factory": "video.dub_video"},
        {"id": "video", "name": "فيديوهات عقار/سيارة/مطعم", "why": "طلب ثابت في الخليج", "factory": "video.render"},
        {"id": "avatar", "name": "كورسات بأفاتار", "why": "دروس بصوت وشرائح", "factory": "story_video"},
        {"id": "wa", "name": "أتمتة متجر ووكيل واتساب", "why": "اشتراك شهري", "factory": "whatsapp_agent"},
        {"id": "story", "name": "قصص أطفال", "why": "محتوى بلا وجه", "factory": "story_video"},
        {"id": "persona", "name": "مؤثر افتراضي", "why": "حساب يكسب بدون ظهور", "factory": "persona"},
        {"id": "calendar", "name": "مصنع محتوى موسمي", "why": "باقات شهرية", "factory": "content_calendar"},
        {"id": "brand", "name": "هوية بصرية كاملة", "why": "شغل لمدة يوم مدفوع", "factory": "brand_kit"},
        {"id": "exam", "name": "مولّد امتحانات ومدرس", "why": "سوق تعليم كبير", "factory": "exam"},
        {"id": "podcast", "name": "مصنع بودكاست", "why": "صوت + سكربت", "factory": "podcast"},
        {"id": "audio", "name": "كتب صوتية عربية", "why": "محتوى طويل بجهد قليل", "factory": "audiobook"},
        {"id": "invoice", "name": "تحصيل فواتير", "why": "خدمة صغيرة بسعر ثابت", "factory": "invoice_chaser"},
        {"id": "memory", "name": "فيديو ذكريات العائلة", "why": "سعر عاطفي مرتفع", "factory": "slideshow"},
        {"id": "rights", "name": "فحص حقوق تجارية", "why": "خدمة استشارية", "factory": "rights_check"},
    ]


FACTORY_INDEX = {
    "brand_kit": brand_kit, "exam": exam, "invoice_chaser": invoice_chaser,
    "content_calendar": content_calendar, "whatsapp_agent": whatsapp_agent,
    "podcast": podcast, "audiobook": audiobook, "persona": persona,
    "story_video": story_video,
}
