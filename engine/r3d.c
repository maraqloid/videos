/* Maraqloid software 3D rasterizer v2 (no GPU): physically based shading in linear HDR.
 * Perspective-correct triangles, z-buffer, GGX specular + Schlick fresnel, procedural studio
 * environment reflections, sRGB textures (albedo / night-lights / specular mask), alpha blending,
 * analytic shadows (planet -> ring, ring -> planet). Output is linear HDR; Python does bloom + ACES.
 * Built on first use by three_d.py:  gcc -O3 -march=native -ffast-math -shared -fPIC r3d.c -o r3d.so
 *
 * Vertex (14 floats): sx, sy, w(view depth), nx, ny, nz, px, py, pz, u, v, r, g, b   (rgb linear)
 * P (48 floats):
 *  0-2 key dir  3-5 key col  6-8 fill dir  9-11 fill col  12-14 sky amb  15-17 ground amb
 *  18 roughness  19 metal  20 spec  21 rim  22-24 rim col  25 emissive  26 blend(0/1)  27 env
 *  28-30 shadow sphere centre  31 its radius (0 = off)
 *  32-34 ring normal  35 ring r0  36 ring r1  37 ring shadow strength  38-40 ring centre
 *  41 night strength  42 unused
 */
#include <math.h>
#include <stdint.h>

#define VS 14
static float LIN[256];
static int lin_ready = 0;
static void init_lin(void) {
    for (int i = 0; i < 256; i++) { float c = i / 255.f; LIN[i] = c <= 0.04045f ? c / 12.92f : powf((c + 0.055f) / 1.055f, 2.4f); }
    lin_ready = 1;
}
static inline float clampf(float x, float a, float b) { return x < a ? a : (x > b ? b : x); }
static inline float smooth(float a, float b, float x) { float t = clampf((x - a) / (b - a), 0.f, 1.f); return t * t * (3 - 2 * t); }
static inline float dot3(const float *a, const float *b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }
static inline void norm3(float *a) { float l = sqrtf(dot3(a, a)) + 1e-12f; a[0] /= l; a[1] /= l; a[2] /= l; }

/* bilinear sample, returns linear rgb (srgb=1) or raw/255 (srgb=0) and alpha */
static inline void tex_sample(const uint8_t *tex, int tw, int th, float u, float v, int srgb, float *o) {
    u = u - floorf(u); v = clampf(v, 0.f, 1.f);
    float x = u * tw - 0.5f, y = v * th - 0.5f;
    int x0 = (int)floorf(x), y0 = (int)floorf(y);
    float fx = x - x0, fy = y - y0;
    int x1 = x0 + 1, y1 = y0 + 1;
    x0 = (x0 % tw + tw) % tw; x1 = (x1 % tw + tw) % tw;
    if (y0 < 0) y0 = 0; if (y0 > th - 1) y0 = th - 1; if (y1 < 0) y1 = 0; if (y1 > th - 1) y1 = th - 1;
    const uint8_t *a = tex + (y0 * tw + x0) * 4, *b = tex + (y0 * tw + x1) * 4, *c = tex + (y1 * tw + x0) * 4, *d = tex + (y1 * tw + x1) * 4;
    for (int k = 0; k < 4; k++) {
        float A, B, C, D;
        if (srgb && k < 3) { A = LIN[a[k]]; B = LIN[b[k]]; C = LIN[c[k]]; D = LIN[d[k]]; }
        else { A = a[k] / 255.f; B = b[k] / 255.f; C = c[k] / 255.f; D = d[k] / 255.f; }
        float top = A + (B - A) * fx, bot = C + (D - C) * fx;
        o[k] = top + (bot - top) * fy;
    }
}

/* procedural photo-studio environment: dark room, big softbox above, cool strip right, warm kicker left */
static inline void env(const float *R, float rough, float *o) {
    float w = 0.10f + rough * 0.5f;
    float hz = smooth(-0.45f, 0.85f, R[1]);
    float base = 0.025f + 0.30f * hz * hz;                                                     /* dark floor -> grey ceiling */
    float top = 7.0f * smooth(0.62f - w, 0.62f + w, R[1]) * smooth(0.85f + w, 0.55f - w, fabsf(R[0]));       /* big softbox */
    float right = 3.0f * smooth(0.60f - w, 0.60f + w, R[0]) * smooth(0.75f + w, 0.40f - w, fabsf(R[1]));     /* cool strip */
    float left = 1.8f * smooth(0.65f - w, 0.65f + w, -R[0]) * smooth(0.60f + w, 0.25f - w, fabsf(R[1] - 0.1f)); /* warm kicker */
    float front = 0.6f * smooth(0.2f, 0.9f, -R[2]) * smooth(-0.2f, 0.3f, R[1]);                /* soft fill card */
    float s = 1.f / (1.f + rough * 2.5f);
    o[0] = base + (top + right * 0.80f + left * 1.15f + front) * s;
    o[1] = base + (top + right * 0.90f + left * 0.95f + front) * s;
    o[2] = base * 1.08f + (top + right * 1.15f + left * 0.75f + front) * s;
}

