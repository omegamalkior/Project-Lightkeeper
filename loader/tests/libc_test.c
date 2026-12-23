// Checks that the libc shims behave like Android's libc. The expected values come from bionic's source or from the same
// call on Linux. The shims are called the way the game does it. Needs no game files. From the repository root:
//   cmake --build build\loader --target libc_test
//   .\build\loader\libc_test.exe
#include "../src/common.h"
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <math.h>

options_t g_opt;  // normally in main.c
void ctype_shim_init(void);
void env_init(void);
bool vfs_is_whiteout(const char *path);

static int g_checks, g_failed;
#define CHECK(x) (g_checks++, (x) ? 0 : (g_failed++, printf("line %d: %s\n", __LINE__, #x)))
static void same_text(int line, const char *got, const char *want) {
    g_checks++;
    if (!strcmp(got, want)) return;
    g_failed++;
    printf("line %d: \"%s\" instead of \"%s\"\n", line, got, want);
}
#define FN(ret, name, ...) ret(SYSV *p_##name)(__VA_ARGS__) = shim_lookup(#name)
#define ERRNO (*shim_errno_ptr())

static bool wide_is(const uint32_t *got, const uint32_t *want) {
    while (*got && *got == *want) { got++; want++; }
    return *got == *want;
}

static void numbers(void) {
    FN(int64_t, strtol, const char *, char **, int);
    FN(uint64_t, strtoul, const char *, char **, int);
    FN(int64_t, wcstol, const uint32_t *, uint32_t **, int);
    FN(int, atoi, const char *);
    FN(double, strtod, const char *, char **);
    FN(float, strtof, const char *, char **);
    char *e;
    const char *s = " 0x1fz";
    CHECK(p_strtol(s, &e, 0) == 31 && e == s + 5);
    s = "08";
    CHECK(p_strtol(s, &e, 0) == 0 && e == s + 1);
    s = "0x";
    CHECK(p_strtol(s, &e, 16) == 0 && e == s + 1);
    ERRNO = 0;
    CHECK(p_strtoul("-1", NULL, 10) == UINT64_MAX && ERRNO == 0);
    CHECK(p_strtol("9223372036854775808", NULL, 10) == INT64_MAX && ERRNO == L_ERANGE);
    ERRNO = 0;
    CHECK(p_strtol("-9223372036854775809", NULL, 10) == INT64_MIN && ERRNO == L_ERANGE);
    ERRNO = 0;
    CHECK(p_strtol(s, &e, 37) == 0 && e == s && ERRNO == L_EINVAL);
    CHECK(p_wcstol(U"-12x", NULL, 10) == -12);
    CHECK(p_atoi("  +42x") == 42 && p_atoi("4294967295") == -1);
    ERRNO = 0;
    CHECK(p_strtod("1.5e3x", &e) == 1500 && *e == 'x' && ERRNO == 0);
    CHECK(p_strtod("-1e400", NULL) == -INFINITY && ERRNO == L_ERANGE);
    ERRNO = 0;
    CHECK(p_strtod("1e-310", NULL) > 0 && ERRNO == L_ERANGE);
    ERRNO = 0;
    CHECK(p_strtof("1e39", NULL) == INFINITY && ERRNO == L_ERANGE);
}

static void random_numbers(void) {
    FN(int, rand, void);
    FN(void, srand, unsigned);
    FN(int64_t, random, void);
    static const struct { unsigned seed; int first, second; } known[] = {
        { 1, 1804289383, 846930886 }, { 42, 71876166, 708592740 }, { 0, 2059215011, 2052119187 },
    };
    CHECK(p_rand() == 1804289383 && p_random() == 846930886);  // without a seed: as with 1
    for (size_t i = 0; i < _countof(known); i++) {
        p_srand(known[i].seed);
        CHECK(p_rand() == known[i].first && p_random() == known[i].second);
    }
}

