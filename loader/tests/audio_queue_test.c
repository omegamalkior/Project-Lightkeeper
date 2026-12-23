// Standalone Windows regression test. No WinMM import library or audio device.
#include <windows.h>
#include <mmsystem.h>
#include <stdio.h>
#include <assert.h>

static WAVEHDR *submitted[64];
static int pending;
static void finish(int n) {
    assert(n <= pending);
    for (int i = 0; i < n; ++i) submitted[i]->dwFlags |= WHDR_DONE;
    pending -= n;
    memmove(submitted, submitted + n, pending * sizeof submitted[0]);
}

#define waveOutOpen(...) MMSYSERR_NODRIVER
#define waveOutPrepareHeader(...) MMSYSERR_NOERROR
#define waveOutWrite(device, header, size) (submitted[pending++] = (header), MMSYSERR_NOERROR)
#define waveOutUnprepareHeader(...) ((void)0)
#define waveOutPause(...) ((void)0)
#define waveOutRestart(...) ((void)0)
#define waveOutReset(...) finish(pending)
#define waveOutClose(...) MMSYSERR_NOERROR
#include "../src/audio_sl.c"

int g_log_level;
options_t g_opt;
void log_msg(int level, const char *tag, const char *fmt, ...) {}
void *shim_lookup(const char *name) { return NULL; }
static int calls;
static SYSV void refill(void *caller, void *ctx) { calls++; }

int main(void) {
    sl_obj o = {0};
    InitializeCriticalSection(&o.lock);
    o.wo = (HWAVEOUT)(uintptr_t)1;
    o.bytes_per_sec = 192000;
    o.bq.o = o.play.o = &o;
    o.play_state = 3;
    o.cb = refill;
    char data[3840] = {0};  // 20 ms
    uint32_t ms, state[2];
    int failures = 0;
#define CHECK(expr) do { if (!(expr)) { fprintf(stderr, "line %d: %s\n", __LINE__, #expr); failures++; } } while (0)
    for (int i = 0; i < 4; i++) bq_Enqueue(&o.bq, data, sizeof data);
    finish(1);
    player_drain(&o, true);
    finish(1);  // completed just before clear, still awaiting collection
    bq_Clear(&o.bq);
    play_GetPosition(&o.play, &ms);
    CHECK(ms == 40 && calls == 1 && pending == 0);
    play_SetPlayState(&o.play, 1);
    play_GetPosition(&o.play, &ms);
    CHECK(ms == 0);
    play_SetPlayState(&o.play, 3);
    bq_Enqueue(&o.bq, data, sizeof data);
    bq_Clear(&o.bq);
    play_GetPosition(&o.play, &ms);
    CHECK(ms == 0);
    bq_GetState(&o.bq, state);
    CHECK(state[0] == 0 && state[1] == 0);
    for (int i = 0; i < NBUF + 1; ++i) {
        bq_Enqueue(&o.bq, data, sizeof data);
        finish(1);
        player_drain(&o, true);
    }
    bq_GetState(&o.bq, state);
    CHECK(state[1] == NBUF + 1 && calls == NBUF + 2);
    play_SetPlayState(&o.play, 2);
    bq_Clear(&o.bq);
    play_GetPosition(&o.play, &ms);
    CHECK(ms == 0);
    for (int i = 0; i < NBUF; i++) free(o.hdr[i].lpData);
    DeleteCriticalSection(&o.lock);
    printf("Audio queue: %d failed checks\n", failures);
    return failures != 0;
}
