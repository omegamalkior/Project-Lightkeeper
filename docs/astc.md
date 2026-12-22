# ASTC textures on desktop GPUs

`loader/src/vk_astc.c` (Vulkan side) and `loader/src/astc.c` (decoder).

## What happened

With `dump/apk` in place but nothing downloaded yet, the process dies about 3 s after the start on an
RTX 3070 Laptop GPU, before the first launcher picture: `0xC0000094` (integer division by zero) inside
`nvoglv64.dll`, called from the game's `vkCreateImage`. The image was 1868x1660 in
`VK_FORMAT_ASTC_6x5_UNORM_BLOCK`.

- Desktop GeForce GPUs do not support ASTC. The engine does not ask: in a whole run it only queries
  the formats 13, 129 and 130 with `vkGetPhysicalDeviceFormatProperties`. Creating an image in an
  unsupported format is not valid Vulkan, and this driver crashes instead of returning an error.
- With the downloaded packs of an emulator install (`big_android_emulator`, quality `emulator`) no
  ASTC image is ever created: 7 minutes in Haven had none. The **APK's** own textures are ASTC, and the
  game uses them until the packs are there.

So a complete `dump/` never needs this. Without it, a setup that still lacks `dump/data` looks like a
graphics crash instead of showing the launcher and its message.

## What the loader does

Only when the GPU cannot sample `VK_FORMAT_ASTC_4x4_UNORM_BLOCK`; otherwise every function goes
straight to the driver as before.

- An ASTC image is created as RGBA8 (UNORM or sRGB) and its views follow. Offsets and sizes in copies
  are in texels, so nothing else in the game's calls changes.
- `vkCmdCopyBufferToImage` into such an image is recorded against a staging buffer of ours. The pixels
  are converted in `vkQueueSubmit`, on the Windows thread pool, because until then the game may still
  be writing its own staging buffer.
- To find the game's data, the loader remembers which memory each buffer is bound to and where that
  memory is mapped, and keeps mapped memory mapped.
- The first conversion logs `vulkan: this GPU has no ASTC support`; totals are logged at 1, 2, 4, 8...
  submits. `--log-level 3` lists every image.

The hooks cover the functions that `libGame.so` names. It has no `vkQueueSubmit2`,
`vkCmdCopyBufferToImage2`, `vkMapMemory2` or `vkBindBufferMemory2`.

RGBA8 takes 4 bytes per texel, about 4 to 5 times the size of the ASTC formats seen. That is fine for the
launcher. Data copied from a phone would have ASTC world textures too; for that, converting to BC7
would be the next step (not done: there was nothing to test it with).

## The decoder

Written from the Khronos Data Format Specification: all 14 two-dimensional block sizes, LDR profile,
8-bit weights as in `VK_EXT_astc_decode_mode`. HDR blocks and invalid blocks give magenta, as the
specification says.

Checked against ARM's `astcenc` (through `astc-encoder-py` 0.1.12): 5,140,932 random valid blocks, all
block sizes, linear and sRGB, no channel differs by more than 1/255. A run with AddressSanitizer and
UBSan over 317,000 random blocks with exact-size buffers reports nothing. Speed is 90 to 160 million texels
per second and thread.
