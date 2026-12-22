// Crash reporting: vectored exception handler that symbolizes addresses inside the loaded .so files.
#include "common.h"
#include "elf.h"
#include <windows.h>
#include <stdio.h>

void stub_report(void);

int g_crash_dump_alloc;  // --crash-dump-alloc

// Writes the private allocation that holds `a` (code made at run time) to runtime\crash_alloc.bin.
static void dump_allocation(uintptr_t a) {
    MEMORY_BASIC_INFORMATION mbi;
    if (!VirtualQuery((LPCVOID)a, &mbi, sizeof mbi) || mbi.Type != MEM_PRIVATE) return;
    uint8_t *base = mbi.AllocationBase, *p = base;
    char path[1100];
    snprintf(path, sizeof path, "%s\\crash_alloc.bin", g_opt.data_root);
    FILE *f = fopen(path, "wb");
    if (!f) return;
    size_t total = 0;
    while (VirtualQuery(p, &mbi, sizeof mbi) && mbi.AllocationBase == base) {
        if (mbi.State == MEM_COMMIT && !(mbi.Protect & (PAGE_NOACCESS | PAGE_GUARD))) fwrite(p, 1, mbi.RegionSize, f);
        else { static const uint8_t z[4096]; for (size_t i = 0; i < mbi.RegionSize; i += sizeof z) fwrite(z, 1, sizeof z, f); }
        total += mbi.RegionSize;
        p += mbi.RegionSize;
    }
    fclose(f);
    log_msg(LOG_ERR, "crash", "  wrote allocation %p (%zu bytes) to %s", base, total, path);
}

static void describe(uintptr_t a, char *out, size_t n) {
    elf_lib *l = elf_find_by_addr(a);
    if (!l) {
        HMODULE m = NULL;
        char mod[MAX_PATH] = "?";
        if (GetModuleHandleExA(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT, (LPCSTR)a, &m)) {
            GetModuleFileNameA(m, mod, sizeof mod);
            const char *b = strrchr(mod, '\\');
            snprintf(out, n, "%s+%#llx", b ? b + 1 : mod, (unsigned long long)(a - (uintptr_t)m));
        } else {
            // Not an ELF library or a Windows module: say which allocation it belongs to.
            MEMORY_BASIC_INFORMATION mbi;
            if (VirtualQuery((LPCVOID)a, &mbi, sizeof mbi))
                snprintf(out, n, "%#llx (allocation %p+%#llx, protect %#lx, type %#lx)", (unsigned long long)a,
                         mbi.AllocationBase, (unsigned long long)(a - (uintptr_t)mbi.AllocationBase),
                         mbi.Protect, mbi.Type);
            else snprintf(out, n, "%#llx", (unsigned long long)a);
        }
        return;
    }
    uintptr_t sa = 0;
    const char *s = elf_nearest_symbol(l, a, &sa);
    if (s && a - sa < 0x100000)
        snprintf(out, n, "%s+%#llx (%s+%#llx)", l->name, (unsigned long long)(a - (uintptr_t)l->base), s, (unsigned long long)(a - sa));
    else
        snprintf(out, n, "%s+%#llx", l->name, (unsigned long long)(a - (uintptr_t)l->base));
}

// Heuristic backtrace: frame pointers are not guaranteed, so scan the stack for return addresses
// pointing into executable code of the loaded libraries.
static void scan_range(uintptr_t rsp, uintptr_t top, int max, int level, const char *cat) {
    int found = 0;
    char d[512];
    for (uintptr_t p = rsp; p < top && p < rsp + 64 * 1024 && found < max; p += 8) {
        uintptr_t v = *(uintptr_t *)p;
        elf_lib *l = elf_find_by_addr(v);
        if (!l || v < l->text_start || v >= l->text_end) continue;
        describe(v, d, sizeof d);
        log_msg(level, cat, "  stack[%#06llx] %s", (unsigned long long)(p - rsp), d);
        found++;
    }
}
static void scan_stack(uintptr_t rsp, int max) {
    NT_TIB *tib = (NT_TIB *)NtCurrentTeb();
    scan_range(rsp, (uintptr_t)tib->StackBase, max, LOG_ERR, "crash");
}

static volatile LONG g_crashing;

