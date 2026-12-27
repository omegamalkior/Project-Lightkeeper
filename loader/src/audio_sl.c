// OpenSL ES (M4): the subset Android games use for PCM output (engine, output mix, audio player with
// a buffer queue), on top of WASAPI (audio_out.c).
// Every SL interface handle is a pointer to a struct whose first field is the vtable pointer; the
// second field leads back to the object. All methods are called by game code, hence SYSV.
#include "common.h"
#include "audio_out.h"
#include <stdlib.h>
#include <string.h>

typedef uint32_t SLresult;
enum { SL_OK = 0, SL_PARAM = 2, SL_MEMORY = 3, SL_BUFFER_INSUFFICIENT = 7, SL_UNSUPPORTED = 12 };

typedef struct { uint32_t a; uint16_t b, c, d; uint8_t e[6]; } sl_guid;
static const sl_guid g_iid_engine = { 0x8d97c260, 0xddd4, 0x11db, 0x958f, { 0x00, 0x02, 0xa5, 0xd5, 0xc5, 0x1b } };
static const sl_guid g_iid_play = { 0xef0bd9c0, 0xddd7, 0x11db, 0xbf49, { 0x00, 0x02, 0xa5, 0xd5, 0xc5, 0x1b } };
static const sl_guid g_iid_bufferqueue = { 0x2bc99cc0, 0xddd4, 0x11db, 0x8d99, { 0x00, 0x02, 0xa5, 0xd5, 0xc5, 0x1b } };
static const sl_guid g_iid_android_sbq = { 0x198e4940, 0xc5d7, 0x11df, 0xa2a6, { 0x00, 0x02, 0xa5, 0xd5, 0xc5, 0x1b } };
static const sl_guid g_iid_androidconfig = { 0x89f6a7e0, 0xbeac, 0x11df, 0x8b5c, { 0x00, 0x02, 0xa5, 0xd5, 0xc5, 0x1b } };
// "const SLInterfaceID SL_IID_X" variables the game imports: pointers to the GUIDs above
static const void *g_SL_IID_ENGINE = &g_iid_engine;
static const void *g_SL_IID_PLAY = &g_iid_play;
static const void *g_SL_IID_BUFFERQUEUE = &g_iid_bufferqueue;
static const void *g_SL_IID_ANDROIDSIMPLEBUFFERQUEUE = &g_iid_android_sbq;
static const void *g_SL_IID_ANDROIDCONFIGURATION = &g_iid_androidconfig;

typedef struct sl_obj sl_obj;
typedef struct { const void *vt; sl_obj *o; } sl_itf;
#define OBJ(self) (((sl_itf *)(self))->o)
typedef SYSV void (*bq_callback)(void *caller, void *ctx);

#define NBUF 32
#define RETRY_MS 1000  // between two attempts to open a sound device
enum { K_ENGINE, K_MIX, K_PLAYER };
struct sl_obj {
    int kind;
    sl_itf obj, engine, play, bq, cfg;
    // player
    CRITICAL_SECTION lock;
    WAVEFORMATEX format;
    HANDLE ev, thread;
    volatile LONG quit;
    struct { uint8_t *data; uint32_t size, cap; } buf[NBUF];
    int head, count;
    uint32_t offset;      // bytes of the first buffer that are already with the device
    bool flush;           // the device still holds sound that the game dropped
    uint32_t play_index;  // completed buffers since Clear, independent of the ring slot
    uint32_t play_state;  // 1 stopped, 2 paused, 3 playing
    bq_callback cb;
    void *cb_ctx;
    uint64_t taken_bytes;
    uint32_t device_bytes;  // of taken_bytes, not played yet
    // Debug counters under lock. Never retain samples for diagnostics.
    bool pcm16;
    unsigned submitted, completed, empty, starved, peak, opened;
};

static bool iid_is(const void *iid, const sl_guid *g) { return iid && !memcmp(iid, g, sizeof *g); }
static SYSV SLresult sl_unsupported(void) { return SL_UNSUPPORTED; }
static SYSV SLresult sl_ok(void) { return SL_OK; }

