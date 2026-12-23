# gamedata.py [PID]: makes all the files that the emulator (server/) reads from your own copy of the game: its
# data tables, the level scripts of the places and the names of its calls. Without them Haven has no people, and there
# are no enemies, chests, shops, abilities or other characters. Read-only towards the game: it runs pydump.py, tables.py,
# livetable.py and rpcnames.py for the running drloader (PID is only needed when there are several).
#
#   1. Start the emulator and the game, log in, and run this when you stand in Haven. It takes about three minutes.
#   2. The client loads the level scripts (where the enemies stand), the skills of the enemies and the scripts of the
#      quests only when it needs them. With the tables of step 1 the emulator can make it load them all: start both
#      again, the emulator with DRGATE_LEVELS=1, stand in Haven for a minute, and run this once more.
#
# It says at the end what is still missing. The files are the game's own data: they stay in runtime/ and are never
# committed.
import csv, glob, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
RUNTIME = os.path.join(HERE, '..', 'runtime')
TABLES = {  # what the emulator has them for
    'places, people and chests': 'SpaceData DestinationMapData DungeonData BasePrefab/NpcPrefab Ets2Data/NpcEtsExportData '
                                 'Ets2Data/OfflineTreasureBoxData Ets2Data/OfflineAudioPrefabData Ets2Data/OfflineLandMineData',
    'shops': 'VendorType VendorItem',
    'characters and abilities': 'RoleData ReliquaryData SkillLite/SkillInfo SkillLiteParamData SkillLiteTransformData',
    'weapons': 'WeaponData WeaponLevelAttr FixPerkData BulletData PerkDropData',
    'enemies': 'BasePrefab/MonsterPrefab BaseModel CombatSceneData MonsterDifficultyConfigData MonsterLevelGrowthData MonsterWeakSpotData',
    'rewards': 'ItemData ItemTypeData ItemClassData RoleTeamLevelData DestBoxRewardData RewardDetail RewardDrop RewardControlData '
               'ArtifactModuleLaunchData ArtifactAttrPoolLaunchData ArtifactAttrIntervalRandomData ArtifactLevelExpLaunchData '
               'ArtifactAttrLaunchData WeaponModuleData WeaponModuleSkillData WeaponModuleAttrData',
    'quests': 'TargetListenData Ets2Data/PyNeedEtsData taskData_10001',
    'recordings (tools/recording.py)': 'UPropertyPath',
}
LIVE = {'SkillLiteTransformData': 'Data.SkillLite.CustomLE.SkillLiteTransformData',  # only livetable.py finds these
        'UPropertyPath': 'Universal.UPublic.UPropertyPath',
        'taskData_10001': 'Universal.UData.TaskFlowData.taskData_10001'}
SKILLS = 'SunshineData/MonsterSkillData'
SCRIPT = 'RedSea_Human_Battle'  # one of the level scripts; livetable.py finds the others next to it


def path(*names): return os.path.normpath(os.path.join(RUNTIME, *names))
def table(name): return path('tables', name + '.json')


def tool(what, name, *args):
    print(f'{what} ({name}) ...', flush=True)
    return subprocess.run([sys.executable, '-I', os.path.join(HERE, name), *map(str, args)]).returncode == 0


def find_pid():
    rows = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq drloader.exe', '/FO', 'CSV', '/NH'], capture_output=True, text=True).stdout
    pids = [row[1] for row in csv.reader(rows.splitlines()) if len(row) > 1]
    if len(pids) != 1: sys.exit('Start the game first and stand in Haven.' if not pids else f'Which one? PID: {" ".join(pids)}')
    return pids[0]


pid = sys.argv[1] if len(sys.argv) > 1 else find_pid()
names = [name for group in TABLES.values() for name in group.split()]
os.makedirs(path('tables'), exist_ok=True)
dump = path('gamedata_dump.json')
if not tool('The scripts of the game, about two minutes', 'pydump.py', pid, dump):
    sys.exit('The scripts of the game could not be read. Does the player stand in Haven?')
tool('Its tables', 'tables.py', dump, *(n for n in names if n not in LIVE), SKILLS + '/*', '--out', path('tables'))
tool('The names of its calls', 'rpcnames.py', dump, path('rpc_names.json'))
os.remove(dump)
for name, module in LIVE.items(): tool(name, 'livetable.py', pid, module, '--out', table(name))
tool('The level scripts', 'livetable.py', pid, SCRIPT, '--levels', path('levels'))

print()
for what, group in TABLES.items():
    missing = [name for name in group.split() if not os.path.exists(table(name))]
    print(f'{what}: ' + (f'still missing: {" ".join(missing)}' if missing else 'complete'))
levels, skills = (len(glob.glob(path(*p, '*.json'))) for p in (['levels'], ['tables', *SKILLS.split('/')]))
print(f'level scripts: {levels}, skills of the enemies: {skills}')
if not levels or not skills:
    print('Next: close the game and the emulator. Start the emulator with DRGATE_LEVELS=1 ($env:DRGATE_LEVELS = "1") and the\n'
          'game, stand in Haven for a minute, and run this again.')
