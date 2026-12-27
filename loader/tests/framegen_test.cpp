// Frame generation (loader/fsr3/framegen_vk.h) without the game: the scene of fsr3_test.cpp at 60 frames a second, with an interface on top. The picture
// made between two frames is compared with the same scene drawn at that very moment. See docs/frame_generation.md.
//   framegen_test SCENE.spv OUTPUT_FOLDER [WORLD_W WORLD_H OUT_W OUT_H]
#define NOMINMAX
#include <windows.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <algorithm>
#include <vector>
#include "framegen_vk.h"
#define VK(e) do { VkResult r_ = (e); if (r_) { printf("line %d: %s = %d\n", __LINE__, #e, r_); exit(1); } } while (0)
static int SW = 1280, SH = 720, DW = 1920, DH = 1080;
static VkDevice dev; static VkPhysicalDevice pd; static VkPhysicalDeviceMemoryProperties mp; static VkQueue q; static VkCommandBuffer cb;
struct Image { VkImage im; VkImageView view; };
struct Push { float cam[4], last[4], size[4], misc[4]; };
typedef std::vector<uint8_t> Picture;

static uint32_t mem_type(uint32_t bits, VkMemoryPropertyFlags want) {
    for (uint32_t i = 0; i < mp.memoryTypeCount; i++) if (bits >> i & 1 && (mp.memoryTypes[i].propertyFlags & want) == want) return i;
    printf("no memory type\n"); exit(1);
}
static VkBuffer buffer(VkDeviceSize n, VkBufferUsageFlags u, VkMemoryPropertyFlags want, void **map) {
    VkBufferCreateInfo ci = { VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO }; ci.size = n; ci.usage = u; VkBuffer b; VK(vkCreateBuffer(dev, &ci, 0, &b));
    VkMemoryRequirements r; vkGetBufferMemoryRequirements(dev, b, &r); VkMemoryAllocateInfo ai = { VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, 0, r.size, mem_type(r.memoryTypeBits, want) };
    VkDeviceMemory m; VK(vkAllocateMemory(dev, &ai, 0, &m)); VK(vkBindBufferMemory(dev, b, m, 0)); VK(vkMapMemory(dev, m, 0, n, 0, map)); return b;
}
static Image image(int w, int h, VkFormat format) {
    Image i = {}; VkImageCreateInfo ci = { VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO }; ci.imageType = VK_IMAGE_TYPE_2D; ci.format = format; ci.extent = { (uint32_t)w, (uint32_t)h, 1 };
    ci.mipLevels = ci.arrayLayers = 1; ci.samples = VK_SAMPLE_COUNT_1_BIT; ci.usage = VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT; VK(vkCreateImage(dev, &ci, 0, &i.im));
    VkMemoryRequirements r; vkGetImageMemoryRequirements(dev, i.im, &r); VkMemoryAllocateInfo ai = { VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, 0, r.size, mem_type(r.memoryTypeBits, 1) };
    VkDeviceMemory m; VK(vkAllocateMemory(dev, &ai, 0, &m)); VK(vkBindImageMemory(dev, i.im, m, 0));
    VkImageViewCreateInfo vi = { VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO }; vi.image = i.im; vi.viewType = VK_IMAGE_VIEW_TYPE_2D; vi.format = format; vi.subresourceRange = { 1, 0, 1, 0, 1 }; VK(vkCreateImageView(dev, &vi, 0, &i.view));
    return i;
}
static void barrier() {
    VkMemoryBarrier m = { VK_STRUCTURE_TYPE_MEMORY_BARRIER, 0, VK_ACCESS_MEMORY_WRITE_BIT, VK_ACCESS_MEMORY_READ_BIT | VK_ACCESS_MEMORY_WRITE_BIT };
    vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, 0, 1, &m, 0, 0, 0, 0);
}
static void begin() { VkCommandBufferBeginInfo bi = { VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO }; VK(vkBeginCommandBuffer(cb, &bi)); barrier(); }
static void run() { barrier(); VK(vkEndCommandBuffer(cb)); VkSubmitInfo su = { VK_STRUCTURE_TYPE_SUBMIT_INFO }; su.commandBufferCount = 1; su.pCommandBuffers = &cb; VK(vkQueueSubmit(q, 1, &su, 0)); VK(vkQueueWaitIdle(q)); }

