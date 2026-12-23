// Android path -> Windows path translation, plus synthetic /proc and /sys files.
//
// Mappings (longest prefix wins) come from defaults and from <data_root>\vfs.ini, one per line:
//   /android/prefix = C:\windows\folder
// Paths with no mapping go to <data_root>\rootfs\<path>.
#include "common.h"
#include "elf.h"
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>

// target = writable upper layer (runtime\...). lower = optional read-only layer (the untouched dump):
// reads fall back to it, writes copy the file up first, so the dump is never modified.
typedef struct { char prefix[256]; size_t plen; wchar_t target[1024]; wchar_t lower[1024]; } vfs_map;
#define MAX_MAPS 64
static vfs_map g_map[MAX_MAPS];
static int g_nmap;
static char g_cwd[1024] = "/data/user/0/com.netease.g108na";
static SRWLOCK g_cwd_lock = SRWLOCK_INIT;

int utf8_to_w(const char *s, wchar_t *out, int n) {
    int r = MultiByteToWideChar(CP_UTF8, 0, s, -1, out, n);
    if (!r && n) out[0] = 0;
    return r;
}
int w_to_utf8(const wchar_t *s, char *out, int n) {
    int r = WideCharToMultiByte(CP_UTF8, 0, s, -1, out, n, NULL, NULL);
    if (!r && n) out[0] = 0;
    return r > 0 ? r - 1 : 0;
}

static void normalize_win_sep(wchar_t *p) {
    for (wchar_t *q = p; *q; q++) if (*q == L'/') *q = L'\\';
    size_t len = wcslen(p);
    while (len > 3 && p[len - 1] == L'\\') p[--len] = 0;
}

static void add_map(const char *prefix, const char *target_utf8, const char *lower_utf8) {
    if (g_nmap >= MAX_MAPS) return;
    vfs_map *m = &g_map[g_nmap];
    snprintf(m->prefix, sizeof m->prefix, "%s", prefix);
    m->plen = strlen(m->prefix);
    while (m->plen > 1 && m->prefix[m->plen - 1] == '/') m->prefix[--m->plen] = 0;
    utf8_to_w(target_utf8, m->target, 1024);
    normalize_win_sep(m->target);
    m->lower[0] = 0;
    if (lower_utf8 && *lower_utf8) {
        utf8_to_w(lower_utf8, m->lower, 1024);
        normalize_win_sep(m->lower);
        if (GetFileAttributesW(m->lower) == INVALID_FILE_ATTRIBUTES) {
            LOGW("vfs: lower layer %s does not exist, ignored", lower_utf8);
            m->lower[0] = 0;
        }
    }
    for (int i = 0; i < g_nmap; i++)  // later definitions override earlier ones
        if (!strcmp(g_map[i].prefix, m->prefix)) { g_map[i] = *m; return; }
    g_nmap++;
}

static void ensure_dir_w(const wchar_t *path) {
    wchar_t tmp[1024];
    wcsncpy(tmp, path, 1023);
    tmp[1023] = 0;
    for (wchar_t *p = tmp + 3; *p; p++) {
        if (*p == L'\\' || *p == L'/') { wchar_t c = *p; *p = 0; CreateDirectoryW(tmp, NULL); *p = c; }
    }
    CreateDirectoryW(tmp, NULL);
}

