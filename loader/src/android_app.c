// Plays the part of the Android framework: builds the activity objects, calls the engine's JNI
// registration entry points and ANativeActivity_onCreate, then drives the activity lifecycle.
#include "jni.h"
#include "language.h"
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>

#define PKG "com.netease.g108na"
#define INTERNAL_DIR "/data/user/0/" PKG
#define EXTERNAL_DIR "/storage/emulated/0/Android/data/" PKG
#define OBB_DIR "/storage/emulated/0/Android/obb/" PKG
#define APK_PATH "/data/app/" PKG "/base.apk"
#define LIB_DIR "/data/app/" PKG "/lib/x86_64"

// ---- ANativeActivity (NDK layout, 64-bit) ----
typedef struct {
    void *onStart, *onResume, *onSaveInstanceState, *onPause, *onStop, *onDestroy, *onWindowFocusChanged,
        *onNativeWindowCreated, *onNativeWindowResized, *onNativeWindowRedrawNeeded, *onNativeWindowDestroyed,
        *onInputQueueCreated, *onInputQueueDestroyed, *onContentRectChanged, *onConfigurationChanged, *onLowMemory;
} activity_callbacks;
typedef struct {
    activity_callbacks *callbacks;
    void *vm, *env;
    jobj *clazz;
    const char *internalDataPath, *externalDataPath;
    int32_t sdkVersion;
    void *instance;
    void *assetManager;
    const char *obbPath;
} native_activity;
_Static_assert(sizeof(native_activity) == 80, "ANativeActivity layout");

static activity_callbacks g_cb;
static native_activity g_act;
static jobj *g_activity, *g_app_context, *g_asset_mgr;

// ---- Java handlers ----
static jobj *file_obj(const char *path) {
    jobj *f = jni_new_object("java/io/File", NULL);
    f->native = _strdup(path);
    snprintf(f->tag, sizeof f->tag, "File(%s)", path);
    return f;
}
#define H(fn) static jval fn(jmeth *m, jobj *self, const jval *a)
#define RET_OBJ(o) do { jval r_ = { 0 }; r_.l = (o); return r_; } while (0)
#define RET_INT(v) do { jval r_ = { 0 }; r_.i = (v); return r_; } while (0)
#define RET_BOOL(v) do { jval r_ = { 0 }; r_.z = (v); return r_; } while (0)

// The announcements view has no renderer. Return a distinct handle so the native
// failure callback can find the right listener. Never open or log the requested URL.
#define WEBVIEW "com/netease/messiah/MessiahWebView"
typedef SYSV void (*web_fail_fn)(void *env, jclass_s *cls, int32_t id, jobj *url);
static web_fail_fn web_fail;

H(h_web_create) {
    static LONG next_id;
    int id = InterlockedIncrement(&next_id);
    LOGI("webview: create %d", id);
    RET_INT(id);
}
H(h_web_config) {
    LOGD("webview: %s on %d", m->name, a[0].i);
    return (jval){ 0 };
}
H(h_web_load) {
    LOGI("webview: offline, reporting didFailLoading for %d", a[0].i);
    web_fail(g_jni_env, jni_class(WEBVIEW), a[0].i, a[1].l);
    return (jval){ 0 };
}

static void register_webview(struct elf_lib *game) {
    web_fail = (web_fail_fn)elf_sym(game, "Java_com_netease_messiah_MessiahWebView_didFailLoading");
    if (!web_fail) {
        LOGW("webview: didFailLoading unavailable");
        return;
    }
    jni_register(WEBVIEW, "createWebView", "(Ljava/lang/String;)I", h_web_create);
    jni_register(WEBVIEW, "setBackgroundColor", "(II)V", h_web_config);
    jni_register(WEBVIEW, "setVisible", "(IZZ)V", h_web_config);
    jni_register(WEBVIEW, "removeWebView", "(I)V", h_web_config);
    jni_register(WEBVIEW, "setJavascriptInterfaceScheme", "(ILjava/lang/String;)V", h_web_config);
    jni_register(WEBVIEW, "loadUrl", "(ILjava/lang/String;Z)V", h_web_load);
}

