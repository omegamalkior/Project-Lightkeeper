// Standalone Windows test. Track only the shim's worker allocations and handles.
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d: %s\n", __LINE__, #x); ExitProcess(1); } } while (0)
static volatile LONG records, handles, destructors;
static int fail_alloc, fail_start, fail_wait, finish_before_publish;
static HANDLE observer, gate;
static void *held_record;
static DWORD name_tid;
static int exit_in_utf8, descriptions, name_closes;

static void *record_alloc(size_t count, size_t size) {
    if (fail_alloc) return NULL;
    void *p = calloc(count, size);
    if (p) InterlockedIncrement(&records);
    return p;
}
static void record_free(void *p) {
    if (p) CHECK(InterlockedDecrement(&records) >= 0);
    // In naming tests keep the storage allocated after logical retirement.
    if (p != held_record) free(p);
}

static HANDLE start_worker(LPSECURITY_ATTRIBUTES sa, SIZE_T size, LPTHREAD_START_ROUTINE fn,
                           void *arg, DWORD flags, DWORD *tid) {
    if (fail_start) return NULL;
    // Model the worker running before the creator receives the thread ID.
    DWORD id;
    HANDLE h = CreateThread(sa, size, fn, arg, flags, finish_before_publish ? &id : tid);
    CHECK(h != NULL);
    InterlockedIncrement(&handles);
    // Never dereference a detached ID after it could have expired.
    CHECK(DuplicateHandle(GetCurrentProcess(), h, GetCurrentProcess(), &observer,
                          SYNCHRONIZE, FALSE, 0));
    if (finish_before_publish) {
        CHECK(WaitForSingleObject(observer, 10000) == WAIT_OBJECT_0);
        *tid = id;
    }
    return h;
}
static BOOL close_worker(HANDLE h) {
    if (h == &descriptions) { ++name_closes; return TRUE; }
    CHECK(CloseHandle(h));
    CHECK(InterlockedDecrement(&handles) >= 0);
    return TRUE;
}
static DWORD wait_worker(HANDLE h, DWORD ms) {
    return fail_wait ? WAIT_FAILED : WaitForSingleObject(h, ms);
}

// Naming uses a synthetic handle. No operating system thread is renamed.
static HANDLE open_name(DWORD access, BOOL inherit, DWORD tid) {
    CHECK(access == THREAD_SET_LIMITED_INFORMATION && !inherit);
    name_tid = tid;
    return &descriptions;
}
static HRESULT describe(HANDLE h, PCWSTR text);

#define OpenThread open_name
#define SetThreadDescription describe
#define CreateThread start_worker
#define CloseHandle close_worker
#define WaitForSingleObject wait_worker
#define calloc record_alloc
#define free record_free
#include "../src/shim_pthread.c"
#undef free
#undef calloc
#undef WaitForSingleObject
#undef CloseHandle
#undef CreateThread
#undef SetThreadDescription
#undef OpenThread

int g_log_level;
void log_msg(int level, const char *tag, const char *fmt, ...) {}
static void finish_named_worker(void) {
    CHECK(SetEvent(gate));
    CHECK(WaitForSingleObject(observer, 10000) == WAIT_OBJECT_0);
    CHECK(held_record && !handles && !records);
    // Zero the retired storage to expose a delayed ID read or cache write.
    memset(held_record, 0, sizeof(pthread_s));
}
int utf8_to_w(const char *s, wchar_t *out, int n) {
    if (exit_in_utf8) finish_named_worker();
    return MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, s, -1, out, n);
}
static HRESULT describe(HANDLE h, PCWSTR text) {
    CHECK(h == &descriptions && !wcscmp(text, L"worker"));
    ++descriptions;
    if (!exit_in_utf8) finish_named_worker();
    return S_OK;
}
int64_t shim_clock_ns(int clk) { ExitProcess(2); }

