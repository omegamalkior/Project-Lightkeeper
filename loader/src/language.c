#include "language.h"
#include <windows.h>
#include <stdio.h>
#include <string.h>

static const loader_language choices[] = {
    {"en",    "en", "US", "en-US"},
    {"ja",    "ja", "JP", "ja-JP"},
    {"cn",    "zh", "CN", "zh-CN"},
    {"hk",    "zh", "HK", "zh-HK"},
    {"es_la", "es", "MX", "es-MX"},
};
enum { CHOICE_COUNT = sizeof choices / sizeof *choices };
static const loader_language *selected = choices;

const loader_language *language_current(void) { return selected; }

static const loader_language *lookup(const char *value) {
    if (!_stricmp(value, "zh-Hans")) value = "cn";
    if (!_stricmp(value, "zh-Hant") || !_stricmp(value, "zh-TW")) value = "hk";
    if (!_stricmp(value, "es-419")) value = "es_la";
    for (size_t i = 0; i < CHOICE_COUNT; i++)
        if (!_stricmp(value, choices[i].code) || !_stricmp(value, choices[i].tag))
            return &choices[i];
    return NULL;
}

static bool save_choice(const char *path, const char *code) {
    char tmp[1260];
    snprintf(tmp, sizeof tmp, "%s.%lu.tmp", path, GetCurrentProcessId());
    HANDLE file = CreateFileA(tmp, GENERIC_WRITE, 0, NULL, CREATE_NEW, FILE_ATTRIBUTE_NORMAL, NULL);
    if (file == INVALID_HANDLE_VALUE) return false;
    DWORD size = (DWORD)strlen(code), written = 0;
    bool ok = WriteFile(file, code, size, &written, NULL) && written == size && FlushFileBuffers(file);
    if (!CloseHandle(file)) ok = false;
    if (ok && MoveFileExA(tmp, path, MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) return true;
    DeleteFileA(tmp);
    return false;
}

static const loader_language *load_choice(const char *path) {
    HANDLE file = CreateFileA(path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_DELETE,
                              NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (file == INVALID_HANDLE_VALUE) {
        if (GetLastError() != ERROR_FILE_NOT_FOUND)
            fprintf(stderr, "Cannot read saved language, using English\n");
        return choices;
    }
    char buf[32];
    DWORD count = 0;
    bool ok = ReadFile(file, buf, sizeof buf, &count, NULL);
    CloseHandle(file);
    const loader_language *saved = NULL;
    if (ok && count < sizeof buf && !memchr(buf, 0, count)) {
        char *start = buf;
        if (count >= 3 && (unsigned char)buf[0] == 0xEF &&
            (unsigned char)buf[1] == 0xBB && (unsigned char)buf[2] == 0xBF) {
            start += 3;
            count -= 3;
        }
        while (count && (start[count - 1] == '\n' || start[count - 1] == '\r')) count--;
        start[count] = 0;
        saved = lookup(start);
    }
    if (saved) return saved;
    fprintf(stderr, "Invalid saved language, using English\n");
    return choices;
}

// Resolve a fresh inventory for this process only. Never cache it in the profile.
static const loader_language *resolve(const loader_language *preferred, const char *available) {
    if (!available) return preferred;

    bool seen[CHOICE_COUNT] = {false};
    for (;;) {
        size_t len = strcspn(available, ",");
        size_t i = 0;
        while (i < CHOICE_COUNT &&
               (strlen(choices[i].code) != len || strncmp(choices[i].code, available, len))) i++;
        if (i == CHOICE_COUNT || seen[i]) {
            fprintf(stderr, "Invalid --available-languages list\n");
            return NULL;
        }
        seen[i] = true;
        if (!available[len]) break;
        available += len + 1;
    }
    if (seen[preferred - choices]) return preferred;
    if (!seen[0]) {
        if (preferred == choices)
            fprintf(stderr, "English is not available\n");
        else
            fprintf(stderr, "Neither %s nor English is available\n", preferred->code);
        return NULL;
    }
    fprintf(stderr, "Language %s unavailable, using en for this launch\n", preferred->code);
    return choices;
}

bool language_init(const char *root, const char *requested, const char *available) {
    char path[1200];
    int n = snprintf(path, sizeof path, "%s\\drloader-language.txt", root);
    if (n < 0 || (size_t)n >= sizeof path) return false;
    const loader_language *preferred = requested ? lookup(requested) : load_choice(path);
    if (!preferred) {
        fprintf(stderr, "Expected --language en, ja, cn, hk or es_la\n");
        return false;
    }
    const loader_language *effective = resolve(preferred, available);
    if (!effective) return false;
    if (requested && !save_choice(path, preferred->code)) {
        fprintf(stderr, "Could not save the language in the data root\n");
        return false;
    }
    selected = effective;
    return true;
}
