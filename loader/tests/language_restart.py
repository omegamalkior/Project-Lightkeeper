"""Run with Python 3 and the path to a built drloader.exe. No game data required."""

import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path


def check(exe, root, expected, *args, status=0):
    result = subprocess.run(
        [exe, "--data-root", root, "--show-language", *args],
        capture_output=True, text=True, timeout=10,
    )
    if result.returncode != status or result.stdout.strip() != expected:
        raise AssertionError((args, result.returncode, result.stdout, result.stderr))
    return result.stderr


def check_packs(exe, temp):
    """Apply a fresh inventory to the real loader, with invented bytes only."""
    folder = temp / "test packs"
    folder.mkdir()
    root = temp / "checked profile"
    pref = root / "drloader-language.txt"
    index = {}
    tags = dict(en="en-US", ja="ja-JP", cn="zh-CN", hk="zh-HK", es_la="es-MX")
    for number, code in enumerate(tags):
        data = bytearray(b"prefix")
        for stem in ("patch_", "patchGame_", ""):
            marker = f"{code}-{stem}-v1".encode()
            name = f"GameConfig/LangExData/{code}/{stem}{code}.json"
            digest = hashlib.md5(marker, usedforsecurity=False).hexdigest()
            index[name] = [len(marker), number, digest, 0, 0, len(data)]
            data.extend(marker)
        (folder / (f"Patch{number}.mpk" if number else "Patch.mpk")).write_bytes(data)
    manifest = folder / "loadJson.txt"
    manifest.write_text(json.dumps(index), encoding="utf-8")

    def restart(saved, effective, *args):
        tool = Path(__file__).resolve().parents[2] / "tools/check_language_coverage.py"
        codes = subprocess.check_output(
            [sys.executable, "-I", tool, folder, "--verified-codes"], text=True, timeout=10,
        ).strip()
        expected = f"{effective} {tags[effective]}"
        err = check(exe, root, expected, "--available-languages", codes, *args)
        if pref.read_bytes() != saved.encode():
            raise AssertionError("The fallback replaced the preference")
        if (saved != effective) != ("using en for this launch" in err):
            raise AssertionError((saved, effective, err))

    for code in tags:
        restart(code, code, "--language", code)
        restart(code, code)
    check(exe, root, "ja ja-JP", "--available-languages", "ja", "--language", "ja-JP")
    restart("ja", "ja")
    japanese = folder / "Patch1.mpk"
    original = japanese.read_bytes()
    japanese.write_bytes(original[:-1] + b"2")  # Same length, wrong main catalog.
    restart("ja", "en")
    restart("ja", "en")
    japanese.unlink()
    restart("ja", "en")
    japanese.write_bytes(original)
    restart("ja", "ja")
    del index["GameConfig/LangExData/ja/ja.json"]
    manifest.write_text(json.dumps(index), encoding="utf-8")
    restart("ja", "en")
    restart("hk", "hk", "--language", "zh-TW")
    restart("hk", "hk")
    restart("ja", "en", "--language", "ja")
    restart("en", "en", "--language", "en")
    restart("en", "en")
    for bad in ("ja", "en,,ja", "en,", "en,bad", "en,en", "en,ja-JP"):
        check(exe, root, "", "--available-languages", bad, "--language", "hk", status=2)
        if pref.read_bytes() != b"en":
            raise AssertionError("A rejected launch changed the preference")



def main(exe):
    with tempfile.TemporaryDirectory() as temp:
        check_packs(exe, Path(temp))
        root = Path(temp) / "first profile"
        pref = root / "drloader-language.txt"
        check(exe, root, "en en-US")
        if pref.exists():
            raise AssertionError("Reading the default should not write a preference")
        for code, tag in [
            ("ja", "ja-JP"), ("cn", "zh-CN"), ("hk", "zh-HK"),
            ("es_la", "es-MX"), ("en", "en-US"),
        ]:
            expected = f"{code} {tag}"
            check(exe, root, expected, "--language", code)
            check(exe, root, expected)
            check(exe, root, expected)
        for alias, expected in [
            ("zh-Hans", "cn zh-CN"), ("zh-TW", "hk zh-HK"),
            ("zh-Hant", "hk zh-HK"), ("es-419", "es_la es-MX"),
            ("ja-JP", "ja ja-JP"),
        ]:
            check(exe, root, expected, "--language", alias)
            check(exe, root, expected)
        check(exe, root, "", "--language", "unknown", status=2)
        check(exe, root, "ja ja-JP")
        check(exe, Path(temp) / "second", "en en-US")
        pref.write_bytes(b"hk\r\n")
        check(exe, root, "hk zh-HK")
        for malformed in [b"", b"ja\x00garbage", b"hk\ncn", b"x" * 40]:
            pref.write_bytes(malformed)
            check(exe, root, "en en-US")
            if pref.read_bytes() != malformed:
                raise AssertionError("An invalid preference was overwritten")
        pref.unlink()
        pref.mkdir()
        check(exe, root, "", "--language", "cn", status=2)
        if list(root.glob("*.tmp")):
            raise AssertionError("Left an incomplete preference behind")
    print("Language selection, restart, verified fallback and recovery checks passed")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
