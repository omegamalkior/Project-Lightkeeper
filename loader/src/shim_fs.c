// File descriptors, files, directories and stat on top of Win32, using Linux flag and struct layouts.
#include "common.h"
#include "perf.h"
#include "prefetch.h"
#include <windows.h>
#include <bcrypt.h>
#include <stdio.h>
#include <stdlib.h>

enum { L_O_WRONLY = 1, L_O_RDWR = 2, L_O_CREAT = 0x40, L_O_EXCL = 0x80, L_O_TRUNC = 0x200, L_O_APPEND = 0x400,
       L_O_NONBLOCK = 0x800, L_O_DIRECTORY = 0x10000, L_O_CLOEXEC = 0x80000 };
enum { L_S_IFMT = 0170000, L_S_IFDIR = 0040000, L_S_IFREG = 0100000, L_S_IFCHR = 0020000, L_S_IFIFO = 0010000 };
#define L_AT_FDCWD (-100)
enum { L_AT_REMOVEDIR = 0x200 };

// ---- fd table ----
enum { FD_FREE = 0, FD_FILE, FD_CONSOLE, FD_MEM, FD_PIPE, FD_RANDOM, FD_NULL, FD_EVENT, FD_EPOLL, FD_SOCKET };
// sockets live in shim_net.c (Winsock, loopback only); the fd table holds the SOCKET in h
int64_t net_fd_read(uintptr_t s, void *buf, size_t n, bool nonblock);
int64_t net_fd_write(uintptr_t s, const void *buf, size_t n, bool nonblock);
int net_fd_ready(uintptr_t s);  // poll bits: 1 POLLIN, 4 POLLOUT, 8 POLLERR, 0x10 POLLHUP
void net_fd_close(uintptr_t s);
int net_fd_ioctl(uintptr_t s, int req, uint64_t arg, int *flags);
#define L_O_NONBLOCK 04000
typedef struct {
    int type;
    HANDLE h;
    HANDLE at;                         // FD_FILE: second handle for pread/pwrite, opened when first needed
    int flags;
    char *mem; size_t memlen, mempos;  // FD_MEM (synthetic files)
    char path[512];                    // Android path, for diagnostics and *at() calls
    bool cow;                          // opened for writing but still reading the read-only dump copy
    int track;                         // FD_FILE: number of a big package (prefetch.c), 0 = none
    volatile int64_t counter;          // FD_EVENT
    struct ep_item *ep; int nep;       // FD_EPOLL interest list; h is an event that ends its wait
    SRWLOCK look;                      // held by the epoll_wait that goes through the list
    volatile LONG uses;                // counts reads, writes and other uses, for the epoll sets fd is in
} fdent;
typedef struct ep_item { int fd; uint32_t events; uint64_t data; uint32_t seen; LONG uses; int64_t when; } ep_item;
#define MAX_FDS 4096
static fdent g_fds[MAX_FDS];
static SRWLOCK g_fd_lock = SRWLOCK_INIT;

static void fd_init(void) {
    static bool done;
    if (done) return;
    done = true;
    for (int i = 0; i < 3; i++) g_fds[i].type = FD_CONSOLE;
}
static int fd_alloc(int type) {
    fd_init();
    AcquireSRWLockExclusive(&g_fd_lock);
    for (int i = 3; i < MAX_FDS; i++)
        if (g_fds[i].type == FD_FREE) {
            memset(&g_fds[i], 0, sizeof g_fds[i]);
            g_fds[i].type = type;
            ReleaseSRWLockExclusive(&g_fd_lock);
            return i;
        }
    ReleaseSRWLockExclusive(&g_fd_lock);
    SET_ERRNO(L_EMFILE);
    return -1;
}
static fdent *fd_get(int fd) {
    fd_init();
    if (fd < 0 || fd >= MAX_FDS || g_fds[fd].type == FD_FREE) { SET_ERRNO(L_EBADF); return NULL; }
    return &g_fds[fd];
}
enum { SHARE_ALL = FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE };
static void close_at(fdent *e) {
    HANDLE h = InterlockedExchangePointer(&e->at, NULL);
    if (h) CloseHandle(h);
}
// Copy-on-write: a dump file opened for writing is read in place; it is copied to the writable layer
// only on the first real write (the game opens multi-GB packages O_RDWR and never writes to them).
static bool cow_materialize(fdent *e) {
    if (!e->cow) return true;
    LARGE_INTEGER zero = { 0 }, pos;
    SetFilePointerEx(e->h, zero, &pos, FILE_CURRENT);
    wchar_t w[2048];
    if (!vfs_translate_write(e->path, w, 2048, true)) { SET_ERRNO(L_EIO); return false; }
    HANDLE h = CreateFileW(w, GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL,
                           OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE) { SET_ERRNO(errno_from_win32(GetLastError())); return false; }
    CloseHandle(e->h);
    e->h = h;
    e->cow = false;
    e->track = 0;  // now the copy in the writable layer
    close_at(e);
    SetFilePointerEx(h, pos, NULL, FILE_BEGIN);
    LOGI("copy-on-write: %s copied to the writable layer", e->path);
    return true;
}

// For mmap(PROT_WRITE, MAP_SHARED): writable mappings need the file in the writable layer first.
HANDLE fd_to_handle_for_write(int fd) {
    fdent *e = fd_get(fd);
    if (!e || e->type != FD_FILE) return INVALID_HANDLE_VALUE;
    return cow_materialize(e) ? e->h : INVALID_HANDLE_VALUE;
}
HANDLE fd_to_handle(int fd) {
    fdent *e = fd_get(fd);
    return (e && (e->type == FD_FILE || e->type == FD_PIPE)) ? e->h : INVALID_HANDLE_VALUE;
}
const char *fd_path(int fd) { fdent *e = fd_get(fd); return e ? e->path : NULL; }

int errno_from_win32(unsigned long e) {
    switch (e) {
    case ERROR_FILE_NOT_FOUND: case ERROR_PATH_NOT_FOUND: case ERROR_INVALID_NAME: case ERROR_BAD_PATHNAME: return L_ENOENT;
    case ERROR_ACCESS_DENIED: case ERROR_SHARING_VIOLATION: case ERROR_LOCK_VIOLATION: return L_EACCES;
    case ERROR_FILE_EXISTS: case ERROR_ALREADY_EXISTS: return L_EEXIST;
    case ERROR_DIR_NOT_EMPTY: return L_ENOTEMPTY;
    case ERROR_DIRECTORY: return L_ENOTDIR;
    case ERROR_NOT_ENOUGH_MEMORY: case ERROR_OUTOFMEMORY: return L_ENOMEM;
    case ERROR_DISK_FULL: case ERROR_HANDLE_DISK_FULL: return L_ENOSPC;
    case ERROR_INVALID_HANDLE: return L_EBADF;
    case ERROR_NEGATIVE_SEEK: return L_EINVAL;
    default: return L_EIO;
    }
}

// Resolves "dirfd + relative path" into an Android path.
static void at_path(int dirfd, const char *path, char *out, size_t n) {
    if (path[0] == '/' || dirfd == L_AT_FDCWD) { snprintf(out, n, "%s", path); return; }
    const char *base = fd_path(dirfd);
    snprintf(out, n, "%s/%s", base ? base : "", path);
}

static int64_t filetime_to_unix_ns(FILETIME ft, int64_t *sec) {
    int64_t t = ((int64_t)ft.dwHighDateTime << 32 | ft.dwLowDateTime) - 116444736000000000LL;  // 100 ns since 1970
    *sec = t / 10000000;
    return (t % 10000000) * 100;
}

