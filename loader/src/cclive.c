// The game's videos, Java side: com.netease.messiah.CCLive, the player that the engine asks to play its
// title video, the prologue's intro and others. video_player.c decodes them. A video that cannot be played
// is reported as completed straight away, so that the game goes on. Details: docs/login_video.md.
#include "jni.h"
#include "video_player.h"
#include <windows.h>

#define CCLIVE "com/netease/messiah/CCLive"

jobj *android_singleton(const char *cls);

typedef SYSV void (*notify_fn)(void *env, jobj *self, jobj *msg);
typedef SYSV int64_t (*size_fn)(void *env, jobj *cls);
typedef SYSV int32_t (*read_fn)(void *env, jobj *cls, int64_t pos, jobj *bytes, int32_t off, int32_t len);
typedef SYSV void (*close_fn)(void *env, jobj *cls);
typedef SYSV void (*frame_fn)(void *env, jobj *cls, jobj *y, int32_t ys, jobj *u, int32_t us, jobj *v, int32_t vs, int32_t w, int32_t h);
static notify_fn g_notify;
static size_fn g_size;
static read_fn g_read;
static close_fn g_close;
static frame_fn g_frame;
static volatile LONG g_session;    // changes with every start and stop
static volatile LONG g_loops = 1;  // SetLoopCount
static volatile float g_volume = 1;

static void notify(LONG session, const char *msg) {
    if (session != g_session) return;  // stopped, or another one has started
    LOGI("video: -> OnNotify(%s)", msg);
    g_notify(g_jni_env, android_singleton(CCLIVE), jni_new_string(msg));
}

static bool job_stopped(const struct video_job *job) { return job->session != g_session; }
static float job_volume(void) { return g_volume; }
static void job_frame(const struct video_job *job, uint8_t *y, uint8_t *u, uint8_t *v, int w, int h) {
    static jobj *buf[3];  // the engine copies the planes before it returns
    static SRWLOCK lock = SRWLOCK_INIT;
    if (w <= 0 || h <= 0) return;
    AcquireSRWLockExclusive(&lock);
    uint8_t *planes[3] = { y, u, v };
    for (int i = 0; i < 3; i++) {
        if (!buf[i]) { buf[i] = jni_new_object("java/nio/DirectByteBuffer", "video plane"); buf[i]->kind = K_BUFFER; }
        buf[i]->buf = planes[i];
        buf[i]->cap = i ? (int64_t)w * h / 4 : (int64_t)w * h;
    }
    if (!job_stopped(job)) g_frame(g_jni_env, &jni_class(CCLIVE)->obj, buf[0], w, buf[1], w / 2, buf[2], w / 2, w, h);
    ReleaseSRWLockExclusive(&lock);
}

static SRWLOCK g_file_lock = SRWLOCK_INIT;

// The engine has opened the file before it calls StartLiveWithLocalVideo and does not start another video
// until the player has closed it (CCLiveManager's tick), so it is read whole and closed at once.
static uint8_t *read_file(size_t *size) {
    AcquireSRWLockExclusive(&g_file_lock);
    int64_t n = g_size(g_jni_env, &jni_class(CCLIVE)->obj), at = 0;
    uint8_t *data = n > 0 && n < 1 << 30 ? malloc((size_t)n) : NULL;
    static jobj *chunk;  // serialized by g_file_lock
    if (!chunk) chunk = jni_new_array('B', 1 << 20);
    while (data && at < n) {
        int32_t want = n - at < chunk->n ? (int32_t)(n - at) : chunk->n;
        int32_t got = g_read(g_jni_env, &jni_class(CCLIVE)->obj, at, chunk, 0, want);
        if (got <= 0 || got > want) { LOGW("video: read of %d at %lld gave %d", want, (long long)at, got); free(data); data = NULL; break; }
        memcpy(data + at, chunk->data, (size_t)got);
        at += got;
    }
    g_close(g_jni_env, &jni_class(CCLIVE)->obj);
    ReleaseSRWLockExclusive(&g_file_lock);
    *size = data ? (size_t)n : 0;
    return data;
}

