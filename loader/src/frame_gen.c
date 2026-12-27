// See frame_gen.h. The game keeps its swapchain (or the images of vk_draw_size.c). When it presents a frame, that is copied; the
// made picture goes into the image that the game had acquired and is presented; then one more image is acquired for the copy, and presented too. FIFO
// keeps both apart by one refresh. In that order: if images are not presented in the order they were acquired in, half of them are never seen.
//
// Everything runs on the thread and the queue of the game's present. If anything fails, the present of the game goes on as without this.
#include "frame_gen.h"
#include "common.h"
#include "frame_gen_policy.h"
#include <windows.h>
#include <stdlib.h>
#include <string.h>

bool g_frame_generation, g_frame_generation_always;
volatile LONG g_frame_generation_pause;  // window message WM_APP+66, for tests
#ifndef DR_FSR3
void frame_gen_device(VkPhysicalDevice pd, VkDevice dev, VkInstance inst, PFN_vkGetInstanceProcAddr gipa, PFN_vkGetDeviceProcAddr gdpa) { g_frame_generation = false; }
void frame_gen_swapchain(const VkSwapchainCreateInfoKHR *ci, VkSwapchainKHR sc, VkExtent2D draw, VkRect2D place, const VkImage *images, uint32_t n) {}
void frame_gen_swapchain_gone(VkSwapchainKHR sc) {}
void frame_gen_record(VkCommandBuffer cb, const frame_gen_scene *s) {}
void frame_gen_submit(VkQueue q, uint32_t n, const VkSubmitInfo *si) {}
void frame_gen_waited(double ms) {}
void frame_gen_hitch(void) {}
frame_gen_did frame_gen_present(VkQueue q, uint32_t family, const VkPresentInfoKHR *pi, VkPresentInfoKHR *mine, VkResult *result) { return FRAME_GEN_NONE; }
bool frame_gen_last(VkImage *made, VkImage *scene, VkExtent2D *size) { return false; }
#else
#include "../fsr3/framegen_vk.h"

void *window_hwnd(void);
enum { SLOTS = 4, ROWS = 16, STEP = 4, LOOK_EVERY = 30 };
static const VkFormat FORMAT = VK_FORMAT_R8G8B8A8_UNORM;
static const VkImageLayout GEN = VK_IMAGE_LAYOUT_GENERAL, FROM = VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, TO = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, SHOWN = VK_IMAGE_LAYOUT_PRESENT_SRC_KHR;

#define FUNCTIONS(X) X(CreateImage) X(DestroyImage) X(GetImageMemoryRequirements) X(BindImageMemory) X(CreateImageView) X(DestroyImageView) X(CreateBuffer) \
    X(DestroyBuffer) X(GetBufferMemoryRequirements) X(BindBufferMemory) X(AllocateMemory) X(FreeMemory) X(MapMemory) X(CreateCommandPool) X(AllocateCommandBuffers) \
    X(BeginCommandBuffer) X(EndCommandBuffer) X(CreateFence) X(WaitForFences) X(ResetFences) X(CreateSemaphore) X(DestroySemaphore) X(QueueSubmit) \
    X(CmdPipelineBarrier) X(CmdBlitImage) X(CmdClearColorImage) X(CmdCopyImageToBuffer) X(AcquireNextImageKHR) X(QueuePresentKHR) X(GetSwapchainImagesKHR)
#define X(n) static PFN_vk##n vk_##n;
FUNCTIONS(X)
#undef X
static struct { VkPhysicalDevice pd; VkDevice dev; VkInstance inst; PFN_vkGetInstanceProcAddr gipa; PFN_vkGetDeviceProcAddr gdpa; VkPhysicalDeviceMemoryProperties mem; } g;

typedef struct { VkSwapchainKHR sc; VkExtent2D draw, window; VkRect2D place; uint32_t n; VkImage game[16], real[16]; VkSemaphore drawn[16]; bool fits; } chain;
static chain g_chains[4];
typedef struct { VkImage image; VkImageView view; VkDeviceMemory memory; } picture;
static struct { framegen *f; picture shown, scene, made; uint32_t w, h, ow, oh; VkBuffer rows; VkDeviceMemory rows_memory; uint8_t *at; } g_size;  // what depends on the size
static struct { VkCommandBuffer cb[2]; VkFence done[2]; bool busy[2]; VkSemaphore got; bool looked; } g_slots[SLOTS];  // two submits: the made picture, the copy of the frame
static VkCommandPool g_pool;

