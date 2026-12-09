"""A minimal RTSP publisher: one H.264 track pushed to the house's go2rtc.

The tablet app's `Rtsp.kt` in Python, for a wall screen's house camera
(camstream.py): ANNOUNCE / SETUP / RECORD, RTP interleaved on the RTSP
connection (RFC 2326 section 10.12), H.264 in RTP per RFC 6184 (single NAL
units and FU-A), Basic or Digest sign-in when the server asks. Standard
library only.

The URL is a secret (it may carry a user and password). Nothing here puts it,
or anything the server says back, into an exception message or a log line: a
failure is one of a few short codes (`RtspError.reason`).

`rtsps://` is taken too (TLS, checked against the system's certificates), for
a house whose RTSP server offers it. go2rtc's own RTSP server does not, so
with go2rtc the transport is plain RTSP over TCP on the home network, as it
is for a tablet.
"""

from __future__ import annotations

import base64
import hashlib
import os
import re
import select
import socket
import ssl
import struct
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

NAL_SLICE = 1
NAL_IDR = 5
NAL_SEI = 6
NAL_SPS = 7
NAL_PPS = 8
NAL_AUD = 9

#: What a failure can be, as the admin words them (admin.houseCamera.why.*).
REASONS = (
    "unreachable",   # no connection to the server
    "tls",           # the server's certificate was not accepted
    "no_answer",     # connected, and the server said nothing in time
    "lost",          # the connection ended
    "needs_login",   # the server wants a user and password, and the URL has none
    "refused",       # the server refused the user and password
    "rejected",      # the server refused the stream (no such stream name, most often)
    "bad_url",
)


