# Haven dialogue experiment

Opt-in single-player test for The Choice of Ikora Rey. The Windows loader owns a text panel over its game window. The local server uses the current avatar's absolute position and explicit F8 presses. The panel uses local English text and layout data. No game files are included.

## Enable on a prepared offline installation

Build this branch's loader using the README. Use a local installation already able to enter Haven. Run only one copy of the server and loader from this checkout. From the repository root, set the archive root in the server terminal. It must contain decoded-configs and decoded-prefabs, or the corresponding DevKit configs and prefabs-json directories.

~~~powershell
$env:LIGHTKEEPER_HAVEN_TRIAL = 'D:\path\to\local\archive'
python -I server\drserver.py --port 47000
~~~

In the loader terminal from the same repository root, after the server has started, use the following commands.

~~~powershell
$env:LIGHTKEEPER_HAVEN_PANEL = (Resolve-Path .\runtime\haven-dialogue).Path
.\loader\run.ps1 --server 47000
~~~

Use the default Haven and avatar settings. Closing both terminals and starting normally without those environment variables leaves the mode off. The server stores test avatars separately under runtime/haven-dialogue. Keep that folder private, including the temporary panel text. The previous timed walk and any desktop trial saves are independent.

## Play and verify

1. Create or select a trial avatar. With the game window in front, press F8 on **Accept mission**. The panel shows the first objective from the local archive. Reconnecting resumes that objective. Existing checkpoints continue without a new offer.
2. Move in Haven and follow the distance and offsets to the Throne Room. Press F8 again on **Confirm arrival**. The trial uses a three-unit radius around the layout start. Compressed-only movement updates are unsupported. The central two interactions have smaller ranges to avoid overlap.
3. Read each line and press F8 to continue. Only the final recruitment action grants the companion. Reconnect and move near the saved location to resume a conversation.
4. Completing the quest saves a local unlock and selects the companion on the next avatar login. After completion F8 toggles which character to use on the next login. The unlock stays on that avatar.

The trial offers the mission to every logged-in trial avatar. Original prerequisites and the exact arrival boundary remain unverified. Acceptance is stored per avatar in the local mission record. The companion panel displays progress independently of the native quest journal.

## Limits

This experiment cannot fix launcher error 1028. No end-to-end run in the game has been confirmed. The panel is a loader UI. It does not spawn native NPCs, supply voiced scenes, implement the original quest journal, or populate the game's roster or achievements. Quest order, speaker assignments, interaction ranges and the recruitment action are inferred. The original prerequisites and extra payouts are unknown. No XP, currency, gear or duplicate conversion is granted.

## Offline regression

Run with Python 3.14 or a compatible interpreter with backports.zstd installed.

~~~powershell
python -I server\tests\test_haven.py 'D:\path\to\local\archive'
~~~

The test uses a temporary database, simulated movement messages and the panel's file interface. It checks every line on reload, out-of-range input, repeated actions, failed writes, avatar separation and the selected character in the next login payload. It never starts a game or network listener.

Astra -AA
