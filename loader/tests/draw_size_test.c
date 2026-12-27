// --draw-size on the real driver, without the game: the real window and Vulkan code, called as the game calls it. A hidden
// window; a pattern is drawn into the images that the game gets, and read from the real ones of the swapchain.
#include "../src/window.c"
#define VK_NO_PROTOTYPES
#include <vulkan/vulkan.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>

#pragma clang diagnostic ignored "-Wdeprecated-non-prototype"  // VK()

void *vulkan_dlsym(const char *name);
bool vulkan_available(void);
options_t g_opt;
#define VK(name) ((uint64_t(SYSV *)())vulkan_dlsym(#name))          // as the game
#define CHECK(e) do { if (!(e)) { printf("failed line %d: %s\n", __LINE__, #e); exit(1); } } while (0)
#define OK(e) CHECK((VkResult)(e) == VK_SUCCESS)

static VkInstance inst;
static VkPhysicalDevice pd;
static VkDevice dev;
static VkQueue queue;
static VkSurfaceKHR surface;
static VkSwapchainKHR sc;
static VkImage images[16];
static VkCommandPool pool;
static VkBuffer up, down;
static uint8_t *up_px, *down_px;
static int complaints;

static SYSV VkBool32 complain(VkDebugUtilsMessageSeverityFlagBitsEXT s, VkDebugUtilsMessageTypeFlagsEXT t, const VkDebugUtilsMessengerCallbackDataEXT *d, void *u) {
    if (complaints++ < 6) printf("validation: %s\n", d->pMessage);
    return VK_FALSE;
}

static VkBuffer buffer(VkBufferUsageFlags usage, uint8_t **px) {
    VkBufferCreateInfo bi = { VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO, .size = 3840 * 2160 * 4, .usage = usage };
    VkBuffer b;
    OK(VK(vkCreateBuffer)(dev, &bi, NULL, &b));
    VkMemoryRequirements mr;
    VK(vkGetBufferMemoryRequirements)(dev, b, &mr);
    VkPhysicalDeviceMemoryProperties mp;
    VK(vkGetPhysicalDeviceMemoryProperties)(pd, &mp);
    VkMemoryAllocateInfo ai = { VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, NULL, mr.size, 0 };
    VkMemoryPropertyFlags want = VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
    if (usage & VK_BUFFER_USAGE_TRANSFER_DST_BIT) want |= VK_MEMORY_PROPERTY_HOST_CACHED_BIT;
    while (!(mr.memoryTypeBits & 1u << ai.memoryTypeIndex) || (mp.memoryTypes[ai.memoryTypeIndex].propertyFlags & want) != want)
        CHECK(++ai.memoryTypeIndex < mp.memoryTypeCount);
    VkDeviceMemory mem;
    OK(VK(vkAllocateMemory)(dev, &ai, NULL, &mem));
    OK(VK(vkBindBufferMemory)(dev, b, mem, (VkDeviceSize)0));
    OK(VK(vkMapMemory)(dev, mem, (VkDeviceSize)0, VK_WHOLE_SIZE, 0u, (void **)px));
    return b;
}

