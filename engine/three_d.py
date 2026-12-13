"""Maraqloid 3D layer: real 3D objects rendered on the CPU (no GPU, no Blender), composited into the video.

The rasterizer is a ~120-line C file (r3d.c) compiled with gcc on first use and cached in ~/.cache/maraqloid.

Spec usage (per scene):
  "model3d": {"type": "emoji", "emoji": "🐙"}                 puffy 3D (inflated) emoji, sways left/right
  "model3d": {"type": "text", "text": "8848 M"}                 puffy 3D yellow text
  "model3d": {"type": "planet", "kind": "saturn"}               earth | mars | jupiter | saturn | moon | sun | venus | neptune
  "model3d": {"type": "dna"}  /  {"type": "atom"}  /  {"type": "gem"}
  "model3d": {"type": "obj", "path": "/path/model.obj", "color": [r,g,b]}
Optional keys: "size" (px, default 640), "x", "y" (centre, default 540 / 820), "spin" (deg/s, continuous turn),
               "sway" (deg, back-and-forth turn), "tilt" (deg), "glow" (true/false).
"""
import ctypes, hashlib, math, os, subprocess
import numpy as np
import cv2
from PIL import Image

_HERE = os.path.dirname(os.path.abspath(__file__))
_lib = None


def _load_lib():
    global _lib
    if _lib is not None:
        return _lib
    src = os.path.join(_HERE, "r3d.c")
    code = open(src, "rb").read()
    cache = os.path.expanduser("~/.cache/maraqloid")
    os.makedirs(cache, exist_ok=True)
    so = os.path.join(cache, f"r3d_{hashlib.sha1(code).hexdigest()[:12]}.so")
    if not os.path.exists(so):
        subprocess.run(["gcc", "-O3", "-march=native", "-ffast-math", "-shared", "-fPIC", src, "-o", so + ".tmp", "-lm"], check=True)
        os.replace(so + ".tmp", so)
    lib = ctypes.CDLL(so)
    P = ctypes.c_void_p
    lib.r3d_draw.argtypes = [ctypes.c_int, ctypes.c_int, P, P, ctypes.c_int, P, ctypes.c_int, P, P, ctypes.c_int, ctypes.c_int, P]
    lib.r3d_draw.restype = None
    _lib = lib
    return lib


# ---------------------------------------------------------------- meshes
class Mesh:
    def __init__(self, v, n, tri, uv=None, col=None, tex=None, **mat):
        self.v = np.asarray(v, np.float32)
        self.n = np.asarray(n, np.float32)
        self.tri = np.ascontiguousarray(tri, np.int32)
        self.uv = np.zeros((len(self.v), 2), np.float32) if uv is None else np.asarray(uv, np.float32)
        c = np.ones((len(self.v), 3), np.float32) if col is None else np.asarray(col, np.float32)
        if c.ndim == 1:
            c = np.tile(c[None, :], (len(self.v), 1))
        self.col = c
        self.tex = None if tex is None else np.ascontiguousarray(tex, np.uint8)
        self.mat = dict(spec=0.35, shin=40.0, rim=0.35, emissive=0.0)
        self.mat.update(mat)


def merge(meshes):
    """Merge meshes that share one material/texture into one draw call."""
    off, V, N, T, UV, C = 0, [], [], [], [], []
    for m in meshes:
        V.append(m.v); N.append(m.n); UV.append(m.uv); C.append(m.col); T.append(m.tri + off); off += len(m.v)
    m0 = meshes[0]
    return Mesh(np.concatenate(V), np.concatenate(N), np.concatenate(T), np.concatenate(UV), np.concatenate(C), m0.tex, **m0.mat)


def grid_tris(rows, cols, wrap=False):
    r, c = np.meshgrid(np.arange(rows - 1), np.arange(cols - 1 if not wrap else cols), indexing="ij")
    c2 = (c + 1) % cols if wrap else c + 1
    a, b, d, e = r * cols + c, r * cols + c2, (r + 1) * cols + c, (r + 1) * cols + c2
    return np.concatenate([np.stack([a, d, b], -1).reshape(-1, 3), np.stack([b, d, e], -1).reshape(-1, 3)])


