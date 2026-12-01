"""A stand-in for a sign-in proxy (Authelia behind Nginx Proxy Manager) and for
the network between a phone and it, for tools/uiqa/crawl/webkit_phone.py.

    gate = AuthGate(upstream=("127.0.0.1", 8080)).start()
    gate.url            # http://127.0.0.1:<port>: the app, through the "proxy"
    gate.auth_url       # http://127.0.0.1:<port>: the "Authelia" sign-in page

What it does, the way the real pair does it:

- Every request, the WebSocket upgrade included, needs the proxy's own cookie
  (`wk_proxy_session`). Without a live one the answer is a 302 to the sign-in
  origin with `?rd=<the address asked for>`, as NPM's `auth_request` + Authelia
  answer (a 302 on the upgrade too, so the socket never opens).
- The sign-in page (another origin: another port) has one button. Pressing it
  sets the cookie (cookies ignore the port, so the app's origin gets it) and
  sends the browser back to `rd`.
- `lapse()` ends every proxy session: the next request goes to sign in.
- `down()` / `up()`: the network. Down drops every open connection and resets
  new ones (a phone that lost its link); up lets them through again.
- `throttle(rtt_ms, kbps)`: a slow link (cellular), as latency on each
  request and a byte rate on every response. WebKit has no network
  emulation of its own in Playwright; this is it.
- `log`: every request through it, with the bytes sent back.

Plain asyncio on a thread, no dependencies: it runs in the Playwright image.
One request per connection (the upstream is asked with `Connection: close`),
so every request is judged; a WebSocket is piped both ways once allowed.
"""
from __future__ import annotations

import asyncio
import html
import secrets
import threading
import time
from urllib.parse import parse_qs, quote, urlsplit

COOKIE = "wk_proxy_session"


