// NetEase SDK ("UniSDK", Java class com.netease.messiah.Channel) emulated locally (M5).
// On a phone the Java SDK initializes by itself after the activity starts and then calls
// Channel.NativeOnInitialized; the launcher's "engine activation" waits for that. Login, payments and
// the rest will be answered here (or by the server emulator) as the flow reaches them.
// Nothing here reuses the phone's identity: the device id is generated locally.
#include "common.h"
#include "jni.h"
#include <windows.h>
#include <bcrypt.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define H(fn) static jval fn(jmeth *m, jobj *self, const jval *a)
#define RET_OBJ(o) do { jval r_ = { 0 }; r_.l = (o); return r_; } while (0)
#define RET_BOOL(v) do { jval r_ = { 0 }; r_.z = (v); return r_; } while (0)

static volatile long g_sdk_ready;
static char g_udid[40];

// A stable id for this installation: random once, kept in runtime/sdk_udid.txt.
static void load_udid(void) {
    char path[1200];
    snprintf(path, sizeof path, "%s\\sdk_udid.txt", g_opt.data_root);
    FILE *f = fopen(path, "r");
    if (f) {
        if (fgets(g_udid, sizeof g_udid, f)) g_udid[strcspn(g_udid, "\r\n")] = 0;
        fclose(f);
    }
    if (strlen(g_udid) == 32) return;
    uint8_t b[16];
    BCryptGenRandom(NULL, b, sizeof b, BCRYPT_USE_SYSTEM_PREFERRED_RNG);
    for (int i = 0; i < 16; i++) snprintf(g_udid + i * 2, 3, "%02x", b[i]);
    f = fopen(path, "w");
    if (f) { fprintf(f, "%s\n", g_udid); fclose(f); }
}

H(h_isInitialized) { RET_BOOL(g_sdk_ready ? 1 : 0); }
H(h_getPropStr) {
    const char *k = jni_str(a[0].l);
    const char *v = "";
    if (!strcmp(k, "UDID")) v = g_udid;
    LOGI("sdk: getPropStr(%s) -> \"%s\"", k, v);
    RET_OBJ(jni_new_string(v));
}
H(h_setProp) {  // setPropStr/setPropInt: the game configures the SDK; just record it
    LOGD("sdk: %s(%s)", m->name, jni_str(a[0].l));
    jval r = { 0 };
    return r;
}
H(h_drpf) {  // SDK telemetry: kept in our log only
    LOGD("sdk: drpf %s", jni_str(a[0].l));
    jval r = { 0 };
    return r;
}

// ---- Orbit: the SDK's downloader (com.netease.download) ----
// The launcher asks for files with Channel.downloadExtendFunc({"methodId":"download", "downfile":[...]}).
// The real SDK fetches them from NetEase's CDN and reports each one with a JSON (fields from
// com.netease.download.listener.DownloadListenerProxy, plus "type" that the engine requires: code, finished, size, bytes, filename, filepath,
// error, sessionid, downloadid, orbitid, freespace; code 0 = success), then a final message whose
// filepath is "__DOWNLOAD_END__". In "rammode" the file content goes to the engine in memory.
// Here every file comes from the local server emulator (net_local_http_get: loopback only).
int net_local_http_get(const char *url, char **body, size_t *len);
jobj *android_singleton(const char *cls);  // android_app.c: what X.getInstance() returns
extern void *g_jni_env;
static struct elf_lib *g_game;
typedef SYSV void (*jni_cb0)(void *env, jobj *self);
typedef SYSV void (*jni_cb_str)(void *env, jobj *self, jobj *s);
typedef SYSV void (*jni_cb_finish)(void *env, jobj *self, jobj *s, int32_t size, jobj *bytes);

