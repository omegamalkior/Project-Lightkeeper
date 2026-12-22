/* -AA Mock render callback harness. No game or audio libraries. */
#include "lk_premix.h"
#include <math.h>
#define REQUIRE(x) do { if (!(x)) return __LINE__; } while (0)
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
    key.playing=0;
    REQUIRE(!lk_begin(&p,key) && lk_end(&p)==LK_UNKNOWN);
    return 0;
}
