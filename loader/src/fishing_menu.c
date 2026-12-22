// Opt-in native window menu for a local, single-player fishing inventory.
// No timer, network, input injection, or access to the server save.
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

#define FISHING_COMMAND 0x1280
static WCHAR offer[MAX_PATH], request[MAX_PATH], pending[MAX_PATH];
static BOOL enabled;

static BOOL filename(WCHAR *out, const WCHAR *folder, const WCHAR *name) {
    int n = swprintf(out, MAX_PATH, L"%ls\\%ls", folder, name);
    return n > 0 && n < MAX_PATH;
}

void fishing_attach(HWND window) {
    WCHAR folder[MAX_PATH];
    DWORD len = GetEnvironmentVariableW(L"LIGHTKEEPER_FISHING_DIR", folder, MAX_PATH);
    if (!len || len >= MAX_PATH || !filename(offer, folder, L"offer.txt") ||
        !filename(request, folder, L"request.txt") || !filename(pending, folder, L"request.next"))
        return;
    HMENU system = GetSystemMenu(window, FALSE);
    if (system) {
        enabled = AppendMenuW(system, MF_STRING, FISHING_COMMAND, L"Fishing &inventory");
    }
}

// The server sends a version and a list of labels with one-use choice
// numbers. A zero is information only. No quantities or rewards travel back.
static BOOL read_offer(HMENU menu, char version[33]) {
    HANDLE f = CreateFileW(offer, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_DELETE,
                           NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (f == INVALID_HANDLE_VALUE) return FALSE;
    char buf[32768];
    DWORD length = 0;
    BOOL ok = ReadFile(f, buf, sizeof buf, &length, NULL);
    CloseHandle(f);
    if (!ok || length < 34 || length >= sizeof buf || buf[length - 1] != '\n' ||
        memchr(buf, '\0', length)) return FALSE;
    buf[length] = '\0';
    if (buf[32] != '\n' || strspn(buf, "0123456789abcdef") != 32) return FALSE;
    memcpy(version, buf, 32);
    version[32] = '\0';
    char *line = buf + 33;
    while (*line) {
        char *end = strchr(line, '\n');
        if (!end) return FALSE;
        *end = '\0';
        size_t digits = strspn(line, "0123456789");
        if (!digits || digits > 4 || line[digits] != '\t') return FALSE;
        unsigned id = (unsigned)strtoul(line, NULL, 10);
        WCHAR label[256];
        if (!MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, line + digits + 1,
                                 -1, label, 256)) return FALSE;
        if (!AppendMenuW(menu, MF_STRING | (id ? MF_ENABLED : MF_GRAYED), id, label))
            return FALSE;
        line = end + 1;
    }
    return TRUE;
}

static BOOL submit(const char *version, unsigned choice) {
    char buf[48];
    int size = snprintf(buf, sizeof buf, "%s %u\n", version, choice);
    if (size <= 0 || size >= (int)sizeof buf) return FALSE;
    HANDLE f = CreateFileW(pending, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS,
                           FILE_ATTRIBUTE_NORMAL, NULL);
    if (f == INVALID_HANDLE_VALUE) return FALSE;
    DWORD written = 0;
    BOOL ok = WriteFile(f, buf, (DWORD)size, &written, NULL);
    CloseHandle(f);
    // Do not replace a pending transaction.
    if (ok && written == (DWORD)size && MoveFileW(pending, request)) return TRUE;
    DeleteFileW(pending);
    return FALSE;
}

static void notice(HWND window, POINT point, const WCHAR *message) {
    HMENU menu = CreatePopupMenu();
    if (!menu) return;
    AppendMenuW(menu, MF_GRAYED, 0, message);
    AppendMenuW(menu, MF_STRING, 1, L"Close");
    TrackPopupMenu(menu, TPM_RETURNCMD | TPM_NONOTIFY, point.x, point.y, 0, window, NULL);
    DestroyMenu(menu);
}

BOOL fishing_command(HWND window, WPARAM command) {
    if (!enabled || (command & 0xfff0) != FISHING_COMMAND) return FALSE;
    POINT point;
    if (!GetCursorPos(&point)) return TRUE;
    if (GetFileAttributesW(request) != INVALID_FILE_ATTRIBUTES) {
        notice(window, point, L"Waiting for the local inventory to update");
        return TRUE;
    }
    char version[33];
    HMENU menu = CreatePopupMenu();
    if (!menu) return TRUE;
    if (!read_offer(menu, version)) {
        DestroyMenu(menu);
        notice(window, point, L"No inventory available. Enter Haven first.");
        return TRUE;
    }
    AppendMenuW(menu, MF_SEPARATOR, 0, NULL);
    AppendMenuW(menu, MF_STRING, 10000, L"Close");
    unsigned choice = TrackPopupMenu(menu, TPM_RETURNCMD | TPM_NONOTIFY | TPM_RIGHTBUTTON,
                                     point.x, point.y, 0, window, NULL);
    DestroyMenu(menu);
    if (choice && choice < 10000 && !submit(version, choice))
        notice(window, point, L"Could not send the trade. Reopen the inventory.");
    return TRUE;
}