H(h_getFilesDir) { RET_OBJ(file_obj(INTERNAL_DIR "/files")); }
H(h_getCacheDir) { RET_OBJ(file_obj(INTERNAL_DIR "/cache")); }
H(h_getDataDir) { RET_OBJ(file_obj(INTERNAL_DIR)); }
H(h_getExternalFilesDir) {
    const char *sub = jni_str(a[0].l);
    char p[512];
    snprintf(p, sizeof p, EXTERNAL_DIR "/files%s%s", *sub ? "/" : "", sub);
    RET_OBJ(file_obj(p));
}
H(h_getExternalCacheDir) { RET_OBJ(file_obj(EXTERNAL_DIR "/cache")); }
H(h_getObbDir) { RET_OBJ(file_obj(OBB_DIR)); }
H(h_getExternalStorageDirectory) { RET_OBJ(file_obj("/storage/emulated/0")); }
H(h_getDir) {
    char p[512];
    snprintf(p, sizeof p, INTERNAL_DIR "/app_%s", jni_str(a[0].l));
    RET_OBJ(file_obj(p));
}
H(h_file_path) { RET_OBJ(jni_new_string(self && self->native ? (const char *)self->native : "")); }
H(h_file_exists) {
    wchar_t w[2048];
    RET_BOOL(self && self->native && vfs_translate(self->native, w, 2048) && GetFileAttributesW(w) != INVALID_FILE_ATTRIBUTES);
}
H(h_file_mkdirs) { RET_BOOL(1); }
H(h_getPackageName) { RET_OBJ(jni_new_string(PKG)); }
H(h_getPackageCodePath) { RET_OBJ(jni_new_string(APK_PATH)); }
H(h_getAssets) { RET_OBJ(g_asset_mgr); }
H(h_getApplicationContext) { RET_OBJ(g_app_context); }
H(h_getClassLoader) { RET_OBJ(jni_new_object("java/lang/ClassLoader", "ClassLoader")); }
H(h_loadClass) { RET_OBJ((jobj *)jni_class(jni_str(a[0].l))); }
H(h_getApplicationInfo) {
    jobj *ai = jni_new_object("android/content/pm/ApplicationInfo", "ApplicationInfo");
    jval v;
    v.l = jni_new_string(APK_PATH); jni_set_field(ai, "sourceDir", "Ljava/lang/String;", v);
    v.l = jni_new_string(APK_PATH); jni_set_field(ai, "publicSourceDir", "Ljava/lang/String;", v);
    v.l = jni_new_string(LIB_DIR); jni_set_field(ai, "nativeLibraryDir", "Ljava/lang/String;", v);
    v.l = jni_new_string(INTERNAL_DIR); jni_set_field(ai, "dataDir", "Ljava/lang/String;", v);
    v.l = jni_new_string(PKG); jni_set_field(ai, "packageName", "Ljava/lang/String;", v);
    v.raw = 0; v.i = 34; jni_set_field(ai, "targetSdkVersion", "I", v);
    RET_OBJ(ai);
}
H(h_getSystemService) {
    char t[64];
    snprintf(t, sizeof t, "Service(%s)", jni_str(a[0].l));
    RET_OBJ(jni_new_object("java/lang/Object", t));
}
H(h_getResources) { RET_OBJ(jni_new_object("android/content/res/Resources", "Resources")); }
H(h_getWindow) { RET_OBJ(jni_new_object("android/view/Window", "Window")); }
H(h_getDecorView) { RET_OBJ(jni_new_object("android/view/View", "DecorView")); }
H(h_ret_true) { RET_BOOL(1); }
H(h_ret_zero) { RET_INT(0); }
H(h_toString) { RET_OBJ(jni_new_string(self ? self->tag : "null")); }
H(h_ret_false) { RET_BOOL(0); }
H(h_empty_string) { RET_OBJ(jni_new_string("")); }
H(h_void) { jval r = { 0 }; return r; }
// Messiah's Java helpers are singletons: X.getInstance() returns one object per class.
jobj *android_singleton(const char *cls) {
    jclass_s *c = jni_class(cls);
    if (!c->obj.native) {
        const char *short_name = strrchr(c->name, '/');
        c->obj.native = jni_new_object(c->name, short_name ? short_name + 1 : c->name);
    }
    return (jobj *)c->obj.native;
}
H(h_getInstance) { RET_OBJ(android_singleton(m->cls->name)); }
// Free space where the game writes (runtime\), in KB (the launcher divides by 1024*1024 for GB).
H(h_getAvailableSize) {
    ULARGE_INTEGER avail;
    wchar_t root[1100];
    utf8_to_w(g_opt.data_root, root, 1100);
    int mb = GetDiskFreeSpaceExW(root, &avail, NULL, NULL) ? (int)(avail.QuadPart >> 10 > 0x7fffffff ? 0x7fffffff : avail.QuadPart >> 10) : 0;
    RET_INT(mb);
}
// Display refresh rate (Hz) as Android's Display.getRefreshRate(); the game divides by it.
H(h_getFrameRate) {
    HDC dc = GetDC(NULL);
    int hz = dc ? GetDeviceCaps(dc, VREFRESH) : 0;
    if (dc) ReleaseDC(NULL, dc);
    jval r = { 0 };
    r.f = (float)(hz > 1 ? hz : 60);
    return r;
}
H(h_getTotalMemory) {  // MB of physical memory
    MEMORYSTATUSEX ms = { sizeof ms };
    RET_INT(GlobalMemoryStatusEx(&ms) ? (int)(ms.ullTotalPhys >> 20) : 8192);
}
// Dump.getDeviceInfo: "key=value" pairs separated by commas; the launcher (LaunchRule.getMemory) looks
// for total_mem, in GB.
H(h_dump_device_info) {
    MEMORYSTATUSEX ms = { sizeof ms };
    char s[48];
    snprintf(s, sizeof s, "total_mem=%.1fGB", GlobalMemoryStatusEx(&ms) ? ms.ullTotalPhys / 1073741824.0 : 8.0);
    RET_OBJ(jni_new_string(s));
}
void window_lock_cursor(bool lock);
H(h_lock_cursor) { window_lock_cursor(a[0].z); return (jval){ 0 }; }
H(h_getNetworkType) { RET_INT(1); }  // ConnectivityManager.TYPE_WIFI
H(h_getCountryCode) { RET_OBJ(jni_new_string(language_current()->country)); }
H(h_getLanguage) {
    // The updater treats bare "zh" as Simplified even with region HK or TW.
    // Only the game interface needs a full identifier. Keep Android's two-byte codes.
    const loader_language *choice = language_current();
    RET_OBJ(jni_new_string(!strcmp(choice->code, "hk") ? "zh_TW" : choice->language));
}
H(h_getAppFileDirectory) { RET_OBJ(jni_new_string(EXTERNAL_DIR "/files")); }
H(h_getDensityDpi) { RET_INT(420); }
H(h_getOsVersion) { RET_OBJ(jni_new_string("14")); }
// Platform.getDeviceInfo: "brand#model#Android version". The scripts look for the model in lists of known devices.
H(h_platform_device_info) { RET_OBJ(jni_new_string("DrLoader#DrLoader PC#14")); }
// The PC's battery. Without one: full and charging.
static SYSTEM_POWER_STATUS power_status(void) {
    SYSTEM_POWER_STATUS s = { 0 };
    if (!GetSystemPowerStatus(&s) || s.BatteryLifePercent > 100) s.ACLineStatus = 1, s.BatteryLifePercent = 100;
    return s;
}
H(h_getBatteryLevel) { return (jval){ .f = power_status().BatteryLifePercent }; }  // in percent
H(h_isBatteryCharging) { RET_BOOL(power_status().ACLineStatus != 0); }
H(h_isLowPowerMode) { RET_BOOL(power_status().SystemStatusFlag == 1); }  // battery saver
H(h_getDeviceInfo_key) {
    const char *k = jni_str(a[0].l);
    const char *v = "";
    if (!_stricmp(k, "model")) v = "DrLoader PC";
    else if (!_stricmp(k, "brand") || !_stricmp(k, "manufacturer")) v = "DrLoader";
    else if (!_stricmp(k, "GPU")) v = "Generic Vulkan GPU";
    else if (!_stricmp(k, "os") || !_stricmp(k, "osversion")) v = "14";
    RET_OBJ(jni_new_string(v));
}

