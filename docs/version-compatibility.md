# Which Android build can reach the world?

Use **1.3.61482375** as the first offline control. Record the Android version, CPU architecture, engine build and installed patch separately. Matching the Android version alone does not establish that the launcher can use a data set.

## Evidence by build

| Android build | Engine / installed patch | Furthest supported observation | What to verify next |
| --- | --- | --- | --- |
| 1.0.55905540 | Unknown / unknown | [Issue 1](https://github.com/KIexster/Project-Lightkeeper/issues/1) reports a login problem. A later Haven report involves unpublished changes. No matching local package was identified. | Reproduce login on a clean, identified revision with matching data before attributing the failure to this version. |
| 1.3.61482375, x86_64 | 202512181845 / 202612152206 | A local test accepted the patch. A separate local run reached title and stopped before server selection. [Port notes, M5](port.md) report Haven with HUD on the reference client. | Repeat from a fresh disposable profile through map entry on the same revision. Record first boot and restart separately. |
| 1.4.64158322, x86_64 | 202608201744 / matching update unverified | A local attempt with package metadata beginning 202512181845 stopped at launcher error 1028. Completion callbacks for all 38 reconstructed chunks did not clear it. | Find a verified matching installation record and original distribution data. Retest before blaming the loader or treating reconstructed blocks as equivalent. |
| 1.4.64158322, ARM64-only sets | Unverified / unverified | Package inspection only. Neither set supplies the x86_64 game library required by this loader. | Check for the corresponding x86_64 split before running a launch test. |

The local launch observations above are earlier test reports, not fresh runs of this branch. At upstream revision `208db89`, the detailed port notes describe a later milestone than the README status table. Fork revision `7c415f8` adds tests and CI with no change to the loader or server implementation. Neither revision establishes that every build works.

## Package inspection

A read-only ZIP directory check of three 1.4 sets found the following layout. Count APKs only as a way to distinguish these samples.

| Sample | Engine.mpk | Resources.mpk | libGame.so architectures |
| --- | --- | --- | --- |
| 11 APKs | base | asset pack 1 | x86_64 and arm64-v8a |
| 36 APKs, archive and developer copy | base | asset pack 1 | arm64-v8a only |

Inspect every split. In these samples the base alone lacks the resource pack. ZIP entries establish presence only. The developer copy may duplicate the archive.

## Offline verification order

1. Start with the [reference setup](../CONTRIBUTING.md). Keep original inputs read-only and use a separate disposable runtime for each combination. Confirm that the asset index and the file opened for reads refer to the same archive. A mixed pair previously caused a resource crash before patch testing.
2. On 1.3, compare the initial run with a run using the matching preserved Vulkan driver record. Earlier attempts encountered 1029 or 1028 before title. Restoring the matching record helped one configuration. These codes alone do not identify the cause.
3. Record the last completed stage separately for package open, patch acceptance, title, local login, world entry, HUD and restart. Keep networking disabled except for the local emulator. Change one input at a time.
4. Repeat on 1.4 only once matching data is available, then on 1.0 if recovered. Keep mapping revisions such as 202608141115 separate from installed patch IDs. An incremental pack needs its original base. Neither a mapping revision nor an optional language download proves a complete update.

Record only build labels, source revision, cold or repeat start, last stage and error code in shared reports. Keep all game files, profiles and raw logs private.
