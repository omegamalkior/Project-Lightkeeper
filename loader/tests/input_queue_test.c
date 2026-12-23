// Offline only. From loader/tests with Clang on Windows:
// clang -std=c17 -D_CRT_SECURE_NO_WARNINGS input_queue_test.c -luser32 -o input_queue_test.exe
#include <windows.h>
static void simulated_delay(DWORD ms);
#define Sleep simulated_delay
#include "../src/input.c"
#undef Sleep

int g_log_level;
void window_size(int *w, int *h) { *w = 1280; *h = 720; }
bool gamepad_connect(int id) { (void)id; abort(); }
void gamepad_disconnect(int id) { (void)id; abort(); }
void *window_hwnd(void) { abort(); }
void log_msg(int level, const char *tag, const char *fmt, ...) { (void)level; (void)tag; (void)fmt; }
int android_looper_add_fd(void *loop, int fd, int id, void *cb, void *data) {
    (void)loop; (void)fd; (void)id; (void)cb; (void)data;
    return 1;
}

// Model the queue's eventfd semaphore. A dropped event must not post a token.
static int tokens, failures;
#define CHECK(expr) do { if (!(expr)) { fprintf(stderr, "line %d: %s\n", __LINE__, #expr); failures++; } } while (0)
int shim_eventfd_create(unsigned init, int flags) { (void)flags; tokens = (int)init; return 7; }
// Peek from another thread at the point immediately before a wakeup.
// A reader must never see more queued entries than posted wakeups here.
static bool observe_publish;
static DWORD WINAPI peek_queue(void *unused) {
    (void)unused;
    if (!TryAcquireSRWLockShared(&g_queue.lock)) return 0;
    bool early = g_queue.pending > tokens;
    ReleaseSRWLockShared(&g_queue.lock);
    return early;
}

int64_t shim_fd_write(int fd, const void *buf, size_t n) {
    if (observe_publish) {
        HANDLE reader = CreateThread(NULL, 0, peek_queue, NULL, 0, NULL);
        CHECK(reader != NULL);
        if (reader) {
            DWORD early = 1;
            CHECK(WaitForSingleObject(reader, INFINITE) == WAIT_OBJECT_0);
            CHECK(GetExitCodeThread(reader, &early) && !early);
            CloseHandle(reader);
        }
    }
    CHECK(fd == 7 && n == 8 && *(const uint64_t *)buf == 1);
    tokens++;
    return 8;
}
int64_t shim_fd_read(int fd, void *buf, size_t n) {
    CHECK(fd == 7 && n == 8 && tokens > 0);
    tokens--;
    *(uint64_t *)buf = 1;
    return 8;
}

// Run an opposing producer at the exact point a scripted tap is held.
// The real polling thread is never started.
static int tap_waits, tap_interference;
static void simulated_delay(DWORD ms) {
    CHECK(ms == 80);
    tap_waits++;
    if (!tap_interference) return;
    input_touch(0, 11, 21);
    input_touch(2, 23, 33);
    if (tap_interference == 1) input_touch(1, 41, 51);
    else input_touch(1, -1, -1);
}

static void check_tap_ownership(in_queue *q) {
    // A rejected tap must not move or release a drag, even when its
    // original press has already reached the reader.
    in_event *e;
    input_touch(0, 11, 21);
    if (sh_AInputQueue_getEvent(q, &e) != 0) { CHECK(false); return; }
    CHECK(e->action == 0 && e->ids[0] == 0);
    sh_AInputQueue_finishEvent(q, e, 1);
    input_script_add("0,101,201");
    input_script_tick(0);
    CHECK(!tokens && !tap_waits);
    input_touch(2, 35, 45);
    input_touch(1, 41, 51);
    int n = 0;
    while (sh_AInputQueue_getEvent(q, &e) == 0) {
        CHECK(e->npointers == 1 && e->ids[0] == 0);
        CHECK(e->action == (n ? 1 : 2));
        CHECK(e->x[0] == (n ? 41 : 35) && e->y[0] == (n ? 51 : 45));
        sh_AInputQueue_finishEvent(q, e, 1);
        n++;
    }
    CHECK(n == 2 && !tokens && !g_nfingers && !reserved_ups);

    // Normal tap, a rejected mouse drag, and simulated capture loss.
    for (tap_interference = 0; tap_interference < 3; tap_interference++) {
        tap_waits = 0;
        input_script_add("1,101,201");
        input_script_tick(1);
        input_script_tick(1); // a completed step must not repeat
        n = 0;
        while (sh_AInputQueue_getEvent(q, &e) == 0) {
            CHECK(e->npointers == 1 && e->ids[0] == 0 && e->action == n);
            CHECK(e->x[0] == 101 && e->y[0] == 201);
            sh_AInputQueue_finishEvent(q, e, 1);
            n++;
        }
        CHECK(n == 2 && tap_waits == 1);
        CHECK(!tokens && !g_nfingers && !reserved_ups);
    }
    tap_interference = 0;
}

