// Standalone Windows regression checks for VFS storage-alias whiteouts. No game data or services. -G
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CHECK(x) do { if (!(x)) { fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #x); return 1; } } while (0)

#include "../src/vfs.c"

options_t g_opt;
int g_log_level = LOG_ERR;
void log_msg(int level, const char *tag, const char *fmt, ...) {}
int elf_count(void) { return 0; }
elf_lib *elf_get(int i) { return NULL; }

static void reset_vfs_state(void) {
    for (int i = 0; i < g_nwo; i++) free(g_wo[i]);
    free(g_wo);
    free(g_wo_len);
    g_wo = NULL;
    g_wo_len = NULL;
    g_nwo = 0;
    g_capwo = 0;
    g_wo_loaded = false;
    g_nmap = 0;
}

static void write_file_a(const char *path, const char *text) {
    wchar_t w[2048];
    utf8_to_w(path, w, 2048);
    ensure_parent_w(w);
    FILE *f = _wfopen(w, L"wb");
    if (!f) { fprintf(stderr, "cannot create %s\n", path); exit(2); }
    fwrite(text, 1, strlen(text), f);
    fclose(f);
}

static bool path_is_lower(const wchar_t *translated, const char *dump_root) {
    wchar_t wd[1024];
    utf8_to_w(dump_root, wd, 1024);
    size_t n = wcslen(wd);
    return !_wcsnicmp(translated, wd, n);
}

static void rm_tree_w(const wchar_t *dir) {
    wchar_t pat[2100];
    _snwprintf(pat, 2100, L"%ls\\*", dir);
    WIN32_FIND_DATAW fd;
    HANDLE h = FindFirstFileW(pat, &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (!wcscmp(fd.cFileName, L".") || !wcscmp(fd.cFileName, L"..")) continue;
            wchar_t child[2100];
            _snwprintf(child, 2100, L"%ls\\%ls", dir, fd.cFileName);
            if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) rm_tree_w(child);
            else { SetFileAttributesW(child, FILE_ATTRIBUTE_NORMAL); DeleteFileW(child); }
        } while (FindNextFileW(h, &fd));
        FindClose(h);
    }
    RemoveDirectoryW(dir);
}

