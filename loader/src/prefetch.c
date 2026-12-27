// The game reads its packages (22 GB) in small pieces at scattered places, which a hard disk does at 10 to 30 MB/s.
// So the loader notes which 64 KB blocks a session read, and the next one reads them in the order of the disk, in
// the background, from the start on. They land in the file cache of Windows; the game then finds them
// there. Only the numbers of the blocks are saved (<data root>\prefetch.bin), none of the content.
#include "prefetch.h"
#include <winioctl.h>
#include <stdio.h>
#include <stdlib.h>

enum { BLOCK = 65536, CHUNK = 16, WINDOW = 4, GAP = 4, MAX_FILES = 64, KEEP = 5, EARLY = 0x80, EARLY_BLOCKS = 6000 };
static const int64_t MIN_SIZE = 16 << 20;
static const char MAGIC[8] = "LKPF002";

// age of a block: 0 not used, 1 used in this session, 2 in the last one, ... Forgotten after KEEP. With EARLY, it was
// among the first EARLY_BLOCKS of its session: a start up to the title screen uses about 5,000.
#define AGE(a) ((a) & 0x7f)
typedef struct {
    wchar_t path[1024];
    int64_t size, mtime;
    uint32_t blocks;
    uint8_t *age;
    uint8_t *cached;  // blocks that this session has read, or that were read ahead for it
    bool disk;        // on a hard disk
} pfile;
static pfile g_files[MAX_FILES];
static volatile LONG g_n;
static SRWLOCK g_lock = SRWLOCK_INIT;
static volatile LONG g_dirty, g_used;
bool g_prefetch = true;

static void data_path(wchar_t *out, const wchar_t *name) {
    wchar_t root[1024];
    utf8_to_w(g_opt.data_root, root, 1024);
    _snwprintf(out, 1100, L"%ls\\%ls", root, name);
}
static bool identify(HANDLE h, int64_t *size, int64_t *mtime) {
    LARGE_INTEGER s;
    FILETIME t;
    if (!GetFileSizeEx(h, &s) || s.QuadPart < MIN_SIZE || !GetFileTime(h, NULL, NULL, &t)) return false;
    *size = s.QuadPart;
    *mtime = (int64_t)t.dwHighDateTime << 32 | t.dwLowDateTime;
    return true;
}

// True for a disk with moving heads. Unknown counts as no.
static bool seeks(const wchar_t *path) {
    wchar_t root[1024], volume[64];
    if (!GetVolumePathNameW(path, root, 1024) || !GetVolumeNameForVolumeMountPointW(root, volume, 64)) return false;
    volume[wcslen(volume) - 1] = 0;  // without the last backslash it is the volume itself
    HANDLE h = CreateFileW(volume, 0, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING, 0, NULL);
    if (h == INVALID_HANDLE_VALUE) return false;
    STORAGE_PROPERTY_QUERY q = { StorageDeviceSeekPenaltyProperty, PropertyStandardQuery };
    DEVICE_SEEK_PENALTY_DESCRIPTOR d = { 0 };
    DWORD n;
    bool ok = DeviceIoControl(h, IOCTL_STORAGE_QUERY_PROPERTY, &q, sizeof q, &d, sizeof d, &n, NULL);
    CloseHandle(h);
    return ok && d.IncursSeekPenalty;
}
static bool add(pfile f) {  // g_lock held, or before other threads run
    if (g_n == MAX_FILES || !f.age || !(f.cached = calloc(f.blocks, 1))) return false;
    f.disk = seeks(f.path);
    g_files[g_n] = f;
    InterlockedIncrement(&g_n);
    return true;
}