static void set_static_str(const char *cls, const char *name, const char *val) {
    jval v = { 0 };
    v.l = jni_new_string(val);
    jni_set_field((jobj *)jni_class(cls), name, "Ljava/lang/String;", v);
}
static void set_static_int(const char *cls, const char *name, int val) {
    jval v = { 0 };
    v.i = val;
    jni_set_field((jobj *)jni_class(cls), name, "I", v);
}

static void register_handlers(void) {
    jni_register("*", "getFilesDir", "*", h_getFilesDir);
    jni_register("*", "getCacheDir", "*", h_getCacheDir);
    jni_register("*", "getDataDir", "*", h_getDataDir);
    jni_register("*", "getNoBackupFilesDir", "*", h_getFilesDir);
    jni_register("*", "getExternalFilesDir", "*", h_getExternalFilesDir);
    jni_register("*", "getExternalCacheDir", "*", h_getExternalCacheDir);
    jni_register("*", "getObbDir", "*", h_getObbDir);
    jni_register("*", "getExternalStorageDirectory", "*", h_getExternalStorageDirectory);
    jni_register("*", "getDir", "*", h_getDir);
    jni_register("java/io/File", "getAbsolutePath", "*", h_file_path);
    jni_register("java/io/File", "getPath", "*", h_file_path);
    jni_register("java/io/File", "getCanonicalPath", "*", h_file_path);
    jni_register("java/io/File", "toString", "*", h_file_path);
    jni_register("java/io/File", "exists", "*", h_file_exists);
    jni_register("java/io/File", "mkdirs", "*", h_file_mkdirs);
    jni_register("*", "getPackageName", "*", h_getPackageName);
    jni_register("*", "getPackageCodePath", "*", h_getPackageCodePath);
    jni_register("*", "getPackageResourcePath", "*", h_getPackageCodePath);
    jni_register("*", "getAssets", "*", h_getAssets);
    jni_register("*", "getApplicationContext", "*", h_getApplicationContext);
    jni_register("*", "getApplication", "*", h_getApplicationContext);
    jni_register("*", "getClassLoader", "*", h_getClassLoader);
    jni_register("*", "loadClass", "*", h_loadClass);
    jni_register("*", "getApplicationInfo", "*", h_getApplicationInfo);
    jni_register("*", "getSystemService", "*", h_getSystemService);
    jni_register("*", "getResources", "*", h_getResources);
    jni_register("*", "getWindow", "*", h_getWindow);
    jni_register("*", "getDecorView", "*", h_getDecorView);
    jni_register("*", "toString", "*", h_toString);
    jni_register("*", "getInstance", "*", h_getInstance);
    jni_register("com/netease/game/MessiahNativeActivity", "getAppFileDirectory", "*", h_getAppFileDirectory);
    jni_register("com/netease/game/MessiahNativeActivity", "getDensityDpi", "*", h_getDensityDpi);
    jni_register("com/netease/game/MessiahNativeActivity", "getDeviceInfo", "(Ljava/lang/String;)Ljava/lang/String;", h_getDeviceInfo_key);
    jni_register("com/netease/game/MessiahNativeActivity", "obbMpkExists", "*", h_ret_false);
    jni_register("com/netease/game/MessiahNativeActivity", "isGameInMultiWindowMode", "*", h_ret_false);
    jni_register("com/netease/game/MessiahNativeActivity", "unzipAssets", "*", h_void);
    jni_register("com/netease/game/MessiahNativeActivity", "GetBuildId", "*", h_empty_string);
    jni_register("com/netease/messiah/Platform", "lockCursor", "*", h_lock_cursor);
    jni_register("com/netease/messiah/Dump", "getDeviceInfo", "()Ljava/lang/String;", h_dump_device_info);
    jni_register("com/netease/messiah/Dump", "setEntityParam", "*", h_void);  // labels for crash reports
    jni_register("com/netease/messiah/Dump", "extendFunc", "*", h_void);      // switches ANR reports on
    jni_register("com/netease/messiah/Push", "bindAccount", "*", h_void);
    jni_register("com/netease/game/MessiahNativeActivity", "GetEmulatorHostInfo", "*", h_empty_string);
    jni_register("com/netease/game/MessiahNativeActivity", "setHasGameController", "*", h_void);
    jni_register("com/netease/messiah/Platform", "getIpInfo", "*", h_empty_string);
    // The launcher only looks for test switches in it: never hand over the user's real clipboard.
    jni_register("com/netease/messiah/Platform", "getClipboardText", "*", h_empty_string);
    jni_register("com/netease/messiah/Platform", "getOsVersion", "*", h_getOsVersion);
    jni_register("com/netease/messiah/SystemInterface", "getOsVersion", "*", h_getOsVersion);
    // The engine keeps the answer, but asks again every time as long as it is empty.
    jni_register("com/netease/messiah/Platform", "getDeviceInfo", "()Ljava/lang/String;", h_platform_device_info);
    jni_register("com/netease/messiah/Platform", "getDisplayCutout", "*", h_empty_string);  // no notch
    jni_register("com/netease/messiah/Platform", "getBatteryLevel", "()F", h_getBatteryLevel);
    jni_register("com/netease/messiah/Platform", "isBatteryCharging", "()Z", h_isBatteryCharging);
    jni_register("com/netease/messiah/Platform", "isLowPowerMode", "()Z", h_isLowPowerMode);
    jni_register("com/netease/messiah/Platform", "isSystemSilent", "*", h_ret_false);
    jni_register("com/netease/game/MessiahNativeActivity", "getAvailableSize", "*", h_getAvailableSize);
    jni_register("com/netease/messiah/Platform", "getNetworkType", "*", h_getNetworkType);
    jni_register("com/netease/game/MessiahNativeActivity", "getFrameRate", "*", h_getFrameRate);
    jni_register("com/netease/game/MessiahNativeActivity", "getTotalMemory", "*", h_getTotalMemory);
    jni_register("com/netease/messiah/Platform", "getCountryCode", "*", h_getCountryCode);
    jni_register("com/netease/messiah/SystemInterface", "getLanguage", "*", h_getLanguage);
    // Static device description (a generic x86_64 Android 14 device)
    set_static_str("android/os/Build", "MODEL", "DrLoader PC");
    set_static_str("android/os/Build", "MANUFACTURER", "DrLoader");
    set_static_str("android/os/Build", "BRAND", "DrLoader");
    set_static_str("android/os/Build", "DEVICE", "x86_64");
    set_static_str("android/os/Build", "PRODUCT", "drloader");
    set_static_str("android/os/Build", "HARDWARE", "pc");
    set_static_str("android/os/Build", "BOARD", "pc");
    set_static_str("android/os/Build", "CPU_ABI", "x86_64");
    set_static_str("android/os/Build", "FINGERPRINT", "drloader/pc/x86_64:14/UP1A/1:user/release-keys");
    set_static_int("android/os/Build$VERSION", "SDK_INT", 34);
    set_static_str("android/os/Build$VERSION", "RELEASE", "14");
    set_static_str("android/os/Build$VERSION", "INCREMENTAL", "1");
}

