"""Run with Python 3 and the path to a built drloader.exe. No game data required."""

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


def main(exe):
    with tempfile.TemporaryDirectory() as temp:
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
    print("Language selection and restart checks passed")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
