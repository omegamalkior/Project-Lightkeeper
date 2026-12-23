// Process/system information, signals, scheduling, syscall(), properties and randomness.
#include "common.h"
#include "language.h"
#include <windows.h>
#include <bcrypt.h>
#include <stdio.h>
#include <stdlib.h>

#define APP_UID 10050

static int ncpu(void) { SYSTEM_INFO si; GetSystemInfo(&si); return (int)si.dwNumberOfProcessors; }

// bionic sysconf names
static SYSV int64_t sh_sysconf(int name) {
    switch (name) {
    case 0x0027: case 0x0028: return 4096;                 // _SC_PAGESIZE / _SC_PAGE_SIZE
    case 0x0060: case 0x0061: return ncpu();               // _SC_NPROCESSORS_CONF / _ONLN
    case 0x0006: return 100;                               // _SC_CLK_TCK
    case 0x0062: case 0x0063: {                            // _SC_PHYS_PAGES / _SC_AVPHYS_PAGES
        MEMORYSTATUSEX ms = { sizeof ms };
        GlobalMemoryStatusEx(&ms);
        return (int64_t)((name == 0x62 ? ms.ullTotalPhys : ms.ullAvailPhys) / 4096);
    }
    case 0x0007: return 32768;                             // _SC_OPEN_MAX
    case 0x0002: return 2097152;                           // _SC_ARG_MAX
    default: LOGD("sysconf(%#x) unknown -> -1", name); SET_ERRNO(L_EINVAL); return -1;
    }
}
static SYSV int64_t sh_pathconf(const char *p, int n) { return n == 3 /* _PC_NAME_MAX */ ? 255 : 4096; }
static SYSV int64_t sh_fpathconf(int fd, int n) { return n == 3 ? 255 : 4096; }

static uint8_t g_at_random[16];
static SYSV uint64_t sh_getauxval(uint64_t type) {
    switch (type) {
    case 6: return 4096;                                   // AT_PAGESZ
    case 16: return 0x178bfbff;                            // AT_HWCAP (cpuid edx)
    case 26: return 0;                                     // AT_HWCAP2
    case 23: return 0;                                     // AT_SECURE
    case 25: return (uint64_t)(uintptr_t)g_at_random;      // AT_RANDOM
    case 15: return (uint64_t)(uintptr_t)"x86_64";         // AT_PLATFORM
    case 11: case 12: return APP_UID;                      // AT_UID / AT_EUID
    case 13: case 14: return APP_UID;                      // AT_GID / AT_EGID
    default: SET_ERRNO(L_ENOENT); return 0;
    }
}

typedef struct { char sysname[65], nodename[65], release[65], version[65], machine[65], domainname[65]; } l_utsname;
static SYSV int sh_uname(l_utsname *u) {
    memset(u, 0, sizeof *u);
    strcpy(u->sysname, "Linux");
    strcpy(u->nodename, "localhost");
    strcpy(u->release, "5.15.0-android14");
    strcpy(u->version, "#1 SMP PREEMPT");
    strcpy(u->machine, "x86_64");
    strcpy(u->domainname, "localdomain");
    return 0;
}
static SYSV int sh_gethostname(char *b, size_t n) { snprintf(b, n, "localhost"); return 0; }

// ---- identity ----
static SYSV int sh_getpid(void) { return (int)GetCurrentProcessId(); }
static SYSV int sh_gettid(void) { return (int)GetCurrentThreadId(); }
static SYSV uint32_t sh_getuid(void) { return APP_UID; }
static SYSV int sh_getpgrp(void) { return (int)GetCurrentProcessId(); }
static SYSV int sh_getpgid(int pid) { return (int)GetCurrentProcessId(); }
static SYSV int sh_getsid(int pid) { return (int)GetCurrentProcessId(); }
static SYSV int sh_getresuid(uint32_t *r, uint32_t *e, uint32_t *s) { *r = *e = *s = APP_UID; return 0; }
static SYSV int sh_getgroups(int n, uint32_t *list) { if (n > 0) list[0] = APP_UID; return 1; }
static SYSV int sh_zero(void) { return 0; }        // set*id, setpgid, setsid, nice, setpriority, ...
static SYSV int sh_getpriority(int w, int who) { return 0; }
static SYSV char *sh_getlogin(void) { return "u0_a50"; }

