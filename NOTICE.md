# Copyright and license notice

Project Lightkeeper: Destiny Rising PC loader and server emulator
Copyright (C) 2026 KIexster, LilBigJP, Broadcastsage and the other contributors listed in the git history

This program is free software: you can redistribute it and/or modify it under the terms of version 3 of the
GNU Affero General Public License as published by the Free Software Foundation, with the additional permission below.

This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without even the implied
warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU Affero General Public License for more
details. The full text is in [`LICENSE`](LICENSE).

Unless a file says otherwise, this applies to every file in this repository, including the banner image.

SPDX-License-Identifier: AGPL-3.0-only (plus the additional permission below)

## Additional permission under GNU AGPL version 3 section 7

If you modify this Program, or any covered work, by linking or combining it with the Destiny Rising game client (its
native libraries such as `libGame.so`, its scripts and its data, or modified versions of them), containing parts
covered by the terms of the game's own license, the licensors of this Program grant you additional permission to convey
the resulting work. You must still provide the Corresponding Source of all other parts of the work, but it does not
have to include the source of the game client.

This permission is only about the code of this project. It gives no right to copy or share any part of the game.

## Code from others

- **AMD FidelityFX Super Resolution 1.0**: `loader/shaders/ffx_a.h` and `loader/shaders/ffx_fsr1.h`, unchanged, from
  <https://github.com/GPUOpen-Effects/FidelityFX-FSR>, commit `a21ffb8f6c13233ba336352bdff293894c706575`, folder `ffx-fsr`.
  Copyright (c) 2021 Advanced Micro Devices, Inc. All rights reserved. `ffx_a.h` also uses concepts that are
  Copyright (c) 2014 Michal Drobot. MIT license for both; the full text is at the top of each file. It also covers the
  parts of them compiled into `loader/src/fsr1_spv.h` and `drloader.exe`. The MIT license is compatible with the AGPL-3.0.
- **AMD FidelityFX SDK 1.1.4 (FSR 3.1.4: upscaling, optical flow and frame interpolation)**: everything in `loader/fsr3/amd/`, from
  <https://github.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK>, tag `v1.1.4`, commit `c6efa6bf7f2027b3ec94f28578bb5965eabb9e55`.
  Only the line endings (LF) and the folders were changed. Copyright (C) 2024 Advanced Micro Devices, Inc. MIT license; the full
  text is at the top of each file and in `loader/fsr3/amd/LICENSE.txt`. It also covers the parts compiled into
  `loader/fsr3/fsr3_spv.h` and `loader/fsr3/framegen_spv.h`. None of AMD's binaries are used.
- This project is not affiliated with, or endorsed by, AMD.
- **Jost**: the word "PROJECT" in `loader/assets/title_logo.png` is set in this font, <https://github.com/indestructible-type/Jost>.
  Copyright 2020 The Jost Project Authors. SIL Open Font License 1.1; the font itself is not in this repository.

## What this license does not cover

- **The game.** Destiny Rising, its files, characters, story, names and trademarks belong to their respective owners.
  They are not part of this repository and nothing here licenses them.
- **Affiliation.** This is an unofficial preservation project. It is not affiliated with, or endorsed by, NetEase or Bungie.
