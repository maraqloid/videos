"""Maraqloid video engine: JSON spec -> 1080x1920 30fps mp4 with Azerbaijani voice + captions.
Usage: python3 engine.py spec.json out.mp4
       python3 engine.py preview spec.json out.mp4   (no voice, for checking visuals / 3D)
spec = {"title": "...", "palette": [[r,g,b],[r,g,b]],
        "scenes": [{"text": "Sentence spoken + captioned", "emoji": ["🐙","❤️"], "big": "3 ÜRƏK",
                    "palette": optional override}], "outro": "Abunə ol!"}
"""
import time, json, sys, os, math, random, subprocess, wave, re, hashlib
import numpy as np
import cv2
from PIL import Image, ImageDraw, ImageFont, ImageFilter

W, H, FPS = 1080, 1920, 30
F_BOLD = "/usr/share/fonts/opentype/inter/InterDisplay-Black.otf"
F_SEMI = "/usr/share/fonts/opentype/inter/InterDisplay-Bold.otf"
F_EMOJI = "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf"
for f in ["/usr/share/fonts/opentype/inter/InterDisplay-Black.otf"]:
    if not os.path.exists(f):
        F_BOLD = F_SEMI = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
SR = 24000
_font_cache = {}

def font(path, size):
    k = (path, size)
    if k not in _font_cache:
        _font_cache[k] = ImageFont.truetype(path, size)
    return _font_cache[k]

_emoji_cache = {}
_svg_sprite = None

def _load_svg_sprite():
    """Vector Noto emoji (MIT, @svgmoji/noto). Downloaded once via npm into ~/.cache."""
    global _svg_sprite
    if _svg_sprite is not None:
        return _svg_sprite
    _svg_sprite = {}
    cache = os.path.expanduser("~/.cache/maraqloid/noto-sprite.svg")
    try:
        if not os.path.exists(cache):
            import tempfile, tarfile, glob
            os.makedirs(os.path.dirname(cache), exist_ok=True)
            td = tempfile.mkdtemp()
            subprocess.run(["npm", "pack", "@svgmoji/noto@3.2.0", "-q"], cwd=td, check=True, capture_output=True)
            tgz = glob.glob(os.path.join(td, "*.tgz"))[0]
            with tarfile.open(tgz) as tf:
                data = tf.extractfile("package/sprites/all.svg").read()
            open(cache, "wb").write(data)
        txt = open(cache, encoding="utf-8").read()
        for m in re.finditer(r'<svg [^>]*?\bid="([0-9A-F]{2,}(?:-[0-9A-F]+)*)"', txt):
            st = m.start()
            en = txt.find("</svg>", st)
            # nested <svg> never occurs inside an emoji entry; take up to its closing tag
            _svg_sprite[m.group(1)] = txt[st:en + 6]
    except Exception as e:
        print("vector emoji unavailable, falling back to bitmap:", e, file=sys.stderr)
    return _svg_sprite

def _emoji_svg_png(ch, px):
    sp = _load_svg_sprite()
    if not sp:
        return None
    cps = [f"{ord(c):04X}" for c in ch]
    keys = ["-".join(cps), "-".join(c for c in cps if c != "FE0F")]
    keys.append(keys[1] + "-FE0F")
    svg = next((sp[k] for k in keys if k in sp), None)
    if svg is None:
        return None
    import cairosvg, io
    svg = svg.replace("<svg ", '<svg xmlns:xlink="http://www.w3.org/1999/xlink" ', 1) if "xmlns:xlink" not in svg else svg
    png = cairosvg.svg2png(bytestring=svg.encode(), output_width=px, output_height=px)
    return Image.open(io.BytesIO(png)).convert("RGBA")

def emoji_img(ch, size):
    k = (ch, size)
    if k in _emoji_cache:
        return _emoji_cache[k]
    im = None
    base = _emoji_cache.get((ch, "hires"))
    if base is None:
        base = _emoji_svg_png(ch, 1024)
        if base is not None:
            bb = base.getbbox()
            base = base.crop(bb) if bb else base
            _emoji_cache[(ch, "hires")] = base
    if base is None:
        f = ImageFont.truetype(F_EMOJI, 109)  # bitmap fallback
        base = Image.new("RGBA", (160, 160), (0, 0, 0, 0))
        ImageDraw.Draw(base).text((80, 80), ch, font=f, embedded_color=True, anchor="mm")
        bb = base.getbbox() or (0, 0, 160, 160)
        base = base.crop(bb)
        print(f"WARNING: no vector emoji for {ch!r}, using low-res bitmap; replace this emoji", file=sys.stderr)
        _emoji_cache[(ch, "hires")] = base
    s = size / max(base.size)
    im = base.resize((max(1, int(base.width * s)), max(1, int(base.height * s))), Image.LANCZOS)
    if len(_emoji_cache) > 400:
        for kk in [kk for kk in _emoji_cache if kk[1] != "hires"][:200]:
            _emoji_cache.pop(kk, None)
    _emoji_cache[k] = im
    return im

# ---------------- TTS ----------------
def tts(text):
    """Return float32 mono audio at SR. Tries ElevenLabs (if MQ_ELEVEN_KEY set), edge-tts, then espeak-ng."""
    key = os.environ.get("MQ_ELEVEN_KEY")
    if key:
        try:
            import urllib.request
            vid = os.environ.get("MQ_ELEVEN_VOICE", "JBFqnCBsd6RMkjVDRZzb")
            req = urllib.request.Request(f"https://api.elevenlabs.io/v1/text-to-speech/{vid}?output_format=mp3_44100_128",
                data=json.dumps({"text": text, "model_id": os.environ.get("MQ_ELEVEN_MODEL", "eleven_v3"), "language_code": "az"}).encode(),
                headers={"xi-api-key": key, "Content-Type": "application/json"})
            mp3 = urllib.request.urlopen(req, timeout=60).read()
            p = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", "pipe:0", "-f", "f32le", "-ac", "1", "-ar", str(SR), "pipe:1"],
                               input=mp3, capture_output=True, check=True)
            return np.frombuffer(p.stdout, np.float32).copy(), "elevenlabs"
        except Exception as e:
            print("elevenlabs failed:", e, file=sys.stderr)
    try:
        import asyncio, edge_tts, io
        async def go():
            c = edge_tts.Communicate(text, os.environ.get("MQ_VOICE", "az-AZ-BabekNeural"), rate="+5%")
            buf = b""
            async for ch in c.stream():
                if ch["type"] == "audio":
                    buf += ch["data"]
            return buf
        mp3 = asyncio.run(asyncio.wait_for(go(), 20))
        if mp3:
            p = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", "pipe:0", "-f", "f32le", "-ac", "1", "-ar", str(SR), "pipe:1"],
                               input=mp3, capture_output=True, check=True)
            return np.frombuffer(p.stdout, np.float32).copy(), "edge"
    except Exception:
        pass
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from tts_espeak import synth
    sr, a = synth(text, rate=148, pitch=42)
    a = a.astype(np.float32) / 32768
    p = subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "pipe:0",
                        "-af", "highpass=f=80,lowpass=f=7000,aecho=0.8:0.5:30:0.12,loudnorm=I=-16",
                        "-f", "f32le", "-ar", str(SR), "pipe:1"], input=a.tobytes(), capture_output=True, check=True)
    return np.frombuffer(p.stdout, np.float32).copy(), "espeak"