// ---- lifecycle ----
typedef SYSV void (*jni_reg_fn)(void *env, void *cls_or_obj);
typedef SYSV void (*on_create_fn)(native_activity *a, void *saved, size_t saved_size);
typedef SYSV void (*cb_act)(native_activity *a);
typedef SYSV void (*cb_focus)(native_activity *a, int has_focus);
typedef SYSV void (*cb_window)(native_activity *a, void *window);

static void call_reg(struct elf_lib *lib, const char *sym, void *arg) {
    jni_reg_fn fn = (jni_reg_fn)elf_sym(lib, sym);
    if (!fn) { LOGW("%s not exported", sym); return; }
    LOGI("-> %s", sym);
    fn(g_jni_env, arg);
}
static void callback(const char *name, void *fn, int kind, void *arg) {
    if (!fn) { LOGI("activity callback %s not set", name); return; }
    LOGI("-> activity callback %s", name);
    if (kind == 0) ((cb_act)fn)(&g_act);
    else if (kind == 1) ((cb_focus)fn)(&g_act, (int)(intptr_t)arg);
    else ((cb_window)fn)(&g_act, arg);
    LOGI("<- %s returned", name);
}

void *android_fake_window(void);  // shim_android.c
bool window_open(int w, int h, bool fullscreen);
bool window_closed(void);
bool window_take_resize(void);

