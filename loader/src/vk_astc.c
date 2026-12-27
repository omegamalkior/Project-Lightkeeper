// ASTC textures on GPUs that cannot sample them (every desktop GeForce and Radeon). See docs/astc.md.
//
// The APK's own textures are ASTC and the game hands them to the driver without asking whether the
// format exists; NVIDIA's driver then divides by zero in vkCreateImage. This file sits between the
// game and the driver (vulkan.c asks vk_astc_hook for every function name):
//
// - Images: an ASTC image is created as RGBA8, and its views follow it.
// - Uploads: vkCmdCopyBufferToImage into such an image is recorded against a staging buffer of
//   ours. The pixels are converted when the command buffer is submitted, on the thread pool: until
//   then the game may still be writing its own staging buffer.
// - To read that buffer we need its address, so buffers, their memory and its mapping are tracked.
//   Memory stays mapped once the game has mapped it.
//
// The same path shows the pictures that may be the game's logo to title_logo.c.
//
// Nothing here runs when the GPU supports ASTC.
#define VK_NO_PROTOTYPES
#include <windows.h>
#include <vulkan/vulkan.h>
#include "common.h"
#include "astc.h"
#include "title_logo.h"
#include <smmintrin.h>
#include <stdlib.h>

#define FUNCS(X) \
    X(CreateImage) X(DestroyImage) X(CreateImageView) X(CmdCopyBufferToImage) X(CmdCopyImage) X(MapMemory) \
    X(UnmapMemory) X(FreeMemory) X(BindBufferMemory) X(DestroyBuffer) X(AllocateCommandBuffers) \
    X(FreeCommandBuffers) X(BeginCommandBuffer) X(ResetCommandBuffer) X(ResetCommandPool) \
    X(DestroyCommandPool) X(CmdExecuteCommands) X(QueueSubmit) X(CreateBuffer) \
    X(GetBufferMemoryRequirements) X(AllocateMemory)
#define DECL(n) PFN_vk##n n;
static struct { FUNCS(DECL) } real;
static PFN_vkGetPhysicalDeviceFormatProperties real_format;
static VkPhysicalDevice g_pd;
static VkDevice g_dev;
static bool g_on;  // the GPU lacks ASTC: emulate it
static VkPhysicalDeviceMemoryProperties g_mem;
static SRWLOCK g_lock = SRWLOCK_INIT;

// ---- handle -> record ----
typedef struct { uint64_t key; void *val; } slot;
typedef struct { slot *s; size_t cap, used; } table;  // used counts tombstones (key set, val NULL)
static size_t slot_of(uint64_t k, size_t cap) { return (size_t)((k ^ k >> 29) * 0x9E3779B97F4A7C15ull >> 20) & (cap - 1); }
static void *get(const table *t, uint64_t k) {
    if (t->cap) for (size_t i = slot_of(k, t->cap); t->s[i].key; i = (i + 1) & (t->cap - 1)) if (t->s[i].key == k) return t->s[i].val;
    return NULL;
}
static void set(table *t, uint64_t k, void *v) {
    if ((t->used + 1) * 4 > t->cap * 3) {
        table n = { NULL, 256, 0 };
        size_t live = 0;
        for (size_t i = 0; i < t->cap; i++) live += t->s[i].val != NULL;
        while (n.cap < live * 4) n.cap *= 2;
        n.s = calloc(n.cap, sizeof *n.s);
        for (size_t i = 0; i < t->cap; i++) if (t->s[i].val) set(&n, t->s[i].key, t->s[i].val);
        free(t->s);
        *t = n;
    }
    size_t i = slot_of(k, t->cap);
    while (t->s[i].key && t->s[i].key != k) i = (i + 1) & (t->cap - 1);
    if (!t->s[i].key) t->used++;
    t->s[i] = (slot){ k, v };
}
static void *take(table *t, uint64_t k) {
    void *v = get(t, k);
    if (v) set(t, k, NULL);
    return v;
}
#define KEY(h) ((uint64_t)(uintptr_t)(h))

