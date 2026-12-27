// See vk_follow.h. Of the game's memory only the scaler's constants are read, where the game has them mapped (fsr3_game.c). Render targets are made with "can be copied" added.
#include "vk_follow.h"
#include "fsr3_game.h"
#include <windows.h>
#include <stdlib.h>
#include <string.h>

// ---- what the game made: handle -> description. Handles come back after being destroyed; the new description replaces the old one. ----
typedef struct { uint64_t key; void *value; } entry;
typedef struct { entry *e; uint32_t cap, n; } table;
typedef struct { VkDeviceMemory memory; VkDeviceSize offset; } buffer_info;
typedef struct { const uint8_t *at; VkDeviceSize offset, size; } mapped_info;
static table g_buffers, g_mapped, g_images, g_views, g_passes, g_targets, g_sets, g_modules, g_pipes;
static SRWLOCK g_lock = SRWLOCK_INIT;

static entry *find(table *t, uint64_t key) {  // the entry of key, or the free one where it would go
    uint32_t i = (uint32_t)((key * 0x9E3779B97F4A7C15ull) >> 32) & (t->cap - 1);
    while (t->e[i].key && t->e[i].key != key) i = (i + 1) & (t->cap - 1);
    return &t->e[i];
}
static void *put(table *t, uint64_t key, size_t size) {  // under g_lock; the value is kept if there is one
    if (t->n * 2 >= t->cap) {
        table b = { calloc(t->cap ? t->cap * 2 : 1024, sizeof(entry)), t->cap ? t->cap * 2 : 1024, t->n };
        for (uint32_t i = 0; i < t->cap; i++) if (t->e[i].key) *find(&b, t->e[i].key) = t->e[i];
        free(t->e);
        *t = b;
    }
    entry *e = find(t, key);
    if (!e->key) { e->key = key; e->value = calloc(1, size); t->n++; }
    return e->value;
}
static bool get(table *t, uint64_t key, void *out, size_t size) {
    AcquireSRWLockShared(&g_lock);
    entry *e = t->cap && key ? find(t, key) : NULL;
    bool ok = e && e->key;
    if (ok) memcpy(out, e->value, size);
    ReleaseSRWLockShared(&g_lock);
    return ok;
}
#define SET(t, handle, info) do { AcquireSRWLockExclusive(&g_lock); memcpy(put(&t, (uint64_t)(handle), sizeof(info)), &(info), sizeof(info)); ReleaseSRWLockExclusive(&g_lock); } while (0)

// ---- the next function: the loader's own hook (System V) or the driver's ----
#define FUNCTIONS(X) X(CreateImage) X(CreateBuffer) X(CreateImageView) X(CreateShaderModule) X(CreateGraphicsPipelines) X(CreateRenderPass) \
    X(CreateRenderPass2KHR) X(CreateFramebuffer) X(UpdateDescriptorSets) X(CmdBindPipeline) X(CmdBindDescriptorSets) X(CmdBeginRenderPass) \
    X(CmdDraw) X(CmdDrawIndexed) X(CmdEndRenderPass) X(BindBufferMemory) X(BindBufferMemory2) X(BindBufferMemory2KHR) X(MapMemory) X(UnmapMemory) X(QueueSubmit)
#define X(n) static struct { void *fn; bool sysv; } next_##n;
FUNCTIONS(X)
#undef X
#define NEXT(n, ...) (next_##n.sysv ? ((__typeof__(h_##n) *)next_##n.fn)(__VA_ARGS__) : ((PFN_vk##n)next_##n.fn)(__VA_ARGS__))

void (*follow_submit)(VkQueue q, uint32_t n, const VkSubmitInfo *si);
static _Thread_local recording t;
static bool active(void) { return g_fsr3 || frame_dump_active(); }

bool follow_view(VkImageView view, view_info *v, image_info *i) {
    return get(&g_views, (uint64_t)view, v, sizeof *v) && get(&g_images, (uint64_t)v->image, i, sizeof *i);
}
VkDeviceSize follow_constants(const recording *r) { return r->set.s[0].offset + (r->set.s[0].type == VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC ? r->dynamic : 0); }
int follow_vectors(const pass_info *p, int *depth) {
    *depth = -1;
    for (uint32_t i = 0; i < p->n; i++) if (p->format[i] == VK_FORMAT_D32_SFLOAT_S8_UINT || p->format[i] == VK_FORMAT_D32_SFLOAT) *depth = (int)i;
    return p->n && p->format[0] == VK_FORMAT_R16G16_SFLOAT && *depth > 0 ? 0 : -1;
}

