/* hud_ops.c - the image work of the HUD icons on the phone (tools/hud/phone_hud.py loads it with ctypes).

The phone's Python has no numpy, Pillow or texture2ddecoder, so the few heavy operations the HUD needs from the
player's own RomFS are done here, in plain C, the same way the numpy code of tools/hud does them:
  hud_deswizzle     Tegra block-linear (GOB 64x8 bytes) -> linear rows of 4x4 blocks   (ui_archive.deswizzle)
  hud_fnv1a64       FNV-1a 64 of bytes                                              (ui_archive.fnv1a64)
  hud_decode_bc7    BC7 blocks -> RGBA8, every mode                                 (texture2ddecoder.decode_bc7)
  hud_bleed_rgb     colour of opaque pixels into transparent ones, float32         (imgops.bleed_rgb)
  hud_encode_bc7    RGBA8 -> BC7 mode 6, float32, same steps as bc7.py             (bc7.encode_bc7)
Built by tools/android/android_kit.ps1 with the NDK into the APK as lib/arm64-v8a/libtsuki_hud.so (a library: the
phone loads it with dlopen, like any of the app's own libraries). Plain C, no allocation the caller cannot see except
small temporaries. Nothing of the game is in it.
The BC7 partition and anchor tables are those of the BC7 format specification.
*/
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

/* no fused multiply-add: the same roundings as numpy's float32 operations, one at a time */
#ifdef __clang__
#pragma STDC FP_CONTRACT OFF
#endif

#if defined(_WIN32)
#define HUD_API __declspec(dllexport)
#else
#define HUD_API __attribute__((visibility("default")))
#endif

HUD_API int hud_version(void) { return 1; }

/* ------------------------------------------------------------------------------------------------- deswizzle */
/* 0, or -1 when the data is shorter than the layout needs. out: ((w+3)/4) * ((h+3)/4) * 16 bytes. */
HUD_API int hud_deswizzle(const uint8_t *src, size_t n, int width, int height, int bh_log2, uint8_t *out)
{
    const int64_t bw = (width + 3) / 4, bh = (height + 3) / 4, bpb = 16;
    const int64_t gobs = (int64_t)1 << bh_log2;
    const int64_t gobs_x = (bw * bpb + 63) / 64;
    const int64_t row = bw * bpb;
    for (int64_t yb = 0; yb < bh; yb++) {
        const int64_t gob_y = yb / 8, yi = yb % 8;
        const int64_t ybase = (gob_y / gobs) * gobs_x;
        const int64_t yin = (gob_y % gobs) * 512 + (yi / 2) * 64 + (yi % 2) * 16;
        for (int64_t xb = 0; xb < row; xb++) {
            const int64_t xi = xb % 64;
            const int64_t off = (ybase + xb / 64) * gobs * 512 + yin + (xi / 32) * 256 + ((xi % 32) / 16) * 32 + xi % 16;
            if (off < 0 || (size_t)off >= n)
                return -1;
            out[yb * row + xb] = src[off];
        }
    }
    return 0;
}

HUD_API uint64_t hud_fnv1a64(const uint8_t *data, size_t n)
{
    uint64_t h = 0xCBF29CE484222325ull;
    for (size_t i = 0; i < n; i++)
        h = (h ^ data[i]) * 0x100000001B3ull;
    return h;
}

