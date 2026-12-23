// libvulkan.so for the game, on top of the Windows Vulkan loader (vulkan-1.dll).
//
// - Every function pointer handed to the game is a small generated stub that converts the SysV call
//   into a Microsoft x64 call (asm_sysv.S: vk_bridge_int / vk_bridge_float).
// - Android specifics are translated: VK_KHR_android_surface becomes VK_KHR_win32_surface on our
//   HWND; extensions and layers the PC driver lacks are dropped (and logged) instead of failing.
// - Callbacks the driver calls into the game (debug messengers) go through the reverse bridge.
#define VK_NO_PROTOTYPES
#define VK_USE_PLATFORM_WIN32_KHR
#include <windows.h>
#include <vulkan/vulkan.h>
#include "common.h"
#include <stdio.h>
#include <stdlib.h>

extern void vk_bridge_int(void), vk_bridge_float(void), vk_bridge_rev(void);
void *vk_astc_hook(const char *name, void *fn);  // vk_astc.c: ASTC textures on GPUs without ASTC
void vk_astc_device(VkPhysicalDevice pd, VkDevice dev, VkInstance inst, PFN_vkGetInstanceProcAddr gipa, PFN_vkGetDeviceProcAddr gdpa);
void *window_hwnd(void);
void window_size(int *w, int *h);

static HMODULE g_vk;
static VkInstance g_vk_last_instance;  // for instance-level lookups made from device creation
static VkDevice g_dev;                 // last created device (frame capture, present)
static VkPhysicalDevice g_pd;
static PFN_vkGetInstanceProcAddr p_gipa;
static PFN_vkGetDeviceProcAddr p_gdpa;

// ---- generated stubs: mov rax, target ; mov r11, bridge ; jmp r11 ----
static uint8_t *g_pool;
static size_t g_pool_used;
#define POOL_SIZE (1 << 20)
typedef struct { void *target, *bridge, *stub; char name[64]; volatile long calls; } stub_ent;
static stub_ent g_stubs[8192];
static int g_nstubs;
static SRWLOCK g_stub_lock = SRWLOCK_INIT;

unsigned char g_vk_trace;  // --trace-vk (read by asm_sysv.S)
bool g_vk_keep_layers;     // --vk-layers
static void *make_stub_named(void *target, void *bridge, const char *name);
static void *make_stub(void *target, void *bridge) { return make_stub_named(target, bridge, "callback"); }
// Called from the bridge when tracing: logs the first calls of each function (and then powers of two).
void vk_trace(void *target, uintptr_t caller) {
    stub_ent *e = NULL;
    for (int i = 0; i < g_nstubs; i++) if (g_stubs[i].target == target) { e = &g_stubs[i]; break; }
    long n = e ? InterlockedIncrement(&e->calls) : 0;
    if (!e || n <= 3 || !(n & (n - 1))) {
        uintptr_t base = 0;
        struct elf_lib *l = elf_find_by_addr(caller);
        if (l) base = elf_base(l);
        log_msg(LOG_INFO, "vk", "%s #%ld (from +%#llx)", e ? e->name : "?", n, (unsigned long long)(caller - base));
    }
}
void vk_trace_ret(void *target, uint64_t ret) {
    stub_ent *e = NULL;
    for (int i = 0; i < g_nstubs; i++) if (g_stubs[i].target == target) { e = &g_stubs[i]; break; }
    long n = e ? e->calls : 0;
    if (!e || n <= 3 || !(n & (n - 1))) log_msg(LOG_INFO, "vk", "  <- %s = %lld", e ? e->name : "?", (long long)(int32_t)ret);
}
static void *make_stub_named(void *target, void *bridge, const char *name) {
    if (!target) return NULL;
    AcquireSRWLockExclusive(&g_stub_lock);
    for (int i = 0; i < g_nstubs; i++)
        if (g_stubs[i].target == target && g_stubs[i].bridge == bridge) {
            void *s = g_stubs[i].stub;
            ReleaseSRWLockExclusive(&g_stub_lock);
            return s;
        }
    if (!g_pool) g_pool = VirtualAlloc(NULL, POOL_SIZE, MEM_RESERVE | MEM_COMMIT, PAGE_EXECUTE_READWRITE);
    uint8_t *p = NULL;
    if (g_pool && g_pool_used + 32 <= POOL_SIZE && g_nstubs < 8192) {
        p = g_pool + g_pool_used;
        g_pool_used += 32;
        p[0] = 0x48; p[1] = 0xB8; memcpy(p + 2, &target, 8);    // mov rax, imm64
        p[10] = 0x49; p[11] = 0xBB; memcpy(p + 12, &bridge, 8); // mov r11, imm64
        p[20] = 0x41; p[21] = 0xFF; p[22] = 0xE3;               // jmp r11
        FlushInstructionCache(GetCurrentProcess(), p, 32);
        g_stubs[g_nstubs] = (stub_ent){ target, bridge, p };
        snprintf(g_stubs[g_nstubs].name, sizeof g_stubs[g_nstubs].name, "%s", name);
        g_nstubs++;
    }
    ReleaseSRWLockExclusive(&g_stub_lock);
    if (!p) LOGE("vulkan: stub pool exhausted");
    return p;
}
static bool float_args(const char *name) {
    return !strcmp(name, "vkCmdSetLineWidth") || !strcmp(name, "vkCmdSetDepthBias") || !strcmp(name, "vkCmdSetDepthBounds");
}
static void *wrap(const char *name, PFN_vkVoidFunction f) {
    void *hook = f ? vk_astc_hook(name, (void *)f) : NULL;
    if (hook) return hook;
    return make_stub_named((void *)f, float_args(name) ? (void *)vk_bridge_float : (void *)vk_bridge_int, name);
}
static void *wrap_callback(void *sysv_fn) {
    if (!sysv_fn) return NULL;
    if (g_pool && (uint8_t *)sysv_fn >= g_pool && (uint8_t *)sysv_fn < g_pool + POOL_SIZE) return sysv_fn;  // already wrapped
    return make_stub(sysv_fn, (void *)vk_bridge_rev);
}

