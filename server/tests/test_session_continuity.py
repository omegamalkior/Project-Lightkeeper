"""Offline session-continuity, keepalive, reconnect, and transport-resilience checks. -G"""
import asyncio
from pathlib import Path
import struct
import sys
import time
import unittest
from unittest.mock import patch

SERVER = Path(__file__).resolve().parents[1]
if str(SERVER) not in sys.path:
    sys.path.insert(0, str(SERVER))

import gate  # noqa: E402


PREFIX = bytes([192, 0, 2, 1, 0x11, 0x96])  # RFC 5737 TEST-NET-1 192.0.2.1:4502
ADDR = ("127.0.0.1", 55555)


class FakeTransport:
    def __init__(self, *, fail_on=None):
        self.sent = []
        self.closing = False
        self.fail_on = fail_on

    def is_closing(self):
        return self.closing

    def sendto(self, data, addr):
        if self.fail_on and self.fail_on(data, addr):
            raise OSError("simulated UDP sendto failure")
        self.sent.append((data, addr))


def make_hs(step_bytes):
    return struct.pack("<I", gate.CONV_H) + step_bytes + bytes(24)


def make_kcp_push(sn, payload, ts=1, una=0, frg=0):
    return (
        struct.pack("<I", gate.CONV_C)
        + struct.pack("<BBHIIII", gate.PUSH, frg, 128, ts, sn, una, len(payload))
        + payload
    )


