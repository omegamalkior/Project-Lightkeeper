// The real fsr1.c with a stand-in driver. Shaders: arguments, each NAME.spv with "ok" or the reason it must be refused.
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include "../src/fsr1.c"
static char logged[2000];
void log_msg(int level, const char *tag, const char *fmt, ...) { va_list a; va_start(a, fmt); vsnprintf(logged, sizeof logged, fmt, a); va_end(a); }
static const void *given;
static bool refuse;
static VKAPI_ATTR VkResult VKAPI_CALL driver(VkDevice d, const VkShaderModuleCreateInfo *ci, const VkAllocationCallbacks *a, VkShaderModule *out) {
    given = ci->pCode;
    if (refuse && ci->pCode == fsr1_easu_rcas) return VK_ERROR_UNKNOWN;
    return VK_SUCCESS;
}
#define CHECK(e) do { if (!(e)) { printf("failed line %d: %s (%s) %s\n", __LINE__, #e, argc > i ? argv[i] : "", logged); return 1; } } while (0)
int main(int argc, char **argv) {
    int i = 1;
    CHECK(!fsr1_hook("vkCreateShaderModule", (void *)driver));  // off by default
    g_fsr1 = true;
    CHECK(!fsr1_hook("vkCreateImage", (void *)driver));
    SYSV VkResult (*make)(VkDevice, const VkShaderModuleCreateInfo *, const VkAllocationCallbacks *, VkShaderModule *) = fsr1_hook("vkCreateShaderModule", (void *)driver);
    CHECK(make);
    for (; i + 1 < argc; i += 2) {
        static uint32_t code[1 << 16];
        FILE *f = fopen(argv[i], "rb");
        CHECK(f);
        size_t n = fread(code, 1, sizeof code, f);
        fclose(f);
        const char *why = fsr1_mismatch(code, n);
        bool ok = !strcmp(argv[i + 1], "ok");
        CHECK(ok ? !why : why && !strcmp(why, argv[i + 1]));
        VkShaderModuleCreateInfo ci = { VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO, NULL, 0, n, code };
        VkShaderModule m;
        logged[0] = 0; refuse = false; g_fsr1_sharpen = true;
        CHECK(make(NULL, &ci, NULL, &m) == VK_SUCCESS && given == (ok ? (void *)fsr1_easu_rcas : (void *)code));
        if (is_sgsr((uint8_t *)code, n)) CHECK(strstr(logged, ok ? "takes the place" : "SGSR stays")); else CHECK(!logged[0]);
        if (!ok) continue;
        g_fsr1_sharpen = false;
        CHECK(make(NULL, &ci, NULL, &m) == VK_SUCCESS && given == fsr1_easu);
        g_fsr1_sharpen = true; refuse = true;
        CHECK(make(NULL, &ci, NULL, &m) == VK_SUCCESS && given == code && strstr(logged, "refused"));
        for (size_t cut = 0; cut < n; cut += 4) fsr1_mismatch(code, cut);          // damaged code must not crash
        for (size_t k = 0; k < n / 4; k++) { uint32_t was = code[k]; code[k] = 0xffffffff; fsr1_mismatch(code, n); code[k] = was; }
        CHECK(!fsr1_mismatch(code, n));
    }
    printf("fsr1: all checks passed, %d shaders\n", (argc - 1) / 2);
    return 0;
}