// The interface: what covers (0 to 1) and its colour, over the whole picture
struct Layer { int w, h; std::vector<float> a; std::vector<uint8_t> c; Layer(int w_, int h_) : w(w_), h(h_), a(w_ * h_), c(w_ * h_ * 3) {}
    void put(int x, int y, float v, const uint8_t *rgb) { if (x < 0 || y < 0 || x >= w || y >= h || v <= 0) return; float &o = a[y * w + x]; uint8_t *k = &c[(y * w + x) * 3]; float n = v + o * (1 - v); for (int i = 0; i < 3; i++) k[i] = (uint8_t)((rgb[i] * v + k[i] * o * (1 - v)) / n + 0.5f); o = n; }
    void box(int x, int y, int bw, int bh, float v, uint8_t r, uint8_t g, uint8_t b) { uint8_t k[3] = { r, g, b }; for (int j = 0; j < bh; j++) for (int i = 0; i < bw; i++) put(x + i, y + j, v, k); }
    void text(int x, int y, int size, const wchar_t *t, uint8_t r = 240, uint8_t g = 240, uint8_t b = 240) {
        int tw = size * (int)wcslen(t) + 8, th = size * 2; BITMAPINFO bi = {}; bi.bmiHeader = { sizeof(BITMAPINFOHEADER), tw, -th, 1, 32 }; void *bits; HDC dc = CreateCompatibleDC(0); HBITMAP bm = CreateDIBSection(dc, &bi, 0, &bits, 0, 0);
        HFONT f = CreateFontW(-size, 0, 0, 0, FW_SEMIBOLD, 0, 0, 0, DEFAULT_CHARSET, 0, 0, ANTIALIASED_QUALITY, 0, L"Segoe UI"); SelectObject(dc, bm); SelectObject(dc, f); SetTextColor(dc, 0xffffff); SetBkColor(dc, 0); TextOutW(dc, 2, 2, t, (int)wcslen(t)); GdiFlush();
        uint8_t k[3] = { r, g, b }; for (int j = 0; j < th; j++) for (int i = 0; i < tw; i++) put(x + i, y + j, ((uint8_t *)bits)[(j * tw + i) * 4 + 1] / 255.f, k); DeleteDC(dc); DeleteObject(bm); DeleteObject(f);
    }
};
static void over(Picture &p, const Layer &l, int x0 = 0, int y0 = 0) {
    for (int y = std::max(0, -y0); y < l.h && y + y0 < DH; y++) for (int x = std::max(0, -x0); x < l.w && x + x0 < DW; x++) { float a = l.a[y * l.w + x]; if (a > 0) for (int k = 0; k < 3; k++) { uint8_t &o = p[((y + y0) * DW + x + x0) * 4 + k]; o = (uint8_t)(o * (1 - a) + l.c[(y * l.w + x) * 3 + k] * a + 0.5f); } }
}
static Layer interface_() {
    Layer l(DW, DH); const int u = DH / 1080;
    l.box(60 * u, 60 * u, 420 * u, 150 * u, .45f, 10, 14, 22); l.text(76 * u, 66 * u, 28 * u, L"Objective: reach the tower"); l.text(76 * u, 108 * u, 18 * u, L"Small text of the interface, 18 pixels"); l.text(76 * u, 140 * u, 14 * u, L"Even smaller text, 14 pixels: 0123456789", 200, 210, 220);
    l.box(DW - 300 * u, 60 * u, 240 * u, 240 * u, .5f, 20, 40, 60); for (int i = 1; i < 6; i++) { l.box(DW - (300 - 40 * i) * u, 60 * u, u, 240 * u, .5f, 160, 200, 220); l.box(DW - 300 * u, (60 + 40 * i) * u, 240 * u, u, .5f, 160, 200, 220); }
    l.box(DW / 2 - 12 * u, DH / 2 - u, 24 * u, 2 * u, .9f, 255, 255, 255); l.box(DW / 2 - u, DH / 2 - 12 * u, 2 * u, 24 * u, .9f, 255, 255, 255);
    l.box(DW / 2 - 300 * u, DH - 110 * u, 600 * u, 14 * u, .8f, 220, 60, 40); l.box(DW / 2 - 300 * u, DH - 90 * u, 430 * u, 10 * u, .8f, 240, 240, 240);
    l.text(DW - 330 * u, DH - 170 * u, 64 * u, L"30"); l.text(DW - 240 * u, DH - 140 * u, 32 * u, L"/ 240", 190, 190, 190); l.text(70 * u, DH - 130 * u, 24 * u, L"Ability ready  [E]", 250, 210, 90);
    return l;
}

