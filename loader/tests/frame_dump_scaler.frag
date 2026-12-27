#version 450
// For frame_dump_test: the interface of the engine's temporal scaler (names, set, bindings), with a content of our own.
layout(set = 1, binding = 0, std140) uniform B { vec4 CameraPos, cRTSize; layout(row_major) mat4 lastViewProjTex; vec4 vWBasisX, vWBasisY, vWBasisZ; vec2 cJitterSamples, cTemporalBlendParameter; float cLastFrameRateStaticBlend; } b;
layout(set = 1, binding = 1) uniform sampler2D sScreenSampler;
layout(set = 1, binding = 2) uniform sampler2D sScreenLinearSampler;
layout(set = 1, binding = 3) uniform sampler2D sLastScreenSample;
layout(set = 1, binding = 4) uniform sampler2D sDepthBufferSampler;
layout(location = 0) in vec2 uv;
layout(location = 0) out vec4 o;
void main() { o = mix(texture(sScreenLinearSampler, uv), texture(sLastScreenSample, uv) + texture(sDepthBufferSampler, uv) * 0 + texture(sScreenSampler, uv) * 0 + b.lastViewProjTex[0] * 0, b.cTemporalBlendParameter.x); }