static void start(void) {
    CHECK(vulkan_available());
    const char *ext[] = { "VK_KHR_surface", "VK_KHR_android_surface", "VK_EXT_debug_utils" }, *layer = "VK_LAYER_KHRONOS_validation", *dext = "VK_KHR_swapchain";
    VkApplicationInfo app = { VK_STRUCTURE_TYPE_APPLICATION_INFO, .apiVersion = VK_API_VERSION_1_1 };
    VkInstanceCreateInfo ii = { VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO, NULL, 0, &app, 1, &layer, 3, ext };
    OK(VK(vkCreateInstance)(&ii, NULL, &inst));
    VkDebugUtilsMessengerCreateInfoEXT mi = { VK_STRUCTURE_TYPE_DEBUG_UTILS_MESSENGER_CREATE_INFO_EXT };
    mi.messageSeverity = VK_DEBUG_UTILS_MESSAGE_SEVERITY_ERROR_BIT_EXT | VK_DEBUG_UTILS_MESSAGE_SEVERITY_WARNING_BIT_EXT;
    mi.messageType = VK_DEBUG_UTILS_MESSAGE_TYPE_VALIDATION_BIT_EXT;
    mi.pfnUserCallback = (void *)complain;
    VkDebugUtilsMessengerEXT messenger;
    OK(((uint64_t(SYSV *)())VK(vkGetInstanceProcAddr)(inst, "vkCreateDebugUtilsMessengerEXT"))(inst, &mi, NULL, &messenger));
    uint32_t one = 1;
    VkResult r = (VkResult)VK(vkEnumeratePhysicalDevices)(inst, &one, &pd);
    CHECK(r == VK_SUCCESS || r == VK_INCOMPLETE);
    float priority = 1;
    VkDeviceQueueCreateInfo qi = { VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO, NULL, 0, 0, 1, &priority };
    VkDeviceCreateInfo di = { VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO, NULL, 0, 1, &qi, 0, NULL, 1, &dext };
    OK(VK(vkCreateDevice)(pd, &di, NULL, &dev));
    VK(vkGetDeviceQueue)(dev, 0u, 0u, &queue);
    struct { VkStructureType s; const void *n; VkFlags f; void *w; } si = { VK_STRUCTURE_TYPE_ANDROID_SURFACE_CREATE_INFO_KHR, NULL, 0, g_hwnd };
    OK(VK(vkCreateAndroidSurfaceKHR)(inst, &si, NULL, &surface));
    VkBool32 can = 0;
    OK(VK(vkGetPhysicalDeviceSurfaceSupportKHR)(pd, 0u, surface, &can));
    CHECK(can);
    VkCommandPoolCreateInfo pi = { VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO, NULL, VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT, 0 };
    OK(VK(vkCreateCommandPool)(dev, &pi, NULL, &pool));
    up = buffer(VK_BUFFER_USAGE_TRANSFER_SRC_BIT, &up_px);
    down = buffer(VK_BUFFER_USAGE_TRANSFER_DST_BIT, &down_px);
}

static VkCommandBuffer begin(void) {
    VkCommandBufferAllocateInfo ai = { VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO, NULL, pool, VK_COMMAND_BUFFER_LEVEL_PRIMARY, 1 };
    VkCommandBufferBeginInfo bi = { VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO };
    VkCommandBuffer cb;
    OK(VK(vkAllocateCommandBuffers)(dev, &ai, &cb));
    OK(VK(vkBeginCommandBuffer)(cb, &bi));
    return cb;
}
static void change(VkCommandBuffer cb, VkImage image, VkImageLayout from, VkImageLayout to) {
    VkImageMemoryBarrier b = { VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER, NULL, VK_ACCESS_MEMORY_WRITE_BIT, VK_ACCESS_MEMORY_READ_BIT | VK_ACCESS_MEMORY_WRITE_BIT,
                               from, to, VK_QUEUE_FAMILY_IGNORED, VK_QUEUE_FAMILY_IGNORED, image, { VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1 } };
    VK(vkCmdPipelineBarrier)(cb, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, 0u, 0u, NULL, 0u, NULL, 1u, &b);
}

// The part of the engine: a swapchain of the size that the surface tells it
static VkExtent2D swapchain(void) {
    VkSurfaceCapabilitiesKHR caps;
    OK(VK(vkGetPhysicalDeviceSurfaceCapabilitiesKHR)(pd, surface, &caps));
    VkSwapchainCreateInfoKHR ci = { VK_STRUCTURE_TYPE_SWAPCHAIN_CREATE_INFO_KHR, NULL, 0, surface, 3, VK_FORMAT_R8G8B8A8_UNORM, VK_COLOR_SPACE_SRGB_NONLINEAR_KHR,
        caps.currentExtent, 1, VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT, VK_SHARING_MODE_EXCLUSIVE, 0, NULL,
        VK_SURFACE_TRANSFORM_IDENTITY_BIT_KHR, VK_COMPOSITE_ALPHA_OPAQUE_BIT_KHR, VK_PRESENT_MODE_FIFO_KHR, VK_TRUE, sc };
    VkSwapchainKHR made;
    OK(VK(vkCreateSwapchainKHR)(dev, &ci, NULL, &made));
    if (sc) { OK(VK(vkDeviceWaitIdle)(dev)); VK(vkDestroySwapchainKHR)(dev, sc, NULL); }
    sc = made;
    uint32_t n = 0;
    OK(VK(vkGetSwapchainImagesKHR)(dev, sc, &n, NULL));
    CHECK(n && n <= 16);
    OK(VK(vkGetSwapchainImagesKHR)(dev, sc, &n, images));
    return caps.currentExtent;
}