static SYSV VkResult h_CreateImage(VkDevice d, const VkImageCreateInfo *ci, const VkAllocationCallbacks *a, VkImage *out) {
    VkImageCreateInfo c = *ci;
    if (ci->usage & (VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT | VK_IMAGE_USAGE_DEPTH_STENCIL_ATTACHMENT_BIT))
        c.usage = (c.usage | VK_IMAGE_USAGE_TRANSFER_SRC_BIT | (g_fsr3 ? VK_IMAGE_USAGE_TRANSFER_DST_BIT : 0)) & ~(VkImageUsageFlags)VK_IMAGE_USAGE_TRANSIENT_ATTACHMENT_BIT;
    VkResult r = NEXT(CreateImage, d, &c, a, out);
    if (r == VK_SUCCESS) { image_info i = { ci->format, ci->extent.width, ci->extent.height, ci->mipLevels, ci->arrayLayers, c.usage }; SET(g_images, *out, i); }
    return r;
}
static SYSV VkResult h_CreateBuffer(VkDevice d, const VkBufferCreateInfo *ci, const VkAllocationCallbacks *a, VkBuffer *out) {
    VkBufferCreateInfo c = *ci;
    if (c.usage & VK_BUFFER_USAGE_UNIFORM_BUFFER_BIT) c.usage |= VK_BUFFER_USAGE_TRANSFER_SRC_BIT;
    return NEXT(CreateBuffer, d, &c, a, out);
}
static SYSV VkResult h_CreateImageView(VkDevice d, const VkImageViewCreateInfo *ci, const VkAllocationCallbacks *a, VkImageView *out) {
    VkResult r = NEXT(CreateImageView, d, ci, a, out);
    if (r == VK_SUCCESS) { view_info v = { ci->image, ci->format, ci->subresourceRange.baseMipLevel, ci->subresourceRange.baseArrayLayer }; SET(g_views, *out, v); }
    return r;
}
static bool contains(const uint8_t *p, size_t n, const char *s) {
    size_t k = strlen(s);
    for (const uint8_t *end = p + n; (size_t)(end - p) >= k && (p = memchr(p, s[0], (size_t)(end - p) - k + 1)); p++)
        if (!memcmp(p, s, k)) return true;
    return false;
}
// The scaler's shader keeps the names of its constants. Its interface is in docs/fsr3.md.
static SYSV VkResult h_CreateShaderModule(VkDevice d, const VkShaderModuleCreateInfo *ci, const VkAllocationCallbacks *a, VkShaderModule *out) {
    VkResult r = NEXT(CreateShaderModule, d, ci, a, out);
    if (r != VK_SUCCESS) return r;
    const uint8_t *p = (const uint8_t *)ci->pCode;
    bool yes = contains(p, ci->codeSize, "cTemporalBlendParameter") && contains(p, ci->codeSize, "lastViewProjTex") && contains(p, ci->codeSize, "sDepthBufferSampler");
    if (yes) LOGI("follow: the shader of the temporal scaler was made");
    SET(g_modules, *out, yes);
    return r;
}
static SYSV VkResult h_CreateGraphicsPipelines(VkDevice d, VkPipelineCache c, uint32_t n, const VkGraphicsPipelineCreateInfo *ci, const VkAllocationCallbacks *a, VkPipeline *out) {
    VkResult r = NEXT(CreateGraphicsPipelines, d, c, n, ci, a, out);
    for (uint32_t i = 0; r == VK_SUCCESS && i < n; i++) {
        bool yes = false, m;
        for (uint32_t s = 0; s < ci[i].stageCount; s++) yes |= get(&g_modules, (uint64_t)ci[i].pStages[s].module, &m, sizeof m) && m;
        SET(g_pipes, out[i], yes);
    }
    return r;
}
#define PASS(ci) pass_info p = { 0 }; \
    for (uint32_t i = 0; i < (ci)->attachmentCount && i < ATTACHMENTS; i++, p.n++) { p.format[i] = (ci)->pAttachments[i].format; p.last[i] = (ci)->pAttachments[i].finalLayout; p.store[i] = (ci)->pAttachments[i].storeOp; } \
    SET(g_passes, *out, p)
