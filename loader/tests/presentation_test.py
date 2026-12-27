"""Run with python -I -B loader/tests/presentation_test.py (Clang on PATH).

Compile the two real presentation functions against a single-threaded CPU
fixture. No Vulkan driver, game, screen, or client data is required. A capture
records an attempt. It cannot tell us whether the driver accepted that attempt.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


def function(source, signature):
    """Select a file-scope definition, failing on missing or ambiguous boundaries."""
    if source.count(signature) != 1:
        raise ValueError(f"Review changed presentation function: {signature}")
    start = source.index(signature)
    return source[start:source.index("\n}", start) + 2]


# What upstream put around these functions: frame generation, --draw-size, --perf, --render-options. All of it is
# off here. A function that may only run with one of them on stops the test.
NEIGHBOURS = r"""
typedef enum { FRAME_GEN_NONE, FRAME_GEN_WAIT, FRAME_GEN_DONE } frame_gen_did;
static bool g_frame_generation, g_perf, g_render_options;
static int hitches;
static void frame_gen_hitch(void) { hitches++; }
static frame_gen_did frame_gen_present(VkQueue q, uint32_t family, const VkPresentInfoKHR *pi, VkPresentInfoKHR *mine, VkResult *result) {
    return FRAME_GEN_NONE;
}
static bool frame_gen_last(VkImage *made, VkImage *scene, VkExtent2D *size) { return false; }
static bool draw_size_present(VkQueue q, uint32_t family, const VkPresentInfoKHR *pi, VkPresentInfoKHR *mine) { return false; }
static const VkImage *draw_size_images(VkSwapchainKHR sc, uint32_t *n) { return NULL; }
static void frame_dump_present(void) {}
static int64_t perf_now(void) { abort(); }
static void waited(int64_t since) { abort(); }
static void perf_frame(void) { abort(); }
static void vk_watch_frame(void) { abort(); }
static void render_options_frame(void) { abort(); }
"""

HARNESS = r"""
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define SYSV
#define VK_NULL_HANDLE 0
#define VK_IMAGE_LAYOUT_GENERAL 1
#define VK_FORMAT_R8G8B8A8_UNORM 37
#define VK_SUCCESS 0
#define VK_SUBOPTIMAL_KHR 1000001003
#define VK_ERROR_OUT_OF_DATE_KHR (-1000001004)
#define VK_ERROR_DEVICE_LOST (-4)
typedef int VkQueue, VkResult, VkSwapchainKHR, VkSemaphore, VkFence, VkImage, VkImageLayout, VkFormat;
typedef struct { uint32_t width, height; } VkExtent2D;
typedef struct {
    uint32_t waitSemaphoreCount;
    const VkSemaphore *pWaitSemaphores;
    uint32_t swapchainCount;
    const VkSwapchainKHR *pSwapchains;
    const uint32_t *pImageIndices;
    VkResult *pResults;
} VkPresentInfoKHR;
typedef VkResult (*PFN_vkQueuePresentKHR)(VkQueue, const VkPresentInfoKHR *);
typedef uint64_t ULONGLONG;
static int g_dev, g_vk_capture_now, g_vk_capture_frame, g_vk_capture_at_n;
static long g_presents;
static double g_vk_capture_at[8];
// window: the size the swapchain was made for. ext is the picture of the game (another size only with --draw-size).
static struct { int sc; VkExtent2D ext, window; } g_sc;
static struct { VkQueue q; uint32_t family; } g_queues[16];
static int g_nqueues;
static VkQueue g_present_queue;
static bool g_no_image;
static int width, height, driver_result, submissions, captures, syncs, first_log_at = -1;
static int first_accepted;

static void window_client_size(int *w, int *h) { *w = width; *h = height; }
// Only for a frame whose acquire failed, and for the pictures of frame generation: neither happens here.
static void only_sync(VkQueue q, uint32_t waits, const VkSemaphore *wait, VkSemaphore signal, VkFence fence) { syncs++; }
static void capture_image(VkQueue q, VkImage image, VkImageLayout layout, VkExtent2D e, VkFormat format, int frame, const char *what) { abort(); }
static ULONGLONG tick_ms;
static ULONGLONG GetTickCount64(void) { return tick_ms; }
static long InterlockedIncrement(long *n) { return ++*n; }
static int InterlockedExchange(int *p, int val) { int old = *p; *p = val; return old; }
static void capture(VkQueue q, unsigned idx, int n) { captures++; }
static void LOGI(const char *fmt, ...) {
    if (first_log_at < 0 && !strcmp(fmt, "vulkan: first frame presented"))
        first_log_at = submissions;
}
static VkResult submit(VkQueue q, const VkPresentInfoKHR *info) {
    submissions++;
    if (info->pResults) info->pResults[0] = driver_result;
    return driver_result;
}
static PFN_vkQueuePresentKHR p_gdpa(int dev, const char *name) {
    return !strcmp(name, "vkQueuePresentKHR") ? submit : NULL;
}
"""

CASES = r"""
// Only accept a matching tracked extent after the wrapper returns.
// Negative results take precedence over both a capture and a driver success.
static int step(const char *label, int chain, int driver, int expected,
                int expected_captures, int pending, int accepted) {
    uint32_t image = 0;
    VkResult per_chain = 99;
    VkPresentInfoKHR info = { .swapchainCount = 1, .pSwapchains = &chain, .pImageIndices = &image, .pResults = &per_chain };
    driver_result = driver;
    int before = submissions;
    VkResult result = vk_QueuePresentKHR(1, &info);
    bool current = chain == g_sc.sc && width > 0 && height > 0 &&
                   (uint32_t)width == g_sc.window.width && (uint32_t)height == g_sc.window.height &&
                   (result == VK_SUCCESS || result == VK_SUBOPTIMAL_KHR);
    if (current && !first_accepted) first_accepted = submissions;
    if (submissions != before + 1 || per_chain != driver || result != expected ||
        captures != expected_captures || g_vk_capture_now != pending || current != accepted) {
        fprintf(stderr, "%s: submits=%d driver=%d result=%d captures=%d pending=%d current=%d\n",
                label, submissions - before, per_chain, result, captures, g_vk_capture_now, current);
        return 1;
    }
    return 0;
}