int prefetch_track(const wchar_t *path, HANDLE h) {
    int64_t size, mtime;
    if (!g_prefetch || !identify(h, &size, &mtime) || wcslen(path) >= 1024) return 0;
    AcquireSRWLockExclusive(&g_lock);
    int i = 0;
    while (i < g_n && _wcsicmp(g_files[i].path, path)) i++;
    if (i == g_n) {
        pfile n = { .size = size, .mtime = mtime, .blocks = (uint32_t)((size + BLOCK - 1) / BLOCK) };
        wcscpy(n.path, path);
        n.age = calloc(n.blocks, 1);
        if (!add(n)) { free(n.age); i = -1; }
    } else if (g_files[i].size != size || g_files[i].mtime != mtime) i = -1;  // changed while we run: not followed
    ReleaseSRWLockExclusive(&g_lock);
    return i + 1;
}
// Before a small read of the game. A hard disk needs 7 ms to get to a place and 1.5 ms to read 256 KB there, and what
// the game reads next is often close by. So the first read of a place brings the whole 256 KB into the file cache.
void prefetch_before(int file, int64_t offset, int64_t bytes) {
    if (file <= 0 || bytes <= 0 || offset < 0 || bytes >= WINDOW * BLOCK) return;
    pfile *f = &g_files[file - 1];
    if (!f->disk || offset + bytes > f->size) return;
    for (uint32_t b = (uint32_t)(offset / BLOCK); b <= (offset + bytes - 1) / BLOCK; b++) {
        if (f->cached[b]) continue;
        uint32_t first = b / WINDOW * WINDOW, n = min(WINDOW, f->blocks - first);
        memset(f->cached + first, 1, n);
        HANDLE h = CreateFileW(f->path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL, OPEN_EXISTING, 0, NULL);
        void *buf = malloc(WINDOW * BLOCK);
        if (h != INVALID_HANDLE_VALUE && buf) {
            OVERLAPPED at = { .Offset = (DWORD)((uint64_t)first * BLOCK), .OffsetHigh = (DWORD)((uint64_t)first * BLOCK >> 32) };
            DWORD got;
            ReadFile(h, buf, n * BLOCK, &got, &at);  // if it fails, the game's own read reports it
        }
        free(buf);
        if (h != INVALID_HANDLE_VALUE) CloseHandle(h);
    }
}
void prefetch_used(int file, int64_t offset, int64_t bytes) {
    if (file <= 0 || bytes <= 0 || offset < 0) return;
    pfile *f = &g_files[file - 1];
    for (int64_t b = offset / BLOCK; b <= (offset + bytes - 1) / BLOCK && b < f->blocks; b++) {
        f->cached[b] = 1;
        if (AGE(f->age[b]) != 1) {
            f->age[b] = InterlockedIncrement(&g_used) <= EARLY_BLOCKS ? 1 | EARLY : 1;
            g_dirty = 1;
        }
    }
}

static void load(void) {
    wchar_t p[1100];
    data_path(p, L"prefetch.bin");
    FILE *in = _wfopen(p, L"rb");
    if (!in) return;
    char magic[8];
    int32_t n = 0;
    bool ok = fread(magic, 8, 1, in) == 1 && !memcmp(magic, MAGIC, 8) && fread(&n, 4, 1, in) == 1 && n >= 0 && n <= MAX_FILES;
    for (int i = 0; ok && i < n; i++) {
        pfile f = { 0 };
        int64_t size, mtime;
        ok = fread(f.path, sizeof f.path, 1, in) == 1 && fread(&f.size, 8, 1, in) == 1 && fread(&f.mtime, 8, 1, in) == 1 &&
             f.size >= MIN_SIZE && f.size < (int64_t)1 << 40;
        if (!ok) break;
        f.path[1023] = 0;
        f.blocks = (uint32_t)((f.size + BLOCK - 1) / BLOCK);
        f.age = malloc(f.blocks);
        ok = f.age && fread(f.age, f.blocks, 1, in) == 1;
        HANDLE h = ok ? CreateFileW(f.path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL, OPEN_EXISTING, 0, NULL)
                      : INVALID_HANDLE_VALUE;
        bool same = h != INVALID_HANDLE_VALUE && identify(h, &size, &mtime) && size == f.size && mtime == f.mtime;
        if (h != INVALID_HANDLE_VALUE) CloseHandle(h);
        if (!same) { free(f.age); continue; }  // updated or gone: its old blocks say nothing
        for (uint32_t b = 0; b < f.blocks; b++) f.age[b] = AGE(f.age[b]) && AGE(f.age[b]) < KEEP ? f.age[b] + 1 : 0;
        if (!add(f)) free(f.age);
    }
    fclose(in);
    if (!ok) LOGW("prefetch: prefetch.bin is damaged, starting anew");
}

