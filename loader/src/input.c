// Android input (M4): AInputQueue / AInputEvent / AMotionEvent / AKeyEvent over events produced by the
// Win32 window (window.c). The mouse acts as one finger on a touchscreen (left button = touching),
// or as a real mouse with --mouse (docs/mouse.md); the wheel is a mouse scroll event, and the keyboard produces Android key codes.
// The engine attaches the queue to its ALooper; readiness is an eventfd (semaphore mode) that holds
// one count per pending event.
#include "common.h"
#include <windows.h>
#include <xinput.h>
#include <math.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>

#define MAX_PTRS 4
#define MOUSE 0x2002            // AINPUT_SOURCE_MOUSE
#define MOUSE_RELATIVE 0x20004  // AINPUT_SOURCE_MOUSE_RELATIVE
typedef struct in_event {
    struct in_event *next;
    int32_t type;  // AINPUT_EVENT_TYPE_KEY 1, _MOTION 2
    int32_t source, device, action, flags, meta;
    int32_t keycode, repeat;
    int32_t npointers, ids[MAX_PTRS], button_state;
    float x[MAX_PTRS], y[MAX_PTRS], vscroll, hscroll;
    float axes[19];
    bool stick_update; // occupies alignment padding
    int64_t time_ns;
} in_event;

typedef struct {
    SRWLOCK lock;
    in_event *head, *tail;
    int fd;  // eventfd: readable while events are pending
    int pending;
} in_queue;

static in_queue g_queue = { SRWLOCK_INIT, NULL, NULL, -1, 0 };
static volatile long g_queue_live;  // set once the engine attached the queue

int shim_eventfd_create(unsigned init, int flags);
int64_t shim_fd_read(int fd, void *buf, size_t n);
int64_t shim_fd_write(int fd, const void *buf, size_t n);
int android_looper_add_fd(void *looper, int fd, int ident, void *cb, void *data);
int android_looper_remove_fd(void *looper, int fd);

void *input_queue(void) {
    if (g_queue.fd < 0) g_queue.fd = shim_eventfd_create(0, 1 /* EFD_SEMAPHORE */ | 0x800 /* EFD_NONBLOCK */);
    return &g_queue;
}

static int64_t now_ns(void) {
    static int64_t freq, scale;
    LARGE_INTEGER c;
    if (!freq) {
        LARGE_INTEGER f;
        QueryPerformanceFrequency(&f);
        freq = f.QuadPart > 0 ? f.QuadPart : 1;
        scale = (1000000000LL % freq == 0) ? (1000000000LL / freq) : 0;
    }
    QueryPerformanceCounter(&c);
    int64_t q = c.QuadPart;
    if (scale) return q * scale;
    return (q / freq) * 1000000000LL + (int64_t)((double)(q % freq) * 1e9 / (double)freq);
}

// Under g_queue.lock, pending events plus reserved releases never exceed
// the limit. Leave a modifier and two taps room ahead of repeats and drags.
enum { QUEUE_LIMIT = 512, COMBO_SLOTS = 6 };
static int reserved_ups;
static bool keys_down[256]; // Android codes produced by input_keycode_from_vk

// Guarantee one neutral report per moving pad. Also keep room for separate
// axis stops ahead of scrolls and repeats, but let a second pad start when
// both can still send a combined stop.
static int extra_stops;

static bool admit_event(in_event *e, int delta, int *active_axes) {
    int available = QUEUE_LIMIT - g_queue.pending - reserved_ups;
    if (active_axes) {
        int old = *active_axes, next = delta;
        int change = (next != 0) - (old != 0);
        if (available < 1 + change) return false;
        if (old && next == old && e->stick_update && available <= extra_stops) return false;
        reserved_ups += change;
        extra_stops += next - old - change;
        *active_axes = next;
        return true;
    }
    if (e->source == 0x101) {
        if ((unsigned)e->keycode >= _countof(keys_down)) return false;
        bool *down = &keys_down[e->keycode];
        if (e->repeat && (!*down || available <= extra_stops + COMBO_SLOTS)) return false;
        if (e->action == 1 && !*down) return false;
        delta = e->action == 1 ? -1 : !*down;
        if (available < 1 + delta) return false;
        *down = !e->action;
    } else if (available < 1 + delta || (!delta && available <= extra_stops)) {
        return false;
    }
    reserved_ups += delta;
    return true;
}