// bionic x86_64 struct stat (144 bytes)
typedef struct {
    uint64_t st_dev, st_ino, st_nlink;
    uint32_t st_mode, st_uid, st_gid, pad0;
    uint64_t st_rdev;
    int64_t st_size, st_blksize, st_blocks;
    int64_t st_atime_, st_atime_nsec, st_mtime_, st_mtime_nsec, st_ctime_, st_ctime_nsec;
    int64_t reserved[3];
} l_stat;
_Static_assert(sizeof(l_stat) == 144, "bionic struct stat is 144 bytes");

static void fill_stat(l_stat *st, DWORD attrs, uint64_t size, FILETIME at, FILETIME mt, FILETIME ct, uint64_t ino) {
    memset(st, 0, sizeof *st);
    st->st_dev = 0x803;
    st->st_ino = ino;
    st->st_nlink = 1;
    st->st_mode = (attrs & FILE_ATTRIBUTE_DIRECTORY) ? (L_S_IFDIR | 0771) : (L_S_IFREG | 0660);
    st->st_uid = st->st_gid = 10050;
    st->st_size = (attrs & FILE_ATTRIBUTE_DIRECTORY) ? 4096 : (int64_t)size;
    st->st_blksize = 4096;
    st->st_blocks = (st->st_size + 511) / 512;
    st->st_atime_nsec = filetime_to_unix_ns(at, &st->st_atime_);
    st->st_mtime_nsec = filetime_to_unix_ns(mt, &st->st_mtime_);
    st->st_ctime_nsec = filetime_to_unix_ns(ct, &st->st_ctime_);
}

static int stat_path_(const char *path, l_stat *st) {
    size_t slen;
    char *syn = vfs_synthetic(path, &slen);
    if (syn) {
        free(syn);
        FILETIME z = { 0 };
        fill_stat(st, 0, slen, z, z, z, 1);
        st->st_mode = L_S_IFREG | 0444;
        return 0;
    }
    wchar_t w[2048];
    if (!vfs_translate(path, w, 2048)) { SET_ERRNO(L_ENOENT); return -1; }
    WIN32_FILE_ATTRIBUTE_DATA d;
    if (!GetFileAttributesExW(w, GetFileExInfoStandard, &d)) {
        SET_ERRNO(errno_from_win32(GetLastError()));
        LOGD("stat(%s) failed", path);
        return -1;
    }
    uint64_t ino = 0;
    for (const wchar_t *p = w; *p; p++) ino = ino * 31 + *p;
    fill_stat(st, d.dwFileAttributes, (uint64_t)d.nFileSizeHigh << 32 | d.nFileSizeLow, d.ftLastAccessTime,
              d.ftLastWriteTime, d.ftCreationTime, ino);
    return 0;
}

static int stat_path(const char *path, l_stat *st) {
    int64_t t = perf_start();
    int r = stat_path_(path, st);
    perf_end(PERF_STAT, t, 0);
    return r;
}

// ---- open/close/read/write ----
static int do_open_(const char *path, int flags, int mode) {
    // Device nodes
    int dev = !strcmp(path, "/dev/urandom") || !strcmp(path, "/dev/random") ? FD_RANDOM :
              !strcmp(path, "/dev/null") || !strcmp(path, "/dev/zero") ? FD_NULL : 0;
    if (dev) {
        int fd = fd_alloc(dev);
        if (fd >= 0) snprintf(g_fds[fd].path, sizeof g_fds[fd].path, "%s", path);
        LOGD("open(%s) -> device fd %d", path, fd);
        return fd;
    }
    size_t slen;
    char *syn = vfs_synthetic(path, &slen);
    if (syn) {
        int fd = fd_alloc(FD_MEM);
        if (fd < 0) { free(syn); return -1; }
        g_fds[fd].mem = syn; g_fds[fd].memlen = slen;
        snprintf(g_fds[fd].path, sizeof g_fds[fd].path, "%s", path);
        LOGD("open(%s) -> synthetic fd %d", path, fd);
        return fd;
    }
    wchar_t w[2048];
    int acc = flags & 3;
    bool writing = acc != 0 || (flags & (L_O_CREAT | L_O_TRUNC));
    bool cow = false;
    if (writing && !(flags & L_O_TRUNC)) {
        // existing file only in the dump: read it in place until the first write
        wchar_t r[2048];
        if (!vfs_translate_write(path, w, 2048, false) || !vfs_translate(path, r, 2048)) { SET_ERRNO(L_ENOENT); return -1; }
        DWORD ra = GetFileAttributesW(r);
        if (wcscmp(r, w) && ra != INVALID_FILE_ATTRIBUTES && !(ra & FILE_ATTRIBUTE_DIRECTORY)) {
            if ((flags & L_O_CREAT) && (flags & L_O_EXCL)) { SET_ERRNO(L_EEXIST); return -1; }
            wcscpy(w, r);
            cow = true;
        }
    } else {
        bool ok = writing ? vfs_translate_write(path, w, 2048, false) : vfs_translate(path, w, 2048);
        if (!ok) { SET_ERRNO(L_ENOENT); return -1; }
    }
    DWORD access = acc == 0 ? GENERIC_READ : acc == L_O_WRONLY ? GENERIC_WRITE : (GENERIC_READ | GENERIC_WRITE);
    if (cow) { access = GENERIC_READ; flags &= ~(L_O_CREAT); }
    DWORD disp;
    if ((flags & L_O_CREAT) && (flags & L_O_EXCL)) disp = CREATE_NEW;
    else if ((flags & L_O_CREAT) && (flags & L_O_TRUNC)) disp = CREATE_ALWAYS;
    else if (flags & L_O_CREAT) disp = OPEN_ALWAYS;
    else if (flags & L_O_TRUNC) disp = TRUNCATE_EXISTING;
    else disp = OPEN_EXISTING;
    DWORD attrs = GetFileAttributesW(w);
    bool exists = attrs != INVALID_FILE_ATTRIBUTES, dir = exists && (attrs & FILE_ATTRIBUTE_DIRECTORY);
    if (dir && writing) { SET_ERRNO(L_EISDIR); return -1; }
    if (exists && !dir && (flags & L_O_DIRECTORY)) { SET_ERRNO(L_ENOTDIR); return -1; }
    DWORD fl = FILE_ATTRIBUTE_NORMAL;
    if (dir || (flags & L_O_DIRECTORY)) {
        fl = FILE_FLAG_BACKUP_SEMANTICS;  // directory handle (used as dirfd)
        access = GENERIC_READ;
        disp = OPEN_EXISTING;
    }
    HANDLE h = CreateFileW(w, access, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL, disp, fl, NULL);
    if (h == INVALID_HANDLE_VALUE) {
        SET_ERRNO(errno_from_win32(GetLastError()));
        LOGD("open(%s, %#x) failed: errno %d", path, flags, *shim_errno_ptr());
        return -1;
    }
    int fd = fd_alloc(FD_FILE);
    if (fd < 0) { CloseHandle(h); return -1; }
    g_fds[fd].h = h;
    g_fds[fd].flags = flags;
    g_fds[fd].cow = cow;
    if (!dir && (acc == 0 || cow)) g_fds[fd].track = prefetch_track(w, h);
    snprintf(g_fds[fd].path, sizeof g_fds[fd].path, "%s", path);
    LOGD("open(%s, %#x) -> fd %d%s", path, flags, fd, cow ? " (copy-on-write)" : "");
    return fd;
}

static int do_open(const char *path, int flags, int mode) {
    int64_t t = perf_start();
    int fd = do_open_(path, flags, mode);
    perf_end(PERF_OPEN, t, 0);
    return fd;
}

int shim_open_fd(const char *path, int flags, int mode) { return do_open(path, flags, mode); }

