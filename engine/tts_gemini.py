"""Gemini (Google AI Studio) TTS for the Maraqloid engine.

Free tier note: Gemini TTS models allow only a handful of requests per day on the
free tier (~10 RPD reported), so the whole video script is synthesized in ONE
request and then split into scenes by detecting pauses. If the split fails, it
falls back to one request per scene. Results are cached on disk so re-renders
don't spend quota.

Env:
  MQ_GEMINI_KEY (or GEMINI_API_KEY)  API key from https://aistudio.google.com/apikey
  MQ_GEMINI_MODEL   default gemini-3.1-flash-tts-preview
  MQ_GEMINI_VOICE   default Charon   (any of the 30 prebuilt voices, e.g. Kore, Puck, Fenrir)
  MQ_GEMINI_STYLE   optional delivery instruction, e.g. "enerjili, maraqlı, sürətli"
  MQ_GEMINI_API     "generate" (generateContent) | "interactions" | auto (default)
  MQ_GEMINI_SPEED   playback tempo multiplier applied with ffmpeg atempo, default 1.25
"""
import base64, hashlib, json, os, re, subprocess, sys, time, urllib.error, urllib.request
import numpy as np

SR = 24000
BASE = "https://generativelanguage.googleapis.com/v1beta"


class QuotaExhausted(RuntimeError):
    pass


def _key():
    return os.environ.get("MQ_GEMINI_KEY") or os.environ.get("GEMINI_API_KEY")


def available():
    return bool(_key())


def _decode(raw, mime):
    """Bytes from the API -> float32 mono @SR."""
    m = (mime or "").lower()
    if "l16" in m or "pcm" in m:
        rate = re.search(r"rate=(\d+)", m)
        args = ["-f", "s16le", "-ar", rate.group(1) if rate else "24000", "-ac", "1"]
    else:
        args = []  # wav/mp3: let ffmpeg probe
    speed = float(os.environ.get("MQ_GEMINI_SPEED", "1.25"))
    af = ["-af", f"atempo={speed}"] if abs(speed - 1.0) > 1e-3 else []
    p = subprocess.run(["ffmpeg", "-loglevel", "error", *args, "-i", "pipe:0", *af,
                        "-f", "f32le", "-ac", "1", "-ar", str(SR), "pipe:1"],
                       input=raw, capture_output=True, check=True)
    return np.frombuffer(p.stdout, np.float32).copy()


