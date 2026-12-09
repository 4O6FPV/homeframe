"""The RTSP publisher (rtsp.py): the tablet app's `Rtsp.kt` in Python.

Pinned: the URL's credentials never reach a request line, a repr or an error;
Basic and Digest sign-in; the H.264 byte stream cut into units and pictures;
RTP per RFC 6184; the handshake against a server on a socket pair (no network).
"""

from __future__ import annotations

import base64
import socket
import threading

import pytest

from hadash_agent import rtsp
from hadash_agent.rtsp import NalSplitter, Publisher, RtpH264, RtspError, RtspUrl

SPS = bytes.fromhex("6742c01fda014016ec0440000003004000000c83c60ca8")
PPS = bytes.fromhex("68ce3c80")
IDR = b"\x65\x88\x80" + b"\x11" * 40
SLICE = b"\x41\x9a\x00" + b"\x22" * 20
SECRET = "s3cret-word"
URL = f"rtsp://cam:{SECRET}@192.0.2.10:8554/kitchen_screen"


# --- the URL ---------------------------------------------------------------------------


def test_the_credentials_are_kept_apart_from_everything_that_is_shown() -> None:
    url = RtspUrl.parse(URL)
    assert url is not None
    assert (url.host, url.port, url.path, url.user, url.password) == (
        "192.0.2.10", 8554, "/kitchen_screen", "cam", SECRET)
    assert url.request_uri == "rtsp://192.0.2.10:8554/kitchen_screen"
    assert SECRET not in repr(url) and "cam" not in repr(url)
    assert rtsp.mask(URL) == "rtsp://***@192.0.2.10:8554/kitchen_screen"
    assert rtsp.mask("rtsp://192.0.2.10:8554/x") == "rtsp://192.0.2.10:8554/x"
    assert rtsp.mask(None) is None


def test_a_url_this_cannot_push_to_is_none() -> None:
    for bad in (None, "", "http://192.0.2.10/x", "rtsp://192.0.2.10:8554", "rtsp://192.0.2.10:8554/",
                "rtsp://192.0.2.10:99999/x", "rtsp://192.0.2.10:8554/x?y=1", "rtsp://h/x y",
                "rtsp://" + "h" * 600 + "/x"):
        assert RtspUrl.parse(bad) is None, bad


def test_defaults_percent_encoding_and_tls() -> None:
    plain = RtspUrl.parse("rtsp://u%40home:p%3Aw@host.example/name")
    assert plain is not None and (plain.port, plain.user, plain.password, plain.tls) == (
        554, "u@home", "p:w", False)
    secure = RtspUrl.parse("rtsps://host.example/name")
    assert secure is not None and secure.tls and secure.port == 322
    assert secure.request_uri == "rtsps://host.example:322/name"
    assert rtsp.mask("rtsps://u:p@host.example/name") == "rtsps://***@host.example/name"


# --- sign-in ---------------------------------------------------------------------------


def test_basic_and_digest_answers() -> None:
    basic = rtsp.authorization(("Basic", {"realm": "x"}), "cam", "pw", "ANNOUNCE", "rtsp://h/x")
    assert basic == "Basic " + base64.b64encode(b"cam:pw").decode()
    # RFC 2617's own example (section 3.5), qop=auth.
    challenge = rtsp.parse_challenge(
        'Digest realm="testrealm@host.com", qop="auth,auth-int", '
        'nonce="dcd98b7102dd2f0e8b11d0f600bfb0c093", opaque="5ccc069c403ebaf9f0171e9517f40e41"')
    assert challenge is not None
    said = rtsp.authorization(challenge, "Mufasa", "Circle Of Life", "GET", "/dir/index.html",
                              nc=1, cnonce=lambda: "0a4f113b")
    assert said is not None and 'response="6629fae49393a05397450978507c4ef1"' in said
    assert 'opaque="5ccc069c403ebaf9f0171e9517f40e41"' in said and "nc=00000001" in said
    # Without qop: the older form.
    old = rtsp.authorization(("Digest", {"realm": "r", "nonce": "n"}), "u", "p", "SETUP", "rtsp://h/x")
    assert old is not None and "qop" not in old and "response=" in old
    assert rtsp.authorization(("Bearer", {}), "u", "p", "SETUP", "x") is None


def test_digest_is_picked_before_basic() -> None:
    picked = rtsp.pick_challenge(['Basic realm="a"', 'Digest realm="a", nonce="n"'])
    assert picked is not None and picked[0] == "Digest"
    assert rtsp.pick_challenge(["Negotiate"]) is None


# --- H.264 -----------------------------------------------------------------------------


def stream(*nals: bytes, long_code: bool = True) -> bytes:
    code = b"\x00\x00\x00\x01" if long_code else b"\x00\x00\x01"
    return b"".join(code + nal for nal in nals)


