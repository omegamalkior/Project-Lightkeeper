// A message-only window drives the real input handlers. Only JNI and game calls are mocked.
#include "../src/window.c"
#include <stdlib.h>

static bool fail_alloc;
static void *probe_malloc(size_t n) { return fail_alloc ? NULL : malloc(n); }
#define malloc probe_malloc
#include "../src/text_input.c"
#undef malloc

int g_log_level;
void *g_jni_env;
static int gameplay_keys, gameplay_held;
void log_msg(int level, const char *tag, const char *fmt, ...) {}
void input_touch(int action, float x, float y) {}
void input_scroll(float x, float y, float v) {}
void input_mouse(int action, float x, float y, int buttons) {}
void input_mouse_relative(float dx, float dy, int buttons) {}
void input_key(int code, bool down, int repeat) { gameplay_keys++; if (!repeat) gameplay_held += down ? 1 : -1; }
static bool touch_keys;
static int touch_held;
bool input_touch_key(unsigned vk, bool down) {
    static bool held;
    if (!touch_keys || vk != 'W') return false;
    touch_held += down - held;
    held = down;
    return true;
}
volatile LONG g_vk_capture_now, g_frame_generation_pause;
void render_upscale_change(void) {}
int input_keycode_from_vk(unsigned vk) { return vk; }
void *elf_sym(struct elf_lib *lib, const char *name) { return NULL; }
void jni_register(const char *cls, const char *name, const char *sig, jni_handler h) {}
jobj *android_singleton(const char *cls) { return NULL; }
jobj *jni_new_string(const char *s) {
    static jobj obj;
    obj.str = (char *)s;
    return &obj;
}
const char *jni_str(jobj *s) { return s ? s->str : ""; }

static HANDLE finished;
static unsigned changes, finishes, errors;
static const char *expected[] = { "L", "Lu", "Lux", "Lux\xf0\x9f\x98\x80", "Lux", "a", "ab", "abc", "xy", "xyz" };
static const char *expected_finish[] = { "Lux", "xyz" };
static SYSV void changed(void *env, jobj *self, jobj *s) {
    if (changes >= _countof(expected) || strcmp(s->str, expected[changes])) errors++;
    changes++;
}
static SYSV void changed_any(void *env, jobj *self, jobj *s) {}
static SYSV void finish(void *env, jobj *self, jobj *s, uint8_t done) {
    if (done != 1 || finishes >= _countof(expected_finish) || strcmp(s->str, expected_finish[finishes])) errors++;
    finishes++;
    SetEvent(finished);
}

#define CHECK(e) do { if (!(e)) { printf("failed line %d: %s\n", __LINE__, #e); return 1; } } while (0)

