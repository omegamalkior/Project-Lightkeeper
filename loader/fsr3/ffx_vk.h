// The small Vulkan backend that AMD's code needs (its own serves all its effects and wants its shader compiler): used by fsr3_vk.cpp and framegen_vk.cpp.
// Our images stay in VK_IMAGE_LAYOUT_GENERAL, and every job waits for the one before.
#pragma once
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifndef VK_NO_PROTOTYPES
#define VK_NO_PROTOTYPES
#endif
#include <vulkan/vulkan.h>
#include <FidelityFX/host/ffx_interface.h>

#define FFX_INSTANCE_FUNCTIONS(X) X(GetPhysicalDeviceMemoryProperties) X(GetPhysicalDeviceProperties)
#define FFX_DEVICE_FUNCTIONS(X) X(CreateImage) X(DestroyImage) X(GetImageMemoryRequirements) X(BindImageMemory) X(CreateImageView) X(DestroyImageView) \
    X(CreateBuffer) X(DestroyBuffer) X(GetBufferMemoryRequirements) X(BindBufferMemory) X(AllocateMemory) X(FreeMemory) X(MapMemory) \
    X(CreateSampler) X(DestroySampler) X(CreateShaderModule) X(DestroyShaderModule) X(CreateDescriptorSetLayout) X(DestroyDescriptorSetLayout) \
    X(CreatePipelineLayout) X(DestroyPipelineLayout) X(CreateComputePipelines) X(DestroyPipeline) X(CreateDescriptorPool) X(DestroyDescriptorPool) \
    X(ResetDescriptorPool) X(AllocateDescriptorSets) X(UpdateDescriptorSets) X(CmdPipelineBarrier) X(CmdClearColorImage) \
    X(CmdCopyBufferToImage) X(CmdCopyImage) X(CmdFillBuffer) X(CmdBindPipeline) X(CmdBindDescriptorSets) X(CmdDispatch)

struct ffx_binding { int kind; const wchar_t *name; uint32_t slot; };  // kind: 0 texture read, 1 texture written, 2 constants, 3 buffer read, 4 buffer written
struct ffx_shader { uint32_t pass; const uint32_t *code; size_t size; ffx_binding bindings[20]; };
struct ffx_guest { VkImageView view; VkImageLayout layout; VkImage image; };  // a texture from outside. image: only for what AMD's code copies

enum { RESOURCES = 160, FIRST_GUEST = 128, MIPS = 13, JOBS = 96, SLOTS = 8, CONSTANTS = 16384, UPLOAD = 4096, SETS = 48, BINDINGS = 20 };
struct ffx_resource {
    VkImage image; VkDeviceMemory memory; VkImageView view, mips[MIPS]; VkImageLayout layout;
    VkBuffer buffer;  // instead of an image
    FfxResourceDescription d;
    uint32_t upload_at, upload_size;  // first contents, waiting in the upload buffer
};
struct ffx_mapped { VkBuffer buffer; VkDeviceMemory memory; uint8_t *at; };
struct ffx_slot { VkDescriptorPool pool; ffx_mapped constants; uint32_t used; };
struct ffx_vk {
#define X(n) PFN_vk##n n;
    FFX_INSTANCE_FUNCTIONS(X) FFX_DEVICE_FUNCTIONS(X)
#undef X
    VkDevice device; VkPhysicalDeviceMemoryProperties memory; uint32_t align;
    void (*message)(const char *);
    // The shader of a pass. False: there is none for these options. NULL in it: a pass that is never scheduled
    bool (*shader)(FfxEffect effect, FfxPass pass, uint32_t options, const ffx_shader **out);
    ffx_resource r[RESOURCES]; uint32_t nguests;
    VkSampler samplers[2];
    ffx_mapped upload; uint32_t upload_used; bool fresh;
    ffx_slot slots[SLOTS]; uint32_t nslots, now;
    FfxGpuJobDescription jobs[JOBS]; uint32_t njobs;
    uint64_t bytes;  // memory of the card in use
    bool failed;
};
FfxErrorCode ffx_vk_fail(ffx_vk *f, const char *what, int code);
// After calloc. linear_first: the order of the two samplers in the shaders
bool ffx_vk_start(ffx_vk *f, PFN_vkGetInstanceProcAddr gipa, VkInstance instance, VkPhysicalDevice gpu, PFN_vkGetDeviceProcAddr gdpa, VkDevice device,
                  uint32_t in_flight, bool linear_first, void (*message)(const char *));
void ffx_vk_interface(ffx_vk *f, FfxInterface *b);  // what AMD's code calls
int ffx_vk_create(ffx_vk *f, const FfxCreateResourceDescription *d);  // one of the textures that AMD's code leaves to the caller, 0 if it fails
FfxResource ffx_vk_own(ffx_vk *f, int i);  // it, to give it to AMD's code
void ffx_vk_begin(ffx_vk *f);  // before the first pass of a frame
void ffx_vk_end(ffx_vk *f);    // after the last
void ffx_vk_stop(ffx_vk *f);   // everything but the memory of f