// The caller owns button/contact state and advances it only on admission.
// Caller holds g_queue.lock until both the event and its wakeup are public.
static bool enqueue_locked(in_event *e, int delta, int *active_axes) {
    bool release = active_axes ? delta == 0 && *active_axes : delta < 0;
    if (!g_queue_live && !release && !(e->source == 0x101 && e->action == 1)) {
        free(e);
        return false;
    }
    e->time_ns = now_ns();
    in_event *last = g_queue.tail;
    // A mouse can report 8000 times a second: movement joins the last event while the engine has not read it, so
    // that it cannot fill the queue and push out a button release.
    if (last && e->type == 2 && last->type == 2 && e->source == last->source && e->action == last->action &&
        e->button_state == last->button_state &&
        (e->source == MOUSE_RELATIVE || (e->source == MOUSE && (e->action == 2 || e->action == 7)))) {
        bool add = e->source == MOUSE_RELATIVE;
        last->x[0] = add ? last->x[0] + e->x[0] : e->x[0];
        last->y[0] = add ? last->y[0] + e->y[0] : e->y[0];
        last->time_ns = e->time_ns;
        free(e); // the tail already owns its wakeup
        return true;
    }
    bool stick = e->stick_update && g_queue.pending >= QUEUE_LIMIT / 2 &&
                 last && last->stick_update && last->device == e->device;
    // A touch move contains all contacts. Replace only a contiguous move
    // with identical ordered IDs, keeping every finger's latest position.
    bool drag = e->source == 0x1002 && e->action == 2 &&
                g_queue.pending + reserved_ups + extra_stops >= QUEUE_LIMIT - COMBO_SLOTS &&
                last && last->source == e->source && last->action == 2 &&
                last->npointers == e->npointers && !memcmp(last->ids, e->ids, sizeof e->ids);
    if (stick || drag) {
        *last = *e; // the tail already owns its wakeup
        free(e);
        return true;
    }
    if (!admit_event(e, delta, active_axes)) {
        free(e);
        return false;
    }
    if (g_queue.tail) g_queue.tail->next = e; else g_queue.head = e;
    g_queue.tail = e;
    g_queue.pending++;
    uint64_t one = 1;
    shim_fd_write(g_queue.fd, &one, 8);
    return true;
}

static bool enqueue(in_event *e, int delta, int *active_axes) {
    AcquireSRWLockExclusive(&g_queue.lock);
    bool accepted = enqueue_locked(e, delta, active_axes);
    ReleaseSRWLockExclusive(&g_queue.lock);
    return accepted;
}

// Both a mouse drag and a scripted tap use pointer zero. Only the
// producer whose down was accepted may move or lift that contact.
static struct { int id; float x, y; bool scripted; } g_fingers[MAX_PTRS];
static int g_nfingers;

static bool touch_contact(int id, int action, float x, float y, bool scripted) {
    AcquireSRWLockExclusive(&g_queue.lock);
    int i = 0;
    while (i < g_nfingers && g_fingers[i].id != id) i++;
    if (action == 0 ? i < g_nfingers || i == MAX_PTRS
                    : i == g_nfingers || g_fingers[i].scripted != scripted) {
        ReleaseSRWLockExclusive(&g_queue.lock);
        return false;
    }
    // The window uses exactly (-1,-1) for capture loss. Other negative
    // coordinates are real pointer positions outside the captured window.
    if (action == 2) {
        g_fingers[i].x = x;
        g_fingers[i].y = y;
        // Fast path: coalesce contiguous drag move in place without heap churn.
        in_event *last = g_queue.tail;
        if (g_queue_live &&
            g_queue.pending + reserved_ups + extra_stops >= QUEUE_LIMIT - COMBO_SLOTS &&
            last && last->source == 0x1002 && last->action == 2 && last->npointers == g_nfingers) {
            bool same = true;
            for (int k = 0; k < g_nfingers; k++)
                if (last->ids[k] != g_fingers[k].id) { same = false; break; }
            if (same) {
                for (int k = 0; k < g_nfingers; k++) {
                    last->x[k] = g_fingers[k].x;
                    last->y[k] = g_fingers[k].y;
                }
                last->time_ns = now_ns();
                ReleaseSRWLockExclusive(&g_queue.lock);
                return true;
            }
        }
    }
    in_event *e = calloc(1, sizeof *e);
    if (!e) {
        ReleaseSRWLockExclusive(&g_queue.lock);
        return false;
    }
    if (action == 0) {
        g_fingers[i].id = id;
        g_fingers[i].scripted = scripted;
    }
    if (action != 2 && !(id == 0 && action == 1 && x == -1 && y == -1)) {
        g_fingers[i].x = x;
        g_fingers[i].y = y;
    }
    e->type = 2;
    e->source = 0x1002;
    e->device = 1;
    e->npointers = g_nfingers + (action == 0);
    // Android reports the departing pointer in its own up event.
    e->action = action != 2 && e->npointers > 1 ? (action + 5) | i << 8 : action;
    for (int k = 0; k < e->npointers; k++) {
        e->ids[k] = g_fingers[k].id;
        e->x[k] = g_fingers[k].x;
        e->y[k] = g_fingers[k].y;
    }
    bool accepted = enqueue_locked(e, action == 0 ? 1 : action == 1 ? -1 : 0, NULL);
    if (accepted && action == 0) g_nfingers++;
    if (accepted && action == 1) {
        g_nfingers--;
        memmove(&g_fingers[i], &g_fingers[i + 1], (g_nfingers - i) * sizeof g_fingers[0]);
    }
    ReleaseSRWLockExclusive(&g_queue.lock);
    return accepted;
}

