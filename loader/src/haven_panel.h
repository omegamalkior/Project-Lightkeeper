// Optional local Haven subtitles. All calls run on the window thread. -AA -A
#pragma once
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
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

// The publisher writes one terminated UTF-16 string and zeroes the tail.
static int haven_valid_text(const WCHAR *s) {
    const size_t n = sizeof haven_caption / sizeof *haven_caption;
    size_t i = 0;
    while (i < n && s[i]) {
        WCHAR c = s[i++];
        if (c >= 0xd800 && c <= 0xdbff) {
            if (i == n || s[i] < 0xdc00 || s[i] > 0xdfff) return 0;
            ++i;
        } else if (c >= 0xdc00 && c <= 0xdfff) return 0;
    }
    if (i == n) return 0;
    // Check the full padding in a loop the compiler can vectorize.
    WCHAR tail = 0;
    while (++i < n) tail |= s[i];
    return tail == 0;
}

static void haven_refresh(HWND h) {
    if (!haven_page) return;
    LONG seq = InterlockedCompareExchange(&haven_page->version, 0, 0);
    if (!seq || (seq & 1) || InterlockedCompareExchange(&haven_page->attaching, 0, 0))
        goto blank;
    if (seq == haven_version) {
        // Publication or reattachment can start during the comparison too.
        if (memcmp(haven_caption, haven_page->text, sizeof haven_caption) ||
            InterlockedCompareExchange(&haven_page->version, 0, 0) != seq ||
            InterlockedCompareExchange(&haven_page->attaching, 0, 0)) goto blank;
    } else {
        WCHAR text[4090];
        memcpy(text, haven_page->text, sizeof text);
        if (!haven_valid_text(text) ||
            InterlockedCompareExchange(&haven_page->version, 0, 0) != seq ||
            InterlockedCompareExchange(&haven_page->attaching, 0, 0)) goto blank;
        haven_version = seq;
        memcpy(haven_caption, text, sizeof text);
        SetWindowTextW(haven_label, text);
    }
    if (!haven_caption[0] || IsIconic(h) || !IsWindowVisible(h)) {
        if (IsWindowVisible(haven_label)) ShowWindow(haven_label, SW_HIDE);
        return;
    }
    RECT client, box;
    GetClientRect(h, &client);
    if (client.right < 120 || client.bottom < 100) { ShowWindow(haven_label, SW_HIDE); return; }
    int width = client.right - 36;
    if (width > 900) width = 900;
    SetRect(&box, 0, 0, width-12, 0);
    HDC dc = GetDC(haven_label);
    HGDIOBJ old = haven_font ? SelectObject(dc, haven_font) : NULL;
    DrawTextW(dc, haven_caption, -1, &box, DT_CALCRECT | DT_WORDBREAK | DT_NOPREFIX);
    if (old) SelectObject(dc, old);
    ReleaseDC(haven_label, dc);
    int height = box.bottom+14;
    if (height > client.bottom-30) height = client.bottom-30;
    POINT pt = {(client.right-width)/2, client.bottom-height-22};
    ClientToScreen(h, &pt);
    SetWindowPos(haven_label, NULL, pt.x, pt.y, width, height,
                 SWP_NOZORDER | SWP_NOACTIVATE | SWP_SHOWWINDOW);
    return;
blank:
    // The key handler consults this same caption. Do not leave it actionable.
    haven_version = seq;  // Wait for a fresh publication before displaying text.
    if (haven_caption[0]) {
        haven_caption[0] = 0;
        SetWindowTextW(haven_label, L"");
    }
    if (IsWindowVisible(haven_label)) ShowWindow(haven_label, SW_HIDE);
}

static void haven_close(HWND h) {
    if (!haven_page) return;
    KillTimer(h, HAVEN_TIMER);
    DestroyWindow(haven_label);
    if (haven_font) DeleteObject(haven_font);
    UnmapViewOfFile(haven_page);
    haven_page = NULL;
}
