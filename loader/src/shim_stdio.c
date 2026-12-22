// stdio FILE* on top of our fd layer. bionic's stdin/stdout/stderr are &__sF[0..2] (152 bytes each).
#include "common.h"
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>

#define SF_SIZE 152
static uint8_t g_sF[3 * SF_SIZE];

#define SFILE_MAGIC 0x53464C45u
enum { RBUF_SIZE = 65536, PUSHBACK = 16 };
typedef struct {
    uint32_t magic;
    int fd;
    bool eof, err;
    char *rbuf; size_t rlen, rpos;  // read buffer; data starts at PUSHBACK, which leaves room for ungetc
    SRWLOCK lock;
} sfile;

int shim_open_fd(const char *path, int flags, int mode);
int64_t shim_fd_read(int fd, void *buf, size_t n);
int64_t shim_fd_write(int fd, const void *buf, size_t n);
int64_t shim_fd_lseek(int fd, int64_t off, int whence);

// Console streams are represented by a static sfile behind each __sF slot.
static sfile g_console[3] = {
    { SFILE_MAGIC, 0 }, { SFILE_MAGIC, 1 }, { SFILE_MAGIC, 2 },
};
static sfile *to_sfile(void *fp) {
    uint8_t *p = fp;
    if (p >= g_sF && p < g_sF + sizeof g_sF) return &g_console[(p - g_sF) / SF_SIZE];
    sfile *f = fp;
    if (!f || f->magic != SFILE_MAGIC) { LOGW("stdio: invalid FILE* %p", fp); return NULL; }
    return f;
}
void *stdio_stdout(void) { return g_sF + SF_SIZE; }

// Line buffering for the console so game output is logged per line.
static _Thread_local char t_line[2048];
static _Thread_local size_t t_linelen;
static void console_write(int fd, const char *s, size_t n) {
    for (size_t i = 0; i < n; i++) {
        if (s[i] == '\n' || t_linelen == sizeof t_line - 1) {
            shim_fd_write(fd, t_line, t_linelen);
            t_linelen = 0;
            if (s[i] == '\n') continue;
        }
        t_line[t_linelen++] = s[i];
    }
}

int stdio_write(void *fp, const char *s, size_t n) {
    sfile *f = to_sfile(fp);
    if (!f) return -1;
    if (f->fd <= 2) { console_write(f->fd, s, n); return (int)n; }
    if (f->rlen) {  // discard read-ahead before writing
        shim_fd_lseek(f->fd, -(int64_t)(f->rlen - f->rpos), 1);
        f->rlen = f->rpos = 0;
    }
    int64_t r = shim_fd_write(f->fd, s, n);
    if (r < 0) f->err = true;
    return (int)r;
}

static int fill(sfile *f) {
    if (!f->rbuf) f->rbuf = malloc(PUSHBACK + RBUF_SIZE);
    int64_t r = shim_fd_read(f->fd, f->rbuf + PUSHBACK, RBUF_SIZE);
    if (r <= 0) { if (r < 0) f->err = true; else f->eof = true; f->rlen = f->rpos = 0; return -1; }
    f->rlen = PUSHBACK + (size_t)r; f->rpos = PUSHBACK;
    return 0;
}
static int getch(sfile *f) {
    if (f->rpos >= f->rlen && fill(f) < 0) return -1;
    return (unsigned char)f->rbuf[f->rpos++];
}
static bool ungetch(sfile *f, int c) {
    if (!f->rlen) {
        if (!f->rbuf) f->rbuf = malloc(PUSHBACK + RBUF_SIZE);
        f->rlen = f->rpos = PUSHBACK;
    }
    if (c < 0 || !f->rpos) return false;
    f->rbuf[--f->rpos] = (char)c;
    f->eof = false;
    return true;
}
int stdio_getc(void *fp) { sfile *f = to_sfile(fp); return f ? getch(f) : -1; }
void stdio_ungetc(void *fp, int c) { sfile *f = to_sfile(fp); if (f) ungetch(f, c); }

static int parse_mode(const char *m) {
    int flags;
    switch (m[0]) {
    case 'r': flags = 0; break;
    case 'w': flags = 0x40 | 0x200 | 1; break;   // O_CREAT|O_TRUNC|O_WRONLY
    case 'a': flags = 0x40 | 0x400 | 1; break;   // O_CREAT|O_APPEND|O_WRONLY
    default: return -1;
    }
    if (strchr(m, '+')) flags = (flags & ~3) | 2;
    if (strchr(m, 'x')) flags |= 0x80;
    return flags;
}

static sfile *new_sfile(int fd) {
    sfile *f = calloc(1, sizeof *f);
    f->magic = SFILE_MAGIC;
    f->fd = fd;
    InitializeSRWLock(&f->lock);
    return f;
}