int main(void) {
    int errors = 0;
    width = g_sc.window.width = 2560;
    height = g_sc.window.height = 1440;
    g_sc.sc = 7;
    g_vk_capture_now = 1;
    errors += step("first rejected", 7, VK_ERROR_OUT_OF_DATE_KHR, VK_ERROR_OUT_OF_DATE_KHR, 1, 0, 0);
    errors += step("first accepted", 7, VK_SUCCESS, VK_SUCCESS, 1, 0, 1);
    width = 3440;
    g_vk_capture_now = 1;
    errors += step("other chain", 8, VK_SUCCESS, VK_SUCCESS, 1, 1, 0);
    // Even a stale present must reach the driver exactly once to consume its waits.
    errors += step("stale width", 7, VK_SUCCESS, VK_ERROR_OUT_OF_DATE_KHR, 2, 0, 0);
    errors += step("stale suboptimal", 7, VK_SUBOPTIMAL_KHR, VK_ERROR_OUT_OF_DATE_KHR, 2, 0, 0);
    g_sc.window.width = width;
    g_vk_capture_now = 1;
    errors += step("new extent", 7, VK_SUBOPTIMAL_KHR, VK_SUBOPTIMAL_KHR, 3, 0, 1);
    height = 1415;
    errors += step("stale height", 7, VK_SUCCESS, VK_ERROR_OUT_OF_DATE_KHR, 3, 0, 0);
    width = height = 0;
    errors += step("minimized", 7, VK_SUCCESS, VK_SUCCESS, 3, 0, 0);
    width = 2560;
    height = 1440;
    errors += step("return stale", 7, VK_SUCCESS, VK_ERROR_OUT_OF_DATE_KHR, 3, 0, 0);
    g_sc.window.width = width;
    errors += step("return recovered", 7, VK_SUCCESS, VK_SUCCESS, 3, 0, 1);
    // One invalid dimension must not cause a synthetic resize or a valid frame.
    width = 0;
    height = 1415;
    errors += step("zero width", 7, VK_SUCCESS, VK_SUCCESS, 3, 0, 0);
    width = -1;
    errors += step("negative width", 7, VK_SUCCESS, VK_SUCCESS, 3, 0, 0);
    width = 3440;
    height = 0;
    errors += step("zero height", 7, VK_SUCCESS, VK_SUCCESS, 3, 0, 0);
    height = -1;
    errors += step("negative height", 7, VK_SUCCESS, VK_SUCCESS, 3, 0, 0);
    width = 2560;
    height = 1440;
    errors += step("restored", 7, VK_SUCCESS, VK_SUCCESS, 3, 0, 1);

    // Cross a 32-bit tick boundary without sleeping. Schedule on the tracked chain.
    tick_ms = 0xffffff00ULL;
    g_vk_capture_at_n = 3;
    g_vk_capture_at[0] = 1.0;
    g_vk_capture_at[1] = 2.0;
    g_vk_capture_at[2] = 2.5;
    errors += step("clock start", 7, VK_SUCCESS, VK_SUCCESS, 3, 0, 1);
    tick_ms += 999;
    errors += step("one ms early", 7, VK_SUCCESS, VK_SUCCESS, 3, 0, 1);
    tick_ms++;
    errors += step("unrelated at deadline", 8, VK_SUCCESS, VK_SUCCESS, 3, 0, 0);
    width = 3440;
    errors += step("stale at deadline", 7, VK_SUCCESS, VK_ERROR_OUT_OF_DATE_KHR, 4, 0, 0);
    // The capture preceded the stale result. Recovery needs a new accepted submission.
    g_sc.window.width = width;
    tick_ms++;
    errors += step("fresh after deadline", 7, VK_SUCCESS, VK_SUCCESS, 4, 0, 1);
    tick_ms += 1600;
    errors += step("two deadlines missed", 7, VK_SUCCESS, VK_SUCCESS, 5, 0, 1);
    errors += step("pending on next frame", 7, VK_SUCCESS, VK_SUCCESS, 6, 0, 1);
    errors += step("no double capture", 7, VK_SUCCESS, VK_SUCCESS, 6, 0, 1);
    if (g_vk_capture_at[0] || g_vk_capture_at[1] || g_vk_capture_at[2]) errors++;

    width = 2560;
    errors += step("stale driver failure", 7, VK_ERROR_DEVICE_LOST, VK_ERROR_DEVICE_LOST, 6, 0, 0);
    if (first_accepted != 2) errors++;
    // Every present that captured tells frame generation that the frame was slow because of us. Nothing only synchronized.
    if (hitches != captures || syncs || g_present_queue != 1) errors++;
    printf("calls=%d captures=%d first accepted=%d errors=%d\n",
           submissions, captures, first_accepted, errors);
    if (first_log_at == 0) puts("First-frame log preceded the driver result. Count attempts only.");
    return errors != 0;
}
"""




LIFECYCLE_HARNESS = r"""
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define SYSV
#define VK_NULL_HANDLE 0
#define VK_SUCCESS 0
#define VK_SUBOPTIMAL_KHR 1000001003
#define VK_ERROR_OUT_OF_DATE_KHR (-1000001004)
#define VK_ERROR_DEVICE_LOST (-4)
#define VK_ERROR_OUT_OF_HOST_MEMORY (-1)
#define VK_IMAGE_USAGE_TRANSFER_SRC_BIT 1
#define VK_IMAGE_USAGE_TRANSFER_DST_BIT 2
#define VK_IMAGE_LAYOUT_GENERAL 3
#define VK_BUFFER_USAGE_TRANSFER_DST_BIT 2
#define VK_SURFACE_TRANSFORM_IDENTITY_BIT_KHR 1
#define VK_COMPOSITE_ALPHA_OPAQUE_BIT_KHR 1
#define VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO 1
#define VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO 2
#define VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO 3
#define VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO 4
#define VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO 5
#define VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER 6
#define VK_STRUCTURE_TYPE_SUBMIT_INFO 7
#define VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT 2
#define VK_MEMORY_PROPERTY_HOST_COHERENT_BIT 4
#define VK_COMMAND_BUFFER_LEVEL_PRIMARY 0
#define VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT 1
#define VK_ACCESS_MEMORY_WRITE_BIT 1
#define VK_ACCESS_TRANSFER_READ_BIT 2
#define VK_IMAGE_LAYOUT_PRESENT_SRC_KHR 1
#define VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL 2
#define VK_QUEUE_FAMILY_IGNORED (~0u)
#define VK_IMAGE_ASPECT_COLOR_BIT 1
#define VK_PIPELINE_STAGE_ALL_COMMANDS_BIT 1
#define VK_PIPELINE_STAGE_TRANSFER_BIT 2
#define VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT 4
#define VK_FORMAT_R8G8B8A8_UNORM 37
#define VK_FORMAT_R8G8B8A8_SRGB 43