// --probe-list ADDR: one-shot breakpoint that logs the std::list<std::string> whose head is in rbx
// (libc++ layout: node {prev, next, string}) and then lets the program continue.
static uint8_t *g_probe;
static uint8_t g_probe_orig;
void crash_set_probe(uint8_t *at) {
    DWORD old;
    if (!VirtualProtect(at, 1, PAGE_EXECUTE_READWRITE, &old)) return;
    g_probe = at; g_probe_orig = *at; *at = 0xCC;
    VirtualProtect(at, 1, old, &old);
    FlushInstructionCache(GetCurrentProcess(), at, 1);
}
static bool readable(const void *p, size_t n) {
    MEMORY_BASIC_INFORMATION mbi;
    if (!VirtualQuery(p, &mbi, sizeof mbi) || mbi.State != MEM_COMMIT || (mbi.Protect & (PAGE_NOACCESS | PAGE_GUARD))) return false;
    return (uintptr_t)p + n <= (uintptr_t)mbi.BaseAddress + mbi.RegionSize;
}
static void probe_dump_list(const uint8_t *head) {
    log_msg(LOG_INFO, "probe", "std::list<std::string> at %p:", (void *)head);
    const uint8_t *n = readable(head, 16) ? *(const uint8_t *const *)(head + 8) : NULL;
    int i = 0;
    for (; n && n != head && i < 100000 && readable(n, 40); i++) {
        const uint8_t *str = n + 16;
        const char *data; size_t len;
        if (str[0] & 1) { len = *(const size_t *)(str + 8); data = *(const char *const *)(str + 16); }
        else { len = str[0] >> 1; data = (const char *)str + 1; }
        if (len > 4096 || !readable(data, len)) log_msg(LOG_INFO, "probe", "  [%d] <unreadable, len %zu>", i, len);
        else if (i < 2 || len < 17) log_msg(LOG_INFO, "probe", "  [%d] len %3zu \"%.*s\"", i, len, (int)len, data);
        n = *(const uint8_t *const *)(n + 8);
    }
    log_msg(LOG_INFO, "probe", "  %d entries", i);
}

// --trace-at LIB+0xOFF[@N] (repeatable): each time the address runs (at most N times, default TRACE_HITS) logs the
// argument and callee-saved registers, the memory they point at (hex, and libc++ strings) and the
// return addresses on the stack, then continues. The breakpoint is put back after one single step.
#define TRACE_MAX 32
#define TRACE_HITS 6
static struct { uint8_t *at; uint8_t orig; int hits, max; char name[80]; } g_trace[TRACE_MAX];
static int g_ntrace;
static _Thread_local int g_rearm = -1;
static void patch_byte(uint8_t *at, uint8_t v) {
    DWORD old;
    if (!VirtualProtect(at, 1, PAGE_EXECUTE_READWRITE, &old)) return;
    *at = v;
    VirtualProtect(at, 1, old, &old);
    FlushInstructionCache(GetCurrentProcess(), at, 1);
}
static bool readable(const void *p, size_t n);
void crash_add_trace(uint8_t *at, const char *name, int max) {
    if (g_ntrace >= TRACE_MAX) return;
    g_trace[g_ntrace].max = max > 0 ? max : TRACE_HITS;
    g_trace[g_ntrace].at = at; g_trace[g_ntrace].orig = *at;
    snprintf(g_trace[g_ntrace].name, sizeof g_trace[g_ntrace].name, "%s", name);
    g_ntrace++;
    patch_byte(at, 0xCC);
}
static void trace_mem(const char *reg, uint64_t v) {
    const uint8_t *p = (const uint8_t *)v;
    if (v < 0x10000 || !readable(p, 32)) return;
    char hex[3 * 32 + 1], asc[33];
    for (int i = 0; i < 32; i++) {
        snprintf(hex + i * 3, 4, "%02x ", p[i]);
        asc[i] = p[i] >= 32 && p[i] < 127 ? (char)p[i] : '.';
    }
    asc[32] = 0;
    log_msg(LOG_INFO, "trace", "    %s -> %s %s", reg, hex, asc);
    if (p[0] & 1) {  // libc++ long string {cap|1, size, data}
        size_t len = *(const size_t *)(p + 8);
        const char *d = *(const char *const *)(p + 16);
        if (len && len < 256 && readable(d, len)) {
            char h[3 * 64 + 1] = "";
            for (size_t i = 0; i < len && i < 64; i++) snprintf(h + i * 3, 4, "%02x ", (uint8_t)d[i]);
            log_msg(LOG_INFO, "trace", "    %s as std::string (%zu): %s", reg, len, h);
        }
    }
}
static bool trace_hit(EXCEPTION_POINTERS *ep) {
    CONTEXT *c = ep->ContextRecord;
    DWORD code = ep->ExceptionRecord->ExceptionCode;
    if (code == EXCEPTION_SINGLE_STEP && g_rearm >= 0) {
        patch_byte(g_trace[g_rearm].at, 0xCC);
        g_rearm = -1;
        c->EFlags &= ~0x100u;
        return true;
    }
    if (code != EXCEPTION_BREAKPOINT) return false;
    for (int i = 0; i < g_ntrace; i++) {
        if ((uint8_t *)c->Rip != g_trace[i].at) continue;
        log_msg(LOG_INFO, "trace", "== %s hit %d (thread %lu)", g_trace[i].name, g_trace[i].hits + 1, GetCurrentThreadId());
        log_msg(LOG_INFO, "trace", "  rdi=%016llx rsi=%016llx rdx=%016llx rcx=%016llx r8=%016llx r9=%016llx",
                c->Rdi, c->Rsi, c->Rdx, c->Rcx, c->R8, c->R9);
        log_msg(LOG_INFO, "trace", "  rax=%016llx rbx=%016llx r12=%016llx r13=%016llx r14=%016llx r15=%016llx",
                c->Rax, c->Rbx, c->R12, c->R13, c->R14, c->R15);
        const char *nm[] = {"rdi", "rsi", "rdx", "rcx", "r8", "r9", "rax", "rbx", "r12", "r13", "r14", "r15"};
        uint64_t rv[] = {c->Rdi, c->Rsi, c->Rdx, c->Rcx, c->R8, c->R9, c->Rax, c->Rbx, c->R12, c->R13, c->R14, c->R15};
        for (int r = 0; r < 12; r++) trace_mem(nm[r], rv[r]);
        NT_TIB *tib = (NT_TIB *)NtCurrentTeb();
        scan_range(c->Rsp, (uintptr_t)tib->StackBase, 8, LOG_INFO, "trace");
        patch_byte(g_trace[i].at, g_trace[i].orig);
        if (++g_trace[i].hits < g_trace[i].max) { g_rearm = i; c->EFlags |= 0x100u; }
        return true;
    }
    return false;
}

