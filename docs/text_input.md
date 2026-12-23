# Text input

The loader implements `MessiahEditText` in `loader/src/text_input.c`. The callback signatures come
from client **1.0.55905540** (offsets below are for that `libGame.so`, not for 1.3.61482375),
starting at the exported JNI callbacks and the references to the class and listener globals they
use. Typing was tested in client **1.4.64158322** (see below).
- The engine calls, on `MessiahEditText.getInstance()`: `showInputView(String, int x10)` or
  `showInputViewEx(String, String, int x13)` (`+0x3cb05c0`), `closeInputView()` (`+0x33ae840`), all
  returning a boolean, plus `setParamInt(II)`, `setParamBool(IZ)`,
  `setParamChar(I, String)` and `getKeyboardLeft/Right()I`. Without a handler `showInputView`
  returned false, i.e. "not opened".
- The field answers through `OnTextChanged(String)`, `OnInputFinish(String, boolean)` (true also
  releases the engine's listener, so the field is finished), `OnHeightChanged(float, boolean)` and
  `OnPositionTouched(float, float)`. The last two are not sent.
- The loader keeps the text and calls back from its own thread. Enter and Esc both finish with the
  current text (for Esc this is a choice, not something seen in the Java side).

## In the game

Tested on 2026-12-22 with client 1.4.64158322 and the emulator, in the name field of character
creation and in Settings > Feedback. The meanings come from the scripts (`CUITextField`,
`ComUIInputField`, `UIHelper.OpenKeyboard`) and from the native code behind `MUI.OpenKeyboard3`.

- The first string is the field's current text. The game draws the text itself: each
  `OnTextChanged` shows up in its own field.
- The integers of `showInputView`, in order: input type (low 4 bits), type of the return key, -1,
  flags, x, y, width, height, `deltaH`, text color (RGBA). Flags: 1 report height changes, 2 the
  field has a place and a size, 4 the text is a hint, 8 auto-correct, 0x80 opened with
  `OpenKeyboard3`, which the scripts use on emulators other than MuMu. All fields seen so far pass
  `0 1 -1 128 -1 -1 0 0 0 <color>`.
- `setParamInt(4, n)`, right after opening, is the maximum length: 200 for the name, and 202 for the
  feedback text, two more than its own limit. The loader counts UTF-16 units, as Android does.
- `setParamChar(9, text)` replaces the text. Fields with a counter trim a text that is too long this
  way and show the result when it comes back through `OnTextChanged`. They need an answer from the
  word filter (`Channel.reviewWords`) for that. Without one, they neither count nor trim.
- The name has its own rules in the scripts: at most 14 characters ("Length limit exceeded"), and no
  letters such as "ë" or emoji ("Input contains inappropriate contents"). Emoji are also not drawn:
  `Font.CreateTextBitmap` has no handler yet.
- A tap elsewhere, for example on the button that empties the field, calls `closeInputView`. After
  that, and after Enter or Esc, a tap on the field opens it again with the text it shows.
- `OnHeightChanged` is not needed. The game only uses it to lift the name panel above an on-screen
  keyboard, and a height of 0 moves the panel a few pixels from where it starts.
- To get to the name field, log in with a character that has `"login_step": 29` in
  `runtime/gate_db.json`, and `bodyType`, `voice` and `pronoun` in its `pub_info`. With no character
  at all, this client creates one without a name and goes straight to Haven.

Tested again on 2026-12-23 with client 1.3.61482375 in the name field, with `--touch-keys` on: the suggested name goes with
Backspace, W and E type instead of walking and shooting, Enter and Esc keep the text and later keys no longer reach the
field, 22 characters turn it red, and START sends the typed name (`ReqCreateAvatar`). The keys were window messages, and
the parameters of the field are the same as in 1.4.

## Tests outside the game

A message-only Win32 window using the loader's window procedure and text queue passed an
isolated test. Sending WM_CHAR for three letters and a UTF-16 surrogate pair, then Backspace,
left the three letters. Enter followed by an autorepeat queued exactly one finish event.
No editing keys reached gameplay.

A second local test ran the callback thread with mock JNI strings and System V callbacks.
All 30 runs delivered five changes in order and one finish with the expected text. A queued
change from a closed field was discarded after reopening. Forcing allocation failure at open
returned false, while forcing it at Enter still delivered the reserved finish event.
The same test covers the maximum length and a text replaced by the game.

A key belongs to the game or to the field from its press to its release. Without that, W held while
a field opens filled it with w's, and a held Backspace erased its text: Windows keeps sending
repeats (`WM_KEYDOWN` and `WM_CHAR`). With `--touch-keys`
the release lifts the finger from the touch button. The test covers both, a fresh press after the release, a field
that closes with a key held, and the loss of the focus. The window procedure without the fix fails it.

Run the isolated callback test from the repository root with clang on PATH.

~~~powershell
clang loader/tests/text_input_test.c -luser32 -lgdi32 -o build/text_input_test.exe
.\build\text_input_test.exe
~~~