static int open_mode(const char *path, const char *mode) {
    int flags = parse_mode(mode);
    if (flags < 0) { SET_ERRNO(L_EINVAL); return -1; }
    int fd = shim_open_fd(path, flags, 0666);
    if (fd >= 0 && mode[0] == 'a') shim_fd_lseek(fd, 0, 2);  // for ftell and reading
    return fd;
}
static SYSV void *sh_fopen(const char *path, const char *mode) {
    int fd = open_mode(path, mode);
    LOGD("fopen(%s, %s) -> fd %d", path, mode, fd);
    return fd < 0 ? NULL : new_sfile(fd);
}
static SYSV void *sh_fdopen(int fd, const char *mode) { return new_sfile(fd); }
extern SYSV int sh_close_export(int fd);
static int close_fd(int fd);
static SYSV int sh_fclose(void *fp) {
    sfile *f = to_sfile(fp);
    if (!f) return -1;
    if (f->fd <= 2) return 0;
    int r = close_fd(f->fd);
    free(f->rbuf);
    f->magic = 0;
    free(f);
    return r;
}
static SYSV void *sh_freopen(const char *path, const char *mode, void *fp) {
    sfile *f = to_sfile(fp);
    if (!f) return NULL;
    if (!path) return fp;
    int fd = open_mode(path, mode);
    if (fd < 0) return NULL;
    if (f->fd > 2) close_fd(f->fd);
    f->fd = fd; f->eof = f->err = false; f->rlen = f->rpos = 0;
    return fp;
}

static SYSV size_t sh_fread(void *buf, size_t sz, size_t n, void *fp) {
    sfile *f = to_sfile(fp);
    if (!f || !sz || !n) return 0;
    size_t want = sz * n, got = 0;
    uint8_t *out = buf;
    while (got < want) {
        if (f->rpos < f->rlen) {
            size_t k = f->rlen - f->rpos < want - got ? f->rlen - f->rpos : want - got;
            memcpy(out + got, f->rbuf + f->rpos, k);
            f->rpos += k; got += k;
            continue;
        }
        if (want - got >= RBUF_SIZE) {  // large reads bypass the buffer
            int64_t r = shim_fd_read(f->fd, out + got, want - got);
            if (r <= 0) { if (r < 0) f->err = true; else f->eof = true; break; }
            got += (size_t)r;
            continue;
        }
        if (fill(f) < 0) break;
    }
    return got / sz;
}
static SYSV size_t sh_fwrite(const void *buf, size_t sz, size_t n, void *fp) {
    if (!sz || !n) return 0;
    int r = stdio_write(fp, buf, sz * n);
    return r < 0 ? 0 : (size_t)r / sz;
}
static SYSV char *sh_fgets(char *buf, int n, void *fp) {
    sfile *f = to_sfile(fp);
    if (!f || n <= 0) return NULL;
    int i = 0;
    while (i < n - 1) {
        int c = getch(f);
        if (c < 0) break;
        buf[i++] = (char)c;
        if (c == '\n') break;
    }
    if (!i) return NULL;
    buf[i] = 0;
    return buf;
}
static SYSV char *sh___fgets_chk(char *buf, int n, void *fp, size_t bl) { return sh_fgets(buf, n, fp); }
static SYSV int sh_fputs(const char *s, void *fp) { return stdio_write(fp, s, strlen(s)) < 0 ? -1 : 1; }
static SYSV int sh_puts(const char *s) {
    stdio_write(stdio_stdout(), s, strlen(s));
    stdio_write(stdio_stdout(), "\n", 1);
    return 1;
}
static SYSV int sh_fputc(int c, void *fp) { char ch = (char)c; return stdio_write(fp, &ch, 1) < 0 ? -1 : (unsigned char)c; }
static SYSV int sh_getc(void *fp) { return stdio_getc(fp); }
static SYSV int sh_ungetc(int c, void *fp) { sfile *f = to_sfile(fp); return f && ungetch(f, c) ? (unsigned char)c : -1; }

