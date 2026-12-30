# نشر مجاني بدون بطاقة بنك

## الخيار 1 — Hugging Face Spaces (الأسهل والأسرع)
1. اعمل حساب على huggingface.co (مجاني، بدون بطاقة).
2. New → **Space** → SDK: **Docker** → Blank.
3. من تبويب **Files** ارفع المشروع كامل (أو اربطه بمستودع GitHub من Settings).
4. انسخ `deploy/Dockerfile` إلى جذر الـ Space باسم `Dockerfile`.
5. الـ Space هيبني لوحده، ورابطك هيبقى:
   `https://<username>-<space-name>.hf.space`
6. من Settings → **Variables and secrets** ضيف مفاتيحك لو حبيت (GROQ_API_KEY …).

> ملاحظة: التخزين في HF Spaces مؤقت. اعمل نسخة احتياطية من الإعدادات → «تحميل نسخة ZIP» كل فترة.

## الخيار 2 — Render (خطة Free)
1. render.com → New → Web Service → اربط مستودع GitHub.
2. Build: `pip install -r requirements.txt`
3. Start: `python3 -m uvicorn app.main:app --host 0.0.0.0 --port $PORT`
4. أضف Disk بحجم 1GB على المسار `data` (عشان قاعدة البيانات والمخرجات تفضل).

## الخيار 3 — Koyeb / Fly.io (مجاني محدود)
نفس فكرة Docker: استخدم `deploy/Dockerfile` واضبط المنفذ على 7860.

## Cloudflare
- استخدم Cloudflare للدومين + الحماية (Proxy) + **Workers AI** كموديل مجاني (10k طلب/يوم).
- ربط Workers AI: الإعدادات → Cloudflare Account ID + API Token → النظام يستخدمه تلقائيًا.

