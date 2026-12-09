"""A screen from a Homeframe image: get online, find the server, be adopted.

The image carries no server and no key (install.sh --image --pair). At the
first start the agent:

1. **gets online.** With no network and a Wi-Fi radio, the screen lists the
   networks it sees and asks for the password with its own on-screen keyboard;
   root writes the connection (hadash-helper `wifi`).
2. **finds the server.** It browses `_homeframe._tcp` (the server announces
   itself, backend announce.py; on another network an adopted screen or Home
   Assistant announces it for it, relay.py) and asks DNS for the names a
   server usually has (discovery.named_servers). One server found: it is
   used. Several: the screen asks, with the found ones as buttons. The address
   box is there from the first moment ("Type the address instead"), and the
   search goes on behind it. Whatever way an address came (announced, relayed,
   named or typed) it is only where to ask: step 3 decides.
3. **shows the code and a setup key.** The setup key (8 characters) is made on
   the screen for each code and never leaves it: only a nonce and a commitment
   (a slow hash of it) go to the server. The admin types the code and the setup
   key in Adopt. The server answers with its update key and a tag only a
   server that was told the setup key can make (backend panels/setupkey.py,
   the same code and test vector). A rogue server on the network that answers
   the browse can show a code, and even adopt the screen itself, but it cannot
   make the tag: the screen keeps nothing from it, forgets it, and asks again.
4. **pins the server**, only with a good tag: root pins the address and key
   (`/run/hadash/pin-request`, hadash-helper `pin`, once).

"Not this Homeframe" on the code screen does the same as a bad tag: the code
is given up, the server forgotten, and it is not picked again this boot.

The page is the agent's own, served on 127.0.0.1 on a port of its own, and
every request but the bare page needs a per-start token (in the page's URL
fragment, which the browser never sends) and a loopback Host: a web page using
DNS rebinding, or a local process without the token, can neither read the
code and setup key nor steer the choice. (The kiosk's own DevTools port on
loopback sees the page, token included; it is the kiosk user's, who is this
user: nothing is hidden from it.)
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import socket
import subprocess  # nosec B404 - fixed argv
import threading
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from hadash_agent.discovery import (
    SERVICE_TYPES,
    merge_servers,
    named_servers,
    normalise,
    parse_records,
    resolve_ipv4,
)
from hadash_agent.logging import get_logger

log = get_logger(__name__)

SERVER_FILE = "server.json"
#: A server named when the screen was installed (the PC installer's
#: homeframe.server=URL): root's file, tried first. Still adopted only with
#: the setup key, like any server found.
SERVER_HINT = Path("/etc/hadash-agent/server-hint.json")
PIN_REQUEST = Path("/run/hadash/pin-request")
WIFI_REQUEST = Path("/run/hadash/wifi-request")
WIFI_RESULT = Path("/var/lib/hadash-update/wifi-result.json")
BROWSE_EVERY_S = 10
#: How long one server found on its own is taken without asking.
SEARCH_ALONE_S = 60
#: How long the page waits before it says "Nothing found yet" (the page counts:
#: it is told only how many searches have finished, `searches`).
NOTHING_YET_S = 10
CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


# --- the setup key (backend panels/setupkey.py: keep the two the same) ----------

SETUP_KEY_LENGTH = 8
SETUP_KEY_LIFE_S = 12 * 60
SALT_PREFIX = b"homeframe-setup-v1\x00"
SCRYPT = {"n": 2**15, "r": 8, "p": 1, "maxmem": 64 * 1024 * 1024, "dklen": 32}


def derive(key: str, nonce_hex: str) -> bytes:
    return hashlib.scrypt(key.encode("ascii"), salt=SALT_PREFIX + bytes.fromhex(nonce_hex), **SCRYPT)


def commitment(derived: bytes, url: str, src: str) -> str:
    message = b"commit\x00" + url.encode("ascii") + b"\x00" + src.encode("ascii")
    return hmac.new(derived, message, hashlib.sha256).hexdigest()


def _stream(key: bytes, iv: bytes, length: int) -> bytes:
    out = b""
    counter = 0
    while len(out) < length:
        out += hmac.new(key, iv + counter.to_bytes(4, "big"), hashlib.sha256).digest()
        counter += 1
    return out[:length]


def unseal(derived: bytes, sealed: object) -> dict[str, Any] | None:
    """The token and discovery secret the server sealed under `d` (backend
    setupkey.seal): MAC first, then decrypt. None when anything is off."""
    if not isinstance(sealed, dict):
        return None
    try:
        iv, ct = bytes.fromhex(str(sealed["iv"])), bytes.fromhex(str(sealed["ct"]))
        tag = str(sealed["mac"])
    except (KeyError, ValueError):
        return None
    if len(iv) != 16 or len(ct) > 4096:
        return None
    mac = hmac.new(derived, b"deliver-mac", hashlib.sha256).digest()
    if not hmac.compare_digest(hmac.new(mac, iv + ct, hashlib.sha256).hexdigest(), tag):
        return None
    enc = hmac.new(derived, b"deliver-enc", hashlib.sha256).digest()
    plain = bytes(a ^ b for a, b in zip(ct, _stream(enc, iv, len(ct)), strict=True))
    try:
        data = json.loads(plain)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def canonical_pem(pem: str) -> str | None:
    """The key rebuilt from its 32 bytes: the exact shape root accepts."""
    raw = raw_key(pem)
    if raw is None:
        return None
    body = base64.b64encode(bytes.fromhex("302a300506032b6570032100") + raw).decode()
    return f"-----BEGIN PUBLIC KEY-----\n{body}\n-----END PUBLIC KEY-----\n"


def route_source(url: str) -> str:
    """This screen's own IPv4 address on the route to `url` ("" when it
    cannot tell): the server compares it with where the start came from."""
    host = urlsplit(url).hostname or ""
    try:
        port = urlsplit(url).port or 80
        address = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_DGRAM)[0][4]
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(address)  # no packet is sent: only the route is chosen
            return str(probe.getsockname()[0])
    except (OSError, ValueError, IndexError):
        return ""


def raw_key(pem: str) -> bytes | None:
    """The 32 raw bytes of an ed25519 public key in PEM (SPKI), or None."""
    lines = [line.strip() for line in (pem or "").strip().splitlines()]
    if len(lines) != 3 or lines[0] != "-----BEGIN PUBLIC KEY-----" or lines[2] != "-----END PUBLIC KEY-----":
        return None
    try:
        der = base64.b64decode(lines[1], validate=True)
    except ValueError:
        return None
    prefix = bytes.fromhex("302a300506032b6570032100")
    if len(der) != 44 or not der.startswith(prefix):
        return None
    return der[12:]


def pin_tag(derived: bytes, pem: str, url: str) -> str | None:
    """Proof, by `d`, of the key and the address this screen will pin."""
    raw = raw_key(pem)
    if raw is None:
        return None
    return hmac.new(derived, b"pin\x00" + raw + url.encode("ascii"), hashlib.sha256).hexdigest()


@dataclass(frozen=True)
class SetupKey:
    """One pairing's setup key: shown on the screen, never sent."""

    key: str
    nonce: str
    derived: bytes
    url: str
    src: str = ""
    created: float = 0.0

    @classmethod
    def new(cls, url: str, src: str | None = None) -> SetupKey:
        key = "".join(secrets.choice(CROCKFORD) for _ in range(SETUP_KEY_LENGTH))
        nonce = secrets.token_hex(16)
        return cls(
            key=key, nonce=nonce, derived=derive(key, nonce), url=url,
            src=route_source(url) if src is None else src, created=time.monotonic(),
        )

    def fresh(self) -> bool:
        """Ten minutes to be adopted with, and two to collect: on this screen's
        clock, whatever a server says, so a server cannot stall to guess it."""
        return time.monotonic() - self.created <= SETUP_KEY_LIFE_S

    @property
    def shown(self) -> str:
        return f"{self.key[:4]}-{self.key[4:]}"

    def offer(self) -> dict[str, Any]:
        """What the server is told: the nonce, the address this screen dialed
        and the commitment to both. Never the key."""
        return {"setup": {"nonce": self.nonce, "url": self.url, "src": self.src,
                          "commit": commitment(self.derived, self.url, self.src)}}

    def proves(self, update_key: object, tag: object) -> bool:
        """Whether the adopting server was told this key (and binds this update key)."""
        if not isinstance(update_key, str) or not isinstance(tag, str) or not self.fresh():
            return False
        expected = pin_tag(self.derived, update_key, self.url)
        return expected is not None and hmac.compare_digest(expected, tag)


