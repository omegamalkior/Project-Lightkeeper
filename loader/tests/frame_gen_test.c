// --frame-generation without the game: first the rules alone, then the loader's own window, Vulkan and presenting code, called as the game calls
// it, in a small window that is seen. A picture that slides 8 pixels a frame, with a bar on top as the interface. What must come out: pictures
// 4 pixels further, between the others, on the images of the swapchain, and only when the rules say so.
#define main draw_size_main
#include "draw_size_test.c"
#undef main
#include "../src/frame_gen.h"
#include "../src/frame_gen_policy.h"

extern bool g_fsr3;

// ---- the rules ----
static double g_t;
static fg_change play(fg_policy *p, double seconds, double ms, double waits, bool usable, int *changes) {
    fg_change last = FG_KEEP;
    for (double end = g_t + seconds * 1000; g_t < end;) {
        double frame = p->on && ms < 16.667 ? 16.667 : ms < 8.333 ? 8.333 : ms;  // what a screen of 120 Hz makes of it
        g_t += frame;
        fg_change c = fg_step(p, g_t, waits >= 0 ? waits : frame - ms, 120, usable, false);
        if (c) { last = c; ++*changes; }
    }
    return last;
}
static void rules(void) {
    fg_policy p = { 0 };
    int n = 0;
    CHECK(play(&p, 10, 8, -1, true, &n) == FG_KEEP && !n);         // the game fills the screen
    CHECK(play(&p, 10, 18, -1, true, &n) == FG_KEEP && !n);        // 55 a second
    CHECK(play(&p, 10, 15.4, -1, true, &n) == FG_KEEP && !n);      // 65: more than 60, but nothing to spare
    CHECK(play(&p, 1.5, 11, -1, true, &n) == FG_KEEP && !n);
    CHECK(play(&p, 20, 11, -1, true, &n) == FG_START && n == 1);   // 91
    n = 0; CHECK(play(&p, .06, 60, -1, true, &n) == FG_KEEP);      // one hitch
    CHECK(play(&p, 20, 11, -1, true, &n) == FG_KEEP && p.on);
    CHECK(play(&p, 3, 18.5, -1, true, &n) == FG_STOP_SLOW && !p.on);
    n = 0; CHECK(play(&p, 60, 18, -1, true, &n) == FG_KEEP && !n);
    // 80 a second without and 55 with it: every start fails, so they must become rare
    n = 0;
    for (double end = g_t + 600000; g_t < end;) { int k = 0; play(&p, .1, p.on ? 18.2 : 12.5, -1, true, &k); n += k; }
    printf("the rules: %d changes in 10 minutes where it cannot hold\n", n);
    CHECK(n <= 6);
    n = 0;
    for (double end = g_t + 3600000; g_t < end;) { int k = 0; play(&p, .1, p.on ? 18.2 : 12.5, -1, true, &k); n += k; }
    printf("the rules: %d in the hour after them\n", n);
    CHECK(n <= 8 && !p.on);
    n = 0; play(&p, 60, 12.5, -1, true, &n); CHECK(!n);
    fg_forget(&p);  // a lighter quality: it may try at once
    CHECK(play(&p, 4, 12.5, -1, true, &n) == FG_START && p.on);
    p = (fg_policy){ 0 }; n = 0;
    play(&p, 12, 11, -1, true, &n); play(&p, 5, 20, -1, true, &n); CHECK(!p.on && n == 2);  // a heavy place, and out of it
    CHECK(play(&p, 4, 11, -1, true, &n) == FG_START);
    p = (fg_policy){ 0 }; n = 0;
    play(&p, 5, 11, -1, true, &n); CHECK(p.on);
    CHECK(play(&p, 3, 4, -1, true, &n) == FG_STOP_FULL);           // the game could fill the screen again
    p = (fg_policy){ 0 }; n = 0;
    play(&p, 5, 11, -1, true, &n); CHECK(p.on);
    CHECK(play(&p, 1.2, 11, -1, false, &n) == FG_STOP_DATA);       // a menu, a load
    CHECK(play(&p, 5, 11, -1, true, &n) == FG_START);
    p = (fg_policy){ 0 };
    for (int i = 0; i < 1000; i++) CHECK(!fg_step(&p, i * 11., 0, 60, true, false));  // a screen of 60 Hz
}