static LONG CALLBACK veh(EXCEPTION_POINTERS *ep) {
    DWORD code = ep->ExceptionRecord->ExceptionCode;
    if (g_ntrace && trace_hit(ep)) return EXCEPTION_CONTINUE_EXECUTION;
    if (code == EXCEPTION_BREAKPOINT && g_probe && (uint8_t *)ep->ContextRecord->Rip == g_probe) {
        uint8_t *at = g_probe;
        g_probe = NULL;
        probe_dump_list((const uint8_t *)ep->ContextRecord->Rbx);
        DWORD old;
        VirtualProtect(at, 1, PAGE_EXECUTE_READWRITE, &old);
        *at = g_probe_orig;
        VirtualProtect(at, 1, old, &old);
        FlushInstructionCache(GetCurrentProcess(), at, 1);
        return EXCEPTION_CONTINUE_EXECUTION;
    }
    // Only fatal hardware exceptions; C++/CRT exceptions and debugger events pass through.
    if (code != EXCEPTION_ACCESS_VIOLATION && code != EXCEPTION_ILLEGAL_INSTRUCTION &&
        code != EXCEPTION_PRIV_INSTRUCTION && code != EXCEPTION_INT_DIVIDE_BY_ZERO &&
        code != EXCEPTION_STACK_OVERFLOW && code != EXCEPTION_BREAKPOINT && code != EXCEPTION_DATATYPE_MISALIGNMENT)
        return EXCEPTION_CONTINUE_SEARCH;
    if (InterlockedExchange(&g_crashing, 1)) { Sleep(INFINITE); }
    CONTEXT *c = ep->ContextRecord;
    char d[512];
    describe(c->Rip, d, sizeof d);
    log_msg(LOG_ERR, "crash", "==== exception %#lx at %s (thread %lu)", code, d, GetCurrentThreadId());
    if (g_crash_dump_alloc && !elf_find_by_addr(c->Rip)) dump_allocation(c->Rip);
    if (code == EXCEPTION_ACCESS_VIOLATION)
        log_msg(LOG_ERR, "crash", "  %s address %#llx", ep->ExceptionRecord->ExceptionInformation[0] == 0 ? "read" :
                ep->ExceptionRecord->ExceptionInformation[0] == 1 ? "write" : "execute",
                (unsigned long long)ep->ExceptionRecord->ExceptionInformation[1]);
    if (code == EXCEPTION_BREAKPOINT) {  // at __cxa_throw(obj, type_info*, dtor): show the exception type
        MEMORY_BASIC_INFORMATION mbi;
        const char *const *ti = (const char *const *)c->Rsi;
        if (VirtualQuery(ti, &mbi, sizeof mbi) && mbi.State == MEM_COMMIT && VirtualQuery(ti[1], &mbi, sizeof mbi) && mbi.State == MEM_COMMIT)
            log_msg(LOG_ERR, "crash", "  breakpoint; if this is __cxa_throw, the type is %s", ti[1]);
    }
    log_msg(LOG_ERR, "crash", "  rax=%016llx rbx=%016llx rcx=%016llx rdx=%016llx", c->Rax, c->Rbx, c->Rcx, c->Rdx);
    log_msg(LOG_ERR, "crash", "  rsi=%016llx rdi=%016llx rbp=%016llx rsp=%016llx", c->Rsi, c->Rdi, c->Rbp, c->Rsp);
    log_msg(LOG_ERR, "crash", "  r8 =%016llx r9 =%016llx r10=%016llx r11=%016llx", c->R8, c->R9, c->R10, c->R11);
    log_msg(LOG_ERR, "crash", "  r12=%016llx r13=%016llx r14=%016llx r15=%016llx", c->R12, c->R13, c->R14, c->R15);
    elf_lib *l = elf_find_by_addr(c->Rip);
    if (l) {
        char hex[3 * 16 + 1] = "";
        for (int i = 0; i < 16; i++) snprintf(hex + i * 3, 4, "%02x ", ((uint8_t *)c->Rip)[i]);
        log_msg(LOG_ERR, "crash", "  code: %s", hex);
    }
    // Memory just below rsp still holds the locals of the last callee (often a temporary string).
    for (int row = 0; row < 8; row++) {
        const uint8_t *p = (const uint8_t *)(c->Rsp - 0x80 + row * 16);
        char hex[3 * 16 + 1], asc[17];
        for (int i = 0; i < 16; i++) {
            snprintf(hex + i * 3, 4, "%02x ", p[i]);
            asc[i] = (p[i] >= 32 && p[i] < 127) ? (char)p[i] : '.';
        }
        asc[16] = 0;
        log_msg(LOG_ERR, "crash", "  rsp-%#04x: %s %s", 0x80 - row * 16, hex, asc);
    }
    log_msg(LOG_ERR, "crash", "  return addresses found on the stack:");
    scan_stack(c->Rsp, 24);
    stub_report();
    TerminateProcess(GetCurrentProcess(), 0xC0DE);
    return EXCEPTION_CONTINUE_SEARCH;
}