# --- finding servers ------------------------------------------------------------


def parse_servers(output: str) -> list[dict[str, Any]]:
    """{name, url} from `avahi-browse --parsable --resolve` output (IPv4 only,
    each address once), and `relay: True` for a server announced by a screen
    or Home Assistant on its behalf, at the address that announcement names
    (discovery.parse_records)."""
    return parse_records(output)


def browse(timeout: float = 8) -> list[dict[str, Any]]:
    out = ""
    for service in SERVICE_TYPES:
        try:
            out += subprocess.run(  # nosec B603 - fixed argv, no user input
                ["avahi-browse", "--parsable", "--resolve", "--terminate", service],
                capture_output=True, text=True, timeout=timeout, check=False,
            ).stdout or ""
        except (OSError, subprocess.TimeoutExpired):
            continue
    return parse_servers(out)


def healthy(url: str, timeout: float = 5) -> bool:
    try:
        with urllib.request.urlopen(f"{url}/healthz", timeout=timeout) as response:  # nosec B310 - http(s) only (normalize)
            return 200 <= response.status < 300
    except (OSError, ValueError):
        return False


def load_server(state_dir: Path, name: str = SERVER_FILE) -> str | None:
    try:
        url = json.loads((state_dir / name).read_text()).get("url")
    except (OSError, ValueError, AttributeError):
        return None
    return normalise(url) if isinstance(url, str) else None