typedef struct { uint8_t bw, bh; uint32_t w, h; } image;
typedef struct { VkDeviceMemory mem; VkDeviceSize off; } buffer;
typedef struct staging { struct staging *next; VkBuffer buf; VkDeviceMemory mem; uint8_t *ptr; VkDeviceSize size, used; } staging;
typedef struct {
    VkBuffer src; VkDeviceSize off;
    uint32_t row, rows;       // the source's row length and image height in texels
    uint32_t w, h, slices;
    uint8_t bw, bh;           // of an ASTC block; 0: a picture for title_logo.c
    uint8_t *dst;
} job;
typedef struct { VkCommandPool pool; job *jobs; int n, cap; staging *blocks; VkCommandBuffer *sub; int nsub; } command;
static table g_images, g_logos, g_buffers, g_maps, g_cmds;
static staging *g_free;
static int g_nfree;

// ---- formats ----
static bool astc_format(VkFormat f, int *bw, int *bh, bool *srgb) {
    static const uint8_t size[14][2] = { { 4, 4 }, { 5, 4 }, { 5, 5 }, { 6, 5 }, { 6, 6 }, { 8, 5 }, { 8, 6 }, { 8, 8 },
                                         { 10, 5 }, { 10, 6 }, { 10, 8 }, { 10, 10 }, { 12, 10 }, { 12, 12 } };
    if (f < VK_FORMAT_ASTC_4x4_UNORM_BLOCK || f > VK_FORMAT_ASTC_12x12_SRGB_BLOCK) return false;
    int i = f - VK_FORMAT_ASTC_4x4_UNORM_BLOCK;
    *bw = size[i / 2][0]; *bh = size[i / 2][1]; *srgb = i & 1;
    return true;
}
static VkFormat rgba8(bool srgb) { return srgb ? VK_FORMAT_R8G8B8A8_SRGB : VK_FORMAT_R8G8B8A8_UNORM; }
static bool sampled(VkPhysicalDevice pd, VkFormat f) {
    VkFormatProperties p = { 0 };
    if (real_format) real_format(pd, f, &p);
    return p.optimalTilingFeatures & VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT;
}
static SYSV void h_GetPhysicalDeviceFormatProperties(VkPhysicalDevice pd, VkFormat f, VkFormatProperties *out) {
    int bw, bh; bool srgb;
    real_format(pd, f, out);
    if (out->optimalTilingFeatures || !astc_format(f, &bw, &bh, &srgb)) return;
    real_format(pd, rgba8(srgb), out);  // what a GPU with ASTC offers for it
    out->linearTilingFeatures = out->bufferFeatures = 0;
    out->optimalTilingFeatures &= VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT | VK_FORMAT_FEATURE_SAMPLED_IMAGE_FILTER_LINEAR_BIT |
                                  VK_FORMAT_FEATURE_BLIT_SRC_BIT | VK_FORMAT_FEATURE_TRANSFER_SRC_BIT | VK_FORMAT_FEATURE_TRANSFER_DST_BIT;
}