typedef struct { uint64_t cur, max; } l_rlimit;
static SYSV int sh_getrlimit(int res, l_rlimit *r) {
    r->cur = r->max = (uint64_t)-1;
    if (res == 3) { r->cur = 8 << 20; }           // RLIMIT_STACK
    if (res == 7) { r->cur = r->max = 32768; }    // RLIMIT_NOFILE
    return 0;
}
static SYSV int sh_setrlimit(int res, const l_rlimit *r) { return 0; }
static SYSV int sh_getrusage(int who, void *ru) { memset(ru, 0, 144); return 0; }

// ---- signals (no delivery; the game's handlers are recorded but never called) ----
static SYSV int sh_sigaction(int sig, const void *act, void *old) {
    if (old) memset(old, 0, 32);
    LOGD("sigaction(%d) ignored", sig);
    return 0;
}
static SYSV void *sh_signal(int sig, void *h) { LOGD("signal(%d) ignored", sig); return NULL; }
static SYSV int sh_sigemptyset(uint64_t *s) { *s = 0; return 0; }
static SYSV int sh_sigfillset(uint64_t *s) { *s = ~0ull; return 0; }
static SYSV int sh_sigaddset(uint64_t *s, int n) { if (n > 0 && n <= 64) *s |= 1ull << (n - 1); return 0; }
static SYSV int sh_sigismember(const uint64_t *s, int n) { return (n > 0 && n <= 64) ? (int)((*s >> (n - 1)) & 1) : 0; }
static SYSV int sh_sigpending(uint64_t *s) { *s = 0; return 0; }
static SYSV int sh_sigaltstack(const void *ss, void *old) { if (old) memset(old, 0, 24); return 0; }
static SYSV int sh_sigwait(const uint64_t *s, int *sig) { Sleep(INFINITE); return 0; }
static SYSV int sh_raise(int sig) {
    char why[64];
    snprintf(why, sizeof why, "raise(%d)", sig);
    if (sig == 6 || sig == 11 || sig == 4 || sig == 7 || sig == 8) shim_abort(why);
    LOGW("%s ignored", why);
    return 0;
}
static SYSV int sh_kill(int pid, int sig) {
    if (sig == 0) return 0;
    if (pid == (int)GetCurrentProcessId() || pid == 0) return sh_raise(sig);
    SET_ERRNO(L_EPERM);
    return -1;
}
static SYSV int sh_pause(void) { Sleep(INFINITE); return 0; }
static SYSV int sh___libc_current_sigrtmin(void) { return 34; }
static SYSV int sh___libc_current_sigrtmax(void) { return 64; }

// ---- processes: not supported ----
static SYSV int sh_enosys(void) { SET_ERRNO(L_ENOSYS); return -1; }

// ---- scheduling ----
static SYSV int sh_sched_yield(void) { SwitchToThread(); return 0; }
static SYSV int sh_sched_getaffinity(int pid, size_t sz, uint8_t *mask) {
    memset(mask, 0, sz);
    for (int i = 0; i < ncpu() && i / 8 < (int)sz; i++) mask[i / 8] |= (uint8_t)(1 << (i % 8));
    return 0;
}
static SYSV int sh_sched_setaffinity(int pid, size_t sz, const uint8_t *mask) { return 0; }
static SYSV int sh_sched_get_priority_max(int p) { return p == 0 ? 0 : 99; }
static SYSV int sh_sched_get_priority_min(int p) { return p == 0 ? 0 : 1; }
static SYSV int sh_sched_getparam(int pid, int *p) { *p = 0; return 0; }
static SYSV int sh_sched_rr_get_interval(int pid, int64_t *ts) { ts[0] = 0; ts[1] = 10000000; return 0; }
static SYSV void *sh___sched_cpualloc(size_t count) { return shim_calloc(1, (count + 63) / 64 * 8); }
static SYSV void sh___sched_cpufree(void *p) { shim_free(p); }
static SYSV int sh___sched_cpucount(size_t sz, const uint64_t *set) {
    int n = 0;
    for (size_t i = 0; i < sz / 8; i++) n += __builtin_popcountll(set[i]);
    return n;
}