struct Motion { const char *name; float x, z, turn, time; };  // metres, degrees and seconds of the objects, for each second
static void camera(const Motion &m, float t, float *cam, float *time) { cam[0] = m.x * t; cam[1] = 1.7f; cam[2] = m.z * t; cam[3] = (m.turn * (t - 0.17f)) * 0.0174533f; *time = 0.3f + m.time * t; }
static void bmp(const char *dir, const char *name, const char *what, const Picture &p) {
    char path[600]; snprintf(path, sizeof path, "%s/%s_%s.bmp", dir, name, what); for (char *c = path + strlen(dir); *c; c++) if (*c == ' ') *c = '_';
    FILE *f = fopen(path, "wb"); if (!f) { printf("cannot write %s\n", path); exit(1); } uint8_t hd[54] = { 'B', 'M' }; uint32_t v = 54 + DW * DH * 4; int32_t w = DW, nh = -DH;
    memcpy(hd + 2, &v, 4); hd[10] = 54; hd[14] = 40; memcpy(hd + 18, &w, 4); memcpy(hd + 22, &nh, 4); hd[26] = 1; hd[28] = 32; fwrite(hd, 1, 54, f);
    Picture o(p); for (int i = 0; i < DW * DH; i++) std::swap(o[i * 4], o[i * 4 + 2]); fwrite(o.data(), 1, o.size(), f); fclose(f);
}
struct Score { double e[2] = {}, bad[2] = {}, n[2] = {}, sharp = 0, sharp_ref = 0; };
static void compare(Score &s, const Picture &p, const Picture &ref, const std::vector<uint8_t> &hud) {
    for (int y = 0; y < DH - 1; y++) for (int x = 0; x < DW - 1; x++) {
        int i = (y * DW + x) * 4, h = hud[y * DW + x], worst = 0; for (int k = 0; k < 3; k++) { int d = abs(p[i + k] - ref[i + k]); s.e[h] += d * d / 3.0; worst = std::max(worst, d); }
        s.bad[h] += worst > 40; s.n[h]++; if (h) { s.sharp += abs(p[i + 1] - p[i + 5]) + abs(p[i + 1] - p[i + DW * 4 + 1]); s.sharp_ref += abs(ref[i + 1] - ref[i + 5]) + abs(ref[i + 1] - ref[i + DW * 4 + 1]); }
    }
}