// ---- images and views ----
static SYSV VkResult h_CreateImage(VkDevice dev, const VkImageCreateInfo *ci, const VkAllocationCallbacks *a, VkImage *out) {
    int bw, bh; bool srgb;
    if (!g_on || !astc_format(ci->format, &bw, &bh, &srgb)) {
        if (g_on && (ci->usage & VK_IMAGE_USAGE_SAMPLED_BIT) && !sampled(g_pd, ci->format)) {
            static volatile long n;
            if (InterlockedIncrement(&n) <= 20) LOGW("vulkan: %ux%u image in format %d, which this GPU cannot sample", ci->extent.width, ci->extent.height, ci->format);
        }
        VkResult r = real.CreateImage(dev, ci, a, out);
        if (g_on && r == VK_SUCCESS && (ci->format == VK_FORMAT_BC7_UNORM_BLOCK || ci->format == VK_FORMAT_BC7_SRGB_BLOCK) &&
            title_logo_bytes(ci->extent.width, ci->extent.height)) {
            image *im = malloc(sizeof *im);
            *im = (image){ 0, 0, ci->extent.width, ci->extent.height };
            AcquireSRWLockExclusive(&g_lock);
            free(take(&g_logos, KEY(*out)));
            set(&g_logos, KEY(*out), im);
            ReleaseSRWLockExclusive(&g_lock);
        }
        return r;
    }
    VkImageCreateInfo c = *ci;
    c.format = rgba8(srgb);
    c.flags &= ~(VkImageCreateFlags)VK_IMAGE_CREATE_BLOCK_TEXEL_VIEW_COMPATIBLE_BIT;
    VkImageFormatListCreateInfo list = { VK_STRUCTURE_TYPE_IMAGE_FORMAT_LIST_CREATE_INFO };
    VkFormat both[2] = { rgba8(false), rgba8(true) };
    if (ci->pNext && ((const VkBaseInStructure *)ci->pNext)->sType == VK_STRUCTURE_TYPE_IMAGE_FORMAT_LIST_CREATE_INFO) {
        list.pNext = ((const VkBaseInStructure *)ci->pNext)->pNext;
        list.viewFormatCount = 2; list.pViewFormats = both;
        c.pNext = &list;
    }
    VkResult r = real.CreateImage(dev, &c, a, out);
    static volatile long n;
    long k = InterlockedIncrement(&n);
    if (k == 1) LOGI("vulkan: this GPU has no ASTC support: the APK's textures are converted to RGBA8");
    LOGD("vulkan: ASTC %dx%d%s image %ux%ux%u, %u mips, %u layers = %d", bw, bh, srgb ? " sRGB" : "",
         ci->extent.width, ci->extent.height, ci->extent.depth, ci->mipLevels, ci->arrayLayers, r);
    if (r == VK_SUCCESS) {
        image *im = malloc(sizeof *im);
        *im = (image){ (uint8_t)bw, (uint8_t)bh, ci->extent.width, ci->extent.height };
        AcquireSRWLockExclusive(&g_lock);
        free(take(&g_images, KEY(*out)));
        set(&g_images, KEY(*out), im);
        ReleaseSRWLockExclusive(&g_lock);
    }
    return r;
}
static SYSV void h_DestroyImage(VkDevice dev, VkImage img, const VkAllocationCallbacks *a) {
    if (g_on && img) {
        AcquireSRWLockExclusive(&g_lock);
        free(take(&g_images, KEY(img)));
        free(take(&g_logos, KEY(img)));
        ReleaseSRWLockExclusive(&g_lock);
    }
    real.DestroyImage(dev, img, a);
}
static bool find_image(VkImage img, image *out) {
    AcquireSRWLockShared(&g_lock);
    const image *im = get(&g_images, KEY(img));
    if (im) *out = *im;
    ReleaseSRWLockShared(&g_lock);
    return im != NULL;
}
static SYSV VkResult h_CreateImageView(VkDevice dev, const VkImageViewCreateInfo *ci, const VkAllocationCallbacks *a, VkImageView *out) {
    int bw, bh; bool srgb;
    image im;
    if (!g_on || !astc_format(ci->format, &bw, &bh, &srgb) || !find_image(ci->image, &im)) return real.CreateImageView(dev, ci, a, out);
    VkImageViewCreateInfo c = *ci;
    c.format = rgba8(srgb);
    return real.CreateImageView(dev, &c, a, out);
}

// ---- where the game's staging data is ----
static SYSV VkResult h_BindBufferMemory(VkDevice dev, VkBuffer b, VkDeviceMemory m, VkDeviceSize off) {
    VkResult r = real.BindBufferMemory(dev, b, m, off);
    if (g_on && r == VK_SUCCESS) {
        buffer *rec = malloc(sizeof *rec);
        *rec = (buffer){ m, off };
        AcquireSRWLockExclusive(&g_lock);
        free(take(&g_buffers, KEY(b)));
        set(&g_buffers, KEY(b), rec);
        ReleaseSRWLockExclusive(&g_lock);
    }
    return r;
}
static SYSV void h_DestroyBuffer(VkDevice dev, VkBuffer b, const VkAllocationCallbacks *a) {
    if (g_on && b) {
        AcquireSRWLockExclusive(&g_lock);
        free(take(&g_buffers, KEY(b)));
        ReleaseSRWLockExclusive(&g_lock);
    }
    real.DestroyBuffer(dev, b, a);
}
static uint8_t *map_whole(VkDeviceMemory m, VkResult *r) {  // g_lock held exclusively
    uint8_t *p = get(&g_maps, KEY(m));
    *r = VK_SUCCESS;
    if (!p && !(*r = real.MapMemory(g_dev, m, 0, VK_WHOLE_SIZE, 0, (void **)&p))) set(&g_maps, KEY(m), p);
    return *r ? NULL : p;
}
static SYSV VkResult h_MapMemory(VkDevice dev, VkDeviceMemory m, VkDeviceSize off, VkDeviceSize size, VkMemoryMapFlags flags, void **out) {
    if (!g_on) return real.MapMemory(dev, m, off, size, flags, out);
    VkResult r;
    AcquireSRWLockExclusive(&g_lock);
    uint8_t *p = map_whole(m, &r);
    ReleaseSRWLockExclusive(&g_lock);
    if (p) *out = p + off;
    return r;
}
static SYSV void h_UnmapMemory(VkDevice dev, VkDeviceMemory m) {
    if (!g_on) real.UnmapMemory(dev, m);  // otherwise it stays mapped until vkFreeMemory
}
static SYSV void h_FreeMemory(VkDevice dev, VkDeviceMemory m, const VkAllocationCallbacks *a) {
    if (g_on && m) {
        AcquireSRWLockExclusive(&g_lock);
        take(&g_maps, KEY(m));
        ReleaseSRWLockExclusive(&g_lock);
    }
    real.FreeMemory(dev, m, a);
}

