// --draw-size WxH: the game draws at a size of its own, and the picture is fitted to the window. See docs/window.md.
#pragma once
#define VK_NO_PROTOTYPES
#include <vulkan/vulkan.h>
#include <stdbool.h>

void draw_size_device(VkPhysicalDevice pd, VkDevice dev, VkInstance inst, PFN_vkGetInstanceProcAddr gipa, PFN_vkGetDeviceProcAddr gdpa);
// Makes the images that the game gets in the place of those of the swapchain `sc`, which `ci` made
VkResult draw_size_create(const VkSwapchainCreateInfoKHR *ci, VkSwapchainKHR sc, VkExtent2D draw, VkRect2D place);
const VkImage *draw_size_images(VkSwapchainKHR sc, uint32_t *n);  // NULL: this swapchain has none
// Before the present: copies the picture into the real image. `mine` is then the present to do. False: do `pi` as it is.
bool draw_size_present(VkQueue q, uint32_t family, const VkPresentInfoKHR *pi, VkPresentInfoKHR *mine);
void draw_size_destroy(VkSwapchainKHR sc);
