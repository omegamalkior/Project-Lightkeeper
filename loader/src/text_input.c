// Text input: the engine's Java text field (com.netease.messiah.MessiahEditText) on the PC keyboard.
// The game opens the field with showInputView / showInputViewEx and closes it with closeInputView; the
// field reports back through OnTextChanged and OnInputFinish. window.c feeds the keyboard while
// text_input_active(). The window thread only edits the buffer and queues; the engine's callbacks run on
// a thread of their own, as they would come from Android's UI thread and not from the game's.
#include "jni.h"
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>

#define EDIT_CLASS "com/netease/messiah/MessiahEditText"
#define TEXT_MAX 4096  // bytes of UTF-8, with the terminator

typedef SYSV void (*on_text_fn)(void *env, jobj *self, jobj *text);
typedef SYSV void (*on_finish_fn)(void *env, jobj *self, jobj *text, uint8_t done);

typedef struct text_event {
    struct text_event *next;
    unsigned session;  // the showInputView call it belongs to
    bool finish;
    char text[];
} text_event;

static SRWLOCK g_lock = SRWLOCK_INIT;  // guards everything below; never held while calling the engine
static CONDITION_VARIABLE g_wake = CONDITION_VARIABLE_INIT;
static text_event *g_head, *g_tail;
static text_event *g_finish;  // allocated when the field opens, so finishing it cannot fail
static bool g_active;
static unsigned g_session;
static char g_text[TEXT_MAX];
static size_t g_len;
static size_t g_limit;  // the most UTF-16 units the field takes (setParamInt 4), 0 = no limit

static on_text_fn g_on_text;
static on_finish_fn g_on_finish;

jobj *android_singleton(const char *cls);

// ---- engine side ----
static DWORD WINAPI text_thread(void *arg) {
    (void)arg;
    jobj *self = android_singleton(EDIT_CLASS);
    for (;;) {
        AcquireSRWLockExclusive(&g_lock);
        while (!g_head) SleepConditionVariableSRW(&g_wake, &g_lock, INFINITE, 0);
        text_event *e = g_head;
        g_head = e->next;
        if (!g_head) g_tail = NULL;
        bool current = e->session == g_session;  // the game may have closed or reopened the field since
        ReleaseSRWLockExclusive(&g_lock);
        if (current) {
            // The text itself is not logged: it can be a chat message or a password.
            LOGD("text input: -> %s (%zu bytes)", e->finish ? "OnInputFinish" : "OnTextChanged", strlen(e->text));
            jobj *s = jni_new_string(e->text);
            if (e->finish) g_on_finish(g_jni_env, self, s, 1);  // 1: the engine releases its listener
            else g_on_text(g_jni_env, self, s);
        }
        free(e);
    }
}

static void queue_locked(bool finish) {
    text_event *e;
    if (finish) { e = g_finish; g_finish = NULL; }
    else e = malloc(sizeof *e + g_len + 1);
    if (!e) return;  // a lost change is made up for by the next one, or by the finish
    e->next = NULL;
    e->session = g_session;
    e->finish = finish;
    memcpy(e->text, g_text, g_len + 1);
    if (g_tail) g_tail->next = e; else g_head = e;
    g_tail = e;
    WakeConditionVariable(&g_wake);
}

static void set_text_locked(const char *text) {
    size_t n = strlen(text);
    if (n >= TEXT_MAX) {
        n = TEXT_MAX - 1;
        while (n && ((unsigned char)text[n] & 0xC0) == 0x80) n--;  // do not cut a character in half
    }
    memcpy(g_text, text, n);
    g_text[n] = 0;
    g_len = n;
}

// ---- keyboard side (window thread) ----
bool text_input_active(void) {
    AcquireSRWLockShared(&g_lock);
    bool active = g_active;
    ReleaseSRWLockShared(&g_lock);
    return active;
}

static size_t text_utf8(uint32_t c, char out[4]) {
    if (c < 0x80) { out[0] = (char)c; return 1; }
    if (c < 0x800) { out[0] = (char)(0xC0 | c >> 6); out[1] = (char)(0x80 | (c & 0x3F)); return 2; }
    if (c < 0x10000) {
        out[0] = (char)(0xE0 | c >> 12);
        out[1] = (char)(0x80 | (c >> 6 & 0x3F));
        out[2] = (char)(0x80 | (c & 0x3F));
        return 3;
    }
    out[0] = (char)(0xF0 | c >> 18);
    out[1] = (char)(0x80 | (c >> 12 & 0x3F));
    out[2] = (char)(0x80 | (c >> 6 & 0x3F));
    out[3] = (char)(0x80 | (c & 0x3F));
    return 4;
}

// The length as Android counts it: UTF-16 units.
static size_t utf16_len(const char *s) {
    size_t n = 0;
    for (; *s; s++) {
        unsigned char c = (unsigned char)*s;
        if ((c & 0xC0) != 0x80) n += c >= 0xF0 ? 2 : 1;
    }
    return n;
}

