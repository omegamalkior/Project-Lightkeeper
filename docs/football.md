# Football in Haven

Haven has two ball games (the client calls them *Soccer*): a **match** on the field near the Armory, and a **tour**, on which a
ball goes through three goals, one after the other, across the place. `server/football.py` runs both. The sources are two
recordings of the live game ([recordings.md](recordings.md)), the client's level script `FootBall`, and how the client answers.
Client 1.4.64158322.

## Who has what

- The **client** has the physics. It rolls the ball, pushes it when the player runs into it, and says which goal it is in.
- The **level script** has the managers, goals and balls with their places, and the rules: which goals and balls belong to a
  manager, `winScore`, `teamId`, how long a goal stays when somebody has scored (`dieTime`), and the buff for it (`sucBuffID`).
- The **server** passes the movements on, counts, and brings the next ball.

`tools/gamedata.py` saves the level script. With `DRGATE_LEVELS=1` the client loads it, as it does those of the strikes.
Without it there is no football, and the server's log says so.

## The ball

A ball is a `FootBall`, a goal a `FootBallGoal`. The methods are those of the entity itself, without a component in their name.

| Client | Server |
|---|---|
| `ReqSyncByClient({pos, yaw, frame, isPush, impulse, vel, angVel, ts, isHit})`, some ten times a second, from the client of the player who has pushed the ball last | `RespSyncByClient(player, {...})`: the same back, with `frame`: how often the ball has been pushed |
| the same with `isPush` 1: the player pushes it | first `lastPushFrameIndex` (the new number) and `lastPushAvatarId` (the player), then the same back. Only then does the ball move |
| the same with `goal`, the entity id of the goal the ball is in | counts it. An empty `lastPushAvatarId` ends the reports |
| the same with `leaveArea`: the ball has been off the field for a while | a new ball (see below) |

- `RespSyncByClient("", {frame, pos, vel, stop: True})` puts the ball somewhere and stops it.
- The balls also have to be in `SkillLite_assistReportList` of the player.
- A goal needs its direction, and not only its property `rotation`: `PositionInfo` field 5, in radians, next to its position. Without
  that it stands across, the ball does not go in, and the score is in mirror writing. The live server sends it with everything,
  and now `create_in_space` does too.
- `Status_state` of a ball or a goal is `1 << 48` when it is there. A goal that has been hit shows it with `5 << 48`, and with
  `5 << 48 | 3` it disappears.

These calls are not in the server's log, because there are so many of them (`QUIET` in `gate.py`).

## The match

Its `FootBallManager` has `avatarDict` (player: the goal of his side) and `scoreDict` (`teamId`: goals).

- `teamId` 1 is red, 2 is blue. A ball in the goal of one side is a point for the other one, whoever it was.
- A player joins with the button at a goal (`InteractData` 159 for red, 160 for blue). Or he just pushes the ball: then the client
  asks whether he wants to join, and calls `AvatarJoinPVP()`. When he has been off the field for a while, it says so and calls
  `AvatarLeaveArea()`.
- Every goal is a line in the chat: `Chat.OnServerSystemMsg(4, 1, {msgId, msgParams})` with `football_red_goal` or
  `football_blue_goal`. The next ball comes 4.6 seconds later. A big, heavy one and a small, light one take turns, at three places.
- Five goals win (`winScore`): `football_red_win`, `Status_state` 2 of the manager, and a buff that lets the player gleam. After
  12 seconds `football_pvp_init`, and everything starts again. The live server empties `scoreDict` and `avatarDict` then
  (`PropItem.oper` 3). An empty map in their place would leave the old score on the goals.

## The tour

There are four, each with a ball and three goals (*checkpoints*). The ball always starts at the same place, on the stairs between
the hall and the Traveler viewing platform. In a goal it goes on rolling, the next goal appears, `stage` of the manager rises,
and the chat has `football_pve_suc`. At the third one there are fireworks all over Haven, and 2.4 seconds later the next tour
begins. A golden ring on the ground shows the way.

## What is ours

The recordings do not show it, so it is marked in the code:

- which tour comes next: chance;
- a ball of the match that is off the field for five seconds makes room for the next one;
- the ball of a tour that falls into the pond, rolls into Radegast's hall or falls out of Haven goes to the nearest of the 32 points
  that the level script has for this (`FootBallResetPoints`). It also has the middle of the pond and of the hall (two radars), but
  not their size, so that is a guess;
- one player: everybody who pushes a ball is on one side.
