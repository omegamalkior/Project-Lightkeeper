// --render-option NAME=VALUE and --upscale MODE: set the engine's own render options (RenderOptions, the same names that
// the game's scripts give to MRender.SetRenderOption). Off by default. Details: docs/upscaling.md.
//
// The engine keeps a list of values per option, each with a priority and a tag, and the highest priority counts. The
// scripts set theirs with priority 0, again and again; ours goes in once with priority 255 through the function behind
// MRender.SetRenderOptionByTag, so it stays. That function takes the value as text and calls no Python. No code of the
// game is changed. If the code does not look as expected, nothing is set and the log says so.
#include "render_options.h"
#include "fsr1.h"
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

extern bool g_fsr3;                   // fsr3_game.h, without the Vulkan headers
const char *fsr3_game_failure(void);

enum { MAX_OPTIONS = 32, PRIORITY = 255, TAG = 250, TEXT = 22 /* a short libc++ string */ };
typedef struct { char name[64], value[TEXT + 1]; uint8_t *prop; uint8_t want[16], seen[16]; size_t size; } option;
static option g_opts[MAX_OPTIONS];
static int g_nopts;
bool g_render_options;
static volatile LONG g_presented;

typedef union { struct { uint8_t size2; char s[23]; }; uint64_t align[3]; } cxx_string;  // libc++, short form
typedef SYSV int (*set_by_tag_fn)(void *manager, void *prop, const cxx_string *text, int priority, int tag);
typedef SYSV void (*parse_fn)(void *raw, const cxx_string *text);
typedef SYSV void (*get_fn)(void *prop, void *object, void *raw);
static set_by_tag_fn g_set;
static uint8_t **g_engine, **g_class;  // the variables that hold the engine and the description of RenderOptions

// Offsets in the engine (client 1.3.61482375); docs/upscaling.md says where each was read.
enum { ENGINE_OPTIONS = 0xc0, ENGINE_MANAGER = 0x7d0, CLASS_COUNT = 0x2c, CLASS_PROPS = 0xc8,
       PROP_GET = 0xb0, PROP_TYPE = 0xe8, PROP_NAME = 0xf0, NAME_LEN = 4, NAME_CHARS = 0xc,
       TYPE_NAME = 0x10, TYPE_SIZE = 0x20, TYPE_PLAIN = 0x24, TYPE_TEXT = 0x30, TEXT_PARSE = 0x28 };

static bool readable(const void *p, size_t n) {
    MEMORY_BASIC_INFORMATION m;
    if (!p || !VirtualQuery(p, &m, sizeof m) || m.State != MEM_COMMIT) return false;
    if (m.Protect & (PAGE_NOACCESS | PAGE_GUARD)) return false;
    return (const uint8_t *)p + n <= (const uint8_t *)m.BaseAddress + m.RegionSize;
}
static uint8_t *ptr_at(const uint8_t *p, size_t off) {
    uint8_t *v = NULL;
    if (readable(p + off, sizeof v)) memcpy(&v, p + off, sizeof v);
    return v;
}

static bool add(const char *name, size_t n, const char *value) {
    if (!n || n >= sizeof g_opts->name || !*value || strlen(value) > TEXT) return false;
    // the scripts' values arrive as Python text
    if (!_stricmp(value, "true") || !_stricmp(value, "on")) value = "True";
    if (!_stricmp(value, "false") || !_stricmp(value, "off")) value = "False";
    int i = 0;
    while (i < g_nopts && (strlen(g_opts[i].name) != n || memcmp(g_opts[i].name, name, n))) i++;
    if (i == MAX_OPTIONS) return false;
    if (i == g_nopts) g_nopts++;
    snprintf(g_opts[i].name, sizeof g_opts->name, "%.*s", (int)n, name);
    snprintf(g_opts[i].value, sizeof g_opts->value, "%s", value);
    return g_render_options = true;
}
bool render_option_add(const char *spec) {
    const char *eq = strchr(spec, '=');
    return eq && add(spec, (size_t)(eq - spec), eq + 1);
}

