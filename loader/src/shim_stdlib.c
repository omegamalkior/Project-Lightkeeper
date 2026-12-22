// stdlib.h: number parsing, sorting, random numbers, environment, exit handlers.
// Note: bionic "long" is 64-bit; on Windows it is 32-bit, so int64_t is used everywhere.
#include "common.h"
#include <windows.h>
#include <stdlib.h>
#include <stdio.h>
#include <errno.h>
#include <math.h>

// Integers from text, as bionic reads them. The CRT's functions keep errno to themselves (std::stol and others rely on
// ERANGE), end the process on an invalid base, and its atoi stops at INT_MAX where Android wraps: "4294967295" is -1.
static int digit(int c) { return c >= '0' && c <= '9' ? c - '0' : (c | 32) >= 'a' && (c | 32) <= 'z' ? (c | 32) - 'a' + 10 : 99; }
uint64_t shim_parse_int(const char *s, char **end, int base, bool is_signed) {
    if (end) *end = (char *)s;
    if (base < 0 || base == 1 || base > 36) { SET_ERRNO(L_EINVAL); return 0; }
    const char *p = s;
    while (*p == ' ' || (*p >= 9 && *p <= 13)) p++;
    bool neg = *p == '-', any = false, over = false;
    if (*p == '-' || *p == '+') p++;
    if ((base == 0 || base == 16) && p[0] == '0' && (p[1] | 32) == 'x' && digit(p[2]) < 16) { p += 2; base = 16; }
    if (base == 0) base = *p == '0' ? 8 : 10;
    uint64_t v = 0, m, max = !is_signed ? UINT64_MAX : neg ? 1ull << 63 : INT64_MAX;
    for (int d; (d = digit(*p)) < base; p++) {
        any = true;
        if (over) continue;
        over = __builtin_mul_overflow(v, (uint64_t)base, &m) || __builtin_add_overflow(m, (uint64_t)d, &m) || m > max;
        if (!over) v = m;
    }
    if (end && any) *end = (char *)p;
    if (over) { SET_ERRNO(L_ERANGE); return max; }
    return neg ? 0 - v : v;
}
// Unlike the CRT, bionic also reports ERANGE for results that are too small for the full precision.
double shim_parse_double(const char *s, char **end) {
    errno = 0;
    double r = strtod(s, end);
    if (errno == ERANGE || fpclassify(r) == FP_SUBNORMAL) SET_ERRNO(L_ERANGE);
    return r;
}
float shim_parse_float(const char *s, char **end) {
    errno = 0;
    float r = strtof(s, end);
    if (errno == ERANGE || fpclassify(r) == FP_SUBNORMAL) SET_ERRNO(L_ERANGE);
    return r;
}
static SYSV int64_t sh_strtol(const char *s, char **e, int b) { return (int64_t)shim_parse_int(s, e, b, true); }
static SYSV int64_t sh_strtoll(const char *s, char **e, int b) { return (int64_t)shim_parse_int(s, e, b, true); }
static SYSV uint64_t sh_strtoul(const char *s, char **e, int b) { return shim_parse_int(s, e, b, false); }
static SYSV uint64_t sh_strtoull(const char *s, char **e, int b) { return shim_parse_int(s, e, b, false); }
static SYSV int64_t sh_strtoimax(const char *s, char **e, int b) { return (int64_t)shim_parse_int(s, e, b, true); }
static SYSV int64_t sh_strtoll_l(const char *s, char **e, int b, void *l) { return (int64_t)shim_parse_int(s, e, b, true); }
static SYSV uint64_t sh_strtoull_l(const char *s, char **e, int b, void *l) { return shim_parse_int(s, e, b, false); }
static SYSV double sh_strtod(const char *s, char **e) { return shim_parse_double(s, e); }
static SYSV float sh_strtof(const char *s, char **e) { return shim_parse_float(s, e); }
__m128i shim_double_to_ld(double v) {
    uint64_t b;
    memcpy(&b, &v, 8);
    uint64_t sign = b & 1ull << 63, m = b & 0xfffffffffffffull, e = b >> 52 & 0x7ff;
    if (e == 0x7ff) e = 0x7fff;
    else if (e) e += 16383 - 1023;
    else if (m) {  // subnormal as a double, but not here
        for (e = 16383 - 1022; !(m >> 52); e--) m <<= 1;
        m &= 0xfffffffffffffull;
    }
    return _mm_set_epi64x((int64_t)(sign | e << 48 | m >> 4), (int64_t)(m << 60));
}
double shim_ld_to_double(__m128i v) {
    uint64_t p[2];
    memcpy(p, &v, 16);
    int e = (int)(p[1] >> 48 & 0x7fff);
    uint64_t m = p[1] << 15 | p[0] >> 49 | (p[0] << 15 != 0);  // the last bit stands for all that follow, for rounding
    double r = e == 0x7fff ? (m << 1 ? NAN : INFINITY) : e ? ldexp((double)(m | 1ull << 63), e - 16383 - 63) : 0;
    return copysign(r, (int64_t)p[1] < 0 ? -1.0 : 1.0);
}
static SYSV __m128i sh_strtold(const char *s, char **e) { return shim_double_to_ld(shim_parse_double(s, e)); }
static SYSV __m128i sh_strtold_l(const char *s, char **e, void *l) { return sh_strtold(s, e); }
static SYSV int sh_atoi(const char *s) { return (int)shim_parse_int(s, NULL, 10, true); }
static SYSV int64_t sh_atoll(const char *s) { return (int64_t)shim_parse_int(s, NULL, 10, true); }
static SYSV double sh_atof(const char *s) { return shim_parse_double(s, NULL); }