static void drain(in_queue *q, int expected) {
    int held = 0, presses = 0, releases = 0;
    in_event *e;
    CHECK(tokens <= 512);
    while (sh_AInputQueue_getEvent(q, &e) == 0) {
        bool key = sh_AInputEvent_getType(e) == 1;
        int action = key ? sh_AKeyEvent_getAction(e) : sh_AMotionEvent_getAction(e);
        int code = key ? sh_AKeyEvent_getKeyCode(e) : 0;
        CHECK(!key || code == 30 || code == 31);
        int bit = !key ? 1 : code == 30 ? 2 : 4;
        if (action == 0 && !(key && sh_AKeyEvent_getRepeatCount(e))) {
            CHECK(!(held & bit));
            held |= bit;
            presses++;
        } else {
            CHECK(held & bit);
            if (action == 1) {
                held &= ~bit;
                releases++;
            }
        }
        sh_AInputQueue_finishEvent(q, e, 1);
    }
    CHECK(!tokens && !sh_AInputQueue_hasEvents(q));
    CHECK(!held && presses == expected && releases == expected);
}

// Exercise the real snapshot producer, never the device polling thread.
static void check_pads(in_queue *q) {
    pad_state pads[2] = {0};
    XINPUT_GAMEPAD held = {.wButtons = XINPUT_GAMEPAD_A, .sThumbLY = 32767, .bRightTrigger = 255};
    XINPUT_GAMEPAD zero = {0};
    in_event *e;
    for (int id = 0; id < 2; ++id) pad_events(id, &pads[id], held, false);
    CHECK(tokens == 4);
    // Consume the presses first. Both controllers still need room to stop.
    while (sh_AInputQueue_getEvent(q, &e) == 0) {
        if (e->type == 1) CHECK(e->keycode == 96 && e->action == 0);
        else CHECK(e->axes[1] == -1 && e->axes[18] == 1);
        sh_AInputQueue_finishEvent(q, e, 1);
    }
    for (int i = 0; i < 900; ++i) input_scroll(0, 0, 1);
    pad_events(0, &pads[0], zero, false);
    pad_events(1, &pads[1], zero, true); // focus loss or disconnect
    CHECK(tokens == 510); // Two pairs of axes stopped in two snapshots.
    int ups[2] = {0}, stops[2] = {0};
    while (sh_AInputQueue_getEvent(q, &e) == 0) {
        int id = e->device - 10;
        if (id == 0 || id == 1) {
            if (e->type == 1 && e->keycode == 96 && e->action == 1) ups[id]++;
            if (e->source == JOYSTICK && !e->axes[1] && !e->axes[18]) stops[id]++;
        }
        sh_AInputQueue_finishEvent(q, e, 1);
    }
    CHECK(ups[0] == 1 && ups[1] == 1);
    CHECK(stops[0] == 1 && stops[1] == 1);
    CHECK(!tokens && !reserved_ups);

    // A full queue cannot accept a new press. Retry the identical sample later.
    for (int i = 0; i < 512; ++i) input_scroll(0, 0, 1);
    pad_events(0, &pads[0], held, false);
    while (sh_AInputQueue_getEvent(q, &e) == 0) sh_AInputQueue_finishEvent(q, e, 1);
    pad_events(0, &pads[0], held, false);
    CHECK(tokens == 2);
    pad_events(0, &pads[0], zero, false);
    pad_events(0, &pads[0], zero, false);
    CHECK(tokens == 4);
    while (sh_AInputQueue_getEvent(q, &e) == 0) sh_AInputQueue_finishEvent(q, e, 1);
    CHECK(!tokens && !reserved_ups);

    // Keep the previous accepted axes when a change is rejected, then retry.
    XINPUT_GAMEPAD turn = {.sThumbRX = 32767};
    XINPUT_GAMEPAD half_turn = {.wButtons = XINPUT_GAMEPAD_A, .sThumbRX = 18000};
    pad_events(0, &pads[0], half_turn, false);
    for (int i = 0; i < 900; ++i) input_scroll(0, 0, 1);
    pad_events(0, &pads[0], turn, false); // release A, but no room for motion
    CHECK(tokens == 511 && reserved_ups == 1);
    while (sh_AInputQueue_getEvent(q, &e) == 0) sh_AInputQueue_finishEvent(q, e, 1);
    pad_events(0, &pads[0], turn, false);
    CHECK(tokens == 1);
    if (sh_AInputQueue_getEvent(q, &e) == 0) {
        CHECK(e->axes[11] == 1 && !e->axes[1] && !e->axes[18]);
        sh_AInputQueue_finishEvent(q, e, 1);
    }
    sh_AInputQueue_detachLooper(q);
    pad_events(0, &pads[0], zero, true);
    InterlockedExchange(&g_queue_live, 1);
    CHECK(tokens == 1 && !reserved_ups);
    if (sh_AInputQueue_getEvent(q, &e) == 0) {
        CHECK(e->source == JOYSTICK && !e->axes[11]);
        sh_AInputQueue_finishEvent(q, e, 1);
    }
    CHECK(!tokens && !reserved_ups);
}

