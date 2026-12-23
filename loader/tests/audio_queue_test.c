// Standalone Windows regression test for OpenSL ES buffer queue accounting,
// NULL out-pointer guards, silent-audio cancellation paths, and fast player teardown.
// No WinMM device or audio hardware is opened.
// clang -std=c17 -D_CRT_SECURE_NO_WARNINGS loader/tests/audio_queue_test.c -luser32 -lgdi32 -lwinmm -lsynchronization -o build/audio_queue_test.exe
#include <windows.h>
#include <mmsystem.h>
#include <stdio.h>
#include <assert.h>

static WAVEHDR *submitted[64];
static int pending;
static ULONGLONG mock_tick_ms = 1000;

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
#define GetTickCount64() mock_tick_ms
#include "../src/audio_sl.c"

int g_log_level;
options_t g_opt;
void log_msg(int level, const char *tag, const char *fmt, ...) {}
void *shim_lookup(const char *name) { return NULL; }

static int calls;
static SYSV void refill(void *caller, void *ctx) { (void)caller; (void)ctx; calls++; }

static int failures;
#define CHECK(expr) do { if (!(expr)) { fprintf(stderr, "line %d: %s\n", __LINE__, #expr); failures++; } } while (0)

static void init_player(sl_obj *o, HWAVEOUT wo) {
    memset(o, 0, sizeof *o);
    InitializeCriticalSection(&o->lock);
    o->kind = K_PLAYER;
    o->wo = wo;
    o->bytes_per_sec = 192000;  // 48 kHz stereo PCM16 (4 bytes/frame, 192 bytes/ms)
    o->obj.o = o->bq.o = o->play.o = o;
    o->play_state = 3;
    o->cb = refill;
}

static void free_player(sl_obj *o) {
    for (int i = 0; i < NBUF; i++) free(o->hdr[i].lpData);
    DeleteCriticalSection(&o->lock);
}

static void silent_drain(sl_obj *o, uint64_t ahead_us) {
    o->scheduled = true;
    o->due_us = mock_tick_ms * 1000ULL + ahead_us;
    player_drain(o, true);
}

static void test_waveout_accounting(void) {
    sl_obj o;
    init_player(&o, (HWAVEOUT)(uintptr_t)1);
    calls = 0;
    pending = 0;
    char data[3840] = {0};  // 20 ms
    uint32_t ms = 0, st = 0, state[2] = {0};

    // NULL out-pointer guards must return SL_PARAM instead of faulting.
    CHECK(play_GetPlayState(&o.play, NULL) == SL_PARAM);
    CHECK(play_GetDuration(&o.play, NULL) == SL_PARAM);
    CHECK(play_GetPosition(&o.play, NULL) == SL_PARAM);
    CHECK(bq_GetState(&o.bq, NULL) == SL_PARAM);
    CHECK(obj_GetState(&o.obj, NULL) == SL_PARAM);
    CHECK(play_GetPlayState(&o.play, &st) == SL_OK && st == 3);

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

    free_player(&o);
}

