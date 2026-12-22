# Haven dialogue trial

This optional Windows prototype displays local English subtitles in a separate
panel over the loader. It uses the existing walking trial and its saved mission
steps. It does not spawn an NPC, animate a character or play voice audio.
Speaker assignments, reading order, proximity ranges and the choice of idle,
greeting and farewell lines are provisional. No dialogue assets are included.

## Local setup

Build the loader and prepare the normal local environment as described in the
README. Use one local server and one loader in the same Windows session.
The archive root must contain decoded-configs and decoded-prefabs, or configs
and prefabs-json, with the corresponding English text and NPQ-D1-07 layout.
Use the default trial character and map settings.

In the server terminal, from the project root, replace the example path.

```powershell
$env:LIGHTKEEPER_HAVEN_TRIAL = 'D:\local\archive'
$env:LIGHTKEEPER_HAVEN_PANEL = '1'
python -I server\drserver.py --port 47000
```

After the server starts, in the loader terminal run

```powershell
$env:LIGHTKEEPER_HAVEN_PANEL = '1'
.\loader\run.ps1 --server 47000
```

For a different server port, set LIGHTKEEPER_HAVEN_PORT in the loader
terminal to match. Rebuild the loader and restart the server together after
updating. The new panel uses a versioned shared memory layout so an older
loader cannot interpret the new attachment flag as subtitle text.
Use fresh terminals without either flag for ordinary play.
Trial progress is isolated in runtime/haven-trial/trial-avatars.json.
Running the trial without the panel on the server enables its older
automatic proximity progression.

## Verification

1. Enter Haven. Wait for an absolute player position update. Look for the
   objective and coordinate offsets. Confirm the room objective and the
   first Ikora step with F8 where prompted.
2. Walk to Radegast. Verify that remaining still does not advance the text.
   Use F8 for each line. Walk away and return midway through the exchange.
3. Close only the loader after line six. Reopen it with the server still
   running. Check that the title screen has no old subtitle and that the
   same line returns after choosing the same avatar and approaching Radegast.
   Then repeat with a full restart, starting the server first.
4. Continue through line thirteen and explicitly finish. Check the changed
   greeting, finish both remaining objectives and return for the farewell.
   Restart again and verify completion persists on that avatar alone.

Run `python -I -B server/tests/test_haven_dialogue.py` with the archive
variable set to check the server logic with temporary saves and simulated
position and panel messages across four processes. This checks the checkpoint
sent to the client, client reattachment with a queued request, failed
writes and avatar isolation. The reattachment check simulates the loader
flag in memory. It does not start the game.

The local 1.4 trial stopped at patch error 1028. With a matching 1.3 package
and shader metadata, the client reached the title screen. A separate
offline test opened an empty server picker and recorded error 10050 on Start.
Native movement, F8 in the client, placement and in-game restart behavior
remain unverified.
