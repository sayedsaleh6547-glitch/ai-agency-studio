"""Free text-to-speech with Microsoft Edge voices (no key, Arabic dialects + 12 languages)."""
from __future__ import annotations

import hashlib
import json

import edge_tts

from . import store

DIALECT_VOICES = {
    "eg": {"f": "ar-EG-SalmaNeural", "m": "ar-EG-ShakirNeural", "label": "مصري"},
    "sa": {"f": "ar-SA-ZariyahNeural", "m": "ar-SA-HamedNeural", "label": "سعودي"},
    "ae": {"f": "ar-AE-FatimaNeural", "m": "ar-AE-HamdanNeural", "label": "إماراتي"},
    "kw": {"f": "ar-KW-NouraNeural", "m": "ar-KW-FahedNeural", "label": "كويتي"},
    "qa": {"f": "ar-QA-AmalNeural", "m": "ar-QA-HamadNeural", "label": "قطري"},
    "en": {"f": "en-US-AvaMultilingualNeural", "m": "en-US-AndrewMultilingualNeural", "label": "إنجليزي"},
}

DUB_LANGS = {
    "ar-eg": ("ar-EG-SalmaNeural", "مصري"),
    "ar-sa": ("ar-SA-ZariyahNeural", "سعودي"),
    "ar-ae": ("ar-AE-FatimaNeural", "إماراتي"),
    "en": ("en-US-AvaMultilingualNeural", "إنجليزي"),
    "fr": ("fr-FR-DeniseNeural", "فرنسي"),
    "es": ("es-ES-ElviraNeural", "إسباني"),
    "tr": ("tr-TR-EmelNeural", "تركي"),
    "ur": ("ur-PK-UzmaNeural", "أردو"),
    "hi": ("hi-IN-SwaraNeural", "هندي"),
    "de": ("de-DE-KatjaNeural", "ألماني"),
    "ru": ("ru-RU-SvetlanaNeural", "روسي"),
    "id": ("id-ID-GadisNeural", "إندونيسي"),
    "zh": ("zh-CN-XiaoxiaoNeural", "صيني"),
    "pt": ("pt-BR-FranciscaNeural", "برتغالي"),
}


def pick_voice(value: str = "") -> str:
    v = value or store.get_setting("VIDEO_VOICE", "ar-EG-SalmaNeural")
    if v in DIALECT_VOICES:
        return DIALECT_VOICES[v]["f"]
    return v


FALLBACK = ["ar-EG-ShakirNeural", "ar-SA-ZariyahNeural", "ar-EG-SalmaNeural", "en-US-AvaMultilingualNeural"]


async def say(text: str, out_path: str, voice: str = "", rate: str = "+0%", pitch: str = "+0Hz") -> dict:
    """edge-tts with retries and voice fallback (service is free but occasionally drops)."""
    voice = pick_voice(voice)
    text = (text or "").strip() or "…"
    tried = [voice] + [v for v in FALLBACK if v != voice]
    last = None
    for v in tried[:3]:
        for attempt in range(2):
            try:
                c = edge_tts.Communicate(text, v, rate=rate, pitch=pitch)
                await c.save(out_path)
                if __import__("os").path.getsize(out_path) > 800:
                    return {"path": out_path, "voice": v, "chars": len(text)}
            except Exception as e:
                last = e
                await __import__("asyncio").sleep(1.2 + attempt)
    raise RuntimeError(f"tts failed: {last}")


async def voices() -> list[dict]:
    cached = store.cache_get("tts:voices")
    if cached:
        return cached
    try:
        allv = await edge_tts.list_voices()
    except Exception:
        allv = []
    out = [{"id": v["ShortName"], "gender": v.get("Gender", ""), "locale": v.get("Locale", "")}
           for v in allv if str(v.get("Locale", "")).startswith(("ar", "en"))]
    if out:
        store.cache_set("tts:voices", out, 86400)
    return out


def audio_key(text: str, voice: str) -> str:
    return hashlib.sha256((text + voice).encode()).hexdigest()[:20]


async def say_cached(text: str, out_dir, voice: str = "") -> str:
    voice = pick_voice(voice)
    path = store.MEDIA / f"tts_{audio_key(text, voice)}.mp3"
    if not path.exists() or path.stat().st_size < 1000:
        await say(text, str(path), voice)
    return str(path)


def dub_langs() -> list[dict]:
    return [{"code": k, "label": v[1], "voice": v[0]} for k, v in DUB_LANGS.items()]


def info() -> dict:
    return {"dialects": {k: v["label"] for k, v in DIALECT_VOICES.items()}, "dub": dub_langs()}


def _dump(o) -> str:
    return json.dumps(o, ensure_ascii=False)
