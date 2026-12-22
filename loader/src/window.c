// The game window: a Win32 HWND owned by its own thread (message pump). It backs the ANativeWindow
// the engine receives, and the Vulkan bridge turns it into a VkSurfaceKHR.
#include "common.h"
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <windows.h>
#include <windowsx.h>

void input_touch(int action, float x, float y);
void input_scroll(float x, float y, float vscroll);
void input_key(int keycode, bool down, int repeat);
int input_keycode_from_vk(unsigned vk);

static HWND g_hwnd;
static HANDLE g_ready;
static volatile LONG g_closed;
static volatile LONG g_cw, g_ch;
static int g_req_w = 1280, g_req_h = 720;

// Optional drserver caption. Only use the local runtime, never the game files.
bool g_show_events;
static const wchar_t title[] = L"Destiny Rising (drloader)";
enum { EVENT_TIMER = 0x4556 };

static bool event_label(wchar_t *label, int capacity) {
    char path[1100], data[1024];
    int n = snprintf(path, sizeof path, "%s\\offline-events.txt", g_opt.data_root);
    if (n < 0 || n >= (int)sizeof path) return false;
    HANDLE file = CreateFileA(path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                              NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (file == INVALID_HANDLE_VALUE) return false;
    DWORD size = 0;
    BOOL ok = ReadFile(file, data, sizeof data - 1, &size, NULL);
    CloseHandle(file);
    if (!ok || !size || size == sizeof data - 1) return false;
    data[size] = 0;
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

// DispatchMessage calls this only for the caption timer. Other panels own
// their window messages and don't have to share a WM_TIMER case with us.
static void CALLBACK event_timer(HWND h, UINT msg, UINT_PTR id, DWORD tick) {
    if (g_show_events && id == EVENT_TIMER) update_events(h);
}

static LRESULT CALLBACK wndproc(HWND h, UINT msg, WPARAM wp, LPARAM lp) {
    switch (msg) {
    case WM_SIZE:
        if (wp == SIZE_MINIMIZED || !LOWORD(lp) || !HIWORD(lp)) return 0;  // keep the last real size
        InterlockedExchange(&g_cw, LOWORD(lp));
        InterlockedExchange(&g_ch, HIWORD(lp));
        return 0;
    case WM_CLOSE:
        LOGI("window: close requested");
        InterlockedExchange(&g_closed, 1);
        return 0;
    case WM_ERASEBKGND:
        return 1;  // Vulkan presents the whole client area
    // ---- input (M4): the mouse is one finger on the touchscreen ----
    case WM_LBUTTONDOWN:
        SetCapture(h);
        input_touch(0, (float)GET_X_LPARAM(lp), (float)GET_Y_LPARAM(lp));
        return 0;
    case WM_MOUSEMOVE:
        if (wp & MK_LBUTTON) input_touch(2, (float)GET_X_LPARAM(lp), (float)GET_Y_LPARAM(lp));
        return 0;
    case WM_LBUTTONUP:
        input_touch(1, (float)GET_X_LPARAM(lp), (float)GET_Y_LPARAM(lp));
        ReleaseCapture();
        return 0;
    case WM_CAPTURECHANGED:
        input_touch(1, -1, -1);  // ignored unless a touch is active: lifts the finger if capture is lost
        return 0;
    case WM_MOUSEWHEEL: {
        POINT pt = { GET_X_LPARAM(lp), GET_Y_LPARAM(lp) };
        ScreenToClient(h, &pt);
        input_scroll((float)pt.x, (float)pt.y, (float)GET_WHEEL_DELTA_WPARAM(wp) / WHEEL_DELTA);
        return 0;
    }
    case WM_KEYDOWN: case WM_SYSKEYDOWN:
    case WM_KEYUP: case WM_SYSKEYUP: {
        bool down = msg == WM_KEYDOWN || msg == WM_SYSKEYDOWN;
        if (wp == VK_F4 && (GetKeyState(VK_MENU) & 0x8000)) break;  // keep Alt+F4
        input_key(input_keycode_from_vk((unsigned)wp), down, down && (lp & (1 << 30)) ? 1 : 0);
        return 0;
    }
    }
    return DefWindowProcW(h, msg, wp, lp);
}

typedef struct { int w, h; } win_args;

static DWORD WINAPI window_thread(void *p) {
    win_args *a = p;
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
        if (g_show_events && SetTimer(g_hwnd, EVENT_TIMER, 1000, event_timer)) {
            update_events(g_hwnd);
        }
        GetClientRect(g_hwnd, &c);
        g_cw = c.right; g_ch = c.bottom;
        ShowWindow(g_hwnd, SW_SHOWNORMAL);  // the first call may follow STARTUPINFO (e.g. minimized)
        ShowWindow(g_hwnd, SW_SHOWNORMAL);
        GetClientRect(g_hwnd, &c);
        g_cw = c.right; g_ch = c.bottom;
    }
    SetEvent(g_ready);
    MSG msg;
    while (GetMessageW(&msg, NULL, 0, 0) > 0) {
        TranslateMessage(&msg);
        DispatchMessageW(&msg);
    }
    return 0;
}

bool window_open(int w, int h) {
    static win_args a;
    a.w = w; a.h = h;
    g_req_w = w; g_req_h = h;
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    g_ready = CreateEventW(NULL, TRUE, FALSE, NULL);
    CloseHandle(CreateThread(NULL, 0, window_thread, &a, 0, NULL));
    WaitForSingleObject(g_ready, INFINITE);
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
