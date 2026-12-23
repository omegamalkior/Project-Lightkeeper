// Standalone Windows regression test for cclive.c concurrency and lifecycle invariants. -G
// Build from repository root:
// clang -std=c17 -D_CRT_SECURE_NO_WARNINGS loader/tests/cclive_stability_test.c -luser32 -lgdi32 -lwinmm -lsynchronization -o build/cclive_stability_test.exe
#include <windows.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "../src/jni.h"
#include "../src/video_player.h"

int g_log_level = LOG_INFO;
options_t g_opt;
void *g_jni_env = (void *)(uintptr_t)0x1;

void log_msg(int level, const char *tag, const char *fmt, ...) { (void)level; (void)tag; (void)fmt; }

static jclass_s g_cls_info = { .obj = { .magic = JOBJ_MAGIC, .kind = K_CLASS } };
static jobj g_singleton_obj = { .magic = JOBJ_MAGIC, .kind = K_INSTANCE };

jobj *android_singleton(const char *cls) { (void)cls; return &g_singleton_obj; }
jclass_s *jni_class(const char *name) { (void)name; return &g_cls_info; }

jobj *jni_new_string(const char *s) {
    jobj *o = calloc(1, sizeof *o);
    o->magic = JOBJ_MAGIC;
    o->kind = K_STRING;
    o->str = _strdup(s ? s : "");
    return o;
}
const char *jni_str(jobj *s) { return (s && s->kind == K_STRING && s->str) ? s->str : ""; }
jobj *jni_new_object(const char *cls, const char *tag) {
    (void)cls; (void)tag;
    jobj *o = calloc(1, sizeof *o);
    o->magic = JOBJ_MAGIC;
    o->kind = K_INSTANCE;
    return o;
}
jobj *jni_new_array(char elem, int32_t len) {
    (void)elem;
    jobj *o = calloc(1, sizeof *o);
    o->magic = 0x4A4F424A;
    o->kind = K_ARRAY;
    o->n = len;
    o->data = calloc(1, (size_t)len);
    return o;
}

static jni_handler g_h_loops, g_h_start, g_h_stop;
void jni_register(const char *cls, const char *name, const char *sig, jni_handler h) {
    (void)cls; (void)sig;
    if (!strcmp(name, "SetLoopCount")) g_h_loops = h;
    else if (!strcmp(name, "StartLiveWithLocalVideo")) g_h_start = h;
    else if (!strcmp(name, "StopLive")) g_h_stop = h;
}

// Engine callback mocks and telemetry
static volatile LONG g_notify_finish;
static volatile LONG g_size_calls;
static volatile LONG g_read_calls;
static volatile LONG g_close_calls;
static volatile LONG g_play_calls;
static volatile LONG g_read_in_flight;
static volatile LONG g_read_max_concurrency;
static volatile int64_t g_mock_file_size = 64;
static volatile LONG g_last_job_loops = -999;
static volatile size_t g_last_job_size = 12345;
static HANDLE g_play_done_ev;
static HANDLE g_close_done_ev;
static volatile LONG g_close_target;

static SYSV void mock_notify(void *env, jobj *self, jobj *msg) {
    (void)env; (void)self;
    if (msg && msg->str && strstr(msg->str, "finish")) InterlockedIncrement(&g_notify_finish);
}
static SYSV int64_t mock_size(void *env, jobj *cls) {
    (void)env; (void)cls;
    InterlockedIncrement(&g_size_calls);
    return g_mock_file_size;
}
static SYSV int32_t mock_read(void *env, jobj *cls, int64_t pos, jobj *bytes, int32_t off, int32_t len) {
    (void)env; (void)cls; (void)pos; (void)off;
    LONG cur = InterlockedIncrement(&g_read_in_flight);
    LONG prev;
    do {
        prev = g_read_max_concurrency;
        if (cur <= prev) break;
    } while (InterlockedCompareExchange(&g_read_max_concurrency, cur, prev) != prev);
    Sleep(5);
    if (bytes && bytes->data && len > 0) memset((uint8_t *)bytes->data + off, 0x5A, (size_t)len);
    InterlockedDecrement(&g_read_in_flight);
    InterlockedIncrement(&g_read_calls);
    return len;
}
static SYSV void mock_close(void *env, jobj *cls) {
    (void)env; (void)cls;
    LONG c = InterlockedIncrement(&g_close_calls);
    if (g_close_done_ev && c >= g_close_target) SetEvent(g_close_done_ev);
}
static SYSV void mock_frame(void *env, jobj *cls, jobj *y, int32_t ys, jobj *u, int32_t us, jobj *v, int32_t vs, int32_t w, int32_t h) {
    (void)env; (void)cls; (void)y; (void)ys; (void)u; (void)us; (void)v; (void)vs; (void)w; (void)h;
}

void *elf_sym(struct elf_lib *l, const char *name) {
    (void)l;
    if (!strcmp(name, "Java_com_netease_messiah_CCLive_OnNotify")) return (void *)mock_notify;
    if (!strcmp(name, "Java_com_netease_messiah_CCLive_NativeOnGetSize")) return (void *)mock_size;
    if (!strcmp(name, "Java_com_netease_messiah_CCLive_NativeOnRead")) return (void *)mock_read;
    if (!strcmp(name, "Java_com_netease_messiah_CCLive_NativeOnClose")) return (void *)mock_close;
    if (!strcmp(name, "Java_com_netease_messiah_CCLive_NativeOnFrameRawData")) return (void *)mock_frame;
    return NULL;
}

