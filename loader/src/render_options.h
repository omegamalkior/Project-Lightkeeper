// --upscale and --render-option: values for the engine's own render options. See docs/upscaling.md.
#pragma once
#include "common.h"
#include "elf.h"

extern bool g_render_options;                    // any option was given
bool render_option_add(const char *spec);        // "NAME=VALUE"; false if it is not that
bool render_upscale_add(const char *mode);       // a mode of --upscale; false if there is no such mode
bool render_upscale_next(const char *mode);      // a mode for later on, for tests
void render_upscale_change(void);                // go to the next of those
const char *render_upscale_modes(void);          // their names, for the error message
void render_options_install(elf_lib *game);      // finds the engine's setter
void render_options_frame(void);                 // the thread that presents
void render_options_tick(bool waiting);          // the game's main thread
