// printf/scanf family. The game passes SysV va_lists, so formatting is done by our own engine,
// delegating individual conversions to the CRT with fixed-size arguments.
#include "common.h"
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdarg.h>
#include <limits.h>
#include <math.h>

// ---- SysV va_list access ----
uint64_t sysv_va_gp(sysv_va *va) {
    uint64_t v;
    if (va->gp_offset < 48) { memcpy(&v, va->reg_save_area + va->gp_offset, 8); va->gp_offset += 8; }
    else { memcpy(&v, va->overflow_arg_area, 8); va->overflow_arg_area += 8; }
    return v;
}
double sysv_va_fp(sysv_va *va) {
    double v;
    if (va->fp_offset < 176) { memcpy(&v, va->reg_save_area + va->fp_offset, 8); va->fp_offset += 16; }
    else { memcpy(&v, va->overflow_arg_area, 8); va->overflow_arg_area += 8; }
    return v;
}
double sysv_va_ld(sysv_va *va) {
    const uint8_t *p;
    if (va->fp_offset < 176) { p = va->reg_save_area + va->fp_offset; va->fp_offset += 16; }
    else {
        p = (const uint8_t *)(((uintptr_t)va->overflow_arg_area + 15) & ~(uintptr_t)15);
        va->overflow_arg_area = (uint8_t *)p + 16;
    }
    return shim_ld_to_double(_mm_loadu_si128((const __m128i *)p));
}

const char *shim_strerror_str(int e);

// ---- formatting engine ----
static void pad(fmt_sink out, void *ctx, char c, int n) {
    char buf[64];
    memset(buf, c, sizeof buf);
    while (n > 0) { int k = n < 64 ? n : 64; out(ctx, buf, k); n -= k; }
}
static int emit_padded(fmt_sink out, void *ctx, const char *s, int len, int width, bool left) {
    int padn = width > len ? width - len : 0;
    if (!left) pad(out, ctx, ' ', padn);
    out(ctx, s, len);
    if (left) pad(out, ctx, ' ', padn);
    return len + padn;
}

// One conversion: %[N$][flags][width][.precision][length]conversion
typedef struct {
    char flags[8];            // as given, except '-'
    bool left;                // '-'
    int width, prec;          // -1: not given
    int arg;                  // N of "%N$", 0: the next argument
    int width_arg, prec_arg;  // the same for "*", -1: no "*"
    int len;                  // 0 int, 1 char, 2 short, 3 64-bit, 4 long double, 5 'l': 64-bit integers, wide characters
    char conv;                // 0: the format ends too early
} fmt_spec;
static int parse_num(const char **f) {
    int n = 0;
    while (**f >= '0' && **f <= '9') n = n * 10 + (*(*f)++ - '0');
    return n;
}
static int parse_arg(const char **f) {
    const char *p = *f;
    int n = parse_num(&p);
    if (!n || *p != '$') return 0;
    *f = p + 1;
    return n;
}
static int parse_len(const char **f) {
    char c = **f;
    if (!c || !strchr("hljztqL", c)) return 0;
    bool twice = *++*f == c && (c == 'h' || c == 'l');
    if (twice) ++*f;
    return c == 'h' ? (twice ? 1 : 2) : c == 'L' ? 4 : c == 'l' && !twice ? 5 : 3;
}
static const char *parse_spec(const char *f, fmt_spec *s) {  // f: after the '%'
    memset(s, 0, sizeof *s);
    s->width = s->prec = s->width_arg = s->prec_arg = -1;
    s->arg = parse_arg(&f);
    for (size_t n = 0; *f && strchr("-+ #0'", *f); f++) {
        if (*f == '-') s->left = true;
        else if (*f != '\'' && n < sizeof s->flags - 1) s->flags[n++] = *f;
    }
    if (*f == '*') { f++; s->width_arg = parse_arg(&f); }
    else if (*f >= '0' && *f <= '9') s->width = parse_num(&f);
    if (*f == '.') {
        f++;
        if (*f == '*') { f++; s->prec_arg = parse_arg(&f); }
        else s->prec = parse_num(&f);
    }
    s->len = parse_len(&f);
    s->conv = *f ? *f++ : 0;
    if (s->conv == 'C' || s->conv == 'S') { s->conv |= 32; s->len = 5; }
    return f;
}