void r3d_draw(int W, int H, float *zbuf, float *rgb, float *alpha,
              int nv, const float *vtx, int ntri, const int *tri,
              const uint8_t *tex, int tw, int th,
              const uint8_t *tex2, int tw2, int th2,      /* night lights (emissive), srgb */
              const uint8_t *tex3, int tw3, int th3,      /* specular mask, linear */
              const uint8_t *ringp, int rw,               /* ring profile (rw x 1), alpha = opacity */
              const float *P) {
    (void)nv;
    if (!lin_ready) init_lin();
    const int blend = P[26] > 0.5f;
    for (int t = 0; t < ntri; t++) {
        const float *A = vtx + tri[3 * t] * VS, *B = vtx + tri[3 * t + 1] * VS, *C = vtx + tri[3 * t + 2] * VS;
        if (A[2] <= 0.05f || B[2] <= 0.05f || C[2] <= 0.05f) continue;
        float area = (B[0] - A[0]) * (C[1] - A[1]) - (B[1] - A[1]) * (C[0] - A[0]);
        if (fabsf(area) < 1e-7f) continue;
        float ia = 1.f / area;
        int x0 = (int)floorf(fminf(A[0], fminf(B[0], C[0]))), x1 = (int)ceilf(fmaxf(A[0], fmaxf(B[0], C[0])));
        int y0 = (int)floorf(fminf(A[1], fminf(B[1], C[1]))), y1 = (int)ceilf(fmaxf(A[1], fmaxf(B[1], C[1])));
        if (x0 < 0) x0 = 0; if (y0 < 0) y0 = 0; if (x1 > W - 1) x1 = W - 1; if (y1 > H - 1) y1 = H - 1;
        if (x0 > x1 || y0 > y1) continue;
        float iwA = 1.f / A[2], iwB = 1.f / B[2], iwC = 1.f / C[2];
        for (int y = y0; y <= y1; y++) {
            float py = y + 0.5f;
            for (int x = x0; x <= x1; x++) {
                float px = x + 0.5f;
                float b0 = ((B[0] - px) * (C[1] - py) - (B[1] - py) * (C[0] - px)) * ia;
                float b1 = ((C[0] - px) * (A[1] - py) - (C[1] - py) * (A[0] - px)) * ia;
                float b2 = 1.f - b0 - b1;
                if (b0 < -1e-5f || b1 < -1e-5f || b2 < -1e-5f) continue;
                float iw = b0 * iwA + b1 * iwB + b2 * iwC;
                float z = 1.f / iw;
                int idx = y * W + x;
                if (z >= zbuf[idx]) continue;
                float q0 = b0 * iwA * z, q1 = b1 * iwB * z, q2 = b2 * iwC * z;
                float at[11];
                for (int k = 0; k < 11; k++) at[k] = q0 * A[3 + k] + q1 * B[3 + k] + q2 * C[3 + k];
                float alb[4] = {at[8], at[9], at[10], 1.f};
                float u = at[6], v = at[7];
                if (tex) {
                    float tc[4];
                    tex_sample(tex, tw, th, u, v, 1, tc);
                    alb[0] *= tc[0]; alb[1] *= tc[1]; alb[2] *= tc[2]; alb[3] = tc[3];
                }
                if (blend && alb[3] < 0.004f) continue;
                if (!blend) zbuf[idx] = z;
                float n[3] = {at[0], at[1], at[2]}; norm3(n);
                float V[3] = {-at[3], -at[4], -at[5]}; norm3(V);
                float Pp[3] = {at[3], at[4], at[5]};
                float ndv = dot3(n, V);
                if (ndv < 0) { n[0] = -n[0]; n[1] = -n[1]; n[2] = -n[2]; ndv = -ndv; }
                ndv = fmaxf(ndv, 1e-3f);
                const float *L = P, *L2 = P + 6;
                float ndl = dot3(n, L), ndl2 = fmaxf(0.f, dot3(n, L2));
                /* shadows from the key light */
                float sh = 1.f;
                if (P[31] > 0.f) {  /* occluding sphere (planet shading its rings) */
                    float oc[3] = {Pp[0] - P[28], Pp[1] - P[29], Pp[2] - P[30]};
                    float b = dot3(oc, L);
                    if (b < 0.f) {
                        float d2 = dot3(oc, oc) - b * b, r = P[31];
                        sh *= smooth(r * 0.96f, r * 1.02f, sqrtf(fmaxf(d2, 0.f)));
                    }
                }
                if (P[37] > 0.f && ringp) {  /* ring plane shading the planet */
                    const float *N = P + 32;
                    float dn = dot3(L, N);
                    if (fabsf(dn) > 1e-4f) {
                        float cp[3] = {P[38] - Pp[0], P[39] - Pp[1], P[40] - Pp[2]};
                        float tt = dot3(cp, N) / dn;
                        if (tt > 0.f) {
                            float q[3] = {Pp[0] + L[0] * tt - P[38], Pp[1] + L[1] * tt - P[39], Pp[2] + L[2] * tt - P[40]};
                            float rr = sqrtf(dot3(q, q));
                            if (rr > P[35] && rr < P[36]) {
                                float pr[4];
                                tex_sample(ringp, rw, 1, (rr - P[35]) / (P[36] - P[35]) * 0.999f, 0.5f, 0, pr);
                                sh *= 1.f - P[37] * pr[3];
                            }
                        }
                    }
                }
                float rough = clampf(P[18], 0.04f, 1.f), metal = P[19];
                float specm = P[20];
                if (tex3) { float sm[4]; tex_sample(tex3, tw3, th3, u, v, 0, sm); specm *= 0.15f + sm[0]; rough = clampf(rough + (1.f - sm[0]) * 0.45f, 0.04f, 1.f); }
                float F0[3];
                for (int k = 0; k < 3; k++) F0[k] = 0.04f * (1 - metal) + alb[k] * metal;
                float col[3] = {0, 0, 0};
                float a2 = rough * rough; a2 *= a2;
                /* key light: GGX */
                if (ndl > 0.f) {
                    float Hh[3] = {L[0] + V[0], L[1] + V[1], L[2] + V[2]}; norm3(Hh);
                    float ndh = fmaxf(dot3(n, Hh), 0.f), vdh = fmaxf(dot3(V, Hh), 0.f);
                    float dd = ndh * ndh * (a2 - 1.f) + 1.f;
                    float D = a2 / (3.14159f * dd * dd);
                    float k = (rough + 1.f) * (rough + 1.f) / 8.f;
                    float G = (ndl / (ndl * (1 - k) + k)) * (ndv / (ndv * (1 - k) + k));
                    float fw = powf(1.f - vdh, 5.f);
                    for (int c = 0; c < 3; c++) {
                        float F = F0[c] + (1 - F0[c]) * fw;
                        float spec = D * G * F / (4.f * ndl * ndv + 1e-4f) * specm;
                        float diff = alb[c] * (1 - metal) * (1 - F);
                        col[c] += (diff + spec) * ndl * P[3 + c] * sh;
                    }
                }
                /* soft terminator for planets: tiny wrap keeps the edge from looking cut out */
                float wrap = fmaxf(0.f, (ndl + 0.08f) / 1.08f) - fmaxf(0.f, ndl);
                for (int c = 0; c < 3; c++) col[c] += alb[c] * (1 - metal) * wrap * P[3 + c] * 0.35f * sh;
                /* fill + hemisphere ambient */
                float hemi = 0.5f + 0.5f * n[1];
                for (int c = 0; c < 3; c++) {
                    float amb = P[15 + c] + (P[12 + c] - P[15 + c]) * hemi;
                    col[c] += alb[c] * (1 - metal) * (ndl2 * P[9 + c] + amb);
                }
                /* environment reflection */
                if (P[27] > 0.f) {
                    float nv2 = 2.f * dot3(n, V);
                    float R[3] = {nv2 * n[0] - V[0], nv2 * n[1] - V[1], nv2 * n[2] - V[2]};
                    float e[3]; env(R, rough, e);
                    float fw = powf(1.f - ndv, 5.f);
                    for (int c = 0; c < 3; c++) {
                        float F = F0[c] + (fmaxf(1.f - rough, F0[c]) - F0[c]) * fw;
                        col[c] += e[c] * F * P[27] * specm;
                    }
                }
                /* rim (atmosphere / edge light) */
                float fr = 1.f - ndv;
                float rim = P[21] * fr * fr * fr * smooth(-0.35f, 0.25f, ndl + 0.15f);
                for (int c = 0; c < 3; c++) col[c] += rim * P[22 + c];
                /* emissive + night lights on the dark side */
                for (int c = 0; c < 3; c++) col[c] += alb[c] * P[25];
                if (tex2 && P[41] > 0.f) {
                    float nl[4]; tex_sample(tex2, tw2, th2, u, v, 1, nl);
                    float dark = smooth(0.12f, -0.18f, ndl);
                    for (int c = 0; c < 3; c++) col[c] += nl[c] * P[41] * dark;
                }
                float *o = rgb + idx * 3;
                if (blend) {
                    float a = alb[3];
                    for (int c = 0; c < 3; c++) o[c] = o[c] * (1 - a) + col[c] * a;
                    alpha[idx] = alpha[idx] + a * (1 - alpha[idx]);
                } else {
                    o[0] = col[0]; o[1] = col[1]; o[2] = col[2];
                    alpha[idx] = 1.f;
                }
            }
        }
    }
}
