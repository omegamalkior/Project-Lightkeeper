// pthreads and semaphores on Win32, keeping bionic's struct sizes and static initializers.
//
// bionic x86_64 sizes: pthread_mutex_t 40, pthread_cond_t 48, pthread_rwlock_t 56, pthread_attr_t 56,
// sem_t 4, pthread_once_t 4, pthread_key_t 4. All-zero memory is a valid initial state for each.
#include "common.h"
#include <windows.h>
#include <stdlib.h>
#include <stdio.h>

// ---- threads ----
typedef void *(SYSV *thread_fn)(void *);
enum { WORKER_JOINABLE, WORKER_JOINING, WORKER_DETACHED };
typedef struct pthread_s {
    HANDLE h;
    DWORD tid;
    thread_fn fn;
    void *arg;
    void *ret;
    volatile LONG state, refs;
    char name[16];
} pthread_s;

static _Thread_local pthread_s *t_self;
static _Thread_local pthread_s t_foreign;
static _Thread_local int t_errno;
int *shim_errno_ptr(void) { return &t_errno; }

static pthread_s *self(void) {
    if (t_self) return t_self;
    // Main and CRT threads are never joinable. Their identity needs no heap record or handle.
    if (!t_foreign.tid) {
        t_foreign.tid = GetCurrentThreadId();
        t_foreign.state = WORKER_DETACHED;
    }
    return &t_foreign;
}

static void thread_release(pthread_s *t) {
    if (InterlockedDecrement(&t->refs) == 0) {
        CloseHandle(t->h);
        free(t);
    }
}

// pthread keys: one Win32 TLS slot per key; destructors run when our threads exit.
#define MAX_KEYS 1024
typedef void (SYSV *key_dtor)(void *);
static DWORD g_key_slot[MAX_KEYS];
static key_dtor g_key_dtor[MAX_KEYS];
static volatile LONG g_key_used[MAX_KEYS];
static int g_key_high;
static SRWLOCK g_key_lock = SRWLOCK_INIT;

static void run_key_destructors(void) {
    for (int round = 0; round < 4; round++) {
        bool any = false;
        int k = 0;
        for (;;) {
            key_dtor dtor = NULL;
            void *v = NULL;
            AcquireSRWLockShared(&g_key_lock);
            int high = g_key_high;
            for (; k < high; k++) {
                if (!g_key_used[k] || !g_key_dtor[k]) continue;
                v = TlsGetValue(g_key_slot[k]);
                if (v) {
                    TlsSetValue(g_key_slot[k], NULL);
                    dtor = g_key_dtor[k];
                    k++;
                    break;
                }
            }
            ReleaseSRWLockShared(&g_key_lock);
            if (!dtor) break;
            dtor(v);
            any = true;
        }
        if (!any) break;
    }
}

static void thread_finish(void *ret) {
    pthread_s *t = t_self;
    if (t) t->ret = ret;
    run_key_destructors();
    t_self = NULL;
    if (t) thread_release(t);
}

static DWORD WINAPI thread_start(void *p) {
    pthread_s *t = p;
    ULONG guarantee = 64 * 1024;  // room for the crash handler if this thread overflows its stack
    SetThreadStackGuarantee(&guarantee);
    t_self = t;
    thread_finish(t->fn(t->arg));
    return 0;
}

typedef struct { uint32_t flags; uint32_t pad; void *stack_base; size_t stack_size, guard_size; int32_t policy, priority; char reserved[16]; } l_attr;
_Static_assert(sizeof(l_attr) == 56, "bionic pthread_attr_t is 56 bytes");