// ---- our staging buffers, owned by a command buffer until it is reset ----
enum { BLOCK_SIZE = 32 << 20, KEEP_FREE = 6 };
static staging *new_block(VkDeviceSize size) {
    staging *s = calloc(1, sizeof *s);
    VkBufferCreateInfo bi = { VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO };
    bi.size = s->size = size;
    bi.usage = VK_BUFFER_USAGE_TRANSFER_SRC_BIT;
    VkMemoryRequirements mr;
    if (real.CreateBuffer(g_dev, &bi, NULL, &s->buf)) { free(s); return NULL; }
    real.GetBufferMemoryRequirements(g_dev, s->buf, &mr);
    const VkMemoryPropertyFlags want = VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
    int type = -1;
    for (uint32_t i = 0; i < g_mem.memoryTypeCount; i++) {
        VkMemoryPropertyFlags f = g_mem.memoryTypes[i].propertyFlags;
        if (!(mr.memoryTypeBits & 1u << i) || (f & want) != want) continue;
        if (type < 0 || (g_mem.memoryTypes[type].propertyFlags & VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT)) type = (int)i;  // prefer system memory
    }
    VkMemoryAllocateInfo ai = { VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO };
    ai.allocationSize = mr.size;
    ai.memoryTypeIndex = (uint32_t)type;
    if (type < 0 || real.AllocateMemory(g_dev, &ai, NULL, &s->mem) || real.BindBufferMemory(g_dev, s->buf, s->mem, 0) ||
        real.MapMemory(g_dev, s->mem, 0, VK_WHOLE_SIZE, 0, (void **)&s->ptr)) {
        real.DestroyBuffer(g_dev, s->buf, NULL);
        if (s->mem) real.FreeMemory(g_dev, s->mem, NULL);
        free(s);
        return NULL;
    }
    return s;
}
// g_lock is held in the next four functions.
static staging *reserve(command *c, VkDeviceSize size, VkDeviceSize *off) {
    size = (size + 15) & ~(VkDeviceSize)15;
    if (!c->blocks || c->blocks->used + size > c->blocks->size) {
        staging **p = &g_free, *s;
        while (*p && (*p)->size < size) p = &(*p)->next;
        if ((s = *p)) { *p = s->next; g_nfree--; }
        else if (!(s = new_block(size > BLOCK_SIZE ? size : BLOCK_SIZE))) return NULL;
        s->used = 0;
        s->next = c->blocks;
        c->blocks = s;
    }
    *off = c->blocks->used;
    c->blocks->used += size;
    return c->blocks;
}
static void release(command *c) {  // the command buffer is being reset: the GPU is done with it
    while (c->blocks) {
        staging *s = c->blocks;
        c->blocks = s->next;
        if (g_nfree < KEEP_FREE && s->size == BLOCK_SIZE) { s->next = g_free; g_free = s; g_nfree++; }
        else { real.DestroyBuffer(g_dev, s->buf, NULL); real.FreeMemory(g_dev, s->mem, NULL); free(s); }
    }
    c->n = c->nsub = 0;
}
static command *command_of(VkCommandBuffer cb) {
    command *c = get(&g_cmds, KEY(cb));
    if (!c) set(&g_cmds, KEY(cb), c = calloc(1, sizeof *c));
    return c;
}
static void drop(VkCommandBuffer cb) {
    command *c = take(&g_cmds, KEY(cb));
    if (c) { release(c); free(c->jobs); free(c->sub); free(c); }
}

