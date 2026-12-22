# Read-only selection for standalone x86_64 packages with their extracted libraries.
function Find-LightkeeperPackage {
    param(
        [Parameter(Mandatory)] [string] $Dump,
        [Parameter(Mandatory)] [string[]] $Candidates
    )
    $ErrorActionPreference = 'Stop'
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $patch = Join-Path (Get-Item -LiteralPath $Dump).FullName 'data/com.netease.g108na/files/LocalData/Patch'
    $versions = [IO.File]::ReadAllText((Join-Path $patch 'pkgversion')).Trim()
    if ($versions -notmatch '^([0-9]{12})(?:[0-9]{12})*$') {
        throw 'Invalid pkgversion. Use the original Patch folder from the same installation.'
    }
    $build = $Matches[1]
    $catalog = Join-Path $patch 'DownloadCenterInfo/PackageTags_Has_Down.txt'
    if (!(Test-Path -LiteralPath $catalog -PathType Leaf) -or !(Get-Item -LiteralPath $catalog).Length) {
        throw 'Missing download catalog. Restore DownloadCenterInfo from the same Patch folder.'
    }

    $problems = @()
    foreach ($candidate in $Candidates) {
        $zip = $null
        try {
            $folder = (Get-Item -LiteralPath $candidate).FullName
            $zip = [IO.Compression.ZipFile]::OpenRead((Join-Path $folder 'base.apk'))
            $config = $zip.GetEntry('assets/dump.config')
            if (!$config -or $config.Length -gt 4096) { throw 'Missing or invalid dump.config' }
            $reader = [IO.StreamReader]::new($config.Open())
            try { $lines = $reader.ReadToEnd().Trim() -split '\r?\n' }
            finally { $reader.Dispose() }
            if ($lines.Length -ne 3 -or $lines[0] -cne 'g108na' -or $lines[2] -notmatch '^[0-9]{12}$') {
                throw 'Unrecognized package metadata'
            }
            if ($lines[2] -ne $build) { throw "Engine $($lines[2]) differs from installed build $build" }
            foreach ($name in 'Engine.mpk', 'Engine.mpkinfo', 'Resources.mpk', 'Resources.mpkinfo') {
                if (!$zip.GetEntry("assets/$name").Length) { throw "Missing $name in standalone package" }
            }
            foreach ($name in 'libGame.so', 'libNgSocialNet.so') {
                $relative = "lib/x86_64/$name"
                $entry = $zip.GetEntry($relative)
                $local = Join-Path $folder $relative
                if (!$entry -or !$entry.Length -or $entry.Length -ne (Get-Item -LiteralPath $local).Length) {
                    throw "Missing or mismatched $name"
                }
                $stream = $entry.Open()
                try { $expected = (Get-FileHash -InputStream $stream -Algorithm SHA256).Hash }
                finally { $stream.Dispose() }
                if ($expected -ne (Get-FileHash -LiteralPath $local -Algorithm SHA256).Hash) {
                    throw "$name does not belong to this package"
                }
            }
            return $folder
        } catch {
            $problems += "$candidate - $($_.Exception.Message)"
        } finally {
            if ($zip) { $zip.Dispose() }
        }
    }
    throw ("No compatible standalone package found." + [Environment]::NewLine + ($problems -join [Environment]::NewLine))
}

function Get-LightkeeperLaunchArguments([string] $Dump, [string] $Runtime, [object[]] $Options) {
    $apkDir = "$Dump\apk"
    if ($Options.Count -and $Options[0] -eq '--package-dir') {
        $candidates = @()
        while ($Options.Count -and $Options[0] -eq '--package-dir') {
            if ($Options.Count -lt 2 -or $Options[1] -like '--*') { throw 'Expected a package directory.' }
            $candidates += $Options[1]
            $Options = @($Options | Select-Object -Skip 2)
        }
        if ($Options -match '^--(apk|lib-dir|dump-root|package-dir)$') {
            throw 'Put all --package-dir options first and omit path overrides.'
        }
        $apkDir = Find-LightkeeperPackage -Dump $Dump -Candidates $candidates
    }
    @('--lib-dir', "$apkDir\lib\x86_64", '--data-root', $Runtime, '--dump-root', $Dump, '--apk', "$apkDir\base.apk")
    $Options
}