// open/openat take an optional variadic mode: in SysV it arrives in the next register, so a fixed
// parameter reads it correctly.
static SYSV int sh_open(const char *path, int flags, int mode) { return do_open(path, flags, mode); }
static SYSV int sh___open_2(const char *path, int flags) { return do_open(path, flags, 0); }
static SYSV int sh_openat(int dirfd, const char *path, int flags, int mode) {
    char p[2048];
    at_path(dirfd, path, p, sizeof p);
    return do_open(p, flags, mode);
}

static void epoll_forget(int fd);
static void epoll_wake(int fd);
static SYSV int sh_close(int fd) {
    fdent *e = fd_get(fd);
    if (!e) return -1;
    if (e->type == FD_CONSOLE) return 0;
    if (e->type == FD_FILE || e->type == FD_PIPE) CloseHandle(e->h);
    close_at(e);
    if (e->type == FD_MEM) free(e->mem);
    if (e->type == FD_SOCKET) { LOGD("close(socket fd %d)", fd); net_fd_close((uintptr_t)e->h); }
    epoll_forget(fd);  // as on Linux, a closed fd leaves every epoll interest list
    AcquireSRWLockExclusive(&g_fd_lock);
    e->type = FD_FREE;
    ReleaseSRWLockExclusive(&g_fd_lock);
    return 0;
}

int64_t shim_fd_read(int fd, void *buf, size_t n) {
    fdent *e = fd_get(fd);
    if (!e) return -1;
    if (e->type == FD_CONSOLE) return 0;  // stdin: EOF
    if (e->type == FD_RANDOM) {
        BCryptGenRandom(NULL, buf, (ULONG)n, BCRYPT_USE_SYSTEM_PREFERRED_RNG);
        return (int64_t)n;
    }
    if (e->type == FD_NULL) {
        if (!strcmp(e->path, "/dev/zero")) { memset(buf, 0, n); return (int64_t)n; }
        return 0;
    }
    if (e->type == FD_EVENT) {
        if (n < 8) { SET_ERRNO(L_EINVAL); return -1; }
        for (;;) {
            int64_t v = e->counter;
            if (v > 0) {
                int64_t take = (e->flags & 1 /* EFD_SEMAPHORE */) ? 1 : v;
                if (InterlockedCompareExchange64(&e->counter, v - take, v) == v) { memcpy(buf, &take, 8); return 8; }
                continue;
            }
            if (e->flags & L_O_NONBLOCK) { SET_ERRNO(L_EAGAIN); return -1; }
            int64_t zero = 0;
            WaitOnAddress(&e->counter, &zero, 8, INFINITE);
        }
    }
    if (e->type == FD_EPOLL) { SET_ERRNO(L_EINVAL); return -1; }
    if (e->type == FD_SOCKET) { InterlockedIncrement(&e->uses); return net_fd_read((uintptr_t)e->h, buf, n, (e->flags & L_O_NONBLOCK) != 0); }
    if (e->type == FD_MEM) {
        size_t k = e->memlen - e->mempos < n ? e->memlen - e->mempos : n;
        memcpy(buf, e->mem + e->mempos, k);
        e->mempos += k;
        return (int64_t)k;
    }
    if (e->type == FD_FILE && (e->flags & 3) == L_O_WRONLY) { SET_ERRNO(L_EBADF); return -1; }
    DWORD got = 0;
    int64_t t = perf_start();
    if (e->track) {
        LARGE_INTEGER zero = { 0 }, pos;
        if (SetFilePointerEx(e->h, zero, &pos, FILE_CURRENT)) prefetch_before(e->track, pos.QuadPart, n);
    }
    BOOL ok = ReadFile(e->h, buf, (DWORD)(n > 0x7fffffff ? 0x7fffffff : n), &got, NULL);
    perf_end(PERF_READ, t, got);
    if (ok && got && e->track) {
        LARGE_INTEGER zero = { 0 }, pos;
        if (SetFilePointerEx(e->h, zero, &pos, FILE_CURRENT)) prefetch_used(e->track, pos.QuadPart - got, got);
    }
    if (!ok) {
        DWORD err = GetLastError();
        if (err == ERROR_BROKEN_PIPE) return 0;
        SET_ERRNO(err == ERROR_INVALID_FUNCTION ? L_EISDIR : errno_from_win32(err));
        return -1;
    }
    return got;
}
int64_t shim_fd_write(int fd, const void *buf, size_t n) {
    fdent *e = fd_get(fd);
    if (!e) return -1;
    if (e->type == FD_CONSOLE) {
        if (n) log_msg(fd == 2 ? LOG_WARN : LOG_INFO, fd == 2 ? "stderr" : "stdout", "%.*s", (int)n, (const char *)buf);
        return (int64_t)n;
    }
    if (e->type == FD_RANDOM || e->type == FD_NULL) return (int64_t)n;
    if (e->type == FD_EVENT) {
        if (n < 8) { SET_ERRNO(L_EINVAL); return -1; }
        int64_t add;
        memcpy(&add, buf, 8);
        InterlockedAdd64(&e->counter, add);
        WakeByAddressAll((void *)&e->counter);
        InterlockedIncrement(&e->uses);
        epoll_wake(fd);
        return 8;
    }
    if (e->type == FD_MEM || e->type == FD_EPOLL) { SET_ERRNO(L_EBADF); return -1; }
    if (e->type == FD_SOCKET) { InterlockedIncrement(&e->uses); return net_fd_write((uintptr_t)e->h, buf, n, (e->flags & L_O_NONBLOCK) != 0); }
    if (!cow_materialize(e)) return -1;
    if (e->type == FD_FILE && !(e->flags & 3)) { SET_ERRNO(L_EBADF); return -1; }
    if (e->flags & L_O_APPEND) { LARGE_INTEGER z = { 0 }; SetFilePointerEx(e->h, z, NULL, FILE_END); }
    DWORD put = 0;
    if (!WriteFile(e->h, buf, (DWORD)(n > 0x7fffffff ? 0x7fffffff : n), &put, NULL)) {
        SET_ERRNO(errno_from_win32(GetLastError()));
        return -1;
    }
    return put;
}
static SYSV int64_t sh_read(int fd, void *b, size_t n) { return shim_fd_read(fd, b, n); }
static SYSV int64_t sh___read_chk(int fd, void *b, size_t n, size_t bl) { return shim_fd_read(fd, b, n); }
static SYSV int64_t sh_write(int fd, const void *b, size_t n) { return shim_fd_write(fd, b, n); }

typedef struct { void *base; size_t len; } l_iovec;
static SYSV int64_t sh_readv(int fd, const l_iovec *iov, int cnt) {
    int64_t total = 0;
    for (int i = 0; i < cnt; i++) {
        int64_t r = shim_fd_read(fd, iov[i].base, iov[i].len);
        if (r < 0) return total ? total : r;
        total += r;
        if ((size_t)r < iov[i].len) break;
    }
    return total;
}
static SYSV int64_t sh_writev(int fd, const l_iovec *iov, int cnt) {
    int64_t total = 0;
    for (int i = 0; i < cnt; i++) {
        int64_t r = shim_fd_write(fd, iov[i].base, iov[i].len);
        if (r < 0) return total ? total : r;
        total += r;
    }
    return total;
}

int64_t shim_fd_lseek(int fd, int64_t off, int whence) {
    fdent *e = fd_get(fd);
    if (!e) return -1;
    if (whence < 0 || whence > 2) { SET_ERRNO(L_EINVAL); return -1; }
    if (e->type == FD_MEM) {
        int64_t base = whence == 0 ? 0 : whence == 1 ? (int64_t)e->mempos : (int64_t)e->memlen;
        if (base + off < 0) { SET_ERRNO(L_EINVAL); return -1; }
        e->mempos = (size_t)(base + off);
        if (e->mempos > e->memlen) e->mempos = e->memlen;
        return (int64_t)e->mempos;
    }
    if (e->type != FD_FILE) { SET_ERRNO(L_ESPIPE); return -1; }
    LARGE_INTEGER d, r;
    d.QuadPart = off;
    if (!SetFilePointerEx(e->h, d, &r, whence == 0 ? FILE_BEGIN : whence == 1 ? FILE_CURRENT : FILE_END)) {
        SET_ERRNO(L_EINVAL);
        return -1;
    }
    return r.QuadPart;
}
static SYSV int64_t sh_lseek(int fd, int64_t off, int wh) { return shim_fd_lseek(fd, off, wh); }
static SYSV int64_t sh_lseek64(int fd, int64_t off, int wh) { return shim_fd_lseek(fd, off, wh); }