def sphere(r=1.0, nu=96, nv=48, center=(0, 0, 0), **kw):
    th = np.linspace(0, np.pi, nv + 1)
    ph = np.linspace(0, 2 * np.pi, nu + 1)
    T, Ph = np.meshgrid(th, ph, indexing="ij")
    n = np.stack([np.sin(T) * np.cos(Ph), np.cos(T), -np.sin(T) * np.sin(Ph)], -1).reshape(-1, 3)
    uv = np.stack([Ph / (2 * np.pi), T / np.pi], -1).reshape(-1, 2)
    return Mesh(n * r + np.asarray(center), n, grid_tris(nv + 1, nu + 1), uv, **kw)


def tube(path, r=0.06, m=14, **kw):
    path = np.asarray(path, np.float64)
    tg = np.gradient(path, axis=0)
    tg /= np.linalg.norm(tg, axis=1, keepdims=True) + 1e-9
    up = np.array([0, 1.0, 0]) if abs(tg[0, 1]) < 0.9 else np.array([1.0, 0, 0])
    V, N = [], []
    a = np.linspace(0, 2 * np.pi, m, endpoint=False)
    nrm = np.cross(tg[0], up); nrm /= np.linalg.norm(nrm)
    for i in range(len(path)):
        nrm = nrm - tg[i] * np.dot(nrm, tg[i]); nrm /= np.linalg.norm(nrm) + 1e-9   # parallel transport
        bn = np.cross(tg[i], nrm)
        ring = np.cos(a)[:, None] * nrm + np.sin(a)[:, None] * bn
        N.append(ring); V.append(path[i] + ring * r)
    V, N = np.concatenate(V), np.concatenate(N)
    tri = grid_tris(len(path), m, wrap=True)
    # end caps (flat fans)
    caps_v, caps_n, caps_t, base = [], [], [], len(V)
    for end, sgn in ((0, -1), (len(path) - 1, 1)):
        caps_v.append(path[end][None]); caps_n.append((tg[end] * sgn)[None])
        c = base; base += 1
        ring = np.arange(m) + end * m
        caps_t.append(np.stack([np.full(m, c), ring, np.roll(ring, -1)], -1))
    V = np.concatenate([V] + caps_v); N = np.concatenate([N] + caps_n)
    # cap vertices use the side normals of their ring; fine for thin tubes
    return Mesh(V, N, np.concatenate([tri] + caps_t), **kw)


def torus(R=1.0, r=0.03, nu=96, nv=12, **kw):
    u = np.linspace(0, 2 * np.pi, nu, endpoint=False)
    v = np.linspace(0, 2 * np.pi, nv, endpoint=False)
    U, Vv = np.meshgrid(u, v, indexing="ij")
    n = np.stack([np.cos(Vv) * np.cos(U), np.sin(Vv), np.cos(Vv) * np.sin(U)], -1)
    c = np.stack([np.cos(U), np.zeros_like(U), np.sin(U)], -1) * R
    tri = grid_tris(nu + 1, nv, wrap=True)
    V = np.concatenate([(c + n * r).reshape(-1, 3), (c + n * r)[:1].reshape(-1, 3)])
    N = np.concatenate([n.reshape(-1, 3), n[:1].reshape(-1, 3)])
    return Mesh(V, N, tri, **kw)


def annulus(r0, r1, n=160, **kw):
    a = np.linspace(0, 2 * np.pi, n, endpoint=False)
    inner = np.stack([np.cos(a) * r0, np.zeros(n), np.sin(a) * r0], -1)
    outer = np.stack([np.cos(a) * r1, np.zeros(n), np.sin(a) * r1], -1)
    V = np.concatenate([inner, outer])
    N = np.tile([[0, 1.0, 0]], (2 * n, 1))
    i = np.arange(n); j = (i + 1) % n
    tri = np.concatenate([np.stack([i, i + n, j], -1), np.stack([j, i + n, j + n], -1)])
    return Mesh(V, N, tri, **kw)


