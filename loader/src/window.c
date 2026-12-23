// The game window: a Win32 HWND owned by its own thread (message pump). It backs the ANativeWindow
// the engine receives, and the Vulkan bridge turns it into a VkSurfaceKHR.
#include "common.h"
#include "event_timer.h"
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <windows.h>
#include <wchar.h>
#include <windowsx.h>

// Optional drserver caption. Only use the local runtime, never the game files.
static const char *event_root;
static const wchar_t title[] = L"Destiny Rising (drloader)";
static EventTimer event_clock;

// The loader owns a stable buffer. It may fill it later in argument parsing,
// before the window thread starts. Standalone window users need no options.
void window_set_event_root(const char *root) {
    event_root = root;
}

static bool event_label(wchar_t *label, int capacity) {
    if (!event_root || !event_root[0]) return false;
    char path[1100], data[1024];
    int n = snprintf(path, sizeof path, "%s\\offline-events.txt", event_root);
    if (n < 0 || n >= (int)sizeof path) return false;
    HANDLE file = CreateFileA(path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                              NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (file == INVALID_HANDLE_VALUE) return false;
    DWORD size = 0;
    BOOL ok = ReadFile(file, data, sizeof data - 1, &size, NULL);
    CloseHandle(file);
    if (!ok || !size || size == sizeof data - 1) return false;
    data[size] = 0;
    if (data[0] < '0' || data[0] > '9') return false;
    char *end;
    long long until = strtoll(data, &end, 10);
    time_t now = time(NULL);
    if (*end != '\n' || until <= now || until > now + 90) return false;
    char *text = end + 1;
    if (text >= data + size - 1 || data[size - 1] != '\n') return false;
    data[size - 1] = 0;
    if (text + strcspn(text, "\r\n") != data + size - 1) return false;
    return MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, text, -1, label, capacity) > 0;
}

static void update_events(HWND window) {
    wchar_t label[448], caption[512], old[512];
    const wchar_t *wanted = title;
    if (event_label(label, 448)) {
        swprintf(caption, 512, L"%ls  |  Offline: %ls", title, label);
        wanted = caption;
    }
    if (!GetWindowTextW(window, old, 512) || wcscmp(old, wanted))
        SetWindowTextW(window, wanted);
}

// A dedicated callback keeps the window's message switch available to other panels.
static void CALLBACK event_timer(HWND h, UINT msg, UINT_PTR id, DWORD tick) {
    if (event_root && event_root[0] && event_timer_accepts(&event_clock, h, id)) update_events(h);
}

static void event_stop(HWND h) {
    if (!event_timer_stop(&event_clock, h)) LOGW("window: could not cancel event timer");
}

void input_touch(int action, float x, float y);
void input_scroll(float x, float y, float vscroll);
void input_key(int keycode, bool down, int repeat);
int input_keycode_from_vk(unsigned vk);
bool input_touch_key(unsigned vk, bool down);
bool text_input_active(void);
void text_input_char(uint32_t codepoint);
void text_input_key(unsigned vk);

static HANDLE g_social_panel;
static void social_close(void) {
    if (g_social_panel) { CloseHandle(g_social_panel); g_social_panel = NULL; }
}

// Keep launch buffers and stack probes off the normal window message path.
static __declspec(noinline) void social_open(HWND owner) {
    if (g_social_panel && WaitForSingleObject(g_social_panel, 0) == WAIT_TIMEOUT) return;
    social_close();
    wchar_t python[1024], script[1024], line[2200];
    DWORD a = GetEnvironmentVariableW(L"LIGHTKEEPER_PYTHONW", python, 1024);
    DWORD b = GetEnvironmentVariableW(L"LIGHTKEEPER_PANEL", script, 1024);
    if (!a || !b || a >= 1024 || b >= 1024 || wcschr(python, '"') || wcschr(script, '"')) {
        LOGE("social: missing or invalid panel paths");
        return;
    }
    int n = swprintf(line, 2200, L"\"%ls\" -I -B \"%ls\" %llu %lu", python, script,
                     (unsigned long long)(uintptr_t)owner, GetCurrentProcessId());
    STARTUPINFOW si = { sizeof si };
    PROCESS_INFORMATION pi = {0};
    if (n < 0 || n >= 2200 || !CreateProcessW(python, line, NULL, NULL, FALSE,
            CREATE_NO_WINDOW, NULL, NULL, &si, &pi)) {
        LOGE("social: cannot open panel (%lu)", GetLastError());
        return;
    }
    CloseHandle(pi.hThread);
    g_social_panel = pi.hProcess;
}