static SRWLOCK g_lock = SRWLOCK_INIT;  // the game may record on another thread than the one that presents
static struct { VkCommandBuffer cb; frame_gen_scene s; } g_recorded[4];
static struct { bool any; VkQueue q; frame_gen_scene s; } g_ready;

static fg_policy g_policy;
static double g_waited, g_same;  // g_same: the part of the picture that is equal with and without the interface
static bool g_history, g_last, g_recording_failed, g_pause;  // g_pause: a new swapchain or size, the time of this frame does not count
static uint32_t g_n, g_frame;
static long g_real, g_made, g_late;  // g_late: with a made picture, and more than three refreshes after the last frame

static double ms_now(void) {
    static LARGE_INTEGER per;
    LARGE_INTEGER t;
    if (!per.QuadPart) QueryPerformanceFrequency(&per);
    QueryPerformanceCounter(&t);
    return (double)t.QuadPart * 1000 / (double)per.QuadPart;
}
static bool fail(const char *why, VkResult r) {
    if (g_frame_generation) LOGW("frame generation: %s (%d); it is not used any more", why, r);
    g_frame_generation = false;
    return false;
}
static void say(const char *s) { LOGW("frame generation: %s", s); }

void frame_gen_device(VkPhysicalDevice pd, VkDevice dev, VkInstance inst, PFN_vkGetInstanceProcAddr gipa, PFN_vkGetDeviceProcAddr gdpa) {
    if (!g_frame_generation) return;
    g.pd = pd; g.dev = dev; g.inst = inst; g.gipa = gipa; g.gdpa = gdpa;
#define X(n) if (!(vk_##n = (PFN_vk##n)gdpa(dev, "vk" #n))) { fail("the driver lacks vk" #n, 0); return; }
    FUNCTIONS(X)
#undef X
    ((PFN_vkGetPhysicalDeviceMemoryProperties)gipa(inst, "vkGetPhysicalDeviceMemoryProperties"))(pd, &g.mem);
}

