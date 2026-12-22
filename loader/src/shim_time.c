// Clocks, sleeping and calendar time with Linux layouts (struct tm has tm_gmtoff/tm_zone on bionic).
#include "common.h"
#include <windows.h>
#include <time.h>
#include <stdio.h>
#include <stdlib.h>

typedef struct { int64_t tv_sec, tv_nsec; } l_timespec;
typedef struct { int64_t tv_sec, tv_usec; } l_timeval;
typedef struct {
    int tm_sec, tm_min, tm_hour, tm_mday, tm_mon, tm_year, tm_wday, tm_yday, tm_isdst;
    int64_t tm_gmtoff;
    const char *tm_zone;
} l_tm;

static LARGE_INTEGER g_qpf;
static int64_t realtime_ns(void) {
    FILETIME ft;
    GetSystemTimePreciseAsFileTime(&ft);
    int64_t t = ((int64_t)ft.dwHighDateTime << 32 | ft.dwLowDateTime) - 116444736000000000LL;
    return t * 100;
}
static int64_t monotonic_ns(void) {
    if (!g_qpf.QuadPart) QueryPerformanceFrequency(&g_qpf);
    LARGE_INTEGER c;
    QueryPerformanceCounter(&c);
    return (int64_t)((double)c.QuadPart * 1e9 / (double)g_qpf.QuadPart);
}
static int64_t cputime_ns(bool thread) {
    FILETIME a, b, k, u;
    if (thread) GetThreadTimes(GetCurrentThread(), &a, &b, &k, &u);
    else GetProcessTimes(GetCurrentProcess(), &a, &b, &k, &u);
    int64_t t = ((int64_t)k.dwHighDateTime << 32 | k.dwLowDateTime) + ((int64_t)u.dwHighDateTime << 32 | u.dwLowDateTime);
    return t * 100;
}
// Linux clock ids: 0 REALTIME, 1 MONOTONIC, 2 PROCESS_CPUTIME, 3 THREAD_CPUTIME, 4 MONOTONIC_RAW,
// 5 REALTIME_COARSE, 6 MONOTONIC_COARSE, 7 BOOTTIME. Negative ids are per-thread/per-process cpu clocks.
int64_t shim_clock_ns(int clk) {
    switch (clk) {
    case 0: case 5: return realtime_ns();
    case 2: return cputime_ns(false);
    case 3: return cputime_ns(true);
    default: return clk < 0 ? cputime_ns(true) : monotonic_ns();
    }
}

static SYSV int sh_clock_gettime(int clk, l_timespec *ts) {
    int64_t ns = shim_clock_ns(clk);
    ts->tv_sec = ns / 1000000000LL;
    ts->tv_nsec = ns % 1000000000LL;
    return 0;
}
static SYSV int sh_clock_getres(int clk, l_timespec *ts) { if (ts) { ts->tv_sec = 0; ts->tv_nsec = 100; } return 0; }
static SYSV int sh_clock_settime(int clk, const l_timespec *ts) { SET_ERRNO(L_EPERM); return -1; }
static SYSV int sh_gettimeofday(l_timeval *tv, void *tz) {
    if (tv) { int64_t ns = realtime_ns(); tv->tv_sec = ns / 1000000000LL; tv->tv_usec = (ns / 1000) % 1000000; }
    return 0;
}
static SYSV int64_t sh_time(int64_t *t) { int64_t s = realtime_ns() / 1000000000LL; if (t) *t = s; return s; }
static SYSV double sh_difftime(int64_t a, int64_t b) { return (double)(a - b); }
static SYSV int64_t sh_clock(void) { return cputime_ns(false) / 1000; }  // CLOCKS_PER_SEC = 1000000

typedef struct { int64_t utime, stime, cutime, cstime; } l_tms;
static SYSV int64_t sh_times(l_tms *t) {
    if (t) { int64_t c = cputime_ns(false) / 10000000; t->utime = c; t->stime = t->cutime = t->cstime = 0; }
    return monotonic_ns() / 10000000;  // clock ticks at 100 Hz
}