static int run_default_alias_checks(const char *root) {
    char dump[1024], data[1024], p[1200];
    snprintf(dump, sizeof dump, "%s\\dump_def", root);
    snprintf(data, sizeof data, "%s\\data_def", root);

    snprintf(p, sizeof p, "%s\\data\\com.netease.g108na\\files\\LocalData\\Patch\\Patch.mpkinfo", dump);
    write_file_a(p, "old-idx");
    snprintf(p, sizeof p, "%s\\data\\com.netease.g108na\\files\\LocalData\\Patch\\Other.mpkinfo", dump);
    write_file_a(p, "old-other");
    snprintf(p, sizeof p, "%s\\data\\com.netease.g108na\\files\\LocalData\\Patch\\Deleted\\stale.idx", dump);
    write_file_a(p, "stale");
    snprintf(p, sizeof p, "%s\\data\\com.netease.g108na\\files\\LocalData\\Patch\\DupDir\\legacy.idx", dump);
    write_file_a(p, "legacy");
    snprintf(p, sizeof p, "%s\\internal\\com.netease.g108na\\prefs.xml", dump);
    write_file_a(p, "old-pref");

    // Pre-seed whiteouts.txt with legacy duplicate spellings for DupDir.
    snprintf(p, sizeof p, "%s\\whiteouts.txt", data);
    write_file_a(p,
        "/sdcard/Android/data/com.netease.g108na/files/LocalData/Patch/DupDir\n"
        "/storage/emulated/0/Android/data/com.netease.g108na/files/LocalData/Patch/DupDir\n");

    reset_vfs_state();
    snprintf(g_opt.data_root, sizeof g_opt.data_root, "%s", data);
    snprintf(g_opt.dump_root, sizeof g_opt.dump_root, "%s", dump);
    vfs_init();

    const char *sd_patch = "/sdcard/Android/data/com.netease.g108na/files/LocalData/Patch/Patch.mpkinfo";
    const char *em_patch = "/storage/emulated/0/Android/data/com.netease.g108na/files/LocalData/Patch/Patch.mpkinfo";
    const char *sd_other = "/sdcard/Android/data/com.netease.g108na/files/LocalData/Patch/Other.mpkinfo";
    const char *em_other = "/storage/emulated/0/Android/data/com.netease.g108na/files/LocalData/Patch/Other.mpkinfo";
    const char *sd_del   = "/sdcard/Android/data/com.netease.g108na/files/LocalData/Patch/Deleted";
    const char *em_del   = "/storage/emulated/0/Android/data/com.netease.g108na/files/LocalData/Patch/Deleted";
    const char *sd_dup   = "/sdcard/Android/data/com.netease.g108na/files/LocalData/Patch/DupDir";
    const char *em_dup   = "/storage/emulated/0/Android/data/com.netease.g108na/files/LocalData/Patch/DupDir";
    const char *dd_pref  = "/data/data/com.netease.g108na/prefs.xml";
    const char *du_pref  = "/data/user/0/com.netease.g108na/prefs.xml";

    wchar_t out[2048];
    // 1. Before whiteout, both external spellings read from lower dump.
    CHECK(vfs_translate(sd_patch, out, 2048) && path_is_lower(out, dump));
    CHECK(vfs_translate(em_patch, out, 2048) && path_is_lower(out, dump));

    // 2. Whiteout via /sdcard must hide /storage/emulated/0 too.
    vfs_whiteout(sd_patch);
    CHECK(vfs_is_whiteout(sd_patch));
    CHECK(vfs_is_whiteout(em_patch));
    CHECK(vfs_translate(em_patch, out, 2048) && !path_is_lower(out, dump));

    // 3. Reverse direction: whiteout via /storage/emulated/0 hides /sdcard.
    vfs_whiteout(em_other);
    CHECK(vfs_is_whiteout(em_other));
    CHECK(vfs_is_whiteout(sd_other));
    CHECK(vfs_translate(sd_other, out, 2048) && !path_is_lower(out, dump));

    // 4. Internal storage alias: /data/data <-> /data/user/0.
    CHECK(vfs_translate(du_pref, out, 2048) && path_is_lower(out, dump));
    vfs_whiteout(dd_pref);
    CHECK(vfs_is_whiteout(dd_pref));
    CHECK(vfs_is_whiteout(du_pref));
    CHECK(vfs_translate(du_pref, out, 2048) && !path_is_lower(out, dump));

    // 5. Directory whiteout hides lower dir on both spellings; recreating via alternate
    //    spelling clears the directory whiteout and individually whites out lower children.
    vfs_whiteout(sd_del);
    CHECK(vfs_is_whiteout(sd_del) && vfs_is_whiteout(em_del));
    CHECK(!vfs_lower_dir(em_del, out, 2048));
    CHECK(vfs_translate_write(em_del, out, 2048, false));
    CHECK(!vfs_is_whiteout(sd_del) && !vfs_is_whiteout(em_del));
    CHECK(vfs_is_whiteout("/sdcard/Android/data/com.netease.g108na/files/LocalData/Patch/Deleted/stale.idx"));
    CHECK(vfs_is_whiteout("/storage/emulated/0/Android/data/com.netease.g108na/files/LocalData/Patch/Deleted/stale.idx"));

    // 6. Legacy duplicate whiteout entries are both cleared when recreating DupDir via alternate spelling.
    CHECK(vfs_is_whiteout(sd_dup) && vfs_is_whiteout(em_dup));
    CHECK(vfs_translate_write(em_dup, out, 2048, false));
    CHECK(!vfs_is_whiteout(sd_dup) && !vfs_is_whiteout(em_dup));
    CHECK(vfs_is_whiteout("/sdcard/Android/data/com.netease.g108na/files/LocalData/Patch/DupDir/legacy.idx"));
    CHECK(vfs_is_whiteout("/storage/emulated/0/Android/data/com.netease.g108na/files/LocalData/Patch/DupDir/legacy.idx"));

    // 7. Reload persisted whiteouts.txt into fresh state and confirm aliasing survives restart.
    reset_vfs_state();
    vfs_init();
    CHECK(vfs_is_whiteout(sd_patch) && vfs_is_whiteout(em_patch));
    CHECK(vfs_is_whiteout(sd_other) && vfs_is_whiteout(em_other));
    CHECK(vfs_is_whiteout(dd_pref) && vfs_is_whiteout(du_pref));
    CHECK(!vfs_is_whiteout(sd_dup) && !vfs_is_whiteout(em_dup));
    return 0;
}

