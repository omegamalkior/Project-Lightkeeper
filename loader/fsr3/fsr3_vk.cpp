// AMD's FSR 3.1 upscaler (ffx_fsr3upscaler.cpp) on the backend of ffx_vk.cpp.
#include "ffx_vk.h"
#include "fsr3_vk.h"
#include <FidelityFX/host/ffx_fsr3upscaler.h>
#include "ffx_fsr3upscaler_private.h"
#include "fsr3_spv.h"

struct fsr3 : ffx_vk {
    FfxFsr3UpscalerContext context; bool made;
    int shared[3];  // the three textures that AMD's code leaves to the caller
    fsr3_size world, out;
};
static bool shader(FfxEffect, FfxPass pass, uint32_t options, const ffx_shader **out) {
    for (const ffx_shader &k : fsr3_shaders) if (k.pass == pass) *out = &k;
    if (!*out) return true;  // the debug view and the automatic mask: never scheduled here
    uint32_t sharpen = pass == FFX_FSR3UPSCALER_PASS_ACCUMULATE_SHARPEN ? FSR3UPSCALER_SHADER_PERMUTATION_ENABLE_SHARPENING : 0;
    return options == (sharpen | FSR3UPSCALER_SHADER_PERMUTATION_USE_LANCZOS_TYPE | FSR3UPSCALER_SHADER_PERMUTATION_LOW_RES_MOTION_VECTORS | FSR3UPSCALER_SHADER_PERMUTATION_DEPTH_INVERTED);
}
static bool setup(fsr3 *f) {
    FfxFsr3UpscalerContextDescription d = {};
    d.flags = FFX_FSR3UPSCALER_ENABLE_DEPTH_INVERTED;
    d.maxRenderSize = { f->world.width, f->world.height };
    d.maxUpscaleSize = { f->out.width, f->out.height };
    ffx_vk_interface(f, &d.backendInterface);
    f->made = true;
    FfxErrorCode e = ffxFsr3UpscalerContextCreate(&f->context, &d);
    if (e != FFX_OK) { ffx_vk_fail(f, "ffxFsr3UpscalerContextCreate", e); return false; }
    FfxFsr3UpscalerSharedResourceDescriptions s;
    e = ffxFsr3UpscalerGetSharedResourceDescriptions(&f->context, &s);
    if (e != FFX_OK) { ffx_vk_fail(f, "ffxFsr3UpscalerGetSharedResourceDescriptions", e); return false; }
    const FfxCreateResourceDescription *three[3] = { &s.dilatedDepth, &s.dilatedMotionVectors, &s.reconstructedPrevNearestDepth };
    for (int i = 0; i < 3; i++) if (!(f->shared[i] = ffx_vk_create(f, three[i]))) return false;
    return !f->failed;
}
fsr3 *fsr3_create(PFN_vkGetInstanceProcAddr gipa, VkInstance instance, VkPhysicalDevice gpu, PFN_vkGetDeviceProcAddr gdpa, VkDevice device,
                  fsr3_size world, fsr3_size out, uint32_t in_flight, void (*message)(const char *)) {
    fsr3 *f = (fsr3 *)calloc(1, sizeof *f);
    if (!f) return NULL;
    f->world = world; f->out = out; f->shader = shader;
    if (ffx_vk_start(f, gipa, instance, gpu, gdpa, device, in_flight, false, message) && setup(f)) return f;
    fsr3_destroy(f);
    return NULL;
}
static FfxResource guest(const ffx_guest *i, fsr3_size s, FfxResourceStates state) {
    FfxResource r = {};
    r.resource = (void *)i; r.state = state;
    r.description.type = FFX_RESOURCE_TYPE_TEXTURE2D;
    r.description.width = s.width; r.description.height = s.height; r.description.depth = r.description.mipCount = 1;
    return r;
}
bool fsr3_record(fsr3 *f, VkCommandBuffer cb, const fsr3_frame *in) {
    if (f->failed) return false;
    ffx_vk_begin(f);
    const ffx_guest color = { in->color.view, in->color.layout, VK_NULL_HANDLE }, depth = { in->depth.view, in->depth.layout, VK_NULL_HANDLE },
        motion = { in->motion.view, in->motion.layout, VK_NULL_HANDLE }, out = { in->output, VK_IMAGE_LAYOUT_GENERAL, VK_NULL_HANDLE };
    FfxFsr3UpscalerDispatchDescription d = {};
    d.commandList = (FfxCommandList)cb;
    d.color = guest(&color, f->world, FFX_RESOURCE_STATE_COMPUTE_READ);
    d.depth = guest(&depth, f->world, FFX_RESOURCE_STATE_COMPUTE_READ);
    d.motionVectors = guest(&motion, f->world, FFX_RESOURCE_STATE_COMPUTE_READ);
    d.output = guest(&out, f->out, FFX_RESOURCE_STATE_UNORDERED_ACCESS);
    FfxResource *three[3] = { &d.dilatedDepth, &d.dilatedMotionVectors, &d.reconstructedPrevNearestDepth };
    for (int i = 0; i < 3; i++) *three[i] = ffx_vk_own(f, f->shared[i]);
    d.jitterOffset = { in->jitter_x, in->jitter_y };
    d.motionVectorScale = { in->motion_x, in->motion_y };
    d.renderSize = { f->world.width, f->world.height };
    d.upscaleSize = { f->out.width, f->out.height };
    d.enableSharpening = in->sharpness >= 0; d.sharpness = in->sharpness > 0 ? in->sharpness : 0;
    d.frameTimeDelta = in->frame_ms; d.preExposure = 1; d.reset = in->reset;
    d.cameraNear = in->far_plane; d.cameraFar = in->near_plane;  // AMD's order for depth with near = 1
    d.cameraFovAngleVertical = in->fov_y; d.viewSpaceToMetersFactor = 1;
    FfxErrorCode e = ffxFsr3UpscalerContextDispatch(&f->context, &d);
    if (e != FFX_OK) ffx_vk_fail(f, "ffxFsr3UpscalerContextDispatch", e);
    ffx_vk_end(f);
    return !f->failed;
}
void fsr3_destroy(fsr3 *f) {
    if (!f) return;
    if (f->made) ffxFsr3UpscalerContextDestroy(&f->context);
    ffx_vk_stop(f);
    free(f);
}