// High-resolution sleep: waitable timer with 100 ns resolution.
static void sleep_ns(int64_t ns) {
    if (ns <= 0) { SwitchToThread(); return; }
    static _Thread_local HANDLE timer;
    if (!timer) timer = CreateWaitableTimerExW(NULL, NULL, CREATE_WAITABLE_TIMER_HIGH_RESOLUTION, TIMER_ALL_ACCESS);
    if (timer) {
        LARGE_INTEGER due;
        due.QuadPart = -(ns / 100 ? ns / 100 : 1);
        SetWaitableTimer(timer, &due, 0, NULL, NULL, FALSE);
        WaitForSingleObject(timer, INFINITE);
    } else Sleep((DWORD)((ns + 999999) / 1000000));
}
static SYSV int sh_nanosleep(const l_timespec *req, l_timespec *rem) {
    sleep_ns(req->tv_sec * 1000000000LL + req->tv_nsec);
    if (rem) rem->tv_sec = rem->tv_nsec = 0;
    return 0;
}
static SYSV int sh_usleep(uint32_t us) { sleep_ns((int64_t)us * 1000); return 0; }
static SYSV unsigned sh_sleep(unsigned s) { sleep_ns((int64_t)s * 1000000000LL); return 0; }

// ---- calendar ----
// Own calendar arithmetic (proleptic Gregorian, any int64 time): the CRT's _localtime64_s/_mktime64
// reject times before 1970, but CPython calls localtime(0), which is 1969 west of UTC, and raises
// OSError(EINVAL) when that fails (seen in the game's Client/Public/Utils/TimeUtil.py).
// The local offset (with DST) for an instant comes from Windows' time zone rules.
static char g_tzname0[16] = "UTC", g_tzname1[16] = "UTC";
static char *g_tzname[2] = { g_tzname0, g_tzname1 };
static int64_t g_std_off, g_dst_off;
static volatile long g_tz_ready;

static SYSV void sh_tzset(void) {
    TIME_ZONE_INFORMATION tz;
    DWORD r = GetTimeZoneInformation(&tz);
    g_std_off = -(int64_t)(tz.Bias + tz.StandardBias) * 60;
    g_dst_off = r == TIME_ZONE_ID_UNKNOWN ? g_std_off : -(int64_t)(tz.Bias + tz.DaylightBias) * 60;
    char *names[2] = { g_tzname0, g_tzname1 };
    int64_t offs[2] = { g_std_off, g_dst_off };
    for (int i = 0; i < 2; i++) {
        int64_t o = offs[i], ao = o < 0 ? -o : o;
        snprintf(names[i], 16, "GMT%c%02d:%02d", o < 0 ? '-' : '+', (int)(ao / 3600), (int)(ao % 3600 / 60));
    }
    g_tz_ready = 1;
}
static void tz_init(void) { if (!g_tz_ready) sh_tzset(); }

