// ASTC LDR decoder for two-dimensional blocks, from the Khronos Data Format Specification (chapter
// "ASTC Compressed Texture Image Formats"). Section names below are the specification's.
#include "astc.h"
#include <emmintrin.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>

typedef struct { uint8_t bits, trits, quints; } ise_range;
// Levels 2,3,4,5,6,8,10,12,16,20,24,32 (weights use these 12) and 40..256. Colours use index 4 up.
static const ise_range RANGE[21] = {
    { 1, 0, 0 }, { 0, 1, 0 }, { 2, 0, 0 }, { 0, 0, 1 }, { 1, 1, 0 }, { 3, 0, 0 }, { 1, 0, 1 }, { 2, 1, 0 }, { 4, 0, 0 },
    { 2, 0, 1 }, { 3, 1, 0 }, { 5, 0, 0 }, { 3, 0, 1 }, { 4, 1, 0 }, { 6, 0, 0 }, { 4, 0, 1 }, { 5, 1, 0 }, { 7, 0, 0 },
    { 5, 0, 1 }, { 6, 1, 0 }, { 8, 0, 0 },
};
enum { R_WEIGHTS = 12, R_COLOR_MIN = 4, R_COUNT = 21 };

static uint8_t g_trits[256][5], g_quints[128][3];
static uint8_t g_wq[R_WEIGHTS][32];   // weight unquantization, 0..64
static uint8_t g_cq[R_COUNT][256];    // colour endpoint unquantization, 0..255

typedef struct { uint8_t idx[4], w[4]; } infill;  // bilinear weight infill of one texel
typedef struct {
    int bw, bh;
    uint8_t *part[3];         // partition index of every texel, [count - 2][seed * texels]
    infill *grid[13][13];     // [grid width][grid height]
} footprint;
static footprint g_fp[14];
static const uint8_t FP_SIZE[14][2] = { { 4, 4 }, { 5, 4 }, { 5, 5 }, { 6, 5 }, { 6, 6 }, { 8, 5 }, { 8, 6 }, { 8, 8 },
                                        { 10, 5 }, { 10, 6 }, { 10, 8 }, { 10, 10 }, { 12, 10 }, { 12, 12 } };