static SYSV int sh_pthread_create(pthread_s **out, const l_attr *attr, thread_fn fn, void *arg) {
    pthread_s *t = calloc(1, sizeof *t);
    if (!t) return L_EAGAIN;
    t->fn = fn; t->arg = arg;
    size_t stack = (attr && attr->stack_size) ? attr->stack_size : 1024 * 1024;
    // Linux stacks are mapped in full and can be touched anywhere; Windows only grows a stack one guard
    // page at a time. Game functions allocate frames of 256 KB+ without stack probes, so the whole
    // stack is committed up front (commit charge only; pages are not touched). Windows GPU drivers also
    // run on these threads and need more than Android's small worker stacks.
    if (stack < 4 * 1024 * 1024) stack = 4 * 1024 * 1024;
    t->state = attr && (attr->flags & 1) ? WORKER_DETACHED : WORKER_JOINABLE;
    // The worker may finish (or detach itself) before CreateThread returns.
    // Hold one ref each for publication, execution and the right to join/detach.
    t->refs = t->state == WORKER_JOINABLE ? 3 : 2;
    t->h = CreateThread(NULL, stack, thread_start, t, 0 /* dwStackSize = committed size */, &t->tid);
    if (!t->h) { free(t); return L_EAGAIN; }
    *out = t;
    LOGD("pthread_create -> tid %lu (stack %zu KB, fn %p)", t->tid, stack / 1024, (void *)fn);
    thread_release(t);
    return 0;
}
static SYSV int sh_pthread_join(pthread_s *t, void **ret) {
    if (!t || t == t_self || InterlockedCompareExchange(&t->state, WORKER_JOINING, WORKER_JOINABLE) != WORKER_JOINABLE)
        return L_EINVAL;
    if (WaitForSingleObject(t->h, INFINITE) != WAIT_OBJECT_0) {
        InterlockedExchange(&t->state, WORKER_JOINABLE);
        return L_EINVAL;
    }
    if (ret) *ret = t->ret;
    thread_release(t);
    return 0;
}
static SYSV int sh_pthread_detach(pthread_s *t) {
    if (!t || InterlockedCompareExchange(&t->state, WORKER_DETACHED, WORKER_JOINABLE) != WORKER_JOINABLE)
        return L_EINVAL;
    thread_release(t);
    return 0;
}
static SYSV pthread_s *sh_pthread_self(void) { return self(); }
static SYSV int sh_pthread_equal(pthread_s *a, pthread_s *b) { return a == b; }
static SYSV void sh_pthread_exit(void *ret) {
    thread_finish(ret);
    ExitThread(0);
}
// A new worker can run before CreateThread writes the creator's output ID.
static DWORD worker_tid(pthread_s *t) {
    return t == t_self ? GetCurrentThreadId() : t->tid;
}
static SYSV int sh_pthread_gettid_np(pthread_s *t) { return (int)worker_tid(t); }
static SYSV int sh_pthread_setname_np(pthread_s *t, const char *name) {
    // A detached worker can finish during conversion or the Windows calls.
    DWORD tid = worker_tid(t);
    wchar_t w[64];
    utf8_to_w(name, w, 64);
    HANDLE h = OpenThread(THREAD_SET_LIMITED_INFORMATION, FALSE, tid);
    if (h) { SetThreadDescription(h, w); CloseHandle(h); }
    LOGD("thread %lu named \"%s\"", tid, name);
    return 0;
}
static SYSV int sh_pthread_kill(pthread_s *t, int sig) { return sig == 0 ? 0 : L_ENOSYS; }
static SYSV int sh_pthread_sigmask(int how, const void *set, void *old) { return 0; }
static SYSV int sh_pthread_atfork(void *a, void *b, void *c) { return 0; }
static SYSV int sh_pthread_getschedparam(pthread_s *t, int *policy, int *param) { *policy = 0; *param = 0; return 0; }
static SYSV int sh_pthread_setschedparam(pthread_s *t, int policy, const int *param) { return 0; }
static SYSV int sh_pthread_getcpuclockid(pthread_s *t, int *clk) { *clk = 3; return 0; }

static SYSV int sh_pthread_attr_init(l_attr *a) { memset(a, 0, sizeof *a); a->stack_size = 1024 * 1024; a->guard_size = 4096; return 0; }
static SYSV int sh_pthread_attr_destroy(l_attr *a) { return 0; }
static SYSV int sh_pthread_attr_setdetachstate(l_attr *a, int s) { if (s) a->flags |= 1; else a->flags &= ~1u; return 0; }
static SYSV int sh_pthread_attr_setstacksize(l_attr *a, size_t s) { a->stack_size = s; return 0; }
static SYSV int sh_pthread_attr_setschedpolicy(l_attr *a, int p) { a->policy = p; return 0; }
static SYSV int sh_pthread_attr_setscope(l_attr *a, int s) { return 0; }

