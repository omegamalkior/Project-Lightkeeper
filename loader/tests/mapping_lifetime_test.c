// Standalone Windows regression checks for mmap ownership. No game data or services.
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d: %s\n", __LINE__, #x); ExitProcess(1); } } while (0)

static int fail_alloc, fail_release;
static void *test_realloc(void *ptr, size_t size) {
    return fail_alloc ? NULL : realloc(ptr, size);
}
static BOOL test_free(void *addr, SIZE_T len, DWORD type) {
    if (fail_release) { SetLastError(ERROR_ACCESS_DENIED); return FALSE; }
    return VirtualFree(addr, len, type);
}
static BOOL test_unmap(const void *addr) {
    if (fail_release) { SetLastError(ERROR_ACCESS_DENIED); return FALSE; }
    return UnmapViewOfFile(addr);
}
// Hold the last-page snapshot until the competing writer has either reached
// the held lock or completed an unlocked recommit. No timing assumptions.
static HANDLE observed, writer_ready;
static _Thread_local int competing_writer;
static void test_acquire(SRWLOCK *lock) {
    if (competing_writer) {
        if (TryAcquireSRWLockExclusive(lock)) return;
        CHECK(SetEvent(writer_ready));
    }
    AcquireSRWLockExclusive(lock);
}
static SIZE_T test_query(const void *addr, MEMORY_BASIC_INFORMATION *info, SIZE_T n) {
    SIZE_T result = VirtualQuery(addr, info, n);
    if (observed && result && info->State == MEM_RESERVE) {
        CHECK(SetEvent(observed));
        CHECK(WaitForSingleObject(writer_ready, 10000) == WAIT_OBJECT_0);
    }
    return result;
}
#define AcquireSRWLockExclusive test_acquire
#define VirtualQuery test_query
#define realloc test_realloc
#define VirtualFree test_free
#define UnmapViewOfFile test_unmap
#include "../src/shim_mem.c"
#undef UnmapViewOfFile
#undef VirtualFree
#undef realloc
#undef VirtualQuery
#undef AcquireSRWLockExclusive

int g_log_level;
static _Thread_local int err;
static HANDLE file;
int *shim_errno_ptr(void) { return &err; }
int errno_from_win32(unsigned long e) { return e == ERROR_ACCESS_DENIED ? L_EACCES : L_EIO; }
HANDLE fd_to_handle(int fd) { return fd == 7 ? file : INVALID_HANDLE_VALUE; }
HANDLE fd_to_handle_for_write(int fd) { return fd_to_handle(fd); }
void log_msg(int level, const char *tag, const char *fmt, ...) {}
// --perf is off: sh_mmap must not time anything.
bool g_perf;
int64_t perf_now(void) { ExitProcess(2); }
void perf_end_(enum perf_kind k, int64_t start, int64_t bytes) { ExitProcess(2); }
void shim_abort(const char *why) { ExitProcess(2); }
struct elf_lib *elf_find_by_addr(uintptr_t p) { ExitProcess(2); }
void elf_patch_fs_range(uint8_t *a, uint8_t *b, size_t *c, size_t *d) { ExitProcess(2); }