def _bleed(rgba):
    """Push colours out under transparent pixels so bilinear sampling at the edge has no dark fringe."""
    a = rgba[..., 3:4].astype(np.float32) / 255
    rgb = rgba[..., :3].astype(np.float32)
    out = rgb.copy()
    pm, aa = rgb * a, a.copy()
    for k in (3, 9, 27):
        pm_b = cv2.GaussianBlur(pm, (0, 0), k); a_b = cv2.GaussianBlur(aa, (0, 0), k)[..., None]
        fill = pm_b / np.maximum(a_b, 1e-4)
        out = np.where(a < 0.5, np.where(a_b > 0.02, fill, out), out)
    res = rgba.copy()
    res[..., :3] = np.clip(np.where(a > 0.5, rgb, out), 0, 255).astype(np.uint8)
    res[..., 3] = 255
    return res


def inflate(img, grid=220, puff=0.22, **kw):
    """Turn a flat RGBA picture (emoji, text) into a closed, puffy 3D shape ("balloon" look) using its alpha."""
    img = img.convert("RGBA")
    s = (grid - 8) / max(img.size)
    w, h = max(2, int(img.width * s)), max(2, int(img.height * s))
    small = np.zeros((h + 8, w + 8, 4), np.uint8)
    small[4:4 + h, 4:4 + w] = np.asarray(img.resize((w, h), Image.LANCZOS))
    a = cv2.GaussianBlur(small[..., 3].astype(np.float32) / 255, (0, 0), 0.7)
    mask = (a > 0.5).astype(np.uint8)
    # drop specks so tiny islands don't become needles
    nlab, lab, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    for k in range(1, nlab):
        if stats[k, cv2.CC_STAT_AREA] < 6:
            mask[lab == k] = 0
    dt = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
    R = max(2.0, min(dt.max(), grid * 0.16))
    sN = np.clip(dt / R, 0, 1)
    hgt = np.sqrt(np.clip(sN * (2 - sN), 0, 1)) * R * puff * 4.0
    hgt = cv2.GaussianBlur(hgt, (0, 0), 1.2) * mask
    hgt[dt <= 1.0] = 0.0
    gy, gx = np.gradient(cv2.GaussianBlur(a, (0, 0), 1.0))
    rows, cols = mask.shape
    yy, xx = np.mgrid[0:rows, 0:cols].astype(np.float32)
    # snap rim vertices onto the alpha = 0.5 contour (smooth silhouette instead of grid stairs)
    g2 = gx * gx + gy * gy + 1e-6
    rim = (dt <= 1.5) & (mask > 0)
    d = np.clip((a - 0.5) / g2, -1.2, 1.2)
    X = xx - np.where(rim, d * gx, 0); Y = yy - np.where(rim, d * gy, 0)
    hy, hx = np.gradient(hgt)
    sc = 2.0 / max(rows, cols)
    cx, cy = cols / 2, rows / 2
    idx = -np.ones(mask.shape, np.int64)
    inside = mask > 0
    nin = int(inside.sum())
    idx[inside] = np.arange(nin)
    px, py, pz = (X[inside] - cx) * sc, -(Y[inside] - cy) * sc, hgt[inside] * sc
    nf = np.stack([-hx[inside], hy[inside], np.ones(nin)], -1)
    nf /= np.linalg.norm(nf, axis=1, keepdims=True)
    uv = np.stack([X[inside] / cols, Y[inside] / rows], -1)
    V = np.concatenate([np.stack([px, py, pz], -1), np.stack([px, py, -pz], -1)])
    N = np.concatenate([nf, nf * [1, 1, -1]])
    UV = np.concatenate([uv, uv])
    a00, a01, a10, a11 = idx[:-1, :-1], idx[:-1, 1:], idx[1:, :-1], idx[1:, 1:]
    t1 = np.stack([a00, a10, a01], -1).reshape(-1, 3)
    t2 = np.stack([a01, a10, a11], -1).reshape(-1, 3)
    T = np.concatenate([t1, t2])
    T = T[(T >= 0).all(1)]
    T = np.concatenate([T, T[:, ::-1] + nin])
    tex = _bleed(np.asarray(img.resize((min(1024, img.width), min(1024, img.height)), Image.LANCZOS)))
    return Mesh(V, N, T, UV, None, tex, **kw)


