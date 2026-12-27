// --upscale fsr3-*: FSR 3.1 in the place of the engine's temporal scaler. See docs/fsr3.md.
#pragma once
#include "vk_follow.h"
#include "frame_gen.h"
extern bool g_fsr3;                    // a mode fsr3-* was chosen and nothing has failed
const char *fsr3_game_failure(void);   // why it cannot be used, or NULL; render_options.c then goes over to FSR 1
void fsr3_game_fail(const char *why);
const VkDeviceCreateInfo *fsr3_game_features(VkPhysicalDevice pd, VkInstance inst, PFN_vkGetInstanceProcAddr gipa, VkDeviceCreateInfo *c);
void fsr3_game_device(VkPhysicalDevice pd, VkDevice dev, VkInstance inst, PFN_vkGetInstanceProcAddr gipa, PFN_vkGetDeviceProcAddr gdpa);
// From vk_follow.c, on the thread that records:
void fsr3_game_vectors(VkCommandBuffer cb, const view_info *v, const image_info *i, VkImageLayout layout);  // after the pass of the vectors
bool fsr3_game_draw(const recording *t);                      // the engine draws its scaler; true: leave that draw out
extern void (*fsr3_game_made)(VkCommandBuffer cb, const frame_gen_scene *s);  // --frame-generation: told of each frame that FSR 3.1 has drawn
bool fsr3_game_pass(VkCommandBuffer cb, const recording *t);  // after the scaler's pass, if its draw was left out; true: compute state was changed
