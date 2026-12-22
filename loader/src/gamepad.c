// Gamepads, Java side: Google's paddleboat library (com.google.android.games.paddleboat, linked into
// libGame.so) learns about controllers from its Java class GameControllerManager, which is this file.
// The game takes from paddleboat only the connection, the controller's description and the rumble; the
// buttons and sticks reach it as ordinary AInputEvents with the same device id (input.c, from XInput).
// Details and addresses: docs/gamepad.md.
#include "jni.h"
#include <windows.h>
#include <stdio.h>

#define MANAGER "com/google/android/games/paddleboat/GameControllerManager"
#define MAX_PADS 4        // XInput's limit
#define FIRST_DEVICE 10   // Android device id of pad 0; 1-3 are touch, mouse and keyboard (input.c)
#define AXES 48           // paddleboat ignores the arrays if they have any other length

// Android axis numbers (MotionEvent.AXIS_*), as sent by input.c
enum { AX_X = 0, AX_Y = 1, AX_Z = 11, AX_RZ = 14, AX_HAT_X = 15, AX_HAT_Y = 16, AX_LTRIGGER = 17, AX_RTRIGGER = 18 };
#define AXIS_MASK (1 << AX_X | 1 << AX_Y | 1 << AX_Z | 1 << AX_RZ | 1 << AX_HAT_X | 1 << AX_HAT_Y | \
                   1 << AX_LTRIGGER | 1 << AX_RTRIGGER)
#define FLAG_VIBRATION 0x08000000             // setVibration is only called with this one
#define FLAG_VIBRATION_DUAL_MOTOR 0x10000000

typedef SYSV void (*connected_fn)(void *env, jobj *self, jobj *info, jobj *min, jobj *max, jobj *flat, jobj *fuzz);
typedef SYSV void (*disconnected_fn)(void *env, jobj *self, int32_t device);

void input_gamepad_rumble(int pad, int left, int right, int left_ms, int right_ms);  // input.c

static connected_fn g_connected;
static disconnected_fn g_disconnected;
static _Atomic(jobj *) g_manager;  // the engine's GameControllerManager, once it says it is ready (set on its thread)

// Tells the game about a controller. False if the engine is not ready for it yet: try again later.
bool gamepad_connect(int pad) {
    jobj *self = g_manager;
    if (pad < 0 || pad >= MAX_PADS || !self || !g_connected) return false;
    // deviceId, vendorId, productId, axis bits (low, high), controllerNumber, flags.
    // The game rejects controllerNumber 0. The ids are those of the wired Xbox 360 controller, which is
    // what XInput makes of any pad.
    const int32_t info[7] = { FIRST_DEVICE + pad, 0x045E, 0x028E, AXIS_MASK, 0, pad + 1,
                              FLAG_VIBRATION | FLAG_VIBRATION_DUAL_MOTOR };
    jobj *i = jni_new_array('I', 7), *axis[4];  // min, max, flat, fuzz
    memcpy(i->data, info, sizeof info);
    for (int k = 0; k < 4; k++) axis[k] = jni_new_array('F', AXES);
    for (int a = 0; a < AXES; a++) {
        if (a >= 32 || !(AXIS_MASK >> a & 1)) continue;
        ((float *)axis[0]->data)[a] = a == AX_LTRIGGER || a == AX_RTRIGGER ? 0.0f : -1.0f;
        ((float *)axis[1]->data)[a] = 1.0f;
    }
    LOGI("gamepad: pad %d connected (device %d)", pad, info[0]);
    g_connected(g_jni_env, self, i, axis[0], axis[1], axis[2], axis[3]);
    return true;
}

void gamepad_disconnect(int pad) {
    jobj *self = g_manager;
    if (pad < 0 || pad >= MAX_PADS || !self || !g_disconnected) return;
    LOGI("gamepad: pad %d disconnected", pad);
    g_disconnected(g_jni_env, self, FIRST_DEVICE + pad);
}

// ---- Java handlers ----
#define H(fn) static jval fn(jmeth *m, jobj *self, const jval *a)

H(h_nothing) { return (jval){ 0 }; }  // also "0": no motion sensors, battery not reported
H(h_api_level) { jval r = { 0 }; r.i = 34; return r; }  // as Build.VERSION.SDK_INT in android_app.c
H(h_ready) {
    g_manager = self;
    LOGI("gamepad: the engine accepts controllers");
    return (jval){ 0 };
}
// The engine asks for the name while connecting, and uses the string without checking it for null.
H(h_name) { jval r = { 0 }; r.l = jni_new_string("Xbox 360 Controller"); return r; }
// setVibration(deviceId, left strength, left ms, right strength, right ms), strengths 0-255
H(h_vibration) {
    int pad = a[0].i - FIRST_DEVICE;
    LOGD("gamepad: vibration pad %d: %d for %d ms, %d for %d ms", pad, a[1].i, a[2].i, a[3].i, a[4].i);
    if (pad >= 0 && pad < MAX_PADS) input_gamepad_rumble(pad, a[1].i, a[3].i, a[2].i, a[4].i);
    return (jval){ 0 };
}

void gamepad_register(struct elf_lib *game) {
    g_connected = (connected_fn)elf_sym(game, "Java_com_google_android_games_paddleboat_GameControllerManager_onControllerConnected");
    g_disconnected = (disconnected_fn)elf_sym(game, "Java_com_google_android_games_paddleboat_GameControllerManager_onControllerDisconnected");
    if (!g_connected || !g_disconnected) LOGW("gamepad: paddleboat callbacks not exported, no controllers");
    jni_register(MANAGER, "<init>", "*", h_nothing);
    jni_register(MANAGER, "onStart", "*", h_nothing);
    jni_register(MANAGER, "onStop", "*", h_nothing);
    jni_register(MANAGER, "setNativeReady", "*", h_ready);
    jni_register(MANAGER, "getApiLevel", "*", h_api_level);
    jni_register(MANAGER, "getDeviceNameById", "*", h_name);
    jni_register(MANAGER, "setVibration", "*", h_vibration);
    jni_register(MANAGER, "getIntegratedSensorFlags", "*", h_nothing);
    jni_register(MANAGER, "setActiveIntegratedSensors", "*", h_nothing);
    jni_register(MANAGER, "setReportMotionEvents", "*", h_nothing);
    jni_register(MANAGER, "setLight", "*", h_nothing);
    jni_register(MANAGER, "getBatteryLevel", "*", h_nothing);
    jni_register(MANAGER, "getBatteryStatus", "*", h_nothing);
}