/* ------------------------------------------------------------------------------------------------ BC7 decode */
static const uint16_t P2[64] = {
    0xcccc, 0x8888, 0xeeee, 0xecc8, 0xc880, 0xfeec, 0xfec8, 0xec80,
    0xc800, 0xffec, 0xfe80, 0xe800, 0xffe8, 0xff00, 0xfff0, 0xf000,
    0xf710, 0x008e, 0x7100, 0x08ce, 0x008c, 0x7310, 0x3100, 0x8cce,
    0x088c, 0x3110, 0x6666, 0x366c, 0x17e8, 0x0ff0, 0x718e, 0x399c,
    0xaaaa, 0xf0f0, 0x5a5a, 0x33cc, 0x3c3c, 0x55aa, 0x9696, 0xa55a,
    0x73ce, 0x13c8, 0x324c, 0x3bdc, 0x6996, 0xc33c, 0x9966, 0x0660,
    0x0272, 0x04e4, 0x4e40, 0x2720, 0xc936, 0x936c, 0x39c6, 0x639c,
    0x9336, 0x9cc6, 0x817e, 0xe718, 0xccf0, 0x0fcc, 0x7744, 0xee22,
};
static const uint8_t A2[64] = {
    15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15,
    15, 2, 8, 2, 2, 8, 8, 15, 2, 8, 2, 2, 8, 8, 2, 2,
    15, 15, 6, 8, 2, 8, 15, 15, 2, 8, 2, 2, 2, 15, 15, 6,
    6, 2, 6, 8, 15, 15, 2, 2, 15, 15, 15, 15, 15, 2, 2, 15,
};
static const uint32_t P3[64] = {
    0xaa685050, 0x6a5a5040, 0x5a5a4200, 0x5450a0a8, 0xa5a50000, 0xa0a05050,
    0x5555a0a0, 0x5a5a5050, 0xaa550000, 0xaa555500, 0xaaaa5500, 0x90909090,
    0x94949494, 0xa4a4a4a4, 0xa9a59450, 0x2a0a4250, 0xa5945040, 0x0a425054,
    0xa5a5a500, 0x55a0a0a0, 0xa8a85454, 0x6a6a4040, 0xa4a45000, 0x1a1a0500,
    0x0050a4a4, 0xaaa59090, 0x14696914, 0x69691400, 0xa08585a0, 0xaa821414,
    0x50a4a450, 0x6a5a0200, 0xa9a58000, 0x5090a0a8, 0xa8a09050, 0x24242424,
    0x00aa5500, 0x24924924, 0x24499224, 0x50a50a50, 0x500aa550, 0xaaaa4444,
    0x66660000, 0xa5a0a5a0, 0x50a050a0, 0x69286928, 0x44aaaa44, 0x66666600,
    0xaa444444, 0x54a854a8, 0x95809580, 0x96969600, 0xa85454a8, 0x80959580,
    0xaa141414, 0x96960000, 0xaaaa1414, 0xa05050a0, 0xa0a5a5a0, 0x96000000,
    0x40804080, 0xa9a8a9a8, 0xaaaaaa44, 0x2a4a5254,
};
static const uint8_t A3[2][64] = {
  {
    3, 3, 15, 15, 8, 3, 15, 15, 8, 8, 6, 6, 6, 5, 3, 3,
    3, 3, 8, 15, 3, 3, 6, 10, 5, 8, 8, 6, 8, 5, 15, 15,
    8, 15, 3, 5, 6, 10, 8, 15, 15, 3, 15, 5, 15, 15, 15, 15,
    3, 15, 5, 5, 5, 8, 5, 10, 5, 10, 8, 13, 15, 12, 3, 3,
  },
  {
    15, 8, 8, 3, 15, 15, 3, 8, 15, 15, 15, 15, 15, 15, 15, 8,
    15, 8, 15, 3, 15, 8, 15, 8, 3, 15, 6, 10, 15, 15, 10, 8,
    15, 3, 15, 10, 10, 8, 9, 10, 6, 15, 8, 15, 3, 6, 6, 8,
    15, 3, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 3, 15, 15, 8,
  },
};

static const uint8_t FACTORS[3][16] = {
    {0, 21, 43, 64},
    {0, 9, 18, 27, 37, 46, 55, 64},
    {0, 4, 9, 13, 17, 21, 26, 30, 34, 38, 43, 47, 51, 55, 60, 64},
};

/* subsets, partition bits, rotation bits, index selection bits, colour bits, alpha bits, endpoint p-bits, shared
   p-bits, index bits (primary, secondary) */