// ---- the picture ----
enum { MOVE = 8, TURNS = 200 };
typedef struct { VkImage im; VkImageView view; } image_t;
static image_t wide, scene, depth, motion;
static uint8_t *wide_px;
static int pw, ph;
static bool native_;  // the world is as large as the picture (fsr3-native)
static image_t image(int w, int h, VkFormat f) {
    VkImageCreateInfo ci = { VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO, .imageType = VK_IMAGE_TYPE_2D, .format = f, .extent = { (uint32_t)w, (uint32_t)h, 1 }, .mipLevels = 1, .arrayLayers = 1, .samples = VK_SAMPLE_COUNT_1_BIT,
        .usage = VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT };
    image_t i;
    OK(VK(vkCreateImage)(dev, &ci, NULL, &i.im));
    VkMemoryRequirements mr;
    VK(vkGetImageMemoryRequirements)(dev, i.im, &mr);
    VkMemoryAllocateInfo ai = { VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, NULL, mr.size, 0 };
    while (!(mr.memoryTypeBits & 1u << ai.memoryTypeIndex)) ai.memoryTypeIndex++;
    VkDeviceMemory mem;
    OK(VK(vkAllocateMemory)(dev, &ai, NULL, &mem));
    OK(VK(vkBindImageMemory)(dev, i.im, mem, (VkDeviceSize)0));
    VkImageViewCreateInfo vi = { VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO, .image = i.im, .viewType = VK_IMAGE_VIEW_TYPE_2D, .format = f, .subresourceRange = { VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1 } };
    OK(VK(vkCreateImageView)(dev, &vi, NULL, &i.view));
    return i;
}
static void flush(VkCommandBuffer cb) {
    OK(VK(vkEndCommandBuffer)(cb));
    VkSubmitInfo s = { VK_STRUCTURE_TYPE_SUBMIT_INFO, .commandBufferCount = 1, .pCommandBuffers = &cb };
    OK(VK(vkQueueSubmit)(queue, 1u, &s, (VkFence)VK_NULL_HANDLE));
    OK(VK(vkQueueWaitIdle)(queue));
    VK(vkFreeCommandBuffers)(dev, pool, 1u, &cb);
}
static void pictures(int w, int h) {
    pw = w; ph = h;
    int ww = w + MOVE * TURNS, sw = native_ ? w : w * 2 / 3, sh = native_ ? h : h * 2 / 3;
    wide = image(ww, h, VK_FORMAT_R8G8B8A8_UNORM); scene = image(w, h, VK_FORMAT_B10G11R11_UFLOAT_PACK32); depth = image(sw, sh, VK_FORMAT_R32_SFLOAT); motion = image(sw, sh, VK_FORMAT_R16G16_SFLOAT);
    free(wide_px);
    wide_px = malloc((size_t)ww * h * 4);
    for (int y = 0; y < h; y++)
        for (int x = 0; x < ww; x++) {  // spots of 12 pixels, each of its own colour, with soft edges
            uint32_t r = (uint32_t)(x / 12 * 7919 + y / 12 * 104729) * 2654435761u, e = (uint32_t)abs(x % 12 - 6) * 10;
            uint8_t *p = wide_px + ((size_t)y * ww + x) * 4;
            p[0] = (uint8_t)(40 + (r >> 24) / 2 + e); p[1] = (uint8_t)(40 + (r >> 16 & 255) / 2 + e); p[2] = (uint8_t)(40 + (r >> 8 & 255) / 2 + e); p[3] = 255;
        }
    CHECK((size_t)ww * h * 4 <= 3840u * 2160 * 4);
    memcpy(up_px, wide_px, (size_t)ww * h * 4);
    VkCommandBuffer cb = begin();
    image_t *all[4] = { &wide, &scene, &depth, &motion };
    for (int i = 0; i < 4; i++) change(cb, all[i]->im, VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_GENERAL);
    VkBufferImageCopy c = { .imageSubresource = { VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1 }, .imageExtent = { (uint32_t)ww, (uint32_t)h, 1 } };
    VK(vkCmdCopyBufferToImage)(cb, up, wide.im, VK_IMAGE_LAYOUT_GENERAL, 1u, &c);
    VkImageSubresourceRange whole = { VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1 };
    VkClearColorValue z = { { .01f } }, v = { { (float)MOVE / w, 0 } };
    VK(vkCmdClearColorImage)(cb, depth.im, VK_IMAGE_LAYOUT_GENERAL, &z, 1u, &whole);
    VK(vkCmdClearColorImage)(cb, motion.im, VK_IMAGE_LAYOUT_GENERAL, &v, 1u, &whole);
    flush(cb);
}
static void blit(VkCommandBuffer cb, VkImage a, int ax, VkImage b, VkImageLayout l, int w, int h) {
    VkImageBlit r = { .srcSubresource = { VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1 }, .dstSubresource = { VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1 }, .srcOffsets = { { ax, 0, 0 }, { ax + w, h, 1 } }, .dstOffsets = { { 0 }, { w, h, 1 } } };
    VK(vkCmdBlitImage)(cb, a, VK_IMAGE_LAYOUT_GENERAL, b, l, 1u, &r, VK_FILTER_NEAREST);
}

