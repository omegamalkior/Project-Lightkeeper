// See fsr3_game.h. The engine keeps drawing at the lower size with its jitter, and makes its vectors, depth and constants as for its
// own temporal scaler. That scaler is one draw in a pass of its own: the draw is left out and, when the pass ends, FSR 3.1 runs and
// its picture is copied to the pass's target. While something is missing the engine's draw stays.
#include "fsr3_game.h"
#include <windows.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

bool g_fsr3;
void (*fsr3_game_made)(VkCommandBuffer cb, const frame_gen_scene *s);
static const char *volatile g_failure;
const char *fsr3_game_failure(void) { return g_failure; }
void fsr3_game_fail(const char *why) {
    if (g_failure) return;
    LOGW("fsr3: %s; it is not used any more", why);
    g_fsr3 = false;
    g_failure = why;
}

#ifndef DR_FSR3
const VkDeviceCreateInfo *fsr3_game_features(VkPhysicalDevice pd, VkInstance inst, PFN_vkGetInstanceProcAddr gipa, VkDeviceCreateInfo *c) { return c; }
void fsr3_game_device(VkPhysicalDevice pd, VkDevice dev, VkInstance inst, PFN_vkGetInstanceProcAddr gipa, PFN_vkGetDeviceProcAddr gdpa) { if (g_fsr3) fsr3_game_fail("this build has no FSR 3.1 (no C++ compiler)"); }
void fsr3_game_vectors(VkCommandBuffer cb, const view_info *v, const image_info *i, VkImageLayout layout) {}
bool fsr3_game_draw(const recording *t) { return false; }
bool fsr3_game_pass(VkCommandBuffer cb, const recording *t) { return false; }
#else
#include "../fsr3/fsr3_vk.h"
#include "fsr3_inputs_spv.h"

extern bool g_fsr1_sharpen;  // --sharpen
enum { SETS = 8, KEEP = 16 /* frames until the GPU has surely finished with something */, CONSTANTS = 41, BLOCK = 144 /* what our shader reads */, CHECKED = 300 };
static const float NEAR_PLANE = 0.04f;  // the game's. Any would do: our shader makes the depth with it

#define OWN(X) X(CreateImage) X(DestroyImage) X(GetImageMemoryRequirements) X(BindImageMemory) X(CreateImageView) X(DestroyImageView) X(CreateBuffer) \
    X(GetBufferMemoryRequirements) X(BindBufferMemory) X(AllocateMemory) X(FreeMemory) X(MapMemory) X(CreateShaderModule) X(DestroyShaderModule) \
    X(CreateDescriptorSetLayout) X(CreatePipelineLayout) X(CreateComputePipelines) X(CreateDescriptorPool) X(AllocateDescriptorSets) X(UpdateDescriptorSets) \
    X(CmdPipelineBarrier) X(CmdBindPipeline) X(CmdBindDescriptorSets) X(CmdPushConstants) X(CmdDispatch) X(CmdCopyImage) X(CmdCopyBuffer)
#define X(n) static PFN_vk##n own_##n;
OWN(X)
#undef X
static struct { VkPhysicalDevice pd; VkDevice dev; VkInstance inst; PFN_vkGetInstanceProcAddr gipa; PFN_vkGetDeviceProcAddr gdpa; } g_vk;
static VkPhysicalDeviceMemoryProperties g_mem;

// The features that FSR 3.1's shaders use, added to what the game asks for. Frame generation also reads images without a format.
const VkDeviceCreateInfo *fsr3_game_features(VkPhysicalDevice pd, VkInstance inst, PFN_vkGetInstanceProcAddr gipa, VkDeviceCreateInfo *c) {
    static VkPhysicalDeviceFeatures f;
    if (!g_fsr3) return c;
    VkPhysicalDeviceFeatures has;
    ((PFN_vkGetPhysicalDeviceFeatures)gipa(inst, "vkGetPhysicalDeviceFeatures"))(pd, &has);
    VkBool32 read = has.shaderStorageImageReadWithoutFormat && fsr3_game_made;
    if (fsr3_game_made && !read) { LOGW("frame generation: the GPU cannot read its image formats; it is not used"); g_frame_generation = false; }
    if (!has.shaderStorageImageExtendedFormats || !has.shaderStorageImageWriteWithoutFormat) { fsr3_game_fail("the GPU cannot write the image formats of FSR 3.1"); return c; }
    for (VkBaseOutStructure *p = (VkBaseOutStructure *)c->pNext; p; p = p->pNext) {
        if (p->sType != VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2) continue;
        VkPhysicalDeviceFeatures *g = &((VkPhysicalDeviceFeatures2 *)p)->features;  // the game's own list, for this call
        g->shaderStorageImageExtendedFormats = g->shaderStorageImageWriteWithoutFormat = VK_TRUE;
        g->shaderStorageImageReadWithoutFormat |= read;
        return c;
    }
    if (c->pEnabledFeatures) f = *c->pEnabledFeatures; else memset(&f, 0, sizeof f);
    f.shaderStorageImageExtendedFormats = f.shaderStorageImageWriteWithoutFormat = VK_TRUE;
    f.shaderStorageImageReadWithoutFormat |= read;
    c->pEnabledFeatures = &f;
    return c;
}