static HWND g_hwnd;
static HANDLE g_ready;
static volatile LONG g_closed;
static volatile LONG g_cw, g_ch;
static volatile LONG g_resize_pending;
static int g_req_w = 1280, g_req_h = 720;
static bool g_fullscreen;
static WINDOWPLACEMENT g_windowed_placement = { sizeof g_windowed_placement };
static DWORD g_windowed_style;
static bool g_rollback_pending;
static DWORD g_rollback_style;
static WINDOWPLACEMENT g_rollback_placement = { sizeof g_rollback_placement };

static bool apply_style(HWND h, DWORD style) {
    SetLastError(ERROR_SUCCESS);
    return SetWindowLongPtrW(h, GWL_STYLE, style) != 0 || GetLastError() == ERROR_SUCCESS;
}

static bool restore_frame(HWND h, const WINDOWPLACEMENT *placement) {
    return SetWindowPlacement(h, placement) &&
           SetWindowPos(h, NULL, 0, 0, 0, 0,
                        SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOOWNERZORDER | SWP_FRAMECHANGED);
}

static bool retry_rollback(HWND h) {
    if (!apply_style(h, g_rollback_style) || !restore_frame(h, &g_rollback_placement)) {
        LOGE("window: rollback failed (%lu)", GetLastError());
        return false;
    }
    g_rollback_pending = false;
    return true;
}

static void set_fullscreen(HWND h, bool fullscreen) {
    // A failed rollback leaves the frame unreliable, even on a same-mode request.
    if (g_rollback_pending && !retry_rollback(h)) return;
    if (fullscreen == g_fullscreen) return;
    WINDOWPLACEMENT previous = { sizeof previous };
    SetLastError(ERROR_SUCCESS);
    DWORD style = (DWORD)GetWindowLongPtrW(h, GWL_STYLE);
    if ((!style && GetLastError() != ERROR_SUCCESS) || !GetWindowPlacement(h, &previous)) {
        LOGW("window: cannot save frame before mode change");
        return;
    }
    bool ok;
    if (fullscreen) {
        MONITORINFO mi = { sizeof mi };
        if (!GetMonitorInfoW(MonitorFromWindow(h, MONITOR_DEFAULTTONEAREST), &mi) ||
            mi.rcMonitor.right <= mi.rcMonitor.left || mi.rcMonitor.bottom <= mi.rcMonitor.top) {
            LOGW("window: cannot determine fullscreen monitor");
            return;
        }
        ok = apply_style(h, style & ~WS_OVERLAPPEDWINDOW) &&
             SetWindowPos(h, HWND_TOP, mi.rcMonitor.left, mi.rcMonitor.top,
                     mi.rcMonitor.right - mi.rcMonitor.left, mi.rcMonitor.bottom - mi.rcMonitor.top,
                     SWP_NOOWNERZORDER | SWP_FRAMECHANGED);
    } else {
        ok = apply_style(h, g_windowed_style) && restore_frame(h, &g_windowed_placement);
    }
    if (!ok) {
        LOGW("window: mode change failed (%lu)", GetLastError());
        g_rollback_placement = previous;
        g_rollback_style = style;
        g_rollback_pending = true;
        retry_rollback(h);
        return;
    }
    if (fullscreen) {
        g_windowed_placement = previous;
        g_windowed_style = style;
    }
    g_fullscreen = fullscreen;
    LOGI("window: %s", fullscreen ? "borderless fullscreen" : "windowed");
}

// A key for the game: a finger on the touch control it stands for (--touch-keys), or the key itself.
static void game_key(unsigned vk, bool down, bool repeat) {
    if (!input_touch_key(vk, down)) input_key(input_keycode_from_vk(vk), down, repeat);
}

// Capture can already be gone when focus changes. Track the press until its
// first release and clear it before ReleaseCapture can reenter the window.
static bool g_dragging;
static void finish_drag(HWND owner, int x, int y) {
    if (!g_dragging) return;
    g_dragging = false;
    input_touch(1, (float)x, (float)y);
    if (owner && GetCapture() == owner) ReleaseCapture();
}