// pread and pwrite. Through the normal handle Windows would move the file position that read and write use, and let
// threads wait for each other, so they have a second one.
static HANDLE handle_at(fdent *e) {
    if (e->at) return e->at;
    DWORD access = e->cow || !(e->flags & 3) ? GENERIC_READ : (e->flags & 3) == L_O_WRONLY ? GENERIC_WRITE : GENERIC_READ | GENERIC_WRITE;
    HANDLE h = ReOpenFile(e->h, access, SHARE_ALL, FILE_FLAG_OVERLAPPED);
    if (h == INVALID_HANDLE_VALUE) return e->h;  // deleted while open
    HANDLE other = InterlockedCompareExchangePointer(&e->at, h, NULL);
    if (!other) return h;
    CloseHandle(h);  // another thread was faster
    return other;
}
static int64_t io_at(fdent *e, void *buf, size_t n, int64_t off, bool write) {
    static SRWLOCK pos_lock = SRWLOCK_INIT;
    if (off < 0) { SET_ERRNO(L_EINVAL); return -1; }
    int64_t t = perf_start();
    if (!write) prefetch_before(e->track, off, n);
    HANDLE h = handle_at(e);
    OVERLAPPED ov = { .Offset = (DWORD)off, .OffsetHigh = (DWORD)(off >> 32), .hEvent = CreateEventW(NULL, TRUE, FALSE, NULL) };
    DWORD len = (DWORD)(n > 0x7fffffff ? 0x7fffffff : n), done = 0;
    LARGE_INTEGER pos = { 0 };
    if (h == e->h) { AcquireSRWLockExclusive(&pos_lock); SetFilePointerEx(h, pos, &pos, FILE_CURRENT); }
    BOOL ok = write ? WriteFile(h, buf, len, NULL, &ov) : ReadFile(h, buf, len, NULL, &ov);
    if (ok || GetLastError() == ERROR_IO_PENDING) ok = GetOverlappedResult(h, &ov, &done, TRUE);
    DWORD err = ok ? 0 : GetLastError();
    if (h == e->h) { SetFilePointerEx(h, pos, NULL, FILE_BEGIN); ReleaseSRWLockExclusive(&pos_lock); }
    CloseHandle(ov.hEvent);
    if (!write) perf_end(PERF_READ, t, done);
    if (!write && ok) prefetch_used(e->track, off, done);
    if (!ok && err != ERROR_HANDLE_EOF) { SET_ERRNO(errno_from_win32(err)); return -1; }
    return done;
}
static SYSV int64_t sh_pread(int fd, void *buf, size_t n, int64_t off) {
    fdent *e = fd_get(fd);
    if (!e) return -1;
    if (e->type == FD_MEM) {
        if ((size_t)off >= e->memlen) return 0;
        size_t k = e->memlen - (size_t)off < n ? e->memlen - (size_t)off : n;
        memcpy(buf, e->mem + off, k);
        return (int64_t)k;
    }
    if (e->type != FD_FILE) { SET_ERRNO(L_ESPIPE); return -1; }
    if ((e->flags & 3) == L_O_WRONLY) { SET_ERRNO(L_EBADF); return -1; }
    return io_at(e, buf, n, off, false);
}
static SYSV int64_t sh_pwrite(int fd, const void *buf, size_t n, int64_t off) {
    fdent *e = fd_get(fd);
    if (!e || e->type != FD_FILE || !(e->flags & 3)) { SET_ERRNO(L_EBADF); return -1; }
    if (!cow_materialize(e)) return -1;
    return io_at(e, (void *)buf, n, off, true);
}

static SYSV int sh_fstat(int fd, l_stat *st) {
    fdent *e = fd_get(fd);
    if (!e) return -1;
    FILETIME z = { 0 };
    if (e->type == FD_CONSOLE) { fill_stat(st, 0, 0, z, z, z, fd); st->st_mode = L_S_IFCHR | 0620; return 0; }
    if (e->type == FD_MEM) { fill_stat(st, 0, e->memlen, z, z, z, fd); st->st_mode = L_S_IFREG | 0444; return 0; }
    if (e->type == FD_PIPE) { fill_stat(st, 0, 0, z, z, z, fd); st->st_mode = L_S_IFIFO | 0600; return 0; }
    BY_HANDLE_FILE_INFORMATION bi;
    if (!GetFileInformationByHandle(e->h, &bi)) { SET_ERRNO(errno_from_win32(GetLastError())); return -1; }
    fill_stat(st, bi.dwFileAttributes, (uint64_t)bi.nFileSizeHigh << 32 | bi.nFileSizeLow, bi.ftLastAccessTime,
              bi.ftLastWriteTime, bi.ftCreationTime, (uint64_t)bi.nFileIndexHigh << 32 | bi.nFileIndexLow);
    return 0;
}
static SYSV int sh_stat(const char *p, l_stat *st) { return stat_path(p, st); }
static SYSV int sh_lstat(const char *p, l_stat *st) { return stat_path(p, st); }
static SYSV int sh_fstatat(int dirfd, const char *path, l_stat *st, int flags) {
    if (!path[0] && (flags & 0x1000 /* AT_EMPTY_PATH */)) return sh_fstat(dirfd, st);
    char p[2048];
    at_path(dirfd, path, p, sizeof p);
    return stat_path(p, st);
}
static SYSV int sh_access(const char *path, int mode) {
    l_stat st;
    int r = stat_path(path, &st);
    LOGD("access(%s, %d) = %d", path, mode, r);
    return r;
}

static SYSV int sh_ftruncate(int fd, int64_t len) {
    fdent *e = fd_get(fd);
    if (!e || e->type != FD_FILE) { SET_ERRNO(L_EBADF); return -1; }
    if (len < 0 || !(e->flags & 3)) { SET_ERRNO(L_EINVAL); return -1; }
    if (!cow_materialize(e)) return -1;
    FILE_END_OF_FILE_INFO info;
    info.EndOfFile.QuadPart = len;
    if (!SetFileInformationByHandle(e->h, FileEndOfFileInfo, &info, sizeof info)) { SET_ERRNO(errno_from_win32(GetLastError())); return -1; }
    return 0;
}
// Makes the file at least off + len bytes long. Returns the error instead of setting errno.
static SYSV int sh_posix_fallocate(int fd, int64_t off, int64_t len) {
    fdent *e = fd_get(fd);
    LARGE_INTEGER size;
    if (!e || e->type != FD_FILE || !(e->flags & 3) || !GetFileSizeEx(e->h, &size)) return L_EBADF;
    if (off < 0 || len <= 0) return L_EINVAL;
    int saved = *shim_errno_ptr(), err = off + len > size.QuadPart && sh_ftruncate(fd, off + len) ? *shim_errno_ptr() : 0;
    SET_ERRNO(saved);
    return err;
}
static SYSV int sh_truncate(const char *path, int64_t len) {
    int fd = do_open(path, L_O_WRONLY, 0);
    if (fd < 0) return -1;
    int r = sh_ftruncate(fd, len);
    sh_close(fd);
    return r;
}
static SYSV int sh_fsync(int fd) { fdent *e = fd_get(fd); if (e && e->type == FD_FILE) FlushFileBuffers(e->h); return e ? 0 : -1; }
static SYSV int sh_fdatasync(int fd) { return sh_fsync(fd); }

