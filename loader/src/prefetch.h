// Reads ahead what earlier sessions read of the game's big packages. Details: docs/performance.md.
#pragma once
#include "common.h"
#include <windows.h>

extern bool g_prefetch;  // --no-prefetch turns it off
void prefetch_start(void);
void prefetch_save(void);
// For a file that is only read: its number if it is big enough to be followed, otherwise 0.
int prefetch_track(const wchar_t *path, HANDLE h);
void prefetch_before(int file, int64_t offset, int64_t bytes);
void prefetch_used(int file, int64_t offset, int64_t bytes);