static bool finger(int id, int action, float x, float y) {
    return touch_contact(id, action, x, y, false);
}

void input_touch(int action, float x, float y) { finger(0, action, x, y); }

// --touch-keys: keys that are fingers on the buttons of the game's touch controls (their default places, for a
// 1280x720 screen), so that one can walk, jump and shoot at the same time with a keyboard and a mouse.
bool g_touch_keys;
void window_size(int *w, int *h);
static const struct { unsigned vk; float x, y; } touch_keys[] = {
    { VK_SPACE, 1204, 457 },  // jump
    { 'E', 1060, 520 },       // fire
    { 'F', 920, 515 },        // melee
    { 'R', 1047, 658 },       // reload
    { 'Q', 1140, 250 },       // the other weapon
    { '1', 805, 517 }, { '2', 920, 620 }, { 'X', 640, 583 },  // the abilities and the super
};

bool input_touch_key(unsigned vk, bool down) {  // false: not one of these keys
    static bool walk[4];  // W A S D
    static bool stick;
    if (!g_touch_keys) return false;
    int w, h;
    window_size(&w, &h);
    float sx = w / 1280.0f, sy = h / 720.0f;
    if (vk == 'W' || vk == 'A' || vk == 'S' || vk == 'D') {
        walk[vk == 'W' ? 0 : vk == 'A' ? 1 : vk == 'S' ? 2 : 3] = down;
        float dx = (float)walk[3] - walk[1], dy = (float)walk[2] - walk[0], len = hypotf(dx, dy);
        float x = 200 * sx, y = 560 * sy;
        bool on = walk[0] || walk[1] || walk[2] || walk[3];
        if (on && !stick) stick = finger(1, 0, x, y);
        if (len > 0) x += dx / len * 105 * sx, y += dy / len * 105 * sy;
        if (on && stick) finger(1, 2, x, y);
        if (!on && stick && finger(1, 1, x, y)) stick = false;
        return true;
    }
    for (size_t i = 0; i < _countof(touch_keys); i++) {
        if (touch_keys[i].vk != vk) continue;
        finger(2 + (int)i, down ? 0 : 1, touch_keys[i].x * sx, touch_keys[i].y * sy);
        return true;
    }
    return false;
}

// --mouse: a real mouse instead of a finger. action: 2 move (button held), 7 hover, 11 button press,
// 12 button release; buttons: 1 left, 2 right, 4 middle, all held after the event. The engine ignores
// the plain down and up of a mouse.
// Like a key or a finger, an admitted press reserves the room for its release, and a release whose press
// the engine never got is not sent.
static int mouse_admitted;  // under g_queue.lock: buttons whose press is in the queue or with the engine
static int button_count(int buttons) { return (buttons & 1) + (buttons >> 1 & 1) + (buttons >> 2 & 1); }

void input_mouse(int action, float x, float y, int buttons) {
    in_event *e = calloc(1, sizeof *e);
    if (!e) return;
    e->type = 2;
    e->source = MOUSE;
    e->device = 2;
    e->action = action;
    e->npointers = 1;
    e->button_state = buttons;
    e->x[0] = x;
    e->y[0] = y;
    AcquireSRWLockExclusive(&g_queue.lock);
    int pressed = action == 11 ? buttons & 7 & ~mouse_admitted : 0;
    int released = action == 12 ? mouse_admitted & ~buttons : 0;
    if (action == 12 && !released) free(e);
    else if (enqueue_locked(e, button_count(pressed) - button_count(released), NULL))
        mouse_admitted = (mouse_admitted | pressed) & ~released;
    ReleaseSRWLockExclusive(&g_queue.lock);
}

