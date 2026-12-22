# Matching a local package to installed updates

When mixing a newer installation with an older update cache, the launcher can request
a full download. Keep each original package and its extracted libraries together.
Use this option for standalone packages with their own x86_64 libraries and game
resources. The usual launch command is unchanged for other layouts.

From the repository root, list your own package folders in order of preference.
Each must contain a base.apk and a lib/x86_64 subdirectory with the extracted
libGame.so and libNgSocialNet.so. Put the package options before loader options.

~~~powershell
.\loader\run.ps1 --package-dir .\dump\apk --package-dir D:\OtherInstall\apk --server 47000
~~~

The existing local server must already be running for the server example.
To check selection without starting a build or the game, use the following.

~~~powershell
. .\loader\match-package.ps1
Find-LightkeeperPackage -Dump .\dump -Candidates @('.\dump\apk', 'D:\OtherInstall\apk')
.\loader\tests\match-package.ps1
~~~

The script checks the engine build in the package against the first build in the
installed Patch/pkgversion. It requires the embedded engine and resource packs,
checks both extracted libraries against the package and returns the first match.
It leaves the archive, version data and runtime untouched. It does not search
other folders, download updates, or check every game asset.

Keep the matching Patch/DownloadCenterInfo directory with the update data.
In a local test without that directory, the download manager reported a JSON
error and created an empty PackageTags_Has_Down.txt. With the archived catalog
and a matching package the game reached the title screen. The check only tests
that this file is present and nonempty. It cannot detect a stale or partial
catalog in the writable runtime. Use a clean, disposable runtime for testing.
The empty server selector still prevents testing character inventory from that screen.
