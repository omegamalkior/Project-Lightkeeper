// Synthetic video with no hardware audio. Build through audio_startup.py. -A
#if !defined(TEST_VIDEO_OUTPUT) || !defined(waveOutOpen)
#error The video test requires the fake audio backend
#endif
#include "video_player.h"
#include <stdarg.h>

options_t g_opt;
volatile LONG test_video_opens;
static unsigned frames;
static bool bad_frame;

void log_msg(int level, const char *tag, const char *fmt, ...) {
    (void)level;
    (void)tag;
    va_list args;
    va_start(args, fmt);
    vfprintf(stderr, fmt, args);
    va_end(args);
    fputc('\n', stderr);
}

static float volume(void) { return 1.0f; }
static bool stopped(const struct video_job *job) { (void)job; return false; }
static void frame(const struct video_job *job, uint8_t *y, uint8_t *u, uint8_t *v, int w, int h) {
    (void)job;
    if (!y || !u || !v || w != 64 || h != 64) bad_frame = true;
    frames++;
}

int main(int argc, char **argv) {
    if (argc != 2 || (strcmp(argv[1], "silent") && strcmp(argv[1], "normal"))) return 2;
    g_opt.silent_audio = !strcmp(argv[1], "silent");
    static uint8_t bytes[65536];
    FILE *file = fopen("test-video.mp4", "rb");
    if (!file) return 3;
    size_t size = fread(bytes, 1, sizeof bytes, file);
    int valid = feof(file) && !ferror(file) && size > 0;
    fclose(file);
    if (!valid) return 4;
    struct video_job job = {
        .data = bytes, .size = size, .loops = 1,
        .volume = volume, .stopped = stopped, .frame = frame,
    };
    bool ok = video_play(&job);
    printf("mode=%s frames=%u opens=%ld\n", argv[1], frames, test_video_opens);
    if (!ok || !frames || bad_frame) return 5;
    return test_video_opens == (g_opt.silent_audio ? 0 : 1) ? 0 : 6;
}
