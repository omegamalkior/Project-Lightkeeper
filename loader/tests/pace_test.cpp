// How evenly pictures come on the screen when two are shown for each one that is made (--frame-generation), without the game: a small real
// window, FIFO, frames that cost the processor and the card some time. See docs/frame_generation.md.
//   pace_test [SECONDS]
// The time of a picture: the fence of an acquire is signalled when Windows lets go of the image, that is when it takes the next one. Below the
// rate of the screen that is not the time on the screen, because Windows composes this window.
#define VK_USE_PLATFORM_WIN32_KHR
#define NOMINMAX
#include <windows.h>
#include <vulkan/vulkan.h>
#include <timeapi.h>
#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <mutex>
#include <condition_variable>
#include <deque>
#include <thread>
#include <vector>

#define OK(e) do { VkResult r_ = (e); if (r_ < 0) { printf("line %d: %d\n", __LINE__, r_); exit(1); } } while (0)
static double now() { static LARGE_INTEGER f; if (!f.QuadPart) QueryPerformanceFrequency(&f); LARGE_INTEGER t; QueryPerformanceCounter(&t); return 1000.0 * t.QuadPart / f.QuadPart; }

static VkInstance inst; static VkPhysicalDevice pd; static VkDevice dev; static VkQueue queue; static VkSurfaceKHR surface;
static VkImage heavy; static HWND window;
static uint32_t memory(uint32_t bits) { VkPhysicalDeviceMemoryProperties p; vkGetPhysicalDeviceMemoryProperties(pd, &p); for (uint32_t i = 0; i < p.memoryTypeCount; i++) if (bits & 1u << i && p.memoryTypes[i].propertyFlags & 1) return i; exit(1); }

static void start() {
    WNDCLASSW wc = {}; wc.lpfnWndProc = DefWindowProcW; wc.hInstance = GetModuleHandleW(0); wc.lpszClassName = L"pace"; RegisterClassW(&wc);
    window = CreateWindowExW(WS_EX_NOACTIVATE | WS_EX_TOPMOST | WS_EX_TOOLWINDOW, L"pace", L"pace", WS_POPUP, 20, 20, 320, 180, 0, 0, wc.hInstance, 0);
    ShowWindow(window, SW_SHOWNOACTIVATE);
    const char *ie[] = { "VK_KHR_surface", "VK_KHR_win32_surface" }, *de[] = { "VK_KHR_swapchain" };
    VkApplicationInfo app = { VK_STRUCTURE_TYPE_APPLICATION_INFO }; app.apiVersion = VK_API_VERSION_1_1;
    VkInstanceCreateInfo ii = { VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO }; ii.pApplicationInfo = &app; ii.enabledExtensionCount = 2; ii.ppEnabledExtensionNames = ie;
    OK(vkCreateInstance(&ii, 0, &inst)); uint32_t n = 1; OK(vkEnumeratePhysicalDevices(inst, &n, &pd));
    float one = 1; VkDeviceQueueCreateInfo qi = { VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO }; qi.queueCount = 1; qi.pQueuePriorities = &one;
    VkDeviceCreateInfo di = { VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO }; di.queueCreateInfoCount = 1; di.pQueueCreateInfos = &qi; di.enabledExtensionCount = 1; di.ppEnabledExtensionNames = de;
    OK(vkCreateDevice(pd, &di, 0, &dev)); vkGetDeviceQueue(dev, 0, 0, &queue);
    VkWin32SurfaceCreateInfoKHR si = { VK_STRUCTURE_TYPE_WIN32_SURFACE_CREATE_INFO_KHR }; si.hinstance = wc.hInstance; si.hwnd = window; OK(vkCreateWin32SurfaceKHR(inst, &si, 0, &surface));
    VkBool32 can; OK(vkGetPhysicalDeviceSurfaceSupportKHR(pd, 0, surface, &can)); if (!can) exit(1);
    VkImageCreateInfo im = { VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO }; im.imageType = VK_IMAGE_TYPE_2D; im.format = VK_FORMAT_R16G16B16A16_SFLOAT; im.extent = { 3840, 2160, 1 };
    im.mipLevels = im.arrayLayers = 1; im.samples = VK_SAMPLE_COUNT_1_BIT; im.usage = VK_IMAGE_USAGE_TRANSFER_DST_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT; im.tiling = VK_IMAGE_TILING_OPTIMAL;
    OK(vkCreateImage(dev, &im, 0, &heavy)); VkMemoryRequirements mr; vkGetImageMemoryRequirements(dev, heavy, &mr);
    VkMemoryAllocateInfo ai = { VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, 0, mr.size, memory(mr.memoryTypeBits) }; VkDeviceMemory mem; OK(vkAllocateMemory(dev, &ai, 0, &mem)); OK(vkBindImageMemory(dev, heavy, mem, 0));
}
static void barrier(VkCommandBuffer cb, VkImage i, VkImageLayout a, VkImageLayout b) {
    VkImageMemoryBarrier m = { VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER, 0, VK_ACCESS_MEMORY_WRITE_BIT, VK_ACCESS_MEMORY_WRITE_BIT | VK_ACCESS_MEMORY_READ_BIT, a, b, ~0u, ~0u, i, { 1, 0, 1, 0, 1 } };
    vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, 0, 0, 0, 0, 0, 1, &m);
}