// ---- fd_set helpers (fortified FD_SET/FD_ISSET) ----
static SYSV void sh___FD_SET_chk(int fd, uint64_t *set, size_t sz) { set[fd / 64] |= 1ull << (fd % 64); }
static SYSV int sh___FD_ISSET_chk(int fd, const uint64_t *set, size_t sz) { return (int)((set[fd / 64] >> (fd % 64)) & 1); }

// ---- randomness ----
static void random_bytes(void *b, size_t n) { BCryptGenRandom(NULL, b, (ULONG)n, BCRYPT_USE_SYSTEM_PREFERRED_RNG); }
static SYSV void sh_arc4random_buf(void *b, size_t n) { random_bytes(b, n); }
static SYSV int sh_getentropy(void *b, size_t n) { random_bytes(b, n); return 0; }

// ---- syscall(): the handful of numbers bionic code calls directly (x86_64 numbering) ----
int shim_open_fd(const char *path, int flags, int mode);
int64_t shim_fd_read(int fd, void *buf, size_t n);
int64_t shim_fd_write(int fd, const void *buf, size_t n);

static SYSV int64_t sh_syscall(int64_t nr, int64_t a, int64_t b, int64_t c, int64_t d, int64_t e) {
    switch (nr) {
    case 0: return shim_fd_read((int)a, (void *)(uintptr_t)b, (size_t)c);           // read
    case 1: return shim_fd_write((int)a, (const void *)(uintptr_t)b, (size_t)c);    // write
    case 2: return shim_open_fd((const char *)(uintptr_t)a, (int)b, (int)c);        // open
    case 3: {                                                                        // close
        typedef int (SYSV *close_t)(int);
        return ((close_t)shim_lookup("close"))((int)a);
    }
    case 21: {                                                                       // access
        typedef int (SYSV *access_t)(const char *, int);
        return ((access_t)shim_lookup("access"))((const char *)(uintptr_t)a, (int)b);
    }
    case 186: return (int64_t)GetCurrentThreadId();             // gettid
    case 39: return (int64_t)GetCurrentProcessId();             // getpid
    case 24: SwitchToThread(); return 0;                        // sched_yield
    case 318: random_bytes((void *)(uintptr_t)a, (size_t)b); return b;  // getrandom
    case 324: return 0;                                         // membarrier
    case 309: {                                                 // getcpu
        PROCESSOR_NUMBER pn;
        GetCurrentProcessorNumberEx(&pn);
        if (a) *(uint32_t *)(uintptr_t)a = pn.Group * 64 + pn.Number;
        if (b) *(uint32_t *)(uintptr_t)b = 0;
        return 0;
    }
    case 203: return 0;                                         // sched_setaffinity: ignored
    case 204: memset((void *)(uintptr_t)c, 0, (size_t)b); if (b > 0) *(uint8_t *)(uintptr_t)c = 0xff; return b < 8 ? b : 8;  // getaffinity: 8 CPUs
    case 202: {                                                 // futex
        volatile int32_t *addr = (volatile int32_t *)(uintptr_t)a;
        int op = (int)b & 0x7f;
        if (op == 0 || op == 9) {                               // FUTEX_WAIT / FUTEX_WAIT_BITSET
            int32_t expect = (int32_t)c;
            if (*addr != expect) { SET_ERRNO(L_EAGAIN); return -1; }
            DWORD ms = INFINITE;
            if (d) { const int64_t *ts = (const int64_t *)(uintptr_t)d; ms = (DWORD)(ts[0] * 1000 + ts[1] / 1000000); }
            if (!WaitOnAddress(addr, &expect, 4, ms)) { SET_ERRNO(L_ETIMEDOUT); return -1; }
            return 0;
        }
        if (op == 1 || op == 10) {                              // FUTEX_WAKE / FUTEX_WAKE_BITSET
            if (c >= 0x7fffffff) WakeByAddressAll((void *)addr);
            else for (int64_t i = 0; i < c; i++) WakeByAddressSingle((void *)addr);
            return c;
        }
        LOGW("futex op %d not supported", op);
        SET_ERRNO(L_ENOSYS);
        return -1;
    }
    default:
        LOGW("syscall(%lld, %#llx, %#llx, %#llx) not supported", (long long)nr, (unsigned long long)a, (unsigned long long)b, (unsigned long long)c);
        SET_ERRNO(L_ENOSYS);
        return -1;
    }
}

