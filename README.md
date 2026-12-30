# ميزان ستوديو (Mizan Studio) — Mizan Studio

مساعد بيزنس عربي كامل، مجاني 100%، بيشتغل من الموبايل: شات صوت وكتابة، صيّاد عملاء حقيقيين،
استوديو فيديو سينمائي، وكيل بينفّذ أوامر، و15 مصنع يطلعوا شغل تبيعه.

**النسخة الشغالة دلوقتي:** https://work-1-ntopfltmnnzermya.prod-runtime.all-hands.dev
**كود المشروع (تحميل مجاني):** https://github.com/sayedsaleh6547-glitch/ai-agency-studio

---

## اللي بيشتغل فعلاً الآن

| الصفحة | بتعمل إيه | المخرج |
|---|---|---|
| الشات | كلام أو كتابة بلهجة مصرية، رد صوتي | نص + MP3 |
| صيّاد العملاء | أسماء وأرقام ومواقع حقيقية من خريطة OpenStreetMap لخليج ومصر، بدرجة جاهزية ورسالة واتساب بلهجة البلد | جدول + CSV + رابط واتساب |
| استوديو الفيديو | جملة واحدة → خطة مشاهد (كاميرا/إضاءة/نص/تعليق) → صور → صوت عربي → مونتاج وموسيقى وترجمة وفحص جودة | MP4 عمودي + SRT + JSON |
| الوكيل العام | أوامر شل، مهام بالعربي، مهارات محفوظة، جدولة، وموافقة قبل أي أمر خطير | مخرجات حقيقية على السيرفر |
| المصانع | هوية بصرية، امتحان، خطة محتوى، وكيل واتساب، بودكاست، كتاب صوتي، قصة أطفال، مؤثر افتراضي، تحصيل فواتير | HTML / CSV / MP3 / MP4 |
| العملاء | عملاء وفواتير ومراحل | قاعدة بيانات + تصدير نسخة |
| الإعدادات | مفاتيح مجانية، فحص حقوق، نسخة احتياطية، تحميل الكود | — |

## التشغيل عندك (أي مكان فيه Python)
```bash
pip install -r requirements.txt
python3 -m uvicorn app.main:app --host 0.0.0.0 --port 12000
```
افتح `http://localhost:12000`.

## نشر مجاني على السحابة (بدون بطاقة بنك)
1. **Hugging Face Spaces** (الأسهل): اعمل Space نوعه Docker، ارفع المشروع، استخدم `deploy/Dockerfile`.
2. **Render**: New → Web Service → اربط المستودع، والملف `deploy/render.yaml` فيه الإعدادات.
3. **Cloudflare**: مناسب للدومين والحماية (DNS/Proxy) + Workers AI كموديل مجاني، لكن الاستضافة نفسها
   محتاجة خطة مدفوعة لتشغيل Python — استخدم HF Spaces أو Render للاستضافة، وCloudflare للدومين والـ AI.

## مفاتيح مجانية (اختيارية — كل حاجة شغالة بدونها)
- **Groq** — console.groq.com (أسرع رد، مجاني)
- **Google AI Studio** — aistudio.google.com (Gemini مجاني)
- **OpenRouter** — openrouter.ai (موديلات :free)
- **Cloudflare Workers AI** — لوحة Cloudflare → Workers AI → API Token
- **Pexels / Pixabay** — صور احترافية مجانية للفيديو

ضيفهم من صفحة **الإعدادات**. لو مضفتهمش، النظام يشتغل بـ«دماغ محلي» + أدوات كاملة.

## أوامر التشغيل السريعة
```bash
# بحث عملاء من التيرمنال
curl -X POST localhost:12000/api/leads/search -H 'Content-Type: application/json' \
  -d '{"country":"AE","city":"Dubai","sector":"restaurant","limit":20}'

# إنتاج فيديو
curl -X POST localhost:12000/api/video/render -H 'Content-Type: application/json' \
  -d '{"idea":"مطعم مشويات فاخر في الرياض","shots":5,"brand":"مشاوي البيت","dialect":"sa"}'
```

## البنية
```
app/        منطق الباك-إند (FastAPI + SQLite)
web/        الواجهة (HTML/CSS/JS بدون framework)
assets/     خط Cairo
data/       قاعدة البيانات والمخرجات (مش بيتحفظ في git)
deploy/     Dockerfile + إعدادات استضافة مجانية
tools/      سكربتات مساعدة (snapshot للعملاء)
DECISIONS.md  ذاكرة القرارات والتفضيلات
AGENTS.md     دليل للوكلاء اللي هيشتغلوا على الكود
```

## ترخيص
MIT — استخدمه وبيعه وطوّره بحرية.

---

## ملاحظة عن المستودع
- النسخة الأساسية هي تطبيق **ميزان ستوديو** (`app/` + `web/`) بالوكيل العام.
- بايبلاين الفيديو القديم محفوظ زي ما هو في `studio/` و`jobs/` و`videos/` و`.github/workflows/`
  وتوثيقه في [`docs/legacy-video-pipeline.md`](docs/legacy-video-pipeline.md).
- المفاتيح: انسخ `.env.example` إلى `.env` واملأ اللي عندك. مفيش أي سر داخل المستودع.
