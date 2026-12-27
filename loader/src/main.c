// drloader - load the game's x86_64 Android libraries on Windows and run their constructors.
//
// Usage: drloader --lib-dir <dir with .so files> --data-root <runtime dir> [--strict] [--trace-fs]
//                 [--log-level N] [--no-init] [lib.so ...]
// Each user supplies their own copy of the game (APK libraries + data). Nothing from the game ships here.
#include "common.h"
#include "elf.h"
#include "language.h"
#include "render_options.h"
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>

options_t g_opt;
void env_init(void);
void ctype_shim_init(void);
void system_shim_init(void);
void stub_report(void);
void stub_list_all(FILE *f);
bool apk_open(const char *path);
int android_run(elf_lib *game, int seconds, int width, int height, bool fullscreen);
void window_set_event_root(const char *root);

static void usage(void) {
    fprintf(stderr,
            "drloader --lib-dir <dir> --data-root <dir> [--dump-root <dir>] [--apk base.apk] [--server PORT]\n"
            "         [--strict] [--trace-fs] [--show-events]\n"
            "         [--log-level 0-4] [--no-init] [--no-run] [--run-seconds N (0 = until closed)]\n"
            "         [--language en|ja|cn|hk|es_la] [--available-languages CODE,...] [--show-language]\n"
            "         [--width W] [--height H] [--draw-size WxH] [--fullscreen] [--touch-keys | --mouse] [--silent-audio] [--perf] [--walk FROM,TO] [--no-prefetch]\n"
            "         [--upscale MODE] [--upscale-next MODE (repeatable)] [--sharpen] [--render-option NAME=VALUE (repeatable)] [--frame-generation] [--dump-frame SEC] [lib.so ...]\n"
            "drloader --data-root <dir> --show-language [--language en|ja|cn|hk|es_la] [--available-languages CODE,...]\n"
            "drloader --test-audio [--silent-audio]\n"
            "  default libraries: libNgSocialNet.so libGame.so (dependencies first)\n");
}

int debugger_main(int argc, char **argv, const char *data_root);