// ---- helpers ----
static bool has_name(const char *const *list, uint32_t n, const char *name) {
    for (uint32_t i = 0; i < n; i++) if (!strcmp(list[i], name)) return true;
    return false;
}
static void wrap_debug_chain(const void *pnext) {
    for (VkBaseOutStructure *s = (VkBaseOutStructure *)pnext; s; s = s->pNext) {
        if (s->sType == VK_STRUCTURE_TYPE_DEBUG_UTILS_MESSENGER_CREATE_INFO_EXT) {
            VkDebugUtilsMessengerCreateInfoEXT *d = (void *)s;
            d->pfnUserCallback = (PFN_vkDebugUtilsMessengerCallbackEXT)wrap_callback((void *)d->pfnUserCallback);
        } else if (s->sType == VK_STRUCTURE_TYPE_DEBUG_REPORT_CALLBACK_CREATE_INFO_EXT) {
            VkDebugReportCallbackCreateInfoEXT *d = (void *)s;
            d->pfnCallback = (PFN_vkDebugReportCallbackEXT)wrap_callback((void *)d->pfnCallback);
        }
    }
}
static void check_allocator(const char *fn, const VkAllocationCallbacks *a) {
    if (a) LOGW("vulkan: %s called with custom allocation callbacks (ignored: passing NULL)", fn);
}

// ---- Android-facing replacements (SysV: called directly by game code) ----
static SYSV VkResult vk_EnumerateInstanceExtensionProperties(const char *layer, uint32_t *count, VkExtensionProperties *props) {
    PFN_vkEnumerateInstanceExtensionProperties real = (void *)p_gipa(NULL, "vkEnumerateInstanceExtensionProperties");
    VkResult r = real(layer, count, props);
    if (props && !layer)
        for (uint32_t i = 0; i < *count; i++)
            if (!strcmp(props[i].extensionName, VK_KHR_WIN32_SURFACE_EXTENSION_NAME))
                snprintf(props[i].extensionName, sizeof props[i].extensionName, "VK_KHR_android_surface");
    return r;
}

