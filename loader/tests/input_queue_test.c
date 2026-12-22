// Compile as a standalone test with clang -std=c17. No game or input device required.
#include "../src/input.c"

int g_log_level;
void log_msg(int level, const char *tag, const char *fmt, ...) { (void)level; (void)tag; (void)fmt; }
int android_looper_add_fd(void *loop, int fd, int id, void *cb, void *data) {
    (void)loop; (void)fd; (void)id; (void)cb; (void)data;
    return 1;
}

// Model the queue's eventfd semaphore. A dropped event must not post a token.
static int tokens, failures;
#define CHECK(expr) do { if (!(expr)) { fprintf(stderr, "line %d: %s\n", __LINE__, #expr); failures++; } } while (0)
int shim_eventfd_create(unsigned init, int flags) { (void)flags; tokens = (int)init; return 7; }
int64_t shim_fd_write(int fd, const void *buf, size_t n) {
    CHECK(fd == 7 && n == 8 && *(const uint64_t *)buf == 1);
    tokens++;
    return 8;
}
int64_t shim_fd_read(int fd, void *buf, size_t n) {
    CHECK(fd == 7 && n == 8 && tokens > 0);
    tokens--;
    *(uint64_t *)buf = 1;
    return 8;
}

static void drain(in_queue *q, int expected) {
    int held = 0, presses = 0, releases = 0;
    in_event *e;
    CHECK(tokens <= 512);
    while (sh_AInputQueue_getEvent(q, &e) == 0) {
        bool key = sh_AInputEvent_getType(e) == 1;
        int action = key ? sh_AKeyEvent_getAction(e) : sh_AMotionEvent_getAction(e);
        int code = key ? sh_AKeyEvent_getKeyCode(e) : 0;
        CHECK(!key || code == 30 || code == 31);
        int bit = !key ? 1 : code == 30 ? 2 : 4;
        if (action == 0 && !(key && sh_AKeyEvent_getRepeatCount(e))) {
            CHECK(!(held & bit));
            held |= bit;
            presses++;
        } else {
            CHECK(held & bit);
            if (action == 1) {
                held &= ~bit;
                releases++;
            }
        }
        sh_AInputQueue_finishEvent(q, e, 1);
    }
    CHECK(!tokens && !sh_AInputQueue_hasEvents(q));
    CHECK(!held && presses == expected && releases == expected);
}

int main(void) {
    in_queue *q = input_queue();
    sh_AInputQueue_attachLooper(q, NULL, 0, NULL, NULL);
    const int loads[] = {0, 510, 511, 512, 4096};
    for (int key = 0; key < 2; ++key) {
        for (size_t i = 0; i < sizeof loads / sizeof loads[0]; ++i) {
            if (key) input_key(30, true, 0);
            else input_touch(0, 1, 2);
            for (int j = 0; j < loads[i]; ++j) {
                if (key) input_key(30, true, 1);
                else input_touch(2, j, 20);
            }
            if (key) input_key(30, false, 0);
            else input_touch(1, 100, 200);
            drain(q, 1);
        }
    }
    input_key(30, true, 0);
    input_touch(0, 1, 2);
    input_key(31, true, 0);
    for (int i = 0; i < 4096; ++i) input_touch(2, i, 20);
    input_key(31, false, 0);
    input_touch(1, 100, 200);
    input_key(30, false, 0);
    drain(q, 3);

    // With a single slot left a new press cannot be paired. A rejected
    // press must not leave a repeat, motion or orphaned release behind.
    for (int i = 0; i < 254; ++i) {
        input_touch(0, 2, 3);
        if (i == 0) input_touch(2, 3, 4);
        input_touch(1, 2, 3);
    }
    input_key(30, true, 0);
    input_key(31, true, 0);
    input_touch(0, 1, 2);
    input_key(30, false, 0);
    drain(q, 255);
    input_key(31, true, 1);
    input_key(31, false, 0);
    input_touch(2, 1, 2);
    input_touch(1, 1, 2);
    drain(q, 0);

    // The press may already have been consumed when the reader stalls.
    input_touch(0, 1, 2);
    in_event *e;
    if (sh_AInputQueue_getEvent(q, &e) != 0) return 1;
    CHECK(e->action == 0);
    sh_AInputQueue_finishEvent(q, e, 1);
    for (int i = 0; i < 4096; ++i) input_touch(2, i, 20);
    input_touch(1, -1, -1);  // lost capture
    CHECK(tokens == 512);
    int ups = 0;
    while (sh_AInputQueue_getEvent(q, &e) == 0) {
        if (e->action == 1) {
            CHECK(e->x[0] == 4095 && e->y[0] == 20);
            ups++;
        }
        sh_AInputQueue_finishEvent(q, e, 1);
    }
    CHECK(ups == 1 && !tokens);
    sh_AInputQueue_detachLooper(q);
    printf("Input queue: %d failed checks\n", failures);
    return failures != 0;
}