def save_server(state_dir: Path, url: str) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    tmp = state_dir / f".{SERVER_FILE}.tmp"
    tmp.write_text(json.dumps({"url": url}))
    tmp.replace(state_dir / SERVER_FILE)


def forget_server(state_dir: Path) -> None:
    with contextlib.suppress(FileNotFoundError):
        (state_dir / SERVER_FILE).unlink()


def _write_private(path: Path, data: dict[str, Any]) -> bool:
    """A 0600 file renamed into place (what root reads: hadash-helper)."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.tmp")
        with contextlib.suppress(FileNotFoundError):
            tmp.unlink()
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as handle:
            json.dump(data, handle)
        tmp.replace(path)
        return True
    except OSError as exc:
        log.warning("root_request_failed", file=path.name, error=str(exc))
        return False


def request_pin(server: str, update_key: str, path: Path = PIN_REQUEST) -> bool:
    """Ask root to pin the adopting server (hadash-helper pin)."""
    return _write_private(path, {"server": server, "update_key": update_key})


# --- Wi-Fi ------------------------------------------------------------------------
#
# The agent lists networks and asks; root (hadash-helper `wifi`) checks the
# same rules again and writes the NetworkManager connection itself.


def valid_ssid(ssid: object) -> bool:
    if not isinstance(ssid, str) or not ssid or ssid != ssid.strip("\x00"):
        return False
    encoded = ssid.encode("utf-8", "surrogatepass")
    return 1 <= len(encoded) <= 32 and all(ch.isprintable() for ch in ssid)


def valid_psk(psk: object) -> bool:
    """Empty (an open network), 8-63 printable ASCII, or 64 hex digits."""
    if not isinstance(psk, str):
        return False
    if psk == "":
        return True
    if len(psk) == 64:
        return bool(re.fullmatch(r"[0-9A-Fa-f]{64}", psk))
    return 8 <= len(psk) <= 63 and all(" " <= ch <= "~" for ch in psk)


def online(route_file: str = "/proc/net/route") -> bool:
    """Whether this machine has a default route (IPv4): it is on a network."""
    try:
        lines = Path(route_file).read_text().splitlines()[1:]
    except OSError:
        return True  # cannot tell: do not get in the way
    for line in lines:
        fields = line.split()
        if len(fields) > 2 and fields[0] != "lo" and fields[1] == "00000000":
            return True
    return False


def _split_nmcli(line: str) -> list[str]:
    """`nmcli -t` fields: ':' separates, '\\:' and '\\\\' are escapes."""
    fields, current, escaped = [], [], False
    for ch in line:
        if escaped:
            current.append(ch)
            escaped = False
        elif ch == "\\":
            escaped = True
        elif ch == ":":
            fields.append("".join(current))
            current = []
        else:
            current.append(ch)
    fields.append("".join(current))
    return fields


def parse_networks(output: str) -> list[dict[str, Any]]:
    """{ssid, secure, signal} from `nmcli -t -f SSID,SECURITY,SIGNAL dev wifi
    list`: strongest first, each name once, hidden ones left out."""
    best: dict[str, dict[str, Any]] = {}
    for line in output.splitlines():
        fields = _split_nmcli(line)
        if len(fields) < 3 or not valid_ssid(fields[0]):
            continue
        try:
            signal = int(fields[2])
        except ValueError:
            signal = 0
        security = fields[1].strip()
        if "WPA" not in security and security not in ("", "--"):
            continue  # WEP and enterprise: not offered here
        if "802.1X" in security:
            continue
        entry = {"ssid": fields[0], "secure": security not in ("", "--"), "signal": signal}
        if fields[0] not in best or best[fields[0]]["signal"] < signal:
            best[fields[0]] = entry
    return sorted(best.values(), key=lambda n: -n["signal"])[:20]


def wifi_networks(run: Callable[..., Any] = subprocess.run) -> list[dict[str, Any]] | None:
    """The networks this screen sees, or None when it has no Wi-Fi to set."""
    if not shutil.which("nmcli"):
        return None
    try:
        devices = run(  # nosec B603 - fixed argv
            ["nmcli", "-t", "-f", "TYPE", "device"], capture_output=True, text=True, timeout=10, check=False
        ).stdout or ""
        if "wifi" not in devices.split():
            return None
        listed = run(  # nosec B603 - fixed argv
            ["nmcli", "-t", "-f", "SSID,SECURITY,SIGNAL", "device", "wifi", "list", "--rescan", "auto"],
            capture_output=True, text=True, timeout=20, check=False,
        ).stdout or ""
    except (OSError, subprocess.TimeoutExpired):
        return None
    return parse_networks(listed)


def request_wifi(ssid: str, psk: str, path: Path = WIFI_REQUEST) -> bool:
    if not (valid_ssid(ssid) and valid_psk(psk)):
        return False
    return _write_private(path, {"ssid": ssid, "psk": psk, "id": secrets.token_hex(16)})


def wifi_result(path: Path = WIFI_RESULT) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


# --- the page -------------------------------------------------------------------


class SetupState:
    """What the page shows. One lock: the HTTP thread reads, the agent writes."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._state: dict[str, Any] = {
            "stage": "searching", "servers": [], "searches": 0, "nothing_after_s": NOTHING_YET_S,
        }
        self._choice: str | None = None
        self._forget = False
        self._wifi: tuple[str, str] | None = None
        self.token = secrets.token_urlsafe(16)
        self.port = 0

    def update(self, **fields: Any) -> None:
        with self._lock:
            self._state.update(fields)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._state)

    def choose(self, url: str) -> None:
        with self._lock:
            self._choice = url

    def take_choice(self) -> str | None:
        with self._lock:
            choice, self._choice = self._choice, None
            return choice

    def has_choice(self) -> bool:
        with self._lock:
            return self._choice is not None

    def forget(self) -> None:
        with self._lock:
            self._forget = True

    def take_forget(self) -> bool:
        with self._lock:
            forget, self._forget = self._forget, False
            return forget

    def wants_forget(self) -> bool:
        with self._lock:
            return self._forget

    def ask_wifi(self, ssid: str, psk: str) -> None:
        with self._lock:
            self._wifi = (ssid, psk)

    def take_wifi(self) -> tuple[str, str] | None:
        with self._lock:
            wifi, self._wifi = self._wifi, None
            return wifi