enum { PAGE_BYTES = 4096, COUNT = 4097 };
static DWORD state(void *p) {
    MEMORY_BASIC_INFORMATION mbi;
    CHECK(VirtualQuery(p, &mbi, sizeof mbi) == sizeof mbi);
    return mbi.State;
}
static void *map(int view, size_t bytes) {
    return sh_mmap(NULL, bytes, L_PROT_READ | L_PROT_WRITE,
                   L_MAP_PRIVATE | (view ? 0 : L_MAP_ANONYMOUS), view ? 7 : -1, 0);
}
static void capacity(int view) {
    static void *ptr[COUNT];
    for (int i = 0; i < COUNT; ++i) {
        ptr[i] = map(view, PAGE_BYTES);
        CHECK(ptr[i] != L_MAP_FAILED);
        *(unsigned *)ptr[i] = i;
    }
    // Release the first mapping beyond the old limit first.
    for (int i = COUNT - 1; i >= 0; --i) {
        CHECK(*(unsigned *)ptr[i] == (unsigned)i);
        CHECK(sh_munmap(ptr[i], PAGE_BYTES) == 0);
        CHECK(state(ptr[i]) == MEM_FREE);
    }
    printf("%d %s mappings released\n", COUNT, view ? "file" : "anonymous");
}
static void errors(int view) {
    // The first record needs no heap allocation.
    fail_alloc = 1;
    void *p = map(view, PAGE_BYTES);
    CHECK(p != L_MAP_FAILED);
    // Fail a growth allocation with older records still live, then reuse the table.
    void *older[COUNT];
    int n = 0;
    CHECK(g_map_capacity == INLINE_MAPS);
    for (; n < COUNT; ++n) {
        older[n] = map(view, PAGE_BYTES);
        if (older[n] == L_MAP_FAILED) break;
    }
    CHECK(n == INLINE_MAPS - 1 && err == L_ENOMEM);
    fail_alloc = 0;
    older[n] = map(view, PAGE_BYTES);
    CHECK(older[n] != L_MAP_FAILED);
    for (int i = 0; i <= n; ++i) {
        CHECK(sh_munmap(older[i], PAGE_BYTES) == 0 && state(older[i]) == MEM_FREE);
    }
    fail_release = 1;
    CHECK(sh_munmap(p, PAGE_BYTES) == -1 && err == L_EACCES);
    fail_release = 0;
    CHECK(state(p) == MEM_COMMIT);
    CHECK(sh_munmap(p, PAGE_BYTES) == 0 && state(p) == MEM_FREE);
    p = map(view, PAGE_BYTES + 1);
    CHECK(p != L_MAP_FAILED);
    CHECK(sh_munmap(p, 0) == -1 && err == L_EINVAL);
    CHECK(sh_munmap((uint8_t *)p + 1, PAGE_BYTES) == -1 && err == L_EINVAL);
    CHECK(sh_munmap(p, SIZE_MAX) == -1 && err == L_EINVAL);
    CHECK(sh_munmap(p, PAGE_BYTES + 1) == 0 && state(p) == MEM_FREE);
}
static void split(void) {
    uint8_t *p = map(0, 3 * PAGE_BYTES);
    CHECK(p != L_MAP_FAILED);
    p[0] = 1;
    p[2 * PAGE_BYTES] = 2;
    CHECK(sh_munmap(p + PAGE_BYTES, PAGE_BYTES) == 0);
    CHECK(state(p + PAGE_BYTES) == MEM_RESERVE);
    CHECK(p[0] == 1 && p[2 * PAGE_BYTES] == 2);
    // The protection fallback must still succeed while the reservation is live.
    CHECK(sh_mprotect(p + PAGE_BYTES, PAGE_BYTES, L_PROT_READ | L_PROT_WRITE) == 0);
    CHECK(state(p + PAGE_BYTES) == MEM_COMMIT && !p[PAGE_BYTES]);
    p[PAGE_BYTES] = 3;
    CHECK(sh_munmap(p + PAGE_BYTES, PAGE_BYTES) == 0);
    CHECK(state(p + PAGE_BYTES) == MEM_RESERVE);
    CHECK(sh_mmap(p + PAGE_BYTES, PAGE_BYTES, L_PROT_READ | L_PROT_WRITE,
                  L_MAP_ANONYMOUS | L_MAP_FIXED | L_MAP_PRIVATE, -1, 0) == p + PAGE_BYTES);
    CHECK(state(p + PAGE_BYTES) == MEM_COMMIT && !p[PAGE_BYTES]);
    CHECK(sh_munmap(p, PAGE_BYTES) == 0);
    CHECK(state(p) == MEM_RESERVE && p[2 * PAGE_BYTES] == 2);
    CHECK(sh_munmap(p + 2 * PAGE_BYTES, PAGE_BYTES) == 0);
    CHECK(state(p + PAGE_BYTES) == MEM_COMMIT);
    CHECK(sh_munmap(p + PAGE_BYTES, PAGE_BYTES) == 0);
    CHECK(state(p) == MEM_FREE);
    p = map(1, 2 * PAGE_BYTES);
    CHECK(p != L_MAP_FAILED);
    CHECK(sh_munmap(p, PAGE_BYTES) == -1 && err == L_ENOTSUP);
    CHECK(state(p) == MEM_COMMIT);
    CHECK(sh_munmap(p, 2 * PAGE_BYTES) == 0 && state(p) == MEM_FREE);
}