static SYSV VkResult h_CreateRenderPass(VkDevice d, const VkRenderPassCreateInfo *ci, const VkAllocationCallbacks *a, VkRenderPass *out) {
    VkResult r = NEXT(CreateRenderPass, d, ci, a, out);
    if (r == VK_SUCCESS) { PASS(ci); }
    return r;
}
static SYSV VkResult h_CreateRenderPass2KHR(VkDevice d, const VkRenderPassCreateInfo2 *ci, const VkAllocationCallbacks *a, VkRenderPass *out) {
    VkResult r = NEXT(CreateRenderPass2KHR, d, ci, a, out);
    if (r == VK_SUCCESS) { PASS(ci); }
    return r;
}
static SYSV VkResult h_CreateFramebuffer(VkDevice d, const VkFramebufferCreateInfo *ci, const VkAllocationCallbacks *a, VkFramebuffer *out) {
    VkResult r = NEXT(CreateFramebuffer, d, ci, a, out);
    if (r != VK_SUCCESS) return r;
    target_info f = { 0 };
    if (!(ci->flags & VK_FRAMEBUFFER_CREATE_IMAGELESS_BIT)) for (; f.n < ci->attachmentCount && f.n < ATTACHMENTS; f.n++) f.view[f.n] = ci->pAttachments[f.n];
    SET(g_targets, *out, f);
    return r;
}
static bool is_dynamic(VkDescriptorType y) { return y == VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC || y == VK_DESCRIPTOR_TYPE_STORAGE_BUFFER_DYNAMIC; }
static SYSV void h_UpdateDescriptorSets(VkDevice d, uint32_t n, const VkWriteDescriptorSet *w, uint32_t nc, const VkCopyDescriptorSet *c) {
    AcquireSRWLockExclusive(&g_lock);
    for (uint32_t i = 0; i < n; i++) {
        if (w[i].dstArrayElement) continue;
        for (uint32_t k = 0; k < w[i].descriptorCount; k++) {  // more than one: an array, or the next bindings; only the first is ours
            uint32_t b = w[i].dstBinding + k;
            if (k && b >= SLOTS) break;
            if (b >= 64) break;
            set_info *s = put(&g_sets, (uint64_t)w[i].dstSet, sizeof *s);
            s->dynamic = (s->dynamic & ~(1ull << b)) | (uint64_t)is_dynamic(w[i].descriptorType) << b;
            if (b >= SLOTS) break;
            slot_info *o = &s->s[b];
            memset(o, 0, sizeof *o);
            o->type = w[i].descriptorType;
            if (o->type <= VK_DESCRIPTOR_TYPE_STORAGE_IMAGE || o->type == VK_DESCRIPTOR_TYPE_INPUT_ATTACHMENT) { o->view = w[i].pImageInfo[k].imageView; o->layout = w[i].pImageInfo[k].imageLayout; }
            else if (o->type >= VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER && o->type <= VK_DESCRIPTOR_TYPE_STORAGE_BUFFER_DYNAMIC) { o->buffer = w[i].pBufferInfo[k].buffer; o->offset = w[i].pBufferInfo[k].offset; }
        }
    }
    for (uint32_t i = 0; i < nc; i++) {
        set_info from = *(set_info *)put(&g_sets, (uint64_t)c[i].srcSet, sizeof from), *to = put(&g_sets, (uint64_t)c[i].dstSet, sizeof *to);
        for (uint32_t k = 0; k < c[i].descriptorCount; k++) {
            uint32_t s = c[i].srcBinding + k, b = c[i].dstBinding + k;
            if (s >= 64 || b >= 64) break;
            to->dynamic = (to->dynamic & ~(1ull << b)) | (from.dynamic >> s & 1) << b;
            if (s < SLOTS && b < SLOTS) to->s[b] = from.s[s];
        }
    }
    ReleaseSRWLockExclusive(&g_lock);
    NEXT(UpdateDescriptorSets, d, n, w, nc, c);
}
static void same_buffer(VkCommandBuffer cb) { if (t.cb != cb) { memset(&t, 0, sizeof t); t.cb = cb; } }
// What the engine has bound for compute, to bind it again after ours: it may not do so itself.
enum { COMPUTE_SETS = 4, DYNAMIC = 16 };
static _Thread_local struct { VkCommandBuffer cb; VkPipeline pipe; struct { VkPipelineLayout layout; VkDescriptorSet set; uint32_t n, dyn[DYNAMIC]; } s[COMPUTE_SETS]; } g_compute;
static void compute_buffer(VkCommandBuffer cb) { if (g_compute.cb != cb) { memset(&g_compute, 0, sizeof g_compute); g_compute.cb = cb; } }
static void compute_sets(VkCommandBuffer cb, VkPipelineLayout l, uint32_t first, uint32_t n, const VkDescriptorSet *sets, uint32_t nd, const uint32_t *dyn) {
    compute_buffer(cb);
    for (uint32_t i = 0, at = 0; i < n; i++) {
        set_info s = { 0 };
        get(&g_sets, (uint64_t)sets[i], &s, sizeof s);
        uint32_t k = (uint32_t)__builtin_popcountll(s.dynamic);
        if (first + i < COMPUTE_SETS) {
            __typeof__(&g_compute.s[0]) o = &g_compute.s[first + i];
            o->layout = l; o->set = k <= DYNAMIC && at + k <= nd ? sets[i] : VK_NULL_HANDLE; o->n = k;
            if (o->set && k) memcpy(o->dyn, dyn + at, k * 4);
        }
        at += k;
    }
}
static SYSV void h_CmdBindPipeline(VkCommandBuffer cb, VkPipelineBindPoint p, VkPipeline pipe) {
    if (active() && p == VK_PIPELINE_BIND_POINT_GRAPHICS) { same_buffer(cb); if (!get(&g_pipes, (uint64_t)pipe, &t.scaler, sizeof t.scaler)) t.scaler = false; }
    if (g_fsr3 && p == VK_PIPELINE_BIND_POINT_COMPUTE) { compute_buffer(cb); g_compute.pipe = pipe; }
    NEXT(CmdBindPipeline, cb, p, pipe);
}
static SYSV void h_CmdBindDescriptorSets(VkCommandBuffer cb, VkPipelineBindPoint p, VkPipelineLayout l, uint32_t first, uint32_t n, const VkDescriptorSet *sets, uint32_t nd, const uint32_t *dyn) {
    if (active() && p == VK_PIPELINE_BIND_POINT_GRAPHICS && first <= 1 && first + n > 1) {
        same_buffer(cb);
        uint32_t skip = 0;
        set_info s;
        if (first == 0 && get(&g_sets, (uint64_t)sets[0], &s, sizeof s)) skip = (uint32_t)__builtin_popcountll(s.dynamic);
        t.have_set = get(&g_sets, (uint64_t)sets[1 - first], &t.set, sizeof t.set);
        t.dynamic = skip < nd ? dyn[skip] : 0;
    }
    if (g_fsr3 && p == VK_PIPELINE_BIND_POINT_COMPUTE) compute_sets(cb, l, first, n, sets, nd, dyn);
    NEXT(CmdBindDescriptorSets, cb, p, l, first, n, sets, nd, dyn);
}
static void compute_again(VkCommandBuffer cb) {
    if (g_compute.cb != cb) return;
    if (g_compute.pipe) NEXT(CmdBindPipeline, cb, VK_PIPELINE_BIND_POINT_COMPUTE, g_compute.pipe);
    for (uint32_t i = 0; i < COMPUTE_SETS; i++) if (g_compute.s[i].set) NEXT(CmdBindDescriptorSets, cb, VK_PIPELINE_BIND_POINT_COMPUTE, g_compute.s[i].layout, i, 1, &g_compute.s[i].set, g_compute.s[i].n, g_compute.s[i].dyn);
}
static SYSV void h_CmdBeginRenderPass(VkCommandBuffer cb, const VkRenderPassBeginInfo *bi, VkSubpassContents c) {
    if (active()) {
        same_buffer(cb);
        t.drawn = false;
        t.in_pass = get(&g_passes, (uint64_t)bi->renderPass, &t.pass, sizeof t.pass) && get(&g_targets, (uint64_t)bi->framebuffer, &t.target, sizeof t.target);
    }
    NEXT(CmdBeginRenderPass, cb, bi, c);
}
static bool replaced(VkCommandBuffer cb) {  // this draw is the scaler's and FSR 3.1 takes its place
    if (!active() || t.cb != cb || !t.scaler || !t.have_set || !t.in_pass) return false;
    t.drawn = true;
    return g_fsr3 && fsr3_game_draw(&t);
}
static SYSV void h_CmdDraw(VkCommandBuffer cb, uint32_t v, uint32_t i, uint32_t fv, uint32_t fi) { if (!replaced(cb)) NEXT(CmdDraw, cb, v, i, fv, fi); }
static SYSV void h_CmdDrawIndexed(VkCommandBuffer cb, uint32_t n, uint32_t i, uint32_t f, int32_t o, uint32_t fi) { if (!replaced(cb)) NEXT(CmdDrawIndexed, cb, n, i, f, o, fi); }
static SYSV void h_CmdEndRenderPass(VkCommandBuffer cb) {
    NEXT(CmdEndRenderPass, cb);
    if (!active() || t.cb != cb || !t.in_pass) return;
    t.in_pass = false;
    int depth, v = follow_vectors(&t.pass, &depth);
    view_info w;
    image_info i;
    if (g_fsr3 && v >= 0 && t.target.n && t.pass.store[v] == VK_ATTACHMENT_STORE_OP_STORE && follow_view(t.target.view[v], &w, &i)) fsr3_game_vectors(cb, &w, &i, t.pass.last[v]);
    if (t.drawn && fsr3_game_pass(cb, &t)) compute_again(cb);
    if (frame_dump_active()) frame_dump_pass(cb, &t);
}