typedef int VkResult, VkFormat, VkMemoryPropertyFlags, VkFlags, VkStructureType, VkImageLayout;
typedef uintptr_t VkDevice, VkPhysicalDevice, VkInstance, VkQueue, VkSwapchainKHR;
typedef uintptr_t VkImage, VkBuffer, VkDeviceMemory, VkCommandPool, VkCommandBuffer, VkSemaphore, VkFence;
typedef uint64_t VkDeviceSize, ULONGLONG;
typedef struct { uint32_t width, height; } VkExtent2D;
typedef struct { uint32_t width, height, depth; } VkExtent3D;
typedef struct { int32_t x, y; } VkOffset2D;
typedef struct { VkOffset2D offset; VkExtent2D extent; } VkRect2D;
typedef struct { int unused; } VkAllocationCallbacks;
typedef struct {
    VkExtent2D imageExtent; VkFormat imageFormat; uint32_t minImageCount;
    int presentMode; VkFlags imageUsage; int preTransform; int compositeAlpha;
} VkSwapchainCreateInfoKHR;
typedef struct {
    uint32_t waitSemaphoreCount; const VkSemaphore *pWaitSemaphores;
    uint32_t swapchainCount; const VkSwapchainKHR *pSwapchains;
    const uint32_t *pImageIndices; VkResult *pResults;
} VkPresentInfoKHR;
typedef struct { VkStructureType sType; VkDeviceSize size; VkFlags usage; } VkBufferCreateInfo;
typedef struct { VkDeviceSize size; uint32_t memoryTypeBits; } VkMemoryRequirements;
typedef struct { VkStructureType sType; VkDeviceSize allocationSize; uint32_t memoryTypeIndex; } VkMemoryAllocateInfo;
typedef struct { VkStructureType sType; uint32_t queueFamilyIndex; } VkCommandPoolCreateInfo;
typedef struct { VkStructureType sType; VkCommandPool commandPool; int level; uint32_t commandBufferCount; } VkCommandBufferAllocateInfo;
typedef struct { VkStructureType sType; VkFlags flags; } VkCommandBufferBeginInfo;
typedef struct { VkFlags aspectMask; uint32_t levelCount, layerCount; } VkImageSubresourceRange;
typedef struct { VkFlags aspectMask; uint32_t layerCount; } VkImageSubresourceLayers;
typedef struct {
    VkStructureType sType; VkFlags srcAccessMask, dstAccessMask; int oldLayout, newLayout;
    uint32_t srcQueueFamilyIndex, dstQueueFamilyIndex; VkImage image; VkImageSubresourceRange subresourceRange;
} VkImageMemoryBarrier;
typedef struct { VkImageSubresourceLayers imageSubresource; VkExtent3D imageExtent; } VkBufferImageCopy;
typedef struct { VkStructureType sType; uint32_t commandBufferCount; const VkCommandBuffer *pCommandBuffers; } VkSubmitInfo;
typedef struct { VkMemoryPropertyFlags propertyFlags; } VkMemoryType;
typedef struct { uint32_t memoryTypeCount; VkMemoryType memoryTypes[4]; } VkPhysicalDeviceMemoryProperties;