// A short stop followed by the same deflection must survive a full queue.
// Exercise the individual axes while a second control stays active.
static void check_partial_stops(in_queue *q) {
    XINPUT_GAMEPAD samples[] = {
        {.sThumbLX = 32767, .bRightTrigger = 255}, // release throttle while steering
        {.sThumbLY = 32767, .sThumbRX = 32767},   // stop while turning
        {.sThumbLY = 32767, .sThumbRY = 32767},   // center camera while walking
        {.bLeftTrigger = 255, .bRightTrigger = 255},
        {.sThumbLX = 32767, .sThumbLY = 32767}
    };
    XINPUT_GAMEPAD remaining[] = {
        {.sThumbLX = 32767}, {.sThumbRX = 32767}, {.sThumbLY = 32767},
        {.bRightTrigger = 255}, {.sThumbLY = 32767}
    };
    const int released[] = {18, 1, 14, 17, 0}, kept[] = {0, 11, 1, 18, 1};
    for (size_t i = 0; i < _countof(samples); ++i) {
        pad_state pad = {0};
        in_event *e;
        pad_events(0, &pad, samples[i], false);
        while (sh_AInputQueue_getEvent(q, &e) == 0) sh_AInputQueue_finishEvent(q, e, 1);
        for (int j = 0; j < 900; ++j) input_scroll(0, 0, 1);
        pad_events(0, &pad, remaining[i], false);
        pad_events(0, &pad, samples[i], false);
        int stops = 0;
        while (sh_AInputQueue_getEvent(q, &e) == 0) {
            if (e->source == JOYSTICK && !e->axes[released[i]] && e->axes[kept[i]]) stops++;
            sh_AInputQueue_finishEvent(q, e, 1);
        }
        CHECK(stops == 1);
        pad_events(0, &pad, samples[i], false);
        CHECK(tokens == 1);
        pad_events(0, &pad, (XINPUT_GAMEPAD){0}, false);
        while (sh_AInputQueue_getEvent(q, &e) == 0) sh_AInputQueue_finishEvent(q, e, 1);
        CHECK(!tokens && !reserved_ups);
    }
}