// Value of "key": "..." inside [p, end), unescaped into out. Returns pointer past the value or NULL.
static const char *json_str(const char *p, const char *end, const char *key, char *out, size_t n) {
    char pat[80];
    snprintf(pat, sizeof pat, "\"%s\"", key);
    size_t pl = strlen(pat);
    for (; p + pl < end; p++) {
        if (memcmp(p, pat, pl)) continue;
        const char *q = p + pl;
        while (q < end && (*q == ' ' || *q == ':')) q++;
        size_t k = 0;
        if (q < end && *q == '"') {
            for (q++; q < end && *q != '"'; q++) {
                if (*q == '\\' && q + 1 < end) q++;
                if (k + 1 < n) out[k++] = *q;
            }
        } else {
            while (q < end && *q != ',' && *q != '}' && *q != ']') { if (k + 1 < n) out[k++] = *q; q++; }
        }
        out[k] = 0;
        return q;
    }
    if (n) out[0] = 0;
    return NULL;
}
static void json_escape(char *out, size_t n, const char *s) {
    size_t k = 0;
    for (; *s && k + 2 < n; s++) {
        if (*s == '"' || *s == '\\') out[k++] = '\\';
        out[k++] = *s;
    }
    out[k] = 0;
}
static long long free_space_bytes(void) {
    ULARGE_INTEGER avail;
    wchar_t root[1100];
    utf8_to_w(g_opt.data_root, root, 1100);
    return GetDiskFreeSpaceExW(root, &avail, NULL, NULL) ? (long long)avail.QuadPart : 0;
}

static DWORD WINAPI orbit_task(void *arg) {
    char *req = arg;
    const char *end = req + strlen(req);
    char downloadid[128], rammode[16];
    json_str(req, end, "downloadid", downloadid, sizeof downloadid);
    json_str(req, end, "rammode", rammode, sizeof rammode);
    bool in_ram = !strcmp(rammode, "true");
    jobj *channel = android_singleton("com/netease/messiah/Channel");
    jni_cb_finish on_file = (jni_cb_finish)elf_sym(g_game, "Java_com_netease_messiah_Channel_NativeOnDownloadFinish");
    jni_cb_str on_json = (jni_cb_str)elf_sym(g_game, "Java_com_netease_messiah_Channel_NativeOnDownloadFinishJson");
    const char *files = strstr(req, "\"downfile\"");
    if (!files) {
        // The in-game download centre ("type": "patch") sends "downlist" instead: a list of archives that only
        // NetEase's CDN has. Told that the job is finished, the game finds them missing and asks again at once,
        // 100 to 300 times a second. Leave the request open, like a download that is still waiting.
        LOGW("sdk: orbit: resource packs cannot be downloaded offline; request left open");
        free(req);
        return 0;
    }
    int total = 0, ok = 0;
    long long total_bytes = 0;
    for (const char *p = files ? strchr(files, '[') : NULL; p && (p = strchr(p, '{')); ) {
        const char *obj_end = strchr(p, '}');
        if (!obj_end) break;
        char url[1024], filepath[512], esc_path[1100], esc_url[2100];
        json_str(p, obj_end, "targeturl", url, sizeof url);
        json_str(p, obj_end, "filepath", filepath, sizeof filepath);
        p = obj_end + 1;
        total++;
        char *data = NULL;
        size_t len = 0;
        int status = net_local_http_get(url, &data, &len);
        int code = status == 200 ? 0 : 11;  // 11: connection error (DownloadListenerProxy.getErrorMessage)
        LOGI("sdk: orbit %s -> HTTP %d, %zu bytes%s", url, status, len, in_ram ? " (in memory)" : "");
        if (!code) { ok++; total_bytes += (long long)len; }
        else { free(data); data = NULL; len = 0; }
        if (code == 0 && !in_ram) {
            // Disk mode: filepath is where the SDK must write the file (not seen yet: log it to find out).
            LOGW("sdk: orbit disk mode for %s not implemented yet", filepath);
        }
        json_escape(esc_path, sizeof esc_path, filepath);
        json_escape(esc_url, sizeof esc_url, url);
        char msg[4096];
        snprintf(msg, sizeof msg,
                 "{\"type\": \"task\", \"code\": %d, \"finished\": %d, \"size\": %zu, \"bytes\": %zu, \"filename\": \"%s\", "
                 "\"filepath\": \"%s\", \"targeturl\": \"%s\", \"error\": \"%s\", \"sessionid\": \"\", "
                 "\"downloadid\": \"%s\", \"orbitid\": \"\", \"freespace\": %lld}",
                 code, total, len, len, esc_path, esc_path, esc_url, code ? "connect error" : "success", downloadid,
                 free_space_bytes());
        LOGI("sdk: orbit -> NativeOnDownloadFinish %s", msg);
        if (on_file) {
            jobj *bytes = jni_new_array('B', (int32_t)len);
            if (len) memcpy(bytes->data, data, len);
            on_file(g_jni_env, channel, jni_new_string(msg), (int32_t)len, bytes);
        }
        free(data);
    }
    char msg[1024];
    snprintf(msg, sizeof msg,
             "{\"type\": \"job\", \"code\": %d, \"finished\": %d, \"size\": %lld, \"bytes\": %lld, \"filename\": \"__DOWNLOAD_END__\", "
             "\"filepath\": \"__DOWNLOAD_END__\", \"error\": \"\", \"sessionid\": \"\", \"downloadid\": \"%s\", "
             "\"orbitid\": \"\", \"freespace\": %lld}",
             ok == total ? 0 : 11, ok, total_bytes, total_bytes, downloadid, free_space_bytes());
    // The engine (Channel.NativeOnDownloadFinish -> AccountManager) routes on "type": "task" = one file,
    // "job"/"global" = the whole request, forwarded to the launcher's job callback.
    LOGI("sdk: orbit -> NativeOnDownloadFinish %s", msg);
    if (on_file) on_file(g_jni_env, channel, jni_new_string(msg), 0, NULL);
    (void)on_json;
    free(req);
    return 0;
}