void vfs_init(void) {
    char t[1200];
    const char *r = g_opt.data_root;
    // lower = subfolder of --dump-root (the preserved copy), NULL = no lower layer
    static const struct { const char *prefix, *sub, *lower; } defaults[] = {
        { "/data/user/0/com.netease.g108na", "internal", "internal\\com.netease.g108na" },
        { "/data/data/com.netease.g108na", "internal", "internal\\com.netease.g108na" },
        { "/storage/emulated/0/Android/data/com.netease.g108na", "external", "data\\com.netease.g108na" },
        { "/sdcard/Android/data/com.netease.g108na", "external", "data\\com.netease.g108na" },
        { "/data/app/com.netease.g108na", "app", "apk" },
        { "/storage/emulated/0/Android/obb/com.netease.g108na", "obb", NULL },
        { "/sdcard/Android/obb/com.netease.g108na", "obb", NULL },
        { "/storage/emulated/0", "sdcard", NULL },
        { "/sdcard", "sdcard", NULL },
    };
    for (size_t i = 0; i < sizeof defaults / sizeof *defaults; i++) {
        char low[1200] = "";
        snprintf(t, sizeof t, "%s\\%s", r, defaults[i].sub);
        if (defaults[i].lower && g_opt.dump_root[0]) snprintf(low, sizeof low, "%s\\%s", g_opt.dump_root, defaults[i].lower);
        add_map(defaults[i].prefix, t, low);
    }
    snprintf(t, sizeof t, "%s\\vfs.ini", r);
    FILE *f = fopen(t, "r");
    if (f) {
        char line[1400];
        while (fgets(line, sizeof line, f)) {
            char *eq = strchr(line, '=');
            if (line[0] != '/' || !eq) continue;
            *eq = 0;
            char *k = line, *v = eq + 1;
            for (char *e = eq - 1; e >= k && (*e == ' ' || *e == '\t'); e--) *e = 0;
            while (*v == ' ' || *v == '\t') v++;
            v[strcspn(v, "\r\n")] = 0;
            // optional lower layer: "/prefix = upper | lower"
            char *bar = strchr(v, '|'), *low = NULL;
            if (bar) {
                *bar = 0; low = bar + 1;
                while (*low == ' ' || *low == '\t') low++;
                for (char *e = bar - 1; e >= v && (*e == ' ' || *e == '\t'); e--) *e = 0;
            }
            add_map(k, v, low);
            LOGI("vfs.ini: %s -> %s%s%s", k, v, low ? " | " : "", low ? low : "");
        }
        fclose(f);
    }
    for (int i = 0; i < g_nmap; i++) {
        ensure_dir_w(g_map[i].target);
        char t8[1100], l8[1100];
        w_to_utf8(g_map[i].target, t8, sizeof t8);
        w_to_utf8(g_map[i].lower, l8, sizeof l8);
        LOGI("vfs: %-55s -> %s%s%s%s", g_map[i].prefix, t8, l8[0] ? "  [read-only lower: " : "", l8, l8[0] ? "]" : "");
    }
    snprintf(t, sizeof t, "%s\\rootfs", r);
    wchar_t w[1200];
    utf8_to_w(t, w, 1200);
    ensure_dir_w(w);
}

// Absolute, normalized Android path (resolves ".", ".." and duplicate slashes).
static void normalize(const char *in, char *out, size_t n) {
    char tmp[2048];
    if (in[0] == '/') snprintf(tmp, sizeof tmp, "%s", in);
    else {
        AcquireSRWLockShared(&g_cwd_lock);
        snprintf(tmp, sizeof tmp, "%s/%s", g_cwd, in);
        ReleaseSRWLockShared(&g_cwd_lock);
    }
    char *parts[256]; int np = 0;
    for (char *tok = strtok(tmp, "/"); tok && np < 256; tok = strtok(NULL, "/")) {
        if (!strcmp(tok, ".")) continue;
        if (!strcmp(tok, "..")) { if (np) np--; continue; }
        parts[np++] = tok;
    }
    size_t o = 0;
    if (!np) { snprintf(out, n, "/"); return; }
    for (int i = 0; i < np && o < n - 1; i++) o += snprintf(out + o, n - o, "/%s", parts[i]);
}

static const vfs_map *map_for(const char *norm) {
    const vfs_map *best = NULL;
    for (int i = 0; i < g_nmap; i++) {
        const vfs_map *m = &g_map[i];
        if (!strncmp(norm, m->prefix, m->plen) && (norm[m->plen] == 0 || norm[m->plen] == '/') && (!best || m->plen > best->plen))
            best = m;
    }
    return best;
}