static const uint8_t MODES[8][9] = {
    {3, 4, 0, 0, 4, 0, 1, 0, 3}, {2, 6, 0, 0, 6, 0, 0, 1, 3}, {3, 6, 0, 0, 5, 0, 0, 0, 2}, {2, 6, 0, 0, 7, 0, 1, 0, 2},
    {1, 0, 2, 1, 5, 6, 0, 0, 2}, {1, 0, 2, 0, 7, 8, 0, 0, 2}, {1, 0, 0, 0, 7, 7, 1, 0, 4}, {2, 6, 0, 0, 5, 5, 1, 0, 2},
};
static const uint8_t INDEX2[8] = {0, 0, 0, 0, 3, 2, 0, 0};

static unsigned bits_at(const uint8_t *b, unsigned pos, unsigned n)
{
    unsigned v = 0;
    for (unsigned i = 0; i < n; i++)
        v |= (unsigned)((b[(pos + i) >> 3] >> ((pos + i) & 7)) & 1) << i;
    return v;
}

static uint8_t expand(uint8_t v, int bits)
{
    v = (uint8_t)(v << (8 - bits));
    return (uint8_t)(v | (v >> bits));
}

static void decode_block(const uint8_t *b, uint8_t px[16][4])
{
    unsigned pos = 0;
    int mode = 0;
    while (mode < 8 && bits_at(b, pos, 1) == 0) {
        pos++;
        mode++;
    }
    if (mode == 8) {
        memset(px, 0, 64);
        return;
    }
    pos++;
    const uint8_t *mi = MODES[mode];
    const int ns = mi[0], cb = mi[4], ab = mi[5];
    const int pbits = mi[6] ? mi[6] : mi[7];
    const unsigned part = bits_at(b, pos, mi[1]); pos += mi[1];
    const unsigned rot = bits_at(b, pos, mi[2]); pos += mi[2];
    const unsigned isel = bits_at(b, pos, mi[3]); pos += mi[3];
    uint8_t ep[4][6];
    for (int c = 0; c < 3; c++)
        for (int i = 0; i < ns * 2; i++) {
            ep[c][i] = (uint8_t)(bits_at(b, pos, cb) << pbits);
            pos += cb;
        }
    if (ab) {
        for (int i = 0; i < ns * 2; i++) {
            ep[3][i] = (uint8_t)(bits_at(b, pos, ab) << pbits);
            pos += ab;
        }
    } else {
        memset(ep[3], 0xff, 6);
    }
    if (pbits) {
        for (int s = 0; s < ns; s++) {
            const uint8_t pa = (uint8_t)bits_at(b, pos, 1);
            pos++;
            uint8_t pb = pa;
            if (!mi[7]) {
                pb = (uint8_t)bits_at(b, pos, 1);
                pos++;
            }
            for (int c = 0; c < 4; c++) {
                ep[c][s * 2] |= pa;
                ep[c][s * 2 + 1] |= pb;
            }
        }
    }
    for (int c = 0; c < 3; c++)
        for (int i = 0; i < ns * 2; i++)
            ep[c][i] = expand(ep[c][i], cb + pbits);
    if (ab)
        for (int i = 0; i < ns * 2; i++)
            ep[3][i] = expand(ep[3][i], ab + pbits);
    const int ib0 = mi[8], ib1 = INDEX2[mode];
    unsigned off0 = pos, off1 = pos + (unsigned)(ns * (16 * ib0 - 1));
    for (int i = 0; i < 16; i++) {
        int s = 0, anchor = 0;
        if (ns == 2) {
            s = (P2[part] >> i) & 1;
            anchor = s ? A2[part] : 0;
        } else if (ns == 3) {
            s = (int)((P3[part] >> (2 * i)) & 3);
            anchor = s ? A3[s - 1][part] : 0;
        }
        const int is_anchor = i == anchor;
        const int n0 = ib0 - is_anchor, n1 = ib1 ? ib1 - is_anchor : 0;
        const unsigned i0 = bits_at(b, off0, (unsigned)n0);
        const unsigned i1 = ib1 ? bits_at(b, off1, (unsigned)n1) : i0;
        off0 += (unsigned)n0;
        off1 += (unsigned)n1;
        const uint8_t *f0 = FACTORS[ib0 - 2], *f1 = ib1 ? FACTORS[ib1 - 2] : f0;
        const unsigned fc = isel ? f1[i1] : f0[i0];
        const unsigned fa = isel ? f0[i0] : f1[i1];
        uint8_t v[4];
        for (int c = 0; c < 4; c++) {
            const unsigned f = c == 3 ? fa : fc;
            v[c] = (uint8_t)((uint16_t)(ep[c][s * 2] * (64 - f) + ep[c][s * 2 + 1] * f + 32) >> 6);
        }
        if (rot >= 1 && rot <= 3) {
            const uint8_t t = v[3];
            v[3] = v[rot - 1];
            v[rot - 1] = t;
        }
        memcpy(px[i], v, 4);
    }
}