typedef VkResult (*PFN_vkCreateSwapchainKHR)(VkDevice, const VkSwapchainCreateInfoKHR *, const VkAllocationCallbacks *, VkSwapchainKHR *);
typedef void (*PFN_vkDestroySwapchainKHR)(VkDevice, VkSwapchainKHR, const VkAllocationCallbacks *);
typedef VkResult (*PFN_vkGetSwapchainImagesKHR)(VkDevice, VkSwapchainKHR, uint32_t *, VkImage *);
typedef VkResult (*PFN_vkAcquireNextImageKHR)(VkDevice, VkSwapchainKHR, uint64_t, VkSemaphore, VkFence, uint32_t *);
typedef VkResult (*PFN_vkQueuePresentKHR)(VkQueue, const VkPresentInfoKHR *);
typedef void (*PFN_vkGetPhysicalDeviceMemoryProperties)(VkPhysicalDevice, VkPhysicalDeviceMemoryProperties *);
typedef VkResult (*PFN_vkQueueWaitIdle)(VkQueue);
typedef VkResult (*PFN_vkCreateBuffer)(VkDevice, const VkBufferCreateInfo *, const VkAllocationCallbacks *, VkBuffer *);
typedef void (*PFN_vkGetBufferMemoryRequirements)(VkDevice, VkBuffer, VkMemoryRequirements *);
typedef VkResult (*PFN_vkAllocateMemory)(VkDevice, const VkMemoryAllocateInfo *, const VkAllocationCallbacks *, VkDeviceMemory *);
typedef VkResult (*PFN_vkBindBufferMemory)(VkDevice, VkBuffer, VkDeviceMemory, VkDeviceSize);
typedef VkResult (*PFN_vkCreateCommandPool)(VkDevice, const VkCommandPoolCreateInfo *, const VkAllocationCallbacks *, VkCommandPool *);
typedef VkResult (*PFN_vkAllocateCommandBuffers)(VkDevice, const VkCommandBufferAllocateInfo *, VkCommandBuffer *);
typedef VkResult (*PFN_vkBeginCommandBuffer)(VkCommandBuffer, const VkCommandBufferBeginInfo *);
typedef void (*PFN_vkCmdPipelineBarrier)(VkCommandBuffer, int, int, int, int, const void *, int, const void *, int, const VkImageMemoryBarrier *);
typedef void (*PFN_vkCmdCopyImageToBuffer)(VkCommandBuffer, VkImage, int, VkBuffer, int, const VkBufferImageCopy *);
typedef VkResult (*PFN_vkEndCommandBuffer)(VkCommandBuffer);
typedef VkResult (*PFN_vkQueueSubmit)(VkQueue, uint32_t, const VkSubmitInfo *, VkFence);
typedef VkResult (*PFN_vkMapMemory)(VkDevice, VkDeviceMemory, VkDeviceSize, VkDeviceSize, int, void **);
typedef void (*PFN_vkUnmapMemory)(VkDevice, VkDeviceMemory);
typedef void (*PFN_vkDestroyCommandPool)(VkDevice, VkCommandPool, const VkAllocationCallbacks *);
typedef void (*PFN_vkDestroyBuffer)(VkDevice, VkBuffer, const VkAllocationCallbacks *);
typedef void (*PFN_vkFreeMemory)(VkDevice, VkDeviceMemory, const VkAllocationCallbacks *);

#define DEV_FN(name) PFN_##name name = (PFN_##name)p_gdpa(g_dev, #name)