def tts_mode():
    """MQ_TTS = auto | gemini | elevenlabs | edge. auto: Gemini if its key is set, else ElevenLabs, else edge/espeak."""
    m = os.environ.get("MQ_TTS", "auto").lower()
    if m != "auto":
        return m
    if os.environ.get("MQ_GEMINI_KEY") or os.environ.get("GEMINI_API_KEY"):
        return "gemini"
    return "elevenlabs" if os.environ.get("MQ_ELEVEN_KEY") else "edge"

def trim(a, thr=0.01):
    idx = np.where(np.abs(a) > thr)[0]
    return a[max(0, idx[0] - 600): idx[-1] + 1200] if len(idx) else a

def chunks_of(sentence, maxw=4):
    words = sentence.split()
    out, cur = [], []
    for w in words:
        cur.append(w)
        if len(cur) >= maxw or re.search(r"[,.!?:;—]$", w):
            out.append(" ".join(cur)); cur = []
    if cur:
        out.append(" ".join(cur))
    return out

def tts_aligned(text):
    """ElevenLabs with-timestamps: returns (audio float32 @SR, [(char,start,end)])."""
    import urllib.request, base64
    key = os.environ["MQ_ELEVEN_KEY"]
    vid = os.environ.get("MQ_ELEVEN_VOICE", "BQgh92MxG7QAtCA8wY7O")
    body = {"text": text, "model_id": os.environ.get("MQ_ELEVEN_MODEL", "eleven_v3"), "language_code": "az"}
    last = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(f"https://api.elevenlabs.io/v1/text-to-speech/{vid}/with-timestamps?output_format=mp3_44100_128",
                data=json.dumps(body).encode(), headers={"xi-api-key": key, "Content-Type": "application/json"})
            d = json.loads(urllib.request.urlopen(req, timeout=120).read())
            break
        except Exception as e:
            last = e
    else:
        raise RuntimeError(f"ElevenLabs failed: {last}")
    mp3 = base64.b64decode(d["audio_base64"])
    p = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", "pipe:0", "-f", "f32le", "-ac", "1", "-ar", str(SR), "pipe:1"],
                       input=mp3, capture_output=True, check=True)
    al = d["alignment"]
    chars = list(zip(al["characters"], al["character_start_times_seconds"], al["character_end_times_seconds"]))
    return np.frombuffer(p.stdout, np.float32).copy(), chars

def chunk_times(text, chars, maxw=4):
    """Map caption chunks onto character alignment."""
    joined = "".join(c for c, _, _ in chars)
    out, pos = [], 0
    for ch in chunks_of(text, maxw):
        i = joined.find(ch, pos)
        if i < 0:
            i = pos
        j = min(len(chars) - 1, i + len(ch) - 1)
        out.append({"text": ch, "s": chars[min(i, len(chars)-1)][1], "e": chars[j][2]})
        pos = i + len(ch)
    return out

def tighten(a, chars, max_gap=0.28, keep_gap=0.18, head=0.03, tail=0.10):
    """Remove leading/trailing silence and shorten long internal pauses (ElevenLabs v3 adds
    breaths and dramatic pauses). Remaps the character timings so captions stay in sync."""
    hop = int(0.01 * SR)
    n = len(a) // hop
    if n < 3:
        return a, chars
    rms = np.sqrt(np.mean(a[: n * hop].reshape(n, hop) ** 2, axis=1) + 1e-12)
    voiced = rms > rms.max() * 10 ** (-32 / 20)
    vi = np.where(voiced)[0]
    if len(vi) == 0:
        return a, chars
    runs = [[vi[0], vi[0]]]
    for i in vi[1:]:
        if (i - runs[-1][1]) * 0.01 > max_gap:
            runs.append([i, i])
        else:
            runs[-1][1] = i
    half = int(keep_gap / 2 * SR)
    ranges = []
    for k, (r0, r1) in enumerate(runs):
        s0 = r0 * hop - (int(head * SR) if k == 0 else half)
        e0 = (r1 + 1) * hop + (int(tail * SR) if k == len(runs) - 1 else half)
        ranges.append((max(0, s0), min(len(a), e0)))
    out, mapping, pos = [], [], 0
    fade = int(0.008 * SR)
    for s0, e0 in ranges:
        seg = a[s0:e0].copy()
        if len(seg) > 2 * fade:
            seg[:fade] *= np.linspace(0, 1, fade)
            seg[-fade:] *= np.linspace(1, 0, fade)
        mapping.append((s0 / SR, e0 / SR, pos / SR))
        out.append(seg)
        pos += len(seg)
    def m(t):
        for s0, e0, d0 in mapping:
            if t < s0:
                return d0
            if t <= e0:
                return d0 + (t - s0)
        s0, e0, d0 = mapping[-1]
        return d0 + (e0 - s0)
    return np.concatenate(out), [(c, m(st), m(en)) for c, st, en in chars]

def clean_tts_text(t):
    t = t.replace("…", ".").replace("...", ".")
    return re.sub(r"\.{2,}", ".", t)

# ---------------- music ----------------
def sfx(scene_starts, total):
    """Procedural sound effects (no licensing issues): a low impact hit at 0 s (hook) and a soft whoosh at every cut."""
    n = int(total * SR) + SR
    out = np.zeros(n, np.float32)
    rng = np.random.default_rng(7)
    t = np.arange(int(0.6 * SR)) / SR
    hit = (np.sin(2 * np.pi * (70 - 30 * t) * t) * np.exp(-t * 7) * 0.9
           + rng.normal(0, 1, len(t)) * np.exp(-t * 40) * 0.25)
    out[: len(hit)] += hit.astype(np.float32)
    w_len = int(0.32 * SR)
    noise = rng.normal(0, 1, w_len)
    k = np.ones(24) / 24
    whoosh = np.convolve(noise, k, mode="same") * np.sin(np.linspace(0, np.pi, w_len)) ** 2 * 0.35
    for st in scene_starts[1:]:
        i0 = max(0, int((st - 0.18) * SR))
        seg = whoosh[: max(0, min(w_len, n - i0))]
        out[i0: i0 + len(seg)] += seg.astype(np.float32)
    return out[: int(total * SR) + 1]