/* blocks: ((w+3)/4) * ((h+3)/4) * 16 bytes, row-major; rgba: w * h * 4 */
HUD_API void hud_decode_bc7(const uint8_t *blocks, int width, int height, uint8_t *rgba)
{
    const int bw = (width + 3) / 4, bh = (height + 3) / 4;
    uint8_t px[16][4];
    for (int by = 0; by < bh; by++)
        for (int bx = 0; bx < bw; bx++) {
            decode_block(blocks + ((size_t)by * bw + bx) * 16, px);
            for (int y = 0; y < 4; y++) {
                const int yy = by * 4 + y;
                if (yy >= height)
                    break;
                for (int x = 0; x < 4; x++) {
                    const int xx = bx * 4 + x;
                    if (xx < width)
                        memcpy(rgba + ((size_t)yy * width + xx) * 4, px[y * 4 + x], 4);
                }
            }
        }
}

/* -------------------------------------------------------------------------------------------------- bleed */
/* In place on rgba (w * h * 4). 0, or -1 when out of memory. Same steps as imgops.bleed_rgb, in float32. */
HUD_API int hud_bleed_rgb(uint8_t *rgba, int w, int h, int min_alpha, int rounds)
{
    const size_t n = (size_t)w * h;
    uint8_t *known = malloc(n), *grow = malloc(n);
    float *rgb = malloc(n * 3 * sizeof(float)), *acc = malloc(n * 3 * sizeof(float)), *cnt = malloc(n * sizeof(float));
    if (!known || !grow || !rgb || !acc || !cnt) {
        free(known); free(grow); free(rgb); free(acc); free(cnt);
        return -1;
    }
    size_t nk = 0;
    for (size_t i = 0; i < n; i++) {
        known[i] = rgba[i * 4 + 3] >= min_alpha;
        nk += known[i];
        for (int c = 0; c < 3; c++)
            rgb[i * 3 + c] = known[i] ? (float)rgba[i * 4 + c] : 0.0f;
    }
    if (nk == 0)
        goto done;
    for (int r = 0; r < rounds; r++) {
        size_t todo = 0;
        for (size_t i = 0; i < n; i++)
            todo += !known[i];
        if (!todo)
            break;
        memset(acc, 0, n * 3 * sizeof(float));
        memset(cnt, 0, n * sizeof(float));
        /* the neighbours in the order of imgops (dy, dx from -1 to 1): the one at (y - dy, x - dx) */
        for (int dy = -1; dy <= 1; dy++)
            for (int dx = -1; dx <= 1; dx++) {
                if (!dy && !dx)
                    continue;
                for (int y = 0; y < h; y++) {
                    const int sy = y - dy;
                    for (int x = 0; x < w; x++) {
                        const int sx = x - dx;
                        const size_t i = (size_t)y * w + x;
                        const int k = sy >= 0 && sy < h && sx >= 0 && sx < w && known[(size_t)sy * w + sx];
                        const float kf = k ? 1.0f : 0.0f;
                        for (int c = 0; c < 3; c++) {
                            const float cv = (sy >= 0 && sy < h && sx >= 0 && sx < w) ? rgb[((size_t)sy * w + sx) * 3 + c] : 0.0f;
                            acc[i * 3 + c] += cv * kf;
                        }
                        cnt[i] += kf;
                    }
                }
            }
        size_t ng = 0;
        for (size_t i = 0; i < n; i++) {
            grow[i] = !known[i] && cnt[i] > 0;
            ng += grow[i];
        }
        if (!ng)
            break;
        for (size_t i = 0; i < n; i++)
            if (grow[i]) {
                for (int c = 0; c < 3; c++)
                    rgb[i * 3 + c] = acc[i * 3 + c] / cnt[i];
                known[i] = 1;
            }
    }
    {
        size_t left = 0;
        for (size_t i = 0; i < n; i++)
            left += !known[i];
        if (left) {
            float mean[3] = {0, 0, 0};
            float cntf = 0;
            for (size_t i = 0; i < n; i++)
                if (rgba[i * 4 + 3] >= min_alpha) {
                    for (int c = 0; c < 3; c++)
                        mean[c] += rgb[i * 3 + c];
                    cntf += 1;
                }
            for (int c = 0; c < 3; c++)
                mean[c] = mean[c] / cntf;
            for (size_t i = 0; i < n; i++)
                if (!known[i])
                    for (int c = 0; c < 3; c++)
                        rgb[i * 3 + c] = mean[c];
        }
    }
    for (size_t i = 0; i < n; i++)
        if (rgba[i * 4 + 3] < min_alpha)
            for (int c = 0; c < 3; c++) {
                float v = rgb[i * 3 + c] + 0.5f;
                v = v < 0 ? 0 : (v > 255 ? 255 : v);
                rgba[i * 4 + c] = (uint8_t)v;
            }
done:
    free(known); free(grow); free(rgb); free(acc); free(cnt);
    return 0;
}