// ---- what does not depend on the size ----
static struct { VkPipeline pipe; VkPipelineLayout layout; VkDescriptorSet sets[SETS]; VkBuffer check; VkDeviceMemory check_memory; float *checked; } g_own;
static int memory_type(uint32_t bits, VkMemoryPropertyFlags want) {
    for (uint32_t i = 0; i < g_mem.memoryTypeCount; i++) if (bits >> i & 1 && (g_mem.memoryTypes[i].propertyFlags & want) == want) return (int)i;
    return -1;
}
static bool make_own(void) {
    VkDevice d = g_vk.dev;
    VkDescriptorSetLayoutBinding b[5];
    static const VkDescriptorType type[5] = { VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER, VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE, VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE };
    for (uint32_t i = 0; i < 5; i++) b[i] = (VkDescriptorSetLayoutBinding){ i, type[i], 1, VK_SHADER_STAGE_COMPUTE_BIT, NULL };
    VkDescriptorSetLayoutCreateInfo sl = { VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO, .bindingCount = 5, .pBindings = b };
    VkDescriptorSetLayout set;
    if (own_CreateDescriptorSetLayout(d, &sl, NULL, &set)) return false;
    VkPushConstantRange pr = { VK_SHADER_STAGE_COMPUTE_BIT, 0, 12 };
    VkPipelineLayoutCreateInfo pl = { VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO, .setLayoutCount = 1, .pSetLayouts = &set, .pushConstantRangeCount = 1, .pPushConstantRanges = &pr };
    if (own_CreatePipelineLayout(d, &pl, NULL, &g_own.layout)) return false;
    VkShaderModuleCreateInfo mi = { VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO, .codeSize = sizeof fsr3_inputs, .pCode = fsr3_inputs };
    VkShaderModule m;
    if (own_CreateShaderModule(d, &mi, NULL, &m)) return false;
    VkComputePipelineCreateInfo cp = { VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO, .layout = g_own.layout,
        .stage = { VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, .stage = VK_SHADER_STAGE_COMPUTE_BIT, .module = m, .pName = "main" } };
    VkResult r = own_CreateComputePipelines(d, VK_NULL_HANDLE, 1, &cp, NULL, &g_own.pipe);
    own_DestroyShaderModule(d, m, NULL);
    if (r) return false;
    VkDescriptorPoolSize ps[3] = { { VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER, SETS }, { VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE, 2 * SETS }, { VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, 2 * SETS } };
    VkDescriptorPoolCreateInfo pi = { VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO, .maxSets = SETS, .poolSizeCount = 3, .pPoolSizes = ps };
    VkDescriptorPool pool;
    VkDescriptorSetLayout all[SETS];
    for (int i = 0; i < SETS; i++) all[i] = set;
    if (own_CreateDescriptorPool(d, &pi, NULL, &pool)) return false;
    VkDescriptorSetAllocateInfo ai = { VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO, NULL, pool, SETS, all };
    if (own_AllocateDescriptorSets(d, &ai, g_own.sets)) return false;
    VkBufferCreateInfo bi = { VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO, .size = KEEP * 16, .usage = VK_BUFFER_USAGE_TRANSFER_DST_BIT };
    if (own_CreateBuffer(d, &bi, NULL, &g_own.check)) return false;
    VkMemoryRequirements q;
    own_GetBufferMemoryRequirements(d, g_own.check, &q);
    int t = memory_type(q.memoryTypeBits, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT);
    VkMemoryAllocateInfo mem = { VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, NULL, q.size, (uint32_t)t };
    return t >= 0 && !own_AllocateMemory(d, &mem, NULL, &g_own.check_memory) && !own_BindBufferMemory(d, g_own.check, g_own.check_memory, 0) &&
           !own_MapMemory(d, g_own.check_memory, 0, VK_WHOLE_SIZE, 0, (void **)&g_own.checked);
}
void fsr3_game_device(VkPhysicalDevice pd, VkDevice dev, VkInstance inst, PFN_vkGetInstanceProcAddr gipa, PFN_vkGetDeviceProcAddr gdpa) {
    if (!g_fsr3) return;
    bool ok = true;
#define X(n) ok = (own_##n = (PFN_vk##n)gdpa(dev, "vk" #n)) && ok;
    OWN(X)
#undef X
    ((PFN_vkGetPhysicalDeviceMemoryProperties)gipa(inst, "vkGetPhysicalDeviceMemoryProperties"))(pd, &g_mem);
    g_vk.pd = pd; g_vk.dev = dev; g_vk.inst = inst; g_vk.gipa = gipa; g_vk.gdpa = gdpa;
    if (!ok || !make_own()) fsr3_game_fail("its own Vulkan objects could not be made");
    else LOGI("fsr3: ready; waiting for the engine's temporal scaler");
}