// ---- Integer Sequence Encoding ----
static int ise_bits(int count, int r) {
    return count * RANGE[r].bits + (RANGE[r].trits ? (8 * count + 4) / 5 : 0) + (RANGE[r].quints ? (7 * count + 2) / 3 : 0);
}
static void init_trits_quints(void) {
    for (int t = 0; t < 256; t++) {
        int c, t4, t3, t2, t1, t0;
        if ((t >> 2 & 7) == 7) { c = (t >> 5 & 7) << 2 | (t & 3); t4 = t3 = 2; }
        else {
            c = t & 31;
            if ((t >> 5 & 3) == 3) { t4 = 2; t3 = t >> 7; } else { t4 = t >> 7; t3 = t >> 5 & 3; }
        }
        if ((c & 3) == 3) { t2 = 2; t1 = c >> 4; t0 = (c >> 3 & 1) << 1 | ((c >> 2 & 1) & ~(c >> 3 & 1)); }
        else if ((c >> 2 & 3) == 3) { t2 = 2; t1 = 2; t0 = c & 3; }
        else { t2 = c >> 4; t1 = c >> 2 & 3; t0 = (c >> 1 & 1) << 1 | ((c & 1) & ~(c >> 1 & 1)); }
        uint8_t v[5] = { (uint8_t)t0, (uint8_t)t1, (uint8_t)t2, (uint8_t)t3, (uint8_t)t4 };
        memcpy(g_trits[t], v, 5);
    }
    for (int q = 0; q < 128; q++) {
        int q2, q1, q0;
        if ((q >> 1 & 3) == 3 && (q >> 5 & 3) == 0) {
            int b0 = q & 1;
            q2 = b0 << 2 | ((q >> 4 & 1) & ~b0) << 1 | ((q >> 3 & 1) & ~b0);
            q1 = q0 = 4;
        } else {
            int c;
            if ((q >> 1 & 3) == 3) { q2 = 4; c = (q >> 3 & 3) << 3 | (~(q >> 5) & 3) << 1 | (q & 1); }
            else { q2 = q >> 5 & 3; c = q & 31; }
            if ((c & 7) == 5) { q1 = 4; q0 = c >> 3 & 3; } else { q1 = c >> 3 & 3; q0 = c & 7; }
        }
        uint8_t v[3] = { (uint8_t)q0, (uint8_t)q1, (uint8_t)q2 };
        memcpy(g_quints[q], v, 3);
    }
}
static int bit(int v, int i) { return v >> i & 1; }
static void init_unquant(void) {
    for (int r = 0; r < R_COUNT; r++) {  // Endpoint Unquantization
        int n = RANGE[r].bits, top = RANGE[r].trits ? 3 : RANGE[r].quints ? 5 : 1;
        for (int d = 0; d < top; d++)
            for (int m = 0; m < 1 << n; m++) {
                int v = 0;
                if (top == 1) {  // bit replication
                    for (int s = 8 - n; s > -n; s -= n) v |= s >= 0 ? m << s : m >> -s;
                } else {
                    int a = bit(m, 0) ? 0x1ff : 0, b = bit(m, 1), c = bit(m, 2), e = bit(m, 3), f = bit(m, 4), g = bit(m, 5);
                    int B = 0, C = 0;
                    if (top == 3) switch (n) {
                        case 1: C = 204; break;
                        case 2: B = b << 8 | b << 4 | b << 2 | b << 1; C = 93; break;
                        case 3: B = c << 8 | b << 7 | c << 3 | b << 2 | c << 1 | b; C = 44; break;
                        case 4: B = e << 8 | c << 7 | b << 6 | e << 2 | c << 1 | b; C = 22; break;
                        case 5: B = f << 8 | e << 7 | c << 6 | b << 5 | f << 1 | e; C = 11; break;
                        case 6: B = g << 8 | f << 7 | e << 6 | c << 5 | b << 4 | g; C = 5; break;
                    } else switch (n) {
                        case 1: C = 113; break;
                        case 2: B = b << 8 | b << 3 | b << 2; C = 54; break;
                        case 3: B = c << 8 | b << 7 | c << 2 | b << 1 | c; C = 26; break;
                        case 4: B = e << 8 | c << 7 | b << 6 | e << 1 | c; C = 13; break;
                        case 5: B = f << 8 | e << 7 | c << 6 | b << 5 | f; C = 6; break;
                    }
                    int t = (d * C + B) ^ a;
                    v = (a & 0x80) | (t >> 2);
                }
                if ((d << n | m) < 256) g_cq[r][d << n | m] = (uint8_t)v;
            }
    }
    for (int r = 0; r < R_WEIGHTS; r++) {  // Weight Unquantization
        int n = RANGE[r].bits, top = RANGE[r].trits ? 3 : RANGE[r].quints ? 5 : 1;
        for (int d = 0; d < top; d++)
            for (int m = 0; m < 1 << n; m++) {
                int v = 0;
                if (top == 1) {
                    for (int s = 6 - n; s > -n; s -= n) v |= s >= 0 ? m << s : m >> -s;
                } else if (n == 0) {
                    static const uint8_t tri[3] = { 0, 32, 63 }, qui[5] = { 0, 16, 32, 47, 63 };
                    v = top == 3 ? tri[d] : qui[d];
                } else {
                    int a = bit(m, 0) ? 0x7f : 0, b = bit(m, 1), c = bit(m, 2), B = 0, C = 0;
                    if (top == 3) switch (n) {
                        case 1: C = 50; break;
                        case 2: B = b << 6 | b << 2 | b; C = 23; break;
                        case 3: B = c << 6 | b << 5 | c << 1 | b; C = 11; break;
                    } else switch (n) {
                        case 1: C = 28; break;
                        case 2: B = b << 6 | b << 1; C = 13; break;
                    }
                    int t = (d * C + B) ^ a;
                    v = (a & 0x20) | (t >> 2);
                }
                if (v > 32) v++;
                g_wq[r][d << n | m] = (uint8_t)v;
            }
    }
}