def test_a_byte_stream_is_cut_into_units_however_it_arrives() -> None:
    data = b"noise" + stream(SPS, PPS, IDR) + stream(SLICE, long_code=False) + stream(b"\x09\xf0")
    for step in (1, 3, 7, len(data)):
        splitter = NalSplitter()
        got: list[bytes] = []
        for at in range(0, len(data), step):
            got += list(splitter.feed(data[at:at + step]))
        # The last unit waits for the start code after it.
        assert got == [SPS, PPS, IDR, SLICE], step


def test_bytes_that_are_not_h264_do_not_grow_without_end() -> None:
    splitter = NalSplitter(limit=1024)
    for _ in range(64):
        assert list(splitter.feed(b"\xaa" * 512)) == []
    assert len(splitter._buffer) <= 1024 + 512


def test_where_a_picture_begins() -> None:
    aud = b"\x09\xf0"
    assert rtsp.starts_picture(aud, False) and rtsp.starts_picture(aud, True)
    # Parameter sets and a first slice begin one only after a slice of the last.
    assert not rtsp.starts_picture(SPS, False) and rtsp.starts_picture(SPS, True)
    assert not rtsp.starts_picture(IDR, False) and rtsp.starts_picture(IDR, True)
    # A slice that does not start at the first macroblock continues its picture.
    assert not rtsp.starts_picture(b"\x41\x1a\x00", True)


def test_the_sdp_carries_the_parameter_sets() -> None:
    text = rtsp.sdp(SPS, PPS)
    assert "a=rtpmap:96 H264/90000" in text and "profile-level-id=42c01f" in text
    assert base64.b64encode(SPS).decode() + "," + base64.b64encode(PPS).decode() in text
    assert text.endswith("\r\n")


def test_rtp_single_units_and_fragments() -> None:
    rtp = RtpH264(ssrc=0x01020304, max_payload=100, first_seq=65535)
    (one,) = rtp.packets(PPS, 90000, True)
    assert one[0] == 0x80 and one[1] == 0x80 | 96            # marker set, payload type 96
    assert one[2:4] == b"\xff\xff" and one[4:8] == (90000).to_bytes(4, "big")
    assert one[8:12] == b"\x01\x02\x03\x04" and one[12:] == PPS
    big = b"\x65" + bytes(range(250))
    parts = rtp.packets(big, 123, True)
    assert len(parts) == 3
    assert parts[0][2:4] == b"\x00\x00"                         # the sequence wrapped
    assert [p[12] for p in parts] == [0x60 | 28] * 3           # FU-A, the unit's importance kept
    assert [p[13] for p in parts] == [0x80 | 5, 5, 0x40 | 5]   # start, middle, end; type 5
    assert b"".join(p[14:] for p in parts) == big[1:]
    assert [p[1] & 0x80 for p in parts] == [0, 0, 0x80]        # the marker only on the last
    assert rtp.packets(b"", 0, True) == []


def test_interleaved_framing() -> None:
    assert rtsp.interleaved(0, b"abc") == b"$\x00\x00\x03abc"


# --- the session, against a server on a socket pair ------------------------------------------


class Server:
    """An RTSP server as go2rtc answers a publisher, on one end of a socket
    pair. `login`: (user, password) it asks for, Digest or Basic."""

    def __init__(self, login: tuple[str, str] | None = None, scheme: str = "Digest",
                 refuse: str | None = None) -> None:
        self.mine, self.theirs = socket.socketpair()
        self.login, self.scheme, self.refuse = login, scheme, refuse
        self.requests: list[tuple[str, str, dict[str, str], bytes]] = []
        self.media = b""
        self.raw = b""
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def connect(self, _address, _timeout=None):
        return self.theirs

    def _serve(self) -> None:
        sock = self.mine
        buffer = b""
        try:
            while True:
                while b"\r\n\r\n" not in buffer:
                    more = sock.recv(65536)
                    if not more:
                        return
                    self.raw += more
                    buffer += more
                    if buffer.startswith(b"$"):
                        break
                if buffer.startswith(b"$"):
                    self.media += buffer
                    while True:
                        more = sock.recv(65536)
                        if not more:
                            return
                        self.media += more
                head, _, buffer = buffer.partition(b"\r\n\r\n")
                lines = head.decode().split("\r\n")
                method, uri, _ = lines[0].split(" ")
                headers = {k.strip().lower(): v.strip() for k, v in
                           (line.split(":", 1) for line in lines[1:])}
                length = int(headers.get("content-length", "0"))
                while len(buffer) < length:
                    more = sock.recv(65536)
                    self.raw += more
                    buffer += more
                body, buffer = buffer[:length], buffer[length:]
                self.requests.append((method, uri, headers, body))
                sock.sendall(self._answer(method, headers).encode())
        except OSError:
            return

    def _answer(self, method: str, headers: dict[str, str]) -> str:
        cseq = headers.get("cseq", "0")
        if self.refuse == method:
            return f"RTSP/1.0 404 Not Found\r\nCSeq: {cseq}\r\n\r\n"
        if self.login is not None and not self._signed(method, headers):
            ask = ('Digest realm="go2rtc", nonce="abc123"' if self.scheme == "Digest"
                   else 'Basic realm="go2rtc"')
            return f"RTSP/1.0 401 Unauthorized\r\nCSeq: {cseq}\r\nWWW-Authenticate: {ask}\r\n\r\n"
        extra = "Session: 12345678;timeout=60\r\n" if method == "SETUP" else ""
        return f"RTSP/1.0 200 OK\r\nCSeq: {cseq}\r\n{extra}\r\n"

    def _signed(self, method: str, headers: dict[str, str]) -> bool:
        said = headers.get("authorization")
        if not said or self.login is None:
            return False
        user, password = self.login
        if self.scheme == "Basic":
            return said == "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()
        uri = said.split('uri="')[1].split('"')[0]
        want = rtsp.authorization(("Digest", {"realm": "go2rtc", "nonce": "abc123"}),
                                  user, password, method, uri)
        return said == want

    def hang_up(self) -> None:
        """The server's end goes away, as a go2rtc that stopped."""
        try:
            self.mine.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def close(self) -> None:
        self.hang_up()
        for sock in (self.mine, self.theirs):
            try:
                sock.close()
            except OSError:
                pass

    def packets(self) -> list[bytes]:
        """The RTP packets received, unframed."""
        out, data = [], self.media
        while len(data) >= 4 and data[:1] == b"$":
            length = int.from_bytes(data[2:4], "big")
            out.append(data[4:4 + length])
            data = data[4 + length:]
        return out