// ---- keys ----
static SYSV int sh_pthread_key_create(uint32_t *key, key_dtor d) {
    AcquireSRWLockExclusive(&g_key_lock);
    for (int k = 0; k < MAX_KEYS; k++) {
        if (!g_key_used[k]) {
            DWORD slot = TlsAlloc();
            if (slot == TLS_OUT_OF_INDEXES) { ReleaseSRWLockExclusive(&g_key_lock); return L_EAGAIN; }
            g_key_slot[k] = slot;
            g_key_dtor[k] = d;
            g_key_used[k] = 1;
            if (k + 1 > g_key_high) g_key_high = k + 1;
            ReleaseSRWLockExclusive(&g_key_lock);
            *key = (uint32_t)k;
            return 0;
        }
    }
    ReleaseSRWLockExclusive(&g_key_lock);
    return L_EAGAIN;
}
static SYSV int sh_pthread_key_delete(uint32_t k) {
    if (k >= MAX_KEYS) return L_EINVAL;
    AcquireSRWLockExclusive(&g_key_lock);
    if (!g_key_used[k]) { ReleaseSRWLockExclusive(&g_key_lock); return L_EINVAL; }
    DWORD slot = g_key_slot[k];
    g_key_used[k] = 0;
    g_key_dtor[k] = NULL;
    TlsFree(slot);
    while (g_key_high > 0 && !g_key_used[g_key_high - 1]) g_key_high--;
    ReleaseSRWLockExclusive(&g_key_lock);
    return 0;
}
static SYSV void *sh_pthread_getspecific(uint32_t k) {
    if (k >= MAX_KEYS) return NULL;
    DWORD e = GetLastError();
    void *v = NULL;
    AcquireSRWLockShared(&g_key_lock);
    if (g_key_used[k]) v = TlsGetValue(g_key_slot[k]);
    ReleaseSRWLockShared(&g_key_lock);
    SetLastError(e);
    return v;
}
static SYSV int sh_pthread_setspecific(uint32_t k, const void *v) {
    if (k >= MAX_KEYS) return L_EINVAL;
    AcquireSRWLockShared(&g_key_lock);
    int rc = g_key_used[k] ? (TlsSetValue(g_key_slot[k], (void *)v), 0) : L_EINVAL;
    ReleaseSRWLockShared(&g_key_lock);
    return rc;
}

// ---- once ----
typedef void (SYSV *once_fn)(void);
static SYSV int sh_pthread_once(volatile LONG *once, once_fn fn) {
    if (*once == 2) return 0;
    if (InterlockedCompareExchange(once, 1, 0) == 0) {
        fn();
        InterlockedExchange(once, 2);
        WakeByAddressAll((void *)once);
        return 0;
    }
    LONG v;
    while ((v = *once) == 1) WaitOnAddress(once, &v, sizeof v, INFINITE);
    return 0;
}

// ---- mutex: int type at offset 0 (bionic initializers), our CRITICAL_SECTION* at offset 8 ----
typedef struct { volatile int32_t state; int32_t pad; CRITICAL_SECTION *volatile cs; char rest[24]; } l_mutex;
_Static_assert(sizeof(l_mutex) == 40, "bionic pthread_mutex_t is 40 bytes");