// The arguments. "%2$s" takes one by its number: to find it, the types of all those before it must be known.
typedef struct { sysv_va *va; int count; uint64_t v[64]; } fmt_args;
static bool is_fp(char conv) { return conv && strchr("aAeEfFgG", conv); }
static double next_fp(sysv_va *va, int len) { return len == 4 ? sysv_va_ld(va) : sysv_va_fp(va); }
static uint64_t arg_gp(fmt_args *a, int n) { return !n ? sysv_va_gp(a->va) : n <= a->count ? a->v[n - 1] : 0; }
static double arg_fp(fmt_args *a, int n, int len) {
    if (!n) return next_fp(a->va, len);
    double d = 0;
    if (n <= a->count) memcpy(&d, &a->v[n - 1], 8);
    return d;
}
static void fetch_numbered(fmt_args *a, const char *f) {
    int fp[_countof(a->v)] = { 0 };  // 0: integer or pointer, otherwise 1 + length modifier
    while ((f = strchr(f, '%'))) {
        fmt_spec s;
        f = parse_spec(f + 1, &s);
        int at[] = { s.arg, s.width_arg, s.prec_arg };
        for (int i = 0; i < 3; i++) {
            if (at[i] <= 0 || at[i] > (int)_countof(a->v)) continue;
            if (!i && is_fp(s.conv)) fp[at[i] - 1] = 1 + s.len;
            if (at[i] > a->count) a->count = at[i];
        }
    }
    for (int i = 0; i < a->count; i++) {
        if (!fp[i]) { a->v[i] = sysv_va_gp(a->va); continue; }
        double d = next_fp(a->va, fp[i] - 1);
        memcpy(&a->v[i], &d, 8);
    }
}

// Lets the CRT format one number. size: its length modifier for the type of the argument.
static int emit_num(fmt_sink out, void *ctx, const fmt_spec *s, const char *size, ...) {
    char spec[48], tmp[512], *text = tmp;
    int n = snprintf(spec, sizeof spec, "%%%s%s", s->left ? "-" : "", s->flags);
    if (s->width >= 0) n += snprintf(spec + n, sizeof spec - n, "%d", s->width);
    if (s->prec >= 0) n += snprintf(spec + n, sizeof spec - n, ".%d", s->prec);
    snprintf(spec + n, sizeof spec - n, "%s%c", size, s->conv);
    va_list ap, again;
    va_start(ap, size);
    va_copy(again, ap);
    n = vsnprintf(tmp, sizeof tmp, spec, ap);
    if (n >= (int)sizeof tmp) {
        text = malloc((size_t)n + 1);
        vsnprintf(text, (size_t)n + 1, spec, again);
    }
    va_end(again);
    va_end(ap);
    if (n < 0) n = 0;
    out(ctx, text, (size_t)n);
    if (text != tmp) free(text);
    return n;
}

