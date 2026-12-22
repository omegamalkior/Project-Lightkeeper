# Gamepads (paddleboat)

Read from the native code of client **1.0.55905540** on 2026-12-21; the offsets are for that
`libGame.so`. Java side in `loader/src/gamepad.c`, XInput and the events in `loader/src/input.c`.
Tried
in the game with a synthetic controller only (see the end).

## What the game uses

`libGame.so` contains Google's paddleboat 2.2.0. The game calls it only for:

- `Paddleboat_init` and the controller, mouse and keyboard status callbacks (`+0x3ca8a20`),
- `Paddleboat_update`, which reports new and lost controllers to those callbacks,
- `Paddleboat_getControllerInfo`, `getControllerName` and `getActiveAxisMask` when one connects,
- `Paddleboat_setControllerVibrationData` and `setControllerLight`.

It never calls `Paddleboat_processInputEvent` or `Paddleboat_getControllerData`. Buttons and sticks
are read from the `AInputEvent`s by the game's own code, which finds the controller by the event's
**device id**. An id it does not know is handled as mouse or keyboard.

## Connecting (`GameControllerManager.onControllerConnected([I[F[F[F[F)V`, `+0x45e03a0`)

- `int[7]`: device id, vendor, product, axis bits 0-31, axis bits 32-63, controller number, flags.
- Four `float[48]`: minimum, maximum, flat and fuzz of each axis. Other lengths are ignored.
- It then calls `getDeviceNameById(I)` and uses the string without a null check.
- The status callback (`+0x3caf5d0`) **rejects controller number 0**.
- Rumble needs flag `0x08000000`. `setVibration` receives device, left strength, left ms, right
  strength, right ms, with strengths from 0 to 255 (`+0x45e2d20`).

## Buttons (key events, `+0x3cad640`)

Events with a repeat count above 0 are ignored.

| Android key | Game key | | Android key | Game key |
|---|---|---|---|---|
| A 96 | 0x59 | | L3 106 | 0x63 |
| B 97 | 0x5a | | R3 107 | 0x64 |
| X 99 | 0x5c | | Start 108 (and Menu 82) | 0x65 |
| Y 100 | 0x5d | | Select 109 (and Back 4) | 0x68 |
| L1 102 | 0x5f | | Mode 110 | 0x66 |
| R1 103 | 0x60 | | D-pad 19-22 | 0x7a-0x7d |

`BUTTON_L2` and `BUTTON_R2` (104, 105) are ignored: the triggers only work as axes.

## Sticks, triggers and d-pad (motion events, `+0x3cae020`)

Used for action `MOVE` when the source has the joystick class bit (`0x10`). An axis is only read if
its bit was in the axis mask when the controller connected.

| Axis | Use |
|---|---|
| X 0, Y 1 | Left stick. Y is negated: up is negative, as on Android |
| Z 11, RZ 14 | Right stick, RZ negated. With no trigger, gas or brake axis the layout may differ |
| LTRIGGER 17 or BRAKE 23, RTRIGGER 18 or GAS 22 | Triggers; the larger of each pair is used |
| HAT_X 15, HAT_Y 16 | D-pad, turned into the same game keys 0x7a-0x7d |

Stick values under 0.03 count as 0; there is no other dead zone here.

## Testing without a controller

`--pad "SEC,BUTTON"` (repeatable) connects a synthetic controller in slot 0 and presses `BUTTON` at
that second, through the same path as a real one. Names: `A B X Y LB RB L3 R3 START BACK UP DOWN LEFT
RIGHT LT RT`.

The loader polls up to four XInput slots. Sticks use radial dead zones and triggers use the
XInput threshold. Each scripted press lasts 150 ms. Keep the game in the foreground for the test.
Losing focus releases held buttons, centers the axes and stops vibration.

### Local check on 1.0.55905540

A 30-second offline run without a pad reached the first frame. In a 90-second loopback run with
`--pad "40,A" --capture-frame 4197` and no taps, device 10 connected and key 96 went down and up.
The login request and gate handshake followed the press in the same second, even though both
events reported `handled=0`. Gate login stopped at issue #1. Frame 4197 showed the title screen
with controller hints for A (Confirm) and B (Close). Both runs exited cleanly without SDK game
reports. Physical controller input, hot plugging and vibration remain unverified.

`handled` says nothing here: screen taps that work also report 0. To check the other inputs, a 20-second
offline run used `--trace-at` on the game's own handlers while the synthetic controller pressed
buttons:

