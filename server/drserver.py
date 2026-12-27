"""Destiny Rising server emulator (M5), stage 1: observe.

Listens on 127.0.0.1 only. drloader (started with --server PORT) sends every TCP connection the
game makes to a named host here, preceded by one line "DRLOADER <host> <port>\n".

For now the emulator records what arrives:
  - TLS: SNI and ALPN from the ClientHello (the handshake is not answered yet)
  - plain HTTP: the request line, headers and body, answered with 404
The log (runtime/server.log) may contain session data from the game: keep it private.

Run: tools\\venv\\Scripts\\python.exe -I server\\drserver.py [--port 47000] [--log runtime\\server.log] [--events FILE]
"""
import argparse
import asyncio
from contextlib import asynccontextmanager
import datetime
import os
from pathlib import Path
import shutil
import ssl
import struct
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -I leaves the script folder out
import gate  # noqa: E402
import newcomers  # noqa: E402
import social  # noqa: E402

LOG = None
EVENTS = None  # optional local calendar, owned by event_display()
PKI = None  # set in main()


def log(msg):
    line = f"{datetime.datetime.now():%H:%M:%S.%f}"[:-3] + " " + msg
    print(line, flush=True)
    if LOG:
        LOG.write(line + "\n")
        LOG.flush()


# ---- local PKI: our own CA, and one leaf certificate per host name the game asks for ----
class Pki:
    def __init__(self, folder):
        self.dir = folder
        os.makedirs(folder, exist_ok=True)
        self.openssl = shutil.which("openssl") or r"C:\Program Files\Git\usr\bin\openssl.exe"
        self.ca_key = os.path.join(folder, "ca.key")
        self.ca_crt = os.path.join(folder, "ca.crt")
        if not os.path.exists(self.ca_crt):
            self.run("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", self.ca_key, "-out", self.ca_crt,
                     "-days", "3650", "-subj", "/CN=drloader local server emulator CA",
                     "-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=critical,keyCertSign,cRLSign")
            log(f"PKI: created CA {self.ca_crt}")
        self.contexts = {}

    def run(self, *args):
        subprocess.run([self.openssl, *args], check=True, capture_output=True)

    def context_for(self, host):
        host = (host or "localhost").lower()
        if host in self.contexts:
            return self.contexts[host]
        safe = "".join(c if c.isalnum() or c in ".-" else "_" for c in host)
        key, csr, crt, ext = (os.path.join(self.dir, safe + x) for x in (".key", ".csr", ".crt", ".ext"))
        if not os.path.exists(crt):
            with open(ext, "w") as f:
                f.write(f"subjectAltName=DNS:{host}\nbasicConstraints=CA:FALSE\nextendedKeyUsage=serverAuth\n")
            self.run("req", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", csr, "-subj", f"/CN={host}")
            self.run("x509", "-req", "-in", csr, "-CA", self.ca_crt, "-CAkey", self.ca_key, "-CAcreateserial",
                     "-out", crt, "-days", "825", "-extfile", ext)
            log(f"PKI: issued certificate for {host}")
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(crt, key)
        self.contexts[host] = ctx
        return ctx


class TlsStream:
    """Server side TLS over an asyncio stream whose first bytes (the ClientHello) were already read."""

    def __init__(self, reader, writer, first, ctx):
        self.r, self.w = reader, writer
        self.inc, self.out = ssl.MemoryBIO(), ssl.MemoryBIO()
        self.inc.write(first)
        self.obj = ctx.wrap_bio(self.inc, self.out, server_side=True)

    async def _flush(self):
        data = self.out.read()
        if data:
            self.w.write(data)
            await self.w.drain()

    async def _fill(self):
        chunk = await asyncio.wait_for(self.r.read(65536), 15)
        if not chunk:
            raise ConnectionError("peer closed")
        self.inc.write(chunk)

    async def handshake(self):
        while True:
            try:
                self.obj.do_handshake()
                await self._flush()
                return
            except ssl.SSLWantReadError:
                await self._flush()
                await self._fill()

    async def read(self, n=65536):
        while True:
            try:
                return self.obj.read(n)
            except ssl.SSLWantReadError:
                await self._flush()
                try:
                    await self._fill()
                except ConnectionError:
                    return b""
            except ssl.SSLZeroReturnError:
                return b""

    async def write(self, data):
        self.obj.write(data)
        await self._flush()

    async def drain(self):
        await self._flush()


def parse_client_hello(data):
    """SNI and ALPN of a TLS ClientHello record, or None if incomplete."""
    if len(data) < 5 or data[0] != 0x16:
        return None
    rec_len = struct.unpack(">H", data[3:5])[0]
    if len(data) < 5 + rec_len:
        return None
    hs = data[5:5 + rec_len]
    if len(hs) < 4:
        return {"error": "truncated handshake"}
    if hs[0] != 1:
        return {"error": f"handshake type {hs[0]}"}
    p = 4 + 2 + 32  # header, version, random
    if p >= len(hs):
        return {"error": "truncated client hello"}
    p += 1 + hs[p]  # session id
    if p + 2 > len(hs):
        return {"error": "truncated cipher suites"}
    p += 2 + struct.unpack(">H", hs[p:p + 2])[0]  # cipher suites
    if p >= len(hs):
        return {"error": "truncated compression"}
    p += 1 + hs[p]  # compression
    info = {"version": hs[4:6].hex(), "sni": None, "alpn": []}
    if p + 2 > len(hs):
        return info
    ext_len = struct.unpack(">H", hs[p:p + 2])[0]
    p += 2
    end = min(p + ext_len, len(hs))
    while p + 4 <= end:
        et, el = struct.unpack(">HH", hs[p:p + 4])
        if p + 4 + el > end:
            break
        body = hs[p + 4:p + 4 + el]
        if et == 0 and len(body) > 5:  # server_name
            n = struct.unpack(">H", body[3:5])[0]
            if 5 + n <= len(body):
                info["sni"] = body[5:5 + n].decode("ascii", "replace")
        elif et == 16 and len(body) > 2:  # ALPN
            q = 2
            while q < len(body):
                n = body[q]
                if q + 1 + n > len(body):
                    break
                info["alpn"].append(body[q + 1:q + 1 + n].decode("ascii", "replace"))
                q += 1 + n
        p += 4 + el
    return info


async def read_http(reader, first):
    data = first
    while b"\r\n\r\n" not in data:
        chunk = await asyncio.wait_for(reader.read(65536), 15)
        if not chunk:
            break
        data += chunk
    head, _, body = data.partition(b"\r\n\r\n")
    lines = head.decode("latin-1").split("\r\n")
    headers = {}
    for l in lines[1:]:
        k, _, v = l.partition(":")
        headers[k.strip().lower()] = v.strip()
    raw_len = headers.get("content-length", "0") or "0"
    try:
        want = int(raw_len)
    except ValueError:
        raise ValueError(f"invalid content-length: {raw_len!r}")
    if want < 0 or want > (16 << 20):
        raise ValueError(f"content-length out of range: {want}")
    while len(body) < want:
        chunk = await asyncio.wait_for(reader.read(65536), 10)
        if not chunk:
            break
        body += chunk
    return lines[0], headers, body


import hashlib
import json
import time


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Where the game's patch CDN content comes from: an override folder first, then the user's own dump.
CONTENT_DIR = os.path.join(ROOT, "runtime", "server_content")
DUMP_PATCH_DIR = os.path.join(ROOT, "dump", "data", "com.netease.g108na", "files", "LocalData", "Patch")


def _safe_rel(path):
    """Split a URL path into safe relative segments, or return None on any traversal/escape."""
    if not path or "\\" in path or ":" in path or "\x00" in path:
        return None
    segs = [seg for seg in path.split("/") if seg]
    if not segs or any(not seg.strip(" .") for seg in segs):
        return None
    return segs


def _confined_file(root, *segs):
    """Return joined file path under root if it exists and stays strictly within root."""
    f = os.path.join(root, *segs)
    if not os.path.isfile(f):
        return None
    base = os.path.abspath(root)
    cand = os.path.abspath(f)
    try:
        if os.path.commonpath([base, cand]) != base or cand == base:
            return None
    except ValueError:
        return None
    return f


def cdn_file(host, path):
    """Local file for a CDN URL, or None. runtime/server_content/<host>/<path> wins; otherwise
    g108na.update.easebar.com/pl/Global_<name> is the copy the game saved as LocalData/Patch/<name>."""
    if (not isinstance(host, str) or not isinstance(path, str)
            or not host.strip(" .") or "/" in host or "\\" in host or ":" in host or "\x00" in host):
        return None
    host_l = host.lower()
    if host_l == "drloader.local":
        return None
    segs = _safe_rel(path.lstrip("/"))
    if segs is not None:
        f = _confined_file(CONTENT_DIR, host_l, *segs)
        if f is not None:
            return f
    if (host_l.endswith(".update.easebar.com") and len(host_l) > len(".update.easebar.com")
            and not host_l.startswith(".") and path.startswith("/pl/Global_")):
        suffix = path[len("/pl/Global_"):]
        if suffix and not suffix.startswith("/"):
            segs = _safe_rel(suffix)
            if segs is not None:
                return _confined_file(DUMP_PATCH_DIR, *segs)
    return None


# The list of game servers (/viper.txt, asked for on the title screen and again when it is tapped). One
# server per line, nine fields with a space between them: region, two status numbers, name, host number,
# branch, addresses (ip:first port:ports:step:zone), area, main host number. Without it the client says
# "Failed to acquire server info", 10050, and goes on with the list it saved the last time.
# drloader takes every address to this emulator.
SERVER_LIST = "\n".join((
    "US 1 0 NA 6001 local 34.86.93.193:4500:8:1:11 America 6001",
    "US 1 0 EMEA 6002 local 35.246.129.54:4500:8:1:31 Europe 6002",
    "US 1 0 APAC 6003 local 34.87.13.119:4500:8:1:43 Europe 6002",
    "US 1 0 LATAM 6004 local 34.176.159.85:4500:8:1:51 America 6001",
)).encode()


def route(host, method, path, headers, body):
    """(status, content_type, body) for a request, or None for 404. Grows as we learn the protocol."""
    p = path.split("?", 1)[0]
    f = cdn_file(host, p) if method == "GET" else None
    if f and method == "GET":
        with open(f, "rb") as fh:
            return 200, "application/octet-stream", fh.read()
    if method == "GET" and p == "/viper.txt":
        # Fork guard: only the CDN host that the client asks (a real *.update.easebar.com name, any case, with or
        # without the final dot) gets the list. runtime/server_content/<host>/viper.txt wins above.
        host_norm = (host[:-1] if host and host.endswith(".") else (host or "")).lower()
        if (host_norm.endswith(".update.easebar.com")
                and len(host_norm) > len(".update.easebar.com")
                and all(host_norm.split("."))):
            return 200, "text/plain", SERVER_LIST
    if p.endswith("/sdk/server_time"):
        stamp = time.time()
        if EVENTS is not None:
            try:
                EVENTS.tick("client", stamp)
            except RuntimeError:
                pass
        now = int(stamp)
        return 200, "application/json", json.dumps({"code": 0, "time": now, "server_time": now, "timestamp": now,
                                                    "data": {"time": now}}).encode()
    host_l = host.lower() if isinstance(host, str) else ""
    if EVENTS is not None and host_l == "drloader.local" and method == "GET" and p == "/offline-events":
        try:
            ok = EVENTS.tick("query")
        except RuntimeError:
            ok = False
        if not ok:
            return 503, "application/json", b'{"error":"calendar unavailable"}'
        return 200, "application/json", json.dumps(list(EVENTS.previous.values())).encode()
    if host_l == "drloader.local" and p == "/gate-login-key":
        # drloader's own request (loader/src/gate_key.c): the public half of the emulator's gate
        # login key, which the client then uses instead of the official one.
        if gate.LOGIN_KEY is None:
            return 503, "text/plain", b"gate login key not initialized\n"
        return 200, "application/x-pem-file", gate.LOGIN_KEY.pem
    if "/xyq_service/xyq-" in p:
        _, service, uri = p.rsplit("/", 2)
        return 200, "application/json", social.web(service, "/" + uri, json.loads(body or b"{}"))
    if "/login-server/auth" in p:
        # Login server ("xyq_service"). LoginManager.OnXyqServerLogined reads "sauth", "token" and
        # "pos" (position in the entry queue: 0 = go straight to the game server). The token is our
        # own; the game server emulator is the only one that will ever see it.
        token = hashlib.sha256(f"local-session-{time.time_ns()}".encode()).hexdigest()
        return 200, "application/json", (
            f'{{"code": 0, "pos": 0, "token": "{token}", "sauth": "local"}}'
        ).encode("ascii")
    return None


async def handle(reader, writer):
    peer = writer.get_extra_info("peername")
    try:
        pre = await asyncio.wait_for(reader.readline(), 5)
        parts = pre.decode("ascii", "replace").split()
        if len(parts) != 3 or parts[0] != "DRLOADER":
            log(f"{peer}: connection without the drloader preamble: {pre[:60]!r}")
            return
        host, port = parts[1], int(parts[2])
        if host == social.HOST:
            await social.serve(reader, writer)
            return
        if is_gate(host, port):
            await gate_session(host, port, reader, writer)
            return
        first = await asyncio.wait_for(reader.read(65536), 10)
        if not first:
            log(f"[{host}:{port}] closed without data")
            return
        if first[0] == 0x16:
            data = first
            info = None
            for _ in range(20):
                info = parse_client_hello(data)
                if info is not None:
                    break
                data += await asyncio.wait_for(reader.read(65536), 5)
            log(f"[{host}:{port}] TLS ClientHello: {info}")
            sni = (info or {}).get("sni") or host
            tls = TlsStream(reader, writer, data, PKI.context_for(sni))
            try:
                await tls.handshake()
            except (ssl.SSLError, ConnectionError, asyncio.TimeoutError) as e:
                log(f"[{host}:{port}] TLS handshake failed: {type(e).__name__}: {e}")
                return
            log(f"[{host}:{port}] TLS established ({tls.obj.version()}, {tls.obj.cipher()[0]})")
            stream, scheme = tls, "https"
            first = await stream.read()
            if not first:
                log(f"[{host}:{port}] closed after the handshake")
                return
        else:
            stream, scheme = writer, "http"
        rd = stream if scheme == "https" else reader
        req, headers, body = await read_http(rd, first)
        log(f"[{host}:{port}] {scheme.upper()} {req}")
        for k, v in headers.items():
            log(f"    {k}: {v}")
        if body:
            log(f"    body ({len(body)} bytes): {body[:2000]!r}")
        method, path = (req.split(" ") + ["", ""])[:2]
        r = route(host, method, path, headers, body)
        if r is None:
            r = (404, "text/plain", b"not implemented by the drloader server emulator\n")
            log(f"    -> 404 (unknown endpoint)")
        else:
            log(f"    -> {r[0]} {r[2][:300]!r}")
        status, ctype, payload = r
        reason = {200: "OK", 404: "Not Found", 503: "Service Unavailable"}.get(status, "OK")
        resp = (f"HTTP/1.1 {status} {reason}\r\nContent-Type: {ctype}\r\nContent-Length: {len(payload)}\r\n"
                f"Connection: close\r\n\r\n").encode() + payload
        stream.write(resp) if scheme == "http" else await stream.write(resp)
        await stream.drain()
    except Exception as e:  # keep serving other connections
        log(f"{peer}: error {type(e).__name__}: {e}")
    finally:
        writer.close()


# Game servers ("gates") come from the client's own server list as literal IPs with a few ports
# (seen: 4502, 4504, 4505, 4506; UDP/KCP first, then TCP). The protocol is NetEase's own
# (asiocore / AsioGateClientMgr) and the server speaks first; for now the emulator records the
# session.
def is_gate(host, port):
    if not isinstance(host, str):
        return False
    parts = host.split(".")
    return len(parts) == 4 and all(p.isascii() and p.isdigit() and 0 <= int(p) <= 255 for p in parts)


async def gate_session(host, port, reader, writer):
    log(f"[{host}:{port}] GATE connection opened")
    total = 0
    try:
        while total < 1 << 20:
            data = await asyncio.wait_for(reader.read(65536), 60)
            if not data:
                log(f"[{host}:{port}] GATE closed by the client after {total} bytes")
                return
            log(f"[{host}:{port}] GATE <- {len(data)} bytes: {data[:256].hex()}")
            total += len(data)
    except asyncio.TimeoutError:
        log(f"[{host}:{port}] GATE: client silent for 60 s after {total} bytes (it waits for the server)")


@asynccontextmanager
async def event_display(calendar, directory):
    """Keep the optional display independent of other server tasks."""
    global EVENTS
    if calendar is None:
        yield
        return
    from event_schedule import EventBoard
    # All users on this loop share the same clock, caption and log hook.
    # Acquire and release without awaiting so either scope can finish first.
    source = (Path(calendar).resolve(), Path(directory).resolve())
    board = EVENTS
    if board is None:
        board = EventBoard(*source, gate.LOGF, gate.rpc_index,
                           log_arg=getattr(gate, "LOG_ARG", 80))
        board.display_source = source
        board.display_users = 0
        board.display_hook = board.gate_log
        EVENTS = board
        gate.LOGF = board.display_hook
    elif getattr(board, "display_source", None) != source:
        raise RuntimeError("a different event display is already running")
    board.display_users += 1
    try:
        if board.display_users == 1:
            board.tick("startup")
        yield
    finally:
        board.display_users -= 1
        if not board.display_users:
            if gate.LOGF is board.display_hook:
                gate.LOGF = board.log
            board.display_hook = None
            EVENTS = None
            board.close()


async def main():
    global LOG
    ap = argparse.ArgumentParser()
    ap.add_argument("--events", type=Path, help="opt in to a local JSON calendar")
    ap.add_argument("--port", type=int, default=47000)
    ap.add_argument("--log", default="runtime/server.log")
    a = ap.parse_args()
    global PKI
    log_dir = Path(a.log).resolve().parent
    log_dir.mkdir(parents=True, exist_ok=True)
    directory = log_dir if a.events is not None else None
    LOG = open(a.log, "a", encoding="utf-8")
    PKI = Pki(os.path.join(os.path.dirname(os.path.abspath(a.log)), "server_pki"))
    # The game's OpenSSL reads the default CA file /usr/local/ssl/cert.pem, which drloader maps to
    # runtime/rootfs. Putting our CA there makes the client trust this emulator; nothing else changes.
    trust = os.path.join(os.path.dirname(os.path.abspath(a.log)), "rootfs", "usr", "local", "ssl", "cert.pem")
    os.makedirs(os.path.dirname(trust), exist_ok=True)
    shutil.copyfile(PKI.ca_crt, trust)
    log(f"=== drserver listening on 127.0.0.1:{a.port}; CA installed as {trust} ===")
    gate.LOGF = log
    gate.LOGIN_KEY = gate.LoginKey(PKI.dir, PKI.openssl)
    srv = await asyncio.start_server(handle, "127.0.0.1", a.port)
    loop = asyncio.get_running_loop()
    await loop.create_datagram_endpoint(gate.GateUdp, sock=gate.udp_socket("127.0.0.1", a.port))
    arrivals = loop.create_task(newcomers.bring(log))  # kept, or it could be gone before it has ended
    async with srv, event_display(a.events, directory):
        await asyncio.gather(srv.serve_forever(), arrivals)


if __name__ == "__main__":
    asyncio.run(main())