typedef struct { int sec, min, hour, mday, mon, year, wday, yday, isdst; int64_t gmtoff; const char *zone; } tm_t;
static void dates(void) {
    FN(tm_t *, gmtime_r, const int64_t *, tm_t *);
    FN(tm_t *, localtime_r, const int64_t *, tm_t *);
    FN(size_t, strftime, char *, size_t, const char *, const tm_t *);
    char b[200];
    tm_t t;
#define DATE(time, fmt, want) p_gmtime_r(&(int64_t){ time }, &t); p_strftime(b, sizeof b, fmt, &t); same_text(__LINE__, b, want)
    DATE(1797944046, "%a %d %b %Y %H:%M:%S %z %Z", "Tue 22 Dec 2026 12:54:06 +0000 UTC");
    DATE(1741003509, "%F|%T|%D|%e|%j|%y|%C|%I %p|%u%w|%U|%W", "2025-03-03|12:05:09|03/03/25| 3|062|25|20|12 PM|11|09|09");
    DATE(1741003509, "%k|%l|%P|%-d|%_d|%^a|%#p|%c|%v|%q|%%", "12|12|pm|3| 3|MON|pm|Mon Mar  3 12:05:09 2025| 3-Mar-2025|q|%");
    DATE(1735516800, "%G-%V", "2025-01");  // 2024-12-30
    DATE(1609632000, "%G-%V", "2020-53");  // 2021-01-03
    p_localtime_r(&(int64_t){ 1797944046 }, &t);
    p_strftime(b, sizeof b, "%s", &t);
    same_text(__LINE__, b, "1797944046");
    ERRNO = 0;
    CHECK(p_strftime(b, 5, "%Y", &t) == 4 && ERRNO == 0);
    CHECK(p_strftime(b, 4, "%Y", &t) == 0 && ERRNO == L_ERANGE);
}

static void print(void) {
    int(SYSV *p_snprintf)(char *, size_t, const char *, ...) = shim_lookup("snprintf");
    int(SYSV *p_swprintf)(uint32_t *, size_t, const uint32_t *, ...) = shim_lookup("swprintf");
    char b[2000];
    uint32_t w[20];
#define PRINT(want, ...) CHECK(p_snprintf(b, sizeof b, __VA_ARGS__) == sizeof want - 1); same_text(__LINE__, b, want)
    PRINT("-5|0005|  ff|0X1F|44|4294967295", "%d|%04d|%4x|%#X|%hhd|%u", -5, 5, 255, 31, 300, -1);
    PRINT("5000000000|   42|42   |007", "%ld|%*d|%-*d|%.*d", 5000000000ll, 5, 42, 5, 42, 3, 7);
    PRINT("1.50|1e+06|0x1.8p+0|0x1p-1|  nan|-INF", "%.2f|%g|%a|%a|%5f|%F", 1.5, 1e6, 1.5, 0.5, NAN, -INFINITY);
    PRINT("ab|  (null)|0x0|z|    %", "%.2s|%8s|%p|%c|%5%", "abc", NULL, NULL, 'z');
    PRINT("100", "100%");  // Android prints nothing for a lone '%'
    PRINT("x=5, 5", "%2$s=%1$d, %1$d", 5, "x");
    PRINT("2.5 b  7 0.33", "%3$g %2$s %1$*4$d %5$.2f", 7, "b", 2.5, 2, 1 / 3.0);
    PRINT("1.500000|7|2.500000|-3e+10", "%Lf|%d|%f|%Lg", shim_double_to_ld(1.5), 7, 2.5, shim_double_to_ld(-3e10));
    PRINT("1 2 3 4 5 6 7 8 9.5 10 x", "%g %g %g %g %g %g %g %g %Lg %g %s", 1., 2., 3., 4., 5., 6., 7., 8., shim_double_to_ld(9.5), 10., "x");
    PRINT("\xf0\x9f\x98\x80|a\xc3\xa9|a", "%lc|%ls|%.2ls", 0x1f600, U"a\u00e9", U"a\u00e9");
    CHECK(p_snprintf(b, sizeof b, "%600d", 5) == 600 && strlen(b) == 600 && b[599] == '5');
    CHECK(p_snprintf(b, 4, "%s", "abcdef") == 6 && !strcmp(b, "abc"));
    CHECK(p_swprintf(w, _countof(w), U"\u00e9%s %ls %d", "\xc3\xa9", U"\U0001f600", 5) == 6 && wide_is(w, U"\u00e9\u00e9 \U0001f600 5"));
    CHECK(p_swprintf(w, 4, U"%d", 1234) == -1);
}

