// Standalone Windows regression test for the OpenSL ES buffer queue on the WASAPI backend (audio_out.h):
// NULL out-pointer guards, queue and position accounting, Clear and Stop, --silent-audio and fast teardown.
// The sound device is pretended: audio_out.c is not part of this program, so nothing can be opened or heard.
// clang -std=c17 -D_CRT_SECURE_NO_WARNINGS loader/tests/audio_queue_test.c -luser32 -lgdi32 -lwinmm -lsynchronization -o build/audio_queue_test.exe
#include "../src/audio_sl.c"
#include <stdio.h>

int g_log_level;
options_t g_opt;
void log_msg(int level, const char *tag, const char *fmt, ...) {}
void *shim_lookup(const char *name) { return NULL; }

// ---- a pretended device that only counts ----
struct audio_out { int unused; };
static audio_out device;
static volatile LONG opens, closes;
static bool present, fail_writes;
static uint32_t written;  // frames
audio_out *audio_out_open(const WAVEFORMATEX *format, HANDLE ready) {
    InterlockedIncrement(&opens);
    return present ? &device : NULL;
}
void audio_out_close(audio_out *a) { if (a) InterlockedIncrement(&closes); }
int audio_out_room(audio_out *a, uint32_t *queued) { if (queued) *queued = 0; return 4800; }
bool audio_out_write(audio_out *a, const void *data, uint32_t frames) {
    if (fail_writes) return false;
    written += frames;
    return true;
}
bool audio_out_start(audio_out *a) { return true; }
bool audio_out_pause(audio_out *a) { return true; }
bool audio_out_flush(audio_out *a) { return true; }

static int calls;
static SYSV void refill(void *caller, void *ctx) { (void)caller; (void)ctx; calls++; }

static int failures;
#define CHECK(expr) do { if (!(expr)) { fprintf(stderr, "line %d: %s\n", __LINE__, #expr); failures++; } } while (0)

// A player without its thread: the test feeds it by hand, so every count is exact.
static void init_player(sl_obj *o) {
    memset(o, 0, sizeof *o);
    InitializeCriticalSection(&o->lock);
    o->kind = K_PLAYER;
    o->format.wFormatTag = WAVE_FORMAT_PCM;  // 48 kHz stereo PCM16: 4 bytes a frame, 192 bytes a millisecond
    o->format.nChannels = 2;
    o->format.nSamplesPerSec = 48000;
    o->format.wBitsPerSample = 16;
    o->format.nBlockAlign = 4;
    o->format.nAvgBytesPerSec = 192000;
    o->ev = CreateEventW(NULL, FALSE, FALSE, NULL);
    o->obj.o = o->bq.o = o->play.o = o;
    o->play_state = 3;
    o->cb = refill;
}

static void free_player(sl_obj *o) {
    for (int i = 0; i < NBUF; i++) free(o->buf[i].data);
    CloseHandle(o->ev);
    DeleteCriticalSection(&o->lock);
}

static bool state_is(sl_obj *o, uint32_t count, uint32_t play_index) {
    uint32_t state[2] = { 99, 99 };
    return bq_GetState(&o->bq, state) == SL_OK && state[0] == count && state[1] == play_index;
}

static uint32_t position(sl_obj *o) {
    uint32_t ms = 99999;
    CHECK(play_GetPosition(&o->play, &ms) == SL_OK);
    return ms;
}

