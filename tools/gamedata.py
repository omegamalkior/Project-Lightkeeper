# gamedata.py [PID]: makes all the files that the emulator (server/) reads from your own copy of the game: its
# data tables, the level scripts of the places and the names of its calls. Without them Haven has no people, and there
# are no enemies, chests, shops, abilities or other characters. Read-only towards the game: it runs pydump.py, tables.py,
# livetable.py and rpcnames.py for the running drloader (PID is only needed when there are several).
#
#   1. Start the emulator and the game, log in, and run this when you stand in Haven. It takes about four minutes.
#   2. The client loads the level scripts (where the enemies stand, what is in a strike, the football), the skills of the enemies,
#      the scripts of the quests and the names of their conversations only when it needs them. With the tables of step 1 the
#      emulator can make it load them all: start both again, the emulator with DRGATE_LEVELS=1, stand in Haven until it says that
#      the client has loaded everything (about three minutes), and run this once more (about eight minutes).
#
# It says at the end what is still missing. The files are the game's own data: they stay in runtime/ and are never
# committed.
import csv, glob, json, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
RUNTIME = os.path.join(HERE, '..', 'runtime')
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if sys.platform == 'win32' else 0
TABLES = {  # what the emulator has them for
    'places, people and chests': 'SpaceData DestinationMapData DungeonData BasePrefab/NpcPrefab Ets2Data/NpcEtsExportData '
                                 'Ets2Data/OfflineTreasureBoxData Ets2Data/OfflineAudioPrefabData Ets2Data/OfflineLandMineData '
                                 'Ets2Data/TroveMapIconData',
    'shops': 'VendorType VendorItem',
    'draws': 'GachaPoolData GachaRewardData GachaSSRWeightData NewbieNormalSSRWeight GachaRandomGridData GachaRandomGridWeight '
             'GachaTreasureCardData ScheduleData',
    'characters and abilities': 'RoleData ReliquaryData SkillLite/SkillInfo SkillLiteParamData SkillLiteTransformData',
    'weapons': 'WeaponData WeaponLevelAttr FixPerkData BulletData PerkDropData',
    'enemies': 'BasePrefab/MonsterPrefab BaseModel CombatSceneData MonsterDifficultyConfigData MonsterLevelGrowthData MonsterWeakSpotData '
               'MonsterMultiEntityData GameChallengeInfoData DamageHPShieldData',
    'rewards': 'ItemData ItemTypeData ItemClassData RoleTeamLevelData RewardLevelCfg DestBoxRewardData RewardDetail RewardDrop RewardControlData '
               'RoleProficiencyData ArtifactModuleLaunchData ArtifactAttrPoolLaunchData ArtifactAttrIntervalRandomData ArtifactLevelExpLaunchData '
               'ArtifactAttrLaunchData WeaponModuleData WeaponModuleSkillData WeaponModuleAttrData',
    'quests': 'TaskData TaskPassData TargetListenData Ets2Data/PyNeedEtsData HandBookChapterData CommunicationData DialogData',
    'strikes and missions': 'ActivityRuleData ActivityTierData GameplayRewardData GameRewardControlData DungeonMonstersData TimelineMovieData',
    'bounties': 'BountyTypeData BountyTaskData BountyCondStringData BountyWeekRewardData BountySeasonRewardData',
    'the season': 'SeasonData SeasonQuestDataS4 SeasonQuestRewardDataS4 SeasonPhaseDataS4 SeasonLevelDataS4 SeasonCasualGamepalyData '
                  'SeasonCasualRewardData BattlePassSeasonData BattlePassRewardData BattlePassTaskData',
    'exploration': 'ExplorationEntryData ExplorationEntryTypeData BubbleExplorationData Ets2Data/DestTreasureBoxData Ets2Data/DestViewPointData '
                   'Ets2Data/DestGamePlayData Ets2Data/DestInteractExplorationData',
    'the daily commissions': 'BasicDailyTaskData DailyTaskLibData',
    'the Triumphs': 'AchievementData BadgeTypeData CareerAchiNumReward',
    'Iron Commander': 'DeployActionData',
    'Operation Cordon': 'ScheduleMultipleData RealmStrikePeriodData RealmStrikeLevelData RealmStrikeDiffcultyData RealmStrikePassUnlockData '
                        'RealmStrikeStarRewardData RealmStrikeAffixGroupData PrestigeModifierData',
    'the Realm of the Nine': 'DungeonCrawlData DungeonCrawlGroupConfData DungeonCrawlLevelData DungeonCrawlPerkData DungeonCrawlPerkUpData '
                             'GameplayModifierData AbyssTowerData AbyssChallengeEnvData DCRoleTowerData',
    'fishing': 'ClanFishData ClanFishRodData ClanFishBaitData ClanFishSkillData ClanFishLevelData ClanFishProgressData '
               'UnlockConditionData',
    'Shadowshaper Duels': 'DestinyCardData DestinyCardLevelData DestinyCardNPCDiffData DestinyCardGroupData',
    'the Sparrow and the races': 'VehicleParams DressData SparrowRaceData',
    'upgrades': 'CostData RelicScoreData TalentScoreData TalentUnlockData RolePrimeLevelData RoleFragmentData WeaponStarAcquisitionData '
                'PerkItemData ItemComposeData ComposeMaterialData PanelJumpLogic',
    'weapons that get better': 'WeaponStarData WeaponLevelData GunTypeData WeaponModuleRefiningCostData',
    'artifacts': 'ArtifactStarLevelUpData ArtifactS4LevelUpData ArtifactS4AttrLevelUpData ArtifactS4ClassLevelExpData ArtifactGildExpData '
                 'ArtifactS5SuitData',
    "Morgran's Prey": 'MutatorDungeonConfData MutatorsData MutatorMonsterScoreData MutatorPlaySkillScoreData MonsterRank',
    'Bulwark Ops': 'TowerDefDungeonConfData TowerDefWaveConfigData TowerDefMonsterWaveData TowerDefMonsterConfigData TowerDefensePerkData '
                   'TowerDefensePerkGroupData TowerExternalData TowerInternalData TowerBulletData TowerShopData '
                   'TowerDefUpgradeData TowerDefenseLevelData TowerDefenseCollectionData',
    'Mutated Shield': 'MutatedShieldGameplayData MutatedShieldTagData MutatedShieldSkillItemData',
    'Emanare': 'PeakBoardData PeakBoardCoreNodeData PeakBoardAttrNodeData PeakBoardRoleNodeData PeakBoardAssistRoleNodeData '
               'PeakBoardGemNodeData PeakBoardGemEffectData PeakBoardEffectData SeasonUpRoleData',
    'Relic Enchantment': 'ReliquaryEnchantModuleData',
    'Exotic weapons': 'WeaponExoticResonanceData WeaponExoticStarLevelData WeaponExoticFixStarValue WeaponExoticAffixPoolData WeaponCatalystData '
                      'WeaponCatalystNodeData',
    'Shifting Gates': 'TroveRankData TroveSeasonLevelData TroveTaskData TroveCardData',
    'the profile': 'EmblemData ImpressionData',
    'the rankings and their titles': 'RankData RankTypeData RankTitleData FishRankData',
    'recordings (tools/recording.py)': 'UPropertyPath',
}
LIVE = {'SkillLiteTransformData': 'Data.SkillLite.CustomLE.SkillLiteTransformData',  # only livetable.py finds these
        'UPropertyPath': 'Universal.UPublic.UPropertyPath',
        'DialogData': 'Data.DialogFlowData.DialogData'}
