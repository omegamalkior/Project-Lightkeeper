// Private state of the optional event caption, owned by the window thread.
#pragma once
#include <stdbool.h>
#include <windows.h>

typedef struct {
    HWND owner;
    UINT_PTR id;
} EventTimer;

static inline bool event_timer_accepts(const EventTimer *timer, HWND window, UINT_PTR id) {
    return window && timer->owner == window && timer->id == id;
}

// A true result means this call registered the timer and should refresh once.
static inline bool event_timer_start(EventTimer *timer, HWND window, TIMERPROC callback) {
    if (!window || timer->owner) return false;
    if (!timer->id) timer->id = 0x4556;
    if (!SetTimer(window, timer->id, 1000, callback)) return false;
    timer->owner = window;
    return true;
}

static inline bool event_timer_stop(EventTimer *timer, HWND window) {
    if (!window || window != timer->owner) return true;
    // A queued callback can outlive cancellation and even reuse this HWND.
    // Retire its ID first. Keep the low word distinct from other panels.
    UINT_PTR retired = timer->id;
    timer->owner = NULL;
    timer->id += (UINT_PTR)1 << 16;
    // One bounded retry. Even a persistent failure cannot refresh a new title.
    return KillTimer(window, retired) || KillTimer(window, retired);
}