// ---- what depends on the size ----
static bool memory(VkMemoryRequirements r, VkMemoryPropertyFlags want, VkDeviceMemory *m) {
    for (uint32_t i = 0; i < g.mem.memoryTypeCount; i++) {
        if (!(r.memoryTypeBits >> i & 1) || (g.mem.memoryTypes[i].propertyFlags & want) != want) continue;
        VkMemoryAllocateInfo ai = { VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, NULL, r.size, i };
        return !vk_AllocateMemory(g.dev, &ai, NULL, m);
    }
    return false;
}
static bool make_picture(picture *p, uint32_t w, uint32_t h) {
    VkImageCreateInfo ci = { VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO, .imageType = VK_IMAGE_TYPE_2D, .format = FORMAT, .extent = { w, h, 1 }, .mipLevels = 1, .arrayLayers = 1, .samples = VK_SAMPLE_COUNT_1_BIT,
        .usage = VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT };
    if (vk_CreateImage(g.dev, &ci, NULL, &p->image)) return false;
    VkMemoryRequirements r;
    vk_GetImageMemoryRequirements(g.dev, p->image, &r);
    if (!memory(r, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT, &p->memory) || vk_BindImageMemory(g.dev, p->image, p->memory, 0)) return false;
    VkImageViewCreateInfo vi = { VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO, .image = p->image, .viewType = VK_IMAGE_VIEW_TYPE_2D, .format = FORMAT, .subresourceRange = { VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1 } };
    return !vk_CreateImageView(g.dev, &vi, NULL, &p->view);
}
static void drop_picture(picture *p) {
    vk_DestroyImageView(g.dev, p->view, NULL);
    vk_DestroyImage(g.dev, p->image, NULL);
    vk_FreeMemory(g.dev, p->memory, NULL);
}
static bool finished(int slot) {
    for (int k = 0; k < 2; k++) {
        if (!g_slots[slot].busy[k]) continue;  // also after a submit that failed: nobody would signal its fence
        if (vk_WaitForFences(g.dev, 1, &g_slots[slot].done[k], VK_TRUE, 1000000000)) return false;
        g_slots[slot].busy[k] = false;
    }
    return true;
}
static bool idle(void) {  // the GPU has finished with all of ours
    for (int i = 0; i < SLOTS; i++) if (!finished(i)) return false;
    return true;
}
static VkResult submit(VkQueue q, const VkSubmitInfo *si, int slot, int k) {
    VkResult r = vk_ResetFences(g.dev, 1, &g_slots[slot].done[k]);
    if (!r) r = vk_QueueSubmit(q, 1, si, g_slots[slot].done[k]);
    g_slots[slot].busy[k] = !r;
    return r;
}
static bool sized(const frame_gen_scene *s, uint32_t family) {
    if (g_size.f && g_size.w == s->w && g_size.h == s->h && g_size.ow == s->ow && g_size.oh == s->oh) return true;
    VkResult r;
    if (!g_pool) {
        VkCommandPoolCreateInfo pi = { VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO, NULL, VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT, family };
        VkSemaphoreCreateInfo si = { VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO };
        VkFenceCreateInfo fi = { VK_STRUCTURE_TYPE_FENCE_CREATE_INFO, NULL, VK_FENCE_CREATE_SIGNALED_BIT };
        if ((r = vk_CreateCommandPool(g.dev, &pi, NULL, &g_pool))) return fail("no command pool", r);
        VkCommandBufferAllocateInfo ai = { VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO, NULL, g_pool, VK_COMMAND_BUFFER_LEVEL_PRIMARY, 2 };
        for (int i = 0; i < SLOTS; i++)
            if ((r = vk_AllocateCommandBuffers(g.dev, &ai, g_slots[i].cb)) || (r = vk_CreateFence(g.dev, &fi, NULL, &g_slots[i].done[0])) || (r = vk_CreateFence(g.dev, &fi, NULL, &g_slots[i].done[1])) || (r = vk_CreateSemaphore(g.dev, &si, NULL, &g_slots[i].got))) return fail("its own Vulkan objects could not be made", r);
    }
    if (!idle()) return fail("the GPU does not finish", 0);
    framegen_destroy(g_size.f);
    drop_picture(&g_size.shown); drop_picture(&g_size.scene); drop_picture(&g_size.made);
    vk_DestroyBuffer(g.dev, g_size.rows, NULL);
    vk_FreeMemory(g.dev, g_size.rows_memory, NULL);
    memset(&g_size, 0, sizeof g_size);
    for (int i = 0; i < SLOTS; i++) g_slots[i].looked = false;
    fg_forget(&g_policy);
    g_history = false; g_same = 1; g_pause = true;  // g_same: not known yet, the first rows come four frames later
    VkBufferCreateInfo bi = { VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO, .size = (VkDeviceSize)s->ow * 4 * ROWS * 2 * SLOTS, .usage = VK_BUFFER_USAGE_TRANSFER_DST_BIT };
    VkMemoryRequirements q;
    if ((r = vk_CreateBuffer(g.dev, &bi, NULL, &g_size.rows))) return fail("no buffer", r);
    vk_GetBufferMemoryRequirements(g.dev, g_size.rows, &q);
    const VkMemoryPropertyFlags host = VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
    if ((!memory(q, host | VK_MEMORY_PROPERTY_HOST_CACHED_BIT, &g_size.rows_memory) && !memory(q, host, &g_size.rows_memory)) || vk_BindBufferMemory(g.dev, g_size.rows, g_size.rows_memory, 0) ||
        vk_MapMemory(g.dev, g_size.rows_memory, 0, VK_WHOLE_SIZE, 0, (void **)&g_size.at) || !make_picture(&g_size.shown, s->ow, s->oh) || !make_picture(&g_size.scene, s->ow, s->oh) || !make_picture(&g_size.made, s->ow, s->oh))
        return fail("no memory for its images", 0);
    g_size.f = framegen_create(g.gipa, g.inst, g.pd, g.gdpa, g.dev, s->w, s->h, s->ow, s->oh, FORMAT, SLOTS, say);
    if (!g_size.f) return fail("AMD's part could not be started", 0);
    g_size.w = s->w; g_size.h = s->h; g_size.ow = s->ow; g_size.oh = s->oh;
    LOGI("frame generation: ready, world %ux%u, picture %ux%u, %.0f MB", s->w, s->h, s->ow, s->oh, (double)framegen_memory(g_size.f) / 1e6 + 3.0 * s->ow * s->oh * 4 / 1e6);
    return true;
}

