// ASTC LDR to RGBA8 on the CPU, for GPUs without ASTC support (vk_astc.c). Plain C with no Windows or
// Vulkan dependencies.
#pragma once
#include <stddef.h>
#include <stdint.h>

// Builds the lookup tables. Call once before astc_decode_row (not thread-safe itself).
void astc_init(void);

// Decodes one row of ASTC blocks (blocks[0 .. ceil(width / bw) - 1], 16 bytes each) into RGBA8.
// Writes min(bh, height) lines of width texels; stride is the distance between lines in bytes.
// bw x bh must be one of the 14 two-dimensional ASTC footprints. Invalid blocks and HDR endpoints
// give magenta, the error colour of the LDR profile.
void astc_decode_row(const uint8_t *blocks, int bw, int bh, int width, int height, uint8_t *rgba, size_t stride);