def flat_faceted(V, tri, cols):
    V = np.asarray(V, np.float64)
    P = V[tri].reshape(-1, 3)
    fn = np.cross(V[tri[:, 1]] - V[tri[:, 0]], V[tri[:, 2]] - V[tri[:, 0]])
    fn /= np.linalg.norm(fn, axis=1, keepdims=True) + 1e-9
    N = np.repeat(fn, 3, axis=0)
    C = np.repeat(np.asarray(cols, np.float32), 3, axis=0)
    return P, N, np.arange(len(P)).reshape(-1, 3), C


def load_obj(path):
    vs, vns, faces = [], [], []
    for line in open(path, encoding="utf-8", errors="ignore"):
        p = line.split()
        if not p:
            continue
        if p[0] == "v":
            vs.append([float(x) for x in p[1:4]])
        elif p[0] == "f":
            ids = [int(q.split("/")[0]) for q in p[1:]]
            ids = [i - 1 if i > 0 else len(vs) + i for i in ids]
            for k in range(1, len(ids) - 1):
                faces.append([ids[0], ids[k], ids[k + 1]])
    V = np.array(vs, np.float64); T = np.array(faces, np.int64)
    V -= (V.max(0) + V.min(0)) / 2
    V /= np.abs(V).max() + 1e-9
    fn = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]])
    N = np.zeros_like(V)
    for k in range(3):
        np.add.at(N, T[:, k], fn)
    N /= np.linalg.norm(N, axis=1, keepdims=True) + 1e-9
    return V, N, T


# ---------------------------------------------------------------- procedural textures
def _vnoise3(p, seed=0):
    """Smooth 3D value noise, p: (...,3) -> (...)"""
    rng = np.random.default_rng(seed)
    perm = rng.permutation(256); perm = np.concatenate([perm, perm])
    vals = rng.random(256)
    pi = np.floor(p).astype(np.int64); pf = p - pi
    w = pf * pf * (3 - 2 * pf)
    xi, yi, zi = pi[..., 0] & 255, pi[..., 1] & 255, pi[..., 2] & 255

    def h(dx, dy, dz):
        return vals[perm[perm[perm[xi + dx] + yi + dy] + zi + dz]]
    out = 0
    for dx in (0, 1):
        wx = w[..., 0] if dx else 1 - w[..., 0]
        for dy in (0, 1):
            wy = w[..., 1] if dy else 1 - w[..., 1]
            for dz in (0, 1):
                wz = w[..., 2] if dz else 1 - w[..., 2]
                out = out + wx * wy * wz * h(dx, dy, dz)
    return out


def fbm(p, oct=5, seed=0):
    s, amp, tot = 0, 0.5, 0
    for o in range(oct):
        s = s + amp * _vnoise3(p * (2 ** o), seed + o)
        tot += amp; amp *= 0.5
    return s / tot


def _sphere_dirs(tw=1024, th=512):
    u = (np.arange(tw) + 0.5) / tw * 2 * np.pi
    v = (np.arange(th) + 0.5) / th * np.pi
    V, U = np.meshgrid(v, u, indexing="ij")
    return np.stack([np.sin(V) * np.cos(U), np.cos(V), -np.sin(V) * np.sin(U)], -1), V