static VkDevice g_dev = 100;
static VkPhysicalDevice g_pd = 1;
static VkInstance g_vk_last_instance = 1;
static struct { VkQueue q; uint32_t family; } g_queues[16];
static int g_nqueues;
static struct { VkSwapchainKHR sc; VkFormat fmt; VkExtent2D ext, window; uint32_t n; VkImage img[16]; } g_sc;
static VkQueue g_present_queue;
static bool g_no_image;
static struct { char data_root[260]; } g_opt = { "." };
static int g_vk_capture_now, g_vk_capture_frame, g_vk_capture_at_n;
static double g_vk_capture_at[8];
static long g_presents;
static int win_w = 1280, win_h = 720;
// No --draw-size: the game draws at the size of the window.
static void window_size(int *w, int *h) { *w = win_w; *h = win_h; }
static void window_client_size(int *w, int *h) { *w = win_w; *h = win_h; }
static void window_picture(int cw, int ch, int *x, int *y, int *w, int *h) { abort(); }
static VkResult draw_size_create(const VkSwapchainCreateInfoKHR *ci, VkSwapchainKHR sc, VkExtent2D draw, VkRect2D place) { abort(); }
static void draw_size_destroy(VkSwapchainKHR sc) { (void)sc; }
static int told_new, told_gone, syncs;
static VkQueue sync_queue;
static VkSemaphore sync_signal;
static void frame_gen_swapchain(const VkSwapchainCreateInfoKHR *ci, VkSwapchainKHR sc, VkExtent2D draw, VkRect2D place,
                                const VkImage *images, uint32_t n) { told_new++; }
static void frame_gen_swapchain_gone(VkSwapchainKHR sc) { (void)sc; told_gone++; }
// The real one submits nothing but the semaphores. Here: who asked, and for which semaphore.
static void only_sync(VkQueue q, uint32_t waits, const VkSemaphore *wait, VkSemaphore signal, VkFence fence) {
    (void)waits; (void)wait; (void)fence; syncs++; sync_queue = q; sync_signal = signal;
}
static ULONGLONG GetTickCount64(void) { return 1000; }
static long InterlockedIncrement(long *n) { return ++*n; }
static int InterlockedExchange(int *p, int v) { int o = *p; *p = v; return o; }
static void LOGI(const char *fmt, ...) { (void)fmt; }

static int fail_acquire;
static int fail_get_images, fail_mem_type, fail_alloc_mem, fail_create_pool, fail_submit, fail_map;
static int bad_handle_ops, live_bufs, live_mems, live_pools, live_maps;
static int destroy_sc_calls, present_dev1_calls, present_dev2_calls, present_null_mode;
static VkSwapchainKHR next_sc = 500;
static uint8_t fake_pixels[4 * 4 * 4];

