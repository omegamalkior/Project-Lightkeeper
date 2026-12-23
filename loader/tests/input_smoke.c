// Exercise capture loss and keyboard releases without polling any devices.
#include "../src/input.c"
#include <assert.h>

int g_log_level;
// The input module also links the controller polling path. This isolated
// queue test must never start polling or reach a real window or controller.
void *window_hwnd(void) { abort(); }
void window_size(int *w, int *h) { abort(); }
bool gamepad_connect(int pad) { abort(); }
void gamepad_disconnect(int pad) { abort(); }
void log_msg(int level, const char *tag, const char *fmt, ...) {}
int android_looper_add_fd(void *l, int fd, int id, void *cb, void *data) { abort(); }
static int signals;
int shim_eventfd_create(unsigned initial, int flags) {
    assert(initial == 0);
    return 1;
}
int64_t shim_fd_write(int fd, const void *buf, size_t n) {
    assert(fd == 1 && n == 8 && *(const uint64_t *)buf == 1);
    ++signals;
    return 8;
}
int64_t shim_fd_read(int fd, void *buf, size_t n) {
    assert(fd == 1 && n == 8 && signals > 0);
    --signals;
    *(uint64_t *)buf = 1;
    return 8;
}

int main(void) {
    in_queue *q = input_queue();
    // Skip attachLooper so tests never start device polling.
    InterlockedExchange(&g_queue_live, 1);
    input_touch(0, 1, 2);
    input_touch(2, 30, 40);
    input_touch(1, -1, -1);
    input_touch(1, -1, -1);  // already released
    input_key(62, true, 0);
    input_key(62, false, 0);
    const int actions[] = {0, 2, 1, 0, 1};
    assert(signals == 5);
    in_event *e = NULL;
    for (int i = 0; i < 5; ++i) {
        assert(sh_AInputQueue_getEvent(q, &e) == 0);
        assert(e->type == (i < 3 ? 2 : 1) && e->action == actions[i]);
        if (i == 2) assert(e->x[0] == 30 && e->y[0] == 40);
        if (i >= 3) assert(e->keycode == 62);
        sh_AInputQueue_finishEvent(q, e, 1);
    }
    assert(!signals && !sh_AInputQueue_hasEvents(q));
    return 0;
}
