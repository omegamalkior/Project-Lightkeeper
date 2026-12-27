#version 450
// The vertex shader for fsr3_test: one triangle over the whole picture.
layout(location = 0) out vec2 uv;
void main() { uv = vec2(gl_VertexIndex == 1 ? 2 : 0, gl_VertexIndex == 2 ? 2 : 0); gl_Position = vec4(uv * 2 - 1, 0, 1); }
