// Optional local chest prompt. All UI work stays on the loader's window thread. -AA
#pragma once
#include <stdlib.h>
#include <wchar.h>

#define CHEST_TIMER 0x4843
enum { CHEST_HIDDEN, CHEST_READY, CHEST_OPENED, CHEST_RETRY, CHEST_STALE };
typedef struct {
    volatile LONG version, request, mode, xp, beat;
} ChestPage;
_Static_assert(sizeof(ChestPage) == 20, "server/haven_chest.py mapping");

static ChestPage *chest_page;
static HWND chest_view;
static HFONT chest_title, chest_detail;
static LONG chest_version, chest_down, chest_mode, chest_xp, chest_beat;
static ULONGLONG chest_seen;
static bool chest_key_held;

static bool chest_actionable(void) {
    return chest_view && IsWindowVisible(chest_view) &&
           (chest_mode == CHEST_READY || chest_mode == CHEST_RETRY);
}

static void chest_open(LONG displayed) {
    if (chest_actionable() && displayed && displayed == chest_version)
        InterlockedExchange(&chest_page->request, displayed);
}

static bool chest_key(bool down, bool repeat) {
    // Let the game keep F9 away from this chest. Consume the matching release
    // even if the prompt disappeared between the two events.
    if (!down) {
        bool held = chest_key_held;
        chest_key_held = false;
        return held;
    }
    if (repeat) return chest_key_held;
    if (!chest_actionable()) return false;
    chest_key_held = true;
    chest_open(chest_version);
    return true;
}

static void chest_rect(HDC dc, int x, int y, int width, int height, COLORREF color) {
    RECT box = {x, y, x + width, y + height};
    SetDCBrushColor(dc, color);
    FillRect(dc, &box, (HBRUSH)GetStockObject(DC_BRUSH));
}

static void chest_paint(HDC dc) {
    const COLORREF ink = RGB(17,27,39), white = RGB(238,245,250);
    bool opened = chest_mode == CHEST_OPENED;
    COLORREF accent = opened ? RGB(124,231,193) : RGB(255,200,101);
    if (chest_mode == CHEST_STALE || chest_mode == CHEST_RETRY) accent = RGB(255,151,137);
    chest_rect(dc, 0, 0, 282, 68, ink);
    chest_rect(dc, 0, 0, 3, 68, accent);
    // Original two-state chest icon. No game textures or text assets.
    chest_rect(dc, 20, opened ? 14 : 22, 36, 9, accent);
    chest_rect(dc, 20, 33, 36, 16, accent);
    chest_rect(dc, 23, 36, 30, 10, ink);
    chest_rect(dc, 35, opened ? 37 : 29, 6, 9, accent);
    if (opened) {
        chest_rect(dc, 31, 26, 3, 4, accent);
        chest_rect(dc, 42, 25, 3, 4, accent);
    }
    SetBkMode(dc, TRANSPARENT);
    HGDIOBJ old = SelectObject(dc, chest_title);
    SetTextColor(dc, white);
    const WCHAR *label = opened ? L"Haven chest opened" : L"Haven chest";
    TextOutW(dc, 71, 11, label, (int)wcslen(label));
    SelectObject(dc, chest_detail);
    SetTextColor(dc, accent);
    WCHAR detail[64];
    if (opened) swprintf(detail, 64, L"%ld Team XP  \x2022  Saved", chest_xp);
    else if (chest_mode == CHEST_RETRY) wcscpy(detail, L"Save failed  \x2022  F9 to retry");
    else if (chest_mode == CHEST_STALE) wcscpy(detail, L"Check save and restart");
    else swprintf(detail, 64, L"F9  Open  \x2022  %ld Team XP", chest_xp);
    TextOutW(dc, 72, 37, detail, (int)wcslen(detail));
    SelectObject(dc, old);
}