// A new camera deflection must not consume the only slot for stopping movement.
static void check_axis_swap(in_queue *q) {
    pad_state pad = {0};
    XINPUT_GAMEPAD look = {.sThumbRX = 32767};
    pad_events(0, &pad, (XINPUT_GAMEPAD){.sThumbLY = 32767}, false);
    for (int i = 0; i < 900; ++i) input_scroll(0, 0, 1);
    pad_events(0, &pad, look, false);
    CHECK(tokens == 512 && !reserved_ups);
    in_event *e;
    int motions = 0;
    while (sh_AInputQueue_getEvent(q, &e) == 0) {
        if (e->source == JOYSTICK) {
            CHECK(e->axes[1] == (motions ? 0 : -1) && !e->axes[11]);
            motions++;
        }
        sh_AInputQueue_finishEvent(q, e, 1);
    }
    CHECK(motions == 2);
    pad_events(0, &pad, look, false);
    CHECK(tokens == 1 && pad.axes[11] == 1);
    pad_events(0, &pad, (XINPUT_GAMEPAD){0}, false);
    while (sh_AInputQueue_getEvent(q, &e) == 0) sh_AInputQueue_finishEvent(q, e, 1);
    CHECK(!tokens && !reserved_ups);
}

static void check_ranges(void) {
    const int dead[] = {XINPUT_GAMEPAD_LEFT_THUMB_DEADZONE, XINPUT_GAMEPAD_RIGHT_THUMB_DEADZONE};
    for (size_t i = 0; i < _countof(dead); i++) {
        float prev = 0;
        for (int n = 0; n <= 32767; n++) {
            float x = 0, y = 0;
            stick(&x, &y, n, 0, dead[i]);
            CHECK(x >= prev && x <= 1.000001f && !y);
            CHECK((x == 0) == (n <= dead[i]));
            prev = x;
        }
        float x = 0, y = 0;
        stick(&x, &y, -32768, 32767, dead[i]);
        CHECK(x < 0 && y < 0 && fabsf(hypotf(x, y) - 1) < 0.00001f);
    }
    for (int n = 0; n < 256; ++n) {
        CHECK((trigger(n) == 0) == (n <= XINPUT_GAMEPAD_TRIGGER_THRESHOLD));
        CHECK(trigger(n) <= 1 && (!n || trigger(n) >= trigger(n - 1)));
    }
    CHECK(trigger(255) == 1);
}

// Drag through two targets, then release. The last move must still reach
// the reader when a long gesture fills the queue and capture is lost.
static void check_drag(in_queue *q) {
    in_event *e;
    input_touch(0, 30, 900);
    for (int y = 899; y >= 100; --y) input_touch(2, 30, y);
    input_touch(1, -1, -1); // lost capture
    int last = -1, moves = 0, ups = 0;
    while (sh_AInputQueue_getEvent(q, &e) == 0) {
        if (e->action == 2) {
            CHECK(!moves || e->y[0] < last);
            last = (int)e->y[0];
            moves++;
        } else if (e->action == 1) {
            CHECK(e->y[0] == 100 && last == 100);
            ups++;
        }
        sh_AInputQueue_finishEvent(q, e, 1);
    }
    CHECK(moves == QUEUE_LIMIT - COMBO_SLOTS - 2 && ups == 1 && !tokens && !reserved_ups);

    // Windows can report a real pointer release outside the left edge.
    observe_publish = true;
    input_touch(0, 30, 80);
    input_touch(2, 5, 40);
    input_touch(1, -5, 20);
    observe_publish = false;
    input_touch(1, -1, -1); // lost capture
    ups = 0;
    while (sh_AInputQueue_getEvent(q, &e) == 0) {
        if (e->action == 1) {
            CHECK(e->x[0] == -5 && e->y[0] == 20);
            ups++;
        }
        sh_AInputQueue_finishEvent(q, e, 1);
    }
    CHECK(ups == 1 && !tokens && !reserved_ups);

    // Fill with scroll events (repeats now yield space for taps).
    // Never move an earlier sample across an intervening key.
    input_touch(0, 1, 2);
    input_touch(2, 3, 4);
    input_key(30, true, 0);
    for (int i = 0; i < QUEUE_LIMIT; ++i) input_scroll(0, 0, 1);
    input_touch(2, 5, 6);
    input_key(30, false, 0);
    input_touch(1, -1, -1); // lost capture
    while (sh_AInputQueue_getEvent(q, &e) == 0) {
        if (e->type == 2 && e->action == 2) CHECK(e->x[0] == 3 && e->y[0] == 4);
        if (e->type == 2 && e->action == 1) CHECK(e->x[0] == 5 && e->y[0] == 6);
        sh_AInputQueue_finishEvent(q, e, 1);
    }
    CHECK(!tokens && !reserved_ups);
}

