// Offline display mode and rollback recovery regression. Compile alone with clang, user32 and gdi32.
// All Win32 display and style APIs are mocked in memory: no real HWND or physical display change. -G
#define _WIN32_WINNT 0x0a00
#define NTDDI_VERSION 0x0a000002
#include "../src/common.h"
#include <windows.h>
#include <windowsx.h>
#include <stdio.h>
#include <string.h>

static int g_checks, g_failures;
#define CHECK(cond) do { \
    ++g_checks; \
    if (!(cond)) { \
        ++g_failures; \
        fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #cond); \
    } \
} while (0)

enum fault_kind {
    F_NONE = 0,
    F_MONITOR,
    F_READ,
    F_SNAPSHOT,
    F_WRITE,
    F_RESTORE,
    F_POS,
};

static DWORD mock_style = WS_OVERLAPPEDWINDOW | WS_VISIBLE;
static RECT mock_bounds = { 100, 80, 1380, 800 };
static const RECT mock_monitor_default = { -2560, 0, 0, 1080 };
static RECT mock_monitor = { -2560, 0, 0, 1080 };
static int mock_calls, mock_error_logs, mock_key_events, mock_touch_events;
static enum fault_kind fault_queue[8];
static int fault_head, fault_tail;

static void faults_clear(void) {
    fault_head = fault_tail = 0;
}

static void faults_push(enum fault_kind f) {
    if (f != F_NONE) fault_queue[fault_tail++] = f;
}

static bool fault_consume(enum fault_kind kind) {
    if (fault_head < fault_tail && fault_queue[fault_head] == kind) {
        ++fault_head;
        return true;
    }
    return false;
}

static bool faults_all_consumed(void) {
    return fault_head == fault_tail;
}

static BOOL mock_get_placement(WINDOWPLACEMENT *p) {
    ++mock_calls;
    if (fault_consume(F_SNAPSHOT)) { SetLastError(ERROR_INVALID_WINDOW_HANDLE); return FALSE; }
    p->length = sizeof *p;
    p->showCmd = SW_SHOWNORMAL;
    p->rcNormalPosition = mock_bounds;
    return TRUE;
}

static BOOL mock_set_placement(const WINDOWPLACEMENT *p) {
    ++mock_calls;
    if (fault_consume(F_RESTORE)) { SetLastError(ERROR_INVALID_WINDOW_HANDLE); return FALSE; }
    mock_bounds = p->rcNormalPosition;
    return TRUE;
}

static LONG_PTR mock_get_style(void) {
    ++mock_calls;
    if (fault_consume(F_READ)) { SetLastError(ERROR_INVALID_WINDOW_HANDLE); return 0; }
    return (LONG_PTR)mock_style;
}

static LONG_PTR mock_set_style(LONG_PTR next) {
    ++mock_calls;
    if (fault_consume(F_WRITE)) { SetLastError(ERROR_ACCESS_DENIED); return 0; }
    DWORD old = mock_style;
    mock_style = (DWORD)next;
    return (LONG_PTR)old;
}

static BOOL mock_get_monitor(MONITORINFO *p) {
    ++mock_calls;
    if (fault_consume(F_MONITOR)) { SetLastError(ERROR_INVALID_HANDLE); return FALSE; }
    p->rcMonitor = mock_monitor;
    p->rcWork = mock_monitor;
    return TRUE;
}

static BOOL mock_set_pos(int x, int y, int w, int h, UINT flags) {
    ++mock_calls;
    if (fault_consume(F_POS)) { SetLastError(ERROR_ACCESS_DENIED); return FALSE; }
    if (!(flags & SWP_NOSIZE)) mock_bounds = (RECT){ x, y, x + w, y + h };
    return TRUE;
}

#undef GetWindowLongPtrW
#undef SetWindowLongPtrW
#define GetWindowLongPtrW(h, i) mock_get_style()
#define SetWindowLongPtrW(h, i, s) mock_set_style((LONG_PTR)(s))
#define GetWindowPlacement(h, p) mock_get_placement(p)
#define SetWindowPlacement(h, p) mock_set_placement(p)
#define MonitorFromWindow(h, f) ((HMONITOR)(uintptr_t)1)
#define GetMonitorInfoW(h, p) mock_get_monitor(p)
#define SetWindowPos(h, z, x, y, w, d, f) mock_set_pos(x, y, w, d, f)
#include "../src/window.c"

