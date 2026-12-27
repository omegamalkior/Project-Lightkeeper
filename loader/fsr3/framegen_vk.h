// AMD's frame generation of FSR 3.1 (optical flow and frame interpolation, loader/fsr3/amd) on a Vulkan device that belongs to somebody else:
// from the last picture and this one it makes the one in the middle. Showing them is up to the caller. See docs/frame_generation.md.
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include <vulkan/vulkan.h>
#ifdef __cplusplus
extern "C" {
#endif
typedef struct framegen framegen;
typedef struct { VkImage image; VkImageView view; VkImageLayout layout; } framegen_image;  // the layout it has when the commands run; it keeps it
typedef struct {
    framegen_image shown;          // the picture for the screen, of the format given to framegen_create
    framegen_image scene;          // the same without the interface (texts, bars), or all 0. Of the same format, with TRANSFER_SRC
    framegen_image depth, motion;  // at the size of the world: near = 1; "where it was minus where it is", without jitter
    framegen_image output;         // storage image, VK_IMAGE_LAYOUT_GENERAL
    float jitter_x, jitter_y;      // as in fsr3_frame
    float motion_x, motion_y;      // what turns the vectors into pixels of the world
    float near_plane, far_plane, fov_y, frame_ms;
    bool reset;                    // the picture has nothing to do with the last one: the output is this picture again
} framegen_frame;
// The device needs shaderStorageImageExtendedFormats, shaderStorageImageReadWithoutFormat and shaderStorageImageWriteWithoutFormat. in_flight: frames that
// the GPU can still be working on when a new one is recorded. NULL if something fails (the reason goes to message).
framegen *framegen_create(PFN_vkGetInstanceProcAddr gipa, VkInstance instance, VkPhysicalDevice gpu, PFN_vkGetDeviceProcAddr gdpa, VkDevice device,
                          uint32_t world_w, uint32_t world_h, uint32_t out_w, uint32_t out_h, VkFormat format, uint32_t in_flight, void (*message)(const char *));
// Once for each picture of the game, outside a render pass. It changes the compute pipeline and descriptor set 0 of the command buffer. The caller
// waits for whatever writes the inputs before, and for the output (compute shader write) after.
bool framegen_record(framegen *f, VkCommandBuffer cb, const framegen_frame *frame);
uint64_t framegen_memory(const framegen *f);  // bytes on the card
void framegen_destroy(framegen *f);  // when the GPU is done with it
#ifdef __cplusplus
}
#endif
