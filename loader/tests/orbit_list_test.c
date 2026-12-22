// Run in an empty scratch directory. Only synthetic rows are used by default.
#include "../src/orbit_list.h"

static int failures;
static const char root[] = "https://offline.invalid/";
static void check(const char *line, unsigned count, bool good) {
    FILE *f = fopen("orbit-test.tmp", "w+bx");
    if (!f) exit(2);
    fputs(line, f);
    rewind(f);
    orbit_entry *entries = orbit_read_list(f, root, count);
    if ((entries != NULL) != good) failures++;
    if (entries && (strcmp(entries[0].url, "https://offline.invalid/pack/a.txt") ||
                    strcmp(entries[0].path, "local/a.txt"))) failures++;
    free(entries);
    fclose(f);
    remove("orbit-test.tmp");
}

int main(int argc, char **argv) {
#define ROW "pack/a.txt,-1,-1,0,NotMD5,local/a.txt"
    check(ROW, 1, true);
    check(ROW "\r\n" ROW "\n", 2, true);
    check(ROW "\rjunk\n", 1, false);
    check(ROW, 4097, false);
    check(ROW, 0, false);
    check(ROW, 2, false);
    check(ROW "\n" ROW, 1, false);
    check("", 1, false);
    check("../pack/a.txt,-1,-1,0,NotMD5,a.txt", 1, false);
    check("pack/a.txt,-1,-1,0,NotMD5,../a.txt", 1, false);
    check("pack/a.txt,1,1,0,NotMD5,local/a.txt", 1, false);
    if (argc == 2) {
        FILE *f = fopen(argv[1], "rb");
        if (!f) return 2;
        orbit_entry *entries = orbit_read_list(f, root, 38);
        if (!entries) failures++;
        free(entries);
        fclose(f);
    }
    printf("Orbit list failures: %d\n", failures);
    return failures != 0;
}