// ---- the swapchain ----
static chain *find(VkSwapchainKHR sc) {
    for (int i = 0; sc && i < 4; i++) if (g_chains[i].sc == sc) return &g_chains[i];
    return NULL;
}
void frame_gen_swapchain(const VkSwapchainCreateInfoKHR *ci, VkSwapchainKHR sc, VkExtent2D draw, VkRect2D place, const VkImage *images, uint32_t n) {
    if (!g_frame_generation) return;
    chain *c = NULL;
    for (int i = 0; i < 4 && !c; i++) if (!g_chains[i].sc) c = &g_chains[i];
    if (!c) return;
    *c = (chain){ .sc = sc, .draw = draw, .window = ci->imageExtent, .place = place, .n = n };
    uint32_t have = 16;
    if (n > 16 || vk_GetSwapchainImagesKHR(g.dev, sc, &have, c->real) || have != n) { c->n = 0; return; }
    memcpy(c->game, images, n * sizeof *images);
    VkSemaphoreCreateInfo si = { VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO };
    bool ok = true;
    for (uint32_t i = 0; i < n; i++) ok = !vk_CreateSemaphore(g.dev, &si, NULL, &c->drawn[i]) && ok;
    bool format = ci->imageFormat == VK_FORMAT_R8G8B8A8_UNORM || ci->imageFormat == VK_FORMAT_B8G8R8A8_UNORM;
    c->fits = ok && n >= 3 && format && ci->presentMode == VK_PRESENT_MODE_FIFO_KHR;
    if (!c->fits) LOGW("frame generation: not with this swapchain (%u images, format %d, present mode %d)", n, ci->imageFormat, ci->presentMode);
    g_history = false; g_pause = true;
}
void frame_gen_swapchain_gone(VkSwapchainKHR sc) {
    chain *c = find(sc);
    if (!c) return;
    idle();
    for (uint32_t i = 0; i < c->n; i++) vk_DestroySemaphore(g.dev, c->drawn[i], NULL);
    memset(c, 0, sizeof *c);
}

// ---- which frame the game presents ----
void frame_gen_record(VkCommandBuffer cb, const frame_gen_scene *s) {
    if (!g_frame_generation) return;
    static uint32_t next;
    AcquireSRWLockExclusive(&g_lock);
    int at = -1;
    for (int i = 0; i < 4; i++) if (g_recorded[i].cb == cb) at = i;
    if (at < 0) at = (int)(next++ % 4);
    g_recorded[at].cb = cb; g_recorded[at].s = *s;
    ReleaseSRWLockExclusive(&g_lock);
}
void frame_gen_submit(VkQueue q, uint32_t n, const VkSubmitInfo *si) {
    if (!g_frame_generation) return;
    AcquireSRWLockExclusive(&g_lock);
    for (uint32_t i = 0; i < n; i++)
        for (uint32_t k = 0; k < si[i].commandBufferCount; k++)
            for (int r = 0; r < 4; r++)
                if (g_recorded[r].cb && g_recorded[r].cb == si[i].pCommandBuffers[k]) { g_ready.any = true; g_ready.q = q; g_ready.s = g_recorded[r].s; g_recorded[r].cb = VK_NULL_HANDLE; }
    ReleaseSRWLockExclusive(&g_lock);
}
void frame_gen_waited(double ms) { g_waited += ms; }
void frame_gen_hitch(void) { g_pause = true; }

static double screen_rate(void) {  // looked at every 2 s: the window may go to another screen
    static double rate, next;
    double now = ms_now();
    if (now < next) return rate;
    next = now + 2000;
    MONITORINFOEXW mi;
    mi.cbSize = sizeof mi;
    DEVMODEW d = { .dmSize = sizeof d };
    HWND h = window_hwnd();
    bool ok = h && GetMonitorInfoW(MonitorFromWindow(h, MONITOR_DEFAULTTONEAREST), (MONITORINFO *)&mi) && EnumDisplaySettingsW(mi.szDevice, ENUM_CURRENT_SETTINGS, &d);
    double was = rate;
    rate = ok ? d.dmDisplayFrequency : 0;
    if (rate != was) LOGI("frame generation: screen of %.0f Hz%s", rate, rate < 119 ? "; it needs 120 or more" : "");
    return rate;
}

