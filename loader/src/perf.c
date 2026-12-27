// --perf: how even the frames are, and what the loader was doing during the long ones. Off by default; then each
// hook costs one test of a flag. Details: docs/performance.md.
#include "perf.h"
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>

bool g_perf;
static const char *const g_names[PERF_KINDS] = { "read", "open", "stat", "pipeline", "map" };
enum { FRAME, REPORT };
typedef struct { volatile LONG64 n, ns, bytes, worst[2]; } counter;
static counter g_c[PERF_KINDS];

int64_t perf_now(void) {
    static LARGE_INTEGER f;
    LARGE_INTEGER t;
    if (!f.QuadPart) QueryPerformanceFrequency(&f);
    QueryPerformanceCounter(&t);
    return t.QuadPart / f.QuadPart * 1000000000 + t.QuadPart % f.QuadPart * 1000000000 / f.QuadPart;
}
void perf_end_(enum perf_kind k, int64_t start, int64_t bytes) {
    int64_t ns = perf_now() - start;
    InterlockedIncrement64(&g_c[k].n);
    InterlockedAdd64(&g_c[k].ns, ns);
    if (bytes > 0) InterlockedAdd64(&g_c[k].bytes, bytes);
    for (int i = 0; i < 2; i++)
        for (LONG64 w = g_c[k].worst[i]; ns > w;) {
            LONG64 seen = InterlockedCompareExchange64(&g_c[k].worst[i], ns, w);
            if (seen == w) break;
            w = seen;
        }
}

// The counters since *last, as text. The times add up over all threads.
static void describe(char *out, size_t n, int since, LONG64 last[PERF_KINDS][3]) {
    size_t o = 0;
    out[0] = 0;
    for (int k = 0; k < PERF_KINDS && o < n; k++) {
        LONG64 now[3] = { g_c[k].n, g_c[k].ns, g_c[k].bytes };
        LONG64 worst = InterlockedExchange64(&g_c[k].worst[since], 0);
        if (now[0] != last[k][0]) {
            o += snprintf(out + o, n - o, "  %s %lld, %.1f ms (longest %.1f)", g_names[k], now[0] - last[k][0],
                          (now[1] - last[k][1]) / 1e6, worst / 1e6);
            if (now[2] != last[k][2] && o < n) o += snprintf(out + o, n - o, " %.1f MB", (now[2] - last[k][2]) / 1048576.0);
        }
        memcpy(last[k], now, sizeof now);
    }
}
static int by_size(const void *a, const void *b) { float x = *(const float *)a, y = *(const float *)b; return (x > y) - (x < y); }

// Called by the thread that presents.
void perf_frame(void) {
    enum { MAX = 4096 };
    static float ms[MAX], sorted[MAX];
    static int n;
    static int64_t last, report;
    static LONG64 at_frame[PERF_KINDS][3], at_report[PERF_KINDS][3];
    char text[600];
    int64_t now = perf_now();
    if (!last) { last = report = now; return; }
    float t = (now - last) / 1e6f;
    last = now;
    if (n < MAX) ms[n++] = t;
    describe(text, sizeof text, FRAME, at_frame);  // also moves the start to this frame
    if (t > 40) log_msg(LOG_INFO, "perf", "long frame %.0f ms:%s", t, text[0] ? text : "  no files or pipelines");
    if (now - report < 5000000000 || !n) return;
    memcpy(sorted, ms, n * sizeof *ms);
    qsort(sorted, n, sizeof *sorted, by_size);
    int over = 0;
    for (int i = 0; i < n; i++) over += ms[i] > 25;
    describe(text, sizeof text, REPORT, at_report);
    log_msg(LOG_INFO, "perf", "%.0f fps, frame ms: median %.1f, 95%% %.1f, 99%% %.1f, worst %.1f, over 25 ms: %d |%s",
            n * 1e9 / (now - report), sorted[n / 2], sorted[n * 95 / 100], sorted[n * 99 / 100], sorted[n - 1], over, text);
    n = 0;
    report = now;
}