// ---- what depends on the size ----
typedef struct { VkImage image; VkDeviceMemory memory; VkImageView view; } picture;
typedef struct { fsr3 *f; picture objects, depth, vectors, out; uint32_t w, h, ow, oh; VkFormat format; bool fresh; } scaler;
static scaler g_now, g_old;       // g_old waits until the GPU has finished with it
static uint32_t g_old_until, g_frame;
static void say(const char *s) { LOGW("fsr3: %s", s); }

static bool make_picture(picture *p, VkFormat f, uint32_t w, uint32_t h, VkImageUsageFlags usage) {
    VkImageCreateInfo ci = { VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO, .imageType = VK_IMAGE_TYPE_2D, .format = f, .extent = { w, h, 1 }, .mipLevels = 1, .arrayLayers = 1, .samples = VK_SAMPLE_COUNT_1_BIT, .usage = usage };
    if (own_CreateImage(g_vk.dev, &ci, NULL, &p->image)) return false;
    VkMemoryRequirements r;
    own_GetImageMemoryRequirements(g_vk.dev, p->image, &r);
    int t = memory_type(r.memoryTypeBits, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT);
    VkMemoryAllocateInfo ai = { VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, NULL, r.size, (uint32_t)t };
    if (t < 0 || own_AllocateMemory(g_vk.dev, &ai, NULL, &p->memory) || own_BindImageMemory(g_vk.dev, p->image, p->memory, 0)) return false;
    VkImageViewCreateInfo vi = { VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO, .image = p->image, .viewType = VK_IMAGE_VIEW_TYPE_2D, .format = f, .subresourceRange = { VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1 } };
    return !own_CreateImageView(g_vk.dev, &vi, NULL, &p->view);
}
static void drop_picture(picture *p) {
    if (p->view) own_DestroyImageView(g_vk.dev, p->view, NULL);
    if (p->image) own_DestroyImage(g_vk.dev, p->image, NULL);
    if (p->memory) own_FreeMemory(g_vk.dev, p->memory, NULL);
}
static void drop(scaler *s) {
    fsr3_destroy(s->f);
    drop_picture(&s->objects); drop_picture(&s->depth); drop_picture(&s->vectors); drop_picture(&s->out);
    memset(s, 0, sizeof *s);
}
static bool make(scaler *s, uint32_t w, uint32_t h, uint32_t ow, uint32_t oh, VkFormat format) {
    VkFormatProperties p;
    ((PFN_vkGetPhysicalDeviceFormatProperties)g_vk.gipa(g_vk.inst, "vkGetPhysicalDeviceFormatProperties"))(g_vk.pd, format, &p);
    if (!(p.optimalTilingFeatures & VK_FORMAT_FEATURE_STORAGE_IMAGE_BIT)) { LOGW("fsr3: compute shaders cannot write format %d", format); return false; }
    s->w = w; s->h = h; s->ow = ow; s->oh = oh; s->format = format; s->fresh = true;
    const VkImageUsageFlags both = VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_SAMPLED_BIT;
    return make_picture(&s->objects, VK_FORMAT_R16G16_SFLOAT, w, h, VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT) &&
           make_picture(&s->depth, VK_FORMAT_R32_SFLOAT, w, h, both) && make_picture(&s->vectors, VK_FORMAT_R16G16_SFLOAT, w, h, both) &&
           make_picture(&s->out, format, ow, oh, both | VK_IMAGE_USAGE_TRANSFER_SRC_BIT) &&
           (s->f = fsr3_create(g_vk.gipa, g_vk.inst, g_vk.pd, g_vk.gdpa, g_vk.dev, (fsr3_size){ w, h }, (fsr3_size){ ow, oh }, 5, say));
}

