"""Cinematic video studio: AI director -> shots -> images -> Arabic voice -> ffmpeg -> QC."""
from __future__ import annotations

import asyncio
import json
import math
import os
import re
import subprocess
import time
import uuid
from pathlib import Path

import imageio_ffmpeg
from PIL import Image, ImageStat

from . import llm, media, store, tts

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()

ASPECTS = {"9:16": (720, 1280), "1:1": (1080, 1080), "16:9": (1280, 720)}
STYLE_HINT = {
    "cinematic": "سينمائي دافئ، تباين عالي، ضوء طبيعي",
    "luxury": "فخم، إضاءة ذهبية ناعمة، خلفيات داكنة",
    "neon": "نيون ليلي، ألوان قوية، انعكاسات",
    "clean": "نظيف ومشرق، أبيض وألوان هادئة، مناسب للعيادات",
    "ugc": "ستايل يوزر حقيقي، كاميرا موبايل، إضاءة نهار طبيعية",
}


def _run(args: list[str], timeout: int = 300) -> subprocess.CompletedProcess:
    return subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", *args],
                          capture_output=True, text=True, timeout=timeout)


def duration_of(path: str) -> float:
    p = subprocess.run([FFMPEG, "-i", path], capture_output=True, text=True)
    m = re.search(r"Duration: (\d+):(\d+):(\d+\.\d+)", p.stderr)
    if not m:
        return 0.0
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))


def brightness_of(path: str) -> float:
    tmp = store.MEDIA / f"probe_{uuid.uuid4().hex[:8]}.jpg"
    d = duration_of(path)
    _run(["-ss", str(max(0.2, d / 2)), "-i", path, "-frames:v", "1", str(tmp)])
    try:
        img = Image.open(tmp).convert("L")
        val = ImageStat.Stat(img).mean[0]
        tmp.unlink(missing_ok=True)
        return val
    except Exception:
        return 0.0


def loudness_of(path: str) -> float:
    p = subprocess.run([FFMPEG, "-hide_banner", "-i", path, "-af", "volumedetect", "-f", "null", "-"],
                       capture_output=True, text=True)
    m = re.search(r"mean_volume: (-?\d+\.?\d*) dB", p.stderr)
    return float(m.group(1)) if m else -99.0


# ---------------- director ----------------
def shotlist(idea: str, shots: int = 5, dialect: str = "eg", style: str = "cinematic",
             brand: str = "", aspect: str = "9:16") -> dict:
    shots = max(3, min(int(shots or 5), 10))
    sys = ""
    prompt = (
        f"اعمل قائمة مشاهد لفيديو إعلاني عن: «{idea}». عدد المشاهد {shots}. "
        f"الستايل: {style} ({STYLE_HINT.get(style, style)}). اللهجة: {dialect}. "
        f"ابعتها JSON فقط بالشكل: "
        '{"title":"...","logline":"...","palette":"...","music":"...","shots":['
        '{"index":1,"kind":"hook|context|detail|proof|testimonial|offer|cta","duration":5,'
        '"subject":"وصف اللقطة بصريًا","camera":"حركة الكاميرا","lighting":"الإضاءة",'
        '"image_query":"3-6 كلمات إنجليزية للبحث عن صورة مناسبة",'
        '"text":"نص قصير يظهر على الشاشة بالعربي (٤ كلمات كحد أقصى)",'
        '"narration":"جملة تعليق صوتي قصيرة بنفس اللهجة"}]}'
    )
    if brand:
        prompt += f" اسم البراند: {brand}."
    res = llm.complete_sync([{"role": "user", "content": prompt}], task="shotlist", tier="smart",
                            temperature=0.8, max_tokens=1600, use_cache=True)
    data = llm.parse_json(res["text"])
    if not isinstance(data, dict) or not data.get("shots"):
        data = llm._local_shotlist(idea)
        data["provider"] = "local"
    data.setdefault("title", idea)
    if len(str(data.get("title", ""))) > 70:
        data["title"] = idea
    data["aspect"] = aspect
    data["style"] = style
    data.setdefault("music", "ambient")
    for i, s in enumerate(data["shots"], 1):
        s["index"] = i
        s["duration"] = max(3, min(int(float(s.get("duration", 5) or 5)), 12))
        s.setdefault("image_query", idea)
        s.setdefault("text", "")
        s.setdefault("narration", "")
        s.setdefault("kind", "context")
    data["shots"] = data["shots"][:shots]
    data["director"] = {"provider": res.get("provider"), "model": res.get("model")}
    return data