int fmt_format(fmt_sink out, void *ctx, const char *f, sysv_va *va) {
    int total = 0;
    char tmp[32];
    fmt_args args;
    args.va = va;
    args.count = 0;
    if (strchr(f, '$')) fetch_numbered(&args, f);
    while (*f) {
        if (*f != '%') {
            const char *s = f;
            while (*f && *f != '%') f++;
            out(ctx, s, f - s);
            total += (int)(f - s);
            continue;
        }
        fmt_spec c;
        f = parse_spec(f + 1, &c);
        if (c.width_arg >= 0) {
            c.width = (int)arg_gp(&args, c.width_arg);
            if (c.width < 0) { c.width = -c.width; c.left = true; }
        }
        if (c.prec_arg >= 0) c.prec = (int)arg_gp(&args, c.prec_arg);
        bool wide = c.len == 3 || c.len == 5;
        switch (c.conv) {
        case 'd': case 'i': {
            uint64_t v = arg_gp(&args, c.arg);
            total += emit_num(out, ctx, &c, "ll", c.len == 1 ? (int64_t)(signed char)v : c.len == 2 ? (short)v : wide ? (int64_t)v : (int)v);
            break;
        }
        case 'u': case 'o': case 'x': case 'X': {
            uint64_t v = arg_gp(&args, c.arg);
            total += emit_num(out, ctx, &c, "ll", c.len == 1 ? (uint64_t)(unsigned char)v : c.len == 2 ? (unsigned short)v : wide ? v : (unsigned)v);
            break;
        }
        case 'p': {
            int n = snprintf(tmp, sizeof tmp, "0x%llx", (unsigned long long)arg_gp(&args, c.arg));
            total += emit_padded(out, ctx, tmp, n, c.width, c.left);
            break;
        }
        case 'c': {
            uint32_t v = (uint32_t)arg_gp(&args, c.arg);
            tmp[0] = (char)v;
            size_t n = c.len == 5 ? utf8_encode(tmp, v) : 1;
            if (n > 4) return -1;
            total += emit_padded(out, ctx, tmp, (int)n, c.width, c.left);
            break;
        }
        case 's': {
            const void *p = (const void *)(uintptr_t)arg_gp(&args, c.arg);
            if (p && c.len == 5) {  // UTF-32; the precision counts bytes
                size_t cap = 256, n = 0, k;
                char *buf = malloc(cap);
                for (const uint32_t *w = p; *w; w++, n += k) {
                    if (n + 4 > cap) buf = realloc(buf, cap *= 2);
                    if ((k = utf8_encode(buf + n, *w)) > 4) { free(buf); return -1; }
                    if (c.prec >= 0 && n + k > (size_t)c.prec) break;
                }
                total += emit_padded(out, ctx, buf, (int)n, c.width, c.left);
                free(buf);
            } else {
                const char *s = p ? p : "(null)";
                total += emit_padded(out, ctx, s, (int)(c.prec >= 0 ? strnlen(s, c.prec) : strlen(s)), c.width, c.left);
            }
            break;
        }
        case 'f': case 'F': case 'e': case 'E': case 'g': case 'G': case 'a': case 'A': {
            double v = arg_fp(&args, c.arg, c.len);
            if (isnan(v)) {  // the CRT adds "(ind)"
                int n = snprintf(tmp, sizeof tmp, "%s%s", signbit(v) ? "-" : strchr(c.flags, '+') ? "+" : strchr(c.flags, ' ') ? " " : "",
                                 c.conv < 'a' ? "NAN" : "nan");
                total += emit_padded(out, ctx, tmp, n, c.width, c.left);
                break;
            }
            if ((c.conv | 32) == 'a' && c.prec < 0) {  // as many digits as the number needs; the CRT always prints 13
                uint64_t m;
                memcpy(&m, &v, 8);
                for (c.prec = 13; c.prec && !(m & 15); m >>= 4) c.prec--;
            }
            total += emit_num(out, ctx, &c, "", v);
            break;
        }
        case 'n': {
            void *p = (void *)(uintptr_t)arg_gp(&args, c.arg);
            if (c.len == 1) *(signed char *)p = (signed char)total;
            else if (c.len == 2) *(short *)p = (short)total;
            else if (wide) *(int64_t *)p = total;
            else *(int *)p = total;
            break;
        }
        case 'm': {
            const char *s = shim_strerror_str(*shim_errno_ptr());
            total += emit_padded(out, ctx, s, (int)strlen(s), c.width, c.left);
            break;
        }
        case 0: break;
        default: total += emit_padded(out, ctx, &c.conv, 1, c.width, c.left); break;  // "%%", and bionic prints others too
        }
    }
    return total;
}

// ---- sinks ----
typedef struct { char *buf; size_t size, pos; } buf_sink;
static void buf_out(void *c, const char *s, size_t n) {
    buf_sink *b = c;
    if (b->size && b->pos < b->size - 1) {
        size_t k = b->size - 1 - b->pos;
        if (k > n) k = n;
        memcpy(b->buf + b->pos, s, k);
    }
    b->pos += n;
}
int fmt_vsnprintf(char *buf, size_t size, const char *fmt, sysv_va *va) {
    buf_sink b = { buf, size, 0 };
    int n = fmt_format(buf_out, &b, fmt, va);
    if (size) buf[b.pos < size ? b.pos : size - 1] = 0;
    return n;
}

typedef struct { char *buf; size_t cap, len; } dyn_sink;
static void dyn_out(void *c, const char *s, size_t n) {
    dyn_sink *d = c;
    if (d->len + n + 1 > d->cap) {
        while (d->len + n + 1 > d->cap) d->cap = d->cap ? d->cap * 2 : 256;
        d->buf = realloc(d->buf, d->cap);
    }
    memcpy(d->buf + d->len, s, n);
    d->len += n;
    d->buf[d->len] = 0;
}
// Formats into a malloc'd (CRT) string.
static char *fmt_alloc(const char *fmt, sysv_va *va, int *outlen) {
    dyn_sink d = { 0 };
    fmt_format(dyn_out, &d, fmt, va);
    if (!d.buf) d.buf = calloc(1, 1);
    if (outlen) *outlen = (int)d.len;
    return d.buf;
}