| Pressed | Seen in the game |
|---|---|
| LEFT | Game key 0x7c down (`+0x3cae301`), then up (`+0x3cae2b9`) |
| RT | Axis message (`+0x3cae4dd`) with the right trigger at 1.0, then 0 |
| A | Game key 0x59 down, then up (`+0x3cada5f`) |

## Checking movement after the queue fix

Two offline runs with client 1.3.61482375 used the input code at 4736e82.
The test harness replaced hardware polling with a simulated left stick and
disabled motor output and audio. It repeated forward, center, right, center
at two-second intervals. The client displayed controller prompts.

| Title screen test | Reads per stick axis | Forward / right / center events delivered |
|---|---:|---:|
| Default local server | 123 | 32 / 31 / 63 |
| Local viper.txt returned an empty JSON object | 85 | 22 / 22 / 44 |

The first run showed an empty server field. Starting returned error 10050.
In the second run the request succeeded twice but Switch Server stayed empty.
An empty response supplied no selectable world. The expected response format
and the cause of the empty list remain unverified.

These counts measure different stages of input delivery. Neither the event
counts nor the controller prompts establish that a character moved. The
standalone queue test covers saturation separately.

For an in-world pass, first confirm a selectable local server and a controllable
character on level ground. Record the idle position and camera heading.
Hold forward for two seconds, center for two, then repeat to the right.
Check displacement relative to the camera and compare both stops with idle
drift after deceleration. Repeat with a stationary camera and a deliberately
busy input queue. Record any continued movement after centering separately
from a missed start. Physical controller behavior still needs a hardware test.

## Partial stops under load

Each nonzero axis reserves one queue slot for its return to zero. Releasing a
trigger while steering or centering the left stick while looking must reach
the reader even when scroll events fill the queue. A single snapshot can
release multiple reservations. If a new axis would exhaust available space,
the producer sends the stops first and retries the new input on the next poll.

The standalone input queue test exercises five partial stops, a simultaneous
stop and start, both stick dead zones and the trigger range. It never opens a
device. These tests check Android event delivery. Confirm actual bindings,
vehicle deceleration and camera response separately in a playable scene.

## Touch drag regression checks

The mouse supplies a single touch. For movement gestures that depend on
reaching a target before release, a full queue could keep a stale move even
though the release reached the correct point. Under pressure the loader now
updates the final queued move only if it belongs to the same uninterrupted
drag. A key, button or other intervening event prevents replacement.

A real pointer release can occur left of the window. Only capture loss uses
the last known position. The queue test covers both paths, including a second
capture notification after a real release. It checks event delivery without
a game window. Confirm sprint and vehicle summoning separately with an active
touch layout in a playable scene.

## Steering during a stalled frame

A long series of stick updates could fill the queue and crowd out a turn,
a brief button hold and a trigger change. Once the queue is half full, the
loader combines adjacent continuous stick updates from the same controller.
It keeps the latest sample and time in the existing queue slot. Center
crossings, direction reversals, changes into or out of full travel, trigger
changes and D-pad changes remain separate. Full travel uses stick radius
so diagonal input counts too. Bursts of unrelated events can still fill
the queue.

The device-free queue test includes a steering sweep under constant trigger
pressure, a reversal, a button hold, a trigger swap and a stop. It also
checks diagonal travel, separate controllers and normal queue behavior.
The button and triggers are synthetic examples. Verify acceleration, any
braking action and dismount bindings in a playable scene before mapping them.

## Holding movement while jumping or sliding

A long keyboard repeat or continuous touch drag could use all available
queue slots before a modifier and two quick taps reached the reader.
The last six free slots now take priority over auto-repeat and consecutive
moves from one drag. This gives three presses and their releases room in
that case. Separate presses still produce separate events. Other traffic
can still exhaust capacity.

The standalone queue test checks a held key and a virtual stick drag with
the initial press both pending and already read. It verifies the order of
the modifier, both taps and all releases. In a playable scene, record the
sprint trigger, sprint mode, hold-to-double-jump and independent slide
settings before comparing behavior. Input order alone cannot verify a
landing, a sprint transition or a slide.

## Input event storage and mixed releases

On Windows x64 the continuous-stick flag fits in the padding before the
timestamp. The event size is 192 bytes with Clang, down from 200. This saves
4 KiB of event payload at 512 queued events. Allocator overhead and game
memory are outside this measurement.

The device-free queue test also covers the PC controls release sequence.
Hold W, start a drag, send 511 moves and release both inputs in either order.
Each press must receive one release in order, with no unread event signals.
When integrating the window handler, use the explicit capture-loss callback.
Negative coordinates are valid for a real release outside the window.