static void test_silent_accounting(void) {
    g_opt.silent_audio = true;
    char pcm[3840] = {0};
    uint32_t ms = 0, state[2] = {0};

    // 1. Clear discards pending non-due blocks without inflating played_bytes or playIndex.
    {
        sl_obj o;
        init_player(&o, NULL);
        calls = 0;
        CHECK(bq_Enqueue(&o.bq, pcm, 960) == SL_OK);   // 5 ms
        silent_drain(&o, 0);
        CHECK(bq_Enqueue(&o.bq, pcm, 1920) == SL_OK);  // 10 ms
        CHECK(bq_Enqueue(&o.bq, pcm, 3840) == SL_OK);  // 20 ms
        silent_drain(&o, 1);                           // not due
        CHECK(bq_Clear(&o.bq) == SL_OK);
        play_GetPosition(&o.play, &ms);
        bq_GetState(&o.bq, state);
        CHECK(ms == 5 && state[0] == 0 && state[1] == 0 && calls == 1);
        free_player(&o);
    }

    // 2. Stop + restart resets position and playIndex cleanly.
    {
        sl_obj o;
        init_player(&o, NULL);
        calls = 0;
        CHECK(bq_Enqueue(&o.bq, pcm, 960) == SL_OK);   // 5 ms
        silent_drain(&o, 0);
        CHECK(bq_Enqueue(&o.bq, pcm, 1920) == SL_OK);  // 10 ms
        CHECK(bq_Enqueue(&o.bq, pcm, 3840) == SL_OK);  // 20 ms
        silent_drain(&o, 1);
        CHECK(play_SetPlayState(&o.play, 1) == SL_OK);
        play_GetPosition(&o.play, &ms);
        CHECK(ms == 0 && o.count == 0);
        CHECK(play_SetPlayState(&o.play, 3) == SL_OK);
        CHECK(bq_Enqueue(&o.bq, pcm, 1920) == SL_OK);  // 10 ms
        silent_drain(&o, 0);
        play_GetPosition(&o.play, &ms);
        bq_GetState(&o.bq, state);
        CHECK(ms == 10 && state[0] == 0 && state[1] == 1 && calls == 2);
        free_player(&o);
    }

    // 3. Dispose/stop with full queue does not count discarded buffers as played.
    {
        sl_obj o;
        init_player(&o, NULL);
        calls = 0;
        for (int i = 0; i < NBUF; i++) CHECK(bq_Enqueue(&o.bq, pcm, 192) == SL_OK);
        CHECK(bq_Enqueue(&o.bq, pcm, 192) == SL_BUFFER_INSUFFICIENT);
        silent_drain(&o, 1);
        o.play_state = 1;
        player_reset(&o);
        bq_GetState(&o.bq, state);
        CHECK(o.played_bytes == 0 && state[0] == 0 && state[1] == 0 && calls == 0);
        free_player(&o);
    }

    // 4. Reuse after clear: stale cleared block must not pollute subsequent cue.
    {
        sl_obj o;
        init_player(&o, NULL);
        calls = 0;
        CHECK(bq_Enqueue(&o.bq, pcm, 3840) == SL_OK);  // 20 ms, cancelled
        silent_drain(&o, 1);
        CHECK(bq_Clear(&o.bq) == SL_OK);
        CHECK(bq_Enqueue(&o.bq, pcm, 960) == SL_OK);   // 5 ms, completed
        silent_drain(&o, 0);
        play_GetPosition(&o.play, &ms);
        bq_GetState(&o.bq, state);
        CHECK(ms == 5 && state[0] == 0 && state[1] == 1 && calls == 1);
        free_player(&o);
    }

    // 5. Clear with one block due: collect the due completion, discard the queued remainder.
    {
        sl_obj o;
        init_player(&o, NULL);
        calls = 0;
        CHECK(bq_Enqueue(&o.bq, pcm, 960) == SL_OK);   // 5 ms, due at Clear
        CHECK(bq_Enqueue(&o.bq, pcm, 3840) == SL_OK);  // 20 ms, not due
        o.scheduled = true;
        o.due_us = mock_tick_ms * 1000ULL;
        CHECK(bq_Clear(&o.bq) == SL_OK);
        play_GetPosition(&o.play, &ms);
        bq_GetState(&o.bq, state);
        CHECK(ms == 5 && state[0] == 0 && state[1] == 0 && calls == 0);
        free_player(&o);
    }

    // 6. Live silent player thread wakes promptly on obj_Destroy instead of waiting 50 ms.
    {
        uint32_t loc[2] = { 0x800007BD, 2 };
        uint32_t fmt[7] = { 2, 2, 48000000, 16, 16, 3, 2 };
        uint32_t out_loc[2] = { 0x00000004, 0 };
        sl_data src = { loc, fmt }, sink = { out_loc, NULL };
        void *pl_obj = NULL;
        CHECK(eng_CreateAudioPlayer(NULL, &pl_obj, &src, &sink, 0, NULL, NULL) == SL_OK);
        if (pl_obj) {
            Sleep(2);
            obj_Destroy(pl_obj);
        }
    }

    // 7. Malformed audio formats and NULL out-pointers return SL_PARAM cleanly.
    {
        uint32_t bad_fmt[7] = { 2, 0, 0, 0, 0, 0, 2 };
        sl_data bad_src = { NULL, bad_fmt };
        void *bad_obj = NULL;
        CHECK(eng_CreateAudioPlayer(NULL, &bad_obj, &bad_src, NULL, 0, NULL, NULL) == SL_PARAM && bad_obj == NULL);
        CHECK(eng_CreateAudioPlayer(NULL, NULL, &bad_src, NULL, 0, NULL, NULL) == SL_PARAM);
        CHECK(eng_CreateOutputMix(NULL, NULL, 0, NULL, NULL) == SL_PARAM);
        CHECK(sh_slCreateEngine(NULL, 0, NULL, 0, NULL, NULL) == SL_PARAM);
    }

    g_opt.silent_audio = false;
}

int main(void) {
    test_waveout_accounting();
    test_silent_accounting();
    printf("Audio queue: %d failed checks\n", failures);
    return failures != 0;
}
