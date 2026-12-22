// Optional local Haven subtitles. All calls run on the window thread. -AA
#pragma once
#include <stdint.h>
#include <stdlib.h>
#include <wchar.h>

#define HAVEN_TIMER 0x4856
typedef struct {
    LONG version, request, attaching;
    WCHAR text[4090];
} HavenPage;
_Static_assert(sizeof(HavenPage)==8192, "Haven mapping layout");
static HavenPage *haven_page;
static HWND haven_label;
static HFONT haven_font;
static LONG haven_version;
static WCHAR haven_caption[4090];

static void haven_start(HWND h) {
    const char *setting = getenv("LIGHTKEEPER_HAVEN_PANEL");
    if (!setting || strcmp(setting, "1")) return;
    const char *port = getenv("LIGHTKEEPER_HAVEN_PORT");
    wchar_t name[64];
    swprintf(name, 64, L"Local\\LightkeeperHavenV2_%d", port ? atoi(port) : 47000);
    HANDLE map = OpenFileMappingW(FILE_MAP_WRITE, FALSE, name);
    if (!map) { LOGW("Haven panel: start the trial server first"); return; }
    haven_page = MapViewOfFile(map, FILE_MAP_WRITE, 0, 0, sizeof(HavenPage));
    CloseHandle(map);
    if (!haven_page) return;
    haven_label = CreateWindowExW(WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT,
        L"STATIC", L"", WS_POPUP | WS_BORDER | SS_CENTER | SS_NOPREFIX,
        0, 0, 0, 0, h, NULL, GetModuleHandleW(NULL), NULL);
    if (!haven_label) { UnmapViewOfFile(haven_page); haven_page = NULL; return; }
    // A server may have outlived the previous client. Wait for a blank page
    // before accepting any caption or F8 request from this window.
    haven_caption[0] = 0;
    haven_version = 0;
    InterlockedExchange(&haven_page->attaching, 1);
    haven_font = CreateFontW(-21,0,0,0,FW_MEDIUM,0,0,0,DEFAULT_CHARSET,0,0,0,0,L"Segoe UI");
    if (haven_font) SendMessageW(haven_label, WM_SETFONT, (WPARAM)haven_font, FALSE);
    SetTimer(h, HAVEN_TIMER, 100, NULL);
    LOGI("Haven subtitle panel connected");
}

static void haven_refresh(HWND h) {
    if (!haven_page) return;
    if (InterlockedCompareExchange(&haven_page->attaching, 0, 0)) return;
    LONG seq = InterlockedCompareExchange(&haven_page->version, 0, 0);
    if (!seq || (seq & 1)) return;
    if (seq != haven_version) {
        WCHAR text[4090];
        memcpy(text, haven_page->text, sizeof text);
        text[4089] = 0;
        if (InterlockedCompareExchange(&haven_page->version, 0, 0) != seq) return;
        haven_version = seq;
        wcscpy(haven_caption, text);
        SetWindowTextW(haven_label, text);
    }
    if (!haven_caption[0] || IsIconic(h) || !IsWindowVisible(h)) {
        if (IsWindowVisible(haven_label)) ShowWindow(haven_label, SW_HIDE);
        return;
    }
    RECT client, box;
    GetClientRect(h, &client);
    if (client.right < 120 || client.bottom < 100) { ShowWindow(haven_label, SW_HIDE); return; }
    int width = min(900, client.right - 36);
    SetRect(&box, 0, 0, width-12, 0);
    HDC dc = GetDC(haven_label);
    HGDIOBJ old = haven_font ? SelectObject(dc, haven_font) : NULL;
    DrawTextW(dc, haven_caption, -1, &box, DT_CALCRECT | DT_WORDBREAK | DT_NOPREFIX);
    if (old) SelectObject(dc, old);
    ReleaseDC(haven_label, dc);
    int height = min(client.bottom-30, box.bottom+14);
    POINT pt = {(client.right-width)/2, client.bottom-height-22};
    ClientToScreen(h, &pt);
    SetWindowPos(haven_label, NULL, pt.x, pt.y, width, height,
                 SWP_NOZORDER | SWP_NOACTIVATE | SWP_SHOWWINDOW);
}

static void haven_close(HWND h) {
    if (!haven_page) return;
    KillTimer(h, HAVEN_TIMER);
    DestroyWindow(haven_label);
    if (haven_font) DeleteObject(haven_font);
    UnmapViewOfFile(haven_page);
    haven_page = NULL;
}
