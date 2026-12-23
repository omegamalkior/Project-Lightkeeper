#pragma once
#include <stdbool.h>

typedef struct {
    const char *code;      // Text pack identifier
    const char *language;  // Two-byte Android language and region
    const char *country;
    const char *tag;
} loader_language;

// Initialized before any game code runs and immutable for the rest of the process.
const loader_language *language_current(void);
bool language_init(const char *root, const char *requested, const char *available);
