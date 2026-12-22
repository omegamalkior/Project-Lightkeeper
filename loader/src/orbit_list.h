// The patch launcher also supplies whole-file requests via a local CSV list.
// Keep this parser independent of JNI so the exact queue can be tested offline.
#pragma once
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct { char url[1024], path[512]; } orbit_entry;

static bool orbit_relative(const char *s) {
    if (!*s || *s == '/' || strstr(s, "..") || strstr(s, "//")) return false;
    return strspn(s, "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_@.-/") == strlen(s);
}

// Observed type=list, offset=0, size=0, rammode=true. Reject other layouts
// instead of silently treating ranges or partially parsed rows as full files.
static orbit_entry *orbit_read_list(FILE *f, const char *root, unsigned count) {
    if (!f || !count || count > 4096 || strncmp(root, "https://", 8)) return NULL;
    const char *host = root + 8;
    size_t n = strspn(host, "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-");
    if (!n || n >= 255 || strcmp(host + n, "/") || strstr(host, "..")) return NULL;
    orbit_entry *entries = calloc(count, sizeof *entries);
    if (!entries) return NULL;
    char line[2048];
    unsigned i = 0;
    for (;;) {
        size_t len = 0;
        int ch;
        while ((ch = fgetc(f)) != EOF && ch != '\n') {
            if (!ch || len == sizeof line - 1) goto fail;
            line[len++] = (char)ch;
        }
        if (!len && ch == EOF) break;
        if (len && line[len - 1] == '\r') len--;
        line[len] = 0;
        if (!len) continue;
        if (i >= count) goto fail;
        const char middle[] = ",-1,-1,0,NotMD5,";
        char *p = strstr(line, middle);
        if (!p) goto fail;
        *p = 0;
        const char *path = p + sizeof middle - 1;
        if (!orbit_relative(line) || !orbit_relative(path) ||
            strlen(path) >= sizeof entries[i].path ||
            strlen(root) + strlen(line) >= sizeof entries[i].url) goto fail;
        strcpy(entries[i].url, root);
        strcat(entries[i].url, line);
        strcpy(entries[i].path, path);
        i++;
    }
    if (i == count && !ferror(f)) return entries;
fail:
    free(entries);
    return NULL;
}