typedef struct { uint64_t lo, hi; } u128;
static u128 shr(u128 v, int n) {
    if (n >= 128) return (u128){ 0, 0 };
    if (n >= 64) return (u128){ v.hi >> (n - 64), 0 };
    return n ? (u128){ v.lo >> n | v.hi << (64 - n), v.hi >> n } : v;
}
static u128 low(u128 v, int n) {
    if (n >= 128) return v;
    if (n >= 64) return (u128){ v.lo, n == 64 ? 0 : v.hi & ((1ull << (n - 64)) - 1) };
    return (u128){ v.lo & ((1ull << n) - 1), 0 };
}
static uint32_t field(u128 v, int pos, int n) { return n ? (uint32_t)(shr(v, pos).lo & ((1ull << n) - 1)) : 0; }

// v holds the sequence from bit 0 up; the bits after its end must already be zero.
static void ise_decode(u128 v, int count, int r, const uint8_t *unquant, uint8_t *out) {
    int n = RANGE[r].bits;
    uint32_t mask = (1u << n) - 1;
#define TAKE(k) (tmp = (uint32_t)v.lo & ((1u << (k)) - 1), v = shr(v, (k)), tmp)
    uint32_t tmp;
    if (RANGE[r].trits) {
        for (int i = 0; i < count; i += 5) {
            uint32_t m[5], t;
            m[0] = TAKE(n); t = TAKE(2);
            m[1] = TAKE(n); t |= TAKE(2) << 2;
            m[2] = TAKE(n); t |= TAKE(1) << 4;
            m[3] = TAKE(n); t |= TAKE(2) << 5;
            m[4] = TAKE(n); t |= TAKE(1) << 7;
            for (int k = 0; k < 5 && i + k < count; k++) out[i + k] = unquant[(uint32_t)g_trits[t][k] << n | m[k]];
        }
    } else if (RANGE[r].quints) {
        for (int i = 0; i < count; i += 3) {
            uint32_t m[3], q;
            m[0] = TAKE(n); q = TAKE(3);
            m[1] = TAKE(n); q |= TAKE(2) << 3;
            m[2] = TAKE(n); q |= TAKE(2) << 5;
            for (int k = 0; k < 3 && i + k < count; k++) out[i + k] = unquant[(uint32_t)g_quints[q][k] << n | m[k]];
        }
    } else {
        for (int i = 0; i < count; i++) { out[i] = unquant[v.lo & mask]; v = shr(v, n); }
    }
#undef TAKE
}

// ---- Partition Pattern Generation ----
static uint32_t hash52(uint32_t p) {
    p ^= p >> 15; p *= 0xEEDE0891u; p ^= p >> 5; p += p << 16;
    p ^= p >> 7; p ^= p >> 3; p ^= p << 6; p ^= p >> 17;
    return p;
}
static int select_partition(int seed, int x, int y, int count, bool small) {
    if (small) { x <<= 1; y <<= 1; }
    seed += (count - 1) * 1024;
    uint32_t r = hash52((uint32_t)seed);
    int s[8];
    for (int i = 0; i < 8; i++) { s[i] = (int)(r >> (4 * i) & 15); s[i] *= s[i]; }
    int sh1, sh2;
    if (seed & 1) { sh1 = seed & 2 ? 4 : 5; sh2 = count == 3 ? 6 : 5; }
    else { sh1 = count == 3 ? 6 : 5; sh2 = seed & 2 ? 4 : 5; }
    for (int i = 0; i < 8; i++) s[i] >>= i & 1 ? sh2 : sh1;
    int a = (int)((uint32_t)(s[0] * x + s[1] * y) + (r >> 14)) & 63;
    int b = (int)((uint32_t)(s[2] * x + s[3] * y) + (r >> 10)) & 63;
    int c = count < 3 ? 0 : (int)((uint32_t)(s[4] * x + s[5] * y) + (r >> 6)) & 63;
    int d = count < 4 ? 0 : (int)((uint32_t)(s[6] * x + s[7] * y) + (r >> 2)) & 63;
    if (a >= b && a >= c && a >= d) return 0;
    if (b >= c && b >= d) return 1;
    return c >= d ? 2 : 3;
}