// Keep the saved spelling. Two Android storage spellings share a whiteout only
// when both resolve to the same upper and lower layers and the same relative path
// (including user-defined vfs.ini mappings). Under an override they stay independent.
static bool storage_alias(const char *norm, char *other, size_t n) {
    static const struct { const char *a, *b; } pairs[] = {
        { "/sdcard", "/storage/emulated/0" },
        { "/data/data", "/data/user/0" },
    };
    for (size_t i = 0; i < sizeof pairs / sizeof *pairs; i++) {
        const char *from = pairs[i].a, *to = pairs[i].b;
        size_t len = strlen(from);
        if (strncmp(norm, from, len) || (norm[len] != '/' && norm[len] != 0)) {
            from = pairs[i].b; to = pairs[i].a; len = strlen(from);
            if (strncmp(norm, from, len) || (norm[len] != '/' && norm[len] != 0)) continue;
        }
        const vfs_map *a = map_for(norm);
        if (!a || !a->lower[0]) return false;
        int written = snprintf(other, n, "%s%s", to, norm + len);
        if (written < 0 || (size_t)written >= n) return false;
        const vfs_map *b = map_for(other);
        return b && !_wcsicmp(a->target, b->target) && !_wcsicmp(a->lower, b->lower) &&
               !strcmp(norm + a->plen, other + b->plen);
    }
    return false;
}

// ---- whiteouts: dump files the game deleted. Kept in <data_root>\whiteouts.txt; the dump is never touched.
static char **g_wo;
static size_t *g_wo_len;
static int g_nwo, g_capwo;
static SRWLOCK g_wo_lock = SRWLOCK_INIT;
static bool g_wo_loaded;