// The scale of each side. All of them give even sizes at 720 and 1080 lines.
static const struct { const char *mode, *scale; bool fsr1, fsr3; } g_modes[] = {
    { "sgsr-quality", "0.6667", false }, { "sgsr-balanced", "0.6", false }, { "sgsr-performance", "0.5", false },
    { "fsr1-quality", "0.6667", true }, { "fsr1-balanced", "0.6", true }, { "fsr1-performance", "0.5", true },  // fsr1.c changes SGSR's shader
    { "fsr3-quality", "0.6667", true, true }, { "fsr3-balanced", "0.6", true, true }, { "fsr3-performance", "0.5", true, true },  // fsr3_game.c
    { "fsr3-native", "1", true, true },  // nothing is scaled: FSR 3.1 only smooths the edges, in the place of SMAA
};
static bool g_native;
// FSR 3.1 takes the place of the engine's temporal scaler: that one on, with its jitter (at most half a pixel, 16 positions) and vectors.
static const char *const g_temporal[][3] = {  // name, for FSR 3.1, for FSR 1 instead
    { "EnableTSAA", "True", "False" }, { "EnableSMAA", "False", "True" }, { "EnableTemporalUpsampling", "True", "False" }, { "EnableVBuffer", "True", "False" },
    { "JitterOffset", "0.25", "0" }, { "TAASamples", "16X", "4X" }, { "EnableSGSR", "False", "True" } };
bool render_upscale_add(const char *mode) {
    for (size_t i = 0; i < sizeof g_modes / sizeof *g_modes; i++) {
        if (strcmp(g_modes[i].mode, mode)) continue;
        g_fsr1 = g_modes[i].fsr1;
        g_fsr3 = g_modes[i].fsr3;
        g_native = !strcmp(g_modes[i].scale, "1");
        bool ok = add("ScreenScale", 11, g_modes[i].scale);
        if (!g_fsr3) return ok && add("EnableSGSR", 10, "True");
        for (size_t k = 0; k < sizeof g_temporal / sizeof *g_temporal; k++) ok = add(g_temporal[k][0], strlen(g_temporal[k][0]), g_temporal[k][1]) && ok;
        return g_native ? add("TAASamples", 10, "8X") && ok : ok;  // AMD: 8 positions, times the square of how much is scaled
    }
    return false;
}

// --upscale-next MODE (repeatable): the mode that the next window message WM_APP+65 changes to, to compare them in one run. For tests.
enum { CHANGES = 12 };
static const char *g_changes[CHANGES];
static int g_nchanges, g_changed;
static volatile LONG g_asked;
static bool is_fsr3(const char *mode) { return !strncmp(mode, "fsr3-", 5); }
bool render_upscale_next(const char *mode) {
    bool known = !strcmp(mode, "none");
    for (size_t i = 0; i < sizeof g_modes / sizeof *g_modes; i++) known |= !strcmp(mode, g_modes[i].mode);
    // FSR 3.1 follows what the game makes from the start, so it cannot begin later or come back
    if (!known || g_nchanges == CHANGES || (is_fsr3(mode) && !(g_nchanges ? is_fsr3(g_changes[g_nchanges - 1]) : g_fsr3))) return false;
    g_changes[g_nchanges++] = mode;
    return g_render_options = true;
}
void render_upscale_change(void) { InterlockedIncrement(&g_asked); }
const char *render_upscale_modes(void) { return "sgsr-quality, sgsr-balanced, sgsr-performance, fsr1-quality, fsr1-balanced, fsr1-performance, fsr3-native, fsr3-quality, fsr3-balanced, fsr3-performance"; }

static const uint8_t *rel32(const uint8_t *at) {  // the target of a rip-relative operand that ends its instruction
    int32_t rel;
    memcpy(&rel, at, 4);
    return at + 4 + rel;
}