SKILLS = 'SunshineData/MonsterSkillData'
QUESTS, FEW = 'Universal.UData.TaskFlowData.*', 50  # a client that has not loaded them all has those of the player: a few
WALKER = 'MS_Walker_Default_13'  # one of the skills of the boss of the first mission. Who made the files before lacks them
SCRIPT = 'RedSea_Human_Battle'  # one of the level scripts; livetable.py finds the others next to it
LATER = 'JSS2', 'FootBall', 'Haven_collection', 'Haven_Fishing', 'race_02', 'M3', 'dc_end4', 'Mutator_JSC_lake', 'Legacy_Sewer_mix', \
    'TowerDefense_solo_map1_1', 'S2_Trove_monster', 'S2_Trove_area_1', 'TrainingGround'
# of a strike, of Haven, a race, a mission, the Realm of the Nine, Morgran's Prey, Legacy, Bulwark Ops, Shifting Gates, the Training Ground. Who made the files before lacks them


def path(*names): return os.path.normpath(os.path.join(RUNTIME, *names))
def table(name): return path('tables', name + '.json')
def _present(file_path): return os.path.isfile(file_path) and os.path.getsize(file_path) > 0


def _subproc_kwargs(**kwargs):
    if NO_WINDOW:
        kwargs['creationflags'] = NO_WINDOW
    return kwargs


def unexplored():
    """The level scripts of the exploration (server/exploration.py) that are not there yet."""
    names = set()
    for name in TABLES['exploration'].split():
        if name.startswith('Ets2Data/') and os.path.exists(table(name)):
            with open(table(name), encoding='utf-8') as f:
                names |= {row.get('etsName') for row in json.load(f).values() if row.get('explorationID')}
    return sorted(name for name in names if isinstance(name, str) and name.strip() and not os.path.exists(path('levels', name + '.json')))