class RtspError(OSError):
    """A failure with a short code fit for the report. Never carries the URL."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class RtspUrl:
    """`rtsp[s]://[user[:pass]@]host[:port]/path`, the credentials kept apart
    from the request URI."""

    host: str
    port: int
    path: str
    user: str | None = None
    password: str | None = None
    tls: bool = False

    @property
    def request_uri(self) -> str:
        """The URI on the request line: no credentials."""
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"{'rtsps' if self.tls else 'rtsp'}://{host}:{self.port}{self.path}"

    def __repr__(self) -> str:  # never the credentials, whoever prints it
        return f"RtspUrl({self.request_uri})"

    @classmethod
    def parse(cls, url: object) -> RtspUrl | None:
        if not isinstance(url, str) or not url.strip() or len(url) > 512:
            return None
        if any(ch.isspace() or ord(ch) < 32 for ch in url.strip()):
            return None
        try:
            parts = urlsplit(url.strip())
            port = parts.port
        except ValueError:
            return None
        scheme = parts.scheme.lower()
        if scheme not in ("rtsp", "rtsps") or parts.query or parts.fragment:
            return None
        host = parts.hostname
        if not host or len(parts.path) < 2 or not parts.path.startswith("/"):
            return None
        if port is None:
            port = 322 if scheme == "rtsps" else 554
        if not 1 <= port <= 65535:
            return None
        user = unquote(parts.username) if parts.username else None
        password = unquote(parts.password) if parts.password is not None else None
        return cls(host, port, parts.path, user or None, password, scheme == "rtsps")


def mask(url: object) -> str | None:
    """Host, port and path; any credentials as `***`. The only form of the URL
    a log may hold."""
    if not isinstance(url, str) or not url:
        return None
    try:
        parts = urlsplit(url.strip())
        scheme = "rtsps" if parts.scheme.lower() == "rtsps" else "rtsp"
        hostport = parts.netloc.rpartition("@")[2]
        return f"{scheme}://{'***@' if '@' in parts.netloc else ''}{hostport}{parts.path}"
    except ValueError:
        return "rtsp://***"


# --- sign-in ------------------------------------------------------------------------

_PARAM = re.compile(r'(\w+)\s*=\s*(?:"([^"]*)"|([^,\s]*))')


def parse_challenge(header: str) -> tuple[str, dict[str, str]] | None:
    scheme, _, rest = header.strip().partition(" ")
    if not scheme:
        return None
    params = {m.group(1).lower(): m.group(2) if m.group(2) is not None else m.group(3)
              for m in _PARAM.finditer(rest)}
    return scheme, params


def pick_challenge(headers: list[str]) -> tuple[str, dict[str, str]] | None:
    """Digest when the server offers it, else Basic; None for anything else."""
    parsed = [c for c in (parse_challenge(h) for h in headers) if c is not None]
    for wanted in ("digest", "basic"):
        for challenge in parsed:
            if challenge[0].lower() == wanted:
                return challenge
    return None


def _md5(text: str) -> str:
    # RTSP Digest (RFC 2617) is MD5 by definition; not a choice made here.
    return hashlib.md5(text.encode(), usedforsecurity=False).hexdigest()


def authorization(challenge: tuple[str, dict[str, str]], user: str, password: str,
                  method: str, uri: str, *, nc: int = 1,
                  cnonce: Callable[[], str] = lambda: os.urandom(8).hex()) -> str | None:
    scheme, params = challenge
    if scheme.lower() == "basic":
        return "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()
    if scheme.lower() != "digest":
        return None
    realm, nonce = params.get("realm", ""), params.get("nonce", "")
    ha1 = _md5(f"{user}:{realm}:{password}")
    ha2 = _md5(f"{method}:{uri}")
    qop = next((q.strip() for q in params.get("qop", "").split(",") if q.strip() == "auth"), None)
    out = f'Digest username="{user}", realm="{realm}", nonce="{nonce}", uri="{uri}"'
    if qop:
        count, client = f"{nc:08x}", cnonce()
        out += (f', response="{_md5(f"{ha1}:{nonce}:{count}:{client}:{qop}:{ha2}")}"'
                f", qop={qop}, nc={count}, cnonce=\"{client}\"")
    else:
        out += f', response="{_md5(f"{ha1}:{nonce}:{ha2}")}"'
    if "opaque" in params:
        out += f', opaque="{params["opaque"]}"'
    if "algorithm" in params:
        out += f", algorithm={params['algorithm']}"
    return out


# --- H.264 ----------------------------------------------------------------------------


def nal_type(nal: bytes) -> int:
    return nal[0] & 0x1F if nal else -1


class NalSplitter:
    """An H.264 byte stream (Annex B) as it arrives, cut into NAL units with
    the start codes stripped. A unit is known to be whole only when the next
    start code arrives, so each comes out one unit late."""

    def __init__(self, limit: int = 4 * 1024 * 1024) -> None:
        self._buffer = bytearray()
        self._started = False
        self._scan = 0
        self._limit = limit

    def feed(self, data: bytes) -> Iterator[bytes]:
        buffer = self._buffer
        buffer += data
        while True:
            at = buffer.find(b"\x00\x00\x01", self._scan)
            if at < 0:
                # The next code may straddle this chunk's end.
                self._scan = max(0, len(buffer) - 2)
                break
            unit = bytes(buffer[:at]).rstrip(b"\x00") if self._started else b""
            del buffer[: at + 3]
            self._scan = 0
            # Whatever came before the first start code is not a unit.
            self._started = True
            if unit:
                yield unit
        if len(buffer) > self._limit:
            # Not H.264, or a unit no camera sends: start over at the next code.
            buffer.clear()
            self._scan = 0
            self._started = False


def starts_picture(nal: bytes, after_slice: bool) -> bool:
    """Whether this unit begins a new picture (access unit), given whether a
    slice of the picture before has been seen."""
    kind = nal_type(nal)
    if kind == NAL_AUD:
        return True
    if not after_slice:
        return False
    if kind in (NAL_SEI, NAL_SPS, NAL_PPS):
        return True
    # A slice whose first macroblock is 0 (the header's first bit set).
    return kind in (NAL_SLICE, NAL_IDR) and len(nal) > 1 and bool(nal[1] & 0x80)


def sdp(sps: bytes, pps: bytes) -> str:
    level = sps[1:4].hex() if len(sps) >= 4 else "42e01f"
    sets = f"{base64.b64encode(sps).decode()},{base64.b64encode(pps).decode()}"
    return "\r\n".join([
        "v=0",
        "o=- 0 0 IN IP4 127.0.0.1",
        "s=Homeframe screen",
        "c=IN IP4 0.0.0.0",
        "t=0 0",
        "m=video 0 RTP/AVP 96",
        "a=rtpmap:96 H264/90000",
        f"a=fmtp:96 packetization-mode=1;profile-level-id={level};sprop-parameter-sets={sets}",
        "a=control:trackID=0",
    ]) + "\r\n"


class RtpH264:
    """H.264 into RTP packets (RFC 6184): a unit that fits is one packet, a
    bigger one is FU-A fragments."""

    def __init__(self, ssrc: int | None = None, max_payload: int = 1400,
                 first_seq: int | None = None) -> None:
        self._ssrc = (ssrc if ssrc is not None else int.from_bytes(os.urandom(4), "big"))
        self._seq = (first_seq if first_seq is not None
                     else int.from_bytes(os.urandom(2), "big")) & 0xFFFF
        self._max = max_payload

    def packets(self, nal: bytes, timestamp: int, last: bool) -> list[bytes]:
        """One unit's packets; `last` (the picture's last unit) sets the marker."""
        if not nal:
            return []
        if len(nal) <= self._max:
            return [self._packet(nal, timestamp, last)]
        out = []
        indicator, kind = (nal[0] & 0xE0) | 28, nal[0] & 0x1F
        chunk, at = self._max - 2, 1
        while at < len(nal):
            piece = nal[at:at + chunk]
            end = at + len(piece) == len(nal)
            header = (0x80 if at == 1 else 0) | (0x40 if end else 0) | kind
            out.append(self._packet(bytes((indicator, header)) + piece, timestamp, last and end))
            at += len(piece)
        return out

    def _packet(self, payload: bytes, timestamp: int, marker: bool) -> bytes:
        head = struct.pack("!BBHII", 0x80, (0x80 if marker else 0) | 96, self._seq,
                           timestamp & 0xFFFFFFFF, self._ssrc)
        self._seq = (self._seq + 1) & 0xFFFF
        return head + payload


def interleaved(channel: int, packet: bytes) -> bytes:
    """`$`, channel, length: RTP on the RTSP connection."""
    return b"$" + bytes((channel,)) + struct.pack("!H", len(packet)) + packet


# --- the session ------------------------------------------------------------------------


class Publisher:
    """One publishing session. `start` does the handshake; `send` pushes one
    NAL unit. Both raise `RtspError` with a short reason."""

    def __init__(self, url: RtspUrl, *, connect: Callable[..., socket.socket] | None = None,
                 timeout: float = 10.0, stall: float = 15.0,
                 user_agent: str = "Homeframe-screen",
                 context: ssl.SSLContext | None = None) -> None:
        self._url = url
        self._connect = connect or socket.create_connection
        self._timeout = timeout
        self._stall = stall
        self._agent = user_agent
        self._context = context
        self._sock: socket.socket | None = None
        self._cseq = 0
        self._session: str | None = None
        self._challenge: tuple[str, dict[str, str]] | None = None
        self._nc = 0
        self._rtp = RtpH264()
        self._pending = b""

    def open(self) -> None:
        """Connect and sign in (OPTIONS): before the camera is opened, so a
        server that is away or refuses the login never has it opened for nothing."""
        url = self._url
        try:
            sock = self._connect((url.host, url.port), self._timeout)
        except OSError:
            raise RtspError("unreachable") from None
        self._sock = sock
        self._guard(lambda: self._hello(sock))

    def _hello(self, sock: socket.socket) -> None:
        url = self._url
        sock.settimeout(self._timeout)
        if url.tls:
            context = self._context
            if context is None:
                context = ssl.create_default_context()
                # Said outright, not left to the platform's default.
                context.minimum_version = ssl.TLSVersion.TLSv1_2
            try:
                sock = context.wrap_socket(sock, server_hostname=url.host)
            except ssl.SSLError:
                raise RtspError("tls") from None
            self._sock = sock
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except (OSError, AttributeError):
            pass
        self._request("OPTIONS", url.request_uri)

    def announce(self, sps: bytes, pps: bytes) -> None:
        """Offer the stream and start it: ANNOUNCE, SETUP, RECORD."""
        if self._sock is None:
            raise RtspError("lost")
        self._guard(lambda: self._offer(sps, pps))

    def _offer(self, sps: bytes, pps: bytes) -> None:
        uri = self._url.request_uri
        self._sock.settimeout(self._timeout)  # type: ignore[union-attr]
        self._request("ANNOUNCE", uri, {"Content-Type": "application/sdp"}, sdp(sps, pps))
        setup = self._request(
            "SETUP", uri.rstrip("/") + "/trackID=0",
            {"Transport": "RTP/AVP/TCP;unicast;interleaved=0-1;mode=record"})
        session = setup.get("session")
        self._session = session.split(";")[0].strip() if session else None
        self._request("RECORD", uri, {"Range": "npt=0.000-"})

    def start(self, sps: bytes, pps: bytes) -> None:
        self.open()
        self.announce(sps, pps)

    def _guard(self, step: Callable[[], None]) -> None:
        try:
            step()
        except RtspError:
            self.close()
            raise
        except TimeoutError:
            self.close()
            raise RtspError("no_answer") from None
        except OSError:
            self.close()
            raise RtspError("lost") from None

    def send(self, nal: bytes, timestamp: int, last: bool) -> None:
        """One NAL unit of the picture at `timestamp` (90 kHz)."""
        sock = self._sock
        if sock is None:
            raise RtspError("lost")
        data = b"".join(interleaved(0, p) for p in self._rtp.packets(nal, timestamp, last))
        deadline = time.monotonic() + self._stall
        try:
            self._drain(sock)
            view = memoryview(data)
            while view:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise TimeoutError
                sock.settimeout(left)
                view = view[sock.send(view):]
        except (OSError, ValueError):
            self.close()
            raise RtspError("lost") from None

    def _drain(self, sock: socket.socket) -> None:
        """Throw away what the server sends meanwhile (RTCP reports), and
        notice that it hung up."""
        while True:
            try:
                ready, _, _ = select.select([sock], [], [], 0)
            except (OSError, ValueError):
                raise OSError("closed") from None
            if not ready:
                return
            sock.settimeout(0.5)
            try:
                if not sock.recv(4096):
                    raise OSError("closed")
            except TimeoutError:
                return  # a TLS record still on its way
            except ssl.SSLWantReadError:
                return

    def close(self) -> None:
        sock, self._sock = self._sock, None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    # --- requests ---------------------------------------------------------------------

    def _request(self, method: str, uri: str, headers: dict[str, str] | None = None,
                 body: str | None = None) -> dict[str, str]:
        url = self._url
        status, got, challenges = self._exchange(method, uri, headers, body)
        if status == 401 and url.user is not None:
            self._challenge = pick_challenge(challenges)
            if self._challenge is None:
                raise RtspError("refused")
            status, got, challenges = self._exchange(method, uri, headers, body)
        if status == 401:
            raise RtspError("needs_login" if url.user is None else "refused")
        if not 200 <= status <= 299:
            raise RtspError("rejected")
        return got

    def _exchange(self, method: str, uri: str, headers: dict[str, str] | None,
                  body: str | None) -> tuple[int, dict[str, str], list[str]]:
        sock = self._sock
        assert sock is not None
        self._cseq += 1
        lines = [f"{method} {uri} RTSP/1.0", f"CSeq: {self._cseq}", f"User-Agent: {self._agent}"]
        if self._session:
            lines.append(f"Session: {self._session}")
        if self._challenge is not None and self._url.user is not None:
            self._nc += 1
            sign = authorization(self._challenge, self._url.user, self._url.password or "",
                                 method, uri, nc=self._nc)
            if sign:
                lines.append(f"Authorization: {sign}")
        for key, value in (headers or {}).items():
            lines.append(f"{key}: {value}")
        payload = body.encode() if body is not None else b""
        if body is not None:
            lines.append(f"Content-Length: {len(payload)}")
        sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode() + payload)
        return self._response(sock)

    def _response(self, sock: socket.socket) -> tuple[int, dict[str, str], list[str]]:
        data = self._pending
        while b"\r\n\r\n" not in data:
            if len(data) > 65536:
                raise RtspError("rejected")
            more = sock.recv(4096)
            if not more:
                raise OSError("closed")
            data += more
        head, _, rest = data.partition(b"\r\n\r\n")
        lines = head.decode("latin-1").split("\r\n")
        first = lines[0].split(" ", 2)
        try:
            status = int(first[1])
        except (IndexError, ValueError):
            raise RtspError("rejected") from None
        got: dict[str, str] = {}
        challenges: list[str] = []
        for line in lines[1:]:
            key, _, value = line.partition(":")
            key, value = key.strip().lower(), value.strip()
            if key == "www-authenticate":
                challenges.append(value)
            got[key] = value
        try:
            length = min(int(got.get("content-length", "0") or 0), 65536)
        except ValueError:
            length = 0
        while len(rest) < length:
            more = sock.recv(4096)
            if not more:
                raise OSError("closed")
            rest += more
        self._pending = rest[length:]
        return status, got, challenges
