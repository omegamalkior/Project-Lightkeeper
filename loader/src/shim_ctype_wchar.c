// ctype, locale and wide-character functions. On Android wchar_t is 32-bit (UTF-32);
// on Windows it is 16-bit, so everything here works on uint32_t.
#include "common.h"
#include <wctype.h>
#include <stdlib.h>
#include <stdio.h>

typedef uint32_t lwchar;

// ---- ctype (ASCII, C locale) ----
static SYSV int sh_isalnum(int c) { return (c >= '0' && c <= '9') || ((c | 32) >= 'a' && (c | 32) <= 'z'); }
static SYSV int sh_isalpha(int c) { return (c | 32) >= 'a' && (c | 32) <= 'z'; }
static SYSV int sh_iscntrl(int c) { return (c >= 0 && c < 32) || c == 127; }
static SYSV int sh_isgraph(int c) { return c > 32 && c < 127; }
static SYSV int sh_islower(int c) { return c >= 'a' && c <= 'z'; }
static SYSV int sh_isupper(int c) { return c >= 'A' && c <= 'Z'; }
static SYSV int sh_ispunct(int c) { return sh_isgraph(c) && !sh_isalnum(c); }
static SYSV int sh_isspace(int c) { return c == ' ' || (c >= 9 && c <= 13); }
static SYSV int sh_isxdigit(int c) { return (c >= '0' && c <= '9') || ((c | 32) >= 'a' && (c | 32) <= 'f'); }
static SYSV int sh_tolower(int c) { return sh_isupper(c) ? c + 32 : c; }
static SYSV int sh_toupper(int c) { return sh_islower(c) ? c - 32 : c; }
// libc++'s ctype<char>::do_toupper/do_tolower call these for every character.
static SYSV int sh_tolower_l(int c, void *l) { return sh_tolower(c); }
static SYSV int sh_toupper_l(int c, void *l) { return sh_toupper(c); }
static SYSV int sh_isdigit_l(int c, void *l) { return c >= '0' && c <= '9'; }
static SYSV int sh_islower_l(int c, void *l) { return sh_islower(c); }
static SYSV int sh_isupper_l(int c, void *l) { return sh_isupper(c); }
static SYSV int sh_isxdigit_l(int c, void *l) { return sh_isxdigit(c); }

// bionic: const char* _ctype_ -> table of 1 + 256 flag bytes (index 0 is EOF).
enum { C_U = 0x01, C_L = 0x02, C_N = 0x04, C_S = 0x08, C_P = 0x10, C_C = 0x20, C_X = 0x40, C_B = 0x80 };
static char g_ctype_table[257];
static const char *g_ctype_ptr = g_ctype_table;
static void ctype_init(void) {
    for (int c = 0; c < 256; c++) {
        int f = 0;
        if (sh_isupper(c)) f |= C_U;
        if (sh_islower(c)) f |= C_L;
        if (c >= '0' && c <= '9') f |= C_N;
        if (sh_isspace(c)) f |= C_S;
        if (sh_ispunct(c)) f |= C_P;
        if (sh_iscntrl(c)) f |= C_C;
        if (sh_isxdigit(c) && !(c >= '0' && c <= '9')) f |= C_X;
        if (c == ' ') f |= C_B;
        g_ctype_table[c + 1] = (char)f;
    }
}

// ---- locale (single C.UTF-8 locale) ----
static char g_dummy_locale[16];
#define L_GLOBAL_LOCALE ((void *)-1)
static void *g_cur_locale = L_GLOBAL_LOCALE;
static SYSV void *sh_newlocale(int mask, const char *name, void *base) { return g_dummy_locale; }
static SYSV void sh_freelocale(void *l) {}
static SYSV void *sh_uselocale(void *l) {
    void *old = g_cur_locale;
    if (l) g_cur_locale = l;
    return old;
}
static SYSV char *sh_setlocale(int cat, const char *name) { return "C.UTF-8"; }

// bionic struct lconv
typedef struct {
    char *decimal_point, *thousands_sep, *grouping, *int_curr_symbol, *currency_symbol, *mon_decimal_point,
        *mon_thousands_sep, *mon_grouping, *positive_sign, *negative_sign;
    char int_frac_digits, frac_digits, p_cs_precedes, p_sep_by_space, n_cs_precedes, n_sep_by_space,
        p_sign_posn, n_sign_posn, int_p_cs_precedes, int_p_sep_by_space, int_n_cs_precedes,
        int_n_sep_by_space, int_p_sign_posn, int_n_sign_posn;
} l_lconv;
static l_lconv g_lconv = { ".", "", "", "", "", "", "", "", "", "",
                           127, 127, 127, 127, 127, 127, 127, 127, 127, 127, 127, 127, 127, 127 };