int g_log_level;
volatile LONG g_vk_capture_now, g_frame_generation_pause;
void render_upscale_change(void) {}
// --mouse stays off here: window.c only needs the names.
void input_mouse(int action, float x, float y, int buttons) { abort(); }
void input_mouse_relative(float dx, float dy, int buttons) { abort(); }
void log_msg(int level, const char *tag, const char *fmt, ...) {
    if (level == LOG_ERR) ++mock_error_logs;
}
bool text_input_active(void) { return false; }
void text_input_key(unsigned key) {}
void text_input_char(uint32_t c) {}
void input_touch(int a, float x, float y) { ++mock_touch_events; }
void input_scroll(float x, float y, float z) {}
void input_key(int k, bool down, int repeat) { ++mock_key_events; }
int input_keycode_from_vk(unsigned k) { return (int)k; }
bool input_touch_key(unsigned k, bool down) { return false; }

static bool rect_eq(RECT a, RECT b) {
    return a.left == b.left && a.top == b.top && a.right == b.right && a.bottom == b.bottom;
}

static void reset_state(int ox, int oy, int w, int h, bool hidden) {
    faults_clear();
    mock_calls = 0;
    mock_error_logs = 0;
    mock_key_events = 0;
    mock_touch_events = 0;
    mock_monitor = mock_monitor_default;
    mock_style = hidden ? WS_OVERLAPPEDWINDOW : (WS_OVERLAPPEDWINDOW | WS_VISIBLE);
    mock_bounds = (RECT){ ox, oy, ox + w, oy + h };
    g_fullscreen = false;
    g_rollback_pending = false;
    g_windowed_style = 0;
    g_rollback_style = 0;
    g_windowed_placement = (WINDOWPLACEMENT){ sizeof g_windowed_placement };
    g_rollback_placement = (WINDOWPLACEMENT){ sizeof g_rollback_placement };
    g_cw = w;
    g_ch = h;
    g_resize_pending = 0;
}

static const int k_sizes[][2] = {
    { 1280, 720 },
    { 1024, 768 },
    { 1920, 1200 },
    { 2560, 720 },
    { 3440, 1440 },
    { 5120, 1440 },
    { 1, 1 },
    { 32767, 32767 },
};

static void test_resize_ratios(HWND h) {
    reset_state(0, 0, 1280, 720, false);
    for (size_t i = 0; i < _countof(k_sizes); ++i) {
        int w = 0, hgt = 0;
        wndproc(h, WM_SIZE, SIZE_RESTORED, MAKELPARAM(k_sizes[i][0], k_sizes[i][1]));
        window_size(&w, &hgt);
        CHECK(w == k_sizes[i][0] && hgt == k_sizes[i][1]);
        CHECK(window_take_resize() && !window_take_resize());
    }
    // Minimized or zero-dimension WM_SIZE keeps the last valid size and does not signal resize.
    wndproc(h, WM_SIZE, SIZE_MINIMIZED, MAKELPARAM(0, 0));
    wndproc(h, WM_SIZE, SIZE_RESTORED, MAKELPARAM(0, 720));
    wndproc(h, WM_SIZE, SIZE_RESTORED, MAKELPARAM(1280, 0));
    int w = 0, hgt = 0;
    window_size(&w, &hgt);
    CHECK(w == 32767 && hgt == 32767 && !window_take_resize());
}