# ---------------- rendering ----------------
def opts_get(key: str, default: str = "") -> str:
    try:
        return store.get_setting(key, default)
    except Exception:
        return default


def _frame(shot: dict, idx: int, w: int, h: int, brand: str, uploads: list[str]) -> str:
    img = None
    if idx < len(uploads):
        try:
            img = Image.open(uploads[idx]).convert("RGB")
        except Exception:
            img = None
    if img is None and str(opts_get("STOCK_IMAGES", "0")) == "1":
        base = (shot.get("image_query") or "").strip()
        words = base.split()
        tries = [base]
        if len(words) > 2:
            tries.append(" ".join(words[:2]))
        if len(words) > 1:
            tries.append(words[0])
        for q in tries:
            if not q:
                continue
            for cand in media.search_images(q, 5):
                img = media.fetch_image(cand["url"])
                if img:
                    break
            if img:
                break
    if img is None:
        img = media.generate_art((shot.get("subject") or "") + brand, w, h)
    img = media.cover(img, w, h)
    img = media.grade(img)
    cap = shot.get("text") or ""
    if cap:
        layer_path = media.caption_png(cap, brand, w, h, size=int(w * 0.075))
        layer = Image.open(layer_path).convert("RGBA")
        img = Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")
    out = store.MEDIA / f"f_{uuid.uuid4().hex[:10]}.jpg"
    img.save(out, quality=92)
    return str(out)


def _segment(img: str, audio: str | None, out: str, dur: float, w: int, h: int, mode: str = "in") -> bool:
    fps = 25
    frames = max(int(dur * fps), 25)
    if mode == "in":
        z = "zoom+0.0012"
    elif mode == "out":
        z = "if(lte(zoom,1.0),1.12,max(1.001,zoom-0.0012))"
    else:
        z = "1.04"
    vf = (f"scale={w*2}:{h*2}:force_original_aspect_ratio=increase,crop={w*2}:{h*2},"
          f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={w}x{h}:fps={fps},"
          "format=yuv420p")
    args = ["-loop", "1", "-i", img]
    if audio:
        args += ["-i", audio]
    args += ["-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p",
             "-t", f"{dur:.3f}"]
    if audio:
        args += ["-c:a", "aac", "-b:a", "128k", "-shortest"]
    args += [out]
    r = _run(args, timeout=240)
    return r.returncode == 0 and Path(out).exists() and Path(out).stat().st_size > 5000


def _bed(seconds: float, out: str, mood: str = "ambient") -> bool:
    chord = {"ambient": ["220", "277.18", "329.63"], "warm": ["196", "246.94", "293.66"],
             "energy": ["261.63", "329.63", "392"]}.get(mood, ["220", "277.18", "329.63"])
    expr = "+".join(f"0.055*sin(2*PI*{f}*t)" for f in chord)
    args = ["-f", "lavfi", "-i", f"aevalsrc={expr}:s=44100:d={seconds:.2f}",
            "-af", "tremolo=f=0.12:d=0.35,lowpass=f=1100,aecho=0.8:0.7:60:0.25,"
                   f"afade=t=in:d=2,afade=t=out:st={max(0, seconds-3):.2f}:d=3,volume=0.9",
            "-c:a", "aac", "-b:a", "96k", out]
    return _run(args, timeout=120).returncode == 0


def qc(path: str, min_dur: float = 1.0) -> dict:
    d = duration_of(path)
    b = brightness_of(path) if d else 0
    l = loudness_of(path)
    ok = d >= min_dur and 8 < b < 252 and l > -45
    return {"file": Path(path).name, "duration": round(d, 2), "brightness": round(b, 1),
            "loudness_db": l, "ok": ok}