int main(int argc, char **argv) {
    for (int i = 1; i < argc; i++)
        if (!strcmp(argv[i], "--debug")) {
            const char *root = "runtime";
            for (int k = 1; k + 1 < argc; k++)
                if (!strcmp(argv[k], "--data-root") && strncmp(argv[k + 1], "--", 2) != 0) root = argv[k + 1];
            CreateDirectoryA(root, NULL);
            return debugger_main(argc, argv, root);
        }
    const char *language = NULL, *available_languages = NULL;
    bool show_language = false;
    const char *libs[16];
    int nlibs = 0;
    bool run_init = true, run_app = true, test_audio = false;
    int run_seconds = 30, width = 0, height = 0;  // 0: not given
    bool fullscreen = false;
    const char *break_sym = NULL, *probe_at = NULL;
    const char *trace_at[32]; int ntrace = 0;
    for (int i = 1; i < argc; i++) {
        // A missing value must not consume a following flag such as --silent-audio.
        bool has_value = i + 1 < argc && strncmp(argv[i + 1], "--", 2) != 0;
        if (!strcmp(argv[i], "--lib-dir") && has_value) snprintf(g_opt.lib_dir, sizeof g_opt.lib_dir, "%s", argv[++i]);
        else if (!strcmp(argv[i], "--data-root") && has_value) snprintf(g_opt.data_root, sizeof g_opt.data_root, "%s", argv[++i]);
        else if (!strcmp(argv[i], "--dump-root") && has_value) snprintf(g_opt.dump_root, sizeof g_opt.dump_root, "%s", argv[++i]);
        else if (!strcmp(argv[i], "--apk") && has_value) snprintf(g_opt.apk_path, sizeof g_opt.apk_path, "%s", argv[++i]);
        else if (!strcmp(argv[i], "--language") && has_value) language = argv[++i];
        else if (!strcmp(argv[i], "--available-languages") && !available_languages && has_value)
            available_languages = argv[++i];
        else if (!strcmp(argv[i], "--show-language")) show_language = true;
        else if (!strcmp(argv[i], "--strict")) g_opt.strict = true;
        else if (!strcmp(argv[i], "--trace-fs")) g_opt.trace_fs = true;
        else if (!strcmp(argv[i], "--show-events")) window_set_event_root(g_opt.data_root);
        else if (!strcmp(argv[i], "--mouse")) { extern bool g_window_mouse; g_window_mouse = true; }
        else if (!strcmp(argv[i], "--no-prefetch")) { extern bool g_prefetch; g_prefetch = false; }
        else if (!strcmp(argv[i], "--perf")) { extern bool g_perf; g_perf = true; }
        else if (!strcmp(argv[i], "--upscale")) {
            if (++i >= argc || !render_upscale_add(argv[i])) {
                fprintf(stderr, "--upscale: unknown mode \"%s\"; the modes are %s\n", i < argc ? argv[i] : "", render_upscale_modes());
                return 2;
            }
        }
        else if (!strcmp(argv[i], "--upscale-next")) {
            if (++i >= argc || !render_upscale_next(argv[i])) {
                fprintf(stderr, "--upscale-next: expected a mode of --upscale or none, fsr3-* only right after fsr3-*, not \"%s\"\n", i < argc ? argv[i] : "");
                return 2;
            }
        }
        else if (!strcmp(argv[i], "--sharpen")) { extern bool g_fsr1_sharpen; g_fsr1_sharpen = true; }
        else if (!strcmp(argv[i], "--render-option")) {
            if (++i >= argc || !render_option_add(argv[i])) {
                fprintf(stderr, "--render-option: expected NAME=VALUE (values of up to 22 characters), not \"%s\"\n", i < argc ? argv[i] : "");
                return 2;
            }
        }
        else if (!strcmp(argv[i], "--no-init")) run_init = false;
        else if (!strcmp(argv[i], "--no-run")) run_app = false;
        else if (!strcmp(argv[i], "--capture-at") && has_value) {
            extern double g_vk_capture_at[8]; extern int g_vk_capture_at_n;
            if (g_vk_capture_at_n < 8) g_vk_capture_at[g_vk_capture_at_n++] = atof(argv[++i]); else i++;
        }
        else if (!strcmp(argv[i], "--dump-frame") && has_value) {
            extern double g_frame_dump_at[4]; extern int g_frame_dump_n;
            if (g_frame_dump_n < 4) g_frame_dump_at[g_frame_dump_n++] = atof(argv[++i]); else i++;
        }
        else if (!strcmp(argv[i], "--crash-dump-alloc")) { extern int g_crash_dump_alloc; g_crash_dump_alloc = 1; }
        else if (!strcmp(argv[i], "--capture-frame") && has_value) { extern int g_vk_capture_frame; g_vk_capture_frame = atoi(argv[++i]); }
        else if (!strcmp(argv[i], "--vk-layers")) { extern bool g_vk_keep_layers; g_vk_keep_layers = true; }
        else if (!strcmp(argv[i], "--trace-vk")) { extern unsigned char g_vk_trace; g_vk_trace = 1; }
        else if (!strcmp(argv[i], "--server") && has_value) { extern int g_net_server_port; g_net_server_port = atoi(argv[++i]); }
        else if (!strcmp(argv[i], "--silent-audio")) g_opt.silent_audio = true;
        else if (!strcmp(argv[i], "--test-audio")) test_audio = true;
        else if (!strcmp(argv[i], "--pad")) {
            bool input_pad_add(const char *spec);
            if (++i >= argc || !input_pad_add(argv[i])) {
                fprintf(stderr, "--pad: expected SECONDS,BUTTON\n");
                return 2;
            }
        }
        else if (!strcmp(argv[i], "--walk")) {
            bool input_walk_add(const char *);
            if (i + 1 >= argc || !input_walk_add(argv[++i])) { fprintf(stderr, "--walk: expected FROM,TO in seconds\n"); return 2; }
        }
        else if (!strcmp(argv[i], "--tap") && has_value) { void input_script_add(const char *); input_script_add(argv[++i]); }
        else if (!strcmp(argv[i], "--run-seconds") && has_value) run_seconds = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--break-sym") && has_value) break_sym = argv[++i];
        else if (!strcmp(argv[i], "--probe-list") && has_value) probe_at = argv[++i];
        else if (!strcmp(argv[i], "--trace-at") && has_value) { if (ntrace < 32) trace_at[ntrace++] = argv[i + 1]; i++; }
        else if (!strcmp(argv[i], "--width") && has_value) width = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--height") && has_value) height = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--draw-size")) {
            bool window_draw_size(const char *spec);
            if (++i >= argc || !window_draw_size(argv[i])) {
                fprintf(stderr, "--draw-size: expected WIDTHxHEIGHT, from 320x180 to 7680x4320, not \"%s\"\n", i < argc ? argv[i] : "");
                return 2;
            }
        }
        else if (!strcmp(argv[i], "--frame-generation") || !strcmp(argv[i], "--frame-generation-always")) {
            extern bool g_frame_generation, g_frame_generation_always;
            g_frame_generation = true;
            if (argv[i][18]) g_frame_generation_always = true;
        }
        else if (!strcmp(argv[i], "--fullscreen")) fullscreen = true;
        else if (!strcmp(argv[i], "--touch-keys")) {
            extern bool g_touch_keys;
            g_touch_keys = true;
        }
        else if (!strcmp(argv[i], "--log-level") && has_value) g_log_level = atoi(argv[++i]);
        else if (argv[i][0] != '-' && nlibs < 16) libs[nlibs++] = argv[i];
        else { usage(); return 2; }
    }
    // Parse all options first so --silent-audio works in either order.
    if (test_audio) {
        int audio_selftest(void);
        log_init(NULL);
        return audio_selftest();
    }
    extern bool g_touch_keys, g_window_mouse;
    if (g_touch_keys && g_window_mouse) {
        fprintf(stderr, "--touch-keys (touch controls) and --mouse (PC controls) exclude each other\n");
        return 2;
    }
    if ((!show_language && !g_opt.lib_dir[0]) || !g_opt.data_root[0]) { usage(); return 2; }
    if (!nlibs) { libs[nlibs++] = "libNgSocialNet.so"; libs[nlibs++] = "libGame.so"; }

    CreateDirectoryA(g_opt.data_root, NULL);
    if (!language_init(g_opt.data_root, language, available_languages)) return 2;
    if (show_language) {
        const loader_language *choice = language_current();
        printf("%s %s\n", choice->code, choice->tag);
        return 0;
    }
    char logpath[1200];
    snprintf(logpath, sizeof logpath, "%s\\drloader.log", g_opt.data_root);
    log_init(logpath);
    crash_install();
    LOGI("drloader - lib dir %s, data root %s%s", g_opt.lib_dir, g_opt.data_root, g_opt.strict ? ", strict" : "");

    ctype_shim_init();
    system_shim_init();
    env_init();
    vfs_init();
    void prefetch_start(void);
    if (run_app) prefetch_start();
    if (g_opt.apk_path[0] && !apk_open(g_opt.apk_path)) return 1;

    elf_lib *loaded[16];
    for (int i = 0; i < nlibs; i++) {
        char path[1200];
        snprintf(path, sizeof path, "%s\\%s", g_opt.lib_dir, libs[i]);
        loaded[i] = elf_load(path);
        if (!loaded[i]) { LOGE("failed to load %s", path); return 1; }
    }

    char listpath[1200];
    snprintf(listpath, sizeof listpath, "%s\\stubs.tsv", g_opt.data_root);
    FILE *lf = fopen(listpath, "w");
    if (lf) { stub_list_all(lf); fclose(lf); LOGI("unimplemented import list written to %s", listpath); }

    if (break_sym) {  // diagnostic breakpoint: the crash handler reports the stack at that point
        uint8_t *p = NULL;
        for (int i = 0; i < nlibs && !p; i++) p = elf_sym(loaded[i], break_sym);
        DWORD old;
        if (p && VirtualProtect(p, 1, PAGE_EXECUTE_READWRITE, &old)) {
            *p = 0xCC;
            VirtualProtect(p, 1, old, &old);
            FlushInstructionCache(GetCurrentProcess(), p, 1);
            LOGI("breakpoint set on %s at %p", break_sym, (void *)p);
        } else LOGE("--break-sym: %s not found", break_sym);
    }
    if (probe_at) {  // "libGame.so+0x5c5b47e"
        const char *plus = strchr(probe_at, '+');
        for (int i = 0; plus && i < nlibs; i++)
            if (!strncmp(loaded[i]->name, probe_at, (size_t)(plus - probe_at))) {
                extern void crash_set_probe(uint8_t *);
                uint8_t *at = loaded[i]->base + strtoull(plus + 1, NULL, 16);
                crash_set_probe(at);
                LOGI("probe set at %s (%p)", probe_at, (void *)at);
            }
    }
    for (int t = 0; t < ntrace; t++) {  // "libGame.so+0x3eb4fa0[@N]": log registers each time it runs
        const char *plus = strchr(trace_at[t], '+');
        for (int i = 0; plus && i < nlibs; i++)
            if (!strncmp(loaded[i]->name, trace_at[t], (size_t)(plus - trace_at[t]))) {
                extern void crash_add_trace(uint8_t *, const char *, int);
                uint8_t *at = loaded[i]->base + strtoull(plus + 1, NULL, 16);
                const char *n = strchr(plus, '@');
                crash_add_trace(at, trace_at[t], n ? atoi(n + 1) : 0);
                LOGI("trace point set at %s (%p)", trace_at[t], (void *)at);
            }
    }
    if (run_init) {
        for (int i = 0; i < nlibs; i++) elf_run_init(loaded[i]);
        LOGI("M1 milestone reached: all constructors executed without crashing");
    }
    int rc = 0;
    if (run_init && run_app) {
        elf_lib *game = NULL;
        for (int i = 0; i < nlibs; i++) if (strstr(libs[i], "libGame")) game = loaded[i];
        if (!game) LOGE("libGame.so not loaded: nothing to run");
        else if (!g_opt.apk_path[0]) LOGE("--apk is required to run the game");
        else {
            extern void gate_key_install(elf_lib *game);
            gate_key_install(game);  // --server only: the gate login key of the local emulator
            render_options_install(game);  // --upscale, --render-option
            rc = android_run(game, run_seconds, width, height, fullscreen);
        }
    }
    stub_report();
    return rc;
}
