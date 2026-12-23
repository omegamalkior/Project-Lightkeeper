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
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if sys.platform == 'win32' else 0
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
def _present(file_path): return os.path.isfile(file_path) and os.path.getsize(file_path) > 0


def _subproc_kwargs(**kwargs):
    if NO_WINDOW:
        kwargs['creationflags'] = NO_WINDOW
    return kwargs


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
        if not tool('Its tables', 'tables.py', dump, *(n for n in names if n not in LIVE), SKILLS + '/*', '--out', path('tables')):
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
    tool('The level scripts', 'livetable.py', pid, SCRIPT, '--levels', path('levels'))

    print()
    for what, group in TABLES.items():
        missing = [name for name in group.split() if not _present(table(name))]
        print(f'{what}: ' + (f'still missing: {" ".join(missing)}' if missing else 'complete'))
    levels = sum(1 for p in glob.glob(path('levels', '*.json')) if _present(p))
    skills = sum(1 for p in glob.glob(path('tables', *SKILLS.split('/'), '*.json')) if _present(p))
    print(f'level scripts: {levels}, skills of the enemies: {skills}')
    if not levels or not skills:
        print('Next: close the game and the emulator. Start the emulator with DRGATE_LEVELS=1 ($env:DRGATE_LEVELS = "1") and the\n'
              'game, stand in Haven for a minute, and run this again.')
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