H(h_downloadExtendFunc) {
    const char *req = jni_str(a[0].l);
    LOGI("sdk: downloadExtendFunc %s", req);
    char method[64];
    json_str(req, req + strlen(req), "methodId", method, sizeof method);
    if (!strcmp(method, "download")) {
        // Like the Java SDK, answer from another thread (committed 4 MB stack: game code needs it).
        HANDLE t = CreateThread(NULL, 4 << 20, orbit_task, _strdup(req), 0, NULL);
        if (t) CloseHandle(t);
    }
    jval r = { 0 };
    return r;
}
H(h_initOrbit) {
    LOGI("sdk: initOrbit");
    jval r = { 0 };
    return r;
}

// Crash/script-error reports (Dump.PostInfoWithIdentifier(id, text, kind, ...)): NetEase's crash
// service on a phone. Here they only go to our log, in full: they are the game's own error messages.
H(h_postInfo) {
    LOGW("sdk: game report %s [%s]:\n%s", jni_str(a[2].l), jni_str(a[0].l), jni_str(a[1].l));
    jval r = { 0 };
    return r;
}

// ---- login ----
// A local account: there is no NetEase account here. The uid is derived from this installation's id.
typedef SYSV void (*jni_cb_int)(void *env, jobj *self, int32_t v);
static volatile long g_logged_in;
static DWORD WINAPI login_task(void *arg) {
    (void)arg;
    Sleep(200);  // like the SDK: the answer comes later, from its own thread
    jobj *channel = android_singleton("com/netease/messiah/Channel");
    InterlockedExchange(&g_logged_in, 1);
    jni_cb0 on_login = (jni_cb0)elf_sym(g_game, "Java_com_netease_messiah_Channel_NativeOnLogin");
    jni_cb_int on_done = (jni_cb_int)elf_sym(g_game, "Java_com_netease_messiah_Channel_NativeOnLoginDoneWithDetail");
    LOGI("sdk: -> Channel.NativeOnLogin (local account)");
    if (on_login) on_login(g_jni_env, channel);
    LOGI("sdk: -> Channel.NativeOnLoginDoneWithDetail(0)");
    if (on_done) on_done(g_jni_env, channel, 0);
    return 0;
}
H(h_login) {
    LOGI("sdk: login()");
    HANDLE t = CreateThread(NULL, 4 << 20, login_task, NULL, 0, NULL);
    if (t) CloseHandle(t);
    jval r = { 0 };
    return r;
}
H(h_hasLogin) { RET_BOOL(g_logged_in ? 1 : 0); }
H(h_getAuthTypeName) { RET_OBJ(jni_new_string("guest")); }