static SYSV VkResult vk_CreateInstance(const VkInstanceCreateInfo *ci, const VkAllocationCallbacks *alloc, VkInstance *out) {
    PFN_vkCreateInstance real = (void *)p_gipa(NULL, "vkCreateInstance");
    PFN_vkEnumerateInstanceExtensionProperties enum_ext = (void *)p_gipa(NULL, "vkEnumerateInstanceExtensionProperties");
    PFN_vkEnumerateInstanceLayerProperties enum_lay = (void *)p_gipa(NULL, "vkEnumerateInstanceLayerProperties");
    check_allocator("vkCreateInstance", alloc);
    uint32_t n = 0;
    enum_ext(NULL, &n, NULL);
    VkExtensionProperties *have = calloc(n ? n : 1, sizeof *have);
    enum_ext(NULL, &n, have);
    const char *exts[64];
    uint32_t ne = 0;
    for (uint32_t i = 0; i < ci->enabledExtensionCount && ne < 62; i++) {
        const char *e = ci->ppEnabledExtensionNames[i];
        if (!strcmp(e, "VK_KHR_android_surface")) e = VK_KHR_WIN32_SURFACE_EXTENSION_NAME;
        bool ok = false;
        for (uint32_t k = 0; k < n; k++) if (!strcmp(have[k].extensionName, e)) ok = true;
        if (ok) exts[ne++] = e;
        else LOGW("vulkan: instance extension %s not available on this PC, dropped", e);
    }
    free(have);
    uint32_t nl = 0;
    enum_lay(&nl, NULL);
    VkLayerProperties *lay = calloc(nl ? nl : 1, sizeof *lay);
    enum_lay(&nl, lay);
    const char *layers[16];
    uint32_t nly = 0;
    for (uint32_t i = 0; i < ci->enabledLayerCount && nly < 16; i++) {
        bool ok = false;
        for (uint32_t k = 0; k < nl; k++) if (!strcmp(lay[k].layerName, ci->ppEnabledLayerNames[i])) ok = true;
        if (ok) layers[nly++] = ci->ppEnabledLayerNames[i];
        else LOGW("vulkan: layer %s not available, dropped", ci->ppEnabledLayerNames[i]);
    }
    free(lay);
    wrap_debug_chain(ci->pNext);
    VkInstanceCreateInfo c = *ci;
    c.enabledExtensionCount = ne; c.ppEnabledExtensionNames = exts;
    c.enabledLayerCount = nly; c.ppEnabledLayerNames = layers;
    const VkApplicationInfo *ai = ci->pApplicationInfo;
    LOGI("vulkan: vkCreateInstance(app \"%s\", engine \"%s\", api %u.%u, %u extensions, %u layers)",
         ai && ai->pApplicationName ? ai->pApplicationName : "", ai && ai->pEngineName ? ai->pEngineName : "",
         ai ? VK_API_VERSION_MAJOR(ai->apiVersion) : 1, ai ? VK_API_VERSION_MINOR(ai->apiVersion) : 0, ne, nly);
    for (uint32_t i = 0; i < ne; i++) LOGD("vulkan:   instance extension %s", exts[i]);
    VkResult r = real(&c, NULL, out);
    void crash_install(void);
    crash_install();
    LOGI("vulkan: vkCreateInstance = %d", r);
    return r;
}

static void reset_device_state(void);
static SYSV VkResult vk_CreateDevice(VkPhysicalDevice pd, const VkDeviceCreateInfo *ci, const VkAllocationCallbacks *alloc, VkDevice *out) {
    VkInstance inst = g_vk_last_instance;
    PFN_vkCreateDevice real = (void *)p_gipa(inst, "vkCreateDevice");
    PFN_vkEnumerateDeviceExtensionProperties enum_ext = (void *)p_gipa(inst, "vkEnumerateDeviceExtensionProperties");
    PFN_vkGetPhysicalDeviceProperties props = (void *)p_gipa(inst, "vkGetPhysicalDeviceProperties");
    check_allocator("vkCreateDevice", alloc);
    uint32_t n = 0;
    enum_ext(pd, NULL, &n, NULL);
    VkExtensionProperties *have = calloc(n ? n : 1, sizeof *have);
    enum_ext(pd, NULL, &n, have);
    const char **exts = calloc(ci->enabledExtensionCount + 1, sizeof *exts);
    uint32_t ne = 0;
    for (uint32_t i = 0; i < ci->enabledExtensionCount; i++) {
        const char *e = ci->ppEnabledExtensionNames[i];
        bool ok = false;
        for (uint32_t k = 0; k < n; k++) if (!strcmp(have[k].extensionName, e)) ok = true;
        if (ok) exts[ne++] = e;
        else LOGW("vulkan: device extension %s not available on this GPU, dropped", e);
    }
    free(have);
    VkPhysicalDeviceProperties p;
    props(pd, &p);
    VkDeviceCreateInfo c = *ci;
    c.enabledExtensionCount = ne; c.ppEnabledExtensionNames = exts;
    c.enabledLayerCount = 0; c.ppEnabledLayerNames = NULL;
    VkResult r = real(pd, &c, NULL, out);
    if (r == VK_SUCCESS) {
        g_pd = pd; g_dev = *out;
        reset_device_state();
        vk_astc_device(pd, *out, inst, p_gipa, p_gdpa);
    }
    // Drivers and implicit layers may install their own first-chance exception handlers; put ours
    // back in front so crashes in game code are still reported.
    void crash_install(void);
    crash_install();
    LOGI("vulkan: vkCreateDevice on \"%s\" with %u extensions = %d", p.deviceName, ne, r);
    for (uint32_t i = 0; i < ne; i++) LOGD("vulkan:   device extension %s", exts[i]);
    free(exts);
    return r;
}