static int fd_copy(const fdent *e, int newfd) {
    fdent *to = &g_fds[newfd];
    *to = *e;
    to->at = NULL;
    if (e->type == FD_FILE || e->type == FD_PIPE)
        DuplicateHandle(GetCurrentProcess(), e->h, GetCurrentProcess(), &to->h, 0, FALSE, DUPLICATE_SAME_ACCESS);
    if (e->type == FD_MEM) { to->mem = malloc(e->memlen + 1); memcpy(to->mem, e->mem, e->memlen); }
    return newfd;
}
static SYSV int sh_dup(int fd) {
    fdent *e = fd_get(fd);
    if (!e) return -1;
    int n = fd_alloc(e->type);
    return n < 0 ? -1 : fd_copy(e, n);
}
static SYSV int sh_dup3(int fd, int newfd, int flags) {
    fdent *e = fd_get(fd);
    if (!e || newfd < 0 || newfd >= MAX_FDS) { SET_ERRNO(L_EBADF); return -1; }
    if (g_fds[newfd].type != FD_FREE) sh_close(newfd);
    return fd_copy(e, newfd);
}
static SYSV int sh_fcntl(int fd, int cmd, uint64_t arg) {
    fdent *e = fd_get(fd);
    if (!e) return -1;
    switch (cmd) {
    case 0: case 1030: { int n = sh_dup(fd); return n; }  // F_DUPFD, F_DUPFD_CLOEXEC
    case 1: return 0;                                     // F_GETFD
    case 2: return 0;                                     // F_SETFD
    case 3: return e->flags;                              // F_GETFL
    case 4: e->flags = (e->flags & 3) | ((int)arg & ~3); return 0;  // F_SETFL
    default: return 0;                                    // locks etc.: pretend success
    }
}
static SYSV int sh_flock(int fd, int op) { return 0; }
static SYSV int sh_posix_fadvise(int fd, int64_t o, int64_t l, int a) { return 0; }
static SYSV int sh_isatty(int fd) { SET_ERRNO(25 /* ENOTTY */); return 0; }
static SYSV int sh_ioctl(int fd, int req, uint64_t arg) {
    fdent *e = fd_get(fd);
    if (!e) return -1;
    if (e->type == FD_SOCKET) {
        int r = net_fd_ioctl((uintptr_t)e->h, req, arg, &e->flags);
        LOGD("ioctl(socket fd %d, 0x%x) = %d", fd, req, r);
        return r;
    }
    SET_ERRNO(25);  // ENOTTY
    return -1;
}
// for shim_net.c
int shim_fd_new_socket(uintptr_t s, int flags) {
    int fd = fd_alloc(FD_SOCKET);
    if (fd < 0) return -1;
    g_fds[fd].h = (HANDLE)s;
    g_fds[fd].flags = flags;
    snprintf(g_fds[fd].path, sizeof g_fds[fd].path, "socket");
    return fd;
}
// The SOCKET behind fd, or (uintptr_t)-1 with ENOTSOCK/EBADF set. *flags gets the fd's O_* flags.
uintptr_t shim_fd_socket(int fd, int *flags) {
    fdent *e = fd_get(fd);
    if (!e) return (uintptr_t)-1;
    if (e->type != FD_SOCKET) { SET_ERRNO(88 /* ENOTSOCK */); return (uintptr_t)-1; }
    if (flags) *flags = e->flags;
    InterlockedIncrement(&e->uses);
    return (uintptr_t)e->h;
}
// poll bits for any fd: sockets ask Winsock, everything else uses the readiness rules below
int shim_fd_readable(int fd);
int shim_fd_poll_bits(int fd) {
    fdent *e = fd_get(fd);
    if (!e) return 0x20;  // POLLNVAL
    if (e->type == FD_SOCKET) return net_fd_ready((uintptr_t)e->h);
    int r = shim_fd_readable(fd);
    return (r > 0 ? 1 : 0) | 4;  // writes never block on non-sockets
}

static SYSV int sh_pipe2(int fds[2], int flags) {
    HANDLE r, w;
    if (!CreatePipe(&r, &w, NULL, 1 << 16)) { SET_ERRNO(L_EMFILE); return -1; }
    int a = fd_alloc(FD_PIPE), b = fd_alloc(FD_PIPE);
    g_fds[a].h = r; g_fds[b].h = w;
    fds[0] = a; fds[1] = b;
    return 0;
}
static SYSV int sh_pipe(int fds[2]) { return sh_pipe2(fds, 0); }

// Readiness for poll()/ALooper: 1 readable, 0 not yet, -1 bad fd.
int shim_fd_readable(int fd) {
    fdent *e = fd_get(fd);
    if (!e) return -1;
    if (e->type == FD_PIPE) {
        DWORD avail = 0;
        if (!PeekNamedPipe(e->h, NULL, 0, NULL, &avail, NULL)) return 1;  // broken pipe: read returns EOF
        return avail > 0;
    }
    if (e->type == FD_CONSOLE) return 0;
    if (e->type == FD_EVENT) return e->counter > 0;
    if (e->type == FD_EPOLL) return 0;
    if (e->type == FD_SOCKET) return (net_fd_ready((uintptr_t)e->h) & (1 | 8 | 0x10)) ? 1 : 0;
    return 1;  // regular files, devices, synthetic files never block
}