// The end of the function behind MRender.SetRenderOptionByTag:
//   lea rax,[engine]; mov edi,0x7d0; add rdi,[rax]; movzx r8d,r14w; lea rdx,[rbp-0x50]; mov rsi,r12; mov ecx,ebx; call set
// and, 0x8f bytes before, lea rax,[class]; mov r12,[rax].
void render_options_install(elf_lib *game) {
    if (!g_render_options || !game) return;
    static const uint8_t mid[] = { 0xbf, 0xd0, 0x07, 0, 0, 0x48, 0x03, 0x38, 0x45, 0x0f, 0xb7, 0xc6, 0x48, 0x8d, 0x55, 0xb0,
                                   0x4c, 0x89, 0xe6, 0x89, 0xd9, 0xe8 };
    static const uint8_t lea[] = { 0x48, 0x8d, 0x05 }, load[] = { 0x4c, 0x8b, 0x20 };
    const uint8_t *found = NULL, *end = (const uint8_t *)game->text_end - 7 - sizeof mid - 4;
    int n = 0;
    for (const uint8_t *p = (const uint8_t *)game->text_start + 0x8f; p < end; p++) {
        p = memchr(p, 0x48, (size_t)(end - p));
        if (!p) break;
        if (!memcmp(p, lea, 3) && !memcmp(p + 7, mid, sizeof mid)) { found = p; n++; }
    }
    if (n != 1 || memcmp(found - 0x8f, lea, 3) || memcmp(found - 0x88, load, 3)) {
        LOGW("render options: the engine's setter was not found (%d matches); nothing will be set", n);
        return;
    }
    const uint8_t *set = rel32(found + 7 + sizeof mid);
    uint8_t **engine = (uint8_t **)rel32(found + 3), **cls = (uint8_t **)rel32(found - 0x8f + 3);
    if ((uintptr_t)set < game->text_start || (uintptr_t)set >= game->text_end || !readable(engine, 8) || !readable(cls, 8)) {
        LOGW("render options: the engine's setter does not look as expected; nothing will be set");
        return;
    }
    g_engine = engine;
    g_class = cls;
    g_set = (set_by_tag_fn)set;
    LOGI("render options: the engine's setter is at +%#llx, %d option(s) to set", (unsigned long long)(set - game->base), g_nopts);
}

static uint8_t *find_prop(uint8_t *cls, const char *name) {
    if (!readable(cls, CLASS_PROPS + 8)) return NULL;
    uint16_t count;
    memcpy(&count, cls + CLASS_COUNT, 2);
    uint8_t *props = ptr_at(cls, CLASS_PROPS);
    if (!readable(props, count * sizeof(void *))) return NULL;
    size_t len = strlen(name);
    for (int i = 0; i < count; i++) {
        uint8_t *prop = ptr_at(props, i * sizeof(void *)), *str = prop ? ptr_at(prop, PROP_NAME) : NULL;
        uint32_t n;  // the hash of the name follows
        if (!readable(str, NAME_CHARS + len)) continue;
        memcpy(&n, str + NAME_LEN, 4);
        if (n == len && !memcmp(str + NAME_CHARS, name, len)) return prop;
    }
    return NULL;
}
static void describe(char *out, size_t n, const char *type, const uint8_t *raw, size_t size) {
    float f;
    int32_t i;
    memcpy(&f, raw, 4);
    memcpy(&i, raw, 4);
    if (size == 1) snprintf(out, n, "%u", raw[0]);
    else if (size == 4 && !strcmp(type, "float")) snprintf(out, n, "%g", f);
    else if (size == 4) snprintf(out, n, "%d", i);
    else snprintf(out, n, "%zu bytes, first %02x %02x %02x %02x", size, raw[0], raw[1], raw[2], raw[3]);
}

static const char *type_name(const uint8_t *type) {
    const char *kind = (const char *)ptr_at(type, TYPE_NAME);
    return readable(kind, 16) ? kind : "?";
}
static void set_one(option *o, uint8_t *engine, uint8_t *cls) {
    uint8_t *prop = find_prop(cls, o->name), *type = prop ? ptr_at(prop, PROP_TYPE) : NULL;
    if (!prop) { LOGE("render options: the engine has no option \"%s\"", o->name); return; }
    uint8_t *text = readable(type, TYPE_TEXT + 8) ? ptr_at(type, TYPE_TEXT) : NULL;
    parse_fn parse = text ? (parse_fn)ptr_at(text, TEXT_PARSE) : NULL;
    get_fn get = (get_fn)ptr_at(prop, PROP_GET);
    uint16_t size = 0;
    if (type) memcpy(&size, type + TYPE_SIZE, 2);
    if (!parse || !get || type[TYPE_PLAIN] != 1 || !size || size > sizeof o->want) {
        LOGE("render options: %s cannot be set from text", o->name);
        return;
    }
    const char *kind = type_name(type);
    if (!strcmp(o->value, "?")) {  // only read it
        _Alignas(16) uint8_t raw[16] = { 0 };
        char is[48];
        get(prop, engine + ENGINE_OPTIONS, raw);
        describe(is, sizeof is, kind, raw, size);
        LOGI("render options: %s is %s (%s)", o->name, is, kind);
        o->prop = prop;
        o->size = size;
        memcpy(o->seen, raw, 16);
        return;
    }
    cxx_string s = { 0 };
    s.size2 = (uint8_t)(strlen(o->value) * 2);
    memcpy(s.s, o->value, strlen(o->value));
    _Alignas(16) uint8_t want[16] = { 0 }, before[16] = { 0 }, after[16] = { 0 };
    char was[48], is[48];
    parse(want, &s);
    get(prop, engine + ENGINE_OPTIONS, before);
    int at = g_set(engine + ENGINE_MANAGER, prop, &s, PRIORITY, TAG);
    get(prop, engine + ENGINE_OPTIONS, after);
    describe(was, sizeof was, kind, before, size);
    describe(is, sizeof is, kind, after, size);
    bool ok = at >= 0 && !memcmp(after, want, size);
    if (ok) LOGI("render options: %s = %s accepted (%s, was %s, now %s)", o->name, o->value, kind, was, is);
    else LOGE("render options: %s = %s NOT accepted (%s, was %s, now %s)", o->name, o->value, kind, was, is);
    o->prop = prop;
    o->size = size;
    memcpy(o->want, want, 16);
    memcpy(o->seen, after, 16);
}