static LRESULT CALLBACK wndproc(HWND h, UINT msg, WPARAM wp, LPARAM lp) {
    // A key belongs to the game or to the text field from its press to its release. WM_CHAR only names the
    // key by its scan code (0 = unknown, for example a character sent by another program).
    static bool game_down[256], game_scan[512];
    static uint32_t high;
    switch (msg) {
    case WM_KILLFOCUS:
        finish_drag(h, -1, -1);
        high = 0;
        // Only visit pressed keys. Clear ownership before handing each release to the queue.
        for (bool *p = game_down, *end = game_down + _countof(game_down); p < end; ++p) {
            p = memchr(p, true, (size_t)(end - p) * sizeof *p);
            if (!p) break;
            *p = false;
            game_key((unsigned)(p - game_down), false, false);
        }
        memset(game_scan, 0, sizeof game_scan);
        break;
    case WM_CHAR: {
        // TranslateMessage delivers UTF-16 code units to a Unicode window.
        uint32_t c = (uint16_t)wp, prev = high;
        high = 0;
        if (!text_input_active()) break;
        if (game_scan[lp >> 16 & 0x1ff]) return 0;  // held since before the field opened
        if (c >= 0xd800 && c <= 0xdbff) {
            high = c;
            return 0;
        }
        if (c >= 0xdc00 && c <= 0xdfff) {
            if (!prev) return 0;
            c = 0x10000 + ((prev - 0xd800) << 10) + (c - 0xdc00);
        }
        if (c >= 0x20 && (c < 0x7f || c >= 0xa0))
            for (unsigned n = LOWORD(lp); n; --n) text_input_char(c);
        return 0;
    }
    case WM_SIZE:
        if (wp == SIZE_MINIMIZED || !LOWORD(lp) || !HIWORD(lp)) return 0;  // keep the last real size
        InterlockedExchange(&g_cw, LOWORD(lp));
        InterlockedExchange(&g_ch, HIWORD(lp));
        InterlockedExchange(&g_resize_pending, 1);
        return 0;
    case WM_DPICHANGED:
        if (!g_fullscreen && !g_rollback_pending) {
            RECT *suggested = (RECT *)lp;
            SetWindowPos(h, NULL, suggested->left, suggested->top,
                         suggested->right - suggested->left, suggested->bottom - suggested->top,
                         SWP_NOZORDER | SWP_NOACTIVATE);
        }
        LOGI("window: DPI changed to %u", HIWORD(wp));
        return 0;
    case WM_CLOSE:
        LOGI("window: close requested");
        event_stop(h);
        InterlockedExchange(&g_closed, 1);
        return 0;
    case WM_NCDESTROY:
        event_stop(h);
        social_close();
        break;
    case WM_APP + 64: {
        extern volatile LONG g_vk_capture_now;
        InterlockedExchange(&g_vk_capture_now, 1);
        return 0;
    }
    case WM_ERASEBKGND:
        return 1;  // Vulkan presents the whole client area
    // ---- input (M4): the mouse is one finger on the touchscreen ----
    case WM_LBUTTONDOWN:
        SetCapture(h);
        g_dragging = true;
        input_touch(0, (float)GET_X_LPARAM(lp), (float)GET_Y_LPARAM(lp));
        return 0;
    case WM_MOUSEMOVE:
        if (g_dragging && (wp & MK_LBUTTON)) input_touch(2, (float)GET_X_LPARAM(lp), (float)GET_Y_LPARAM(lp));
        return 0;
    case WM_LBUTTONUP:
        finish_drag(h, GET_X_LPARAM(lp), GET_Y_LPARAM(lp));
        return 0;
    case WM_CAPTURECHANGED:
        finish_drag(NULL, -1, -1);
        return 0;
    case WM_MOUSEWHEEL: {
        POINT pt = { GET_X_LPARAM(lp), GET_Y_LPARAM(lp) };
        ScreenToClient(h, &pt);
        input_scroll((float)pt.x, (float)pt.y, (float)GET_WHEEL_DELTA_WPARAM(wp) / WHEEL_DELTA);
        return 0;
    }
    case WM_SYSKEYDOWN:
        if (wp == VK_RETURN) {
            if (!(lp & (1u << 30))) set_fullscreen(h, !g_fullscreen);
            return 0;
        }
        // fall through
    case WM_KEYDOWN:
    case WM_KEYUP: case WM_SYSKEYUP: {
        bool down = msg == WM_KEYDOWN || msg == WM_SYSKEYDOWN;
        if (wp == VK_F4 && (GetKeyState(VK_MENU) & 0x8000)) break;  // keep Alt+F4
        if (wp >= 256) break;
        bool repeat = down && (lp & (1 << 30));
        unsigned scan = lp >> 16 & 0x1ff;
        // A field may open or close between a key press and its release.
        if (down && text_input_active()) {
            high = 0;
            if (game_down[wp]) {
                if (repeat) return 0;
                game_key((unsigned)wp, false, false);  // a new press: its release was missed
                game_down[wp] = false;
            }
            game_scan[scan] = false;
            if (wp == VK_BACK || (!repeat && (wp == VK_RETURN || wp == VK_ESCAPE)))
                text_input_key((unsigned)wp);
            return 0;
        }
        // Text fields get first refusal. Only a fresh press outside a field
        // opens Social. Its repeat and release are unowned by the game.
        if (wp == VK_F7 && msg == WM_KEYDOWN && !repeat &&
            GetEnvironmentVariableW(L"LIGHTKEEPER_ROLE", NULL, 0)) {
            if (game_down[wp]) {
                game_key((unsigned)wp, false, false);
                game_down[wp] = false;
            }
            game_scan[scan] = false;
            social_open(h);
            return 0;
        }
        if (!down) game_scan[scan] = false;
        if ((!down || repeat) && !game_down[wp]) return 0;
        game_down[wp] = down;
        if (scan) game_scan[scan] = down;
        game_key((unsigned)wp, down, repeat);
        return 0;
    }
    }
    return DefWindowProcW(h, msg, wp, lp);
}

