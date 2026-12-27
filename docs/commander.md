# Iron Commander

`server/commander.py`. Three characters go on an operation without the player, and he collects what they bring two hours later. In the client it
is `Deploy` (`DeployComponent`, `DispatchMainUI`); the page is behind the button in Activities > Adventures.

`DeployActionData[operation]`:

| Column | |
|---|---|
| `gameplayID`, `finalGameplayID` | the activity, and the one whose reward (`GameplayRewardData`, `Normal`) they bring |
| `deployKeyItem` | the key that it costs: `5000020` Legacy, `5000021` Morgran's Prey, `5000022` strikes and Gauntlet: Blitz |
| `unlockTeamLevel` | the team level that he needs |
| `sortRoleScore`, `sortTotalScore` | the Power of each of the three, and of all together, by team level |
| `seasonRoleScoreDict`, `seasonTotalScoreDict` | the same by the stage of the season, instead of the one by team level |
| `wastageFactor`, `overageFactor` | 0.8 and 1.1 |
| `totalTime` | minutes |

- He has to have cleared the activity, or one of its group, himself (`Gameplay_finishGameplays`, `GameplayUtil.IsGampelayHadFinished`).
- `Deploy.StartDeploy(operation, [role, role, role])`. A character can go three times a day (`ConstData.MAX_DEPLOY_ENERGY_NUM`), and only to one
  operation at a time.
- `Deploy.FinishDeploy(number)` and `FinishAllDeploy()` take the reward, `EndDeploy(number)` calls a team back. That brings nothing, and the key
  and the strength of the characters are his again.
- The reward is multiplied: 0.8 if the team only has three members, 1.0 if one of the two Powers is right too, 1.1 if both are. On top comes
  `Energy_Reward_<focusFactor>` (`rewards.cost`), which is always the same. The page shows it like that.

Properties: `Deploy_curDeployData` `[{gameplayID, members: "h303_h308_h309", startTime, finishTime}]`, `Deploy_roleDeployCount` `{role: how often
today}`, `Deploy_maxEnergyNum`. The page only looks at the list again when an element comes or goes (`list_append`, `list_pop`), not when the
whole list is replaced.

The keys are in the Seasonal Shop (`VendorItem` `10000` to `10002`).

At collection, the server checks the final activity's shared allowance (see [strikes](strikes.md)).
An eligible `weekly` or `week_<wish>` row replaces the ordinary reward. Each team spends the row's
`count` before the next team is paid. Each payout saves the updated allowance with the loot, leaving teams still waiting for payment in the save.
Power scales the loot only. Deployments skip first-clear rewards.
Sharing the allowance with played activities and checking it at collection are assumptions pending client verification.

## Not there yet

- Verify how strikes and Gauntlet: Blitz send wishes. Fixed and rotating playlists now accept the existing Morgran's Prey choices when their reward rows exist. An explicit choice takes precedence over the ordinary default.
- The Season Rank, which makes the operations shorter.
- `ExchangeDeployKey`, which the client has but does not use on this page.