// Movement while the game has captured the pointer (Platform.lockCursor).
void input_mouse_relative(float dx, float dy, int buttons) {
    in_event *e = calloc(1, sizeof *e);
    if (!e) return;
    e->type = 2;
    e->source = MOUSE_RELATIVE;
    e->device = 2;
    e->action = 2;
    e->npointers = 1;
    e->button_state = buttons;
    e->x[0] = dx;
    e->y[0] = dy;
    enqueue(e, 0, NULL);
}

void input_scroll(float x, float y, float vscroll) {
    in_event *e = calloc(1, sizeof *e);
    if (!e) return;
    e->type = 2;
    e->source = MOUSE;
    e->device = 2;
    e->action = 8;  // AMOTION_EVENT_ACTION_SCROLL
    e->npointers = 1;
    e->x[0] = x;
    e->y[0] = y;
    e->vscroll = vscroll;
    enqueue(e, 0, NULL);
}

void input_key(int keycode, bool down, int repeat) {
    if (!keycode) return;
    in_event *e = calloc(1, sizeof *e);
    if (!e) return;
    e->type = 1;
    e->source = 0x101;  // AINPUT_SOURCE_KEYBOARD
    e->device = 3;
    e->action = down ? 0 : 1;
    e->keycode = keycode;
    e->repeat = repeat;
    enqueue(e, 0, NULL);
}

// Windows virtual key -> Android AKEYCODE_*
int input_keycode_from_vk(unsigned vk) {
    if (vk >= 'A' && vk <= 'Z') return 29 + (int)(vk - 'A');
    if (vk >= '0' && vk <= '9') return 7 + (int)(vk - '0');
    if (vk >= VK_F1 && vk <= VK_F12) return 131 + (int)(vk - VK_F1);
    if (vk >= VK_NUMPAD0 && vk <= VK_NUMPAD9) return 144 + (int)(vk - VK_NUMPAD0);
    switch (vk) {
    case VK_ESCAPE: return 4;  // AKEYCODE_BACK: what the phone's back gesture sends
    case VK_RETURN: return 66;
    case VK_SPACE: return 62;
    case VK_BACK: return 67;  // AKEYCODE_DEL
    case VK_DELETE: return 112;  // FORWARD_DEL
    case VK_TAB: return 61;
    case VK_UP: return 19;
    case VK_DOWN: return 20;
    case VK_LEFT: return 21;
    case VK_RIGHT: return 22;
    case VK_SHIFT: case VK_LSHIFT: return 59;
    case VK_RSHIFT: return 60;
    case VK_CONTROL: case VK_LCONTROL: return 113;
    case VK_RCONTROL: return 114;
    case VK_MENU: case VK_LMENU: return 57;
    case VK_RMENU: return 58;
    case VK_HOME: return 122;
    case VK_END: return 123;
    case VK_PRIOR: return 92;
    case VK_NEXT: return 93;
    case VK_OEM_COMMA: return 55;
    case VK_OEM_PERIOD: return 56;
    case VK_OEM_MINUS: return 69;
    case VK_OEM_PLUS: return 70;
    case VK_OEM_2: return 76;  // slash
    case VK_OEM_1: return 74;  // semicolon
    case VK_OEM_7: return 75;  // apostrophe
    case VK_OEM_4: return 71;  // [
    case VK_OEM_6: return 72;  // ]
    case VK_OEM_5: return 73;  // backslash
    case VK_OEM_3: return 68;  // grave
    }
    return 0;
}

// XInput supplies state snapshots. Paddleboat handles device discovery separately.
bool gamepad_connect(int pad);
void gamepad_disconnect(int pad);
void *window_hwnd(void);
#define JOYSTICK 0x1000010

static const struct { const char *name; WORD mask; int key; } buttons[] = {
    {"A", XINPUT_GAMEPAD_A, 96}, {"B", XINPUT_GAMEPAD_B, 97},
    {"X", XINPUT_GAMEPAD_X, 99}, {"Y", XINPUT_GAMEPAD_Y, 100},
    {"LB", XINPUT_GAMEPAD_LEFT_SHOULDER, 102}, {"RB", XINPUT_GAMEPAD_RIGHT_SHOULDER, 103},
    {"L3", XINPUT_GAMEPAD_LEFT_THUMB, 106}, {"R3", XINPUT_GAMEPAD_RIGHT_THUMB, 107},
    {"START", XINPUT_GAMEPAD_START, 108}, {"BACK", XINPUT_GAMEPAD_BACK, 109},
    {"UP", XINPUT_GAMEPAD_DPAD_UP}, {"DOWN", XINPUT_GAMEPAD_DPAD_DOWN},
    {"LEFT", XINPUT_GAMEPAD_DPAD_LEFT}, {"RIGHT", XINPUT_GAMEPAD_DPAD_RIGHT},
    {"LT"}, {"RT"}
};

