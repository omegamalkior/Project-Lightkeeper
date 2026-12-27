// The OpenSL ES player with a pretended sound device: none, one that fails, one that is replaced, pause and stop.
// No sound, no game files. Build from the repository root with
// clang loader/tests/audio_test.c -lole32 -o build/audio_test.exe
#include "../src/audio_sl.c"
#include <stdio.h>

int g_log_level;
options_t g_opt;  // silent_audio stays off: the pretended device below is opened
void *shim_lookup(const char *name) { return NULL; }
void log_msg(int level, const char *tag, const char *fmt, ...) {}

// ---- a device that plays in real time: 48 kHz, room for 20 ms, a signal every 10 ms ----
enum { RATE = 48, ROOM = 20 * RATE };  // frames
struct audio_out { HANDLE ready, timer; double queued; LARGE_INTEGER last; bool running; };
static volatile LONG present, gone, fail_writes, opened, closed;
static volatile LONG64 written;  // frames, all devices
static uint32_t next_sample, wrong;

static void CALLBACK tick(void *a, BOOLEAN timeout) { SetEvent(((audio_out *)a)->ready); }
static void play(audio_out *a) {
    LARGE_INTEGER now, f;
    QueryPerformanceCounter(&now);
    QueryPerformanceFrequency(&f);
    if (a->running) a->queued -= (double)(now.QuadPart - a->last.QuadPart) * RATE * 1000 / f.QuadPart;
    if (a->queued < 0) a->queued = 0;
    a->last = now;
}
audio_out *audio_out_open(const WAVEFORMATEX *format, HANDLE ready) {
    if (!present) return NULL;
    audio_out *a = calloc(1, sizeof *a);
    a->ready = ready;
    CreateTimerQueueTimer(&a->timer, NULL, tick, a, 10, 10, 0);
    InterlockedExchange(&gone, 0);
    InterlockedIncrement(&opened);
    return a;
}
void audio_out_close(audio_out *a) {
    if (!a) return;
    DeleteTimerQueueTimer(NULL, a->timer, INVALID_HANDLE_VALUE);
    free(a);
    InterlockedIncrement(&closed);
}
int audio_out_room(audio_out *a, uint32_t *queued) {
    if (gone) return -1;
    play(a);
    if (queued) *queued = (uint32_t)(a->queued + 0.999);
    return ROOM - (int)(a->queued + 0.999);
}
bool audio_out_write(audio_out *a, const void *data, uint32_t frames) {
    if (fail_writes) return false;
    for (uint32_t i = 0; i < frames; i++) {  // every sample once, in order
        uint32_t v = ((const uint32_t *)data)[i];
        if (v != next_sample) wrong++;
        next_sample = v + 1;
    }
    a->queued += frames;
    InterlockedAdd64(&written, frames);
    return true;
}
bool audio_out_start(audio_out *a) { play(a); a->running = true; return true; }
bool audio_out_pause(audio_out *a) { play(a); a->running = false; return true; }
bool audio_out_flush(audio_out *a) { a->running = false; a->queued = 0; return true; }

// ---- the game: buffers of 1024 frames (21.3 ms), four of them queued, with a running number as the samples ----
static uint32_t pcm[1024], number;
static volatile LONG calls;
static SYSV void refill(void *queue, void *ctx) {
    InterlockedIncrement(&calls);
    for (int i = 0; i < 1024; i++) pcm[i] = number++;
    bq_Enqueue(queue, pcm, sizeof pcm);
}
static bool ok = true;
static void check(const char *what, bool good) {
    printf("%s: %s\n", good ? "ok  " : "FAIL", what);
    ok &= good;
}
static bool about(LONG n, LONG expected) { return n >= expected * 3 / 4 && n <= expected * 5 / 4; }
static sl_obj *player(void) {
    calls = opened = closed = 0;
    written = 0;
    number = next_sample = wrong = 0;
    uint32_t fmt[7] = { 2, 2, 48000000, 16, 16, 3, 2 };
    sl_data src = { NULL, fmt };
    void *out;
    if (eng_CreateAudioPlayer(NULL, &out, &src, NULL, 0, NULL, NULL)) ExitProcess(2);
    sl_obj *o = OBJ(out);
    bq_RegisterCallback(&o->bq, refill, NULL);
    for (int i = 0; i < 4; i++) refill(&o->bq, NULL);
    calls = 0;
    return o;
}

int main(void) {
    present = 1;
    sl_obj *o = player();
    Sleep(200);
    check("a stopped player takes nothing", !calls && !written);
    play_SetPlayState(&o->play, 3);
    Sleep(1000);
    check("plays in real time", about(calls, 47) && about((LONG)written, 48000));
    check("each sample once, in order", !wrong);
    check("never runs dry", !o->starved);
    uint32_t ms;
    play_GetPosition(&o->play, &ms);
    check("the position is the time played", ms > 900 && ms < 1100);
    play_SetPlayState(&o->play, 2);
    Sleep(50);
    LONG before = calls;
    Sleep(200);
    check("a paused player takes nothing", calls == before);
    play_SetPlayState(&o->play, 3);
    Sleep(200);
    check("and goes on without a gap in the samples", calls > before && !wrong);

    InterlockedExchange(&gone, 1);  // another device becomes the default
    Sleep(300);
    check("another device: opened at once, nothing is skipped", opened == 2 && closed == 1 && !wrong && !o->starved);

    play_SetPlayState(&o->play, 1);
    check("stop empties the queue", !o->count);
    obj_Destroy(&o->obj);
    check("destroy closes the device", closed == opened);

    present = 0;
    o = player();
    play_SetPlayState(&o->play, 3);
    Sleep(1500);
    check("without a device the mixer goes on in real time", about(calls, 70) && !opened);
    present = 1;
    Sleep(1200);
    check("a device that appears is used", opened == 1 && written > 0);
    obj_Destroy(&o->obj);

    fail_writes = 1;
    o = player();
    play_SetPlayState(&o->play, 3);
    Sleep(2500);
    check("a device that always fails: one attempt a second, the mixer goes on", opened >= 2 && opened <= 4 && about(calls, 117));
    fail_writes = 0;
    Sleep(1200);
    check("and it plays once it works", written > 0);
    obj_Destroy(&o->obj);
    return ok ? 0 : 1;
}