def music(dur):
    t = np.arange(int(dur * SR)) / SR
    chords = [[220, 277.18, 329.63], [196, 246.94, 293.66], [174.61, 220, 261.63], [196, 246.94, 329.63]]
    out = np.zeros_like(t)
    seg = 4.0
    for i, ch in enumerate(chords * int(dur // (seg * 4) + 2)):
        s, e = int(i * seg * SR), int((i + 1) * seg * SR + SR)
        if s >= len(t): break
        tt = t[s:min(e, len(t))] - i * seg
        env = np.clip(tt / 1.2, 0, 1) * np.clip((seg + 1 - tt) / 1.5, 0, 1)
        for f in ch:
            out[s:s + len(tt)] += env * (np.sin(2 * np.pi * f * tt) + 0.3 * np.sin(2 * np.pi * f * 2.002 * tt)) * 0.05
    # soft pulse
    beat = (np.sin(2 * np.pi * 55 * t) * np.exp(-((t % 0.5) * 18))) * 0.12
    out += beat
    out *= np.clip(t / 1.5, 0, 1) * np.clip((dur - t) / 1.5, 0, 1)
    return out.astype(np.float32)

# ---------------- drawing ----------------
def az_upper(s):
    return s.replace("i", "İ").replace("ı", "I").upper()

def lerp(a, b, t): return a + (b - a) * t
def ease_out_back(x):
    c1, c3 = 1.70158, 2.70158
    return 1 + c3 * (x - 1) ** 3 + c1 * (x - 1) ** 2
def clamp(x, a=0, b=1): return max(a, min(b, x))

def gradient(c1, c2, t):
    y = np.linspace(0, 1, H)[:, None]
    x = np.linspace(0, 1, W)[None, :]
    k = clamp(0.5 + 0.5 * math.sin(t * 0.4))
    m = np.clip(y * 0.85 + x * 0.15 * k + 0.05 * np.sin(x * 6 + t), 0, 1)[..., None]
    img = (np.array(c1)[None, None, :] * (1 - m) + np.array(c2)[None, None, :] * m)
    # radial glow
    r = np.sqrt((x - 0.5) ** 2 + ((y - 0.4) * 1.6) ** 2)[..., None]
    img = img + np.clip(0.35 - r, 0, 1) * 120
    return Image.fromarray(np.clip(img, 0, 255).astype(np.uint8), "RGB")

class Particles:
    def __init__(self, n=40, seed=1):
        r = random.Random(seed)
        self.p = [(r.random() * W, r.random() * H, r.uniform(4, 16), r.uniform(20, 70), r.random() * 6) for _ in range(n)]
    def draw(self, d, t):
        for x, y, s, v, ph in self.p:
            yy = (y - v * t) % (H + 40) - 20
            xx = x + 18 * math.sin(t * 0.8 + ph)
            a = int(60 + 50 * math.sin(t * 2 + ph))
            d.ellipse([xx - s, yy - s, xx + s, yy + s], outline=(255, 255, 255, a), width=2)

def draw_text_outlined(d, xy, text, f, fill, anchor="mm", stroke=10, stroke_fill=(0, 0, 0, 255)):
    d.text(xy, text, font=f, fill=fill, anchor=anchor, stroke_width=stroke, stroke_fill=stroke_fill)

# ---------------- 3D layer ----------------
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import three_d

def use_3d(sc=None):
    return os.environ.get("MQ_3D", "1") != "0" and not (sc or {}).get("flat_emoji")

def paste_rgba(bg, spr, x, y):
    """alpha_composite that tolerates sprites hanging off the frame edge."""
    x, y = int(round(x)), int(round(y))
    l, t = max(0, -x), max(0, -y)
    r, b = min(spr.width, bg.width - x), min(spr.height, bg.height - y)
    if r <= l or b <= t:
        return
    if (l, t, r, b) != (0, 0, spr.width, spr.height):
        spr = spr.crop((l, t, r, b))
    bg.alpha_composite(spr, (x + l, y + t))

def text3d_image(text):
    """Flat white lettering whose alpha three_d.extrude() turns into solid bevelled 3D text."""
    fsz = 300
    fb = font(F_BOLD, fsz)
    tmp = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    lines = wrap(az_upper(text), fb, 1500, tmp)
    lw = int(max(tmp.textlength(l, font=fb) for l in lines))
    im = Image.new("RGBA", (lw + 80, len(lines) * (fsz + 30) + 80), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for i, ln in enumerate(lines):
        d.text((im.width / 2, 40 + fsz * 0.55 + i * (fsz + 30)), ln, font=fb, fill=(255, 255, 255, 255), anchor="mm")
    return im

def make_model3d(cfg, sc):
    cfg = dict(cfg)
    img = None
    if cfg.get("type", "emoji") == "emoji":
        ch = cfg.get("emoji") or (sc.get("emoji") or ["⭐"])[0]
        img = emoji_img(ch, 1024)
    elif cfg.get("type") == "text":
        img = text3d_image(cfg.get("text") or sc.get("big") or "?")
    m = three_d.Model3D(cfg, img)
    for c in m.credits:
        if c not in MEDIA_CREDITS:
            MEDIA_CREDITS.append(c)
    return m

_big_cache = {}
def title_sprite(lines, fsz):
    """Clean broadcast-style headline: white heavy type with a soft drop shadow (no outline, no cartoon extrusion)."""
    k = (tuple(lines), fsz)
    if k in _big_cache:
        return _big_cache[k]
    fb = font(F_BOLD, fsz)
    tmp = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    lw = max(tmp.textlength(l, font=fb) for l in lines)
    pad = 60
    cw, chh = int(lw + 2 * pad), int(len(lines) * (fsz + 8) + 2 * pad)
    def y_of(li):
        return pad + fsz * 0.55 + li * (fsz + 8)
    txt = Image.new("RGBA", (cw, chh), (0, 0, 0, 0))
    d = ImageDraw.Draw(txt)
    for li, ln in enumerate(lines):
        d.text((cw / 2, y_of(li)), ln, font=fb, fill=(255, 255, 255, 255), anchor="mm")
    a = np.asarray(txt.getchannel("A")).astype(np.float32)
    sh = np.roll(cv2.GaussianBlur(a, (0, 0), fsz * 0.09), int(fsz * 0.05), axis=0) * 0.75
    sh2 = cv2.GaussianBlur(a, (0, 0), fsz * 0.025) * 0.55
    sa = np.clip(np.maximum(sh, sh2), 0, 255).astype(np.uint8)
    z = np.zeros_like(sa)
    out = Image.fromarray(np.dstack([z, z, z + 6, sa]), "RGBA")
    out.alpha_composite(txt)
    _big_cache[k] = (out, cw / 2, y_of(0))
    return _big_cache[k]

def wrap(text, f, maxw, d):
    words, lines, cur = text.split(), [], ""
    for w in words:
        test = (cur + " " + w).strip()
        if d.textlength(test, font=f) <= maxw: cur = test
        else:
            if cur: lines.append(cur)
            cur = w
    if cur: lines.append(cur)
    return lines

# ---------------- real footage (Pexels) ----------------
def _http_json(url, headers):
    import urllib.request, urllib.error, time
    for attempt in range(4):
        try:
            return json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30).read())
        except urllib.error.HTTPError as e:
            if e.code != 429 or attempt == 3:
                raise
            time.sleep(5 * (attempt + 1))  # rate limit: back off and retry

def _download(url, path):
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 maraqloid"})
    with urllib.request.urlopen(req, timeout=120) as r, open(path + ".part", "wb") as f:
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            f.write(b)
    os.replace(path + ".part", path)

BAD_TAGS = ("green screen", "greenscreen", "chroma", "overlay", "alpha channel", "transparent", "animation", "animated",
            "cartoon", "illustration", "3d", "render", "ai generated", "ai-generated", "generated", "artificial intelligence",
            "fantasy", "loop background", "motion graphics", "particles", "abstract", "text", "logo")

def _stem(w):
    for suf in ("ing", "es", "ed", "s"):
        if len(w) > len(suf) + 2 and w.endswith(suf):
            return w[: -len(suf)]
    return w

def _tag_score(query, tags):
    """(matched query words, needed). 0 if a bad tag is present or the first (main subject)
    word of the query is missing from the tags."""
    t = (tags or "").lower()
    tl = [x.strip() for x in t.split(",")]
    if any(bt in tl or (" " in bt and bt in t) for bt in BAD_TAGS):
        return 0, 1
    toks = {_stem(x) for x in re.split(r"[^a-z0-9]+", t) if x}
    words = [_stem(w) for w in re.split(r"[^a-z0-9]+", query.lower()) if len(w) > 2]
    def hit(w):
        return w in toks or (len(w) >= 5 and any(len(x) >= 5 and x[:5] == w[:5] for x in toks))
    if not words or not hit(words[0]):
        return 0, max(1, len(words))
    return sum(1 for w in words if hit(w)), len(words)

def pixabay_media(query, dur, work, used, kind="video", strict=True):
    """Pixabay (free, commercial use, no attribution). Picks the hit whose tags match the
    query best; strict=True requires every query word in the tags. A long clip may serve
    several scenes, each from a different start offset."""
    key = os.environ.get("MQ_PIXABAY_KEY")
    if not key or not query:
        return None
    from urllib.parse import quote
    hdr = {"User-Agent": "maraqloid"}
    try:
        if kind == "video":
            r = _http_json(f"https://pixabay.com/api/videos/?key={key}&q={quote(query)}&safesearch=true&per_page=50", hdr)
            cands = []
            for rank, v in enumerate(r.get("hits", [])):
                sc_, need = _tag_score(query, v.get("tags"))
                if sc_ == 0 or (strict and sc_ < need):
                    continue
                off = used.get(("v", v["id"]), 0.0)
                if v.get("duration", 0) - off < min(dur, 3):
                    continue
                f = None
                for size in ("large", "medium"):
                    g = (v.get("videos") or {}).get(size) or {}
                    if g.get("url") and g.get("height") and min(g["width"], int(g["height"] * 9 / 16)) >= 600:
                        f = g
                        break
                if f:
                    cands.append((-sc_, off > 0, rank, v, f, off))
            if cands:
                cands.sort(key=lambda c: c[:3])
                _, _, _, v, f, off = cands[0]
                path = os.path.join(work, f"pixabay_v{v['id']}.mp4")
                if not os.path.exists(path):
                    _download(f["url"], path)
                used[("v", v["id"])] = off + dur + 0.5
                return "video", path, off
            return None
        r = _http_json(f"https://pixabay.com/api/?key={key}&q={quote(query)}&image_type=photo&safesearch=true&per_page=50", hdr)
        cands = []
        for rank, ph in enumerate(r.get("hits", [])):
            if ("p", ph["id"]) in used:
                continue
            sc_, need = _tag_score(query, ph.get("tags"))
            if sc_ == 0 or (strict and sc_ < need):
                continue
            portrait = ph.get("imageHeight", 0) >= ph.get("imageWidth", 1)
            cands.append((-sc_, not portrait, rank, ph))
        if cands:
            cands.sort(key=lambda c: c[:3])
            ph = cands[0][3]
            url = ph.get("largeImageURL") or ph.get("webformatURL")
            path = os.path.join(work, f"pixabay_p{ph['id']}.jpg")
            if not os.path.exists(path):
                _download(url, path)
            used[("p", ph["id"])] = 1
            return "photo", path, 0.0
    except Exception as e:
        print(f"WARNING: pixabay lookup failed for {query!r}: {e}", file=sys.stderr)
    return None

def pixabay_video_by_id(vid, work, offset=0.0):
    """Fetch one specific Pixabay video (chosen after previewing) by its id."""
    key = os.environ.get("MQ_PIXABAY_KEY")
    if not key:
        return None
    try:
        r = _http_json(f"https://pixabay.com/api/videos/?key={key}&id={int(vid)}", {"User-Agent": "maraqloid"})
        v = r["hits"][0]
        for size in ("large", "medium"):
            g = (v.get("videos") or {}).get(size) or {}
            if g.get("url"):
                path = os.path.join(work, f"pixabay_v{v['id']}.mp4")
                if not os.path.exists(path):
                    _download(g["url"], path)
                return "video", path, float(offset)
    except Exception as e:
        print(f"WARNING: pixabay id lookup failed for {vid}: {e}", file=sys.stderr)
    return None

def _video_ok(path):
    """Duration (s) of a downloaded clip, or 0 if ffprobe can't read it."""
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                             capture_output=True, text=True, timeout=60).stdout.strip()
        return float(out or 0)
    except Exception:
        return 0.0

