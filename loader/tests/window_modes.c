// Headless Win32 mode regression. From loader/ with LLVM MinGW:
// clang -O2 -ffunction-sections tests/window_modes.c -Wl,--gc-sections -lgdi32 -o window_modes.exe
#define _WIN32_WINNT 0x0a00
#define NTDDI_VERSION 0x0a000002
#include "../src/common.h"
#include <windows.h>
#include <windowsx.h>
#include <string.h>
#define CHECK(x) do { if (!(x)) return __LINE__; } while (0)

static DWORD style = WS_OVERLAPPEDWINDOW | WS_VISIBLE;
static RECT bounds = {100, 80, 1380, 800};
static const RECT monitor = {-2560, 0, 0, 1080};
static bool no_monitor, fail_pos, fail_restore;
static int changes;
static BOOL snapshot(WINDOWPLACEMENT *p) {
    p->showCmd = SW_SHOWNORMAL;
    p->rcNormalPosition = bounds;
    return TRUE;
}
static BOOL restore(const WINDOWPLACEMENT *p) {
    if (fail_restore) { fail_restore = false; return FALSE; }
    bounds = p->rcNormalPosition;
    return TRUE;
}
static LONG_PTR replace_style(DWORD next) {
    DWORD old = style;
    style = next;
    return old;
}
static BOOL position(int x, int y, int w, int h, UINT flags) {
    changes++;
    if (fail_pos) { fail_pos = false; return FALSE; }
    if (!(flags & SWP_NOSIZE)) bounds = (RECT){x,y,x+w,y+h};
    return TRUE;
}
#undef GetWindowLongPtrW
#undef SetWindowLongPtrW
static DWORD read_style(void) { return style; }
#define GetWindowLongPtrW(h,i) read_style()
#define SetWindowLongPtrW(h,i,s) replace_style(s)
#define GetWindowPlacement(h,p) snapshot(p)
#define SetWindowPlacement(h,p) restore(p)
#define MonitorFromWindow(h,f) ((HMONITOR)1)
#define GetMonitorInfoW(h,p) (no_monitor ? FALSE : ((p)->rcMonitor = monitor, TRUE))
#define SetWindowPos(h,z,x,y,w,d,f) position(x,y,w,d,f)
#include "../src/window.c"
void log_msg(int level, const char *tag, const char *fmt, ...) {}
volatile LONG g_vk_capture_now;
bool text_input_active(void) { return false; }
void text_input_key(unsigned key) {}
void text_input_char(uint32_t c) {}
void input_touch(int a, float x, float y) {}
void input_scroll(float x, float y, float z) {}
void input_key(int k, bool down, int repeat) {}
int input_keycode_from_vk(unsigned k) { return 0; }
bool input_touch_key(unsigned k, bool down) { return false; }

int main(void) {
    HWND h = (HWND)(uintptr_t)1;
    RECT initial = bounds;
    DWORD normal = style;
    int sizes[][2] = {{1280,720}, {1024,768}, {2560,720}, {1280,720}};
    for (int i = 0; i < 4; ++i) {
        int w, hgt;
        wndproc(h, WM_SIZE, SIZE_RESTORED, MAKELPARAM(sizes[i][0], sizes[i][1]));
        window_size(&w, &hgt);
        CHECK(w == sizes[i][0] && hgt == sizes[i][1]);
        CHECK(window_take_resize() && !window_take_resize());
    }
    no_monitor = true;
    set_fullscreen(h, true);
    CHECK(!g_fullscreen && changes == 0 && style == normal);
    no_monitor = false;
    fail_pos = true;
    set_fullscreen(h, true);
    CHECK(!g_fullscreen && style == normal && !memcmp(&initial, &bounds, sizeof bounds));
    for (int i = 0; i < 2; i++) {
        set_fullscreen(h, true);
        CHECK(g_fullscreen && !(style & WS_OVERLAPPEDWINDOW));
        CHECK(!memcmp(&monitor, &bounds, sizeof bounds));
        fail_restore = true;
        set_fullscreen(h, false);
        CHECK(g_fullscreen && !(style & WS_OVERLAPPEDWINDOW));
        CHECK(!memcmp(&monitor, &bounds, sizeof bounds));
        set_fullscreen(h, false);
        CHECK(!g_fullscreen && style == normal && !memcmp(&initial, &bounds, sizeof bounds));
    }
    return 0;
}
