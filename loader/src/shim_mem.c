// malloc family, mem* functions and mmap/mprotect.
#include "common.h"
#include "elf.h"
#include "perf.h"
#include <windows.h>
#include <stdlib.h>

// ---- Allocator: header just before the user pointer so free/realloc/usable_size work for any alignment ----
typedef struct { void *raw; size_t size; } alloc_hdr;  // 16 bytes

static void *alloc_aligned(size_t size, size_t align) {
    if (align < 16) align = 16;
    size_t extra = sizeof(alloc_hdr) + (align > 16 ? align : 0);
    if (size > SIZE_MAX - extra) return NULL;
    uint8_t *raw = malloc(size + extra);
    if (!raw) { SET_ERRNO(L_ENOMEM); return NULL; }
    uintptr_t user = ((uintptr_t)raw + sizeof(alloc_hdr) + align - 1) & ~(uintptr_t)(align - 1);
    alloc_hdr *h = (alloc_hdr *)user - 1;
    h->raw = raw;
    h->size = size;
    return (void *)user;
}

void *shim_malloc(size_t n) { return alloc_aligned(n ? n : 1, 16); }
void shim_free(void *p) { if (p) free(((alloc_hdr *)p - 1)->raw); }
void *shim_calloc(size_t a, size_t b) {
    if (b && a > SIZE_MAX / b) { SET_ERRNO(L_ENOMEM); return NULL; }
    void *p = shim_malloc(a * b);
    if (p) memset(p, 0, a * b);
    return p;
}
void *shim_realloc(void *p, size_t n) {
    if (!p) return shim_malloc(n);
    if (!n) { shim_free(p); return NULL; }
    alloc_hdr *h = (alloc_hdr *)p - 1;
    if (n <= h->size && n >= h->size / 2) { h->size = n; return p; }
    void *q = shim_malloc(n);
    if (q) { memcpy(q, p, h->size < n ? h->size : n); shim_free(p); }
    return q;
}
char *shim_strdup(const char *s) {
    size_t n = strlen(s) + 1;
    char *d = shim_malloc(n);
    if (d) memcpy(d, s, n);
    return d;
}

static SYSV void *sh_malloc(size_t n) { return shim_malloc(n); }
static SYSV void sh_free(void *p) { shim_free(p); }
static SYSV void *sh_calloc(size_t a, size_t b) { return shim_calloc(a, b); }
static SYSV void *sh_realloc(void *p, size_t n) { return shim_realloc(p, n); }
static SYSV void *sh_memalign(size_t al, size_t n) { return alloc_aligned(n ? n : 1, al); }
static SYSV int sh_posix_memalign(void **out, size_t al, size_t n) {
    if (al < sizeof(void *) || (al & (al - 1))) return L_EINVAL;
    void *p = alloc_aligned(n ? n : 1, al);
    if (!p) return L_ENOMEM;
    *out = p;
    return 0;
}
static SYSV size_t sh_malloc_usable_size(void *p) { return p ? ((alloc_hdr *)p - 1)->size : 0; }

// ---- mem* ----
static SYSV void *sh_memcpy(void *d, const void *s, size_t n) { return memcpy(d, s, n); }
static SYSV void *sh_memmove(void *d, const void *s, size_t n) { return memmove(d, s, n); }
static SYSV void *sh_memset(void *d, int c, size_t n) { return memset(d, c, n); }
static SYSV int sh_memcmp(const void *a, const void *b, size_t n) { return memcmp(a, b, n); }
static SYSV void *sh_memchr(const void *s, int c, size_t n) { return memchr(s, c, n); }
static SYSV void *sh_memrchr(const void *s, int c, size_t n) {
    const uint8_t *p = (const uint8_t *)s + n;
    while (n--) if (*--p == (uint8_t)c) return (void *)p;
    return NULL;
}
static SYSV void *sh___memcpy_chk(void *d, const void *s, size_t n, size_t dl) {
    if (n > dl) shim_abort("__memcpy_chk overflow");
    return memcpy(d, s, n);
}
static SYSV void *sh___memmove_chk(void *d, const void *s, size_t n, size_t dl) {
    if (n > dl) shim_abort("__memmove_chk overflow");
    return memmove(d, s, n);
}
static SYSV void *sh___memset_chk(void *d, int c, size_t n, size_t dl) {
    if (n > dl) shim_abort("__memset_chk overflow");
    return memset(d, c, n);
}