typedef struct { VkStructureType sType; const void *pNext; VkFlags flags; void *window; } android_surface_ci;
static SYSV VkResult vk_CreateAndroidSurfaceKHR(VkInstance inst, const android_surface_ci *ci, const VkAllocationCallbacks *alloc, VkSurfaceKHR *out) {
    PFN_vkCreateWin32SurfaceKHR real = (void *)p_gipa(inst, "vkCreateWin32SurfaceKHR");
    if (!real || !window_hwnd()) { LOGE("vulkan: no Win32 surface support or no window"); return VK_ERROR_INITIALIZATION_FAILED; }
    VkWin32SurfaceCreateInfoKHR w = { VK_STRUCTURE_TYPE_WIN32_SURFACE_CREATE_INFO_KHR };
    w.hinstance = GetModuleHandleW(NULL);
    w.hwnd = window_hwnd();
    VkResult r = real(inst, &w, NULL, out);
    LOGI("vulkan: vkCreateAndroidSurfaceKHR(window %p) -> Win32 surface on HWND %p = %d", ci ? ci->window : NULL, w.hwnd, r);
    return r;
}

static SYSV VkResult vk_CreateDebugUtilsMessengerEXT(VkInstance inst, VkDebugUtilsMessengerCreateInfoEXT *ci, const VkAllocationCallbacks *a, VkDebugUtilsMessengerEXT *out) {
    PFN_vkCreateDebugUtilsMessengerEXT real = (void *)p_gipa(inst, "vkCreateDebugUtilsMessengerEXT");
    if (!real) return VK_ERROR_EXTENSION_NOT_PRESENT;
    VkDebugUtilsMessengerCreateInfoEXT c = *ci;
    c.pfnUserCallback = (PFN_vkDebugUtilsMessengerCallbackEXT)wrap_callback((void *)ci->pfnUserCallback);
    return real(inst, &c, NULL, out);
}
static SYSV VkResult vk_CreateDebugReportCallbackEXT(VkInstance inst, VkDebugReportCallbackCreateInfoEXT *ci, const VkAllocationCallbacks *a, VkDebugReportCallbackEXT *out) {
    PFN_vkCreateDebugReportCallbackEXT real = (void *)p_gipa(inst, "vkCreateDebugReportCallbackEXT");
    if (!real) return VK_ERROR_EXTENSION_NOT_PRESENT;
    VkDebugReportCallbackCreateInfoEXT c = *ci;
    c.pfnCallback = (PFN_vkDebugReportCallbackEXT)wrap_callback((void *)ci->pfnCallback);
    return real(inst, &c, NULL, out);
}

static SYSV VkResult vk_CreateInstance_track(const VkInstanceCreateInfo *ci, const VkAllocationCallbacks *a, VkInstance *out) {
    VkResult r = vk_CreateInstance(ci, a, out);
    if (r == VK_SUCCESS) g_vk_last_instance = *out;
    return r;
}


// ---- frame capture (--capture-frame N): copies swapchain image N to <data_root>\frame_N.bmp ----
int g_vk_capture_frame;  // 0 = off
// --capture-at SEC (repeatable): capture the first frame presented after SEC seconds of run time.
double g_vk_capture_at[8];
int g_vk_capture_at_n;
volatile LONG g_vk_capture_now;  // set by the window message WM_APP+64 (tests): capture the next frame
static struct { VkQueue q; uint32_t family; } g_queues[16];
static int g_nqueues;
static struct { VkSwapchainKHR sc; VkFormat fmt; VkExtent2D ext; uint32_t n; VkImage img[16]; } g_sc;
static volatile long g_presents;
static void reset_device_state(void) { g_nqueues = 0; memset(&g_sc, 0, sizeof g_sc); }

static bool swapchain_size_changed(VkSwapchainKHR sc) {
    if (!sc || sc != g_sc.sc) return false;
    int w, h;
    window_size(&w, &h);
    return w > 0 && h > 0 && ((uint32_t)w != g_sc.ext.width || (uint32_t)h != g_sc.ext.height);
}

#define DEV_FN(name) PFN_##name name = (PFN_##name)p_gdpa(g_dev, #name)