typedef struct { int w, h; bool fullscreen; } win_args;

static DWORD WINAPI window_thread(void *p) {
    win_args *a = p;
    g_rollback_pending = false;
    g_fullscreen = false;
    WNDCLASSEXW wc = { sizeof wc };
    wc.style = CS_HREDRAW | CS_VREDRAW;
    wc.lpfnWndProc = wndproc;
    wc.hInstance = GetModuleHandleW(NULL);
    wc.hCursor = LoadCursorW(NULL, (LPCWSTR)IDC_ARROW);
    wc.hbrBackground = (HBRUSH)GetStockObject(BLACK_BRUSH);
    wc.lpszClassName = L"DrLoaderWindow";
    RegisterClassExW(&wc);
    RECT r = { 0, 0, a->w, a->h };
    DWORD style = WS_OVERLAPPEDWINDOW;
    AdjustWindowRect(&r, style, FALSE);
    g_hwnd = CreateWindowExW(0, wc.lpszClassName, title, style, CW_USEDEFAULT, CW_USEDEFAULT,
                             r.right - r.left, r.bottom - r.top, NULL, NULL, wc.hInstance, NULL);
    if (g_hwnd) {
        RECT c;
        if (event_root && event_root[0] && event_timer_start(&event_clock, g_hwnd, event_timer)) {
            update_events(g_hwnd);
        }
        GetClientRect(g_hwnd, &c);
        g_cw = c.right; g_ch = c.bottom;
        ShowWindow(g_hwnd, SW_SHOWNORMAL);  // the first call may follow STARTUPINFO (e.g. minimized)
        ShowWindow(g_hwnd, SW_SHOWNORMAL);
        if (a->fullscreen) set_fullscreen(g_hwnd, true);
        GetClientRect(g_hwnd, &c);
        g_cw = c.right; g_ch = c.bottom;
    }
    SetEvent(g_ready);
    MSG msg;
    while (GetMessageW(&msg, NULL, 0, 0) > 0) {
        TranslateMessage(&msg);
        DispatchMessageW(&msg);
    }
    event_stop(g_hwnd);
    social_close();
    return 0;
}

bool window_open(int w, int h, bool fullscreen) {
    static win_args a;
    a.w = w; a.h = h; a.fullscreen = fullscreen;
    g_req_w = w; g_req_h = h;
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    g_ready = CreateEventW(NULL, TRUE, FALSE, NULL);
    if (!g_ready) { LOGE("window: CreateEvent failed (%lu)", GetLastError()); return false; }
    HANDLE th = CreateThread(NULL, 0, window_thread, &a, 0, NULL);
    if (!th) {
        LOGE("window: CreateThread failed (%lu)", GetLastError());
        CloseHandle(g_ready); g_ready = NULL;
        return false;
    }
    CloseHandle(th);
    WaitForSingleObject(g_ready, INFINITE);
    CloseHandle(g_ready); g_ready = NULL;
    if (!g_hwnd) { LOGE("window: CreateWindow failed (%lu)", GetLastError()); return false; }
    LOGI("window: %dx%d client area, HWND %p", (int)g_cw, (int)g_ch, (void *)g_hwnd);
    return true;
}
void *window_hwnd(void) { return g_hwnd; }
void window_size(int *w, int *h) {
    *w = g_cw > 0 ? g_cw : g_req_w;
    *h = g_ch > 0 ? g_ch : g_req_h;
}
bool window_closed(void) { return g_closed != 0; }
bool window_take_resize(void) { return InterlockedExchange(&g_resize_pending, 0) != 0; }