// ---- mmap ----
enum { L_PROT_READ = 1, L_PROT_WRITE = 2, L_PROT_EXEC = 4 };
enum { L_MAP_SHARED = 1, L_MAP_PRIVATE = 2, L_MAP_FIXED = 0x10, L_MAP_ANONYMOUS = 0x20 };
#define L_MAP_FAILED ((void *)-1)

static DWORD prot_to_win(int prot) {
    if (prot & L_PROT_EXEC) return (prot & L_PROT_WRITE) ? PAGE_EXECUTE_READWRITE : (prot & L_PROT_READ) ? PAGE_EXECUTE_READ : PAGE_EXECUTE;
    if (prot & L_PROT_WRITE) return PAGE_READWRITE;
    if (prot & L_PROT_READ) return PAGE_READONLY;
    return PAGE_NOACCESS;
}

typedef struct { uint8_t *addr; size_t len; bool view; } map_region;
// Keep a small table for the common case. A pending mapping owns capacity,
// never a pointer into the table, while Windows allocates outside the lock.
enum { INLINE_MAPS = 64 };
static map_region g_inline_maps[INLINE_MAPS];
static map_region *g_maps = g_inline_maps;
static size_t g_map_count, g_map_capacity = INLINE_MAPS;
static size_t g_map_hint;
static volatile LONG64 g_map_slots;
static SRWLOCK g_maps_lock = SRWLOCK_INIT;

// x86-64 guest pages. Keep the exact byte count for MapViewOfFile, but
// compare page ranges for munmap. Overflow rounds to zero, an invalid size.
static size_t map_span(size_t len) { return (len + 4095) & ~(size_t)4095; }

// Active mappings and calls still creating them share a slot count. The
// inline capacity is always available, even during table growth or shrink.
static void map_release_slot(void) {
    if (InterlockedDecrement64(&g_map_slots) == 0 && g_maps != g_inline_maps) {
        free(g_maps);
        g_maps = g_inline_maps;
        g_map_capacity = INLINE_MAPS;
    }
}

static bool map_reserve_slot(void) {
    size_t required = (size_t)InterlockedIncrement64(&g_map_slots);
    if (required <= INLINE_MAPS) return true;

    AcquireSRWLockExclusive(&g_maps_lock);
    // Other callers can reserve slots before this one acquires the lock.
    if (required > g_map_capacity) {
        size_t cap = g_map_capacity * 2;
        if (cap < required) cap = required;
        bool was_inline = g_maps == g_inline_maps;
        map_region *heap = was_inline ? NULL : g_maps;
        map_region *next = cap <= SIZE_MAX / sizeof *next ? realloc(heap, cap * sizeof *next) : NULL;
        if (!next) {
            map_release_slot();
            ReleaseSRWLockExclusive(&g_maps_lock);
            return false;
        }
        if (was_inline) memcpy(next, g_inline_maps, g_map_count * sizeof *next);
        g_maps = next;
        g_map_capacity = cap;
    }
    ReleaseSRWLockExclusive(&g_maps_lock);
    return true;
}

static void *map_new(HANDLE file_map, size_t len, DWORD access, uint64_t off) {
    if (!map_reserve_slot()) { SET_ERRNO(L_ENOMEM); return L_MAP_FAILED; }
    void *p = file_map ? MapViewOfFile(file_map, access, (DWORD)(off >> 32), (DWORD)off, len)
                       : VirtualAlloc(NULL, len, MEM_RESERVE | MEM_COMMIT, access);
    DWORD error = !p && file_map ? GetLastError() : 0;

    AcquireSRWLockExclusive(&g_maps_lock);
    if (p) {
        g_maps[g_map_count++] = (map_region){ p, map_span(len), file_map != NULL };
    } else {
        map_release_slot();
        SET_ERRNO(file_map ? errno_from_win32(error) : L_ENOMEM);
    }
    ReleaseSRWLockExclusive(&g_maps_lock);
    return p ? p : L_MAP_FAILED;
}

