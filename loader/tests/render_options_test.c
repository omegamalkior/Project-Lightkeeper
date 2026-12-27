// The real render_options.c against a stand-in engine: the same structures and the same piece of code that it looks for,
// with a list of values per option where the highest priority counts. No game file is needed.
#include "../src/render_options.c"
bool g_fsr1;  // of fsr1.c
bool g_fsr3;  // of fsr3_game.c
static const char *failure;
const char *fsr3_game_failure(void) { return failure; }

int g_log_level;
static char logged[8192];
void log_msg(int level, const char *tag, const char *fmt, ...) {
    va_list a;
    va_start(a, fmt);
    size_t n = strlen(logged);
    vsnprintf(logged + n, sizeof logged - n, fmt, a);
    va_end(a);
    strncat(logged, "\n", sizeof logged - strlen(logged) - 1);
}
static bool said(const char *s) { bool r = strstr(logged, s) != NULL; if (!r) printf("not in the log: %s\n%s", s, logged); return r; }
#define CHECK(e) do { if (!(e)) { printf("failed line %d: %s\n", __LINE__, #e); return 1; } } while (0)

// ---- the engine ----
static uint8_t engine[0x1000], cls[0x100], bool_type[0x40], float_type[0x40], bool_text[0x40], float_text[0x40];
static uint8_t props[4][0x100], names[4][0x40], *prop_list[4], *engine_var, *class_var;
static const struct { const char *name; int offset; bool is_float; } fields[4] = {
    { "EnableSGSR", 0x134, false }, { "ScreenScale", 0x14, true }, { "EnableMergeAMDFSRSharpen", 0x158, false }, { "EnableTemporalUpsampling", 0x25a, false } };
static int best[4] = { -1, -1, -1, -1 }, sets;
static bool deaf;
static SYSV void parse_bool(void *raw, const cxx_string *t) { *(uint8_t *)raw = t->size2 == 8 && !memcmp(t->s, "True", 4); }
static SYSV void parse_float(void *raw, const cxx_string *t) { *(float *)raw = (float)atof(t->s); }
static int index_of(void *prop) { return (int)(((uint8_t *)prop - props[0]) / sizeof props[0]); }
static SYSV void get(void *prop, void *object, void *raw) { int i = index_of(prop); memcpy(raw, (uint8_t *)object + fields[i].offset, fields[i].is_float ? 4 : 1); }
static SYSV int engine_set(void *manager, void *prop, const cxx_string *t, int priority, int tag) {
    int i = index_of(prop);
    if ((uint8_t *)manager != engine + ENGINE_MANAGER) return -1;
    sets++;
    if (deaf || priority < best[i]) return 0;
    best[i] = priority;
    (fields[i].is_float ? parse_float : parse_bool)(engine + ENGINE_OPTIONS + fields[i].offset, t);
    return 0;
}
static void put(uint8_t *at, const void *p) { memcpy(at, &p, 8); }
static void script_sets(int i, const char *v) {  // MRender.SetRenderOption
    cxx_string s = { 0 };
    s.size2 = (uint8_t)(strlen(v) * 2);
    memcpy(s.s, v, strlen(v));
    engine_set(engine + ENGINE_MANAGER, props[i], &s, 0, 0);
}
static void rel(uint8_t *at, const void *to) { int32_t r = (int32_t)((const uint8_t *)to - (at + 4)); memcpy(at, &r, 4); }