int main(int argc, char **argv) {
    if (argc != 3 && argc != 7) { puts("framegen_test SCENE.spv OUTPUT_FOLDER [WORLD_W WORLD_H OUT_W OUT_H]"); return 2; }
    if (argc == 7) { SW = atoi(argv[3]); SH = atoi(argv[4]); DW = atoi(argv[5]); DH = atoi(argv[6]); } setvbuf(stdout, 0, _IONBF, 0);
    VkApplicationInfo app = { VK_STRUCTURE_TYPE_APPLICATION_INFO }; app.apiVersion = VK_API_VERSION_1_1; VkInstanceCreateInfo ic = { VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO }; ic.pApplicationInfo = &app;
    const char *layer = "VK_LAYER_KHRONOS_validation"; if (getenv("FSR3_VALIDATE")) { ic.enabledLayerCount = 1; ic.ppEnabledLayerNames = &layer; }
    VkInstance inst; VK(vkCreateInstance(&ic, 0, &inst)); uint32_t one = 1; vkEnumeratePhysicalDevices(inst, &one, &pd); vkGetPhysicalDeviceMemoryProperties(pd, &mp); VkPhysicalDeviceProperties pp; vkGetPhysicalDeviceProperties(pd, &pp);
    float prio = 1; VkDeviceQueueCreateInfo qc = { VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO, 0, 0, 0, 1, &prio }; VkPhysicalDeviceFeatures ft = {}; ft.shaderStorageImageExtendedFormats = ft.shaderStorageImageReadWithoutFormat = ft.shaderStorageImageWriteWithoutFormat = 1;
    VkDeviceCreateInfo dc = { VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO }; dc.queueCreateInfoCount = 1; dc.pQueueCreateInfos = &qc; dc.pEnabledFeatures = &ft; VK(vkCreateDevice(pd, &dc, 0, &dev)); vkGetDeviceQueue(dev, 0, 0, &q);
    VkCommandPoolCreateInfo cp = { VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO, 0, 2 }; VkCommandPool cpool; VK(vkCreateCommandPool(dev, &cp, 0, &cpool)); VkCommandBufferAllocateInfo ca = { VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO, 0, cpool, VK_COMMAND_BUFFER_LEVEL_PRIMARY, 1 }; VK(vkAllocateCommandBuffers(dev, &ca, &cb));
    VkQueryPoolCreateInfo qp = { VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO }; qp.queryType = VK_QUERY_TYPE_TIMESTAMP; qp.queryCount = 2; VkQueryPool ts; VK(vkCreateQueryPool(dev, &qp, 0, &ts));
    void *down, *up; const VkDeviceSize bytes = (VkDeviceSize)DW * DH * 4; VkBuffer bdown = buffer(bytes, VK_BUFFER_USAGE_TRANSFER_DST_BIT, 2 | 4 | 8, &down), bup = buffer(bytes, VK_BUFFER_USAGE_TRANSFER_SRC_BIT, 2 | 4, &up);
    const VkFormat formats[4] = { VK_FORMAT_R16G16B16A16_SFLOAT, VK_FORMAT_R32_SFLOAT, VK_FORMAT_R16G16_SFLOAT, VK_FORMAT_R32_SFLOAT }, E8 = VK_FORMAT_R8G8B8A8_UNORM;
    Image world[4], big[4]; for (int i = 0; i < 4; i++) { world[i] = image(SW, SH, formats[i]); big[i] = image(DW, DH, formats[i]); } Image scene8 = image(DW, DH, E8), shown8 = image(DW, DH, E8), made = image(DW, DH, E8);

    FILE *sf = fopen(argv[1], "rb"); if (!sf) { printf("cannot read %s\n", argv[1]); return 1; } static uint32_t code[1 << 16]; size_t cn = fread(code, 1, sizeof code, sf); fclose(sf);
    VkShaderModuleCreateInfo mi = { VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO, 0, 0, cn, code }; VkShaderModule mod; VK(vkCreateShaderModule(dev, &mi, 0, &mod));
    VkDescriptorPoolSize ps = { VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, 8 }; VkDescriptorPoolCreateInfo dp = { VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO, 0, 0, 2, 1, &ps }; VkDescriptorPool pool; VK(vkCreateDescriptorPool(dev, &dp, 0, &pool));
    VkDescriptorSetLayoutBinding sb[4]; for (uint32_t i = 0; i < 4; i++) sb[i] = { i, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, 1, VK_SHADER_STAGE_COMPUTE_BIT, 0 }; VkDescriptorSetLayoutCreateInfo lc = { VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO, 0, 0, 4, sb }; VkDescriptorSetLayout sl; VK(vkCreateDescriptorSetLayout(dev, &lc, 0, &sl));
    VkPushConstantRange pr = { VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof(Push) }; VkPipelineLayoutCreateInfo pc = { VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO, 0, 0, 1, &sl, 1, &pr }; VkPipelineLayout layout; VK(vkCreatePipelineLayout(dev, &pc, 0, &layout));
    VkComputePipelineCreateInfo cc = { VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO }; cc.stage = { VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, 0, 0, VK_SHADER_STAGE_COMPUTE_BIT, mod, "main", 0 }; cc.layout = layout; VkPipeline pipe; VK(vkCreateComputePipelines(dev, 0, 1, &cc, 0, &pipe));
    VkDescriptorSet sets[2]; for (int b = 0; b < 2; b++) { VkDescriptorSetAllocateInfo da = { VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO, 0, pool, 1, &sl }; VK(vkAllocateDescriptorSets(dev, &da, &sets[b]));
        for (uint32_t i = 0; i < 4; i++) { VkDescriptorImageInfo ii = { 0, (b ? big : world)[i].view, VK_IMAGE_LAYOUT_GENERAL }; VkWriteDescriptorSet w = { VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET, 0, sets[b], i, 0, 1, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, &ii, 0, 0 }; vkUpdateDescriptorSets(dev, 1, &w, 0, 0); } }
    begin(); { Image *all[11]; for (int i = 0; i < 4; i++) { all[i] = &world[i]; all[4 + i] = &big[i]; } all[8] = &scene8; all[9] = &shown8; all[10] = &made;
        for (Image *i : all) { VkImageMemoryBarrier m = { VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER, 0, 0, VK_ACCESS_MEMORY_READ_BIT | VK_ACCESS_MEMORY_WRITE_BIT, VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_GENERAL, ~0u, ~0u, i->im, { 1, 0, 1, 0, 1 } }; vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, 0, 0, 0, 0, 0, 1, &m); } } run();

    const VkBufferImageCopy whole = { 0, 0, 0, { 1, 0, 0, 1 }, {}, { (uint32_t)DW, (uint32_t)DH, 1 } };
    auto trace = [&](const Motion &m, float t, float before, bool full) { Push p; float last_time; camera(m, t, p.cam, &p.misc[0]); camera(m, before, p.last, &last_time); p.misc[1] = last_time; p.misc[2] = full ? 0.2f * 1080 / DH : 1; p.misc[3] = !full ? 1.f : DH > 1080 ? 16.f : 64.f;
        float size[4] = { (float)(full ? DW : SW), (float)(full ? DH : SH), 0, 0 }; memcpy(p.size, size, 16); vkCmdBindPipeline(cb, VK_PIPELINE_BIND_POINT_COMPUTE, pipe); vkCmdBindDescriptorSets(cb, VK_PIPELINE_BIND_POINT_COMPUTE, layout, 0, 1, &sets[full], 0, 0);
        vkCmdPushConstants(cb, layout, VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof p, &p); vkCmdDispatch(cb, ((int)size[0] + 7) / 8, ((int)size[1] + 7) / 8, 1); barrier(); };
    auto read = [&](const Image &i) { begin(); vkCmdCopyImageToBuffer(cb, i.im, VK_IMAGE_LAYOUT_GENERAL, bdown, 1, &whole); run(); return Picture((uint8_t *)down, (uint8_t *)down + bytes); };
    auto draw = [&](const Motion &m, float t, float before) { begin(); trace(m, t, before, true); VkImageBlit bl = { { 1, 0, 0, 1 }, { {}, { DW, DH, 1 } }, { 1, 0, 0, 1 }, { {}, { DW, DH, 1 } } }; vkCmdBlitImage(cb, big[0].im, VK_IMAGE_LAYOUT_GENERAL, scene8.im, VK_IMAGE_LAYOUT_GENERAL, 1, &bl, VK_FILTER_NEAREST); run(); return read(scene8); };

    const int u = DH / 1080; const Layer hud = interface_(); Layer tag(200 * u, 50 * u); tag.box(0, 34 * u, 180 * u, 6 * u, .9f, 230, 70, 50); tag.text(30 * u, 0, 22 * u, L"Moving ball");
    auto tag_at = [&](const Motion &m, float t, int *x, int *y) { float c[4], time; camera(m, t, c, &time); float b[3] = { sinf(time * 1.3f) * 3 - 1 - c[0], 2.2f - c[1], 8 - c[2] }, z = b[0] * sinf(c[3]) + b[2] * cosf(c[3]), r = b[0] * cosf(c[3]) - b[2] * sinf(c[3]); *x = (int)lround((r / z / 0.5774 / DW * DH * .5 + .5) * DW) - 90 * u; *y = (int)lround((.5 - b[1] / z / 0.5774 * .5) * DH) - 40 * u; return z > 1; };
    auto dress = [&](Picture p, const Motion &m, float t) { int x, y; if (tag_at(m, t, &x, &y)) over(p, tag, x, y); over(p, hud); return p; };
    std::vector<uint8_t> still(DW * DH); for (int y = 0; y < DH; y++) for (int x = 0; x < DW; x++) if (hud.a[y * DW + x] > 0) for (int j = -6 * u; j <= 6 * u; j++) for (int i = -6 * u; i <= 6 * u; i++) if (x + i >= 0 && x + i < DW && y + j >= 0 && y + j < DH) still[(y + j) * DW + x + i] = 1;

    const Motion moves[] = { { "still", 0, 0, 0, 0 }, { "only objects", 0, 0, 0, 1 }, { "walk", 2, 1, -7, 1 }, { "run sideways", 6, 0, 0, 1 }, { "turn 45 a second", 0, 0, 45, 1 }, { "turn 180 a second", 0, 0, 180, 1 } };
    printf("%s, world %dx%d, picture %dx%d\n", pp.deviceName, SW, SH, DW, DH);
    for (const Motion &m : moves) {
        framegen *g[2]; uint64_t size = 0; for (framegen *&f : g) { f = framegen_create(vkGetInstanceProcAddr, inst, pd, vkGetDeviceProcAddr, dev, SW, SH, DW, DH, E8, 1, [](const char *t) { printf("framegen: %s\n", t); }); if (!f) return 1; size = framegen_memory(f); }
        Score s[4]; std::vector<double> ms; Picture last, now, got[2]; enum { FRAMES = 20, FROM = 8 };
        for (int i = 0; i < FRAMES; i++) {
            const float t = i / 60.f, before = (i ? i - 1 : 0) / 60.f; last.swap(now); now = dress(draw(m, t, before), m, t); memcpy(up, now.data(), bytes);
            begin(); vkCmdCopyBufferToImage(cb, bup, shown8.im, VK_IMAGE_LAYOUT_GENERAL, 1, &whole); trace(m, t, before, false); run();
            for (int k = 0; k < 2; k++) {  // 0: with the picture without interface
                const VkImageLayout G = VK_IMAGE_LAYOUT_GENERAL; framegen_frame f = {}; f.shown = { shown8.im, shown8.view, G }; if (!k) f.scene = { scene8.im, scene8.view, G }; f.depth = { world[1].im, world[1].view, G }; f.motion = { world[2].im, world[2].view, G }; f.output = { made.im, made.view, G };
                f.motion_x = (float)SW; f.motion_y = (float)SH; f.near_plane = 0.1f; f.far_plane = 500; f.fov_y = 1.0472f; f.frame_ms = 1000.f / 60; f.reset = !i;
                begin(); vkCmdResetQueryPool(cb, ts, 0, 2); vkCmdWriteTimestamp(cb, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, ts, 0); if (!framegen_record(g[k], cb, &f)) return 1; barrier(); vkCmdWriteTimestamp(cb, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, ts, 1); run();
                uint64_t c[2]; VK(vkGetQueryPoolResults(dev, ts, 0, 2, sizeof c, c, 8, VK_QUERY_RESULT_64_BIT | VK_QUERY_RESULT_WAIT_BIT)); if (i >= FROM && !k) ms.push_back((double)(c[1] - c[0]) * pp.limits.timestampPeriod / 1e6);
                if (i >= FROM) got[k] = read(made);
            }
            if (i < FROM) continue;
            const float half = (i - 0.5f) / 60; const Picture truth = dress(draw(m, half, before), m, half); Picture mix(bytes); for (size_t j = 0; j < bytes; j++) mix[j] = (uint8_t)((last[j] + now[j] + 1) / 2);
            const Picture *all[4] = { &last, &mix, &got[0], &got[1] }; for (int k = 0; k < 4; k++) compare(s[k], *all[k], truth, still);
            if (i == FRAMES - 1) { bmp(argv[2], m.name, "0_last", last); bmp(argv[2], m.name, "1_true", truth); bmp(argv[2], m.name, "2_made", got[0]); bmp(argv[2], m.name, "3_made_without_scene", got[1]); bmp(argv[2], m.name, "4_now", now); }
        }
        std::sort(ms.begin(), ms.end()); printf("%s: %.2f ms, worst %.2f, %.0f MB\n", m.name, ms[ms.size() / 2], ms.back(), size / 1048576.0);
        const char *names[4] = { "last picture again", "mix of the two", "made", "made, interface not apart" };
        for (int k = 0; k < 4; k++) { auto db = [&](int h) { return s[k].e[h] > 0 ? 10 * log10(65025 * s[k].n[h] / s[k].e[h]) : 99; }; printf("  %-26s world: PSNR %5.2f, wrong %5.2f %% | interface: PSNR %5.2f, wrong %5.2f %%, sharpness %.0f %%\n", names[k], db(0), 100 * s[k].bad[0] / s[k].n[0], db(1), 100 * s[k].bad[1] / s[k].n[1], 100 * s[k].sharp / s[k].sharp_ref); }
        if (&m == &moves[2]) {  // another place at once, without saying so: the picture made must be one of the two, not a mix
            const Motion there = { "", 0, 0, 0, 0 }; Motion far_ = there; far_.x = 200; far_.turn = 400; const float t = FRAMES / 60.f; last = now; now = dress(draw(far_, t, t), far_, t); memcpy(up, now.data(), bytes);
            begin(); vkCmdCopyBufferToImage(cb, bup, shown8.im, VK_IMAGE_LAYOUT_GENERAL, 1, &whole); trace(far_, t, t, false); run();
            const VkImageLayout G = VK_IMAGE_LAYOUT_GENERAL; framegen_frame f = {}; f.shown = { shown8.im, shown8.view, G }; f.scene = { scene8.im, scene8.view, G }; f.depth = { world[1].im, world[1].view, G }; f.motion = { world[2].im, world[2].view, G }; f.output = { made.im, made.view, G };
            f.motion_x = (float)SW; f.motion_y = (float)SH; f.near_plane = 0.1f; f.far_plane = 500; f.fov_y = 1.0472f; f.frame_ms = 1000.f / 60;
            begin(); if (!framegen_record(g[0], cb, &f)) return 1; run(); const Picture p = read(made); Score a, b; compare(a, p, last, still); compare(b, p, now, still);
            printf("cut to another place: wrong against the last %.2f %%, against the new one %.2f %%\n", 100 * a.bad[0] / a.n[0], 100 * b.bad[0] / b.n[0]); bmp(argv[2], "cut", "made", p);
        }
        for (framegen *f : g) framegen_destroy(f);
    }
    return 0;
}