enum mode { JOIN, BORN_DETACHED, DETACH_RUNNING, DETACH_FINISHED, SELF_DETACH, RACE };
static uint32_t key;
static int token;
static SYSV void destroy(void *p) {
    CHECK(p == sh_pthread_self());
    InterlockedIncrement(&destructors);
}
static SYSV void *worker(void *arg) {
    unsigned flags = (unsigned)(uintptr_t)arg;
    enum mode mode = (enum mode)(flags >> 1);
    pthread_s *me = sh_pthread_self();
    CHECK(me != NULL);
    CHECK((DWORD)sh_pthread_gettid_np(me) == GetCurrentThreadId());
    CHECK(sh_pthread_setspecific(key, me) == 0);
    if (mode == SELF_DETACH) CHECK(sh_pthread_detach(me) == 0);
    if (mode == DETACH_RUNNING) CHECK(WaitForSingleObject(gate, 10000) == WAIT_OBJECT_0);
    if (flags & 1) sh_pthread_exit(&token);
    return &token;
}
static void run(enum mode mode, int explicit_exit, int early) {
    LONG before = destructors;
    l_attr attr;
    CHECK(sh_pthread_attr_init(&attr) == 0);
    CHECK(sh_pthread_attr_setdetachstate(&attr, mode == BORN_DETACHED) == 0);
    if (mode == DETACH_RUNNING) CHECK(ResetEvent(gate));
    finish_before_publish = early;
    pthread_s *t;
    void *arg = (void *)(uintptr_t)(2 * mode + explicit_exit);
    CHECK(sh_pthread_create(&t, &attr, worker, arg) == 0);
    if (mode == JOIN) {
        void *result = NULL;
        if (early) {
            fail_wait = 1;
            CHECK(sh_pthread_join(t, &result) != 0 && !result);
            fail_wait = 0;
        }
        CHECK(sh_pthread_join(t, &result) == 0 && result == &token);
    } else if (mode == DETACH_RUNNING) {
        CHECK(sh_pthread_detach(t) == 0);
        // The worker is blocked, so its identity is still valid.
        CHECK(sh_pthread_detach(t) == L_EINVAL && sh_pthread_join(t, NULL) == L_EINVAL);
        CHECK(SetEvent(gate));
    } else if (mode == RACE) {
        CHECK(sh_pthread_detach(t) == 0);
    }
    CHECK(WaitForSingleObject(observer, 10000) == WAIT_OBJECT_0);
    if (mode == DETACH_FINISHED) CHECK(sh_pthread_detach(t) == 0);
    CHECK(CloseHandle(observer));
    CHECK(destructors == before + 1);
    if (handles || records)
        fprintf(stderr, "mode %d: %ld worker handles, %ld records outstanding\n", mode, handles, records);
    CHECK(handles == 0 && records == 0);
}

static int naming(bool during_conversion) {
    LONG before = destructors;
    CHECK(ResetEvent(gate));
    finish_before_publish = 0;
    exit_in_utf8 = during_conversion;
    descriptions = name_closes = 0;
    name_tid = 0;
    pthread_s *t;
    void *arg = (void *)(uintptr_t)(2 * DETACH_RUNNING);
    CHECK(sh_pthread_create(&t, NULL, worker, arg) == 0);
    CHECK(sh_pthread_detach(t) == 0);
    // The gate keeps this detached worker live until the selected callback.
    DWORD expected = t->tid;
    CHECK(expected != 0);
    held_record = t;
    CHECK(sh_pthread_setname_np(t, "worker") == 0);
    CHECK(descriptions == 1 && name_closes == 1 && destructors == before + 1);
    CHECK(CloseHandle(observer));
    const unsigned char zero[sizeof(pthread_s)] = {0};
    int unchanged = memcmp(held_record, zero, sizeof zero) == 0;
    free(held_record);
    held_record = NULL;
    printf("exit during %s: original ID=%d retired record unchanged=%d\n",
           during_conversion ? "conversion" : "description", name_tid == expected, unchanged);
    return name_tid == expected && unchanged;
}

static void concurrent_workers(void) {
    HANDLE batch[16];
    l_attr attr;
    CHECK(sh_pthread_attr_init(&attr) == 0);
    CHECK(sh_pthread_attr_setdetachstate(&attr, 1) == 0);
    CHECK(ResetEvent(gate));
    finish_before_publish = 0;
    LONG before = destructors;
    for (int i = 0; i < 16; ++i) {
        pthread_s *t;
        void *arg = (void *)(uintptr_t)(2 * DETACH_RUNNING + (i & 1));
        CHECK(sh_pthread_create(&t, &attr, worker, arg) == 0);
        batch[i] = observer;
    }
    CHECK(records == 16 && handles == 16);
    CHECK(SetEvent(gate));
    CHECK(WaitForMultipleObjects(16, batch, TRUE, 10000) == WAIT_OBJECT_0);
    for (int i = 0; i < 16; ++i) CHECK(CloseHandle(batch[i]));
    CHECK(!records && !handles && destructors == before + 16);
}

