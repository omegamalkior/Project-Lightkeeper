// FSR 3.1 (loader/fsr3) without the game: a scene of our own with a camera and objects that move, drawn at 1280x720 with depth, vectors and
// jitter, scaled to 1920x1080 and compared with the same scene drawn at 1920x1080 with 64 samples per pixel. "native": drawn at 1920x1080 too.
//   fsr3_test SCENE.spv VERTEX.spv OUTPUT_FOLDER [NAME=FRAGMENT.spv ...]
// The fragment shaders have the interface of the engine's SGSR shader, or that of its temporal scaler if NAME starts with "engine".
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <algorithm>
#include <vector>
#include <FidelityFX/host/ffx_fsr3upscaler.h>
#include "fsr3_vk.h"
#define VK(e) do { VkResult r_ = (e); if (r_) { printf("line %d: %s = %d\n", __LINE__, #e, r_); exit(1); } } while (0)
enum { SW = 1280, SH = 720, DW = 1920, DH = 1080, FRAMES = 160, WINDOW = 16 };
static const char *const phase_name[3] = { "still", "camera moves", "only objects move" };
static const int phase_end[3] = { 64, 128, 160 };  // the last WINDOW frames of each are measured
static VkDevice dev; static VkPhysicalDevice pd; static VkPhysicalDeviceMemoryProperties mp; static VkSampler smp;
struct Image { VkImage im; VkImageView view; VkFormat format; };
struct Push { float cam[4], last[4], size[4], misc[4]; };
struct View { float cam[4], time; };