static SYSV void vk_GetDeviceQueue(VkDevice dev, uint32_t family, uint32_t index, VkQueue *q) {
    PFN_vkGetDeviceQueue real = (PFN_vkGetDeviceQueue)p_gdpa(dev, "vkGetDeviceQueue");
    real(dev, family, index, q);
    if (g_nqueues < 16) { g_queues[g_nqueues].q = *q; g_queues[g_nqueues].family = family; g_nqueues++; }
}
static SYSV VkResult vk_CreateSwapchainKHR(VkDevice dev, const VkSwapchainCreateInfoKHR *ci, const VkAllocationCallbacks *a, VkSwapchainKHR *out) {
    PFN_vkCreateSwapchainKHR real = (PFN_vkCreateSwapchainKHR)p_gdpa(dev, "vkCreateSwapchainKHR");
    VkSwapchainCreateInfoKHR c = *ci;
    int ww, wh;
    window_size(&ww, &wh);
    if (ww > 0 && wh > 0 && c.imageExtent.width != UINT32_MAX) {
        c.imageExtent.width = (uint32_t)ww;
        c.imageExtent.height = (uint32_t)wh;
    }
    c.imageUsage |= VK_IMAGE_USAGE_TRANSFER_SRC_BIT;  // for frame capture
    // Android pre-rotation / inherited alpha have no meaning on a desktop window
    c.preTransform = VK_SURFACE_TRANSFORM_IDENTITY_BIT_KHR;
    if (c.compositeAlpha != VK_COMPOSITE_ALPHA_OPAQUE_BIT_KHR) c.compositeAlpha = VK_COMPOSITE_ALPHA_OPAQUE_BIT_KHR;
    VkResult r = real(dev, &c, NULL, out);
    LOGI("vulkan: vkCreateSwapchainKHR %ux%u format %d, %u images, present mode %d = %d", c.imageExtent.width, c.imageExtent.height,
         c.imageFormat, c.minImageCount, c.presentMode, r);
    if (r == VK_SUCCESS) {
        g_dev = dev;
        memset(&g_sc, 0, sizeof g_sc);
        g_sc.sc = *out; g_sc.fmt = c.imageFormat; g_sc.ext = c.imageExtent;
        PFN_vkGetSwapchainImagesKHR gi = (PFN_vkGetSwapchainImagesKHR)p_gdpa(dev, "vkGetSwapchainImagesKHR");
        uint32_t count = 16;
        if (gi && gi(dev, *out, &count, g_sc.img) >= 0) g_sc.n = count <= 16 ? count : 16;
    }
    return r;
}
static SYSV void vk_DestroySwapchainKHR(VkDevice dev, VkSwapchainKHR sc, const VkAllocationCallbacks *a) {
    if (sc && sc == g_sc.sc) memset(&g_sc, 0, sizeof g_sc);
    PFN_vkDestroySwapchainKHR real = (PFN_vkDestroySwapchainKHR)p_gdpa(dev, "vkDestroySwapchainKHR");
    if (real) real(dev, sc, NULL);
}
static SYSV VkResult vk_AcquireNextImageKHR(VkDevice dev, VkSwapchainKHR sc, uint64_t timeout,
                                            VkSemaphore semaphore, VkFence fence, uint32_t *index) {
    if (swapchain_size_changed(sc)) return VK_ERROR_OUT_OF_DATE_KHR;
    PFN_vkAcquireNextImageKHR real = (PFN_vkAcquireNextImageKHR)p_gdpa(dev, "vkAcquireNextImageKHR");
    return real(dev, sc, timeout, semaphore, fence, index);
}
static uint32_t find_mem(VkPhysicalDevice pd, uint32_t bits, VkMemoryPropertyFlags want) {
    PFN_vkGetPhysicalDeviceMemoryProperties gm = (void *)p_gipa(g_vk_last_instance, "vkGetPhysicalDeviceMemoryProperties");
    if (!gm) return UINT32_MAX;
    VkPhysicalDeviceMemoryProperties mp;
    gm(pd, &mp);
    for (uint32_t i = 0; i < mp.memoryTypeCount; i++)
        if ((bits & (1u << i)) && (mp.memoryTypes[i].propertyFlags & want) == want) return i;
    return UINT32_MAX;
}
static void capture(VkQueue q, uint32_t image_index, int frame) {
    uint32_t w = g_sc.ext.width, h = g_sc.ext.height;
    if (!g_dev || image_index >= g_sc.n || !w || !h) return;
    uint32_t family = 0;
    for (int i = 0; i < g_nqueues; i++) if (g_queues[i].q == q) family = g_queues[i].family;
    DEV_FN(vkQueueWaitIdle); DEV_FN(vkCreateBuffer); DEV_FN(vkGetBufferMemoryRequirements); DEV_FN(vkAllocateMemory);
    DEV_FN(vkBindBufferMemory); DEV_FN(vkCreateCommandPool); DEV_FN(vkAllocateCommandBuffers); DEV_FN(vkBeginCommandBuffer);
    DEV_FN(vkCmdPipelineBarrier); DEV_FN(vkCmdCopyImageToBuffer); DEV_FN(vkEndCommandBuffer); DEV_FN(vkQueueSubmit);
    DEV_FN(vkMapMemory); DEV_FN(vkUnmapMemory); DEV_FN(vkDestroyCommandPool); DEV_FN(vkDestroyBuffer); DEV_FN(vkFreeMemory);
    VkBuffer buf = VK_NULL_HANDLE;
    VkDeviceMemory mem = VK_NULL_HANDLE;
    VkCommandPool pool = VK_NULL_HANDLE;
    uint8_t *px = NULL;
    VkBufferCreateInfo bi = { VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO };
    bi.size = (VkDeviceSize)w * h * 4;
    bi.usage = VK_BUFFER_USAGE_TRANSFER_DST_BIT;
    if (vkCreateBuffer(g_dev, &bi, NULL, &buf) != VK_SUCCESS) return;
    VkMemoryRequirements mr;
    vkGetBufferMemoryRequirements(g_dev, buf, &mr);
    uint32_t mem_type = find_mem(g_pd, mr.memoryTypeBits, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT);
    if (mem_type == UINT32_MAX) goto cleanup;
    VkMemoryAllocateInfo ai = { VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO };
    ai.allocationSize = mr.size;
    ai.memoryTypeIndex = mem_type;
    if (vkAllocateMemory(g_dev, &ai, NULL, &mem) != VK_SUCCESS) goto cleanup;
    if (vkBindBufferMemory(g_dev, buf, mem, 0) != VK_SUCCESS) goto cleanup;
    VkCommandPoolCreateInfo pci = { VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO };
    pci.queueFamilyIndex = family;
    if (vkCreateCommandPool(g_dev, &pci, NULL, &pool) != VK_SUCCESS) goto cleanup;
    VkCommandBufferAllocateInfo cai = { VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO };
    cai.commandPool = pool; cai.level = VK_COMMAND_BUFFER_LEVEL_PRIMARY; cai.commandBufferCount = 1;
    VkCommandBuffer cb = VK_NULL_HANDLE;
    if (vkAllocateCommandBuffers(g_dev, &cai, &cb) != VK_SUCCESS) goto cleanup;
    VkCommandBufferBeginInfo cbi = { VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO };
    cbi.flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;
    if (vkBeginCommandBuffer(cb, &cbi) != VK_SUCCESS) goto cleanup;
    VkImageMemoryBarrier b = { VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER };
    b.srcAccessMask = VK_ACCESS_MEMORY_WRITE_BIT; b.dstAccessMask = VK_ACCESS_TRANSFER_READ_BIT;
    b.oldLayout = VK_IMAGE_LAYOUT_PRESENT_SRC_KHR; b.newLayout = VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL;
    b.srcQueueFamilyIndex = b.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    b.image = g_sc.img[image_index];
    b.subresourceRange.aspectMask = VK_IMAGE_ASPECT_COLOR_BIT; b.subresourceRange.levelCount = 1; b.subresourceRange.layerCount = 1;
    vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT, 0, 0, NULL, 0, NULL, 1, &b);
    VkBufferImageCopy rg = { 0 };
    rg.imageSubresource.aspectMask = VK_IMAGE_ASPECT_COLOR_BIT; rg.imageSubresource.layerCount = 1;
    rg.imageExtent.width = w; rg.imageExtent.height = h; rg.imageExtent.depth = 1;
    vkCmdCopyImageToBuffer(cb, g_sc.img[image_index], VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, buf, 1, &rg);
    b.srcAccessMask = VK_ACCESS_TRANSFER_READ_BIT; b.dstAccessMask = 0;
    b.oldLayout = VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL; b.newLayout = VK_IMAGE_LAYOUT_PRESENT_SRC_KHR;
    vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, 0, 0, NULL, 0, NULL, 1, &b);
    if (vkEndCommandBuffer(cb) != VK_SUCCESS) goto cleanup;
    vkQueueWaitIdle(q);
    VkSubmitInfo si = { VK_STRUCTURE_TYPE_SUBMIT_INFO };
    si.commandBufferCount = 1; si.pCommandBuffers = &cb;
    if (vkQueueSubmit(q, 1, &si, VK_NULL_HANDLE) != VK_SUCCESS) goto cleanup;
    vkQueueWaitIdle(q);
    if (vkMapMemory(g_dev, mem, 0, bi.size, 0, (void **)&px) != VK_SUCCESS) { px = NULL; goto cleanup; }
    if (px) {
        bool rgba = g_sc.fmt == VK_FORMAT_R8G8B8A8_UNORM || g_sc.fmt == VK_FORMAT_R8G8B8A8_SRGB;
        char path[1200];
        snprintf(path, sizeof path, "%s\\frame_%d.bmp", g_opt.data_root, frame);
        FILE *f = fopen(path, "wb");
        if (f) {
            uint32_t row = w * 3, pad = (4 - row % 4) % 4, size = (row + pad) * h;
            uint8_t *line = malloc(row + pad + 4);
            if (line) {
                uint8_t hdr[54] = { 'B', 'M' };
                uint32_t v;
                v = 54 + size; memcpy(hdr + 2, &v, 4);
                v = 54; memcpy(hdr + 10, &v, 4);
                v = 40; memcpy(hdr + 14, &v, 4);
                memcpy(hdr + 18, &w, 4);
                int32_t nh = -(int32_t)h; memcpy(hdr + 22, &nh, 4);  // top-down
                hdr[26] = 1; hdr[28] = 24;
                memcpy(hdr + 34, &size, 4);
                fwrite(hdr, 1, 54, f);
                for (uint32_t y = 0; y < h; y++) {
                    const uint8_t *s = px + (size_t)y * w * 4;
                    for (uint32_t x = 0; x < w; x++) {
                        uint8_t r = s[x * 4 + (rgba ? 0 : 2)], g = s[x * 4 + 1], bl = s[x * 4 + (rgba ? 2 : 0)];
                        line[x * 3] = bl; line[x * 3 + 1] = g; line[x * 3 + 2] = r;
                    }
                    memset(line + row, 0, pad);
                    fwrite(line, 1, row + pad, f);
                }
                free(line);
                LOGI("vulkan: frame %d captured to %s (%ux%u, format %d)", frame, path, w, h, g_sc.fmt);
            }
            fclose(f);
        }
    }
