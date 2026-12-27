# Loading times and frame rate

## Measuring: `--perf`

`drloader --perf` writes to `drloader.log`, off by default:

- every 5 s: frames per second, frame times (median, 95 %, 99 %, worst), and the file reads, opens, stats, Vulkan
  pipelines and file mappings of that time, with their total and longest duration;
- every frame over 40 ms, with the same counters for that frame alone.

The durations add up over all threads, so they can exceed the time that passed. A long frame with few or short file
calls was not waiting for the loader's files.

`--walk FROM,TO` (seconds) connects the scripted controller of `--pad` and lets the character run in circles in that
time, to measure moving. The window must stay in the foreground.

## What a start waits for (2026-12-24)

Ryzen 7 5800XT, 16 GB, RX 5700 XT, 1280x720, the game's data on a 1 TB hard disk (WD10EZEX), emulator.

- The game reads its packages (22 GB) in small pieces at scattered places. Read without the cache at random places,
  this disk gives 9 MB/s in pieces of 64 KB, 30 MB/s in pieces of 256 KB and 71 MB/s in pieces of 1 MB.
- Entering Haven, five threads of the game wait for the disk all the time. The rest of the machine is idle.
- Once loaded, Haven runs at 120 fps with 99 % of the frames under 9 ms, standing and running in circles. Fights, other
  places and long distances were not measured.
- The long frames are in the loads. With all files in memory some remain, up to 1.7 s before the title screen and 1.2 s
  on the way to Haven: the game's own work.

## Reading ahead (`prefetch.c`)

**What the last sessions read.** The loader notes which 64 KB blocks of the big packages (over 16 MB) a session reads,
in `<data root>\prefetch.bin`. The next session reads those blocks in the order of the disk, joined into pieces of up
to 1 MB, in the background and with low disk priority. They land in the file cache of Windows, where the game finds
them.

- The list holds paths, sizes, dates and block numbers, no content.
- The first 6,000 blocks of the last session go first (a start up to the title screen uses about 5,000), then its
  other blocks, then older ones; a block not used in 5 sessions is forgotten.
- A package whose size or date changed starts anew.
- It reads at most half of the memory that is free at the start.

**Places not visited before.** On a disk with moving heads (Windows tells) the first small read of a place brings the
whole 256 KB around it into the file cache. Replaying the blocks of a session that entered Haven, 256 KB needs 6,800
reads instead of 17,500 at about the same reads per second; larger windows gain little more and fill the memory.

`--no-prefetch` turns both off.

## Results

Runs of 72 to 122 s, one of each unless noted, the packages dropped from the file cache before each, as after a restart.
"Title" is from the start until the title screen runs evenly, "Haven" from the login until its last long frame.

| | Title | Longest frame before it | Haven |
|---|---|---|---|
| Before (title: 3 runs) | 43 s | 15.1 s | 58 s, still reading from the disk when the run ended |
| Nothing listed, windows of 256 KB | 25 s | 7.2 s | 41 s |
| Everything listed (before the windows were added) | 16 s | 1.7 s | 8 s |

The list only helps with what one of the last sessions has read. In the last row the reading ahead (1.4 GB) was done
23 s after the start; who enters Haven sooner gains less.

`loader/tests/prefetch_test.c` checks the list and the windows over several sessions with stand-in files. From the
repository root:

```powershell
clang loader/tests/prefetch_test.c -o build/prefetch_test.exe
.\build\prefetch_test.exe build\prefetch
```
