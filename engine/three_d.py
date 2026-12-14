"""Maraqloid 3D layer v2: cinematic, physically based 3D objects rendered on the CPU (no GPU, no Blender).

r3d.c (compiled with gcc on first use, cached in ~/.cache/maraqloid) shades in linear HDR: GGX specular,
studio reflections, real planet textures, Earth night lights, ring shadows. Python adds bloom and ACES
filmic tone mapping, like a film/broadcast render.

Spec usage (per scene):
  "model3d": {"type": "planet", "kind": "earth"}     earth | mars | jupiter | saturn | moon | sun | venus | neptune | mercury | uranus
  "model3d": {"type": "text", "text": "8848 M", "material": "gold"}     bevelled metal 3D text: gold | silver | chrome | white | dark | copper
  "model3d": {"type": "dna"}  /  {"type": "atom"}  /  {"type": "gem"}
  "model3d": {"type": "obj", "path": "/path/model.obj", "color": [r,g,b], "material": "silver"}
  "model3d": {"type": "emoji", "emoji": "🐙"}         stylised (toy-like) - avoid for a professional look
Optional: "turn" (deg, which side of a planet faces you), "size" (px, default 700), "x", "y" (centre, default 540 / 830), "spin" (deg/s), "sway" (deg), "tilt" (deg).
Planet textures: Earth = NASA Blue/Black Marble (public domain); other planets = Solar System Scope (CC BY 4.0) -> credit.
"""
import ctypes, hashlib, math, os, subprocess
import numpy as np
import cv2
from PIL import Image

_HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(_HERE, "assets", "planets")
CREDIT_SSS = "Planet textures: Solar System Scope (solarsystemscope.com), CC BY 4.0"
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
    P, I = ctypes.c_void_p, ctypes.c_int
    lib.r3d_draw.argtypes = [I, I, P, P, P, I, P, I, P, P, I, I, P, I, I, P, I, I, P, I, P]
    lib.r3d_draw.restype = None
    _lib = lib
    return lib


def srgb_to_lin(c):
    c = np.asarray(c, np.float32)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def clamp01(x):
    return max(0.0, min(1.0, x))


# ---------------------------------------------------------------- meshes
MAT = dict(rough=0.5, metal=0.0, spec=1.0, rim=0.0, rim_col=(0.6, 0.8, 1.0), emissive=0.0, env=1.0, blend=0, night=0.0)
MATERIALS = {  # name -> (albedo sRGB 0-1, metal, roughness)
    "gold": ((1.00, 0.80, 0.42), 1.0, 0.24), "silver": ((0.95, 0.95, 0.96), 1.0, 0.2), "chrome": ((0.92, 0.93, 0.95), 1.0, 0.07),
    "white": ((0.88, 0.88, 0.88), 0.0, 0.32), "dark": ((0.05, 0.05, 0.06), 0.0, 0.22), "copper": ((0.96, 0.62, 0.48), 1.0, 0.26),
}


class Mesh:
    def __init__(self, v, n, tri, uv=None, col=None, tex=None, **mat):
        self.v = np.asarray(v, np.float32)
        self.n = np.asarray(n, np.float32)
        self.tri = np.ascontiguousarray(tri, np.int32)
        self.uv = np.zeros((len(self.v), 2), np.float32) if uv is None else np.asarray(uv, np.float32)
        c = np.ones((len(self.v), 3), np.float32) if col is None else np.asarray(col, np.float32)
        if c.ndim == 1:
            c = np.tile(c[None, :], (len(self.v), 1))
        self.col = c  # linear
        self.tex = None if tex is None else np.ascontiguousarray(tex, np.uint8)
        self.tex2 = self.tex3 = self.ringp = None
        self.mat = dict(MAT)
        self.mat.update(mat)


def merge(meshes):
    off, V, N, T, UV, C = 0, [], [], [], [], []
    for m in meshes:
        V.append(m.v); N.append(m.n); UV.append(m.uv); C.append(m.col); T.append(m.tri + off); off += len(m.v)
    m0 = meshes[0]
    return Mesh(np.concatenate(V), np.concatenate(N), np.concatenate(T), np.concatenate(UV), np.concatenate(C), m0.tex, **m0.mat)


def grid_tris(rows, cols, wrap=False):
    r, c = np.meshgrid(np.arange(rows - 1), np.arange(cols if wrap else cols - 1), indexing="ij")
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


