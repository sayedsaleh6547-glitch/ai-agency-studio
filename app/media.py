"""Free media: Wikimedia Commons images + procedural cinematic art."""
from __future__ import annotations

import hashlib
import io
import math
import random

import time

import httpx
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageStat

from . import store

UA = "MizanStudio/1.0 (free video studio; contact via github)"
FONT = store.ROOT / "assets" / "fonts" / "Cairo.ttf"


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    f = ImageFont.truetype(str(FONT), size)
    try:
        f.set_variation_by_name("Bold" if bold else "Regular")
    except Exception:
        pass
    return f


def _key(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:20]


def search_images(query: str, n: int = 6) -> list[dict]:
    """Free image sources in order of relevance: Pexels -> Pixabay -> Wikimedia -> Picsum."""
    ck = f"img2:{query}:{n}"
    cached = store.cache_get(ck)
    if cached is not None:
        return cached
    out: list[dict] = []
    for fn in (_pexels, _pixabay, _wikimedia, _picsum):
        if len(out) >= n:
            break
        try:
            out += fn(query, n - len(out))
        except Exception:
            continue
    if out:
        store.cache_set(ck, out, 86400)
    return out


def _pexels(query: str, n: int) -> list[dict]:
    key = store.get_setting("PEXELS_API_KEY")
    if not key:
        return []
    r = httpx.get("https://api.pexels.com/v1/search",
                  params={"query": query, "per_page": min(n, 15), "orientation": "portrait"},
                  headers={"Authorization": key}, timeout=25)
    if r.status_code != 200:
        return []
    return [{"url": p["src"]["large2x"], "title": (p.get("alt") or query)[:70],
             "license": "Pexels", "credit": p.get("photographer", "")[:60]}
            for p in r.json().get("photos", [])][:n]


def _pixabay(query: str, n: int) -> list[dict]:
    key = store.get_setting("PIXABAY_API_KEY")
    if not key:
        return []
    r = httpx.get("https://pixabay.com/api/",
                  params={"key": key, "q": query, "image_type": "photo", "orientation": "vertical",
                          "per_page": min(max(n, 3), 20), "safesearch": "true"},
                  headers={"User-Agent": UA}, timeout=25)
    if r.status_code != 200:
        return []
    return [{"url": h["largeImageURL"], "title": (h.get("tags") or query)[:70],
             "license": "Pixabay", "credit": h.get("user", "")[:60]}
            for h in r.json().get("hits", [])][:n]


def _wikimedia(query: str, n: int) -> list[dict]:
    params = {
        "action": "query", "format": "json", "generator": "search",
        "gsrsearch": query, "gsrnamespace": 6, "gsrlimit": n,
        "prop": "imageinfo", "iiprop": "url|extmetadata|mime", "iiurlwidth": 1280,
    }
    BAD = ("logo", "font", "typeface", "letter", "diagram", "map", "icon", "coat of arms", "seal",
           "screenshot", "chart", "graph", "sign", "poster", "book", "page", "drawing", "engraving",
           "cartoon", "clipart", "svg", "emblem", "stamp", "coin", "banknote", "ticket")
    pages: dict = {}
    for attempt in range(2):
        try:
            r = httpx.get("https://commons.wikimedia.org/w/api.php", params=params,
                          headers={"User-Agent": UA}, timeout=25)
            data = r.json()
            pages = (data.get("query") or {}).get("pages") or {}
            if pages:
                break
            time.sleep(1.2)
        except Exception:
            time.sleep(1.0)
    out = []
    for p in pages.values():
        title_l = (p.get("title", "") or "").lower()
        if any(b in title_l for b in BAD):
            continue
        info = (p.get("imageinfo") or [{}])[0]
        url = info.get("thumburl") or info.get("url")
        if not url or not str(info.get("mime", "")).startswith("image/"):
            continue
        meta = info.get("extmetadata") or {}
        out.append({"url": url.split("?")[0], "title": p.get("title", ""),
                    "license": (meta.get("LicenseShortName") or {}).get("value", "CC"),
                    "credit": (meta.get("Artist") or {}).get("value", "")[:80]})
    return out[:n]


