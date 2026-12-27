// The real window and input code with --mouse: a hidden window gets mouse messages, and the test reads the events
// that the engine would read. Only the file descriptors, the looper and the gamepads are mocked.
#include "../src/window.c"
#include "../src/input.c"

int g_log_level;
volatile LONG g_vk_capture_now, g_frame_generation_pause;
void render_upscale_change(void) {}
void log_msg(int level, const char *tag, const char *fmt, ...) {}
bool text_input_active(void) { return false; }
void text_input_char(uint32_t c) {}
void text_input_key(unsigned vk) {}
bool gamepad_connect(int pad) { return false; }
void gamepad_disconnect(int pad) {}
static int signals;  // the count that the eventfd holds
int shim_eventfd_create(unsigned init, int flags) { return 1; }
int64_t shim_fd_read(int fd, void *buf, size_t n) { signals--; return 8; }
int64_t shim_fd_write(int fd, const void *buf, size_t n) { signals++; return 8; }
int android_looper_add_fd(void *l, int fd, int ident, void *cb, void *data) { return 1; }
int android_looper_remove_fd(void *l, int fd) { return 1; }

static bool next(int source, int action, int buttons, float x, float y) {
    in_event *e;
    if (sh_AInputQueue_getEvent(&g_queue, &e)) { printf("no event\n"); return false; }
    bool ok = e->type == 2 && e->source == source && e->action == action && e->button_state == buttons &&
              e->x[0] == x && e->y[0] == y;
    if (!ok) printf("got source %x action %d buttons %d (%g,%g)\n", e->source, e->action, e->button_state, e->x[0], e->y[0]);
    free(e);
    return ok;
}
static bool empty(void) { return !g_queue.head && !g_queue.pending && !signals; }
#define CHECK(e) do { if (!(e)) { printf("failed line %d: %s\n", __LINE__, #e); return 1; } } while (0)
#define SEND(msg, x, y) SendMessageW(h, msg, 0, MAKELPARAM(x, y))

int main(void) {
    WNDCLASSW wc = {0};
    wc.lpfnWndProc = wndproc;
    wc.lpszClassName = L"MouseProbe";
    wc.hInstance = GetModuleHandleW(NULL);
    RegisterClassW(&wc);
    HWND h = CreateWindowW(wc.lpszClassName, L"", WS_OVERLAPPEDWINDOW, 0, 0, 640, 480, NULL, NULL, wc.hInstance, NULL);
    CHECK(h);
    g_hwnd = h;
    g_queue_live = 1;

    // Without --mouse the mouse is still a finger, and hovering says nothing.
    SEND(WM_MOUSEMOVE, 5, 5);
    CHECK(empty());
    SEND(WM_LBUTTONDOWN, 10, 20);
    CHECK(next(0x1002, 0, 0, 10, 20));
    SEND(WM_LBUTTONUP, 10, 20);
    CHECK(next(0x1002, 1, 0, 10, 20) && empty());

    g_window_mouse = true;
    SEND(WM_MOUSEMOVE, 30, 40);
    CHECK(next(MOUSE, 7, 0, 30, 40));
    SEND(WM_MOUSEMOVE, 30, 40);  // Windows repeats it without movement
    CHECK(empty());
    // Aim with the right button, shoot with the left one, let go in the other order.
    SEND(WM_RBUTTONDOWN, 30, 40);
    SEND(WM_LBUTTONDOWN, 30, 40);
    SEND(WM_MOUSEMOVE, 31, 41);
    SEND(WM_RBUTTONUP, 31, 41);
    SEND(WM_LBUTTONUP, 31, 41);
    CHECK(next(MOUSE, 11, 2, 30, 40) && next(MOUSE, 11, 3, 30, 40) && next(MOUSE, 2, 3, 31, 41));
    CHECK(next(MOUSE, 12, 1, 31, 41) && next(MOUSE, 12, 0, 31, 41) && empty());
    // Losing the capture (Alt+Tab, a dialog) releases what is held, once.
    SEND(WM_LBUTTONDOWN, 50, 60);
    SEND(WM_RBUTTONDOWN, 50, 60);
    SendMessageW(h, WM_CAPTURECHANGED, 0, 0);
    SEND(WM_LBUTTONUP, 50, 60);
    CHECK(next(MOUSE, 11, 1, 50, 60) && next(MOUSE, 11, 3, 50, 60));
    CHECK(next(MOUSE, 12, 2, 50, 60) && next(MOUSE, 12, 0, 50, 60) && empty());
    // Losing the focus too.
    SEND(WM_LBUTTONDOWN, 50, 60);
    SendMessageW(h, WM_KILLFOCUS, 0, 0);
    CHECK(next(MOUSE, 11, 1, 50, 60) && next(MOUSE, 12, 0, 50, 60) && empty());
    // Captured by the game: positions stop, clicks stay where the cursor was.
    SendMessageW(h, WM_LOCK_CURSOR, 1, 0);
    CHECK(!g_locked);  // no raw input: a captured cursor could not aim
    g_raw_mouse = true;
    SendMessageW(h, WM_LOCK_CURSOR, 1, 0);
    CHECK(g_locked && !g_clipped);  // the window is in the background: the cursor is not ours to hold
    SEND(WM_MOUSEMOVE, 70, 80);
    CHECK(empty());
    SEND(WM_LBUTTONDOWN, 70, 80);
    SEND(WM_LBUTTONUP, 70, 80);
    CHECK(next(MOUSE, 11, 1, 50, 60) && next(MOUSE, 12, 0, 50, 60) && empty());
    SendMessageW(h, WM_LOCK_CURSOR, 0, 0);
    CHECK(!g_locked);
    // A fast mouse: movement adds up while the engine is busy, and does not cross a click.
    for (int i = 0; i < 2000; i++) input_mouse_relative(1, -2, 0);
    input_mouse(11, 1, 1, 1);
    for (int i = 0; i < 2000; i++) input_mouse_relative(3, 0, 1);
    input_mouse(12, 1, 1, 0);
    CHECK(g_queue.pending == 4 && signals == 4);
    CHECK(next(MOUSE_RELATIVE, 2, 0, 2000, -4000) && next(MOUSE, 11, 1, 1, 1));
    CHECK(next(MOUSE_RELATIVE, 2, 1, 6000, 0) && next(MOUSE, 12, 0, 1, 1) && empty());
    DestroyWindow(h);
    puts("PASS mouse");
    return 0;
}