cleanup:
    if (px && vkUnmapMemory) vkUnmapMemory(g_dev, mem);
    if (pool) vkDestroyCommandPool(g_dev, pool, NULL);
    if (buf) vkDestroyBuffer(g_dev, buf, NULL);
    if (mem) vkFreeMemory(g_dev, mem, NULL);
}
static SYSV VkResult vk_QueuePresentKHR(VkQueue q, const VkPresentInfoKHR *pi) {
    static PFN_vkQueuePresentKHR real;
    static uintptr_t real_dev;
    if (!real || real_dev != (uintptr_t)g_dev) {
        real = (PFN_vkQueuePresentKHR)p_gdpa(g_dev, "vkQueuePresentKHR");
        real_dev = (uintptr_t)g_dev;
    }
    if (!real) return VK_ERROR_DEVICE_LOST;
    // A swapchain of the old window size is still presented and reported out of date afterwards:
    // the present has to run so that its wait semaphores are consumed (the engine reuses them).
    bool stale = false;
    for (uint32_t i = 0; i < pi->swapchainCount; i++) stale |= swapchain_size_changed(pi->pSwapchains[i]);
    long n = InterlockedIncrement(&g_presents);
    if (n == 1) LOGI("vulkan: first frame presented");
    if (n == 60 || n == 600 || n % 1800 == 0) LOGI("vulkan: %ld frames presented", n);
    if (g_vk_capture_frame && n == g_vk_capture_frame && pi->swapchainCount && pi->pSwapchains[0] == g_sc.sc)
        capture(q, pi->pImageIndices[0], (int)n);
    if (g_vk_capture_now && pi->swapchainCount && pi->pSwapchains[0] == g_sc.sc && InterlockedExchange(&g_vk_capture_now, 0))
        capture(q, pi->pImageIndices[0], (int)n);
    if (g_vk_capture_at_n && pi->swapchainCount && pi->pSwapchains[0] == g_sc.sc) {
        static ULONGLONG t0;
        if (!t0) t0 = GetTickCount64();
        double t = (double)(GetTickCount64() - t0) / 1000.0;
        for (int i = 0; i < g_vk_capture_at_n; i++)
            if (g_vk_capture_at[i] > 0 && t >= g_vk_capture_at[i]) {
                LOGI("vulkan: capture at %.0f s (run time %.1f s) is frame %ld", g_vk_capture_at[i], t, n);
                g_vk_capture_at[i] = 0;
                capture(q, pi->pImageIndices[0], (int)n);
                break;
            }
    }
    VkResult r = real(q, pi);
    return stale && r >= 0 ? VK_ERROR_OUT_OF_DATE_KHR : r;
}

