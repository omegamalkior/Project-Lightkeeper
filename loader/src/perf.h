// Measuring what a frame waits for (--perf).
#pragma once
#include "common.h"

enum perf_kind { PERF_READ, PERF_OPEN, PERF_STAT, PERF_PIPELINE, PERF_MAP, PERF_KINDS };
extern bool g_perf;
int64_t perf_now(void);
void perf_end_(enum perf_kind k, int64_t start, int64_t bytes);
void perf_frame(void);
static inline int64_t perf_start(void) { return g_perf ? perf_now() : 0; }
static inline void perf_end(enum perf_kind k, int64_t start, int64_t bytes) { if (start) perf_end_(k, start, bytes); }
