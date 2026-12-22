# Vulkan capture validation at 1440p

A Windows test with the 1.3 client reached the server selection warning at both
resolutions. The table separates initial windowed runs from the exact-size runs.
Each exact-size run used a separate test window sized without decorations before
swapchain creation. The desktop mode stayed unchanged.

| Requested | Initial Vulkan extent | Verified Vulkan extent | Matching bitmaps |
| --- | --- | --- | --- |
| 2560 × 1440 | 2560 × 1415 | 2560 × 1440 | 5 of 5 |
| 3440 × 1440 | 3440 × 1415 | 3440 × 1440 | 5 of 5 |

## Reproduce the checks

1. Run the offline loader with `--width 2560 --height 1440`, then with width 3440.
   Verify the successful `vkCreateSwapchainKHR` extent against each captured bitmap.
   Both exact-size runs returned success with format 44, three images and present
   mode 2. Exclude any run where the captured dimensions differ from the request.
2. Compare the same screen. In four warning frames per size, the yellow confirmation
   button at row 1066 spanned columns 1005–1554 and 1445–1994 respectively. Both
   widths were 550 pixels, centered. The dialog and close control remained visible.
3. Check for abrupt shading changes near the right and bottom sixths. At 3440 × 1440
   compare the three columns on each side of x = 2867 and the three rows on each
   side of y = 1200. The median signed difference in mean RGB was zero at both
   boundaries in all five frames. This check can miss local defects.

## Gameplay still needs a separate run

The warning prevented Haven entry. These samples cannot establish world rendering
or gameplay FPS. Match the camera and inspect peripheral geometry, shadows and
effects once the scene is interactive. Measure displayed frames over the same route
after warm-up, without screenshot readbacks. Report elapsed time, displayed frame
count, median and 99th percentile frame times. The loader logs presentation attempts
before the Vulkan call returns, so those counts alone cannot prove display timing.
