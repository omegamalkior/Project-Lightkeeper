// Deterministic test for the event caption. No HWND or OS timer is created.
#include <windows.h>
#include <stdio.h>
#include <stdbool.h>

static unsigned registrations, cancellations, refreshes, next_failures;
static bool fail_start;
static HWND live_window;
static UINT_PTR live_id;
static TIMERPROC pending;

static UINT_PTR test_register(HWND h, UINT_PTR id, UINT ms, TIMERPROC cb) {
    registrations++;
    if (fail_start || !h || !id || ms != 1000 || !cb || live_window) return 0;
    live_window = h;
    pending = cb;
    return live_id = id;
}

static BOOL test_cancel(HWND h, UINT_PTR id) {
    cancellations++;
    if (next_failures) { next_failures--; return FALSE; }
    if (live_window != h || live_id != id) return FALSE;
    live_window = NULL;
    return TRUE;
}

#define SetTimer test_register
#define KillTimer test_cancel
#include "../src/event_timer.h"
#undef KillTimer
#undef SetTimer

static EventTimer timer;

static void CALLBACK tick(HWND h, UINT msg, UINT_PTR id, DWORD time) {
    (void)msg;
    (void)time;
    if (event_timer_accepts(&timer, h, id)) refreshes++;
}

#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d: %s\n", __LINE__, #x); return 1; } } while (0)

int main(void) {
    HWND first = (HWND)(UINT_PTR)1, other = (HWND)(UINT_PTR)2;
    CHECK(!event_timer_start(&timer, NULL, tick));
    CHECK(event_timer_start(&timer, first, tick));
    CHECK(!event_timer_start(&timer, first, tick));
    CHECK(!event_timer_start(&timer, other, tick));
    CHECK(registrations == 1);
    UINT_PTR old = live_id;
    pending(other, WM_TIMER, old, 0);
    pending(first, WM_TIMER, old + 1, 0);
    CHECK(refreshes == 0);
    pending(first, WM_TIMER, old, 0);
    CHECK(refreshes == 1);
    CHECK(event_timer_stop(&timer, other) && cancellations == 0);
    CHECK(event_timer_stop(&timer, first));
    CHECK(event_timer_stop(&timer, first));
    CHECK(!live_window && cancellations == 1);
    pending(first, WM_TIMER, old, 0);
    CHECK(refreshes == 1);

    fail_start = true;
    CHECK(!event_timer_start(&timer, first, tick));
    CHECK(!live_window && !timer.owner);
    fail_start = false;
    CHECK(event_timer_start(&timer, first, tick));
    CHECK(live_id != old);
    pending(first, WM_TIMER, old, 0);
    CHECK(refreshes == 1);
    pending(first, WM_TIMER, live_id, 0);
    CHECK(refreshes == 2);

    next_failures = 1;
    CHECK(event_timer_stop(&timer, first));
    CHECK(!live_window && cancellations == 3);
    pending(first, WM_TIMER, live_id, 0);
    CHECK(refreshes == 2);

    CHECK(event_timer_start(&timer, other, tick));
    next_failures = 2;
    CHECK(!event_timer_stop(&timer, other));
    CHECK(cancellations == 5 && !timer.owner);
    pending(other, WM_TIMER, live_id, 0);
    CHECK(refreshes == 2);
    puts("Event timer lifecycle passed");
    return 0;
}
