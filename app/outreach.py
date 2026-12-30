"""Lead scoring + personalized WhatsApp outreach in Gulf / Egyptian dialects."""
from __future__ import annotations

SECTORS = {
    "restaurant": {"label": "مطاعم", "osm": 'amenity~"restaurant|fast_food|cafe"',
                   "hook": "أكلاتكم شكلها يستاهل فيديو سينمائي",
                   "value": "فيديو ١٥ ثانية يخلي الزبون يحس بالطعم قبل ما يطلب"},
    "store": {"label": "متاجر", "osm": 'shop', "hook": "منتجاتكم تستاهل تظهر أحسن",
              "value": "فيديو إعلاني يوضح العرض ويوصّل للطلب على واتساب"},
    "clinic": {"label": "عيادات", "osm": 'amenity~"clinic|doctors|dentist"',
               "hook": "ثقة المريض بتبدأ من أول ٣ ثواني", "value": "فيديو تعريفي هادئ يوضح التخصص والأطباء"},
    "realestate": {"label": "عقارات", "osm": 'office=estate_agent',
                   "hook": "العقار بيتوقف على طريقة عرضه", "value": "جولة فيديو بالعقار مع موسيقى وترجمة"},
    "cars": {"label": "سيارات", "osm": 'shop~"car|car_repair|tyres"',
             "hook": "العربية بتبيع نفسها في فيديو", "value": "فيديو للعربية بتفاصيلها وسعرها"},
    "salon": {"label": "صالونات", "osm": 'shop~"beauty|hairdresser"',
              "hook": "قبل وبعد هو أقوى إعلان", "value": "فيديو قبل/بعد بجودة عالية"},
    "education": {"label": "تعليم", "osm": 'amenity~"school|college|language_school"',
                  "hook": "أولياء الأمور بيدوروا على دليل مش كلام", "value": "فيديو تعريفي بالمكان والنتائج"},
    "hotel": {"label": "فنادق", "osm": 'tourism~"hotel|guest_house"',
              "hook": "الغرفة اللي بتشوفها هي اللي بتحجزها", "value": "فيديو للغرف والخدمة"},
    "gym": {"label": "جيم ورياضة", "osm": 'leisure=fitness_centre',
            "hook": "النتيجة هي اللي بتجيب المشتركين", "value": "فيديو تحفيزي لنتائج المشتركين"},
    "general": {"label": "أنشطة عامة", "osm": 'name', "hook": "شغلكم محتاج يظهر أحسن",
                "value": "فيديو ١٥ ثانية احترافي"},
}

GREET = {
    "sa": "السلام عليكم ورحمة الله، {name} 🌿",
    "ae": "السلام عليكم، {name} 🌿",
    "kw": "السلام عليكم، {name} 🌿",
    "qa": "السلام عليكم، {name} 🌿",
    "eg": "أهلاً بيكم {name} 👋",
    "en": "Hello {name} 👋",
}

OPEN = {
    "sa": "شفت حسابكم وعجبني الشغل، بس حسيت إن {hook}.",
    "ae": "تابعت صفحتكم، الشغل حلو، بس {hook}.",
    "kw": "شفت شغلكم، حلو والله، بس {hook}.",
    "qa": "شفت حسابكم، يعطيكم العافية، بس {hook}.",
    "eg": "شفت صفحتكم وعجبني الشغل، بس حاسس إن {hook}.",
    "en": "I came across your page — the work is good, but {hook}.",
}

OFFER = {
    "sa": "أنا أعمل فيديوهات إعلانية قصيرة. أرسل لكم فيديو تجريبي ١٥ ثانية مجانًا، بدون أي التزام؟",
    "ae": "أنا أسوي إعلانات فيديو قصيرة. أطرش لكم فيديو تجريبي ١٥ ثانية مجانًا، بدون أي التزام؟",
    "kw": "أنا أسوي إعلانات فيديو قصيرة. أطرش لكم فيديو تجريبي ١٥ ثانية ببلاش، بدون أي التزام؟",
    "qa": "أنا أسوي إعلانات فيديو قصيرة. أطرش لكم فيديو تجريبي ١٥ ثانية مجانًا، بدون أي التزام؟",
    "eg": "أنا بعمل فيديوهات إعلانية قصيرة. أبعتلوكم فيديو تجريبي ١٥ ثانية مجاناً، من غير أي التزام؟",
    "en": "I make short video ads. Shall I send a free 15-second sample first — no commitment?",
}

