// Android NDK APIs (libandroid, OpenSL ES, EGL). Assets, configuration, looper and a fake native
// window are implemented; input, sensors, EGL and OpenSL stay as logging stubs until M3/M4.
#include "common.h"
#include "jni.h"
#include "language.h"
#include "render_options.h"
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>

// apk.c
typedef struct apk_file apk_file;
apk_file *apk_file_open(const char *name);
int64_t apk_file_read(apk_file *f, void *buf, size_t n);
int64_t apk_file_seek(apk_file *f, int64_t off, int whence);
uint64_t apk_file_length(apk_file *f);
uint64_t apk_file_remaining(apk_file *f);
bool apk_file_span(apk_file *f, uint64_t *start, uint64_t *len);
const void *apk_file_buffer(apk_file *f);
void apk_file_close(apk_file *f);
const char *apk_dir_next(const char *dir, size_t *cursor);
int shim_open_fd(const char *path, int flags, int mode);

#define APK_ANDROID_PATH "/data/app/com.netease.g108na/base.apk"

// ---- AAssetManager / AAsset / AAssetDir ----
static int g_asset_mgr_dummy;
static SYSV void *sh_AAssetManager_fromJava(void *env, jobj *mgr) { return &g_asset_mgr_dummy; }
static SYSV apk_file *sh_AAssetManager_open(void *mgr, const char *name, int mode) {
    char full[1100];
    snprintf(full, sizeof full, "assets/%s", name);
    apk_file *f = apk_file_open(full);
    LOGI("AAssetManager_open(%s) = %s", name, f ? "ok" : "not found");
    return f;
}
static SYSV int sh_AAsset_read(apk_file *a, void *buf, size_t n) { return (int)apk_file_read(a, buf, n); }
static SYSV int64_t sh_AAsset_seek(apk_file *a, int64_t off, int whence) { return apk_file_seek(a, off, whence); }
static SYSV int64_t sh_AAsset_seek64(apk_file *a, int64_t off, int whence) { return apk_file_seek(a, off, whence); }
static SYSV int64_t sh_AAsset_getLength(apk_file *a) { return (int64_t)apk_file_length(a); }
static SYSV int64_t sh_AAsset_getLength64(apk_file *a) { return (int64_t)apk_file_length(a); }
static SYSV int64_t sh_AAsset_getRemainingLength(apk_file *a) { return (int64_t)apk_file_remaining(a); }
static SYSV int64_t sh_AAsset_getRemainingLength64(apk_file *a) { return (int64_t)apk_file_remaining(a); }
static SYSV const void *sh_AAsset_getBuffer(apk_file *a) { return apk_file_buffer(a); }
static SYSV int sh_AAsset_isAllocated(apk_file *a) { return 0; }
static SYSV void sh_AAsset_close(apk_file *a) { if (a) apk_file_close(a); }
static SYSV int sh_AAsset_openFileDescriptor64(apk_file *a, int64_t *start, int64_t *len) {
    uint64_t s, l;
    if (!apk_file_span(a, &s, &l)) { LOGW("AAsset_openFileDescriptor64 on a compressed asset"); return -1; }
    int fd = shim_open_fd(APK_ANDROID_PATH, 0, 0);
    if (fd >= 0) { *start = (int64_t)s; *len = (int64_t)l; }
    LOGD("AAsset_openFileDescriptor64 -> fd %d @%llu +%llu", fd, (unsigned long long)s, (unsigned long long)l);
    return fd;
}
static SYSV int sh_AAsset_openFileDescriptor(apk_file *a, int32_t *start, int32_t *len) {
    int64_t s, l;
    int fd = sh_AAsset_openFileDescriptor64(a, &s, &l);
    if (fd >= 0) { *start = (int32_t)s; *len = (int32_t)l; }
    return fd;
}
typedef struct { char dir[1024]; size_t cursor; } asset_dir;
static SYSV asset_dir *sh_AAssetManager_openDir(void *mgr, const char *dir) {
    asset_dir *d = calloc(1, sizeof *d);
    snprintf(d->dir, sizeof d->dir, "assets%s%s", dir && *dir ? "/" : "", dir ? dir : "");
    size_t l = strlen(d->dir);
    while (l && d->dir[l - 1] == '/') d->dir[--l] = 0;
    return d;
}
static SYSV const char *sh_AAssetDir_getNextFileName(asset_dir *d) { return apk_dir_next(d->dir, &d->cursor); }
static SYSV void sh_AAssetDir_rewind(asset_dir *d) { d->cursor = 0; }
static SYSV void sh_AAssetDir_close(asset_dir *d) { free(d); }

