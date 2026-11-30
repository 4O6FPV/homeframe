"""A minimal Chrome DevTools Protocol client over a stdlib WebSocket (RFC 6455)."""
import base64
import json
import os
import socket
import struct
import sys
import threading
import traceback
import urllib.parse
import urllib.request


class CDPError(RuntimeError):
    pass


def pages(host, port, timeout=5):
    with urllib.request.urlopen(f"http://{host}:{port}/json", timeout=timeout) as r:
        return [p for p in json.load(r) if p.get("type") == "page"]


def pick(page_list, match=""):
    for p in page_list:
        if match in p.get("url", ""):
            return p
    raise CDPError(f"no page whose URL contains {match!r}; pages: {[p.get('url') for p in page_list]}")


class Conn:
    def __init__(self, ws_url, host=None, port=None, timeout=15):
        u = urllib.parse.urlparse(ws_url)
        host, port = host or u.hostname, port or u.port or 80   # a tunnel: connect locally, keep the path
        path = u.path + (f"?{u.query}" if u.query else "")
        self.sock = socket.create_connection((host, port), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
                           f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise CDPError("websocket handshake: connection closed")
            buf += chunk
        head, rest = buf.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise CDPError(f"websocket handshake failed: {head[:200]!r}")
        self._buf = bytearray(rest)
        self._id = 0
        self._wlock = threading.Lock()
        self._pending = {}
        self._handlers = {}
        self.closed = False
        self.sock.settimeout(None)
        self._t = threading.Thread(target=self._loop, daemon=True)
        self._t.start()

    # -- framing
    def _read(self, n):
        while len(self._buf) < n:
            chunk = self.sock.recv(1 << 16)
            if not chunk:
                raise EOFError
            self._buf += chunk
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out

    def _read_msg(self):
        parts = []
        while True:
            b0, b1 = self._read(2)
            op, ln = b0 & 0x0F, b1 & 0x7F
            if ln == 126:
                ln = struct.unpack(">H", self._read(2))[0]
            elif ln == 127:
                ln = struct.unpack(">Q", self._read(8))[0]
            mask = self._read(4) if b1 & 0x80 else None
            data = self._read(ln)
            if mask:
                data = bytes(c ^ mask[i % 4] for i, c in enumerate(data))
            if op == 0x8:
                raise EOFError
            if op == 0x9:
                self._send_frame(0xA, data)
                continue
            if op == 0xA:
                continue
            parts.append(data)
            if b0 & 0x80:
                return b"".join(parts)

    def _send_frame(self, op, data):
        mask = os.urandom(4)
        n = len(data)
        if n < 126:
            hdr = struct.pack(">BB", 0x80 | op, 0x80 | n)
        elif n < 1 << 16:
            hdr = struct.pack(">BBH", 0x80 | op, 0x80 | 126, n)
        else:
            hdr = struct.pack(">BBQ", 0x80 | op, 0x80 | 127, n)
        m = (mask * (n // 4 + 1))[:n]
        body = (int.from_bytes(data, "big") ^ int.from_bytes(m, "big")).to_bytes(n, "big") if n else b""
        with self._wlock:
            self.sock.sendall(hdr + mask + body)

    def _loop(self):
        try:
            while True:
                msg = json.loads(self._read_msg())
                if "id" in msg:
                    slot = self._pending.pop(msg["id"], None)
                    if slot:
                        slot[1].append(msg)
                        slot[0].set()
                else:
                    h = self._handlers.get(msg.get("method"))
                    if h:
                        try:
                            h(msg.get("params") or {})
                        except Exception:
                            traceback.print_exc(file=sys.stderr)
        except (EOFError, OSError, ValueError):
            pass
        finally:
            self.closed = True
            for ev, _ in list(self._pending.values()):
                ev.set()

    # -- API
    def on(self, method, fn):
        self._handlers[method] = fn

    def send(self, method, params=None):
        """Fire and forget (safe from inside an event handler)."""
        with self._wlock:
            self._id += 1
            i = self._id
        self._send_frame(0x1, json.dumps({"id": i, "method": method, "params": params or {}}).encode())
        return i

    def call(self, method, params=None, timeout=30):
        ev, box = threading.Event(), []
        with self._wlock:
            self._id += 1
            i = self._id
            self._pending[i] = (ev, box)
        self._send_frame(0x1, json.dumps({"id": i, "method": method, "params": params or {}}).encode())
        if not ev.wait(timeout) or not box:
            self._pending.pop(i, None)
            raise CDPError(f"{method}: no reply ({'closed' if self.closed else 'timeout'})")
        if "error" in box[0]:
            raise CDPError(f"{method}: {box[0]['error'].get('message')}")
        return box[0].get("result", {})

    def evaluate(self, expr, timeout=30):
        r = self.call("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True}, timeout)
        if r.get("exceptionDetails"):
            raise CDPError(f"evaluate: {r['exceptionDetails'].get('text')} "
                           f"{(r['exceptionDetails'].get('exception') or {}).get('description', '')[:200]}")
        return (r.get("result") or {}).get("value")

    def close(self):
        try:
            self._send_frame(0x8, b"")
            self.sock.close()
        except OSError:
            pass