static SYSV l_lconv *sh_localeconv(void) { return &g_lconv; }
static SYSV size_t sh___ctype_get_mb_cur_max(void) { return 4; }

// ---- UTF-8 <-> UTF-32 ----
// mbstate is not needed for complete sequences; incomplete sequences return (size_t)-2 without state.
size_t utf8_decode(lwchar *out, const char *s, size_t n) {
    if (!s) return 0;
    if (!n) return (size_t)-2;
    const uint8_t *p = (const uint8_t *)s;
    uint32_t c = p[0];
    size_t len;
    if (c < 0x80) { if (out) *out = c; return c ? 1 : 0; }
    else if ((c & 0xE0) == 0xC0) { len = 2; c &= 0x1F; }
    else if ((c & 0xF0) == 0xE0) { len = 3; c &= 0x0F; }
    else if ((c & 0xF8) == 0xF0) { len = 4; c &= 0x07; }
    else { SET_ERRNO(84 /* EILSEQ */); return (size_t)-1; }
    if (n < len) return (size_t)-2;
    for (size_t i = 1; i < len; i++) {
        if ((p[i] & 0xC0) != 0x80) { SET_ERRNO(84); return (size_t)-1; }
        c = (c << 6) | (p[i] & 0x3F);
    }
    if (out) *out = c;
    return len;
}
size_t utf8_encode(char *s, lwchar c) {
    if (c < 0x80) { s[0] = (char)c; return 1; }
    if (c < 0x800) { s[0] = (char)(0xC0 | (c >> 6)); s[1] = (char)(0x80 | (c & 0x3F)); return 2; }
    if (c < 0x10000) { s[0] = (char)(0xE0 | (c >> 12)); s[1] = (char)(0x80 | ((c >> 6) & 0x3F)); s[2] = (char)(0x80 | (c & 0x3F)); return 3; }
    if (c < 0x110000) {
        s[0] = (char)(0xF0 | (c >> 18)); s[1] = (char)(0x80 | ((c >> 12) & 0x3F));
        s[2] = (char)(0x80 | ((c >> 6) & 0x3F)); s[3] = (char)(0x80 | (c & 0x3F)); return 4;
    }
    SET_ERRNO(84);
    return (size_t)-1;
}

static SYSV size_t sh_mbrtowc(lwchar *pwc, const char *s, size_t n, void *ps) { return utf8_decode(pwc, s, n); }
static SYSV size_t sh_mbrlen(const char *s, size_t n, void *ps) { return utf8_decode(NULL, s, n); }
static SYSV int sh_mbtowc(lwchar *pwc, const char *s, size_t n) {
    if (!s) return 0;
    size_t r = utf8_decode(pwc, s, n);
    return r > 4 ? -1 : (int)r;
}
static SYSV size_t sh_wcrtomb(char *s, lwchar wc, void *ps) {
    char tmp[4];
    return utf8_encode(s ? s : tmp, s ? wc : 0);
}
static SYSV int sh_wctob(uint32_t c) { return c < 0x80 ? (int)c : -1; }
static SYSV uint32_t sh_btowc(int c) { return (c >= 0 && c < 0x80) ? (uint32_t)c : 0xFFFFFFFFu; }

static SYSV size_t sh_mbsnrtowcs(lwchar *dst, const char **src, size_t nms, size_t len, void *ps) {
    const char *s = *src;
    size_t written = 0;
    while ((!dst || written < len) && nms) {
        lwchar c;
        size_t r = utf8_decode(&c, s, nms);
        if (r == (size_t)-1) { *src = s; return r; }
        if (r == (size_t)-2) break;
        if (r == 0) { if (dst) { dst[written] = 0; *src = NULL; } return written; }
        if (dst) dst[written] = c;
        written++; s += r; nms -= r;
    }
    if (dst) *src = s;
    return written;
}
static SYSV size_t sh_mbsrtowcs(lwchar *dst, const char **src, size_t len, void *ps) {
    return sh_mbsnrtowcs(dst, src, (size_t)-1, len, ps);
}
static SYSV size_t sh_wcsnrtombs(char *dst, const lwchar **src, size_t nwc, size_t len, void *ps) {
    const lwchar *s = *src;
    size_t written = 0;
    char tmp[4];
    while (nwc--) {
        lwchar c = *s;
        size_t r = utf8_encode(tmp, c);
        if (r == (size_t)-1) { if (dst) *src = s; return r; }
        if (dst) {
            if (written + r > len) break;
            memcpy(dst + written, tmp, r);
        }
        if (!c) { if (dst) *src = NULL; return written; }
        written += r; s++;
    }
    if (dst) *src = s;
    return written;
}
static SYSV size_t sh_wcstombs(char *dst, const lwchar *src, size_t len) {
    const lwchar *s = src;
    return sh_wcsnrtombs(dst, &s, (size_t)-1, dst ? len : (size_t)-1, NULL);
}

