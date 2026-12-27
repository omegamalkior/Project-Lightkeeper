# Bounties

Small tasks with a reward each: on the board in Haven, in the Ghost menu under *Activities*, and next to the quests on the left.
`server/bounties.py` has them. Client 1.4.64158322.

## What the client has

| Table | What is in it |
|---|---|
| `BountyTypeData` | the two kinds. High-value ones (1): four new ones a day (`refreshNum`), each for three days (`remainDay`), so twelve at most (`listenNum`). Common ones (2): four at a time, for one day, and sixteen a day (`receiveNum`). The reputation that a bounty brings is an item of its reward (5501503); `bountyExp` is another number, which the client does not show |
| `BountyTaskData` | the bounties in 16 groups: how likely each is (`taskWeight`), from which team level on (`unlockLevel`), and `insertCond`: something that is only settled when he gets it, such as an element |
| `BountyCondStringData` | what an `insertCond` can be |
| `TargetListenData` | what a bounty waits for (`listenEvent`, `condition`) and how often (`targetValue`), as with quests and the Handbook |
| `TargetListenEventData` | which conditions there are for each event, and what their values can be |
| `BountyWeekRewardData` | the rewards for 5, 10, 15 and 20 bounties in a week |
| `BountySeasonRewardData` | the levels of the reputation, for each season, and their reward |

## Properties and calls

The client works out what it shows from the player's properties (`BountyComponent.ParseData`):

| Property | |
|---|---|
| `Bounty_listenTargets` | the open ones: id -> how far he is |
| `Bounty_rewardTargets` | a list: those he has done, whose reward waits for him |
| `Bounty_targetTimeData` | id -> how many days it is still there; 1 is until the next one begins. Without an entry the client does not show the bounty |
| `Bounty_bountyInsertCond` | id -> its `insertCond` |
| `Bounty_bountyRefreshNum` | id -> how often he can swap it for another one. The button shows 1 or 0 |
| `Bounty_leftExtraCount` | how many more common ones he can do today. The client does not show it |
| `Bounty_weekFinishCount`, `Bounty_weekRewardData` | how many he has done this week, and a list of its rewards that he has got |
| `Bounty_bountyExp`, `Bounty_bountyLevel`, `Bounty_seasonRewardData` | the reputation (all of it, not only that of this level), its level, and a list of the levels whose reward he has got |

An id is `kind_character_priority_group_number`, such as `1_0_3_202_71004` (`_GenData`); the client does nothing with the character and
the priority. It looks at everything again when an entry of `listenTargets` or `rewardTargets` changes, but not when only the whole
property is replaced. A bounty is done when it is in `rewardTargets` first and then gone from `listenTargets`: then the client says so.

| Call | |
|---|---|
| `Bounty.ReceiveTargetReward(id)` | the reward of a bounty. The button of one asks for all that are done, one after the other |
| `Bounty.RefreshBounty(id)` | another one instead of this one |
| `Bounty.ReceiveWeekReward(number)`, `Bounty.ReceiveSeasonReward(level)` | those of the week and of the reputation, with a tap on them. When the screen opens for the first time on a day, the client asks for all that are due by itself |

## Which ones there are

What the live server chose is not known: the lists of the players in the recordings are empty. So this is ours:

- a high-value one a day from each of the groups 101 (defeats), 102 (defeats of a race), 201 (that, or an activity) and 202 (an
  activity; one of 999 if there is nothing left in it), and the common ones from the groups 9997 to 9999, each as likely as the table says;
- only those that this server can count (`countable`): defeats and damage, and a strike as the only activity. Public events, chat messages
  and friends are not there, nor are Hive and Vex, whom one does not meet anywhere yet;
- each can be swapped once, and a reward does not run out.

A defeat counts everywhere but in the first mission. What is known about it is in `Bounties.facts`: the enemy's race, the weapon or
the ability, its element, whether the hit was precise or the player in the air, and how far away the enemy was. The kinds of weapons
that the game calls *Rapid-Fire*, *Impact* and so on (`weaponTraitType`) are missing: nothing in the client says which weapon is which.