def _post(url, body):
    req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                 headers={"x-goog-api-key": _key(), "Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=180).read())


def _req_generate(model, text, voice, style):
    prompt = f"{style}:\n{text}" if style else text
    body = {"contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseModalities": ["AUDIO"],
                                 "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}}}
    d = _post(f"{BASE}/models/{model}:generateContent", body)
    for part in d["candidates"][0]["content"]["parts"]:
        inl = part.get("inlineData") or part.get("inline_data")
        if inl:
            return base64.b64decode(inl["data"]), inl.get("mimeType") or inl.get("mime_type")
    raise RuntimeError("no audio in generateContent response")


def _req_interactions(model, text, voice, style):
    content = {"type": "text", "text": text}
    if style:
        content["annotations"] = [{"type": "speech_metadata", "style": style}]
    body = {"model": model, "input": [{"type": "user_input", "content": [content]}],
            "response_format": {"type": "audio"},
            "generation_config": {"speech_config": [{"voice": voice}]}}
    d = _post(f"{BASE}/interactions", body)
    audio = [c for s in d.get("steps", []) if s.get("type") == "model_output"
             for c in s.get("content", []) if c.get("type") == "audio"]
    if not audio:
        raise RuntimeError("no audio in interactions response")
    return base64.b64decode(audio[-1]["data"]), audio[-1].get("mime_type", "audio/wav")


def synth(text, cache_dir=None):
    """One TTS request -> float32 mono @SR. Cached by (model, voice, style, text)."""
    model = os.environ.get("MQ_GEMINI_MODEL", "gemini-3.1-flash-tts-preview")
    voice = os.environ.get("MQ_GEMINI_VOICE", "Charon")
    style = os.environ.get("MQ_GEMINI_STYLE", "").strip()
    api = os.environ.get("MQ_GEMINI_API", "auto")
    h = hashlib.sha1(json.dumps([model, voice, style, text]).encode()).hexdigest()[:16]
    cpath = os.path.join(cache_dir, f"gemini_{h}.bin") if cache_dir else None
    if cpath and os.path.exists(cpath):
        with open(cpath, "rb") as f:
            mime, raw = f.readline().decode().strip(), f.read()
        return _decode(raw, mime)
    order = {"generate": [_req_generate], "interactions": [_req_interactions]}.get(
        api, [_req_generate, _req_interactions])
    last = None
    for fn in order:
        for attempt in range(3):
            try:
                raw, mime = fn(model, text, voice, style)
                if cpath:
                    os.makedirs(cache_dir, exist_ok=True)
                    with open(cpath, "wb") as f:
                        f.write((mime or "") .encode() + b"\n" + raw)
                return _decode(raw, mime)
            except urllib.error.HTTPError as e:
                msg = e.read().decode(errors="replace")[:600]
                last = RuntimeError(f"{fn.__name__} HTTP {e.code}: {msg}")
                if e.code == 429 and re.search(r"per ?day|PerDay|_requests", msg):
                    raise QuotaExhausted(str(last))
                if e.code in (429, 500, 502, 503, 504):
                    time.sleep(8 * (attempt + 1)); continue
                break  # 400/404 etc: try the other API style
            except Exception as e:
                last = e
                time.sleep(3)
    raise RuntimeError(f"Gemini TTS failed: {last}")


# ---------------- pause detection / alignment ----------------
def silences(a, thr_db=-38, min_len=0.14, hop=0.01):
    """Return [(start, end)] seconds of quiet regions inside the speech."""
    n = int(hop * SR)
    if len(a) < n:
        return []
    fr = a[: len(a) // n * n].reshape(-1, n)
    rms = np.sqrt((fr ** 2).mean(1) + 1e-12)
    db = 20 * np.log10(rms / (rms.max() + 1e-9))
    quiet = db < thr_db
    out, i = [], 0
    while i < len(quiet):
        if quiet[i]:
            j = i
            while j < len(quiet) and quiet[j]:
                j += 1
            if (j - i) * hop >= min_len:
                out.append((i * hop, j * hop))
            i = j
        else:
            i += 1
    return out


def speech_span(a, thr=0.01):
    idx = np.where(np.abs(a) > thr)[0]
    return (idx[0] / SR, idx[-1] / SR) if len(idx) else (0.0, len(a) / SR)


def _weight(s):
    return max(1, len(re.sub(r"\s+", "", s)))


def pick_boundaries(expected, gaps, min_gap=0.22):
    """Monotone assignment of each expected boundary time to a distinct gap (DP, min total distance)."""
    gaps = [g for g in gaps if g[1] - g[0] >= min_gap]
    k, m = len(expected), len(gaps)
    if k == 0:
        return []
    if m < k:
        return None
    mid = [(g[0] + g[1]) / 2 for g in gaps]
    INF = 1e18
    dp = np.full((k + 1, m + 1), INF); dp[0, :] = 0
    for i in range(1, k + 1):
        for j in range(i, m + 1):
            # longer pauses are preferred: subtract a bonus proportional to length
            cost = abs(mid[j - 1] - expected[i - 1]) - 0.5 * (gaps[j - 1][1] - gaps[j - 1][0])
            dp[i, j] = min(dp[i, j - 1], dp[i - 1, j - 1] + cost)
    res, j = [], m
    for i in range(k, 0, -1):
        while dp[i, j] == dp[i, j - 1]:
            j -= 1
        res.append(gaps[j - 1]); j -= 1
    return res[::-1]


def split_scenes(a, texts, max_err=1.8):
    """Split one long recording into len(texts) pieces at pauses. Returns list of arrays or None."""
    s0, s1 = speech_span(a)
    w = np.array([_weight(t) for t in texts], float)
    cum = np.cumsum(w)[:-1] / w.sum()
    expected = list(s0 + cum * (s1 - s0))
    gaps = [g for g in silences(a) if s0 < g[0] and g[1] < s1]
    b = pick_boundaries(expected, gaps)
    if b is None:
        return None
    if any(abs((g[0] + g[1]) / 2 - e) > max_err for g, e in zip(b, expected)):
        return None
    cuts = [0] + [int((g[0] + g[1]) / 2 * SR) for g in b] + [len(a)]
    return [a[cuts[i]: cuts[i + 1]] for i in range(len(texts))]


def chunk_times(a, chunks, snap=0.35):
    """Caption timings for chunks within one scene's audio: proportional to letters, snapped to pauses."""
    s0, s1 = speech_span(a)
    w = np.array([_weight(c) for c in chunks], float)
    edges = list(s0 + np.concatenate([[0], np.cumsum(w) / w.sum()]) * (s1 - s0))
    mids = [(g[0] + g[1]) / 2 for g in silences(a, min_len=0.08) if s0 < g[0] and g[1] < s1]
    for i in range(1, len(edges) - 1):
        near = [m for m in mids if abs(m - edges[i]) <= snap and edges[i - 1] < m < edges[i + 1]]
        if near:
            edges[i] = min(near, key=lambda m: abs(m - edges[i]))
    return [{"text": c, "s": edges[i], "e": edges[i + 1]} for i, c in enumerate(chunks)]


def scenes_audio(texts, chunker, cache_dir=None):
    """All scenes -> [(audio, chunks)]. One request if possible, else one per scene."""
    full = "\n\n".join(t.strip() for t in texts)
    parts = None
    if len(texts) > 1:
        try:
            a = synth(full, cache_dir)
            parts = split_scenes(a, texts)
            if parts is None:
                print("gemini: could not split full script at pauses, falling back to per-scene", file=sys.stderr)
        except QuotaExhausted:
            raise
    if parts is None:
        parts = [synth(t, cache_dir) for t in texts]
    out = []
    for a, t in zip(parts, texts):
        s0, s1 = speech_span(a)
        a = a[max(0, int(s0 * SR) - 600): int(s1 * SR) + 2400]
        out.append((a, chunk_times(a, chunker(t))))
    return out