def tool(what, name, *args):
    print(f'{what} ({name}) ...', flush=True)
    return subprocess.run(
        [sys.executable, '-I', '-B', os.path.join(HERE, name), *map(str, args)],
        **_subproc_kwargs(),
    ).returncode == 0


def find_pid():
    proc = subprocess.run(
        ['tasklist', '/FI', 'IMAGENAME eq drloader.exe', '/FO', 'CSV', '/NH'],
        **_subproc_kwargs(capture_output=True, text=True),
    )
    if proc.returncode != 0:
        sys.exit('Could not inspect running drloader.exe processes.')
    pids = [row[1].strip() for row in csv.reader(proc.stdout.splitlines())
            if len(row) > 1 and row[0].strip().lower() == 'drloader.exe' and row[1].strip().isdigit()]
    if len(pids) != 1:
        sys.exit('Start the game first and stand in Haven.' if not pids else f'Which one? PID: {" ".join(pids)}')
    return pids[0]


def _parse_pid(argv):
    if not argv:
        return find_pid()
    if len(argv) != 1 or not argv[0].isdigit() or int(argv[0]) <= 0:
        sys.exit('usage: gamedata.py [PID]')
    return argv[0]


def _remove_if_exists(file_path):
    try:
        os.remove(file_path)
    except FileNotFoundError:
        pass


def main(argv=None):
    pid = _parse_pid(sys.argv[1:] if argv is None else list(argv))
    names = [name for group in TABLES.values() for name in group.split()]
    os.makedirs(path('tables'), exist_ok=True)
    dump = path('gamedata_dump.json')
    keep_dump = False
    failed = []
    try:
        if not tool('The scripts of the game, about two minutes', 'pydump.py', pid, dump):
            sys.exit('The scripts of the game could not be read. Does the player stand in Haven?')
        if not tool('Its tables', 'tables.py', dump, *(n for n in names if n not in LIVE), '--out', path('tables')):
            failed.append('tables.py')
        if not tool('The names of its calls', 'rpcnames.py', dump, path('rpc_names.json')):
            failed.append('rpcnames.py')
        if failed:
            keep_dump = True
            print(f'NOTE: {", ".join(failed)} failed; keeping {dump} so you can retry without re-dumping.', file=sys.stderr)
    finally:
        if not keep_dump:
            _remove_if_exists(dump)

    for name, module in LIVE.items():
        tool(name, 'livetable.py', pid, module, '--out', table(name))
    tool('The scripts of the quests', 'livetable.py', pid, QUESTS, '--out', path('tables'))
    tool('The skills of the enemies', 'livetable.py', pid, f'Data.{SKILLS.replace("/", ".")}.*', '--out', path('tables', *SKILLS.split('/')))
    tool('The level scripts', 'livetable.py', pid, SCRIPT, '--levels', path('levels'))

    print()
    if not _present(table('DestinyCardGroupData')):
        print('The decks of the characters (DestinyCardGroupData) come when you have looked at one of them: challenge somebody in Haven to a duel, tap\n'
              'LINEUP, and run this again.')
    if not _present(table('MutatedShieldSkillItemData')):
        print('The Light Ability Cards (MutatedShieldSkillItemData) come when you have looked at Mutated Shield (Activities > Season): open its page, and\n'
              'run this again.')
    for what, group in TABLES.items():
        missing = [name for name in group.split() if not _present(table(name))]
        print(f'{what}: ' + (f'still missing: {" ".join(missing)}' if missing else 'complete'))
    levels, skills, quests = (sum(1 for p in glob.glob(path(*pattern)) if _present(p)) for pattern in (
        ['levels', '*.json'], ['tables', *SKILLS.split('/'), '*.json'], ['tables', 'taskData_*.json']))
    lost = unexplored()
    if lost:
        print(f'level scripts of the exploration still missing: {len(lost)}, such as {", ".join(lost[:3])}')
    print(f'level scripts: {levels}, skills of the enemies: {skills}, scripts of quests: {quests}')
    if (lost or not skills or not _present(path('tables', *SKILLS.split('/'), WALKER + '.json')) or quests < FEW
            or not all(_present(path('levels', name + '.json')) for name in LATER)):
        print('Next: close the game and the emulator. Start the emulator with DRGATE_LEVELS=1 ($env:DRGATE_LEVELS = "1") and the\n'
              'game, stand in Haven until the emulator says that the client has loaded everything, and run this again.')
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