bool video_play(const struct video_job *job) {
    g_last_job_loops = job->loops;
    g_last_job_size = job->size;
    InterlockedIncrement(&g_play_calls);
    if (g_play_done_ev) SetEvent(g_play_done_ev);
    return true;
}

#include "../src/cclive.c"

static void reset_counters(int64_t fsize, LONG close_target) {
    g_notify_finish = 0;
    g_size_calls = 0;
    g_read_calls = 0;
    g_close_calls = 0;
    g_play_calls = 0;
    g_read_in_flight = 0;
    g_read_max_concurrency = 0;
    g_mock_file_size = fsize;
    g_last_job_loops = -999;
    g_last_job_size = 12345;
    g_close_target = close_target;
    ResetEvent(g_play_done_ev);
    ResetEvent(g_close_done_ev);
}

static void call_loops(int32_t n) {
    jval a[1] = { { .i = n } };
    g_h_loops(NULL, &g_singleton_obj, a);
}
static void call_start(const char *path) {
    jval a[1] = { { .l = jni_new_string(path) } };
    g_h_start(NULL, &g_singleton_obj, a);
}
static void call_stop(void) {
    jval a[1] = { { .i = 0 } };
    g_h_stop(NULL, &g_singleton_obj, a);
}

int main(void) {
    g_play_done_ev = CreateEventW(NULL, TRUE, FALSE, NULL);
    g_close_done_ev = CreateEventW(NULL, TRUE, FALSE, NULL);
    cclive_register(NULL);

    int failures = 0;

    // 1. g_loops capture race: SetLoopCount(1) -> Start -> immediately SetLoopCount(999).
    reset_counters(64, 1);
    call_loops(1);
    call_start("Video/Login/login_part1_in.mp4");
    call_loops(999);
    WaitForSingleObject(g_play_done_ev, 2000);
    Sleep(30);
    if (g_last_job_loops != 1 || g_notify_finish != 1) {
        fprintf(stderr, "FAIL loops_race: got loops=%ld notify_finish=%ld (expected 1, 1)\n",
                g_last_job_loops, g_notify_finish);
        failures++;
    } else {
        printf("PASS loops_race: loops=%ld notify_finish=%ld\n", g_last_job_loops, g_notify_finish);
    }

    // 2. Stopped during Sleep(20): must still call g_close once, must NOT read or call video_play.
    reset_counters(64, 1);
    call_loops(1);
    call_start("Video/Login/login_part1_in.mp4");
    call_stop();
    WaitForSingleObject(g_close_done_ev, 2000);
    Sleep(40);
    if (g_close_calls != 1 || g_read_calls != 0 || g_play_calls != 0 || g_notify_finish != 0) {
        fprintf(stderr, "FAIL stop_before_read: close=%ld read=%ld play=%ld notify=%ld (expected 1,0,0,0)\n",
                g_close_calls, g_read_calls, g_play_calls, g_notify_finish);
        failures++;
    } else {
        printf("PASS stop_before_read: close=%ld read=%ld play=%ld\n", g_close_calls, g_read_calls, g_play_calls);
    }

    // 3. Negative g_size: read_file must yield data==NULL, *size==0, close once, and still notify finish.
    reset_counters(-1, 1);
    call_loops(1);
    call_start("Video/Login/missing.mp4");
    WaitForSingleObject(g_close_done_ev, 2000);
    Sleep(40);
    size_t probe_size = 777;
    uint8_t *probe_data = read_file(&probe_size);
    if (probe_data != NULL || probe_size != 0 || g_notify_finish != 1) {
        fprintf(stderr, "FAIL negative_size: data=%p size=%zu notify=%ld (expected NULL,0,1)\n",
                (void *)probe_data, probe_size, g_notify_finish);
        failures++;
    } else {
        printf("PASS negative_size: data=NULL size=0 notify=1\n");
    }

    // 4. Concurrent rapid Start/Stop stress: read_file must serialize (max concurrency <= 1) and close every file.
    const LONG burst = 12;
    reset_counters(64, burst);
    call_loops(1);
    for (LONG i = 0; i < burst; i++) {
        call_start("Video/Login/burst.mp4");
    }
    WaitForSingleObject(g_close_done_ev, 4000);
    Sleep(80);
    if (g_close_calls != burst || g_read_max_concurrency > 1) {
        fprintf(stderr, "FAIL concurrent_burst: closes=%ld/%ld max_read_concurrency=%ld\n",
                g_close_calls, burst, g_read_max_concurrency);
        failures++;
    } else {
        printf("PASS concurrent_burst: closes=%ld/%ld max_read_concurrency=%ld\n",
               g_close_calls, burst, g_read_max_concurrency);
    }

    CloseHandle(g_play_done_ev);
    CloseHandle(g_close_done_ev);
    if (failures) return 1;
    printf("PASS cclive_stability: 4/4 cases\n");
    return 0;
}
