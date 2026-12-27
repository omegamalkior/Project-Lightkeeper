// When --frame-generation may show made pictures. Kept apart from Vulkan for its test (tests/frame_gen_test.c). See docs/frame_generation.md.
//
// Two pictures for each frame of the game, one for each refresh of the screen, hold the game at half the rate of the screen. So:
// - below 60 frames a second it is off: the two would come together and then nothing for a while;
// - where the game fills the screen by itself it is off too: it would only halve its frames and add delay.
#pragma once
#include <stdbool.h>

#define FG_WINDOW 500.0        // ms that are looked at together
#define FG_OFF_BELOW 57.0      // frames a second: at half of 120 Hz they are never more than 60
#define FG_ON_FROM 72.0        // making the pictures costs time, so the game needs some to spare
#define FG_FULL 0.92           // of the rate of the screen: the game fills it
#define FG_WAIT 4              // windows in a row before it starts
#define FG_WAIT_MOST 120
#define FG_FAILED 5000.0       // ms: off again before that, and the start was a mistake
#define FG_FORGET 180000.0     // ms after which the frames asked for are FG_ON_FROM again; twice as long after each start in a row that did not hold
#define FG_FORGET_MOST 5       // the most is 16 times: 48 minutes

typedef enum { FG_KEEP, FG_START, FG_STOP_SLOW, FG_STOP_FULL, FG_STOP_DATA, FG_STOP_SCREEN } fg_change;
typedef struct {
    bool on;
    double fps;                // of the last window
    double need;               // frames a second to start: more after a start that did not hold
    int wait;                  // windows in a row to start: twice as many after a start that did not hold
    double from, waited, since, stopped, before;
    int frames, bad, good, low, full;
    int failed;                // starts in a row that did not hold
} fg_policy;

static inline fg_change fg_stop(fg_policy *p, double now, fg_change why) {
    p->on = false;
    p->good = p->low = p->full = 0;
    if (why == FG_STOP_SLOW || why == FG_STOP_FULL) {
        if (now - p->since < FG_FAILED) {
            p->wait = p->wait * 2 < FG_WAIT_MOST ? p->wait * 2 : FG_WAIT_MOST;
            if (why == FG_STOP_SLOW && p->before * 1.05 > p->need) p->need = p->before * 1.05;
            if (why == FG_STOP_SLOW && p->failed < FG_FORGET_MOST) p->failed++;
        } else p->wait = FG_WAIT, p->need = FG_ON_FROM, p->failed = 0;  // it did hold: the game has changed
        p->stopped = now;
    }
    return why;
}
// Another size of the world or of the picture: what it costs is no longer known
static inline void fg_forget(fg_policy *p) {
    if (p->wait) p->wait = FG_WAIT, p->need = FG_ON_FROM, p->failed = 0;
}
// After a pause that says nothing about the game, such as a new swapchain: what was counted so far is left out
static inline void fg_again(fg_policy *p, double now) {
    p->from = now; p->waited = 0; p->frames = p->bad = 0;
}
// Once for each frame of the game. now, waited: ms; waited is what the game has spent since the last call waiting for the screen. usable: this frame
// has all that is needed. always: also where the game fills the screen (tests).
static inline fg_change fg_step(fg_policy *p, double now, double waited, double screen, bool usable, bool always) {
    if (!p->wait) *p = (fg_policy){ .need = FG_ON_FROM, .wait = FG_WAIT, .from = now };
    p->frames++;
    p->waited += waited;
    if (!usable) p->bad++;
    double span = now - p->from;
    if (span < FG_WINDOW) return FG_KEEP;
    int frames = p->frames, bad = p->bad;
    double work = (span - p->waited) / frames;
    p->fps = frames * 1000 / span;
    fg_again(p, now);
    if (p->on) {
        if (screen < 119) return fg_stop(p, now, FG_STOP_SCREEN);
        if (bad * 2 > frames) return fg_stop(p, now, FG_STOP_DATA);
        p->low = p->fps < FG_OFF_BELOW ? p->low + 1 : 0;
        if (p->low >= 2 || p->fps < 50) return fg_stop(p, now, FG_STOP_SLOW);  // one window alone can be a single hitch
        p->full = work < 0.85 * 1000 / screen ? p->full + 1 : 0;
        if (!always && p->full >= 4) return fg_stop(p, now, FG_STOP_FULL);
        return FG_KEEP;
    }
    if (now - p->stopped > FG_FORGET * (1 << (p->failed ? p->failed - 1 : 0))) p->need = FG_ON_FROM;
    bool fits = screen >= 119 && !bad && p->fps >= p->need && (always || p->fps < FG_FULL * screen);
    p->good = fits ? p->good + 1 : 0;
    if (p->good < p->wait) return FG_KEEP;
    p->on = true;
    p->since = now; p->before = p->fps;
    p->good = p->low = p->full = 0;
    return FG_START;
}