static SYSV VkResult h_AllocateCommandBuffers(VkDevice dev, const VkCommandBufferAllocateInfo *ai, VkCommandBuffer *out) {
    VkResult r = real.AllocateCommandBuffers(dev, ai, out);
    if (g_on && r == VK_SUCCESS) {
        AcquireSRWLockExclusive(&g_lock);
        for (uint32_t i = 0; i < ai->commandBufferCount; i++) command_of(out[i])->pool = ai->commandPool;
        ReleaseSRWLockExclusive(&g_lock);
    }
    return r;
}
static SYSV void h_FreeCommandBuffers(VkDevice dev, VkCommandPool pool, uint32_t n, const VkCommandBuffer *cb) {
    if (g_on) {
        AcquireSRWLockExclusive(&g_lock);
        for (uint32_t i = 0; i < n; i++) if (cb[i]) drop(cb[i]);
        ReleaseSRWLockExclusive(&g_lock);
    }
    real.FreeCommandBuffers(dev, pool, n, cb);
}
static void reset(VkCommandBuffer cb) {
    AcquireSRWLockExclusive(&g_lock);
    command *c = get(&g_cmds, KEY(cb));
    if (c) release(c);
    ReleaseSRWLockExclusive(&g_lock);
}
static SYSV VkResult h_BeginCommandBuffer(VkCommandBuffer cb, const VkCommandBufferBeginInfo *bi) {
    if (g_on) reset(cb);
    return real.BeginCommandBuffer(cb, bi);
}
static SYSV VkResult h_ResetCommandBuffer(VkCommandBuffer cb, VkCommandBufferResetFlags f) {
    if (g_on) reset(cb);
    return real.ResetCommandBuffer(cb, f);
}
static void each_of_pool(VkCommandPool pool, bool destroy) {
    AcquireSRWLockExclusive(&g_lock);
    for (size_t i = 0; i < g_cmds.cap; i++) {
        command *c = g_cmds.s[i].val;
        if (!c || c->pool != pool) continue;
        if (destroy) { release(c); free(c->jobs); free(c->sub); free(c); g_cmds.s[i].val = NULL; } else release(c);
    }
    ReleaseSRWLockExclusive(&g_lock);
}
static SYSV VkResult h_ResetCommandPool(VkDevice dev, VkCommandPool pool, VkCommandPoolResetFlags f) {
    if (g_on) each_of_pool(pool, false);
    return real.ResetCommandPool(dev, pool, f);
}
static SYSV void h_DestroyCommandPool(VkDevice dev, VkCommandPool pool, const VkAllocationCallbacks *a) {
    if (g_on && pool) each_of_pool(pool, true);
    real.DestroyCommandPool(dev, pool, a);
}
static SYSV void h_CmdExecuteCommands(VkCommandBuffer cb, uint32_t n, const VkCommandBuffer *sub) {
    if (g_on) {
        AcquireSRWLockExclusive(&g_lock);
        command *c = command_of(cb);
        c->sub = realloc(c->sub, (size_t)(c->nsub + (int)n) * sizeof *c->sub);
        for (uint32_t i = 0; i < n; i++) c->sub[c->nsub++] = sub[i];
        ReleaseSRWLockExclusive(&g_lock);
    }
    real.CmdExecuteCommands(cb, n, sub);
}

// ---- uploads ----
static uint32_t mip(uint32_t v, uint32_t level) { return level < 32 && (v >> level) ? v >> level : 1; }
static uint32_t up(uint32_t v, uint32_t by) { return (v + by - 1) / by; }
static size_t slice_bytes(const job *j) { return (size_t)j->w * j->h * 4; }

