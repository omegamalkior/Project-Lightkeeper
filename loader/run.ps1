# Builds and runs drloader against the dumped game libraries.
# Usage:  .\run.ps1 [--language-patch <dir>] [extra drloader arguments, e.g. --server 47000 --silent-audio --show-events --language ja]
#         Set $env:LIGHTKEEPER_ROLE = '<roleid>' before launch to enable the F7 Social overlay.
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent  # the repository root
# Check a single complete patch directory afresh. Never persist its path or the list.
$languagePatchHits = 0
for ($i = 0; $i -lt $args.Count; $i++) {
    if ($args[$i] -is [string] -and $args[$i] -eq '--language-patch') { $languagePatchHits++ }
}
$checkLanguages = $args.Count -gt 0 -and $args[0] -is [string] -and $args[0] -eq '--language-patch'
if (($languagePatchHits -gt 0 -and -not $checkLanguages) -or $languagePatchHits -gt 1) {
    throw 'Expected --language-patch <directory> before the loader options'
}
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
    if ($LASTEXITCODE -ne 0) { throw 'Cannot verify language resources' }
    $codes = (($codes | Out-String).Trim())
    if (!$codes) { throw 'Cannot verify language resources' }
    $args[0] = '--available-languages'
    $args[1] = $codes
}
$tcBin = "$root\toolchain\llvm\bin"
if ((($env:PATH -split ';') -notcontains $tcBin) -or !$env:CC) {
    . "$root\toolchain\env.ps1" | Out-Null
}
if ($env:LIGHTKEEPER_ROLE) {
    if ($env:LIGHTKEEPER_ROLE -cnotmatch '^[1-9][0-9]{0,19}\z') { throw "Invalid LIGHTKEEPER_ROLE" }
    $env:LIGHTKEEPER_PANEL = Join-Path $root 'server\social_panel.py'
    $env:LIGHTKEEPER_PYTHONW = (Get-Command pythonw.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
} else {
    Remove-Item Env:LIGHTKEEPER_PANEL, Env:LIGHTKEEPER_PYTHONW -ErrorAction SilentlyContinue
}
$build = "$root\build\loader"
if (-not (Test-Path "$build\build.ninja")) {
    cmake -S $PSScriptRoot -B $build -G Ninja -DCMAKE_BUILD_TYPE=RelWithDebInfo -DCMAKE_C_COMPILER=clang -DCMAKE_ASM_COMPILER=clang
    if ($LASTEXITCODE) { throw 'Cannot configure the loader' }
}
cmake --build $build
if ($LASTEXITCODE) {
    if ($checkLanguages) { throw 'Cannot build the loader for the language check' }
    throw 'Cannot build the loader'
}
& "$build\drloader.exe" --lib-dir "$root\dump\apk\lib\x86_64" --data-root "$root\runtime" `
    --dump-root "$root\dump" --apk "$root\dump\apk\base.apk" @args
$loaderExit = $LASTEXITCODE
"exit code: $loaderExit  (log: $root\runtime\drloader.log)"
if ($loaderExit) { exit $loaderExit }