static SYSV PFN_vkVoidFunction vk_GetInstanceProcAddr(VkInstance inst, const char *name);
static SYSV PFN_vkVoidFunction vk_GetDeviceProcAddr(VkDevice dev, const char *name);

static const struct { const char *name; void *fn; } g_custom[] = {
    { "vkGetInstanceProcAddr", (void *)vk_GetInstanceProcAddr },
    { "vkGetDeviceProcAddr", (void *)vk_GetDeviceProcAddr },
    { "vkCreateInstance", (void *)vk_CreateInstance_track },
    { "vkEnumerateInstanceExtensionProperties", (void *)vk_EnumerateInstanceExtensionProperties },
    { "vkCreateDevice", (void *)vk_CreateDevice },
    { "vkCreateAndroidSurfaceKHR", (void *)vk_CreateAndroidSurfaceKHR },
    { "vkCreateDebugUtilsMessengerEXT", (void *)vk_CreateDebugUtilsMessengerEXT },
    { "vkCreateDebugReportCallbackEXT", (void *)vk_CreateDebugReportCallbackEXT },
    { "vkGetDeviceQueue", (void *)vk_GetDeviceQueue },
    { "vkCreateSwapchainKHR", (void *)vk_CreateSwapchainKHR },
    { "vkDestroySwapchainKHR", (void *)vk_DestroySwapchainKHR },
    { "vkAcquireNextImageKHR", (void *)vk_AcquireNextImageKHR },
    { "vkQueuePresentKHR", (void *)vk_QueuePresentKHR },
};
static void *custom(const char *name) {
    for (size_t i = 0; i < sizeof g_custom / sizeof *g_custom; i++) if (!strcmp(g_custom[i].name, name)) return g_custom[i].fn;
    return NULL;
}
static bool android_only(const char *name) { return strstr(name, "ANDROID") || strstr(name, "Android"); }