static void add_job(command *c, job j) {  // g_lock held
    if (c->n == c->cap) c->jobs = realloc(c->jobs, (size_t)(c->cap = c->cap ? c->cap * 2 : 16) * sizeof *c->jobs);
    c->jobs[c->n++] = j;
}
static void watch_logo(VkCommandBuffer cb, VkBuffer src, VkImage dst, uint32_t n, const VkBufferImageCopy *rg) {
    AcquireSRWLockExclusive(&g_lock);
    const image *im = get(&g_logos, KEY(dst));
    for (uint32_t i = 0; im && i < n; i++) {
        const VkBufferImageCopy *r = &rg[i];
        if (r->imageSubresource.mipLevel || r->imageOffset.x || r->imageOffset.y || r->imageExtent.width != im->w || r->imageExtent.height != im->h ||
            (r->bufferRowLength && r->bufferRowLength != im->w)) continue;
        add_job(command_of(cb), (job){ .src = src, .off = r->bufferOffset, .w = im->w, .h = im->h });
    }
    ReleaseSRWLockExclusive(&g_lock);
}

static SYSV void h_CmdCopyBufferToImage(VkCommandBuffer cb, VkBuffer src, VkImage dst, VkImageLayout layout, uint32_t n, const VkBufferImageCopy *rg) {
    image im;
    if (g_on && g_logos.used) watch_logo(cb, src, dst, n, rg);
    if (!g_on || !find_image(dst, &im)) { real.CmdCopyBufferToImage(cb, src, dst, layout, n, rg); return; }
    for (uint32_t i = 0; i < n; i++) {
        VkBufferImageCopy r = rg[i];
        uint32_t level = r.imageSubresource.mipLevel, mw = mip(im.w, level), mh = mip(im.h, level);
        if ((uint32_t)r.imageOffset.x >= mw || (uint32_t)r.imageOffset.y >= mh) continue;
        uint32_t left = mw - (uint32_t)r.imageOffset.x, top = mh - (uint32_t)r.imageOffset.y;
        job j = { src, r.bufferOffset, r.bufferRowLength ? r.bufferRowLength : r.imageExtent.width,
                  r.bufferImageHeight ? r.bufferImageHeight : r.imageExtent.height,
                  r.imageExtent.width < left ? r.imageExtent.width : left, r.imageExtent.height < top ? r.imageExtent.height : top,
                  r.imageExtent.depth * r.imageSubresource.layerCount, im.bw, im.bh, NULL };
        VkDeviceSize off = 0;
        AcquireSRWLockExclusive(&g_lock);
        command *c = command_of(cb);
        staging *s = reserve(c, slice_bytes(&j) * j.slices, &off);
        if (s) {
            j.dst = s->ptr + off;
            add_job(c, j);
        }
        ReleaseSRWLockExclusive(&g_lock);
        if (!s) { LOGE("vulkan: no staging memory for a %ux%u texture", j.w, j.h); continue; }
        r.bufferOffset = off;
        r.bufferRowLength = r.bufferImageHeight = 0;
        r.imageExtent.width = j.w; r.imageExtent.height = j.h;
        real.CmdCopyBufferToImage(cb, s->buf, dst, layout, 1, &r);
    }
}
// A copy between two converted images works as it is (offsets are in texels); one between a converted
// image and another block format would not.
static SYSV void h_CmdCopyImage(VkCommandBuffer cb, VkImage src, VkImageLayout sl, VkImage dst, VkImageLayout dl, uint32_t n, const VkImageCopy *rg) {
    image a, b;
    if (g_on && find_image(src, &a) != find_image(dst, &b)) {
        static volatile long k;
        if (InterlockedIncrement(&k) <= 5) LOGW("vulkan: vkCmdCopyImage between a converted ASTC image and another one skipped");
        return;
    }
    real.CmdCopyImage(cb, src, sl, dst, dl, n, rg);
}

typedef struct { const job *j; const uint8_t *src; uint32_t slice, y, lines; } unit;
typedef struct { unit *u; long n; volatile long next; } batch;

