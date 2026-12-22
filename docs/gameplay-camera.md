# Gameplay camera checks

Use this procedure to distinguish a camera that loses its player, an obstructed view, and a view that fails to recover. The project currently forwards input and provides a starting location. Neither event measures the rendered view. Keep controls, character collision and cutscene playback as separate checks.

## Entry condition

Use an isolated offline test profile. Record the client build, project revision, map, avatar, weapon, window size, aspect ratio, and input method. Confirm a controllable character, a working look action and an aim indicator on clear ground. If a picker, loading screen or spawn failure prevents this, record **blocked before gameplay**. Leave camera results untested. Avoid changing spawn coordinates to compensate for a view offset.

## One continuous recording

Choose a solid opaque wall with level ground. Face away from it. Keep the same character, heading and pitch throughout. Check the open view and the wall using the same stance. Save a local recording from before the first step through recovery, plus each settled view below.

| View | Action | Observe |
| --- | --- | --- |
| Open | Stand clear of the wall and let the view settle. | Record the framing, visible background and character position on screen. |
| Wall | Back up until the usual camera position would be behind the wall. | The view should stay on the playable side, without looking through solid geometry. |
| Aim | Press and hold aim without moving. | Confirm aim was accepted. Check for an obstructed sightline, a view inside the mesh or a visible jump. |
| Release | Release aim at the same spot. | Confirm aim ended. Compare this settled view with Wall, including shoulder and zoom. |
| Away | Walk forward until clear and stop. | Compare with Open relative to the character. Watch for snapping, jitter and a stuck close view. |

Keep the first bad frame and the first recovered frame. Record the elapsed time and whether the problem repeats from the other shoulder or at a different approach angle. A camera that moves closer to avoid a wall can be behaving correctly.

## Additional checks

- Repeat along a corner, under a low ceiling and next to a thin wall. Check the center and the edges of the frame.
- Let a moving opaque object cross the view twice. Watch for stale obstruction after it moves away.
- Mount and dismount. Trigger a scripted view, leave it, then test control again. Repeat after a respawn and a map transition. Check the new player and map before comparing framing.
- For any failure, repeat on an unobstructed route. If aim stays engaged, verify release delivery first. If input ends and only the view stays close, inspect the active view mode and obstruction recovery. If only one scene fails, verify the matching scene resources and collision geometry before changing global behavior.

## Optional numeric check

Run from the repository root with Python 3. Use a disposable directory outside the checkout for any saved samples.

```text
python -I -B tools/test_camera_trace.py
python -I -B tools/camera_trace.py --example
python -I -B tools/camera_trace.py path/to/trace.json
```

The example prints invented data. The tool accepts five ordered observations from a fixed-heading test with a stable focus point on the character. Each frame supplies a phase, an observed aiming boolean, world-space focus and eye coordinates, and a list of opaque test boxes. Each box has a lower and an upper three-coordinate corner. Keep one coordinate system throughout. Specify nonnegative margin and tolerance in the same units.

The checker tests the focus-to-eye segment against axis-aligned boxes expanded on each axis by the margin. Touching the boundary counts as contact. The open offset must meet a wall at each of the three middle positions. The tolerance limits drift of the stationary focus and changes in the settled camera offsets for the two return checks. Calibrate it with repeated clear observations. The margin is a conservative approximation and can flag close corners.

Exit code 0 means the samples meet these conditions, 1 means a discrepancy or an inadequate setup, and 2 means invalid input. The tool requires supplied measurements. It cannot derive them from a screenshot, infer hidden collision geometry or check frames between samples. Do not invent coordinates for a video-only run. Keep the video observations separate, including near-plane clipping, zoom, jitter and intentional fades. A passing synthetic test validates the checker only.