// ---- wcs* on 32-bit wide strings ----
static SYSV size_t sh_wcslen(const lwchar *s) { size_t n = 0; while (s[n]) n++; return n; }
static SYSV int sh_wcscmp(const lwchar *a, const lwchar *b) {
    while (*a && *a == *b) { a++; b++; }
    return *a < *b ? -1 : *a > *b;
}
static SYSV int sh_wcsncmp(const lwchar *a, const lwchar *b, size_t n) {
    for (; n; n--, a++, b++) { if (*a != *b) return *a < *b ? -1 : 1; if (!*a) return 0; }
    return 0;
}
static SYSV lwchar *sh_wcscpy(lwchar *d, const lwchar *s) { lwchar *r = d; while ((*d++ = *s++)) {} return r; }
static SYSV lwchar *sh_wcsncpy(lwchar *d, const lwchar *s, size_t n) {
    size_t i = 0;
    for (; i < n && s[i]; i++) d[i] = s[i];
    for (; i < n; i++) d[i] = 0;
    return d;
}
static SYSV lwchar *sh_wcschr(const lwchar *s, lwchar c) {
    for (;; s++) { if (*s == c) return (lwchar *)s; if (!*s) return NULL; }
}
static SYSV lwchar *sh_wcsrchr(const lwchar *s, lwchar c) {
    const lwchar *r = NULL;
    for (;; s++) { if (*s == c) r = s; if (!*s) return (lwchar *)r; }
}
static SYSV lwchar *sh_wmemchr(const lwchar *s, lwchar c, size_t n) {
    for (; n; n--, s++) if (*s == c) return (lwchar *)s;
    return NULL;
}
static SYSV int sh_wmemcmp(const lwchar *a, const lwchar *b, size_t n) {
    for (; n; n--, a++, b++) if (*a != *b) return *a < *b ? -1 : 1;
    return 0;
}
static SYSV lwchar *sh_wmemcpy(lwchar *d, const lwchar *s, size_t n) { return memcpy(d, s, n * 4); }
static SYSV lwchar *sh_wmemmove(lwchar *d, const lwchar *s, size_t n) { return memmove(d, s, n * 4); }
static SYSV lwchar *sh_wmemset(lwchar *d, lwchar c, size_t n) { for (size_t i = 0; i < n; i++) d[i] = c; return d; }
static SYSV lwchar *sh_wcstok(lwchar *s, const lwchar *delim, lwchar **save) {
    if (!s) s = *save;
    while (*s && sh_wcschr(delim, *s)) s++;
    if (!*s) { *save = s; return NULL; }
    lwchar *e = s;
    while (*e && !sh_wcschr(delim, *e)) e++;
    if (*e) *e++ = 0;
    *save = e;
    return s;
}
static SYSV int sh_wcscoll_l(const lwchar *a, const lwchar *b, void *l) { return sh_wcscmp(a, b); }
static SYSV size_t sh_wcsxfrm_l(lwchar *d, const lwchar *s, size_t n, void *l) {
    size_t len = sh_wcslen(s);
    if (n) { size_t c = len < n - 1 ? len : n - 1; memcpy(d, s, c * 4); d[c] = 0; }
    return len;
}

// wcsto*: narrow the (ASCII) number and reuse the byte parsers.
static size_t narrow(const lwchar *s, char *buf, size_t n) {
    size_t i = 0;
    for (; i < n - 1 && s[i] && s[i] < 128; i++) buf[i] = (char)s[i];
    buf[i] = 0;
    return i;
}
#define WCS_CONV(name, type, conv, ...)                                                   \
    static SYSV type sh_##name(const lwchar *s, lwchar **end, ##__VA_ARGS__) {             \
        char buf[128], *e;                                                                \
        narrow(s, buf, sizeof buf);                                                       \
        type r = conv;                                                                    \
        if (end) *end = (lwchar *)(s + (e - buf));                                         \
        return r;                                                                         \
    }
