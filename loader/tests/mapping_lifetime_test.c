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
#define realloc test_realloc
#define VirtualFree test_free
#define UnmapViewOfFile test_unmap
#include "../src/shim_mem.c"
#undef UnmapViewOfFile
#undef VirtualFree
#undef realloc

int g_log_level;
static _Thread_local int err;
static HANDLE file;
int *shim_errno_ptr(void) { return &err; }
int errno_from_win32(unsigned long e) { return e == ERROR_ACCESS_DENIED ? L_EACCES : L_EIO; }
HANDLE fd_to_handle(int fd) { return fd == 7 ? file : INVALID_HANDLE_VALUE; }
HANDLE fd_to_handle_for_write(int fd) { return fd_to_handle(fd); }
void log_msg(int level, const char *tag, const char *fmt, ...) {}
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
    fail_alloc = 1;
    CHECK(map(view, PAGE_BYTES) == L_MAP_FAILED && err == L_ENOMEM);
    fail_alloc = 0;
    void *p = map(view, PAGE_BYTES);
    CHECK(p != L_MAP_FAILED);
    // Fail a growth allocation with older records still live, then reuse the table.
    void *older[COUNT];
    int n = 0;
    fail_alloc = 1;
    for (; n < COUNT; ++n) {
        older[n] = map(view, PAGE_BYTES);
        if (older[n] == L_MAP_FAILED) break;
    }
    CHECK(n < COUNT && err == L_ENOMEM);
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

static DWORD WINAPI churn(void *arg) {
    for (int i = 0; i < 256; ++i) {
        unsigned *p = map(i & 1, PAGE_BYTES);
        CHECK(p != L_MAP_FAILED);
        *p = GetCurrentThreadId();
        SwitchToThread();
        CHECK(*p == GetCurrentThreadId());
        CHECK(sh_munmap(p, PAGE_BYTES) == 0);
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
    HANDLE workers[8];
    for (int i = 0; i < 8; ++i) {
        workers[i] = CreateThread(NULL, 0, churn, NULL, 0, NULL);
        CHECK(workers[i]);
    }
    CHECK(WaitForMultipleObjects(8, workers, TRUE, 30000) == WAIT_OBJECT_0);
    for (int i = 0; i < 8; ++i) CHECK(CloseHandle(workers[i]));
    CHECK(!g_maps && !g_map_count && !g_map_capacity);
    CHECK(GetProcessHandleCount(GetCurrentProcess(), &after) && after == before);
    CHECK(CloseHandle(file));
    printf("failure, retry, partial release and 2048 concurrent-loop maps passed, handles %lu -> %lu\n", before, after);
    return 0;
}
