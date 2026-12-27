"""Makes loader/fsr3/fsr3_spv.h (upscaling) and framegen_spv.h (frame generation) from AMD's FSR 3.1 passes (loader/fsr3/amd, unchanged, MIT). Only needed after a change of them.
Run: python -I loader/shaders/build_fsr3.py    Needs glslc, spirv-val, spirv-cross and spirv-opt (Vulkan SDK)."""
import json, os, shutil, struct, subprocess, sys
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
AMD, TMP = os.path.join(ROOT, 'loader', 'fsr3', 'amd'), os.path.join(ROOT, 'build', 'shaders')
SDK = os.path.join(os.environ.get('VULKAN_SDK', ''), 'Bin')
def tool(name):
    return shutil.which(name) or shutil.which(name, path=SDK) or sys.exit(name + ' not found (Vulkan SDK)')
def run(name, *args):
    r = subprocess.run([tool(name), *args], capture_output=True, text=True)
    if r.returncode: sys.exit(name + ': ' + r.stderr + r.stdout)
    return r.stdout
# What the engine gives: depth with near = 1, vectors at the size of the world and without jitter, colour after tone mapping (hdr 0).
UPSCALER = dict(UPSAMPLE_SAMPLERS_USE_DATA_HALF=0, ACCUMULATE_SAMPLERS_USE_DATA_HALF=0, REPROJECT_SAMPLERS_USE_DATA_HALF=1,
                POSTPROCESSLOCKSTATUS_SAMPLERS_USE_DATA_HALF=0, UPSAMPLE_USE_LANCZOS_TYPE=2, REPROJECT_USE_LANCZOS_TYPE=1,
                LOW_RESOLUTION_MOTION_VECTORS=1, JITTERED_MOTION_VECTORS=0, INVERTED_DEPTH=1, HDR_COLOR_INPUT=0)
INTERPOLATION = dict(LOW_RES_MOTION_VECTORS=1, JITTERED_MOTION_VECTORS=0, INVERTED_DEPTH=1)
# AMD's file without the name of the effect, AMD's number of the pass; other name here and further options
FSR3 = [('prepare_inputs', 'PREPARE_INPUTS'), ('luma_pyramid', 'LUMA_PYRAMID'), ('shading_change_pyramid', 'SHADING_CHANGE_PYRAMID'), ('shading_change', 'SHADING_CHANGE'),
        ('prepare_reactivity', 'PREPARE_REACTIVITY'), ('luma_instability', 'LUMA_INSTABILITY'), ('accumulate', 'ACCUMULATE'),
        ('accumulate', 'ACCUMULATE_SHARPEN', 'accumulate_sharpen', dict(APPLY_SHARPENING=1)), ('rcas', 'RCAS')]
FLOW = [('prepare_luma', 'PREPARE_LUMA'), ('compute_luminance_pyramid', 'GENERATE_OPTICAL_FLOW_INPUT_PYRAMID'), ('generate_scd_histogram', 'GENERATE_SCD_HISTOGRAM'),
        ('compute_scd_divergence', 'COMPUTE_SCD_DIVERGENCE'), ('compute_optical_flow_advanced_pass_v5', 'COMPUTE_OPTICAL_FLOW_ADVANCED_V5'),
        ('filter_optical_flow_pass_v5', 'FILTER_OPTICAL_FLOW_V5'), ('scale_optical_flow_advanced_pass_v5', 'SCALE_OPTICAL_FLOW_ADVANCED_V5')]
FRAME = [('reconstruct_and_dilate', 'RECONSTRUCT_AND_DILATE'), ('setup', 'SETUP'), ('reconstruct_previous_depth', 'RECONSTRUCT_PREV_DEPTH'),
         ('game_motion_vector_field', 'GAME_MOTION_VECTOR_FIELD'), ('optical_flow_vector_field', 'OPTICAL_FLOW_VECTOR_FIELD'), ('disocclusion_mask', 'DISOCCLUSION_MASK'),
         ('', 'INTERPOLATION', 'interpolation'), ('compute_inpainting_pyramid', 'INPAINTING_PYRAMID'), ('inpainting', 'INPAINTING'),
         ('compute_game_vector_field_inpainting_pyramid', 'GAME_VECTOR_FIELD_INPAINTING_PYRAMID')]