def _ramp(x, stops):
    xs = np.array([s[0] for s in stops]); cs = np.array([s[1] for s in stops], np.float64)
    return np.stack([np.interp(x, xs, cs[:, k]) for k in range(3)], -1)


_tex_cache = {}


def planet_texture(kind):
    if kind in _tex_cache:
        return _tex_cache[kind]
    d, lat = _sphere_dirs()
    y = d[..., 1]
    if kind == "earth":
        n = fbm(d * 1.6 + 3.1, 6, 11)
        land = n > 0.52
        ocean = _ramp(n, [(0.2, (10, 40, 110)), (0.52, (30, 110, 190))])
        landc = _ramp(n, [(0.52, (70, 140, 60)), (0.62, (120, 150, 70)), (0.72, (150, 120, 80)), (0.85, (235, 235, 235))])
        desert = fbm(d * 3 + 9, 3, 5) > 0.64
        landc = np.where((desert & (np.abs(y) < 0.5))[..., None], [[[200, 170, 110]]], landc)
        c = np.where(land[..., None], landc, ocean)
        ice = np.abs(y) > 0.86 + 0.05 * fbm(d * 4, 2, 3)
        c = np.where(ice[..., None], [[[240, 245, 250]]], c)
        cl = np.clip((fbm(d * 2.5 + 1.7, 5, 21) - 0.56) * 3.0, 0, 0.8)[..., None]
        c = c * (1 - cl) + 255 * cl
    elif kind == "mars":
        n = fbm(d * 2.0, 6, 4)
        c = _ramp(n, [(0.25, (120, 50, 30)), (0.5, (190, 90, 50)), (0.7, (220, 140, 90))])
        c = np.where((np.abs(y) > 0.92)[..., None], [[[245, 240, 235]]], c)
    elif kind in ("jupiter", "saturn", "neptune", "venus"):
        warp = fbm(d * np.array([3, 1.2, 3]) + 2.0, 4, 7)
        b = y * (9 if kind == "jupiter" else 6) + warp * (2.2 if kind == "jupiter" else 1.2)
        x = 0.5 + 0.5 * np.sin(b * 2.0) * 0.8 + 0.2 * (fbm(d * 6, 3, 9) - 0.5)
        stops = {"jupiter": [(0, (140, 90, 60)), (0.45, (200, 160, 120)), (0.75, (235, 220, 195)), (1, (180, 120, 80))],
                 "saturn": [(0, (190, 160, 110)), (0.5, (225, 200, 150)), (1, (240, 225, 190))],
                 "neptune": [(0, (30, 60, 160)), (0.5, (60, 110, 210)), (1, (130, 180, 240))],
                 "venus": [(0, (190, 150, 90)), (0.5, (225, 195, 140)), (1, (245, 230, 190))]}[kind]
        c = _ramp(x, stops)
        if kind == "jupiter":  # great red spot
            u0 = np.array([math.cos(1.0) * 0.93, -0.36, -math.sin(1.0) * 0.93])
            dd = np.linalg.norm((d - u0) * np.array([1, 2.2, 1]), axis=-1)
            spot = np.clip((0.22 - dd) / 0.06, 0, 1)[..., None]
            c = c * (1 - spot) + np.array([190, 80, 55]) * spot
    elif kind == "moon":
        n = fbm(d * 2.5, 6, 13)
        c = _ramp(n, [(0.3, (90, 90, 95)), (0.55, (160, 160, 160)), (0.8, (215, 215, 210))])
        rng = np.random.default_rng(2)
        for _ in range(60):
            cdir = rng.normal(size=3); cdir /= np.linalg.norm(cdir)
            rr = rng.uniform(0.04, 0.16)
            dist = np.linalg.norm(d - cdir, axis=-1)
            ring = np.clip(1 - np.abs(dist - rr) / (rr * 0.25), 0, 1)
            inner = np.clip((rr - dist) / (rr * 0.3), 0, 1)
            c = c * (1 - 0.25 * inner[..., None]) + 40 * ring[..., None]
    elif kind == "sun":
        n = fbm(d * 4.0, 5, 17)
        c = _ramp(n, [(0.3, (230, 90, 10)), (0.55, (255, 170, 30)), (0.8, (255, 240, 150))])
    else:
        c = np.full(d.shape, 200.0)
    tex = np.dstack([np.clip(c, 0, 255).astype(np.uint8), np.full(d.shape[:2], 255, np.uint8)])
    _tex_cache[kind] = tex
    return tex