// ---- player ----
// Moves up to `frames` frames from the queue to the device, or nowhere without one. The game's callback refills the
// queue each time a buffer has been taken completely. False if the device failed.
static bool player_feed(sl_obj *o, audio_out *out, uint32_t frames) {
    const uint32_t block = o->format.nBlockAlign;
    while (frames) {
        bq_callback cb = NULL;
        void *ctx = NULL;
        EnterCriticalSection(&o->lock);
        if (o->play_state != 3 || o->flush || !o->count) { LeaveCriticalSection(&o->lock); return true; }
        uint32_t size = o->buf[o->head].size, n = (size - o->offset) / block;
        if (n > frames) n = frames;
        if (n && out && !audio_out_write(out, o->buf[o->head].data + o->offset, n)) {
            LeaveCriticalSection(&o->lock);
            return false;
        }
        frames -= n;
        o->offset += n * block;
        o->taken_bytes += n * block;
        if (size - o->offset < block) {
            o->head = (o->head + 1) % NBUF;
            o->count--;
            o->offset = 0;
            o->play_index++;
            o->completed++;
            // The refill callback may enqueue immediately. This alone does not prove a glitch.
            if (!o->count) o->empty++;
            cb = o->cb;
            ctx = o->cb_ctx;
        }
        LeaveCriticalSection(&o->lock);
        if (cb) cb(&o->bq, ctx);
    }
    return true;
}
static void player_report(sl_obj *o) {
    EnterCriticalSection(&o->lock);
    unsigned submitted = o->submitted, completed = o->completed, empty = o->empty, starved = o->starved;
    unsigned opened = o->opened, peak = o->peak;
    int queued = o->count;
    o->peak = 0;
    LeaveCriticalSection(&o->lock);
    LOGD("audio stats: player=%p submitted=%u completed=%u queued=%d empty=%u starved=%u opened=%u peak16=%d",
         (void *)o, submitted, completed, queued, empty, starved, opened, o->pcm16 ? (int)peak : -1);
}
// The only thread that touches the device. Without one the buffers are consumed in real time, silently, so that the
// game's mixer goes on, and the device is looked for again.
static DWORD WINAPI player_thread(void *p) {
    sl_obj *o = p;
    audio_out *out = NULL;
    bool running = false, fed = false, warned = false;
    ULONGLONG next_open = 0, next_report = GetTickCount64() + 5000, silent_since = GetTickCount64();
    while (!o->quit) {
        ULONGLONG now = GetTickCount64();
        // --silent-audio never opens a device: the queue is paced in real time below, as without a device.
        if (!out && !g_opt.silent_audio && now >= next_open) {
            out = audio_out_open(&o->format, o->ev);
            running = fed = false;
            next_open = now + RETRY_MS;
            if (out) { o->opened++; warned = false; }
            else if (!warned) { LOGW("audio: no sound device, playing silently until there is one"); warned = true; }
        }
        EnterCriticalSection(&o->lock);
        bool playing = o->play_state == 3, flush = o->flush;
        o->flush = false;
        LeaveCriticalSection(&o->lock);

        bool ok = true;
        if (out) {
            uint32_t queued = 0;
            if (flush) { ok = audio_out_flush(out); running = fed = false; }
            int room = ok ? audio_out_room(out, &queued) : -1;
            ok = room >= 0;
            if (ok && playing) {
                // The device ran dry although it had been given sound: this is audible.
                if (running && fed && !queued) { o->starved++; fed = false; }
                uint64_t before = o->taken_bytes;
                ok = player_feed(o, out, (uint32_t)room);
                if (o->taken_bytes != before) fed = true;
                if (ok && !running) ok = running = audio_out_start(out);
            } else if (ok && running) { ok = audio_out_pause(out); running = false; }
            if (ok && audio_out_room(out, &queued) >= 0) o->device_bytes = queued * o->format.nBlockAlign;
            if (!ok) {
                LOGI("audio: the sound device is gone or no longer the default, opening the current one");
                audio_out_close(out);
                out = NULL;
                o->device_bytes = 0;
                silent_since = GetTickCount64();
                // next_open stays: at once, unless this one was opened just now. A device that fails right away
                // must not make us spin.
            }
        } else {
            now = GetTickCount64();
            uint64_t frames = (now - silent_since) * o->format.nSamplesPerSec / 1000;
            if (frames) silent_since = now;
            if (playing) player_feed(o, NULL, (uint32_t)min(frames, o->format.nSamplesPerSec / 10));
        }
        if (g_log_level >= LOG_DEBUG && GetTickCount64() >= next_report) {
            player_report(o);
            next_report = GetTickCount64() + 5000;
        }
        // With a device its event sets the pace; the limit finds a device that stopped without a word.
        if (ok) WaitForSingleObject(o->ev, out ? 100 : playing ? 10 : 100);
    }
    audio_out_close(out);
    return 0;
}
static void player_reset(sl_obj *o) {  // drop everything queued without callbacks
    EnterCriticalSection(&o->lock);
    o->head = o->count = 0;
    o->offset = 0;
    o->play_index = 0;
    // As on Android, dropping the queue of a player that is not playing also rewinds its position.
    if (o->play_state != 3) o->taken_bytes = 0;
    o->flush = true;
    LeaveCriticalSection(&o->lock);
    SetEvent(o->ev);
}

