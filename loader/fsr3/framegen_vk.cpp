// AMD's optical flow (ffx_opticalflow.cpp) and frame interpolation (ffx_frameinterpolation.cpp) on the backend of ffx_vk.cpp.
#include "ffx_vk.h"
#include "framegen_vk.h"
#include <FidelityFX/host/ffx_opticalflow.h>
#include <FidelityFX/host/ffx_frameinterpolation.h>
#include "ffx_frameinterpolation_private.h"
#include "framegen_spv.h"

struct framegen : ffx_vk {
    FfxOpticalflowContext flow; FfxFrameInterpolationContext frame; bool flow_made, frame_made;
    int vectors, cut, shared[3];  // the textures that AMD's code leaves to the caller
    FfxDimensions2D world, out;
    FfxSurfaceFormat format;
    uint64_t count;
};
static bool shader(FfxEffect effect, FfxPass pass, uint32_t options, const ffx_shader **out) {
    if (effect == FFX_EFFECT_OPTICALFLOW) {
        for (const ffx_shader &k : flow_shaders) if (k.pass == pass) *out = &k;
        return options == 0;
    }
    for (const ffx_shader &k : frame_shaders) if (k.pass == pass) *out = &k;
    return !*out || options == (FRAMEINTERPOLATION_SHADER_PERMUTATION_LOW_RES_MOTION_VECTORS | FRAMEINTERPOLATION_SHADER_PERMUTATION_DEPTH_INVERTED);  // none: the debug view
}
static bool setup(framegen *f) {
    FfxOpticalflowContextDescription o = {};
    ffx_vk_interface(f, &o.backendInterface);
    o.resolution = f->out;
    f->flow_made = true;
    FfxErrorCode e = ffxOpticalflowContextCreate(&f->flow, &o);
    if (e != FFX_OK) { ffx_vk_fail(f, "ffxOpticalflowContextCreate", e); return false; }
    FfxFrameInterpolationContextDescription d = {};
    d.flags = FFX_FRAMEINTERPOLATION_ENABLE_DEPTH_INVERTED;
    d.maxRenderSize = f->world; d.displaySize = f->out;
    d.backBufferFormat = d.previousInterpolationSourceFormat = f->format;
    ffx_vk_interface(f, &d.backendInterface);
    f->frame_made = true;
    e = ffxFrameInterpolationContextCreate(&f->frame, &d);
    if (e != FFX_OK) { ffx_vk_fail(f, "ffxFrameInterpolationContextCreate", e); return false; }
    FfxOpticalflowSharedResourceDescriptions a;
    FfxFrameInterpolationSharedResourceDescriptions b;
    if (ffxOpticalflowGetSharedResourceDescriptions(&f->flow, &a) != FFX_OK || ffxFrameInterpolationGetSharedResourceDescriptions(&f->frame, &b) != FFX_OK) return false;
    return (f->vectors = ffx_vk_create(f, &a.opticalFlowVector)) && (f->cut = ffx_vk_create(f, &a.opticalFlowSCD)) &&
        (f->shared[0] = ffx_vk_create(f, &b.dilatedDepth)) && (f->shared[1] = ffx_vk_create(f, &b.dilatedMotionVectors)) &&
        (f->shared[2] = ffx_vk_create(f, &b.reconstructedPrevNearestDepth)) && !f->failed;
}
framegen *framegen_create(PFN_vkGetInstanceProcAddr gipa, VkInstance instance, VkPhysicalDevice gpu, PFN_vkGetDeviceProcAddr gdpa, VkDevice device,
                          uint32_t world_w, uint32_t world_h, uint32_t out_w, uint32_t out_h, VkFormat format, uint32_t in_flight, void (*message)(const char *)) {
    if (format != VK_FORMAT_R8G8B8A8_UNORM) { if (message) message("frame generation: only for R8G8B8A8_UNORM"); return NULL; }
    framegen *f = (framegen *)calloc(1, sizeof *f);
    if (!f) return NULL;
    f->world = { world_w, world_h }; f->out = { out_w, out_h }; f->format = FFX_SURFACE_FORMAT_R8G8B8A8_UNORM; f->shader = shader;
    if (ffx_vk_start(f, gipa, instance, gpu, gdpa, device, in_flight, true, message) && setup(f)) return f;
    framegen_destroy(f);
    return NULL;
}
static FfxResource guest(ffx_guest *to, const framegen_image *i, FfxDimensions2D s, FfxSurfaceFormat format) {
    *to = { i->view, i->layout, i->image };
    FfxResource r = {};
    if (i->view) r.resource = to;
    r.state = FFX_RESOURCE_STATE_COMPUTE_READ;
    r.description.type = FFX_RESOURCE_TYPE_TEXTURE2D; r.description.format = format;
    r.description.width = s.width; r.description.height = s.height; r.description.depth = r.description.mipCount = 1;
    return r;
}
bool framegen_record(framegen *f, VkCommandBuffer cb, const framegen_frame *in) {
    if (f->failed) return false;
    ffx_vk_begin(f);
    ffx_guest g[5];
    const FfxResource shown = guest(&g[0], &in->shown, f->out, f->format), scene = guest(&g[1], &in->scene, f->out, f->format);
    const bool reset = in->reset || !f->count;

    FfxFrameInterpolationPrepareDescription p = {};
    p.commandList = (FfxCommandList)cb;
    p.renderSize = f->world;
    p.jitterOffset = { in->jitter_x, in->jitter_y };
    p.motionVectorScale = { in->motion_x, in->motion_y };
    p.frameTimeDelta = in->frame_ms; p.cameraNear = in->near_plane; p.cameraFar = in->far_plane; p.cameraFovAngleVertical = in->fov_y; p.viewSpaceToMetersFactor = 1;
    p.depth = guest(&g[2], &in->depth, f->world, FFX_SURFACE_FORMAT_UNKNOWN);
    p.motionVectors = guest(&g[3], &in->motion, f->world, FFX_SURFACE_FORMAT_UNKNOWN);
    p.dilatedDepth = ffx_vk_own(f, f->shared[0]); p.dilatedMotionVectors = ffx_vk_own(f, f->shared[1]); p.reconstructedPrevDepth = ffx_vk_own(f, f->shared[2]);
    p.frameID = f->count;
    FfxErrorCode e = ffxFrameInterpolationPrepare(&f->frame, &p);
    if (e != FFX_OK) ffx_vk_fail(f, "ffxFrameInterpolationPrepare", e);

    FfxOpticalflowDispatchDescription o = {};
    o.commandList = p.commandList;
    o.color = in->scene.view ? scene : shown;
    o.opticalFlowVector = ffx_vk_own(f, f->vectors); o.opticalFlowSCD = ffx_vk_own(f, f->cut);
    o.reset = reset;
    e = ffxOpticalflowContextDispatch(&f->flow, &o);
    if (e != FFX_OK) ffx_vk_fail(f, "ffxOpticalflowContextDispatch", e);

    FfxFrameInterpolationDispatchDescription d = {};
    d.commandList = p.commandList;
    d.displaySize = f->out; d.renderSize = f->world;
    d.currentBackBuffer = shown; d.currentBackBuffer_HUDLess = scene;
    d.output = guest(&g[4], &in->output, f->out, f->format);
    d.interpolationRect = { 0, 0, (int32_t)f->out.width, (int32_t)f->out.height };
    d.opticalFlowVector = o.opticalFlowVector; d.opticalFlowSceneChangeDetection = o.opticalFlowSCD;
    d.opticalFlowBlockSize = 8; d.opticalFlowBufferSize = { d.opticalFlowVector.description.width, d.opticalFlowVector.description.height };
    d.opticalFlowScale = { 1.0f / (float)f->out.width, 1.0f / (float)f->out.height };
    d.cameraNear = in->near_plane; d.cameraFar = in->far_plane; d.cameraFovAngleVertical = in->fov_y; d.viewSpaceToMetersFactor = 1;
    d.frameTimeDelta = in->frame_ms; d.reset = reset;
    d.backBufferTransferFunction = FFX_BACKBUFFER_TRANSFER_FUNCTION_SRGB;
    d.frameID = f->count++;
    d.dilatedDepth = p.dilatedDepth; d.dilatedMotionVectors = p.dilatedMotionVectors; d.reconstructedPrevDepth = p.reconstructedPrevDepth;
    e = ffxFrameInterpolationDispatch(&f->frame, &d);
    if (e != FFX_OK) ffx_vk_fail(f, "ffxFrameInterpolationDispatch", e);
    ffx_vk_end(f);
    return !f->failed;
}
uint64_t framegen_memory(const framegen *f) { return f->bytes; }
void framegen_destroy(framegen *f) {
    if (!f) return;
    if (f->frame_made) ffxFrameInterpolationContextDestroy(&f->frame);
    if (f->flow_made) ffxOpticalflowContextDestroy(&f->flow);
    ffx_vk_stop(f);
    free(f);
}
