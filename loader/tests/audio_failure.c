// Standalone Windows regression test. Build from the repository root with
// clang loader/tests/audio_failure.c -lwinmm -o build/audio_failure.exe
#include <windows.h>
#include <mmsystem.h>
#include <stdio.h>

enum failure { FIRST_WRITE, PREPARE, SECOND_WRITE };
static enum failure failure;
static int writes, prepared, released, resets;

static MMRESULT mock_prepare(HWAVEOUT device, WAVEHDR *h, UINT size) {
    if (failure == PREPARE) return MMSYSERR_ERROR;
    prepared++;
    h->dwFlags |= WHDR_PREPARED;
    return MMSYSERR_NOERROR;
}
static MMRESULT mock_write(HWAVEOUT device, WAVEHDR *h, UINT size) {
    writes++;
    if (failure == SECOND_WRITE && writes == 1) {
        h->dwFlags |= WHDR_INQUEUE;
        return MMSYSERR_NOERROR;
    }
    return MMSYSERR_ERROR;
}
static MMRESULT mock_unprepare(HWAVEOUT device, WAVEHDR *h, UINT size) {
    if (!resets) return WAVERR_STILLPLAYING;
    if (h->dwFlags & WHDR_PREPARED) released++;
    h->dwFlags = 0;
    return MMSYSERR_NOERROR;
}
static MMRESULT mock_reset(HWAVEOUT device) { resets++; return MMSYSERR_NOERROR; }
#define waveOutPrepareHeader mock_prepare
#define waveOutWrite mock_write
#define waveOutReset mock_reset
#define waveOutUnprepareHeader mock_unprepare
#define waveOutClose(device) MMSYSERR_NOERROR
#define waveOutPause(device) ((void)0)
#define waveOutRestart(device) ((void)0)
#include "../src/audio_sl.c"

int g_log_level;
options_t g_opt;
void *shim_lookup(const char *name) { return NULL; }
void log_msg(int level, const char *tag, const char *fmt, ...) {}

static LONG calls;
static char pcm[3840];  // 20 ms at 48 kHz stereo PCM16
static SYSV void refill(void *queue, void *ctx) {
    // Cap the loop so a broken implementation that spins can still terminate.
    if (InterlockedIncrement(&calls) < 100) bq_Enqueue(queue, pcm, sizeof pcm);
}

struct test_start {
    sl_obj *player;
    HANDLE ready;
};

static DWORD WINAPI start_player(void *arg) {
    struct test_start *start = arg;
    if (!SetEvent(start->ready)) return 1;
    return player_thread(start->player);
}

static bool run(enum failure mode, unsigned bytes_per_sec, LONG expected_calls) {
    failure = mode;
    calls = writes = prepared = released = resets = 0;
    sl_obj *o = new_obj(K_PLAYER);
    InitializeCriticalSection(&o->lock);
    o->ev = CreateEventW(NULL, FALSE, FALSE, NULL);
    o->wo = (HWAVEOUT)1;
    o->play_state = 3;
    o->bytes_per_sec = bytes_per_sec;
    o->bq.o = o;
    o->cb = refill;
    bq_Enqueue(&o->bq, pcm, sizeof pcm);
    if (mode == SECOND_WRITE) bq_Enqueue(&o->bq, pcm, sizeof pcm);
    // Thread startup can consume most of the callback measurement window on a busy runner.
    struct test_start start = {o, CreateEventW(NULL, FALSE, FALSE, NULL)};
    if (!start.ready) ExitProcess(2);
    o->thread = CreateThread(NULL, 0, start_player, &start, 0, NULL);
    if (!o->thread || WaitForSingleObject(start.ready, 2000) != WAIT_OBJECT_0) ExitProcess(2);
    Sleep(500);
    InterlockedExchange(&o->quit, 1);
    if (WaitForSingleObject(o->thread, 2000) != WAIT_OBJECT_0) ExitProcess(2);
    CloseHandle(start.ready);
    int expected = mode == PREPARE ? 0 : mode == SECOND_WRITE ? 2 : 1;
    printf("case %d, callbacks %ld, writes %d, released %d of %d\n", mode, calls, writes, released, prepared);
    bool ok = calls >= expected_calls / 2 && calls <= expected_calls + expected_calls / 2 && writes == expected && released == prepared &&
              resets == 1 && o->write_errors == 1;
    obj_Destroy(&o->obj);
    return ok;
}

int main(void) {
    bool ok = run(FIRST_WRITE, 192000, 25);
    ok &= run(PREPARE, 192000, 25);
    ok &= run(SECOND_WRITE, 192000, 25);
    ok &= run(FIRST_WRITE, 48000, 6);  // 80 ms buffers span multiple 50 ms waits
    return ok ? 0 : 1;
}
