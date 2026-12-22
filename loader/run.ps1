# Builds and runs drloader against the dumped game libraries.
# Usage:  .\run.ps1 [extra drloader arguments, e.g. --log-level 3 --trace-fs --strict --no-init]
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent  # the repository root
. "$PSScriptRoot\match-package.ps1"
$launchArgs = @(Get-LightkeeperLaunchArguments -Dump "$root\dump" -Runtime "$root\runtime" -Options $args)
. "$root\toolchain\env.ps1" | Out-Null
$build = "$root\build\loader"
if (-not (Test-Path "$build\build.ninja")) {
    cmake -S $PSScriptRoot -B $build -G Ninja -DCMAKE_BUILD_TYPE=RelWithDebInfo -DCMAKE_C_COMPILER=clang -DCMAKE_ASM_COMPILER=clang
}
cmake --build $build
& "$build\drloader.exe" @launchArgs
"exit code: $LASTEXITCODE  (log: $root\runtime\drloader.log)"
