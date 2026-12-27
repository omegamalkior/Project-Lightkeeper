#pragma once
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>

// Whether a BC7 image of this size can be one of the game's logos, and the bytes of its picture.
size_t title_logo_bytes(uint32_t w, uint32_t h);
// If px holds one of them, puts ours there and returns true.
bool title_logo_draw(uint8_t *px, uint32_t w, uint32_t h);
