// Standalone offline Windows test of shim_fs.c dir_open/dir_collect overlay rules,
// persisted whiteout preservation across restarts, and storage-alias whiteout interaction.
// Compiles with standard CI link flags (no extra libraries or game files required).
// clang -std=c17 -D_CRT_SECURE_NO_WARNINGS loader/tests/directory_listing.c -luser32 -lgdi32 -lwinmm -lsynchronization -o build/directory_listing.exe
#include <windows.h>
#include <bcrypt.h>
#define BCryptGenRandom(...) (abort(), 0)
#include "../src/vfs.c"
#include "../src/shim_fs.c"

options_t g_opt;
int g_log_level;
static int last_error, failures;
int *shim_errno_ptr(void) { return &last_error; }
void log_msg(int level, const char *tag, const char *fmt, ...) {}

// --perf is off and no file is followed by the read-ahead (prefetch.c).
bool g_perf;
int64_t perf_now(void) { abort(); }
void perf_end_(enum perf_kind k, int64_t start, int64_t bytes) { abort(); }
int prefetch_track(const wchar_t *path, HANDLE h) { return 0; }
void prefetch_before(int file, int64_t offset, int64_t bytes) { if (file) abort(); }
void prefetch_used(int file, int64_t offset, int64_t bytes) { if (file) abort(); }

// Dependencies of unrelated filesystem entry points must never be called.
int elf_count(void) { abort(); }
struct elf_lib *elf_get(int i) { abort(); }
char *shim_strdup(const char *s) { abort(); }
int64_t shim_clock_ns(int clk) { abort(); }
int64_t net_fd_read(uintptr_t s, void *buf, size_t n, bool nb) { abort(); }
int64_t net_fd_write(uintptr_t s, const void *buf, size_t n, bool nb) { abort(); }
int net_fd_ready(uintptr_t s) { abort(); }
void net_fd_close(uintptr_t s) { abort(); }
int net_fd_ioctl(uintptr_t s, int req, uint64_t arg, int *flags) { abort(); }

static void check(bool ok, const char *name) {
    if (!ok) { fprintf(stderr, "FAIL: %s\n", name); failures++; }
}

static void reset_vfs_state(void) {
    for (int i = 0; i < g_nwo; i++) free(g_wo[i]);
    free(g_wo);
    g_wo = NULL;
    g_nwo = 0;
    g_capwo = 0;
    g_wo_loaded = false;
    g_nmap = 0;
}

static void rm_tree_a(const char *dir) {
    char pat[1200];
    snprintf(pat, sizeof pat, "%s\\*", dir);
    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileA(pat, &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (!strcmp(fd.cFileName, ".") || !strcmp(fd.cFileName, "..")) continue;
            char child[1400];
            snprintf(child, sizeof child, "%s\\%s", dir, fd.cFileName);
            if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) rm_tree_a(child);
            else { SetFileAttributesA(child, FILE_ATTRIBUTE_NORMAL); DeleteFileA(child); }
        } while (FindNextFileA(h, &fd));
        FindClose(h);
    }
    RemoveDirectoryA(dir);
}

static void make_file(const char *name) {
    FILE *f = fopen(name, "wb");
    if (!f) exit(2);
    fputs("fixture", f);
    fclose(f);
}

static void absent(const char *path) {
    last_error = 0;
    l_DIR *d = dir_open(path, -1);
    check(!d && last_error == L_ENOENT, path);
    if (d) sh_closedir(d);
}

static void listing(const char *path, int want_upper) {
    l_DIR *d = dir_open(path, -1);
    check(d != NULL, "open PSOCache");
    if (!d) return;
    int shared = 0, hidden = 0, added = 0, dots = 0;
    l_dirent *e;
    while ((e = sh_readdir(d))) {
        shared += !strcmp(e->d_name, "shared");
        hidden += !strcmp(e->d_name, "hidden");
        added += !strcmp(e->d_name, "added");
        dots += !strcmp(e->d_name, ".") || !strcmp(e->d_name, "..");
    }
    check(shared == 1, "shared entry appears exactly once");
    check(hidden == 0, "deleted child remains hidden");
    check(added == want_upper, "writable entry visibility");
    check(dots == 2, "dot entries appear exactly once");
    sh_closedir(d);
}