// ---- eventfd / epoll / poll over the readiness above (sockets do not exist: networking is off) ----
static SYSV int sh_eventfd(unsigned initval, int flags) {
    int fd = fd_alloc(FD_EVENT);
    if (fd < 0) return -1;
    g_fds[fd].counter = initval;
    g_fds[fd].flags = flags & (1 | L_O_NONBLOCK);
    snprintf(g_fds[fd].path, sizeof g_fds[fd].path, "eventfd");
    return fd;
}
int shim_eventfd_create(unsigned init, int flags) { return sh_eventfd(init, flags); }
static SYSV int sh_eventfd_read(int fd, uint64_t *v) { return shim_fd_read(fd, v, 8) == 8 ? 0 : -1; }
static SYSV int sh_eventfd_write(int fd, uint64_t v) { return shim_fd_write(fd, &v, 8) == 8 ? 0 : -1; }
static SRWLOCK g_ep_lock = SRWLOCK_INIT;
static int g_epolls[64], g_nepolls;  // the open epoll sets
static SYSV int sh_epoll_create1(int flags) {
    int fd = fd_alloc(FD_EPOLL);
    if (fd < 0) return -1;
    snprintf(g_fds[fd].path, sizeof g_fds[fd].path, "epoll");
    AcquireSRWLockExclusive(&g_ep_lock);
    bool ok = g_nepolls < (int)_countof(g_epolls) && (g_fds[fd].h = CreateEventW(NULL, FALSE, FALSE, NULL));
    if (ok) g_epolls[g_nepolls++] = fd;
    ReleaseSRWLockExclusive(&g_ep_lock);
    if (ok) return fd;
    LOGE("epoll_create: %d sets are open already", g_nepolls);
    g_fds[fd].type = FD_FREE;
    SET_ERRNO(L_EMFILE);
    return -1;
}
static SYSV int sh_epoll_create(int size) { return sh_epoll_create1(0); }
#pragma pack(push, 1)
typedef struct { uint32_t events; uint64_t data; } l_epoll_event;  // packed on x86_64
#pragma pack(pop)
#define L_EPOLLET 0x80000000u
static SYSV int sh_epoll_ctl(int epfd, int op, int fd, l_epoll_event *ev) {
    fdent *e = fd_get(epfd);
    if (!e || e->type != FD_EPOLL || !fd_get(fd)) { SET_ERRNO(L_EBADF); return -1; }
    AcquireSRWLockExclusive(&g_ep_lock);
    int i = 0;
    for (; i < e->nep; i++) if (e->ep[i].fd == fd) break;
    int rc = 0;
    if (op == 1) {  // EPOLL_CTL_ADD
        if (i < e->nep) { SET_ERRNO(L_EEXIST); rc = -1; }
        else {
            e->ep = realloc(e->ep, (size_t)(e->nep + 1) * sizeof *e->ep);
            e->ep[e->nep++] = (ep_item){ .fd = fd, .events = ev->events, .data = ev->data };
        }
    } else if (op == 2) {  // EPOLL_CTL_DEL
        if (i < e->nep) e->ep[i] = e->ep[--e->nep];
    } else if (op == 3) {  // EPOLL_CTL_MOD
        if (i < e->nep) { e->ep[i].events = ev->events; e->ep[i].data = ev->data; e->ep[i].seen = 0; }
        else { SET_ERRNO(L_ENOENT); rc = -1; }
    }
    ReleaseSRWLockExclusive(&g_ep_lock);
    if (op != 2) SetEvent(e->h);  // asio wakes its loop by re-arming a descriptor that is ready
    return rc;
}
// Ends the wait of every epoll set that has fd.
static void epoll_wake(int fd) {
    AcquireSRWLockShared(&g_ep_lock);
    for (int k = 0; k < g_nepolls; k++) {
        const fdent *p = &g_fds[g_epolls[k]];
        for (int i = 0; i < p->nep; i++) if (p->ep[i].fd == fd) { SetEvent(p->h); break; }
    }
    ReleaseSRWLockShared(&g_ep_lock);
}
// Drop fd from every epoll set. Without this, a reused fd number fails EPOLL_CTL_ADD with EEXIST
// (asio then closes the new socket before connecting).
static void epoll_forget(int fd) {
    AcquireSRWLockExclusive(&g_ep_lock);
    for (int k = 0; k < g_nepolls; k++) {
        fdent *p = &g_fds[g_epolls[k]];
        for (int i = 0; i < p->nep;)
            if (p->ep[i].fd == fd) p->ep[i] = p->ep[--p->nep];
            else i++;
        if (g_epolls[k] != fd) continue;
        free(p->ep);  // the set itself is being closed
        CloseHandle(p->h);
        p->ep = NULL; p->nep = 0; p->h = NULL;
        g_epolls[k--] = g_epolls[--g_nepolls];
    }
    ReleaseSRWLockExclusive(&g_ep_lock);
}
int64_t shim_clock_ns(int clk);
// Sockets are polled, so a wait goes in steps of up to 1 ms. asio's timers rely on the timeout: GetTickCount64 and
// Sleep are too coarse for it (steps of about 15.6 ms).
static void epoll_nap(HANDLE wake, int64_t ns) {
    static _Thread_local HANDLE timer;
    if (!timer) timer = CreateWaitableTimerExW(NULL, NULL, CREATE_WAITABLE_TIMER_HIGH_RESOLUTION, TIMER_ALL_ACCESS);
    LARGE_INTEGER due;
    due.QuadPart = -(ns < 1000000 ? ns / 100 + 1 : 10000);  // in 100 ns; negative = from now
    if (!timer || !SetWaitableTimer(timer, &due, 0, NULL, NULL, FALSE)) { WaitForSingleObject(wake, 1); return; }
    WaitForMultipleObjects(2, (HANDLE[]){ wake, timer }, FALSE, INFINITE);
}
static SYSV int sh_epoll_wait(int epfd, l_epoll_event *out, int max, int timeout) {
    fdent *e = fd_get(epfd);
    if (!e || e->type != FD_EPOLL) { SET_ERRNO(L_EBADF); return -1; }
    int64_t now = shim_clock_ns(1), end = now + (int64_t)timeout * 1000000;
    for (;; now = shim_clock_ns(1)) {
        int n = 0;
        AcquireSRWLockShared(&g_ep_lock);
        AcquireSRWLockExclusive(&e->look);  // two threads may wait on the same set
        for (int i = 0; i < e->nep && n < max; i++) {
            ep_item *it = &e->ep[i];
            LONG uses = g_fds[it->fd].uses;  // before looking, so that later use counts again
            uint32_t got = (uint32_t)shim_fd_poll_bits(it->fd) & (it->events | 8 | 0x10) & 0x1d;  // EPOLLIN/OUT/ERR/HUP have the poll values
            if (it->events & L_EPOLLET) {
                // A change is reported once. asio relies on that: its wake-up eventfd is never read, and its sockets
                // are nearly always writable. Polling only sees states, so a bit counts as new again after the
                // descriptor was used, re-armed or not ready, and every 10 ms in case a change was missed.
                it->seen = uses != it->uses ? 0 : it->seen & got;
                it->uses = uses;
                if (!(got & ~it->seen) && now - it->when < 10000000) continue;
                it->seen = got;
                it->when = now;
            }
            if (got) {
                out[n].events = got;
                out[n].data = it->data;
                n++;
            }
        }
        ReleaseSRWLockExclusive(&e->look);
        ReleaseSRWLockShared(&g_ep_lock);
        if (n) return n;
        int64_t left = timeout < 0 ? 1000000 : end - shim_clock_ns(1);
        if (left <= 0) return 0;
        epoll_nap(e->h, left);
    }
}
static SYSV int sh_epoll_pwait(int epfd, l_epoll_event *out, int max, int timeout, const void *sig) {
    return sh_epoll_wait(epfd, out, max, timeout);
}
typedef struct { int fd; int16_t events, revents; } l_pollfd;
static SYSV int sh_poll(l_pollfd *fds, uint64_t n, int timeout) {
    ULONGLONG deadline = GetTickCount64() + (timeout < 0 ? 0 : (ULONGLONG)timeout);
    for (;;) {
        int ready = 0;
        for (uint64_t i = 0; i < n; i++) {
            fds[i].revents = 0;
            if (fds[i].fd < 0) continue;
            int bits = shim_fd_poll_bits(fds[i].fd);
            if (bits & 0x20) fds[i].revents = 0x20;  // POLLNVAL
            else fds[i].revents = (int16_t)(bits & (fds[i].events | 8 | 0x10));  // ERR/HUP always reported
            if (fds[i].revents) ready++;
        }
        if (ready || (timeout >= 0 && GetTickCount64() >= deadline)) return ready;
        Sleep(1);
    }
}
static SYSV int sh___poll_chk(l_pollfd *f, uint64_t n, int t, size_t fl) { return sh_poll(f, n, t); }

