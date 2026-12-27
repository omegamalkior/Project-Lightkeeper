// --dump-frame SEC: finds what a temporal upscaler needs (colour, depth, motion vectors, constants) where the engine's own temporal
// scaler gets it, and saves three frames in a row to <data root>/frames for tools/check_vectors.py. See docs/fsr3.md.
// Only for looking: the picture does not change. Without the option the game gets the driver's functions.
#include "vk_follow.h"
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

double g_frame_dump_at[4];
int g_frame_dump_n;

enum { FRAMES = 3 };
enum { COLOUR, LINEAR_DEPTH, VELOCITY, DEPTH, OUTPUT, PICTURES };
static const char *const g_names[PICTURES] = { "colour", "linear_depth", "velocity", "depth", "output" };

// ---- our own calls ----
#define OWN(X) X(CreateBuffer) X(GetBufferMemoryRequirements) X(AllocateMemory) X(BindBufferMemory) X(MapMemory) X(DestroyBuffer) X(FreeMemory) \
    X(CmdPipelineBarrier) X(CmdCopyImageToBuffer) X(CmdCopyBuffer)
#define X(n) static PFN_vk##n own_##n;
OWN(X)
#undef X
static VkDevice g_dev;
static VkPhysicalDeviceMemoryProperties g_mem;

void frame_dump_device(VkPhysicalDevice pd, VkDevice dev, VkInstance inst, PFN_vkGetInstanceProcAddr gipa, PFN_vkGetDeviceProcAddr gdpa) {
    if (!g_frame_dump_n) return;
    ((PFN_vkGetPhysicalDeviceMemoryProperties)gipa(inst, "vkGetPhysicalDeviceMemoryProperties"))(pd, &g_mem);
#define X(n) own_##n = (PFN_vk##n)gdpa(dev, "vk" #n);
    OWN(X)
#undef X
    g_dev = dev;
}

// ---- the three frames ----
typedef struct { bool there; uint32_t w, h; VkFormat format; VkImageUsageFlags usage; VkImageLayout layout; VkDeviceSize at, size; uint64_t image; } picture;
static struct { picture p[PICTURES]; bool constants; } g_frame[FRAMES];
enum { IDLE, ARMED, RUNNING, FULL };
static volatile LONG g_state = IDLE;
static int g_k, g_wait, g_round;
static struct { VkBuffer buffer; VkDeviceMemory memory; uint8_t *map; VkDeviceSize used; } g_out;
enum { OUT_SIZE = 160 << 20, CONSTANTS = 164 };

