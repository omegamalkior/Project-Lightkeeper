// With --perf: which sizes the game draws at, and whether the shaders of the engine's upscalers are really used.
// Off by default; then the game gets the driver's functions. See docs/upscaling.md.
#include "perf.h"
#include "fsr1.h"
#include <windows.h>
#include <stdio.h>
#include <string.h>
#define VK_NO_PROTOTYPES
#include <vulkan/vulkan.h>

// A shader is recognised by the names that its SPIR-V keeps for its constants.
static const struct { const char *constant, *what; } g_kinds[] = {
    { "fsrCon1", "FSR scaling (EASU)" }, { "sgsrParam0", "SGSR" }, { "fsrCon0", "FSR sharpening (RCAS)" } };
enum { KINDS = 3, SHADERS = 4096, SIZES = 64, IMAGES = 256 };
typedef struct { uint64_t handle; int kind; } marked;
static marked g_modules[SHADERS], g_pipes[SHADERS];
static volatile LONG g_nmodules, g_npipes, g_binds[KINDS];
static struct { volatile LONG64 key; volatile LONG n; } g_sizes[SIZES];
static struct { uint32_t w, h, fmt, usage; } g_images[IMAGES];
static int g_nimages;
static SRWLOCK g_lock = SRWLOCK_INIT;

static PFN_vkCreateShaderModule real_module;
static PFN_vkCreateGraphicsPipelines real_pipes;
static PFN_vkCmdBindPipeline real_bind;
static PFN_vkCmdBeginRenderPass real_pass;
static PFN_vkCmdBeginRenderPass2 real_pass2;
static PFN_vkCmdBeginRendering real_rendering;
static PFN_vkCreateImage real_image;

static void mark(marked *t, volatile LONG *n, uint64_t handle, int kind) {
    AcquireSRWLockExclusive(&g_lock);
    int i = 0;
    while (i < *n && t[i].handle != handle) i++;  // a handle can come again after it was destroyed
    if (i < SHADERS) { t[i].handle = handle; t[i].kind = kind; if (i == *n) ++*n; }
    ReleaseSRWLockExclusive(&g_lock);
}
static int kind_of(const marked *t, LONG n, uint64_t handle) {
    for (LONG i = 0; i < n; i++) if (t[i].handle == handle) return t[i].kind;
    return -1;
}
static bool contains(const uint8_t *p, size_t n, const char *s) {
    size_t k = strlen(s);
    for (const uint8_t *end = p + n; (size_t)(end - p) >= k && (p = memchr(p, s[0], (size_t)(end - p) - k + 1)); p++)
        if (!memcmp(p, s, k)) return true;
    return false;
}