static void test_single_faults(HWND h) {
    for (size_t s = 0; s < _countof(k_sizes); ++s) {
        int w = k_sizes[s][0], hgt = k_sizes[s][1];
        reset_state(0, 0, w, hgt, false);
        RECT initial = mock_bounds;
        DWORD normal = mock_style;

        // Missing monitor leaves frame untouched.
        faults_push(F_MONITOR);
        set_fullscreen(h, true);
        CHECK(faults_all_consumed() && !g_fullscreen && !g_rollback_pending);
        CHECK(mock_style == normal && rect_eq(mock_bounds, initial));

        // Style read / placement snapshot / style write failures leave frame untouched.
        enum fault_kind pre_faults[] = { F_READ, F_SNAPSHOT, F_WRITE };
        for (size_t i = 0; i < _countof(pre_faults); ++i) {
            faults_push(pre_faults[i]);
            set_fullscreen(h, true);
            CHECK(faults_all_consumed() && !g_fullscreen && !g_rollback_pending);
            CHECK(mock_style == normal && rect_eq(mock_bounds, initial));
        }

        // Entry SetWindowPos failure rolls back style and frame; retry succeeds.
        faults_push(F_POS);
        set_fullscreen(h, true);
        CHECK(faults_all_consumed() && !g_fullscreen && !g_rollback_pending);
        CHECK(mock_style == normal && rect_eq(mock_bounds, initial));

        // Two full round trips including failed exit restore and failed exit frame refresh.
        for (int cycle = 0; cycle < 2; ++cycle) {
            set_fullscreen(h, true);
            CHECK(g_fullscreen && !(mock_style & WS_OVERLAPPEDWINDOW) && rect_eq(mock_bounds, mock_monitor));

            // Idempotent duplicate fullscreen request performs zero Win32 calls.
            int before = mock_calls;
            set_fullscreen(h, true);
            CHECK(mock_calls == before);

            faults_push(cycle == 0 ? F_RESTORE : F_POS);
            set_fullscreen(h, false);
            CHECK(faults_all_consumed() && g_fullscreen && !g_rollback_pending);
            CHECK(!(mock_style & WS_OVERLAPPEDWINDOW) && rect_eq(mock_bounds, mock_monitor));

            set_fullscreen(h, false);
            CHECK(!g_fullscreen && !g_rollback_pending);
            CHECK(mock_style == normal && rect_eq(mock_bounds, initial));

            before = mock_calls;
            set_fullscreen(h, false);
            CHECK(mock_calls == before);
        }

        // Valid zero-style hidden borderless window with stale LastError.
        reset_state(0, 0, w, hgt, true);
        SetLastError(ERROR_ACCESS_DENIED);
        set_fullscreen(h, true);
        CHECK(g_fullscreen && mock_style == 0 && rect_eq(mock_bounds, mock_monitor));

        // Failed style read during hidden exit keeps fullscreen and retries cleanly.
        faults_push(F_READ);
        set_fullscreen(h, false);
        CHECK(faults_all_consumed() && g_fullscreen && mock_style == 0 && rect_eq(mock_bounds, mock_monitor));

        SetLastError(ERROR_ACCESS_DENIED);
        set_fullscreen(h, false);
        CHECK(!g_fullscreen && mock_style == WS_OVERLAPPEDWINDOW && rect_eq(mock_bounds, initial));
    }
}

static void verify_post_recovery(HWND h, bool start_fs, bool next_fs,
                                 DWORD win_style, RECT win_bounds,
                                 DWORD fs_style, RECT fs_bounds) {
    CHECK(!g_rollback_pending);
    CHECK(g_fullscreen == next_fs);
    CHECK(mock_style == (next_fs ? fs_style : win_style));
    CHECK(rect_eq(mock_bounds, next_fs ? fs_bounds : win_bounds));

    // Toggle to the opposite mode and back, verifying borders and bounds stay intact.
    set_fullscreen(h, !next_fs);
    CHECK(g_fullscreen == !next_fs);
    CHECK(mock_style == (!next_fs ? fs_style : win_style));
    CHECK(rect_eq(mock_bounds, !next_fs ? fs_bounds : win_bounds));

    set_fullscreen(h, next_fs);
    CHECK(g_fullscreen == next_fs);
    CHECK(mock_style == (next_fs ? fs_style : win_style));
    CHECK(rect_eq(mock_bounds, next_fs ? fs_bounds : win_bounds));

    // Same-mode idempotence after recovery.
    int before = mock_calls;
    set_fullscreen(h, next_fs);
    CHECK(mock_calls == before);

    // Return to windowed if needed to confirm borders survive end-to-end.
    if (g_fullscreen || start_fs) {
        set_fullscreen(h, false);
        CHECK(!g_fullscreen && mock_style == win_style && rect_eq(mock_bounds, win_bounds));
    }
}