static bool wo_append_locked(const char *entry) {
    if (g_nwo == g_capwo) {
        int next = g_capwo ? g_capwo * 2 : 64;
        char **nw = realloc(g_wo, (size_t)next * sizeof *g_wo);
        if (!nw) return false;
        g_wo = nw;
        size_t *nl = realloc(g_wo_len, (size_t)next * sizeof *g_wo_len);
        if (!nl) return false;
        g_wo_len = nl;
        g_capwo = next;
    }
    char *copy = _strdup(entry);
    if (!copy) return false;
    g_wo[g_nwo] = copy;
    g_wo_len[g_nwo] = strlen(copy);
    g_nwo++;
    return true;
}
static void wo_load(void) {
    if (g_wo_loaded) return;
    g_wo_loaded = true;
    char p[1200], line[2048];
    snprintf(p, sizeof p, "%s\\whiteouts.txt", g_opt.data_root);
    FILE *f = fopen(p, "r");
    if (!f) return;
    while (fgets(line, sizeof line, f)) {
        line[strcspn(line, "\r\n")] = 0;
        if (!line[0]) continue;
        wo_append_locked(line);
    }
    fclose(f);
}
static void wo_save(void) {
    char p[1200], tmp[1240];
    snprintf(p, sizeof p, "%s\\whiteouts.txt", g_opt.data_root);
    snprintf(tmp, sizeof tmp, "%s\\whiteouts.txt.tmp.%lu", g_opt.data_root, GetCurrentThreadId());
    FILE *f = fopen(tmp, "wb");
    if (!f) return;
    bool ok = true;
    for (int i = 0; i < g_nwo; i++) {
        if (fwrite(g_wo[i], 1, g_wo_len[i], f) != g_wo_len[i] || fputc('\n', f) == EOF) { ok = false; break; }
    }
    if (fclose(f) != 0) ok = false;
    wchar_t wt[1240], wp[1200];
    utf8_to_w(tmp, wt, 1240);
    utf8_to_w(p, wp, 1200);
    if (!ok || !MoveFileExW(wt, wp, MOVEFILE_REPLACE_EXISTING)) DeleteFileW(wt);
}
static bool marked_path(const char *path, size_t plen, const char *marker, size_t len) {
    return plen >= len && (path[len] == 0 || path[len] == '/') &&
           (len == 0 || path[len - 1] == marker[len - 1]) && !memcmp(path, marker, len);
}
// True if norm or one of its parent directories was deleted.
static bool wo_hidden(const char *norm) {
    AcquireSRWLockShared(&g_wo_lock);
    if (!g_wo_loaded) {
        ReleaseSRWLockShared(&g_wo_lock);
        AcquireSRWLockExclusive(&g_wo_lock);
        wo_load();
        ReleaseSRWLockExclusive(&g_wo_lock);
        AcquireSRWLockShared(&g_wo_lock);
    }
    bool hit = false;
    if (g_nwo) {
        size_t nlen = strlen(norm);
        char other[2048];
        bool alias = storage_alias(norm, other, sizeof other);
        size_t olen = alias ? strlen(other) : 0;
        for (int i = 0; i < g_nwo && !hit; i++) {
            size_t l = g_wo_len[i];
            hit = marked_path(norm, nlen, g_wo[i], l) || (alias && marked_path(other, olen, g_wo[i], l));
        }
    }
    ReleaseSRWLockShared(&g_wo_lock);
    return hit;
}
static bool wo_set_locked(const char *norm, bool on) {
    char other[2048];
    bool alias = g_nwo && storage_alias(norm, other, sizeof other);
    bool changed = false, found = false;
    for (int i = 0; i < g_nwo;) {
        if (strcmp(g_wo[i], norm) && (!alias || strcmp(g_wo[i], other))) { i++; continue; }
        found = true;
        if (on) break;
        // Older lists can contain both spellings. Clear both on recreation.
        free(g_wo[i]);
        g_wo[i] = g_wo[--g_nwo];
        g_wo_len[i] = g_wo_len[g_nwo];
        changed = true;
    }
    if (on && !found) {
        wo_append_locked(norm);
        changed = true;
    }
    return changed;
}
static void wo_set(const char *norm, bool on) {
    AcquireSRWLockExclusive(&g_wo_lock);
    wo_load();
    if (wo_set_locked(norm, on)) wo_save();
    ReleaseSRWLockExclusive(&g_wo_lock);
}
// Atomically hide lower children first, then clear the recreated directory's whiteout in one save.
static void wo_recreate_dir(const char *norm, const wchar_t *lower) {
    AcquireSRWLockExclusive(&g_wo_lock);
    wo_load();
    char other[2048];
    bool alias = g_nwo && storage_alias(norm, other, sizeof other);
    bool direct = false;
    for (int i = 0; i < g_nwo && !direct; i++)
        direct = !strcmp(g_wo[i], norm) || (alias && !strcmp(g_wo[i], other));
    if (!direct) {
        ReleaseSRWLockExclusive(&g_wo_lock);
        return;
    }
    bool changed = false;
    wchar_t pat[2100];
    _snwprintf(pat, 2100, L"%ls\\*", lower);
    WIN32_FIND_DATAW fd;
    HANDLE h = FindFirstFileW(pat, &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (!wcscmp(fd.cFileName, L".") || !wcscmp(fd.cFileName, L"..")) continue;
            char name[512], child[2600];
            w_to_utf8(fd.cFileName, name, sizeof name);
            snprintf(child, sizeof child, "%s/%s", norm, name);
            if (wo_set_locked(child, true)) changed = true;
        } while (FindNextFileW(h, &fd));
        FindClose(h);
    }
    if (wo_set_locked(norm, false)) changed = true;
    if (changed) wo_save();
    ReleaseSRWLockExclusive(&g_wo_lock);
}
// Hides a dump file/directory from now on (called after deleting or renaming it away).
void vfs_whiteout(const char *path) {
    char norm[2048];
    normalize(path, norm, sizeof norm);
    wo_set(norm, true);
    LOGD("vfs: whiteout %s", norm);
}
// True when this dump entry was deleted by the game (used by directory listings).
bool vfs_is_whiteout(const char *path) {
    char norm[2048];
    normalize(path, norm, sizeof norm);
    return wo_hidden(norm);
}

// Computes the normalized Android path, upper (writable) path and, when the mapping has one, lower (read-only) path.
static bool map_paths_norm(const char *path, char *norm, size_t norm_n, wchar_t *upper, wchar_t *lower, size_t n) {
    if (!path || !*path) return false;
    normalize(path, norm, norm_n);
    const vfs_map *best = map_for(norm);
    wchar_t rest[2048];
    lower[0] = 0;
    if (best) {
        utf8_to_w(norm + best->plen, rest, 2048);
        _snwprintf(upper, n, L"%ls%ls", best->target, rest);
        if (best->lower[0]) _snwprintf(lower, n, L"%ls%ls", best->lower, rest);
    } else {
        utf8_to_w(norm, rest, 2048);
        wchar_t root[1100];
        utf8_to_w(g_opt.data_root, root, 1100);
        _snwprintf(upper, n, L"%ls\\rootfs%ls", root, rest);
    }
    upper[n - 1] = lower[n - 1] = 0;
    for (wchar_t *p = upper; *p; p++) if (*p == L'/') *p = L'\\';
    for (wchar_t *p = lower; *p; p++) if (*p == L'/') *p = L'\\';
    return true;
}

