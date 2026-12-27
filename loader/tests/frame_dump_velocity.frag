#version 450
// For frame_dump_test: the engine's pass of vectors. Only objects that move of their own write; the rest keeps the clear value.
layout(set = 0, binding = 0) uniform sampler2D motion;
layout(set = 0, binding = 1) uniform sampler2D depth;
layout(set = 0, binding = 2) uniform sampler2D camera;  // the vectors of the same scene with the objects standing still
layout(location = 0) out vec2 v;
void main() {
    ivec2 p = ivec2(gl_FragCoord.xy);
    vec2 m = texelFetch(motion, p, 0).xy;
    v = distance(m, texelFetch(camera, p, 0).xy) > 1e-5 ? m : vec2(10);
    gl_FragDepth = texelFetch(depth, p, 0).x;
}
