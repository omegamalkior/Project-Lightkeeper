// --draw-size WxH: the game draws at a size that is not that of the window, such as 3840x2160 on a screen of 1920x1080.
//
// A swapchain of Windows always has the size of the window. So the game gets images of our own as those of the
// swapchain, one for each real one and with the same index. When it presents one, it is copied into the real image,
// made larger or smaller with a linear filter, with black bars if the shape is another one.
//
// Our images need no semaphore of their own: the game waits for the real image of the same index before it draws, and
// that one is free only after the copy from ours.
#include "vk_draw_size.h"
#include "common.h"
#include <string.h>

typedef struct {
    VkImage ours, real;
    VkDeviceMemory mem;
    VkCommandBuffer cb;
    VkSemaphore copied;
    VkFence done;
} picture;
typedef struct {
    VkSwapchainKHR sc;
    VkExtent2D draw;
    VkRect2D place;    // of the picture in the window
    VkExtent2D window;
    VkCommandPool pool;
    uint32_t n;
    VkImage images[16];
    picture p[16];
} chain;

static chain g_chains[4];  // the game makes the new one before it destroys the old one
static VkPhysicalDevice g_pd;
static VkDevice g_dev;
static VkInstance g_inst;
static PFN_vkGetInstanceProcAddr g_gipa;
static PFN_vkGetDeviceProcAddr g_gdpa;
#define DEV_FN(name) PFN_##name name = (PFN_##name)g_gdpa(g_dev, #name)

void draw_size_device(VkPhysicalDevice pd, VkDevice dev, VkInstance inst, PFN_vkGetInstanceProcAddr gipa, PFN_vkGetDeviceProcAddr gdpa) {
    g_pd = pd; g_dev = dev; g_inst = inst; g_gipa = gipa; g_gdpa = gdpa;
}

static chain *find(VkSwapchainKHR sc) {
    for (int i = 0; sc && i < 4; i++) if (g_chains[i].sc == sc) return &g_chains[i];
    return NULL;
}

static bool memory_type(uint32_t bits, uint32_t *type) {
    PFN_vkGetPhysicalDeviceMemoryProperties get = (void *)g_gipa(g_inst, "vkGetPhysicalDeviceMemoryProperties");
    VkPhysicalDeviceMemoryProperties mp;
    get(g_pd, &mp);
    for (*type = 0; *type < mp.memoryTypeCount; ++*type)
        if (bits & 1u << *type && mp.memoryTypes[*type].propertyFlags & VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT) return true;
    return false;
}

VkResult draw_size_create(const VkSwapchainCreateInfoKHR *ci, VkSwapchainKHR sc, VkExtent2D draw, VkRect2D place) {
    DEV_FN(vkGetSwapchainImagesKHR); DEV_FN(vkCreateImage); DEV_FN(vkGetImageMemoryRequirements); DEV_FN(vkAllocateMemory);
    DEV_FN(vkBindImageMemory); DEV_FN(vkCreateSemaphore); DEV_FN(vkCreateFence);
    chain *c = NULL;
    for (int i = 0; i < 4 && !c; i++) if (!g_chains[i].sc) c = &g_chains[i];
    VkImage real[16];
    uint32_t n = 16;
    if (!c || vkGetSwapchainImagesKHR(g_dev, sc, &n, real)) return VK_ERROR_INITIALIZATION_FAILED;
    *c = (chain){ .sc = sc, .draw = draw, .place = place, .window = ci->imageExtent, .n = n };
    VkImageCreateInfo ii = { VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO };
    ii.imageType = VK_IMAGE_TYPE_2D;
    ii.format = ci->imageFormat;
    ii.extent = (VkExtent3D){ draw.width, draw.height, 1 };
    ii.mipLevels = 1; ii.arrayLayers = ci->imageArrayLayers; ii.samples = VK_SAMPLE_COUNT_1_BIT;
    ii.usage = ci->imageUsage | VK_IMAGE_USAGE_TRANSFER_SRC_BIT;
    ii.sharingMode = ci->imageSharingMode;
    ii.queueFamilyIndexCount = ci->queueFamilyIndexCount; ii.pQueueFamilyIndices = ci->pQueueFamilyIndices;
    VkSemaphoreCreateInfo si = { VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO };
    VkFenceCreateInfo fi = { VK_STRUCTURE_TYPE_FENCE_CREATE_INFO, NULL, VK_FENCE_CREATE_SIGNALED_BIT };
    VkResult r = VK_SUCCESS;
    for (uint32_t i = 0; i < n && !r; i++) {
        picture *p = &c->p[i];
        p->real = real[i];
        if ((r = vkCreateImage(g_dev, &ii, NULL, &p->ours))) break;
        c->images[i] = p->ours;
        VkMemoryRequirements mr;
        vkGetImageMemoryRequirements(g_dev, p->ours, &mr);
        VkMemoryAllocateInfo ai = { VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, NULL, mr.size, 0 };
        if (!memory_type(mr.memoryTypeBits, &ai.memoryTypeIndex)) r = VK_ERROR_OUT_OF_DEVICE_MEMORY;
        if (!r) r = vkAllocateMemory(g_dev, &ai, NULL, &p->mem);
        if (!r) r = vkBindImageMemory(g_dev, p->ours, p->mem, 0);
        if (!r) r = vkCreateSemaphore(g_dev, &si, NULL, &p->copied);
        if (!r) r = vkCreateFence(g_dev, &fi, NULL, &p->done);
    }
    LOGI("draw size: the game draws %ux%u, shown as %ux%u in a window of %ux%u, %u images = %d", draw.width, draw.height,
         place.extent.width, place.extent.height, c->window.width, c->window.height, n, r);
    if (r) draw_size_destroy(sc);
    return r;
}