static void scan(void) {
    int(SYSV *p_sscanf)(const char *, const char *, ...) = shim_lookup("sscanf");
    int a = 0, c = 0, d = 0;
    int64_t l = 0;
    double x = 0;
    float f = 0;
    char s[20] = "", t[20] = "";
    uint32_t w[20] = { 0 };
    __m128i ld = _mm_setzero_si128();
    CHECK(p_sscanf("12,0x1f 077", "%d,%i%i", &a, &c, &d) == 3 && a == 12 && c == 31 && d == 63);
    CHECK(p_sscanf("99999999999 4294967295", "%ld%d", &l, &a) == 2 && l == 99999999999 && a == -1);
    CHECK(p_sscanf("12345 z", "%2d%*d%s%n", &a, s, &c) == 2 && a == 12 && !strcmp(s, "z") && c == 7);
    CHECK(p_sscanf("0xg", "%x%c", &a, s) == 2 && a == 0 && s[0] == 'x');
    CHECK(p_sscanf("a-b]c", "%[a-z-]]%s", s, t) == 2 && !strcmp(s, "a-b") && !strcmp(t, "c"));
    CHECK(p_sscanf("key: some value\n", "%[^:]: %19[^\n]", s, t) == 2 && !strcmp(t, "some value"));
    CHECK(p_sscanf("1.5e3 -.25x", "%lf%f%c", &x, &f, s) == 3 && x == 1500 && f == -0.25f && s[0] == 'x');
    CHECK(p_sscanf("inf 1.5e", "%lf%f%s", &x, &f, s) == 3 && isinf(x) && f == 1.5f && !strcmp(s, "e"));
    CHECK(p_sscanf("2.5", "%Lf", &ld) == 1 && shim_ld_to_double(ld) == 2.5);
    CHECK(p_sscanf("a\xc3\xa9\xf0\x9f\x98\x80 b", "%ls", w) == 1 && wide_is(w, U"a\u00e9\U0001f600"));
    CHECK(p_sscanf("", "%d", &a) == -1 && p_sscanf("x", "%d", &a) == 0 && p_sscanf("5%", "%d%%", &a) == 1);
}

static void long_double(void) {
    FN(__m128i, strtold, const char *, char **);
    FN(__m128i, wcstold, const uint32_t *, uint32_t **);
    // As clang for x86_64-linux-android stores them
    static const struct { const char *text; uint64_t high, low; } known[] = {
        { "1", 0x3fff000000000000, 0 }, { "-2.5", 0xc000400000000000, 0 }, { "0", 0, 0 },
        { "0x1.fffffffffffffp1023", 0x43feffffffffffff, 0xf000000000000000 }, { "0x1p-1074", 0x3bcd000000000000, 0 },
        { "inf", 0x7fff000000000000, 0 },
    };
    for (size_t i = 0; i < _countof(known); i++) {
        char *e;
        __m128i v = p_strtold(known[i].text, &e);
        CHECK(!memcmp(&v, &(uint64_t[]){ known[i].low, known[i].high }, 16) && !*e);
        CHECK(shim_ld_to_double(v) == strtod(known[i].text, NULL));
    }
    CHECK(shim_ld_to_double(p_wcstold(U"0.1", NULL)) == 0.1);
    // More digits than a double has are rounded: 1 + 2**-53 down to 1, a little more up to 1 + 2**-52
    CHECK(shim_ld_to_double(_mm_set_epi64x(0x3fff000000000000, 1ll << 59)) == 1);
    CHECK(shim_ld_to_double(_mm_set_epi64x(0x3fff000000000000, (1ll << 59) + 1)) == 1 + 0x1p-52);
}