def _srt(shots: list[dict], starts: list[float]) -> str:
    out, n = [], 1
    for s, t0 in zip(shots, starts):
        line = (s.get("narration") or s.get("text") or "").strip()
        if not line:
            continue
        t1 = t0 + max(1.5, float(s.get("duration", 5)) - 0.3)

        def ts(x):
            h, m, sec = int(x // 3600), int((x % 3600) // 60), x % 60
            return f"{h:02d}:{m:02d}:{sec:06.3f}".replace(".", ",")
        out.append(f"{n}\n{ts(t0)} --> {ts(t1)}\n{line}\n")
        n += 1
    return "\n".join(out)


async def render(job_id: str, idea: str, opts: dict) -> dict:
    t_start = time.time()
    aspect = opts.get("aspect", "9:16")
    w, h = ASPECTS.get(aspect, ASPECTS["9:16"])
    brand = opts.get("brand") or store.get_setting("BRAND_NAME", "ميزان")
    dialect = opts.get("dialect") or store.get_setting("DIALECT", "eg")
    voice = opts.get("voice") or tts.pick_voice(dialect)
    style = opts.get("style", "cinematic")
    n_shots = int(opts.get("shots") or store.get_setting("VIDEO_SHOTS", "5"))
    uploads = [u for u in (opts.get("uploads") or []) if os.path.exists(u)]
    if opts.get("use_stock"):
        store.set_setting("STOCK_IMAGES", "1")
    elif "use_stock" in opts:
        store.set_setting("STOCK_IMAGES", "0")
    music = opts.get("music", True)

    store.job_update(job_id, progress=5)
    loop = asyncio.get_running_loop()
    plan = await loop.run_in_executor(None, lambda: shotlist(idea, n_shots, dialect, style, brand, aspect))
    store.job_update(job_id, progress=12, result=json.dumps({"title": plan["title"]}, ensure_ascii=False))

    outdir = store.OUT / job_id
    outdir.mkdir(parents=True, exist_ok=True)
    segs, logs, starts, acc = [], [], [], 0.0
    shots = plan["shots"]
    for i, shot in enumerate(shots):
        dur_target = float(shot["duration"])
        audio = None
        if shot.get("narration"):
            try:
                audio = await tts.say_cached(shot["narration"], store.MEDIA, voice)
                ad = duration_of(audio)
                if ad > 0:
                    dur_target = max(2.5, min(ad + 0.5, 9))
            except Exception as e:
                logs.append(f"voice failed shot {i+1}: {e}")
        img = await loop.run_in_executor(None, lambda s=shot, i=i: _frame(s, i, w, h, brand, uploads))
        seg = str(outdir / f"seg_{i+1:02d}.mp4")
        ok = _segment(img, audio, seg, dur_target, w, h, mode="in" if i % 2 == 0 else "out")
        check = qc(seg) if ok else {"ok": False, "duration": 0}
        if not check["ok"]:
            logs.append(f"QC retry shot {i+1}: {check}")
            img2 = await loop.run_in_executor(None, lambda s=shot: _gen_art_path(s, w, h, brand))
            ok = _segment(img2, audio, seg, dur_target, w, h, mode="out")
            check = qc(seg) if ok else {"ok": False, "duration": 0}
        if not ok:
            logs.append(f"shot {i+1} failed")
            continue
        segs.append(seg)
        starts.append(acc)
        acc += check.get("duration", dur_target)
        logs.append(f"shot {i+1} ok {check.get('duration')}s")
        store.job_update(job_id, progress=12 + int(70 * (i + 1) / len(shots)))

    if not segs:
        raise RuntimeError("no shots rendered")

    final = str(outdir / f"{job_id}.mp4")
    await loop.run_in_executor(None, lambda: _assemble(segs, final, music, plan.get("music", "ambient"), outdir))
    store.job_update(job_id, progress=92)
    thumb = str(outdir / "thumb.jpg")
    _run(["-ss", "1", "-i", final, "-frames:v", "1", thumb])
    srt = _srt(shots, starts)
    (outdir / "subtitles.srt").write_text(srt, encoding="utf-8")
    (outdir / "shotlist.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    qc_all = qc(final)
    (outdir / "qc.json").write_text(json.dumps({"final": qc_all, "log": logs}, ensure_ascii=False, indent=2),
                                   encoding="utf-8")
    result = {
        "video": f"/files/{job_id}/{job_id}.mp4",
        "thumb": f"/files/{job_id}/thumb.jpg",
        "srt": f"/files/{job_id}/subtitles.srt",
        "shotlist": f"/files/{job_id}/shotlist.json",
        "qc": qc_all,
        "title": plan["title"],
        "director": plan.get("director"),
        "seconds": round(time.time() - t_start, 1),
        "log": logs,
    }
    store.job_update(job_id, progress=100, status="done", result=json.dumps(result, ensure_ascii=False))
    return result


def _gen_art_path(shot: dict, w: int, h: int, brand: str) -> str:
    img = media.generate_art((shot.get("subject") or "") + brand + str(time.time()), w, h)
    out = store.MEDIA / f"art_{uuid.uuid4().hex[:10]}.jpg"
    img.save(out, quality=92)
    return str(out)


def _assemble(segs: list[str], out: str, music: bool, mood: str, outdir: Path) -> None:
    total = sum(duration_of(s) for s in segs)
    if len(segs) == 1:
        base = segs[0]
        if music:
            bed = str(outdir / "bed.m4a")
            if _bed(total, bed, mood):
                _run(["-i", base, "-i", bed, "-filter_complex",
                      "[1:a]volume=0.16[m];[0:a][m]amix=inputs=2:duration=first:dropout_transition=0[a]",
                      "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
                      "-shortest", out])
                if Path(out).exists():
                    return
        _run(["-i", base, "-c", "copy", out])
        return
    # xfade chain for seamless joins
    args: list[str] = []
    for s in segs:
        args += ["-i", s]
    n = len(segs)
    durs = [duration_of(s) for s in segs]
    fade = 0.45
    fc = []
    prev = "[0:v]"
    offset = 0.0
    for i in range(1, n):
        offset += durs[i - 1] - fade
        lbl = f"[v{i}]"
        fc.append(f"{prev}[{i}:v]xfade=transition=fade:duration={fade}:offset={max(0.1, offset):.3f}{lbl}")
        prev = lbl
    aprev = "[0:a]"
    for i in range(1, n):
        lbl = f"[a{i}]"
        fc.append(f"{aprev}[{i}:a]acrossfade=d={fade}{lbl}")
        aprev = lbl
    graph = ";".join(fc) + f";{prev}format=yuv420p[vout];{aprev}anull[aout]"
    args += ["-filter_complex", graph, "-map", "[vout]", "-map", "[aout]",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-c:a", "aac", "-b:a", "160k"]
    tmp = str(outdir / "joined.mp4")
    r = _run(args + [tmp], timeout=600)
    joined = tmp if r.returncode == 0 and Path(tmp).exists() else None
    if not joined:
        # last-resort: concat demuxer
        lst = outdir / "list.txt"
        lst.write_text("\n".join(f"file '{Path(s).resolve()}'" for s in segs), encoding="utf-8")
        _run(["-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(outdir / "joined.mp4")])
        joined = str(outdir / "joined.mp4")
    if music:
        bed = str(outdir / "bed.m4a")
        if _bed(total, bed, mood):
            r2 = _run(["-i", joined, "-i", bed, "-filter_complex",
                       "[1:a]volume=0.16[m];[0:a][m]amix=inputs=2:duration=first:dropout_transition=0[a]",
                       "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
                       "-shortest", out])
            if r2.returncode == 0 and Path(out).exists():
                return
    _run(["-i", joined, "-c", "copy", out])


# ---------------- other video products ----------------
def slideshow(job_id: str, images: list[str], title: str, narration: str = "",
              voice: str = "", aspect: str = "9:16") -> dict:
    """Family memory / real-estate tour style: photos + Ken Burns + narration."""
    w, h = ASPECTS.get(aspect, ASPECTS["9:16"])
    outdir = store.OUT / job_id
    outdir.mkdir(parents=True, exist_ok=True)
    voice = tts.pick_voice(voice)
    audio = asyncio.run(tts.say_cached(narration, store.MEDIA, voice)) if narration else None
    total_audio = duration_of(audio) if audio else 0
    per = max(2.5, (total_audio / max(1, len(images))) if total_audio else 3.5)
    segs = []
    for i, p in enumerate(images):
        try:
            img = media.grade(media.cover(Image.open(p).convert("RGB"), w, h))
        except Exception:
            continue
        f = str(store.MEDIA / f"sl_{uuid.uuid4().hex[:8]}.jpg")
        img.save(f, quality=92)
        seg = str(outdir / f"sl_{i:02d}.mp4")
        if _segment(f, None, seg, per, w, h, mode="in" if i % 2 == 0 else "out"):
            segs.append(seg)
    if not segs:
        raise RuntimeError("no images")
    staged = str(outdir / "stage.mp4")
    _assemble(segs, staged, False, "warm", outdir)
    final = str(outdir / f"{job_id}.mp4")
    if audio:
        _run(["-i", staged, "-i", audio, "-map", "0:v", "-map", "1:a", "-c:v", "copy",
              "-c:a", "aac", "-b:a", "160k", "-shortest", final])
    else:
        _run(["-i", staged, "-c", "copy", final])
    thumb = str(outdir / "thumb.jpg")
    _run(["-ss", "1", "-i", final, "-frames:v", "1", thumb])
    res = {"video": f"/files/{job_id}/{job_id}.mp4", "thumb": f"/files/{job_id}/thumb.jpg",
           "qc": qc(final), "title": title, "shots": len(segs)}
    store.job_update(job_id, progress=100, status="done", result=json.dumps(res, ensure_ascii=False))
    return res


def dub_video(job_id: str, video_path: str, text: str, lang: str = "en", voice: str = "",
              keep_original: float = 0.08) -> dict:
    """Replace the voice track of any video with a new language (ducking the original)."""
    outdir = store.OUT / job_id
    outdir.mkdir(parents=True, exist_ok=True)
    v = DUB_VOICE.get(lang) or voice or "en-US-AvaMultilingualNeural"
    audio = asyncio.run(tts.say_cached(text, store.MEDIA, v))
    final = str(outdir / f"{job_id}.mp4")
    graph = (f"[0:a]volume={keep_original}[bg];[1:a]volume=1.0[fg];"
             "[bg][fg]amix=inputs=2:duration=longest:dropout_transition=2[a]")
    r = _run(["-i", video_path, "-i", audio, "-filter_complex", graph, "-map", "0:v", "-map", "[a]",
              "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-shortest", final])
    if r.returncode != 0:
        r = _run(["-i", video_path, "-i", audio, "-map", "0:v", "-map", "1:a", "-c:v", "copy",
                  "-c:a", "aac", "-shortest", final])
    res = {"video": f"/files/{job_id}/{job_id}.mp4", "lang": lang, "qc": qc(final)}
    store.job_update(job_id, progress=100, status="done", result=json.dumps(res, ensure_ascii=False))
    return res


DUB_VOICE = {
    "ar-eg": "ar-EG-SalmaNeural", "ar-sa": "ar-SA-ZariyahNeural", "ar-ae": "ar-AE-FatimaNeural",
    "en": "en-US-AvaMultilingualNeural", "fr": "fr-FR-DeniseNeural", "es": "es-ES-ElviraNeural",
    "tr": "tr-TR-EmelNeural", "ur": "ur-PK-UzmaNeural", "hi": "hi-IN-SwaraNeural",
    "de": "de-DE-KatjaNeural", "id": "id-ID-GadisNeural", "pt": "pt-BR-FranciscaNeural",
}