// ---- AConfiguration ----
typedef struct { char lang[2], country[2]; } aconfig;
static SYSV void sh_AConfiguration_fromAssetManager(aconfig *c, void *mgr) {
    memcpy(c->lang, language_current()->language, 2);
    memcpy(c->country, language_current()->country, 2);
}
static SYSV aconfig *sh_AConfiguration_new(void) {
    aconfig *c = calloc(1, sizeof *c);
    if (c) sh_AConfiguration_fromAssetManager(c, NULL);
    return c;
}
static SYSV void sh_AConfiguration_delete(aconfig *c) { free(c); }
static SYSV void sh_AConfiguration_getLanguage(aconfig *c, char *out) { memcpy(out, c->lang, 2); }
static SYSV void sh_AConfiguration_getCountry(aconfig *c, char *out) { memcpy(out, c->country, 2); }

// ---- ALooper over our fds (pipes): what native_app_glue uses for activity commands ----
typedef SYSV int (*looper_cb)(int fd, int events, void *data);
typedef struct { int fd, ident, events; looper_cb cb; void *data; } looper_src;
typedef struct { looper_src src[32]; int n; SRWLOCK lock; volatile long wake; } alooper;
static _Thread_local alooper *t_looper;
int shim_fd_readable(int fd);

static SYSV alooper *sh_ALooper_prepare(int opts) {
    if (!t_looper) { t_looper = calloc(1, sizeof *t_looper); InitializeSRWLock(&t_looper->lock); }
    return t_looper;
}
static SYSV alooper *sh_ALooper_forThread(void) { return t_looper; }
static SYSV void sh_ALooper_acquire(alooper *l) {}
static SYSV void sh_ALooper_release(alooper *l) {}
static SYSV int sh_ALooper_addFd(alooper *l, int fd, int ident, int events, looper_cb cb, void *data) {
    if (!l) return -1;
    AcquireSRWLockExclusive(&l->lock);
    int i = 0;
    for (; i < l->n; i++) if (l->src[i].fd == fd) break;
    if (i == l->n && l->n < 32) l->n++;
    l->src[i] = (looper_src){ fd, ident, events, cb, data };
    ReleaseSRWLockExclusive(&l->lock);
    LOGD("ALooper_addFd(fd %d, ident %d, cb %p)", fd, ident, (void *)cb);
    return 1;
}
static SYSV int sh_ALooper_removeFd(alooper *l, int fd) {
    if (!l) return -1;
    AcquireSRWLockExclusive(&l->lock);
    for (int i = 0; i < l->n; i++) if (l->src[i].fd == fd) { l->src[i] = l->src[--l->n]; break; }
    ReleaseSRWLockExclusive(&l->lock);
    return 1;
}
static SYSV int sh_ALooper_pollOnce(int timeout_ms, int *out_fd, int *out_events, void **out_data) {
    alooper *l = t_looper;
    if (g_render_options && l) render_options_tick(false);
    ULONGLONG deadline = GetTickCount64() + (timeout_ms < 0 ? 0 : (ULONGLONG)timeout_ms);
    for (;;) {
        if (l) {
            if (InterlockedExchange(&l->wake, 0)) return -1;  // ALOOPER_POLL_WAKE
            AcquireSRWLockShared(&l->lock);
            looper_src ready = { -1 };
            for (int i = 0; i < l->n; i++) if (shim_fd_readable(l->src[i].fd) > 0) { ready = l->src[i]; break; }
            ReleaseSRWLockShared(&l->lock);
            if (ready.fd >= 0) {
                if (ready.cb) {
                    if (!ready.cb(ready.fd, 1, ready.data)) sh_ALooper_removeFd(l, ready.fd);
                    return -2;  // ALOOPER_POLL_CALLBACK
                }
                if (out_fd) *out_fd = ready.fd;
                if (out_events) *out_events = 1;  // ALOOPER_EVENT_INPUT
                if (out_data) *out_data = ready.data;
                return ready.ident;
            }
        }
        if (timeout_ms >= 0 && GetTickCount64() >= deadline) return -3;  // ALOOPER_POLL_TIMEOUT
        if (g_render_options && l) render_options_tick(true);
        Sleep(1);
    }
}
static SYSV int sh_ALooper_pollAll(int t, int *f, int *e, void **d) {
    for (;;) {
        int r = sh_ALooper_pollOnce(t, f, e, d);
        if (r != -2) return r;
    }
}
static SYSV void sh_ALooper_wake(alooper *l) { if (l) InterlockedExchange(&l->wake, 1); }
// for input.c (AInputQueue_attachLooper)
int android_looper_add_fd(void *l, int fd, int ident, void *cb, void *data) { return sh_ALooper_addFd(l, fd, ident, 1, (looper_cb)cb, data); }
int android_looper_remove_fd(void *l, int fd) { return sh_ALooper_removeFd(l, fd); }

