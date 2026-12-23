"""Run with python -I -B loader/tests/presentation_test.py (Clang on PATH).

Compile the two real presentation functions against a single-threaded CPU
fixture. No Vulkan driver, game, screen, or client data is required. A capture
records an attempt. It cannot tell us whether the driver accepted that attempt.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


def function(source, signature):
    """Select a file-scope definition, failing on missing or ambiguous boundaries."""
    if source.count(signature) != 1:
        raise ValueError(f"Review changed presentation function: {signature}")
    start = source.index(signature)
    return source[start:source.index("\n}", start) + 2]


HARNESS = r"""
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#define SYSV
#define VK_SUCCESS 0
#define VK_SUBOPTIMAL_KHR 1000001003
#define VK_ERROR_OUT_OF_DATE_KHR (-1000001004)
#define VK_ERROR_DEVICE_LOST (-4)
typedef int VkQueue, VkResult, VkSwapchainKHR;
typedef struct {
    uint32_t swapchainCount;
    const VkSwapchainKHR *pSwapchains;
    const uint32_t *pImageIndices;
    VkResult *pResults;
} VkPresentInfoKHR;
typedef VkResult (*PFN_vkQueuePresentKHR)(VkQueue, const VkPresentInfoKHR *);
typedef uint64_t ULONGLONG;
static int g_dev, g_vk_capture_now, g_vk_capture_frame, g_vk_capture_at_n;
static long g_presents;
static double g_vk_capture_at[8];
static struct { int sc; struct { uint32_t width, height; } ext; } g_sc;
static int width, height, driver_result, submissions, captures, first_log_at = -1;
static int first_accepted;

static void window_size(int *w, int *h) { *w = width; *h = height; }
static ULONGLONG tick_ms;
static ULONGLONG GetTickCount64(void) { return tick_ms; }
static long InterlockedIncrement(long *n) { return ++*n; }
static int InterlockedExchange(int *p, int val) { int old = *p; *p = val; return old; }
static void capture(VkQueue q, unsigned idx, int n) { captures++; }
static void LOGI(const char *fmt, ...) {
    if (first_log_at < 0 && !strcmp(fmt, "vulkan: first frame presented"))
        first_log_at = submissions;
}
static VkResult submit(VkQueue q, const VkPresentInfoKHR *info) {
    submissions++;
    if (info->pResults) info->pResults[0] = driver_result;
    return driver_result;
}
static PFN_vkQueuePresentKHR p_gdpa(int dev, const char *name) {
    return !strcmp(name, "vkQueuePresentKHR") ? submit : NULL;
}
"""

CASES = r"""
// Only accept a matching tracked extent after the wrapper returns.
// Negative results take precedence over both a capture and a driver success.
static int step(const char *label, int chain, int driver, int expected,
                int expected_captures, int pending, int accepted) {
    uint32_t image = 0;
    VkResult per_chain = 99;
    VkPresentInfoKHR info = {1, &chain, &image, &per_chain};
    driver_result = driver;
    int before = submissions;
    VkResult result = vk_QueuePresentKHR(1, &info);
    bool current = chain == g_sc.sc && width > 0 && height > 0 &&
                   (uint32_t)width == g_sc.ext.width && (uint32_t)height == g_sc.ext.height &&
                   (result == VK_SUCCESS || result == VK_SUBOPTIMAL_KHR);
    if (current && !first_accepted) first_accepted = submissions;
    if (submissions != before + 1 || per_chain != driver || result != expected ||
        captures != expected_captures || g_vk_capture_now != pending || current != accepted) {
        fprintf(stderr, "%s: submits=%d driver=%d result=%d captures=%d pending=%d current=%d\n",
                label, submissions - before, per_chain, result, captures, g_vk_capture_now, current);
        return 1;
    }
    return 0;
}