// stdio.c
void *stdio_stdout(void);
int stdio_write(void *fp, const char *s, size_t n);
int stdio_getc(void *fp);
void stdio_ungetc(void *fp, int c);
typedef struct { void *fp; } file_sink;
static void file_out(void *c, const char *s, size_t n) { stdio_write(((file_sink *)c)->fp, s, n); }

// ---- exported functions ----
static SYSV int sh_vsnprintf(char *b, size_t n, const char *fmt, sysv_va *va) { return fmt_vsnprintf(b, n, fmt, va); }
static SYSV int sh___vsnprintf_chk(char *b, size_t n, int flags, size_t bl, const char *fmt, sysv_va *va) {
    if (n > bl) shim_abort("__vsnprintf_chk overflow");
    return fmt_vsnprintf(b, n, fmt, va);
}
static SYSV int sh___vsprintf_chk(char *b, int flags, size_t bl, const char *fmt, sysv_va *va) {
    int n = fmt_vsnprintf(b, bl, fmt, va);
    if ((size_t)n >= bl) shim_abort("__vsprintf_chk overflow");
    return n;
}
static SYSV int sh_vfprintf(void *fp, const char *fmt, sysv_va *va) {
    file_sink s = { fp };
    return fmt_format(file_out, &s, fmt, va);
}
static SYSV int sh_vasprintf(char **out, const char *fmt, sysv_va *va) {
    int n;
    char *s = fmt_alloc(fmt, va, &n);
    *out = shim_strdup(s);
    free(s);
    return n;
}
SYSV int shv_printf(const char *fmt, sysv_va *va) { return sh_vfprintf(stdio_stdout(), fmt, va); }
SYSV int shv_fprintf(void *fp, const char *fmt, sysv_va *va) { return sh_vfprintf(fp, fmt, va); }
SYSV int shv_sprintf(char *b, const char *fmt, sysv_va *va) { return fmt_vsnprintf(b, (size_t)INT32_MAX, fmt, va); }
SYSV int shv_snprintf(char *b, size_t n, const char *fmt, sysv_va *va) { return fmt_vsnprintf(b, n, fmt, va); }
SYSV void shv_syslog(int prio, const char *fmt, sysv_va *va) {
    char *s = fmt_alloc(fmt, va, NULL);
    log_msg(LOG_INFO, "syslog", "%s", s);
    free(s);
}
SYSV int shv_swprintf(uint32_t *buf, size_t n, const uint32_t *wfmt, sysv_va *va) {
    size_t len = 0, o = 0, r;
    while (wfmt[len]) len++;
    char *fmt = malloc(len * 4 + 1);
    for (size_t i = 0; i < len; i++) if ((r = utf8_encode(fmt + o, wfmt[i])) <= 4) o += r;
    fmt[o] = 0;
    char *text = fmt_alloc(fmt, va, NULL);
    const char *s = text;
    for (o = 0; *s && o + 1 < n; o++) {
        if ((r = utf8_decode(&buf[o], s, 4)) > 4) { buf[o] = (uint8_t)*s; r = 1; }
        s += r;
    }
    bool fit = !*s;
    if (n) buf[o] = 0;
    free(text);
    free(fmt);
    return fit ? (int)o : -1;
}

// ---- Android log ----
static const char *prio_name(int p) {
    static const char *n[] = { "?", "?", "V", "D", "I", "W", "E", "F", "S" };
    return (p >= 0 && p <= 8) ? n[p] : "?";
}
static SYSV int sh___android_log_vprint(int prio, const char *tag, const char *fmt, sysv_va *va) {
    int n;
    char *s = fmt_alloc(fmt, va, &n);
    while (n > 0 && (s[n - 1] == '\n' || s[n - 1] == '\r')) s[--n] = 0;
    int lvl = prio >= 6 ? LOG_ERR : prio == 5 ? LOG_WARN : prio == 4 ? LOG_INFO : LOG_DEBUG;
    if (lvl <= g_log_level) log_msg(lvl, "game", "%s/%s: %s", prio_name(prio), tag ? tag : "", s);
    free(s);
    return n;
}
SYSV int shv_android_log_print(int prio, const char *tag, const char *fmt, sysv_va *va) {
    return sh___android_log_vprint(prio, tag, fmt, va);
}