// Staging memory is usually write-combined: ordinary reads from it crawl, streaming loads do not.
__attribute__((target("sse4.1"))) static void read_wc(uint8_t *dst, const uint8_t *src, size_t n) {
    if ((uintptr_t)src & 15) { memcpy(dst, src, n); return; }
    for (; n >= 16; n -= 16, dst += 16, src += 16) _mm_storeu_si128((__m128i *)dst, _mm_stream_load_si128((__m128i *)src));
    memcpy(dst, src, n);
}
static uint8_t *scratch(size_t n) {
    static _Thread_local uint8_t *p;
    static _Thread_local size_t cap;
    if (n > cap) { free(p); p = malloc(cap = n); }
    return p;
}
static void run_unit(const unit *u) {
    const job *j = u->j;
    size_t blocks = up(j->w, j->bw), stride = (size_t)up(j->row, j->bw) * 16, line = (size_t)j->w * 4;
    uint32_t rows = up(u->lines, j->bh);
    const uint8_t *src = u->src + (size_t)u->slice * up(j->rows, j->bh) * stride + (size_t)(u->y / j->bh) * stride;
    uint8_t *px = scratch(line * u->lines + blocks * 16), *in = px + line * u->lines;
    for (uint32_t r = 0; r < rows; r++) {
        read_wc(in, src + r * stride, blocks * 16);
        astc_decode_row(in, j->bw, j->bh, (int)j->w, (int)(u->lines - r * j->bh), px + (size_t)r * j->bh * line, line);
    }
    memcpy(j->dst + u->slice * slice_bytes(j) + u->y * line, px, line * u->lines);
}
static void drain(batch *b) {
    for (long i; (i = InterlockedIncrement(&b->next) - 1) < b->n;) run_unit(&b->u[i]);
}
static VOID CALLBACK worker(PTP_CALLBACK_INSTANCE in, PVOID ctx, PTP_WORK w) { drain(ctx); }

static void draw_logo(const job *j, uint8_t *at) {
    size_t n = title_logo_bytes(j->w, j->h);
    uint8_t *px = malloc(n);
    if (!px) return;
    read_wc(px, at, n);
    if (title_logo_draw(px, j->w, j->h)) memcpy(at, px, n);
    free(px);
}
static void collect(VkCommandBuffer cb, unit **u, long *n, long *cap, uint64_t *texels, int depth) {  // g_lock held
    const command *c = get(&g_cmds, KEY(cb));
    if (!c) return;
    for (int i = 0; i < c->n; i++) {
        const job *j = &c->jobs[i];
        const buffer *b = get(&g_buffers, KEY(j->src));
        VkResult r = VK_SUCCESS;
        uint8_t *base = b ? map_whole(b->mem, &r) : NULL;
        if (!base) { LOGW("vulkan: cannot read the staging buffer of a %ux%u texture (%d)", j->w, j->h, r); continue; }
        if (!j->bw) { draw_logo(j, base + b->off + j->off); continue; }
        uint32_t step = j->bh * 2u;  // lines per unit of work: whole block rows
        for (uint32_t s = 0; s < j->slices; s++)
            for (uint32_t y = 0; y < j->h; y += step) {
                if (*n == *cap) *u = realloc(*u, (size_t)(*cap = *cap ? *cap * 2 : 256) * sizeof **u);
                (*u)[(*n)++] = (unit){ j, base + b->off + j->off, s, y, j->h - y < step ? j->h - y : step };
            }
        *texels += (uint64_t)j->w * j->h * j->slices;
    }
    if (depth < 2) for (int i = 0; i < c->nsub; i++) collect(c->sub[i], u, n, cap, texels, depth + 1);
}
static SYSV VkResult h_QueueSubmit(VkQueue q, uint32_t n, const VkSubmitInfo *si, VkFence fence) {
    if (g_on) {
        batch b = { 0 };
        long cap = 0;
        uint64_t texels = 0;
        AcquireSRWLockExclusive(&g_lock);
        for (uint32_t i = 0; i < n; i++)
            for (uint32_t k = 0; k < si[i].commandBufferCount; k++) collect(si[i].pCommandBuffers[k], &b.u, &b.n, &cap, &texels, 0);
        ReleaseSRWLockExclusive(&g_lock);
        if (b.n) {  // the command buffers cannot be reset while they are being submitted: no lock needed
            LARGE_INTEGER t0, t1, f;
            QueryPerformanceCounter(&t0);
            PTP_WORK w = b.n > 2 && texels > 32768 ? CreateThreadpoolWork(worker, &b, NULL) : NULL;
            if (w) {
                static DWORD cpus;
                if (!cpus) cpus = GetActiveProcessorCount(ALL_PROCESSOR_GROUPS);
                long help = b.n - 1 < (long)cpus - 2 ? b.n - 1 : (long)cpus - 2;
                for (long i = 0; i < help; i++) SubmitThreadpoolWork(w);
            }
            drain(&b);
            if (w) { WaitForThreadpoolWorkCallbacks(w, FALSE); CloseThreadpoolWork(w); }
            free(b.u);
            QueryPerformanceCounter(&t1);
            QueryPerformanceFrequency(&f);
            static volatile long long total, ticks;
            static volatile long submits;
            long long sum = InterlockedAdd64(&total, (long long)texels), time = InterlockedAdd64(&ticks, t1.QuadPart - t0.QuadPart);
            long k = InterlockedIncrement(&submits);
            if (!(k & (k - 1))) LOGI("vulkan: %ld ASTC uploads converted, %.0f million texels in %.2f s", k, (double)sum / 1e6, (double)time / (double)f.QuadPart);
        }
    }
    return real.QueueSubmit(q, n, si, fence);
}