// A stalled reader can receive hundreds of stick changes before it drains.
// Keep turns and a held button visible while the throttle stays depressed.
static void check_steering(in_queue *q) {
    pad_state pad = {0};
    XINPUT_GAMEPAD g = {.bRightTrigger = 255};
    in_event *e;
    for (int i = 0; i < 800; ++i) {
        g.sThumbLX = 12000 + i * 20;
        pad_events(0, &pad, g, false);
    }
    float last = pad.axes[0];
    g.sThumbLX = -24000;
    pad_events(0, &pad, g, false);
    g.wButtons = XINPUT_GAMEPAD_B; // synthetic hold, independent of game bindings
    for (int i = 0; i < 100; ++i) pad_events(0, &pad, g, false);
    g.wButtons = 0;
    pad_events(0, &pad, g, false);
    g.bRightTrigger = 0;
    g.bLeftTrigger = 220;
    pad_events(0, &pad, g, false);
    pad_events(0, &pad, (XINPUT_GAMEPAD){0}, false);
    int down = 0, up = 0, turns = 0, swap = 0;
    bool centered = false;
    float before = 0;
    CHECK(tokens <= QUEUE_LIMIT && !reserved_ups);
    while (sh_AInputQueue_getEvent(q, &e) == 0) {
        if (e->type == 1) {
            CHECK(e->keycode == 97 && turns == 1);
            if (e->action == 0) down++;
            else if (e->action == 1 && down == 1) up++;
        } else {
            CHECK(e->source == JOYSTICK && e->axes[0] == e->x[0]);
            if (e->axes[0] > 0) before = e->axes[0];
            if (e->axes[0] < 0 && e->axes[18] == 1) turns++;
            if (e->axes[0] < 0 && !e->axes[18] && e->axes[17] > 0) swap++;
            centered = !e->axes[0] && !e->axes[17] && !e->axes[18];
        }
        sh_AInputQueue_finishEvent(q, e, 1);
    }
    CHECK(before == last && before > 0.8f);
    CHECK(turns == 1);
    CHECK(down == 1 && up == 1);
    CHECK(swap == 1);
    CHECK(centered && !tokens && !reserved_ups);
}

