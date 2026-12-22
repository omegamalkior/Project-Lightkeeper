// Optional local dialogue panel, owned by the loader's window thread. -AA
#include <windows.h>
#include <stdbool.h>
#include <wchar.h>
#include <string.h>

static HWND panel;
static HFONT font;
static WCHAR source[MAX_PATH], request[MAX_PATH], pending[MAX_PATH];
static WCHAR caption[4096];
static char ticket[32];
static bool ready;

static LRESULT CALLBACK panel_proc(HWND h, UINT msg, WPARAM wp, LPARAM lp) {
    if (msg == WM_NCHITTEST) return HTTRANSPARENT;
    if (msg == WM_PAINT) {
        PAINTSTRUCT ps;
        HDC dc = BeginPaint(h, &ps);
        RECT r;
        GetClientRect(h, &r);
        FillRect(dc, &r, (HBRUSH)GetStockObject(BLACK_BRUSH));
        InflateRect(&r, -16, -10);
        SetTextColor(dc, RGB(242, 232, 194));
        SetBkMode(dc, TRANSPARENT);
        HGDIOBJ old = SelectObject(dc, font);
        DrawTextW(dc, caption, -1, &r, DT_WORDBREAK | DT_NOPREFIX);
        SelectObject(dc, old);
        EndPaint(h, &ps);
        return 0;
    }
    return DefWindowProcW(h, msg, wp, lp);
}

void haven_open(HWND owner) {
    WCHAR path[MAX_PATH];
    DWORD n = GetEnvironmentVariableW(L"LIGHTKEEPER_HAVEN_PANEL", path, MAX_PATH);
    if (!n || n > MAX_PATH - 20) return;
    swprintf(source, MAX_PATH, L"%ls\\panel.txt", path);
    swprintf(request, MAX_PATH, L"%ls\\advance.txt", path);
    swprintf(pending, MAX_PATH, L"%ls\\advance.tmp", path);
    WNDCLASSW wc = {0};
    wc.lpfnWndProc = panel_proc;
    wc.hInstance = GetModuleHandleW(NULL);
    wc.lpszClassName = L"DrHavenPanel";
    if (!RegisterClassW(&wc)) return;
    panel = CreateWindowExW(WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT,
                            wc.lpszClassName, L"", WS_POPUP, 0,0,0,0, owner,
                            NULL, wc.hInstance, NULL);
    if (!panel) return;
    font = CreateFontW(-19,0,0,0,FW_MEDIUM,0,0,0,DEFAULT_CHARSET,0,0,0,0,L"Segoe UI");
    SetTimer(owner, 817, 120, NULL);
}

static bool read_prompt(WCHAR *out, char *id) {
    HANDLE f = CreateFileW(source, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_DELETE,
                           NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (f == INVALID_HANDLE_VALUE) return false;
    char bytes[8192];
    DWORD n = 0;
    FILETIME modified, now;
    bool ok = GetFileTime(f,NULL,NULL,&modified) && ReadFile(f,bytes,sizeof bytes,&n,NULL);
    CloseHandle(f);
    if (!ok || n <= 33 || n >= sizeof bytes || bytes[32] != '\n') return false;
    GetSystemTimeAsFileTime(&now);
    ULARGE_INTEGER a,b;
    memcpy(&a,&now,sizeof a);
    memcpy(&b,&modified,sizeof b);
    if (a.QuadPart > b.QuadPart + 40000000ULL) return false;
    int len = MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,bytes+33,(int)n-33,out,4095);
    if (!len) return false;
    out[len] = 0;
    memcpy(id,bytes,32);
    return true;
}

void haven_tick(HWND owner) {
    WCHAR next[4096];
    char id[32];
    if (!panel) return;
    if (GetForegroundWindow() != owner || IsIconic(owner) || !read_prompt(next,id)) {
        ready = false;
        ShowWindow(panel, SW_HIDE);
        return;
    }
    if (memcmp(ticket,id,32)) {
        memcpy(ticket,id,32);
        ready = true;
    } else if (!IsWindowVisible(panel)) ready = true;
    bool changed = wcscmp(next,caption) != 0;
    if (changed) wcscpy(caption,next);
    RECT r;
    GetClientRect(owner,&r);
    int width = r.right > 932 ? 900 : r.right-32;
    if (width < 180) { ShowWindow(panel,SW_HIDE); return; }
    RECT text = {0,0,width-32,0};
    HDC dc = GetDC(panel);
    HGDIOBJ old = SelectObject(dc,font);
    DrawTextW(dc,caption,-1,&text,DT_CALCRECT | DT_WORDBREAK | DT_NOPREFIX);
    SelectObject(dc,old);
    ReleaseDC(panel,dc);
    int height = text.bottom+20;
    POINT p = {(r.right-width)/2,r.bottom > height+40 ? r.bottom-height-40 : 0};
    ClientToScreen(owner,&p);
    SetWindowPos(panel,NULL,p.x,p.y,width,height,SWP_NOACTIVATE | SWP_SHOWWINDOW | SWP_NOZORDER);
    if (changed) InvalidateRect(panel,NULL,FALSE);
}

bool haven_key(bool first_down) {
    if (!panel || !IsWindowVisible(panel)) return false;
    if (!first_down || !ready) return true;
    HANDLE f = CreateFileW(pending,GENERIC_WRITE,0,NULL,CREATE_ALWAYS,FILE_ATTRIBUTE_NORMAL,NULL);
    if (f == INVALID_HANDLE_VALUE) return true;
    DWORD n = 0;
    bool ok = WriteFile(f,ticket,32,&n,NULL) && n == 32;
    CloseHandle(f);
    if (ok && MoveFileExW(pending,request,MOVEFILE_REPLACE_EXISTING)) ready = false;
    return true;
}