// ---- the game ----
static VkSemaphore got[3], drawn[3];
static VkFence done[3];
static VkCommandBuffer cbs[3];
static unsigned frames;
static int turn_;
typedef struct { int frames, made; double fps; } result;
enum { WORLD = 1, MENU = 2, CUTS = 4, CHECKED = 8, GONE = 16 };
static bool gone_;  // GONE: the swapchain may stop being of use, and did
static double clock_ms(void) { LARGE_INTEGER t, f; QueryPerformanceCounter(&t); QueryPerformanceFrequency(&f); return (double)t.QuadPart * 1000 / (double)f.QuadPart; }

static void check_made(int turn) {  // the made picture is the wide one, half a step further back
    VkImage made, plain;
    VkExtent2D e;
    if (!frame_gen_last(&made, &plain, &e)) return;
    VkCommandBuffer cb = begin();
    VkBufferImageCopy c = { .imageSubresource = { VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1 }, .imageExtent = { e.width, e.height, 1 } };
    VK(vkCmdCopyImageToBuffer)(cb, made, VK_IMAGE_LAYOUT_GENERAL, down, 1u, &c);
    flush(cb);
    double err[3] = { 0 }, bar = 0;
    long n = 0, nb = 0;
    int ww = pw + MOVE * TURNS;
    for (int y = 4; y < ph; y += 7)
        for (int x = 40; x < pw - 40; x += 3) {
            const uint8_t *g_ = down_px + ((size_t)y * pw + x) * 4;
            if (y < ph / 10) { bar += abs(g_[0] - 26) + abs(g_[1] - 230) + abs(g_[2] - 51); nb += 3; continue; }
            for (int k = 0; k < 3; k++) {
                const uint8_t *t = wide_px + ((size_t)y * ww + x + turn * MOVE - k * MOVE / 2) * 4;
                for (int q = 0; q < 3; q++) err[k] += abs(t[q] - g_[q]);
            }
            n += 3;
        }
    printf("  the made picture: %.1f from the one half way, %.1f from the new one, %.1f from the last one; the interface %.1f\n", err[1] / n, err[0] / n, err[2] / n, bar / nb);
    CHECK(err[1] / n < 6 && err[1] * 3 < err[0] && err[1] * 3 < err[2] && bar / nb < 2);
}
static result run(const char *name, double seconds, double work, int what) {
    result r = { 0 };
    double t0 = clock_ms(), begun = t0;
    bool checked = false;
    for (; begun - t0 < seconds * 1000; begun = clock_ms()) {
        MSG msg;
        while (PeekMessageW(&msg, NULL, 0, 0, PM_REMOVE)) DispatchMessageW(&msg);
        unsigned f = frames++ % 3;
        OK(VK(vkWaitForFences)(dev, 1u, &done[f], 1u, UINT64_MAX));
        OK(VK(vkResetFences)(dev, 1u, &done[f]));
        if (cbs[f]) VK(vkFreeCommandBuffers)(dev, pool, 1u, &cbs[f]);
        bool cut = ++turn_ >= TURNS || (what & CUTS && frames % 3 == 0);
        if (turn_ >= TURNS) turn_ = 1;
        while (clock_ms() - begun < work) YieldProcessor();
        uint32_t i;
        VkResult a_ = (VkResult)VK(vkAcquireNextImageKHR)(dev, sc, UINT64_MAX, got[f], (VkFence)VK_NULL_HANDLE, &i);
        if (a_ == VK_ERROR_OUT_OF_DATE_KHR && what & GONE) {  // as the engine: the frame goes on for its semaphores
            VkPipelineStageFlags w_ = VK_PIPELINE_STAGE_ALL_COMMANDS_BIT;
            VkSubmitInfo e_ = { VK_STRUCTURE_TYPE_SUBMIT_INFO, NULL, 1, &got[f], &w_ };
            OK(VK(vkQueueSubmit)(queue, 1u, &e_, done[f]));
            cbs[f] = VK_NULL_HANDLE; gone_ = true;
            return r;
        }
        OK(a_);
        VkCommandBuffer cb = cbs[f] = begin();
        change(cb, scene.im, VK_IMAGE_LAYOUT_GENERAL, VK_IMAGE_LAYOUT_GENERAL);
        blit(cb, wide.im, turn_ * MOVE, scene.im, VK_IMAGE_LAYOUT_GENERAL, pw, ph);
        change(cb, scene.im, VK_IMAGE_LAYOUT_GENERAL, VK_IMAGE_LAYOUT_GENERAL);
        change(cb, images[i], VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL);
        blit(cb, scene.im, 0, images[i], VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, pw, ph);
        change(cb, images[i], VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL);
        uint32_t *px = (uint32_t *)up_px;  // the interface: a bar, or all of it
        int bar = what & MENU ? ph : ph / 10;
        if (f == 0 || what & MENU) for (int k = 0; k < pw * bar; k++) px[k] = 0xff33e61a;
        VkBufferImageCopy c = { .imageSubresource = { VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1 }, .imageExtent = { (uint32_t)pw, (uint32_t)bar, 1 } };
        VK(vkCmdCopyBufferToImage)(cb, up, images[i], VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, 1u, &c);
        change(cb, images[i], VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, VK_IMAGE_LAYOUT_PRESENT_SRC_KHR);
        OK(VK(vkEndCommandBuffer)(cb));
        frame_gen_scene s = { scene.im, depth.view, motion.view, (uint32_t)(native_ ? pw : pw * 2 / 3), (uint32_t)(native_ ? ph : ph * 2 / 3), (uint32_t)pw, (uint32_t)ph, 0, 0, .04f, 1000, 1, 16.7f, cut };
        if (what & WORLD) frame_gen_record(cb, &s);
        VkPipelineStageFlags at_ = VK_PIPELINE_STAGE_ALL_COMMANDS_BIT;
        VkSubmitInfo sub = { VK_STRUCTURE_TYPE_SUBMIT_INFO, NULL, 1, &got[f], &at_, 1, &cb, 1, &drawn[f] };
        OK(VK(vkQueueSubmit)(queue, 1u, &sub, done[f]));
        VkPresentInfoKHR pi = { VK_STRUCTURE_TYPE_PRESENT_INFO_KHR, NULL, 1, &drawn[f], 1, &sc, &i };
        VkResult p_ = (VkResult)VK(vkQueuePresentKHR)(queue, &pi);
        if (p_ == VK_ERROR_OUT_OF_DATE_KHR && what & GONE) { gone_ = true; return r; }
        CHECK(p_ == VK_SUCCESS || p_ == VK_SUBOPTIMAL_KHR);
        VkImage a, b;
        VkExtent2D e;
        r.frames++;
        if (frame_gen_last(&a, &b, &e)) {
            r.made++;
            CHECK(!cut);
            if (what & CHECKED && !checked && r.made > 60) { checked = true; check_made(turn_); }
        }
    }
    r.fps = r.frames * 1000. / (clock_ms() - t0);
    CHECK(!(what & CHECKED) || checked);
    if (!name) return r;
    printf("%-52s %5.1f frames a second, %5.1f shown, made ones in %d of %d\n", name, r.fps, r.fps * (r.frames + r.made) / r.frames, r.made, r.frames);
    fflush(stdout);
    return r;
}
static void window_of(int cw, int ch, const char *draw) {
    CHECK(window_draw_size(draw));
    OK(VK(vkDeviceWaitIdle)(dev));
    size(cw, ch);
    VkExtent2D e = swapchain();
    pictures((int)e.width, (int)e.height);
    turn_ = 0;
}