class AuthGate:
    def __init__(self, upstream: tuple[str, int], host: str = "127.0.0.1"):
        self.upstream = upstream
        self.host = host
        self.sessions: set[str] = set()
        self.require_auth = True
        self.is_down = False
        self.rtt_ms = 0
        self.kbps = 0
        self.log: list[dict] = []
        self.port = self.auth_port = 0
        self._writers: set[asyncio.StreamWriter] = set()
        self._stall_gen = 0
        self._loop: asyncio.AbstractEventLoop | None = None

    # -- control (any thread) -------------------------------------------------
    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}"

    @property
    def auth_url(self) -> str:
        return f"http://{self.host}:{self.auth_port}"

    def lapse(self) -> None:
        self.sessions.clear()

    def new_session(self) -> str:
        sid = secrets.token_hex(12)
        self.sessions.add(sid)
        return sid

    def down(self) -> None:
        self.is_down = True
        if self._loop:
            self._loop.call_soon_threadsafe(self._drop_all)

    def up(self) -> None:
        self.is_down = False

    def stall(self) -> None:
        """Every connection open now stays open with nothing behind it (a phone
        that moved from Wi-Fi to cellular: its old socket says OPEN and nothing
        arrives). New connections go through."""
        self._stall_gen += 1

    def throttle(self, rtt_ms: int = 0, kbps: int = 0) -> None:
        self.rtt_ms, self.kbps = rtt_ms, kbps

    def start(self) -> "AuthGate":
        ready = threading.Event()

        def run():
            self._loop = asyncio.new_event_loop()
            asyncio.set_event_loop(self._loop)

            async def boot():
                app = await asyncio.start_server(self._serve_app, self.host, 0)
                auth = await asyncio.start_server(self._serve_auth, self.host, 0)
                self.port = app.sockets[0].getsockname()[1]
                self.auth_port = auth.sockets[0].getsockname()[1]
                ready.set()
                await asyncio.Event().wait()

            self._loop.run_until_complete(boot())

        threading.Thread(target=run, daemon=True).start()
        ready.wait(10)
        return self

    # -- internals ------------------------------------------------------------
    def _drop_all(self) -> None:
        for w in list(self._writers):
            try:
                w.transport.abort()
            except Exception:  # noqa: BLE001
                pass
        self._writers.clear()

    async def _head(self, reader) -> tuple[str, list[tuple[str, str]], bytes] | None:
        try:
            raw = await reader.readuntil(b"\r\n\r\n")
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, ConnectionError):
            return None
        lines = raw.decode("latin-1").split("\r\n")
        headers = []
        for line in lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                headers.append((k.strip(), v.strip()))
        return lines[0], headers, raw

    @staticmethod
    def _get(headers, name):
        for k, v in headers:
            if k.lower() == name.lower():
                return v
        return None

    def _cookie(self, headers) -> str | None:
        for part in (self._get(headers, "cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == COOKIE:
                return v
        return None

    async def _send(self, writer, data: bytes, entry: dict | None = None) -> None:
        if entry is not None:
            entry["bytes"] = entry.get("bytes", 0) + len(data)
        if self.kbps:
            # A byte rate: chunks of ~50 ms of the link.
            chunk = max(256, self.kbps * 1000 // 8 // 20)
            for i in range(0, len(data), chunk):
                writer.write(data[i:i + chunk])
                await writer.drain()
                await asyncio.sleep(len(data[i:i + chunk]) * 8 / (self.kbps * 1000))
        else:
            writer.write(data)
            await writer.drain()

    async def _reply(self, writer, status: str, headers: list[tuple[str, str]], body: bytes = b"") -> None:
        head = f"HTTP/1.1 {status}\r\n" + "".join(f"{k}: {v}\r\n" for k, v in headers)
        head += f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n"
        writer.write(head.encode("latin-1") + body)
        try:
            await writer.drain()
        finally:
            writer.close()

    async def _serve_app(self, reader, writer) -> None:
        if self.is_down:
            writer.transport.abort()
            return
        self._writers.add(writer)
        try:
            await self._app(reader, writer)
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            self._writers.discard(writer)
            try:
                writer.close()
            except Exception:  # noqa: BLE001
                pass

    async def _app(self, reader, writer) -> None:
        got = await self._head(reader)
        if not got:
            return
        line, headers, _ = got
        method, target, _ = (line.split(" ", 2) + ["", ""])[:3]
        upgrade = (self._get(headers, "upgrade") or "").lower() == "websocket"
        entry = {"t": time.time(), "method": method, "path": target, "ws": upgrade, "bytes": 0}
        gen = self._stall_gen
        stalled = lambda: self._stall_gen != gen  # noqa: E731
        self.log.append(entry)
        if self.rtt_ms:
            await asyncio.sleep(self.rtt_ms / 1000)
        if self.require_auth and self._cookie(headers) not in self.sessions:
            entry["status"] = 302
            rd = quote(f"{self.url}{target}", safe="")
            await self._reply(writer, "302 Found", [("Location", f"{self.auth_url}/?rd={rd}"),
                                                    ("Cache-Control", "no-store")])
            return
        length = int(self._get(headers, "content-length") or 0)
        body = await reader.readexactly(length) if length else b""
        up_reader, up_writer = await asyncio.open_connection(*self.upstream)
        self._writers.add(up_writer)
        try:
            kept = [(k, v) for k, v in headers if k.lower() not in ("connection", "keep-alive")
                    or (upgrade and k.lower() == "connection")]
            if not upgrade:
                kept.append(("Connection", "close"))
            head = f"{line}\r\n" + "".join(f"{k}: {v}\r\n" for k, v in kept) + "\r\n"
            up_writer.write(head.encode("latin-1") + body)
            await up_writer.drain()
            first = True

            async def down_stream():
                nonlocal first
                while True:
                    data = await up_reader.read(65536)
                    if not data:
                        break
                    if stalled():
                        continue
                    if first:
                        first = False
                        try:
                            entry["status"] = int(data.split(b" ", 2)[1])
                        except (IndexError, ValueError):
                            pass
                    await self._send(writer, data, entry)

            async def up_stream():
                while True:
                    data = await reader.read(65536)
                    if not data:
                        break
                    if stalled():
                        continue
                    up_writer.write(data)
                    await up_writer.drain()

            if upgrade:
                done, pending = await asyncio.wait(
                    [asyncio.ensure_future(down_stream()), asyncio.ensure_future(up_stream())],
                    return_when=asyncio.FIRST_COMPLETED)
                for p in pending:
                    p.cancel()
            else:
                await down_stream()
        finally:
            self._writers.discard(up_writer)
            up_writer.close()

    async def _serve_auth(self, reader, writer) -> None:
        try:
            got = await self._head(reader)
            if not got:
                return
            line, headers, _ = got
            method, target, _ = (line.split(" ", 2) + ["", ""])[:3]
            query = parse_qs(urlsplit(target).query)
            length = int(self._get(headers, "content-length") or 0)
            body = await reader.readexactly(length) if length else b""
            if method == "POST":
                rd = parse_qs(body.decode()).get("rd", [""])[0]
                if not rd.startswith(self.url):
                    rd = self.url + "/"
                sid = self.new_session()
                await self._reply(writer, "302 Found", [
                    ("Location", rd),
                    ("Set-Cookie", f"{COOKIE}={sid}; Path=/; HttpOnly; SameSite=Lax"),
                ])
                return
            rd = html.escape(query.get("rd", [""])[0], quote=True)
            page = (
                "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>"
                "<title>Sign in (proxy)</title><h1 id=wk-proxy-signin>Sign in</h1>"
                f"<form method=post><input type=hidden name=rd value=\"{rd}\">"
                "<button id=wk-proxy-go style='font-size:20px;padding:12px'>Sign in</button></form>"
            ).encode()
            await self._reply(writer, "200 OK", [("Content-Type", "text/html; charset=utf-8"),
                                                 ("Cache-Control", "no-store")], page)
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
