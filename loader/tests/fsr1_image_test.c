// Scales a picture of our own from 1280x720 to 1920x1080 on the GPU, like the game's last pass, with each shader given
// (SPIR-V, interface of the SGSR shader). Prints the error against the same picture drawn at 1920x1080 and the GPU time.
//   fsr1_image_test VERTEX.spv OUTPUT_FOLDER NAME=FRAGMENT.spv ...
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <vulkan/vulkan.h>
#define VK(e) do { VkResult r_ = (e); if (r_) { printf("line %d: %s = %d\n", __LINE__, #e, r_); exit(1); } } while (0)
enum { SW = 1280, SH = 720, DW = 1920, DH = 1080, DRAWS = 200 };
static VkDevice dev; static VkPhysicalDeviceMemoryProperties mp;

static void pattern(double x, double y, double c[3]) {  // x and y from 0 to 1
    double u = x * 16 / 9, v = y, r = hypot(u - 0.45, v - 0.5), a = atan2(v - 0.5, u - 0.45), s = 0.75 - 0.35 * y;
    c[0] = s * 0.9; c[1] = s; c[2] = s * 1.1 > 1 ? 1 : s * 1.1;
    if (r < 0.36) { double k = sin(a * 36) > 0 ? 0.92 : 0.12; c[0] = k; c[1] = k * 0.9; c[2] = k * 0.7; }                 // star
    if (u > 0.9 && u < 1.3 && v > 0.1 && v < 0.5) { double k = fmod(v * 60 + (u - 0.9) * 9, 1) < 0.35 ? 0.1 : 0.8; c[0] = k * 0.6; c[1] = k * 0.8; c[2] = k; }  // stairs
    if (u > 1.35 && u < 1.72 && v > 0.1 && v < 0.5) { double k = sin(u * 210) * sin(v * 170 + u * 40) > 0.2 ? 0.85 : 0.25; c[0] = k * 0.4; c[1] = k; c[2] = k * 0.3; }  // leaves
    for (int i = 0; i < 9; i++) if (fabs((v - 0.6) - (u - 0.9) * (i - 4) * 0.12 - i * 0.03) < 0.0011 && u > 0.9 && u < 1.72) c[0] = c[1] = c[2] = 0.05;  // thin lines
}
static uint8_t *draw(int w, int h) {
    uint8_t *p = malloc((size_t)w * h * 4);
    for (int y = 0; y < h; y++) for (int x = 0; x < w; x++) {
        double sum[3] = { 0 }, c[3];
        for (int k = 0; k < 16; k++) { pattern((x + (k % 4 + 0.5) / 4) / w, (y + (k / 4 + 0.5) / 4) / h, c); for (int j = 0; j < 3; j++) sum[j] += c[j]; }
        for (int j = 0; j < 3; j++) p[(y * w + x) * 4 + j] = (uint8_t)(sum[j] / 16 * 255 + 0.5);
        p[(y * w + x) * 4 + 3] = 255;
    }
    return p;
}
static void bmp(const char *dir, const char *name, const uint8_t *p, int w, int h) {
    char path[600]; snprintf(path, sizeof path, "%s/%s.bmp", dir, name);
    FILE *f = fopen(path, "wb"); if (!f) { printf("cannot write %s\n", path); exit(1); }
    uint8_t hd[54] = { 'B', 'M' }; uint32_t size = (uint32_t)w * h * 4, v; int32_t nh = -h;
    v = 54 + size; memcpy(hd + 2, &v, 4); hd[10] = 54; hd[14] = 40; memcpy(hd + 18, &w, 4); memcpy(hd + 22, &nh, 4); hd[26] = 1; hd[28] = 32;
    fwrite(hd, 1, 54, f);
    for (int i = 0; i < w * h; i++) { uint8_t o[4] = { p[i * 4 + 2], p[i * 4 + 1], p[i * 4], 255 }; fwrite(o, 1, 4, f); }
    fclose(f);
}
static uint32_t mem_type(uint32_t bits, VkMemoryPropertyFlags want) {
    for (uint32_t i = 0; i < mp.memoryTypeCount; i++) if (bits >> i & 1 && (mp.memoryTypes[i].propertyFlags & want) == want) return i;
    printf("no memory type\n"); exit(1);
}
static VkBuffer buffer(VkDeviceSize n, VkBufferUsageFlags u, void **map) {
    VkBufferCreateInfo ci = { VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO, .size = n, .usage = u }; VkBuffer b; VK(vkCreateBuffer(dev, &ci, 0, &b));
    VkMemoryRequirements r; vkGetBufferMemoryRequirements(dev, b, &r);
    VkMemoryAllocateInfo ai = { VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, .allocationSize = r.size, .memoryTypeIndex = mem_type(r.memoryTypeBits, 2 | 4 | 8) };
    VkDeviceMemory m; VK(vkAllocateMemory(dev, &ai, 0, &m)); VK(vkBindBufferMemory(dev, b, m, 0)); VK(vkMapMemory(dev, m, 0, n, 0, map)); return b;
}
static VkImage image(int w, int h, VkImageUsageFlags u, VkImageView *view) {
    VkImageCreateInfo ci = { VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO, .imageType = VK_IMAGE_TYPE_2D, .format = VK_FORMAT_R8G8B8A8_UNORM, .extent = { w, h, 1 },
        .mipLevels = 1, .arrayLayers = 1, .samples = 1, .usage = u };
    VkImage im; VK(vkCreateImage(dev, &ci, 0, &im)); VkMemoryRequirements r; vkGetImageMemoryRequirements(dev, im, &r);
    VkMemoryAllocateInfo ai = { VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, .allocationSize = r.size, .memoryTypeIndex = mem_type(r.memoryTypeBits, 1) };
    VkDeviceMemory m; VK(vkAllocateMemory(dev, &ai, 0, &m)); VK(vkBindImageMemory(dev, im, m, 0));
    VkImageViewCreateInfo vi = { VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO, .image = im, .viewType = VK_IMAGE_VIEW_TYPE_2D, .format = ci.format, .subresourceRange = { 1, 0, 1, 0, 1 } };
    VK(vkCreateImageView(dev, &vi, 0, view)); return im;
}
static VkShaderModule module(const char *path) {
    static uint32_t code[1 << 18]; FILE *f = fopen(path, "rb"); if (!f) { printf("cannot read %s\n", path); exit(1); }
    size_t n = fread(code, 1, sizeof code, f); fclose(f);
    VkShaderModuleCreateInfo ci = { VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO, .codeSize = n, .pCode = code }; VkShaderModule m; VK(vkCreateShaderModule(dev, &ci, 0, &m)); return m;
}
static void barrier(VkCommandBuffer cb, VkImage im, VkImageLayout a, VkImageLayout b) {
    VkImageMemoryBarrier m = { VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER, 0, VK_ACCESS_MEMORY_WRITE_BIT, VK_ACCESS_MEMORY_READ_BIT, a, b, VK_QUEUE_FAMILY_IGNORED, VK_QUEUE_FAMILY_IGNORED, im, { 1, 0, 1, 0, 1 } };
    vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, 0, 0, 0, 0, 0, 1, &m);
}
int main(int argc, char **argv) {
    if (argc < 4) { puts("fsr1_image_test VERTEX.spv OUTPUT_FOLDER NAME=FRAGMENT.spv ..."); return 2; }
    VkApplicationInfo app = { VK_STRUCTURE_TYPE_APPLICATION_INFO, .apiVersion = VK_API_VERSION_1_1 };
    VkInstanceCreateInfo ic = { VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO, .pApplicationInfo = &app }; VkInstance inst; VK(vkCreateInstance(&ic, 0, &inst));
    uint32_t one = 1; VkPhysicalDevice pd; vkEnumeratePhysicalDevices(inst, &one, &pd); vkGetPhysicalDeviceMemoryProperties(pd, &mp);
    VkPhysicalDeviceProperties pp; vkGetPhysicalDeviceProperties(pd, &pp); printf("%s\n", pp.deviceName);
    float prio = 1; VkDeviceQueueCreateInfo qc = { VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO, .queueCount = 1, .pQueuePriorities = &prio };  // family 0: graphics
    VkPhysicalDeviceFeatures ft = { .shaderImageGatherExtended = 1 };
    VkDeviceCreateInfo dc = { VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO, .queueCreateInfoCount = 1, .pQueueCreateInfos = &qc, .pEnabledFeatures = &ft }; VK(vkCreateDevice(pd, &dc, 0, &dev));
    VkQueue q; vkGetDeviceQueue(dev, 0, 0, &q);

    uint8_t *small = draw(SW, SH), *ref = draw(DW, DH); void *up, *down, *ub; bmp(argv[2], "reference", ref, DW, DH);
    VkBuffer bup = buffer(SW * SH * 4, VK_BUFFER_USAGE_TRANSFER_SRC_BIT, &up), bdown = buffer(DW * DH * 4, VK_BUFFER_USAGE_TRANSFER_DST_BIT, &down), bub = buffer(256, VK_BUFFER_USAGE_UNIFORM_BUFFER_BIT, &ub);
    memcpy(up, small, SW * SH * 4); memcpy(ub, (float[4]){ SW, SH, 1.f / SW, 1.f / SH }, 16);
    VkImageView sv, dv; VkImage si = image(SW, SH, VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT, &sv), di = image(DW, DH, VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT, &dv);
    VkSamplerCreateInfo sc = { VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO, .magFilter = 1, .minFilter = 1, .addressModeU = 2, .addressModeV = 2, .addressModeW = 2 }; VkSampler smp; VK(vkCreateSampler(dev, &sc, 0, &smp));

    VkDescriptorSetLayoutBinding lb[2] = { { 0, VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER, 1, VK_SHADER_STAGE_FRAGMENT_BIT, 0 }, { 1, VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, 1, VK_SHADER_STAGE_FRAGMENT_BIT, 0 } };
    VkDescriptorSetLayoutCreateInfo l0 = { VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO }, l1 = { VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO, .bindingCount = 2, .pBindings = lb };
    VkDescriptorSetLayout sl[2]; VK(vkCreateDescriptorSetLayout(dev, &l0, 0, &sl[0])); VK(vkCreateDescriptorSetLayout(dev, &l1, 0, &sl[1]));
    VkPipelineLayoutCreateInfo lc = { VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO, .setLayoutCount = 2, .pSetLayouts = sl }; VkPipelineLayout pl; VK(vkCreatePipelineLayout(dev, &lc, 0, &pl));
    VkDescriptorPoolSize ps[2] = { { VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER, 1 }, { VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, 1 } };
    VkDescriptorPoolCreateInfo dp = { VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO, .maxSets = 1, .poolSizeCount = 2, .pPoolSizes = ps }; VkDescriptorPool pool; VK(vkCreateDescriptorPool(dev, &dp, 0, &pool));
    VkDescriptorSetAllocateInfo da = { VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO, .descriptorPool = pool, .descriptorSetCount = 1, .pSetLayouts = &sl[1] }; VkDescriptorSet ds; VK(vkAllocateDescriptorSets(dev, &da, &ds));
    VkDescriptorBufferInfo dbi = { bub, 0, 16 }; VkDescriptorImageInfo dii = { smp, sv, VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL };
    VkWriteDescriptorSet wr[2] = { { VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET, 0, ds, 0, 0, 1, VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER, 0, &dbi, 0 }, { VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET, 0, ds, 1, 0, 1, VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, &dii, 0, 0 } };
    vkUpdateDescriptorSets(dev, 2, wr, 0, 0);

    VkAttachmentDescription at = { 0, VK_FORMAT_R8G8B8A8_UNORM, 1, VK_ATTACHMENT_LOAD_OP_DONT_CARE, VK_ATTACHMENT_STORE_OP_STORE, 2, 1, VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL };
    VkAttachmentReference ar = { 0, VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL }; VkSubpassDescription sp = { .colorAttachmentCount = 1, .pColorAttachments = &ar };
    VkRenderPassCreateInfo rc = { VK_STRUCTURE_TYPE_RENDER_PASS_CREATE_INFO, .attachmentCount = 1, .pAttachments = &at, .subpassCount = 1, .pSubpasses = &sp }; VkRenderPass rp; VK(vkCreateRenderPass(dev, &rc, 0, &rp));
    VkFramebufferCreateInfo fc = { VK_STRUCTURE_TYPE_FRAMEBUFFER_CREATE_INFO, .renderPass = rp, .attachmentCount = 1, .pAttachments = &dv, .width = DW, .height = DH, .layers = 1 }; VkFramebuffer fb; VK(vkCreateFramebuffer(dev, &fc, 0, &fb));
    VkQueryPoolCreateInfo qp = { VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO, .queryType = VK_QUERY_TYPE_TIMESTAMP, .queryCount = 2 }; VkQueryPool ts; VK(vkCreateQueryPool(dev, &qp, 0, &ts));
    VkCommandPoolCreateInfo cp = { VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO, .flags = 2 }; VkCommandPool cpool; VK(vkCreateCommandPool(dev, &cp, 0, &cpool));
    VkCommandBufferAllocateInfo ca = { VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO, .commandPool = cpool, .commandBufferCount = 1 }; VkCommandBuffer cb; VK(vkAllocateCommandBuffers(dev, &ca, &cb));
    VkShaderModule vs = module(argv[1]);
    for (int i = 3; i < argc; i++) {
        char *eq = strchr(argv[i], '='); if (!eq) return 2; *eq = 0;
        VkPipelineShaderStageCreateInfo st[2] = { { VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, .stage = VK_SHADER_STAGE_VERTEX_BIT, .module = vs, .pName = "main" }, { VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, .stage = VK_SHADER_STAGE_FRAGMENT_BIT, .module = module(eq + 1), .pName = "main" } };
        VkPipelineVertexInputStateCreateInfo vi = { VK_STRUCTURE_TYPE_PIPELINE_VERTEX_INPUT_STATE_CREATE_INFO }; VkPipelineInputAssemblyStateCreateInfo ia = { VK_STRUCTURE_TYPE_PIPELINE_INPUT_ASSEMBLY_STATE_CREATE_INFO, .topology = VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST };
        VkViewport vp = { 0, 0, DW, DH, 0, 1 }; VkRect2D all = { { 0, 0 }, { DW, DH } }; VkPipelineViewportStateCreateInfo vw = { VK_STRUCTURE_TYPE_PIPELINE_VIEWPORT_STATE_CREATE_INFO, .viewportCount = 1, .pViewports = &vp, .scissorCount = 1, .pScissors = &all };
        VkPipelineRasterizationStateCreateInfo rs = { VK_STRUCTURE_TYPE_PIPELINE_RASTERIZATION_STATE_CREATE_INFO, .lineWidth = 1 }; VkPipelineMultisampleStateCreateInfo ms = { VK_STRUCTURE_TYPE_PIPELINE_MULTISAMPLE_STATE_CREATE_INFO, .rasterizationSamples = 1 };
        VkPipelineColorBlendAttachmentState ba = { .colorWriteMask = 15 }; VkPipelineColorBlendStateCreateInfo bs = { VK_STRUCTURE_TYPE_PIPELINE_COLOR_BLEND_STATE_CREATE_INFO, .attachmentCount = 1, .pAttachments = &ba };
        VkGraphicsPipelineCreateInfo gp = { VK_STRUCTURE_TYPE_GRAPHICS_PIPELINE_CREATE_INFO, .stageCount = 2, .pStages = st, .pVertexInputState = &vi, .pInputAssemblyState = &ia, .pViewportState = &vw, .pRasterizationState = &rs, .pMultisampleState = &ms, .pColorBlendState = &bs, .layout = pl, .renderPass = rp };
        VkPipeline pipe; VK(vkCreateGraphicsPipelines(dev, 0, 1, &gp, 0, &pipe));
        VkCommandBufferBeginInfo bi = { VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO }; VK(vkBeginCommandBuffer(cb, &bi)); vkCmdResetQueryPool(cb, ts, 0, 2);
        VkBufferImageCopy cr = { .imageSubresource = { 1, 0, 0, 1 }, .imageExtent = { SW, SH, 1 } };
        barrier(cb, si, VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL); vkCmdCopyBufferToImage(cb, bup, si, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, 1, &cr); barrier(cb, si, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL);
        VkRenderPassBeginInfo rb = { VK_STRUCTURE_TYPE_RENDER_PASS_BEGIN_INFO, .renderPass = rp, .framebuffer = fb, .renderArea = all }; vkCmdBeginRenderPass(cb, &rb, 0); vkCmdBindPipeline(cb, 0, pipe); vkCmdBindDescriptorSets(cb, 0, pl, 1, 1, &ds, 0, 0);
        vkCmdDraw(cb, 3, 1, 0, 0); vkCmdWriteTimestamp(cb, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, ts, 0); for (int k = 0; k < DRAWS; k++) vkCmdDraw(cb, 3, 1, 0, 0); vkCmdWriteTimestamp(cb, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, ts, 1); vkCmdEndRenderPass(cb);
        cr.imageExtent = (VkExtent3D){ DW, DH, 1 }; barrier(cb, di, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL); vkCmdCopyImageToBuffer(cb, di, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, bdown, 1, &cr); VK(vkEndCommandBuffer(cb));
        VkSubmitInfo su = { VK_STRUCTURE_TYPE_SUBMIT_INFO, .commandBufferCount = 1, .pCommandBuffers = &cb }; VK(vkQueueSubmit(q, 1, &su, 0)); VK(vkQueueWaitIdle(q));
        uint64_t t[2]; VK(vkGetQueryPoolResults(dev, ts, 0, 2, sizeof t, t, 8, VK_QUERY_RESULT_64_BIT)); const uint8_t *o = down; double e = 0; int worst = 0;
        for (int k = 0; k < DW * DH * 4; k++) if (k % 4 != 3) { int x = abs(o[k] - ref[k]); e += x * x; if (x > worst) worst = x; }
        printf("%-12s PSNR %.2f dB, worst %d, %.3f ms\n", argv[i], 10 * log10(255.0 * 255 / (e / (DW * DH * 3.0))), worst, (t[1] - t[0]) * pp.limits.timestampPeriod / 1e6 / DRAWS); bmp(argv[2], argv[i], o, DW, DH);
    }
    return 0;
}