void astc_init(void) {
    init_trits_quints();
    init_unquant();
    for (int f = 0; f < 14; f++) {
        footprint *fp = &g_fp[f];
        int bw = fp->bw = FP_SIZE[f][0], bh = fp->bh = FP_SIZE[f][1], n = bw * bh;
        for (int c = 2; c <= 4; c++) {
            uint8_t *t = fp->part[c - 2] = malloc((size_t)1024 * n);
            for (int seed = 0; seed < 1024; seed++)
                for (int y = 0; y < bh; y++)
                    for (int x = 0; x < bw; x++) *t++ = (uint8_t)select_partition(seed, x, y, c, n < 31);
        }
        // Weight Infill Procedure
        int ds = (1024 + bw / 2) / (bw - 1), dt = (1024 + bh / 2) / (bh - 1);
        for (int gw = 2; gw <= bw; gw++)
            for (int gh = 2; gh <= bh; gh++) {
                if (gw * gh > 64) continue;
                infill *in = fp->grid[gw][gh] = malloc(sizeof(infill) * n);
                for (int y = 0; y < bh; y++)
                    for (int x = 0; x < bw; x++, in++) {
                        int gs = (ds * x * (gw - 1) + 32) >> 6, gt = (dt * y * (gh - 1) + 32) >> 6;
                        int js = gs >> 4, fs = gs & 15, jt = gt >> 4, ft = gt & 15, v0 = js + jt * gw;
                        int w11 = (fs * ft + 8) >> 4;
                        in->w[0] = (uint8_t)(16 - fs - ft + w11); in->w[1] = (uint8_t)(fs - w11);
                        in->w[2] = (uint8_t)(ft - w11); in->w[3] = (uint8_t)w11;
                        // A neighbour outside the grid always has weight 0: point it at a valid entry.
                        in->idx[0] = (uint8_t)v0; in->idx[1] = (uint8_t)(in->w[1] ? v0 + 1 : v0);
                        in->idx[2] = (uint8_t)(in->w[2] ? v0 + gw : v0); in->idx[3] = (uint8_t)(in->w[3] ? v0 + gw + 1 : v0);
                    }
            }
    }
}