class SessionContinuityTests(unittest.TestCase):
    def setUp(self):
        self.logs = []
        self.enterContext(patch.object(gate, "LOGF", side_effect=self.logs.append))

    def test_initial_ff00_retransmit_preserves_session_and_cookie(self):
        proto = gate.GateUdp()
        proto.transport = FakeTransport()
        proto.datagram_received(PREFIX + make_hs(b"\xff\x00"), ADDR)
        first = proto.sessions[(ADDR, PREFIX)]
        first_cookie = first.cookie

        # Retransmitted ff00 before handshake completion must keep the same session/cookie.
        proto.datagram_received(PREFIX + make_hs(b"\xff\x00"), ADDR)
        self.assertIs(proto.sessions[(ADDR, PREFIX)], first)
        self.assertEqual(first.cookie, first_cookie)
        self.assertFalse(first.closed)

    def test_same_port_reconnect_resets_stale_session_and_accepts_sn0(self):
        proto = gate.GateUdp()
        proto.transport = FakeTransport()
        proto.datagram_received(PREFIX + make_hs(b"\xff\x00"), ADDR)
        proto.datagram_received(PREFIX + make_hs(b"\x00\x01"), ADDR)
        proto.datagram_received(PREFIX + make_hs(b"\x00\x03"), ADDR)
        first = proto.sessions[(ADDR, PREFIX)]
        self.assertTrue(first.handshake_done)

        seed_rpc = struct.pack("<IH", 2, 0)  # IGateService.seed_request
        proto.datagram_received(PREFIX + make_kcp_push(0, seed_rpc), ADDR)
        self.assertEqual(first.rcv_nxt, 1)
        self.assertIsNotNone(first.seed)

        # Client reconnects from the exact same (addr, prefix) within 120 s.
        proto.datagram_received(PREFIX + make_hs(b"\xff\x00"), ADDR)
        second = proto.sessions[(ADDR, PREFIX)]
        self.assertIsNot(second, first)
        self.assertTrue(first.closed)
        self.assertFalse(second.closed)
        self.assertEqual(second.rcv_nxt, 0)
        self.assertIsNone(second.seed)

        # New handshake + unencrypted sn=0 seed_request must succeed cleanly.
        proto.datagram_received(PREFIX + make_hs(b"\x00\x01"), ADDR)
        proto.datagram_received(PREFIX + make_hs(b"\x00\x03"), ADDR)
        proto.datagram_received(PREFIX + make_kcp_push(0, seed_rpc), ADDR)
        self.assertEqual(second.rcv_nxt, 1)
        self.assertIsNotNone(second.seed)

    def test_closed_session_blocks_late_timers_and_keepalives(self):
        proto = gate.GateUdp()
        transport = FakeTransport()
        proto.transport = transport
        s = gate.GateSession(proto, ADDR, PREFIX)
        s.rcv_nxt = 5
        s.last_tx = time.monotonic() - 10.0
        s.close()

        sent_before = len(transport.sent)
        s.keepalive()
        s.call("ping", b"")
        s.flush()
        s.send_raw(b"ghost")
        self.assertEqual(len(transport.sent), sent_before)

    def test_keepalive_and_step0000_probe_and_client_ping_continuity(self):
        proto = gate.GateUdp()
        transport = FakeTransport()
        proto.transport = transport
        s = gate.GateSession(proto, ADDR, PREFIX)
        s.rcv_nxt = 3
        s.last_tx = time.monotonic() - (gate.KEEPALIVE + 1.0)

        # Keepalive repeats ACK for rcv_nxt - 1.
        s.keepalive()
        self.assertEqual(len(transport.sent), 1)
        payload = transport.sent[0][0][6:]
        cmd, _, _, _, sn, una, ln = struct.unpack_from("<BBHIIII", payload, 4)
        self.assertEqual((cmd, sn, una, ln), (gate.ACK, 2, 3, 0))

        # Step-0000 control probe echoed with bit 2 set in conv byte 0.
        transport.sent.clear()
        probe = bytes([0x1B, 0x1F, 0x87, 0xA8, 0x00, 0x00]) + b"\x11" * 24
        s.datagram(probe)
        self.assertEqual(len(transport.sent), 1)
        echoed = transport.sent[0][0][6:]
        self.assertEqual(echoed[0], 0x1B | 0x04)
        self.assertEqual(echoed[1:], probe[1:])

        # ClientPing echoes PlayerSystem.ClientPong for known entity and ignores unknown entity.
        eid = b"known_entity_id!"
        s.guids[eid] = 12345
        calls = []
        s.entity_call = lambda name, *args, eid=None: calls.append((name, args, eid))
        s.cs_System__ClientPing(eid, 999)
        s.cs_System__ClientPing(b"unknown_entity!!", 1000)
        self.assertEqual(calls, [("PlayerSystem.ClientPong", (999,), eid)])

    def test_ticker_survives_sendto_error_and_cancels_on_connection_lost(self):
        async def run():
            proto = gate.GateUdp()
            bad_addr = ("127.0.0.1", 55556)
            good_addr = ("127.0.0.1", 55557)
            transport = FakeTransport(fail_on=lambda d, a: a == bad_addr)
            proto.connection_made(transport)

            bad_s = gate.GateSession(proto, bad_addr, PREFIX)
            bad_s.rcv_nxt = 1
            bad_s.last_tx = time.monotonic() - 10.0
            proto.sessions[(bad_addr, PREFIX)] = bad_s

            good_s = gate.GateSession(proto, good_addr, PREFIX)
            good_s.rcv_nxt = 1
            good_s.last_tx = time.monotonic() - 10.0
            proto.sessions[(good_addr, PREFIX)] = good_s

            await asyncio.sleep(0.18)
            self.assertFalse(proto._ticker.done(), "ticker died on one session's sendto error")
            self.assertTrue(any(a == good_addr for _, a in transport.sent))

            # Idle session (>120 s) is closed and dropped.
            good_s.last_seen = time.monotonic() - 125.0
            await asyncio.sleep(0.15)
            self.assertNotIn((good_addr, PREFIX), proto.sessions)
            self.assertTrue(good_s.closed)

            # connection_lost cancels the ticker and closes remaining sessions.
            ticker = proto._ticker
            proto.connection_lost(None)
            await asyncio.sleep(0)
            self.assertTrue(ticker.cancelled())
            self.assertTrue(bad_s.closed)
            self.assertEqual(proto.sessions, {})

        asyncio.run(run())

    def test_empty_rc4_key_and_missing_login_key_do_not_crash(self):
        proto = gate.GateUdp()
        proto.transport = FakeTransport()
        s = gate.GateSession(proto, ADDR, PREFIX)

        class EmptyKey:
            def decrypt(self, blob):
                return "pkcs1", gate.pb_field(2, b"") + gate.pb_field(3, 42)

        with patch.object(gate, "LOGIN_KEY", None):
            s.on_session_key({1: [b"blob"]})
            self.assertIsNone(s.rx)

        with patch.object(gate, "LOGIN_KEY", EmptyKey()):
            s.on_session_key({1: [b"blob"]})
            self.assertIsNone(s.rx)
            self.assertIsNone(s.tx)

    def test_game_message_rejects_truncated_and_zero_length_inner_frames(self):
        proto = gate.GateUdp()
        proto.transport = FakeTransport()
        s = gate.GateSession(proto, ADDR, PREFIX)
        pings = []
        s.on_game_ping = lambda f: pings.append(f)

        # Truncated frame (declares len=100 with only 2 payload bytes)
        s.game_message(struct.pack("<IH", 100, 26) + b"\x0a\x7f")
        # Bogus len=0 and len=1 frames
        s.game_message(struct.pack("<IH", 0, 26))
        s.game_message(struct.pack("<IH", 1, 26))
        self.assertEqual(pings, [])

        # Valid ping frame still dispatches normally.
        ping_body = gate.pb_field(1, b"c") + gate.pb_field(2, b"e") + gate.pb_field(3, 7)
        s.game_message(struct.pack("<IH", 2 + len(ping_body), 26) + ping_body)
        self.assertEqual(len(pings), 1)
        self.assertEqual(pings[0][3], [7])

    def test_flush_splits_large_ack_bursts_within_1200_bytes(self):
        proto = gate.GateUdp()
        transport = FakeTransport()
        proto.transport = transport
        s = gate.GateSession(proto, ADDR, PREFIX)
        s.pending_acks = [(i, i) for i in range(80)]
        s.flush()
        self.assertGreaterEqual(len(transport.sent), 2)
        total_bytes = sum(len(d) - 6 for d, _ in transport.sent)
        self.assertEqual(total_bytes, 80 * 24)
        for data, _ in transport.sent:
            self.assertLessEqual(len(data) - 6, 1200)


if __name__ == "__main__":
    unittest.main()