// ---- one frame ----
static VkImageMemoryBarrier change(VkImage image, VkImageLayout from, VkImageLayout to) {
    return (VkImageMemoryBarrier){ VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER, NULL, VK_ACCESS_MEMORY_WRITE_BIT, VK_ACCESS_MEMORY_READ_BIT | VK_ACCESS_MEMORY_WRITE_BIT, from, to,
        VK_QUEUE_FAMILY_IGNORED, VK_QUEUE_FAMILY_IGNORED, image, { VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1 } };
}
static void wait(VkCommandBuffer cb, uint32_t n, const VkImageMemoryBarrier *b) {
    VkMemoryBarrier m = { VK_STRUCTURE_TYPE_MEMORY_BARRIER, NULL, VK_ACCESS_MEMORY_WRITE_BIT, VK_ACCESS_MEMORY_READ_BIT | VK_ACCESS_MEMORY_WRITE_BIT | VK_ACCESS_HOST_READ_BIT };
    vk_CmdPipelineBarrier(cb, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT | VK_PIPELINE_STAGE_HOST_BIT, 0, 1, &m, 0, NULL, n, b);
}
static void blit(VkCommandBuffer cb, VkImage a, VkImageLayout al, VkImage b, VkImageLayout bl, uint32_t w, uint32_t h, VkRect2D to, VkFilter filter) {
    VkImageBlit r = { .srcSubresource = { VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1 }, .dstSubresource = { VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1 } };
    r.srcOffsets[1] = (VkOffset3D){ (int32_t)w, (int32_t)h, 1 };
    r.dstOffsets[0] = (VkOffset3D){ to.offset.x, to.offset.y, 0 };
    r.dstOffsets[1] = (VkOffset3D){ to.offset.x + (int32_t)to.extent.width, to.offset.y + (int32_t)to.extent.height, 1 };
    vk_CmdBlitImage(cb, a, al, b, bl, 1, &r, filter);
}
// Rows of the picture with and without the interface: where they differ everywhere (a menu, a loading screen, other colours), a made picture is of no use
static void look(int slot) {
    if (!g_slots[slot].looked) return;
    g_slots[slot].looked = false;
    size_t row = (size_t)g_size.ow * 4, part = row * ROWS;
    const uint8_t *a = g_size.at + part * 2 * (size_t)slot, *b = a + part;
    long n = 0, same = 0;
    for (size_t i = 0; i + 4 <= part; i += 4 * STEP, n++) same += abs(a[i] - b[i]) <= 4 && abs(a[i + 1] - b[i + 1]) <= 4 && abs(a[i + 2] - b[i + 2]) <= 4;
    double now = n ? (double)same / (double)n : 0;
    g_same = now;
}
// A picture of ours into an image of the swapchain, where it belongs in the window
static void show(VkCommandBuffer cb, const chain *c, VkImage picture, uint32_t to) {
    VkImageMemoryBarrier b = change(c->real[to], VK_IMAGE_LAYOUT_UNDEFINED, TO);
    wait(cb, 1, &b);
    if (c->place.extent.width != c->window.width || c->place.extent.height != c->window.height) {
        VkClearColorValue black = { { 0, 0, 0, 1 } };
        vk_CmdClearColorImage(cb, c->real[to], TO, &black, 1, &b.subresourceRange);
        wait(cb, 0, NULL);
    }
    blit(cb, picture, GEN, c->real[to], TO, g_size.ow, g_size.oh, c->place, VK_FILTER_LINEAR);
    b = change(c->real[to], TO, SHOWN);
    wait(cb, 1, &b);
}
static VkResult record_copy(VkCommandBuffer cb, const chain *c, uint32_t to) {
    VkCommandBufferBeginInfo bi = { VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO, NULL, VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT, NULL };
    VkResult r = vk_BeginCommandBuffer(cb, &bi);
    if (r) return r;
    show(cb, c, g_size.shown.image, to);
    return vk_EndCommandBuffer(cb);
}
// two: the made picture takes the place of the frame in image i
static VkResult record(VkCommandBuffer cb, int slot, const chain *c, uint32_t i, const frame_gen_scene *s, bool run, bool reset, bool two) {
    VkCommandBufferBeginInfo bi = { VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO, NULL, VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT, NULL };
    VkResult r = vk_BeginCommandBuffer(cb, &bi);
    if (r) return r;
    const VkRect2D all = { { 0, 0 }, { s->ow, s->oh } };
    VkImageMemoryBarrier b[4] = { change(c->game[i], SHOWN, FROM), change(g_size.shown.image, VK_IMAGE_LAYOUT_UNDEFINED, GEN), change(g_size.scene.image, VK_IMAGE_LAYOUT_UNDEFINED, GEN), change(g_size.made.image, VK_IMAGE_LAYOUT_UNDEFINED, GEN) };
    wait(cb, 4, b);
    blit(cb, c->game[i], FROM, g_size.shown.image, GEN, s->ow, s->oh, all, VK_FILTER_NEAREST);
    blit(cb, s->scene, GEN, g_size.scene.image, GEN, s->ow, s->oh, all, VK_FILTER_NEAREST);  // turns its format into ours
    b[0] = change(c->game[i], FROM, SHOWN);
    wait(cb, 1, b);
    VkBufferImageCopy rows[2][ROWS];
    VkDeviceSize row = (VkDeviceSize)s->ow * 4, at = row * ROWS * 2 * (VkDeviceSize)slot;
    for (uint32_t k = 0; k < ROWS * 2; k++)
        rows[k / ROWS][k % ROWS] = (VkBufferImageCopy){ .bufferOffset = at + row * k, .imageSubresource = { VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1 }, .imageOffset = { 0, (int32_t)((2 * (k % ROWS) + 1) * s->oh / (2 * ROWS)), 0 }, .imageExtent = { s->ow, 1, 1 } };
    vk_CmdCopyImageToBuffer(cb, g_size.shown.image, GEN, g_size.rows, ROWS, rows[0]);
    vk_CmdCopyImageToBuffer(cb, g_size.scene.image, GEN, g_size.rows, ROWS, rows[1]);
    if (run) {
        framegen_frame f = { .shown = { g_size.shown.image, g_size.shown.view, GEN }, .scene = { g_size.scene.image, g_size.scene.view, GEN }, .depth = { VK_NULL_HANDLE, s->depth, GEN }, .motion = { VK_NULL_HANDLE, s->vectors, GEN },
            .output = { g_size.made.image, g_size.made.view, GEN }, .jitter_x = s->jitter_x, .jitter_y = s->jitter_y, .motion_x = (float)s->w, .motion_y = (float)s->h,
            .near_plane = s->near_plane, .far_plane = s->far_plane, .fov_y = s->fov_y, .frame_ms = s->ms, .reset = reset };
        wait(cb, 0, NULL);
        g_recording_failed = !framegen_record(g_size.f, cb, &f);
    }
    if (two) show(cb, c, g_recording_failed ? g_size.shown.image : g_size.made.image, i);
    else wait(cb, 0, NULL);
    return vk_EndCommandBuffer(cb);
}
static void told(fg_change c, double screen) {
    static const char *const why[] = { "", "", "the game makes too few frames", "the game fills the screen by itself", "a menu, a load or no data from the upscaler", "the screen is too slow" };
    if (c == FG_START) LOGI("frame generation: on, the game made %.0f frames a second, screen %.0f Hz, %.0f %% of the picture without interface", g_policy.fps, screen, g_same * 100);
    else if (c != FG_KEEP) LOGI("frame generation: off at %.0f frames a second: %s", g_policy.fps, why[c]);
}
static void count(double now) {
    static double from;
    static long real, made, late;
    if (!from) from = now;
    if (now - from < 10000) return;
    if (g_made > made) LOGI("frame generation: %.1f frames of the game a second, %.1f shown, %ld of %ld late", (double)(g_real - real) * 1000 / (now - from), (double)(g_real - real + g_made - made) * 1000 / (now - from), g_late - late, g_made - made);
    from = now; real = g_real; made = g_made; late = g_late;
}