static void streams(void) {
    FN(void *, fopen, const char *, const char *);
    FN(int, fclose, void *);
    FN(int, fputs, const char *, void *);
    FN(int, getc, void *);
    FN(int, ungetc, int, void *);
    FN(int64_t, ftell, void *);
    FN(int, unlink, const char *);
    int(SYSV *p_fscanf)(void *, const char *, ...) = shim_lookup("fscanf");
    const char *path = "/data/user/0/com.netease.g108na/libc_test.txt";
    void *f = p_fopen(path, "w");
    CHECK(f != NULL);
    if (!f) return;
    p_fputs("cpu MHz\t: 3000.5\nMemTotal:  1234567 kB\n1.5e+x", f);
    p_fclose(f);
    f = p_fopen(path, "r");
    float mhz = 0;
    int64_t kb = 0;
    double x = 0;
    CHECK(p_ungetc('!', f) == '!' && p_getc(f) == '!' && p_ftell(f) == 0);
    CHECK(p_fscanf(f, "cpu MHz : %f", &mhz) == 1 && mhz == 3000.5f);
    CHECK(p_fscanf(f, " MemTotal: %ld kB", &kb) == 1 && kb == 1234567);
    CHECK(p_fscanf(f, "%lf", &x) == 1 && x == 1.5 && p_getc(f) == 'e' && p_getc(f) == '+' && p_getc(f) == 'x');
    CHECK(p_fscanf(f, "%lf", &x) == -1);
    p_fclose(f);
    f = p_fopen(path, "a");
    CHECK(p_ftell(f) == 45);  // the size, before anything is written
    p_fclose(f);
    p_unlink(path);
}

static void files(void) {
    enum { WRONLY = 1, RDWR = 2, CREAT = 0x40, TRUNC = 0x200, DIRECTORY = 0x10000 };
    FN(int, open, const char *, int, int);
    FN(int, close, int);
    FN(int64_t, read, int, void *, size_t);
    FN(int64_t, write, int, const void *, size_t);
    FN(int64_t, pread, int, void *, size_t, int64_t);
    FN(int64_t, pwrite, int, const void *, size_t, int64_t);
    FN(int64_t, lseek, int, int64_t, int);
    FN(int, dup, int);
    FN(int, ftruncate, int, int64_t);
    FN(int, posix_fallocate, int, int64_t, int64_t);
    FN(int, mkdir, const char *, uint32_t);
    FN(int, rmdir, const char *);
    FN(int, unlink, const char *);
    FN(int, rename, const char *, const char *);
#define P(name) "/data/user/0/com.netease.g108na/libc_test_" name
#define FAILS(call, error) (ERRNO = 0, (call) == -1 && ERRNO == (error))
    char b[20] = "";
    int f = p_open(P("a"), RDWR | CREAT | TRUNC, 0644);
    CHECK(p_write(f, "0123456789", 10) == 10 && p_lseek(f, 3, 0) == 3);
    CHECK(p_pread(f, b, 2, 7) == 2 && !memcmp(b, "78", 2) && p_lseek(f, 0, 1) == 3);
    CHECK(p_pwrite(f, "AB", 2, 1) == 2 && p_read(f, b, 3) == 3 && !memcmp(b, "345", 3));
    CHECK(p_pread(f, b, 9, 0) == 9 && !memcmp(b, "0AB345678", 9));
    CHECK(p_pread(f, b, 5, 100) == 0 && FAILS(p_pread(f, b, 1, -1), L_EINVAL));
    int g = p_dup(f);
    CHECK(p_pread(g, b, 1, 1) == 1 && b[0] == 'A' && p_close(f) == 0 && p_pread(g, b, 1, 2) == 1 && b[0] == 'B');
    CHECK(p_posix_fallocate(g, 0, 5) == 0 && p_lseek(g, 0, 2) == 10);
    CHECK(p_posix_fallocate(g, 90, 10) == 0 && p_lseek(g, 0, 2) == 100);
    CHECK(FAILS(p_lseek(g, 0, 9), L_EINVAL));

    f = p_open(P("b"), WRONLY | CREAT | TRUNC, 0644);
    CHECK(p_write(f, "new", 3) == 3 && FAILS(p_read(f, b, 1), L_EBADF) && FAILS(p_pread(f, b, 1, 0), L_EBADF));
    p_close(f);
    f = p_open(P("b"), 0, 0);
    CHECK(FAILS(p_write(f, "x", 1), L_EBADF) && FAILS(p_pwrite(f, "x", 1, 0), L_EBADF) && FAILS(p_ftruncate(f, 1), L_EINVAL));
    CHECK(p_rename(P("b"), P("a")) == 0);  // both are open
    CHECK(p_pread(g, b, 1, 1) == 1 && b[0] == 'A' && p_pread(f, b, 3, 0) == 3 && !memcmp(b, "new", 3));
    p_close(f);
    f = p_open(P("a"), 0, 0);
    CHECK(p_read(f, b, 9) == 3 && !memcmp(b, "new", 3));
    CHECK(p_unlink(P("a")) == 0 && FAILS(p_open(P("a"), 0, 0), L_ENOENT));  // still open
    CHECK(p_pread(f, b, 2, 1) == 2 && !memcmp(b, "ew", 2) && p_lseek(f, 0, 1) == 3);
    p_close(f);
    p_close(g);

    p_mkdir(P("d"), 0755);
    p_mkdir(P("e"), 0755);
    p_close(p_open(P("a"), WRONLY | CREAT, 0644));
    CHECK(FAILS(p_open(P("d"), RDWR, 0), L_EISDIR) && FAILS(p_open(P("a"), DIRECTORY, 0), L_ENOTDIR));
    CHECK(FAILS(p_unlink(P("d")), L_EISDIR) && FAILS(p_rmdir(P("a")), L_ENOTDIR));
    CHECK(FAILS(p_rename(P("a"), P("d")), L_EISDIR) && FAILS(p_rename(P("d"), P("a")), L_ENOTDIR));
    CHECK(p_rename(P("d"), P("e")) == 0 && FAILS(p_rmdir(P("d")), L_ENOENT));  // onto an empty folder
    p_rename(P("a"), P("e/a"));
    p_mkdir(P("d"), 0755);
    CHECK(FAILS(p_rename(P("d"), P("e")), L_ENOTEMPTY));
    f = p_open(P("d"), 0, 0);
    CHECK(f >= 0 && FAILS(p_read(f, b, 1), L_EISDIR));
    p_close(f);
    p_unlink(P("e/a"));
    CHECK(p_rmdir(P("d")) == 0 && p_rmdir(P("e")) == 0);
}