// ---- called by vulkan.c ----
static void clear_table(table *t, bool free_vals) {
    if (free_vals) for (size_t i = 0; i < t->cap; i++) free(t->s[i].val);
    free(t->s);
    *t = (table){ 0 };
}
void vk_astc_device(VkPhysicalDevice pd, VkDevice dev, VkInstance inst, PFN_vkGetInstanceProcAddr gipa, PFN_vkGetDeviceProcAddr gdpa) {
    if (g_dev && g_dev != dev) {
        AcquireSRWLockExclusive(&g_lock);
        while (g_free) { staging *s = g_free; g_free = s->next; free(s); }
        g_nfree = 0;
        clear_table(&g_images, true);
        clear_table(&g_buffers, true);
        clear_table(&g_maps, false);
        for (size_t i = 0; i < g_cmds.cap; i++) {
            command *c = g_cmds.s[i].val;
            if (!c) continue;
            while (c->blocks) { staging *s = c->blocks; c->blocks = s->next; free(s); }
            free(c->jobs); free(c->sub); free(c);
        }
        clear_table(&g_cmds, false);
        ReleaseSRWLockExclusive(&g_lock);
    }
#define LOAD(n) real.n = (PFN_vk##n)gdpa(dev, "vk" #n);
    FUNCS(LOAD)
    g_pd = pd;
    g_dev = dev;
    real_format = (PFN_vkGetPhysicalDeviceFormatProperties)gipa(inst, "vkGetPhysicalDeviceFormatProperties");
    ((PFN_vkGetPhysicalDeviceMemoryProperties)gipa(inst, "vkGetPhysicalDeviceMemoryProperties"))(pd, &g_mem);
    g_on = !sampled(pd, VK_FORMAT_ASTC_4x4_UNORM_BLOCK);
    static bool ready;
    if (g_on && !ready) { astc_init(); ready = true; }
}
// The function the game gets instead of the driver's fn (System V, called directly), or NULL.
void *vk_astc_hook(const char *name, void *fn) {
#define HOOK(n) { "vk" #n, (void *)h_##n }
    static const struct { const char *name; void *fn; } hooks[] = {
        HOOK(GetPhysicalDeviceFormatProperties), HOOK(CreateImage), HOOK(DestroyImage), HOOK(CreateImageView),
        HOOK(CmdCopyBufferToImage), HOOK(CmdCopyImage), HOOK(MapMemory), HOOK(UnmapMemory), HOOK(FreeMemory),
        HOOK(BindBufferMemory), HOOK(DestroyBuffer), HOOK(AllocateCommandBuffers), HOOK(FreeCommandBuffers), HOOK(BeginCommandBuffer),
        HOOK(ResetCommandBuffer), HOOK(ResetCommandPool), HOOK(DestroyCommandPool), HOOK(CmdExecuteCommands),
        HOOK(QueueSubmit),
    };
    for (size_t i = 0; i < sizeof hooks / sizeof *hooks; i++) {
        if (strcmp(hooks[i].name, name)) continue;
        if (!i) real_format = (PFN_vkGetPhysicalDeviceFormatProperties)fn;  // asked for before there is a device
        return hooks[i].fn;
    }
    return NULL;
}
