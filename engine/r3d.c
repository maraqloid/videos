/* Maraqloid tiny software 3D rasterizer (no GPU needed).
 * Perspective-correct triangles, z-buffer, per-pixel Blinn-Phong + fill + rim light, bilinear texture.
 * Built on first use by three_d.py:  gcc -O3 -march=native -ffast-math -shared -fPIC r3d.c -o r3d.so
 *
 * Vertex layout (14 floats): sx, sy, w(view depth), nx, ny, nz, px, py, pz, u, v, r, g, b
 * Params (24 floats):
 *   0-2 key dir   3-5 key col   6-8 fill dir   9-11 fill col   12-14 ambient
 *   15 spec   16 shininess   17 rim   18-20 rim col   21 emissive   22 flat(0/1)   23 unused
 */
#include <math.h>
#include <stdint.h>

#define VS 14

static inline float clampf(float x, float a, float b) { return x < a ? a : (x > b ? b : x); }

static inline void tex_sample(const uint8_t *tex, int tw, int th, float u, float v, float *out) {
    u = u - floorf(u);
    v = clampf(v, 0.f, 1.f);
    float x = u * tw - 0.5f, y = v * th - 0.5f;
    int x0 = (int)floorf(x), y0 = (int)floorf(y);
    float fx = x - x0, fy = y - y0;
    int x1 = x0 + 1, y1 = y0 + 1;
    x0 = (x0 % tw + tw) % tw; x1 = (x1 % tw + tw) % tw;
    if (y0 < 0) y0 = 0; if (y1 >= th) y1 = th - 1; if (y0 >= th) y0 = th - 1; if (y1 < 0) y1 = 0;
    const uint8_t *a = tex + (y0 * tw + x0) * 4, *b = tex + (y0 * tw + x1) * 4;
    const uint8_t *c = tex + (y1 * tw + x0) * 4, *d = tex + (y1 * tw + x1) * 4;
    for (int k = 0; k < 3; k++) {
        float top = a[k] + (b[k] - a[k]) * fx, bot = c[k] + (d[k] - c[k]) * fx;
        out[k] = (top + (bot - top) * fy) * (1.f / 255.f);
    }
}

void r3d_draw(int W, int H, float *zbuf, uint8_t *out,
              int nv, const float *vtx, int ntri, const int *tri,
              const uint8_t *tex, int tw, int th, const float *P) {
    (void)nv;
    for (int t = 0; t < ntri; t++) {
        const float *A = vtx + tri[3 * t] * VS, *B = vtx + tri[3 * t + 1] * VS, *C = vtx + tri[3 * t + 2] * VS;
        if (A[2] <= 0.05f || B[2] <= 0.05f || C[2] <= 0.05f) continue;
        float area = (B[0] - A[0]) * (C[1] - A[1]) - (B[1] - A[1]) * (C[0] - A[0]);
        if (fabsf(area) < 1e-6f) continue;
        float ia = 1.f / area;
        int x0 = (int)floorf(fminf(A[0], fminf(B[0], C[0]))), x1 = (int)ceilf(fmaxf(A[0], fmaxf(B[0], C[0])));
        int y0 = (int)floorf(fminf(A[1], fminf(B[1], C[1]))), y1 = (int)ceilf(fmaxf(A[1], fmaxf(B[1], C[1])));
        if (x0 < 0) x0 = 0; if (y0 < 0) y0 = 0; if (x1 > W - 1) x1 = W - 1; if (y1 > H - 1) y1 = H - 1;
        if (x0 > x1 || y0 > y1) continue;
        float iwA = 1.f / A[2], iwB = 1.f / B[2], iwC = 1.f / C[2];
        /* flat normal (for faceted materials) */
        float fn[3] = {A[3] + B[3] + C[3], A[4] + B[4] + C[4], A[5] + B[5] + C[5]};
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
                zbuf[idx] = z;
                float q0 = b0 * iwA * z, q1 = b1 * iwB * z, q2 = b2 * iwC * z;
                float at[11];
                for (int k = 0; k < 11; k++) at[k] = q0 * A[3 + k] + q1 * B[3 + k] + q2 * C[3 + k];
                float n[3] = {at[0], at[1], at[2]};
                if (P[22] > 0.5f) { n[0] = fn[0]; n[1] = fn[1]; n[2] = fn[2]; }
                float nl = sqrtf(n[0] * n[0] + n[1] * n[1] + n[2] * n[2]) + 1e-9f;
                n[0] /= nl; n[1] /= nl; n[2] /= nl;
                float v[3] = {-at[3], -at[4], -at[5]};
                float vl = sqrtf(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]) + 1e-9f;
                v[0] /= vl; v[1] /= vl; v[2] /= vl;
                float ndv = n[0] * v[0] + n[1] * v[1] + n[2] * v[2];
                if (ndv < 0) { n[0] = -n[0]; n[1] = -n[1]; n[2] = -n[2]; ndv = -ndv; }
                float alb[3] = {at[8], at[9], at[10]};
                if (tex) {
                    float tc[3];
                    tex_sample(tex, tw, th, at[6], at[7], tc);
                    alb[0] *= tc[0]; alb[1] *= tc[1]; alb[2] *= tc[2];
                }
                float d1 = fmaxf(0.f, n[0] * P[0] + n[1] * P[1] + n[2] * P[2]);
                float d2 = fmaxf(0.f, n[0] * P[6] + n[1] * P[7] + n[2] * P[8]);
                float h[3] = {P[0] + v[0], P[1] + v[1], P[2] + v[2]};
                float hl = sqrtf(h[0] * h[0] + h[1] * h[1] + h[2] * h[2]) + 1e-9f;
                float ndh = fmaxf(0.f, (n[0] * h[0] + n[1] * h[1] + n[2] * h[2]) / hl);
                float spec = P[15] * powf(ndh, P[16]) * (d1 > 0.f ? 1.f : 0.f);
                float fr = 1.f - ndv;
                float rim = P[17] * fr * fr * fr;
                float em = P[21];
                uint8_t *o = out + idx * 4;
                for (int k = 0; k < 3; k++) {
                    float lit = P[12 + k] + d1 * P[3 + k] + d2 * P[9 + k];
                    float c = alb[k] * (lit * (1.f - em) + em) + spec + rim * P[18 + k];
                    c = c / (1.f + 0.12f * c);          /* soft shoulder instead of hard clipping */
                    o[k] = (uint8_t)(clampf(c * 1.12f, 0.f, 1.f) * 255.f + 0.5f);
                }
                o[3] = 255;
            }
        }
    }
}