// With a device (out) and without one (NULL: no device, or --silent-audio) the accounting is the same.
static void test_accounting(audio_out *out) {
    sl_obj o;
    init_player(&o);
    calls = 0;
    written = 0;
    char data[3840] = {0};  // 20 ms, 960 frames
    uint32_t st = 0, ms = 0;

    // NULL out-pointer guards must return SL_PARAM instead of faulting.
    CHECK(play_GetPlayState(&o.play, NULL) == SL_PARAM);
    CHECK(play_GetDuration(&o.play, NULL) == SL_PARAM);
    CHECK(play_GetPosition(&o.play, NULL) == SL_PARAM);
    CHECK(bq_GetState(&o.bq, NULL) == SL_PARAM);
    CHECK(obj_GetState(&o.obj, NULL) == SL_PARAM);
    CHECK(obj_GetInterface(&o.obj, &g_iid_play, NULL) == SL_PARAM);
    CHECK(bq_Enqueue(&o.bq, NULL, sizeof data) == SL_PARAM && bq_Enqueue(&o.bq, data, 0) == SL_PARAM);
    CHECK(play_GetPlayState(&o.play, &st) == SL_OK && st == 3);
    CHECK(play_GetDuration(&o.play, &ms) == SL_OK && ms == 0xFFFFFFFF);
    CHECK(play_SetPlayState(&o.play, 0) == SL_PARAM && play_SetPlayState(&o.play, 4) == SL_PARAM);

    // One whole buffer, then half of the next: only a complete buffer counts and calls the game.
    for (int i = 0; i < 4; i++) CHECK(bq_Enqueue(&o.bq, data, sizeof data) == SL_OK);
    CHECK(player_feed(&o, out, 960));
    CHECK(state_is(&o, 3, 1) && calls == 1);
    CHECK(player_feed(&o, out, 480));
    CHECK(state_is(&o, 3, 1) && calls == 1 && position(&o) == 30);
    CHECK(written == (out ? 1440u : 0u));

    // Clear while playing: what was queued is dropped without callbacks and is not played; the position goes on.
    CHECK(bq_Clear(&o.bq) == SL_OK);
    CHECK(state_is(&o, 0, 0) && calls == 1 && position(&o) == 30 && o.flush);
    // Nothing new reaches the device before the player thread has flushed the dropped sound.
    CHECK(bq_Enqueue(&o.bq, data, sizeof data) == SL_OK);
    CHECK(player_feed(&o, out, 960) && state_is(&o, 1, 0) && calls == 1);
    o.flush = false;  // as the player thread does after audio_out_flush
    // The half-taken buffer that was dropped leaves nothing behind: the new one is taken from its start.
    CHECK(player_feed(&o, out, 960));
    CHECK(state_is(&o, 0, 1) && calls == 2 && position(&o) == 50);

    // Stop rewinds; a stopped player takes nothing.
    CHECK(play_SetPlayState(&o.play, 1) == SL_OK);
    CHECK(state_is(&o, 0, 0) && position(&o) == 0);
    o.flush = false;
    CHECK(bq_Enqueue(&o.bq, data, sizeof data) == SL_OK);
    CHECK(player_feed(&o, out, 960) && state_is(&o, 1, 0) && calls == 2 && position(&o) == 0);

    // Pause keeps the position; Clear while not playing rewinds it, as on Android.
    CHECK(play_SetPlayState(&o.play, 3) == SL_OK);
    CHECK(player_feed(&o, out, 480) && position(&o) == 10);
    CHECK(play_SetPlayState(&o.play, 2) == SL_OK);
    CHECK(player_feed(&o, out, 480) && position(&o) == 10 && state_is(&o, 1, 0));
    CHECK(bq_Clear(&o.bq) == SL_OK);
    CHECK(position(&o) == 0 && state_is(&o, 0, 0) && calls == 2);

    // playIndex counts completed buffers since Clear. It is not the ring slot, which wraps at NBUF.
    CHECK(play_SetPlayState(&o.play, 3) == SL_OK);
    o.flush = false;
    calls = 0;
    for (int i = 0; i < NBUF + 1; ++i) {
        CHECK(bq_Enqueue(&o.bq, data, sizeof data) == SL_OK);
        CHECK(player_feed(&o, out, 960));
    }
    CHECK(state_is(&o, 0, NBUF + 1) && calls == NBUF + 1);

    // A full queue refuses one more buffer; Stop drops all of them unplayed and without callbacks.
    CHECK(bq_Clear(&o.bq) == SL_OK);
    uint64_t taken = o.taken_bytes;
    for (int i = 0; i < NBUF; i++) CHECK(bq_Enqueue(&o.bq, data, 192) == SL_OK);
    CHECK(bq_Enqueue(&o.bq, data, 192) == SL_BUFFER_INSUFFICIENT);
    CHECK(state_is(&o, NBUF, 0) && o.taken_bytes == taken);
    CHECK(play_SetPlayState(&o.play, 1) == SL_OK);
    CHECK(state_is(&o, 0, 0) && o.taken_bytes == 0 && calls == NBUF + 1);

    // A device that refuses the sound has taken none of it: the same buffer is then paced silently.
    if (out) {
        CHECK(play_SetPlayState(&o.play, 3) == SL_OK);
        o.flush = false;
        CHECK(bq_Enqueue(&o.bq, data, sizeof data) == SL_OK);
        fail_writes = true;
        CHECK(!player_feed(&o, out, 960));
        fail_writes = false;
        CHECK(state_is(&o, 1, 0) && o.taken_bytes == 0 && calls == NBUF + 1);
        CHECK(player_feed(&o, NULL, 960));
        CHECK(state_is(&o, 0, 1) && position(&o) == 20 && calls == NBUF + 2);
    }

    free_player(&o);
}