// ---- Block modes and colour endpoints ----
static bool block_mode(uint32_t m, int *gw, int *gh, bool *dual, int *range) {
    int a = m >> 5 & 3, r = m >> 4 & 1, h = m >> 9 & 1, d = m >> 10 & 1;
    if (m & 3) {
        int b = m >> 7 & 3;
        r |= (int)(m & 3) << 1;
        switch (m >> 2 & 3) {
        case 0: *gw = b + 4; *gh = a + 2; break;
        case 1: *gw = b + 8; *gh = a + 2; break;
        case 2: *gw = a + 2; *gh = b + 8; break;
        default:
            if (b & 2) { *gw = (b & 1) + 2; *gh = a + 2; } else { *gw = a + 2; *gh = (b & 1) + 6; }
        }
    } else {
        if (!(m >> 2 & 3)) return false;
        r |= (int)(m >> 2 & 3) << 1;
        switch (m >> 7 & 3) {
        case 0: *gw = 12; *gh = a + 2; break;
        case 1: *gw = a + 2; *gh = 12; break;
        case 2: *gw = a + 6; *gh = (int)(m >> 9 & 3) + 6; d = h = 0; break;
        default:
            if (a == 0) { *gw = 6; *gh = 10; } else if (a == 1) { *gw = 10; *gh = 6; } else return false;
        }
    }
    *dual = d != 0;
    *range = r - 2 + 6 * h;
    return true;
}
static int clamp255(int v) { return v < 0 ? 0 : v > 255 ? 255 : v; }
static void set4(int *e, int r, int g, int b, int a) { e[0] = clamp255(r); e[1] = clamp255(g); e[2] = clamp255(b); e[3] = clamp255(a); }
static void contract(int *e, int r, int g, int b, int a) { set4(e, (r + b) >> 1, (g + b) >> 1, b, a); }  // "blue contraction"
static void transfer(int *a, int *b) {  // bit_transfer_signed
    *b = *b >> 1 | (*a & 0x80);
    *a = *a >> 1 & 0x3f;
    if (*a & 0x20) *a -= 0x40;
}
// LDR endpoint modes. False for the HDR ones, which the LDR profile cannot show.
static bool endpoints(int cem, const uint8_t *in, int *e0, int *e1) {
    int v[8];
    for (int i = 0; i < 2 * ((cem >> 2) + 1); i++) v[i] = in[i];
    switch (cem) {
    case 0: set4(e0, v[0], v[0], v[0], 255); set4(e1, v[1], v[1], v[1], 255); return true;
    case 1: {
        int l0 = v[0] >> 2 | (v[1] & 0xc0), l1 = l0 + (v[1] & 0x3f);
        set4(e0, l0, l0, l0, 255); set4(e1, l1, l1, l1, 255);
        return true;
    }
    case 4: set4(e0, v[0], v[0], v[0], v[2]); set4(e1, v[1], v[1], v[1], v[3]); return true;
    case 5:
        transfer(&v[1], &v[0]); transfer(&v[3], &v[2]);
        set4(e0, v[0], v[0], v[0], v[2]); set4(e1, v[0] + v[1], v[0] + v[1], v[0] + v[1], v[2] + v[3]);
        return true;
    case 6: case 10:
        set4(e0, v[0] * v[3] >> 8, v[1] * v[3] >> 8, v[2] * v[3] >> 8, cem == 10 ? v[4] : 255);
        set4(e1, v[0], v[1], v[2], cem == 10 ? v[5] : 255);
        return true;
    case 8: case 12: {
        int a0 = cem == 12 ? v[6] : 255, a1 = cem == 12 ? v[7] : 255;
        if (v[1] + v[3] + v[5] >= v[0] + v[2] + v[4]) { set4(e0, v[0], v[2], v[4], a0); set4(e1, v[1], v[3], v[5], a1); }
        else { contract(e0, v[1], v[3], v[5], a1); contract(e1, v[0], v[2], v[4], a0); }
        return true;
    }
    case 9: case 13: {
        int a0 = 255, a1 = 255;
        transfer(&v[1], &v[0]); transfer(&v[3], &v[2]); transfer(&v[5], &v[4]);
        if (cem == 13) { transfer(&v[7], &v[6]); a0 = v[6]; a1 = v[6] + v[7]; }
        if (v[1] + v[3] + v[5] >= 0) { set4(e0, v[0], v[2], v[4], a0); set4(e1, v[0] + v[1], v[2] + v[3], v[4] + v[5], a1); }
        else { contract(e0, v[0] + v[1], v[2] + v[3], v[4] + v[5], a1); contract(e1, v[0], v[2], v[4], a0); }
        return true;
    }
    }
    return false;
}

static void fill(uint32_t *out, int n, uint32_t c) { for (int i = 0; i < n; i++) out[i] = c; }
#define MAGENTA 0xffff00ffu

static uint64_t reverse64(uint64_t v) {
#if defined(__clang__)
    return __builtin_bitreverse64(v);
#else
    v = (v >> 1 & 0x5555555555555555ull) | (v & 0x5555555555555555ull) << 1;
    v = (v >> 2 & 0x3333333333333333ull) | (v & 0x3333333333333333ull) << 2;
    v = (v >> 4 & 0x0f0f0f0f0f0f0f0full) | (v & 0x0f0f0f0f0f0f0f0full) << 4;
    return __builtin_bswap64(v);
#endif
}