CLOSE = {
    "sa": "لو ما يناسبكم، أعتذر على الإزعاج وما راح أكررها 🙏",
    "ae": "لو ما يناسبكم، أعتذر على الإزعاج وما بكررها 🙏",
    "kw": "لو ما يناسبكم، آسف على الإزعاج وما أكررها 🙏",
    "qa": "لو ما يناسبكم، أعتذر على الإزعاج وما بكررها 🙏",
    "eg": "لو مش مناسب، آسف على الإزعاج ومش هكررها 🙏",
    "en": "If it's not relevant, apologies — I won't message again 🙏",
}

COUNTRY_DIALECT = {"SA": "sa", "AE": "ae", "KW": "kw", "QA": "qa", "EG": "eg",
                   "OM": "sa", "BH": "sa", "JO": "eg", "MA": "eg", "DZ": "eg", "TN": "eg",
                   "IQ": "sa", "YE": "sa", "SD": "eg", "LY": "eg", "LB": "eg", "PS": "eg"}


def dialect_for(country: str, city: str = "") -> str:
    return COUNTRY_DIALECT.get((country or "").upper(), "sa")


def build_message(business: str, sector: str = "general", city: str = "",
                  dialect: str = "eg", value: str | None = None) -> str:
    s = SECTORS.get(sector, SECTORS["general"])
    d = dialect if dialect in GREET else "sa"
    name = business or ("شغلكم" if d != "en" else "there")
    hook = s["hook"]
    if city:
        hook = f"{hook} في {city}"
    parts = [
        GREET[d].format(name=name),
        OPEN[d].format(hook=hook),
        OFFER[d],
        CLOSE[d],
    ]
    return "\n\n".join(parts)


def sample_script(sector: str, business: str, city: str = "", dialect: str = "eg") -> str:
    s = SECTORS.get(sector, SECTORS["general"])
    lines = {
        "eg": [f"لقطة ١ (٣ث): {business} — {s['hook']}",
               f"لقطة ٢ (٤ث): {s['value']}",
               f"لقطة ٣ (٤ث): تجربة حقيقية لعميل من {city or 'المنطقة'}",
               "لقطة ٤ (٤ث): العرض + رقم واتساب + «احجز دلوقتي»"],
        "sa": [f"مشهد ١ (٣ث): {business} — {s['hook']}",
               f"مشهد ٢ (٤ث): {s['value']}",
               f"مشهد ٣ (٤ث): تجربة عميل من {city or 'المنطقة'}",
               "مشهد ٤ (٤ث): العرض + واتساب + «احجز الآن»"],
    }
    return "\n".join(lines.get(dialect, lines["eg"]))


def score_lead(row: dict) -> tuple[int, str]:
    """0-100 readiness score: contactable + active on social + likely to need video."""
    score, why = 26, []
    if row.get("phone"):
        score += 17
        why.append("رقم متاح")
    if row.get("instagram"):
        score += 13
        why.append("إنستجرام نشط")
    if row.get("facebook"):
        score += 7
        why.append("فيسبوك")
    if row.get("website"):
        score += 6
        why.append("موقع")
    else:
        score += 9
        why.append("بدون موقع = محتاج فيديو أكتر")
    if row.get("address"):
        score += 4
        why.append("عنوان واضح")
    return min(score, 92), " • ".join(why)


def wa_link(phone: str, text: str) -> str:
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    from urllib.parse import quote
    if not digits:
        return ""
    return f"https://wa.me/{digits}?text={quote(text)}"