// Preserve device boundaries, sign changes, max travel and trigger changes.
// Only the last two same-direction updates may share a queue entry.
static void check_steering_boundaries(in_queue *q) {
    pad_state pads[2] = {0};
    for (int i = 0; i < QUEUE_LIMIT / 2; ++i) input_scroll(0, 0, 1);
    int base = tokens;
    XINPUT_GAMEPAD g = {.sThumbLX = 15000};
    for (int id = 0; id < 2; ++id) pad_events(id, &pads[id], g, false);
    g.sThumbLX = 17000;
    for (int id = 0; id < 2; ++id) pad_events(id, &pads[id], g, false);
    CHECK(tokens == base + 4);
    g.sThumbLX = 32767;
    pad_events(1, &pads[1], g, false);
    g.sThumbLX = 26000;
    pad_events(1, &pads[1], g, false);
    g.sThumbLX = -20000;
    pad_events(1, &pads[1], g, false);
    g.bRightTrigger = 128;
    pad_events(1, &pads[1], g, false);
    g.bRightTrigger = 160;
    pad_events(1, &pads[1], g, false);
    CHECK(tokens == base + 9);
    g.sThumbLX = -18000;
    pad_events(1, &pads[1], g, false);
    g.sThumbLX = -16000;
    pad_events(1, &pads[1], g, false);
    CHECK(tokens == base + 10);
    for (int id = 0; id < 2; ++id) pad_events(id, &pads[id], (XINPUT_GAMEPAD){0}, false);
    in_event *e;
    while (sh_AInputQueue_getEvent(q, &e) == 0) sh_AInputQueue_finishEvent(q, e, 1);
    CHECK(!tokens && !reserved_ups);

    // Diagonal full travel is a radial boundary even if neither axis is 1.
    for (int i = 0; i < QUEUE_LIMIT / 2; ++i) input_scroll(0, 0, 1);
    const SHORT diagonal[] = {12000, 16000, 26000, 16000, 12000};
    for (size_t i = 0; i < _countof(diagonal); ++i) {
        g = (XINPUT_GAMEPAD){.sThumbLX = diagonal[i], .sThumbLY = diagonal[i]};
        pad_events(0, &pads[0], g, false);
    }
    pad_events(0, &pads[0], (XINPUT_GAMEPAD){0}, false);
    int peaks = 0;
    while (sh_AInputQueue_getEvent(q, &e) == 0) {
        if (e->source == JOYSTICK && hypotf(e->axes[0], e->axes[1]) > 0.99999f) peaks++;
        sh_AInputQueue_finishEvent(q, e, 1);
    }
    CHECK(peaks == 1 && !tokens && !reserved_ups);

    // A short, healthy queue must retain every steering sample.
    for (int i = 0; i < 32; ++i) {
        g = (XINPUT_GAMEPAD){.sThumbLX = 15000 + i};
        pad_events(0, &pads[0], g, false);
    }
    pad_events(0, &pads[0], (XINPUT_GAMEPAD){0}, false);
    CHECK(tokens == 33);
    while (sh_AInputQueue_getEvent(q, &e) == 0) sh_AInputQueue_finishEvent(q, e, 1);
    CHECK(!tokens && !reserved_ups);
}

// A held direction or long virtual-stick drag must leave room for sprint
// and two discrete button taps, including when the hold was consumed already.
static void check_movement_combo(in_queue *q, bool drag, bool consumed) {
    in_event *e;
    if (drag) input_touch(0, 30, 900);
    else input_key(51, true, 0);
    if (consumed) {
        if (sh_AInputQueue_getEvent(q, &e) != 0) { CHECK(false); return; }
        sh_AInputQueue_finishEvent(q, e, 1);
    }
    for (int i = 0; i < 1024; ++i) {
        if (drag) input_touch(2, 30, 900 - i * 0.5f);
        else input_key(51, true, 1);
    }
    input_key(59, true, 0);
    for (int i = 0; i < 2; ++i) {
        input_key(62, true, 0);
        input_key(62, false, 0);
    }
    input_key(59, false, 0);
    if (drag) input_touch(1, -1, -1);
    else input_key(51, false, 0);
    const int expected[] = {59, 62, -62, 62, -62, -59};
    size_t count = 0;
    int releases = 0;
    CHECK(tokens <= QUEUE_LIMIT && !reserved_ups);
    while (sh_AInputQueue_getEvent(q, &e) == 0) {
        if (e->type == 1 && e->keycode != 51) {
            int code = e->action ? -e->keycode : e->keycode;
            CHECK(count < _countof(expected) && expected[count] == code);
            count++;
        } else if (e->action == 1) {
            if (drag) CHECK(e->y[0] == 388.5f);
            releases++;
        }
        sh_AInputQueue_finishEvent(q, e, 1);
    }
    CHECK(count == _countof(expected));
    CHECK(releases == 1 && !tokens);
}

// PC controls regression: movement and touch may end in either order.
static void check_mixed_releases(in_queue *q) {
    for (int touch_first = 0; touch_first < 2; ++touch_first) {
        input_key(51, true, 0);
        input_touch(0, 1, 2);
        for (int i = 0; i < 511; ++i) input_touch(2, i, 20);
        if (touch_first) input_touch(1, 510, 20);
        input_key(51, false, 0);
        if (!touch_first) input_touch(1, 510, 20);
        CHECK(tokens <= 512);
        int downs = 0, ups = 0;
        in_event *e;
        while (sh_AInputQueue_getEvent(q, &e) == 0) {
            if (e->action == 0) downs++;
            if (e->action == 1) {
                int touch = e->type == 2;
                CHECK(touch == (ups == 0 ? touch_first : !touch_first));
                CHECK(touch ? e->x[0] == 510 && e->y[0] == 20 : e->keycode == 51);
                ups++;
            }
            sh_AInputQueue_finishEvent(q, e, 1);
        }
        CHECK(downs == 2 && ups == 2 && !tokens && !sh_AInputQueue_hasEvents(q));
    }
}