struct shown { long number; bool made; double begun, at; };  // begun: when the real frame that it shows began
static void run(const char *name, bool two, double cpu, int copies, double uneven, uint32_t images, double seconds) {
    VkSwapchainCreateInfoKHR ci = { VK_STRUCTURE_TYPE_SWAPCHAIN_CREATE_INFO_KHR }; ci.surface = surface; ci.minImageCount = images; ci.imageFormat = VK_FORMAT_R8G8B8A8_UNORM; ci.imageExtent = { 320, 180 };
    ci.imageArrayLayers = 1; ci.imageUsage = VK_IMAGE_USAGE_TRANSFER_DST_BIT; ci.preTransform = VK_SURFACE_TRANSFORM_IDENTITY_BIT_KHR; ci.compositeAlpha = VK_COMPOSITE_ALPHA_OPAQUE_BIT_KHR; ci.presentMode = VK_PRESENT_MODE_FIFO_KHR; ci.clipped = 1;
    VkSwapchainKHR sc; OK(vkCreateSwapchainKHR(dev, &ci, 0, &sc)); uint32_t n = 16; VkImage im[16]; OK(vkGetSwapchainImagesKHR(dev, sc, &n, im));
    VkCommandPoolCreateInfo pi = { VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO, 0, VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT, 0 }; VkCommandPool pool; OK(vkCreateCommandPool(dev, &pi, 0, &pool));
    enum { S = 12 }; VkCommandBuffer cb[S]; VkFence got[S], done[S]; VkSemaphore ready[S], drawn[S];
    VkCommandBufferAllocateInfo ca = { VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO, 0, pool, VK_COMMAND_BUFFER_LEVEL_PRIMARY, S }; OK(vkAllocateCommandBuffers(dev, &ca, cb));
    VkFenceCreateInfo fi = { VK_STRUCTURE_TYPE_FENCE_CREATE_INFO }; VkSemaphoreCreateInfo si = { VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO };
    for (int i = 0; i < S; i++) { OK(vkCreateFence(dev, &fi, 0, &got[i])); OK(vkCreateFence(dev, &fi, 0, &done[i])); OK(vkCreateSemaphore(dev, &si, 0, &ready[i])); OK(vkCreateSemaphore(dev, &si, 0, &drawn[i])); }
    std::vector<shown> log; log.reserve(100000); long on[16]; std::fill(on, on + 16, -1L);
    std::mutex m; std::condition_variable cv; std::deque<std::pair<int, long>> waits; bool stop = false; std::atomic<bool> seen[S]; for (auto &s : seen) s = true;
    std::vector<double> at(100000, 0.0);
    std::thread watch([&] { SetThreadPriority(GetCurrentThread(), THREAD_PRIORITY_TIME_CRITICAL);
        for (;;) { std::pair<int, long> w; { std::unique_lock<std::mutex> l(m); cv.wait(l, [&] { return stop || !waits.empty(); }); if (waits.empty()) return; w = waits.front(); waits.pop_front(); }
            vkWaitForFences(dev, 1, &got[w.first], 1, UINT64_MAX); if (w.second >= 0) at[w.second + 1] = now(); seen[w.first] = true; } });
    long k = 0; int s = 0; long real = 0;
    auto show = [&](bool made, double begun) {
        s = (s + 1) % S; while (!seen[s]) Sleep(0);
        if (k >= S) { OK(vkWaitForFences(dev, 1, &done[s], 1, UINT64_MAX)); OK(vkResetFences(dev, 1, &done[s])); OK(vkResetFences(dev, 1, &got[s])); }
        uint32_t i; OK(vkAcquireNextImageKHR(dev, sc, UINT64_MAX, ready[s], got[s], &i)); seen[s] = false;
        { std::lock_guard<std::mutex> l(m); waits.push_back({ s, on[i] }); } cv.notify_one();
        VkCommandBufferBeginInfo bi = { VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO }; OK(vkBeginCommandBuffer(cb[s], &bi));
        VkClearColorValue c = { { made ? .3f : .2f, .2f, (k % 60) / 60.f, 1 } }; VkImageSubresourceRange all = { 1, 0, 1, 0, 1 };
        barrier(cb[s], im[i], VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL); vkCmdClearColorImage(cb[s], im[i], VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, &c, 1, &all); barrier(cb[s], im[i], VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, VK_IMAGE_LAYOUT_PRESENT_SRC_KHR);
        OK(vkEndCommandBuffer(cb[s]));
        VkPipelineStageFlags st = VK_PIPELINE_STAGE_ALL_COMMANDS_BIT; VkSubmitInfo su = { VK_STRUCTURE_TYPE_SUBMIT_INFO, 0, 1, &ready[s], &st, 1, &cb[s], 1, &drawn[s] }; OK(vkQueueSubmit(queue, 1, &su, done[s]));
        VkPresentInfoKHR p = { VK_STRUCTURE_TYPE_PRESENT_INFO_KHR, 0, 1, &drawn[s], 1, &sc, &i }; OK(vkQueuePresentKHR(queue, &p)); log.push_back({ k, made, begun, 0 }); on[i] = k++;
    };
    // the card's work of a real frame: copies inside one big image
    VkCommandBuffer work[4]; VkFence worked[4]; ca.commandBufferCount = 4; OK(vkAllocateCommandBuffers(dev, &ca, work)); VkFenceCreateInfo fs = fi; fs.flags = VK_FENCE_CREATE_SIGNALED_BIT; for (auto &f : worked) OK(vkCreateFence(dev, &fs, 0, &f));
    double t0 = now(); srand(1);
    while (now() - t0 < seconds * 1000) {
        MSG msg; while (PeekMessageW(&msg, 0, 0, 0, PM_REMOVE)) DispatchMessageW(&msg);
        double begun = now(), want = cpu * (1 + uneven * (2.0 * rand() / RAND_MAX - 1)); if (uneven > 0 && real % 50 == 49) want += 12;  // now and then a slow one
        int w = real % 4; OK(vkWaitForFences(dev, 1, &worked[w], 1, UINT64_MAX)); OK(vkResetFences(dev, 1, &worked[w]));
        VkCommandBufferBeginInfo bi = { VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO }; OK(vkBeginCommandBuffer(work[w], &bi)); barrier(work[w], heavy, real ? VK_IMAGE_LAYOUT_GENERAL : VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_GENERAL);
        VkImageCopy r = { { 1, 0, 0, 1 }, { 0, 0, 0 }, { 1, 0, 0, 1 }, { 1920, 0, 0 }, { 1920, 2160, 1 } };
        for (int i = 0; i < copies; i++) { vkCmdCopyImage(work[w], heavy, VK_IMAGE_LAYOUT_GENERAL, heavy, VK_IMAGE_LAYOUT_GENERAL, 1, &r); barrier(work[w], heavy, VK_IMAGE_LAYOUT_GENERAL, VK_IMAGE_LAYOUT_GENERAL); }
        OK(vkEndCommandBuffer(work[w])); VkSubmitInfo su = { VK_STRUCTURE_TYPE_SUBMIT_INFO }; su.commandBufferCount = 1; su.pCommandBuffers = &work[w]; OK(vkQueueSubmit(queue, 1, &su, worked[w]));
        while (now() - begun < want) YieldProcessor();
        if (two && real) show(true, begun);  // the picture between the last one and this one, then this one
        show(false, begun);
        real++;
    }
    double span = (now() - t0) / 1000;
    OK(vkDeviceWaitIdle(dev)); Sleep(60); { std::lock_guard<std::mutex> l(m); stop = true; } cv.notify_one();
    std::vector<double> d, late; long skipped = 0, count = 0;
    for (long i = 60; i + 8 < k; i++) if (at[i] && at[i - 1]) { double x = at[i] - at[i - 1]; d.push_back(x); count++; if (x > 12.5) skipped++; if (!log[i].made) late.push_back(at[i] - log[i].begun); }
    std::sort(d.begin(), d.end()); std::sort(late.begin(), late.end());
    auto q = [](std::vector<double> &v, double p) { return v.empty() ? 0.0 : v[(size_t)(p * (v.size() - 1))]; };
    double even = 0; for (double x : d) even += std::fabs(x - 8.333) < 1.5;
    printf("%-34s made %5.1f shown %5.1f a second | between two: 1%% %5.1f median %5.1f 99%% %5.1f worst %5.1f ms, even %5.1f %%, waited over 12.5 ms: %ld of %ld | from the start of a frame until it is taken: median %5.1f, 95%% %5.1f ms\n",
           name, real / span, k / span, q(d, .01), q(d, .5), q(d, .99), q(d, 1), d.empty() ? 0 : 100 * even / d.size(), skipped, count, q(late, .5), q(late, .95));
    fflush(stdout); watch.detach(); Sleep(20); vkDestroySwapchainKHR(dev, sc, 0);
}
int main(int c, char **v) {
    double s = c > 1 ? atof(v[1]) : 4; timeBeginPeriod(1); start();
    run("one, light", false, 2, 4, 0, 3, s);
    run("one, 10 ms of processor", false, 10, 4, 0, 3, s);
    run("two, light, 3 images", true, 2, 4, 0, 3, s);
    run("two, light, 4 images", true, 2, 4, 0, 4, s);
    run("two, 10 ms of processor", true, 10, 4, 0, 4, s);
    run("two, 14 ms of processor", true, 14, 4, 0, 4, s);
    run("two, uneven 10 ms", true, 10, 4, .4, 4, s);
    run("two, 20 ms of processor", true, 20, 4, 0, 4, s);
    run("two, card busy", true, 2, 24, 0, 4, s);
    ExitProcess(0);
}
