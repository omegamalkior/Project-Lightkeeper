// Offline Windows test of the actual overlay and directory reader. -AA
// Run from an empty scratch folder, then repeat with --reload in the same
// folder to verify persisted deletions. No game files or device access needed.
// clang -O2 loader/tests/directory_listing.c -lbcrypt -lsynchronization -o build/directory_listing.exe
#include "../src/vfs.c"
#include "../src/shim_fs.c"

options_t g_opt;
int g_log_level;
static int last_error, failures;
int *shim_errno_ptr(void) { return &last_error; }
void log_msg(int level, const char *tag, const char *fmt, ...) {}

// Dependencies of unrelated filesystem entry points must never be called.
int elf_count(void) { abort(); }
struct elf_lib *elf_get(int i) { abort(); }
char *shim_strdup(const char *s) { abort(); }
int64_t shim_clock_ns(int clk) { abort(); }  // epoll timeout dependency since PR 38
int64_t net_fd_read(uintptr_t s, void *buf, size_t n, bool nb) { abort(); }
int64_t net_fd_write(uintptr_t s, const void *buf, size_t n, bool nb) { abort(); }
int net_fd_ready(uintptr_t s) { abort(); }
void net_fd_close(uintptr_t s) { abort(); }
int net_fd_ioctl(uintptr_t s, int req, uint64_t arg, int *flags) { abort(); }

static void check(bool ok, const char *name) {
    if (!ok) { fprintf(stderr, "FAIL: %s\n", name); failures++; }
}

static void make_file(const char *name) {
    FILE *f = fopen(name, "wbx");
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

static void listing(int want_upper) {
    l_DIR *d = dir_open("/test/PSOCache", -1);
    check(d != NULL, "open PSOCache");
    if (!d) return;
    int shared = 0, hidden = 0, added = 0;
    l_dirent *e;
    while ((e = sh_readdir(d))) {
        shared += !strcmp(e->d_name, "shared");
        hidden += !strcmp(e->d_name, "hidden");
        added += !strcmp(e->d_name, "added");
    }
    check(shared == 1, "shared entry appears exactly once");
    check(hidden == 0, "deleted child remains hidden");
    check(added == want_upper, "writable entry visibility");
    sh_closedir(d);
}

int main(int argc, char **argv) {
    bool reload = argc == 2 && !strcmp(argv[1], "--reload");
    if (argc != 1 && !reload) return 2;
    if (!reload && !CreateDirectoryA("vfs-test", NULL)) return 2;
    if (!SetCurrentDirectoryA("vfs-test")) return 2;
    if (!reload) {
        if (!CreateDirectoryA("upper", NULL) || !CreateDirectoryA("archive", NULL) ||
            !CreateDirectoryA("archive/Cache", NULL) || !CreateDirectoryA("archive/PSOCache", NULL))
            return 2;
        make_file("archive/Cache/old");
        make_file("archive/PSOCache/shared");
        make_file("archive/PSOCache/hidden");
    }
    strcpy(g_opt.data_root, ".");
    add_map("/test", "upper", "archive");
    if (!reload) {
        vfs_whiteout("/test/Cache");
        vfs_whiteout("/test/PSOCache/hidden");
    }
    for (int i = 0; i < 3; i++) absent("/test/Cache");
    check(vfs_is_whiteout("/test/Cache"), "directory deletion survives repeated opens");
    absent("/test/missing/deeper");
    check(GetFileAttributesA("upper/missing") == INVALID_FILE_ATTRIBUTES, "no parent created");
    if (!reload) {
        listing(0);
        check(GetFileAttributesA("upper/PSOCache") == INVALID_FILE_ATTRIBUTES, "no copy-up");
        if (!CreateDirectoryA("upper/PSOCache", NULL)) return 2;
        make_file("upper/PSOCache/added");
        make_file("upper/PSOCache/shared");
    }
    listing(1);
    last_error = 0;
    l_DIR *d = dir_open("/test/PSOCache/shared", -1);
    check(!d && last_error == L_ENOTDIR, "file is not a directory");
    if (d) sh_closedir(d);
    printf("directory listing failures: %d\n", failures);
    return failures != 0;
}