def tube(path, r=0.06, m=16, **kw):
    path = np.asarray(path, np.float64)
    tg = np.gradient(path, axis=0)
    tg /= np.linalg.norm(tg, axis=1, keepdims=True) + 1e-9
    up = np.array([0, 1.0, 0]) if abs(tg[0, 1]) < 0.9 else np.array([1.0, 0, 0])
    a = np.linspace(0, 2 * np.pi, m, endpoint=False)
    nrm = np.cross(tg[0], up); nrm /= np.linalg.norm(nrm)
    V, N = [], []
    for i in range(len(path)):
        nrm = nrm - tg[i] * np.dot(nrm, tg[i]); nrm /= np.linalg.norm(nrm) + 1e-9
        bn = np.cross(tg[i], nrm)
        ring = np.cos(a)[:, None] * nrm + np.sin(a)[:, None] * bn
        N.append(ring); V.append(path[i] + ring * r)
    V, N = np.concatenate(V), np.concatenate(N)
    tri = grid_tris(len(path), m, wrap=True)
    cv, cn, ct, base = [], [], [], len(V)
    for end, sgn in ((0, -1), (len(path) - 1, 1)):
        cv.append(path[end][None]); cn.append((tg[end] * sgn)[None])
        ring = np.arange(m) + end * m
        ct.append(np.stack([np.full(m, base), ring, np.roll(ring, -1)], -1)); base += 1
    return Mesh(np.concatenate([V] + cv), np.concatenate([N] + cn), np.concatenate([tri] + ct), **kw)


def torus(R=1.0, r=0.03, nu=128, nv=10, **kw):
    u = np.linspace(0, 2 * np.pi, nu + 1)
    v = np.linspace(0, 2 * np.pi, nv, endpoint=False)
    U, Vv = np.meshgrid(u, v, indexing="ij")
    n = np.stack([np.cos(Vv) * np.cos(U), np.sin(Vv), np.cos(Vv) * np.sin(U)], -1)
    c = np.stack([np.cos(U), np.zeros_like(U), np.sin(U)], -1) * R
    return Mesh((c + n * r).reshape(-1, 3), n.reshape(-1, 3), grid_tris(nu + 1, nv, wrap=True), **kw)


def annulus(r0, r1, n=256, rings=24, **kw):
    a = np.linspace(0, 2 * np.pi, n + 1)
    rs = np.linspace(r0, r1, rings)
    R, A = np.meshgrid(rs, a, indexing="ij")
    V = np.stack([np.cos(A) * R, np.zeros_like(R), np.sin(A) * R], -1).reshape(-1, 3)
    uv = np.stack([(R - r0) / (r1 - r0) * 0.998 + 0.001, np.full_like(R, 0.5)], -1).reshape(-1, 2)
    N = np.tile([[0, 1.0, 0]], (len(V), 1))
    return Mesh(V, N, grid_tris(rings, n + 1), uv, **kw)


def _mask_mesh(img, grid, height_fn):
    """Shared core of inflate/extrude: grid mesh over an alpha mask with a height field and smooth silhouette."""
    img = img.convert("RGBA")
    s = (grid - 8) / max(img.size)
    w, h = max(2, int(img.width * s)), max(2, int(img.height * s))
    small = np.zeros((h + 8, w + 8, 4), np.uint8)
    small[4:4 + h, 4:4 + w] = np.asarray(img.resize((w, h), Image.LANCZOS))
    a = cv2.GaussianBlur(small[..., 3].astype(np.float32) / 255, (0, 0), 0.6)
    mask = (a > 0.5).astype(np.uint8)
    nlab, lab, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    for k in range(1, nlab):
        if stats[k, cv2.CC_STAT_AREA] < 6:
            mask[lab == k] = 0
    dt = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
    hgt = height_fn(dt, mask)
    gy, gx = np.gradient(cv2.GaussianBlur(a, (0, 0), 0.8))
    rows, cols = mask.shape
    yy, xx = np.mgrid[0:rows, 0:cols].astype(np.float32)
    g2 = gx * gx + gy * gy + 1e-6
    rim = (dt <= 1.5) & (mask > 0)
    d = np.clip((a - 0.5) / g2, -1.2, 1.2)
    X = xx - np.where(rim, d * gx, 0); Y = yy - np.where(rim, d * gy, 0)
    hy, hx = np.gradient(hgt)
    sc = 2.0 / max(rows, cols)
    inside = mask > 0
    nin = int(inside.sum())
    idx = -np.ones(mask.shape, np.int64); idx[inside] = np.arange(nin)
    px, py, pz = (X[inside] - cols / 2) * sc, -(Y[inside] - rows / 2) * sc, hgt[inside] * sc
    nf = np.stack([-hx[inside], hy[inside], np.ones(nin)], -1)
    nf /= np.linalg.norm(nf, axis=1, keepdims=True)
    uv = np.stack([X[inside] / cols, Y[inside] / rows], -1)
    a00, a01, a10, a11 = idx[:-1, :-1], idx[:-1, 1:], idx[1:, :-1], idx[1:, 1:]
    T = np.concatenate([np.stack([a00, a10, a01], -1).reshape(-1, 3), np.stack([a01, a10, a11], -1).reshape(-1, 3)])
    T = T[(T >= 0).all(1)]
    out_n = np.stack([-gx[inside], gy[inside]], -1)  # outward in object xy (alpha falls outward)
    out_n /= np.linalg.norm(out_n, axis=1, keepdims=True) + 1e-9
    return dict(p=np.stack([px, py, pz], -1), n=nf, uv=uv, T=T, nin=nin, out_n=out_n, sc=sc)