// There is room for exactly one press, motion, release and stop per pad.
// Extra axes in the same snapshot must not crowd out another controller.
static void check_shared_capacity(in_queue *q) {
    for (int n = 1; n <= 4; n++) {
        pad_state pads[4] = {0};
        XINPUT_GAMEPAD g = {.wButtons = XINPUT_GAMEPAD_A, .sThumbLX = 24000,
                            .sThumbLY = 24000, .bRightTrigger = 255};
        for (int j = 0; j < QUEUE_LIMIT - 4 * n; ++j) input_scroll(0, 0, 1);
        for (int id = 0; id < n; ++id) pad_events(id, &pads[id], g, false);
        for (int id = n - 1; id >= 0; --id) pad_events(id, &pads[id], (XINPUT_GAMEPAD){0}, false);
        CHECK(tokens == QUEUE_LIMIT && !reserved_ups && !extra_stops);
        in_event *e;
        int step[4] = {0};
        while (sh_AInputQueue_getEvent(q, &e) == 0) {
            if (e->source != 0x2002) {
                int id = e->device - 10;
                CHECK(id >= 0 && id < n);
                if (id >= 0 && id < n) {
                    switch (step[id]++) {
                    case 0: CHECK(e->keycode == 96 && !e->action); break;
                    case 1: CHECK(e->axes[0] > 0 && e->axes[1] < 0 && e->axes[18] == 1); break;
                    case 2: CHECK(e->keycode == 96 && e->action == 1); break;
                    case 3: CHECK(e->source == JOYSTICK && !e->axes[0] && !e->axes[1] && !e->axes[18]); break;
                    default: CHECK(false);
                    }
                }
            }
            sh_AInputQueue_finishEvent(q, e, 1);
        }
        for (int id = 0; id < n; ++id) CHECK(step[id] == 4);
    }
}

// Use the actual keyboard touch mapping. Check complete multi-pointer
// snapshots in both release orders, including after a stalled drag.
static void check_touch_keys(in_queue *q) {
    g_touch_keys = true;
    for (int mouse_first = 0; mouse_first <= 1; mouse_first++) {
        CHECK(input_touch_key('W', true));
        CHECK(input_touch_key('D', true));
        input_touch(0, 40, 50);
        CHECK(input_touch_key(VK_SPACE, true));
        for (int i = 0; i < 800; i++) input_touch(2, 100 + i, 60);
        CHECK(input_touch_key('W', false));
        if (mouse_first) input_touch(1, 80, 65);
        CHECK(input_touch_key(VK_SPACE, false));
        if (!mouse_first) input_touch(1, 80, 65);
        CHECK(input_touch_key('D', false));
        const int ids[] = {1, 0, 2, mouse_first ? 0 : 2, mouse_first ? 2 : 0, 1};
        const int actions[] = {0, 5, 5, 6, 6, 1};
        int edges = 0;
        bool final_move = false;
        in_event *e;
        while (sh_AInputQueue_getEvent(q, &e) == 0) {
            int index = e->action >> 8, action = e->action & 255;
            if (action != 2) {
                CHECK(edges < 6 && action == actions[edges] && index < e->npointers &&
                      e->ids[index] == ids[edges]);
                edges++;
            } else if (edges == 3) {
                CHECK(e->npointers == 3 && e->ids[0] == 1 && e->ids[1] == 0 && e->ids[2] == 2);
                CHECK(e->x[2] == 1204 && e->y[2] == 457);
                final_move = e->x[0] == 305 && e->y[0] == 560 && e->x[1] == 899 && e->y[1] == 60;
            }
            sh_AInputQueue_finishEvent(q, e, 1);
        }
        CHECK(edges == 6 && final_move && !tokens && !reserved_ups && !g_nfingers);
    }

    // A rejected contact must not appear later as an unannounced finger.
    for (int i = 0; i < QUEUE_LIMIT; ++i) input_scroll(0, 0, 1);
    input_touch_key('W', true);
    input_touch_key(VK_SPACE, true);
    CHECK(!g_nfingers);
    in_event *e;
    while (sh_AInputQueue_getEvent(q, &e) == 0) sh_AInputQueue_finishEvent(q, e, 1);
    input_touch_key(VK_SPACE, false);
    input_touch_key('W', true);
    input_touch_key('W', false);
    CHECK(tokens == 3);
    while (sh_AInputQueue_getEvent(q, &e) == 0) {
        CHECK(e->npointers == 1 && e->ids[0] == 1);
        sh_AInputQueue_finishEvent(q, e, 1);
    }
    CHECK(!tokens && !g_nfingers && !reserved_ups);
    g_touch_keys = false;
}