// ---- what can go wrong: a driver that says no, once ----
static PFN_vkGetInstanceProcAddr real_gipa;
static PFN_vkGetDeviceProcAddr real_gdpa;
static int fail_submit, fail_acquire;
static VkResult VKAPI_CALL bad_submit(VkQueue q, uint32_t n, const VkSubmitInfo *si, VkFence f) {
    return fail_submit && !--fail_submit ? VK_ERROR_OUT_OF_DEVICE_MEMORY : ((PFN_vkQueueSubmit)real_gdpa(dev, "vkQueueSubmit"))(q, n, si, f);
}
static VkResult VKAPI_CALL bad_acquire(VkDevice d, VkSwapchainKHR s, uint64_t t, VkSemaphore m, VkFence f, uint32_t *i) {
    return fail_acquire && !--fail_acquire ? VK_TIMEOUT : ((PFN_vkAcquireNextImageKHR)real_gdpa(dev, "vkAcquireNextImageKHR"))(d, s, t, m, f, i);
}
static PFN_vkVoidFunction VKAPI_CALL bad_gdpa(VkDevice d, const char *name) {
    if (!strcmp(name, "vkQueueSubmit")) return (PFN_vkVoidFunction)bad_submit;
    if (!strcmp(name, "vkAcquireNextImageKHR")) return (PFN_vkVoidFunction)bad_acquire;
    return real_gdpa(d, name);
}
static void troubles(void) {
    HMODULE m = GetModuleHandleW(L"vulkan-1.dll");
    real_gipa = (PFN_vkGetInstanceProcAddr)GetProcAddress(m, "vkGetInstanceProcAddr");
    real_gdpa = (PFN_vkGetDeviceProcAddr)GetProcAddress(m, "vkGetDeviceProcAddr");
    window_of(960, 540, "1920x1080");
    CHECK(run("on, before the window changes", 5, 11, WORLD).made > 40);
    for (int i = 0; i < 8; i++) {  // while two pictures a frame are on their way
        int w = i & 1 ? 960 : 800, h = i & 1 ? 540 : 500;
        size(w, h);
        gone_ = false;
        run(NULL, .05, 11, WORLD | GONE);
        CHECK(gone_);
        window_of(w, h, i & 2 ? "1920x1080" : "1280x720");
        run(NULL, .4, 11, WORLD);
    }
    puts("the window changes 8 times: right");
    g_frame_generation_always = true;
    CHECK(run("on again", 12, 11, WORLD).made > 40 && g_frame_generation);
    frame_gen_device(pd, dev, inst, real_gipa, bad_gdpa);
    fail_acquire = 20;
    result r = run("no image for a frame, once", 1, 11, WORLD);
    CHECK(!fail_acquire && r.made > 40 && g_frame_generation);
    fail_submit = 21;  // the first of the two of a frame
    r = run("the made picture cannot be submitted", 2, 11, WORLD);
    CHECK(!fail_submit && !g_frame_generation && r.made < 20 && r.frames > 60);
    g_frame_generation = true;
    CHECK(run("on again", 8, 11, WORLD).made > 40);
    gone_ = false; fail_submit = 20;  // the second
    r = run("the frame itself cannot be submitted", 1, 11, WORLD | GONE);
    CHECK(!fail_submit && !g_frame_generation && gone_);
    window_of(960, 540, "1920x1080");
    CHECK(!run("a new swapchain, without it", 2, 11, WORLD).made);
}