HANDLE fd_to_handle(int fd);  // shim_fs.c
HANDLE fd_to_handle_for_write(int fd);

static SYSV void *sh_mmap(void *addr, size_t len, int prot, int flags, int fd, int64_t off) {
    if (!map_span(len)) { SET_ERRNO(L_EINVAL); return L_MAP_FAILED; }
    if (flags & L_MAP_ANONYMOUS) {
        if ((flags & L_MAP_FIXED) && addr) {
            // Do not race the final decommit's reservation check and release.
            DWORD win_prot = prot_to_win(prot);
            bool writable = (prot & L_PROT_WRITE) != 0;
            AcquireSRWLockExclusive(&g_maps_lock);
            void *p = VirtualAlloc(addr, len, MEM_COMMIT, writable ? win_prot : PAGE_READWRITE);
            if (p) {
                memset(p, 0, len);
                if (!writable) {
                    DWORD old;
                    if (!VirtualProtect(p, len, win_prot, &old)) p = NULL;
                }
            }
            ReleaseSRWLockExclusive(&g_maps_lock);
            if (!p) { SET_ERRNO(L_ENOMEM); return L_MAP_FAILED; }
            return p;
        }
        return map_new(NULL, len, prot_to_win(prot), 0);
    }
    bool wr = (prot & L_PROT_WRITE) && (flags & L_MAP_SHARED);
    HANDLE fh = wr ? fd_to_handle_for_write(fd) : fd_to_handle(fd);
    if (fh == INVALID_HANDLE_VALUE) { SET_ERRNO(L_EBADF); return L_MAP_FAILED; }
    int64_t t = perf_start();
    HANDLE m = CreateFileMappingW(fh, NULL, wr ? PAGE_READWRITE : (prot & L_PROT_WRITE) ? PAGE_WRITECOPY : PAGE_READONLY, 0, 0, NULL);
    if (!m) { SET_ERRNO(errno_from_win32(GetLastError())); return L_MAP_FAILED; }
    DWORD access = wr ? FILE_MAP_WRITE : (prot & L_PROT_WRITE) ? FILE_MAP_COPY : FILE_MAP_READ;
    if (prot & L_PROT_EXEC) access |= FILE_MAP_EXECUTE;
    void *p = map_new(m, len, access, (uint64_t)off);
    CloseHandle(m);
    if (p == L_MAP_FAILED) {
        LOGW("mmap(fd=%d, len=%zu, off=%lld) failed: errno %d", fd, len, (long long)off, *shim_errno_ptr());
        return p;
    }
    perf_end(PERF_MAP, t, (int64_t)len);
    return p;
}

// An unsupported partial file view must not leave a mixed request half done.
// Only ranges spanning more than one region need to inspect earlier entries.
static bool cuts_file_view(uintptr_t start, uintptr_t end, size_t count) {
    for (size_t i = 0; i < count; ++i) {
        map_region *r = &g_maps[i];
        if (!r->view) continue;
        uintptr_t base = (uintptr_t)r->addr, limit = base + r->len;
        if ((base < start && start < limit) || (base < end && end < limit)) return true;
    }
    return false;
}