static int bytes_of(VkFormat f, bool *depth) {
    *depth = false;
    switch (f) {
    case VK_FORMAT_B10G11R11_UFLOAT_PACK32: case VK_FORMAT_R16G16_SFLOAT: case VK_FORMAT_R32_SFLOAT: case VK_FORMAT_R8G8B8A8_UNORM: return 4;
    case VK_FORMAT_R16G16B16A16_SFLOAT: return 8;
    case VK_FORMAT_R16_SFLOAT: return 2;
    case VK_FORMAT_D32_SFLOAT: case VK_FORMAT_D32_SFLOAT_S8_UINT: *depth = true; return 4;
    default: return 0;
    }
}
static bool make_out(void) {
    if (g_out.map) return true;
    VkBufferCreateInfo ci = { VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO, .size = OUT_SIZE, .usage = VK_BUFFER_USAGE_TRANSFER_DST_BIT };
    if (!g_dev || own_CreateBuffer(g_dev, &ci, NULL, &g_out.buffer) != VK_SUCCESS) return false;
    VkMemoryRequirements r;
    own_GetBufferMemoryRequirements(g_dev, g_out.buffer, &r);
    for (int pass = 0; pass < 2; pass++) {
        VkMemoryPropertyFlags want = VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT | (pass ? 0 : VK_MEMORY_PROPERTY_HOST_CACHED_BIT);
        for (uint32_t i = 0; i < g_mem.memoryTypeCount; i++) {
            if (!(r.memoryTypeBits >> i & 1) || (g_mem.memoryTypes[i].propertyFlags & want) != want) continue;
            VkMemoryAllocateInfo ai = { VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, NULL, r.size, i };
            if (own_AllocateMemory(g_dev, &ai, NULL, &g_out.memory) != VK_SUCCESS) continue;
            return own_BindBufferMemory(g_dev, g_out.buffer, g_out.memory, 0) == VK_SUCCESS && own_MapMemory(g_dev, g_out.memory, 0, VK_WHOLE_SIZE, 0, (void **)&g_out.map) == VK_SUCCESS;
        }
    }
    return false;
}
static void copy_picture(VkCommandBuffer cb, int which, VkImageView view, VkImageLayout layout) {
    picture *p = &g_frame[g_k].p[which];
    view_info v; image_info im; bool depth;
    if (!follow_view(view, &v, &im)) { LOGW("frame dump: %s: an unknown image", g_names[which]); return; }
    int bytes = bytes_of(im.format, &depth);
    uint32_t w = im.w >> v.mip ? im.w >> v.mip : 1, h = im.h >> v.mip ? im.h >> v.mip : 1;
    VkDeviceSize size = (VkDeviceSize)w * h * bytes, at = (g_out.used + 255) & ~255ull;
    if (!bytes || layout == VK_IMAGE_LAYOUT_UNDEFINED || !(im.usage & VK_IMAGE_USAGE_TRANSFER_SRC_BIT) || at + size > OUT_SIZE) {
        LOGW("frame dump: %s: format %d, layout %d, usage 0x%x, %ux%u cannot be copied", g_names[which], im.format, layout, im.usage, w, h);
        return;
    }
    VkImageAspectFlags all = !depth ? VK_IMAGE_ASPECT_COLOR_BIT : im.format == VK_FORMAT_D32_SFLOAT ? VK_IMAGE_ASPECT_DEPTH_BIT : VK_IMAGE_ASPECT_DEPTH_BIT | VK_IMAGE_ASPECT_STENCIL_BIT;
    VkImageMemoryBarrier b = { VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER, NULL, VK_ACCESS_MEMORY_WRITE_BIT, VK_ACCESS_TRANSFER_READ_BIT, layout, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,
        VK_QUEUE_FAMILY_IGNORED, VK_QUEUE_FAMILY_IGNORED, v.image, { all, v.mip, 1, v.layer, 1 } };
    own_CmdPipelineBarrier(cb, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT, 0, 0, NULL, 0, NULL, 1, &b);
    VkBufferImageCopy c = { .bufferOffset = at, .imageSubresource = { depth ? VK_IMAGE_ASPECT_DEPTH_BIT : VK_IMAGE_ASPECT_COLOR_BIT, v.mip, v.layer, 1 }, .imageExtent = { w, h, 1 } };
    own_CmdCopyImageToBuffer(cb, v.image, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, g_out.buffer, 1, &c);
    b.srcAccessMask = 0; b.dstAccessMask = VK_ACCESS_MEMORY_READ_BIT | VK_ACCESS_MEMORY_WRITE_BIT;
    b.oldLayout = VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL; b.newLayout = layout;
    own_CmdPipelineBarrier(cb, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, 0, 0, NULL, 0, NULL, 1, &b);
    *p = (picture){ true, w, h, im.format, im.usage, layout, at, size, (uint64_t)v.image };
    g_out.used = at + size;
}
static VkDeviceSize constants_at(int k) { return (VkDeviceSize)k * 256; }  // the first bytes of the buffer

bool frame_dump_active(void) { return g_state == ARMED || g_state == RUNNING; }
// The game ended a pass.
void frame_dump_pass(VkCommandBuffer cb, const recording *t) {
    if (g_state != ARMED && g_state != RUNNING) return;
    int depth, velocity = follow_vectors(&t->pass, &depth);
    if (velocity >= 0 && depth >= 0) {
        if (!make_out()) { LOGW("frame dump: no memory for the copies"); g_state = IDLE; return; }
        if (g_state == ARMED) { memset(g_frame, 0, sizeof g_frame); g_out.used = 256 * FRAMES; g_k = 0; g_state = RUNNING; }
        if (t->pass.store[velocity] != VK_ATTACHMENT_STORE_OP_STORE || t->pass.store[depth] != VK_ATTACHMENT_STORE_OP_STORE)
            LOGW("frame dump: the pass of the vectors does not keep them (%d) or the depth (%d)", t->pass.store[velocity], t->pass.store[depth]);
        copy_picture(cb, VELOCITY, t->target.view[velocity], t->pass.last[velocity]);
        copy_picture(cb, DEPTH, t->target.view[depth], t->pass.last[depth]);
    }
    if (!t->drawn || g_state != RUNNING) return;
    copy_picture(cb, COLOUR, t->set.s[1].view, t->set.s[1].layout);
    copy_picture(cb, LINEAR_DEPTH, t->set.s[4].view, t->set.s[4].layout);
    if (t->target.n) copy_picture(cb, OUTPUT, t->target.view[0], t->pass.last[0]);
    const slot_info *c = &t->set.s[0];
    if (c->buffer) {
        VkMemoryBarrier m = { VK_STRUCTURE_TYPE_MEMORY_BARRIER, NULL, VK_ACCESS_MEMORY_WRITE_BIT, VK_ACCESS_TRANSFER_READ_BIT };
        own_CmdPipelineBarrier(cb, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT, 0, 1, &m, 0, NULL, 0, NULL);
        VkBufferCopy r = { follow_constants(t), constants_at(g_k), CONSTANTS };
        own_CmdCopyBuffer(cb, c->buffer, g_out.buffer, 1, &r);
        g_frame[g_k].constants = true;
    } else LOGW("frame dump: the scaler's constants were not found");
    if (++g_k == FRAMES) { g_wait = 12; g_state = FULL; }  // the GPU has finished with them 12 frames later
}