// ---- namespace operations ----
// Namespace changes always act on the writable layer. Deleting something that also exists in the
// read-only dump records a whiteout (vfs.c) so it disappears for the game: the dump is never modified.
static int path_op_w(const char *path, wchar_t *w) {
    if (!vfs_translate_write(path, w, 2048, false)) { SET_ERRNO(L_ENOENT); return -1; }
    return 0;
}
void vfs_whiteout(const char *path);
bool vfs_is_whiteout(const char *path);
static bool lower_exists(const char *path) {
    wchar_t l[2048];
    return vfs_lower_dir(path, l, 2048);  // true if the dump has this entry and it is not deleted
}
// Delete of an entry with no upper copy: hide the dump entry. Returns true if it handled the call.
static bool only_in_lower(const char *path, const wchar_t *upper) {
    if (GetFileAttributesW(upper) != INVALID_FILE_ATTRIBUTES) return false;
    if (!lower_exists(path)) return false;
    vfs_whiteout(path);
    LOGD("delete of dump entry %s: hidden by whiteout", path);
    return true;
}
// After deleting the upper copy, hide the dump copy underneath too.
static void hide_lower(const char *path) { if (lower_exists(path)) vfs_whiteout(path); }
static SYSV int sh_mkdir(const char *path, uint32_t mode) {
    wchar_t w[2048], r[2048];
    vfs_translate(path, r, 2048);
    if (GetFileAttributesW(r) != INVALID_FILE_ATTRIBUTES) { SET_ERRNO(L_EEXIST); return -1; }
    if (path_op_w(path, w)) return -1;
    if (!CreateDirectoryW(w, NULL)) { SET_ERRNO(errno_from_win32(GetLastError())); return -1; }
    return 0;
}
static SYSV int sh_mkdirat(int dirfd, const char *path, uint32_t mode) {
    char p[2048]; at_path(dirfd, path, p, sizeof p); return sh_mkdir(p, mode);
}
static bool is_dir(const wchar_t *w) {
    DWORD err = GetLastError(), a = GetFileAttributesW(w);
    SetLastError(err);
    return a != INVALID_FILE_ATTRIBUTES && (a & FILE_ATTRIBUTE_DIRECTORY);
}
static SYSV int sh_rmdir(const char *path) {
    wchar_t w[2048], l[2048];
    if (!vfs_upper_path(path, w, 2048)) { SET_ERRNO(L_ENOENT); return -1; }
    if (GetFileAttributesW(w) == INVALID_FILE_ATTRIBUTES) {
        if (!vfs_lower_dir(path, l, 2048)) { SET_ERRNO(L_ENOENT); return -1; }
        if (!is_dir(l)) { SET_ERRNO(L_ENOTDIR); return -1; }
        vfs_whiteout(path);
        LOGD("rmdir of dump entry %s: hidden by whiteout", path);
        return 0;
    }
    if (!RemoveDirectoryW(w)) { SET_ERRNO(errno_from_win32(GetLastError())); return -1; }
    hide_lower(path);
    return 0;
}
static SYSV int sh_unlink(const char *path) {
    wchar_t w[2048], l[2048];
    if (!vfs_upper_path(path, w, 2048)) { SET_ERRNO(L_ENOENT); return -1; }
    if (GetFileAttributesW(w) == INVALID_FILE_ATTRIBUTES) {
        if (!vfs_lower_dir(path, l, 2048)) { SET_ERRNO(L_ENOENT); return -1; }
        if (is_dir(l)) { SET_ERRNO(L_EISDIR); return -1; }
        vfs_whiteout(path);
        LOGD("unlink of dump entry %s: hidden by whiteout", path);
        return 0;
    }
    if (!DeleteFileW(w)) { SET_ERRNO(is_dir(w) ? L_EISDIR : errno_from_win32(GetLastError())); return -1; }
    hide_lower(path);
    return 0;
}
static SYSV int sh_unlinkat(int dirfd, const char *path, int flags) {
    char p[2048]; at_path(dirfd, path, p, sizeof p);
    return (flags & L_AT_REMOVEDIR) ? sh_rmdir(p) : sh_unlink(p);
}
static SYSV int sh_remove(const char *path) {
    wchar_t w[2048];
    if (!vfs_upper_path(path, w, 2048)) { SET_ERRNO(L_ENOENT); return -1; }
    if (only_in_lower(path, w)) return 0;
    if (DeleteFileW(w) || RemoveDirectoryW(w)) { hide_lower(path); return 0; }
    SET_ERRNO(errno_from_win32(GetLastError()));
    return -1;
}
// Replaces the target even while it is open: whoever has it open keeps the old content, as on Linux.
static bool rename_w(const wchar_t *from, const wchar_t *to) {
    HANDLE h = CreateFileW(from, DELETE, SHARE_ALL, NULL, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS, NULL);
    if (h == INVALID_HANDLE_VALUE) return false;
    DWORD len = (DWORD)(wcslen(to) * sizeof *to);
    FILE_RENAME_INFO *info = calloc(1, sizeof *info + len);
    info->Flags = FILE_RENAME_FLAG_REPLACE_IF_EXISTS | FILE_RENAME_FLAG_POSIX_SEMANTICS;
    info->FileNameLength = len;
    memcpy(info->FileName, to, len);
    bool ok = SetFileInformationByHandle(h, FileRenameInfoEx, info, sizeof *info + len);
    free(info);
    CloseHandle(h);
    return ok || MoveFileExW(from, to, MOVEFILE_REPLACE_EXISTING);  // not every file system knows the first way
}
static SYSV int sh_rename(const char *a, const char *b) {
    wchar_t wa[2048], wb[2048];
    if (!vfs_translate_write(a, wa, 2048, true) || path_op_w(b, wb)) { SET_ERRNO(L_ENOENT); return -1; }
    if (GetFileAttributesW(wb) != INVALID_FILE_ATTRIBUTES && GetFileAttributesW(wa) != INVALID_FILE_ATTRIBUTES && _wcsicmp(wa, wb)) {
        bool da = is_dir(wa), db = is_dir(wb);
        if (da != db) { SET_ERRNO(db ? L_EISDIR : L_ENOTDIR); return -1; }
        if (db && !RemoveDirectoryW(wb)) { SET_ERRNO(errno_from_win32(GetLastError())); return -1; }  // has to be empty
    }
    if (!rename_w(wa, wb)) { SET_ERRNO(errno_from_win32(GetLastError())); return -1; }
    hide_lower(a);  // the source name must not fall back to the dump copy
    return 0;
}
static SYSV int sh_renameat(int da, const char *a, int db, const char *b) {
    char pa[2048], pb[2048];
    at_path(da, a, pa, sizeof pa); at_path(db, b, pb, sizeof pb);
    return sh_rename(pa, pb);
}
static SYSV int64_t sh_readlink(const char *path, char *buf, size_t n) {
    if (!strcmp(path, "/proc/self/exe")) {
        const char *exe = "/system/bin/app_process64";
        size_t l = strlen(exe) < n ? strlen(exe) : n;
        memcpy(buf, exe, l);
        return (int64_t)l;
    }
    SET_ERRNO(L_EINVAL);
    return -1;
}
static SYSV int64_t sh_readlinkat(int dirfd, const char *path, char *buf, size_t n) { return sh_readlink(path, buf, n); }
static SYSV int sh_ok_path(const char *p) { return 0; }  // chmod/chown/utimes family: accepted, no effect

static SYSV char *sh_getcwd(char *buf, size_t n) {
    const char *c = vfs_cwd();
    if (!buf) return shim_strdup(c);
    if (strlen(c) + 1 > n) { SET_ERRNO(L_ERANGE); return NULL; }
    strcpy(buf, c);
    return buf;
}
static SYSV int sh_chdir(const char *p) { return vfs_chdir(p); }
static SYSV int sh_fchdir(int fd) { const char *p = fd_path(fd); return p ? vfs_chdir(p) : -1; }
static SYSV uint32_t sh_umask(uint32_t m) { return 022; }
static SYSV uint32_t sh___umask_chk(uint32_t m) { return 022; }