/* ------------------------------------------------------------------------------------------- BC7 mode 6 encode */
static const int32_t W6[16] = {0, 4, 9, 13, 17, 21, 26, 30, 34, 38, 43, 47, 51, 55, 60, 64};
static const float CW[4] = {1.0f, 1.0f, 1.0f, 8.0f};

static float clampf(float v, float lo, float hi) { return v < lo ? lo : (v > hi ? hi : v); }

/* bc7._quant for one endpoint */
static void quant(const float e[4], int q[4], int *pbit, float rec[4])
{
    float t[4], best_err = 0;
    for (int c = 0; c < 4; c++)
        t[c] = clampf(e[c], 0.0f, 255.0f);
    for (int p = 0; p < 2; p++) {
        int qq[4];
        float rr[4], err = 0.0f;
        for (int c = 0; c < 4; c++) {
            float v = rintf((t[c] - (float)p) / 2.0f);
            v = clampf(v, 0.0f, 127.0f);
            qq[c] = (int)v;
            rr[c] = v * 2.0f + (float)p;
            const float d = rr[c] - t[c];
            err += (d * d) * CW[c];
        }
        if (p == 0 || err < best_err) {
            best_err = err;
            memcpy(q, qq, sizeof qq);
            memcpy(rec, rr, sizeof rr);
            *pbit = p;
        }
    }
}

/* numpy's float32 sum of 16 contiguous values (pairwise: 8 partial sums) */
static float sum16(const float a[16])
{
    float r[8];
    for (int j = 0; j < 8; j++)
        r[j] = a[j] + a[8 + j];
    return ((r[0] + r[1]) + (r[2] + r[3])) + ((r[4] + r[5]) + (r[6] + r[7]));
}

/* bc7._indices for one block */
static float indices(const float px[16][4], const int e0[4], const int e1[4], const float wt[16][4], int idx[16])
{
    float pal[16][4], best[16];
    for (int k = 0; k < 16; k++)
        for (int c = 0; c < 4; c++)
            pal[k][c] = (float)(((64 - W6[k]) * e0[c] + W6[k] * e1[c] + 32) / 64);
    for (int k = 0; k < 16; k++)
        for (int p = 0; p < 16; p++) {
            float t[4];
            for (int c = 0; c < 4; c++) {
                t[c] = px[p][c] - pal[k][c];
                t[c] = t[c] * t[c];
                t[c] = t[c] * wt[p][c];
            }
            const float d = ((t[0] + t[1]) + t[2]) + t[3];
            if (k == 0 || d < best[p]) {
                best[p] = d;
                idx[p] = k;
            }
        }
    return sum16(best);
}

