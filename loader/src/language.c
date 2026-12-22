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
static const loader_language *selected = choices;

const loader_language *language_current(void) { return selected; }

static const loader_language *lookup(const char *value) {
    if (!_stricmp(value, "zh-Hans")) value = "cn";
    if (!_stricmp(value, "zh-Hant") || !_stricmp(value, "zh-TW")) value = "hk";
    if (!_stricmp(value, "es-419")) value = "es_la";
    for (size_t i = 0; i < sizeof choices / sizeof *choices; i++)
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

bool language_init(const char *root, const char *requested) {
    char path[1200];
    int n = snprintf(path, sizeof path, "%s\\drloader-language.txt", root);
    if (n < 0 || (size_t)n >= sizeof path) return false;
    if (requested) {
        const loader_language *choice = lookup(requested);
        if (!choice) {
            fprintf(stderr, "Expected --language en, ja, cn, hk or es_la\n");
            return false;
        }
        if (!save_choice(path, choice->code)) {
            fprintf(stderr, "Could not save the language in the data root\n");
            return false;
        }
        selected = choice;
        return true;
    }

    selected = choices;
    HANDLE file = CreateFileA(path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_DELETE,
                              NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (file == INVALID_HANDLE_VALUE) {
        if (GetLastError() != ERROR_FILE_NOT_FOUND)
            fprintf(stderr, "Cannot read saved language, using English\n");
        return true;
    }
    char buf[32];
    DWORD count = 0;
    bool ok = ReadFile(file, buf, sizeof buf, &count, NULL);
    CloseHandle(file);
    const loader_language *saved = NULL;
    if (ok && count < sizeof buf && !memchr(buf, 0, count)) {
        while (count && (buf[count - 1] == '\n' || buf[count - 1] == '\r')) count--;
        buf[count] = 0;
        saved = lookup(buf);
    }
    if (saved) selected = saved;
    else fprintf(stderr, "Invalid saved language, using English\n");
    return true;
}