static void decode_block(const footprint *fp, const uint8_t *src, uint32_t *out) {
    int n = fp->bw * fp->bh;
    u128 b;
    memcpy(&b, src, 16);
    if ((b.lo & 0x1ff) == 0x1fc) {  // Void-Extent Blocks: one colour, UNORM16
        uint64_t ext = b.lo >> 12;
        int s0 = (int)(ext & 0x1fff), s1 = (int)(ext >> 13 & 0x1fff), t0 = (int)(ext >> 26 & 0x1fff), t1 = (int)(ext >> 39 & 0x1fff);
        bool none = s0 == 0x1fff && s1 == 0x1fff && t0 == 0x1fff && t1 == 0x1fff;
        if ((b.lo >> 9 & 1) || (b.lo >> 10 & 3) != 3 || (!none && (s0 >= s1 || t0 >= t1))) { fill(out, n, MAGENTA); return; }
        uint32_t c = (uint32_t)(b.hi >> 8 & 0xff) | (uint32_t)(b.hi >> 24 & 0xff) << 8 | (uint32_t)(b.hi >> 40 & 0xff) << 16 |
                     (uint32_t)(b.hi >> 56) << 24;
        fill(out, n, c);
        return;
    }
    int gw, gh, wr;
    bool dual;
    if (!block_mode((uint32_t)b.lo & 0x7ff, &gw, &gh, &dual, &wr) || gw > fp->bw || gh > fp->bh) { fill(out, n, MAGENTA); return; }
    int wcount = gw * gh * (dual ? 2 : 1), wbits = ise_bits(wcount, wr);
    int parts = (int)(b.lo >> 11 & 3) + 1;
    if (wcount > 64 || wbits < 24 || wbits > 96 || (dual && parts == 4)) { fill(out, n, MAGENTA); return; }

    int below = 128 - wbits, start, cem[4], values = 0, seed = 0;
    if (parts == 1) { cem[0] = (int)(b.lo >> 13 & 15); start = 17; }
    else {
        seed = (int)(b.lo >> 13 & 1023);
        uint32_t enc = (uint32_t)(b.lo >> 23 & 63);
        start = 29;
        if (!(enc & 3)) for (int i = 0; i < parts; i++) cem[i] = (int)(enc >> 2);
        else {
            int extra = 3 * parts - 4;
            below -= extra;
            enc |= field(b, below, extra) << 6;
            for (int i = 0; i < parts; i++)
                cem[i] = (int)((enc & 3) - 1 + (enc >> (2 + i) & 1)) << 2 | (int)(enc >> (2 + parts + 2 * i) & 3);
        }
    }
    int ccs = -1;
    if (dual) { below -= 2; ccs = (int)field(b, below, 2); }
    for (int i = 0; i < parts; i++) values += 2 * ((cem[i] >> 2) + 1);
    int avail = below - start, cr = R_COUNT - 1;
    if (values > 18) { fill(out, n, MAGENTA); return; }
    while (cr >= R_COLOR_MIN && ise_bits(values, cr) > avail) cr--;  // the finest range that fits
    if (cr < R_COLOR_MIN) { fill(out, n, MAGENTA); return; }

    uint8_t cv[24], w[80];
    ise_decode(low(shr(b, start), ise_bits(values, cr)), values, cr, g_cq[cr], cv);
    u128 rev = { reverse64(b.hi), reverse64(b.lo) };  // weights are stored from the top bit down
    ise_decode(low(rev, wbits), wcount, wr, g_wq[wr], w);

    __m128i ep[4];  // per partition: r0 r1 g0 g1 b0 b1 a0 a1
    const uint8_t *next = cv;
    for (int i = 0; i < parts; i++) {
        int e0[4], e1[4];
        if (!endpoints(cem[i], next, e0, e1)) { set4(e0, 255, 0, 255, 255); set4(e1, 255, 0, 255, 255); }
        next += 2 * ((cem[i] >> 2) + 1);
        ep[i] = _mm_set_epi16((short)e1[3], (short)e0[3], (short)e1[2], (short)e0[2], (short)e1[1], (short)e0[1], (short)e1[0], (short)e0[0]);
    }

    // Weight Application, in the 8-bit form of VK_EXT_astc_decode_mode (also what sRGB uses):
    // (e0 * (64 - w) + e1 * w + 32) >> 6.
    const infill *in = fp->grid[gw][gh];
    const uint8_t *part = parts > 1 ? fp->part[parts - 2] + (size_t)seed * n : NULL;
    const __m128i round = _mm_set1_epi32(32);
    __m128i sel = _mm_setzero_si128();
    if (dual) {
        uint32_t s[4] = { 0, 0, 0, 0 };
        s[ccs] = 0xffffffffu;
        sel = _mm_loadu_si128((const __m128i *)s);
    }
    if (!dual) {
        if (!part) {
            __m128i e = ep[0];
            if (gw == fp->bw && gh == fp->bh) {
                for (int i = 0; i < n; i++) {
                    int v = w[i];
                    __m128i wv = _mm_set1_epi32(v << 16 | (64 - v));
                    __m128i c = _mm_srli_epi32(_mm_add_epi32(_mm_madd_epi16(e, wv), round), 6);
                    c = _mm_packs_epi32(c, c);
                    out[i] = (uint32_t)_mm_cvtsi128_si32(_mm_packus_epi16(c, c));
                }
            } else {
                for (int i = 0; i < n; i++, in++) {
                    int v = (w[in->idx[0]] * in->w[0] + w[in->idx[1]] * in->w[1] + w[in->idx[2]] * in->w[2] + w[in->idx[3]] * in->w[3] + 8) >> 4;
                    __m128i wv = _mm_set1_epi32(v << 16 | (64 - v));
                    __m128i c = _mm_srli_epi32(_mm_add_epi32(_mm_madd_epi16(e, wv), round), 6);
                    c = _mm_packs_epi32(c, c);
                    out[i] = (uint32_t)_mm_cvtsi128_si32(_mm_packus_epi16(c, c));
                }
            }
        } else if (gw == fp->bw && gh == fp->bh) {
            for (int i = 0; i < n; i++) {
                int v = w[i];
                __m128i wv = _mm_set1_epi32(v << 16 | (64 - v));
                __m128i c = _mm_srli_epi32(_mm_add_epi32(_mm_madd_epi16(ep[part[i]], wv), round), 6);
                c = _mm_packs_epi32(c, c);
                out[i] = (uint32_t)_mm_cvtsi128_si32(_mm_packus_epi16(c, c));
            }
        } else {
            for (int i = 0; i < n; i++, in++) {
                int v = (w[in->idx[0]] * in->w[0] + w[in->idx[1]] * in->w[1] + w[in->idx[2]] * in->w[2] + w[in->idx[3]] * in->w[3] + 8) >> 4;
                __m128i wv = _mm_set1_epi32(v << 16 | (64 - v));
                __m128i c = _mm_srli_epi32(_mm_add_epi32(_mm_madd_epi16(ep[part[i]], wv), round), 6);
                c = _mm_packs_epi32(c, c);
                out[i] = (uint32_t)_mm_cvtsi128_si32(_mm_packus_epi16(c, c));
            }
        }
    } else {
        const uint8_t *q = w + 1;
        for (int i = 0; i < n; i++, in++) {
            int v = (w[2 * in->idx[0]] * in->w[0] + w[2 * in->idx[1]] * in->w[1] + w[2 * in->idx[2]] * in->w[2] + w[2 * in->idx[3]] * in->w[3] + 8) >> 4;
            int u = (q[2 * in->idx[0]] * in->w[0] + q[2 * in->idx[1]] * in->w[1] + q[2 * in->idx[2]] * in->w[2] + q[2 * in->idx[3]] * in->w[3] + 8) >> 4;
            __m128i wv = _mm_or_si128(_mm_andnot_si128(sel, _mm_set1_epi32(v << 16 | (64 - v))), _mm_and_si128(sel, _mm_set1_epi32(u << 16 | (64 - u))));
            __m128i c = _mm_srli_epi32(_mm_add_epi32(_mm_madd_epi16(ep[part ? part[i] : 0], wv), round), 6);
            c = _mm_packs_epi32(c, c);
            out[i] = (uint32_t)_mm_cvtsi128_si32(_mm_packus_epi16(c, c));
        }
    }
}

void astc_decode_row(const uint8_t *blocks, int bw, int bh, int width, int height, uint8_t *rgba, size_t stride) {
    const footprint *fp = NULL;
    for (int i = 0; i < 14; i++) if (g_fp[i].bw == bw && g_fp[i].bh == bh) fp = &g_fp[i];
    if (!fp) return;
    int lines = height < bh ? height : bh;
    uint32_t t[144];
    for (int x = 0; x < width; x += bw, blocks += 16) {
        decode_block(fp, blocks, t);
        size_t bytes = (size_t)(width - x < bw ? width - x : bw) * 4;
        for (int y = 0; y < lines; y++) memcpy(rgba + (size_t)y * stride + (size_t)x * 4, t + y * bw, bytes);
    }
}
