"""Restore an omitted graphics setting from the user's matching installed patch."""
from pathlib import Path


def _record(folder, name, limit):
    with (folder / name).open("rb") as stream:
        data = stream.read(limit + 1)
    if not data or len(data) > limit:
        raise ValueError(f"invalid {name} in patch directory")
    return data


def restore_shader_driver(source, dump_patch, runtime):
    """Read only the original metadata. Write only a missing runtime setting."""
    source = Path(source).resolve(strict=True)
    dump = Path(dump_patch).resolve(strict=True)
    runtime = Path(runtime).resolve()
    upper = runtime / "external" / "files" / "LocalData" / "Patch"
    if upper.resolve() != upper or any(upper.is_relative_to(p) for p in (source, dump)):
        raise ValueError("use a separate runtime outside the patch directories")
    if (upper / "NewPackageTag").exists():
        raise ValueError("runtime already started a package change. Use a fresh runtime and matching APK")

    # Do not mix installs, overwrite a newer update or manufacture a driver name.
    for name, size in (("pkgversion", 256), ("patchlistMd5", 256),
                       ("patchmd5_android64_emulator.txt", 1024 * 1024)):
        record = _record(source, name, size)
        if _record(dump, name, size) != record:
            raise ValueError(f"source and dump disagree on {name}")
        if (upper / name).exists() and _record(upper, name, size) != record:
            raise ValueError(f"runtime and dump disagree on {name}")

    setting = _record(source, "shaderDriver", 64)
    if not setting.strip() or not setting.strip().isalnum():
        raise ValueError("invalid shaderDriver record")
    for folder in (upper, dump):
        if (folder / "shaderDriver").exists():
            if _record(folder, "shaderDriver", 64) != setting:
                raise ValueError("different shaderDriver already present. Existing setting preserved")
            return False

    upper.mkdir(parents=True, exist_ok=True)
    with (upper / "shaderDriver").open("xb") as dest:
        dest.write(setting)
    return True