static DWORD WINAPI player_thread(void *arg) {
    uintptr_t packed = (uintptr_t)arg;
    LONG session = (LONG)(uint32_t)packed;
    LONG loops = (LONG)(uint32_t)(packed >> 32);
    struct video_job job = { .loops = loops, .volume = job_volume, .stopped = job_stopped, .frame = job_frame, .session = session };
    Sleep(20);  // let StartLiveWithLocalVideo return first
    if (job_stopped(&job)) {
        AcquireSRWLockExclusive(&g_file_lock);
        g_close(g_jni_env, &jni_class(CCLIVE)->obj);
        ReleaseSRWLockExclusive(&g_file_lock);
        return 0;
    }
    uint8_t *data = read_file(&job.size);
    job.data = data;
    if (data) {
        // The scripts search the text for words: the game for prepare, buffer, finish and error
        // (CCLiveMsgCls, Android), the launcher for open and buffer:100. Without any message for 10 s the
        // game takes the video for finished.
        notify(session, "prepare");
        notify(session, "open");
        notify(session, "buffer:100");
    }
    if (!data || !video_play(&job)) LOGW("video: not played");
    free(data);
    if (job.loops == 1) notify(session, "onPlayCompleted, finish");  // the launcher's word and the game's
    return 0;
}

#define H(fn) static jval fn(jmeth *m, jobj *self, const jval *a)

H(h_nothing) { return (jval){ 0 }; }
H(h_loops) { InterlockedExchange(&g_loops, a[0].i); return (jval){ 0 }; }
H(h_volume) {
    g_volume = a[0].f > 1 ? a[0].f / 100 : a[0].f;  // the scripts use 0 to 100
    LOGI("video: volume %g", a[0].f);
    return (jval){ 0 };
}
// StartLiveWithLocalVideo(path, int, boolean, boolean, json options)
H(h_start) {
    LONG session = InterlockedIncrement(&g_session);
    LONG loops = InterlockedCompareExchange(&g_loops, 0, 0);
    LOGI("video: %s, %ld loop(s)", jni_str(a[0].l), loops);
    if (!g_notify || !g_size || !g_read || !g_close || !g_frame) return (jval){ 0 };
    uintptr_t packed = ((uintptr_t)(uint32_t)loops << 32) | (uint32_t)session;
    HANDLE t = CreateThread(NULL, 4 << 20, player_thread, (void *)packed, 0, NULL);
    if (t) CloseHandle(t);
    else LOGW("video: no thread to play it; the game will wait for it");
    return (jval){ 0 };
}
H(h_stop) { InterlockedIncrement(&g_session); return (jval){ 0 }; }

void cclive_register(struct elf_lib *game) {
    g_notify = (notify_fn)elf_sym(game, "Java_com_netease_messiah_CCLive_OnNotify");
    g_size = (size_fn)elf_sym(game, "Java_com_netease_messiah_CCLive_NativeOnGetSize");
    g_read = (read_fn)elf_sym(game, "Java_com_netease_messiah_CCLive_NativeOnRead");
    g_close = (close_fn)elf_sym(game, "Java_com_netease_messiah_CCLive_NativeOnClose");
    g_frame = (frame_fn)elf_sym(game, "Java_com_netease_messiah_CCLive_NativeOnFrameRawData");
    if (!g_notify || !g_size || !g_read || !g_close || !g_frame) LOGW("video: the engine lacks a CCLive function: no videos");
    jni_register(CCLIVE, "SetEnableMediaCodec", "*", h_nothing);
    jni_register(CCLIVE, "SetLogEnable", "*", h_nothing);
    jni_register(CCLIVE, "SetVolume", "*", h_volume);
    jni_register(CCLIVE, "SetLoopCount", "*", h_loops);
    jni_register(CCLIVE, "StartLiveWithLocalVideo", "*", h_start);
    jni_register(CCLIVE, "StopLive", "*", h_stop);
}