def extrude(img, grid=560, depth=0.16, bevel=4.0, bevel_h=0.7, **kw):
    """Solid 3D lettering: flat front face, rounded bevel, straight side walls, flat back (like a title render)."""
    def hf(dt, mask):
        s = np.clip(dt / bevel, 0, 1)
        return np.sqrt(np.clip(1 - (1 - s) ** 2, 0, 1)) * bevel * bevel_h * mask
    m = _mask_mesh(img, grid, hf)
    bh = bevel * bevel_h * m["sc"]   # bevel height in object units
    half = depth / 2
    p = m["p"]; nin = m["nin"]
    z0 = half - bh
    front = p.copy(); front[:, 2] = z0 + p[:, 2]
    back = front * [1, 1, -1]
    V = [front, back]; N = [m["n"], m["n"] * [1, 1, -1]]; UV = [m["uv"], m["uv"]]
    T = [m["T"], m["T"][:, ::-1] + nin]
    # side walls along boundary edges (edges used by exactly one triangle)
    e = np.concatenate([m["T"][:, [0, 1]], m["T"][:, [1, 2]], m["T"][:, [2, 0]]])
    _, inv, cnt = np.unique(np.sort(e, 1), axis=0, return_inverse=True, return_counts=True)
    bd = e[cnt[inv.ravel()] == 1]
    if len(bd):
        i, j = bd[:, 0], bd[:, 1]
        k = len(i)
        fi = np.column_stack([p[i, :2], np.full(k, z0)]); fj = np.column_stack([p[j, :2], np.full(k, z0)])
        ni = np.column_stack([m["out_n"][i], np.zeros(k)]); nj = np.column_stack([m["out_n"][j], np.zeros(k)])
        V.append(np.concatenate([fi, fj, fi * [1, 1, -1], fj * [1, 1, -1]]))
        N.append(np.concatenate([ni, nj, ni, nj]))
        UV.append(np.concatenate([m["uv"][i], m["uv"][j], m["uv"][i], m["uv"][j]]))
        ii = np.arange(k) + 2 * nin
        T.append(np.concatenate([np.stack([ii, ii + k, ii + 2 * k], -1), np.stack([ii + k, ii + 3 * k, ii + 2 * k], -1)]))
    return Mesh(np.concatenate(V), np.concatenate(N), np.concatenate(T), np.concatenate(UV), **kw)


def inflate(img, grid=220, puff=0.22, **kw):
    """Puffy 'balloon' version of an emoji (stylised; opt-in only)."""
    def hf(dt, mask):
        R = max(2.0, min(dt.max(), grid * 0.16))
        sN = np.clip(dt / R, 0, 1)
        h = np.sqrt(np.clip(sN * (2 - sN), 0, 1)) * R * puff * 4.0
        h = cv2.GaussianBlur(h, (0, 0), 1.2) * mask
        h[dt <= 1.0] = 0
        return h
    m = _mask_mesh(img, grid, hf)
    p, nin = m["p"], m["nin"]
    V = np.concatenate([p, p * [1, 1, -1]]); N = np.concatenate([m["n"], m["n"] * [1, 1, -1]])
    T = np.concatenate([m["T"], m["T"][:, ::-1] + nin])
    rgba = np.asarray(img.convert("RGBA").resize((min(1024, img.width), min(1024, img.height)), Image.LANCZOS)).copy()
    a = rgba[..., 3:4].astype(np.float32) / 255
    pm = cv2.GaussianBlur(rgba[..., :3].astype(np.float32) * a, (0, 0), 6)
    ab = cv2.GaussianBlur(a[..., 0], (0, 0), 6)[..., None]
    rgba[..., :3] = np.where(a > 0.5, rgba[..., :3], np.clip(pm / np.maximum(ab, 1e-3), 0, 255)).astype(np.uint8)
    rgba[..., 3] = 255
    return Mesh(V, N, T, np.concatenate([m["uv"], m["uv"]]), None, rgba, **kw)


