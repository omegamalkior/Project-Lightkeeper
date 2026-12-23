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
enum LKResult {
    LK_UNKNOWN, LK_EMPTY, LK_ZERO, LK_SIGNAL, LK_BAD_DATA,
    LK_DROPPED, LK_CANCELLED, LK_TIMED_OUT
};

/* A zero-initialized notification cannot establish completion. */
enum LKDisposition { LK_UNSPECIFIED = 0, LK_COMPLETE, LK_DROP, LK_CANCEL, LK_TIMEOUT };

static inline int lk_matches(const LKProbe *p, LKIdentity seen) {
    return seen.event == p->id.event && seen.playing == p->id.playing &&
           seen.voice == p->id.voice && seen.generation == p->id.generation;
}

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
    if (!lk_matches(p, seen)) {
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

/* Finish only the identified voice instance. A stale notification leaves
 * the active measurement open for its own terminal event. */
static inline enum LKResult lk_finish(LKProbe *p, LKIdentity seen,
                                      enum LKDisposition reason) {
    if (!p || !p->active) return LK_UNKNOWN;
    if (!lk_matches(p, seen)) {
        p->rejected++;
        return LK_UNKNOWN;
    }
    p->active = 0;
    if (reason == LK_DROP) return LK_DROPPED;
    if (reason == LK_CANCEL) return LK_CANCELLED;
    if (reason == LK_TIMEOUT) return LK_TIMED_OUT;
    if (reason != LK_COMPLETE) return LK_BAD_DATA;
    if (p->invalid) return LK_BAD_DATA;
    if (!p->samples) return LK_EMPTY;
    return p->peak > 0 ? LK_SIGNAL : LK_ZERO;
}

/* Compatibility for a known synchronous completion. Use lk_finish for
 * callbacks, timeouts and any operation that can be dropped or cancelled. */
static inline enum LKResult lk_end(LKProbe *p) {
    if (!p || !p->active) return LK_UNKNOWN;
    return lk_finish(p, p->id, LK_COMPLETE);
}
#endif