static CRITICAL_SECTION *mutex_cs(l_mutex *m) {
    CRITICAL_SECTION *cs = m->cs;
    if (cs) return cs;
    CRITICAL_SECTION *n = malloc(sizeof *n);
    InitializeCriticalSectionAndSpinCount(n, 1000);
    if (InterlockedCompareExchangePointer((void *volatile *)&m->cs, n, NULL) != NULL) {
        DeleteCriticalSection(n);
        free(n);
    }
    return m->cs;
}
static SYSV int sh_pthread_mutex_init(l_mutex *m, const int *attr) {
    memset(m, 0, sizeof *m);
    if (attr) m->state = *attr;
    return 0;
}
static SYSV int sh_pthread_mutex_destroy(l_mutex *m) {
    CRITICAL_SECTION *cs = m->cs;
    if (cs) { DeleteCriticalSection(cs); free(cs); m->cs = NULL; }
    return 0;
}
static SYSV int sh_pthread_mutex_lock(l_mutex *m) { EnterCriticalSection(mutex_cs(m)); return 0; }
static SYSV int sh_pthread_mutex_trylock(l_mutex *m) { return TryEnterCriticalSection(mutex_cs(m)) ? 0 : L_EBUSY; }
static SYSV int sh_pthread_mutex_unlock(l_mutex *m) { LeaveCriticalSection(mutex_cs(m)); return 0; }
// CRITICAL_SECTIONs are always recursive, so every mutex type works (errorcheck semantics not enforced).
static SYSV int sh_pthread_mutexattr_init(int *a) { *a = 0; return 0; }
static SYSV int sh_pthread_mutexattr_destroy(int *a) { return 0; }
static SYSV int sh_pthread_mutexattr_settype(int *a, int type) { *a = type; return 0; }
static SYSV int sh_pthread_mutexattr_setpshared(int *a, int s) { return 0; }

// ---- condition variables: CONDITION_VARIABLE at offset 0 (zero-initialized), clock id at offset 8 ----
typedef struct { CONDITION_VARIABLE cv; int32_t clock; char rest[36]; } l_cond;
_Static_assert(sizeof(l_cond) == 48, "bionic pthread_cond_t is 48 bytes");

int64_t shim_clock_ns(int clk);
static SYSV int sh_pthread_cond_init(l_cond *c, const int *attr) {
    memset(c, 0, sizeof *c);
    c->clock = attr ? *attr : 0;
    return 0;
}
static SYSV int sh_pthread_cond_destroy(l_cond *c) { return 0; }
static SYSV int sh_pthread_cond_signal(l_cond *c) { WakeConditionVariable(&c->cv); return 0; }
static SYSV int sh_pthread_cond_broadcast(l_cond *c) { WakeAllConditionVariable(&c->cv); return 0; }
static SYSV int sh_pthread_cond_wait(l_cond *c, l_mutex *m) {
    SleepConditionVariableCS(&c->cv, mutex_cs(m), INFINITE);
    return 0;
}
typedef struct { int64_t tv_sec, tv_nsec; } l_timespec;
static DWORD ms_until(int clk, const l_timespec *abs) {
    int64_t target = abs->tv_sec * 1000000000LL + abs->tv_nsec, now = shim_clock_ns(clk);
    if (target <= now) return 0;
    int64_t ms = (target - now + 999999) / 1000000;
    return ms > 0x7ffffffe ? 0x7ffffffe : (DWORD)ms;
}
static SYSV int sh_pthread_cond_timedwait(l_cond *c, l_mutex *m, const l_timespec *abs) {
    if (!SleepConditionVariableCS(&c->cv, mutex_cs(m), ms_until(c->clock, abs)))
        return GetLastError() == ERROR_TIMEOUT ? L_ETIMEDOUT : L_EINVAL;
    return 0;
}
static SYSV int sh_pthread_condattr_init(int *a) { *a = 0; return 0; }
static SYSV int sh_pthread_condattr_destroy(int *a) { return 0; }
static SYSV int sh_pthread_condattr_setclock(int *a, int clk) { *a = clk; return 0; }

// ---- rwlock: SRWLOCK at offset 0, exclusive owner tid at offset 8 ----
typedef struct { SRWLOCK lock; volatile DWORD writer; char rest[44]; } l_rwlock;
_Static_assert(sizeof(l_rwlock) == 56, "bionic pthread_rwlock_t is 56 bytes");
static SYSV int sh_pthread_rwlock_init(l_rwlock *r, const void *a) { memset(r, 0, sizeof *r); return 0; }
static SYSV int sh_pthread_rwlock_destroy(l_rwlock *r) { return 0; }
static SYSV int sh_pthread_rwlock_rdlock(l_rwlock *r) { AcquireSRWLockShared(&r->lock); return 0; }
static SYSV int sh_pthread_rwlock_wrlock(l_rwlock *r) { AcquireSRWLockExclusive(&r->lock); r->writer = GetCurrentThreadId(); return 0; }
static SYSV int sh_pthread_rwlock_unlock(l_rwlock *r) {
    if (r->writer == GetCurrentThreadId()) { r->writer = 0; ReleaseSRWLockExclusive(&r->lock); }
    else ReleaseSRWLockShared(&r->lock);
    return 0;
}