frame_gen_did frame_gen_present(VkQueue q, uint32_t family, const VkPresentInfoKHR *pi, VkPresentInfoKHR *mine, VkResult *result) {
    g_last = false;
    if (!g_frame_generation) return FRAME_GEN_NONE;
    AcquireSRWLockExclusive(&g_lock);
    bool any = g_ready.any && g_ready.q == q;
    frame_gen_scene s = g_ready.s;
    static bool queue_told;
    if (g_ready.any && !any && !queue_told) { queue_told = true; LOGW("frame generation: not possible, the game draws and presents on different queues"); }
    g_ready.any = false;
    ReleaseSRWLockExclusive(&g_lock);
    chain *c = pi->swapchainCount == 1 ? find(pi->pSwapchains[0]) : NULL;
    bool usable = any && !g_frame_generation_pause && c && c->fits && pi->pImageIndices[0] < c->n && pi->waitSemaphoreCount <= 8 && s.ow == c->draw.width && s.oh == c->draw.height;
    double now = ms_now(), waited = g_waited, screen = screen_rate();
    g_waited = 0;
    g_real++;
    count(now);
    if (g_pause) { g_pause = false; fg_again(&g_policy, now); }
    fg_change ch = fg_step(&g_policy, now, waited, screen, usable && g_same >= (g_policy.on ? 0.4 : 0.6), g_frame_generation_always);
    told(ch, screen);
    bool run = g_policy.on && usable, first = usable && !g_size.f;
    if (!usable || (!run && !first && g_frame++ % LOOK_EVERY)) { g_history = false; return FRAME_GEN_NONE; }  // off: only a look now and then
    if (!sized(&s, family)) return FRAME_GEN_NONE;

    int slot = (int)(g_n++ % SLOTS);
    VkResult r;
    if (!finished(slot)) { fail("the GPU does not finish", 0); return FRAME_GEN_NONE; }
    look(slot);
    const bool reset = s.cut || !g_history, two = run && !reset;
    const uint32_t i = pi->pImageIndices[0];
    g_recording_failed = false;
    if ((r = record(g_slots[slot].cb[0], slot, c, i, &s, run, reset, two))) { fail("its commands could not be recorded", r); return FRAME_GEN_NONE; }
    VkPipelineStageFlags at[8];
    for (int k = 0; k < 8; k++) at[k] = VK_PIPELINE_STAGE_ALL_COMMANDS_BIT;
    VkSubmitInfo si = { VK_STRUCTURE_TYPE_SUBMIT_INFO, NULL, pi->waitSemaphoreCount, pi->pWaitSemaphores, at, 1, &g_slots[slot].cb[0], 1, &c->drawn[i] };
    if ((r = submit(q, &si, slot, 0))) { fail("its commands could not be submitted", r); return FRAME_GEN_NONE; }  // the semaphores are still the game's
    g_slots[slot].looked = true;
    g_history = run && !g_recording_failed;
    if (g_recording_failed) fail("AMD's part reported an error", 0);
    *mine = *pi;
    mine->waitSemaphoreCount = 1;
    mine->pWaitSemaphores = &c->drawn[i];
    if (!two) return FRAME_GEN_WAIT;

    // From here on the frame of the game is only in our copy
    double t = ms_now();
    *result = vk_QueuePresentKHR(q, mine);
    uint32_t j = 0;
    if (*result >= 0) {
        g_last = true;
        r = vk_AcquireNextImageKHR(g.dev, c->sc, 200000000, g_slots[slot].got, VK_NULL_HANDLE, &j);
        if (r < 0) *result = r;  // the game makes a new swapchain, as when its own present says so
    }
    g_waited += ms_now() - t;
    if (*result < 0) return FRAME_GEN_DONE;
    if (r != VK_SUCCESS && r != VK_SUBOPTIMAL_KHR) return FRAME_GEN_DONE;  // no image in 0.2 s: this frame is not shown
    if ((r = record_copy(g_slots[slot].cb[1], c, j))) { fail("the copy could not be recorded", r); *result = VK_ERROR_OUT_OF_DATE_KHR; return FRAME_GEN_DONE; }
    VkSubmitInfo copy = { VK_STRUCTURE_TYPE_SUBMIT_INFO, NULL, 1, &g_slots[slot].got, at, 1, &g_slots[slot].cb[1], 1, &c->drawn[j] };
    if ((r = submit(q, &copy, slot, 1))) { fail("the copy could not be submitted", r); *result = VK_ERROR_OUT_OF_DATE_KHR; return FRAME_GEN_DONE; }  // a new swapchain frees the image
    VkPresentInfoKHR p = { VK_STRUCTURE_TYPE_PRESENT_INFO_KHR, NULL, 1, &c->drawn[j], 1, &c->sc, &j, NULL };
    t = ms_now();
    *result = vk_QueuePresentKHR(q, &p);
    g_waited += ms_now() - t;
    g_made++;
    static double before;
    t = ms_now();
    if (screen > 0 && t - before > 3000 / screen + 1 && t - before < 1000) g_late++;
    before = t;
    return FRAME_GEN_DONE;
}
bool frame_gen_last(VkImage *made, VkImage *scene, VkExtent2D *size) {
    if (!g_last) return false;
    *made = g_size.made.image; *scene = g_size.scene.image;
    *size = (VkExtent2D){ g_size.ow, g_size.oh };
    return true;
}
#endif