static double now_ms(void) {
    LARGE_INTEGER t, f;
    QueryPerformanceCounter(&t);
    QueryPerformanceFrequency(&f);
    return 1000.0 * t.QuadPart / f.QuadPart;
}
// An eventfd in two epoll sets, edge-triggered and never read, as asio does it
static void epolls(void) {
    enum { READABLE = 1, ADD = 1, MOD = 3 };
    typedef struct __attribute__((packed)) { uint32_t events; uint64_t data; } event_t;
    FN(int, epoll_create1, int);
    FN(int, epoll_ctl, int, int, int, event_t *);
    FN(int, epoll_wait, int, event_t *, int, int);
    FN(int, eventfd, unsigned, int);
    FN(int, eventfd_read, int, uint64_t *);
    FN(int, eventfd_write, int, uint64_t);
    FN(int, close, int);
#define WAIT(set) p_epoll_wait(set, &got, 1, 0)
    int a = p_epoll_create1(0), b = p_epoll_create1(0), fd = p_eventfd(0, 0);
    event_t edge = { READABLE | 0x80000000, 7 }, level = { READABLE, 8 }, got = { 0 };
    CHECK(!p_epoll_ctl(a, ADD, fd, &edge) && !p_epoll_ctl(b, ADD, fd, &edge) && WAIT(a) == 0 && WAIT(b) == 0);
    for (int i = 0; i < 3; i++) {
        int first, second, again;
        double start;
        do {
            start = now_ms();
            p_eventfd_write(fd, 1);
            first = WAIT(a);
            second = WAIT(b);
            again = WAIT(a) + WAIT(b);
        } while (now_ms() - start > 5);  // interrupted: a change may be reported again after 10 ms
        CHECK(first == 1 && second == 1 && again == 0 && got.events == READABLE && got.data == 7);
    }
    CHECK(!p_epoll_ctl(a, MOD, fd, &edge) && WAIT(a) == 1);  // re-armed
    CHECK(!p_epoll_ctl(b, MOD, fd, &level) && WAIT(b) == 1 && WAIT(b) == 1 && got.data == 8);
    uint64_t n = 0;
    CHECK(!p_eventfd_read(fd, &n) && n >= 3 && WAIT(a) == 0 && WAIT(b) == 0);
    double start = now_ms();
    CHECK(p_epoll_wait(a, &got, 1, 20) == 0 && now_ms() - start >= 20);
    p_close(fd);
    CHECK(WAIT(a) == 0 && !p_close(a) && !p_close(b));
}