int main(void) {
    WNDCLASSW wc = {0};
    wc.lpfnWndProc = wndproc;
    wc.lpszClassName = L"InputProbe";
    wc.hInstance = GetModuleHandleW(NULL);
    CHECK(RegisterClassW(&wc));
    HWND h = CreateWindowW(wc.lpszClassName, L"", 0, 0, 0, 0, 0, HWND_MESSAGE, NULL, wc.hInstance, NULL);
    CHECK(h);
    finished = CreateEventW(NULL, FALSE, FALSE, NULL);
    CHECK(finished);
    g_on_text = changed;
    g_on_finish = finish;
    jmeth m = { .name = "showInputView" };
    jval args[1] = {0};
    fail_alloc = true;
    CHECK(!h_show(&m, NULL, args).z && !text_input_active());
    fail_alloc = false;

    // Close before starting the worker. The queued Q belongs to the previous field.
    CHECK(h_show(&m, NULL, args).z);
    SendMessageW(h, WM_CHAR, 'Q', 1);
    h_close(&m, NULL, args);
    CHECK(h_show(&m, NULL, args).z);
    HANDLE t = CreateThread(NULL, 4 << 20, text_thread, NULL, 0, NULL);
    CHECK(t);
    unsigned chars[] = { 'L', 'u', 'x', 0xd83d, 0xde00 };
    for (size_t i = 0; i < _countof(chars); i++) SendMessageW(h, WM_CHAR, chars[i], 1);
    CHECK(g_len == 7);
    SendMessageW(h, WM_KEYDOWN, VK_BACK, 1);
    SendMessageW(h, WM_KEYUP, VK_BACK, 0xc0000001);
    CHECK(!strcmp(g_text, "Lux"));

    // Finishing must use the reservation made at open, even under allocation failure.
    fail_alloc = true;
    SendMessageW(h, WM_KEYDOWN, VK_RETURN, 1);
    SendMessageW(h, WM_KEYDOWN, VK_RETURN, 0x40000001);
    SendMessageW(h, WM_KEYUP, VK_RETURN, 0xc0000001);
    CHECK(WaitForSingleObject(finished, 3000) == WAIT_OBJECT_0);
    CHECK(!text_input_active() && !gameplay_keys && !errors && changes == 5 && finishes == 1);
    fail_alloc = false;

    // At most three UTF-16 units: the surrogate pair does not fit after "ab", the "d" not after "abc".
    // Then the game replaces the text, as it does with one that is too long for it.
    jmeth limit = { .name = "setParamInt", .argt = "II", .nargs = 2 }, set = { .name = "setParamChar", .argt = "IL", .nargs = 2 };
    jobj xy = { .str = "xy" };
    CHECK(h_show(&m, NULL, args).z);
    h_param(&limit, NULL, (jval[]){ { .i = 4 }, { .i = 3 } });
    unsigned more[] = { 'a', 'b', 0xd83d, 0xde00, 'c', 'd' };
    for (size_t i = 0; i < _countof(more); i++) SendMessageW(h, WM_CHAR, more[i], 1);
    CHECK(!strcmp(g_text, "abc"));
    h_param(&set, NULL, (jval[]){ { .i = 9 }, { .l = &xy } });
    SendMessageW(h, WM_CHAR, 'z', 1);
    SendMessageW(h, WM_KEYDOWN, VK_RETURN, 1);
    CHECK(WaitForSingleObject(finished, 3000) == WAIT_OBJECT_0);
    CHECK(!text_input_active() && !gameplay_keys && !errors && changes == 10 && finishes == 2);

    // Keys held while the field opens stay with the game until they are released. The lParam values are
    // those of a real keyboard: W is scan code 0x11, Backspace 0x0e; bit 30 = already down, bit 31 = up.
    g_on_text = changed_any;
    enum { W = 0x110001, BS = 0x0e0001, REPEAT = 0x40000000 };
    const LPARAM UP = (LPARAM)0xc0000000u;
    jobj held = { .str = "held" };
    args[0].l = &held;
    gameplay_keys = 0;
    SendMessageW(h, WM_KEYDOWN, 'W', W);
    SendMessageW(h, WM_CHAR, 'w', W);
    SendMessageW(h, WM_KEYDOWN, VK_BACK, BS);
    SendMessageW(h, WM_CHAR, '\b', BS);
    CHECK(gameplay_keys == 2 && gameplay_held == 2);
    CHECK(h_show(&m, NULL, args).z);
    for (int i = 0; i < 3; i++) {
        SendMessageW(h, WM_KEYDOWN, 'W', W | REPEAT);
        SendMessageW(h, WM_CHAR, 'w', W | REPEAT);
    }
    CHECK(!strcmp(g_text, "held") && gameplay_keys == 2);
    for (int i = 0; i < 3; i++) {
        SendMessageW(h, WM_KEYDOWN, VK_BACK, BS | REPEAT);
        SendMessageW(h, WM_CHAR, '\b', BS | REPEAT);
    }
    CHECK(!strcmp(g_text, "held") && gameplay_keys == 2);
    // Another key types while W is still held.
    SendMessageW(h, WM_KEYDOWN, 'A', 0x1e0001);
    SendMessageW(h, WM_CHAR, 'a', 0x1e0001);
    SendMessageW(h, WM_KEYUP, 'A', 0x1e0001 | UP);
    CHECK(!strcmp(g_text, "helda") && gameplay_keys == 2);
    // The releases reach the game; fresh presses, and their repeats, are the field's.
    SendMessageW(h, WM_KEYUP, 'W', W | UP);
    SendMessageW(h, WM_KEYUP, VK_BACK, BS | UP);
    CHECK(gameplay_keys == 4 && gameplay_held == 0);
    SendMessageW(h, WM_KEYDOWN, VK_BACK, BS);
    SendMessageW(h, WM_KEYDOWN, 'W', W);
    SendMessageW(h, WM_CHAR, 'w', W);
    SendMessageW(h, WM_KEYDOWN, 'W', W | REPEAT);
    SendMessageW(h, WM_CHAR, 'w', W | REPEAT);
    CHECK(!strcmp(g_text, "heldww") && gameplay_keys == 4);
    // The field closes with W held: neither its repeats nor its release reach the game.
    h_close(&m, NULL, args);
    SendMessageW(h, WM_KEYDOWN, 'W', W | REPEAT);
    SendMessageW(h, WM_KEYUP, 'W', W | UP);
    SendMessageW(h, WM_KEYUP, VK_BACK, BS | UP);
    CHECK(gameplay_keys == 4);
    // Losing the focus releases a held key; pressed again in a field, it types.
    SendMessageW(h, WM_KEYDOWN, 'W', W);
    SendMessageW(h, WM_KILLFOCUS, 0, 0);
    CHECK(gameplay_keys == 6 && gameplay_held == 0);
    CHECK(h_show(&m, NULL, args).z);
    SendMessageW(h, WM_KEYDOWN, 'W', W);
    SendMessageW(h, WM_CHAR, 'w', W);
    CHECK(!strcmp(g_text, "heldw") && gameplay_keys == 6);
    h_close(&m, NULL, args);
    SendMessageW(h, WM_KEYUP, 'W', W | UP);
    // With --touch-keys a key is a finger: it is lifted by its release in a field and by the loss of the focus.
    touch_keys = true;
    SendMessageW(h, WM_KEYDOWN, 'W', W);
    CHECK(touch_held == 1 && gameplay_keys == 6);
    CHECK(h_show(&m, NULL, args).z);
    SendMessageW(h, WM_KEYDOWN, 'W', W | REPEAT);
    SendMessageW(h, WM_CHAR, 'w', W | REPEAT);
    SendMessageW(h, WM_KEYUP, 'W', W | UP);
    CHECK(touch_held == 0 && !strcmp(g_text, "held"));
    SendMessageW(h, WM_KEYDOWN, 'W', W);
    SendMessageW(h, WM_CHAR, 'w', W);
    SendMessageW(h, WM_KEYUP, 'W', W | UP);
    CHECK(touch_held == 0 && !strcmp(g_text, "heldw"));
    h_close(&m, NULL, args);
    SendMessageW(h, WM_KEYDOWN, 'W', W);
    SendMessageW(h, WM_KILLFOCUS, 0, 0);
    CHECK(touch_held == 0 && gameplay_keys == 6);
    DestroyWindow(h);
    CloseHandle(t);
    CloseHandle(finished);
    puts("PASS keyboard callbacks");
    return 0;
}