static SYSV int sh_munmap(void *addr, size_t len) {
    const uintptr_t start = (uintptr_t)addr;
    size_t span = map_span(len);
    if (!span || (start & 4095) || span > UINTPTR_MAX - start) { SET_ERRNO(L_EINVAL); return -1; }
    const uintptr_t end = start + span;
    bool checked_views = false;
    int error = 0;
    AcquireSRWLockExclusive(&g_maps_lock);
    // A series of exact releases in creation order often hits the next slot.
    // A miss, partial release or longer range must still search the whole table.
    size_t cursor = g_map_count;
    if (g_map_hint < cursor && g_maps[g_map_hint].addr == addr && g_maps[g_map_hint].len == span)
        cursor = g_map_hint + 1;
    // Walk backwards so a swap with the last entry never skips a pending region.
    for (size_t i = cursor; i-- > 0;) {
        map_region *r = &g_maps[i];
        uintptr_t base = (uintptr_t)r->addr, limit = base + r->len;
        if (end <= base || start >= limit) continue;
        uintptr_t lo = start > base ? start : base, hi = end < limit ? end : limit;
        if (!checked_views && (lo != start || hi != end)) {
            if (cuts_file_view(start, end, i)) { error = L_ENOTSUP; break; }
            checked_views = true;
        }
        if (lo != base || hi != limit) {
            if (r->view) { error = L_ENOTSUP; break; }  // Windows can only unmap the entire view
            if (!VirtualFree((void *)lo, hi - lo, MEM_DECOMMIT)) {
                error = errno_from_win32(GetLastError());
                break;
            }
            // Release the reservation once all of its pages have been decommitted,
            // including when the caller unmapped it in several disjoint pieces.
            MEMORY_BASIC_INFORMATION mbi;
            if (!VirtualQuery(r->addr, &mbi, sizeof mbi)) {
                error = errno_from_win32(GetLastError());
                break;
            }
            if (mbi.State != MEM_RESERVE || mbi.RegionSize < r->len) {
                if (lo == start && hi == end) break;
                continue;
            }
        }
        if (!(r->view ? UnmapViewOfFile(r->addr) : VirtualFree(r->addr, 0, MEM_RELEASE))) {
            error = errno_from_win32(GetLastError());
            break;  // keep the record for a retry
        }
        g_map_hint = i + 1;
        *r = g_maps[--g_map_count];
        map_release_slot();
        if (lo == start && hi == end) break;
    }
    ReleaseSRWLockExclusive(&g_maps_lock);
    if (error) { SET_ERRNO(error); return -1; }
    return 0;
}

static SYSV int sh_mprotect(void *addr, size_t len, int prot) {
    DWORD old;
    // Code that the game maps itself (it loads some libraries with its own loader) gets the same TLS
    // rewrite as the libraries we load: bionic reads the stack canary from fs:[0x28].
    if ((prot & L_PROT_EXEC) && !elf_find_by_addr((uintptr_t)addr)) {
        MEMORY_BASIC_INFORMATION mbi;
        if (VirtualQuery(addr, &mbi, sizeof mbi) && mbi.State == MEM_COMMIT &&
            VirtualProtect(addr, len, PAGE_READWRITE, &old)) {
            size_t canary = 0, self = 0;
            elf_patch_fs_range(addr, (uint8_t *)addr + len, &canary, &self);
            if (canary || self)
                LOGI("mprotect(%p, %zu, exec): run-time code, fs patches: canary %zu, self %zu", addr, len, canary, self);
        }
    }
    if (!VirtualProtect(addr, len, prot_to_win(prot), &old)) {
        // As with fixed mmap, keep recommit out of the final reservation check and release.
        AcquireSRWLockExclusive(&g_maps_lock);
        void *p = VirtualAlloc(addr, len, MEM_COMMIT, prot_to_win(prot));
        ReleaseSRWLockExclusive(&g_maps_lock);
        if (p) return 0;
        SET_ERRNO(L_EINVAL);
        return -1;
    }
    return 0;
}
static SYSV int sh_madvise(void *a, size_t l, int adv) { return 0; }
static SYSV int sh_mlock(const void *a, size_t l) { return 0; }
static SYSV int sh_msync(void *a, size_t l, int f) { FlushViewOfFile(a, l); return 0; }
static SYSV int sh_mincore(void *a, size_t l, unsigned char *vec) {
    memset(vec, 1, (l + 4095) / 4096);
    return 0;
}

const shim_entry shims_mem[] = {
    SHIM(malloc), SHIM(free), SHIM(calloc), SHIM(realloc), SHIM(memalign), SHIM(posix_memalign),
    SHIM(malloc_usable_size),
    SHIM(memcpy), SHIM(memmove), SHIM(memset), SHIM(memcmp), SHIM(memchr), SHIM(memrchr),
    SHIM(__memcpy_chk), SHIM(__memmove_chk), SHIM(__memset_chk),
    SHIM(mmap), SHIM(munmap), SHIM(mprotect), SHIM(madvise), SHIM(mlock), SHIM(msync), SHIM(mincore),
    { 0 }
};