static void test_double_and_triple_failures(HWND h) {
    const enum fault_kind entry_apply[] = { F_WRITE, F_POS };
    const enum fault_kind exit_apply[] = { F_WRITE, F_RESTORE, F_POS };
    const enum fault_kind rollback_faults[] = { F_WRITE, F_RESTORE, F_POS };
    const enum fault_kind retry_faults[] = { F_NONE, F_WRITE, F_RESTORE, F_POS };

    int cases = 0;
    for (size_t s = 0; s < _countof(k_sizes); ++s) {
        int w = k_sizes[s][0], hgt = k_sizes[s][1];
        for (int hidden = 0; hidden <= 1; ++hidden) {
            for (int exiting = 0; exiting <= 1; ++exiting) {
                const enum fault_kind *applies = exiting ? exit_apply : entry_apply;
                size_t n_apply = exiting ? _countof(exit_apply) : _countof(entry_apply);
                for (size_t a = 0; a < n_apply; ++a) {
                    for (size_t r = 0; r < _countof(rollback_faults); ++r) {
                        for (int next_opp = 0; next_opp <= 1; ++next_opp) {
                            for (size_t t = 0; t < _countof(retry_faults); ++t) {
                                reset_state(100, 80, w, hgt, hidden != 0);
                                DWORD win_style = mock_style;
                                RECT win_bounds = mock_bounds;
                                DWORD fs_style = win_style & ~WS_OVERLAPPEDWINDOW;
                                RECT fs_bounds = mock_monitor;

                                if (exiting) {
                                    set_fullscreen(h, true);
                                    CHECK(g_fullscreen && mock_style == fs_style && rect_eq(mock_bounds, fs_bounds));
                                }

                                bool start_fs = g_fullscreen;
                                bool next_fs = next_opp ? !start_fs : start_fs;

                                // Inject apply failure + immediate rollback failure.
                                int errs_before = mock_error_logs;
                                faults_push(applies[a]);
                                faults_push(rollback_faults[r]);
                                set_fullscreen(h, !start_fs);
                                CHECK(faults_all_consumed());
                                CHECK(mock_error_logs == errs_before + 1);
                                CHECK(g_fullscreen == start_fs);
                                CHECK(g_rollback_pending);

                                // Optional third failure during the explicit recovery request.
                                if (retry_faults[t] != F_NONE) {
                                    int errs_retry = mock_error_logs;
                                    faults_push(retry_faults[t]);
                                    set_fullscreen(h, next_fs);
                                    CHECK(faults_all_consumed());
                                    CHECK(mock_error_logs == errs_retry + 1);
                                    CHECK(g_fullscreen == start_fs);
                                    CHECK(g_rollback_pending);
                                }

                                // Clean explicit request must recover the saved frame first.
                                set_fullscreen(h, next_fs);
                                verify_post_recovery(h, start_fs, next_fs,
                                                     win_style, win_bounds, fs_style, fs_bounds);
                                ++cases;
                            }
                        }
                    }
                }
            }
        }
    }
    CHECK(cases == 1920);
}

