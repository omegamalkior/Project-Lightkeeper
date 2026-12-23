# Builds and runs drloader against the dumped game libraries.
# Usage:  .\run.ps1 [extra drloader arguments, e.g. --log-level 3 --trace-fs --strict --no-init]
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent  # the repository root
# Check a single complete patch directory afresh. Never persist its path or the list.
$checkLanguages = $args.Count -gt 0 -and $args[0] -eq '--language-patch'
if ($checkLanguages) {
    if ($args.Count -lt 2 -or !$args[1] -or $args[1] -like '--*') {
        throw 'Expected --language-patch <directory> before the loader options'
    }
    $checker = "$root\tools\check_language_coverage.py"
    if (Get-Command py.exe -CommandType Application -ErrorAction SilentlyContinue) {
        $codes = & py.exe -3 -I $checker $args[1] --verified-codes
    } else {
        $codes = & python -I $checker $args[1] --verified-codes
    }
    if ($LASTEXITCODE -ne 0 -or !$codes) { throw 'Cannot verify language resources' }
    $args[0] = '--available-languages'
    $args[1] = $codes
}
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
if ($checkLanguages -and $LASTEXITCODE) { throw 'Cannot build the loader for the language check' }
& "$build\drloader.exe" --lib-dir "$root\dump\apk\lib\x86_64" --data-root "$root\runtime" `
    --dump-root "$root\dump" --apk "$root\dump\apk\base.apk" @args
"exit code: $LASTEXITCODE  (log: $root\runtime\drloader.log)"
if ($checkLanguages -and $LASTEXITCODE) { exit $LASTEXITCODE }
