"""Offline synthetic regression tests for KCP/packet/recording decoders.

Uses only RFC 5737 TEST-NET-1 (192.0.2.1) synthetic packets and frames.
No real captures, live network traffic, or game files. -G
"""
import json
from pathlib import Path
import pickle
import struct
import subprocess
import sys
import tempfile
import unittest


TOOLS = Path(__file__).resolve().parents[1]
T0 = 134100000000000000  # synthetic Windows FILETIME


def make_ipv4(proto, src_ip, dst_ip, payload, options=b""):
    ihl = 5 + len(options) // 4
    tot = ihl * 4 + len(payload)
    hdr = struct.pack(
        "!BBHHHBBH4s4s",
        (4 << 4) | ihl,
        0,
        tot,
        1,
        0,
        64,
        proto,
        0,
        bytes(map(int, src_ip.split("."))),
        bytes(map(int, dst_ip.split("."))),
    ) + options
    return hdr + payload


def make_udp(sp, dp, data):
    return struct.pack("!HHHH", sp, dp, 8 + len(data), 0) + data


def make_tcp(sp, dp, seq, flags, data):
    return struct.pack("!HHIIBBHHH", sp, dp, seq, 0, 0x50, flags, 65535, 0, 0) + data


class PacketDecoderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def run_tool(self, script, *args):
        return subprocess.run(
            [sys.executable, "-I", "-B", str(TOOLS / script), *map(str, args)],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_tcpstreams_drops_out_of_window_segment_above_1mib(self):
        pkts = [
            (T0, make_ipv4(6, "192.168.0.2", "192.0.2.1", make_tcp(50001, 12101, 1000, 0x02, b""))),
            (T0 + 10000, make_ipv4(6, "192.168.0.2", "192.0.2.1", make_tcp(50001, 12101, 1001, 0x18, b"0123456789"))),
            # > 1 MiB ahead: must be skipped, not zero-padded to 5 MB
            (T0 + 20000, make_ipv4(6, "192.168.0.2", "192.0.2.1", make_tcp(50001, 12101, 1001 + 5_000_000, 0x18, b"FAR!"))),
            # malformed short TCP packet must be ignored cleanly
            (T0 + 30000, make_ipv4(6, "192.168.0.2", "192.0.2.1", b"\x00\x50\x01\xbb")),
        ]
        pkl = self.tmp / "tcp.pkl"
        pkl.write_bytes(pickle.dumps(pkts))
        r = self.run_tool("tcpstreams.py", pkl, "192.0.2.1", "12101")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("out 10 B (1 segs)", r.stdout)
        with open(str(pkl) + ".streams.pkl", "rb") as fh:
            streams = pickle.load(fh)
        self.assertEqual(streams[50001]["out"], b"0123456789")

    def test_kcpdump_handles_client_ack_len1_and_multifrag_and_ihl_options(self):
        # Client ACK (0x56) with ln=1 and 0 payload bytes, followed by PUSH (0x51) in same datagram
        ack_ln1 = struct.pack("<IBBHIIII", 1, 0x56, 0, 128, 100, 0, 0, 1)
        ack2_ln1 = struct.pack("<IBBHIIII", 1, 0x52, 0, 128, 100, 0, 0, 1)
        frag0 = struct.pack("<IBBHIIII", 1, 0x51, 1, 128, 101, 0, 0, 4) + b"HELO"
        frag1 = struct.pack("<IBBHIIII", 1, 0x51, 0, 128, 102, 1, 0, 5) + b"WORLD"
        trunc = struct.pack("<IBBHIIII", 1, 0x51, 0, 128, 103, 2, 0, 999) + b"SHORT"
        pkts = [
            (T0, make_ipv4(17, "192.168.0.2", "192.0.2.1", make_udp(50000, 4502, ack_ln1 + ack2_ln1 + frag0))),
            (T0 + 10000, make_ipv4(17, "192.168.0.2", "192.0.2.1", make_udp(50000, 4502, frag1 + trunc), options=b"\x01\x01\x01\x01")),
        ]
        pkl = self.tmp / "kcp.pkl"
        pkl.write_bytes(pickle.dumps(pkts))
        r = self.run_tool("kcpdump.py", pkl, "192.0.2.1", "4502", "10")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("C>S: 2 push segments (sn gaps 0), 1 messages", r.stdout)
        self.assertIn(b"HELOWORLD".hex(), r.stdout)

    def test_pktflows_ignores_truncated_tcp_and_reads_ihl_options(self):
        pkts = [
            (T0, make_ipv4(6, "192.168.0.2", "192.0.2.1", b"\x00\x50\x01\xbb")),
            (T0 + 10000, make_ipv4(17, "192.168.0.2", "192.0.2.1", make_udp(50000, 4502, b"ABCD"), options=b"\x01\x01\x01\x01")),
        ]
        pkl = self.tmp / "flows.pkl"
        pkl.write_bytes(pickle.dumps(pkts))
        r = self.run_tool("pktflows.py", pkl)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("udp 192.0.2.1:4502", r.stdout)
        self.assertIn("out     1 pk        4 B", r.stdout)

    def test_etlpkt_ignores_truncated_tcp_and_extracts_valid_udp(self):
        short_tcp = make_ipv4(6, "192.168.0.2", "192.0.2.1", b"\x00\x50\x01\xbb")
        valid_udp = make_ipv4(17, "192.168.0.2", "192.0.2.1", make_udp(50000, 4502, b"TEST"))
        etl = self.tmp / "synth.etl"
        etl.write_bytes(b"\x00" * 32 + short_tcp + b"\x00" * 16 + valid_udp)
        r = self.run_tool("etlpkt.py", etl, "192.0.2.1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("1 unique packets with 192.0.2.1", r.stdout)
        self.assertIn(b"TEST".hex(), r.stdout)

    def test_udpdump_supports_ipv4_options(self):
        pkts = [
            (T0, make_ipv4(17, "192.168.0.2", "192.0.2.1", make_udp(50000, 4502, b"OPT4"), options=b"\x01\x01\x01\x01")),
            (T0 + 10000, make_ipv4(17, "192.168.0.2", "192.0.2.1", b"\x00\x01")),  # truncated UDP
        ]
        pkl = self.tmp / "udp.pkl"
        pkl.write_bytes(pickle.dumps(pkts))
        r = self.run_tool("udpdump.py", pkl, "192.0.2.1", "4502", "10")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("out 50000     4 " + b"OPT4".hex(), r.stdout)

    def test_recording_decodes_synthetic_frame(self):
        rec = self.tmp / "rec"
        rec.mkdir()
        (rec / "0001_s2c.bin").write_bytes(struct.pack("<IH", 2, 14))
        (rec / "index.json").write_text(json.dumps({"frames": [{"file": "0001_s2c.bin", "t_ms": 1000}]}), encoding="utf-8")
        r = self.run_tool("recording.py", rec)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("set_space_data {}", r.stdout)


if __name__ == "__main__":
    unittest.main()