static SYSV SLresult play_SetPlayState(void *self, uint32_t st) {
    sl_obj *o = OBJ(self);
    if (st < 1 || st > 3) return SL_PARAM;
    EnterCriticalSection(&o->lock);
    if (st == o->play_state) { LeaveCriticalSection(&o->lock); return SL_OK; }
    LOGD("audio: player %p state %u -> %u", (void *)o, o->play_state, st);
    o->play_state = st;
    if (st == 1) player_reset(o);  // stopped: the position is rewound there too
    LeaveCriticalSection(&o->lock);
    SetEvent(o->ev);
    return SL_OK;
}
static SYSV SLresult play_GetPlayState(void *self, uint32_t *st) {
    if (!st) return SL_PARAM;
    sl_obj *o = OBJ(self);
    EnterCriticalSection(&o->lock);
    *st = o->play_state;
    LeaveCriticalSection(&o->lock);
    return SL_OK;
}
static SYSV SLresult play_GetDuration(void *self, uint32_t *ms) {
    if (!ms) return SL_PARAM;
    *ms = 0xFFFFFFFF;
    return SL_OK;  // unknown
}
static SYSV SLresult play_GetPosition(void *self, uint32_t *ms) {
    if (!ms) return SL_PARAM;
    sl_obj *o = OBJ(self);
    EnterCriticalSection(&o->lock);
    uint64_t played = o->taken_bytes > o->device_bytes ? o->taken_bytes - o->device_bytes : 0;
    LeaveCriticalSection(&o->lock);
    *ms = (uint32_t)(played * 1000 / o->format.nAvgBytesPerSec);
    return SL_OK;
}
static const void *g_play_vt[] = {
    (void *)play_SetPlayState, (void *)play_GetPlayState, (void *)play_GetDuration, (void *)play_GetPosition,
    (void *)sl_ok, (void *)sl_ok, (void *)sl_ok, (void *)sl_ok, (void *)sl_ok, (void *)sl_ok, (void *)sl_ok, (void *)sl_ok,
};

static SYSV SLresult bq_Enqueue(void *self, const void *buf, uint32_t size) {
    sl_obj *o = OBJ(self);
    if (!buf || !size) return SL_PARAM;
    // Scan read-only PCM16 peak before locking so debug diagnostics never stretch lock hold time.
    unsigned peak = 0;
    bool scan_peak = g_log_level >= LOG_DEBUG && o->pcm16;
    if (scan_peak) {
        const uint8_t *samples = buf;
        size_t nsamples = size / sizeof(int16_t);
        for (size_t j = 0; j < nsamples; j++) {
            int16_t sample;
            memcpy(&sample, samples + j * sizeof sample, sizeof sample);
            unsigned magnitude = (unsigned)abs((int)sample);
            if (magnitude > peak) peak = magnitude;
        }
    }
    EnterCriticalSection(&o->lock);
    if (o->count >= NBUF) { LeaveCriticalSection(&o->lock); return SL_BUFFER_INSUFFICIENT; }
    int i = (o->head + o->count) % NBUF;
    if (o->buf[i].cap < size) {
        uint8_t *data = realloc(o->buf[i].data, size);
        if (!data) { LeaveCriticalSection(&o->lock); return SL_MEMORY; }
        o->buf[i].data = data;
        o->buf[i].cap = size;
    }
    memcpy(o->buf[i].data, buf, size);
    o->buf[i].size = size;
    o->submitted++;
    if (scan_peak && peak > o->peak) o->peak = peak;
    if (++o->count == 1) SetEvent(o->ev);
    LeaveCriticalSection(&o->lock);
    return SL_OK;
}
static SYSV SLresult bq_Clear(void *self) { player_reset(OBJ(self)); return SL_OK; }
static SYSV SLresult bq_GetState(void *self, uint32_t *state) {  // {count, playIndex}
    if (!state) return SL_PARAM;
    sl_obj *o = OBJ(self);
    EnterCriticalSection(&o->lock);
    state[0] = (uint32_t)o->count;
    state[1] = o->play_index;
    LeaveCriticalSection(&o->lock);
    return SL_OK;
}
static SYSV SLresult bq_RegisterCallback(void *self, bq_callback cb, void *ctx) {
    sl_obj *o = OBJ(self);
    EnterCriticalSection(&o->lock);
    o->cb = cb;
    o->cb_ctx = ctx;
    LeaveCriticalSection(&o->lock);
    return SL_OK;
}
static const void *g_bq_vt[] = { (void *)bq_Enqueue, (void *)bq_Clear, (void *)bq_GetState, (void *)bq_RegisterCallback };
static const void *g_cfg_vt[] = { (void *)sl_ok, (void *)sl_ok, (void *)sl_unsupported, (void *)sl_unsupported };