typedef struct {
    WORD held;
    int active_axes;
    float axes[19];
    bool connected;
    ULONGLONG next_poll, ready;
    XINPUT_VIBRATION sent;
} pad_state;

static void stick(float *x, float *y, SHORT sx, SHORT sy, int dead) {
    float len = hypotf(sx, sy);
    if (len <= dead) return;
    float scale = (fminf(len, 32767) - dead) / ((32767 - dead) * len);
    *x = sx * scale;
    *y = -sy * scale;
}

static float trigger(BYTE value) {
    int dead = XINPUT_GAMEPAD_TRIGGER_THRESHOLD;
    return value > dead ? (value - dead) / (255.0f - dead) : 0;
}

static bool full_stick(float x, float y) {
    // Normalization can round the squared radius slightly below one.
    return x * x + y * y >= 0.999999f;
}

// Only merge updates within the same direction and deflection range.
// A change to any trigger or D-pad axis is a separate event.
static bool same_stick(float x, float y, float prev_x, float prev_y) {
    return (x == prev_x || x * prev_x > 0) && (y == prev_y || y * prev_y > 0) &&
           full_stick(x, y) == full_stick(prev_x, prev_y);
}

static bool send_axes(int id, pad_state *p, const float *a, int active, bool update) {
    in_event *e = calloc(1, sizeof *e);
    if (!e) return false;
    e->type = 2;
    e->source = JOYSTICK;
    e->device = 10 + id;
    e->action = 2;
    e->npointers = 1;
    e->x[0] = a[0];
    e->y[0] = a[1];
    memcpy(e->axes, a, sizeof e->axes);
    e->stick_update = update;
    if (!enqueue(e, active, &p->active_axes)) return false;
    memcpy(p->axes, a, sizeof p->axes);
    return true;
}

static void pad_events(int id, pad_state *p, XINPUT_GAMEPAD g, bool reset) {
    WORD b = g.wButtons;
    for (size_t i = 0; i < _countof(buttons); i++) {
        WORD mask = buttons[i].mask;
        if (!buttons[i].key || !((p->held ^ b) & mask)) continue;
        in_event *e = calloc(1, sizeof *e);
        if (!e) continue;
        e->type = 1;
        e->source = 0x401;
        e->device = 10 + id;
        e->keycode = buttons[i].key;
        e->action = !(b & mask);
        // Leave rejected changes pending for the next XInput snapshot.
        if (enqueue(e, (b & mask) ? 1 : -1, NULL)) p->held ^= mask;
    }
    float a[19] = {0};
    stick(&a[0], &a[1], g.sThumbLX, g.sThumbLY, XINPUT_GAMEPAD_LEFT_THUMB_DEADZONE);
    stick(&a[11], &a[14], g.sThumbRX, g.sThumbRY, XINPUT_GAMEPAD_RIGHT_THUMB_DEADZONE);
    a[15] = !!(b & XINPUT_GAMEPAD_DPAD_RIGHT) - !!(b & XINPUT_GAMEPAD_DPAD_LEFT);
    a[16] = !!(b & XINPUT_GAMEPAD_DPAD_DOWN) - !!(b & XINPUT_GAMEPAD_DPAD_UP);
    a[17] = trigger(g.bLeftTrigger);
    a[18] = trigger(g.bRightTrigger);
    if (!reset && !memcmp(p->axes, a, sizeof a)) return;
    bool update = p->active_axes && !memcmp(a + 15, p->axes + 15, 4 * sizeof(float)) &&
                  same_stick(a[0], a[1], p->axes[0], p->axes[1]) &&
                  same_stick(a[11], a[14], p->axes[11], p->axes[14]);
    int active = update ? p->active_axes :
        !!a[0] + !!a[1] + !!a[11] + !!a[14] + !!a[15] + !!a[16] + !!a[17] + !!a[18];
    if (send_axes(id, p, a, active, update) || update || !active || !p->active_axes) return;

    // A simultaneous start may have to wait for the next snapshot.
    // Use the reserved neutral slot if every previously held axis stopped.
    for (size_t i = 0; i < _countof(a); ++i)
        if (p->axes[i] && a[i]) return;
    send_axes(id, p, (float[19]){0}, 0, false);
}

// Scripted slot zero uses the same connection delay and state differencing as hardware.
static struct { double at; size_t button; ULONGLONG until; } steps[32];
static size_t nsteps;
static double walk_from, walk_to;  // --walk
#define SCRIPTED (nsteps || walk_to > 0)
static volatile LONG script_ms = -1;

