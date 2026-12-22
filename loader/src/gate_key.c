// The game server ("gate") login key, for the local emulator only (--server).
//
// The client's script Client/Core/RPC/AsioGateClient.py passes an RSA public key (PEM, from its
// connection settings) to the native asiocore.set_login_key(key, ispub). The client then encrypts
// its session key with it (IGateService.session_key). Only the owner of the matching private key
// can read that, so to talk to our own emulator the client must use the emulator's key instead.
//
// This replaces the set_login_key entry of asiocore's Python method table with a function that
// hands the native encrypter the emulator's public key (fetched from the emulator over loopback).
// It is only installed with --server, i.e. when every connection goes to the local emulator anyway.
// Nothing is patched in the game's code; the official key is never used or recorded.
#include "common.h"
#include "elf.h"
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>

extern int g_net_server_port;
int net_local_http_get(const char *url, char **body, size_t *len);

typedef SYSV void *(*getter_fn)(void);
typedef SYSV void (*setter_fn)(void *enc, const void *key, int ispub);
static getter_fn g_get_encrypter;   // returns the native login_key_encrypter
static setter_fn g_set_key;         // login_key_encrypter::set_key(const std::string&, bool)
static int64_t *g_py_none;          // _Py_NoneStruct (refcount first)
static struct { size_t cap; size_t size; char *data; } g_key;  // libc++ std::string, long form

static bool readable(const void *p, size_t n) {
    MEMORY_BASIC_INFORMATION m;
    if (!VirtualQuery(p, &m, sizeof m) || m.State != MEM_COMMIT) return false;
    if (m.Protect & (PAGE_NOACCESS | PAGE_GUARD)) return false;
    return (const uint8_t *)p + n <= (const uint8_t *)m.BaseAddress + m.RegionSize;
}

static SYSV void *my_set_login_key(void *self, void *args) {
    (void)self; (void)args;
    if (!g_key.data) {
        char *body = NULL;
        size_t len = 0;
        int st = net_local_http_get("http://drloader.local/gate-login-key", &body, &len);
        if (st != 200 || len < 64 || !strstr(body, "BEGIN PUBLIC KEY")) {
            LOGE("gate key: the server emulator did not provide its login key (HTTP %d)", st);
            free(body);
        } else {
            g_key.data = body;
            g_key.size = len;
            g_key.cap = ((len + 16) & ~(size_t)15) | 1;  // bit 0: long string
            LOGI("gate key: client uses the server emulator's login key (%zu bytes of PEM)", len);
        }
    }
    if (g_key.data) g_set_key(g_get_encrypter(), &g_key, 1);
    ++*g_py_none;
    return g_py_none;
}

void gate_key_install(elf_lib *game) {
    if (!g_net_server_port || !game) return;
    static const char name[] = "set_login_key";
    // 1) the method name string
    const uint8_t *str = NULL;
    for (uint8_t *p = game->base; p < game->base + game->span && !str;) {
        MEMORY_BASIC_INFORMATION m;
        if (!VirtualQuery(p, &m, sizeof m)) break;
        uint8_t *end = (uint8_t *)m.BaseAddress + m.RegionSize;
        if (m.State == MEM_COMMIT && !(m.Protect & (PAGE_NOACCESS | PAGE_GUARD)))
            for (uint8_t *q = p + 1; q + sizeof name < end; q++)
                if (q[-1] == 0 && !memcmp(q, name, sizeof name)) { str = q; break; }
        p = end;
    }
    if (!str) { LOGW("gate key: \"%s\" not found; the client keeps its own key", name); return; }
    // 2) the PyMethodDef {ml_name, ml_meth, ml_flags, ml_doc} that points at it
    uintptr_t *def = NULL;
    for (uint8_t *p = game->base; p < game->base + game->span && !def;) {
        MEMORY_BASIC_INFORMATION m;
        if (!VirtualQuery(p, &m, sizeof m)) break;
        uint8_t *end = (uint8_t *)m.BaseAddress + m.RegionSize;
        if (m.State == MEM_COMMIT && !(m.Protect & (PAGE_NOACCESS | PAGE_GUARD)))
            for (uintptr_t *q = (uintptr_t *)p; (uint8_t *)(q + 2) <= end; q++)
                if (q[0] == (uintptr_t)str && q[1] >= game->text_start && q[1] < game->text_end) { def = q; break; }
        p = end;
    }
    if (!def) { LOGW("gate key: method table entry not found; the client keeps its own key"); return; }
    // 3) what the original does: get the encrypter, set_key(std::string, ispub), return None.
    //    Its direct calls are, in order: PyArg_UnpackTuple, PyUnicode_AsUTF8AndSize, string init,
    //    encrypter getter, PyObject_IsTrue, set_key; then "lea rbx, [_Py_NoneStruct]".
    const uint8_t *f = (const uint8_t *)def[1];
    uintptr_t calls[8];
    int nc = 0;
    const uint8_t *after_set = NULL;
    // push rbp; mov rbp, rsp (1.3.61482375) or push rbx; sub rsp, imm8 (1.0.55905540, issue #1)
    if (!readable(f, 0xa0) || (memcmp(f, "\x55\x48\x89\xe5", 4) && memcmp(f, "\x53\x48\x83\xec", 4))) {
        LOGW("gate key: unexpected set_login_key code");
        return;
    }
    for (int i = 0; i < 0x98 && nc < 8; i++) {
        if (f[i] != 0xe8) continue;
        int32_t rel;
        memcpy(&rel, f + i + 1, 4);
        uintptr_t t = (uintptr_t)(f + i + 5) + rel;
        if (t < game->text_start || t >= game->text_end) continue;
        calls[nc++] = t;
        if (nc == 6) after_set = f + i + 5;
    }
    if (nc < 6 || !after_set || memcmp(after_set, "\x48\x8d\x1d", 3)) {
        LOGW("gate key: set_login_key does not look as expected (%d calls); the client keeps its own key", nc);
        return;
    }
    int32_t rel;
    memcpy(&rel, after_set + 3, 4);
    g_py_none = (int64_t *)(after_set + 7 + rel);
    g_get_encrypter = (getter_fn)calls[3];
    g_set_key = (setter_fn)calls[5];
    DWORD old;
    if (!VirtualProtect(&def[1], 8, PAGE_READWRITE, &old)) { LOGW("gate key: cannot update the method table"); return; }
    def[1] = (uintptr_t)my_set_login_key;
    VirtualProtect(&def[1], 8, old, &old);
    LOGI("gate key: asiocore.set_login_key (+%#llx) will use the server emulator's key",
         (unsigned long long)((const uint8_t *)f - game->base));
}