// ---- object (SLObjectItf) ----
static SYSV SLresult obj_Realize(void *self, uint32_t async) { return SL_OK; }
static SYSV SLresult obj_Resume(void *self, uint32_t async) { return SL_OK; }
static SYSV SLresult obj_GetState(void *self, uint32_t *st) { if (!st) return SL_PARAM; *st = 2; return SL_OK; }  // REALIZED
static SYSV SLresult obj_GetInterface(void *self, const void *iid, void **out) {
    if (!out) return SL_PARAM;
    sl_obj *o = OBJ(self);
    sl_itf *r = NULL;
    if (o->kind == K_ENGINE && iid_is(iid, &g_iid_engine)) r = &o->engine;
    if (o->kind == K_PLAYER) {
        if (iid_is(iid, &g_iid_play)) r = &o->play;
        else if (iid_is(iid, &g_iid_bufferqueue) || iid_is(iid, &g_iid_android_sbq)) r = &o->bq;
        else if (iid_is(iid, &g_iid_androidconfig)) r = &o->cfg;
    }
    if (!r) return SL_UNSUPPORTED;
    *out = r;
    return SL_OK;
}
static SYSV void obj_AbortAsyncOperation(void *self) {}
static SYSV void obj_Destroy(void *self) {
    sl_obj *o = OBJ(self);
    if (o->kind == K_PLAYER) {
        // Under the lock: the player thread reads the state there before it calls into the game.
        EnterCriticalSection(&o->lock);
        o->play_state = 1;
        InterlockedExchange(&o->quit, 1);
        player_reset(o);
        LeaveCriticalSection(&o->lock);
        if (o->ev) SetEvent(o->ev);
        if (o->thread) { WaitForSingleObject(o->thread, INFINITE); CloseHandle(o->thread); }
        if (o->ev) CloseHandle(o->ev);
        for (int i = 0; i < NBUF; i++) free(o->buf[i].data);
        DeleteCriticalSection(&o->lock);
        LOGI("audio: player %p destroyed", (void *)o);
    }
    free(o);
}
static const void *g_obj_vt[] = {
    (void *)obj_Realize, (void *)obj_Resume, (void *)obj_GetState, (void *)obj_GetInterface, (void *)sl_ok,
    (void *)obj_AbortAsyncOperation, (void *)obj_Destroy, (void *)sl_ok, (void *)sl_ok, (void *)sl_ok,
};

static sl_obj *new_obj(int kind) {
    sl_obj *o = calloc(1, sizeof *o);
    if (!o) return NULL;
    o->kind = kind;
    o->obj = (sl_itf){ g_obj_vt, o };
    return o;
}

