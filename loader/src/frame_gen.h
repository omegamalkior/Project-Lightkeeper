// --frame-generation: between two pictures of the game one more, made by FSR 3.1. Needs a mode fsr3-*. See docs/frame_generation.md.
#pragma once
#define VK_NO_PROTOTYPES
#include <vulkan/vulkan.h>
#include <stdbool.h>

extern bool g_frame_generation;         // asked for, and nothing has failed
extern bool g_frame_generation_always;  // --frame-generation-always, for tests: also where the game fills the screen by itself

// What the upscaler has for one frame. All images in VK_IMAGE_LAYOUT_GENERAL.
typedef struct {
    VkImage scene;               // the picture without the interface, at the size of the screen, with TRANSFER_SRC
    VkImageView depth, vectors;  // near = 1; "where it was minus where it is" in parts of the picture
    uint32_t w, h, ow, oh;       // of the world, of the picture
    float jitter_x, jitter_y, near_plane, far_plane, fov_y, ms;
    bool cut;                    // nothing to do with the last frame
} frame_gen_scene;

void frame_gen_device(VkPhysicalDevice pd, VkDevice dev, VkInstance inst, PFN_vkGetInstanceProcAddr gipa, PFN_vkGetDeviceProcAddr gdpa);
// images: those that the game gets; place: where its picture is in the window
void frame_gen_swapchain(const VkSwapchainCreateInfoKHR *ci, VkSwapchainKHR sc, VkExtent2D draw, VkRect2D place, const VkImage *images, uint32_t n);
void frame_gen_swapchain_gone(VkSwapchainKHR sc);
void frame_gen_record(VkCommandBuffer cb, const frame_gen_scene *s);  // cb is being recorded and makes s
void frame_gen_submit(VkQueue q, uint32_t n, const VkSubmitInfo *si);
void frame_gen_hitch(void);        // this frame takes long for a reason of ours (a capture): it does not count
void frame_gen_waited(double ms);  // the game has waited for the screen
// At the present of a frame. FRAME_GEN_NONE: do `pi`. FRAME_GEN_WAIT: do `mine` in its place. FRAME_GEN_DONE: a made picture and the frame have been
// presented, with this result.
typedef enum { FRAME_GEN_NONE, FRAME_GEN_WAIT, FRAME_GEN_DONE } frame_gen_did;
frame_gen_did frame_gen_present(VkQueue q, uint32_t family, const VkPresentInfoKHR *pi, VkPresentInfoKHR *mine, VkResult *result);
bool frame_gen_last(VkImage *made, VkImage *scene, VkExtent2D *size);  // of the last present, if there was a made one. R8G8B8A8, GENERAL
