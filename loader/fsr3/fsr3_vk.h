// AMD's FSR 3.1 upscaler (loader/fsr3/amd) on a Vulkan device that belongs to somebody else. Upscaling only, no frame generation.
// Colour after tone mapping (not HDR), depth with near = 1, vectors "where it was minus where it is", at the size of the world, without jitter.
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include <vulkan/vulkan.h>
#ifdef __cplusplus
extern "C" {
#endif
typedef struct fsr3 fsr3;
typedef struct { VkImageView view; VkImageLayout layout; } fsr3_image;  // the layout it has when the commands run; it keeps it
typedef struct {
    fsr3_image color, depth, motion;  // read by compute shaders
    VkImageView output;               // storage image, VK_IMAGE_LAYOUT_GENERAL
    float jitter_x, jitter_y;         // pixels of the world: the point seen at the centre of pixel p is p + 0.5 - jitter
    float motion_x, motion_y;         // what turns the vectors into pixels of the world (its size, if they are in texture coordinates)
    float near_plane, far_plane, fov_y, frame_ms;
    float sharpness;                  // 0 to 1, below 0 without the sharpening pass
    bool reset;                       // the picture has nothing to do with the last one
} fsr3_frame;
typedef struct { uint32_t width, height; } fsr3_size;
// The device needs shaderStorageImageExtendedFormats and shaderStorageImageWriteWithoutFormat. in_flight: frames that the GPU
// can still be working on when a new one is recorded. NULL if something fails (the reason goes to message).
fsr3 *fsr3_create(PFN_vkGetInstanceProcAddr gipa, VkInstance instance, VkPhysicalDevice gpu, PFN_vkGetDeviceProcAddr gdpa, VkDevice device,
                  fsr3_size world, fsr3_size out, uint32_t in_flight, void (*message)(const char *));
// Outside a render pass. It changes the compute pipeline and descriptor set 0 of the command buffer. The caller waits for whatever
// writes the inputs before, and for the output (compute shader write) after.
bool fsr3_record(fsr3 *f, VkCommandBuffer cb, const fsr3_frame *frame);
void fsr3_destroy(fsr3 *f);  // when the GPU has finished with it
#ifdef __cplusplus
}
#endif
