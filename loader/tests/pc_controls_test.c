// Offline controls regression. Compile this file alone with clang, user32 and gdi32.
// Direct calls only. No real HWND, ALooper attachment or device polling. -A
#include "../src/input.c"
#include <windowsx.h>

int g_log_level;
volatile LONG g_vk_capture_now, g_frame_generation_pause;
void render_upscale_change(void) {}
static int failures, tokens;
#define CHECK(cond) do { if (!(cond)) { ++failures; \
    fprintf(stderr, "line %d: %s\n", __LINE__, #cond); } } while (0)

void log_msg(int level, const char *tag, const char *fmt, ...) {}
bool gamepad_connect(int id) { abort(); }
void gamepad_disconnect(int id) { abort(); }
int android_looper_add_fd(void *l, int fd, int id, void *cb, void *data) { abort(); }
int shim_eventfd_create(unsigned initial, int flags) {
    CHECK(initial == 0 && (flags & 1));
    return 9;
}
int64_t shim_fd_write(int fd, const void *buf, size_t n) {
    CHECK(fd == 9 && n == 8 && *(const uint64_t *)buf == 1);
    ++tokens;
    return 8;
}
int64_t shim_fd_read(int fd, void *buf, size_t n) {
    CHECK(fd == 9 && n == 8 && tokens > 0);
    --tokens;
    *(uint64_t *)buf = 1;
    return 8;
}

static bool editing;
static int chars;
bool text_input_active(void) { return editing; }
void text_input_char(uint32_t c) { CHECK(c == 'w'); ++chars; }
void text_input_key(unsigned key) { abort(); }
static HWND capture, target = (HWND)(uintptr_t)42;
static int capture_ends;
static bool reenter;
static LRESULT CALLBACK wndproc(HWND, UINT, WPARAM, LPARAM);
static BOOL drop_capture(void) {
    ++capture_ends;
    capture = NULL;
    if (reenter) wndproc(target, WM_CAPTURECHANGED, 0, 0);
    return TRUE;
}
#define SetCapture(h) (capture = (h))
#define ReleaseCapture() drop_capture()
#define GetCapture() capture
#define ScreenToClient(h,p) ((void)0)
#define DefWindowProcW(h,m,w,l) ((LRESULT)0)
#define GetKeyState(vk) 0
#include "../src/window.c"

static in_queue *q;
static void send_local(UINT msg, WPARAM w, LPARAM l) {
    if (msg == WM_CAPTURECHANGED) capture = NULL;
    wndproc(target, msg, w, l);
}
static void key(UINT msg, unsigned vk) {
    send_local(msg, vk, (LPARAM)(1 | (vk << 16)));
}
static in_event *take(void) {
    in_event *e = NULL;
    if (sh_AInputQueue_getEvent(q, &e) != 0 || !e) {
        fprintf(stderr, "missing event\n");
        exit(2);
    }
    return e;
}
static void finish(in_event *e) { sh_AInputQueue_finishEvent(q, e, 1); }
static void empty(void) {
    CHECK(!sh_AInputQueue_hasEvents(q) && !q->pending && !tokens);
    while (q->pending) finish(take());
}

static void keyboard(void) {
    key(WM_KEYDOWN, 'W');
    key(WM_KEYDOWN, 'D');
    key(WM_KEYUP, 'W');
    key(WM_KEYUP, 'D');
    for (int i = 0; i < 4; ++i) {
        in_event *e = take();
        CHECK(e->source == 0x101 && e->device == 3 && e->action == (i >= 2));
        CHECK(e->keycode == (i % 2 ? 32 : 51));
        finish(e);
    }
    empty();
    // Opening a field while W is held must not redirect its repeat or eat its up.
    key(WM_KEYDOWN, 'W');
    editing = true;
    send_local(WM_KEYDOWN, 'W', (1u << 30) | ('W' << 16) | 1);
    send_local(WM_CHAR, 'w', ('W' << 16) | 1);
    key(WM_KEYUP, 'W');
    CHECK(chars == 0);
    for (int i = 0; i < 2; ++i) {
        in_event *e = take();
        CHECK(e->keycode == 51 && e->action == i);
        finish(e);
    }
    key(WM_KEYDOWN, 'W');
    send_local(WM_CHAR, 'w', ('W' << 16) | 1);
    key(WM_KEYUP, 'W');
    CHECK(chars == 1);
    editing = false;
    empty();
}

static void wide_chord(void) {
    // Sparse and adjacent keys across the VK range, including two above 127.
    const unsigned vks[] = { VK_ESCAPE, '9', 'A', 'B', 'Z', VK_F10, VK_OEM_1, VK_OEM_7 };
    const int codes[] = {4, 16, 29, 30, 54, 140, 74, 75};
    for (size_t i = 0; i < _countof(vks); ++i) key(WM_KEYDOWN, vks[i]);
    send_local(WM_KILLFOCUS, 0, 0);
    for (int up = 0; up <= 1; ++up) {
        for (size_t i = 0; i < _countof(vks); ++i) {
            in_event *e = take();
            CHECK(e->source == 0x101 && e->keycode == codes[i] && e->action == up);
            finish(e);
        }
    }
    empty();
    for (size_t i = 0; i < _countof(vks); ++i) key(WM_KEYUP, vks[i]);
    empty();
}

static void drag(void) {
    send_local(WM_LBUTTONDOWN, 0, MAKELPARAM(1, 2));
    send_local(WM_MOUSEMOVE, MK_LBUTTON, MAKELPARAM(30, 40));
}

static void click(void) {
    // ReleaseCapture can synchronously deliver a capture change.
    capture_ends = 0;
    reenter = true;
    send_local(WM_LBUTTONDOWN, 0, MAKELPARAM(5, 6));
    send_local(WM_LBUTTONUP, 0, MAKELPARAM(7, 8));
    reenter = false;
    CHECK(!capture && capture_ends == 1);
    for (int i = 0; i < 2; ++i) {
        in_event *e = take();
        CHECK(e->device == 1 && e->action == i && e->x[0] == 5 + 2*i && e->y[0] == 6 + 2*i);
        finish(e);
    }
    empty();
}

static void wheel(void) {
    drag();
    send_local(WM_MOUSEWHEEL, MAKEWPARAM(0, WHEEL_DELTA), MAKELPARAM(8, 12));
    send_local(WM_CAPTURECHANGED, 0, 0);
    send_local(WM_CAPTURECHANGED, 0, 0);
    const int actions[] = {0, 2, 8, 1};
    for (int i = 0; i < 4; ++i) {
        in_event *e = take();
        CHECK(e->action == actions[i]);
        if (i == 2) CHECK(e->device == 2 && e->vscroll == 1 && e->x[0] == 8 && e->y[0] == 12);
        else CHECK(e->device == 1 && (!i || (e->x[0] == 30 && e->y[0] == 40)));
        finish(e);
    }
    empty();
}

// Check at the focus boundary. Late keyups or capture notifications cannot rescue a failure.
static void focus(bool already_lost, bool omit) {
    capture_ends = 0;
    key(WM_KEYDOWN, 'W');
    key(WM_KEYDOWN, 'D');
    drag();
    if (already_lost) capture = NULL;
    if (!omit) send_local(WM_KILLFOCUS, 0, 0);
    int w = 0, d = 0, touch = 0, downs = 0;
    while (q->pending) {
        in_event *e = take();
        if (!e->action) ++downs;
        if (e->action == 1) {
            if (e->keycode == 51) ++w;
            if (e->keycode == 32) ++d;
            if (e->device == 1) {
                ++touch;
                CHECK(e->x[0] == 30 && e->y[0] == 40);
            }
        }
        finish(e);
    }
    CHECK(downs == 3 && w == 1 && d == 1 && touch == 1 && !capture);
    CHECK(capture_ends == !already_lost);
    empty();
    send_local(WM_KILLFOCUS, 0, 0);
    send_local(WM_CAPTURECHANGED, 0, 0);
    send_local(WM_CAPTURECHANGED, 0, 0);
    key(WM_KEYUP, 'W');
    key(WM_KEYUP, 'D');
    // A late release must not relinquish a different control's capture.
    capture = (HWND)(uintptr_t)43;
    send_local(WM_LBUTTONUP, 0, MAKELPARAM(30, 40));
    CHECK(capture == (HWND)(uintptr_t)43);
    capture = NULL;
    printf("focus cleared=%d downs=%d W=%d D=%d touch=%d delayed=%d\n",
           already_lost, downs, w, d, touch, q->pending);
    empty();
}

static void multi(bool stress) {
    g_touch_keys = true;
    send_local(WM_SIZE, SIZE_RESTORED, MAKELPARAM(1920, 1080));
    key(WM_KEYDOWN, 'W');
    key(WM_KEYDOWN, 'D');
    drag();
    key(WM_KEYDOWN, VK_SPACE);
    key(WM_KEYDOWN, 'E');
    pad_state p = {0};
    if (stress) {
        XINPUT_GAMEPAD state = { .wButtons = XINPUT_GAMEPAD_A, .bRightTrigger = 255 };
        pad_events(3, &p, state, false);
        for (int i = 0; i < 511; ++i) send_local(WM_MOUSEMOVE, MK_LBUTTON, MAKELPARAM(i, 20));
    }
    send_local(WM_KILLFOCUS, 0, 0);
    if (stress) pad_events(3, &p, (XINPUT_GAMEPAD){0}, true);
    int peak = q->pending, pad_down = 0, pad_up = 0, raised = 0, neutral = 0;
    unsigned started = 0, ended = 0, held = 0;
    int seen = 0, diagonal = 0;
    while (q->pending) {
        in_event *e = take();
        if (stress && e->source == 0x401) {
            CHECK(e->device == 13 && e->keycode == 96 && e->action == pad_down);
            if (e->action) ++pad_up; else ++pad_down;
            finish(e);
            continue;
        }
        if (stress && e->source == JOYSTICK) {
            CHECK(e->device == 13 && e->axes[18] == !raised);
            if (e->axes[18] == 1) ++raised; else ++neutral;
            finish(e);
            continue;
        }
        int action = e->action & 255, slot = e->action >> 8;
        CHECK(e->source == 0x1002 && e->npointers >= 1 && e->npointers <= MAX_PTRS);
        if (slot < 0 || slot >= e->npointers || e->npointers > MAX_PTRS) {
            CHECK(false); finish(e); continue;
        }
        unsigned snapshot = 0;
        for (int i = 0; i < e->npointers; ++i) {
            int id = e->ids[i];
            CHECK((unsigned)id < 4);
            snapshot |= 1u << (id & 31);
            if (id == 1 && e->x[i] > 300 && e->y[i] < 840) diagonal = 1;
            if (id == 2 && action == 5 && i == slot) CHECK(e->x[i] == 1806 && e->y[i] == 685.5f);
        }
        unsigned bit = 1u << (e->ids[slot] & 31);
        if (action == 0 || action == 5) {
            CHECK(!(started & bit) && (action == 0) == !held);
            started |= bit; held |= bit;
        }
        CHECK(held == snapshot);
        if (action == 1 || action == 6) {
            CHECK((held & bit) && !(ended & bit) && (action == 1) == (held == bit));
            ended |= bit; held &= ~bit;
        }
        ++seen;
        finish(e);
    }
    printf("multitouch started=%u ended=%u held=%u diagonal=%d events=%d\n",
           started, ended, held, diagonal, seen);
    CHECK(started == 15 && ended == 15 && held == 0 && diagonal);
    if (stress) {
        printf("mixed peak=%d pad=%d/%d trigger=%d/%d\n", peak, pad_down, pad_up, raised, neutral);
        CHECK(peak <= 512 && pad_down == 1 && pad_up == 1 && raised == 1 && neutral == 1);
    }
    send_local(WM_CAPTURECHANGED, 0, 0);
    key(WM_KEYUP, 'W'); key(WM_KEYUP, 'D');
    key(WM_KEYUP, VK_SPACE); key(WM_KEYUP, 'E');
    empty();
    g_touch_keys = false;
}

static void pad(void) {
    pad_state p = {0};
    XINPUT_GAMEPAD state = {.wButtons = XINPUT_GAMEPAD_A,
        .sThumbLX = XINPUT_GAMEPAD_LEFT_THUMB_DEADZONE, .bLeftTrigger = XINPUT_GAMEPAD_TRIGGER_THRESHOLD};
    pad_events(3, &p, state, false);
    pad_events(3, &p, state, false);
    state.sThumbLX = 32767; state.bLeftTrigger = 255;
    pad_events(3, &p, state, false);
    pad_events(3, &p, state, false);
    pad_events(3, &p, (XINPUT_GAMEPAD){0}, true);
    for (int i = 0; i < 4; ++i) {
        in_event *e = take();
        CHECK(e->device == 13);
        if (!(i & 1)) CHECK(e->type == 1 && e->keycode == 96 && e->action == i / 2);
        else CHECK(e->source == JOYSTICK && e->axes[0] == (i == 1) && e->axes[17] == (i == 1));
        finish(e);
    }
    empty();
}

static void pressure(bool mouse_first) {
    key(WM_KEYDOWN, 'W');
    send_local(WM_LBUTTONDOWN, 0, MAKELPARAM(1, 2));
    for (int i = 0; i < 511; ++i) send_local(WM_MOUSEMOVE, MK_LBUTTON, MAKELPARAM(i, 20));
    if (!mouse_first) key(WM_KEYUP, 'W');
    send_local(WM_LBUTTONUP, 0, MAKELPARAM(510, 20));
    if (mouse_first) key(WM_KEYUP, 'W');
    int peak = q->pending, order = 0, downs = 0, ups = 0;
    while (q->pending) {
        in_event *e = take();
        if (!e->action) ++downs;
        if (e->action == 1) {
            ++ups;
            if (e->source == 0x101) { CHECK(e->keycode == 51); order = order * 10 + 1; }
            else { CHECK(e->source == 0x1002 && e->x[0] == 510); order = order * 10 + 2; }
        }
        finish(e);
    }
    printf("pressure mouse_first=%d peak=%d downs=%d ups=%d order=%d\n", mouse_first, peak, downs, ups, order);
    CHECK(peak <= 512 && downs == 2 && ups == 2 && order == (mouse_first ? 21 : 12));
    empty();
}

static void focus_pressure(void) {
    key(WM_KEYDOWN, 'W');
    send_local(WM_LBUTTONDOWN, 0, MAKELPARAM(1, 2));
    for (int i = 0; i < 511; ++i) send_local(WM_MOUSEMOVE, MK_LBUTTON, MAKELPARAM(i, 20));
    send_local(WM_KILLFOCUS, 0, 0);
    int peak = q->pending, downs = 0, w = 0, touch = 0;
    while (q->pending) {
        in_event *e = take();
        downs += !e->action;
        if (e->action == 1 && e->keycode == 51) ++w;
        if (e->action == 1 && e->device == 1) {
            ++touch;
            CHECK(e->x[0] == 510 && e->y[0] == 20);
        }
        finish(e);
    }
    CHECK(peak <= 512 && downs == 2 && w == 1 && touch == 1 && !capture);
    empty();
    key(WM_KEYUP, 'W');
    send_local(WM_CAPTURECHANGED, 0, 0);
    printf("pressure focus peak=%d downs=%d W=%d touch=%d delayed=%d\n", peak, downs, w, touch, q->pending);
    empty();
}

static void measure(const char *scenario, bool keys, bool lose_focus) {
    LARGE_INTEGER f, a, b;
    ULONG64 begin, end;
    QueryPerformanceFrequency(&f);
    int early = 0, n = 32768;
    CHECK(QueryThreadCycleTime(GetCurrentThread(), &begin));
    QueryPerformanceCounter(&a);
    for (int i = 0; i < n; ++i) {
        if (keys) { key(WM_KEYDOWN, 'W'); key(WM_KEYDOWN, 'D'); }
        drag();
        if (lose_focus) send_local(WM_KILLFOCUS, 0, 0);
        else send_local(WM_LBUTTONUP, 0, MAKELPARAM(30, 40));
        int expected = keys ? 7 : 3;
        early += q->pending == expected;
        send_local(WM_CAPTURECHANGED, 0, 0);
        for (int j = 0; j < expected; ++j) finish(take());
    }
    QueryPerformanceCounter(&b);
    CHECK(QueryThreadCycleTime(GetCurrentThread(), &end));
    empty();
    printf("%s drags=%d immediate=%d ns=%.3f cycles=%.3f\n",
           scenario, n, early, (b.QuadPart-a.QuadPart)*1e9/f.QuadPart/n, (double)(end-begin)/n);
}

static void bench(void) {
    measure("focus", false, true);
    measure("held", true, true);
    measure("button", false, false);
}

// PL-SIM-2312 #18. Stop the synthetic consumer after admission and
// check delivery before any late notification or subsequent press. -A
typedef struct {
    int held, duplicate, orphan, down, up, move;
} recovery_state;

static void read_controls(recovery_state *s) {
    while (q->pending) {
        in_event *e = take();
        int bit = e->source == 0x101 && e->keycode == 51 ? 1 :
                  e->source == 0x1002 && e->device == 1 ? 2 : 0;
        CHECK(bit != 0);
        if (e->action == 0) {
            if (s->held & bit) ++s->duplicate;
            s->held |= bit;
            ++s->down;
        } else if (e->action == 1) {
            if (!(s->held & bit)) ++s->orphan;
            if (bit == 2) CHECK(e->x[0] == 30 && e->y[0] == 40);
            s->held &= ~bit;
            ++s->up;
        } else {
            CHECK(e->action == 2 && bit == 2 && (s->held & bit));
            ++s->move;
        }
        finish(e);
    }
    empty();
}

static void recover_controls(bool stop, bool lose, bool omit) {
    recovery_state s = {0};
    key(WM_KEYDOWN, 'W');
    drag();
    read_controls(&s);
    CHECK(s.held == 3 && s.down == 2 && s.move == 1 && s.up == 0);
    if (stop) sh_AInputQueue_detachLooper(q);
    if (lose && !omit) send_local(WM_KILLFOCUS, 0, 0);
    // Restore queue availability without calling attachLooper or starting a poller.
    if (stop) InterlockedExchange(&g_queue_live, 1);
    if (!lose) {
        key(WM_KEYUP, 'W');
        send_local(WM_LBUTTONUP, 0, MAKELPARAM(30, 40));
    }
    read_controls(&s);
    int early = s.up, waiting = s.held;
    CHECK(early == 2 && waiting == 0);

    send_local(WM_CAPTURECHANGED, 0, 0);
    key(WM_KEYUP, 'W');
    send_local(WM_LBUTTONUP, 0, MAKELPARAM(30, 40));
    read_controls(&s);
    int late = s.up - early, stale = s.held;
    CHECK(!late && !stale && !capture);

    // Keep the original consumer state. Clearing it would conceal a missing up.
    key(WM_KEYDOWN, 'W');
    drag();
    send_local(WM_LBUTTONUP, 0, MAKELPARAM(30, 40));
    key(WM_KEYUP, 'W');
    read_controls(&s);
    CHECK(!s.duplicate && !s.orphan && !s.held && s.down == 4 && s.up == 4 && s.move == 2);
    printf("restart=%d focus=%d omit=%d early=%d waiting=%d late=%d stale=%d "
           "duplicates=%d orphans=%d down=%d up=%d held=%d\n",
           stop, lose, omit, early, waiting, late, stale,
           s.duplicate, s.orphan, s.down, s.up, s.held);
}

int main(int argc, char **argv) {
    q = input_queue();
    InterlockedExchange(&g_queue_live, 1);  // Never attach the looper or start the device poller.
    const char *mode = argc == 1 ? "normal" : argv[1];
    if (!strcmp(mode, "normal")) {
        keyboard(); wide_chord(); click(); wheel(); pad();
        printf("ordinary checks failed=%d\n", failures);
        focus(false, false); focus(true, false); multi(false);
    } else if (!strcmp(mode, "pressure")) {
        pressure(false); pressure(true); focus_pressure();
    } else if (!strcmp(mode, "mixed")) multi(true);
    else if (!strcmp(mode, "omit-focus")) focus(false, true);
    else if (!strcmp(mode, "resume-normal")) recover_controls(false, false, false);
    else if (!strcmp(mode, "resume-boundary")) recover_controls(true, false, false);
    else if (!strcmp(mode, "resume-loss")) recover_controls(true, true, false);
    else if (!strcmp(mode, "resume-omitted")) recover_controls(true, true, true);
    else if (!strcmp(mode, "bench")) bench();
    else return 2;
    printf("failures=%d pending=%d tokens=%d\n", failures, q->pending, tokens);
    return failures != 0;
}
