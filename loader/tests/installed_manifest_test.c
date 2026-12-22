// Synthetic cases only. No game files or network required.
#include "../src/installed_manifest.h"

#define CHECK(expr) do { if (!(expr)) { fprintf(stderr, "check failed at line %d\n", __LINE__); return 1; } } while (0)

int main(void) {
    const char *manifest = INSTALLED_UPDATE_PREFIX INSTALLED_MANIFEST_NAME;
    const char *hotfix = INSTALLED_UPDATE_PREFIX INSTALLED_HOTFIX_NAME;
    const char *a = installed_update_path(manifest, true, 0);
    const char *b = installed_update_path(hotfix, true, 0);
    CHECK(a && !strcmp(a, INSTALLED_PATCH_DIR INSTALLED_MANIFEST_NAME));
    CHECK(b && !strcmp(b, INSTALLED_PATCH_DIR INSTALLED_HOTFIX_NAME));
    CHECK(!installed_update_path(manifest, false, 0));
    CHECK(!installed_update_path(hotfix, false, 0));
    CHECK(!installed_update_path(manifest, true, 47000));
    CHECK(!installed_update_path(hotfix, true, 47000));
    CHECK(!installed_update_path(NULL, true, 0));
    CHECK(!installed_update_path("", true, 0));
    CHECK(!installed_update_path(INSTALLED_UPDATE_PREFIX INSTALLED_MANIFEST_NAME "?extra", true, 0));
    CHECK(!installed_update_path(INSTALLED_UPDATE_PREFIX INSTALLED_HOTFIX_NAME ".old", true, 0));
    CHECK(!installed_update_path("https://example.invalid/pl/Global_" INSTALLED_MANIFEST_NAME, true, 0));

    size_t n = 99;
    char *buf = NULL;
    CHECK(!read_installed_update(NULL, &buf, &n) && !buf && !n);
    FILE *file = tmpfile();
    CHECK(file);
    CHECK(!read_installed_update(file, &buf, &n) && !buf && !n);

    // The byte count and data passed to the client must be exact.
    const char input[] = "sample\r\nline\0tail";
    CHECK(fwrite(input, 1, sizeof input - 1, file) == sizeof input - 1);
    CHECK(read_installed_update(file, &buf, &n));
    CHECK(n == sizeof input - 1 && memcmp(buf, input, n) == 0 && buf[n] == 0);
    free(buf);

    CHECK(!fseek(file, 1024 * 1024 - 1, SEEK_SET) && fputc('x', file) == 'x');
    CHECK(read_installed_update(file, &buf, &n));
    CHECK(n == 1024 * 1024 && buf[n - 1] == 'x');
    free(buf);

    CHECK(!fseek(file, 0, SEEK_END) && fputc('y', file) == 'y');
    CHECK(!read_installed_update(file, &buf, &n) && !buf && !n);
    CHECK(!fclose(file));
    puts("Offline metadata selection and byte checks passed.");
    return 0;
}
