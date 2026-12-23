"""Current-release preflight over reviewed, normalized evidence records only. -AA

This module never launches or modifies anything. A matching comparison is not
proof of publisher authority. The caller must independently review the complete
eligible inventory before it can be supplied as the expected side. The offline
command has no client selector, date override or user-provided trust switch.
"""
from dataclasses import dataclass
from collections import Counter
import re

_SHA256_RE = re.compile(r'[0-9a-f]{64}')


class Incomplete(ValueError):
    """Missing evidence or inconsistent observation."""


def require(ok, detail):
    if not ok:
        raise Incomplete(detail)


def file_id(size, digest):
    require(type(size) is int and size > 0, 'missing or empty file')
    require(isinstance(digest, str) and _SHA256_RE.fullmatch(digest), 'missing SHA-256')
    return size, digest


def validate_packages(rows):
    """Inspect the whole saved distribution. Device/region eligibility is separate."""
    require(isinstance(rows, dict) and 'base.apk' in rows, 'no base package')
    base_row = rows['base.apk']
    require(isinstance(base_row, dict) and isinstance(base_row.get('manifest'), dict), 'incomplete base manifest')
    base = base_row['manifest']
    code, name = base.get('versionCode'), base.get('versionName')
    require(type(code) is int and code > 0 and isinstance(name, str) and name, 'incomplete Android identity')
    require(base.get('package') == 'com.netease.g108na', 'wrong Android package')
    require(base.get('stamp_source') == 'Google Play' and
            base.get('stamp_type') == 'STAMP_TYPE_DISTRIBUTION_APK',
            'unrecognized distribution metadata')
    identities, splits, dependencies, declared = {}, set(), set(), set()
    layout = {}
    x86 = 0
    for filename, row in rows.items():
        require(isinstance(row, dict) and isinstance(row.get('manifest'), dict), 'incomplete package entry')
        info = row['manifest']
        require(row.get('receipt_match') is True, 'local checksum mismatch')
        require(type(info.get('duplicates')) is int and info['duplicates'] == 0, 'duplicate ZIP member names')
        require(info.get('package') == base['package'] and type(info.get('versionCode')) is int
                and info['versionCode'] == code and info.get('versionName', name) == name, 'crossed package build')
        split = info.get('split', '')
        require(isinstance(split, str) and bool(split) == (filename != 'base.apk') and split not in splits, 'duplicate or missing split')
        splits.add(split)
        reqs = info.get('requires', ())
        require(isinstance(reqs, (list, tuple, set, frozenset)), 'invalid split requires')
        dependencies.update(reqs)
        abis = info.get('abis', ())
        require(isinstance(abis, (list, tuple, set, frozenset)), 'invalid abi list')
        engine_x86 = info.get('engine_x86_64')
        require(isinstance(engine_x86, bool), 'invalid engine flag')
        if engine_x86:
            require('x86_64' in abis, 'incorrect architecture')
            x86 += 1
        categories = ()
        if not abis or 'x86_64' in abis:
            categories = tuple(filter(None, info.get('splitTypes','').split(',')))
            declared.update(categories)
        layout[filename] = (split, categories, tuple(reqs), engine_x86)
        identities[filename] = file_id(row.get('bytes'), row.get('sha256'))
    require(x86 == 1, 'missing or ambiguous x86-64 engine')
    require(dependencies <= splits, 'unmet split dependency')
    required = set(filter(None, base.get('requiredSplitTypes','').split(',')))
    require(required and required <= declared, 'required split categories absent')
    return {'package': base['package'], 'name': name, 'code': code,
            'distribution': base['stamp_source'], 'platform': 'Android', 'abi': 'x86_64',
            'required_categories': sorted(required), 'packages': identities, 'split_layout': layout}


@dataclass(frozen=True)
class File:
    """Identities are hashes of opaque bytes, never content imported into a fixture."""
    name: str
    kind: str
    size: int
    sha256: str
    pair: str = ''


@dataclass(frozen=True)
class SetEvidence:
    package: str
    name: str
    code: int
    platform: str
    abi: str
    distribution: str
    region: str
    selection: str
    engine: str
    hotfix: str
    generation: str
    files: tuple[File, ...]
    # Declared pack byte ranges. Each pack must be covered by its matching index.
    spans: tuple[tuple[str, int, int], ...]


BINDING = ('package','name','code','platform','abi','distribution','region',
           'selection','engine','hotfix','generation')
REQUIRED = {'application','split','package_record','hotfix','catalog','patch_list',
            'list_checksum','manifest','index','pack'}


def normalized(name):
    require(isinstance(name, str) and name and ':' not in name, 'invalid inventory path')
    name = name.replace('\\', '/')
    require(not name.startswith('/') and all(i not in ('', '.', '..') and i == i.rstrip(' .')
            for i in name.split('/')), 'ambiguous inventory path')
    return name.casefold()


def unique_files(files):
    out = {}
    for f in files:
        key = normalized(f.name)
        require(key not in out, 'duplicate or aliased inventory path')
        out[key] = (f.kind, f.pair, *file_id(f.size, f.sha256))
    return out


def validate_structure(evidence):
    for field in BINDING:
        value = getattr(evidence, field)
        if field == 'code':
            require(type(value) is int and value > 0, 'invalid build code')
        else:
            require(isinstance(value,str) and value.strip() and
                    value.strip().casefold() not in {'unknown','unverified','n/a','*','pending'},
                    'missing ' + field)
    files = unique_files(evidence.files)
    kinds = Counter(f.kind for f in evidence.files)
    require(REQUIRED <= kinds.keys() and kinds['application'] == 1, 'incomplete file inventory')
    indexes = Counter(f.pair for f in evidence.files if f.kind == 'index')
    packs = Counter(f.pair for f in evidence.files if f.kind == 'pack')
    require(indexes == packs and all(k and v == 1 for k,v in packs.items()), 'unpaired pack/index')
    sizes = {f.pair:f.size for f in evidence.files if f.kind == 'pack'}
    covered = set()
    for pair,offset,length in evidence.spans:
        require(pair in sizes and type(offset) is int and type(length) is int and
                offset >= 0 and length > 0 and offset + length <= sizes[pair], 'invalid pack extent')
        covered.add(pair)
    require(covered == set(packs), 'missing pack ranges')
    return files


