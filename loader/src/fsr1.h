// --upscale fsr1-*: FSR 1 in the place of the engine's SGSR shader. See docs/upscaling.md.
#pragma once
#include "common.h"

extern bool g_fsr1;                                               // a mode fsr1-* was chosen
void *fsr1_hook(const char *name, void *fn);                      // the function the game gets instead of the driver's, or NULL
const char *fsr1_mismatch(const uint32_t *code, size_t bytes);    // NULL if our shader fits in the place of this one