// ---- where the game has its buffers mapped ----
static void bound(VkBuffer b, VkDeviceMemory m, VkDeviceSize o) { if (g_fsr3) { buffer_info i = { m, o }; SET(g_buffers, b, i); } }
static SYSV VkResult h_BindBufferMemory(VkDevice d, VkBuffer b, VkDeviceMemory m, VkDeviceSize o) { bound(b, m, o); return NEXT(BindBufferMemory, d, b, m, o); }
static SYSV VkResult h_BindBufferMemory2(VkDevice d, uint32_t n, const VkBindBufferMemoryInfo *i) { for (uint32_t k = 0; k < n; k++) bound(i[k].buffer, i[k].memory, i[k].memoryOffset); return NEXT(BindBufferMemory2, d, n, i); }
static SYSV VkResult h_BindBufferMemory2KHR(VkDevice d, uint32_t n, const VkBindBufferMemoryInfo *i) { for (uint32_t k = 0; k < n; k++) bound(i[k].buffer, i[k].memory, i[k].memoryOffset); return NEXT(BindBufferMemory2KHR, d, n, i); }
static SYSV VkResult h_MapMemory(VkDevice d, VkDeviceMemory m, VkDeviceSize o, VkDeviceSize n, VkMemoryMapFlags f, void **out) {
    VkResult r = NEXT(MapMemory, d, m, o, n, f, out);
    if (r == VK_SUCCESS && g_fsr3) { mapped_info i = { *out, o, n }; SET(g_mapped, m, i); }
    return r;
}
static SYSV void h_UnmapMemory(VkDevice d, VkDeviceMemory m) {
    if (g_fsr3) { mapped_info i = { 0 }; SET(g_mapped, m, i); }
    NEXT(UnmapMemory, d, m);
}
static SYSV VkResult h_QueueSubmit(VkQueue q, uint32_t n, const VkSubmitInfo *si, VkFence f) {
    if (follow_submit) follow_submit(q, n, si);
    return NEXT(QueueSubmit, q, n, si, f);
}
const void *follow_read(VkBuffer b, VkDeviceSize at, size_t n) {
    buffer_info i;
    mapped_info m;
    if (!get(&g_buffers, (uint64_t)b, &i, sizeof i) || !get(&g_mapped, (uint64_t)i.memory, &m, sizeof m) || !m.at) return NULL;
    at += i.offset;
    if (at < m.offset || (m.size != VK_WHOLE_SIZE && at + n > m.offset + m.size)) return NULL;
    return m.at + (at - m.offset);
}

// The function that the game gets instead of fn, or fn itself.
void *vk_follow_hook(const char *name, void *fn, bool sysv) {
    if ((!g_frame_dump_n && !g_fsr3) || !fn) return fn;
#define X(n) if (!strcmp(name, "vk" #n)) { next_##n.fn = fn; next_##n.sysv = sysv; return (void *)h_##n; }
    FUNCTIONS(X)
#undef X
    if (!strcmp(name, "vkCreateRenderPass2")) { next_CreateRenderPass2KHR.fn = fn; next_CreateRenderPass2KHR.sysv = sysv; return (void *)h_CreateRenderPass2KHR; }
    return fn;
}