static void test_interactions_and_bounds(HWND h) {
    // 1. Degenerate/empty monitor rect must be rejected before touching window style or bounds.
    const RECT bad_monitors[] = {
        { 0, 0, 0, 1080 },
        { 100, 0, 50, 1080 },
        { 0, 100, 1920, 100 },
        { 0, 200, 1920, 100 },
    };
    for (size_t i = 0; i < _countof(bad_monitors); ++i) {
        reset_state(100, 80, 1280, 720, false);
        RECT initial = mock_bounds;
        DWORD normal = mock_style;
        mock_monitor = bad_monitors[i];
        set_fullscreen(h, true);
        CHECK(!g_fullscreen && !g_rollback_pending);
        CHECK(mock_style == normal && rect_eq(mock_bounds, initial));
    }

    // 2. WM_DPICHANGED applies only when windowed AND no rollback is pending.
    reset_state(100, 80, 1280, 720, false);
    RECT dpi_rect = { 50, 40, 1650, 940 };
    wndproc(h, WM_DPICHANGED, MAKEWPARAM(144, 144), (LPARAM)&dpi_rect);
    CHECK(rect_eq(mock_bounds, dpi_rect));

    // Fullscreen ignores WM_DPICHANGED.
    set_fullscreen(h, true);
    CHECK(g_fullscreen && rect_eq(mock_bounds, mock_monitor));
    RECT dpi_ignored = { 10, 10, 810, 610 };
    int calls_before = mock_calls;
    wndproc(h, WM_DPICHANGED, MAKEWPARAM(96, 96), (LPARAM)&dpi_ignored);
    CHECK(mock_calls == calls_before && rect_eq(mock_bounds, mock_monitor));

    // Exit cleanly, then trigger double failure so g_rollback_pending is true while !g_fullscreen.
    set_fullscreen(h, false);
    CHECK(!g_fullscreen && rect_eq(mock_bounds, dpi_rect));
    faults_push(F_POS);
    faults_push(F_WRITE);
    set_fullscreen(h, true);
    CHECK(faults_all_consumed() && !g_fullscreen && g_rollback_pending);
    calls_before = mock_calls;
    wndproc(h, WM_DPICHANGED, MAKEWPARAM(120, 120), (LPARAM)&dpi_ignored);
    CHECK(mock_calls == calls_before && rect_eq(mock_bounds, dpi_rect));
    // Next explicit request recovers the decorated frame cleanly.
    set_fullscreen(h, false);
    CHECK(!g_rollback_pending && !g_fullscreen);
    CHECK(mock_style == (WS_OVERLAPPEDWINDOW | WS_VISIBLE) && rect_eq(mock_bounds, dpi_rect));

    // 3. Alt+Enter (WM_SYSKEYDOWN VK_RETURN) toggles fullscreen and suppresses key-repeat
    //    even when VK_RETURN is already held in game_down (#18 interaction).
    reset_state(100, 80, 1280, 720, false);
    wndproc(h, WM_KEYDOWN, VK_RETURN, (LPARAM)(1 | (0x1cu << 16)));
    CHECK(mock_key_events == 1);
    wndproc(h, WM_SYSKEYDOWN, VK_RETURN, (LPARAM)(1 | (0x1cu << 16)));
    CHECK(g_fullscreen && mock_key_events == 1);
    // Repeat WM_SYSKEYDOWN must NOT leak a repeat VK_RETURN into input_key or toggle again.
    wndproc(h, WM_SYSKEYDOWN, VK_RETURN, (LPARAM)(1 | (0x1cu << 16) | (1u << 30)));
    CHECK(g_fullscreen && mock_key_events == 1);
    // Focus loss (#18) releases the held key and any active drag without altering fullscreen mode.
    wndproc(h, WM_LBUTTONDOWN, 0, MAKELPARAM(40, 50));
    wndproc(h, WM_KILLFOCUS, 0, 0);
    CHECK(g_fullscreen && mock_key_events == 2 && mock_touch_events == 2);
    // Fresh Alt+Enter restores windowed mode cleanly.
    wndproc(h, WM_SYSKEYDOWN, VK_RETURN, (LPARAM)(1 | (0x1cu << 16)));
    CHECK(!g_fullscreen && mock_style == (WS_OVERLAPPEDWINDOW | WS_VISIBLE));
    CHECK(mock_key_events == 2);
}

int main(void) {
    HWND h = (HWND)(uintptr_t)1;
    test_resize_ratios(h);
    test_single_faults(h);
    test_double_and_triple_failures(h);
    test_interactions_and_bounds(h);
    printf("window_modes_test: %d checks, %d failed\n", g_checks, g_failures);
    return g_failures != 0;
}