const VkImage *draw_size_images(VkSwapchainKHR sc, uint32_t *n) {
    chain *c = find(sc);
    if (c) *n = c->n;
    return c ? c->images : NULL;
}

static VkImageMemoryBarrier change(VkImage image, VkImageLayout from, VkImageLayout to, VkAccessFlags before, VkAccessFlags after) {
    VkImageMemoryBarrier b = { VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER, NULL, before, after, from, to,
                               VK_QUEUE_FAMILY_IGNORED, VK_QUEUE_FAMILY_IGNORED, image, { VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1 } };
    return b;
}

// The commands of a picture are always the same, so they are recorded once
static VkResult record(chain *c, picture *p, uint32_t family) {
    DEV_FN(vkCreateCommandPool); DEV_FN(vkAllocateCommandBuffers); DEV_FN(vkBeginCommandBuffer); DEV_FN(vkCmdPipelineBarrier);
    DEV_FN(vkCmdClearColorImage); DEV_FN(vkCmdBlitImage); DEV_FN(vkEndCommandBuffer);
    VkResult r;
    VkCommandPoolCreateInfo pi = { VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO, NULL, 0, family };
    if (!c->pool && (r = vkCreateCommandPool(g_dev, &pi, NULL, &c->pool))) return r;
    VkCommandBufferAllocateInfo ai = { VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO, NULL, c->pool, VK_COMMAND_BUFFER_LEVEL_PRIMARY, 1 };
    VkCommandBuffer cb;
    if ((r = vkAllocateCommandBuffers(g_dev, &ai, &cb))) return r;
    VkCommandBufferBeginInfo bi = { VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO };
    vkBeginCommandBuffer(cb, &bi);
    const VkImageLayout shown = VK_IMAGE_LAYOUT_PRESENT_SRC_KHR, from = VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, to = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL;
    const VkPipelineStageFlags copy = VK_PIPELINE_STAGE_TRANSFER_BIT;
    VkImageMemoryBarrier start[2] = { change(p->ours, shown, from, 0, VK_ACCESS_TRANSFER_READ_BIT),
                                      change(p->real, VK_IMAGE_LAYOUT_UNDEFINED, to, 0, VK_ACCESS_TRANSFER_WRITE_BIT) };
    vkCmdPipelineBarrier(cb, copy, copy, 0, 0, NULL, 0, NULL, 2, start);  // the submit waits for the game at this stage
    if (c->place.extent.width != c->window.width || c->place.extent.height != c->window.height) {
        VkClearColorValue black = { { 0, 0, 0, 1 } };
        vkCmdClearColorImage(cb, p->real, to, &black, 1, &start[1].subresourceRange);
        VkImageMemoryBarrier cleared = change(p->real, to, to, VK_ACCESS_TRANSFER_WRITE_BIT, VK_ACCESS_TRANSFER_WRITE_BIT);
        vkCmdPipelineBarrier(cb, copy, copy, 0, 0, NULL, 0, NULL, 1, &cleared);
    }
    int32_t x = c->place.offset.x, y = c->place.offset.y;
    VkImageBlit whole = { .srcSubresource = { VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1 }, .dstSubresource = { VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1 } };
    whole.srcOffsets[1] = (VkOffset3D){ (int32_t)c->draw.width, (int32_t)c->draw.height, 1 };
    whole.dstOffsets[0] = (VkOffset3D){ x, y, 0 };
    whole.dstOffsets[1] = (VkOffset3D){ x + (int32_t)c->place.extent.width, y + (int32_t)c->place.extent.height, 1 };
    vkCmdBlitImage(cb, p->ours, from, p->real, to, 1, &whole, VK_FILTER_LINEAR);
    VkImageMemoryBarrier end[2] = { change(p->ours, from, shown, 0, 0), change(p->real, to, shown, VK_ACCESS_TRANSFER_WRITE_BIT, 0) };
    vkCmdPipelineBarrier(cb, copy, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, 0, 0, NULL, 0, NULL, 2, end);
    if ((r = vkEndCommandBuffer(cb))) return r;
    p->cb = cb;
    return VK_SUCCESS;
}

