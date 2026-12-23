"""Offline protocol and pre-login route stability tests for server/drserver.py (#61). -G"""
import asyncio
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch


SERVER = Path(__file__).resolve().parents[1]
with patch.object(sys, "path", [str(SERVER), *sys.path]):
    import drserver
    import gate


class PreloginProtocolHardeningTests(unittest.TestCase):
    def test_gate_login_key_handles_uninitialized_key_and_mixed_case_host(self):
        with patch.object(gate, "LOGIN_KEY", None):
            res = drserver.route("drloader.local", "GET", "/gate-login-key", {}, b"")
            self.assertEqual(res, (503, "text/plain", b"gate login key not initialized\n"))
        fake_key = SimpleNamespace(pem=b"-----BEGIN PUBLIC KEY-----\nOK\n-----END PUBLIC KEY-----\n")
        with patch.object(gate, "LOGIN_KEY", fake_key):
            res = drserver.route("DRLOADER.LOCAL", "GET", "/gate-login-key", {}, b"")
            self.assertEqual(res, (200, "application/x-pem-file", fake_key.pem))

    def test_events_without_running_loop_do_not_break_server_time_or_offline_events(self):
        class NoLoopEvents:
            previous = {}

            def tick(self, source, now=None):
                raise RuntimeError("no running event loop")

        with patch.object(drserver, "EVENTS", NoLoopEvents()), \
             patch.object(drserver.time, "time", return_value=1700000000.5):
            st, ct, body = drserver.route("sdk-os.mpsdk.easebar.com", "GET", "/v1/sdk/server_time", {}, b"")
            self.assertEqual((st, ct), (200, "application/json"))
            self.assertEqual(
                body,
                json.dumps({"code": 0, "time": 1700000000, "server_time": 1700000000,
                            "timestamp": 1700000000, "data": {"time": 1700000000}}).encode(),
            )
            ev = drserver.route("DRLOADER.LOCAL", "GET", "/offline-events", {}, b"")
            self.assertEqual(ev, (503, "application/json", b'{"error":"calendar unavailable"}'))

    def test_login_auth_json_format_matches_exact_schema(self):
        st, ct, body = drserver.route("g108na.login.easebar.com", "POST", "/login-server/auth", {}, b"{}")
        self.assertEqual((st, ct), (200, "application/json"))
        payload = json.loads(body)
        self.assertEqual(payload["code"], 0)
        self.assertEqual(payload["pos"], 0)
        self.assertEqual(payload["sauth"], "local")
        self.assertEqual(len(payload["token"]), 64)
        self.assertEqual(body, json.dumps(payload).encode("ascii"))

    def test_parse_client_hello_handles_truncated_and_malformed_records(self):
        for payload in (
            b"\x16\x03\x01\x00\x00",
            b"\x16\x03\x01\x00\x02\x01\x00",
            b"\x16\x03\x01\x00\x10" + b"\x01" + b"\x00" * 15,
            b"\x16\x03\x01\x00\x27" + b"\x01" + b"\x00" * 38,
            b"\x16\x03\x01\x00\x29" + b"\x01" + b"\x00" * 37 + b"\xff\x00\x00",
            b"\x16\x03\x01\x00\x30" + b"\x01" + b"\x00" * 41 + b"\x00\x04\x00\x00\x00\x20",
        ):
            with self.subTest(payload=payload.hex()):
                parsed = drserver.parse_client_hello(payload)
                self.assertIsInstance(parsed, dict)

    def test_is_gate_validates_strict_ascii_ipv4_octets(self):
        for ok in ("192.0.2.1", "127.0.0.1", "0.0.0.0", "255.255.255.255"):
            with self.subTest(host=ok):
                self.assertTrue(drserver.is_gate(ok, 4502))
        for bad in ("999.999.999.999", "1.2.3.256", "1.2.3", "1.2.3.4.5",
                    "1.2.3.\u00b2", "drloader.local", "", None):
            with self.subTest(host=bad):
                self.assertFalse(drserver.is_gate(bad, 4502))

    def test_read_http_rejects_malformed_content_length(self):
        class FakeReader:
            async def read(self, n):
                return b""

        async def run_bad(header_val):
            raw = f"POST /login-server/auth HTTP/1.1\r\nContent-Length: {header_val}\r\n\r\n".encode()
            await drserver.read_http(FakeReader(), raw)

        for val in ("abc", "-5", "999999999"):
            with self.subTest(content_length=val), self.assertRaises(ValueError):
                asyncio.run(run_bad(val))


if __name__ == "__main__":
    unittest.main()
