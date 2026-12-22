# Standalone offline tests. The ZIP and libraries contain only synthetic bytes.
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\..\match-package.ps1"
Add-Type -AssemblyName System.IO.Compression.FileSystem
Add-Type -AssemblyName System.IO.Compression

function New-PackageFixture([string] $destination) {
    # .NET Framework's CreateFromDirectory can write backslashes. APKs use '/'.
    $zip = [IO.Compression.ZipFile]::Open($destination, [IO.Compression.ZipArchiveMode]::Create)
    try {
        foreach ($file in Get-ChildItem -LiteralPath $payload -File -Recurse) {
            $name = $file.FullName.Substring($payload.Length + 1).Replace('\', '/')
            [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, $file.FullName, $name) | Out-Null
        }
    } finally { $zip.Dispose() }
}

function Assert-PackageFailure([string] $pattern) {
    try {
        Find-LightkeeperPackage -Dump $root -Candidates $good | Out-Null
    } catch {
        if ($_.Exception.Message -match $pattern) { return }
        throw
    }
    throw "Expected package failure matching $pattern"
}

$root = Join-Path ([IO.Path]::GetTempPath()) ("lightkeeper-" + [guid]::NewGuid().ToString('N'))
$patch = Join-Path $root 'data/com.netease.g108na/files/LocalData/Patch'
$catalog = Join-Path $patch 'DownloadCenterInfo/PackageTags_Has_Down.txt'
$version = Join-Path $patch 'pkgversion'
$good = Join-Path $root 'matching package'
$other = Join-Path $root 'other'
$payload = Join-Path $root 'payload'
$config = Join-Path $payload 'assets/dump.config'
$lib = 'lib/x86_64'
[IO.Directory]::CreateDirectory($root) | Out-Null
try {
    foreach ($path in "$patch/DownloadCenterInfo", "$payload/assets", "$payload/$lib", "$good/$lib", $other) {
        [IO.Directory]::CreateDirectory($path) | Out-Null
    }
    [IO.File]::WriteAllText($version, '202501020304202501030405202501040506')
    [IO.File]::WriteAllText($catalog, 'inventory')
    foreach ($name in 'Engine.mpk', 'Engine.mpkinfo', 'Resources.mpk', 'Resources.mpkinfo') {
        [IO.File]::WriteAllText("$payload/assets/$name", 'assets')
    }
    foreach ($name in 'libGame.so', 'libNgSocialNet.so') {
        [IO.File]::WriteAllText("$payload/$lib/$name", 'sample')
        [IO.File]::WriteAllText("$good/$lib/$name", 'sample')
    }
    [IO.File]::WriteAllLines($config, [string[]]@('g108na', 'test', '202501020304'))
    New-PackageFixture "$good/base.apk"
    [IO.File]::WriteAllLines($config, [string[]]@('g108na', 'test', '202501030405'))
    New-PackageFixture "$other/base.apk"
    Push-Location -LiteralPath $root
    try { $result = @(Find-LightkeeperPackage -Dump . -Candidates @('.\other', '.\matching package')) }
    finally { Pop-Location }
    if ($result.Count -ne 1 -or $result[0] -ne $good) { throw 'Wrong selection' }
    $options = @('--package-dir', $other, '--package-dir', $good, '--server', '47000', '--silent-audio')
    $passed = @(Get-LightkeeperLaunchArguments -Dump $root -Runtime 'test' -Options $options)
    $expected = @('--lib-dir', "$good\lib\x86_64", '--data-root', 'test', '--dump-root', $root,
                  '--apk', "$good\base.apk", '--server', '47000', '--silent-audio')
    if (($passed -join '|') -cne ($expected -join '|')) { throw 'Incorrect package or lost options' }
    $default = @(Get-LightkeeperLaunchArguments -Dump $root -Runtime 'test' -Options @())
    if ($default.Count -ne 8 -or $default[7] -ne "$root\apk\base.apk") { throw 'Default launch changed' }

    [IO.File]::WriteAllText($version, '202501030405')
    Assert-PackageFailure 'differs from installed build'
    [IO.File]::WriteAllText($version, 'incomplete')
    Assert-PackageFailure 'Invalid pkgversion'
    [IO.File]::WriteAllText($version, '202501020304')
    [IO.File]::WriteAllText("$good/$lib/libGame.so", 'mix-up')
    Assert-PackageFailure 'does not belong'
    [IO.File]::WriteAllText($catalog, '')
    Assert-PackageFailure 'Missing download catalog'
    'Package selection tests passed.'
} finally {
    if ((Resolve-Path -LiteralPath $root).Path -eq $root -and
        (Split-Path $root -Leaf) -match '^lightkeeper-[a-f0-9]{32}$') {
        Remove-Item -LiteralPath $root -Recurse
    }
}