# ---------------------------------------------------------------- presets
def rot(ax, deg):
    a = math.radians(deg); c, s = math.cos(a), math.sin(a)
    if ax == "x":
        return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])
    if ax == "y":
        return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


class Model3D:
    """Builds a preset once, then renders it as an RGBA sprite for any time t."""

    def __init__(self, cfg, image=None):
        self.cfg = cfg
        self.kind = cfg.get("type", "emoji")
        self.S = int(cfg.get("size", 640))
        self.parts = self._build(image)
        r = max(float(np.linalg.norm(m.v, axis=1).max()) for m in self.parts if len(m.v))
        self.norm = 1.0 / max(r, 1e-6)
        if self.kind == "planet" and cfg.get("kind") == "saturn":
            self.norm *= 1.15  # rings are thin; let the disc fill more of the box
        defaults = {"emoji": dict(sway=32, spin=0, tilt=8), "text": dict(sway=28, spin=0, tilt=10),
                    "planet": dict(sway=0, spin=0, tilt=12), "dna": dict(sway=0, spin=60, tilt=0),
                    "atom": dict(sway=30, spin=0, tilt=0), "gem": dict(sway=0, spin=45, tilt=18),
                    "obj": dict(sway=0, spin=40, tilt=15)}.get(self.kind, {})
        self.spin = float(cfg.get("spin", defaults.get("spin", 0)))
        self.sway = float(cfg.get("sway", defaults.get("sway", 0)))
        self.tilt = float(cfg.get("tilt", defaults.get("tilt", 0)))
        self.glow = cfg.get("glow", self.kind in ("emoji", "text", "planet", "atom", "gem", "dna"))

    def _build(self, image):
        k = self.kind
        if k in ("emoji", "text"):
            return [inflate(image, grid=int(self.cfg.get("grid", 220)), puff=float(self.cfg.get("puff", 0.22)),
                            spec=0.45, shin=50, rim=0.3)]
        if k == "planet":
            kind = self.cfg.get("kind", "earth")
            em = 1.0 if kind == "sun" else 0.0
            parts = [sphere(1.0, 128, 64, tex=planet_texture(kind), spec=0.0 if kind != "earth" else 0.25, shin=30,
                            rim=0.45 if kind != "sun" else 0.0, emissive=em)]
            if kind == "earth":
                parts[0].mat["rim_col"] = (0.45, 0.7, 1.0)
            if kind == "saturn":
                rings = []
                for r0, r1, col in ((1.25, 1.55, (0.75, 0.68, 0.55)), (1.58, 1.88, (0.88, 0.80, 0.64)), (1.95, 2.15, (0.70, 0.64, 0.54))):
                    rings.append(annulus(r0, r1, col=col))
                parts.append(merge(rings)); parts[-1].mat.update(spec=0.0, rim=0.0)
            return parts
        if k == "dna":
            n, turns, hgt, R = 160, 2.2, 3.4, 0.62
            s = np.linspace(0, 1, n)
            a = s * turns * 2 * np.pi
            y = (s - 0.5) * hgt
            s1 = np.stack([R * np.cos(a), y, R * np.sin(a)], -1)
            s2 = np.stack([R * np.cos(a + np.pi * 0.8), y, R * np.sin(a + np.pi * 0.8)], -1)
            parts = [tube(s1, 0.075, col=(0.25, 0.55, 1.0), spec=0.6, shin=60, rim=0.4),
                     tube(s2, 0.075, col=(0.75, 0.35, 1.0), spec=0.6, shin=60, rim=0.4)]
            pairs = [((1.0, 0.35, 0.35), (1.0, 0.85, 0.25)), ((0.3, 0.9, 0.5), (0.3, 0.75, 1.0))]
            rungs = []
            for i in range(6, n - 6, 8):
                ca, cb = pairs[(i // 8) % 2]
                if (i // 16) % 2:
                    ca, cb = cb, ca
                mid = (s1[i] + s2[i]) / 2
                rungs.append(tube([s1[i], mid], 0.05, col=ca)); rungs.append(tube([mid, s2[i]], 0.05, col=cb))
                rungs.append(sphere(0.1, 16, 8, center=s1[i], col=(0.35, 0.6, 1.0)))
                rungs.append(sphere(0.1, 16, 8, center=s2[i], col=(0.8, 0.45, 1.0)))
            m = merge(rungs); m.mat.update(spec=0.5, shin=50, rim=0.35)
            return parts + [m]
        if k == "atom":
            rng = np.random.default_rng(5)
            nuc = []
            for i in range(9):
                p = rng.normal(size=3); p = p / np.linalg.norm(p) * 0.2 * rng.random() ** 0.3
                nuc.append(sphere(0.17, 24, 12, center=p, col=(1.0, 0.3, 0.3) if i % 2 else (0.35, 0.55, 1.0)))
            m = merge(nuc); m.mat.update(spec=0.7, shin=70, rim=0.3)
            self._orbits = [rot("z", 60 * i) @ rot("x", 16) for i in range(3)]
            orbs = []
            for M in self._orbits:
                t_ = torus(1.0, 0.022, col=(0.55, 0.85, 1.0))
                t_.v = t_.v @ M.T; t_.n = t_.n @ M.T
                orbs.append(t_)
            o = merge(orbs); o.mat.update(spec=0.3, rim=0.6, emissive=0.45)
            self._electron = sphere(0.085, 20, 10, col=(1.0, 0.9, 0.3), spec=0.6, rim=0.5, emissive=0.5)
            return [m, o]
        if k == "gem":
            ring = lambda n, r, y, off=0: [(r * math.cos(2 * math.pi * (i + off) / n), y, r * math.sin(2 * math.pi * (i + off) / n)) for i in range(n)]
            V = [(0, 0.42, 0)] + ring(8, 0.55, 0.42) + ring(16, 1.0, 0.08, 0.25) + ring(16, 1.0, -0.02, 0.25) + [(0, -1.0, 0)]
            V = np.array(V); T = []
            for i in range(8):
                T.append([0, 1 + i, 1 + (i + 1) % 8])
            for i in range(8):  # crown: table edge to girdle (kite facets)
                a, b = 1 + i, 1 + (i + 1) % 8
                g0, g1, g2 = 9 + 2 * i, 9 + (2 * i + 1) % 16, 9 + (2 * i + 2) % 16
                T += [[a, g0, g1], [a, g1, b], [b, g1, g2]]
            for i in range(16):
                a, b = 9 + i, 9 + (i + 1) % 16
                c, d = 25 + i, 25 + (i + 1) % 16
                T += [[a, c, b], [b, c, d], [c, 41, d]]
            T = np.array(T)
            rng = np.random.default_rng(3)
            cols = np.clip(np.array([0.72, 0.9, 1.0]) + rng.normal(0, 0.12, (len(T), 3)) * [1, 0.6, 0.3], 0.35, 1.0)
            P, N, TT, C = flat_faceted(V, T, cols)
            return [Mesh(P, N, TT, None, C, spec=1.4, shin=90, rim=0.7)]
        if k == "obj":
            V, N, T = load_obj(self.cfg["path"])
            col = np.array(self.cfg.get("color", [200, 200, 210])) / 255
            return [Mesh(V, N, T, None, col, spec=0.5, shin=50, rim=0.4)]
        raise ValueError(f"unknown model3d type {k!r}")

    def frame(self, t, enter=1.0):
        """RGBA (straight alpha) PIL sprite of size S x S at time t (s). enter: 0..1 pop-in progress."""
        S, ss = self.S, 2
        Wp = S * ss
        lib = _load_lib()
        zbuf = np.full(Wp * Wp, 1e9, np.float32)
        out = np.zeros(Wp * Wp * 4, np.uint8)
        D, f = 4.6, 0.44 * Wp * 4.6
        cx = cy = Wp / 2
        sc = self.norm * max(0.01, enter)
        yaw = self.spin * t + self.sway * math.sin(t * 1.25)
        G = rot("x", self.tilt + 4 * math.sin(t * 0.9)) @ rot("y", yaw)
        if self.kind == "planet":
            G = rot("x", self.tilt) @ rot("z", 22 if self.cfg.get("kind") == "saturn" else 12) @ rot("y", 18 * t + 40)
        G = np.diag([1.0, 1.0, -1.0]) @ G          # object +z (front) faces the camera
        draws = [(m, np.eye(3), np.zeros(3)) for m in self.parts]
        if self.kind == "atom":
            for i, M in enumerate(self._orbits):
                ang = t * (2.2 + 0.4 * i) + i * 2.1
                p = M @ np.array([math.cos(ang), 0, math.sin(ang)])
                draws.append((self._electron, np.eye(3), p))
        keyd = np.array([-0.45, 0.65, -0.62]); keyd /= np.linalg.norm(keyd)
        filld = np.array([0.75, -0.15, -0.55]); filld /= np.linalg.norm(filld)
        for m, M, T in draws:
            L = G @ M
            pv = ((m.v @ L.T) + (G @ T)) * sc
            pv[:, 2] += D
            nv = m.n @ L.T
            sx = cx + f * pv[:, 0] / pv[:, 2]
            sy = cy - f * pv[:, 1] / pv[:, 2]
            vtx = np.ascontiguousarray(np.column_stack([sx, sy, pv[:, 2], nv, pv, m.uv, m.col]), np.float32)
            mt = m.mat
            rc = mt.get("rim_col", (0.75, 0.85, 1.0))
            P = np.array([*keyd, 0.95, 0.92, 0.88, *filld, 0.28, 0.32, 0.42, 0.36, 0.36, 0.42,
                          mt["spec"], mt["shin"], mt["rim"], *rc, mt["emissive"], 0, 0], np.float32)
            tex = m.tex
            lib.r3d_draw(Wp, Wp, zbuf.ctypes.data, out.ctypes.data, len(vtx), vtx.ctypes.data, len(m.tri), m.tri.ctypes.data,
                         tex.ctypes.data if tex is not None else None, 0 if tex is None else tex.shape[1],
                         0 if tex is None else tex.shape[0], P.ctypes.data)
        img = cv2.resize(out.reshape(Wp, Wp, 4), (S, S), interpolation=cv2.INTER_AREA)
        a = img[..., 3:4].astype(np.float32)
        rgb = np.where(a > 0, img[..., :3].astype(np.float32) * 255 / np.maximum(a, 1), 0)
        img[..., :3] = np.clip(rgb, 0, 255).astype(np.uint8)
        return Image.fromarray(img, "RGBA")


_glow_cache = {}


def glow_sprite(size, color=(255, 255, 255), alpha=70):
    k = (size, color, alpha)
    if k not in _glow_cache:
        g = int(size * 1.5)
        y, x = np.mgrid[0:g, 0:g].astype(np.float32)
        r = np.sqrt((x - g / 2) ** 2 + (y - g / 2) ** 2) / (g / 2)
        a = (np.clip(1 - r, 0, 1) ** 2 * alpha).astype(np.uint8)
        arr = np.dstack([np.full((g, g), c, np.uint8) for c in color] + [a])
        _glow_cache[k] = Image.fromarray(arr, "RGBA")
    return _glow_cache[k]