typedef struct { int quot, rem; } l_div_t;
static SYSV l_div_t sh_div(int a, int b) { return (l_div_t){ a / b, a % b }; }

// qsort with a SysV comparator: adapt through qsort_s and a context pointer.
typedef int (SYSV *sysv_cmp)(const void *, const void *);
static int __cdecl qsort_adapter(void *ctx, const void *a, const void *b) { return ((sysv_cmp)ctx)(a, b); }
static SYSV void sh_qsort(void *base, size_t n, size_t sz, sysv_cmp cmp) { qsort_s(base, n, sz, qsort_adapter, (void *)cmp); }

// ---- random ----
// The generator behind rand() and random() on Android (x**31 + x**3 + 1): a seed gives the same sequence as on a phone.
static uint32_t g_rand[31];
static int g_rand_f, g_rand_r;
static bool g_rand_ready;
static SRWLOCK g_rand_lock = SRWLOCK_INIT;
static int rand_next(void) {
    uint32_t v = g_rand[g_rand_f] += g_rand[g_rand_r];
    g_rand_f = (g_rand_f + 1) % 31;
    g_rand_r = (g_rand_r + 1) % 31;
    return (int)(v >> 1);
}
static void rand_seed(uint32_t seed) {
    g_rand[0] = seed;
    for (int i = 1; i < 31; i++) {  // 16807 * x mod (2**31 - 1), without overflow
        int32_t x = (int32_t)g_rand[i - 1], t = 16807 * (x % 127773) - 2836 * (x / 127773);
        g_rand[i] = (uint32_t)(t <= 0 ? t + 0x7fffffff : t);
    }
    g_rand_f = 3;
    g_rand_r = 0;
    for (int i = 0; i < 310; i++) rand_next();
    g_rand_ready = true;
}
static SYSV void sh_srand(unsigned s) {
    AcquireSRWLockExclusive(&g_rand_lock);
    rand_seed(s);
    ReleaseSRWLockExclusive(&g_rand_lock);
}
static SYSV int sh_rand(void) {
    AcquireSRWLockExclusive(&g_rand_lock);
    if (!g_rand_ready) rand_seed(1);
    int r = rand_next();
    ReleaseSRWLockExclusive(&g_rand_lock);
    return r;
}
static SYSV void sh_srandom(unsigned s) { sh_srand(s); }
static SYSV int64_t sh_random(void) { return sh_rand(); }

// ---- environment ----
#define MAX_ENV 128
static char *g_env_storage[MAX_ENV + 1];
char **g_shim_environ = g_env_storage;
static SRWLOCK g_env_lock = SRWLOCK_INIT;

static int env_find(const char *name, size_t nl) {
    for (int i = 0; g_env_storage[i]; i++)
        if (!strncmp(g_env_storage[i], name, nl) && g_env_storage[i][nl] == '=') return i;
    return -1;
}
static SYSV char *sh_getenv(const char *name) {
    AcquireSRWLockShared(&g_env_lock);
    int i = env_find(name, strlen(name));
    char *v = i >= 0 ? g_env_storage[i] + strlen(name) + 1 : NULL;
    ReleaseSRWLockShared(&g_env_lock);
    LOGD("getenv(%s) = %s", name, v ? v : "(null)");
    return v;
}
static SYSV int sh_setenv(const char *name, const char *val, int overwrite) {
    size_t nl = strlen(name);
    AcquireSRWLockExclusive(&g_env_lock);
    int i = env_find(name, nl);
    if (i >= 0 && !overwrite) { ReleaseSRWLockExclusive(&g_env_lock); return 0; }
    char *kv = shim_malloc(nl + strlen(val) + 2);
    sprintf(kv, "%s=%s", name, val);
    if (i < 0) {
        for (i = 0; g_env_storage[i]; i++) {}
        if (i >= MAX_ENV) { ReleaseSRWLockExclusive(&g_env_lock); shim_free(kv); SET_ERRNO(L_ENOMEM); return -1; }
        g_env_storage[i + 1] = NULL;
    }
    g_env_storage[i] = kv;  // old string intentionally leaked (callers may still hold it)
    ReleaseSRWLockExclusive(&g_env_lock);
    return 0;
}
static SYSV int sh_unsetenv(const char *name) {
    AcquireSRWLockExclusive(&g_env_lock);
    int i = env_find(name, strlen(name));
    if (i >= 0) for (; g_env_storage[i]; i++) g_env_storage[i] = g_env_storage[i + 1];
    ReleaseSRWLockExclusive(&g_env_lock);
    return 0;
}

