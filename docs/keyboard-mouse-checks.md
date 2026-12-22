# Keyboard and mouse acceptance checks

Record the build, scene, input mode and observed effect for each check. Mark a row blocked if the required scene never loads. A rendered update screen proves neither movement nor aiming.

## Offline queue checks

Use the fake event counter in `loader/tests/input_smoke.c` without attaching the device poller. Drain and finish every accepted event between cases. These expectations follow the Windows message handlers in `loader/src/window.c` and the event constructors in `loader/src/input.c`.

| Case | Stimulus | Expected observation |
| --- | --- | --- |
| Two keys | Press W, press D, release W, release D | Keyboard device 3 delivers codes 51, 32, 51, 32 with actions down, down, up, up. |
| Drag interrupted | Press at (1, 2), drag to (30, 40), lose capture twice | Touch device 1 delivers down, move, then one up at (30, 40). |
| Wheel during drag | Insert a positive wheel notch before capture loss | Mouse device 2 reports +1 at client coordinates. The touch still needs its own release. |

### Reproduce a lost release under load

With the consumer stopped and an empty queue, enqueue W down, touch down and 511 touch moves. Then enqueue W up and touch up. Drain the queue and count releases for each accepted press. Repeat with the release order reversed.

At `7c415f8`, the pending count reaches 513 before either release. The queue rejects both releases while the touch producer clears its held flag. A later capture loss cannot recover that touch. This is a source prediction. A passing fix must preserve one release per accepted press, keep the queue bounded and leave no unread wakeups after draining. Intermediate moves may be coalesced.

## Playable scene checks

Use an isolated local session with a controllable character, a fixed landmark and a safe target. Record before, during and after frames.

1. Hold W and D, release W, then release D. Check diagonal movement, continued rightward movement, then a full stop.
2. In a build with relative mouse support, move horizontally without clicking. Verify the viewpoint rotates relative to the landmark. A moving menu pointer is insufficient.
3. Hold aim and fire together. Release fire first and verify aiming continues. Release aim and verify the view resets. Repeat in reverse order.
4. Lose focus while moving and aiming. On return, verify neither action resumes until pressed again. In a text field, verify typing W changes only the text.

Report menu clicks, text entry, camera motion and firing separately. A left drag in the baseline Windows handler is a touch gesture. It cannot establish relative mouse support.