static bool exists_w(const wchar_t *p) { return GetFileAttributesW(p) != INVALID_FILE_ATTRIBUTES; }

static void trace(const char *what, const char *path, const wchar_t *out) {
    if (!g_opt.trace_fs) return;
    char o8[2048];
    w_to_utf8(out, o8, sizeof o8);
    log_msg(LOG_INFO, "vfs", "%s %s -> %s", what, path, o8);
}

// Pure upper-layer path translation without creating parent directories or clearing whiteouts.
bool vfs_upper_path(const char *path, wchar_t *out, size_t out_chars) {
    char norm[2048];
    wchar_t lower[2048];
    return map_paths_norm(path, norm, sizeof norm, out, lower, out_chars < 2048 ? out_chars : 2048);
}

// For reading: the upper file if it exists, otherwise the lower one, otherwise the upper path.
bool vfs_translate(const char *path, wchar_t *out, size_t out_chars) {
    char norm[2048];
    wchar_t lower[2048];
    if (!map_paths_norm(path, norm, sizeof norm, out, lower, out_chars < 2048 ? out_chars : 2048)) return false;
    if (lower[0] && !exists_w(out) && exists_w(lower) && !wo_hidden(norm)) wcsncpy(out, lower, out_chars);
    trace("R", path, out);
    return true;
}

static void ensure_parent_w(const wchar_t *path) {
    wchar_t tmp[2048];
    wcsncpy(tmp, path, 2047);
    tmp[2047] = 0;
    wchar_t *s = wcsrchr(tmp, L'\\');
    if (!s) return;
    *s = 0;
    if (!exists_w(tmp)) ensure_dir_w(tmp);
}

// For writing: always the upper path. Parents are created; with copy_up an existing lower-only
// file is copied first so that modifications start from its content.
bool vfs_translate_write(const char *path, wchar_t *out, size_t out_chars, bool copy_up) {
    char norm[2048];
    wchar_t lower[2048];
    if (!map_paths_norm(path, norm, sizeof norm, out, lower, out_chars < 2048 ? out_chars : 2048)) return false;
    ensure_parent_w(out);
    bool hidden = lower[0] && wo_hidden(norm);
    // A file re-created where the game deleted a dump file keeps its whiteout: the upper copy wins
    // anyway, and clearing it would expose the old dump content until the new file exists (the
    // game deletes and rewrites its PSO cache lists this way, from several threads).
    // A re-created directory does clear it, so that new children are not hidden by their parent.
    DWORD la = hidden ? GetFileAttributesW(lower) : INVALID_FILE_ATTRIBUTES;
    if (la != INVALID_FILE_ATTRIBUTES && (la & FILE_ATTRIBUTE_DIRECTORY))  // re-creating a deleted directory
        wo_recreate_dir(norm, lower);
    if (copy_up && !hidden && lower[0] && !exists_w(out) && exists_w(lower)) {
        DWORD a = GetFileAttributesW(lower);
        if (a & FILE_ATTRIBUTE_DIRECTORY) CreateDirectoryW(out, NULL);
        else {
            // Copy under a temporary name and rename it into place: readers on other threads pick the
            // upper file as soon as it exists, so it must never be visible half-copied.
            wchar_t tmp[2100];
            _snwprintf(tmp, 2100, L"%ls.cow%lu", out, GetCurrentThreadId());
            bool ok = CopyFileW(lower, tmp, FALSE);
            if (ok) SetFileAttributesW(tmp, FILE_ATTRIBUTE_NORMAL);
            if (ok && !MoveFileExW(tmp, out, 0)) {  // another thread won the race: keep its copy
                DeleteFileW(tmp);
                ok = false;
            }
            if (!ok) goto copied;
            char p8[1024];
            snprintf(p8, sizeof p8, "%s", path);
            LOGD("vfs: copy-up %s", p8);
        }
    }
copied:
    trace("W", path, out);
    return true;
}