def _picsum(query: str, n: int) -> list[dict]:
    seed = _key(query)
    return [{"url": f"https://picsum.photos/seed/{seed}{i}/1080/1920", "title": query,
             "license": "Picsum/Unsplash", "credit": ""} for i in range(min(n, 2))]


def fetch_image(url: str) -> Image.Image | None:
    k = _key(url)
    path = store.MEDIA / f"{k}.jpg"
    if path.exists():
        try:
            return Image.open(path).convert("RGB")
        except Exception:
            pass
    try:
        r = httpx.get(url, headers={"User-Agent": UA}, timeout=45, follow_redirects=True)
        r.raise_for_status()
        img = Image.open(io.BytesIO(r.content)).convert("RGB")
        if min(img.size) < 400:
            return None
        small = img.resize((64, 64))
        st = ImageStat.Stat(small.convert("L"))
        if st.stddev[0] < 22:
            return None
        img.save(path, quality=90)
        return img
    except Exception:
        return None


PALETTES = [
    [(14, 16, 24), (58, 34, 24), (214, 154, 78)],
    [(9, 18, 26), (18, 52, 64), (120, 210, 200)],
    [(22, 12, 28), (62, 26, 70), (232, 140, 180)],
    [(10, 20, 16), (26, 60, 44), (170, 220, 140)],
]