def _strip_html(s):
    return re.sub(r"<[^>]+>", "", s or "").strip()

MEDIA_CREDITS = []  # attribution lines for CC BY footage; printed in the build JSON for the post description

def nasa_media(query, dur, work, used, strict=True):
    """NASA Image and Video Library (public domain, no key). Best for space/Earth-from-orbit topics."""
    from urllib.parse import quote
    hdr = {"User-Agent": "maraqloid"}
    try:
        r = _http_json(f"https://images-api.nasa.gov/search?q={quote(query)}&media_type=video", hdr)
        cands = []
        for rank, it in enumerate(r.get("collection", {}).get("items", [])[:40]):
            dd = (it.get("data") or [{}])[0]
            nid = dd.get("nasa_id")
            if not nid or ("nasa", nid) in used:
                continue
            text = ", ".join([dd.get("title", "")] + list(dd.get("keywords") or []))
            sc_, need = _tag_score(query, text)
            if sc_ == 0 or (strict and sc_ < need):
                continue
            cands.append((-sc_, rank, nid, it.get("href")))
        for _, _, nid, href in sorted(cands)[:4]:
            files = _http_json(href.replace(" ", "%20"), hdr) if href else []
            mp4 = [u for u in files if u.lower().endswith(".mp4")]
            pick = next((u for tag in ("~medium.mp4", "~mobile.mp4", "~orig.mp4") for u in mp4 if u.endswith(tag)), None)
            if not pick:
                continue
            path = os.path.join(work, f"nasa_{re.sub(r'[^A-Za-z0-9_-]', '_', nid)}.mp4")
            if not os.path.exists(path):
                _download(pick.replace("http://", "https://").replace(" ", "%20"), path)
            if _video_ok(path) >= min(dur, 3):
                used[("nasa", nid)] = 1
                return "video", path, 0.0
    except Exception as e:
        print(f"WARNING: nasa lookup failed for {query!r}: {e}", file=sys.stderr)
    return None

WIKI_OK = ("public domain", "pd", "cc0", "cc-zero", "cc by 4.0", "cc by 3.0", "cc by 2.5", "cc by 2.0", "cc-by-4.0", "cc-by-3.0")

def wikimedia_media(query, dur, work, used, strict=True):
    """Wikimedia Commons videos. Only public domain / CC0 / CC BY (no share-alike); CC BY clips add a credit line."""
    from urllib.parse import quote
    hdr = {"User-Agent": "maraqloid/1.0 (https://github.com/maraqloid/videos)"}
    try:
        url = ("https://commons.wikimedia.org/w/api.php?action=query&format=json&generator=search&gsrnamespace=6"
               f"&gsrlimit=30&gsrsearch={quote(query + ' filetype:video')}&prop=imageinfo&iiprop=url|size|mediatype|extmetadata")
        pages = sorted((_http_json(url, hdr).get("query") or {}).get("pages", {}).values(), key=lambda p: p.get("index", 99))
        for p in pages:
            ii = (p.get("imageinfo") or [{}])[0]
            title = p.get("title", "")
            if ("wiki", title) in used or ii.get("mediatype") != "VIDEO":
                continue
            md = ii.get("extmetadata") or {}
            lic = _strip_html((md.get("LicenseShortName") or {}).get("value", "")).lower()
            if not any(lic == ok or lic.startswith(ok) for ok in WIKI_OK) or "sa" in re.split(r"[\s\-]+", lic):
                continue
            text = ", ".join([title.replace("File:", "").replace("_", " "),
                              _strip_html((md.get("ImageDescription") or {}).get("value", ""))[:300],
                              _strip_html((md.get("Categories") or {}).get("value", "")).replace("|", ", ")])
            sc_, need = _tag_score(query, text)
            if sc_ == 0 or (strict and sc_ < need):
                continue
            if float(ii.get("duration") or 99) < min(dur, 3) or (ii.get("height") or 0) < 480:
                continue
            orig = ii["url"].split("?")[0]  # .../commons/a/ab/Name.webm -> .../commons/transcoded/a/ab/Name.webm/Name.webm.720p.vp9.webm
            name = orig.rsplit("/", 1)[1]
            tbase = orig.replace("/wikipedia/commons/", "/wikipedia/commons/transcoded/", 1) + "/" + name
            path = os.path.join(work, "wiki_" + hashlib.sha1(title.encode()).hexdigest()[:12] + ".webm")
            ok = os.path.exists(path)
            for u in ([] if ok else [f"{tbase}.720p.vp9.webm", f"{tbase}.720p.webm", f"{tbase}.480p.vp9.webm"]
                      + ([orig] if (ii.get("size") or 0) < 150e6 else [])):
                try:
                    _download(u, path)
                    if _video_ok(path) > 0:
                        ok = True
                        break
                except Exception:
                    continue
            if not ok:
                continue
            used[("wiki", title)] = 1
            if not lic.startswith(("public", "pd", "cc0", "cc-zero")):
                artist = _strip_html((md.get("Artist") or {}).get("value", "")) or "Wikimedia Commons"
                MEDIA_CREDITS.append(f"{title.replace('File:', '')} — {artist} ({lic.upper()}, Wikimedia Commons)")
            return "video", path, 0.0
    except Exception as e:
        print(f"WARNING: wikimedia lookup failed for {query!r}: {e}", file=sys.stderr)
    return None