WCS_CONV(wcstol, int64_t, (int64_t)shim_parse_int(buf, &e, base, true), int base)
WCS_CONV(wcstoll, int64_t, (int64_t)shim_parse_int(buf, &e, base, true), int base)
WCS_CONV(wcstoul, uint64_t, shim_parse_int(buf, &e, base, false), int base)
WCS_CONV(wcstoull, uint64_t, shim_parse_int(buf, &e, base, false), int base)
WCS_CONV(wcstod, double, shim_parse_double(buf, &e))
WCS_CONV(wcstof, float, shim_parse_float(buf, &e))
static SYSV __m128i sh_wcstold(const lwchar *s, lwchar **end) { return shim_double_to_ld(sh_wcstod(s, end)); }

// isw*_l / tow*_l: ASCII exact, BMP through the CRT (16-bit wint_t), astral planes treated as letters.
#define ISW(name, crt) static SYSV int sh_##name(uint32_t c, void *l) { return c < 0x10000 ? (crt((wint_t)c) != 0) : 0; }
ISW(iswalpha_l, iswalpha) ISW(iswcntrl_l, iswcntrl) ISW(iswdigit_l, iswdigit) ISW(iswlower_l, iswlower)
ISW(iswprint_l, iswprint) ISW(iswpunct_l, iswpunct) ISW(iswspace_l, iswspace) ISW(iswupper_l, iswupper)
ISW(iswxdigit_l, iswxdigit)
static SYSV int sh_iswblank_l(uint32_t c, void *l) { return c == ' ' || c == '\t'; }
static SYSV uint32_t sh_towlower_l(uint32_t c, void *l) { return c < 0x10000 ? towlower((wint_t)c) : c; }
static SYSV uint32_t sh_towupper_l(uint32_t c, void *l) { return c < 0x10000 ? towupper((wint_t)c) : c; }

const shim_entry shims_ctype_wchar[] = {
    SHIM(isalnum), SHIM(isalpha), SHIM(iscntrl), SHIM(isgraph), SHIM(islower), SHIM(isupper), SHIM(ispunct),
    SHIM(isspace), SHIM(isxdigit), SHIM(tolower), SHIM(toupper), SHIM(isdigit_l), SHIM(islower_l),
    SHIM(tolower_l), SHIM(toupper_l),
    SHIM(isupper_l), SHIM(isxdigit_l), SHIM_AS(_ctype_, &g_ctype_ptr),
    SHIM(newlocale), SHIM(freelocale), SHIM(uselocale), SHIM(setlocale), SHIM(localeconv),
    SHIM(__ctype_get_mb_cur_max),
    SHIM(mbrtowc), SHIM(mbrlen), SHIM(mbtowc), SHIM(wcrtomb), SHIM(wctob), SHIM(btowc), SHIM(mbsnrtowcs),
    SHIM(mbsrtowcs), SHIM(wcsnrtombs), SHIM(wcstombs),
    SHIM(wcslen), SHIM(wcscmp), SHIM(wcsncmp), SHIM(wcscpy), SHIM(wcsncpy), SHIM(wcschr), SHIM(wcsrchr),
    SHIM(wmemchr), SHIM(wmemcmp), SHIM(wmemcpy), SHIM(wmemmove), SHIM(wmemset), SHIM(wcstok), SHIM(wcscoll_l),
    SHIM(wcsxfrm_l), SHIM(wcstol), SHIM(wcstoll), SHIM(wcstoul), SHIM(wcstoull), SHIM(wcstod), SHIM(wcstof),
    SHIM(wcstold),
    SHIM(iswalpha_l), SHIM(iswcntrl_l), SHIM(iswdigit_l), SHIM(iswlower_l), SHIM(iswprint_l), SHIM(iswpunct_l),
    SHIM(iswspace_l), SHIM(iswupper_l), SHIM(iswxdigit_l), SHIM(iswblank_l), SHIM(towlower_l), SHIM(towupper_l),
    { 0 }
};

// Called once from main before loading anything.
void ctype_shim_init(void) { ctype_init(); }
