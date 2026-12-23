# Builds and runs drloader against the dumped game libraries.
# Usage:  .\run.ps1 [extra drloader arguments, e.g. --log-level 3 --trace-fs --strict --no-init]
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent  # the repository root
. "$root\toolchain\env.ps1" | Out-Null
if ($env:LIGHTKEEPER_ROLE) {
    if ($env:LIGHTKEEPER_ROLE -cnotmatch '^[1-9][0-9]{0,19}\z') { throw "Invalid LIGHTKEEPER_ROLE" }
    $env:LIGHTKEEPER_PANEL = Join-Path $root 'server\social_panel.py'
    $env:LIGHTKEEPER_PYTHONW = (Get-Command pythonw.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
}
$build = "$root\build\loader"
if (-not (Test-Path "$build\build.ninja")) {
    cmake -S $PSScriptRoot -B $build -G Ninja -DCMAKE_BUILD_TYPE=RelWithDebInfo -DCMAKE_C_COMPILER=clang -DCMAKE_ASM_COMPILER=clang
}
cmake --build $build
& "$build\drloader.exe" --lib-dir "$root\dump\apk\lib\x86_64" --data-root "$root\runtime" `
    --dump-root "$root\dump" --apk "$root\dump\apk\base.apk" @args
"exit code: $LASTEXITCODE  (log: $root\runtime\drloader.log)"