bool input_pad_add(const char *spec) {
    double at;
    char name[16], extra;
    if (nsteps == _countof(steps) || sscanf(spec, "%lf,%15s%c", &at, name, &extra) != 2 ||
        !(at >= 0 && at < 2147483)) return false;
    for (size_t i = 0; i < _countof(buttons); i++) {
        if (_stricmp(name, buttons[i].name)) continue;
        steps[nsteps].at = at;
        steps[nsteps++].button = i;
        return true;
    }
    return false;
}

// --walk FROM,TO: the left stick forward and the right one a little to the side, so the character runs in a wide circle.
bool input_walk_add(const char *spec) {
    char extra;
    return sscanf(spec, "%lf,%lf%c", &walk_from, &walk_to, &extra) == 2 && walk_from >= 0 && walk_to > walk_from;
}

static void scripted_pad(XINPUT_GAMEPAD *g, ULONGLONG now) {
    double elapsed = script_ms / 1000.0;
    if (elapsed >= walk_from && elapsed < walk_to) { g->sThumbLY = 32767; g->sThumbRX = 20000; }
    for (size_t i = 0; i < nsteps; i++) {
        if (elapsed < steps[i].at) continue;
        size_t b = steps[i].button;
        if (!steps[i].until) {
            LOGI("input: scripted pad %s", buttons[b].name);
            steps[i].until = now + 150;
        }
        if (now >= steps[i].until) continue;
        if (buttons[b].mask) g->wButtons |= buttons[b].mask;
        else if (!strcmp(buttons[b].name, "LT")) g->bLeftTrigger = 255;
        else g->bRightTrigger = 255;
    }
}

static SRWLOCK motor_lock = SRWLOCK_INIT;
static struct { WORD speed; ULONGLONG until; } motors[4][2];

void input_gamepad_rumble(int pad, int left, int right, int left_ms, int right_ms) {
    if ((unsigned)pad >= 4 || (!pad && SCRIPTED)) return;
    ULONGLONG now = GetTickCount64();
    AcquireSRWLockExclusive(&motor_lock);
    for (int i = 0; i < 2; i++) {
        int speed = i ? right : left, ms = i ? right_ms : left_ms;
        motors[pad][i].speed = min(255, max(0, speed)) * 257;
        motors[pad][i].until = now + max(0, ms);
    }
    ReleaseSRWLockExclusive(&motor_lock);
}

static void update_motors(int id, pad_state *p, ULONGLONG now, bool active,
                          DWORD (WINAPI *set)(DWORD, XINPUT_VIBRATION *)) {
    if (!set) return;
    if (!active) input_gamepad_rumble(id, 0, 0, 0, 0);
    AcquireSRWLockShared(&motor_lock);
    XINPUT_VIBRATION v = {
        active && now < motors[id][0].until ? motors[id][0].speed : 0,
        active && now < motors[id][1].until ? motors[id][1].speed : 0
    };
    ReleaseSRWLockShared(&motor_lock);
    if (memcmp(&v, &p->sent, sizeof v) && set(id, &v) == ERROR_SUCCESS) p->sent = v;
}

static DWORD WINAPI poll_pads(void *arg) {
    HMODULE dll = LoadLibraryExW(L"xinput1_4.dll", NULL, LOAD_LIBRARY_SEARCH_SYSTEM32);
    DWORD (WINAPI *get)(DWORD, XINPUT_STATE *) = dll ? (void *)GetProcAddress(dll, "XInputGetState") : NULL;
    DWORD (WINAPI *set)(DWORD, XINPUT_VIBRATION *) = dll ? (void *)GetProcAddress(dll, "XInputSetState") : NULL;
    pad_state pads[4] = {0};
    for (;;) {
        ULONGLONG now = GetTickCount64();
        bool focus = g_queue_live && window_hwnd() && GetForegroundWindow() == window_hwnd();
        for (int id = 0; id < 4; id++) {
            pad_state *p = &pads[id];
            bool fake = !id && SCRIPTED;
            if (now < p->next_poll) continue;
            XINPUT_STATE s = {0};
            if (!fake && (!get || get(id, &s) != ERROR_SUCCESS)) {
                if (p->connected) {
                    pad_events(id, p, (XINPUT_GAMEPAD){0}, true);
                    update_motors(id, p, now, false, set);
                    gamepad_disconnect(id);
                    *p = (pad_state){0};
                }
                p->next_poll = now + 1000;
                continue;
            }
            if (!p->connected) {
                if (!g_queue_live || !gamepad_connect(id)) {
                    p->next_poll = now + 250;
                    continue;
                }
                p->connected = true;
                p->ready = GetTickCount64() + 200;
            }
            if (!fake) update_motors(id, p, now, focus, set);
            if (now < p->ready) continue;
            if (focus) {
                if (fake) scripted_pad(&s.Gamepad, now);
                pad_events(id, p, s.Gamepad, false);
            } else if (p->held || p->active_axes) pad_events(id, p, (XINPUT_GAMEPAD){0}, true);
        }
        Sleep(8);
    }
}

