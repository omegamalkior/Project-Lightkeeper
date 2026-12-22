/* -AA Optional C17 diagnostic for a single pre-mix voice. No audio I/O.
 * Keep each probe on one render thread. Read after that thread hands it off.
 * Every block must carry its own observed identifiers, not copied expectations. */
#ifndef LK_PREMIX_H
#define LK_PREMIX_H
#include <stdint.h>
#include <float.h>
typedef struct {
    uint32_t event, playing, voice;
    uint64_t generation; /* caller sequence to prevent stale ID reuse */
} LKIdentity;
typedef struct {
    LKIdentity id;
    uint32_t active, rejected, invalid;
    uint64_t samples;
    double squares;
    float peak;
} LKProbe;
enum LKResult { LK_UNKNOWN, LK_EMPTY, LK_ZERO, LK_SIGNAL, LK_BAD_DATA };

static inline int lk_begin(LKProbe *p, LKIdentity expected) {
    if (!p) return 0;
    LKProbe clean = {0};
    *p = clean;
    if (!expected.event || !expected.playing || !expected.voice ||
        !expected.generation) return 0;
    p->id = expected;
    p->active = 1;
    return 1;
}

/* Pass a single source's normalized float samples, never a shared bus.
 * For planar audio call once per valid channel. Do not include padding. */
static inline int lk_observe(LKProbe *p, LKIdentity seen,
                             const float *samples, uint32_t n) {
    if (!p || !p->active) return 0;
    if (seen.event != p->id.event || seen.playing != p->id.playing ||
        seen.voice != p->id.voice || seen.generation != p->id.generation) {
        p->rejected++;
        return 0;
    }
    if (!samples || !n || UINT64_MAX - p->samples < n) {
        p->invalid = 1;
        return 0;
    }
    double energy = 0;
    float peak = 0;
    for (uint32_t i = 0; i < n; i++) {
        float v = samples[i];
        if (!(v >= -FLT_MAX && v <= FLT_MAX)) {
            p->invalid = 1;
            return 0;
        }
        energy += (double)v * v;
        float magnitude = v < 0 ? -v : v;
        if (magnitude > peak) peak = magnitude;
    }
    p->samples += n;
    p->squares += energy;
    if (peak > p->peak) p->peak = peak;
    return 1;
}

static inline enum LKResult lk_end(LKProbe *p) {
    if (!p || !p->active) return LK_UNKNOWN;
    p->active = 0;
    if (p->invalid) return LK_BAD_DATA;
    if (!p->samples) return LK_EMPTY;
    return p->peak > 0 ? LK_SIGNAL : LK_ZERO;
}
#endif
