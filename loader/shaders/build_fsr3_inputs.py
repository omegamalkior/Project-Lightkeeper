"""Makes loader/src/fsr3_inputs_spv.h from fsr3_inputs.comp. Only after a change of the shader.
Run: python -I loader/shaders/build_fsr3_inputs.py    Needs glslc and spirv-val (Vulkan SDK)."""
import os, struct, subprocess
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, 'build', 'shaders', 'fsr3_inputs.spv')
os.makedirs(os.path.dirname(OUT), exist_ok=True)
subprocess.run(['glslc', '--target-env=vulkan1.1', '-O', os.path.join(ROOT, 'loader', 'shaders', 'fsr3_inputs.comp'), '-o', OUT], check=True)
subprocess.run(['spirv-val', '--target-env', 'vulkan1.1', OUT], check=True)
b = open(OUT, 'rb').read()
w = ['0x%08x,' % x for x in struct.unpack('<%dI' % (len(b) // 4), b)]
text = '// Made by loader/shaders/build_fsr3_inputs.py from fsr3_inputs.comp. Do not edit.\nstatic const uint32_t fsr3_inputs[] = {\n'
text += ''.join('    ' + ' '.join(w[i:i + 12]) + '\n' for i in range(0, len(w), 12)) + '};\n'
open(os.path.join(ROOT, 'loader', 'src', 'fsr3_inputs_spv.h'), 'w', newline='\n').write(text)