def generate_art(seed: str, w: int = 1080, h: int = 1920) -> Image.Image:
    """Premium abstract brand backdrop: mesh gradient + light beams + grain + frame."""
    rnd = random.Random(_key(seed))
    pal = rnd.choice(PALETTES)
    base = pal[0] if rnd.random() < 0.65 else pal[1]

    img = Image.new("RGB", (w, h), base)
    md = ImageDraw.Draw(img)
    for _ in range(rnd.randint(3, 5)):
        col = [
            tuple(min(255, int(c * rnd.uniform(0.5, 1.2))) for c in pal[rnd.choice([1, 2])]),
            tuple(min(255, int(c * rnd.uniform(0.3, 0.8))) for c in pal[0]),
        ][0]
        cx, cy = rnd.randint(-w // 4, w + w // 4), rnd.randint(-h // 6, h + h // 6)
        rx, ry = rnd.randint(w // 3, w), rnd.randint(h // 5, h // 2)
        md.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=col)
    img = img.filter(ImageFilter.GaussianBlur(int(w * 0.12)))

    beams = Image.new("RGB", (w, h), (0, 0, 0))
    bd = ImageDraw.Draw(beams)
    for _ in range(rnd.randint(2, 4)):
        x0 = rnd.randint(-w // 3, w)
        wdt = rnd.randint(w // 8, w // 3)
        bc = tuple(int(c * rnd.uniform(0.25, 0.6)) for c in pal[2])
        bd.polygon([(x0, -50), (x0 + wdt, -50), (x0 + wdt * 2, h + 50), (x0 + wdt // 2, h + 50)], fill=bc)
    beams = beams.filter(ImageFilter.GaussianBlur(int(w * 0.07)))
    img = Image.blend(img, Image.blend(img, beams, 0.5), 0.85)

    d = ImageDraw.Draw(img)
    y0 = int(h * rnd.uniform(0.60, 0.70))
    for yy in range(y0, h):
        t = (yy - y0) / max(1, h - y0)
        col = tuple(int(c * (0.55 - 0.35 * t)) for c in pal[1])
        d.line([(0, yy), (w, yy)], fill=col)
    accent = tuple(pal[2][i] if isinstance(pal[2], tuple) else int(pal[2][1:][i * 2:i * 2 + 2], 16) for i in range(3))
    d.line([(w * 0.1, y0), (w * 0.9, y0)], fill=accent, width=3)
    noise = Image.effect_noise((w // 3, h // 3), 20).convert("L").resize((w, h))
    img = Image.composite(img, Image.new("RGB", (w, h), (0, 0, 0)), noise.point(lambda v: 255))
    return img.filter(ImageFilter.GaussianBlur(0.3))


def cover(img: Image.Image, w: int, h: int) -> Image.Image:
    sw, sh = img.size
    scale = max(w / sw, h / sh)
    nw, nh = int(sw * scale + 0.5), int(sh * scale + 0.5)
    img = img.resize((nw, nh), Image.LANCZOS)
    left, top = (nw - w) // 2, int((nh - h) * 0.45)
    return img.crop((left, top, left + w, top + h))


def grade(img: Image.Image, warmth: int = 12, contrast: float = 1.08) -> Image.Image:
    from PIL import ImageEnhance
    img = ImageEnhance.Contrast(img).enhance(contrast)
    img = ImageEnhance.Color(img).enhance(1.06)
    r, g, b = img.split()
    r = r.point(lambda v: min(255, int(v + warmth)))
    b = b.point(lambda v: max(0, int(v - warmth * 0.7)))
    img = Image.merge("RGB", (r, g, b))
    vig = Image.new("L", img.size, 0)
    vd = ImageDraw.Draw(vig)
    w, h = img.size
    vd.ellipse([-w * 0.25, -h * 0.2, w * 1.25, h * 1.2], fill=255)
    vig = vig.filter(ImageFilter.GaussianBlur(120))
    black = Image.new("RGB", img.size, (0, 0, 0))
    return Image.composite(img, black, vig.point(lambda v: 235 + v // 8))


def wrap_rtl(draw: ImageDraw.ImageDraw, text: str, fnt, max_w: int) -> list[str]:
    lines, cur = [], ""
    for word in text.split():
        t = (cur + " " + word).strip()
        if draw.textlength(t, font=fnt, direction="rtl", language="ar") <= max_w or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def caption_png(text: str, brand: str, w: int = 1080, h: int = 1920, size: int = 74) -> str:
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    f = font(size, bold=True)
    lines = wrap_rtl(d, text, f, int(w * 0.84))
    lh = int(size * 1.42)
    total = lh * len(lines)
    y = int(h * 0.70) - total // 2
    top = y - int(size * 1.4)
    span = h - top
    for i in range(span):
        t = i / max(1, span)
        a = int(215 * min(1.0, t * 1.8))
        d.line([(0, top + i), (w, top + i)], fill=(0, 0, 0, max(0, a)))
    for ln in lines:
        for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2), (1, 1), (-1, -1)):
            d.text((w / 2 + dx, y + dy), ln, font=f, fill=(0, 0, 0, 185),
                   direction="rtl", language="ar", anchor="ma")
        d.text((w / 2, y), ln, font=f, fill=(255, 255, 255, 255),
               direction="rtl", language="ar", anchor="ma")
        y += lh
    if brand:
        fb = font(int(size * 0.5), bold=True)
        d.text((w / 2, h - 200), brand, font=fb, fill=(255, 205, 130, 240),
               direction="rtl", language="ar", anchor="ma")
    path = store.MEDIA / f"cap_{_key(text + brand + str(size))}.png"
    layer.save(path)
    return str(path)


def brand_frame(title: str, subtitle: str, w: int = 1080, h: int = 1920) -> str:
    img = generate_art(title, w, h)
    d = ImageDraw.Draw(img)
    f1 = font(88, bold=True)
    f2 = font(46)
    lines = wrap_rtl(d, title, f1, int(w * 0.82))
    y = int(h * 0.42) - len(lines) * 60
    for ln in lines:
        tw = d.textlength(ln, font=f1, direction="rtl", language="ar")
        d.text(((w + tw) / 2 - tw, y), ln, font=f1, fill=(255, 255, 255), direction="rtl", language="ar")
        y += 115
    if subtitle:
        tw = d.textlength(subtitle, font=f2, direction="rtl", language="ar")
        d.text(((w + tw) / 2 - tw, y + 20), subtitle, font=f2, fill=(255, 205, 130),
               direction="rtl", language="ar")
    path = store.MEDIA / f"brand_{_key(title + subtitle)}.jpg"
    img.save(path, quality=92)
    return str(path)