// Black and white by pixel, with the top left quarter red and black
static void pattern(VkExtent2D e) {
    uint32_t *px = (uint32_t *)up_px;
    for (uint32_t y = 0; y < e.height; y++)
        for (uint32_t x = 0; x < e.width; x++)
            *px++ = (x + y) & 1 ? 0xff000000 : x < e.width / 2 && y < e.height / 2 ? 0xff0000ff : 0xffffffff;
}

static VkResult frame(VkExtent2D e, VkImage read, uint32_t want, VkExtent2D window) {
    VkSemaphoreCreateInfo si = { VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO };
    VkSemaphore got, drawn;
    OK(VK(vkCreateSemaphore)(dev, &si, NULL, &got));
    OK(VK(vkCreateSemaphore)(dev, &si, NULL, &drawn));
    uint32_t i;
    VkResult r = (VkResult)VK(vkAcquireNextImageKHR)(dev, sc, UINT64_MAX, got, (VkFence)VK_NULL_HANDLE, &i);
    if (r == VK_SUCCESS) {
        VkCommandBuffer cb = begin();
        if (read && i == want) {  // what was shown the last time this image was
            change(cb, read, VK_IMAGE_LAYOUT_PRESENT_SRC_KHR, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL);
            VkBufferImageCopy c = { .imageSubresource = { VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1 }, .imageExtent = { window.width, window.height, 1 } };
            VK(vkCmdCopyImageToBuffer)(cb, read, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, down, 1u, &c);
            change(cb, read, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, VK_IMAGE_LAYOUT_PRESENT_SRC_KHR);
        }
        change(cb, images[i], VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL);
        VkBufferImageCopy c = { .imageSubresource = { VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1 }, .imageExtent = { e.width, e.height, 1 } };
        VK(vkCmdCopyBufferToImage)(cb, up, images[i], VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, 1u, &c);
        change(cb, images[i], VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, VK_IMAGE_LAYOUT_PRESENT_SRC_KHR);
        OK(VK(vkEndCommandBuffer)(cb));
        VkPipelineStageFlags at = VK_PIPELINE_STAGE_ALL_COMMANDS_BIT;
        VkSubmitInfo sub = { VK_STRUCTURE_TYPE_SUBMIT_INFO, NULL, 1, &got, &at, 1, &cb, 1, &drawn };
        OK(VK(vkQueueSubmit)(queue, 1u, &sub, (VkFence)VK_NULL_HANDLE));
        VkPresentInfoKHR pi = { VK_STRUCTURE_TYPE_PRESENT_INFO_KHR, NULL, 1, &drawn, 1, &sc, &i };
        r = (VkResult)VK(vkQueuePresentKHR)(queue, &pi);
        OK(VK(vkQueueWaitIdle)(queue));
        VK(vkFreeCommandBuffers)(dev, pool, 1u, &cb);
    }
    OK(VK(vkQueueWaitIdle)(queue));  // a failed acquire signals the semaphore too
    VK(vkDestroySemaphore)(dev, got, NULL);
    VK(vkDestroySemaphore)(dev, drawn, NULL);
    return r;
}

static void pixel(VkExtent2D window, int x, int y, int r, int g, int b) {
    uint8_t *p = down_px + (y * (int)window.width + x) * 4;
    if (abs(p[0] - r) < 4 && abs(p[1] - g) < 4 && abs(p[2] - b) < 4) return;
    printf("pixel %d,%d is %d,%d,%d and not %d,%d,%d\n", x, y, p[0], p[1], p[2], r, g, b);
    exit(1);
}

static void size(int cw, int ch) {
    SetWindowPos(g_hwnd, NULL, 0, 0, cw, ch, SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE);
    g_cw = cw; g_ch = ch;
}