static int run_override_isolation_check(const char *root) {
    char dump_a[1024], dump_b[1024], data[1024], up_a[1024], up_b[1024], p[1200], ini[2600];
    snprintf(dump_a, sizeof dump_a, "%s\\dump_a", root);
    snprintf(dump_b, sizeof dump_b, "%s\\dump_b", root);
    snprintf(data, sizeof data, "%s\\data_ovr", root);
    snprintf(up_a, sizeof up_a, "%s\\up_a", data);
    snprintf(up_b, sizeof up_b, "%s\\up_b", data);

    snprintf(p, sizeof p, "%s\\Patch.mpkinfo", dump_a);
    write_file_a(p, "a");
    snprintf(p, sizeof p, "%s\\Patch.mpkinfo", dump_b);
    write_file_a(p, "b");
    snprintf(p, sizeof p, "%s\\vfs.ini", data);
    snprintf(ini, sizeof ini,
        "/sdcard/Android/data/com.netease.g108na = %s | %s\n"
        "/storage/emulated/0/Android/data/com.netease.g108na = %s | %s\n",
        up_a, dump_a, up_b, dump_b);
    write_file_a(p, ini);

    reset_vfs_state();
    snprintf(g_opt.data_root, sizeof g_opt.data_root, "%s", data);
    snprintf(g_opt.dump_root, sizeof g_opt.dump_root, "%s", dump_a);
    vfs_init();

    const char *sd_f = "/sdcard/Android/data/com.netease.g108na/Patch.mpkinfo";
    const char *em_f = "/storage/emulated/0/Android/data/com.netease.g108na/Patch.mpkinfo";
    wchar_t out[2048];
    vfs_whiteout(sd_f);
    CHECK(vfs_is_whiteout(sd_f));
    CHECK(!vfs_is_whiteout(em_f));
    CHECK(vfs_translate(em_f, out, 2048) && path_is_lower(out, dump_b));
    return 0;
}

static volatile LONG g_race_stop;
static volatile LONG g_race_leaks;

static DWORD WINAPI race_reader_thread(LPVOID arg) {
    (void)arg;
    char path[256];
    wchar_t out[2048];
    while (!InterlockedCompareExchange(&g_race_stop, 0, 0)) {
        for (int i = 0; i < 64; i++) {
            snprintf(path, sizeof path, "/storage/emulated/0/Android/data/com.netease.g108na/files/LocalData/BulkDir/c%02d.idx", i);
            if (!vfs_is_whiteout(path)) InterlockedIncrement(&g_race_leaks);
            if (vfs_translate(path, out, 2048) && wcsstr(out, L"\\dump_race\\")) InterlockedIncrement(&g_race_leaks);
        }
    }
    return 0;
}