def compare(release, installed, overlay, candidate):
    """Compare one reviewed selection and complete local observations. Never choose a release."""
    require(release is not None, 'missing authoritative current release and eligible hotfix inventory')
    return _compare_checked(validate_structure(release), release, installed, overlay, candidate)


def _compare_checked(expected, release, installed, overlay, candidate):
    """Reuse the release inventory, keeping the installation check independent. -A"""
    for attr in ('package','name','code','platform','abi','distribution'):
        require(getattr(release, attr) == candidate[attr], 'candidate differs in ' + attr)
    # Check the selected packages independently of alternative splits in the archive. -A
    included, categories, dependencies = set(), set(), set()
    engine_selected = False
    for item in release.files:
        if item.kind in ('application','split'):
            require(candidate['packages'].get(item.name) == (item.size,item.sha256),
                    'required package absent or changed')
            details = candidate.get('split_layout', {}).get(item.name)
            require(details is not None, 'missing selected split metadata')
            split, provides, needs, engine = details
            require((item.kind == 'application') == (not split), 'incorrect base package role')
            included.add(split)
            categories.update(provides)
            dependencies.update(needs)
            engine_selected |= engine
    require(engine_selected and categories.issuperset(candidate['required_categories']),
            'selected packages lack the target engine or a required split category')
    require(dependencies <= included, 'missing selected split dependency')
    require(installed is not None, 'no matching installed inventory')
    for attr in BINDING:
        require(getattr(release, attr) == getattr(installed, attr), 'installed mismatch in ' + attr)
    observed = validate_structure(installed)
    require(set(observed) == set(expected), 'missing or extra eligible file')
    require(observed == expected, 'installed size, checksum or kind mismatch')
    require(Counter(installed.spans) == Counter(release.spans), 'different declared pack ranges')
    require(overlay is not None, 'writable overlay not inspected')
    for name, row in unique_files(overlay).items():
        require(name in expected and expected[name] == row, 'stale, unknown or conflicting overlay file')
    return len(observed)


def verify_peer(verified, count, byte_count, code):
    """Validate both the expected identities and each independent difference counter."""
    require(isinstance(verified, dict), 'invalid peer receipt')
    diff = verified.get('differences')
    expected_keys = {'missing','unexpected','no_size','no_hash','size_mismatch','hash_mismatch'}
    require(isinstance(diff,dict) and set(diff) == expected_keys and
            all(type(n) is int and n == 0 for n in diff.values()),
            'incomplete or nonzero File preserving difference counters')
    require(all(type(verified.get(k)) is int and verified[k] == count
                for k in ('verified','packages','prior_sizes','ledger_entries'))
            and type(verified.get('total_bytes')) is int
            and type(verified.get('expected_bytes')) is int
            and verified['total_bytes'] == byte_count == verified['expected_bytes']
            and type(verified.get('version_code')) is int and verified['version_code'] == code
            and verified.get('x86_64') is True,
            'independent package comparison failed')


def assess(review, packages, release, installed, overlay):
    """Evaluate a reviewed public binding and normalized evidence, without substitutions.

    The caller supplies a separately reviewed record and complete File preserving
    observations. Neither metadata nor a date by itself grants authority.
    """
    require(isinstance(review, dict), 'invalid publisher review record')
    expected_fields = {
        'eligible_region':'region', 'newest_supported_build':'code',
        'matching_current_engine':'engine','matching_current_generation':'generation',
        'matching_current_hotfix':'hotfix'
    }
    unavailable = [key for key in expected_fields if not review.get(key)]
    platform = review.get('current_platform_selection')
    if not platform:
        unavailable.append('current_platform_selection')
    if not review.get('publisher_eligible_inventory'):
        unavailable.append('publisher_eligible_inventory')
    if review.get('publisher_binding_available') is not True or unavailable or release is None:
        return {'decision':'HOLD','first_dependency':'missing authoritative current release and eligible hotfix inventory',
                'missing_publisher_fields':unavailable}
    for key, attr in expected_fields.items():
        val = review[key]
        if attr == 'code':
            require(type(val) is int and val == getattr(release, attr), 'inconsistent publisher evidence for ' + attr)
        else:
            require(val == getattr(release, attr), 'inconsistent publisher evidence for ' + attr)
    require(isinstance(platform, dict) and
            all(platform.get(k) == getattr(release, k)
                for k in ('platform', 'abi', 'package', 'distribution', 'selection')),
            'inconsistent publisher platform or selection')
    # Compare the inventory identity to the separate review, never to a user switch.
    checked = validate_structure(release)
    inventory = review['publisher_eligible_inventory']
    require(isinstance(inventory, dict), 'invalid publisher inventory')
    approved = {}
    for key, entry in inventory.items():
        require(isinstance(entry, (list, tuple)) and len(entry) == 2, 'invalid publisher file record')
        approved[normalized(key)] = file_id(*entry)
    require(len(approved) == len(inventory) == len(checked) and
            all(approved.get(name) == entry[2:] for name,entry in checked.items()),
            'inconsistent reviewed file inventory')
    count = _compare_checked(checked, release, installed, overlay, packages)
    return {'decision':'MATCHED_RECORDS_ONLY','file_count':count,'first_dependency':None}
