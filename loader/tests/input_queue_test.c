// Compile as a standalone test with clang -std=c17. No game or input device required.
#include "../src/input.c"

int g_log_level;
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
int64_t shim_fd_write(int fd, const void *buf, size_t n) {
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
    input_touch_capture_lost(); // lost capture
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
    CHECK(moves == QUEUE_LIMIT - 2 && ups == 1 && !tokens && !reserved_ups);

    // Windows can report a real pointer release outside the left edge.
    input_touch(0, 30, 80);
    input_touch(2, 5, 40);
    input_touch(1, -5, 20);
    input_touch_capture_lost(); // lost capture
    ups = 0;
    while (sh_AInputQueue_getEvent(q, &e) == 0) {
        if (e->action == 1) {
            CHECK(e->x[0] == -5 && e->y[0] == 20);
            ups++;
        }
        sh_AInputQueue_finishEvent(q, e, 1);
    }
    CHECK(ups == 1 && !tokens && !reserved_ups);

    // Never move an earlier sample across an intervening key.
    input_touch(0, 1, 2);
    input_touch(2, 3, 4);
    input_key(30, true, 0);
    for (int i = 0; i < QUEUE_LIMIT; ++i) input_key(30, true, 1);
    input_touch(2, 5, 6);
    input_key(30, false, 0);
    input_touch_capture_lost(); // lost capture
    while (sh_AInputQueue_getEvent(q, &e) == 0) {
        if (e->type == 2 && e->action == 2) CHECK(e->x[0] == 3 && e->y[0] == 4);
        if (e->type == 2 && e->action == 1) CHECK(e->x[0] == 5 && e->y[0] == 6);
        sh_AInputQueue_finishEvent(q, e, 1);
    }
    CHECK(!tokens && !reserved_ups);
}


int main(void) {
    in_queue *q = input_queue();
    InterlockedExchange(&g_queue_live, 1); // attachLooper would poll physical devices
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
    input_touch_capture_lost();  // lost capture
    CHECK(tokens == 512);
    int ups = 0;
    while (sh_AInputQueue_getEvent(q, &e) == 0) {
        if (e->action == 1) {
            CHECK(e->x[0] == 4095 && e->y[0] == 20);
            ups++;
        }
        sh_AInputQueue_finishEvent(q, e, 1);
    }
    CHECK(ups == 1 && !tokens);
    sh_AInputQueue_detachLooper(q);
    printf("Input queue: %d failed checks\n", failures);
    return failures != 0;
}