// ---- scanf ----
// Reads from a string, or from a stream if fp is set.
typedef struct { const char *s; void *fp; int64_t count; } scan_src;
static int scan_get(scan_src *r) {
    int c = r->fp ? stdio_getc(r->fp) : *r->s ? (uint8_t)*r->s++ : -1;
    if (c >= 0) r->count++;
    return c;
}
static void scan_unget(scan_src *r, int c) {
    if (c < 0) return;
    r->count--;
    if (r->fp) stdio_ungetc(r->fp, c);
    else r->s--;
}
static bool is_space(int c) { return c == ' ' || (c >= 9 && c <= 13); }
static void scan_space(scan_src *r) {
    int c;
    while (is_space(c = scan_get(r))) {}
    scan_unget(r, c);
}

// The characters of one number: b[0..n) as read, of which the first "good" ones form a number.
typedef struct { scan_src *src; int c, n, good, width; char b[513]; } scan_num;  // c: the next one, -1 at the end
static void num_take(scan_num *u, bool good) {
    u->b[u->n++] = (char)u->c;
    u->c = u->n < u->width ? scan_get(u->src) : -1;
    if (good) u->good = u->n;
}
static bool num_digit(int c, int base) {
    return c >= '0' && c <= '9' ? c - '0' < base : (c | 32) >= 'a' && (c | 32) <= 'f' && base == 16;
}
static bool num_read(scan_num *u, scan_src *r, int width, int base, bool fp) {
    u->src = r;
    u->n = u->good = 0;
    u->width = width && width < 512 ? width : 512;
    u->c = scan_get(r);
    if (u->c == '+' || u->c == '-') num_take(u, false);
    int first = u->c | 32;
    if (fp && (first == 'i' || first == 'n')) {
        const char *word = first == 'i' ? "infinity" : "nan";
        for (int i = 0; word[i] && (u->c | 32) == word[i]; i++) num_take(u, i == 2 || !word[i + 1]);
    } else {
        bool digits = u->c == '0', point = false;
        if (digits) {
            num_take(u, true);
            if ((u->c | 32) == 'x' && (fp || base == 0 || base == 16)) { num_take(u, false); base = 16; digits = false; }
            else if (!base) base = 8;
        }
        if (!base) base = 10;
        while (num_digit(u->c, base) || (fp && !point && u->c == '.')) {
            if (u->c == '.') point = true;
            else digits = true;
            num_take(u, digits);
        }
        if (fp && digits && (u->c | 32) == (base == 16 ? 'p' : 'e')) {
            num_take(u, false);
            if (u->c == '+' || u->c == '-') num_take(u, false);
            while (num_digit(u->c, 10)) num_take(u, true);
        }
    }
    scan_unget(r, u->c);
    while (u->n > u->good) scan_unget(r, (uint8_t)u->b[--u->n]);
    u->b[u->n] = 0;
    return u->n > 0;
}

// "[a-z]": f is after the '['
static const char *scan_set(const char *f, bool *set) {
    bool in = *f != '^';
    if (!in) f++;
    memset(set, !in, 256);
    for (const char *first = f; *f && (*f != ']' || f == first); f++) {
        int from = (uint8_t)*f, to = from;
        if (f[1] == '-' && f[2] && f[2] != ']' && (uint8_t)f[2] >= from) { to = (uint8_t)f[2]; f += 2; }
        for (; from <= to; from++) set[from] = in;
    }
    return *f ? f + 1 : f;
}