_PAGE = (Path(__file__).with_name("setup.html")).read_text
_BODY_LIMIT = 2048


class _Handler(BaseHTTPRequestHandler):
    state: SetupState

    def log_message(self, *_args: Any) -> None:  # quiet: the journal has the agent's own
        return

    def _send(self, code: int, body: bytes, kind: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _loopback_host(self) -> bool:
        """DNS rebinding: a page from elsewhere reaches us under its own name."""
        port = self.server.server_address[1]
        return self.headers.get("Host", "") in (f"127.0.0.1:{port}", f"localhost:{port}")

    def _allowed(self) -> bool:
        return self._loopback_host() and secrets.compare_digest(
            self.headers.get("X-Setup-Token", ""), self.state.token
        )

    def do_GET(self) -> None:
        if not self._loopback_host():
            self._send(403, b"", "text/plain")
        elif self.path == "/":
            self._send(200, _PAGE().encode(), "text/html; charset=utf-8")
        elif self.path == "/state" and self._allowed():
            self._send(200, json.dumps(self.state.snapshot()).encode(), "application/json")
        elif self.path == "/state":
            self._send(403, b"", "text/plain")
        else:
            self._send(404, b"", "text/plain")

    def _body(self) -> dict[str, Any] | None:
        try:
            length = max(0, min(int(self.headers.get("Content-Length", "0")), _BODY_LIMIT))
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return None
        return body if isinstance(body, dict) else None

    def do_POST(self) -> None:
        if not self._allowed():
            self._send(403, b"", "text/plain")
            return
        body = self._body()
        ok = False
        if body is not None and self.path == "/choose":
            url = normalise(str(body.get("url", "")))
            if url is not None:
                self.state.choose(url)
                ok = True
        elif body is not None and self.path == "/forget":
            self.state.forget()
            ok = True
        elif body is not None and self.path == "/wifi":
            ssid, psk = body.get("ssid"), body.get("psk", "")
            if valid_ssid(ssid) and valid_psk(psk):
                self.state.ask_wifi(ssid, psk)
                ok = True
        else:
            self._send(404, b"", "text/plain")
            return
        self._send(200 if ok else 400, json.dumps({"ok": ok}).encode(), "application/json")


def serve(state: SetupState, port: int = 0) -> ThreadingHTTPServer:
    """The page, on loopback, on a port the kernel picks unless told."""
    handler = type("SetupHandler", (_Handler,), {"state": state})
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    state.port = server.server_address[1]
    threading.Thread(target=server.serve_forever, name="setup-page", daemon=True).start()
    return server


def page_url(state: SetupState) -> str:
    return f"http://127.0.0.1:{state.port}/#{state.token}"


class WifiDesk:
    """Lists networks while offline, and hands the person's choice to root."""

    def __init__(
        self,
        state: SetupState,
        *,
        networks: Callable[[], list[dict[str, Any]] | None] = wifi_networks,
        ask: Callable[[str, str], bool] = request_wifi,
        result: Callable[[], dict[str, Any] | None] = wifi_result,
        is_online: Callable[[], bool] = online,
    ) -> None:
        self._state = state
        self._networks = networks
        self._ask = ask
        self._result = result
        self._online = is_online
        self._asked: str | None = None

    def tick(self) -> None:
        wanted = self._state.take_wifi()
        if wanted:
            ssid, psk = wanted
            if self._ask(ssid, psk):
                self._asked = ssid
                self._state.update(wifi_status=f"Connecting to {ssid}…", wifi_error="")
                log.info("setup_wifi_asked")
            else:
                self._state.update(wifi_error="That network name or password is not one Wi-Fi accepts.")
        if self._asked:
            done = self._result() or {}
            if done.get("ssid") == self._asked and "ok" in done:
                if done["ok"]:
                    self._state.update(wifi_status=f"Connected to {self._asked}.", wifi_error="")
                else:
                    self._state.update(
                        wifi_status="",
                        wifi_error=f"Could not join {self._asked}. Check the password and try again.",
                    )
                self._asked = None
        if self._online():
            self._state.update(offline=False)
            return
        found = self._networks()
        self._state.update(offline=found is not None, networks=found or [])


def _look(
    browse: Callable[[], list[dict[str, Any]]],
    named: Callable[[], list[dict[str, Any]]] | None,
) -> list[dict[str, Any]]:
    """One search: the announcements, and (quietly, at the same time) the
    names. Announced ones first."""
    extra: list[dict[str, Any]] = []

    def ask() -> None:
        try:
            extra.extend(named() if named is not None else [])
        except Exception as exc:  # noqa: BLE001 - a resolver's trouble is not the search's
            log.debug("setup_names_failed", error=str(exc)[:120])

    worker = threading.Thread(target=ask, name="setup-names", daemon=True)
    worker.start()
    found = list(browse())
    worker.join(6)
    return found + list(extra)


def find_server(
    state: SetupState,
    *,
    show: Callable[[str], bool],
    notify: Callable[[str], None],
    stop: Callable[[], bool],
    browse: Callable[[], list[dict[str, Any]]] = browse,
    healthy: Callable[[str], bool] = healthy,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    rejected: set[str] | None = None,
    wifi: WifiDesk | None = None,
    named: Callable[[], list[dict[str, Any]]] | None = None,
    resolve: Callable[[str], str | None] | None = None,
) -> str | None:
    """The server this screen pairs with: the only one found, or the one
    chosen on the screen. None when stopped. A server in `rejected` (one that
    failed to prove itself, or "Not this Homeframe") is not offered again.

    `named` adds the servers found by name (discovery.named_servers), and
    `resolve` tells two addresses of one server apart from two servers
    (discovery.merge_servers); `find_anywhere` is this with both.
    """
    rejected = rejected if rejected is not None else set()
    shown = False
    started = clock()
    searches = 0
    while not stop():
        notify("WATCHDOG=1")
        if not shown:
            shown = bool(show(page_url(state)))
        if wifi is not None:
            wifi.tick()
        chosen = state.take_choice()
        if chosen:
            if healthy(chosen):
                log.info("setup_server_chosen", server=chosen)
                state.update(error="")
                return chosen
            state.update(stage="choose", error=f"Homeframe did not answer at {chosen}.")
            continue
        answering = [s for s in _look(browse, named) if healthy(s["url"])]
        found = [
            {"name": s["name"], "url": s["url"]}
            for s in merge_servers(answering, resolve or (lambda _host: None))
            if s["url"] not in rejected
        ]
        searches += 1
        searching = state.snapshot().get("stage") == "searching"
        if len(found) == 1 and searching:
            log.info("setup_server_found", server=found[0]["url"])
            state.update(server_name=found[0]["name"])
            return found[0]["url"]
        # Several: the person picks. None for a minute: the address box (the
        # page offers it from the start; from here it is all the page shows).
        if len(found) > 1 or clock() - started >= SEARCH_ALONE_S:
            state.update(stage="choose")
        state.update(servers=found, searches=searches)
        notify("STATUS=Looking for Homeframe on the network")
        for _ in range(BROWSE_EVERY_S):
            if stop() or state.has_choice():
                break
            if wifi is not None:
                wifi.tick()
            sleep(1)
    return None


def find_anywhere(state: SetupState, **kwargs: Any) -> str | None:
    """`find_server` as a screen runs it: announcements, relayed ones, and the
    conventional names, each server once."""
    kwargs.setdefault("named", named_servers)
    kwargs.setdefault("resolve", resolve_ipv4)
    return find_server(state, **kwargs)


def adopt_from_image(
    state_dir: Path,
    *,
    show: Callable[[str], bool],
    notify: Callable[[str], None],
    stop: Callable[[], bool],
    adoption: Callable[..., Any],
    state: SetupState | None = None,
    find: Callable[..., str | None] = find_anywhere,
    pin: Callable[[str, str], bool] = request_pin,
    wifi: WifiDesk | None = None,
    hint_file: Path | None = SERVER_HINT,
    healthy_check: Callable[[str], bool] = healthy,
) -> dict[str, Any] | None:
    """Find the server, show the code and a setup key, and keep the adoption
    only when the server proves it was told the setup key. `adoption` makes an
    adopt.Adoption (server, show=, notify=, code_page=, start_body=)."""
    state = state or SetupState()
    rejected: set[str] = set()

    def reject(server: str, why: str) -> None:
        rejected.add(server)
        forget_server(state_dir)
        state.update(stage="choose", error=why, code="", setup_key="")

    # Every start looks again (nothing found before is trusted): a server
    # chosen once, by a person or by being the only one, is not chosen for
    # the next boot as well.
    forget_server(state_dir)
    hint = load_server(hint_file.parent, hint_file.name) if hint_file else None
    while not stop():
        if hint and hint not in rejected and healthy_check(hint):
            server = hint
        else:
            server = find(state, show=show, notify=notify, stop=stop, rejected=rejected, wifi=wifi)
        if not server:
            return None
        save_server(state_dir, server)
        name = state.snapshot().get("server_name") or server.split("://", 1)[-1]
        current: dict[str, SetupKey] = {}

        def start_body(
            current: dict[str, SetupKey] = current, server: str = server
        ) -> dict[str, Any]:
            # A new setup key for every code: a guess at one is worth nothing
            # once that code is gone.
            current["key"] = SetupKey.new(server)
            return current["key"].offer()

        def code_page(
            started: dict[str, Any], name: str = name, current: dict[str, SetupKey] = current
        ) -> str:
            state.update(
                stage="code",
                code=str(started.get("code", ""))[:16],
                setup_key=current["key"].shown,
                server_name=str(started.get("server_name") or name)[:63],
                error="",
            )
            return page_url(state)

        attempt = adoption(
            server, show=show, notify=notify, code_page=code_page, start_body=start_body
        )
        delivered = attempt.run(stop=lambda: stop() or state.wants_forget())
        if state.take_forget():
            attempt.cancel()
            log.info("setup_server_refused_by_person", server=server)
            reject(server, "Choose your Homeframe, or type its address.")
            continue
        if not delivered:
            return None
        key = current.get("key")
        update_key = delivered.pop("update_key", None)
        tag = delivered.pop("pin_tag", None)
        sealed = delivered.pop("sealed", None)
        opened = unseal(key.derived, sealed) if key is not None else None
        pem = canonical_pem(update_key) if isinstance(update_key, str) else None
        if (
            key is None
            or pem is None
            or not key.proves(update_key, tag)
            or not opened
            or not isinstance(opened.get("token"), str)
            or not opened["token"]
        ):
            # Adopted by a server that never saw this screen's setup key: keep
            # nothing it sent (not its token either).
            log.warning("setup_server_unproven", server=server)
            reject(
                server,
                "That Homeframe could not prove it is the one you set this screen up with. Choose again.",
            )
            continue
        delivered["device_token"] = opened["token"]
        if isinstance(opened.get("discovery_secret"), str):
            delivered["discovery_secret"] = opened["discovery_secret"]
        pin(server, pem)
        # Kept beside the token, so a pin request lost (a power cut before
        # root read it) is asked again at the next start (__main__).
        delivered["pinned_key"] = pem
        return delivered
    return None