int main(void) {
    int errors = 0;
    width = g_sc.ext.width = 2560;
    height = g_sc.ext.height = 1440;
    g_sc.sc = 7;
    g_vk_capture_now = 1;
    errors += step("first rejected", 7, VK_ERROR_OUT_OF_DATE_KHR, VK_ERROR_OUT_OF_DATE_KHR, 1, 0, 0);
    errors += step("first accepted", 7, VK_SUCCESS, VK_SUCCESS, 1, 0, 1);
    width = 3440;
    g_vk_capture_now = 1;
    errors += step("other chain", 8, VK_SUCCESS, VK_SUCCESS, 1, 1, 0);
    // Even a stale present must reach the driver exactly once to consume its waits.
    errors += step("stale width", 7, VK_SUCCESS, VK_ERROR_OUT_OF_DATE_KHR, 2, 0, 0);
    errors += step("stale suboptimal", 7, VK_SUBOPTIMAL_KHR, VK_ERROR_OUT_OF_DATE_KHR, 2, 0, 0);
    g_sc.ext.width = width;
    g_vk_capture_now = 1;
    errors += step("new extent", 7, VK_SUBOPTIMAL_KHR, VK_SUBOPTIMAL_KHR, 3, 0, 1);
    height = 1415;
    errors += step("stale height", 7, VK_SUCCESS, VK_ERROR_OUT_OF_DATE_KHR, 3, 0, 0);
    width = height = 0;
    errors += step("minimized", 7, VK_SUCCESS, VK_SUCCESS, 3, 0, 0);
    width = 2560;
    height = 1440;
    errors += step("return stale", 7, VK_SUCCESS, VK_ERROR_OUT_OF_DATE_KHR, 3, 0, 0);
    g_sc.ext.width = width;
    errors += step("return recovered", 7, VK_SUCCESS, VK_SUCCESS, 3, 0, 1);
    // One invalid dimension must not cause a synthetic resize or a valid frame.
    width = 0;
    height = 1415;
    errors += step("zero width", 7, VK_SUCCESS, VK_SUCCESS, 3, 0, 0);
    width = -1;
    errors += step("negative width", 7, VK_SUCCESS, VK_SUCCESS, 3, 0, 0);
    width = 3440;
    height = 0;
    errors += step("zero height", 7, VK_SUCCESS, VK_SUCCESS, 3, 0, 0);
    height = -1;
    errors += step("negative height", 7, VK_SUCCESS, VK_SUCCESS, 3, 0, 0);
    width = 2560;
    height = 1440;
    errors += step("restored", 7, VK_SUCCESS, VK_SUCCESS, 3, 0, 1);

    // Cross a 32-bit tick boundary without sleeping. Schedule on the tracked chain.
    tick_ms = 0xffffff00ULL;
    g_vk_capture_at_n = 3;
    g_vk_capture_at[0] = 1.0;
    g_vk_capture_at[1] = 2.0;
    g_vk_capture_at[2] = 2.5;
    errors += step("clock start", 7, VK_SUCCESS, VK_SUCCESS, 3, 0, 1);
    tick_ms += 999;
    errors += step("one ms early", 7, VK_SUCCESS, VK_SUCCESS, 3, 0, 1);
    tick_ms++;
    errors += step("unrelated at deadline", 8, VK_SUCCESS, VK_SUCCESS, 3, 0, 0);
    width = 3440;
    errors += step("stale at deadline", 7, VK_SUCCESS, VK_ERROR_OUT_OF_DATE_KHR, 4, 0, 0);
    // The capture preceded the stale result. Recovery needs a new accepted submission.
    g_sc.ext.width = width;
    tick_ms++;
    errors += step("fresh after deadline", 7, VK_SUCCESS, VK_SUCCESS, 4, 0, 1);
    tick_ms += 1600;
    errors += step("two deadlines missed", 7, VK_SUCCESS, VK_SUCCESS, 5, 0, 1);
    errors += step("pending on next frame", 7, VK_SUCCESS, VK_SUCCESS, 6, 0, 1);
    errors += step("no double capture", 7, VK_SUCCESS, VK_SUCCESS, 6, 0, 1);
    if (g_vk_capture_at[0] || g_vk_capture_at[1] || g_vk_capture_at[2]) errors++;

    width = 2560;
    errors += step("stale driver failure", 7, VK_ERROR_DEVICE_LOST, VK_ERROR_DEVICE_LOST, 6, 0, 0);
    if (first_accepted != 2) errors++;
    printf("calls=%d captures=%d first accepted=%d errors=%d\n",
           submissions, captures, first_accepted, errors);
    if (first_log_at == 0) puts("First-frame log preceded the driver result. Count attempts only.");
    return errors != 0;
}
"""


class PresentationTest(unittest.TestCase):
    def test_failed_present_and_recovery(self):
        compiler = shutil.which("clang")
        if compiler is None:
            llvm_clang = Path("C:/Program Files/LLVM/bin/clang.exe")
            if llvm_clang.is_file():
                compiler = str(llvm_clang)
        self.assertIsNotNone(compiler, "Clang is required")
        source = (Path(__file__).resolve().parents[1] / "src" / "vulkan.c").read_text(encoding="utf-8")
        program = "\n".join((HARNESS, function(source, "static bool swapchain_size_changed("),
                             function(source, "static SYSV VkResult vk_QueuePresentKHR("), CASES))
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        with tempfile.TemporaryDirectory() as directory:
            exe = Path(directory) / "presentation_test.exe"
            subprocess.run([compiler, "-std=c17", "-O2", "-x", "c", "-", "-o", str(exe)],
                           input=program, text=True, check=True, cwd=directory, creationflags=flags)
            run = subprocess.run([str(exe)], capture_output=True, text=True,
                                 cwd=directory, creationflags=flags)
            self.assertEqual(run.returncode, 0, run.stderr + run.stdout)
            print(run.stdout.strip())


if __name__ == "__main__":
    unittest.main()