static SYSV int sh_fseeko(void *fp, int64_t off, int wh) {
    sfile *f = to_sfile(fp);
    if (!f) return -1;
    if (wh == 1) off -= (int64_t)(f->rlen - f->rpos);
    f->rlen = f->rpos = 0; f->eof = false;
    return shim_fd_lseek(f->fd, off, wh) < 0 ? -1 : 0;
}
static SYSV int sh_fseek(void *fp, int64_t off, int wh) { return sh_fseeko(fp, off, wh); }
static SYSV int64_t sh_ftello(void *fp) {
    sfile *f = to_sfile(fp);
    if (!f) return -1;
    int64_t p = shim_fd_lseek(f->fd, 0, 1);
    return p < 0 ? -1 : p - (int64_t)(f->rlen - f->rpos);
}
static SYSV int64_t sh_ftell(void *fp) { return sh_ftello(fp); }
static SYSV int sh_feof(void *fp) { sfile *f = to_sfile(fp); return f ? f->eof : 1; }
static SYSV int sh_ferror(void *fp) { sfile *f = to_sfile(fp); return f ? f->err : 1; }
static SYSV void sh_clearerr(void *fp) { sfile *f = to_sfile(fp); if (f) f->eof = f->err = false; }
static SYSV int sh_fflush(void *fp) { return 0; }
static SYSV int sh_fileno(void *fp) { sfile *f = to_sfile(fp); return f ? f->fd : -1; }
static SYSV int sh_setvbuf(void *fp, char *b, int mode, size_t n) { return 0; }
static SYSV void sh_setbuf(void *fp, char *b) {}
static SYSV void sh_flockfile(void *fp) { sfile *f = to_sfile(fp); if (f) AcquireSRWLockExclusive(&f->lock); }
static SYSV void sh_funlockfile(void *fp) { sfile *f = to_sfile(fp); if (f) ReleaseSRWLockExclusive(&f->lock); }
static SYSV int64_t sh_getline(char **line, size_t *cap, void *fp) {
    sfile *f = to_sfile(fp);
    if (!f) return -1;
    size_t n = 0;
    for (;;) {
        int c = getch(f);
        if (c < 0) break;
        if (!*line || n + 2 > *cap) {
            size_t nc = *cap ? *cap * 2 : 128;
            *line = shim_realloc(*line, nc);
            *cap = nc;
        }
        (*line)[n++] = (char)c;
        if (c == '\n') break;
    }
    if (!n) return -1;
    (*line)[n] = 0;
    return (int64_t)n;
}
const char *shim_strerror_str(int e);
static SYSV void sh_perror(const char *s) {
    log_msg(LOG_WARN, "perror", "%s: %s", s ? s : "", shim_strerror_str(*shim_errno_ptr()));
}
static SYSV void *sh_tmpfile(void) {
    static volatile long n;
    char p[128];
    snprintf(p, sizeof p, "/data/user/0/com.netease.g108na/cache/tmp%lu_%ld", GetCurrentProcessId(), InterlockedIncrement(&n));
    return sh_fopen(p, "w+");
}
static SYSV char *sh_tmpnam(char *buf) {
    static char sbuf[128];
    static volatile long n;
    char *b = buf ? buf : sbuf;
    snprintf(b, 128, "/data/user/0/com.netease.g108na/cache/tmpnam%ld", InterlockedIncrement(&n));
    return b;
}
// Wide stdio: rarely used; minimal versions.
static SYSV uint32_t sh_fputwc(uint32_t c, void *fp) { char b[4]; int n = w_to_utf8((wchar_t[]){ (wchar_t)c, 0 }, b, 4); stdio_write(fp, b, n); return c; }
static SYSV uint32_t sh_getwc(void *fp) { int c = sh_getc(fp); return c < 0 ? 0xFFFFFFFFu : (uint32_t)c; }
static SYSV uint32_t sh_ungetwc(uint32_t c, void *fp) { return sh_ungetc((int)c, fp) < 0 ? 0xFFFFFFFFu : c; }

// close() lives in shim_fs.c; reach it through the shim table.
static int close_fd(int fd) {
    typedef int (SYSV *close_t)(int);
    static close_t c;
    if (!c) c = (close_t)shim_lookup("close");
    return c(fd);
}

const shim_entry shims_stdio[] = {
    SHIM_AS(__sF, g_sF), SHIM(fopen), SHIM(fdopen), SHIM(fclose), SHIM(freopen), SHIM(fread), SHIM(fwrite),
    SHIM(fgets), SHIM(__fgets_chk), SHIM(fputs), SHIM(puts), SHIM(fputc), SHIM(getc), SHIM_AS(getc_unlocked, sh_getc),
    SHIM(ungetc), SHIM(fseek), SHIM(fseeko), SHIM(ftell), SHIM(ftello), SHIM(feof), SHIM(ferror), SHIM(clearerr),
    SHIM(fflush), SHIM(fileno), SHIM(setvbuf), SHIM(setbuf), SHIM(flockfile), SHIM(funlockfile), SHIM(getline),
    SHIM(perror), SHIM(tmpfile), SHIM(tmpnam), SHIM(fputwc), SHIM(getwc), SHIM(ungetwc),
    { 0 }
};