def wait_for(check, seconds: float = 3.0) -> None:
    import time

    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return
        time.sleep(0.01)
    raise AssertionError("did not happen in time")


@pytest.mark.parametrize("scheme", ["Digest", "Basic"])
def test_the_handshake_signs_in_and_never_sends_the_password(scheme: str) -> None:
    server = Server(login=("cam", SECRET), scheme=scheme)
    try:
        publisher = Publisher(RtspUrl.parse(URL), connect=server.connect, timeout=3.0)
        publisher.open()
        # Signed in before anything else: the camera is opened only after this.
        assert [r[0] for r in server.requests] == ["OPTIONS", "OPTIONS"]
        publisher.announce(SPS, PPS)
        methods = [r[0] for r in server.requests]
        assert methods == ["OPTIONS", "OPTIONS", "ANNOUNCE", "SETUP", "RECORD"]
        announce, setup, record = server.requests[2:]
        assert announce[1] == "rtsp://192.0.2.10:8554/kitchen_screen"
        assert b"sprop-parameter-sets=" in announce[3]
        assert setup[1].endswith("/kitchen_screen/trackID=0")
        assert setup[2]["transport"] == "RTP/AVP/TCP;unicast;interleaved=0-1;mode=record"
        assert record[2]["session"] == "12345678"
        # The request lines never carry the credentials; Digest never sends the password.
        assert b"cam:" not in server.raw and b"@192.0.2.10" not in server.raw
        if scheme == "Digest":
            assert SECRET.encode() not in server.raw
        publisher.send(IDR, 9000, True)
        wait_for(lambda: len(server.packets()) == 1)
        assert server.packets()[0][12:] == IDR
        publisher.close()
    finally:
        server.close()


@pytest.mark.parametrize(("login", "url", "refuse", "reason"), [
    (("cam", "other"), URL, None, "refused"),
    (("cam", SECRET), "rtsp://192.0.2.10:8554/kitchen_screen", None, "needs_login"),
    (None, URL, "ANNOUNCE", "rejected"),
])
def test_a_refusal_is_a_short_reason_and_never_the_url(login, url, refuse, reason) -> None:
    server = Server(login=login, refuse=refuse)
    try:
        publisher = Publisher(RtspUrl.parse(url), connect=server.connect, timeout=3.0)
        with pytest.raises(RtspError) as failed:
            publisher.start(SPS, PPS)
        assert failed.value.reason == reason
        assert SECRET not in str(failed.value) and "192.0.2.10" not in str(failed.value)
    finally:
        server.close()


def test_a_server_that_is_not_there_or_hangs_up() -> None:
    def nobody(_address, _timeout=None):
        raise ConnectionRefusedError

    with pytest.raises(RtspError) as failed:
        Publisher(RtspUrl.parse(URL), connect=nobody).open()
    assert failed.value.reason == "unreachable"

    server = Server()
    publisher = Publisher(RtspUrl.parse(URL), connect=server.connect, timeout=3.0)
    publisher.start(SPS, PPS)
    server.hang_up()
    with pytest.raises(RtspError) as lost:
        for _ in range(200):
            publisher.send(IDR, 0, True)
    assert lost.value.reason == "lost"
    # Closed: a later send says so at once.
    with pytest.raises(RtspError):
        publisher.send(IDR, 0, True)
    server.close()


def test_a_server_that_says_nothing_is_no_answer() -> None:
    mine, theirs = socket.socketpair()
    try:
        publisher = Publisher(RtspUrl.parse(URL), connect=lambda *_a: theirs, timeout=0.2)
        with pytest.raises(RtspError) as failed:
            publisher.open()
        assert failed.value.reason == "no_answer"
    finally:
        mine.close()