CONSTANTS = {'cbFSR3UPSCALER_t': 'cbFSR3Upscaler', 'cbSPD_t': 'cbSPD', 'cbRCAS_t': 'cbRCAS', 'cbOF_t': 'cbOF', 'cbOF_SPD_t': 'cbOF_SPD',
             'cbFI_t': 'cbFI', 'cbInpaintingPyramid_t': 'cbInpaintingPyramid'}  # the names in AMD's .cpp files
BUFFERS = {'FrameInterpolationCounters_t': (3, 'r_counters'), 'FrameInterpolationRWCounters_t': (4, 'rw_counters')}
os.makedirs(TMP, exist_ok=True)
def effect(out, table, prefix, amd, passes, fixed, short):
    rows = []
    for file, number, *more in passes:
        name = more[0] if more else file
        code = prefix + '_' + name
        full, small = (os.path.join(TMP, code + s) for s in ('.spv', '_s.spv'))
        options = dict(fixed, **(more[1] if len(more) > 1 else dict(APPLY_SHARPENING=0) if amd == 'fsr3upscaler' else {}))
        defs = ['-DFFX_GPU=1', '-DFFX_GLSL=1'] + ['-DFFX_%s_OPTION_%s=%d' % (amd.upper(), *o) for o in options.items()]
        if name == 'luma_instability': defs.append('-Drgba8=rgba16f')  # AMD's GLSL names another format than the one its code makes this texture with
        gpu = os.path.join(AMD, 'FidelityFX', 'gpu')
        path = 'ffx_' + amd + ('_' + file if file else '') + ('' if '_pass_v' in file else '_pass') + '.glsl'
        run('glslc', '-fshader-stage=compute', '--target-env=vulkan1.1', '-O', '-g', '-I', gpu, '-I', os.path.join(gpu, amd), *defs, os.path.join(AMD, 'passes', path), '-o', full)
        j = json.loads(run('spirv-cross', full, '--reflect'))
        names = [(k, CONSTANTS.get(x['name'], x['name']), x['binding']) for k, group in enumerate(('separate_images', 'images', 'ubos')) for x in sorted(j.get(group, []), key=lambda x: x['binding'])]
        names += [(*BUFFERS[x['name']], x['binding']) for x in j.get('ssbos', [])]
        if j.get('textures') or len(names) > 20: sys.exit(name + ': resources that ffx_vk.cpp does not know')
        run('spirv-opt', '--strip-debug', full, '-o', small)
        run('spirv-val', '--target-env', 'vulkan1.1', small)
        data = open(small, 'rb').read()
        words = struct.unpack('<%dI' % (len(data) // 4), data)
        out.append('static const uint32_t %s[] = {\n' % code)
        out += ['    ' + ' '.join('0x%08x,' % w for w in words[i:i + 12]) + '\n' for i in range(0, len(words), 12)]
        out.append('};\n')
        rows.append('    { FFX_%s_PASS_%s, %s, sizeof %s, {\n%s    } },\n' % (amd.upper(), number, code, code, ''.join('        { %d, L"%s", %d },\n' % n for n in names)))
    table.append('static const ffx_shader %s_shaders[] = {\n%s};\n' % (short, ''.join(rows)))
def header(file, *effects):
    out, table = ["// Made by loader/shaders/build_fsr3.py from AMD's FSR 3.1.4 passes (MIT, see NOTICE.md). Do not edit.\n"], []
    for e in effects: effect(out, table, *e)
    open(os.path.join(ROOT, 'loader', 'fsr3', file), 'w', newline='\n').write(''.join(out + table))
header('fsr3_spv.h', ('fsr3', 'fsr3upscaler', FSR3, UPSCALER, 'fsr3'))
header('framegen_spv.h', ('flow', 'opticalflow', FLOW, {}, 'flow'), ('frame', 'frameinterpolation', FRAME, INTERPOLATION, 'frame'))