// ---- engine (SLEngineItf) ----
static SYSV SLresult eng_CreateOutputMix(void *self, void **out, uint32_t n, const void *const *iids, const uint32_t *req) {
    if (!out) return SL_PARAM;
    sl_obj *o = new_obj(K_MIX);
    if (!o) return SL_MEMORY;
    *out = &o->obj;
    return SL_OK;
}
typedef struct { void *locator, *format; } sl_data;
static SYSV SLresult eng_CreateAudioPlayer(void *self, void **out, const sl_data *src, const sl_data *sink, uint32_t n,
                                           const void *const *iids, const uint32_t *req) {
    if (!out || !src || !src->format) return SL_PARAM;
    const uint32_t *f = src->format;  // SLDataFormat_PCM / SLAndroidDataFormat_PCM_EX
    if (f[0] != 2 && f[0] != 4) { LOGW("audio: unsupported data format type %u", f[0]); return SL_UNSUPPORTED; }
    uint32_t channels = f[1], rate = f[2] / 1000, bits = f[3];
    bool is_float = f[0] == 4 && f[7] == 3;
    if (!channels || channels > 8 || !rate || bits < 8 || bits > 32 || bits % 8) {
        LOGW("audio: unsupported format: %u Hz, %u ch, %u-bit", rate, channels, bits);
        return SL_PARAM;
    }
    sl_obj *o = new_obj(K_PLAYER);
    if (!o) return SL_MEMORY;
    o->play = (sl_itf){ g_play_vt, o };
    o->bq = (sl_itf){ g_bq_vt, o };
    o->cfg = (sl_itf){ g_cfg_vt, o };
    o->play_state = 1;
    InitializeCriticalSection(&o->lock);
    WAVEFORMATEX wf = { 0 };
    wf.wFormatTag = is_float ? WAVE_FORMAT_IEEE_FLOAT : WAVE_FORMAT_PCM;
    wf.nChannels = (WORD)channels;
    wf.nSamplesPerSec = rate;
    wf.wBitsPerSample = (WORD)bits;
    wf.nBlockAlign = (WORD)(channels * bits / 8);
    wf.nAvgBytesPerSec = rate * wf.nBlockAlign;
    o->format = wf;
    o->pcm16 = bits == 16 && !is_float;
    o->ev = CreateEventW(NULL, FALSE, FALSE, NULL);
    // game code runs in the callback: give the thread a committed stack like the game's own threads
    o->thread = CreateThread(NULL, 4 * 1024 * 1024, player_thread, o, 0, NULL);
    LOGI("audio: player %p: %u Hz, %u ch, %u-bit %s%s", (void *)o, rate, channels, bits, is_float ? "float" : "PCM",
         g_opt.silent_audio ? " (silent)" : "");
    *out = &o->obj;
    return SL_OK;
}
static const void *g_engine_vt[] = {
    (void *)sl_unsupported, (void *)sl_unsupported, (void *)eng_CreateAudioPlayer, (void *)sl_unsupported,
    (void *)sl_unsupported, (void *)sl_unsupported, (void *)sl_unsupported, (void *)eng_CreateOutputMix,
    (void *)sl_unsupported, (void *)sl_unsupported, (void *)sl_unsupported, (void *)sl_unsupported,
    (void *)sl_unsupported, (void *)sl_unsupported, (void *)sl_unsupported,
};

static SYSV SLresult sh_slCreateEngine(void **out, uint32_t nopt, const void *opts, uint32_t n, const void *const *iids,
                                       const uint32_t *req) {
    if (!out) return SL_PARAM;
    sl_obj *o = new_obj(K_ENGINE);
    if (!o) return SL_MEMORY;
    o->engine = (sl_itf){ g_engine_vt, o };
    *out = &o->obj;
    LOGI("audio: OpenSL ES engine created (WASAPI backend)");
    return SL_OK;
}

const shim_entry shims_audio[] = {
    SHIM(slCreateEngine),
    SHIM_AS(SL_IID_ENGINE, &g_SL_IID_ENGINE), SHIM_AS(SL_IID_PLAY, &g_SL_IID_PLAY),
    SHIM_AS(SL_IID_BUFFERQUEUE, &g_SL_IID_BUFFERQUEUE),
    SHIM_AS(SL_IID_ANDROIDSIMPLEBUFFERQUEUE, &g_SL_IID_ANDROIDSIMPLEBUFFERQUEUE),
    SHIM_AS(SL_IID_ANDROIDCONFIGURATION, &g_SL_IID_ANDROIDCONFIGURATION),
    { 0 }
};

// ---- --test-audio: drives the shims exactly as game code would (SysV calls through the vtables) ----
#include <math.h>
typedef SYSV SLresult (*fn_create_engine)(void **, uint32_t, const void *, uint32_t, const void *const *, const uint32_t *);
typedef SYSV SLresult (*fn_realize)(void *, uint32_t);
typedef SYSV SLresult (*fn_get_itf)(void *, const void *, void *);
typedef SYSV void (*fn_destroy)(void *);
typedef SYSV SLresult (*fn_create_mix)(void *, void **, uint32_t, const void *const *, const uint32_t *);
typedef SYSV SLresult (*fn_create_player)(void *, void **, const sl_data *, const sl_data *, uint32_t, const void *const *, const uint32_t *);
typedef SYSV SLresult (*fn_set_state)(void *, uint32_t);
typedef SYSV SLresult (*fn_enqueue)(void *, const void *, uint32_t);
typedef SYSV SLresult (*fn_reg_cb)(void *, bq_callback, void *);
#define VT(itf) (*(const void *const *const *)(itf))