void render_options_frame(void) { g_presented = 1; }
static void change_mode(const char *mode, uint8_t *engine, uint8_t *cls) {
    if (is_fsr3(mode) && fsr3_game_failure()) { LOGW("render options: %s is left out, FSR 3.1 has failed", mode); return; }
    bool fsr1 = g_fsr1;  // the shader in the place of SGSR's stays the one it was
    for (size_t k = 0; k < sizeof g_temporal / sizeof *g_temporal; k++) add(g_temporal[k][0], strlen(g_temporal[k][0]), g_temporal[k][2]);
    if (!render_upscale_add(mode)) { g_fsr3 = false; add("ScreenScale", 11, "1"); add("EnableSGSR", 10, "False"); }  // none
    g_fsr1 = fsr1;
    LOGI("render options: now %s", mode);
    for (int i = 0; i < g_nopts; i++) if (strcmp(g_opts[i].value, "?")) set_one(&g_opts[i], engine, cls);
}

// From the main thread's looper. The first time, once there is a picture, sets the options; then looks every 5 s
// whether the engine still has them. waiting: from inside the looper's wait, which without input has no end.
void render_options_tick(bool waiting) {
    static bool done, over;
    static ULONGLONG next;
    if (!g_set || !g_presented || (waiting && !done)) return;
    ULONGLONG now = GetTickCount64();
    bool go_over = fsr3_game_failure() && !over;
    bool change = done && g_changed < g_nchanges && g_changed < g_asked;
    if (now < next && !go_over && !change) return;
    next = now + 5000;
    uint8_t *engine = *g_engine, *cls = *g_class;
    if (!readable(engine, ENGINE_MANAGER + 0x40) || !cls) return;
    if (go_over) {  // FSR 3.1 cannot be used: FSR 1 at the same scale, or the normal picture if nothing is scaled
        over = true;
        for (size_t k = 0; k < sizeof g_temporal / sizeof *g_temporal; k++) {
            const char *name = g_temporal[k][0];
            add(name, strlen(name), g_native && !strcmp(name, "EnableSGSR") ? "False" : g_temporal[k][2]);
            for (int i = 0; done && i < g_nopts; i++) if (!strcmp(g_opts[i].name, name)) set_one(&g_opts[i], engine, cls);
        }
        LOGI("render options: %s in the place of FSR 3.1 (%s)", g_native ? "the normal picture" : "FSR 1", fsr3_game_failure());
    }
    if (change) change_mode(g_changes[g_changed++], engine, cls);
    if (!done) {
        done = true;
        for (int i = 0; i < g_nopts; i++) set_one(&g_opts[i], engine, cls);
        return;
    }
    for (int i = 0; i < g_nopts; i++) {
        option *o = &g_opts[i];
        if (!o->prop) continue;
        _Alignas(16) uint8_t raw[16] = { 0 };
        ((get_fn)ptr_at(o->prop, PROP_GET))(o->prop, engine + ENGINE_OPTIONS, raw);
        if (!memcmp(raw, o->seen, o->size)) continue;
        memcpy(o->seen, raw, 16);
        if (!strcmp(o->value, "?")) {
            char is[48];
            describe(is, sizeof is, type_name(ptr_at(o->prop, PROP_TYPE)), raw, o->size);
            LOGI("render options: %s is now %s", o->name, is);
        } else if (memcmp(raw, o->want, o->size)) LOGW("render options: the game changed %s; it no longer has the value %s", o->name, o->value);
        else LOGI("render options: %s has the value %s again", o->name, o->value);
    }
}