static int run_concurrency_and_ancestor_checks(const char *root) {
    char dump[1024], data[1024], p[1200];
    snprintf(dump, sizeof dump, "%s\\dump_race", root);
    snprintf(data, sizeof data, "%s\\data_race", root);
    for (int i = 0; i < 64; i++) {
        snprintf(p, sizeof p, "%s\\data\\com.netease.g108na\\files\\LocalData\\BulkDir\\c%02d.idx", dump, i);
        write_file_a(p, "x");
    }
    snprintf(p, sizeof p, "%s\\data\\com.netease.g108na\\files\\LocalData\\Anc\\Sub\\deep.idx", dump);
    write_file_a(p, "d");

    reset_vfs_state();
    snprintf(g_opt.data_root, sizeof g_opt.data_root, "%s", data);
    snprintf(g_opt.dump_root, sizeof g_opt.dump_root, "%s", dump);
    vfs_init();

    // Ancestor whiteout must not be polluted by recreating a nested child directory path.
    const char *anc = "/sdcard/Android/data/com.netease.g108na/files/LocalData/Anc";
    const char *sub = "/sdcard/Android/data/com.netease.g108na/files/LocalData/Anc/Sub";
    wchar_t out[2048];
    vfs_whiteout(anc);
    int nwo_before = g_nwo;
    CHECK(vfs_translate_write(sub, out, 2048, false));
    CHECK(g_nwo == nwo_before);
    CHECK(vfs_is_whiteout(anc) && vfs_is_whiteout(sub));

    // Concurrent readers on alternate alias must see 0 leaks during directory recreation.
    const char *bulk = "/sdcard/Android/data/com.netease.g108na/files/LocalData/BulkDir";
    vfs_whiteout(bulk);
    InterlockedExchange(&g_race_stop, 0);
    InterlockedExchange(&g_race_leaks, 0);
    HANDLE t1 = CreateThread(NULL, 0, race_reader_thread, NULL, 0, NULL);
    HANDLE t2 = CreateThread(NULL, 0, race_reader_thread, NULL, 0, NULL);
    CHECK(t1 && t2);
    Sleep(5);
    CHECK(vfs_translate_write(bulk, out, 2048, false));
    Sleep(5);
    InterlockedExchange(&g_race_stop, 1);
    CHECK(WaitForSingleObject(t1, 10000) == WAIT_OBJECT_0);
    CHECK(WaitForSingleObject(t2, 10000) == WAIT_OBJECT_0);
    CloseHandle(t1);
    CloseHandle(t2);
    CHECK(InterlockedCompareExchange(&g_race_leaks, 0, 0) == 0);
    CHECK(!vfs_is_whiteout(bulk));
    CHECK(vfs_is_whiteout("/storage/emulated/0/Android/data/com.netease.g108na/files/LocalData/BulkDir/c63.idx"));

    // Verify no leftover temp file from atomic wo_save_locked.
    wchar_t pat[1264];
    char pat8[1264];
    snprintf(pat8, sizeof pat8, "%s\\whiteouts.txt.tmp*", data);
    utf8_to_w(pat8, pat, 1264);
    WIN32_FIND_DATAW fd;
    HANDLE fh = FindFirstFileW(pat, &fd);
    CHECK(fh == INVALID_HANDLE_VALUE);
    return 0;
}

static int run_case_variant_ini_check(const char *root) {
    char dump[1024], data[1024], up[1024], p[1200], ini[2600];
    snprintf(dump, sizeof dump, "%s\\DumpCase", root);
    snprintf(data, sizeof data, "%s\\DataCase", root);
    snprintf(up, sizeof up, "%s\\UpCase", data);
    snprintf(p, sizeof p, "%s\\Patch.mpkinfo", dump);
    write_file_a(p, "c");

    char up_fwd[1024], dump_fwd[1024];
    snprintf(up_fwd, sizeof up_fwd, "%s/", up);
    snprintf(dump_fwd, sizeof dump_fwd, "%s/", dump);
    for (char *q = up_fwd; *q; q++) if (*q == '\\') *q = '/';
    for (char *q = dump_fwd; *q; q++) if (*q == '\\') *q = '/';

    snprintf(p, sizeof p, "%s\\vfs.ini", data);
    snprintf(ini, sizeof ini,
        "/sdcard/Android/data/com.netease.g108na = %s | %s\n"
        "/storage/emulated/0/Android/data/com.netease.g108na = %s | %s\n",
        up, dump, up_fwd, dump_fwd);
    write_file_a(p, ini);

    reset_vfs_state();
    snprintf(g_opt.data_root, sizeof g_opt.data_root, "%s", data);
    snprintf(g_opt.dump_root, sizeof g_opt.dump_root, "%s", dump);
    vfs_init();

    const char *sd_f = "/sdcard/Android/data/com.netease.g108na/Patch.mpkinfo";
    const char *em_f = "/storage/emulated/0/Android/data/com.netease.g108na/Patch.mpkinfo";
    vfs_whiteout(sd_f);
    CHECK(vfs_is_whiteout(sd_f));
    CHECK(vfs_is_whiteout(em_f));
    return 0;
}

int main(void) {
    char tmp[MAX_PATH], root[1024];
    DWORD n = GetTempPathA(sizeof tmp, tmp);
    CHECK(n > 0 && n < sizeof tmp);
    snprintf(root, sizeof root, "%svfs_alias_test_%lu", tmp, (unsigned long)GetCurrentProcessId());
    wchar_t wroot[1024];
    utf8_to_w(root, wroot, 1024);
    rm_tree_w(wroot);

    int rc = run_default_alias_checks(root);
    if (!rc) rc = run_override_isolation_check(root);
    if (!rc) rc = run_concurrency_and_ancestor_checks(root);
    if (!rc) rc = run_case_variant_ini_check(root);
    reset_vfs_state();
    rm_tree_w(wroot);
    if (!rc) printf("vfs_alias_test: all alias, override, concurrency and case checks passed\n");
    return rc;
}