static void shows(int cw, int ch, const char *draw, int bar_x, int bar_y, int grey) {
    CHECK(window_draw_size(draw));
    bool other = cw != g_cw || ch != g_ch;
    size(cw, ch);
    if (sc && other) CHECK(frame((VkExtent2D){ 1, 1 }, NULL, 0, (VkExtent2D){ 0 }) == VK_ERROR_OUT_OF_DATE_KHR);  // the engine is told
    VkExtent2D e = swapchain(), window = { (uint32_t)cw, (uint32_t)ch };
    CHECK((int)e.width == g_draw_w && (int)e.height == g_draw_h);
    pattern(e);
    VkImage real[16];
    uint32_t n = 16;
    PFN_vkGetDeviceProcAddr get = (PFN_vkGetDeviceProcAddr)GetProcAddress(GetModuleHandleW(L"vulkan-1.dll"), "vkGetDeviceProcAddr");
    OK(((PFN_vkGetSwapchainImagesKHR)get(dev, "vkGetSwapchainImagesKHR"))(dev, sc, &n, real));
    memset(down_px, 77, (size_t)cw * ch * 4);
    for (int i = 0; i < 40; i++) OK(frame(e, i > 20 ? real[0] : NULL, 0, window));
    if (grey) {
        pixel(window, bar_x + 9, bar_y + 9, 128, 0, 0);
        pixel(window, cw - bar_x - 9, bar_y + 9, 128, 128, 128);
        pixel(window, cw - bar_x - 9, ch - bar_y - 9, 128, 128, 128);
    }
    if (bar_x) pixel(window, bar_x - 2, ch / 2, 0, 0, 0), pixel(window, cw - bar_x + 2, ch / 2, 0, 0, 0);
    if (bar_y) pixel(window, cw / 2, bar_y - 2, 0, 0, 0), pixel(window, cw / 2, ch - bar_y + 2, 0, 0, 0);
    printf("%s in a window of %dx%d: right\n", draw, cw, ch);
}

static void at(float x, float y, float gx, float gy) {
    place p = in_game(x, y);
    CHECK(fabsf(p.x - gx) < .01f && fabsf(p.y - gy) < .01f);
}