static int64_t floor_div(int64_t a, int64_t b) { int64_t q = a / b; return (a % b && ((a < 0) != (b < 0))) ? q - 1 : q; }
// Days since 1970-01-01 for a civil date (month 1..12), and back (H. Hinnant's algorithms).
static int64_t days_from_civil(int64_t y, int m, int d) {
    y -= m <= 2;
    int64_t era = floor_div(y, 400);
    int64_t yoe = y - era * 400;
    int64_t doy = (153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1;
    int64_t doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    return era * 146097 + doe - 719468;
}
static void civil_from_days(int64_t z, int64_t *y, int *m, int *d) {
    z += 719468;
    int64_t era = floor_div(z, 146097);
    int64_t doe = z - era * 146097;
    int64_t yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    int64_t doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    int64_t mp = (5 * doy + 2) / 153;
    *d = (int)(doy - (153 * mp + 2) / 5 + 1);
    *m = (int)(mp < 10 ? mp + 3 : mp - 9);
    *y = yoe + era * 400 + (*m <= 2);
}
static void fill_tm(int64_t t, int64_t off, l_tm *out, const char *zone, int isdst) {
    int64_t lt = t + off, days = floor_div(lt, 86400), secs = lt - days * 86400, y;
    int m, d;
    civil_from_days(days, &y, &m, &d);
    out->tm_sec = (int)(secs % 60); out->tm_min = (int)(secs / 60 % 60); out->tm_hour = (int)(secs / 3600);
    out->tm_mday = d; out->tm_mon = m - 1; out->tm_year = (int)(y - 1900);
    out->tm_wday = (int)((days % 7 + 11) % 7);  // 1970-01-01 was a Thursday
    out->tm_yday = (int)(days - days_from_civil(y, 1, 1));
    out->tm_isdst = isdst; out->tm_gmtoff = off; out->tm_zone = zone;
}
// UTC offset in seconds at instant t, from the Windows time zone rules (years 1601..30827).
static int64_t local_offset(int64_t t) {
    tz_init();
    if (t < -11644473600LL || t > 910692730000LL) return g_std_off;
    ULARGE_INTEGER u;
    u.QuadPart = (uint64_t)(t + 11644473600LL) * 10000000ULL;
    FILETIME ft = { u.LowPart, u.HighPart };
    SYSTEMTIME utc, loc;
    if (!FileTimeToSystemTime(&ft, &utc) || !SystemTimeToTzSpecificLocalTime(NULL, &utc, &loc)) return g_std_off;
    int64_t lsecs = days_from_civil(loc.wYear, loc.wMonth, loc.wDay) * 86400 + loc.wHour * 3600 + loc.wMinute * 60 + loc.wSecond;
    return lsecs - t;
}
static SYSV l_tm *sh_gmtime_r(const int64_t *t, l_tm *out) {
    fill_tm(*t, 0, out, "UTC", 0);
    return out;
}
static SYSV l_tm *sh_localtime_r(const int64_t *t, l_tm *out) {
    int64_t off = local_offset(*t);
    int dst = off != g_std_off;
    fill_tm(*t, off, out, dst ? g_tzname1 : g_tzname0, dst);
    return out;
}
static _Thread_local l_tm t_tm;
static SYSV l_tm *sh_gmtime(const int64_t *t) { return sh_gmtime_r(t, &t_tm); }
static SYSV l_tm *sh_localtime(const int64_t *t) { return sh_localtime_r(t, &t_tm); }
// Seconds since the epoch for a broken-down time read as UTC (fields may be out of range).
static int64_t tm_to_secs(const l_tm *t) {
    int64_t mon = t->tm_mon, y = (int64_t)t->tm_year + 1900 + floor_div(mon, 12);
    mon -= floor_div(mon, 12) * 12;
    return (days_from_civil(y, (int)mon + 1, 1) + t->tm_mday - 1) * 86400 + (int64_t)t->tm_hour * 3600 +
           (int64_t)t->tm_min * 60 + t->tm_sec;
}
static SYSV int64_t sh_mktime(l_tm *t) {
    tz_init();
    int64_t local = tm_to_secs(t);
    int64_t guess = local - (t->tm_isdst > 0 ? g_dst_off : g_std_off);
    int64_t r = local - local_offset(guess);
    r = local - local_offset(r);
    sh_localtime_r(&r, t);
    return r;
}
static SYSV int64_t sh_timegm(l_tm *t) {
    int64_t r = tm_to_secs(t);
    fill_tm(r, 0, t, "UTC", 0);
    return r;
}
// strftime with bionic's conversions. The CRT's version ends the process on one it does not know (%k, %P, %-d...).
typedef struct { char *s; size_t max, n; } tm_out;  // n also counts what did not fit
static void tm_str(tm_out *o, const char *s, char mod) {
    for (; *s; s++, o->n++) {
        char c = *s;
        bool up = c >= 'A' && c <= 'Z', low = c >= 'a' && c <= 'z';
        if (low && (mod == '^' || mod == '#')) c -= 32;
        else if (up && mod == '#') c += 32;
        if (o->n < o->max) o->s[o->n] = c;
    }
}
static void tm_num(tm_out *o, int64_t v, int width, char pad, char mod) {
    char b[32];
    if (mod == '-') width = 1;
    if (mod == '_') pad = ' ';
    if (mod == '0') pad = '0';
    snprintf(b, sizeof b, pad == '0' ? "%0*lld" : "%*lld", width, (long long)v);
    tm_str(o, b, 0);
}
// ISO 8601 week (1..53) and the year it belongs to
static int iso_week(const l_tm *t, int64_t *year) {
    int week = (t->tm_yday + 10 - (t->tm_wday + 6) % 7) / 7;
    *year = (int64_t)t->tm_year + 1900;
    if (week < 1) {  // belongs to the last week of the year before
        int64_t jan1 = days_from_civil(--*year, 1, 1), len = days_from_civil(*year + 1, 1, 1) - jan1;
        week = (int)((t->tm_yday + len + 10 - (t->tm_wday + 6) % 7) / 7);
    } else if (week == 53 && 31 - t->tm_mday < 3 - (t->tm_wday + 6) % 7) {
        week = 1;
        ++*year;
    }
    return week;
}
static SYSV int64_t sh_mktime(l_tm *t);
static void tm_format(tm_out *o, const char *f, const l_tm *t) {
    static const char *const day[] = { "Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday" };
    static const char *const month[] = { "January", "February", "March", "April", "May", "June", "July", "August",
                                         "September", "October", "November", "December" };
    const char *d = t->tm_wday >= 0 && t->tm_wday < 7 ? day[t->tm_wday] : "?";
    const char *m = t->tm_mon >= 0 && t->tm_mon < 12 ? month[t->tm_mon] : "?";
    int h12 = t->tm_hour % 12 ? t->tm_hour % 12 : 12;
    int64_t year = (int64_t)t->tm_year + 1900, iso;
    char b[32];
    for (; *f; f++) {
        if (*f != '%') { tm_str(o, (char[]){ *f, 0 }, 0); continue; }
        char mod = 0;
        while (*++f && strchr("-_0^#EO", *f)) if (*f != 'E' && *f != 'O') mod = *f;
        if (!*f) { tm_str(o, (char[]){ f[-1], 0 }, 0); return; }
        switch (*f) {
        case 'A': tm_str(o, d, mod); break;
        case 'a': snprintf(b, sizeof b, "%.3s", d); tm_str(o, b, mod); break;
        case 'B': tm_str(o, m, mod); break;
        case 'b': case 'h': snprintf(b, sizeof b, "%.3s", m); tm_str(o, b, mod); break;
        case 'C': tm_num(o, floor_div(year, 100), 2, '0', mod); break;
        case 'c': tm_format(o, "%a %b %e %H:%M:%S %Y", t); break;
        case 'D': case 'x': tm_format(o, "%m/%d/%y", t); break;
        case 'd': tm_num(o, t->tm_mday, 2, '0', mod); break;
        case 'e': tm_num(o, t->tm_mday, 2, ' ', mod); break;
        case 'F': tm_format(o, "%Y-%m-%d", t); break;
        case 'G': iso_week(t, &iso); tm_num(o, iso, 4, '0', mod); break;
        case 'g': iso_week(t, &iso); tm_num(o, iso - floor_div(iso, 100) * 100, 2, '0', mod); break;
        case 'H': tm_num(o, t->tm_hour, 2, '0', mod); break;
        case 'I': tm_num(o, h12, 2, '0', mod); break;
        case 'j': tm_num(o, t->tm_yday + 1, 3, '0', mod); break;
        case 'k': tm_num(o, t->tm_hour, 2, ' ', mod); break;
        case 'l': tm_num(o, h12, 2, ' ', mod); break;
        case 'M': tm_num(o, t->tm_min, 2, '0', mod); break;
        case 'm': tm_num(o, t->tm_mon + 1, 2, '0', mod); break;
        case 'n': tm_str(o, "\n", 0); break;
        case 'P': tm_str(o, t->tm_hour >= 12 ? "pm" : "am", 0); break;
        case 'p': tm_str(o, t->tm_hour >= 12 ? "PM" : "AM", mod); break;
        case 'R': tm_format(o, "%H:%M", t); break;
        case 'r': tm_format(o, "%I:%M:%S %p", t); break;
        case 'S': tm_num(o, t->tm_sec, 2, '0', mod); break;
        case 's': { l_tm c = *t; tm_num(o, sh_mktime(&c), 1, '0', mod); break; }
        case 'T': case 'X': tm_format(o, "%H:%M:%S", t); break;
        case 't': tm_str(o, "\t", 0); break;
        case 'U': tm_num(o, (t->tm_yday + 7 - t->tm_wday) / 7, 2, '0', mod); break;
        case 'u': tm_num(o, t->tm_wday ? t->tm_wday : 7, 1, '0', mod); break;
        case 'V': tm_num(o, iso_week(t, &iso), 2, '0', mod); break;
        case 'v': tm_format(o, "%e-%b-%Y", t); break;
        case 'W': tm_num(o, (t->tm_yday + 7 - (t->tm_wday + 6) % 7) / 7, 2, '0', mod); break;
        case 'w': tm_num(o, t->tm_wday, 1, '0', mod); break;
        case 'Y': tm_num(o, year, 4, '0', mod); break;
        case 'y': tm_num(o, year - floor_div(year, 100) * 100, 2, '0', mod); break;
        case 'Z': tm_str(o, t->tm_zone ? t->tm_zone : "", mod); break;
        case 'z': {
            int64_t off = llabs(t->tm_gmtoff);
            snprintf(b, sizeof b, "%c%02d%02d", t->tm_gmtoff < 0 ? '-' : '+', (int)(off / 3600), (int)(off % 3600 / 60));
            tm_str(o, b, 0);
            break;
        }
        case '+': tm_format(o, "%a %b %e %H:%M:%S %Z %Y", t); break;
        default: tm_str(o, (char[]){ *f, 0 }, 0); break;  // also %%
        }
    }
}
static SYSV size_t sh_strftime(char *s, size_t max, const char *fmt, const l_tm *t) {
    tm_out o = { s, max, 0 };
    tm_format(&o, fmt, t);
    if (o.n >= max) { SET_ERRNO(L_ERANGE); return 0; }
    s[o.n] = 0;
    return o.n;
}
static SYSV size_t sh_strftime_l(char *s, size_t max, const char *fmt, const l_tm *t, void *loc) { return sh_strftime(s, max, fmt, t); }
static SYSV size_t sh_wcsftime(uint32_t *s, size_t max, const uint32_t *fmt, const l_tm *t) {
    char f[256], out[512];
    size_t i = 0;
    for (; i < sizeof f - 1 && fmt[i]; i++) f[i] = (char)fmt[i];
    f[i] = 0;
    size_t n = sh_strftime(out, sizeof out, f, t);
    if (n + 1 > max) return 0;
    for (i = 0; i <= n; i++) s[i] = (unsigned char)out[i];
    return n;
}

typedef struct { l_timeval interval, value; } l_itimerval;
static SYSV int sh_getitimer(int which, l_itimerval *v) { memset(v, 0, sizeof *v); return 0; }
static SYSV int sh_setitimer(int which, const l_itimerval *v, l_itimerval *old) { if (old) memset(old, 0, sizeof *old); return 0; }
static SYSV unsigned sh_alarm(unsigned s) { return 0; }

const shim_entry shims_time[] = {
    SHIM(clock_gettime), SHIM(clock_getres), SHIM(clock_settime), SHIM(gettimeofday), SHIM(time), SHIM(difftime),
    SHIM(clock), SHIM(times), SHIM(nanosleep), SHIM(usleep), SHIM(sleep), SHIM(tzset), SHIM_AS(tzname, g_tzname),
    SHIM(gmtime_r), SHIM(localtime_r), SHIM(gmtime), SHIM(localtime), SHIM(mktime), SHIM(timegm), SHIM(strftime),
    SHIM(strftime_l), SHIM(wcsftime), SHIM(getitimer), SHIM(setitimer), SHIM(alarm),
    { 0 }
};