// ---- barriers ----
static VkImageMemoryBarrier turn(VkImage image, VkImageLayout from, VkImageLayout to, uint32_t mip, uint32_t layer) {
    return (VkImageMemoryBarrier){ VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER, NULL, VK_ACCESS_MEMORY_WRITE_BIT, VK_ACCESS_MEMORY_READ_BIT | VK_ACCESS_MEMORY_WRITE_BIT, from, to,
        VK_QUEUE_FAMILY_IGNORED, VK_QUEUE_FAMILY_IGNORED, image, { VK_IMAGE_ASPECT_COLOR_BIT, mip, 1, layer, 1 } };
}
static void wait(VkCommandBuffer cb, uint32_t n, const VkImageMemoryBarrier *b) {  // for everything before; everything after waits
    VkMemoryBarrier m = { VK_STRUCTURE_TYPE_MEMORY_BARRIER, NULL, VK_ACCESS_MEMORY_WRITE_BIT, VK_ACCESS_MEMORY_READ_BIT | VK_ACCESS_MEMORY_WRITE_BIT };
    own_CmdPipelineBarrier(cb, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, 0, 1, &m, 0, NULL, n, b);
}
static const VkImageLayout GEN = VK_IMAGE_LAYOUT_GENERAL, UNDEF = VK_IMAGE_LAYOUT_UNDEFINED, FROM = VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, TO = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL;

// ---- one frame ----
static struct { VkCommandBuffer objects_in; float c[CONSTANTS]; view_info target; bool ready; } g_do;
static struct { float jitter[2]; bool waiting; } g_expect[KEEP];
static LONGLONG g_last_time;
static float g_last_at[3], g_last_view[3];
static int g_refused, g_frames_done, g_wrong;