void prefetch_save(void) {
    if (!g_prefetch || !InterlockedExchange(&g_dirty, 0)) return;
    static SRWLOCK one = SRWLOCK_INIT;
    wchar_t p[1100], tmp[1100];
    data_path(p, L"prefetch.bin");
    data_path(tmp, L"prefetch.tmp");
    AcquireSRWLockExclusive(&one);
    FILE *out = _wfopen(tmp, L"wb");
    if (out) {
        int32_t n = g_n;
        bool ok = fwrite(MAGIC, 8, 1, out) == 1 && fwrite(&n, 4, 1, out) == 1;
        for (int i = 0; ok && i < n; i++) {
            pfile *f = &g_files[i];
            ok = fwrite(f->path, sizeof f->path, 1, out) == 1 && fwrite(&f->size, 8, 1, out) == 1 &&
                 fwrite(&f->mtime, 8, 1, out) == 1 && fwrite(f->age, f->blocks, 1, out) == 1;
        }
        ok &= !fclose(out);
        if (!ok || !MoveFileExW(tmp, p, MOVEFILE_REPLACE_EXISTING)) LOGW("prefetch: prefetch.bin could not be written");
    }
    ReleaseSRWLockExclusive(&one);
}

static bool wanted(uint8_t age, int from, int to, bool early) {
    return AGE(age) >= from && AGE(age) <= to && (!early || (age & EARLY));
}
// Reads the blocks of the ages from..to that the game has not read yet itself; with early, only those marked EARLY.
static int64_t read_ages(uint8_t *buf, int from, int to, bool early, int64_t budget) {
    int64_t total = 0;
    int n = g_n;
    for (int i = 0; i < n; i++) {
        pfile *f = &g_files[i];
        HANDLE h = CreateFileW(f->path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL, OPEN_EXISTING, 0, NULL);
        if (h == INVALID_HANDLE_VALUE) continue;
        for (uint32_t b = 0; b < f->blocks && total < budget;) {
            if (!wanted(f->age[b], from, to, early)) { b++; continue; }
            uint32_t last = b;  // over small gaps: reading them costs less than another seek
            for (uint32_t k = b + 1; k < f->blocks && k < b + CHUNK && k <= last + GAP; k++)
                if (wanted(f->age[k], from, to, early)) last = k;
            OVERLAPPED at = { .Offset = (DWORD)((uint64_t)b * BLOCK), .OffsetHigh = (DWORD)((uint64_t)b * BLOCK >> 32) };
            DWORD got = 0;
            if (!ReadFile(h, buf, (last - b + 1) * BLOCK, &got, &at)) break;
            total += got;
            memset(f->cached + b, 1, last - b + 1);
            b = last + 1;
        }
        CloseHandle(h);
    }
    return total;
}

static DWORD WINAPI prefetch_thread(void *arg) {
    // Low disk priority: what the game asks for itself goes first. But what we read should stay in memory.
    SetThreadPriority(GetCurrentThread(), THREAD_MODE_BACKGROUND_BEGIN);
    MEMORY_PRIORITY_INFORMATION keep = { MEMORY_PRIORITY_NORMAL };
    SetThreadInformation(GetCurrentThread(), ThreadMemoryPriority, &keep, sizeof keep);
    MEMORYSTATUSEX ms = { sizeof ms };
    int64_t budget = GlobalMemoryStatusEx(&ms) ? (int64_t)(ms.ullAvailPhys / 2) : 1 << 30;
    uint8_t *buf = malloc(CHUNK * BLOCK);
    if (buf) {
        ULONGLONG t0 = GetTickCount64();
        int64_t n = read_ages(buf, 2, 2, true, budget);  // the start comes first: it is already under way
        if (n) LOGI("prefetch: %lld MB for the start read ahead in %.1f s", (long long)(n >> 20), (GetTickCount64() - t0) / 1000.0);
        if (n < budget) n += read_ages(buf, 2, 2, false, budget - n);
        if (n < budget) n += read_ages(buf, 3, KEEP, false, budget - n);
        if (n) LOGI("prefetch: %lld MB read ahead in %.1f s", (long long)(n >> 20), (GetTickCount64() - t0) / 1000.0);
        free(buf);
    }
    for (;;) { Sleep(60000); prefetch_save(); }  // a run may also end without warning
}

void prefetch_start(void) {
    if (!g_prefetch) return;
    load();
    CloseHandle(CreateThread(NULL, 0, prefetch_thread, NULL, 0, NULL));
}
