# Makes loader/src/fsr1_spv.h from fsr1.frag. Only needed after a change of the shader. Needs glslc and spirv-val (Vulkan SDK).
$ErrorActionPreference = 'Stop'
# AMD's files, unchanged: github.com/GPUOpen-Effects/FidelityFX-FSR, commit a21ffb8f6c13233ba336352bdff293894c706575, folder ffx-fsr.
$amd = @{ 'ffx_a.h' = 'f60e2722fcd13989523b9164d776ab382b3692791767f3bf8bb19967f763f3fb'
          'ffx_fsr1.h' = '93c3922362ea7fc99cbcc698ca30c98de4f8c246d1fbb0b09e015ddef38ce3a5' }
foreach ($n in $amd.Keys) {
    if ((Get-FileHash "$PSScriptRoot/$n" -Algorithm SHA256).Hash -ne $amd[$n]) { throw "$n is not AMD's file" }
}
$tmp = (New-Item -ItemType Directory -Force "$PSScriptRoot/../../build/shaders").FullName
$out = "// Made by loader/shaders/build.ps1 from fsr1.frag, which includes AMD's ffx_a.h and ffx_fsr1.h (MIT, see NOTICE.md). Do not edit.`n"
foreach ($v in @(@('fsr1_easu', @()), @('fsr1_easu_rcas', @('-DRCAS')))) {
    $spv = Join-Path $tmp "$($v[0]).spv"
    glslc --target-env=vulkan1.1 -O $v[1] "$PSScriptRoot/fsr1.frag" -o $spv
    if ($LASTEXITCODE) { throw 'glslc failed' }
    spirv-val --target-env vulkan1.1 $spv
    if ($LASTEXITCODE) { throw 'spirv-val failed' }
    $b = [IO.File]::ReadAllBytes($spv)
    $w = for ($i = 0; $i -lt $b.Length; $i += 4) { '0x{0:x8},' -f [BitConverter]::ToUInt32($b, $i) }
    $out += "static const uint32_t $($v[0])[] = {`n"
    for ($i = 0; $i -lt $w.Count; $i += 12) { $out += '    ' + ($w[$i..([Math]::Min($i + 11, $w.Count - 1))] -join ' ') + "`n" }
    $out += "};`n"
}
[IO.File]::WriteAllText("$PSScriptRoot/../src/fsr1_spv.h", $out)