static int scan_format(scan_src *r, const char *f, sysv_va *va) {
    int done = 0;
    while (*f) {
        int c;
        if (is_space((uint8_t)*f)) { scan_space(r); f++; continue; }
        if (*f != '%' || f[1] == '%') {  // has to follow as it is
            if (*f == '%') f++;
            c = scan_get(r);
            if (c != (uint8_t)*f++) { scan_unget(r, c); return c < 0 && !done ? -1 : done; }
            continue;
        }
        f++;
        bool skip = *f == '*';
        if (skip) f++;
        int width = parse_num(&f), len = parse_len(&f);
        char conv = *f ? *f++ : 0;
        if (conv == 'C' || conv == 'S') { conv |= 32; len = 5; }
        if (conv != 'n') {
            if (conv != 'c' && conv != '[') scan_space(r);
            if ((c = scan_get(r)) < 0) return done ? done : -1;
            scan_unget(r, c);
        }
        scan_num num;
        int64_t v = r->count;
        switch (conv) {
        case 'd': case 'i': case 'u': case 'o': case 'x': case 'X': case 'p': {
            int base = conv == 'i' ? 0 : conv == 'o' ? 8 : conv == 'd' || conv == 'u' ? 10 : 16;
            if (!num_read(&num, r, width, base, false)) return done;
            v = (int64_t)shim_parse_int(num.b, NULL, base, conv == 'd' || conv == 'i');
            if (conv == 'p') len = 3;
            if (!skip) done++;
        }  // fall through
        case 'n': {
            if (skip) break;
            void *p = (void *)(uintptr_t)sysv_va_gp(va);
            if (len == 1) *(int8_t *)p = (int8_t)v;
            else if (len == 2) *(int16_t *)p = (int16_t)v;
            else if (len == 3 || len == 5) *(int64_t *)p = v;
            else *(int32_t *)p = (int32_t)v;
            break;
        }
        case 'a': case 'A': case 'e': case 'E': case 'f': case 'F': case 'g': case 'G': {
            if (!num_read(&num, r, width, 10, true)) return done;
            if (skip) break;
            void *p = (void *)(uintptr_t)sysv_va_gp(va);
            if (len == 4) _mm_storeu_si128(p, shim_double_to_ld(shim_parse_double(num.b, NULL)));
            else if (len == 5) *(double *)p = shim_parse_double(num.b, NULL);
            else *(float *)p = shim_parse_float(num.b, NULL);
            done++;
            break;
        }
        case 's': case '[': case 'c': {
            bool set[256];
            if (conv == '[') f = scan_set(f, set);
            else for (int i = 0; i < 256; i++) set[i] = conv == 'c' || !is_space(i);
            if (!width) width = conv == 'c' ? 1 : INT_MAX;
            char *p = skip ? NULL : (char *)(uintptr_t)sysv_va_gp(va);
            uint32_t *w = (uint32_t *)p;
            int n = 0;
            for (; n < width && (c = scan_get(r)) >= 0; n++) {
                if (!set[c]) { scan_unget(r, c); break; }
                if (len == 5) {  // UTF-8 to UTF-32
                    char b[4] = { (char)c };
                    uint32_t wc = 0;
                    for (size_t k = 1; utf8_decode(&wc, b, k) == (size_t)-2; k++) {
                        if ((c = scan_get(r)) < 0) return done ? done : -1;
                        b[k] = (char)c;
                    }
                    if (w) w[n] = wc;
                } else if (p) p[n] = (char)c;
            }
            if (!n) return done;
            if (skip) break;
            if (conv != 'c') { if (len == 5) w[n] = 0; else p[n] = 0; }
            done++;
            break;
        }
        default:
            LOGW("scanf: unknown conversion '%c'", conv);
            return done;
        }
    }
    return done;
}

static SYSV int sh_vsscanf(const char *s, const char *fmt, sysv_va *va) { return scan_format(&(scan_src){ .s = s }, fmt, va); }
SYSV int shv_sscanf(const char *s, const char *fmt, sysv_va *va) { return sh_vsscanf(s, fmt, va); }
SYSV int shv_fscanf(void *fp, const char *fmt, sysv_va *va) { return scan_format(&(scan_src){ .fp = fp }, fmt, va); }

// Defined in asm_sysv.S (variadic entry points)
extern void sh_printf(void), sh_fprintf(void), sh_sprintf(void), sh_snprintf(void), sh_sscanf(void),
    sh_fscanf(void), sh_syslog(void), sh_swprintf(void), sh___android_log_print(void);

const shim_entry shims_printf[] = {
    SHIM(printf), SHIM(fprintf), SHIM(sprintf), SHIM(snprintf), SHIM(vsnprintf), SHIM(vfprintf), SHIM(vasprintf),
    SHIM(__vsnprintf_chk), SHIM(__vsprintf_chk), SHIM(sscanf), SHIM(vsscanf), SHIM(fscanf), SHIM(syslog),
    SHIM(swprintf), SHIM(__android_log_print), SHIM(__android_log_vprint),
    { 0 }
};
