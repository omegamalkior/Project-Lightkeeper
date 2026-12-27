# title_logo.py: makes loader/assets/title_logo.bin, the pictures that loader/src/title_logo.c puts in the place of the
# game's logo, from our own loader/assets/title_logo.png. Needs Pillow. See docs/title_logo.md.
#
# Four pictures in BC7, one after the other: the letters, their shadow and their outline (944x348, block rows 23 to 66)
# and the letters for the launcher (604x188, block rows 9 to 37). The other rows are empty.
import os
from PIL import Image, ImageChops, ImageFilter

ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'loader', 'assets')
WEIGHTS = (0, 4, 9, 13, 17, 21, 26, 30, 34, 38, 43, 47, 51, 55, 60, 64)


def letters(size, left, right, middle, part=0.0):
    """The logo between left and right as a mask; part: how much of its height to leave out at the top."""
    logo = Image.open(os.path.join(ASSETS, 'title_logo.png')).convert('L')
    width, height = right - left, round((right - left) * logo.height / logo.width)
    logo = logo.resize((width, height), Image.LANCZOS)
    logo.paste(0, (0, 0, width, round(height * part)))
    out = Image.new('L', size)
    out.paste(logo, (left, round(middle - height / 2)))
    return out


def block(alpha, colour):
    """16 texels of one colour in BC7 mode 6: two end points and 4 bits for each texel."""
    a, b = min(alpha), max(alpha)
    steps = [a + (b - a) * w / 64 for w in WEIGHTS]
    index = [min(range(16), key=lambda i: abs(steps[i] - v)) for v in alpha]
    if index[0] > 7:  # the first index has only 3 bits
        a, b, index = b, a, [15 - i for i in index]
    bits, at = 1 << 6, 7
    for c in (*colour, None):
        for end in (a, b):
            bits |= (end if c is None else c) >> 1 << at
            at += 7
    bits |= (a & 1) << at | (b & 1) << at + 1
    at += 2
    for i, v in enumerate(index):
        bits |= v << at
        at += 4 if i else 3
    return bits.to_bytes(16, 'little')


def encode(mask, colour, first, last):
    px, out = mask.load(), []
    for y in range(first * 4, last * 4, 4):
        for x in range(0, mask.width, 4):
            out.append(block([px[x + i % 4, y + i // 4] for i in range(16)], colour))
    box = mask.getbbox()
    assert box[1] >= first * 4 + 4 and box[3] <= last * 4, box  # and the first block, which fills the other rows, is empty
    return b''.join(out)


if __name__ == '__main__':
    size, place = (944, 348), (4, 880, 178)  # the middle of the screen is at 442, not at 472
    title = letters(size, *place)
    shadow = ImageChops.offset(title.filter(ImageFilter.GaussianBlur(5)), -2, 2).point(lambda v: v * 3 // 4)
    shadow.paste(0, (size[0] - 8, 0, *size))  # offset() brings the left edge in again at the right
    big = letters((size[0] * 2, size[1] * 2), *(2 * v for v in place), 0.36)
    outline = ImageChops.subtract(big.filter(ImageFilter.MaxFilter(5)), big.filter(ImageFilter.MaxFilter(3))).resize(size, Image.BOX)
    with open(os.path.join(ASSETS, 'title_logo.bin'), 'wb') as f:
        f.write(encode(title, (248, 248, 246), 23, 66))
        f.write(encode(shadow, (40, 52, 98), 23, 66))
        f.write(encode(outline.point(lambda v: min(255, v * 2)), (254, 254, 254), 23, 66))
        f.write(encode(letters((604, 188), 4, 600, 94), (248, 248, 246), 9, 37))