void fsr3_game_vectors(VkCommandBuffer cb, const view_info *v, const image_info *i, VkImageLayout layout) {
    if (!g_now.f || i->w >> v->mip != g_now.w || i->h >> v->mip != g_now.h || v->format != VK_FORMAT_R16G16_SFLOAT || !(i->usage & VK_IMAGE_USAGE_TRANSFER_SRC_BIT) || layout == UNDEF) return;
    VkImageMemoryBarrier b[2] = { turn(v->image, layout, FROM, v->mip, v->layer), turn(g_now.objects.image, UNDEF, GEN, 0, 0) };
    wait(cb, 2, b);
    VkImageCopy c = { { VK_IMAGE_ASPECT_COLOR_BIT, v->mip, v->layer, 1 }, { 0 }, { VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1 }, { 0 }, { g_now.w, g_now.h, 1 } };
    own_CmdCopyImage(cb, v->image, FROM, g_now.objects.image, GEN, 1, &c);
    b[0] = turn(v->image, FROM, layout, v->mip, v->layer);
    wait(cb, 1, b);
    g_do.objects_in = cb;
}
static float length3(const float *v) { return sqrtf(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]); }
static bool refuse(const char *why) {  // the engine's scaler draws this frame
    if (g_refused++ % 120 == 0) LOGW("fsr3: frame left to the engine's scaler: %s", why);
    if (g_refused > 600) fsr3_game_fail(why);
    return false;
}
// Were the constants already there when they were read, or did the engine write them later? The GPU's copy says so.
static bool constants_hold(void) {
    int k = (int)(g_frame % KEEP);
    const float *is = g_own.checked + k * 4;
    if (!g_expect[k].waiting) return true;
    g_expect[k].waiting = false;
    if (is[0] == g_expect[k].jitter[0] && is[1] == g_expect[k].jitter[1]) return true;
    LOGW("fsr3: the jitter read was %g %g, the GPU got %g %g", g_expect[k].jitter[0], g_expect[k].jitter[1], is[0], is[1]);
    return ++g_wrong < 5;
}
bool fsr3_game_draw(const recording *t) {
    view_info cv, tv, dv;
    image_info ci, ti, di;
    g_do.ready = false;
    if (g_failure) return false;
    if (!t->target.n || !follow_view(t->set.s[1].view, &cv, &ci) || !follow_view(t->target.view[0], &tv, &ti) || !follow_view(t->set.s[4].view, &dv, &di)) return refuse("an image of the scaler is not known");
    uint32_t w = ci.w >> cv.mip, h = ci.h >> cv.mip, ow = ti.w >> tv.mip, oh = ti.h >> tv.mip;
    if (!w || !h || ow < w || oh < h || di.w >> dv.mip != w || di.h >> dv.mip != h || !(ti.usage & VK_IMAGE_USAGE_TRANSFER_DST_BIT)) return refuse("the sizes do not fit");
    const void *c = follow_read(t->set.s[0].buffer, follow_constants(t), sizeof g_do.c);
    if (!c) return refuse("the constants cannot be read");
    memcpy(g_do.c, c, sizeof g_do.c);
    const float *k = g_do.c;
    float middle[3], far_plane;
    for (int i = 0; i < 3; i++) middle[i] = k[32 + i] + (k[24 + i] + k[28 + i]) / 2;
    far_plane = length3(middle);
    if (!(k[4] == (float)w && k[5] == (float)h && fabsf(k[36]) <= 1 && fabsf(k[37]) <= 1 && far_plane > 1 && far_plane < 1e6f && length3(k + 28) > 0)) return refuse("the constants are not as expected");
    if (g_now.f && (g_now.w != w || g_now.h != h || g_now.ow != ow || g_now.oh != oh || g_now.format != tv.format)) {
        if (g_old.f) return refuse("the size changes again");
        g_old = g_now; g_old_until = g_frame + KEEP;
        memset(&g_now, 0, sizeof g_now);
        g_do.objects_in = VK_NULL_HANDLE;
    }
    if (!g_now.f) {
        if (!make(&g_now, w, h, ow, oh, tv.format)) { drop(&g_now); fsr3_game_fail("FSR 3.1 could not be started"); return false; }
        LOGI("fsr3: FSR 3.1 in the place of the engine's scaler, %ux%u to %ux%u, format %d, far plane %.0f", w, h, ow, oh, tv.format, far_plane);
    }
    if (!constants_hold()) { fsr3_game_fail("the constants change after they are read"); return false; }
    g_do.target = tv;
    return g_do.ready = true;
}
bool fsr3_game_pass(VkCommandBuffer cb, const recording *t) {
    if (!g_do.ready) return false;
    g_do.ready = false;
    scaler *s = &g_now;
    const float *k = g_do.c;
    uint32_t n = g_frame++;
    if (g_old.f && g_frame > g_old_until) drop(&g_old);
    bool objects = g_do.objects_in == cb;
    g_do.objects_in = VK_NULL_HANDLE;

    // vectors and depth
    VkImageMemoryBarrier b[4] = { turn(s->depth.image, UNDEF, GEN, 0, 0), turn(s->vectors.image, UNDEF, GEN, 0, 0), turn(s->out.image, UNDEF, GEN, 0, 0), turn(s->objects.image, UNDEF, GEN, 0, 0) };
    wait(cb, objects ? 3 : 4, b);
    VkDescriptorSet set = g_own.sets[n % SETS];
    VkDescriptorBufferInfo bi = { t->set.s[0].buffer, follow_constants(t), BLOCK };
    VkDescriptorImageInfo im[4] = { { VK_NULL_HANDLE, t->set.s[4].view, t->set.s[4].layout }, { VK_NULL_HANDLE, s->objects.view, GEN }, { VK_NULL_HANDLE, s->depth.view, GEN }, { VK_NULL_HANDLE, s->vectors.view, GEN } };
    VkWriteDescriptorSet w[5];
    for (uint32_t i = 0; i < 5; i++) w[i] = (VkWriteDescriptorSet){ VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET, NULL, set, i, 0, 1,
        i == 0 ? VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER : i < 3 ? VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE : VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, i ? &im[i - 1] : NULL, i ? NULL : &bi, NULL };
    own_UpdateDescriptorSets(g_vk.dev, 5, w, 0, NULL);
    float middle[3];
    for (int i = 0; i < 3; i++) middle[i] = k[32 + i] + (k[24 + i] + k[28 + i]) / 2;
    struct { float near_plane, far_plane; uint32_t objects; } push = { NEAR_PLANE, length3(middle), objects };
    own_CmdBindPipeline(cb, VK_PIPELINE_BIND_POINT_COMPUTE, g_own.pipe);
    own_CmdBindDescriptorSets(cb, VK_PIPELINE_BIND_POINT_COMPUTE, g_own.layout, 0, 1, &set, 0, NULL);
    own_CmdPushConstants(cb, g_own.layout, VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof push, &push);
    own_CmdDispatch(cb, (s->w + 7) / 8, (s->h + 7) / 8, 1);
    if (g_frames_done < CHECKED) {
        VkBufferCopy r = { bi.offset + 36 * 4, (n % KEEP) * 16, 8 };
        own_CmdCopyBuffer(cb, bi.buffer, g_own.check, 1, &r);
        g_expect[n % KEEP].jitter[0] = k[36]; g_expect[n % KEEP].jitter[1] = k[37]; g_expect[n % KEEP].waiting = true;
    }
    wait(cb, 0, NULL);

    LARGE_INTEGER now, per_second;
    QueryPerformanceCounter(&now);
    QueryPerformanceFrequency(&per_second);
    float ms = (float)((double)(now.QuadPart - g_last_time) * 1000 / (double)per_second.QuadPart), moved[3] = { k[0] - g_last_at[0], k[1] - g_last_at[1], k[2] - g_last_at[2] };
    g_last_time = now.QuadPart;
    memcpy(g_last_at, k, sizeof g_last_at);
    fsr3_frame f = { .color = { t->set.s[1].view, t->set.s[1].layout }, .depth = { s->depth.view, GEN }, .motion = { s->vectors.view, GEN }, .output = s->out.view,
        .jitter_x = k[36], .jitter_y = k[37], .motion_x = (float)s->w, .motion_y = (float)s->h, .near_plane = NEAR_PLANE, .far_plane = push.far_plane,
        .fov_y = 2 * atanf(length3(k + 28) / 2 / push.far_plane), .frame_ms = ms < 1 ? 1 : ms > 100 ? 100 : ms, .sharpness = g_fsr1_sharpen ? 0.5f : -1,
        .reset = s->fresh || ms > 500 || length3(moved) > 10 };  // a new place: the last picture is of no use
    s->fresh = false;
    bool drawn = fsr3_record(s->f, cb, &f);
    if (!drawn) fsr3_game_fail("FSR 3.1 reported an error");
    // Two pictures with a cut between them have none in the middle: another place, or more than 25 degrees in one frame
    float along = (middle[0] * g_last_view[0] + middle[1] * g_last_view[1] + middle[2] * g_last_view[2]) / (length3(middle) * length3(g_last_view) + 1e-9f);
    memcpy(g_last_view, middle, sizeof middle);
    if (fsr3_game_made && drawn) {
        frame_gen_scene made = { s->out.image, s->depth.view, s->vectors.view, s->w, s->h, s->ow, s->oh, k[36], k[37], NEAR_PLANE, push.far_plane, f.fov_y, f.frame_ms, f.reset || ms > 100 || length3(moved) > 3 || along < 0.906f };
        fsr3_game_made(cb, &made);
    }

    // to the engine's target, whose layout after the pass stays
    VkImageLayout last = t->pass.last[0];
    b[0] = turn(g_do.target.image, UNDEF, TO, g_do.target.mip, g_do.target.layer);
    wait(cb, 1, b);
    VkImageCopy c = { { VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1 }, { 0 }, { VK_IMAGE_ASPECT_COLOR_BIT, g_do.target.mip, g_do.target.layer, 1 }, { 0 }, { s->ow, s->oh, 1 } };
    own_CmdCopyImage(cb, s->out.image, GEN, g_do.target.image, TO, 1, &c);
    b[0] = turn(g_do.target.image, TO, last, g_do.target.mip, g_do.target.layer);
    wait(cb, 1, b);
    g_refused = 0;
    if (++g_frames_done == CHECKED) LOGI("fsr3: %d frames done, moving objects %s, jitter as read in all but %d", CHECKED, objects ? "yes" : "no", g_wrong);
    return true;
}
#endif