// ---- the real player thread ----
static int16_t pcm[960];  // 10 ms
static volatile LONG live_calls;
static SYSV void live_refill(void *queue, void *ctx) {
    InterlockedIncrement(&live_calls);
    bq_Enqueue(queue, pcm, sizeof pcm);
}

static sl_obj *live_player(void) {
    uint32_t loc[2] = { 0x800007BD, 2 };
    uint32_t fmt[7] = { 2, 2, 48000000, 16, 16, 3, 2 };
    uint32_t out_loc[2] = { 0x00000004, 0 };
    sl_data src = { loc, fmt }, sink = { out_loc, NULL };
    void *pl_obj = NULL;
    CHECK(eng_CreateAudioPlayer(NULL, &pl_obj, &src, &sink, 0, NULL, NULL) == SL_OK);
    if (!pl_obj) return NULL;
    sl_obj *o = OBJ(pl_obj);
    live_calls = 0;
    bq_RegisterCallback(&o->bq, live_refill, NULL);
    bq_Enqueue(&o->bq, pcm, sizeof pcm);
    bq_Enqueue(&o->bq, pcm, sizeof pcm);
    return o;
}

static void test_player_thread(void) {
    // --silent-audio: the device is never asked for, the game's callbacks still come, and Destroy does not wait.
    g_opt.silent_audio = true;
    present = true;
    opens = closes = 0;
    written = 0;
    sl_obj *o = live_player();
    if (o) {
        CHECK(play_SetPlayState(&o->play, 3) == SL_OK);
        Sleep(400);  // 40 buffers in real time
        CHECK(live_calls >= 5 && live_calls <= 60);
        ULONGLONG before = GetTickCount64();
        obj_Destroy(&o->obj);
        CHECK(GetTickCount64() - before < 1000);
    }
    CHECK(!opens && !closes && !written);

    // The same player without the flag does ask, which is what makes the check above mean something.
    g_opt.silent_audio = false;
    present = false;
    o = live_player();
    if (o) {
        CHECK(play_SetPlayState(&o->play, 3) == SL_OK);
        Sleep(200);
        obj_Destroy(&o->obj);
    }
    CHECK(opens >= 1 && !closes && !written && live_calls >= 1);
}

static void test_bad_arguments(void) {
    // Malformed audio formats and NULL out-pointers return cleanly and leave *out alone.
    uint32_t bad_fmt[7] = { 2, 0, 0, 0, 0, 0, 2 };
    uint32_t many_channels[7] = { 2, 9, 48000000, 16, 16, 0, 2 };
    uint32_t odd_bits[7] = { 2, 2, 48000000, 12, 16, 3, 2 };
    uint32_t unknown_type[7] = { 9, 2, 48000000, 16, 16, 3, 2 };
    uint32_t good_fmt[7] = { 2, 2, 48000000, 16, 16, 3, 2 };
    sl_data src = { NULL, bad_fmt };
    void *obj = NULL;
    CHECK(eng_CreateAudioPlayer(NULL, &obj, &src, NULL, 0, NULL, NULL) == SL_PARAM && obj == NULL);
    src.format = many_channels;
    CHECK(eng_CreateAudioPlayer(NULL, &obj, &src, NULL, 0, NULL, NULL) == SL_PARAM && obj == NULL);
    src.format = odd_bits;
    CHECK(eng_CreateAudioPlayer(NULL, &obj, &src, NULL, 0, NULL, NULL) == SL_PARAM && obj == NULL);
    src.format = unknown_type;
    CHECK(eng_CreateAudioPlayer(NULL, &obj, &src, NULL, 0, NULL, NULL) == SL_UNSUPPORTED && obj == NULL);
    src.format = NULL;
    CHECK(eng_CreateAudioPlayer(NULL, &obj, &src, NULL, 0, NULL, NULL) == SL_PARAM && obj == NULL);
    CHECK(eng_CreateAudioPlayer(NULL, &obj, NULL, NULL, 0, NULL, NULL) == SL_PARAM && obj == NULL);
    src.format = good_fmt;
    CHECK(eng_CreateAudioPlayer(NULL, NULL, &src, NULL, 0, NULL, NULL) == SL_PARAM);
    CHECK(eng_CreateOutputMix(NULL, NULL, 0, NULL, NULL) == SL_PARAM);
    CHECK(sh_slCreateEngine(NULL, 0, NULL, 0, NULL, NULL) == SL_PARAM);
}

int main(void) {
    test_accounting(&device);
    test_accounting(NULL);
    test_player_thread();
    test_bad_arguments();
    printf("Audio queue: %d failed checks\n", failures);
    return failures != 0;
}