static void put_bits(uint8_t out[16], unsigned *pos, unsigned v, unsigned n)
{
    for (unsigned i = 0; i < n; i++, (*pos)++)
        if ((v >> i) & 1)
            out[*pos >> 3] |= (uint8_t)(1u << (*pos & 7));
}

static void encode_block(const float px[16][4], uint8_t out[16])
{
    float wt[16][4], sw[16][4];
    for (int p = 0; p < 16; p++) {
        const float a = px[p][3] / 255.0f;
        for (int c = 0; c < 3; c++)
            wt[p][c] = a > 0.02f ? a : 0.02f;
        wt[p][3] = CW[3];
        for (int c = 0; c < 4; c++)
            sw[p][c] = sqrtf(wt[p][c]);
    }
    float num[4] = {0, 0, 0, 0}, den[4] = {0, 0, 0, 0}, mean[4];
    for (int p = 0; p < 16; p++)
        for (int c = 0; c < 4; c++) {
            num[c] += px[p][c] * wt[p][c];
            den[c] += wt[p][c];
        }
    for (int c = 0; c < 4; c++)
        mean[c] = num[c] / den[c];
    float cc[16][4];
    for (int p = 0; p < 16; p++)
        for (int c = 0; c < 4; c++)
            cc[p][c] = (px[p][c] - mean[c]) * sw[p][c];
    float cov[4][4];
    for (int i = 0; i < 4; i++)
        for (int j = 0; j < 4; j++) {
            float s = 0.0f;
            for (int p = 0; p < 16; p++)
                s += cc[p][i] * cc[p][j];
            cov[i][j] = s;
        }
    float v[4] = {1, 1, 1, 1};
    for (int it = 0; it < 6; it++) {
        float nv[4];
        for (int i = 0; i < 4; i++) {
            float s = 0.0f;
            for (int j = 0; j < 4; j++)
                s += cov[i][j] * v[j];
            nv[i] = s;
        }
        float n2 = 0.0f;
        for (int i = 0; i < 4; i++)
            n2 += nv[i] * nv[i];
        float nrm = sqrtf(n2);
        if (nrm < 1e-6f)
            nrm = 1e-6f;
        for (int i = 0; i < 4; i++)
            v[i] = nv[i] / nrm;
    }
    int pmin = 0, pmax = 0;
    float vmin = 0, vmax = 0;
    for (int p = 0; p < 16; p++) {
        float s = 0.0f;
        for (int i = 0; i < 4; i++)
            s += cc[p][i] * v[i];
        if (p == 0 || s < vmin) { vmin = s; pmin = p; }
        if (p == 0 || s > vmax) { vmax = s; pmax = p; }
    }
    float e0[4], e1[4];
    memcpy(e0, px[pmin], sizeof e0);
    memcpy(e1, px[pmax], sizeof e1);
    float amin = px[0][3], amax = px[0][3];
    for (int p = 1; p < 16; p++) {
        if (px[p][3] < amin) amin = px[p][3];
        if (px[p][3] > amax) amax = px[p][3];
    }
    const int const_a = amin == amax;
    if (const_a) {
        e0[3] = amin;
        e1[3] = amin;
    }
    double best_err = INFINITY;
    int bq0[4] = {0}, bq1[4] = {0}, bp0 = 0, bp1 = 0, bidx[16] = {0}, have = 0;
    for (int it = 0; it < 4; it++) {
        int q0[4], q1[4], p0, p1, r0i[4], r1i[4], idx[16];
        float r0[4], r1[4];
        quant(e0, q0, &p0, r0);
        quant(e1, q1, &p1, r1);
        for (int c = 0; c < 4; c++) {
            r0i[c] = (int)r0[c];
            r1i[c] = (int)r1[c];
        }
        const float err = indices(px, r0i, r1i, wt, idx);
        if (!have || (double)err < best_err) {
            best_err = err;
            memcpy(bq0, q0, sizeof q0); memcpy(bq1, q1, sizeof q1);
            bp0 = p0; bp1 = p1;
            memcpy(bidx, idx, sizeof idx);
            have = 1;
        }
        /* least-squares refinement of the endpoints from the indices */
        float a[4] = {0}, b[4] = {0}, d[4] = {0}, sx[4] = {0}, sy[4] = {0};
        for (int p = 0; p < 16; p++) {
            const float wv = (float)((double)W6[idx[p]] / 64.0);
            const float om = 1.0f - wv;
            for (int c = 0; c < 4; c++) {
                a[c] += wt[p][c] * (om * om);
                b[c] += (wt[p][c] * om) * wv;
                d[c] += wt[p][c] * (wv * wv);
                sx[c] += (wt[p][c] * om) * px[p][c];
                sy[c] += (wt[p][c] * wv) * px[p][c];
            }
        }
        for (int c = 0; c < 4; c++) {
            const float det = a[c] * d[c] - b[c] * b[c];
            float n0 = e0[c], n1 = e1[c];
            if (fabsf(det) > 1e-6f) {
                n0 = (d[c] * sx[c] - b[c] * sy[c]) / det;
                n1 = (a[c] * sy[c] - b[c] * sx[c]) / det;
            }
            e0[c] = clampf(n0, 0.0f, 255.0f);
            e1[c] = clampf(n1, 0.0f, 255.0f);
        }
        if (const_a) {
            e0[3] = amin;
            e1[3] = amin;
        }
    }
    /* pixel 0's index must have its top bit clear: swap the endpoints and invert the indices */
    if (bidx[0] >= 8) {
        int t[4];
        memcpy(t, bq0, sizeof t); memcpy(bq0, bq1, sizeof t); memcpy(bq1, t, sizeof t);
        const int tp = bp0; bp0 = bp1; bp1 = tp;
        for (int p = 0; p < 16; p++)
            bidx[p] = 15 - bidx[p];
    }
    memset(out, 0, 16);
    unsigned pos = 0;
    put_bits(out, &pos, 0x40, 7);
    for (int c = 0; c < 4; c++) {
        put_bits(out, &pos, (unsigned)bq0[c], 7);
        put_bits(out, &pos, (unsigned)bq1[c], 7);
    }
    put_bits(out, &pos, (unsigned)bp0, 1);
    put_bits(out, &pos, (unsigned)bp1, 1);
    put_bits(out, &pos, (unsigned)bidx[0], 3);
    for (int p = 1; p < 16; p++)
        put_bits(out, &pos, (unsigned)bidx[p], 4);
}

/* rgba: w * h * 4 (edges replicated up to a multiple of 4, as bc7._blocks); out: ((w+3)/4) * ((h+3)/4) * 16 bytes,
   row-major. Returns the number of blocks. */
HUD_API int hud_encode_bc7(const uint8_t *rgba, int w, int h, uint8_t *out)
{
    const int bw = (w + 3) / 4, bh = (h + 3) / 4;
    float px[16][4];
    for (int by = 0; by < bh; by++)
        for (int bx = 0; bx < bw; bx++) {
            for (int y = 0; y < 4; y++)
                for (int x = 0; x < 4; x++) {
                    int yy = by * 4 + y, xx = bx * 4 + x;
                    if (yy >= h) yy = h - 1;
                    if (xx >= w) xx = w - 1;
                    for (int c = 0; c < 4; c++)
                        px[y * 4 + x][c] = (float)rgba[((size_t)yy * w + xx) * 4 + c];
                }
            encode_block(px, out + ((size_t)by * bw + bx) * 16);
        }
    return bw * bh;
}
