/* -AA Mock render callback harness. No game or audio libraries. */
#include "lk_premix.h"
#include <math.h>
#define REQUIRE(x) do { if (!(x)) return __LINE__; } while (0)

static int check_endings(LKIdentity key) {
    LKProbe p;
    const float pulse[] = {0.5f, 0.0f};
    const enum LKDisposition reasons[] = {
        LK_COMPLETE, LK_DROP, LK_CANCEL, LK_TIMEOUT, LK_UNSPECIFIED, (enum LKDisposition)99
    };
    const enum LKResult expected[] = {
        LK_SIGNAL, LK_DROPPED, LK_CANCELLED, LK_TIMED_OUT, LK_BAD_DATA, LK_BAD_DATA
    };
    REQUIRE(LK_UNSPECIFIED == 0);
    for (unsigned i=0; i<sizeof reasons/sizeof reasons[0]; ++i) {
        REQUIRE(lk_begin(&p,key));
        REQUIRE(lk_observe(&p,key,pulse,2));
        REQUIRE(lk_finish(&p,key,reasons[i])==expected[i]);
        REQUIRE(!p.active && !lk_observe(&p,key,pulse,2));
        REQUIRE(lk_finish(&p,key,LK_COMPLETE)==LK_UNKNOWN);
    }
    // The same voice is reused before delayed terminal notifications arrive.
    LKIdentity next = key;
    next.generation++;
    REQUIRE(lk_begin(&p,next));
    REQUIRE(lk_observe(&p,next,pulse,2));
    REQUIRE(lk_finish(&p,key,LK_TIMEOUT)==LK_UNKNOWN);
    REQUIRE(lk_finish(&p,key,LK_CANCEL)==LK_UNKNOWN);
    REQUIRE(lk_finish(&p,key,LK_COMPLETE)==LK_UNKNOWN);
    REQUIRE(p.active && p.rejected==3 && p.samples==2);
    REQUIRE(p.peak==0.5f && p.squares==0.25);
    REQUIRE(lk_finish(&p,next,LK_COMPLETE)==LK_SIGNAL);
    return 0;
}

__declspec(dllexport) int check_voice(uint32_t event) {
    const float pulse[] = {0, -0.5f, 0.25f, 0};
    const float quiet[] = {0, 0};
    const float invalid[] = {0, NAN};
    LKProbe p;
    LKIdentity key = {event, 27, 18, 3};
    LKIdentity wrong[] = {
        {event ^ 1u,27,18,3}, {event,28,18,3},
        {event,27,19,3}, {event,27,18,2}
    };
    REQUIRE(lk_begin(&p,key));
    for (int i=0; i<4; ++i)
        REQUIRE(!lk_observe(&p,wrong[i],pulse,4));
    REQUIRE(p.rejected==4 && lk_end(&p)==LK_EMPTY);
    REQUIRE(lk_begin(&p,key));
    for (int i=0; i<4; ++i)
        REQUIRE(lk_finish(&p,wrong[i],LK_DROP)==LK_UNKNOWN);
    REQUIRE(p.rejected==4 && lk_finish(&p,key,LK_COMPLETE)==LK_EMPTY);
    REQUIRE(lk_begin(&p,key));
    REQUIRE(lk_observe(&p,key,quiet,2));
    REQUIRE(!lk_observe(&p,wrong[2],pulse,4));
    REQUIRE(lk_end(&p)==LK_ZERO);
    REQUIRE(lk_begin(&p,key));
    REQUIRE(lk_observe(&p,key,pulse,4));
    REQUIRE(lk_observe(&p,key,quiet,2));
    REQUIRE(lk_end(&p)==LK_SIGNAL);
    REQUIRE(p.samples==6 && p.peak==0.5f && p.squares==0.3125);
    REQUIRE(!lk_observe(&p,key,pulse,4) && lk_end(&p)==LK_UNKNOWN);
    REQUIRE(lk_begin(&p,key));
    REQUIRE(!lk_observe(&p,key,invalid,2) && lk_end(&p)==LK_BAD_DATA);
    int line = check_endings(key);
    if (line) return line;
    key.playing=0;
    REQUIRE(!lk_begin(&p,key) && lk_end(&p)==LK_UNKNOWN);
    return 0;
}