static void mkdir_tree_a(const char *path) {
    char tmp[MAX_PATH];
    snprintf(tmp, sizeof tmp, "%s", path);
    for (char *p = tmp + 3; *p; p++) {
        if (*p == '\\' || *p == '/') { char c = *p; *p = 0; CreateDirectoryA(tmp, NULL); *p = c; }
    }
    CreateDirectoryA(tmp, NULL);
}

static void write_file_a(const char *path, const char *text) {
    FILE *f = fopen(path, "wb");
    if (f) { fputs(text, f); fclose(f); }
}

static void remove_tree_a(const char *dir) {
    char pat[MAX_PATH], child[MAX_PATH];
    WIN32_FIND_DATAA fd;
    snprintf(pat, sizeof pat, "%s\\*", dir);
    HANDLE h = FindFirstFileA(pat, &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (!strcmp(fd.cFileName, ".") || !strcmp(fd.cFileName, "..")) continue;
            snprintf(child, sizeof child, "%s\\%s", dir, fd.cFileName);
            if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) remove_tree_a(child);
            else DeleteFileA(child);
        } while (FindNextFileA(h, &fd));
        FindClose(h);
    }
    RemoveDirectoryA(dir);
}

static void count_dir_entries(const char *path, int *hide_count, int *keep_count, int *fresh_count) {
    typedef struct { uint64_t d_ino; int64_t d_off; uint16_t d_reclen; uint8_t d_type; char d_name[256]; } dirent_t;
    FN(void *, opendir, const char *);
    FN(dirent_t *, readdir, void *);
    FN(int, closedir, void *);
    *hide_count = *keep_count = *fresh_count = 0;
    void *d = p_opendir(path);
    CHECK(d != NULL);
    if (!d) return;
    for (dirent_t *e; (e = p_readdir(d)) != NULL;) {
        if (!strcmp(e->d_name, "hide.txt")) (*hide_count)++;
        else if (!strcmp(e->d_name, "keep.txt")) (*keep_count)++;
        else if (!strcmp(e->d_name, "fresh.txt")) (*fresh_count)++;
    }
    CHECK(p_closedir(d) == 0);
}