def stock_media(query, dur, work, used, kind="video", source=None):
    """Best-matching real footage, video first. Order: exact-tag videos from every source, then looser
    videos, and only then photos. `source` ("nasa" | "wikimedia" | "pixabay") puts that source first."""
    vids = {"pixabay": lambda s: pixabay_media(query, dur, work, used, "video", s),
            "pexels": lambda s: pexels_media(query, dur, work, used, "video") if s else None,
            "nasa": lambda s: nasa_media(query, dur, work, used, s),
            "wikimedia": lambda s: wikimedia_media(query, dur, work, used, s)}
    names = ["pixabay", "pexels", "nasa", "wikimedia"]
    if source in vids:
        names.remove(source); names.insert(0, source)
    if kind != "photo":
        for strict in (True, False):
            for nme in names:
                r = vids[nme](strict)
                if r:
                    return r
    for strict in (True, False):
        r = pexels_media(query, dur, work, used, "photo") if strict else None
        if r:
            return r
        r = pixabay_media(query, dur, work, used, "photo", strict)
        if r:
            return r
    return None

def pexels_media(query, dur, work, used, kind="video"):
    """Find a portrait clip (or photo) on Pexels. Returns ("video"|"photo", local_path) or None."""
    key = os.environ.get("MQ_PEXELS_KEY")
    if not key or not query:
        return None
    from urllib.parse import quote
    hdr = {"Authorization": key, "User-Agent": "maraqloid"}
    try:
        if kind == "video":
            r = _http_json(f"https://api.pexels.com/videos/search?query={quote(query)}&orientation=portrait&per_page=20", hdr)
            for v in r.get("videos", []):
                if ("pv", v["id"]) in used or v.get("duration", 0) < min(dur, 4):
                    continue
                files = [f for f in v.get("video_files", []) if f.get("file_type") == "video/mp4"
                         and f.get("height") and f.get("width") and f["height"] > f["width"] and f["height"] >= 1280]
                if not files:
                    continue
                f = min(files, key=lambda f: abs(f["height"] - 1920))
                path = os.path.join(work, f"pexels_v{v['id']}.mp4")
                if not os.path.exists(path):
                    _download(f["link"], path)
                used[("pv", v["id"])] = 1
                return "video", path, 0.0
        r = _http_json(f"https://api.pexels.com/v1/search?query={quote(query)}&orientation=portrait&per_page=20", hdr)
        for ph in r.get("photos", []):
            if ("pp", ph["id"]) in used:
                continue
            path = os.path.join(work, f"pexels_p{ph['id']}.jpg")
            if not os.path.exists(path):
                _download(ph["src"].get("large2x") or ph["src"]["original"], path)
            used[("pp", ph["id"])] = 1
            return "photo", path, 0.0
    except Exception as e:
        print(f"WARNING: pexels lookup failed for {query!r}: {e}", file=sys.stderr)
    return None

class BgVideo:
    def __init__(self, path, dur, offset=0.0, focus_x=0.5):
        fx = min(max(float(focus_x), 0.0), 1.0)
        self.p = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-ss", f"{offset:.2f}", "-stream_loop", "-1", "-i", path, "-t", f"{dur + 0.5:.3f}",
                                   "-vf", f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}:(in_w-{W})*{fx:.3f}:(in_h-{H})/2,fps={FPS},"
                                          "eq=saturation=1.08:contrast=1.04",
                                   "-an", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.last = None
    def frame(self, i):
        b = self.p.stdout.read(W * H * 3)
        if len(b) == W * H * 3:
            self.last = Image.frombuffer("RGB", (W, H), b, "raw", "RGB", 0, 1)
        return self.last.copy() if self.last is not None else Image.new("RGB", (W, H))
    def close(self):
        try:
            self.p.stdout.close(); self.p.kill()
        except Exception:
            pass

class BgPhoto:
    """Slow Ken Burns zoom + pan over a still photo."""
    def __init__(self, path, dur, seed=0, focus_x=0.5, focus_y=0.5):
        im = Image.open(path).convert("RGB")
        s = max(W * 1.18 / im.width, H * 1.18 / im.height)
        self.im = im.resize((int(im.width * s), int(im.height * s)), Image.LANCZOS)
        self.n = max(1, int(dur * FPS))
        r = random.Random(seed)
        self.dx, self.dy = r.choice([-1, 1]), r.choice([-1, 1])
        self.fx, self.fy = focus_x, focus_y
    def frame(self, i):
        k = i / self.n
        z = 1.0 + 0.12 * k
        cw, ch = W * 1.15 / z, H * 1.15 / z
        cx = self.im.width * self.fx + self.dx * 0.03 * self.im.width * (k - 0.5)
        cy = self.im.height * self.fy + self.dy * 0.03 * self.im.height * (k - 0.5)
        cx = min(max(cx, cw / 2), self.im.width - cw / 2)
        cy = min(max(cy, ch / 2), self.im.height - ch / 2)
        box = (cx - cw / 2, cy - ch / 2, cx + cw / 2, cy + ch / 2)
        return self.im.resize((W, H), Image.BICUBIC, box=box)
    def close(self):
        pass

_shade = None
def shade_overlay():
    """Dark top/bottom vignette so text stays readable on any footage."""
    global _shade
    if _shade is None:
        y = np.linspace(0, 1, H)[:, None]
        top = np.clip((0.30 - y) / 0.30, 0, 1) * 150
        bot = np.clip((y - 0.55) / 0.45, 0, 1) ** 1.2 * 190
        a = np.repeat((top + bot).astype(np.uint8), W, axis=1)
        z = np.zeros((H, W), np.uint8)
        _shade = Image.fromarray(np.dstack([z, z, z, a]), "RGBA")
    return _shade

_shade_native = None
def shade_native():
    """Native style: footage stays bright; only a soft bottom gradient behind captions."""
    global _shade_native
    if _shade_native is None:
        y = np.linspace(0, 1, H)[:, None]
        bot = np.clip((y - 0.50) / 0.35, 0, 1) * np.clip((0.85 - y) / 0.10, 0.4, 1) * 70
        a = np.repeat(bot.astype(np.uint8), W, axis=1)
        z = np.zeros((H, W), np.uint8)
        _shade_native = Image.fromarray(np.dstack([z, z, z, a]), "RGBA")
    return _shade_native