// ---- semaphores: the 4-byte sem_t holds the count; waiters sleep on its address ----
static SYSV int sh_sem_init(volatile LONG *s, int pshared, unsigned v) { *s = (LONG)v; return 0; }
static SYSV int sh_sem_destroy(volatile LONG *s) { return 0; }
static SYSV int sh_sem_post(volatile LONG *s) { InterlockedIncrement(s); WakeByAddressSingle((void *)s); return 0; }
static SYSV int sh_sem_trywait(volatile LONG *s) {
    LONG v = *s;
    while (v > 0) {
        LONG o = InterlockedCompareExchange(s, v - 1, v);
        if (o == v) return 0;
        v = o;
    }
    SET_ERRNO(L_EAGAIN);
    return -1;
}
static SYSV int sh_sem_wait(volatile LONG *s) {
    for (;;) {
        if (sh_sem_trywait(s) == 0) return 0;
        LONG zero = 0;
        WaitOnAddress(s, &zero, sizeof zero, INFINITE);
    }
}
static SYSV int sh_sem_timedwait(volatile LONG *s, const l_timespec *abs) {
    for (;;) {
        if (sh_sem_trywait(s) == 0) return 0;
        DWORD ms = ms_until(0, abs);
        if (!ms) { SET_ERRNO(L_ETIMEDOUT); return -1; }
        LONG zero = 0;
        WaitOnAddress(s, &zero, sizeof zero, ms);
    }
}

const shim_entry shims_pthread[] = {
    SHIM(pthread_create), SHIM(pthread_join), SHIM(pthread_detach), SHIM(pthread_self), SHIM(pthread_equal),
    SHIM(pthread_exit), SHIM(pthread_gettid_np), SHIM(pthread_setname_np), SHIM(pthread_kill), SHIM(pthread_sigmask),
    SHIM(pthread_atfork), SHIM(pthread_getschedparam), SHIM(pthread_setschedparam), SHIM(pthread_getcpuclockid),
    SHIM(pthread_attr_init), SHIM(pthread_attr_destroy), SHIM(pthread_attr_setdetachstate),
    SHIM(pthread_attr_setstacksize), SHIM(pthread_attr_setschedpolicy), SHIM(pthread_attr_setscope),
    SHIM(pthread_key_create), SHIM(pthread_key_delete), SHIM(pthread_getspecific), SHIM(pthread_setspecific),
    SHIM(pthread_once),
    SHIM(pthread_mutex_init), SHIM(pthread_mutex_destroy), SHIM(pthread_mutex_lock), SHIM(pthread_mutex_trylock),
    SHIM(pthread_mutex_unlock), SHIM(pthread_mutexattr_init), SHIM(pthread_mutexattr_destroy),
    SHIM(pthread_mutexattr_settype), SHIM(pthread_mutexattr_setpshared),
    SHIM(pthread_cond_init), SHIM(pthread_cond_destroy), SHIM(pthread_cond_signal), SHIM(pthread_cond_broadcast),
    SHIM(pthread_cond_wait), SHIM(pthread_cond_timedwait), SHIM(pthread_condattr_init),
    SHIM(pthread_condattr_destroy), SHIM(pthread_condattr_setclock),
    SHIM(pthread_rwlock_init), SHIM(pthread_rwlock_destroy), SHIM(pthread_rwlock_rdlock),
    SHIM(pthread_rwlock_wrlock), SHIM(pthread_rwlock_unlock),
    SHIM(sem_init), SHIM(sem_destroy), SHIM(sem_post), SHIM(sem_trywait), SHIM(sem_wait), SHIM(sem_timedwait),
    { 0 }
};
