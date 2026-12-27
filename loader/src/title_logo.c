// "Project Lightkeeper" in the place of the game's logo, on the title screen and in the launcher. See docs/title_logo.md.
//
// The game's files stay as they are: vk_astc.c shows us the pictures of the right size on their way to the GPU, and the
// logos among them are recognised by their hash. Ours are in loader/assets/title_logo.bin (made by tools/title_logo.py).
#include "title_logo.h"
#include "common.h"
#include <string.h>

extern const uint8_t title_logo_data[];  // title_logo.S

// Ours: whole BC7 block rows, the first one of them at row `first`; the rest of the picture is empty.
enum { LETTERS, SHADOW, OUTLINE, LAUNCHER };
static const struct { uint32_t w, h, first, last; } g_ours[] = {
    { 944, 348, 23, 66 }, { 944, 348, 23, 66 }, { 944, 348, 23, 66 }, { 604, 188, 9, 37 } };
static const struct { uint64_t hash; int ours; const char *what; } g_game[] = {
    { 0x993bab5912435e94, LETTERS, "the title" },
    { 0xaa42f4b1ee3da716, LETTERS, "the title (cn)" },
    { 0x69b651d1a52a8399, LETTERS, "the title (hk)" },
    { 0x3967b6e2f23b534a, SHADOW, "the shadow of the title" },
    { 0xbd8c367461ebc559, OUTLINE, "the outline of the title" },
    { 0xa8f645334697fad9, LAUNCHER, "the launcher" },
};

static size_t row_bytes(uint32_t w) { return (size_t)(w / 4) * 16; }
size_t title_logo_bytes(uint32_t w, uint32_t h) {
    for (size_t i = 0; i < sizeof g_ours / sizeof *g_ours; i++)
        if (g_ours[i].w == w && g_ours[i].h == h) return row_bytes(w) * (h / 4);
    return 0;
}

static uint64_t hash(const uint8_t *p, size_t n) {  // FNV-1a over words of 8 bytes
    uint64_t h = 0xcbf29ce484222325;
    for (size_t i = 0; i + 8 <= n; i += 8) {
        uint64_t v;
        memcpy(&v, p + i, 8);
        h = (h ^ v) * 0x100000001b3;
    }
    return h;
}

bool title_logo_draw(uint8_t *px, uint32_t w, uint32_t h) {
    size_t n = title_logo_bytes(w, h);
    if (!n) return false;
    uint64_t have = hash(px, n);
    for (size_t i = 0; i < sizeof g_game / sizeof *g_game; i++) {
        int k = g_game[i].ours;
        if (g_game[i].hash != have || g_ours[k].w != w || g_ours[k].h != h) continue;
        const uint8_t *from = title_logo_data;
        for (int j = 0; j < k; j++) from += row_bytes(g_ours[j].w) * (g_ours[j].last - g_ours[j].first);
        for (size_t at = 0; at < n; at += 16) memcpy(px + at, from, 16);  // its first block is empty
        memcpy(px + g_ours[k].first * row_bytes(w), from, (g_ours[k].last - g_ours[k].first) * row_bytes(w));
        LOGI("title logo: ours in the place of %s", g_game[i].what);
        return true;
    }
    return false;
}