static VkResult m_create_sc(VkDevice d, const VkSwapchainCreateInfoKHR *ci, const VkAllocationCallbacks *a, VkSwapchainKHR *out) {
    (void)d; (void)ci; (void)a; *out = ++next_sc; return VK_SUCCESS;
}
static void m_destroy_sc(VkDevice d, VkSwapchainKHR sc, const VkAllocationCallbacks *a) {
    (void)d; (void)sc; if (a != NULL) bad_handle_ops++; destroy_sc_calls++;
}
static VkResult m_get_images(VkDevice d, VkSwapchainKHR sc, uint32_t *n, VkImage *imgs) {
    (void)d; (void)sc;
    if (fail_get_images) return VK_ERROR_OUT_OF_HOST_MEMORY;
    *n = 2; imgs[0] = 0x101; imgs[1] = 0x102; return VK_SUCCESS;
}
static VkResult m_acquire(VkDevice d, VkSwapchainKHR sc, uint64_t t, VkSemaphore s, VkFence f, uint32_t *idx) {
    (void)d; (void)sc; (void)t; (void)s; (void)f;
    if (fail_acquire) return VK_ERROR_OUT_OF_DATE_KHR;
    *idx = 0; return VK_SUCCESS;
}
static VkResult m_present_dev1(VkQueue q, const VkPresentInfoKHR *pi) { (void)q; (void)pi; present_dev1_calls++; return VK_SUCCESS; }
static VkResult m_present_dev2(VkQueue q, const VkPresentInfoKHR *pi) { (void)q; (void)pi; present_dev2_calls++; return VK_SUCCESS; }
static void m_mem_props(VkPhysicalDevice pd, VkPhysicalDeviceMemoryProperties *mp) {
    (void)pd;
    mp->memoryTypeCount = 2;
    mp->memoryTypes[0].propertyFlags = 0;
    mp->memoryTypes[1].propertyFlags = fail_mem_type ? 0 : (VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT);
}
static VkResult m_wait_idle(VkQueue q) { (void)q; return VK_SUCCESS; }
static VkResult m_create_buf(VkDevice d, const VkBufferCreateInfo *ci, const VkAllocationCallbacks *a, VkBuffer *b) {
    (void)d; (void)a; if (ci->size == 0) { bad_handle_ops++; return VK_ERROR_OUT_OF_HOST_MEMORY; }
    *b = 0xB01; live_bufs++; return VK_SUCCESS;
}
static void m_buf_reqs(VkDevice d, VkBuffer b, VkMemoryRequirements *mr) { (void)d; (void)b; mr->size = 64; mr->memoryTypeBits = 0x3; }
static VkResult m_alloc_mem(VkDevice d, const VkMemoryAllocateInfo *ai, const VkAllocationCallbacks *a, VkDeviceMemory *m) {
    (void)d; (void)a; if (ai->memoryTypeIndex >= 2) { bad_handle_ops++; return VK_ERROR_OUT_OF_HOST_MEMORY; }
    if (fail_alloc_mem) return VK_ERROR_OUT_OF_HOST_MEMORY;
    *m = 0xA01; live_mems++; return VK_SUCCESS;
}
static VkResult m_bind_buf(VkDevice d, VkBuffer b, VkDeviceMemory m, VkDeviceSize o) {
    (void)d; (void)o; if (b != 0xB01 || m != 0xA01) bad_handle_ops++; return VK_SUCCESS;
}
static VkResult m_create_pool(VkDevice d, const VkCommandPoolCreateInfo *ci, const VkAllocationCallbacks *a, VkCommandPool *p) {
    (void)d; (void)ci; (void)a; if (fail_create_pool) return VK_ERROR_OUT_OF_HOST_MEMORY;
    *p = 0xC01; live_pools++; return VK_SUCCESS;
}
static VkResult m_alloc_cb(VkDevice d, const VkCommandBufferAllocateInfo *ai, VkCommandBuffer *cb) {
    (void)d; if (ai->commandPool != 0xC01) bad_handle_ops++; *cb = 0xD01; return VK_SUCCESS;
}
static VkResult m_begin_cb(VkCommandBuffer cb, const VkCommandBufferBeginInfo *bi) { (void)cb; (void)bi; return VK_SUCCESS; }
static void m_barrier(VkCommandBuffer cb, int a, int b, int c, int d, const void *e, int f, const void *g, int h, const VkImageMemoryBarrier *i) {
    (void)cb;(void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g;(void)h;(void)i;
}
static void m_copy_img(VkCommandBuffer cb, VkImage img, int l, VkBuffer b, int n, const VkBufferImageCopy *r) {
    (void)cb;(void)img;(void)l;(void)b;(void)n;(void)r;
}
static VkResult m_end_cb(VkCommandBuffer cb) { (void)cb; return VK_SUCCESS; }
static VkResult m_submit(VkQueue q, uint32_t n, const VkSubmitInfo *si, VkFence f) {
    (void)q;(void)n;(void)si;(void)f; return fail_submit ? VK_ERROR_DEVICE_LOST : VK_SUCCESS;
}
static VkResult m_map(VkDevice d, VkDeviceMemory m, VkDeviceSize o, VkDeviceSize s, int f, void **p) {
    (void)d;(void)o;(void)s;(void)f; if (m != 0xA01) bad_handle_ops++;
    if (fail_map) return VK_ERROR_OUT_OF_HOST_MEMORY;
    *p = fake_pixels; live_maps++; return VK_SUCCESS;
}
static void m_unmap(VkDevice d, VkDeviceMemory m) { (void)d; if (m != 0xA01) bad_handle_ops++; live_maps--; }
static void m_destroy_pool(VkDevice d, VkCommandPool p, const VkAllocationCallbacks *a) { (void)d;(void)a; if (p != 0xC01) bad_handle_ops++; live_pools--; }
static void m_destroy_buf(VkDevice d, VkBuffer b, const VkAllocationCallbacks *a) { (void)d;(void)a; if (b != 0xB01) bad_handle_ops++; live_bufs--; }
static void m_free_mem(VkDevice d, VkDeviceMemory m, const VkAllocationCallbacks *a) { (void)d;(void)a; if (m != 0xA01) bad_handle_ops++; live_mems--; }

static void *p_gipa(VkInstance inst, const char *name) {
    (void)inst;
    return !strcmp(name, "vkGetPhysicalDeviceMemoryProperties") ? (void *)m_mem_props : NULL;
}
static void *p_gdpa(VkDevice dev, const char *name) {
    if (!strcmp(name, "vkCreateSwapchainKHR")) return (void *)m_create_sc;
    if (!strcmp(name, "vkDestroySwapchainKHR")) return (void *)m_destroy_sc;
    if (!strcmp(name, "vkGetSwapchainImagesKHR")) return (void *)m_get_images;
    if (!strcmp(name, "vkAcquireNextImageKHR")) return (void *)m_acquire;
    if (!strcmp(name, "vkQueuePresentKHR")) {
        if (present_null_mode) return NULL;
        return dev == 200 ? (void *)m_present_dev2 : (void *)m_present_dev1;
    }
    if (!strcmp(name, "vkQueueWaitIdle")) return (void *)m_wait_idle;
    if (!strcmp(name, "vkCreateBuffer")) return (void *)m_create_buf;
    if (!strcmp(name, "vkGetBufferMemoryRequirements")) return (void *)m_buf_reqs;
    if (!strcmp(name, "vkAllocateMemory")) return (void *)m_alloc_mem;
    if (!strcmp(name, "vkBindBufferMemory")) return (void *)m_bind_buf;
    if (!strcmp(name, "vkCreateCommandPool")) return (void *)m_create_pool;
    if (!strcmp(name, "vkAllocateCommandBuffers")) return (void *)m_alloc_cb;
    if (!strcmp(name, "vkBeginCommandBuffer")) return (void *)m_begin_cb;
    if (!strcmp(name, "vkCmdPipelineBarrier")) return (void *)m_barrier;
    if (!strcmp(name, "vkCmdCopyImageToBuffer")) return (void *)m_copy_img;
    if (!strcmp(name, "vkEndCommandBuffer")) return (void *)m_end_cb;
    if (!strcmp(name, "vkQueueSubmit")) return (void *)m_submit;
    if (!strcmp(name, "vkMapMemory")) return (void *)m_map;
    if (!strcmp(name, "vkUnmapMemory")) return (void *)m_unmap;
    if (!strcmp(name, "vkDestroyCommandPool")) return (void *)m_destroy_pool;
    if (!strcmp(name, "vkDestroyBuffer")) return (void *)m_destroy_buf;
    if (!strcmp(name, "vkFreeMemory")) return (void *)m_free_mem;
    return NULL;
}
"""

LIFECYCLE_CASES = r"""
int main(void) {
    int errors = 0;
    VkSwapchainCreateInfoKHR ci = { {1280, 720}, VK_FORMAT_R8G8B8A8_UNORM, 2, 0, 0, 0, 0 };
    VkSwapchainKHR sc1 = 0, sc2 = 0;
    if (vk_CreateSwapchainKHR(100, &ci, NULL, &sc1) != VK_SUCCESS || g_sc.sc != sc1 || g_sc.n != 2) errors++;

    // Failed vkGetSwapchainImagesKHR must leave g_sc.n == 0 (never stale handles from sc1).
    fail_get_images = 1;
    if (vk_CreateSwapchainKHR(100, &ci, NULL, &sc2) != VK_SUCCESS || g_sc.sc != sc2 || g_sc.n != 0) errors++;
    fail_get_images = 0;

    // Destroying an unrelated swapchain keeps tracked g_sc intact; destroying tracked sc2 makes it no swapchain:
    // every use of g_sc asks for its handle first. Frame generation is told about both, and about each new one.
    VkAllocationCallbacks dummy_alloc = {0};
    vk_DestroySwapchainKHR(100, sc1, &dummy_alloc);
    if (g_sc.sc != sc2) errors++;
    vk_DestroySwapchainKHR(100, sc2, &dummy_alloc);
    if (g_sc.sc != 0 || destroy_sc_calls != 2 || told_gone != 2 || told_new != 2) errors++;
    win_w = 2560; win_h = 1440;
    uint32_t idx = 99;
    if (vk_AcquireNextImageKHR(100, sc2, 0, 0, 0, &idx) != VK_SUCCESS || idx != 0) errors++;

    // Device switch refreshes vkQueuePresentKHR pointer; missing function returns VK_ERROR_DEVICE_LOST.
    uint32_t img = 0;
    VkSemaphore engine_waits = 0x51;
    VkPresentInfoKHR pi = { .waitSemaphoreCount = 1, .pWaitSemaphores = &engine_waits,
                            .swapchainCount = 1, .pSwapchains = &sc2, .pImageIndices = &img };
    g_dev = 100;
    if (vk_QueuePresentKHR(1, &pi) != VK_SUCCESS || present_dev1_calls != 1) errors++;
    g_dev = 200;
    if (vk_QueuePresentKHR(1, &pi) != VK_SUCCESS || present_dev2_calls != 1) errors++;
    g_dev = 300; present_null_mode = 1;
    if (vk_QueuePresentKHR(1, &pi) != VK_ERROR_DEVICE_LOST) errors++;
    present_null_mode = 0; g_dev = 100;

    // An acquire that failed signals the semaphore of the engine on the queue of the last present, and the present
    // of that frame only waits: it does not reach the driver. The next frame is a normal one again.
    fail_acquire = 1;
    if (vk_AcquireNextImageKHR(100, sc2, 0, 0x52, 0, &idx) != VK_ERROR_OUT_OF_DATE_KHR ||
        syncs != 1 || sync_queue != 1 || sync_signal != 0x52) errors++;
    if (vk_QueuePresentKHR(1, &pi) != VK_ERROR_OUT_OF_DATE_KHR || syncs != 2 || sync_signal != 0 || present_dev1_calls != 1) errors++;
    fail_acquire = 0;
    if (vk_AcquireNextImageKHR(100, sc2, 0, 0x52, 0, &idx) != VK_SUCCESS || syncs != 2) errors++;
    if (vk_QueuePresentKHR(1, &pi) != VK_SUCCESS || present_dev1_calls != 2) errors++;

    // A new device starts with nothing of the earlier one: no queue for only_sync, no swapchain, no failed frame.
    g_queues[0].q = 7; g_nqueues = 1; g_sc.sc = sc1; g_sc.n = 2; g_no_image = true;
    reset_device_state();
    if (g_nqueues || g_sc.sc || g_sc.n || g_present_queue || g_no_image) errors++;
    fail_acquire = 1;
    if (vk_AcquireNextImageKHR(100, sc2, 0, 0x52, 0, &idx) != VK_ERROR_OUT_OF_DATE_KHR || syncs != 2) errors++;
    fail_acquire = 0;
    if (vk_AcquireNextImageKHR(100, sc2, 0, 0x52, 0, &idx) != VK_SUCCESS) errors++;

    // capture() fault injection: zero extent, missing memory type, alloc/pool/submit/map failures, and clean success.
    g_sc.sc = sc1; g_sc.n = 1; g_sc.img[0] = 0x101; g_sc.fmt = VK_FORMAT_R8G8B8A8_UNORM;
    g_sc.ext = (VkExtent2D){0, 4}; capture(1, 0, 1);
    g_sc.ext = (VkExtent2D){4, 4};
    fail_mem_type = 1; capture(1, 0, 2); fail_mem_type = 0;
    fail_alloc_mem = 1; capture(1, 0, 3); fail_alloc_mem = 0;
    fail_create_pool = 1; capture(1, 0, 4); fail_create_pool = 0;
    fail_submit = 1; capture(1, 0, 5); fail_submit = 0;
    fail_map = 1; capture(1, 0, 6); fail_map = 0;
    capture(1, 0, 7);
    if (bad_handle_ops || live_bufs || live_mems || live_pools || live_maps) errors++;

    // vk_astc.c mip() shift safety for level >= 32
    if (mip(1024, 0) != 1024 || mip(1024, 10) != 1 || mip(1024, 32) != 1 || mip(1024, 63) != 1) errors++;
    printf("lifecycle_errors=%d bad_ops=%d leaks=%d/%d/%d/%d\n",
           errors, bad_handle_ops, live_bufs, live_mems, live_pools, live_maps);
    return errors != 0;
}
"""


def find_clang():
    compiler = shutil.which("clang")
    if compiler is None:
        llvm_clang = Path("C:/Program Files/LLVM/bin/clang.exe")
        if llvm_clang.is_file():
            compiler = str(llvm_clang)
    return compiler


class PresentationTest(unittest.TestCase):
    def test_failed_present_and_recovery(self):
        compiler = find_clang()
        self.assertIsNotNone(compiler, "Clang is required")
        source = (Path(__file__).resolve().parents[1] / "src" / "vulkan.c").read_text(encoding="utf-8")
        program = "\n".join((HARNESS, NEIGHBOURS, function(source, "static bool swapchain_size_changed("),
                             function(source, "static SYSV VkResult vk_QueuePresentKHR("), CASES))
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        with tempfile.TemporaryDirectory() as directory:
            exe = Path(directory) / "presentation_test.exe"
            subprocess.run([compiler, "-std=c17", "-O2", "-x", "c", "-", "-o", str(exe)],
                           input=program, text=True, check=True, cwd=directory, creationflags=flags)
            run = subprocess.run([str(exe)], capture_output=True, text=True,
                                 cwd=directory, creationflags=flags)
            self.assertEqual(run.returncode, 0, run.stderr + run.stdout)
            print(run.stdout.strip())

    def test_swapchain_lifecycle_and_capture_safety(self):
        compiler = find_clang()
        self.assertIsNotNone(compiler, "Clang is required")
        src_dir = Path(__file__).resolve().parents[1] / "src"
        vk_src = (src_dir / "vulkan.c").read_text(encoding="utf-8")
        astc_src = (src_dir / "vk_astc.c").read_text(encoding="utf-8")
        mip_line = [ln for ln in astc_src.splitlines() if ln.startswith("static uint32_t mip(")]
        self.assertEqual(len(mip_line), 1, "Review changed vk_astc.c mip()")
        program = "\n".join((
            LIFECYCLE_HARNESS,
            NEIGHBOURS,
            function(vk_src, "static bool swapchain_size_changed("),
            function(vk_src, "static SYSV VkResult vk_CreateSwapchainKHR("),
            function(vk_src, "static SYSV void vk_DestroySwapchainKHR("),
            function(vk_src, "static void reset_device_state(void) {"),
            function(vk_src, "static SYSV VkResult vk_AcquireNextImageKHR("),
            function(vk_src, "static uint32_t find_mem("),
            function(vk_src, "static void capture_image("),
            function(vk_src, "static void capture("),
            function(vk_src, "static SYSV VkResult vk_QueuePresentKHR("),
            mip_line[0],
            LIFECYCLE_CASES,
        ))
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        with tempfile.TemporaryDirectory() as directory:
            exe = Path(directory) / "lifecycle_test.exe"
            subprocess.run([compiler, "-std=c17", "-O2", "-D_CRT_SECURE_NO_WARNINGS", "-x", "c", "-", "-o", str(exe)],
                           input=program, text=True, check=True, cwd=directory, creationflags=flags)
            run_res = subprocess.run([str(exe)], capture_output=True, text=True,
                                     cwd=directory, creationflags=flags)
            self.assertEqual(run_res.returncode, 0, run_res.stderr + run_res.stdout)
            print(run_res.stdout.strip())


if __name__ == "__main__":
    unittest.main()