void crash_install(void) { AddVectoredExceptionHandler(1, veh); }

void crash_backtrace_here(const char *why) {
    CONTEXT c;
    RtlCaptureContext(&c);
    log_msg(LOG_ERR, "crash", "==== %s (thread %lu)", why, GetCurrentThreadId());
    scan_stack(c.Rsp, 24);
}

// Diagnostic: where every other thread of the process currently is (to find hangs).
#include <tlhelp32.h>
void crash_dump_threads(void) {
    HANDLE snap = CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0);
    if (snap == INVALID_HANDLE_VALUE) return;
    THREADENTRY32 te = { sizeof te };
    DWORD self = GetCurrentThreadId(), pid = GetCurrentProcessId();
    log_msg(LOG_INFO, "threads", "==== thread dump");
    for (BOOL ok = Thread32First(snap, &te); ok; ok = Thread32Next(snap, &te)) {
        if (te.th32OwnerProcessID != pid || te.th32ThreadID == self) continue;
        HANDLE h = OpenThread(THREAD_SUSPEND_RESUME | THREAD_GET_CONTEXT | THREAD_QUERY_INFORMATION, FALSE, te.th32ThreadID);
        if (!h) continue;
        if (SuspendThread(h) != (DWORD)-1) {
            // Only copy while the thread stands still. It may hold the log's or the C runtime's lock, and
            // logging would then wait for it forever.
            static uint8_t stack[64 * 1024];
            size_t n = 0;
            CONTEXT c = { 0 };
            c.ContextFlags = CONTEXT_CONTROL | CONTEXT_INTEGER;
            MEMORY_BASIC_INFORMATION mbi;
            bool ok = GetThreadContext(h, &c);
            if (ok && VirtualQuery((void *)c.Rsp, &mbi, sizeof mbi)) {
                n = (uintptr_t)mbi.BaseAddress + mbi.RegionSize - c.Rsp;
                if (n > sizeof stack) n = sizeof stack;
                memcpy(stack, (void *)c.Rsp, n);
            }
            ResumeThread(h);
            if (ok) {
                char d[512];
                describe(c.Rip, d, sizeof d);
                log_msg(LOG_INFO, "threads", "thread %lu at %s", te.th32ThreadID, d);
                scan_range((uintptr_t)stack, (uintptr_t)stack + n, 10, LOG_INFO, "threads");
            }
        }
        CloseHandle(h);
    }
    CloseHandle(snap);
}

void shim_abort(const char *why) {
    if (InterlockedExchange(&g_crashing, 1)) Sleep(INFINITE);
    crash_backtrace_here(why);
    stub_report();
    TerminateProcess(GetCurrentProcess(), 134);
    __builtin_unreachable();
}