// ---- word filter ----
// The game asks the SDK whether a text or a name may be shown. Its text fields wait for the answer, and only
// one request is under way at a time, so without an answer all later ones wait too. Here, everything passes.
#define REVIEW_PASS 200  // ReviewWordsResultCode.PASS in the scripts
typedef SYSV void (*jni_cb_int_str)(void *env, jobj *self, int32_t id, jobj *json);
static DWORD WINAPI review_task(void *arg) {
    jni_cb_int_str on_result = (jni_cb_int_str)elf_sym(g_game, "Java_com_netease_messiah_Channel_NativeOnReviewResult");
    char json[64];
    snprintf(json, sizeof json, "{\"code\":%d,\"message\":\"\"}", REVIEW_PASS);
    if (on_result) on_result(g_jni_env, android_singleton("com/netease/messiah/Channel"), (int32_t)(intptr_t)arg, jni_new_string(json));
    return 0;
}
static jval review_pass(int32_t id) {  // the answer comes from another thread, as with the SDK
    HANDLE t = CreateThread(NULL, 4 << 20, review_task, (void *)(intptr_t)id, 0, NULL);
    if (t) CloseHandle(t);
    return (jval){ 0 };
}
H(h_reviewWords) { return review_pass(a[3].i); }     // text, level, channel, request id
H(h_reviewNickName) { return review_pass(a[1].i); }  // name, request id

H(h_extendFunc) {  // generic SDK extension calls: record in full to learn which need an answer
    LOGI("sdk: extendFunc %s", jni_str(a[0].l));
    jval r = { 0 };
    return r;
}

// Analytics, floating windows and other things of the SDK that have no use here
H(h_not_needed) { return (jval){ 0 }; }
H(h_getIMEI) { RET_OBJ(jni_new_string("")); }  // apps get none since Android 10

void sdk_register(void) {
    load_udid();
    jni_register("com/netease/messiah/Channel", "isInitialized", "*", h_isInitialized);
    jni_register("com/netease/messiah/Channel", "getPropStr", "(Ljava/lang/String;)Ljava/lang/String;", h_getPropStr);
    jni_register("com/netease/messiah/Channel", "drpf", "*", h_drpf);
    jni_register("com/netease/messiah/Channel", "setPropStr", "*", h_setProp);
    jni_register("com/netease/messiah/Channel", "setPropInt", "*", h_setProp);
    jni_register("com/netease/messiah/Channel", "login", "*", h_login);
    jni_register("com/netease/messiah/Channel", "extendFunc", "*", h_extendFunc);
    jni_register("com/netease/messiah/Channel", "hasLogin", "*", h_hasLogin);
    jni_register("com/netease/messiah/Channel", "reviewWords", "(Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;I)V", h_reviewWords);
    jni_register("com/netease/messiah/Channel", "reviewNickName", "(Ljava/lang/String;I)V", h_reviewNickName);
    jni_register("com/netease/messiah/Channel", "getAuthTypeName", "*", h_getAuthTypeName);
    jni_register("com/netease/messiah/Channel", "downloadExtendFunc", "*", h_downloadExtendFunc);
    jni_register("com/netease/messiah/Channel", "initOrbit", "*", h_initOrbit);
    jni_register("com/netease/messiah/Dump", "PostInfoWithIdentifier", "*", h_postInfo);
    static const char *const not_needed[] = { "trackCustomEvent", "uploadUserInfo", "startEnvironment", "showCompactView", "gameSuccessLogin" };
    for (size_t i = 0; i < sizeof not_needed / sizeof *not_needed; i++) jni_register("com/netease/messiah/Channel", not_needed[i], "*", h_not_needed);
    jni_register("com/netease/messiah/Channel", "getIMEI", "*", h_getIMEI);
}

// Called once the activity is running: the Java SDK would now report that it finished initializing.
void sdk_started(struct elf_lib *game) {
    g_game = game;
    InterlockedExchange(&g_sdk_ready, 1);
    jni_cb0 cb = (jni_cb0)elf_sym(game, "Java_com_netease_messiah_Channel_NativeOnInitialized");
    if (!cb) { LOGW("sdk: Channel.NativeOnInitialized not exported"); return; }
    LOGI("sdk: -> Channel.NativeOnInitialized (local SDK ready, udid %.8s...)", g_udid);
    cb(g_jni_env, android_singleton("com/netease/messiah/Channel"));
}