int main(int argc, char **argv) {
    g_log_level = LOG_INFO;
    rules();
    puts("the rules: right");
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    WNDCLASSW wc = { .lpfnWndProc = DefWindowProcW, .hInstance = GetModuleHandleW(NULL), .lpszClassName = L"frame_gen_test" };
    RegisterClassW(&wc);
    g_hwnd = CreateWindowExW(WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST, L"frame_gen_test", L"", WS_POPUP, 40, 40, 960, 540, NULL, NULL, GetModuleHandleW(NULL), NULL);
    CHECK(g_hwnd);
    ShowWindow(g_hwnd, SW_SHOWNOACTIVATE);
    g_fsr3 = g_frame_generation = true;
    start();
    VkSemaphoreCreateInfo si = { VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO };
    VkFenceCreateInfo fi = { VK_STRUCTURE_TYPE_FENCE_CREATE_INFO, NULL, VK_FENCE_CREATE_SIGNALED_BIT };
    for (int i = 0; i < 3; i++) { OK(VK(vkCreateSemaphore)(dev, &si, NULL, &got[i])); OK(VK(vkCreateSemaphore)(dev, &si, NULL, &drawn[i])); OK(VK(vkCreateFence)(dev, &fi, NULL, &done[i])); }

    if (argc > 1) { troubles(); goto end; }  // --troubles
    window_of(960, 540, "1920x1080");
    CHECK(!run("120 a second: the game fills the screen", 4, 0, WORLD).made);
    result r = run("11 ms a frame", 7, 11, WORLD | CHECKED);
    CHECK(r.made > 150);
    r = run("it stays on", 4, 11, WORLD);
    CHECK(r.made > r.frames * .95 && r.fps > 58 && r.fps < 62);
    extern volatile LONG g_vk_capture_now;  // --capture-at: the made picture is saved too, and it stays on
    if (argc == 1 && getenv("CAPTURES")) {
        snprintf(g_opt.data_root, sizeof g_opt.data_root, "%s", getenv("CAPTURES"));
        for (int k = 0; k < 2; k++) { g_vk_capture_now = 1; run("a capture", .01, 11, WORLD); r = run("after it", 1.5, 11, WORLD); CHECK(r.made > r.frames - 5); }
    }
    r = run("cuts, one in three", 2, 11, WORLD | CUTS);
    CHECK(r.made && r.made < r.frames * .75);
    CHECK(run("a menu over everything", 4, 11, WORLD | MENU).made < 90);
    CHECK(!run("the menu goes on", 2, 11, WORLD | MENU).made);
    CHECK(run("the world again", 9, 11, WORLD).made > 60);
    CHECK(run("20 ms a frame", 4, 20, WORLD).made < 90);
    CHECK(!run("20 ms goes on", 2, 20, WORLD).made);
    for (int k = 0; k < 2; k++) {  // another --upscale while it is on: the world changes its size, the swapchain does not
        native_ = !native_;
        OK(VK(vkDeviceWaitIdle)(dev));
        pictures(pw, ph);
        turn_ = 0;
        r = run(native_ ? "the world as large as the picture" : "and smaller again", 7, 11, WORLD | CHECKED);
        CHECK(r.made > 100);
    }
    CHECK(!run("no data from the upscaler", 3, 11, 0).made);
    window_of(960, 540, "960x540");
    r = run("another size, the images of the driver", 8, 11, WORLD | CHECKED);
    CHECK(r.made > 100 && g_frame_generation);
end:
    OK(VK(vkDeviceWaitIdle)(dev));
    VK(vkDestroySwapchainKHR)(dev, sc, NULL);
    printf("%d complaints of the validation layer\n", complaints);
    puts(complaints ? "frame generation: NOT right" : "frame generation: ok");
    fflush(stdout);
    ExitProcess(complaints != 0);
}