// ---- ANativeWindow: backed by the Win32 window (window.c); this struct is the opaque handle ----
typedef struct { uint32_t magic; int32_t width, height, format; } fake_window;
static fake_window g_window = { 0x574E4457, 1920, 1080, 1 };
static SYSV fake_window *sh_ANativeWindow_fromSurface(void *env, jobj *surface) { return &g_window; }
static SYSV void sh_ANativeWindow_acquire(fake_window *w) {}
static SYSV void sh_ANativeWindow_release(fake_window *w) {}
void *window_hwnd(void);
void window_size(int *w, int *h);
static SYSV int32_t sh_ANativeWindow_getWidth(fake_window *w) {
    int cw, ch;
    if (window_hwnd()) { window_size(&cw, &ch); return cw; }
    return w ? w->width : 0;
}
static SYSV int32_t sh_ANativeWindow_getHeight(fake_window *w) {
    int cw, ch;
    if (window_hwnd()) { window_size(&cw, &ch); return ch; }
    return w ? w->height : 0;
}
static SYSV int32_t sh_ANativeWindow_getFormat(fake_window *w) { return w ? w->format : 0; }
static SYSV int32_t sh_ANativeWindow_setBuffersGeometry(fake_window *w, int32_t wd, int32_t h, int32_t fmt) {
    LOGI("ANativeWindow_setBuffersGeometry(%d, %d, %d)", wd, h, fmt);
    return 0;
}

// ---- Sensors: none present ----
static int g_sensor_mgr_dummy;
static SYSV void *sh_ASensorManager_getInstance(void) { return &g_sensor_mgr_dummy; }
static SYSV void *sh_ASensorManager_getInstanceForPackage(const char *p) { return &g_sensor_mgr_dummy; }
static SYSV void *sh_ASensorManager_getDefaultSensor(void *m, int type) { return NULL; }

const shim_entry shims_android[] = {
    SHIM(AAssetManager_fromJava), SHIM(AAssetManager_open), SHIM(AAsset_read), SHIM(AAsset_seek), SHIM(AAsset_seek64),
    SHIM(AAsset_getLength), SHIM(AAsset_getLength64), SHIM(AAsset_getRemainingLength), SHIM(AAsset_getRemainingLength64),
    SHIM(AAsset_getBuffer), SHIM(AAsset_isAllocated), SHIM(AAsset_close), SHIM(AAsset_openFileDescriptor),
    SHIM(AAsset_openFileDescriptor64), SHIM(AAssetManager_openDir), SHIM(AAssetDir_getNextFileName),
    SHIM(AAssetDir_rewind), SHIM(AAssetDir_close),
    SHIM(AConfiguration_new), SHIM(AConfiguration_delete), SHIM(AConfiguration_fromAssetManager),
    SHIM(AConfiguration_getLanguage), SHIM(AConfiguration_getCountry),
    SHIM(ALooper_prepare), SHIM(ALooper_forThread), SHIM(ALooper_acquire), SHIM(ALooper_release), SHIM(ALooper_addFd), SHIM(ALooper_removeFd), SHIM(ALooper_pollOnce),
    SHIM(ALooper_pollAll), SHIM(ALooper_wake),
    SHIM(ANativeWindow_fromSurface), SHIM(ANativeWindow_acquire), SHIM(ANativeWindow_release),
    SHIM(ANativeWindow_getWidth), SHIM(ANativeWindow_getHeight), SHIM(ANativeWindow_getFormat),
    SHIM(ANativeWindow_setBuffersGeometry),
    SHIM(ASensorManager_getInstance), SHIM(ASensorManager_getInstanceForPackage), SHIM(ASensorManager_getDefaultSensor),
    { 0 }
};

void *android_fake_window(void) { return &g_window; }