static SYSV PFN_vkVoidFunction vk_GetInstanceProcAddr(VkInstance inst, const char *name) {
    void *c = custom(name);
    if (c) return (PFN_vkVoidFunction)c;
    if (android_only(name)) { LOGD("vulkan: %s (Android-only) -> NULL", name); return NULL; }
    PFN_vkVoidFunction f = p_gipa(inst, name);
    if (!f) LOGD("vulkan: vkGetInstanceProcAddr(%s) = NULL", name);
    return (PFN_vkVoidFunction)wrap(name, f);
}
static SYSV PFN_vkVoidFunction vk_GetDeviceProcAddr(VkDevice dev, const char *name) {
    void *c = custom(name);
    if (c) return (PFN_vkVoidFunction)c;
    if (android_only(name)) return NULL;
    PFN_vkVoidFunction f = p_gdpa(dev, name);
    if (!f) LOGD("vulkan: vkGetDeviceProcAddr(%s) = NULL", name);
    return (PFN_vkVoidFunction)wrap(name, f);
}

// ---- libvulkan.so handle ----
bool vulkan_available(void) {
    if (g_vk) return true;
    // Implicit layers (overlays, injectors) hook into every Vulkan process; keep them out of this one
    // unless explicitly wanted (--vk-layers). Process-local environment only.
    extern bool g_vk_keep_layers;
    if (!g_vk_keep_layers) {
        SetEnvironmentVariableW(L"VK_LOADER_LAYERS_DISABLE", L"~implicit~");
        LOGI("vulkan: implicit layers disabled for this process (use --vk-layers to keep them)");
    }
    g_vk = LoadLibraryW(L"vulkan-1.dll");
    if (!g_vk) { LOGW("vulkan: vulkan-1.dll not found"); return false; }
    p_gipa = (PFN_vkGetInstanceProcAddr)GetProcAddress(g_vk, "vkGetInstanceProcAddr");
    p_gdpa = (PFN_vkGetDeviceProcAddr)GetProcAddress(g_vk, "vkGetDeviceProcAddr");
    if (!p_gipa || !p_gdpa) { LOGE("vulkan: vulkan-1.dll lacks vkGetInstanceProcAddr"); g_vk = NULL; return false; }
    LOGI("vulkan: using the Windows Vulkan loader (vulkan-1.dll)");
    return true;
}
// dlsym(libvulkan.so, name): what the Android loader exports (core 1.0/1.1 functions and WSI).
void *vulkan_dlsym(const char *name) {
    void *c = custom(name);
    if (c) return c;
    if (android_only(name)) return NULL;
    PFN_vkVoidFunction f = (PFN_vkVoidFunction)GetProcAddress(g_vk, name);
    if (!f) LOGD("vulkan: dlsym(libvulkan.so, %s) = NULL", name);
    return wrap(name, f);
}