static void save(void) {
    char dir[1100], path[1200];
    snprintf(dir, sizeof dir, "%s\\frames", g_opt.data_root);
    CreateDirectoryA(dir, NULL);
    snprintf(path, sizeof path, "%s\\%d.json", dir, g_round);
    FILE *j = fopen(path, "wb");
    if (!j) { LOGW("frame dump: cannot write %s", path); return; }
    fprintf(j, "{\"frames\": [");
    for (int k = 0; k < FRAMES; k++) {
        const float *c = (const float *)(g_out.map + constants_at(k));
        fprintf(j, "%s\n {\"constants\": [", k ? "," : "");
        for (int i = 0; g_frame[k].constants && i < CONSTANTS / 4; i++) fprintf(j, "%s%.9g", i ? ", " : "", c[i] == c[i] && c[i] - c[i] == 0 ? c[i] : 0);
        fprintf(j, "]");
        for (int i = 0; i < PICTURES; i++) {
            const picture *p = &g_frame[k].p[i];
            if (!p->there) { LOGW("frame dump: frame %d has no %s", k, g_names[i]); continue; }
            fprintf(j, ", \"%s\": {\"file\": \"%d_%d_%s.raw\", \"width\": %u, \"height\": %u, \"format\": %d}", g_names[i], g_round, k, g_names[i], p->w, p->h, p->format);
            snprintf(path, sizeof path, "%s\\%d_%d_%s.raw", dir, g_round, k, g_names[i]);
            FILE *f = fopen(path, "wb");
            if (f) { fwrite(g_out.map + p->at, 1, p->size, f); fclose(f); }
            LOGI("frame dump: frame %d, %s: %ux%u, format %d, usage 0x%x, layout %d, image %llx", k, g_names[i], p->w, p->h, p->format, p->usage, p->layout, (unsigned long long)p->image);
        }
        fprintf(j, "}");
    }
    fprintf(j, "\n]}\n");
    fclose(j);
    LOGI("frame dump: %d frames saved in %s", FRAMES, dir);
}
// The thread that presents, after every frame.
void frame_dump_present(void) {
    static ULONGLONG t0, armed;
    if (!g_frame_dump_n) return;
    ULONGLONG now = GetTickCount64();
    if (!t0) t0 = now;
    if (g_state == FULL && --g_wait <= 0) {
        save();
        own_DestroyBuffer(g_dev, g_out.buffer, NULL);
        own_FreeMemory(g_dev, g_out.memory, NULL);
        memset(&g_out, 0, sizeof g_out);
        g_round++;
        g_state = IDLE;
    }
    if ((g_state == ARMED || g_state == RUNNING) && now - armed > 5000) {
        LOGW("frame dump: after 5 s there %s (%d frames)", g_state == ARMED ? "is no pass with vectors and depth" : "are vectors, but no draw of the temporal scaler", g_k);
        g_state = IDLE;
    }
    if (g_state == IDLE) for (int i = 0; i < g_frame_dump_n; i++)
        if (g_frame_dump_at[i] >= 0 && (double)(now - t0) / 1000 >= g_frame_dump_at[i]) { g_frame_dump_at[i] = -1; armed = now; g_state = ARMED; break; }
}