static SYSV int sh_prctl(int opt, uint64_t a, uint64_t b, uint64_t c, uint64_t d) {
    if (opt == 15) {  // PR_SET_NAME
        wchar_t w[32];
        utf8_to_w((const char *)(uintptr_t)a, w, 32);
        SetThreadDescription(GetCurrentThread(), w);
        return 0;
    }
    if (opt == 16) { strcpy((char *)(uintptr_t)a, "main"); return 0; }  // PR_GET_NAME
    return 0;
}

// ---- system properties ----
static const char *const g_props[][2] = {
    { "ro.build.version.sdk", "34" }, { "ro.build.version.release", "14" }, { "ro.product.cpu.abi", "x86_64" },
    { "ro.product.cpu.abilist", "x86_64,arm64-v8a" }, { "ro.product.model", "PC" },
    { "ro.product.manufacturer", "drloader" }, { "ro.product.brand", "drloader" }, { "ro.product.device", "pc" },
    { "ro.hardware", "pc" }, { "ro.build.characteristics", "default" }, { "ro.debuggable", "0" },
    { "ro.kernel.qemu", "0" },
};
static SYSV int sh___system_property_get(const char *name, char *value) {
    if (!strcmp(name, "persist.sys.locale") || !strcmp(name, "ro.product.locale")) {
        strcpy(value, language_current()->tag);
        LOGD("property %s = %s", name, value);
        return (int)strlen(value);
    }
    for (size_t i = 0; i < sizeof g_props / sizeof *g_props; i++)
        if (!strcmp(name, g_props[i][0])) {
            strcpy(value, g_props[i][1]);
            LOGD("property %s = %s", name, value);
            return (int)strlen(value);
        }
    LOGD("property %s = (unset)", name);
    value[0] = 0;
    return 0;
}

// ---- misc ----
static SYSV void sh___assert2(const char *file, int line, const char *func, const char *expr) {
    char why[1024];
    snprintf(why, sizeof why, "assertion \"%s\" failed: %s:%d (%s)", expr, file, line, func);
    shim_abort(why);
}
static SYSV void sh_android_set_abort_message(const char *msg) { LOGE("abort message: %s", msg); }
static SYSV void sh___stack_chk_fail(void) { shim_abort("stack protector: stack corruption detected (__stack_chk_fail)"); }
static int g_h_errno;
static SYSV int *sh___get_h_errno(void) { return &g_h_errno; }
static SYSV int *sh___errno(void) { return shim_errno_ptr(); }
static SYSV void sh_openlog(const char *id, int o, int f) {}
static SYSV void sh_closelog(void) {}

// Implemented in asm_sysv.S
extern void sh_setjmp(void), sh_longjmp(void);