// statvfs (bionic x86_64: 13 * 8 + reserved = 112 bytes)
typedef struct {
    uint64_t f_bsize, f_frsize, f_blocks, f_bfree, f_bavail, f_files, f_ffree, f_favail, f_fsid, f_flag, f_namemax;
    uint32_t spare[6];
} l_statvfs;
static int fill_statvfs(const char *path, l_statvfs *s) {
    memset(s, 0, sizeof *s);
    wchar_t w[2048];
    vfs_translate(path ? path : "/data", w, 2048);
    ULARGE_INTEGER avail, total, freeb;
    wchar_t root[4] = { w[0], L':', L'\\', 0 };
    if (!GetDiskFreeSpaceExW(root, &avail, &total, &freeb)) { avail.QuadPart = total.QuadPart = freeb.QuadPart = 1ull << 36; }
    s->f_bsize = s->f_frsize = 4096;
    s->f_blocks = total.QuadPart / 4096;
    s->f_bfree = freeb.QuadPart / 4096;
    s->f_bavail = avail.QuadPart / 4096;
    s->f_files = s->f_ffree = s->f_favail = 1 << 20;
    s->f_namemax = 255;
    return 0;
}
static SYSV int sh_statvfs(const char *p, l_statvfs *s) { return fill_statvfs(p, s); }
static SYSV int sh_fstatvfs(int fd, l_statvfs *s) { return fill_statvfs(fd_path(fd), s); }
// struct statfs (120 bytes) has the same leading fields in a different order; fill the common ones.
static SYSV int sh_fstatfs(int fd, uint64_t *s) {
    l_statvfs v;
    fill_statvfs(fd_path(fd), &v);
    memset(s, 0, 120);
    s[0] = 0xEF53; s[1] = v.f_bsize; s[2] = v.f_blocks; s[3] = v.f_bfree; s[4] = v.f_bavail;
    s[5] = v.f_files; s[6] = v.f_ffree; s[8] = 255; s[9] = v.f_frsize;
    return 0;
}

// ---- directories ----
typedef struct {
    uint64_t d_ino;
    int64_t d_off;
    uint16_t d_reclen;
    uint8_t d_type;
    char d_name[256];
} l_dirent;
// Listings merge the writable layer and the read-only dump (names deduplicated), read at opendir.
typedef struct { char name[256]; uint8_t type; } dir_item;
typedef struct {
    dir_item *items;
    size_t n, cap, pos;
    char path[1024];
    l_dirent ent;
    int fd;
} l_DIR;

static void dir_collect(l_DIR *d, const wchar_t *dir, bool lower, size_t dedup_n) {
    wchar_t pat[2100];
    _snwprintf(pat, 2100, L"%ls\\*", dir);
    WIN32_FIND_DATAW fd;
    HANDLE h = FindFirstFileW(pat, &fd);
    if (h == INVALID_HANDLE_VALUE) return;
    do {
        char name[256];
        w_to_utf8(fd.cFileName, name, sizeof name);
        bool dup = false;
        // Entries within one Win32 directory are unique; only deduplicate against the upper layer.
        for (size_t i = 0; i < dedup_n && !dup; i++) dup = !strcmp(d->items[i].name, name);
        if (dup) continue;
        if (lower && strcmp(name, ".") && strcmp(name, "..")) {
            char child[1400];
            snprintf(child, sizeof child, "%s/%s", d->path, name);
            if (vfs_is_whiteout(child)) continue;
        }
        if (d->n == d->cap) {
            size_t next_cap = d->cap ? d->cap * 2 : 64;
            dir_item *items = realloc(d->items, next_cap * sizeof *d->items);
            if (!items) break;
            d->items = items;
            d->cap = next_cap;
        }
        snprintf(d->items[d->n].name, 256, "%s", name);
        d->items[d->n].type = (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) ? 4 /* DT_DIR */ : 8 /* DT_REG */;
        d->n++;
    } while (FindNextFileW(h, &fd));
    FindClose(h);
}

static l_DIR *dir_open(const char *path, int fd) {
    wchar_t up[2048], low[2048];
    if (!vfs_translate(path, up, 2048)) { SET_ERRNO(L_ENOENT); return NULL; }
    bool has_up = GetFileAttributesW(up) != INVALID_FILE_ATTRIBUTES;
    bool has_low = vfs_lower_dir(path, low, 2048);
    if (!has_up && !has_low) { SET_ERRNO(L_ENOENT); return NULL; }
    const wchar_t *probe = has_up ? up : low;
    if (!(GetFileAttributesW(probe) & FILE_ATTRIBUTE_DIRECTORY)) { SET_ERRNO(L_ENOTDIR); return NULL; }
    l_DIR *d = calloc(1, sizeof *d);
    if (!d) { SET_ERRNO(L_ENOMEM); return NULL; }
    snprintf(d->path, sizeof d->path, "%s", path);
    d->fd = fd;
    // A read can resolve directly to the lower layer. Keep its child whiteout filter.
    if (has_up && !(has_low && !wcscmp(up, low))) dir_collect(d, up, false, 0);
    if (has_low) dir_collect(d, low, true, d->n);
    return d;
}
static SYSV l_DIR *sh_opendir(const char *path) {
    l_DIR *d = dir_open(path, -1);
    LOGD("opendir(%s) = %p", path, (void *)d);
    return d;
}
static SYSV l_DIR *sh_fdopendir(int fd) { const char *p = fd_path(fd); return p ? dir_open(p, fd) : NULL; }
static SYSV l_dirent *sh_readdir(l_DIR *d) {
    if (!d || d->pos >= d->n) return NULL;
    dir_item *it = &d->items[d->pos++];
    memset(&d->ent, 0, sizeof d->ent);
    snprintf(d->ent.d_name, sizeof d->ent.d_name, "%s", it->name);
    d->ent.d_type = it->type;
    d->ent.d_ino = (uint64_t)d->pos;
    d->ent.d_off = (int64_t)d->pos;
    d->ent.d_reclen = sizeof d->ent;
    return &d->ent;
}
static SYSV int sh_closedir(l_DIR *d) {
    if (!d) return -1;
    if (d->fd >= 0) sh_close(d->fd);
    free(d->items);
    free(d);
    return 0;
}
static SYSV void sh_rewinddir(l_DIR *d) { d->pos = 0; }

const shim_entry shims_fs[] = {
    SHIM(eventfd), SHIM(eventfd_read), SHIM(eventfd_write), SHIM(epoll_create), SHIM(epoll_create1), SHIM(epoll_ctl),
    SHIM(epoll_wait), SHIM(epoll_pwait), SHIM(poll), SHIM(__poll_chk),
    SHIM(open), SHIM(__open_2), SHIM(openat), SHIM(close), SHIM(read), SHIM(__read_chk), SHIM(write), SHIM(readv),
    SHIM(writev), SHIM(lseek), SHIM(lseek64), SHIM(pread), SHIM(pwrite), SHIM(fstat), SHIM(stat), SHIM(lstat),
    SHIM(fstatat), SHIM(access), SHIM(ftruncate), SHIM(truncate), SHIM(fsync), SHIM(fdatasync), SHIM(dup),
    SHIM(dup3), SHIM(fcntl), SHIM(flock), SHIM(posix_fadvise), SHIM(posix_fallocate), SHIM(isatty), SHIM(ioctl),
    SHIM(pipe), SHIM(pipe2), SHIM(mkdir), SHIM(mkdirat), SHIM(rmdir), SHIM(unlink), SHIM(unlinkat), SHIM(remove),
    SHIM(rename), SHIM(renameat), SHIM(readlink), SHIM(readlinkat), SHIM(getcwd), SHIM(chdir), SHIM(fchdir),
    SHIM(umask), SHIM(__umask_chk), SHIM(statvfs), SHIM(fstatvfs), SHIM(fstatfs),
    SHIM(opendir), SHIM(fdopendir), SHIM(readdir), SHIM(closedir), SHIM(rewinddir),
    SHIM_AS(chmod, sh_ok_path), SHIM_AS(fchmod, sh_ok_path), SHIM_AS(fchmodat, sh_ok_path),
    SHIM_AS(chown, sh_ok_path), SHIM_AS(fchown, sh_ok_path), SHIM_AS(lchown, sh_ok_path),
    SHIM_AS(fchownat, sh_ok_path), SHIM_AS(utimes, sh_ok_path), SHIM_AS(utimensat, sh_ok_path),
    SHIM_AS(futimens, sh_ok_path), SHIM_AS(sync, sh_ok_path),
    { 0 }
};