static uint32_t mem_type(uint32_t bits, VkMemoryPropertyFlags want) {
    for (uint32_t i = 0; i < mp.memoryTypeCount; i++) if (bits >> i & 1 && (mp.memoryTypes[i].propertyFlags & want) == want) return i;
    printf("no memory type\n"); exit(1);
}
static VkBuffer buffer(VkDeviceSize n, VkBufferUsageFlags u, VkMemoryPropertyFlags want, void **map) {
    VkBufferCreateInfo ci = { VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO }; ci.size = n; ci.usage = u; VkBuffer b; VK(vkCreateBuffer(dev, &ci, 0, &b));
    VkMemoryRequirements r; vkGetBufferMemoryRequirements(dev, b, &r); VkMemoryAllocateInfo ai = { VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, 0, r.size, mem_type(r.memoryTypeBits, want) };
    VkDeviceMemory m; VK(vkAllocateMemory(dev, &ai, 0, &m)); VK(vkBindBufferMemory(dev, b, m, 0)); VK(vkMapMemory(dev, m, 0, n, 0, map)); return b;
}
static Image image(int w, int h, VkFormat format, VkImageUsageFlags u) {
    Image i = { 0, 0, format };
    VkImageCreateInfo ci = { VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO }; ci.imageType = VK_IMAGE_TYPE_2D; ci.format = format; ci.extent = { (uint32_t)w, (uint32_t)h, 1 };
    ci.mipLevels = ci.arrayLayers = 1; ci.samples = VK_SAMPLE_COUNT_1_BIT; ci.usage = u; VK(vkCreateImage(dev, &ci, 0, &i.im));
    VkMemoryRequirements r; vkGetImageMemoryRequirements(dev, i.im, &r); VkMemoryAllocateInfo ai = { VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, 0, r.size, mem_type(r.memoryTypeBits, 1) };
    VkDeviceMemory m; VK(vkAllocateMemory(dev, &ai, 0, &m)); VK(vkBindImageMemory(dev, i.im, m, 0));
    VkImageViewCreateInfo vi = { VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO }; vi.image = i.im; vi.viewType = VK_IMAGE_VIEW_TYPE_2D; vi.format = format; vi.subresourceRange = { 1, 0, 1, 0, 1 };
    if (u & ~(VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT)) VK(vkCreateImageView(dev, &vi, 0, &i.view));
    return i;
}
static VkShaderModule module(const char *path) {
    static uint32_t code[1 << 18]; FILE *f = fopen(path, "rb"); if (!f) { printf("cannot read %s\n", path); exit(1); }
    size_t n = fread(code, 1, sizeof code, f); fclose(f);
    VkShaderModuleCreateInfo ci = { VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO, 0, 0, n, code }; VkShaderModule m; VK(vkCreateShaderModule(dev, &ci, 0, &m)); return m;
}
static void barrier(VkCommandBuffer cb) {
    VkMemoryBarrier m = { VK_STRUCTURE_TYPE_MEMORY_BARRIER, 0, VK_ACCESS_MEMORY_WRITE_BIT, VK_ACCESS_MEMORY_READ_BIT | VK_ACCESS_MEMORY_WRITE_BIT };
    vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, 0, 1, &m, 0, 0, 0, 0);
}
static void to_general(VkCommandBuffer cb, VkImage im) {
    VkImageMemoryBarrier m = { VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER, 0, 0, VK_ACCESS_MEMORY_READ_BIT | VK_ACCESS_MEMORY_WRITE_BIT, VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_GENERAL, VK_QUEUE_FAMILY_IGNORED, VK_QUEUE_FAMILY_IGNORED, im, { 1, 0, 1, 0, 1 } };
    vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, 0, 0, 0, 0, 0, 1, &m);
}
static void bmp(const char *dir, const char *name, int frame, const uint8_t *p) {
    char path[600]; snprintf(path, sizeof path, "%s/%s_%d.bmp", dir, name, frame);
    FILE *f = fopen(path, "wb"); if (!f) { printf("cannot write %s\n", path); exit(1); }
    uint8_t hd[54] = { 'B', 'M' }; uint32_t v = 54 + DW * DH * 4; int32_t w = DW, nh = -DH;
    memcpy(hd + 2, &v, 4); hd[10] = 54; hd[14] = 40; memcpy(hd + 18, &w, 4); memcpy(hd + 22, &nh, 4); hd[26] = 1; hd[28] = 32; fwrite(hd, 1, 54, f);
    std::vector<uint8_t> o(DW * DH * 4); for (int i = 0; i < DW * DH; i++) { o[i * 4] = p[i * 4 + 2]; o[i * 4 + 1] = p[i * 4 + 1]; o[i * 4 + 2] = p[i * 4]; o[i * 4 + 3] = 255; }
    fwrite(o.data(), 1, o.size(), f); fclose(f);
}
static View view_at(int frame) {
    View v = { { 0, 1.7f, 0, 0 }, 0 };
    float moved = (float)std::clamp(frame - phase_end[0], 0, 64) / 60, t = (float)std::max(frame - phase_end[0], 0) / 60;
    v.cam[0] = moved * 2.0f; v.cam[2] = moved * 1.0f; v.cam[3] = moved * -0.12f; v.time = 0.3f + t; return v;
}
static int window_of(int frame) { for (int p = 0; p < 3; p++) if (frame < phase_end[p]) return frame >= phase_end[p] - WINDOW ? p : -1; return -1; }
static double sharpness(const uint8_t *p) {
    double s = 0; for (int y = 0; y < DH - 1; y++) for (int x = 0; x < DW - 1; x++) { const uint8_t *a = p + (y * DW + x) * 4; s += abs(a[1] - a[5]) + abs(a[1] - a[DW * 4 + 1]); }
    return s / (DW * DH);
}
enum Kind { REFERENCE, NATIVE, FRAGMENT, ENGINE, FSR3, FSR3_NATIVE };
struct Method { const char *name; Kind kind; int samples, jitters; float sharp; const char *shader; };