// ---- scripted input for tests: --tap SECONDS,X,Y (repeatable) ----
typedef struct { double t; float x, y; bool done; } tap_step;
static tap_step g_taps[32];
static int g_ntaps;
void input_script_add(const char *spec) {
    if (g_ntaps < 32 && sscanf(spec, "%lf,%f,%f", &g_taps[g_ntaps].t, &g_taps[g_ntaps].x, &g_taps[g_ntaps].y) == 3) g_ntaps++;
    else LOGE("--tap: expected SECONDS,X,Y, got %s", spec);
}
void input_script_tick(double elapsed) {
    if (SCRIPTED) InterlockedExchange(&script_ms, (LONG)(elapsed * 1000));
    for (int i = 0; i < g_ntaps; i++)
        if (!g_taps[i].done && elapsed >= g_taps[i].t) {
            g_taps[i].done = true;
            if (!touch_contact(0, 0, g_taps[i].x, g_taps[i].y, true)) continue;
            LOGI("input: scripted tap at (%.0f,%.0f)", g_taps[i].x, g_taps[i].y);
            Sleep(80);
            touch_contact(0, 1, g_taps[i].x, g_taps[i].y, true);
        }
}

// ---- AInputQueue ----
static SYSV void sh_AInputQueue_attachLooper(in_queue *q, void *looper, int ident, void *cb, void *data) {
    input_queue();
    android_looper_add_fd(looper, q->fd, ident, cb, data);
    InterlockedExchange(&g_queue_live, 1);
    static LONG started;
    if (!InterlockedCompareExchange(&started, 1, 0)) {
        HANDLE thread = CreateThread(NULL, 4 << 20, poll_pads, NULL, 0, NULL);
        if (thread) CloseHandle(thread);
        else {
            InterlockedExchange(&started, 0);
            LOGE("input: cannot start XInput polling");
        }
    }
    LOGI("input: queue attached to the engine's looper (ident %d)", ident);
}
static SYSV void sh_AInputQueue_detachLooper(in_queue *q) {
    InterlockedExchange(&g_queue_live, 0);
    LOGI("input: queue detached");
}
static SYSV int32_t sh_AInputQueue_getEvent(in_queue *q, in_event **out) {
    AcquireSRWLockExclusive(&q->lock);
    in_event *e = q->head;
    if (e) {
        q->head = e->next;
        if (!q->head) q->tail = NULL;
        q->pending--;
    }
    ReleaseSRWLockExclusive(&q->lock);
    if (!e) { *out = NULL; return -11; }  // -EAGAIN
    uint64_t v;
    shim_fd_read(q->fd, &v, 8);  // semaphore: one count per event
    e->next = NULL;
    *out = e;
    return 0;
}
static SYSV int32_t sh_AInputQueue_hasEvents(in_queue *q) {
    AcquireSRWLockShared(&q->lock);
    bool ready = q->head != NULL;
    ReleaseSRWLockShared(&q->lock);
    return ready;
}
static SYSV int32_t sh_AInputQueue_preDispatchEvent(in_queue *q, in_event *e) { return 0; }  // no IME
static SYSV void sh_AInputQueue_finishEvent(in_queue *q, in_event *e, int handled) {
    static volatile long n;
    long k = InterlockedIncrement(&n);
    if (k <= 8 || (k & (k - 1)) == 0)
        LOGI("input: event #%ld %s action %d (%.0f,%.0f key %d) handled=%d", k, e->type == 1 ? "key" : "motion", e->action,
             e->x[0], e->y[0], e->keycode, handled);
    free(e);
}

