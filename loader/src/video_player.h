// Video player on Media Foundation (video_player.c).
#pragma once
#include "common.h"

struct video_job {
    const uint8_t *data; size_t size;   // the mp4 file
    long loops;                         // times to play it
    float (*volume)(void);              // 0 to 1, read while playing
    bool (*stopped)(const struct video_job *job);
    // A picture whose time has come: planes of w x h, w/2 x h/2 and w/2 x h/2 without gaps.
    void (*frame)(const struct video_job *job, uint8_t *y, uint8_t *u, uint8_t *v, int w, int h);
    long session;                       // for the caller
};
// Plays it on the calling thread until the end or until stopped. False if it cannot be decoded.
bool video_play(const struct video_job *job);