def flat_faceted(V, tri, cols):
    V = np.asarray(V, np.float64)
    P = V[tri].reshape(-1, 3)
    fn = np.cross(V[tri[:, 1]] - V[tri[:, 0]], V[tri[:, 2]] - V[tri[:, 0]])
    fn /= np.linalg.norm(fn, axis=1, keepdims=True) + 1e-9
    return P, np.repeat(fn, 3, axis=0), np.arange(len(P)).reshape(-1, 3), np.repeat(np.asarray(cols, np.float32), 3, axis=0)


def load_obj(path):
    vs, faces = [], []
    for line in open(path, encoding="utf-8", errors="ignore"):
        p = line.split()
        if not p:
            continue
        if p[0] == "v":
            vs.append([float(x) for x in p[1:4]])
        elif p[0] == "f":
            ids = [int(q.split("/")[0]) for q in p[1:]]
            ids = [i - 1 if i > 0 else len(vs) + i for i in ids]
            faces += [[ids[0], ids[k], ids[k + 1]] for k in range(1, len(ids) - 1)]
    V = np.array(vs, np.float64); T = np.array(faces, np.int64)
    V -= (V.max(0) + V.min(0)) / 2
    V /= np.abs(V).max() + 1e-9
    fn = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]])
    N = np.zeros_like(V)
    for k in range(3):
        np.add.at(N, T[:, k], fn)
    N /= np.linalg.norm(N, axis=1, keepdims=True) + 1e-9
    return V, N, T


_tex_cache = {}


def _tex(name):
    if name not in _tex_cache:
        im = Image.open(os.path.join(ASSETS, name))
        arr = np.asarray(im.convert("L")) if im.mode == "L" else np.asarray(im.convert("RGBA"))
        if arr.ndim == 2:
            arr = np.dstack([arr, arr, arr, np.full_like(arr, 255)])
        _tex_cache[name] = np.ascontiguousarray(arr)
    return _tex_cache[name]


def rot(ax, deg):
    a = math.radians(deg); c, s = math.cos(a), math.sin(a)
    if ax == "x":
        return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])
    if ax == "y":
        return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


def _unit(*v):
    v = np.array(v, np.float64)
    return v / np.linalg.norm(v)


LIGHT_SPACE = dict(key=_unit(-0.88, 0.2, -0.32), key_col=(2.5, 2.42, 2.3), fill=_unit(0.8, -0.2, -0.4), fill_col=(0.004, 0.006, 0.01),
                   sky=(0.002, 0.003, 0.005), ground=(0.0, 0.0, 0.0))
LIGHT_STUDIO = dict(key=_unit(-0.55, 0.62, -0.56), key_col=(2.6, 2.5, 2.35), fill=_unit(0.85, -0.05, -0.5), fill_col=(0.18, 0.24, 0.34),
                    sky=(0.05, 0.055, 0.065), ground=(0.012, 0.011, 0.01))


def aces(x):
    return np.clip((x * (2.51 * x + 0.03)) / (x * (2.43 * x + 0.59) + 0.14), 0, 1)