// opendir() and delete ops on the overlay VFS must stay safe: keep lower-layer child whiteouts intact,
// never resurrect a deleted lower-layer directory (e.g. Cache / PSOCache), enforce POSIX type errors
// on lower-only entries, and never create upper parents on read/delete.
static void dir_whiteouts(void) {
    enum { WRONLY = 1, CREAT = 0x40 };
    FN(void *, opendir, const char *);
    FN(int, closedir, void *);
    FN(int, unlink, const char *);
    FN(int, rmdir, const char *);
    FN(int, remove, const char *);
    FN(int, mkdir, const char *, uint32_t);
    FN(int, open, const char *, int, int);
    FN(int, close, int);
    static const char *const names[] = { "Cache", "PSOCache" };
    for (size_t i = 0; i < _countof(names); i++) {
        char dir[256], alias_dir[256], hide[320], keep[320], fresh[320];
        snprintf(dir, sizeof dir, "/sdcard/Android/data/com.netease.g108na/files/LocalData/%s", names[i]);
        snprintf(alias_dir, sizeof alias_dir, "/storage/emulated/0/Android/data/com.netease.g108na/files/LocalData/%s", names[i]);
        snprintf(hide, sizeof hide, "%s/hide.txt", dir);
        snprintf(keep, sizeof keep, "%s/keep.txt", dir);
        snprintf(fresh, sizeof fresh, "%s/fresh.txt", dir);
        int hc = 0, kc = 0, fc = 0;
        count_dir_entries(dir, &hc, &kc, &fc);
        CHECK(hc == 1 && kc == 1 && fc == 0);
        CHECK(FAILS(p_unlink(dir), L_EISDIR));
        CHECK(FAILS(p_rmdir(keep), L_ENOTDIR));
        CHECK(p_unlink(hide) == 0);
        CHECK(FAILS(p_unlink(hide), L_ENOENT));
        count_dir_entries(dir, &hc, &kc, &fc);
        CHECK(hc == 0 && kc == 1 && fc == 0);
        CHECK(p_rmdir(dir) == 0 && vfs_is_whiteout(dir));
        CHECK(FAILS(p_rmdir(dir), L_ENOENT));
        CHECK(FAILS(p_rmdir(alias_dir), L_ENOENT));
        CHECK(FAILS(p_remove(dir), L_ENOENT));
        CHECK(FAILS(p_unlink(dir), L_ENOENT));
        int reopened = 0;
        for (int j = 0; j < 10; j++) {
            ERRNO = 0;
            void *d = p_opendir(dir);
            if (d) { reopened++; p_closedir(d); }
            else CHECK(ERRNO == L_ENOENT);
        }
        CHECK(reopened == 0 && vfs_is_whiteout(dir));
        CHECK(p_mkdir(dir, 0755) == 0);
        count_dir_entries(dir, &hc, &kc, &fc);
        CHECK(hc == 0 && kc == 0 && fc == 0);
        int fd = p_open(fresh, WRONLY | CREAT, 0644);
        CHECK(fd >= 0 && p_close(fd) == 0);
        count_dir_entries(dir, &hc, &kc, &fc);
        CHECK(hc == 0 && kc == 0 && fc == 1);
    }
    const char *missing = "/sdcard/Android/data/com.netease.g108na/files/LocalData/NoParent/NoChild";
    ERRNO = 0;
    CHECK(p_opendir(missing) == NULL && ERRNO == L_ENOENT);
    CHECK(FAILS(p_rmdir(missing), L_ENOENT));
    CHECK(FAILS(p_unlink(missing), L_ENOENT));
    CHECK(FAILS(p_remove(missing), L_ENOENT));
    char upper_parent[MAX_PATH];
    snprintf(upper_parent, sizeof upper_parent, "%s\\external\\files\\LocalData\\NoParent", g_opt.data_root);
    CHECK(GetFileAttributesA(upper_parent) == INVALID_FILE_ATTRIBUTES);
}

int main(void) {
    char temp[MAX_PATH], lower_dir[MAX_PATH], lower_file[MAX_PATH];
    DWORD pid = GetCurrentProcessId();
    GetTempPathA(sizeof temp, temp);
    snprintf(g_opt.data_root, sizeof g_opt.data_root, "%sdrloader_libc_test_%lu", temp, (unsigned long)pid);
    snprintf(g_opt.dump_root, sizeof g_opt.dump_root, "%sdrloader_libc_test_dump_%lu", temp, (unsigned long)pid);
    CreateDirectoryA(g_opt.data_root, NULL);
    static const char *const cache_dirs[] = { "Cache", "PSOCache" };
    for (size_t i = 0; i < _countof(cache_dirs); i++) {
        snprintf(lower_dir, sizeof lower_dir, "%s\\data\\com.netease.g108na\\files\\LocalData\\%s", g_opt.dump_root, cache_dirs[i]);
        mkdir_tree_a(lower_dir);
        snprintf(lower_file, sizeof lower_file, "%s\\hide.txt", lower_dir);
        write_file_a(lower_file, "hide");
        snprintf(lower_file, sizeof lower_file, "%s\\keep.txt", lower_dir);
        write_file_a(lower_file, "keep");
    }
    freopen("NUL", "w", stderr);  // the loader's log
    log_init(NULL);
    ctype_shim_init();
    env_init();
    vfs_init();
    numbers();
    random_numbers();
    dates();
    print();
    scan();
    long_double();
    streams();
    files();
    epolls();
    dir_whiteouts();
    remove_tree_a(g_opt.data_root);
    remove_tree_a(g_opt.dump_root);
    printf("%d checks, %d failed\n", g_checks, g_failed);
    return g_failed != 0;
}
