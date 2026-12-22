// Read-only launcher metadata available in an existing local installation.
#ifndef DR_INSTALLED_MANIFEST_H
#define DR_INSTALLED_MANIFEST_H

#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define INSTALLED_UPDATE_PREFIX "https://g108na.update.easebar.com/pl/Global_"
#define INSTALLED_PATCH_DIR "/storage/emulated/0/Android/data/com.netease.g108na/files/LocalData/Patch/"
#define INSTALLED_MANIFEST_NAME "patchmd5_android64_emulator.txt"
#define INSTALLED_HOTFIX_NAME "hotfix_login_middle_file.txt"

// Preserve the emulator's override order when a server is configured. Match
// complete in-memory requests and return only fixed local paths.
static const char *installed_update_path(const char *url, bool in_ram, int server_port) {
    if (server_port || !in_ram || !url) return NULL;
    if (!strcmp(url, INSTALLED_UPDATE_PREFIX INSTALLED_MANIFEST_NAME))
        return INSTALLED_PATCH_DIR INSTALLED_MANIFEST_NAME;
    if (!strcmp(url, INSTALLED_UPDATE_PREFIX INSTALLED_HOTFIX_NAME))
        return INSTALLED_PATCH_DIR INSTALLED_HOTFIX_NAME;
    return NULL;
}

// Match the existing download buffer ownership. The caller frees a successful
// result. Preserve the original bytes so the client can do its normal checks.
static bool read_installed_update(FILE *source, char **body, size_t *size) {
    *body = NULL;
    *size = 0;
    if (!source || fseek(source, 0, SEEK_END)) return false;
    long length = ftell(source);
    if (length <= 0 || length > 1024 * 1024 || fseek(source, 0, SEEK_SET)) return false;

    size_t n = (size_t)length;
    char *bytes = malloc(n + 1);
    if (!bytes) return false;
    if (fread(bytes, 1, n, source) != n || fgetc(source) != EOF || ferror(source)) {
        free(bytes);
        return false;
    }
    bytes[n] = '\0';
    *body = bytes;
    *size = n;
    return true;
}

#endif