def draw_hook_box(bg, text, emoji=None, y_top=290):
    """Instagram 'Classic + background' look: white rounded box per line, black bold text. Visible from frame 0."""
    d = ImageDraw.Draw(bg)
    fsz = 64
    f = font(F_SEMI, fsz)
    lines = wrap(text, f, W - 220, d)
    LH = fsz + 30
    for li, ln in enumerate(lines):
        tw = d.textlength(ln, font=f)
        extra = 0
        if emoji and li == len(lines) - 1:
            extra = fsz + 14
        x0 = W / 2 - (tw + extra) / 2
        y = y_top + li * LH
        d.rounded_rectangle([x0 - 26, y - LH / 2 + 4, x0 + tw + extra + 26, y + LH / 2 - 4], radius=18, fill=(255, 255, 255, 255))
        d.text((x0, y), ln, font=f, fill=(0, 0, 0, 255), anchor="lm")
        if extra:
            em = emoji_img(emoji, fsz)
            bg.alpha_composite(em, (int(x0 + tw + 14), int(y - em.height / 2)))
    return ImageDraw.Draw(bg)

def render_scene(sc, idx, total_scenes, t0_global, dur_total, out_path, pal, part):
    dur = sc["dur"]
    c1, c2 = sc.get("palette", pal)
    n = int(round(dur * FPS))
    tmp = out_path + ".tmp.mp4"
    p = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
                          "-i", "pipe:0", "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p", tmp],
                         stdin=subprocess.PIPE)
    media = sc.get("_media")
    src = None
    if media:
        src = BgVideo(media[1], dur, media[2], sc.get("focus_x", 0.5)) if media[0] == "video" else BgPhoto(media[1], dur, seed=idx,
                                                                                    focus_x=sc.get("focus_x", 0.5), focus_y=sc.get("focus_y", 0.5))
    m3d_cfg = sc.get("model3d")
    m3d = make_model3d(m3d_cfg, sc) if m3d_cfg else None
    emojis = [] if (src or m3d) else sc.get("emoji", [])
    emoji3d = None
    if emojis and sc.get("emoji3d"):  # opt-in stylised 3D emojis (toy look, not used by default)
        emoji3d = [three_d.Model3D({"type": "emoji", "size": 600}, emoji_img(emojis[0], 1024))]
        emoji3d += [three_d.Model3D({"type": "emoji", "size": 210, "sway": 45}, emoji_img(c, 1024)) for c in emojis[1:]]
    native = sc.get("_style") == "native"
    big = "" if native and not sc.get("big_native") else sc.get("big", "")
    for i in range(n):
        t = i / FPS
        tg = t0_global + t
        if src:
            frame = src.frame(i)
            if t < (0.5 if idx == 0 else 0.3):  # opening zoom (hook) and quick punch-in at each cut
                z = 1.0 + (0.18 if idx == 0 else 0.07) * (1 - clamp(t / (0.5 if idx == 0 else 0.3))) ** 3  # ease-out, never below 1
                cw, chh = W / z, H / z
                frame = frame.resize((W, H), Image.BICUBIC, box=((W - cw) / 2, (H - chh) / 2, (W + cw) / 2, (H + chh) / 2))
            bg = frame.convert("RGBA")
            bg.alpha_composite(shade_native() if native else shade_overlay())
        elif m3d and use_3d(sc):  # cinematic backdrop for 3D scenes without footage: slow drift
            big_bg = three_d.background(sc.get("bg3d", m3d.background), W, H)
            k_ = clamp(t / max(dur, 0.1))
            ox, oy = (big_bg.width - W) * (0.25 + 0.5 * k_), (big_bg.height - H) * (0.6 - 0.2 * k_)
            bg = big_bg.crop((int(ox), int(oy), int(ox) + W, int(oy) + H)).convert("RGBA")
        else:
            bg = gradient(c1, c2, tg).convert("RGBA")
            ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            d = ImageDraw.Draw(ov)
            part.draw(d, tg)
            bg = Image.alpha_composite(bg, ov)
        # 3D object (spec "model3d"): smooth fade-in, slow dolly, dark scrim when over real footage
        if m3d:
            enter = 1.0 if sc.get("_first") else clamp(t / 0.7)
            cx = m3d_cfg.get("x", W // 2)
            cy = m3d_cfg.get("y", 830)
            if src:
                g = three_d.scrim(m3d.S, int(m3d_cfg.get("scrim", 150)))
                paste_rgba(bg, g, cx - g.width / 2, cy - g.height / 2)
            spr = m3d.frame(tg, enter=enter, zoom=1.0 + 0.05 * clamp(t / max(dur, 0.1)))
            paste_rgba(bg, spr, cx - spr.width / 2, cy - spr.height / 2)
        # main emoji (3D)
        if emojis and emoji3d:
            e_in = 1.0 if sc.get("_first") else clamp(t / 0.45)
            sc_ = ease_out_back(e_in) if e_in < 1 else 1.0
            cx, cy = W // 2, 760 + 22 * math.sin(t * 2)
            g = three_d.glow_sprite(600, (255, 255, 255), 60)
            paste_rgba(bg, g, cx - g.width / 2, cy - g.height / 2)
            spr = emoji3d[0].frame(tg, enter=sc_)
            paste_rgba(bg, spr, cx - spr.width / 2, cy - spr.height / 2)
            for k, m in enumerate(emoji3d[1:]):
                a_in = 1.0 if sc.get("_first") else clamp((t - 0.35 - 0.15 * k) / 0.4)
                if a_in <= 0: continue
                ang = tg * 0.9 + k * (2 * math.pi / max(1, len(emojis) - 1))
                ex, ey = cx + 390 * math.cos(ang), cy + 230 * math.sin(ang)
                spr = m.frame(tg + k, enter=ease_out_back(a_in))
                paste_rgba(bg, spr, ex - spr.width / 2, ey - spr.height / 2)
        # main emoji (flat, MQ_3D=0 or "flat_emoji": true)
        elif emojis:
            e_in = 1.0 if sc.get("_first") else clamp(t / 0.45)
            sc_ = ease_out_back(e_in) if e_in < 1 else 1 + 0.04 * math.sin(t * 3)
            size = int(520 * max(0.01, sc_))
            em = emoji_img(emojis[0], size).rotate(6 * math.sin(t * 1.5), resample=Image.BICUBIC, expand=True)
            cx, cy = W // 2, int(760 + 22 * math.sin(t * 2))
            # glow
            glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            gd = ImageDraw.Draw(glow)
            gr = int(330 * min(1, e_in * 1.2))
            gd.ellipse([cx - gr, cy - gr, cx + gr, cy + gr], fill=(255, 255, 255, 50))
            bg = Image.alpha_composite(bg, glow.filter(ImageFilter.GaussianBlur(60)))
            bg.alpha_composite(em, (cx - em.width // 2, cy - em.height // 2))
            # orbiting secondary emojis
            for k, ch in enumerate(emojis[1:]):
                a_in = 1.0 if sc.get("_first") else clamp((t - 0.35 - 0.15 * k) / 0.4)
                if a_in <= 0: continue
                ang = tg * 0.9 + k * (2 * math.pi / max(1, len(emojis) - 1))
                rx, ry = 390, 230
                ex, ey = cx + rx * math.cos(ang), cy + ry * math.sin(ang)
                es = int(190 * ease_out_back(a_in))
                if es > 4:
                    im2 = emoji_img(ch, es)
                    bg.alpha_composite(im2, (int(ex - im2.width / 2), int(ey - im2.height / 2)))
        d = ImageDraw.Draw(bg)
        # big keyword
        if big:
            b_in = 1.0 if sc.get("_first") else clamp((t - 0.15) / 0.4)
            if b_in > 0:
                fb = font(F_BOLD, 150)
                lines = wrap(big, fb, W - 120, d)
                fsz = 150 if len(lines) == 1 else 120
                fb = font(F_BOLD, fsz)
                lines = wrap(big, fb, W - 120, d)
                while fsz > 60 and max(d.textlength(l, font=fb) for l in lines) > W - 120:
                    fsz -= 6  # a single long word can't wrap: shrink until it fits
                    fb = font(F_BOLD, fsz)
                    lines = wrap(big, fb, W - 120, d)
                yb = sc.get("big_y", 340) - (len(lines) - 1) * fsz // 2
                off = (1 - ease_out_back(b_in)) * 120
                if use_3d(sc):  # clean headline: fade + short rise, no bounce
                    spr, cx0, y0 = title_sprite(lines, fsz)
                    e_ = 1 - (1 - b_in) ** 3
                    if e_ < 1:
                        spr = spr.copy()
                        spr.putalpha(spr.getchannel("A").point(lambda v: int(v * e_)))
                    paste_rgba(bg, spr, W / 2 - cx0, yb - y0 + (1 - e_) * 40)
                    d = ImageDraw.Draw(bg)
                    lines = []
                for li, ln in enumerate(lines):
                    draw_text_outlined(d, (W // 2, yb + li * (fsz + 8) + off), ln, fb, (255, 222, 60, int(255 * b_in)), stroke=12,
                                       stroke_fill=(20, 10, 40, int(255 * b_in)))
        # captions: current chunk
        cur = None
        dmap = sc.get("_display_map") or {}
        for ch in sc["chunks"]:
            if ch["s"] <= t < ch["e"] + 0.05: cur = ch
        if cur is None and sc["chunks"] and t >= sc["chunks"][-1]["s"]: cur = sc["chunks"][-1]
        if cur:
            # compact captions: smaller type, narrower column, slim pill (keeps the footage visible)
            CAP, LH = (86, 100) if native else (62, 74)
            fc = font(F_BOLD, CAP)
            ctext = cur["text"]
            for k_, v_ in dmap.items():
                ctext = ctext.replace(k_, v_)
            lines = wrap(az_upper(ctext), fc, W - (160 if native else 260), d)
            pop = ease_out_back(clamp((t - cur["s"]) / 0.18))
            y0 = sc.get("cap_y", 1180 if native else 1350) - (len(lines) - 1) * LH // 2
            # backing pill
            maxw = max(d.textlength(l, font=fc) for l in lines)
            pad, vpad = 26, 50
            if not native:
                d.rounded_rectangle([W / 2 - maxw / 2 - pad, y0 - vpad, W / 2 + maxw / 2 + pad, y0 + (len(lines) - 1) * LH + vpad], radius=26,
                                    fill=(10, 8, 30, 140))
            for li, ln in enumerate(lines):
                if native:  # creator-style captions: big white, thick black outline, no pill
                    draw_text_outlined(d, (W // 2, y0 + li * LH + (1 - pop) * 14), ln, fc, (255, 255, 255, 255), stroke=11)
                else:
                    draw_text_outlined(d, (W // 2, y0 + li * LH + (1 - pop) * 20), ln, fc, (255, 255, 255, 255), stroke=6)
        if native:  # no template branding: persistent hook box + small watermark, like big fact pages
            if sc.get("_hook"):
                d = draw_hook_box(bg, sc["_hook"], sc.get("_hook_emoji"))
            fw = font(F_SEMI, 34)
            d.text((W // 2, 1400), "@maraqloid", font=fw, fill=(255, 255, 255, 150), anchor="mm")
            series = None
        # brand (no progress bar: showing remaining length invites swipes)
        fbr = font(F_SEMI, 44)
        if not native:
            d.text((W // 2, 130), "MARAQLOID", font=fbr, fill=(255, 255, 255, 220), anchor="mm")
        series = None if native else sc.get("_series")
        if series:  # recurring series badge, e.g. "ƏSLİNDƏ?" -> builds a recognisable format
            fs = font(F_BOLD, 38)
            stxt = az_upper(series)
            sw = d.textlength(stxt, font=fs)
            d.rounded_rectangle([W / 2 - sw / 2 - 22, 166, W / 2 + sw / 2 + 22, 218], radius=26, fill=(255, 222, 60, 235))
            d.text((W // 2, 192), stxt, font=fs, fill=(20, 10, 40, 255), anchor="mm")
        # fade in/out at scene edges (soft flash)
        img = bg.convert("RGB")
        if t < 0.12 and idx > 0 and not src and not m3d:
            img = Image.blend(Image.new("RGB", (W, H), (255, 255, 255)), img, clamp(t / 0.12) * 0.7 + 0.3)
        p.stdin.write(img.tobytes())
    p.stdin.close()
    if src:
        src.close()
    if p.wait() != 0:
        raise RuntimeError("ffmpeg failed")
    os.replace(tmp, out_path)

def blender_clip(cfg, dur, work):
    """Render a Blender shot to frames (540x960, 24 fps, Cycles CPU), upscale to 1080x1920 @30 fps. Cached per shot+length."""
    tpl, shot = cfg.get("template", "chip"), cfg.get("shot", "flyin")
    frames = int(math.ceil(dur * 24)) + 2
    d = os.path.join(work, f"b3d_{tpl}_{shot}_{frames}")
    mp4 = d + ".mp4"
    if os.path.exists(mp4):
        return ("video", mp4, 0.0)
    os.makedirs(d, exist_ok=True)
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "b3d", f"{tpl}.py")
    t0 = time.time()
    r = subprocess.run([sys.executable, script, shot, str(frames), d], capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(os.path.join(d, f"f_{frames:04d}.png")):
        print("blender error:", (r.stderr or r.stdout)[-800:], file=sys.stderr)
        return None
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-framerate", "24", "-i", os.path.join(d, "f_%04d.png"),
                    "-vf", f"scale={W}:{H}:flags=lanczos,fps={FPS}", "-c:v", "libx264", "-crf", "16", "-preset", "veryfast",
                    "-pix_fmt", "yuv420p", mp4], check=True)
    print(f"b3d {tpl}/{shot}: {frames} frames in {time.time() - t0:.0f}s", file=sys.stderr)
    return ("video", mp4, 0.0)

def build(spec_path, out, preview=False):
    """preview=True: no voice (no TTS quota), ~3.6 s per scene, music + sfx only - for checking visuals."""
    spec = json.load(open(spec_path))
    pal = spec.get("palette", [[20, 30, 90], [120, 30, 140]])
    work = os.path.splitext(out)[0] + "_work"
    os.makedirs(work, exist_ok=True)
    scenes = spec["scenes"]
    voice_parts, engine_used = [], set()
    gap = np.zeros(int(0.12 * SR), np.float32)
    gem = None
    if tts_mode() == "gemini" and not preview:
        try:
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            import tts_gemini
            for sc in scenes:
                sc["text"] = clean_tts_text(sc["text"])
            gem = tts_gemini.scenes_audio([sc["text"] for sc in scenes], chunks_of,
                                          cache_dir=os.path.join(work, "tts_cache"))
        except Exception as e:
            print("gemini failed, falling back:", e, file=sys.stderr)
    for si, sc in enumerate(scenes):
        sc["_first"] = si == 0
        sc["_display_map"] = spec.get("display_map", {})
        sc["_series"] = spec.get("series")
        sc["_style"] = spec.get("style")
        sc["_hook"] = spec.get("hook")
        sc["_hook_emoji"] = spec.get("hook_emoji")
        lead = 0.0 if si == 0 else 0.1
        if preview:
            ws = chunks_of(sc["text"]); step = 3.6 / max(1, len(ws))
            sc["chunks"] = [{"text": c, "s": lead + i * step, "e": lead + (i + 1) * step - 0.05} for i, c in enumerate(ws)]
            audio = [np.zeros(int((lead + 3.6) * SR), np.float32)]; engine_used.add("none (preview)")
        elif gem is not None:
            a, gchunks = gem[si]; engine_used.add("gemini")
            # spread each caption chunk's time evenly over its letters -> char timings, so tighten() can reuse them
            chars = []
            for k, c in enumerate(gchunks):
                txt = c["text"] + (" " if k < len(gchunks) - 1 else "")
                step = (c["e"] - c["s"]) / max(1, len(txt))
                chars += [(ch, c["s"] + i * step, c["s"] + (i + 1) * step) for i, ch in enumerate(txt)]
            a, chars = tighten(a, chars)
            sc["chunks"] = [{"text": c["text"], "s": c["s"] + lead, "e": c["e"] + lead} for c in chunk_times(sc["text"], chars)]
            audio = [np.zeros(int(lead * SR), np.float32), a]
        elif os.environ.get("MQ_ELEVEN_KEY"):
            sc["text"] = clean_tts_text(sc["text"])
            a, chars = tts_aligned(sc["text"]); engine_used.add("elevenlabs")
            sp = float(os.environ.get("MQ_SPEED", "1.3"))
            if abs(sp - 1) > 0.01:
                a = np.frombuffer(subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "pipe:0",
                    "-af", f"atempo={sp}", "-f", "f32le", "pipe:1"], input=a.tobytes(), capture_output=True, check=True).stdout, np.float32).copy()
                chars = [(c, s0 / sp, e0 / sp) for c, s0, e0 in chars]
            a, chars = tighten(a, chars)
            sc["chunks"] = [{"text": c["text"], "s": c["s"] + lead, "e": c["e"] + lead} for c in chunk_times(sc["text"], chars)]
            audio = [np.zeros(int(lead * SR), np.float32), a]
        else:
            sc["chunks"] = []
            t = lead
            audio = [np.zeros(int(lead * SR), np.float32)]
            for ch in chunks_of(sc["text"]):
                a, eng = tts(ch); engine_used.add(eng)
                a = trim(a)
                sc["chunks"].append({"text": ch, "s": t, "e": t + len(a) / SR})
                audio += [a, gap]
                t += len(a) / SR + len(gap) / SR
        audio.append(np.zeros(int(0.15 * SR), np.float32))
        sc["audio"] = np.concatenate(audio)
        sc["dur"] = round(len(sc["audio"]) / SR * FPS) / FPS
        need = int(round(sc["dur"] * SR))  # audio length == video length exactly, so nothing drifts
        a_ = sc["audio"][:need]
        voice_parts.append(np.pad(a_, (0, need - len(a_))))
    voice = np.concatenate(voice_parts)
    t_acc, timing = 0.0, []
    for sc in scenes:
        timing.append({"scene_start": round(t_acc, 3), "dur": sc["dur"],
                       "chunks": [{"text": c["text"], "s": round(t_acc + c["s"], 3), "e": round(t_acc + c["e"], 3)} for c in sc["chunks"]]})
        t_acc += sc["dur"]
    json.dump(timing, open(os.path.join(work, "timing.json"), "w"), ensure_ascii=False, indent=1)
    total = len(voice) / SR
    used, real = {}, 0
    for sc in scenes:
        q = sc.get("query")
        if sc.get("b3d"):  # full 3D shot rendered in Blender (engine/b3d/<template>.py)
            sc["_media"] = blender_clip(sc["b3d"], sc["dur"], work)
            if sc["_media"]:
                real += 1
                continue
            print(f"WARNING: blender shot {sc['b3d']} failed; falling back to query", file=sys.stderr)
        if sc.get("image"):  # a still supplied by the user (local path)
            sc["_media"] = ("photo", sc["image"], 0.0)
            real += 1
            continue
        if sc.get("pixabay_id"):  # a specific, hand-checked Pixabay video
            sc["_media"] = pixabay_video_by_id(sc["pixabay_id"], work, sc.get("offset", 0.0))
            if sc["_media"]:
                real += 1
                continue
            print(f"WARNING: pixabay id {sc['pixabay_id']} failed; falling back to query", file=sys.stderr)
        sc["_media"] = stock_media(q, sc["dur"], work, used, sc.get("media", "video"), sc.get("source")) if q else None
        if q and sc["_media"] is None:
            print(f"WARNING: no real footage for query {q!r}; scene falls back to emoji", file=sys.stderr)
        real += sc["_media"] is not None
    part = Particles()
    files, t0 = [], 0
    for i, sc in enumerate(scenes):
        f = os.path.join(work, f"s{i:02d}.mp4")
        render_scene(sc, i, len(scenes), t0, total, f, pal, part)
        files.append(f); t0 += sc["dur"]
    with open(os.path.join(work, "list.txt"), "w") as fh:
        fh.writelines(f"file '{os.path.abspath(f)}'\n" for f in files)
    mix = voice / (np.abs(voice).max() + 1e-6) * 0.9 if np.abs(voice).max() > 0 else voice
    mus = music(total)[: len(mix)]
    if len(mus) < len(mix):
        mus = np.pad(mus, (0, len(mix) - len(mus)))
    starts = list(np.cumsum([0] + [sc["dur"] for sc in scenes[:-1]]))
    fx = sfx(starts, total)[: len(mix)]
    if len(fx) < len(mix):
        fx = np.pad(fx, (0, len(mix) - len(fx)))
    mix = np.clip(mix + mus * (0.2 if spec.get("style") == "native" else 0.35) + fx * float(os.environ.get("MQ_SFX", "0.5")), -1, 1)
    wavp = os.path.join(work, "mix.wav")
    with wave.open(wavp, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes((mix * 32767).astype(np.int16).tobytes())
    tmp = out + ".tmp.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", os.path.join(work, "list.txt"), "-i", wavp,
                    "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart",
                    "-shortest", tmp], check=True)
    os.replace(tmp, out)
    print(json.dumps({"out": out, "duration": round(total, 2), "tts": sorted(engine_used), "real_media_scenes": f"{real}/{len(scenes)}",
                      "video_scenes": f"{sum(1 for sc in scenes if (sc.get('_media') or ('',))[0] == 'video')}/{len(scenes)}",
                      "credits": MEDIA_CREDITS}, ensure_ascii=False))

def still(spec_path, scene_idx, t, png):
    """Render a single frame for checking layout."""
    spec = json.load(open(spec_path)); sc = spec["scenes"][scene_idx]
    sc["chunks"] = [{"text": c, "s": i * 1.0, "e": i * 1.0 + 0.9} for i, c in enumerate(chunks_of(sc["text"]))]
    sc["dur"] = 1 / FPS
    global FPS_
    tmpd = "/tmp/_still"; os.makedirs(tmpd, exist_ok=True)
    # quick path: reuse render loop by rendering one frame at t
    pal = spec.get("palette", [[20, 30, 90], [120, 30, 140]])
    import types
    sc2 = dict(sc); sc2["dur"] = t + 1 / FPS
    render_scene(sc2, scene_idx, 1, 0, 40, tmpd + "/x.mp4", pal, Particles())
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-sseof", "-0.05", "-i", tmpd + "/x.mp4", "-frames:v", "1", png], check=True)

if __name__ == "__main__":
    if sys.argv[1] == "still":
        still(sys.argv[2], int(sys.argv[3]), float(sys.argv[4]), sys.argv[5])
    elif sys.argv[1] == "preview":
        build(sys.argv[2], sys.argv[3], preview=True)
    else:
        build(sys.argv[1], sys.argv[2])