static SYSV VkResult h_CreateShaderModule(VkDevice d, const VkShaderModuleCreateInfo *ci, const VkAllocationCallbacks *a, VkShaderModule *out) {
    typedef SYSV VkResult (*next_fn)(VkDevice, const VkShaderModuleCreateInfo *, const VkAllocationCallbacks *, VkShaderModule *);
    VkResult r = g_fsr1 ? ((next_fn)real_module)(d, ci, a, out) : real_module(d, ci, a, out);  // fsr1.c's own hook is System V
    if (r != VK_SUCCESS) return r;
    int kind = -1;
    for (int k = 0; k < KINDS && kind < 0; k++) if (contains((const uint8_t *)ci->pCode, ci->codeSize, g_kinds[k].constant)) kind = k;
    if (kind >= 0) log_msg(LOG_INFO, "watch", "a shader for %s was made", g_kinds[kind].what);
    if (kind >= 0 || kind_of(g_modules, g_nmodules, (uint64_t)*out) >= 0) mark(g_modules, &g_nmodules, (uint64_t)*out, kind);
    return r;
}
static SYSV VkResult h_CreateGraphicsPipelines(VkDevice d, VkPipelineCache c, uint32_t n, const VkGraphicsPipelineCreateInfo *ci,
                                               const VkAllocationCallbacks *a, VkPipeline *out) {
    typedef SYSV VkResult (*next_fn)(VkDevice, VkPipelineCache, uint32_t, const VkGraphicsPipelineCreateInfo *, const VkAllocationCallbacks *, VkPipeline *);
    VkResult r = ((next_fn)real_pipes)(d, c, n, ci, a, out);  // the loader's own hook, System V
    if (r != VK_SUCCESS) return r;
    for (uint32_t i = 0; i < n; i++) {
        int kind = -1;
        for (uint32_t s = 0; s < ci[i].stageCount && kind < 0; s++) kind = kind_of(g_modules, g_nmodules, (uint64_t)ci[i].pStages[s].module);
        if (kind >= 0) log_msg(LOG_INFO, "watch", "a pipeline for %s was made", g_kinds[kind].what);
        if (kind >= 0 || kind_of(g_pipes, g_npipes, (uint64_t)out[i]) >= 0) mark(g_pipes, &g_npipes, (uint64_t)out[i], kind);
    }
    return r;
}
static SYSV void h_CmdBindPipeline(VkCommandBuffer cb, VkPipelineBindPoint p, VkPipeline pipe) {
    int kind = g_npipes ? kind_of(g_pipes, g_npipes, (uint64_t)pipe) : -1;
    if (kind >= 0) InterlockedIncrement(&g_binds[kind]);
    real_bind(cb, p, pipe);
}
static void pass_of(VkExtent2D e) {
    LONG64 key = (LONG64)e.width << 32 | e.height;
    for (int i = 0; i < SIZES; i++) {
        LONG64 had = InterlockedCompareExchange64(&g_sizes[i].key, key, 0);
        if (had && had != key) continue;
        InterlockedIncrement(&g_sizes[i].n);
        break;
    }
}
static SYSV void h_CmdBeginRenderPass(VkCommandBuffer cb, const VkRenderPassBeginInfo *bi, VkSubpassContents c) {
    pass_of(bi->renderArea.extent);
    typedef SYSV void (*next_fn)(VkCommandBuffer, const VkRenderPassBeginInfo *, VkSubpassContents);
    ((next_fn)real_pass)(cb, bi, c);  // the loader's own hook, System V
}
static SYSV void h_CmdBeginRenderPass2KHR(VkCommandBuffer cb, const VkRenderPassBeginInfo *bi, const VkSubpassBeginInfo *c) {
    pass_of(bi->renderArea.extent);
    typedef SYSV void (*next_fn)(VkCommandBuffer, const VkRenderPassBeginInfo *, const VkSubpassBeginInfo *);
    ((next_fn)real_pass2)(cb, bi, c);
}
static SYSV void h_CmdBeginRenderingKHR(VkCommandBuffer cb, const VkRenderingInfo *ri) {
    pass_of(ri->renderArea.extent);
    real_rendering(cb, ri);
}
static SYSV VkResult h_CreateImage(VkDevice d, const VkImageCreateInfo *ci, const VkAllocationCallbacks *a, VkImage *out) {
    if (ci->usage & (VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT | VK_IMAGE_USAGE_DEPTH_STENCIL_ATTACHMENT_BIT) && ci->extent.width >= 640) {
        AcquireSRWLockExclusive(&g_lock);
        int i = 0;
        while (i < g_nimages && !(g_images[i].w == ci->extent.width && g_images[i].h == ci->extent.height && g_images[i].fmt == (uint32_t)ci->format)) i++;
        bool isnew = i == g_nimages && i < IMAGES;
        if (isnew) { g_images[i].w = ci->extent.width; g_images[i].h = ci->extent.height; g_images[i].fmt = ci->format; g_nimages++; }
        ReleaseSRWLockExclusive(&g_lock);
        if (isnew) log_msg(LOG_INFO, "watch", "render target %ux%u, format %d", ci->extent.width, ci->extent.height, ci->format);
    }
    typedef SYSV VkResult (*next_fn)(VkDevice, const VkImageCreateInfo *, const VkAllocationCallbacks *, VkImage *);
    return ((next_fn)real_image)(d, ci, a, out);
}

// The function that the game gets instead of fn. fn is the loader's own (System V) for images, pipelines and render passes, else the driver's.
void *vk_watch_hook(const char *name, void *fn) {
    if (!g_perf || !fn) return fn;
#define HOOK(n, var) if (!strcmp(name, "vk" #n)) { var = (void *)fn; return (void *)h_##n; }
    HOOK(CreateShaderModule, real_module)
    HOOK(CreateGraphicsPipelines, real_pipes)
    HOOK(CmdBindPipeline, real_bind)
    HOOK(CmdBeginRenderPass, real_pass)
    HOOK(CreateImage, real_image)
    HOOK(CmdBeginRenderPass2KHR, real_pass2)
    HOOK(CmdBeginRenderingKHR, real_rendering)
    if (!strcmp(name, "vkCmdBeginRenderPass2")) { real_pass2 = (void *)fn; return (void *)h_CmdBeginRenderPass2KHR; }
    if (!strcmp(name, "vkCmdBeginRendering")) { real_rendering = (void *)fn; return (void *)h_CmdBeginRenderingKHR; }
    return fn;
}

// The thread that presents. Every 5 s: the passes of at least a third of a picture's width, and the upscalers' draws.
void vk_watch_frame(void) {
    static ULONGLONG last;
    static LONG frames;
    ULONGLONG now = GetTickCount64();
    if (!last) last = now;
    frames++;
    if (now - last < 5000) return;
    last = now;
    char t[900];
    size_t o = 0;
    t[0] = 0;
    for (int i = 0; i < SIZES && g_sizes[i].key && o < sizeof t - 40; i++) {
        LONG n = InterlockedExchange(&g_sizes[i].n, 0);
        unsigned w = (unsigned)(g_sizes[i].key >> 32), h = (unsigned)g_sizes[i].key;
        if (n && w >= 640) o += snprintf(t + o, sizeof t - o, "  %ux%u: %.1f", w, h, (double)n / frames);
    }
    char u[200];
    o = 0;
    for (int k = 0; k < KINDS; k++) o += snprintf(u + o, sizeof u - o, "%s%s %.1f", k ? ", " : "", g_kinds[k].what, (double)InterlockedExchange(&g_binds[k], 0) / frames);
    log_msg(LOG_INFO, "watch", "per frame, passes:%s | %s", t, u);
    frames = 0;
}
