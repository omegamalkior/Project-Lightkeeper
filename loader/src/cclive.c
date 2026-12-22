// Login video, Java side: com.netease.messiah.CCLive, the video player the launcher asks to play its
// intro. There is no player here. A video that ends is reported as completed straight away, so the
// launcher goes on to what follows it; one that loops is accepted and never reports anything, which
// leaves the launcher's still background on screen. Details: docs/login_video.md.
#include "jni.h"
#include <windows.h>

#define CCLIVE "com/netease/messiah/CCLive"

jobj *android_singleton(const char *cls);

typedef SYSV void (*notify_fn)(void *env, jobj *self, jobj *msg);
static notify_fn g_notify;
static volatile LONG g_session;   // changes with every start and stop: a late report is dropped
static volatile LONG g_loops = 1;  // SetLoopCount

// The engine only queues the message for its script, but the real player reports from its own thread.
static DWORD WINAPI completed_thread(void *arg) {
    Sleep(50);  // let StartLiveWithLocalVideo return first
    if ((LONG)(intptr_t)arg != g_session) return 0;
    LOGI("video: -> OnNotify(onPlayCompleted)");
    g_notify(g_jni_env, android_singleton(CCLIVE), jni_new_string("onPlayCompleted"));
    return 0;
}

#define H(fn) static jval fn(jmeth *m, jobj *self, const jval *a)

H(h_nothing) { return (jval){ 0 }; }
H(h_loops) { InterlockedExchange(&g_loops, a[0].i); return (jval){ 0 }; }
// StartLiveWithLocalVideo(path, int, boolean, boolean, json options)
H(h_start) {
    LONG session = InterlockedIncrement(&g_session);
    LOGI("video: %s, %ld loop(s): not played", jni_str(a[0].l), g_loops);
    if (g_loops == 1 && g_notify) {
        HANDLE t = CreateThread(NULL, 4 << 20, completed_thread, (void *)(intptr_t)session, 0, NULL);
        if (t) CloseHandle(t);
        else LOGW("video: no thread to report the end from; the launcher will wait for it");
    }
    return (jval){ 0 };
}
H(h_stop) { InterlockedIncrement(&g_session); return (jval){ 0 }; }

void cclive_register(struct elf_lib *game) {
    g_notify = (notify_fn)elf_sym(game, "Java_com_netease_messiah_CCLive_OnNotify");
    if (!g_notify) LOGW("video: CCLive.OnNotify not exported");
    jni_register(CCLIVE, "SetEnableMediaCodec", "*", h_nothing);
    jni_register(CCLIVE, "SetLogEnable", "*", h_nothing);
    jni_register(CCLIVE, "SetVolume", "*", h_nothing);
    jni_register(CCLIVE, "SetLoopCount", "*", h_loops);
    jni_register(CCLIVE, "StartLiveWithLocalVideo", "*", h_start);
    jni_register(CCLIVE, "StopLive", "*", h_stop);
}