const shim_entry shims_system[] = {
    SHIM(sysconf), SHIM(pathconf), SHIM(fpathconf), SHIM(getauxval), SHIM(uname), SHIM(gethostname),
    SHIM(getpid), SHIM(gettid), SHIM(getuid), SHIM_AS(geteuid, sh_getuid), SHIM_AS(getgid, sh_getuid),
    SHIM_AS(getegid, sh_getuid), SHIM(getpgrp), SHIM(getpgid), SHIM(getsid), SHIM(getresuid),
    SHIM_AS(getresgid, sh_getresuid), SHIM(getgroups), SHIM(getpriority), SHIM(getlogin),
    SHIM_AS(setuid, sh_zero), SHIM_AS(setgid, sh_zero), SHIM_AS(seteuid, sh_zero), SHIM_AS(setegid, sh_zero),
    SHIM_AS(setreuid, sh_zero), SHIM_AS(setregid, sh_zero), SHIM_AS(setresuid, sh_zero), SHIM_AS(setresgid, sh_zero),
    SHIM_AS(setgroups, sh_zero), SHIM_AS(initgroups, sh_zero), SHIM_AS(getgrouplist, sh_zero),
    SHIM_AS(setpgid, sh_zero), SHIM_AS(setpgrp, sh_zero), SHIM_AS(setsid, sh_zero), SHIM_AS(nice, sh_zero),
    SHIM_AS(setpriority, sh_zero), SHIM_AS(chroot, sh_zero),
    SHIM(getrlimit), SHIM(setrlimit), SHIM(getrusage),
    SHIM(sigaction), SHIM(signal), SHIM(sigemptyset), SHIM(sigfillset), SHIM(sigaddset), SHIM(sigismember),
    SHIM(sigpending), SHIM(sigaltstack), SHIM(sigwait), SHIM(raise), SHIM(kill), SHIM_AS(killpg, sh_kill),
    SHIM(pause), SHIM(__libc_current_sigrtmin), SHIM(__libc_current_sigrtmax),
    SHIM_AS(fork, sh_enosys), SHIM_AS(vfork, sh_enosys), SHIM_AS(execv, sh_enosys), SHIM_AS(execve, sh_enosys),
    SHIM_AS(waitpid, sh_enosys), SHIM_AS(wait4, sh_enosys), SHIM_AS(waitid, sh_enosys),
    SHIM_AS(tcgetpgrp, sh_enosys), SHIM_AS(tcsetpgrp, sh_enosys), SHIM_AS(mkfifo, sh_enosys),
    SHIM_AS(mknod, sh_enosys), SHIM_AS(mknodat, sh_enosys), SHIM_AS(link, sh_enosys), SHIM_AS(linkat, sh_enosys),
    SHIM_AS(symlink, sh_enosys), SHIM_AS(symlinkat, sh_enosys), SHIM_AS(grantpt, sh_enosys),
    SHIM_AS(unlockpt, sh_enosys),
    SHIM(sched_yield), SHIM(sched_getaffinity), SHIM(sched_setaffinity), SHIM(sched_get_priority_max),
    SHIM(sched_get_priority_min), SHIM(sched_getparam), SHIM_AS(sched_setparam, sh_zero),
    SHIM_AS(sched_getscheduler, sh_zero), SHIM_AS(sched_setscheduler, sh_zero), SHIM(sched_rr_get_interval),
    SHIM(__sched_cpualloc), SHIM(__sched_cpufree), SHIM(__sched_cpucount),
    SHIM(__FD_SET_chk), SHIM(__FD_ISSET_chk),
    SHIM(arc4random_buf), SHIM(getentropy), SHIM(syscall), SHIM(prctl), SHIM(__system_property_get),
    SHIM(__assert2), SHIM(android_set_abort_message), SHIM(__stack_chk_fail), SHIM(__get_h_errno), SHIM(__errno),
    SHIM(openlog), SHIM(closelog), SHIM(setjmp), SHIM(longjmp),
    { 0 }
};

void system_shim_init(void) { random_bytes(g_at_random, sizeof g_at_random); }