static void run_pass(const char *root, bool reload) {
    reset_vfs_state();
    snprintf(g_opt.data_root, sizeof g_opt.data_root, "%s", root);
    snprintf(g_opt.dump_root, sizeof g_opt.dump_root, "%s\\dump", root);
    vfs_init();

    char up_path[1200], low_path[1200];
    snprintf(up_path, sizeof up_path, "%s\\upper", root);
    snprintf(low_path, sizeof low_path, "%s\\archive", root);
    add_map("/test", up_path, low_path);

    if (!reload) {
        vfs_whiteout("/test/Cache");
        vfs_whiteout("/test/PSOCache/hidden");
        vfs_whiteout("/sdcard/Android/data/com.netease.g108na/files/AliasCache");
        vfs_whiteout("/sdcard/Android/data/com.netease.g108na/files/AliasDir/hidden");
    }
    for (int i = 0; i < 3; i++) {
        absent("/test/Cache");
        absent("/storage/emulated/0/Android/data/com.netease.g108na/files/AliasCache");
    }
    check(vfs_is_whiteout("/test/Cache"), "directory deletion survives repeated opens");
    check(vfs_is_whiteout("/storage/emulated/0/Android/data/com.netease.g108na/files/AliasCache"),
          "alias directory deletion survives repeated opens");

    absent("/test/missing/deeper");
    char probe[1200];
    snprintf(probe, sizeof probe, "%s\\upper\\missing", root);
    check(GetFileAttributesA(probe) == INVALID_FILE_ATTRIBUTES, "no parent created");

    if (!reload) {
        listing("/test/PSOCache", 0);
        listing("/storage/emulated/0/Android/data/com.netease.g108na/files/AliasDir", 0);
        snprintf(probe, sizeof probe, "%s\\upper\\PSOCache", root);
        check(GetFileAttributesA(probe) == INVALID_FILE_ATTRIBUTES, "no copy-up");
        if (!CreateDirectoryA(probe, NULL)) exit(2);
        snprintf(probe, sizeof probe, "%s\\upper\\PSOCache\\added", root);
        make_file(probe);
        snprintf(probe, sizeof probe, "%s\\upper\\PSOCache\\shared", root);
        make_file(probe);
    }
    listing("/test/PSOCache", 1);
    listing("/storage/emulated/0/Android/data/com.netease.g108na/files/AliasDir", 0);

    last_error = 0;
    l_DIR *d = dir_open("/test/PSOCache/shared", -1);
    check(!d && last_error == L_ENOTDIR, "file is not a directory");
    if (d) sh_closedir(d);
}

int main(void) {
    char tmp[MAX_PATH], root[1024], p[1200];
    DWORD n = GetTempPathA(sizeof tmp, tmp);
    if (!n || n >= sizeof tmp) return 2;
    snprintf(root, sizeof root, "%sdir_listing_test_%lu", tmp, (unsigned long)GetCurrentProcessId());
    rm_tree_a(root);

    const char *dirs[] = {
        "", "\\upper", "\\archive", "\\archive\\Cache", "\\archive\\PSOCache",
        "\\dump", "\\dump\\data", "\\dump\\data\\com.netease.g108na",
        "\\dump\\data\\com.netease.g108na\\files",
        "\\dump\\data\\com.netease.g108na\\files\\AliasCache",
        "\\dump\\data\\com.netease.g108na\\files\\AliasDir",
    };
    for (size_t i = 0; i < sizeof dirs / sizeof *dirs; i++) {
        snprintf(p, sizeof p, "%s%s", root, dirs[i]);
        if (!CreateDirectoryA(p, NULL)) return 2;
    }
    const char *files[] = {
        "\\archive\\Cache\\old",
        "\\archive\\PSOCache\\shared",
        "\\archive\\PSOCache\\hidden",
        "\\dump\\data\\com.netease.g108na\\files\\AliasCache\\old",
        "\\dump\\data\\com.netease.g108na\\files\\AliasDir\\shared",
        "\\dump\\data\\com.netease.g108na\\files\\AliasDir\\hidden",
    };
    for (size_t i = 0; i < sizeof files / sizeof *files; i++) {
        snprintf(p, sizeof p, "%s%s", root, files[i]);
        make_file(p);
    }

    run_pass(root, false);
    run_pass(root, true);
    reset_vfs_state();
    rm_tree_a(root);
    printf("directory listing failures: %d\n", failures);
    return failures != 0;
}
