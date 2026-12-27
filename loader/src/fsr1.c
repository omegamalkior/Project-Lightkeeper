// --upscale fsr1-*: our FSR 1 shader (loader/shaders/fsr1.frag) in the place of the engine's SGSR shader. The engine does the
// rest as for SGSR. If the engine's shader is not the one we know, it stays. See docs/upscaling.md.
#include "fsr1.h"
#include "fsr1_spv.h"
#include <stdlib.h>
#include <string.h>
#define VK_NO_PROTOTYPES
#include <vulkan/vulkan.h>

bool g_fsr1;
bool g_fsr1_sharpen;  // --sharpen: RCAS too. Off by default: it runs EASU five times per pixel

enum { OpMemberName = 6, OpEntryPoint = 15, OpTypeFloat = 22, OpTypeVector = 23, OpTypeImage = 25, OpTypeSampledImage = 27, OpTypeStruct = 30,
       OpTypePointer = 32, OpVariable = 59, OpDecorate = 71, OpMemberDecorate = 72 };
enum { Location = 30, Binding = 33, DescriptorSet = 34, Offset = 35, BuiltIn = 11 };
typedef struct { const uint32_t *type; int location, binding, set; bool builtin; } id_info;

static bool is_float_vector(const id_info *id, uint32_t bound, uint32_t type, uint32_t n) {
    const uint32_t *v = type < bound ? id[type].type : NULL;
    if (!v || (v[0] & 0xffff) != OpTypeVector || v[3] != n || v[2] >= bound) return false;
    const uint32_t *f = id[v[2]].type;
    return f && (f[0] & 0xffff) == OpTypeFloat && f[2] == 32;
}
// Whether our shader fits where this one is: NULL if so, else what is different.
const char *fsr1_mismatch(const uint32_t *w, size_t bytes) {
    size_t n = bytes / 4;
    if (n < 6 || bytes % 4 || w[0] != 0x07230203) return "not SPIR-V";
    uint32_t bound = w[3];
    if (!bound || bound > 1 << 20) return "too many ids";
    id_info *id = calloc(bound, sizeof *id);
    if (!id) return "no memory";
    for (uint32_t i = 0; i < bound; i++) id[i].location = id[i].binding = id[i].set = -1;
    const char *why = NULL;
    int entries = 0, blocks = 0, textures = 0, coordinates = 0, colors = 0;
    bool named = false, at_zero = false;
    // names, decorations and types come before the variables that use them
    for (size_t k = 5; k < n && !why;) {
        const uint32_t *o = w + k;
        uint32_t op = o[0] & 0xffff, len = o[0] >> 16;
        if (!len || k + len > n) { why = "damaged SPIR-V"; break; }
        k += len;
        if (op == OpEntryPoint && len > 4) {
            entries++;
            if (o[1] != VK_SHADER_STAGE_FRAGMENT_BIT >> 2 || strncmp((const char *)(o + 3), "main", 8)) why = "the entry point";
        } else if (op == OpMemberName && len > 5 && o[2] == 0) named |= !strncmp((const char *)(o + 3), "sgsrParam0", (len - 3) * 4);
        else if (op == OpMemberDecorate && len == 5 && o[2] == 0 && o[3] == Offset) at_zero |= o[4] == 0;
        else if (op == OpDecorate && len >= 3 && o[1] < bound) {
            id_info *d = &id[o[1]];
            if (o[2] == BuiltIn) d->builtin = true;
            else if (len == 4 && o[2] == Location) d->location = (int)o[3];
            else if (len == 4 && o[2] == Binding) d->binding = (int)o[3];
            else if (len == 4 && o[2] == DescriptorSet) d->set = (int)o[3];
        } else if (op >= OpTypeFloat && op <= OpTypePointer && len > 2 && o[1] < bound) id[o[1]].type = o;
        else if (op == OpVariable && len >= 4 && o[1] < bound && o[2] < bound) {
            const uint32_t *p = id[o[1]].type;
            const id_info *v = &id[o[2]];
            if (!p || (p[0] & 0xffff) != OpTypePointer || p[3] >= bound) { why = "a variable without a type"; break; }
            const uint32_t *t = id[p[3]].type;
            uint32_t kind = t ? t[0] & 0xffff : 0;
            switch (o[3]) {
            case 0: {  // UniformConstant
                const uint32_t *image = kind == OpTypeSampledImage && t[2] < bound ? id[t[2]].type : NULL;
                textures++;
                if (!image || (image[0] & 0xffff) != OpTypeImage || image[3] != 1 || image[5] || image[6] || v->set != 1 || v->binding != 1) why = "the texture";
                break; }
            case 1:  // Input
                if (!v->builtin && v->location == 0) { coordinates++; if (!is_float_vector(id, bound, p[3], 2)) why = "the texture coordinates"; }
                break;
            case 2:  // Uniform
                blocks++;
                if (kind != OpTypeStruct || t[0] >> 16 != 3 || !is_float_vector(id, bound, t[2], 4) || v->set != 1 || v->binding != 0) why = "the constants";
                break;
            case 3:  // Output
                colors++;
                if (v->location != 0 || !is_float_vector(id, bound, p[3], 4)) why = "the output";
                break;
            case 6: case 7: break;  // Private, Function
            default: why = "other resources";
            }
        }
    }
    if (!why && (entries != 1 || blocks != 1 || textures != 1 || coordinates != 1 || colors != 1 || !named || !at_zero)) why = "the number of resources";
    free(id);
    return why;
}
static bool is_sgsr(const uint8_t *p, size_t n) {
    static const char name[] = "sgsrParam0";
    for (const uint8_t *end = p + n; (size_t)(end - p) >= sizeof name && (p = memchr(p, 's', (size_t)(end - p) - sizeof name + 1)); p++)
        if (!memcmp(p, name, sizeof name)) return true;
    return false;
}

typedef VkResult(VKAPI_CALL *create_fn)(VkDevice, const VkShaderModuleCreateInfo *, const VkAllocationCallbacks *, VkShaderModule *);
static create_fn real_create;
SYSV VkResult fsr1_CreateShaderModule(VkDevice d, const VkShaderModuleCreateInfo *ci, const VkAllocationCallbacks *a, VkShaderModule *out) {
    if (is_sgsr((const uint8_t *)ci->pCode, ci->codeSize)) {
        const char *why = fsr1_mismatch(ci->pCode, ci->codeSize);
        if (why) LOGW("upscale: the engine's SGSR shader is not the expected one (%s); SGSR stays, no FSR 1", why);
        else {
            VkShaderModuleCreateInfo ours = *ci;
            bool sharpen = g_fsr1_sharpen;
            ours.pCode = sharpen ? fsr1_easu_rcas : fsr1_easu;
            ours.codeSize = sharpen ? sizeof fsr1_easu_rcas : sizeof fsr1_easu;
            VkResult r = real_create(d, &ours, a, out);
            if (r == VK_SUCCESS) { LOGI("upscale: FSR 1 (%s) takes the place of the SGSR shader", sharpen ? "EASU and RCAS" : "EASU"); return r; }
            LOGW("upscale: the driver refused the FSR 1 shader (%d); SGSR stays", r);
        }
    }
    return real_create(d, ci, a, out);
}
void *fsr1_hook(const char *name, void *fn) {
    if (!g_fsr1 || !fn || strcmp(name, "vkCreateShaderModule")) return NULL;
    real_create = (create_fn)fn;
    return (void *)fsr1_CreateShaderModule;
}
