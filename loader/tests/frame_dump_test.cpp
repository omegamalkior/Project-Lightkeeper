// vk_follow.c, frame_dump.c and fsr3_game.c without the game: a program that draws like the engine (world, vectors of moving objects,
// temporal scaler), through their hooks. With FSR3=1 in the environment FSR 3.1 takes the scaler's place; FSR3=late: and the constants
// are written after the draw is recorded, which must end in the way back to FSR 1.
// REPLAY=FILE: instead of the scene, pictures from a file; per frame 41 constants, colour (RGBA16F), distance (R32F), vectors (RG16F).
// The results go to DATA_ROOT/replay.raw (B10G11R11). SIZES=1: the constants start with the sizes, for the shader of FSR 1.
//   frame_dump_test SCENE.spv VERTEX.spv VELOCITY.spv SCALER.spv DATA_ROOT        then: python -I tools/check_vectors.py DATA_ROOT/frames/0.json
#include <math.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <algorithm>
#include <emmintrin.h>
#include <windows.h>
#include <vulkan/vulkan.h>
extern "C" {
#include "../src/fsr3_game.h"
extern double g_frame_dump_at[4]; bool g_fsr1_sharpen, g_frame_generation;
static int told, cuts, odd;  // --frame-generation is told of each frame
static void made(VkCommandBuffer cb, const frame_gen_scene *s) { told++; cuts += s->cut; odd += !cb || !s->scene || !s->depth || !s->vectors || s->w != 1280 || s->ow != 1920 || fabsf(s->fov_y - 1.0472f) > .001f || fabsf(s->far_plane - 500) > 1; }
options_t g_opt; int g_log_level = 2;
void log_msg(int, const char *, const char *f, ...) { va_list a; va_start(a, f); vprintf(f, a); va_end(a); puts(""); }
}
#define VK(e) do { VkResult r_ = (e); if (r_) { printf("line %d: %s = %d\n", __LINE__, #e, r_); exit(1); } } while (0)
enum { SW = 1280, SH = 720, DW = 1920, DH = 1080 };
static VkDevice dev; static VkPhysicalDeviceMemoryProperties mp;
// The game's calls: System V, through the hooks. sysv_next: half of the functions come from a hook of the loader's own.
template <class R, class... A> struct Game { typedef __attribute__((sysv_abi)) R (*fn)(A...); };
template <class R, class... A> static typename Game<R, A...>::fn game(const char *name, R(VKAPI_PTR *f)(A...)) {
    static R(VKAPI_PTR *real)(A...); real = f;
    struct S { __attribute__((sysv_abi)) static R call(A... a) { return real(a...); } };
    static int n; void *h = n++ % 2 ? vk_follow_hook(name, (void *)f, false) : vk_follow_hook(name, (void *)S::call, true);
    if (h == (void *)f || h == (void *)S::call) { printf("%s is not hooked\n", name); exit(1); }
    return (typename Game<R, A...>::fn)h;
}
#define G(n) static auto g_##n = game("vk" #n, vk##n)
struct Push { float cam[4], last[4], size[4], misc[4]; };
struct Image { VkImage im; VkImageView view; };
static uint32_t mem_type(uint32_t bits, VkMemoryPropertyFlags want) { for (uint32_t i = 0; i < mp.memoryTypeCount; i++) if (bits >> i & 1 && (mp.memoryTypes[i].propertyFlags & want) == want) return i; exit(1); }
static VkShaderModule module(const char *path) {
    G(CreateShaderModule); static uint32_t code[1 << 16]; FILE *f = fopen(path, "rb"); if (!f) { printf("cannot read %s\n", path); exit(1); } size_t n = fread(code, 1, sizeof code, f); fclose(f);
    VkShaderModuleCreateInfo ci = { VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO, 0, 0, n, code }; VkShaderModule m; VK(g_CreateShaderModule(dev, &ci, 0, &m)); return m;
}
static Image image(int w, int h, VkFormat format, VkImageUsageFlags u) {
    G(CreateImage); G(CreateImageView); Image i;
    VkImageCreateInfo ci = { VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO }; ci.imageType = VK_IMAGE_TYPE_2D; ci.format = format; ci.extent = { (uint32_t)w, (uint32_t)h, 1 }; ci.mipLevels = ci.arrayLayers = 1; ci.samples = VK_SAMPLE_COUNT_1_BIT; ci.usage = u; VK(g_CreateImage(dev, &ci, 0, &i.im));
    VkMemoryRequirements r; vkGetImageMemoryRequirements(dev, i.im, &r); VkMemoryAllocateInfo ai = { VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, 0, r.size, mem_type(r.memoryTypeBits, 1) }; VkDeviceMemory m; VK(vkAllocateMemory(dev, &ai, 0, &m)); VK(vkBindImageMemory(dev, i.im, m, 0));
    VkImageAspectFlags as = format == VK_FORMAT_D32_SFLOAT_S8_UINT ? VK_IMAGE_ASPECT_DEPTH_BIT : VK_IMAGE_ASPECT_COLOR_BIT; VkImageViewCreateInfo vi = { VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO }; vi.image = i.im; vi.viewType = VK_IMAGE_VIEW_TYPE_2D; vi.format = format; vi.subresourceRange = { as, 0, 1, 0, 1 }; VK(g_CreateImageView(dev, &vi, 0, &i.view)); return i;
}
static VkRenderPass pass(VkFormat color, bool depth) {
    G(CreateRenderPass);
    VkAttachmentDescription at[2] = { { 0, color, VK_SAMPLE_COUNT_1_BIT, VK_ATTACHMENT_LOAD_OP_CLEAR, VK_ATTACHMENT_STORE_OP_STORE, VK_ATTACHMENT_LOAD_OP_DONT_CARE, VK_ATTACHMENT_STORE_OP_DONT_CARE, VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL },
        { 0, VK_FORMAT_D32_SFLOAT_S8_UINT, VK_SAMPLE_COUNT_1_BIT, VK_ATTACHMENT_LOAD_OP_CLEAR, VK_ATTACHMENT_STORE_OP_STORE, VK_ATTACHMENT_LOAD_OP_CLEAR, VK_ATTACHMENT_STORE_OP_STORE, VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_DEPTH_STENCIL_READ_ONLY_OPTIMAL } };
    VkAttachmentReference c = { 0, VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL }, d = { 1, VK_IMAGE_LAYOUT_DEPTH_STENCIL_ATTACHMENT_OPTIMAL }; VkSubpassDescription sp = {}; sp.colorAttachmentCount = 1; sp.pColorAttachments = &c; sp.pDepthStencilAttachment = depth ? &d : 0;
    VkSubpassDependency dep[2] = { { VK_SUBPASS_EXTERNAL, 0, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_ACCESS_MEMORY_WRITE_BIT, VK_ACCESS_MEMORY_READ_BIT | VK_ACCESS_MEMORY_WRITE_BIT, 0 }, { 0, VK_SUBPASS_EXTERNAL, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_ACCESS_MEMORY_WRITE_BIT, VK_ACCESS_MEMORY_READ_BIT | VK_ACCESS_MEMORY_WRITE_BIT, 0 } };
    VkRenderPassCreateInfo rc = { VK_STRUCTURE_TYPE_RENDER_PASS_CREATE_INFO, 0, 0, depth ? 2u : 1u, at, 1, &sp, 2, dep }; VkRenderPass p; VK(g_CreateRenderPass(dev, &rc, 0, &p)); return p;
}
static VkPipeline pipeline(VkShaderModule vs, const char *fs, VkPipelineLayout l, VkRenderPass rp, int w, int h, bool depth) {
    G(CreateGraphicsPipelines);
    VkPipelineShaderStageCreateInfo st[2] = { { VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, 0, 0, VK_SHADER_STAGE_VERTEX_BIT, vs, "main", 0 }, { VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, 0, 0, VK_SHADER_STAGE_FRAGMENT_BIT, module(fs), "main", 0 } };
    VkPipelineVertexInputStateCreateInfo vi = { VK_STRUCTURE_TYPE_PIPELINE_VERTEX_INPUT_STATE_CREATE_INFO }; VkPipelineInputAssemblyStateCreateInfo ia = { VK_STRUCTURE_TYPE_PIPELINE_INPUT_ASSEMBLY_STATE_CREATE_INFO, 0, 0, VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST, 0 };
    VkViewport vp = { 0, 0, (float)w, (float)h, 0, 1 }; VkRect2D all = { { 0, 0 }, { (uint32_t)w, (uint32_t)h } }; VkPipelineViewportStateCreateInfo vw = { VK_STRUCTURE_TYPE_PIPELINE_VIEWPORT_STATE_CREATE_INFO, 0, 0, 1, &vp, 1, &all };
    VkPipelineRasterizationStateCreateInfo rs = { VK_STRUCTURE_TYPE_PIPELINE_RASTERIZATION_STATE_CREATE_INFO }; rs.lineWidth = 1; VkPipelineMultisampleStateCreateInfo ms = { VK_STRUCTURE_TYPE_PIPELINE_MULTISAMPLE_STATE_CREATE_INFO }; ms.rasterizationSamples = VK_SAMPLE_COUNT_1_BIT;
    VkPipelineDepthStencilStateCreateInfo ds = { VK_STRUCTURE_TYPE_PIPELINE_DEPTH_STENCIL_STATE_CREATE_INFO }; ds.depthTestEnable = ds.depthWriteEnable = depth; ds.depthCompareOp = VK_COMPARE_OP_ALWAYS;
    VkPipelineColorBlendAttachmentState ba = {}; ba.colorWriteMask = 15; VkPipelineColorBlendStateCreateInfo bs = { VK_STRUCTURE_TYPE_PIPELINE_COLOR_BLEND_STATE_CREATE_INFO }; bs.attachmentCount = 1; bs.pAttachments = &ba;
    VkGraphicsPipelineCreateInfo gp = { VK_STRUCTURE_TYPE_GRAPHICS_PIPELINE_CREATE_INFO }; gp.stageCount = 2; gp.pStages = st; gp.pVertexInputState = &vi; gp.pInputAssemblyState = &ia; gp.pViewportState = &vw; gp.pRasterizationState = &rs; gp.pMultisampleState = &ms; gp.pDepthStencilState = &ds; gp.pColorBlendState = &bs; gp.layout = l; gp.renderPass = rp;
    VkPipeline p; VK(g_CreateGraphicsPipelines(dev, 0, 1, &gp, 0, &p)); return p;
}
int main(int argc, char **argv) {
    if (argc != 6) { puts("frame_dump_test SCENE.spv VERTEX.spv VELOCITY.spv SCALER.spv DATA_ROOT"); return 2; }
    snprintf(g_opt.data_root, sizeof g_opt.data_root, "%s", argv[5]); g_frame_dump_n = 2; g_frame_dump_at[0] = 0.05; g_frame_dump_at[1] = 0.3;
    const char *mode = getenv("FSR3"); g_fsr3 = mode; fsr3_game_made = made; const bool late = mode && !strcmp(mode, "late"); g_fsr1_sharpen = getenv("SHARPEN");
    VkApplicationInfo app = { VK_STRUCTURE_TYPE_APPLICATION_INFO }; app.apiVersion = VK_API_VERSION_1_1; VkInstanceCreateInfo ic = { VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO }; ic.pApplicationInfo = &app;
    const char *layer = "VK_LAYER_KHRONOS_validation"; if (getenv("FSR3_VALIDATE")) { ic.enabledLayerCount = 1; ic.ppEnabledLayerNames = &layer; }
    VkInstance inst; VK(vkCreateInstance(&ic, 0, &inst)); uint32_t one = 1; VkPhysicalDevice pd; vkEnumeratePhysicalDevices(inst, &one, &pd); vkGetPhysicalDeviceMemoryProperties(pd, &mp);
    float prio = 1; VkDeviceQueueCreateInfo qc = { VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO, 0, 0, 0, 1, &prio }; VkPhysicalDeviceFeatures ft = {}; ft.shaderStorageImageExtendedFormats = 1;
    VkDeviceCreateInfo dc = { VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO }; dc.queueCreateInfoCount = 1; dc.pQueueCreateInfos = &qc; dc.pEnabledFeatures = &ft; VK(vkCreateDevice(pd, fsr3_game_features(pd, inst, vkGetInstanceProcAddr, &dc), 0, &dev)); frame_dump_device(pd, dev, inst, vkGetInstanceProcAddr, vkGetDeviceProcAddr); fsr3_game_device(pd, dev, inst, vkGetInstanceProcAddr, vkGetDeviceProcAddr);
    VkQueue q; vkGetDeviceQueue(dev, 0, 0, &q); VkSamplerCreateInfo sc = { VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO }; VkSampler smp; VK(vkCreateSampler(dev, &sc, 0, &smp));
    const VkImageUsageFlags in = VK_IMAGE_USAGE_TRANSFER_DST_BIT | VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT, rt = VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT;
    const VkFormat formats[4] = { VK_FORMAT_R16G16B16A16_SFLOAT, VK_FORMAT_R32_SFLOAT, VK_FORMAT_R16G16_SFLOAT, VK_FORMAT_R32_SFLOAT }; Image world[2][4]; for (int s = 0; s < 2; s++) for (int i = 0; i < 4; i++) world[s][i] = image(SW, SH, formats[i], in);  // 1: the objects standing still
    Image vel = image(SW, SH, VK_FORMAT_R16G16_SFLOAT, rt), dep = image(SW, SH, VK_FORMAT_D32_SFLOAT_S8_UINT, VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_DEPTH_STENCIL_ATTACHMENT_BIT), big[2] = { image(DW, DH, VK_FORMAT_B10G11R11_UFLOAT_PACK32, rt), image(DW, DH, VK_FORMAT_B10G11R11_UFLOAT_PACK32, rt) };
    G(CreateBuffer); VkBufferCreateInfo bc = { VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO }; bc.size = 65536; bc.usage = VK_BUFFER_USAGE_UNIFORM_BUFFER_BIT; VkBuffer ub; VK(g_CreateBuffer(dev, &bc, 0, &ub)); VkMemoryRequirements mr; vkGetBufferMemoryRequirements(dev, ub, &mr);
    VkMemoryAllocateInfo ma = { VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, 0, mr.size, mem_type(mr.memoryTypeBits, 6) }; VkDeviceMemory um; VK(vkAllocateMemory(dev, &ma, 0, &um)); G(BindBufferMemory); G(MapMemory); VK(g_BindBufferMemory(dev, ub, um, 0)); uint8_t *ubo; VK(g_MapMemory(dev, um, 0, VK_WHOLE_SIZE, 0, (void **)&ubo));

    VkDescriptorPoolSize ps[4] = { { VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, 8 }, { VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, 16 }, { VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC, 8 } }; VkDescriptorPoolCreateInfo dp = { VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO, 0, 0, 8, 3, ps }; VkDescriptorPool pool; VK(vkCreateDescriptorPool(dev, &dp, 0, &pool));
    auto set_layout = [&](std::initializer_list<VkDescriptorType> l, VkShaderStageFlags st) { VkDescriptorSetLayoutBinding b[8]; uint32_t n = 0; for (VkDescriptorType y : l) { b[n] = { n, y, 1, st, 0 }; n++; } VkDescriptorSetLayoutCreateInfo c = { VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO, 0, 0, n, b }; VkDescriptorSetLayout o; VK(vkCreateDescriptorSetLayout(dev, &c, 0, &o)); return o; };
    auto alloc = [&](VkDescriptorSetLayout l) { VkDescriptorSetAllocateInfo a = { VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO, 0, pool, 1, &l }; VkDescriptorSet s; VK(vkAllocateDescriptorSets(dev, &a, &s)); return s; };
    const VkDescriptorType T = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, S = VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, U = VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC;
    VkDescriptorSetLayout l_scene = set_layout({ S, S, S, S }, VK_SHADER_STAGE_COMPUTE_BIT), l_vel = set_layout({ T, T, T }, VK_SHADER_STAGE_FRAGMENT_BIT), l_zero = set_layout({ U }, VK_SHADER_STAGE_FRAGMENT_BIT), l_one = set_layout({ U, T, T, T, T }, VK_SHADER_STAGE_FRAGMENT_BIT);
    G(UpdateDescriptorSets); auto pic = [&](VkDescriptorSet s, uint32_t b, VkDescriptorType y, VkImageView v, VkImageLayout l) { VkDescriptorImageInfo ii = { smp, v, l }; VkWriteDescriptorSet w = { VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET, 0, s, b, 0, 1, y, &ii, 0, 0 }; g_UpdateDescriptorSets(dev, 1, &w, 0, 0); };
    auto buf = [&](VkDescriptorSet s, VkDeviceSize at) { VkDescriptorBufferInfo bi = { ub, at, 256 }; VkWriteDescriptorSet w = { VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET, 0, s, 0, 0, 1, U, 0, &bi, 0 }; g_UpdateDescriptorSets(dev, 1, &w, 0, 0); };
    const VkImageLayout GEN = VK_IMAGE_LAYOUT_GENERAL, READ = VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL;
    VkDescriptorSet s_scene[2] = { alloc(l_scene), alloc(l_scene) }, s_vel = alloc(l_vel), s_zero = alloc(l_zero), s_one[2]; for (int s = 0; s < 2; s++) for (uint32_t i = 0; i < 4; i++) pic(s_scene[s], i, S, world[s][i].view, GEN);
    pic(s_vel, 0, T, world[0][2].view, GEN); pic(s_vel, 1, T, world[0][1].view, GEN); pic(s_vel, 2, T, world[1][2].view, GEN); buf(s_zero, 0);
    for (int b = 0; b < 2; b++) { s_one[b] = alloc(l_one); buf(s_one[b], 4096); pic(s_one[b], 1, T, world[0][0].view, GEN); pic(s_one[b], 2, T, world[0][0].view, GEN); pic(s_one[b], 3, T, big[b].view, READ); pic(s_one[b], 4, T, world[0][3].view, GEN); }
    VkPushConstantRange pr = { VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof(Push) }; VkDescriptorSetLayout two[2] = { l_zero, l_one }; VkPipelineLayout pl[3];
    VkPipelineLayoutCreateInfo pc = { VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO, 0, 0, 1, &l_scene, 1, &pr }; VK(vkCreatePipelineLayout(dev, &pc, 0, &pl[0])); pc = { VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO, 0, 0, 1, &l_vel, 0, 0 }; VK(vkCreatePipelineLayout(dev, &pc, 0, &pl[1])); pc = { VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO, 0, 0, 2, two, 0, 0 }; VK(vkCreatePipelineLayout(dev, &pc, 0, &pl[2]));
    VkComputePipelineCreateInfo cc = { VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO }; cc.stage = { VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, 0, 0, VK_SHADER_STAGE_COMPUTE_BIT, module(argv[1]), "main", 0 }; cc.layout = pl[0]; VkPipeline scene; VK(vkCreateComputePipelines(dev, 0, 1, &cc, 0, &scene));
    VkRenderPass rp_vel = pass(VK_FORMAT_R16G16_SFLOAT, true), rp_big = pass(VK_FORMAT_B10G11R11_UFLOAT_PACK32, false); VkShaderModule vs = module(argv[2]); VkPipeline p_vel = pipeline(vs, argv[3], pl[1], rp_vel, SW, SH, true), p_big = pipeline(vs, argv[4], pl[2], rp_big, DW, DH, false);
    G(CreateFramebuffer); VkImageView av[2] = { vel.view, dep.view }; VkFramebuffer f_vel, f_big[2]; VkFramebufferCreateInfo fc = { VK_STRUCTURE_TYPE_FRAMEBUFFER_CREATE_INFO, 0, 0, rp_vel, 2, av, SW, SH, 1 }; VK(g_CreateFramebuffer(dev, &fc, 0, &f_vel)); for (int b = 0; b < 2; b++) { fc = { VK_STRUCTURE_TYPE_FRAMEBUFFER_CREATE_INFO, 0, 0, rp_big, 1, &big[b].view, DW, DH, 1 }; VK(g_CreateFramebuffer(dev, &fc, 0, &f_big[b])); }
    VkCommandPoolCreateInfo cp = { VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO, 0, 2 }; VkCommandPool cpool; VK(vkCreateCommandPool(dev, &cp, 0, &cpool)); VkCommandBufferAllocateInfo ca = { VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO, 0, cpool, VK_COMMAND_BUFFER_LEVEL_PRIMARY, 2 }; VkCommandBuffer cbs[2]; VK(vkAllocateCommandBuffers(dev, &ca, cbs));
    FILE *replay = getenv("REPLAY") ? fopen(getenv("REPLAY"), "rb") : 0, *result = 0; VkBuffer up = 0, down = 0; uint8_t *up_at = 0, *down_at = 0; float from_file[41];
    auto host = [&](VkDeviceSize n, VkBufferUsageFlags use, VkBuffer *b, uint8_t **at) { VkBufferCreateInfo c = { VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO }; c.size = n; c.usage = use; VK(vkCreateBuffer(dev, &c, 0, b)); VkMemoryRequirements r; vkGetBufferMemoryRequirements(dev, *b, &r); VkMemoryAllocateInfo a = { VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, 0, r.size, mem_type(r.memoryTypeBits, 6) }; VkDeviceMemory m; VK(vkAllocateMemory(dev, &a, 0, &m)); VK(vkBindBufferMemory(dev, *b, m, 0)); VK(vkMapMemory(dev, m, 0, VK_WHOLE_SIZE, 0, (void **)at)); };
    if (replay) { char path[1200]; snprintf(path, sizeof path, "%s/replay.raw", argv[5]); result = fopen(path, "wb"); g_frame_dump_at[0] = g_frame_dump_at[1] = -1; host(SW * SH * 20, VK_BUFFER_USAGE_TRANSFER_SRC_BIT, &up, &up_at); host(DW * DH * 4, VK_BUFFER_USAGE_TRANSFER_DST_BIT, &down, &down_at); }
    G(CmdBindPipeline); G(CmdBindDescriptorSets); G(CmdBeginRenderPass); G(CmdDraw); G(CmdEndRenderPass);
    for (int frame = 0; replay || frame < 120; frame++) {
        if (replay && (fread(from_file, 4, 41, replay) != 41 || fread(up_at, 1, SW * SH * 16, replay) != SW * SH * 16)) break;
        VkCommandBuffer cb = cbs[frame & 1]; VkCommandBufferBeginInfo bi = { VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO }; VK(vkBeginCommandBuffer(cb, &bi));
        auto cam = [](int f, float *c) { float m = std::max(f, 0) / 60.f; c[0] = m * 2; c[1] = 1.7f; c[2] = m; c[3] = m * -0.12f; }; static const float jit[4][2] = { { 0, -0.1667f }, { -0.25f, 0.1667f }, { 0.25f, -0.3889f }, { -0.375f, -0.0556f } };
        float now[4], was[4]; cam(frame, now); cam(frame - 1, was); const float *j = jit[frame % 4], time = 0.3f + frame / 60.f;
        for (int s = 0; s < 2 && !frame; s++) for (Image &i : world[s]) { VkImageMemoryBarrier m = { VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER, 0, 0, VK_ACCESS_SHADER_WRITE_BIT, VK_IMAGE_LAYOUT_UNDEFINED, GEN, VK_QUEUE_FAMILY_IGNORED, VK_QUEUE_FAMILY_IGNORED, i.im, { 1, 0, 1, 0, 1 } }; vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, 0, 0, 0, 0, 0, 1, &m); }
        if (!frame) { VkImageMemoryBarrier m = { VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER, 0, 0, VK_ACCESS_SHADER_READ_BIT, VK_IMAGE_LAYOUT_UNDEFINED, READ, VK_QUEUE_FAMILY_IGNORED, VK_QUEUE_FAMILY_IGNORED, big[1].im, { 1, 0, 1, 0, 1 } }; vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, 0, 0, 0, 0, 0, 1, &m); }
        g_CmdBindPipeline(cb, VK_PIPELINE_BIND_POINT_COMPUTE, scene);
        if (replay) {
            const VkDeviceSize at[4] = { 0, SW * SH * 8, SW * SH * 12, SW * SH * 16 }; Image *to[4] = { &world[0][0], &world[0][3], &world[0][2], &world[1][2] }; memset(up_at + at[3], 0, SW * SH * 4);
            for (int i = 0; i < 4; i++) { VkBufferImageCopy c = {}; c.bufferOffset = at[i]; c.imageSubresource = { 1, 0, 0, 1 }; c.imageExtent = { SW, SH, 1 }; vkCmdCopyBufferToImage(cb, up, to[i]->im, GEN, 1, &c); }
        } else for (int s = 0; s < 2; s++) { Push p; memcpy(p.cam, now, 16); memcpy(p.last, was, 16); float a[8] = { SW, SH, j[0], j[1], time, s ? time : 0.3f + std::max(frame - 1, 0) / 60.f, 1, 1 }; memcpy(p.size, a, 32); g_CmdBindDescriptorSets(cb, VK_PIPELINE_BIND_POINT_COMPUTE, pl[0], 0, 1, &s_scene[s], 0, 0); vkCmdPushConstants(cb, pl[0], VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof p, &p); vkCmdDispatch(cb, SW / 8, SH / 8, 1); }
        VkMemoryBarrier mb = { VK_STRUCTURE_TYPE_MEMORY_BARRIER, 0, VK_ACCESS_MEMORY_WRITE_BIT, VK_ACCESS_SHADER_READ_BIT }; vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT, 0, 1, &mb, 0, 0, 0, 0);
        VkClearValue cl[2] = {}; cl[0].color.float32[0] = cl[0].color.float32[1] = 10; VkRenderPassBeginInfo rb = { VK_STRUCTURE_TYPE_RENDER_PASS_BEGIN_INFO, 0, rp_vel, f_vel, { { 0, 0 }, { SW, SH } }, 2, cl };
        g_CmdBeginRenderPass(cb, &rb, VK_SUBPASS_CONTENTS_INLINE); g_CmdBindPipeline(cb, VK_PIPELINE_BIND_POINT_GRAPHICS, p_vel); g_CmdBindDescriptorSets(cb, VK_PIPELINE_BIND_POINT_GRAPHICS, pl[1], 0, 1, &s_vel, 0, 0); g_CmdDraw(cb, 3, 1, 0, 0); g_CmdEndRenderPass(cb);
        const float K = 0.5774f, A = (float)SW / SH; float F[3] = { sinf(now[3]), 0, cosf(now[3]) }, R[3] = { F[2], 0, -F[0] }, f1[3] = { sinf(was[3]), 0, cosf(was[3]) }, r1[3] = { f1[2], 0, -f1[0] }, u[41] = {}; memcpy(u, now, 12); u[4] = SW; u[5] = SH; u[6] = DW; u[7] = DH;
        for (int k = 0; k < 3; k++) { float up = k == 1; u[8 + k] = r1[k] / (A * K); u[12 + k] = up / K; u[16 + k] = u[20 + k] = f1[k]; u[24 + k] = 2 * A * K * R[k]; u[28 + k] = -2 * K * up; u[32 + k] = F[k] - A * K * R[k] + K * up; }
        for (int k = 24; k < 36; k++) u[k] *= 500;  // to the far plane
        for (int row = 0; row < 4; row++) for (int k = 0; k < 3; k++) u[8 + row * 4 + 3] -= u[8 + row * 4 + k] * was[k];
        u[36] = j[0]; u[37] = j[1]; u[38] = 0.5f; if (replay) memcpy(u, from_file, sizeof u); if (getenv("SIZES")) { u[0] = SW; u[1] = SH; u[2] = 1.f / SW; u[3] = 1.f / SH; } uint32_t dyn[2] = { 512, 256u * (uint32_t)(frame % 8) }; if (late) { float wrong[41]; memcpy(wrong, u, sizeof u); wrong[36] += 0.1f; memcpy(ubo + 4096 + dyn[1], wrong, sizeof u); } else memcpy(ubo + 4096 + dyn[1], u, sizeof u);
        const int b = frame & 1; rb.renderPass = rp_big; rb.framebuffer = f_big[b]; rb.renderArea.extent = { DW, DH }; rb.clearValueCount = 1; VkDescriptorSet both[2] = { s_zero, s_one[!b] };
        g_CmdBeginRenderPass(cb, &rb, VK_SUBPASS_CONTENTS_INLINE); g_CmdBindDescriptorSets(cb, VK_PIPELINE_BIND_POINT_GRAPHICS, pl[2], 0, 2, both, 2, dyn); g_CmdBindPipeline(cb, VK_PIPELINE_BIND_POINT_GRAPHICS, p_big); g_CmdDraw(cb, 3, 1, 0, 0); g_CmdEndRenderPass(cb); if (late) memcpy(ubo + 4096 + dyn[1], u, sizeof u);
        if (replay) {
            VkImageMemoryBarrier m = { VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER, 0, VK_ACCESS_MEMORY_WRITE_BIT, VK_ACCESS_TRANSFER_READ_BIT, READ, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, VK_QUEUE_FAMILY_IGNORED, VK_QUEUE_FAMILY_IGNORED, big[b].im, { 1, 0, 1, 0, 1 } }; vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT, 0, 0, 0, 0, 0, 1, &m);
            VkBufferImageCopy c = {}; c.imageSubresource = { 1, 0, 0, 1 }; c.imageExtent = { DW, DH, 1 }; vkCmdCopyImageToBuffer(cb, big[b].im, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, down, 1, &c);
            std::swap(m.oldLayout, m.newLayout); vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, 0, 0, 0, 0, 0, 1, &m);
        }
        VK(vkEndCommandBuffer(cb));
        VkSubmitInfo su = { VK_STRUCTURE_TYPE_SUBMIT_INFO }; su.commandBufferCount = 1; su.pCommandBuffers = &cb; VK(vkQueueSubmit(q, 1, &su, 0)); VK(vkQueueWaitIdle(q)); if (result) fwrite(down_at, 1, DW * DH * 4, result); frame_dump_present(); Sleep(4);
    }
    if (result) fclose(result);
    if (mode && !late && !replay) printf("frame generation: told of %d frames, %d cuts, %d with odd values\n", told, cuts, odd);
    const char *why = fsr3_game_failure(); printf("FSR 3.1: %s\n", !mode ? "not asked for" : why ? why : "used to the end");
    return mode && !!why != late;
}