typedef struct { void *bq; int16_t buf[2][4410 * 2]; int which, sent; double phase; volatile long done; } tone_ctx;
static void tone_fill(tone_ctx *t, int16_t *b) {
    for (int i = 0; i < 4410; i++) {
        int16_t v = (int16_t)(sin(t->phase) * 3000.0);  // about -20 dBFS
        b[i * 2] = b[i * 2 + 1] = v;
        t->phase += 2 * 3.14159265358979 * 440.0 / 44100.0;
    }
}
static SYSV void tone_cb(void *bq, void *ctx) {  // called on the player thread, like the game's callback
    tone_ctx *t = ctx;
    if (t->sent >= 15) { InterlockedExchange(&t->done, 1); return; }  // 15 x 100 ms
    int16_t *b = t->buf[t->which ^= 1];
    tone_fill(t, b);
    ((fn_enqueue)VT(bq)[0])(bq, b, sizeof t->buf[0]);
    t->sent++;
}
int audio_selftest(void) {
    void *eng_obj, *eng, *mix_obj, *pl_obj, *play, *bq;
    fn_create_engine ce = (fn_create_engine)shim_lookup("slCreateEngine");
    if (!ce || ce(&eng_obj, 0, NULL, 0, NULL, NULL)) { LOGE("audio test: slCreateEngine failed"); return 1; }
    ((fn_realize)VT(eng_obj)[0])(eng_obj, 0);
    const void *const *iid_engine = shim_lookup("SL_IID_ENGINE");
    const void *const *iid_play = shim_lookup("SL_IID_PLAY");
    const void *const *iid_bq = shim_lookup("SL_IID_BUFFERQUEUE");
    if (((fn_get_itf)VT(eng_obj)[3])(eng_obj, *iid_engine, &eng)) { LOGE("audio test: no engine interface"); return 1; }
    ((fn_create_mix)VT(eng)[7])(eng, &mix_obj, 0, NULL, NULL);
    ((fn_realize)VT(mix_obj)[0])(mix_obj, 0);
    uint32_t loc[2] = { 0x800007BD, 2 };  // SL_DATALOCATOR_ANDROIDSIMPLEBUFFERQUEUE, 2 buffers
    uint32_t fmt[7] = { 2, 2, 44100000, 16, 16, 3, 2 };  // PCM, stereo, 44.1 kHz, 16-bit, little endian
    uint32_t out_loc[2] = { 0x00000004, 0 };  // SL_DATALOCATOR_OUTPUTMIX
    sl_data src = { loc, fmt }, sink = { out_loc, NULL };
    const void *iids[1] = { *iid_bq };
    uint32_t req[1] = { 1 };
    if (((fn_create_player)VT(eng)[2])(eng, &pl_obj, &src, &sink, 1, iids, req)) { LOGE("audio test: CreateAudioPlayer failed"); return 1; }
    ((fn_realize)VT(pl_obj)[0])(pl_obj, 0);
    ((fn_get_itf)VT(pl_obj)[3])(pl_obj, *iid_play, &play);
    ((fn_get_itf)VT(pl_obj)[3])(pl_obj, *iid_bq, &bq);
    static tone_ctx t;
    memset(&t, 0, sizeof t);
    t.bq = bq;
    ((fn_reg_cb)VT(bq)[3])(bq, tone_cb, &t);
    tone_cb(bq, &t);  // prime two buffers, as games do
    tone_cb(bq, &t);
    ((fn_set_state)VT(play)[0])(play, 3);
    LOGI("audio test: %s a 440 Hz tone for 1.5 s", g_opt.silent_audio ? "silently processing" : "playing");
    ULONGLONG t0 = GetTickCount64();
    while (!t.done && GetTickCount64() - t0 < 5000) Sleep(10);
    Sleep(250);  // let the last buffers drain
    ULONGLONG ms = GetTickCount64() - t0;
    ((fn_set_state)VT(play)[0])(play, 1);
    ((fn_destroy)VT(pl_obj)[6])(pl_obj);
    ((fn_destroy)VT(mix_obj)[6])(mix_obj);
    ((fn_destroy)VT(eng_obj)[6])(eng_obj);
    LOGI("audio test: %s, %d buffers through the callback in %llu ms (expected ~1500)", t.done ? "OK" : "TIMED OUT", t.sent,
         (unsigned long long)ms);
    return t.done ? 0 : 1;
}