// ---- AInputEvent / AKeyEvent / AMotionEvent ----
static SYSV int32_t sh_AInputEvent_getType(const in_event *e) { return e->type; }
static SYSV int32_t sh_AInputEvent_getSource(const in_event *e) { return e->source; }
static SYSV int32_t sh_AInputEvent_getDeviceId(const in_event *e) { return e->device; }
static SYSV int32_t sh_AKeyEvent_getKeyCode(const in_event *e) { return e->keycode; }
static SYSV int32_t sh_AKeyEvent_getAction(const in_event *e) { return e->action; }
static SYSV int32_t sh_AKeyEvent_getRepeatCount(const in_event *e) { return e->repeat; }
static SYSV int32_t sh_AKeyEvent_getFlags(const in_event *e) { return e->flags; }
static SYSV int32_t sh_AKeyEvent_getMetaState(const in_event *e) { return e->meta; }
static SYSV int64_t sh_AKeyEvent_getEventTime(const in_event *e) { return e->time_ns; }
static SYSV int32_t sh_AMotionEvent_getAction(const in_event *e) { return e->action; }
static SYSV int32_t sh_AMotionEvent_getFlags(const in_event *e) { return e->flags; }
static SYSV int32_t sh_AMotionEvent_getMetaState(const in_event *e) { return e->meta; }
static SYSV int32_t sh_AMotionEvent_getButtonState(const in_event *e) { return e->button_state; }
static SYSV int64_t sh_AMotionEvent_getEventTime(const in_event *e) { return e->time_ns; }
static SYSV size_t sh_AMotionEvent_getPointerCount(const in_event *e) { return (size_t)e->npointers; }
static SYSV int32_t sh_AMotionEvent_getPointerId(const in_event *e, size_t i) { return i < MAX_PTRS ? e->ids[i] : 0; }
static SYSV float sh_AMotionEvent_getX(const in_event *e, size_t i) { return i < MAX_PTRS ? e->x[i] : 0; }
static SYSV float sh_AMotionEvent_getY(const in_event *e, size_t i) { return i < MAX_PTRS ? e->y[i] : 0; }
static SYSV float sh_AMotionEvent_getRawX(const in_event *e, size_t i) { return i < MAX_PTRS ? e->x[i] : 0; }
static SYSV float sh_AMotionEvent_getRawY(const in_event *e, size_t i) { return i < MAX_PTRS ? e->y[i] : 0; }
static SYSV float sh_AMotionEvent_getPressure(const in_event *e, size_t i) { return 1.0f; }
static SYSV float sh_AMotionEvent_getSize(const in_event *e, size_t i) { return 0.1f; }
static SYSV float sh_AMotionEvent_getAxisValue(const in_event *e, int32_t axis, size_t i) {
    if (e->source == JOYSTICK) return !i && (unsigned)axis < 19 ? e->axes[axis] : 0;
    switch (axis) {
    case 0: return i < MAX_PTRS ? e->x[i] : 0;  // AXIS_X
    case 1: return i < MAX_PTRS ? e->y[i] : 0;  // AXIS_Y
    case 2: return 1.0f;  // AXIS_PRESSURE
    case 27: return e->source == MOUSE_RELATIVE && !i ? e->x[0] : 0;  // AXIS_RELATIVE_X
    case 28: return e->source == MOUSE_RELATIVE && !i ? e->y[0] : 0;  // AXIS_RELATIVE_Y
    case 9: return e->vscroll;  // AXIS_VSCROLL
    case 10: return e->hscroll;  // AXIS_HSCROLL
    }
    return 0;
}

const shim_entry shims_input[] = {
    SHIM(AInputQueue_attachLooper), SHIM(AInputQueue_detachLooper), SHIM(AInputQueue_getEvent),
    SHIM(AInputQueue_hasEvents), SHIM(AInputQueue_preDispatchEvent), SHIM(AInputQueue_finishEvent),
    SHIM(AInputEvent_getType), SHIM(AInputEvent_getSource), SHIM(AInputEvent_getDeviceId),
    SHIM(AKeyEvent_getKeyCode), SHIM(AKeyEvent_getAction), SHIM(AKeyEvent_getRepeatCount), SHIM(AKeyEvent_getFlags),
    SHIM(AKeyEvent_getMetaState), SHIM(AKeyEvent_getEventTime),
    SHIM(AMotionEvent_getAction), SHIM(AMotionEvent_getFlags), SHIM(AMotionEvent_getMetaState),
    SHIM(AMotionEvent_getButtonState), SHIM(AMotionEvent_getEventTime), SHIM(AMotionEvent_getPointerCount),
    SHIM(AMotionEvent_getPointerId), SHIM(AMotionEvent_getX), SHIM(AMotionEvent_getY), SHIM(AMotionEvent_getRawX),
    SHIM(AMotionEvent_getRawY), SHIM(AMotionEvent_getPressure), SHIM(AMotionEvent_getSize),
    SHIM(AMotionEvent_getAxisValue),
    { 0 }
};