int main(void) {
    in_queue *q = input_queue();
    InterlockedExchange(&g_queue_live, 1); // attachLooper would poll physical devices
    for (int drag = 0; drag < 2; ++drag) {
        check_movement_combo(q, drag, false);
        check_movement_combo(q, drag, true);
    }
    check_tap_ownership(q);
    check_shared_capacity(q);
    check_touch_keys(q);
    check_mixed_releases(q);
    check_steering(q);
    check_steering_boundaries(q);
    check_drag(q);
    check_partial_stops(q);
    check_axis_swap(q);
    check_ranges();
    check_pads(q);
    const int loads[] = {0, 510, 511, 512, 4096};
    for (int key = 0; key < 2; ++key) {
        for (size_t i = 0; i < sizeof loads / sizeof loads[0]; ++i) {
            if (key) input_key(30, true, 0);
            else input_touch(0, 1, 2);
            for (int j = 0; j < loads[i]; ++j) {
                if (key) input_key(30, true, 1);
                else input_touch(2, j, 20);
            }
            if (key) input_key(30, false, 0);
            else input_touch(1, 100, 200);
            drain(q, 1);
        }
    }
    input_key(30, true, 0);
    input_touch(0, 1, 2);
    input_key(31, true, 0);
    for (int i = 0; i < 4096; ++i) input_touch(2, i, 20);
    input_key(31, false, 0);
    input_touch(1, 100, 200);
    input_key(30, false, 0);
    drain(q, 3);

    // With a single slot left a new press cannot be paired. A rejected
    // press must not leave a repeat, motion or orphaned release behind.
    for (int i = 0; i < 254; ++i) {
        input_touch(0, 2, 3);
        if (i == 0) input_touch(2, 3, 4);
        input_touch(1, 2, 3);
    }
    input_key(30, true, 0);
    input_key(31, true, 0);
    input_touch(0, 1, 2);
    input_key(30, false, 0);
    drain(q, 255);
    input_key(31, true, 1);
    input_key(31, false, 0);
    input_touch(2, 1, 2);
    input_touch(1, 1, 2);
    drain(q, 0);

    // The press may already have been consumed when the reader stalls.
    input_touch(0, 1, 2);
    in_event *e;
    if (sh_AInputQueue_getEvent(q, &e) != 0) return 1;
    CHECK(e->action == 0);
    sh_AInputQueue_finishEvent(q, e, 1);
    for (int i = 0; i < 4096; ++i) input_touch(2, i, 20);
    input_touch(1, -1, -1);  // lost capture
    CHECK(tokens == QUEUE_LIMIT - COMBO_SLOTS);
    int ups = 0;
    while (sh_AInputQueue_getEvent(q, &e) == 0) {
        if (e->action == 1) {
            CHECK(e->x[0] == 4095 && e->y[0] == 20);
            ups++;
        }
        sh_AInputQueue_finishEvent(q, e, 1);
    }
    CHECK(ups == 1 && !tokens);
    CHECK(!extra_stops && !reserved_ups && !g_nfingers && !q->pending && !q->tail);
    for (size_t i = 0; i < _countof(keys_down); i++) CHECK(!keys_down[i]);
    sh_AInputQueue_detachLooper(q);
    printf("Input queue: %d failed checks\n", failures);
    return failures != 0;
}
