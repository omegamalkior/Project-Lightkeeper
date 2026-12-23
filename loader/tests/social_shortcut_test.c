// Standalone offline test. Use the release's message-only window and text handlers.
#include <windows.h>
static unsigned launches;
static BOOL WINAPI count_launch(LPCWSTR exe, LPWSTR cmd, LPSECURITY_ATTRIBUTES proc,
        LPSECURITY_ATTRIBUTES thread, BOOL inherit, DWORD flags, LPVOID env, LPCWSTR cwd,
        LPSTARTUPINFOW startup, LPPROCESS_INFORMATION result) {
    launches++;
    return FALSE; // Never run a program in this test.
}

#define CreateProcessW count_launch
#define main text_input_test_main
#include "text_input_test.c"
#undef main
#undef CreateProcessW

static void key_pair(HWND h, unsigned vk) {
    SendMessageW(h, WM_KEYDOWN, vk, 1);
    SendMessageW(h, WM_KEYUP, vk, 0xc0000001);
}

int main(void) {
    WNDCLASSW wc = {0};
    wc.lpfnWndProc = wndproc;
    wc.lpszClassName = L"SocialShortcutProbe";
    wc.hInstance = GetModuleHandleW(NULL);
    CHECK(RegisterClassW(&wc));
    HWND h = CreateWindowW(wc.lpszClassName, L"", 0, 0, 0, 0, 0, HWND_MESSAGE,
                           NULL, wc.hInstance, NULL);
    CHECK(h);
    SetEnvironmentVariableW(L"LIGHTKEEPER_ROLE", NULL);
    SetEnvironmentVariableW(L"LIGHTKEEPER_PANEL", L"test-panel.py");
    SetEnvironmentVariableW(L"LIGHTKEEPER_PYTHONW", L"test-only.exe");
    key_pair(h, VK_F7);
    CHECK(gameplay_keys == 2 && !gameplay_held && !launches);
    SetEnvironmentVariableW(L"LIGHTKEEPER_ROLE", L"11");
    key_pair(h, VK_F8);
    CHECK(gameplay_keys == 4 && !gameplay_held && !launches);

    jmeth show = { .name = "showInputView" };
    jval args[1] = {0};
    g_on_text = changed_any;
    g_on_finish = finish;
    CHECK(h_show(&show, NULL, args).z && text_input_active());
    SendMessageW(h, WM_CHAR, 'x', 1);
    key_pair(h, VK_F7);
    CHECK(!launches && gameplay_keys == 4 && text_input_active());
    CHECK(g_len == 1 && g_text[0] == 'x');
    h_close(&show, NULL, args);
    CHECK(!text_input_active());

    SendMessageW(h, WM_KEYDOWN, VK_F7, 1);
    SendMessageW(h, WM_KEYDOWN, VK_F7, 0x40000001);
    SendMessageW(h, WM_KEYUP, VK_F7, 0xc0000001);
#ifdef SOCIAL_BASELINE
    CHECK(!launches && gameplay_keys == 7 && !gameplay_held);
#else
    CHECK(launches == 1 && gameplay_keys == 4 && !gameplay_held);
    // A prior game-owned F7 press (e.g. Alt+F7) must release immediately
    // before Social opens, and later F7 repeats/release must not leak.
    SendMessageW(h, WM_SYSKEYDOWN, VK_F7, 1);
    CHECK(gameplay_keys == 5 && gameplay_held == 1 && launches == 1);
    SendMessageW(h, WM_KEYDOWN, VK_F7, 1);
    CHECK(launches == 2 && gameplay_keys == 6 && !gameplay_held);
    SendMessageW(h, WM_KEYDOWN, VK_F7, 0x40000001);
    SendMessageW(h, WM_KEYUP, VK_F7, 0xc0000001);
    CHECK(launches == 2 && gameplay_keys == 6 && !gameplay_held);
#endif
    DestroyWindow(h);
    puts("Social shortcut routing passed");
    return 0;
}