static LRESULT CALLBACK chest_proc(HWND h, UINT msg, WPARAM wp, LPARAM lp) {
    switch (msg) {
    case WM_MOUSEACTIVATE: return MA_NOACTIVATE;
    case WM_LBUTTONDOWN: chest_down = chest_version; return 0;
    case WM_LBUTTONUP: chest_open(chest_down); chest_down = 0; return 0;
    case WM_PAINT: {
        PAINTSTRUCT ps;
        HDC dc = BeginPaint(h, &ps);
        chest_paint(dc);
        EndPaint(h, &ps);
        return 0;
    }
    }
    return DefWindowProcW(h, msg, wp, lp);
}

static void chest_refresh(HWND h) {
    if (!chest_page) return;
    ULONGLONG now = GetTickCount64();
    LONG beat = chest_page->beat;
    if (beat != chest_beat) { chest_beat = beat; chest_seen = now; }
    LONG version = InterlockedCompareExchange(&chest_page->version, 0, 0);
    if (version && !(version & 1) && version != chest_version) {
        LONG mode = chest_page->mode, xp = chest_page->xp;
        if (InterlockedCompareExchange(&chest_page->version, 0, 0) == version) {
            chest_version = version;
            chest_down = 0;
            chest_mode = mode;
            chest_xp = xp;
            InvalidateRect(chest_view, NULL, FALSE);
        }
    }
    RECT box;
    GetClientRect(h, &box);
    if (!chest_seen || now - chest_seen > 2000 || chest_mode <= CHEST_HIDDEN ||
        chest_mode > CHEST_STALE || IsIconic(h) || !IsWindowVisible(h) ||
        box.right < 310 || box.bottom < 110) {
        if (IsWindowVisible(chest_view)) ShowWindow(chest_view, SW_HIDE);
        return;
    }
    POINT p = {box.right - 300, (box.bottom - 68) / 2};
    ClientToScreen(h, &p);
    SetWindowPos(chest_view, NULL, p.x, p.y, 282, 68,
                 SWP_NOZORDER | SWP_NOACTIVATE | SWP_SHOWWINDOW);
}

static void chest_close(HWND h) {
    KillTimer(h, CHEST_TIMER);
    if (chest_view) DestroyWindow(chest_view);
    if (chest_title) DeleteObject(chest_title);
    if (chest_detail) DeleteObject(chest_detail);
    if (chest_page) UnmapViewOfFile(chest_page);
    chest_page = NULL;
    chest_view = NULL;
    chest_key_held = false;
    chest_title = chest_detail = NULL;
}

static void chest_start(HWND h) {
    extern int g_net_server_port;
    const char *enabled = getenv("LIGHTKEEPER_HAVEN_CHEST");
    if (!enabled || strcmp(enabled, "1") || g_net_server_port <= 0) return;
    WCHAR name[64];
    swprintf(name, 64, L"Local\\LightkeeperChest%d", g_net_server_port);
    HANDLE map = OpenFileMappingW(FILE_MAP_WRITE, FALSE, name);
    if (!map) { LOGW("Haven chest: start the local chest server first"); return; }
    chest_page = MapViewOfFile(map, FILE_MAP_WRITE, 0, 0, sizeof(ChestPage));
    CloseHandle(map);
    if (!chest_page) return;
    chest_beat = chest_page->beat;
    WNDCLASSW cls = {0};
    cls.hInstance = GetModuleHandleW(NULL);
    cls.lpszClassName = L"LightkeeperHavenChest";
    cls.lpfnWndProc = chest_proc;
    cls.hCursor = LoadCursorW(NULL, (LPCWSTR)IDC_HAND);
    RegisterClassW(&cls);
    chest_title = CreateFontW(-19,0,0,0,FW_SEMIBOLD,0,0,0,DEFAULT_CHARSET,0,0,0,0,L"Segoe UI");
    chest_detail = CreateFontW(-16,0,0,0,FW_NORMAL,0,0,0,DEFAULT_CHARSET,0,0,0,0,L"Segoe UI");
    chest_view = CreateWindowExW(WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW, cls.lpszClassName,
        L"Haven chest", WS_POPUP, 0, 0, 0, 0, h, NULL, cls.hInstance, NULL);
    if (!chest_view || !SetTimer(h, CHEST_TIMER, 100, NULL)) { chest_close(h); return; }
    LOGI("Haven chest connected");
}