// Lower-layer directory for merging listings (empty string when there is none).
bool vfs_lower_dir(const char *path, wchar_t *out, size_t out_chars) {
    char norm[2048];
    wchar_t upper[2048];
    if (!map_paths_norm(path, norm, sizeof norm, upper, out, out_chars < 2048 ? out_chars : 2048)) return false;
    return out[0] && exists_w(out) && !wo_hidden(norm);
}

const char *vfs_cwd(void) { return g_cwd; }
int vfs_chdir(const char *path) {
    char norm[1024];
    normalize(path, norm, sizeof norm);
    AcquireSRWLockExclusive(&g_cwd_lock);
    snprintf(g_cwd, sizeof g_cwd, "%s", norm);
    ReleaseSRWLockExclusive(&g_cwd_lock);
    return 0;
}

// ---- synthetic files ----
static char *dup_str(const char *s, size_t *len) {
    *len = strlen(s);
    char *r = malloc(*len + 1);
    memcpy(r, s, *len + 1);
    return r;
}

char *vfs_synthetic(const char *path, size_t *len) {
    char norm[1024];
    normalize(path, norm, sizeof norm);
    SYSTEM_INFO si;
    GetSystemInfo(&si);
    int ncpu = (int)si.dwNumberOfProcessors;
    char buf[65536];
    size_t o = 0;
    if (!strcmp(norm, "/proc/cpuinfo")) {
        for (int i = 0; i < ncpu && o < sizeof buf - 512; i++)
            o += snprintf(buf + o, sizeof buf - o,
                          "processor\t: %d\nvendor_id\t: GenuineIntel\nmodel name\t: x86_64 PC\ncpu MHz\t\t: 3000.000\n"
                          "flags\t\t: fpu sse sse2 ssse3 sse4_1 sse4_2 popcnt avx avx2 aes\n\n", i);
        return dup_str(buf, len);
    }
    if (!strcmp(norm, "/proc/meminfo")) {
        MEMORYSTATUSEX ms = { sizeof ms };
        GlobalMemoryStatusEx(&ms);
        snprintf(buf, sizeof buf, "MemTotal:       %llu kB\nMemFree:        %llu kB\nMemAvailable:   %llu kB\n",
                 ms.ullTotalPhys / 1024, ms.ullAvailPhys / 1024, ms.ullAvailPhys / 1024);
        return dup_str(buf, len);
    }
    if (!strcmp(norm, "/sys/devices/system/cpu/possible") || !strcmp(norm, "/sys/devices/system/cpu/present") ||
        !strcmp(norm, "/sys/devices/system/cpu/online")) {
        snprintf(buf, sizeof buf, "0-%d\n", ncpu - 1);
        return dup_str(buf, len);
    }
    if (!strcmp(norm, "/proc/self/cmdline")) {
        static const char cmd[] = "com.netease.g108na";
        *len = sizeof cmd;  // includes the NUL terminator, as on Linux
        char *r = malloc(sizeof cmd);
        memcpy(r, cmd, sizeof cmd);
        return r;
    }
    if (!strcmp(norm, "/proc/version"))
        return dup_str("Linux version 5.15.0-android (drloader) #1 SMP PREEMPT\n", len);
    if (!strcmp(norm, "/proc/self/status")) {
        snprintf(buf, sizeof buf, "Name:\tcom.netease.g108na\nState:\tR (running)\nTgid:\t%lu\nPid:\t%lu\nTracerPid:\t0\n"
                 "Uid:\t10050\t10050\t10050\t10050\nThreads:\t1\n", GetCurrentProcessId(), GetCurrentProcessId());
        return dup_str(buf, len);
    }
    if (!strcmp(norm, "/proc/self/maps")) {
        for (int i = 0; i < elf_count() && o < sizeof buf - 512; i++) {
            elf_lib *l = elf_get(i);
            o += snprintf(buf + o, sizeof buf - o, "%llx-%llx r-xp 00000000 00:00 0 /data/app/com.netease.g108na/lib/x86_64/%s\n",
                          (unsigned long long)(uintptr_t)l->base, (unsigned long long)((uintptr_t)l->base + l->span), l->name);
        }
        return dup_str(buf, len);
    }
    return NULL;
}
