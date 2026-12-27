// Follows what the game makes and records in Vulkan, to find the engine's pass of vectors and its temporal scaler.
// Only with --upscale fsr3-* (fsr3_game.c) or --dump-frame (frame_dump.c); else the game gets the driver's functions.
#pragma once
#include "common.h"
#define VK_NO_PROTOTYPES
#include <vulkan/vulkan.h>

enum { SLOTS = 5, ATTACHMENTS = 9 };
typedef struct { VkFormat format; uint32_t w, h, mips, layers; VkImageUsageFlags usage; } image_info;
typedef struct { VkImage image; VkFormat format; uint32_t mip, layer; } view_info;
typedef struct { uint32_t n; VkFormat format[ATTACHMENTS]; VkImageLayout last[ATTACHMENTS]; VkAttachmentStoreOp store[ATTACHMENTS]; } pass_info;
typedef struct { uint32_t n; VkImageView view[ATTACHMENTS]; } target_info;
typedef struct { VkDescriptorType type; VkImageView view; VkImageLayout layout; VkBuffer buffer; VkDeviceSize offset; } slot_info;
typedef struct { slot_info s[SLOTS]; uint64_t dynamic; } set_info;
// What one thread is recording. The engine records a command buffer on one thread.
typedef struct {
    VkCommandBuffer cb;
    bool scaler, have_set;     // the temporal scaler's pipeline is bound; set 1 is known
    set_info set;              // set 1: 0 constants, 1 and 2 colour, 3 the last picture, 4 distance
    VkDeviceSize dynamic;      // added to the offset of the constants
    pass_info pass;
    target_info target;
    bool in_pass, drawn;       // drawn: the scaler, in this pass
} recording;

void *vk_follow_hook(const char *name, void *fn, bool sysv);  // sysv: fn is one of the loader's own
bool follow_view(VkImageView view, view_info *v, image_info *i);
VkDeviceSize follow_constants(const recording *t);            // where the scaler's constants start in set.s[0].buffer
const void *follow_read(VkBuffer b, VkDeviceSize at, size_t n);  // where the game has this part of a buffer mapped, or NULL
int follow_vectors(const pass_info *p, int *depth);           // the attachment with vectors, or -1

extern void (*follow_submit)(VkQueue q, uint32_t n, const VkSubmitInfo *si);  // told of what the game submits

// frame_dump.c
extern int g_frame_dump_n;
bool frame_dump_active(void);
void frame_dump_pass(VkCommandBuffer cb, const recording *t);
void frame_dump_present(void);
void frame_dump_device(VkPhysicalDevice pd, VkDevice dev, VkInstance inst, PFN_vkGetInstanceProcAddr gipa, PFN_vkGetDeviceProcAddr gdpa);