// Reject an unsupported partial file view before changing any other mapping.
// Only these two records are live. The range covers the entire anonymous page
// and the nearer page of the file, regardless of their placement by Windows.
static void mixed_range(bool file_first) {
    void *view, *page;
    if (file_first) {
        view = map(1, 2 * PAGE_BYTES);
        page = map(0, PAGE_BYTES);
    } else {
        page = map(0, PAGE_BYTES);
        view = map(1, 2 * PAGE_BYTES);
    }
    CHECK(view != L_MAP_FAILED && page != L_MAP_FAILED);
    uintptr_t midpoint = (uintptr_t)view + PAGE_BYTES;
    uintptr_t first = (uintptr_t)page;
    uintptr_t start = first < midpoint ? first : midpoint;
    uintptr_t end = first < midpoint ? midpoint : first + PAGE_BYTES;
    CHECK(sh_munmap((void *)start, end - start) == -1 && err == L_ENOTSUP);
    CHECK(state(view) == MEM_COMMIT && state(page) == MEM_COMMIT);
    start = first < midpoint ? first : (uintptr_t)view;
    end = first < midpoint ? (uintptr_t)view + 2 * PAGE_BYTES : first + PAGE_BYTES;
    CHECK(sh_munmap((void *)start, end - start) == 0);
    CHECK(state(view) == MEM_FREE && state(page) == MEM_FREE);
}

typedef struct { void *page; bool protect; } writer_args;
static DWORD WINAPI recommit(void *arg) {
    const writer_args *writer = arg;
    CHECK(WaitForSingleObject(observed, 10000) == WAIT_OBJECT_0);
    competing_writer = 1;
    bool success;
    if (writer->protect) {
        int rc = sh_mprotect(writer->page, PAGE_BYTES, L_PROT_READ | L_PROT_WRITE);
        CHECK(rc == 0 || (rc == -1 && err == L_EINVAL));
        success = rc == 0;
    } else {
        void *result = sh_mmap(writer->page, PAGE_BYTES, L_PROT_READ | L_PROT_WRITE,
                               L_MAP_PRIVATE | L_MAP_FIXED | L_MAP_ANONYMOUS, -1, 0);
        CHECK(result == writer->page || (result == L_MAP_FAILED && err == L_ENOMEM));
        success = result == writer->page;
    }
    CHECK(SetEvent(writer_ready));
    return success;
}

static void last_page_release(bool protect) {
    uint8_t *p = map(0, 2 * PAGE_BYTES);
    CHECK(p != L_MAP_FAILED);
    CHECK(sh_munmap(p, PAGE_BYTES) == 0);
    observed = CreateEventW(NULL, TRUE, FALSE, NULL);
    writer_ready = CreateEventW(NULL, TRUE, FALSE, NULL);
    CHECK(observed && writer_ready);
    writer_args writer = {p, protect};
    HANDLE worker = CreateThread(NULL, 0, recommit, &writer, 0, NULL);
    CHECK(worker);
    CHECK(sh_munmap(p + PAGE_BYTES, PAGE_BYTES) == 0);
    CHECK(WaitForSingleObject(worker, 10000) == WAIT_OBJECT_0);
    DWORD success;
    CHECK(GetExitCodeThread(worker, &success));
    printf("last page vs %s: success=%lu committed=%d\n",
           protect ? "mprotect" : "fixed mmap", success, state(p) == MEM_COMMIT);
    fflush(stdout);
    // Either the reservation was released first, or the recommit must survive.
    if (success) {
        CHECK(state(p) == MEM_COMMIT);
        CHECK(sh_munmap(p, 2 * PAGE_BYTES) == 0);
    }
    CHECK(state(p) == MEM_FREE);
    CHECK(CloseHandle(worker) && CloseHandle(observed));
    CHECK(CloseHandle(writer_ready));
    observed = NULL;
}

static void fixed_nonwritable(void) {
    // MAP_FIXED | MAP_ANONYMOUS must zero and protect non-writable pages without faulting.
    uint8_t *p = map(0, 2 * PAGE_BYTES);
    CHECK(p != L_MAP_FAILED);
    p[0] = 0xAA;
    p[PAGE_BYTES] = 0xBB;
    CHECK(sh_mmap(p, PAGE_BYTES, L_PROT_READ, L_MAP_PRIVATE | L_MAP_ANONYMOUS | L_MAP_FIXED, -1, 0) == p);
    CHECK(p[0] == 0);
    MEMORY_BASIC_INFORMATION mbi;
    CHECK(VirtualQuery(p, &mbi, sizeof mbi) && mbi.State == MEM_COMMIT && (mbi.Protect & 0xFF) == PAGE_READONLY);
    CHECK(sh_mmap(p + PAGE_BYTES, PAGE_BYTES, 0, L_MAP_PRIVATE | L_MAP_ANONYMOUS | L_MAP_FIXED, -1, 0) == p + PAGE_BYTES);
    CHECK(VirtualQuery(p + PAGE_BYTES, &mbi, sizeof mbi) && mbi.State == MEM_COMMIT && (mbi.Protect & 0xFF) == PAGE_NOACCESS);
    // Recommit a previously decommitted page directly as read-only.
    CHECK(sh_munmap(p, PAGE_BYTES) == 0 && state(p) == MEM_RESERVE);
    CHECK(sh_mmap(p, PAGE_BYTES, L_PROT_READ, L_MAP_PRIVATE | L_MAP_ANONYMOUS | L_MAP_FIXED, -1, 0) == p);
    CHECK(p[0] == 0 && VirtualQuery(p, &mbi, sizeof mbi) && mbi.State == MEM_COMMIT && (mbi.Protect & 0xFF) == PAGE_READONLY);
    CHECK(sh_munmap(p, 2 * PAGE_BYTES) == 0 && state(p) == MEM_FREE);
}

