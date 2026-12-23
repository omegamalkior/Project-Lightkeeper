"""Offline regression cases for launch_evidence. All inputs are synthetic."""
from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
import runpy
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch


module = Path(__file__).resolve().parents[1] / "launch_evidence.py"
spec = importlib.util.spec_from_file_location("launch_evidence", module)
ev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ev)

ROW = struct.pack("<I", 3) + b"abc" + bytes(60)


def records(data):
    return ev._records(io.BytesIO(data), len(data))


START = ("0 start\nport 41234\n1 server-start\npid 10\n2 server-ready\n"
         "3 loader-start\npid 11\nloader-result 0\n60 loader-end\nserver-result 0\n61 exit\n")
FRAME = ("0.001 I 1 loader vulkan: first frame presented\n"
         "0.002 I 1 loader vulkan: frame 7 captured to frame_7.bmp\n")
END = "0.040 I 1 loader stubs: 2 unimplemented imports, 0 of them were called\n"


class TempCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))


class Pairs(TempCase):
    def setUp(self):
        super().setUp()
        self.names = ["Patch" + (str(i) if i else "") + ".mpk" for i in range(8)]
        self.archive = self.root / self.names[0]
        self.index = self.root / (self.names[0] + "info")

    def test_all_archives_present_indexes_interrupted_then_replaced(self):
        for name in self.names:
            (self.root / name).write_bytes(b"data")
            (self.root / (name + "info")).write_bytes(ROW + ROW[:-1])
        rows = ev.inspect_pairs(self.root, self.names)
        self.assertFalse(ev.pairs_framed(rows))
        self.assertEqual([(r["archive"], r["index"], r["complete_records"]) for r in rows],
                         [("readable", "truncated", 1)] * 8)
        for name in self.names:
            (self.root / (name + "info")).write_bytes(ROW * 2)
        good = ev.inspect_pairs(self.root, self.names)
        self.assertTrue(ev.pairs_framed(good))
        self.assertEqual([r["complete_records"] for r in good], [2] * 8)

    def test_missing_partner(self):
        self.archive.write_bytes(b"a")
        (self.root / (self.names[1] + "info")).write_bytes(ROW)
        rows = ev.inspect_pairs(self.root, self.names[:2])
        self.assertEqual([(r["archive"], r["index"]) for r in rows],
                         [("readable", "missing"), ("missing", "framed")])
        self.assertFalse(ev.pairs_framed(rows))

    def test_wrong_type_empty_unreadable_and_changed(self):
        self.archive.mkdir()
        self.index.touch()
        row, = ev.inspect_pairs(self.root, self.names[:1])
        self.assertEqual((row["archive"], row["index"]), ("not_file", "empty"))
        with patch.object(Path, "open", side_effect=PermissionError):
            self.assertEqual(ev.inspect_pairs(self.root, self.names[:1])[0]["index"], "unreadable")
        self.index.write_bytes(ROW)
        with patch.object(ev.os.path, "samestat", return_value=False):
            self.assertEqual(ev.inspect_pairs(self.root, self.names[:1])[0]["index"], "changed")

    def test_boundaries(self):
        for n in (1, 1023):
            self.assertEqual(records(struct.pack("<I", n) + b"a" * n + bytes(60)),
                             ("framed", 1))
        for bad in (0, 1024, 2**32 - 1):
            self.assertEqual(records(struct.pack("<I", bad)), ("invalid_length", 0))
        for n in range(1, len(ROW)):
            self.assertEqual(records(ROW + ROW[:n]), ("truncated", 1))

    def test_buffer_boundary_and_short_read(self):
        for extra in (0, 1, 2, 3, 59):
            body = ROW * (256 * 1024 // len(ROW) - 2)
            name_size = 256 * 1024 - len(body) - 64 - extra
            data = body + struct.pack("<I", name_size) + b"a" * name_size + bytes(60) + ROW
            self.assertEqual(records(data), ("framed", len(body) // len(ROW) + 2))
        self.assertEqual(ev._records(io.BytesIO(ROW), len(ROW) + 1), ("short_read", 1))

    def test_inventory_must_be_explicit(self):
        self.assertFalse(ev.pairs_framed([]))
        self.assertFalse(ev.pairs_framed(iter(())))
        self.assertFalse(ev.pairs_framed([dict(archive="readable", index="framed", complete_records=0)]))
        for names in ([], ["Patch.mpk"] * 2, ["../Patch.mpk"], ["Patch.mpkinfo"]):
            with self.assertRaises(ValueError):
                ev.inspect_pairs(self.root, names)

    def test_cli_reads_only_and_reports_distinct_exit_codes(self):
        self.archive.write_bytes(b"data")
        self.index.write_bytes(ROW)
        for names, code in ((self.names[:1], 0), (self.names[:2], 1), ([], 2)):
            stdout, stderr = io.StringIO(), io.StringIO()
            with patch.object(sys, "argv", [str(module), str(self.root), *names]), \
                    redirect_stdout(stdout), redirect_stderr(stderr), self.assertRaises(SystemExit) as exit_:
                runpy.run_path(str(module), run_name="__main__")
            self.assertEqual(exit_.exception.code, code)
            if code != 2:
                self.assertEqual(json.loads(stdout.getvalue())["framing_ok"], code == 0)
        self.assertEqual(set(self.root.iterdir()), {self.archive, self.index})
        self.assertEqual(self.archive.read_bytes(), b"data")
        self.assertEqual(self.index.read_bytes(), ROW)


class Diagnostics(TempCase):
    def start(self, text, kind=None):
        p = self.root / "startup.log"
        p.write_bytes(text.encode())
        return ev.lifecycle(p, kind)

    def renderer(self, text):
        p = self.root / "loader.log"
        p.write_bytes(text.encode())
        return ev.loader_records(p, {"loader-start": 3, "loader-end": 60})

    def test_end_means_final_complete_record(self):
        self.assertTrue(self.start(START.replace("\n", "\r\n"))["clean_shutdown"])
        for variant in (START[:-1], START[:-1] + "\r", START[:-8], START + "fail", START + "failure stop\n",
                        START.replace("61 exit", "61 exit failed"),
                        START.replace("server-result 0\n", ""),
                        START.replace("server-result 0\n", "server-result 0\n" * 2),
                        START.replace("pid 11\n", ""), START.replace("60 loader-end", "63 loader-end"),
                        START.replace("server-result 0\n61 exit", "61 exit\nserver-result 0"),
                        START.replace("loader-result 0", "loader-result 1")):
            with self.subTest(variant=variant):
                self.assertFalse(self.start(variant)["clean_shutdown"])

    def test_invalid_child_or_multiple_runs(self):
        for bad in (START + START, START + "61 exit\n", START.replace("pid 10", "pid 0"),
                    START.replace("pid 10", "pid 11")):
            with self.assertRaises(ValueError):
                self.start(bad)

    def test_kind_is_explicit_and_independent_of_completion(self):
        self.assertEqual(self.start(START)["run_kind"], "unknown")
        for kind in ev.KINDS:
            tagged = START.replace("port", "run-kind " + kind + "\nport")
            self.assertEqual(self.start(tagged)["run_kind"], kind)
            self.assertEqual(self.start(START, kind)["run_kind"], kind)
            self.assertFalse(self.start(tagged[:-1])["clean_shutdown"])
        with self.assertRaises(ValueError):
            self.start(START.replace("port", "run-kind cold\nport"), "warm")

    def test_server_only_is_not_a_client(self):
        smoke = START.partition("3 loader-start")[0] + "server-result 0\n61 exit\n"
        self.assertTrue(self.start(smoke)["server_only"])
        self.assertFalse(self.start(START)["server_only"])

    def test_loader_report_with_details(self):
        summary = END.replace("0 of them", "1 of them")
        self.assertTrue(self.renderer(FRAME + summary)["issues"])
        good = self.renderer(FRAME + summary + "0.041 I 1 loader    8 x example [lib]\n")
        self.assertEqual(good["issues"], [])
        self.assertEqual(good["frames"], {7: 5})
        self.assertEqual(good["marks"]["first_present_call_ms"], 4)
        self.assertFalse(self.renderer(FRAME + END)["issues"])

    def test_partial_combined_and_conflicting_loader_logs(self):
        cases = [END, FRAME, FRAME + END[:-1], FRAME + END + "part", FRAME * 2 + END,
                 FRAME + END * 2, FRAME.replace("frame_7", "frame_8") + END,
                 FRAME + END.replace("0.040", "0.080"), FRAME + END.replace("0 of", "3 of")]
        for content in cases:
            with self.subTest(content=content):
                self.assertTrue(self.renderer(content)["issues"])

    def test_capture_with_native_size_and_format(self):
        capture = FRAME.replace("to frame_7.bmp", r"to local folder\frame_7.bmp (16x9, format 44)")
        result = self.renderer(capture + END)
        self.assertFalse(result["issues"])
        self.assertEqual(result["frames"], {7: 5})
        self.assertEqual(result["dimensions"], {7: (16, 9)})
        for invalid in ("0x9", "16x", "16x-1"):
            self.assertTrue(self.renderer(capture.replace("16x9", invalid) + END)["issues"])

    def test_end_report_order_and_counts(self):
        detail = "0.041 I 1 loader    8 x example [lib]\n"
        summary = END.replace("0 of", "1 of")
        cases = ["0.011 I 1 loader stubs: 4 u\n" + END, summary.replace("1 of", "2 of") + detail * 2,
                 END.replace("0.040", "0.001"), summary + detail.replace("0.041", "0.039"),
                 summary + detail.replace("8 x", "0 x"), summary + detail.replace("example [lib]", "  []")]
        for tail in cases:
            with self.subTest(tail=tail):
                self.assertTrue(self.renderer(FRAME + tail)["issues"])

    def test_report_requires_presentation_but_not_a_zero_start_time(self):
        self.assertIn("no presentation", self.renderer(END)["issues"])
        self.assertTrue(self.start(START.replace("0 start", "1 start"))["clean_shutdown"])


if __name__ == "__main__":
    unittest.main()