// --resize [WxH]: a window that is seen, drawn to as the engine does it (docs/window.md), while Alt+Enter comes again and
// again: a new swapchain when the surface has another size at the start of a frame, or ten frames after an acquire that
// failed; and after such an acquire the frame goes on with image 0, and waits for the semaphore of the acquire.
static volatile LONG g_step, g_frames;
static DWORD WINAPI keys(void *unused) {
    for (int i = 0; i < 40; i++) {
        if (i % 8 == 6) ShowWindowAsync(g_hwnd, SW_MINIMIZE);
        else if (i % 8 == 7) ShowWindowAsync(g_hwnd, SW_RESTORE);
        else PostMessageW(g_hwnd, WM_SYSKEYDOWN, VK_RETURN, 0x20000001);
        LONG was = g_frames;
        for (int t = 0; g_frames < was + 25; t++) {
            if (t > 400) { printf("change %d: stopped at step %ld\n", i + 1, g_step); fflush(stdout); TerminateProcess(GetCurrentProcess(), 1); }
            Sleep(10);
        }
        Sleep(i * 7 % 40);
    }
    printf("40 changes of the window: right, %d complaints\n", complaints);
    fflush(stdout);
    TerminateProcess(GetCurrentProcess(), complaints != 0);
    return 0;
}
static int resize(const char *draw) {
    CHECK(!draw || window_draw_size(draw));
    CHECK(window_open(draw ? 0 : 1280, draw ? 0 : 720, true));
    start();
    VkExtent2D e = swapchain();
    VkSemaphoreCreateInfo si = { VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO };
    VkFenceCreateInfo fi = { VK_STRUCTURE_TYPE_FENCE_CREATE_INFO, NULL, VK_FENCE_CREATE_SIGNALED_BIT };
    VkSemaphore got[3], drawn[3];
    VkFence done[3];
    VkCommandBuffer cbs[3] = { 0 };
    for (int i = 0; i < 3; i++) {
        OK(VK(vkCreateSemaphore)(dev, &si, NULL, &got[i]));
        OK(VK(vkCreateSemaphore)(dev, &si, NULL, &drawn[i]));
        OK(VK(vkCreateFence)(dev, &fi, NULL, &done[i]));
    }
    CloseHandle(CreateThread(NULL, 0, keys, NULL, 0, NULL));
    int skip = 0;
    for (unsigned n = 0;; g_frames++) {
        VkSurfaceCapabilitiesKHR caps;
        OK(VK(vkGetPhysicalDeviceSurfaceCapabilitiesKHR)(pd, surface, &caps));
        if (!caps.currentExtent.width) skip = 10, e = caps.currentExtent;  // minimized
        if (skip > 1) { skip--; Sleep(8); continue; }
        if (skip || caps.currentExtent.width != e.width || caps.currentExtent.height != e.height) {
            skip = 0;
            g_step = 1;
            OK(VK(vkDeviceWaitIdle)(dev));
            VK(vkDestroySwapchainKHR)(dev, sc, NULL);
            sc = VK_NULL_HANDLE;
            g_step = 2;
            e = swapchain();
        }
        unsigned f = n++ % 3;
        g_step = 3;
        OK(VK(vkWaitForFences)(dev, 1u, &done[f], 1u, UINT64_MAX));
        OK(VK(vkResetFences)(dev, 1u, &done[f]));
        if (cbs[f]) VK(vkFreeCommandBuffers)(dev, pool, 1u, &cbs[f]);
        Sleep(2);  // most of the frame is drawn before the acquire
        uint32_t i = UINT32_MAX;
        g_step = 4;
        if (VK(vkAcquireNextImageKHR)(dev, sc, UINT64_MAX, got[f], (VkFence)VK_NULL_HANDLE, &i)) skip = 10, i = 0;
        VkCommandBuffer cb = cbs[f] = begin();
        change(cb, images[i], VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL);
        VkClearColorValue c = { { (float)(n % 120) / 120, .2f, .4f, 1 } };
        VkImageSubresourceRange all = { VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1 };
        VK(vkCmdClearColorImage)(cb, images[i], VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, &c, 1u, &all);
        change(cb, images[i], VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, VK_IMAGE_LAYOUT_PRESENT_SRC_KHR);
        OK(VK(vkEndCommandBuffer)(cb));
        VkPipelineStageFlags at = VK_PIPELINE_STAGE_ALL_COMMANDS_BIT;
        VkSubmitInfo sub = { VK_STRUCTURE_TYPE_SUBMIT_INFO, NULL, 1, &got[f], &at, 1, &cb, 1, &drawn[f] };
        g_step = 5;
        OK(VK(vkQueueSubmit)(queue, 1u, &sub, done[f]));
        VkPresentInfoKHR pi = { VK_STRUCTURE_TYPE_PRESENT_INFO_KHR, NULL, 1, &drawn[f], 1, &sc, &i };
        g_step = 6;
        VK(vkQueuePresentKHR)(queue, &pi);
    }
}

int main(int argc, char **argv) {
    g_log_level = LOG_WARN;
    if (argc > 1 && !strcmp(argv[1], "--resize")) return resize(argc > 2 ? argv[2] : NULL);
    CHECK(!window_draw_size("4K") && !window_draw_size("1920x") && !window_draw_size("1920x1080p") && !window_draw_size("100x100") && !g_draw_w);
    at(5, 6, 5, 6);
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    g_hwnd = CreateWindowExW(WS_EX_TOOLWINDOW, L"STATIC", L"", WS_POPUP, 0, 0, 1920, 1080, NULL, NULL, GetModuleHandleW(NULL), NULL);
    CHECK(g_hwnd);
    start();
    shows(1920, 1080, "3840x2160", 0, 0, 1);
    at(0, 0, 0, 0); at(960, 540, 1920, 1080);
    shows(1280, 1024, "2560x1440", 0, 152, 1);
    at(0, 152, 0, 0); at(1280, 872, 2560, 1440); at(640, 0, 1280, -304);
    shows(1920, 720, "2560x1440", 320, 0, 1);
    at(320, 0, 0, 0);
    shows(1920, 1080, "2560x1440", 0, 0, 0);
    shows(1920, 1080, "1280x720", 0, 0, 0);
    shows(1280, 720, "1280x720", 0, 0, 0);  // the same size: the images of the driver
    printf("%d complaints of the validation layer\n", complaints);
    OK(VK(vkDeviceWaitIdle)(dev));
    VK(vkDestroySwapchainKHR)(dev, sc, NULL);
    puts("draw size: ok");
    return 0;
}