class Model3D:
    """Builds a preset once, then renders it as an RGBA sprite for any time t."""

    def __init__(self, cfg, image=None):
        self.cfg = cfg
        self.kind = cfg.get("type", "planet")
        self.S = int(cfg.get("size", 700))
        self.credits = []
        self.light = LIGHT_STUDIO
        self.halo = None
        self.ring = None
        self.parts = self._build(image)
        r = max(float(np.linalg.norm(m.v, axis=1).max()) for m in self.parts if len(m.v))
        self.norm = 1.0 / max(r, 1e-6)
        if self.ring is not None:
            self.norm *= 1.12
        defaults = {"planet": dict(spin=7, sway=0, tilt=0), "text": dict(spin=0, sway=14, tilt=6), "emoji": dict(spin=0, sway=20, tilt=6),
                    "dna": dict(spin=28, sway=0, tilt=-8), "atom": dict(spin=0, sway=22, tilt=0), "gem": dict(spin=24, sway=0, tilt=22),
                    "obj": dict(spin=24, sway=0, tilt=12)}.get(self.kind, {})
        self.spin = float(cfg.get("spin", defaults.get("spin", 0)))
        self.sway = float(cfg.get("sway", defaults.get("sway", 0)))
        self.tilt = float(cfg.get("tilt", defaults.get("tilt", 0)))
        self.background = "space" if self.kind in ("planet", "atom") else "studio"

    # ---- presets
    def _build(self, image):
        k = self.kind
        if k == "planet":
            kind = self.cfg.get("kind", "earth")
            self.light = LIGHT_SPACE
            if kind != "earth":
                self.credits.append(CREDIT_SSS)
            if kind == "sun":
                m = sphere(1.0, 128, 64, tex=_tex("sun.jpg"), rough=1, spec=0, env=0, emissive=2.2)
                m.col[:] = 1.0
                self.light = dict(LIGHT_SPACE, key_col=(0, 0, 0))
                self.halo = ((1.0, 0.55, 0.15), 1.6, 0.06)
                return [m]
            m = sphere(1.0, 160, 80, tex=_tex(f"{kind}.jpg"), rough=0.85, spec=0.25, env=0.0)
            if kind == "earth":
                m.tex2 = _tex("earth_night.jpg"); m.tex3 = _tex("earth_water.jpg")
                m.mat.update(rough=0.45, spec=0.45, night=1.6, rim=2.0, rim_col=(0.18, 0.42, 1.0))
                self.halo = ((0.35, 0.6, 1.0), 1.0, 0.035)
            elif kind in ("venus", "neptune", "uranus"):
                rc = {"venus": (1.0, 0.8, 0.45), "neptune": (0.3, 0.5, 1.0), "uranus": (0.5, 0.85, 0.95)}[kind]
                m.mat.update(rim=1.2, rim_col=rc)
                self.halo = (rc, 0.6, 0.03)
            parts = [m]
            if kind == "saturn":
                ring = annulus(1.24, 2.27, tex=_tex("saturn_ring.png"), rough=0.9, spec=0.2, env=0.0, blend=1)
                self.ring = (1.24, 2.27)
                m.ringp = ring.tex
                parts.append(ring)
            return parts
        if k == "text":
            name = self.cfg.get("material", "gold")
            alb, metal, rough = MATERIALS.get(name, MATERIALS["gold"])
            return [extrude(image, grid=int(self.cfg.get("grid", 560)), depth=float(self.cfg.get("depth", 0.16)),
                            col=srgb_to_lin(alb), metal=metal, rough=rough, env=1.3, spec=1.0)]
        if k == "emoji":
            return [inflate(image, rough=0.35, spec=0.6, env=0.6)]
        if k == "dna":
            n, turns, hgt, R = 200, 2.2, 3.4, 0.62
            s = np.linspace(0, 1, n)
            a = s * turns * 2 * np.pi
            y = (s - 0.5) * hgt
            s1 = np.stack([R * np.cos(a), y, R * np.sin(a)], -1)
            s2 = np.stack([R * np.cos(a + np.pi * 0.8), y, R * np.sin(a + np.pi * 0.8)], -1)
            strand = dict(rough=0.18, spec=1.0, env=1.2, rim=1.6, rim_col=(0.25, 0.6, 1.0))
            parts = [tube(s1, 0.07, col=srgb_to_lin((0.10, 0.32, 0.78)), **strand),
                     tube(s2, 0.07, col=srgb_to_lin((0.08, 0.55, 0.72)), **strand)]
            pal = [srgb_to_lin(c) for c in ((0.86, 0.88, 0.92), (0.30, 0.72, 0.78), (0.90, 0.62, 0.28), (0.55, 0.45, 0.85))]
            rungs, nodes = [], []
            for q, i in enumerate(range(6, n - 6, 9)):
                ca, cb = pal[q % 4], pal[(q + 2) % 4]
                mid = (s1[i] + s2[i]) / 2
                rungs += [tube([s1[i], mid], 0.04, col=ca), tube([mid, s2[i]], 0.04, col=cb)]
                nodes += [sphere(0.085, 20, 10, center=s1[i], col=srgb_to_lin((0.2, 0.45, 0.95))),
                          sphere(0.085, 20, 10, center=s2[i], col=srgb_to_lin((0.15, 0.7, 0.85)))]
            r_ = merge(rungs); r_.mat.update(rough=0.3, spec=0.8, env=0.8, rim=0.6, rim_col=(0.6, 0.8, 1.0))
            n_ = merge(nodes); n_.mat.update(**strand)
            return parts + [r_, n_]
        if k == "atom":
            self.light = dict(LIGHT_STUDIO, sky=(0.02, 0.025, 0.035))
            rng = np.random.default_rng(5)
            nuc = []
            for i in range(11):
                p = rng.normal(size=3); p = p / np.linalg.norm(p) * 0.21 * rng.random() ** 0.3
                nuc.append(sphere(0.16, 28, 14, center=p, col=srgb_to_lin((0.62, 0.10, 0.08) if i % 2 else (0.55, 0.58, 0.64))))
            m = merge(nuc); m.mat.update(rough=0.22, spec=1.0, env=1.0, rim=0.5)
            self._orbits = [rot("z", 60 * i) @ rot("x", 16) for i in range(3)]
            orbs = []
            for M in self._orbits:
                t_ = torus(1.0, 0.012)
                t_.v = (t_.v @ M.T).astype(np.float32); t_.n = (t_.n @ M.T).astype(np.float32)
                orbs.append(t_)
            o = merge(orbs); o.col[:] = srgb_to_lin((0.35, 0.75, 1.0)); o.mat.update(rough=1, spec=0, env=0, emissive=2.2)
            o.col *= 1.0
            self._electron = sphere(0.055, 20, 10, col=srgb_to_lin((0.6, 0.9, 1.0)), rough=1, spec=0, env=0, emissive=7.0)
            return [m, o]
        if k == "gem":
            ring = lambda n, r, y, off=0: [(r * math.cos(2 * math.pi * (i + off) / n), y, r * math.sin(2 * math.pi * (i + off) / n)) for i in range(n)]
            V = np.array([(0, 0.42, 0)] + ring(8, 0.55, 0.42) + ring(16, 1.0, 0.08, 0.25) + ring(16, 1.0, -0.02, 0.25) + [(0, -1.0, 0)])
            T = [[0, 1 + i, 1 + (i + 1) % 8] for i in range(8)]
            for i in range(8):
                a, b = 1 + i, 1 + (i + 1) % 8
                g0, g1, g2 = 9 + 2 * i, 9 + (2 * i + 1) % 16, 9 + (2 * i + 2) % 16
                T += [[a, g0, g1], [a, g1, b], [b, g1, g2]]
            for i in range(16):
                a, b, c, d = 9 + i, 9 + (i + 1) % 16, 25 + i, 25 + (i + 1) % 16
                T += [[a, c, b], [b, c, d], [c, 41, d]]
            T = np.array(T)
            rng = np.random.default_rng(3)
            spectral = np.array([[1.0, 0.75, 0.85], [0.7, 0.9, 1.0], [1.0, 0.95, 0.7], [0.85, 1.0, 0.85], [1, 1, 1], [1, 1, 1]])
            tint = spectral[rng.integers(0, len(spectral), len(T))] * rng.uniform(0.55, 1.0, (len(T), 1))
            P_, N_, TT, C = flat_faceted(V, T, tint)
            N_ = N_ + np.repeat(rng.normal(0, 0.28, (len(T), 3)), 3, axis=0)   # facets catch the lights at different angles
            N_ /= np.linalg.norm(N_, axis=1, keepdims=True)
            return [Mesh(P_, N_, TT, None, C, metal=1.0, rough=0.03, env=0.6, spec=0.8)]
        if k == "obj":
            V, N, T = load_obj(self.cfg["path"])
            name = self.cfg.get("material", "silver")
            alb, metal, rough = MATERIALS.get(name, MATERIALS["silver"])
            if self.cfg.get("color"):
                alb = tuple(c / 255 for c in self.cfg["color"])
            return [Mesh(V, N, T, None, srgb_to_lin(alb), metal=metal, rough=rough, env=1.2)]
        raise ValueError(f"unknown model3d type {k!r}")

    # ---- rendering
    def frame(self, t, enter=1.0, zoom=1.0):
        """RGBA (straight alpha) PIL sprite S x S at time t. enter 0..1 = fade/scale-in, zoom = slow dolly."""
        S, ss = self.S, 2
        Wp = S * ss
        lib = _load_lib()
        zbuf = np.full(Wp * Wp, 1e9, np.float32)
        rgb = np.zeros(Wp * Wp * 3, np.float32)
        alpha = np.zeros(Wp * Wp, np.float32)
        D = 4.6
        f = float(self.cfg.get("fill", 0.36 if self.kind == "planet" else 0.42)) * Wp * D
        cx = cy = Wp / 2
        e = 1 - (1 - clamp01(enter)) ** 3
        sc = self.norm * (0.94 + 0.06 * e) * zoom
        yaw = self.spin * t + self.sway * math.sin(t * 0.7)
        G = rot("x", self.tilt) @ rot("y", yaw)
        if self.kind == "planet":
            base = {"earth": 15}.get(self.cfg.get("kind"), 150) + float(self.cfg.get("turn", 0))   # Earth: Caucasus / Middle East in view
            G = rot("x", 14 if self.ring else 8) @ rot("z", 18 if self.ring else 10) @ rot("y", yaw + base)
        G = np.diag([1.0, 1.0, -1.0]) @ G
        Lt = self.light
        draws = [(m, np.eye(3), np.zeros(3)) for m in self.parts]
        if self.kind == "atom":
            for i, M in enumerate(self._orbits):
                ang = t * (1.6 + 0.3 * i) + i * 2.1
                draws.append((self._electron, np.eye(3), M @ np.array([math.cos(ang), 0, math.sin(ang)])))
        centre = np.array([0, 0, D])
        ring_n = G @ np.array([0, 1.0, 0])

        def tp(x):
            return (x.ctypes.data, x.shape[1], x.shape[0]) if x is not None else (None, 0, 0)
        for m, M, T in draws:
            L = G @ M
            pv = ((m.v @ L.T) + (G @ T)) * sc + centre
            nv = m.n @ L.T
            sx = cx + f * pv[:, 0] / pv[:, 2]
            sy = cy - f * pv[:, 1] / pv[:, 2]
            vtx = np.ascontiguousarray(np.column_stack([sx, sy, pv[:, 2], nv, pv, m.uv, m.col]), np.float32)
            mt = m.mat
            P = np.zeros(48, np.float32)
            P[0:3], P[3:6], P[6:9], P[9:12] = Lt["key"], Lt["key_col"], Lt["fill"], Lt["fill_col"]
            P[12:15], P[15:18] = Lt["sky"], Lt["ground"]
            P[18], P[19], P[20], P[21] = mt["rough"], mt["metal"], mt["spec"], mt["rim"]
            P[22:25] = mt["rim_col"]; P[25] = mt["emissive"]; P[26] = mt["blend"]; P[27] = mt["env"]; P[41] = mt["night"]
            if self.ring is not None:
                if mt["blend"]:   # ring: shadowed by the planet
                    P[28:31] = centre; P[31] = sc
                else:             # planet: shadowed by the ring
                    P[32:35] = ring_n; P[35], P[36] = self.ring[0] * sc, self.ring[1] * sc; P[37] = 0.85; P[38:41] = centre
            t1, t2, t3 = tp(m.tex), tp(m.tex2), tp(m.tex3)
            rp = m.ringp
            lib.r3d_draw(Wp, Wp, zbuf.ctypes.data, rgb.ctypes.data, alpha.ctypes.data, len(vtx), vtx.ctypes.data,
                         len(m.tri), m.tri.ctypes.data, *t1, *t2, *t3,
                         rp.ctypes.data if rp is not None else None, 0 if rp is None else rp.shape[1], P.ctypes.data)
        rgb = cv2.resize(rgb.reshape(Wp, Wp, 3), (S, S), interpolation=cv2.INTER_AREA)   # premultiplied linear HDR
        al = cv2.resize(alpha.reshape(Wp, Wp), (S, S), interpolation=cv2.INTER_AREA)
        if self.halo is not None:  # atmosphere / corona just outside the limb, brighter on the lit side
            col, strength, width = self.halo
            blur = cv2.GaussianBlur(al, (0, 0), S * width)
            ring = np.clip(blur - al, 0, 1) * strength
            if self.cfg.get("kind") != "sun":
                xs = np.linspace(1.0, 0.0, S, dtype=np.float32)[None, :]
                ring *= 0.25 + 0.75 * xs ** 1.5
            rgb += ring[..., None] * np.array(col, np.float32) * 2.0
            al = np.clip(al + ring * 0.9, 0, 1)
        # bloom: bright highlights bleed light, like a camera lens
        bright = np.maximum(rgb - float(self.cfg.get("bloom_at", 1.6)), 0)
        if bright.max() > 0:
            q = cv2.resize(bright, (S // 4, S // 4), interpolation=cv2.INTER_AREA)
            b = cv2.GaussianBlur(q, (0, 0), S / 160) * 0.6 + cv2.GaussianBlur(q, (0, 0), S / 50) * 0.5
            b = cv2.resize(b, (S, S), interpolation=cv2.INTER_LINEAR)
            rgb += b
            al = np.clip(al + np.clip(b.max(axis=2), 0, 1), 0, 1)
        straight = rgb / np.maximum(al, 1e-4)[..., None]
        exp = float(self.cfg.get("exposure", 1.35 if self.cfg.get("kind") == "earth" else 1.0))
        c = np.power(aces(straight * exp), 1 / 2.2)
        out = np.dstack([np.clip(c * 255 + 0.5, 0, 255), np.clip(al * e * 255 + 0.5, 0, 255)]).astype(np.uint8)
        return Image.fromarray(out, "RGBA")


_bg_cache = {}


def background(kind, W, H, seed=7):
    """Cinematic backdrops for 3D scenes without footage: 'space' (deep starfield) or 'studio' (dark seamless).
    Returned 8 % larger than the frame so it can drift slowly."""
    k = (kind, W, H, seed)
    if k in _bg_cache:
        return _bg_cache[k]
    rng = np.random.default_rng(seed)
    BW, BH = int(W * 1.08), int(H * 1.08)
    y, x = np.mgrid[0:BH, 0:BW].astype(np.float32)
    if kind == "space":
        img = np.zeros((BH, BW, 3), np.float32)
        r = np.sqrt(((x - BW * 0.3) / BW) ** 2 + ((y - BH * 0.35) / BH) ** 2)
        img += np.clip(0.55 - r, 0, 1)[..., None] * np.array([0.020, 0.030, 0.060], np.float32) * 2.0
        neb = cv2.GaussianBlur(rng.random((BH // 16, BW // 16)).astype(np.float32), (0, 0), 3)
        neb = cv2.resize((neb - neb.min()) / (np.ptp(neb) + 1e-6), (BW, BH), interpolation=cv2.INTER_CUBIC)
        img += (np.clip(neb, 0, 1) ** 3)[..., None] * np.array([0.03, 0.02, 0.06], np.float32)
        n = 1700
        sx, sy = rng.integers(0, BW, n), rng.integers(0, BH, n)
        mag = rng.random(n) ** 8 * 1.8 + 0.012
        tint = np.array([[1.0, 0.95, 0.9], [0.85, 0.9, 1.0], [1.0, 1.0, 1.0]])[rng.integers(0, 3, n)]
        stars = np.zeros_like(img)
        np.add.at(stars, (sy, sx), (tint * mag[:, None]).astype(np.float32))
        img += stars * 0.8 + cv2.GaussianBlur(stars, (0, 0), 1.1) * 1.2
        img = np.power(aces(img * 1.2), 1 / 2.2)
    else:
        r = np.sqrt(((x - BW / 2) / BW) ** 2 + ((y - BH * 0.42) / (BH * 0.8)) ** 2)
        v = np.clip(1 - r * 1.6, 0, 1) ** 1.6
        base = np.array([0.020, 0.022, 0.027], np.float32); spot = np.array([0.16, 0.17, 0.19], np.float32)
        img = np.power(np.clip(base + v[..., None] * (spot - base), 0, 1), 1 / 2.2)
    img = img + rng.normal(0, 0.004, img.shape).astype(np.float32)  # fine grain: no colour banding
    out = Image.fromarray(np.clip(img * 255, 0, 255).astype(np.uint8), "RGB")
    _bg_cache[k] = out
    return out


_scrim = {}


def scrim(size, strength=150):
    """Soft dark pool placed behind an object over real footage so it reads clearly."""
    k = (size, strength)
    if k not in _scrim:
        g = int(size * 1.6)
        y, x = np.mgrid[0:g, 0:g].astype(np.float32)
        r = np.sqrt((x - g / 2) ** 2 + (y - g / 2) ** 2) / (g / 2)
        a = (np.clip(1 - r, 0, 1) ** 1.8 * strength).astype(np.uint8)
        z = np.zeros((g, g), np.uint8)
        _scrim[k] = Image.fromarray(np.dstack([z, z, z, a]), "RGBA")
    return _scrim[k]


_glow_cache = {}


def glow_sprite(size, color=(255, 255, 255), alpha=70):
    k = (size, color, alpha)
    if k not in _glow_cache:
        g = int(size * 1.5)
        y, x = np.mgrid[0:g, 0:g].astype(np.float32)
        r = np.sqrt((x - g / 2) ** 2 + (y - g / 2) ** 2) / (g / 2)
        a = (np.clip(1 - r, 0, 1) ** 2 * alpha).astype(np.uint8)
        _glow_cache[k] = Image.fromarray(np.dstack([np.full((g, g), c, np.uint8) for c in color] + [a]), "RGBA")
    return _glow_cache[k]