// The engine marks Vulkan as failed when a run ends during Vulkan start-up and then falls back to
// OpenGL ES for a while. There is no GLES path on PC, so the marker is cleared before each start.
static void clear_vulkan_fallback_marker(void) {
    const char *p = EXTERNAL_DIR "/files/LocalData/vulkan-initialize-failed-fallback.tag";
    wchar_t w[2048];
    if (vfs_translate_write(p, w, 2048, false) && DeleteFileW(w))
        LOGI("cleared the engine's Vulkan-failed fallback marker (no GLES backend on PC)");
}

int android_run(struct elf_lib *game, int seconds, int width, int height, bool fullscreen) {
    clear_vulkan_fallback_marker();
    jni_init();
    void cclive_register(struct elf_lib *game);
    cclive_register(game);
    void sdk_register(void);
    sdk_register();
    register_webview(game);
    register_handlers();
    void gamepad_register(struct elf_lib *game);
    gamepad_register(game);

    g_activity = jni_new_object("com/netease/game/MessiahNativeActivity", "MessiahNativeActivity");
    g_app_context = jni_new_object("android/app/Application", "Application");
    g_asset_mgr = jni_new_object("android/content/res/AssetManager", "AssetManager");
    void text_input_register(struct elf_lib *game);
    text_input_register(game);

    // 1) What the Java side does in onCreate before handing control to native code.
    call_reg(game, "Java_com_netease_game_MessiahNativeActivity_NativeRegisterClass", jni_class("com/netease/game/MessiahNativeActivity"));
    call_reg(game, "Java_com_netease_game_MessiahNativeActivity_NativeRegisterActivity", g_activity);
    static const char *const messiah[] = { "Platform", "Channel", "Font", "Dump", "SystemInterface", "MessiahEditText",
                                           "MessiahWebView", "Photo", "Photographer", "Push", "Record", "Social",
                                           "CCChat", "CCLive", "MessiahSpeechRecognizer" };
    for (size_t i = 0; i < sizeof messiah / sizeof *messiah; i++) {
        char sym[160], cls[96];
        snprintf(sym, sizeof sym, "Java_com_netease_messiah_%s_NativeRegisterClass", messiah[i]);
        snprintf(cls, sizeof cls, "com/netease/messiah/%s", messiah[i]);
        call_reg(game, sym, jni_class(cls));
    }

    // 2) NativeActivity.onCreate -> ANativeActivity_onCreate
    g_act.callbacks = &g_cb;
    g_act.vm = g_java_vm;
    g_act.env = g_jni_env;
    g_act.clazz = g_activity;
    g_act.internalDataPath = INTERNAL_DIR "/files";
    g_act.externalDataPath = EXTERNAL_DIR "/files";
    g_act.sdkVersion = 34;
    g_act.assetManager = (void *)1;  // AAssetManager_* ignore the handle: there is a single APK
    g_act.obbPath = OBB_DIR;
    on_create_fn on_create = (on_create_fn)elf_sym(game, "ANativeActivity_onCreate");
    if (!on_create) { LOGE("ANativeActivity_onCreate not exported"); return 1; }
    LOGI("-> ANativeActivity_onCreate");
    on_create(&g_act, NULL, 0);
    LOGI("<- ANativeActivity_onCreate returned (instance %p)", g_act.instance);

    // 3) The usual sequence once the activity becomes visible.
    callback("onStart", g_cb.onStart, 0, NULL);
    callback("onResume", g_cb.onResume, 0, NULL);
    if (!window_open(width, height, fullscreen)) return 1;
    callback("onNativeWindowCreated", g_cb.onNativeWindowCreated, 2, android_fake_window());
    callback("onWindowFocusChanged", g_cb.onWindowFocusChanged, 1, (void *)1);
    void *input_queue(void);
    callback("onInputQueueCreated", g_cb.onInputQueueCreated, 2, input_queue());
    void sdk_started(struct elf_lib *game);
    sdk_started(game);

    if (seconds > 0) LOGI("lifecycle delivered; letting the engine run for %d s (or until the window is closed)", seconds);
    else LOGI("lifecycle delivered; running until the window is closed");
    void input_script_tick(double elapsed);
    ULONGLONG t0 = GetTickCount64();
    for (;;) {
        double elapsed = (double)(GetTickCount64() - t0) / 1000.0;
        if ((seconds > 0 && elapsed >= seconds) || window_closed()) break;
        if (window_take_resize())
            callback("onNativeWindowResized", g_cb.onNativeWindowResized, 2, android_fake_window());
        input_script_tick(elapsed);
        Sleep(50);
    }
    void prefetch_save(void);
    prefetch_save();
    void crash_dump_threads(void);
    crash_dump_threads();
    jni_report();
    return 0;
}