void env_init(void) {
    // Environment of an Android app process (app_process).
    static const char *defaults[][2] = {
        { "PATH", "/product/bin:/apex/com.android.runtime/bin:/system/bin:/system/xbin" },
        { "ANDROID_ROOT", "/system" }, { "ANDROID_DATA", "/data" }, { "ANDROID_STORAGE", "/storage" },
        { "EXTERNAL_STORAGE", "/sdcard" }, { "ASEC_MOUNTPOINT", "/mnt/asec" },
        { "ANDROID_ART_ROOT", "/apex/com.android.art" }, { "ANDROID_I18N_ROOT", "/apex/com.android.i18n" },
        { "ANDROID_TZDATA_ROOT", "/apex/com.android.tzdata" },
        { "TMPDIR", "/data/user/0/com.netease.g108na/cache" },
    };
    for (size_t i = 0; i < sizeof defaults / sizeof *defaults; i++) sh_setenv(defaults[i][0], defaults[i][1], 1);
}

// ---- exit handlers (__cxa_atexit) ----
typedef void (SYSV *dtor_fn)(void *);
typedef struct { dtor_fn fn; void *arg; void *dso; } atexit_entry;
static atexit_entry *g_atexit;
static size_t g_natexit, g_capatexit;
static SRWLOCK g_atexit_lock = SRWLOCK_INIT;

static SYSV int sh___cxa_atexit(dtor_fn fn, void *arg, void *dso) {
    AcquireSRWLockExclusive(&g_atexit_lock);
    if (g_natexit == g_capatexit) {
        g_capatexit = g_capatexit ? g_capatexit * 2 : 1024;
        g_atexit = realloc(g_atexit, g_capatexit * sizeof *g_atexit);
    }
    g_atexit[g_natexit++] = (atexit_entry){ fn, arg, dso };
    ReleaseSRWLockExclusive(&g_atexit_lock);
    return 0;
}
static SYSV void sh___cxa_finalize(void *dso) {
    // Run in reverse order; entries are removed before being called.
    for (;;) {
        AcquireSRWLockExclusive(&g_atexit_lock);
        atexit_entry e = { 0 };
        for (size_t i = g_natexit; i-- > 0;) {
            if (g_atexit[i].fn && (!dso || g_atexit[i].dso == dso)) { e = g_atexit[i]; g_atexit[i].fn = NULL; break; }
        }
        ReleaseSRWLockExclusive(&g_atexit_lock);
        if (!e.fn) break;
        e.fn(e.arg);
    }
}
static SYSV int sh___cxa_thread_atexit_impl(dtor_fn fn, void *arg, void *dso) {
    return 0;  // TODO: thread_local destructors (run at thread exit). Leaking is harmless for now.
}

void stub_report(void);
static SYSV void sh_exit(int code) {
    LOGI("game called exit(%d)", code);
    sh___cxa_finalize(NULL);
    stub_report();
    ExitProcess(code);
}
static SYSV void sh__exit(int code) {
    LOGI("game called _exit(%d)", code);
    stub_report();
    ExitProcess(code);
}
static SYSV void sh_abort(void) { shim_abort("abort()"); }

const shim_entry shims_stdlib[] = {
    SHIM(strtol), SHIM(strtoll), SHIM(strtoul), SHIM(strtoull), SHIM(strtoimax), SHIM(strtoll_l), SHIM(strtoull_l),
    SHIM(strtod), SHIM(strtof), SHIM(strtold), SHIM(strtold_l), SHIM(atoi), SHIM(atoll), SHIM(atof), SHIM(div), SHIM(qsort),
    SHIM(srand), SHIM(rand), SHIM(srandom), SHIM(random),
    SHIM(getenv), SHIM(setenv), SHIM(unsetenv), SHIM_AS(environ, &g_shim_environ),
    SHIM(__cxa_atexit), SHIM(__cxa_finalize), SHIM(__cxa_thread_atexit_impl),
    SHIM(exit), SHIM(_exit), SHIM(abort),
    { 0 }
};