int main(int argc, char **argv) {
    if (argc < 4) { puts("fsr3_test SCENE.spv VERTEX.spv OUTPUT_FOLDER [NAME=FRAGMENT.spv ...]"); return 2; }
    setvbuf(stdout, 0, _IONBF, 0);
    VkApplicationInfo app = { VK_STRUCTURE_TYPE_APPLICATION_INFO }; app.apiVersion = VK_API_VERSION_1_1;
    VkInstanceCreateInfo ic = { VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO }; ic.pApplicationInfo = &app;
    const char *layer = "VK_LAYER_KHRONOS_validation"; if (getenv("FSR3_VALIDATE")) { ic.enabledLayerCount = 1; ic.ppEnabledLayerNames = &layer; }
    VkInstance inst; VK(vkCreateInstance(&ic, 0, &inst)); uint32_t one = 1; vkEnumeratePhysicalDevices(inst, &one, &pd); vkGetPhysicalDeviceMemoryProperties(pd, &mp);
    VkPhysicalDeviceProperties pp; vkGetPhysicalDeviceProperties(pd, &pp); printf("%s\n", pp.deviceName);
    float prio = 1; VkDeviceQueueCreateInfo qc = { VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO, 0, 0, 0, 1, &prio };  // family 0: graphics and compute
    VkPhysicalDeviceFeatures ft = {}; ft.shaderImageGatherExtended = ft.shaderStorageImageExtendedFormats = ft.shaderStorageImageWriteWithoutFormat = 1;
    VkDeviceCreateInfo dc = { VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO }; dc.queueCreateInfoCount = 1; dc.pQueueCreateInfos = &qc; dc.pEnabledFeatures = &ft; VK(vkCreateDevice(pd, &dc, 0, &dev));
    VkQueue q; vkGetDeviceQueue(dev, 0, 0, &q);
    VkSamplerCreateInfo sc = { VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO }; sc.magFilter = sc.minFilter = VK_FILTER_LINEAR; sc.addressModeU = sc.addressModeV = sc.addressModeW = VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE; VK(vkCreateSampler(dev, &sc, 0, &smp));
    VkCommandPoolCreateInfo cp = { VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO, 0, 2 }; VkCommandPool cpool; VK(vkCreateCommandPool(dev, &cp, 0, &cpool));
    VkCommandBufferAllocateInfo ca = { VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO, 0, cpool, VK_COMMAND_BUFFER_LEVEL_PRIMARY, 1 }; VkCommandBuffer cb; VK(vkAllocateCommandBuffers(dev, &ca, &cb));
    VkQueryPoolCreateInfo qp = { VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO }; qp.queryType = VK_QUERY_TYPE_TIMESTAMP; qp.queryCount = 2; VkQueryPool ts; VK(vkCreateQueryPool(dev, &qp, 0, &ts));
    void *down, *ubo; VkBuffer bdown = buffer(DW * DH * 4, VK_BUFFER_USAGE_TRANSFER_DST_BIT, 2 | 4 | 8, &down), bubo = buffer(256, VK_BUFFER_USAGE_UNIFORM_BUFFER_BIT, 2 | 4, &ubo);

    // everything stays in VK_IMAGE_LAYOUT_GENERAL
    const VkImageUsageFlags in = VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT, out = in | VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT;
    const VkFormat formats[4] = { VK_FORMAT_R16G16B16A16_SFLOAT, VK_FORMAT_R32_SFLOAT, VK_FORMAT_R16G16_SFLOAT, VK_FORMAT_R32_SFLOAT };
    Image small[4], big[4]; for (int i = 0; i < 4; i++) { small[i] = image(SW, SH, formats[i], in); big[i] = image(DW, DH, formats[i], in); }
    Image result[2] = { image(DW, DH, formats[0], out), image(DW, DH, formats[0], out) }, eight = image(DW, DH, VK_FORMAT_R8G8B8A8_UNORM, VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT);

    // scene
    VkDescriptorPoolSize ps[3] = { { VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, 8 }, { VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, 16 }, { VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER, 4 } };
    VkDescriptorPoolCreateInfo dp = { VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO, 0, 0, 8, 3, ps }; VkDescriptorPool pool; VK(vkCreateDescriptorPool(dev, &dp, 0, &pool));
    VkDescriptorSetLayoutBinding sb[4]; for (uint32_t i = 0; i < 4; i++) sb[i] = { i, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, 1, VK_SHADER_STAGE_COMPUTE_BIT, 0 };
    VkDescriptorSetLayoutCreateInfo lc = { VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO, 0, 0, 4, sb }; VkDescriptorSetLayout scene_set; VK(vkCreateDescriptorSetLayout(dev, &lc, 0, &scene_set));
    VkPushConstantRange pr = { VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof(Push) }; VkPipelineLayoutCreateInfo pc = { VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO, 0, 0, 1, &scene_set, 1, &pr }; VkPipelineLayout scene_layout; VK(vkCreatePipelineLayout(dev, &pc, 0, &scene_layout));
    VkComputePipelineCreateInfo cc = { VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO }; cc.stage = { VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, 0, 0, VK_SHADER_STAGE_COMPUTE_BIT, module(argv[1]), "main", 0 }; cc.layout = scene_layout; VkPipeline scene; VK(vkCreateComputePipelines(dev, 0, 1, &cc, 0, &scene));
    VkDescriptorSet scene_sets[2]; for (int b = 0; b < 2; b++) {
        VkDescriptorSetAllocateInfo da = { VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO, 0, pool, 1, &scene_set }; VK(vkAllocateDescriptorSets(dev, &da, &scene_sets[b]));
        for (uint32_t i = 0; i < 4; i++) { VkDescriptorImageInfo ii = { 0, (b ? big : small)[i].view, VK_IMAGE_LAYOUT_GENERAL }; VkWriteDescriptorSet w = { VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET, 0, scene_sets[b], i, 0, 1, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, &ii, 0, 0 }; vkUpdateDescriptorSets(dev, 1, &w, 0, 0); }
    }
    // the last pass of the game: set 1 with the constants (0) and textures (1 to 4)
    VkDescriptorSetLayoutBinding fb[5]; for (uint32_t i = 0; i < 5; i++) fb[i] = { i, i ? VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER : VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER, 1, VK_SHADER_STAGE_FRAGMENT_BIT, 0 };
    VkDescriptorSetLayout fl[2]; lc = { VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO }; VK(vkCreateDescriptorSetLayout(dev, &lc, 0, &fl[0])); lc.bindingCount = 5; lc.pBindings = fb; VK(vkCreateDescriptorSetLayout(dev, &lc, 0, &fl[1]));
    pc = { VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO, 0, 0, 2, fl, 0, 0 }; VkPipelineLayout frag_layout; VK(vkCreatePipelineLayout(dev, &pc, 0, &frag_layout));
    VkDescriptorSet frag_sets[2]; for (int b = 0; b < 2; b++) {  // b: which result is the last picture
        VkDescriptorSetAllocateInfo da = { VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO, 0, pool, 1, &fl[1] }; VK(vkAllocateDescriptorSets(dev, &da, &frag_sets[b]));
        VkImageView v[5] = { 0, small[0].view, small[0].view, result[b].view, small[3].view }; VkDescriptorBufferInfo bi = { bubo, 0, 256 };
        for (uint32_t i = 0; i < 5; i++) { VkDescriptorImageInfo ii = { smp, v[i], VK_IMAGE_LAYOUT_GENERAL }; VkWriteDescriptorSet w = { VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET, 0, frag_sets[b], i, 0, 1, fb[i].descriptorType, &ii, &bi, 0 }; vkUpdateDescriptorSets(dev, 1, &w, 0, 0); }
    }
    VkAttachmentDescription at = { 0, formats[0], VK_SAMPLE_COUNT_1_BIT, VK_ATTACHMENT_LOAD_OP_DONT_CARE, VK_ATTACHMENT_STORE_OP_STORE, VK_ATTACHMENT_LOAD_OP_DONT_CARE, VK_ATTACHMENT_STORE_OP_DONT_CARE, VK_IMAGE_LAYOUT_GENERAL, VK_IMAGE_LAYOUT_GENERAL };
    VkAttachmentReference ar = { 0, VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL }; VkSubpassDescription sp = {}; sp.colorAttachmentCount = 1; sp.pColorAttachments = &ar;
    VkRenderPassCreateInfo rc = { VK_STRUCTURE_TYPE_RENDER_PASS_CREATE_INFO, 0, 0, 1, &at, 1, &sp, 0, 0 }; VkRenderPass rp; VK(vkCreateRenderPass(dev, &rc, 0, &rp));
    VkFramebuffer frames[2]; for (int b = 0; b < 2; b++) { VkFramebufferCreateInfo fc = { VK_STRUCTURE_TYPE_FRAMEBUFFER_CREATE_INFO, 0, 0, rp, 1, &result[b].view, DW, DH, 1 }; VK(vkCreateFramebuffer(dev, &fc, 0, &frames[b])); }

    std::vector<Method> todo = { { "reference", REFERENCE, 64, 1, 0, 0 }, { "native_1080p", NATIVE, 1, 1, 0, 0 }, { "native_aa4", NATIVE, 4, 1, 0, 0 } };
    static char names[64][64]; int nn = 0;
    for (int i = 4; i < argc; i++) {
        char *eq = strchr(argv[i], '='); if (!eq) return 2; *eq = 0;
        if (!strncmp(argv[i], "engine", 6)) { todo.push_back({ argv[i], ENGINE, 1, 4, 0, eq + 1 }); continue; }
        todo.push_back({ argv[i], FRAGMENT, 1, 1, 0, eq + 1 }); snprintf(names[nn], 64, "%s_aa4", argv[i]); todo.push_back({ names[nn++], FRAGMENT, 4, 1, 0, eq + 1 });
    }
    for (Method m : std::vector<Method>{ { "fsr3", FSR3, 1, 18, -1, 0 }, { "fsr3_sharp", FSR3, 1, 18, 0.5f, 0 }, { "fsr3_4jitters", FSR3, 1, 4, -1, 0 },
            { "fsr3_native", FSR3_NATIVE, 1, 8, -1, 0 }, { "fsr3_native_sharp", FSR3_NATIVE, 1, 8, 0.5f, 0 }, { "fsr3_native_16", FSR3_NATIVE, 1, 16, -1, 0 } }) todo.push_back(m);

    std::vector<std::vector<uint8_t>> ref(3 * WINDOW); std::vector<uint8_t> got(DW * DH * 4), last(DW * DH * 4); bool cleared = false;
    for (const Method &m : todo) {
        fsr3 *f = 0; VkPipeline pipe = 0;
        const bool full = m.kind == REFERENCE || m.kind == NATIVE || m.kind == FSR3_NATIVE; const int W = full ? DW : SW, H = full ? DH : SH;
        if (m.kind >= FSR3 && !(f = fsr3_create(vkGetInstanceProcAddr, inst, pd, vkGetDeviceProcAddr, dev, { (uint32_t)W, (uint32_t)H }, { DW, DH }, 1, [](const char *t) { printf("fsr3: %s\n", t); }))) return 1;
        if (m.shader) {
            VkPipelineShaderStageCreateInfo st[2] = { { VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, 0, 0, VK_SHADER_STAGE_VERTEX_BIT, module(argv[2]), "main", 0 }, { VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, 0, 0, VK_SHADER_STAGE_FRAGMENT_BIT, module(m.shader), "main", 0 } };
            VkPipelineVertexInputStateCreateInfo vi = { VK_STRUCTURE_TYPE_PIPELINE_VERTEX_INPUT_STATE_CREATE_INFO }; VkPipelineInputAssemblyStateCreateInfo ia = { VK_STRUCTURE_TYPE_PIPELINE_INPUT_ASSEMBLY_STATE_CREATE_INFO, 0, 0, VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST, 0 };
            VkViewport vp = { 0, 0, DW, DH, 0, 1 }; VkRect2D all = { { 0, 0 }, { DW, DH } }; VkPipelineViewportStateCreateInfo vw = { VK_STRUCTURE_TYPE_PIPELINE_VIEWPORT_STATE_CREATE_INFO, 0, 0, 1, &vp, 1, &all };
            VkPipelineRasterizationStateCreateInfo rs = { VK_STRUCTURE_TYPE_PIPELINE_RASTERIZATION_STATE_CREATE_INFO }; rs.lineWidth = 1; VkPipelineMultisampleStateCreateInfo ms = { VK_STRUCTURE_TYPE_PIPELINE_MULTISAMPLE_STATE_CREATE_INFO }; ms.rasterizationSamples = VK_SAMPLE_COUNT_1_BIT;
            VkPipelineColorBlendAttachmentState ba = {}; ba.colorWriteMask = 15; VkPipelineColorBlendStateCreateInfo bs = { VK_STRUCTURE_TYPE_PIPELINE_COLOR_BLEND_STATE_CREATE_INFO }; bs.attachmentCount = 1; bs.pAttachments = &ba;
            VkGraphicsPipelineCreateInfo gp = { VK_STRUCTURE_TYPE_GRAPHICS_PIPELINE_CREATE_INFO }; gp.stageCount = 2; gp.pStages = st; gp.pVertexInputState = &vi; gp.pInputAssemblyState = &ia; gp.pViewportState = &vw; gp.pRasterizationState = &rs; gp.pMultisampleState = &ms; gp.pColorBlendState = &bs; gp.layout = frag_layout; gp.renderPass = rp;
            VK(vkCreateGraphicsPipelines(dev, 0, 1, &gp, 0, &pipe));
        }
        double error[3] = {}, flicker[3] = {}, sharp[3] = {}; std::vector<double> ms;
        for (int frame = 0; frame < FRAMES; frame++) {
            const int win = window_of(frame); if (m.kind == REFERENCE && win < 0) continue;
            View now = view_at(frame), was = view_at(frame ? frame - 1 : 0); float jx = 0, jy = 0;
            static const float game[4][2] = { { 0, -0.1667f }, { -0.25f, 0.1667f }, { 0.25f, -0.3889f }, { -0.375f, -0.0556f } };  // read in the game
            if (m.jitters == 4) { jx = game[frame % 4][0]; jy = game[frame % 4][1]; } else if (m.jitters > 1) ffxFsr3UpscalerGetJitterOffset(&jx, &jy, frame, m.jitters);
            Push p; memcpy(p.cam, now.cam, 16); memcpy(p.last, was.cam, 16); float size[4] = { (float)W, (float)H, jx, jy }; memcpy(p.size, size, 16);
            // detail: the size of the pixel that textures are filtered for. Temporal scalers get the one of the screen, as AMD asks for
            float misc[4] = { now.time, was.time, m.kind == REFERENCE ? 0.2f : m.kind == FRAGMENT ? 1.5f : 1.0f, (float)m.samples }; memcpy(p.misc, misc, 16);
            if (m.kind == FRAGMENT) { float s[4] = { SW, SH, 1.f / SW, 1.f / SH }; memcpy(ubo, s, 16); }
            if (m.kind == ENGINE) {
                const float T = 0.5774f, A = (float)DW / DH; auto basis = [](const float *c, float *f, float *r) { f[0] = sinf(c[3]); f[1] = 0; f[2] = cosf(c[3]); r[0] = f[2]; r[1] = 0; r[2] = -f[0]; };
                float F[3], R[3], f1[3], r1[3], u[41] = {}; basis(now.cam, F, R); basis(was.cam, f1, r1); memcpy(u, now.cam, 12); u[4] = SW; u[5] = SH; u[6] = DW; u[7] = DH;
                for (int k = 0; k < 3; k++) { float up = k == 1; u[8 + k] = r1[k] / (A * T); u[12 + k] = up / T; u[16 + k] = u[20 + k] = f1[k]; u[24 + k] = 2 * A * T * R[k]; u[28 + k] = -2 * T * up; u[32 + k] = F[k] - A * T * R[k] + T * up; }
                for (int k = 24; k < 36; k++) u[k] *= 500;  // to the far plane
                for (int row = 0; row < 4; row++) for (int k = 0; k < 3; k++) u[8 + row * 4 + 3] -= u[8 + row * 4 + k] * was.cam[k];
                u[36] = jx; u[37] = jy; u[38] = 0.9f; u[39] = 0.5f; u[40] = 0.9f;  // the last three are a guess: the game's were not read
                memcpy(ubo, u, sizeof u);
            }
            VkCommandBufferBeginInfo bi = { VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO }; VK(vkBeginCommandBuffer(cb, &bi)); vkCmdResetQueryPool(cb, ts, 0, 2);
            if (!cleared) { for (int i = 0; i < 4; i++) { to_general(cb, small[i].im); to_general(cb, big[i].im); } to_general(cb, result[0].im); to_general(cb, result[1].im); to_general(cb, eight.im); cleared = true; }
            if (!frame) { VkClearColorValue z = {}; VkImageSubresourceRange all = { 1, 0, 1, 0, 1 }; for (Image &r : result) vkCmdClearColorImage(cb, r.im, VK_IMAGE_LAYOUT_GENERAL, &z, 1, &all); barrier(cb); }
            vkCmdBindPipeline(cb, VK_PIPELINE_BIND_POINT_COMPUTE, scene); vkCmdBindDescriptorSets(cb, VK_PIPELINE_BIND_POINT_COMPUTE, scene_layout, 0, 1, &scene_sets[full], 0, 0); vkCmdPushConstants(cb, scene_layout, VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof p, &p);
            vkCmdDispatch(cb, (W + 7) / 8, (H + 7) / 8, 1); barrier(cb); vkCmdWriteTimestamp(cb, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, ts, 0);
            const int b = frame & 1; const Image *shown = full && !f ? &big[0] : &result[b], *from = full ? big : small;
            if (pipe) {
                VkRenderPassBeginInfo rb = { VK_STRUCTURE_TYPE_RENDER_PASS_BEGIN_INFO, 0, rp, frames[b], { { 0, 0 }, { DW, DH } }, 0, 0 }; vkCmdBeginRenderPass(cb, &rb, VK_SUBPASS_CONTENTS_INLINE); vkCmdBindPipeline(cb, VK_PIPELINE_BIND_POINT_GRAPHICS, pipe);
                vkCmdBindDescriptorSets(cb, VK_PIPELINE_BIND_POINT_GRAPHICS, frag_layout, 1, 1, &frag_sets[!b], 0, 0); vkCmdDraw(cb, 3, 1, 0, 0); vkCmdEndRenderPass(cb);
            }
            if (f) {
                const VkImageLayout g = VK_IMAGE_LAYOUT_GENERAL;
                fsr3_frame r = { { from[0].view, g }, { from[1].view, g }, { from[2].view, g }, result[b].view, jx, jy, (float)W, (float)H, 0.1f, 500, 1.0472f, 1000.f / 60, m.sharp, frame == 0 };
                if (!fsr3_record(f, cb, &r)) return 1;
            }
            barrier(cb); vkCmdWriteTimestamp(cb, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, ts, 1);
            VkImageBlit bl = { { 1, 0, 0, 1 }, { { 0, 0, 0 }, { DW, DH, 1 } }, { 1, 0, 0, 1 }, { { 0, 0, 0 }, { DW, DH, 1 } } }; vkCmdBlitImage(cb, shown->im, VK_IMAGE_LAYOUT_GENERAL, eight.im, VK_IMAGE_LAYOUT_GENERAL, 1, &bl, VK_FILTER_NEAREST); barrier(cb);
            VkBufferImageCopy cr = {}; cr.imageSubresource = { 1, 0, 0, 1 }; cr.imageExtent = { DW, DH, 1 }; vkCmdCopyImageToBuffer(cb, eight.im, VK_IMAGE_LAYOUT_GENERAL, bdown, 1, &cr); barrier(cb); VK(vkEndCommandBuffer(cb));
            VkSubmitInfo su = { VK_STRUCTURE_TYPE_SUBMIT_INFO }; su.commandBufferCount = 1; su.pCommandBuffers = &cb; VK(vkQueueSubmit(q, 1, &su, 0)); VK(vkQueueWaitIdle(q));
            uint64_t t[2]; VK(vkGetQueryPoolResults(dev, ts, 0, 2, sizeof t, t, 8, VK_QUERY_RESULT_64_BIT | VK_QUERY_RESULT_WAIT_BIT)); if (frame > 16) ms.push_back((double)(t[1] - t[0]) * pp.limits.timestampPeriod / 1e6);
            if (win < 0) continue;
            const int at_ = win * WINDOW + frame - (phase_end[win] - WINDOW); last.swap(got); memcpy(got.data(), down, got.size());
            if (m.kind == REFERENCE) ref[at_] = got;
            const uint8_t *o = got.data(), *g = ref[at_].data(); double e = 0; for (int k = 0; k < DW * DH * 4; k++) if (k % 4 != 3) { int x = o[k] - g[k]; e += x * x; }
            error[win] += e / (DW * DH * 3.0) / WINDOW; sharp[win] += sharpness(o) / WINDOW;
            if (at_ % WINDOW) { const uint8_t *o1 = last.data(), *g1 = ref[at_ - 1].data(); e = 0; for (int k = 1; k < DW * DH * 4; k += 4) e += abs((o[k] - o1[k]) - (g[k] - g1[k])); flicker[win] += e / (DW * DH) / (WINDOW - 1); }
            if (frame == phase_end[win] - 1) bmp(argv[3], m.name, frame, o);
        }
        std::sort(ms.begin(), ms.end()); printf("%-16s", m.name);
        for (int w = 0; w < 3; w++) printf(" | %s: PSNR %5.2f flicker %.2f sharp %.2f", phase_name[w], error[w] > 0 ? 10 * log10(65025 / error[w]) : 99, flicker[w], sharp[w]);
        printf(" | %.3f ms\n", ms.empty() || !(f || pipe) ? 0 : ms[ms.size() / 2]);
        if (f) fsr3_destroy(f);
    }
    return 0;
}