// A printable character (a whole code point: the caller joins UTF-16 surrogates).
void text_input_char(uint32_t c) {
    if (c < 0x20 || (c >= 0x7F && c < 0xA0) || (c >= 0xD800 && c < 0xE000) || c > 0x10FFFF) return;
    char u[4];
    size_t n = text_utf8(c, u);
    AcquireSRWLockExclusive(&g_lock);
    bool fits = g_len + n < TEXT_MAX && (!g_limit || utf16_len(g_text) + (c > 0xFFFF ? 2 : 1) <= g_limit);
    if (g_active && fits) {
        memcpy(g_text + g_len, u, n);
        g_len += n;
        g_text[g_len] = 0;
        queue_locked(false);
    }
    ReleaseSRWLockExclusive(&g_lock);
}

// Backspace, Enter and Esc. Both Enter and Esc finish with the current text; the field goes inactive
// here, before the engine hears about it, so key repeats cannot finish it twice.
void text_input_key(unsigned vk) {
    AcquireSRWLockExclusive(&g_lock);
    if (g_active) {
        if (vk == VK_BACK && g_len) {
            do g_len--; while (g_len && ((unsigned char)g_text[g_len] & 0xC0) == 0x80);
            g_text[g_len] = 0;
            queue_locked(false);
        } else if (vk == VK_RETURN || vk == VK_ESCAPE) {
            g_active = false;
            queue_locked(true);
        }
    }
    ReleaseSRWLockExclusive(&g_lock);
}

// ---- Java handlers ----
#define H(fn) static jval fn(jmeth *m, jobj *self, const jval *a)
#define RET_BOOL(v) do { jval r_ = { 0 }; r_.z = (v); return r_; } while (0)

// showInputView(String, int x10) / showInputViewEx(String, String, int x13), both -> opened. The first
// string is the field's current text. The integers (docs/text_input.md) are only logged: the game draws
// the text itself.
H(h_show) {
    char ints[256] = "";
    size_t o = 0;
    for (int i = 0; i < m->nargs && o < sizeof ints - 16; i++)
        if (m->argt[i] == 'I') o += (size_t)snprintf(ints + o, sizeof ints - o, " %d", a[i].i);
    const char *text = jni_str(a[0].l);
    text_event *spare = malloc(sizeof *spare + TEXT_MAX);
    bool ready = g_on_text && g_on_finish && spare;
    AcquireSRWLockExclusive(&g_lock);
    text_event *old = g_finish;  // left over if the last field was closed without finishing
    g_finish = spare;
    set_text_locked(text);
    size_t n = g_len;
    g_limit = 0;
    g_session++;
    g_active = ready;
    ReleaseSRWLockExclusive(&g_lock);
    free(old);
    LOGI("text input: %s (%zu bytes of text), ints:%s", m->name, n, ints);
    RET_BOOL(ready);
}
H(h_close) {
    AcquireSRWLockExclusive(&g_lock);
    g_active = false;
    g_session++;  // drops what is still queued
    ReleaseSRWLockExclusive(&g_lock);
    LOGI("text input: closeInputView");
    RET_BOOL(1);
}
// setParamInt(4, n): the maximum length. setParamChar(9, text): replaces the text; the game trims a text
// that is too long this way and shows the result when it comes back through OnTextChanged.
H(h_param) {
    if (m->argt[1] == 'L') {
        const char *text = jni_str(a[1].l);
        LOGI("text input: %s(%d, %zu bytes)", m->name, a[0].i, strlen(text));
        if (a[0].i == 9) {
            AcquireSRWLockExclusive(&g_lock);
            if (g_active) {
                set_text_locked(text);
                queue_locked(false);
            }
            ReleaseSRWLockExclusive(&g_lock);
        }
    } else {
        int v = m->argt[1] == 'Z' ? a[1].z : a[1].i;
        LOGI("text input: %s(%d, %d)", m->name, a[0].i, v);
        if (m->argt[1] == 'I' && a[0].i == 4) {
            AcquireSRWLockExclusive(&g_lock);
            g_limit = v > 0 ? (size_t)v : 0;
            ReleaseSRWLockExclusive(&g_lock);
        }
    }
    return (jval){ 0 };
}
H(h_no_keyboard) { return (jval){ 0 }; }  // getKeyboardLeft/Right: nothing covers the screen

void text_input_register(struct elf_lib *game) {
    g_on_text = (on_text_fn)elf_sym(game, "Java_com_netease_messiah_MessiahEditText_OnTextChanged");
    g_on_finish = (on_finish_fn)elf_sym(game, "Java_com_netease_messiah_MessiahEditText_OnInputFinish");
    jni_register(EDIT_CLASS, "showInputView", "*", h_show);
    jni_register(EDIT_CLASS, "showInputViewEx", "*", h_show);
    jni_register(EDIT_CLASS, "closeInputView", "*", h_close);
    jni_register(EDIT_CLASS, "setParamInt", "*", h_param);
    jni_register(EDIT_CLASS, "setParamBool", "*", h_param);
    jni_register(EDIT_CLASS, "setParamChar", "*", h_param);
    jni_register(EDIT_CLASS, "getKeyboardLeft", "*", h_no_keyboard);
    jni_register(EDIT_CLASS, "getKeyboardRight", "*", h_no_keyboard);
    if (!g_on_text || !g_on_finish) { LOGW("text input: MessiahEditText callbacks not exported"); return; }
    HANDLE t = CreateThread(NULL, 4 << 20, text_thread, NULL, 0, NULL);
    if (t) CloseHandle(t);
    else g_on_text = NULL;  // no thread to report from: showInputView then says it could not open
}
