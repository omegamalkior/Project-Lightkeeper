// The list of blocks that the loader reads ahead, over several sessions, with stand-in files. No game files.
// Build from the repository root with
// clang loader/tests/prefetch_test.c -o build/prefetch_test.exe
// and run it with an empty folder to work in: build\prefetch_test.exe build\prefetch
#include "../src/prefetch.c"

int g_log_level;
options_t g_opt;
static int warnings, failed, checks;
void log_msg(int level, const char *tag, const char *fmt, ...) { warnings += level == LOG_WARN; }
int utf8_to_w(const char *s, wchar_t *out, int n) { return MultiByteToWideChar(CP_UTF8, 0, s, -1, out, n); }
#define CHECK(c) do { checks++; if (!(c)) { failed++; printf("line %d: %s\n", __LINE__, #c); } } while (0)

static wchar_t big[1100], little[1100], list[1100];
static uint8_t buf[CHUNK * BLOCK];

static void make(const wchar_t *path, int64_t size) {
    HANDLE h = CreateFileW(path, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, 0, NULL);
    LARGE_INTEGER s = { .QuadPart = size };
    SetFilePointerEx(h, s, NULL, FILE_BEGIN);
    SetEndOfFile(h);
    CloseHandle(h);
}
static int track(const wchar_t *path) {
    HANDLE h = CreateFileW(path, GENERIC_READ, 7, NULL, OPEN_EXISTING, 0, NULL);
    int n = prefetch_track(path, h);
    CloseHandle(h);
    return n;
}
static void next_session(void) {
    prefetch_save();
    for (int i = 0; i < g_n; i++) { free(g_files[i].age); free(g_files[i].cached); }
    memset(g_files, 0, sizeof g_files);
    g_n = g_used = 0;
    load();
}

int main(int argc, char **argv) {
    if (argc < 2) { puts("prefetch_test FOLDER"); return 2; }
    CreateDirectoryA(argv[1], NULL);
    snprintf(g_opt.data_root, sizeof g_opt.data_root, "%s", argv[1]);
    data_path(big, L"big.bin");
    data_path(little, L"small.bin");
    data_path(list, L"prefetch.bin");
    DeleteFileW(list);
    make(big, (32 << 20) + 5);
    make(little, 1 << 20);

    load();
    CHECK(g_n == 0);
    CHECK(track(little) == 0);
    int f = track(big);
    CHECK(f == 1 && track(big) == 1);
    CHECK(g_files[0].blocks == 513);
    CHECK(read_ages(buf, 2, KEEP, false, 1 << 30) == 0);
    prefetch_used(f, 10 * BLOCK - 1, 2);          // blocks 9 and 10
    prefetch_used(f, 12 * BLOCK, 1);              // 12, after a little gap
    prefetch_used(f, 400 * BLOCK, BLOCK);         // 400
    prefetch_used(f, 512 * BLOCK, 5);             // the last, partial one
    prefetch_used(f, 600 * (int64_t)BLOCK, 100);  // outside: ignored
    prefetch_used(0, 0, 100);

    next_session();
    CHECK(g_n == 1 && AGE(g_files[0].age[9]) == 2 && AGE(g_files[0].age[10]) == 2 && AGE(g_files[0].age[11]) == 0 && AGE(g_files[0].age[512]) == 2);
    CHECK(track(big) == 1);
    CHECK(read_ages(buf, 2, 2, false, 1 << 30) == 4 * BLOCK + BLOCK + 5);  // 9 to 12, 400, 512
    CHECK(read_ages(buf, 2, 2, false, 1) == 4 * BLOCK);                    // stops at the budget
    prefetch_used(1, 9 * BLOCK, 1);
    CHECK(read_ages(buf, 2, 2, false, 1 << 30) == 3 * BLOCK + BLOCK + 5);  // 9 is there already

    for (int i = 0; i < 3; i++) { prefetch_used(1, 9 * BLOCK, 1); g_dirty = 1; next_session(); }
    CHECK(AGE(g_files[0].age[9]) == 2 && AGE(g_files[0].age[400]) == 5);
    g_dirty = 1; next_session();
    CHECK(AGE(g_files[0].age[9]) == 3 && AGE(g_files[0].age[400]) == 0);      // forgotten

    g_used = EARLY_BLOCKS - 1;
    prefetch_used(1, 20 * BLOCK, 1);                                // the last early one
    prefetch_used(1, 300 * BLOCK, 1);
    next_session();
    CHECK(read_ages(buf, 2, 2, true, 1 << 30) == BLOCK);
    CHECK(read_ages(buf, 2, 2, false, 1 << 30) == 2 * BLOCK);

    memset(g_files[0].cached, 0, 513);
    g_files[0].disk = false;
    prefetch_before(1, 41 * BLOCK, 10);
    CHECK(!g_files[0].cached[41]);                                  // only for hard disks
    g_files[0].disk = true;
    prefetch_before(1, 43 * BLOCK + 9, BLOCK);                      // over the border of two windows
    CHECK(!g_files[0].cached[39] && g_files[0].cached[40] && g_files[0].cached[47] && !g_files[0].cached[48]);
    prefetch_before(1, 512 * (int64_t)BLOCK, 5);                    // the last, partial block
    CHECK(g_files[0].cached[512] && !g_files[0].cached[511]);
    prefetch_before(1, 512 * (int64_t)BLOCK, 100);                  // past the end: left to the game
    CHECK(AGE(g_files[0].age[41]) == 0);                            // not used by the game: not listed

    make(big, 33 << 20);                                            // an updated package
    g_dirty = 1; next_session();
    CHECK(g_n == 0 && warnings == 0);

    prefetch_used(track(big), 0, 1);
    prefetch_save();
    HANDLE h = CreateFileW(list, GENERIC_WRITE, 0, NULL, OPEN_EXISTING, 0, NULL);
    LARGE_INTEGER cut = { .QuadPart = 1000 };
    SetFilePointerEx(h, cut, NULL, FILE_BEGIN); SetEndOfFile(h); CloseHandle(h);
    free(g_files[0].age); g_n = 0;
    load();
    CHECK(g_n == 0 && warnings == 1);                               // a damaged list is not used
    DeleteFileW(big); DeleteFileW(little); DeleteFileW(list);
    printf("%d checks, %d failed\n", checks, failed);
    return failed != 0;
}