int main(void) {
    // the command line
    CHECK(!g_render_options);
    CHECK(!render_option_add("ScreenScale") && !render_option_add("=1") && !render_option_add("ScreenScale="));
    CHECK(!render_option_add("ScreenScale=12345678901234567890123"));
    CHECK(!render_upscale_add("sgsr") && !render_upscale_add("fsr1") && !render_upscale_add("") && !g_render_options);
    CHECK(render_option_add("ScreenScale=0.9") && render_upscale_add("sgsr-quality") && g_nopts == 2);
    CHECK(!strcmp(g_opts[0].value, "0.6667") && !strcmp(g_opts[1].name, "EnableSGSR") && !strcmp(g_opts[1].value, "True"));  // the later one counts
    static const char *const modes[][2] = { { "sgsr-balanced", "0.6" }, { "sgsr-performance", "0.5" }, { "sgsr-quality", "0.6667" } };
    for (int i = 0; i < 3; i++) CHECK(strstr(render_upscale_modes(), modes[i][0]) && render_upscale_add(modes[i][0]) && !strcmp(g_opts[0].value, modes[i][1]) && g_nopts == 2);
    CHECK(!g_fsr1 && render_upscale_add("fsr1-balanced") && g_fsr1 && !strcmp(g_opts[0].value, "0.6") && !strcmp(g_opts[1].value, "True") && g_nopts == 2);
    CHECK(render_upscale_add("sgsr-quality") && !g_fsr1 && !g_fsr3);
    CHECK(strstr(render_upscale_modes(), "fsr3-quality") && render_upscale_add("fsr3-performance") && g_fsr3 && g_fsr1 && !strcmp(g_opts[0].value, "0.5") && !strcmp(g_opts[1].value, "False"));
    CHECK(g_nopts == 8 && !strcmp(g_opts[2].name, "EnableTSAA") && !strcmp(g_opts[2].value, "True") && !strcmp(g_opts[3].name, "EnableSMAA") && !strcmp(g_opts[3].value, "False"));
    CHECK(strstr(render_upscale_modes(), "fsr3-native") && render_upscale_add("fsr3-native") && g_fsr3 && g_native && !strcmp(g_opts[0].value, "1") && g_nopts == 8);
    for (int i = 0; i < 8; i++) if (!strcmp(g_opts[i].name, "TAASamples")) CHECK(!strcmp(g_opts[i].value, "8X"));
    // changes while the game runs
    CHECK(!render_upscale_next("fsr9") && render_upscale_next("fsr3-balanced") && render_upscale_next("none") && !render_upscale_next("fsr3-quality") && render_upscale_next("fsr1-balanced"));
    CHECK(!strcmp(g_opts[0].value, "1"));
    g_nchanges = 0;
    g_nopts = 2;
    CHECK(render_upscale_add("sgsr-quality") && !render_upscale_next("fsr3-quality") && !g_native && !g_fsr1 && !g_fsr3 && g_nopts == 2);
    CHECK(render_option_add("EnableTemporalUpsampling=on") && !strcmp(g_opts[2].value, "True"));
    CHECK(render_option_add("EnableMergeAMDFSRSharpen=on") && render_option_add("EnableAMDFSREASU=on") && g_nopts == 5);

    // the code that is searched for, in a block near to the variables it points at
    uint8_t *mem = VirtualAlloc(NULL, 0x4000, MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE);
    static const uint8_t head[] = { 0x48, 0x8d, 0x05, 0, 0, 0, 0, 0x4c, 0x8b, 0x20 };
    static const uint8_t tail[] = { 0x48, 0x8d, 0x05, 0, 0, 0, 0, 0xbf, 0xd0, 7, 0, 0, 0x48, 3, 0x38, 0x45, 0xf, 0xb7, 0xc6,
                                    0x48, 0x8d, 0x55, 0xb0, 0x4c, 0x89, 0xe6, 0x89, 0xd9, 0xe8, 0, 0, 0, 0 };
    uint8_t *at = mem + 0x1000, **evar = (uint8_t **)(mem + 0x3000), **cvar = evar + 1, *stub = mem + 0x2000;
    static const uint8_t jump[] = { 0x48, 0xb8 };                                   // mov rax, imm64; jmp rax
    memcpy(stub, jump, 2); put(stub + 2, (void *)engine_set); stub[10] = 0xff; stub[11] = 0xe0;
    elf_lib lib = { .base = mem, .span = 0x4000, .text_start = (uintptr_t)mem, .text_end = (uintptr_t)mem + 0x3000 };

    render_options_install(&lib);
    CHECK(!g_set && said("was not found (0 matches)"));
    memcpy(at, head, sizeof head); rel(at + 3, cvar);
    memcpy(at + 0x8f, tail, sizeof tail); rel(at + 0x8f + 3, evar); rel(at + 0x8f + 29, stub);
    memcpy(at + 0x400 + 0x8f, tail, sizeof tail);
    render_options_install(&lib);
    CHECK(!g_set && said("was not found (2 matches)"));
    memset(at + 0x400, 0, 0x100);
    render_options_install(&lib);
    CHECK(g_set && (uint8_t *)g_set == stub);

    // the engine appears later
    put(bool_type + TYPE_NAME, "bool\0           "); bool_type[TYPE_SIZE] = 1; bool_type[TYPE_PLAIN] = 1; put(bool_type + TYPE_TEXT, bool_text);
    put(float_type + TYPE_NAME, "float\0          "); float_type[TYPE_SIZE] = 4; float_type[TYPE_PLAIN] = 1; put(float_type + TYPE_TEXT, float_text);
    put(bool_text + TEXT_PARSE, (void *)parse_bool); put(float_text + TEXT_PARSE, (void *)parse_float);
    for (int i = 0; i < 4; i++) {
        uint32_t n[2] = { (uint32_t)strlen(fields[i].name), 0x5bd1e995 };          // length and hash
        memcpy(names[i] + NAME_LEN, n, 8); memcpy(names[i] + NAME_CHARS, fields[i].name, n[0]);
        put(props[i] + PROP_NAME, names[i]); put(props[i] + PROP_GET, (void *)get); put(props[i] + PROP_TYPE, fields[i].is_float ? float_type : bool_type);
        prop_list[i] = props[i];
    }
    cls[CLASS_COUNT] = 4; put(cls + CLASS_PROPS, prop_list);
    render_options_tick(false);
    CHECK(!sets);                                                                   // no picture yet
    render_options_frame();
    render_options_tick(false);
    CHECK(!sets);                                                                   // no engine yet
    *evar = engine; *cvar = cls;
    script_sets(1, "1.0"); script_sets(0, "False");
    sets = 0;
    Sleep(5100);
    render_options_tick(false);
    CHECK(sets == 4);
    CHECK(said("ScreenScale = 0.6667 accepted (float, was 1, now 0.6667)") && said("EnableSGSR = True accepted (bool, was 0, now 1)"));
    CHECK(said("EnableMergeAMDFSRSharpen = True accepted") && said("no option \"EnableAMDFSREASU\""));
    script_sets(1, "0.8"); script_sets(2, "False");                                 // the scripts set theirs again
    CHECK(*(float *)(engine + ENGINE_OPTIONS + 0x14) == 0.6667f && engine[ENGINE_OPTIONS + 0x158] == 1);

    // FSR 3.1 fails while the game runs: FSR 1 at once, and only once
    script_sets(0, "False"); engine[ENGINE_OPTIONS + 0x134] = 0; best[0] = -1;
    int had = sets;
    failure = "test";
    render_options_tick(false);
    CHECK(sets == had + 2 && engine[ENGINE_OPTIONS + 0x134] == 1 && engine[ENGINE_OPTIONS + 0x25a] == 0 && said("FSR 1 in the place of FSR 3.1 (test)"));
    render_options_tick(false);
    CHECK(sets == had + 2);
    sets = 6;

    // the same without scaling: the normal picture
    script_sets(3, "False"); best[0] = best[3] = -1;
    CHECK(render_upscale_add("fsr3-native") && render_upscale_next("none"));
    change_mode("fsr3-native", engine, cls);
    CHECK(said("fsr3-native is left out"));
    failure = NULL;
    change_mode("fsr3-native", engine, cls);
    CHECK(*(float *)(engine + ENGINE_OPTIONS + 0x14) == 1 && engine[ENGINE_OPTIONS + 0x134] == 0 && engine[ENGINE_OPTIONS + 0x25a] == 1 && g_fsr3);
    render_options_tick(true);
    CHECK(!said("now none"));  // not asked for yet
    render_upscale_change();
    render_options_tick(true);  // while the looper waits, without input
    CHECK(said("now none") && !g_fsr3 && engine[ENGINE_OPTIONS + 0x134] == 0 && engine[ENGINE_OPTIONS + 0x25a] == 0);
    g_nchanges = 0;
    change_mode("sgsr-quality", engine, cls);
    CHECK(*(float *)(engine + ENGINE_OPTIONS + 0x14) == 0.6667f && engine[ENGINE_OPTIONS + 0x134] == 1);
    sets = 6;

    // something stronger than ours is noticed
    *(float *)(engine + ENGINE_OPTIONS + 0x14) = 1;
    Sleep(5100);
    render_options_tick(false);
    CHECK(sets == 6 && said("the game changed ScreenScale"));
    // and an engine that does not take the value
    deaf = true; engine[ENGINE_OPTIONS + 0x134] = 0;
    set_one(&g_opts[1], engine, cls);
    CHECK(!strcmp(g_opts[1].name, "EnableSGSR") && said("EnableSGSR = True NOT accepted"));
    // NAME=? reads and does not set
    int before = sets;
    CHECK(render_option_add("ScreenScale=?"));
    set_one(&g_opts[0], engine, cls);
    CHECK(sets == before && said("ScreenScale is 1 (float)"));
    printf("render options: all checks passed\n");
    return 0;
}