static uint32_t self_delete_key;
static volatile LONG self_delete_hits, key_race_stop, key_race_active = -1, key_race_dtors;
static SYSV void self_delete_dtor(void *v) {
    (void)v;
    if (sh_pthread_key_delete(self_delete_key) == 0) InterlockedIncrement(&self_delete_hits);
    uint32_t tmp = 0;
    if (sh_pthread_key_create(&tmp, NULL) == 0) CHECK(sh_pthread_key_delete(tmp) == 0);
}
static SYSV void *self_delete_worker(void *arg) {
    (void)arg;
    CHECK(sh_pthread_setspecific(self_delete_key, (void *)0x5678) == 0);
    return NULL;
}
static SYSV void key_race_dtor(void *v) { (void)v; InterlockedIncrement(&key_race_dtors); }
static SYSV void *key_race_worker(void *arg) {
    (void)arg;
    LONG k = InterlockedCompareExchange(&key_race_active, -1, -1);
    if (k >= 0) (void)sh_pthread_setspecific((uint32_t)k, (void *)0x1234);
    return NULL;
}
static DWORD WINAPI key_race_churn(void *arg) {
    (void)arg;
    while (!InterlockedCompareExchange(&key_race_stop, 0, 0)) {
        uint32_t k = 0;
        if (sh_pthread_key_create(&k, key_race_dtor) == 0) {
            InterlockedExchange(&key_race_active, (LONG)k);
            SwitchToThread();
            InterlockedExchange(&key_race_active, -1);
            CHECK(sh_pthread_key_delete(k) == 0);
        }
    }
    return 0;
}
static void key_lifecycle_stress(void) {
    self_delete_hits = 0;
    CHECK(sh_pthread_key_create(&self_delete_key, self_delete_dtor) == 0);
    pthread_s *rt = NULL;
    CHECK(sh_pthread_create(&rt, NULL, self_delete_worker, NULL) == 0);
    CHECK(sh_pthread_join(rt, NULL) == 0 && self_delete_hits == 1);
    CHECK(CloseHandle(observer));
    key_race_stop = 0;
    key_race_active = -1;
    key_race_dtors = 0;
    HANDLE churn = CreateThread(NULL, 0, key_race_churn, NULL, 0, NULL);
    CHECK(churn);
    for (int i = 0; i < 200; ++i) {
        pthread_s *t = NULL;
        CHECK(sh_pthread_create(&t, NULL, key_race_worker, NULL) == 0);
        CHECK(sh_pthread_join(t, NULL) == 0);
        CHECK(CloseHandle(observer));
    }
    InterlockedExchange(&key_race_stop, 1);
    CHECK(WaitForSingleObject(churn, 10000) == WAIT_OBJECT_0 && CloseHandle(churn));
    CHECK(g_key_high == (int)key + 1);
}

int main(void) {
    SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX);
    gate = CreateEventW(NULL, TRUE, FALSE, NULL);
    CHECK(gate && sh_pthread_key_create(&key, destroy) == 0);
    run(JOIN, 0, 0);
    DWORD before, after;
    CHECK(GetProcessHandleCount(GetCurrentProcess(), &before));
    pthread_s *foreign = sh_pthread_self();
    CHECK(foreign == sh_pthread_self() && foreign->tid == GetCurrentThreadId());
    CHECK(sh_pthread_detach(foreign) == L_EINVAL);
    int conversion = naming(true);
    int description = naming(false);
    fflush(stdout);
    CHECK(conversion && description);
    for (int mode = JOIN; mode <= RACE; ++mode) {
        for (int i = 0; i < 1000; ++i) {
            int early = (mode == JOIN || mode == BORN_DETACHED || mode == SELF_DETACH) && (i & 2);
            run((enum mode)mode, i & 1, early);
        }
    }
    concurrent_workers();
    key_lifecycle_stress();
    pthread_s *t = NULL;
    fail_start = 1;
    CHECK(sh_pthread_create(&t, NULL, worker, NULL) == L_EAGAIN && !t);
    fail_start = 0;
    fail_alloc = 1;
    CHECK(sh_pthread_create(&t, NULL, worker, NULL) == L_EAGAIN && !t);
    CHECK(!handles && !records);
    CHECK(GetProcessHandleCount(GetCurrentProcess(), &after) && after == before);
    CHECK(sh_pthread_key_delete(key) == 0 && CloseHandle(gate));
    printf("6000 worker cases, 2 naming cases and 16 concurrent workers passed, %ld destructors including warmup, handles %lu -> %lu\n",
           destructors, before, after);
    return 0;
}
