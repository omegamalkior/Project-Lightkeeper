// AMD FidelityFX Super Resolution 1 in the place of the game's SGSR shader: same bindings, same constants.
// The algorithm is in ffx_a.h and ffx_fsr1.h (AMD, MIT licence, unchanged). Built by build.ps1 into src/fsr1_spv.h.
// Without RCAS defined: EASU alone (scaling). With it: EASU for the pixel and its four neighbours, then RCAS (sharpening).
#version 450
#extension GL_GOOGLE_include_directive : require

layout(set = 1, binding = 0, std140) uniform Block { vec4 source; } u;  // width, height, 1/width, 1/height of the small picture
layout(set = 1, binding = 1) uniform sampler2D tex;
layout(location = 0) in vec2 uv;
layout(location = 0) out vec4 color;

#define A_GPU 1
#define A_GLSL 1
#include "ffx_a.h"
#define FSR_EASU_F 1
AF4 FsrEasuRF(AF2 p) { return textureGather(tex, p, 0); }
AF4 FsrEasuGF(AF2 p) { return textureGather(tex, p, 1); }
AF4 FsrEasuBF(AF2 p) { return textureGather(tex, p, 2); }
#ifdef RCAS
#define FSR_RCAS_F 1
AF4 FsrRcasLoadF(ASU2 p);
void FsrRcasInputF(inout AF1 r, inout AF1 g, inout AF1 b) {}
#endif
#include "ffx_fsr1.h"

// What FsrEasuCon makes, but the place in the small picture comes from the texture coordinates, not from the pixel's number.
vec3 easu(vec2 at) {
    vec2 r = u.source.zw;
    vec4 con0 = vec4(0, 0, at * u.source.xy - 0.5);
    AF3 c;
    FsrEasuF(c, AU2(0), floatBitsToUint(con0), floatBitsToUint(vec4(r.x, r.y, r.x, -r.y)),
             floatBitsToUint(vec4(-r.x, 2 * r.y, r.x, 2 * r.y)), floatBitsToUint(vec4(0, 4 * r.y, 0, 0)));
    return c;
}
#ifdef RCAS
vec2 stepx, stepy;
AF4 FsrRcasLoadF(ASU2 p) { return vec4(easu(uv + stepx * p.x + stepy * p.y), 1); }  // p counts from this pixel
#endif

void main() {
    vec3 c;
#ifdef RCAS
    stepx = dFdx(uv);
    stepy = dFdy(uv);
    FsrRcasF(c.r, c.g, c.b, AU2(0), uvec4(floatBitsToUint(exp2(-0.5)), 0, 0, 0));  // 0 stops is the sharpest; the engine's own RCAS has 0.5
#else
    c = easu(uv);
#endif
    color = vec4(c, textureLod(tex, uv, 0).a);
}
