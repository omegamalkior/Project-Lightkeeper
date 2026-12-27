# Our name on the title screen

The game draws its logo from a few textures. The loader puts "Project Lightkeeper" in their place while they are on
their way to the GPU: `loader/src/title_logo.c`, called by `loader/src/vk_astc.c`. No file of the game is changed or needed
for it, so it works with any patch that keeps the same pictures.

Seen in the game on the title screen. The launcher's logo has not been seen in a run yet.

## The game's textures

UI textures are named by GUID. `UIScript/layout/C_Login_Main.csb` names those of the title screen, `resource.repository`
gives the GUID of each name. All are BC7 with one level.

| Name | Size | What it is | Ours |
|---|---|---|---|
| `txt_login_title_en`, `_cn`, `_hk` | 944x348 | the letters | the letters |
| `txt_login_title_01` | 944x348 | the shadow and glow around them | a shadow |
| `txt_login_titlemask02` | 944x348 | a thin outline of the second line, for the light that runs over it | the same of ours |
| `txt_login_title_patch_en`, `txt_login_title` | 604x188 | the letters in the launcher (the same picture) | the letters |

`txt_login_title_01b` is only a blue glow and stays.

## How it works

- `vk_astc.c` remembers BC7 images of these two sizes. When a copy into one is submitted, the picture is read from the
  game's staging buffer and its hash is compared with the known ones. Only then ours is written over it.
- Another picture of the same size, or a new version of the logo, has another hash and is left alone. The log says
  `title logo: ours in the place of ...` for each one that was replaced.
- It needs the staging buffers that `vk_astc.c` follows, which it only does on GPUs without ASTC (every desktop GeForce and
  Radeon). Elsewhere the game's own logo stays.
- A copy of the game made from a phone has these textures in ASTC, not BC7, and keeps the game's logo too.

## Changing the picture

Edit `loader/assets/title_logo.png` (white on black), run `python tools/title_logo.py` (needs Pillow) and build. The logo can be
at most 876 texels wide if it is to stay in the middle: the middle of the screen is at x = 442 of 944.

The second line was drawn for this project; "PROJECT" is set in [Jost](https://github.com/indestructible-type/Jost) (SIL Open Font License 1.1).