static HANDLE all_mapped;
static volatile LONG ready;
static DWORD WINAPI churn(void *arg) {
    // Hold enough mappings to force concurrent growth beyond the inline table.
    unsigned *held[16];
    for (int i = 0; i < 16; ++i) {
        held[i] = map(i & 1, PAGE_BYTES);
        CHECK(held[i] != L_MAP_FAILED);
        *held[i] = GetCurrentThreadId();
    }
    if (InterlockedIncrement(&ready) == 8) {
        CHECK(g_map_count == 128 && g_map_slots == 128);
        CHECK(SetEvent(all_mapped));
    }
    CHECK(WaitForSingleObject(all_mapped, 10000) == WAIT_OBJECT_0);
    for (int i = 16; i < 256; ++i) {
        unsigned *p = map(i & 1, PAGE_BYTES);
        CHECK(p != L_MAP_FAILED);
        *p = GetCurrentThreadId();
        SwitchToThread();
        CHECK(*p == GetCurrentThreadId());
        CHECK(sh_munmap(p, PAGE_BYTES) == 0);
    }
    for (int i = 0; i < 16; ++i) {
        CHECK(*held[i] == GetCurrentThreadId());
        CHECK(sh_munmap(held[i], PAGE_BYTES) == 0);
    }
    return 0;
}

int main(void) {
    SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX);
    wchar_t name[64];
    swprintf(name, 64, L"mapping-%lu.tmp", GetCurrentProcessId());
    file = CreateFileW(name, GENERIC_READ | GENERIC_WRITE, 0, NULL, CREATE_NEW,
                       FILE_ATTRIBUTE_TEMPORARY | FILE_FLAG_DELETE_ON_CLOSE, NULL);
    CHECK(file != INVALID_HANDLE_VALUE);
    CHECK(SetFilePointer(file, 2 * PAGE_BYTES, NULL, FILE_BEGIN) == 2 * PAGE_BYTES);
    CHECK(SetEndOfFile(file));
    DWORD before, after;
    CHECK(GetProcessHandleCount(GetCurrentProcess(), &before));
    capacity(0);
    capacity(1);
    errors(0);
    errors(1);
    split();
    mixed_range(true);
    mixed_range(false);
    last_page_release(false);
    last_page_release(true);
    fixed_nonwritable();
    // An invalid file offset fails in Windows after reserving a slot.
    CHECK(sh_mmap(NULL, PAGE_BYTES, L_PROT_READ, L_MAP_PRIVATE, 7, 1) == L_MAP_FAILED);
    CHECK(!g_map_count && !g_map_slots);
    all_mapped = CreateEventW(NULL, TRUE, FALSE, NULL);
    CHECK(all_mapped);
    HANDLE workers[8];
    for (int i = 0; i < 8; ++i) {
        workers[i] = CreateThread(NULL, 0, churn, NULL, 0, NULL);
        CHECK(workers[i]);
    }
    CHECK(WaitForMultipleObjects(8, workers, TRUE, 30000) == WAIT_OBJECT_0);
    for (int i = 0; i < 8; ++i) CHECK(CloseHandle(workers[i]));
    CHECK(CloseHandle(all_mapped));
    CHECK(g_maps == g_inline_maps && !g_map_count && !g_map_slots && g_map_capacity == INLINE_MAPS);
    CHECK(GetProcessHandleCount(GetCurrentProcess(), &after) && after == before);
    CHECK(CloseHandle(file));
    printf("failure, retry, partial release and 2048 concurrent-loop maps passed, handles %lu -> %lu\n", before, after);
    return 0;
}