bool draw_size_present(VkQueue q, uint32_t family, const VkPresentInfoKHR *pi, VkPresentInfoKHR *mine) {
    chain *c = pi->swapchainCount == 1 ? find(pi->pSwapchains[0]) : NULL;
    if (!c || pi->pImageIndices[0] >= c->n || pi->waitSemaphoreCount > 8) return false;
    DEV_FN(vkWaitForFences); DEV_FN(vkResetFences); DEV_FN(vkQueueSubmit);
    picture *p = &c->p[pi->pImageIndices[0]];
    VkResult r = p->cb ? VK_SUCCESS : record(c, p, family);
    if (!r) r = vkWaitForFences(g_dev, 1, &p->done, VK_TRUE, UINT64_MAX);  // long done: its image has been shown since
    if (!r) r = vkResetFences(g_dev, 1, &p->done);
    if (!r) {
        VkPipelineStageFlags at[8];
        for (int i = 0; i < 8; i++) at[i] = VK_PIPELINE_STAGE_TRANSFER_BIT;
        VkSubmitInfo si = { VK_STRUCTURE_TYPE_SUBMIT_INFO, NULL, pi->waitSemaphoreCount, pi->pWaitSemaphores, at, 1, &p->cb, 1, &p->copied };
        r = vkQueueSubmit(q, 1, &si, p->done);
    }
    if (r) {
        static bool told;
        if (!told) LOGE("draw size: the picture could not be copied (%d)", r);
        told = true;
        return false;
    }
    *mine = *pi;
    mine->waitSemaphoreCount = 1;
    mine->pWaitSemaphores = &p->copied;
    return true;
}

void draw_size_destroy(VkSwapchainKHR sc) {
    chain *c = find(sc);
    if (!c) return;
    DEV_FN(vkWaitForFences); DEV_FN(vkDestroyFence); DEV_FN(vkDestroySemaphore); DEV_FN(vkDestroyImage); DEV_FN(vkFreeMemory);
    DEV_FN(vkDestroyCommandPool);
    for (uint32_t i = 0; i < c->n; i++) {
        picture *p = &c->p[i];
        if (p->done) vkWaitForFences(g_dev, 1, &p->done, VK_TRUE, 1000000000);
        vkDestroyFence(g_dev, p->done, NULL);
        vkDestroySemaphore(g_dev, p->copied, NULL);
        vkDestroyImage(g_dev, p->ours, NULL);
        vkFreeMemory(g_dev, p->mem, NULL);
    }
    vkDestroyCommandPool(g_dev, c->pool, NULL);
    *c = (chain){ 0 };
}
