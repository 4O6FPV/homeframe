"""A screen from a Homeframe image: get online, find the server, be adopted.

The image carries no server and no key (install.sh --image --pair). At the
first start the agent:

1. **gets online.** With no network and a Wi-Fi radio, the screen lists the
   networks it sees and asks for the password with its own on-screen keyboard;
   root writes the connection (hadash-helper `wifi`). A network that does not
   announce its name is typed on the same keys ("My network is not listed",
   #233). Where the radio has no
   Wi-Fi country and no network in range announces one, the page offers the
   list of countries (#254).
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

A screen installed for one server (the admin's one line, `--pair` with the
server's address) shows its code on the same page (`adopt_configured`, #252):
no search, no setup key, and when that server does not answer the page says
so in words and keeps trying, where the server's own code page was a blank
one for as long as it could not load. On a screen from an image the same
words go up when the server it found stops answering. With no network at all
it gets online the same way as a screen from an image: the same Wi-Fi pages,
the same desk (`WifiDesk`), the same request to root (#254).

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
import unicodedata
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
#: What root says about the Wi-Fi country (hadash-helper `wifi_country`).
WIFI_COUNTRY = Path("/var/lib/hadash-update/wifi-country.json")
#: The countries there are and their names (tzdata), the ones the radio has
#: rules for (wireless-regdb), and what says where this screen may be.
ISO3166 = Path("/usr/share/zoneinfo/iso3166.tab")
REGDB = Path("/lib/firmware/regulatory.db")
ZONE_TAB = Path("/usr/share/zoneinfo/zone.tab")
LOCALTIME = Path("/etc/localtime")
LOCALE_FILE = Path("/etc/default/locale")
#: How often root is asked what the Wi-Fi country is, while none is set.
COUNTRY_ASK_EVERY_S = 30
#: How many looks in a row must find no Wi-Fi before the page says "plug in a
#: network cable" (one look that timed out is not a screen without Wi-Fi).
NO_WIFI_LOOKS = 3
#: How long the list stays empty, radio on, before the page says no networks
#: were found (NetworkManager's first scan takes a few seconds).
NO_NETWORKS_AFTER_S = 20
BROWSE_EVERY_S = 10
#: How long one server found on its own is taken without asking.
SEARCH_ALONE_S = 60
#: How long the page waits before it says "Nothing found yet" (the page counts:
#: it is told only how many searches have finished, `searches`).
NOTHING_YET_S = 10
#: How often root is asked to turn a switched-off Wi-Fi radio on.
RADIO_ASK_EVERY_S = 20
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


def wifi_radio(run: Callable[..., Any] = subprocess.run) -> bool | None:
    """Whether the Wi-Fi radio is switched on (NetworkManager's word), or None
    when it cannot be told. A Raspberry Pi OS card written without Imager's
    settings starts with it off: no country was set."""
    try:
        said = (run(  # nosec B603 B607 - fixed argv
            ["nmcli", "-t", "-f", "WIFI", "radio"], capture_output=True, text=True, timeout=10, check=False
        ).stdout or "").strip()
    except (OSError, subprocess.TimeoutExpired):
        return None
    return {"enabled": True, "disabled": False}.get(said)


def wifi_joining(run: Callable[..., Any] = subprocess.run) -> str:
    """The name of the Wi-Fi connection NetworkManager is bringing up right
    now ("" for none): the one Raspberry Pi Imager wrote, at a first start."""
    try:
        devices = run(  # nosec B603 B607 - fixed argv
            ["nmcli", "-t", "-f", "TYPE,STATE,CONNECTION", "device"],
            capture_output=True, text=True, timeout=10, check=False,
        ).stdout or ""
    except (OSError, subprocess.TimeoutExpired):
        return ""
    for line in devices.splitlines():
        fields = _split_nmcli(line)
        if len(fields) >= 3 and fields[0] == "wifi" and fields[1].startswith("connecting"):
            # cloud-init's netplan names it "netplan-wlan0-<ssid>".
            name = re.sub(r"^netplan-[^-]+-", "", fields[2])
            return name[:32] if valid_ssid(name) else ""
    return ""


def request_radio(path: Path = WIFI_REQUEST) -> bool:
    """Ask root to turn the Wi-Fi radio on (hadash-helper `wifi`)."""
    return _write_private(path, {"radio": "on", "id": secrets.token_hex(16)})


def request_wifi(ssid: str, psk: str, path: Path = WIFI_REQUEST, *, hidden: bool = False) -> bool:
    """Ask root to join a network (hadash-helper `wifi`). `hidden`: its name
    was typed on the screen, for a network that does not announce it."""
    if not (valid_ssid(ssid) and valid_psk(psk)):
        return False
    body: dict[str, Any] = {"ssid": ssid, "psk": psk, "id": secrets.token_hex(16)}
    if hidden:
        body["hidden"] = True
    return _write_private(path, body)


def wifi_result(path: Path = WIFI_RESULT) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


# The Wi-Fi country (#254). The radio of a card written without Imager's
# settings has none, and keeps to the channels allowed everywhere. Root sets
# it from what the networks announce when one is joined; where none in range
# announces a country (or the person's network is on a channel the radio
# keeps off until it has one), the page offers the list and root sets the one
# picked, the same way (hadash-helper `_keep_country`). The agent may not ask
# the kernel itself (no netlink in its unit): root answers in a file.

#: Names a person looks for, where tzdata's differ: its short forms
#: ("Korea (South)", "St Lucia", "Turks & Caicos Is") written out as people
#: say them, and filed under the letter they look under. Kept by hand, and
#: only for codes tzdata lists: a code not here keeps tzdata's name.
_COUNTRY_NAMES = {
    "AG": "Antigua and Barbuda",
    "AS": "American Samoa",
    "BA": "Bosnia and Herzegovina",
    "BL": "Saint Barthélemy",
    "BQ": "Caribbean Netherlands",
    "CD": "Congo (Democratic Republic)",
    "CF": "Central African Republic",
    "CG": "Congo (Republic)",
    "GB": "United Kingdom",
    "GS": "South Georgia and South Sandwich Islands",
    "HM": "Heard and McDonald Islands",
    "KN": "Saint Kitts and Nevis",
    "KP": "North Korea",
    "KR": "South Korea",
    "LC": "Saint Lucia",
    "MF": "Saint Martin (French)",
    "PM": "Saint Pierre and Miquelon",
    "SH": "Saint Helena",
    "SJ": "Svalbard and Jan Mayen",
    "ST": "São Tomé and Príncipe",
    "SX": "Sint Maarten (Dutch)",
    "TC": "Turks and Caicos Islands",
    "TF": "French Southern Territories",
    "TT": "Trinidad and Tobago",
    "UM": "U.S. Outlying Islands",
    "VC": "Saint Vincent and the Grenadines",
    "VG": "British Virgin Islands",
    "VI": "U.S. Virgin Islands",
    "WF": "Wallis and Futuna",
    "WS": "Samoa",
}
#: An installer's own defaults say nothing about where the screen is.
_DEFAULT_LOCALES = ("en_GB", "en_US", "C", "POSIX")
_DEFAULT_ZONE = ("Europe/London", "en_GB")


def valid_country(code: object) -> bool:
    return isinstance(code, str) and re.fullmatch(r"[A-Z]{2}", code) is not None


def country_names(path: Path | None = None) -> dict[str, str]:
    """{code: name} from tzdata's list of countries; {} when it cannot be read."""
    names: dict[str, str] = {}
    try:
        lines = (path or ISO3166).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return names
    for line in lines:
        code, _, name = line.partition("\t")
        name = " ".join(name.split())
        if valid_country(code) and name and all(ch.isprintable() for ch in name):
            names[code] = _COUNTRY_NAMES.get(code, name[:40])
    return names


def regdb_countries(path: Path | None = None) -> set[str] | None:
    """The countries the radio has rules for (wireless-regdb's regulatory.db:
    a header of two 32-bit words, then one record a country, its code and a
    pointer, until a pointer of zero). None when the file is not that."""
    try:
        with (path or REGDB).open("rb") as handle:
            data = handle.read(64 * 1024)
    except OSError:
        return None
    if len(data) < 12 or data[:4] != b"RGDB":
        return None
    found: set[str] = set()
    for at in range(8, len(data) - 3, 4):
        if data[at + 2 : at + 4] == b"\x00\x00":
            break
        code = data[at : at + 2].decode("ascii", "replace")
        if valid_country(code):
            found.add(code)
    return found or None


def _letter(name: str) -> str:
    """The letter a name is filed under: its first, without its accent."""
    for ch in unicodedata.normalize("NFKD", name).upper():
        if "A" <= ch <= "Z":
            return ch
    return "#"


def zone_country(localtime: Path | None = None, zone_tab: Path | None = None) -> tuple[str, str]:
    """(time zone, the country that zone is in), each "" when unknown."""
    try:
        target = os.readlink(localtime or LOCALTIME)
    except OSError:
        return "", ""
    zone = target.split("zoneinfo/", 1)[-1] if "zoneinfo/" in target else ""
    if not zone:
        return "", ""
    try:
        lines = (zone_tab or ZONE_TAB).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return zone, ""
    for line in lines:
        fields = line.split("\t")
        if len(fields) >= 3 and fields[2] == zone and valid_country(fields[0]):
            return zone, fields[0]
    return zone, ""


def locale_country(path: Path | None = None) -> tuple[str, str]:
    """(locale, its country) from the system's language setting, as
    ("de_DE", "DE"); each "" when unknown."""
    try:
        lines = (path or LOCALE_FILE).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return "", ""
    for line in lines:
        found = re.fullmatch(r'\s*LANG="?([A-Za-z]{2,3}(?:_([A-Z]{2}))?)(?:[.@"].*)?', line)
        if found:
            return found.group(1), found.group(2) or ""
    return "", ""


def suggested_countries(zone: tuple[str, str], locale: tuple[str, str]) -> list[str]:
    """The countries this screen is probably in, likeliest first: where its
    time zone is, then its language's. A setting still at an installer's
    default (Raspberry Pi OS starts as Europe/London and en_GB whoever writes
    the card) is no hint."""
    out: list[str] = []
    if zone[1] and (zone[0], locale[0]) != _DEFAULT_ZONE:
        out.append(zone[1])
    if locale[1] and locale[0] not in _DEFAULT_LOCALES and locale[1] not in out:
        out.append(locale[1])
    return out


def country_choices() -> dict[str, Any]:
    """What the page's list of countries is drawn from: [code, name, letter]
    by name, only those the radio has rules for (all of tzdata's when that
    cannot be read), and the suggested ones first."""
    names = country_names()
    ruled = regdb_countries()
    listed = sorted(
        ([code, name, _letter(name)] for code, name in names.items() if ruled is None or code in ruled),
        key=lambda c: unicodedata.normalize("NFKD", c[1]).casefold(),
    )
    offered = {c[0] for c in listed}
    suggested = [c for c in suggested_countries(zone_country(), locale_country()) if c in offered]
    return {"countries": listed, "suggested": suggested}


def request_country(country: str = "", path: Path = WIFI_REQUEST) -> str:
    """Ask root what the Wi-Fi country is, and with `country` to set it
    (hadash-helper `wifi_country`). The request's id, or "" when it could not
    be written: root's answer carries it."""
    if country and not valid_country(country):
        return ""
    ask_id = secrets.token_hex(16)
    return ask_id if _write_private(path, {"country": country, "id": ask_id}) else ""


def wifi_country(path: Path = WIFI_COUNTRY) -> dict[str, Any] | None:
    return wifi_result(path)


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
        self._wifi: tuple[str, str, bool] | None = None
        self._country: str | None = None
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

    def ask_wifi(self, ssid: str, psk: str, hidden: bool = False) -> None:
        """`hidden`: the name was typed (a network that does not announce it)."""
        with self._lock:
            self._wifi = (ssid, psk, hidden)

    def take_wifi(self) -> tuple[str, str, bool] | None:
        with self._lock:
            wifi, self._wifi = self._wifi, None
            return wifi

    def ask_country(self, country: str) -> None:
        with self._lock:
            self._country = country

    def take_country(self) -> str | None:
        with self._lock:
            country, self._country = self._country, None
            return country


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
        elif self.path == "/countries" and self._allowed():
            self._send(200, json.dumps(country_choices()).encode(), "application/json")
        elif self.path in ("/state", "/countries"):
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
                self.state.ask_wifi(ssid, psk, body.get("hidden") is True)
                ok = True
        elif body is not None and self.path == "/country":
            country = body.get("country")
            if valid_country(country) and country in country_names():
                self.state.ask_country(country)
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
        radio: Callable[[], bool | None] = wifi_radio,
        radio_on: Callable[[], bool] = request_radio,
        joining: Callable[[], str] = wifi_joining,
        clock: Callable[[], float] = time.monotonic,
        country: Callable[[], dict[str, Any] | None] = wifi_country,
        ask_country: Callable[[str], str] = request_country,
        names: Callable[[], dict[str, str]] = country_names,
    ) -> None:
        self._state = state
        self._networks = networks
        self._ask = ask
        self._result = result
        self._online = is_online
        self._radio = radio
        self._radio_on = radio_on
        self._joining = joining
        self._clock = clock
        self._country = country
        self._ask_country = ask_country
        self._names = names
        self._asked: str | None = None
        self._asked_hidden = False
        self._radio_asked: float | None = None
        self._empty_since: float | None = None
        self._no_wifi = 0
        #: The Wi-Fi country: the requests root has not answered yet (only an
        #: answer to one of this start's counts: the file outlives a restart),
        #: the country being set and its request, and when root was last asked.
        self._country_ids: set[str] = set()
        self._country_wanted: tuple[str, str] | None = None
        self._country_asked: float | None = None
        self._country_settled = False

    def _country_tick(self, busy: bool) -> None:
        """Ask root what the Wi-Fi country is (now, and again while none is
        set: the networks in range change), and tell the page: the country,
        whether to offer the list (`wifi_country_ask`: none set, none
        announced) and whether the one set may be changed here
        (`wifi_country_ours`). `busy`: root has another request this second."""
        told = self._country() or {}
        if told.get("id") in self._country_ids:
            self._country_ids.clear()
            code = told.get("country") if valid_country(told.get("country")) else ""
            known = told.get("known") is True
            ours = known and told.get("ours") is True
            name = self._names().get(code, code) if code else ""
            self._state.update(
                wifi_country=code, wifi_country_name=name, wifi_country_ours=bool(code) and ours,
                wifi_country_ask=known and not code and not told.get("heard"),
            )
            # Set by Imager or raspi-config: nothing more to ask about.
            self._country_settled = known and bool(code) and not ours
            if self._country_wanted and told.get("id") == self._country_wanted[1]:
                if code == self._country_wanted[0]:
                    self._state.update(wifi_status=f"Wi-Fi country set to {name}.", wifi_error="")
                else:
                    self._state.update(wifi_status="", wifi_error="The Wi-Fi country could not be set.")
                self._country_wanted = None
        now = self._clock()
        due = self._country_asked is None or now - self._country_asked >= COUNTRY_ASK_EVERY_S
        if busy or self._country_settled or self._country_wanted or not due:
            return
        self._country_asked = now
        ask_id = self._ask_country("")
        if ask_id:
            self._country_ids.add(ask_id)

    def tick(self) -> None:
        wanted = self._state.take_wifi()
        busy = bool(wanted)
        if wanted:
            ssid, psk, hidden = wanted
            if self._ask(ssid, psk, hidden=True) if hidden else self._ask(ssid, psk):
                self._asked = ssid
                self._asked_hidden = hidden
                self._state.update(
                    wifi_status=f"Connecting to {ssid}… This can take up to a minute.", wifi_error=""
                )
                log.info("setup_wifi_asked")
            else:
                self._state.update(wifi_error="That network name or password is not one Wi-Fi accepts.")
        picked = None if wanted else self._state.take_country()
        if picked:
            busy = True
            ask_id = self._ask_country(picked)
            if ask_id:
                self._country_ids.add(ask_id)
                self._country_wanted = (picked, ask_id)
                self._state.update(wifi_status="Setting the Wi-Fi country…", wifi_error="")
                log.info("setup_wifi_country_asked", country=picked)
            else:
                self._state.update(wifi_error="The Wi-Fi country could not be set.")
        if self._asked:
            done = self._result() or {}
            if done.get("ssid") == self._asked and "ok" in done:
                if done["ok"]:
                    self._state.update(wifi_status=f"Connected to {self._asked}.", wifi_error="")
                else:
                    self._state.update(
                        wifi_status="",
                        # A typed name can be wrong too: nothing listed it.
                        wifi_error=(
                            f"Could not connect to {self._asked}. Check the "
                            f"{'name and the password' if self._asked_hidden else 'password'}, "
                            "or move this screen closer to your router."
                        ),
                    )
                self._asked = None
        if self._online():
            self._no_wifi = 0
            self._state.update(offline=False, no_wifi=False)
            return
        found = self._networks()
        off = False
        if found is not None and not found and not wanted and self._radio() is False:
            # Wi-Fi is there but switched off (a card written without Imager's
            # settings): root turns it on. Asked again if it has not taken.
            off = True
            now = self._clock()
            if not busy and (self._radio_asked is None or now - self._radio_asked >= RADIO_ASK_EVERY_S):
                self._radio_asked = now
                busy = True
                if self._radio_on():
                    log.info("setup_wifi_radio_asked")
        if found is None:
            self._no_wifi += 1
        else:
            self._no_wifi = 0
            if not off:
                self._country_tick(busy)
        if found or off or found is None:
            self._empty_since = None
        elif self._empty_since is None:
            self._empty_since = self._clock()
        self._state.update(
            offline=found is not None, networks=found or [], wifi_off=off,
            wifi_joining=self._joining() if found is not None else "",
            # The radio is on and has heard nothing for a while.
            wifi_none=self._empty_since is not None
            and self._clock() - self._empty_since >= NO_NETWORKS_AFTER_S,
            # No network and no Wi-Fi to set: a cable is the only way on.
            no_wifi=self._no_wifi >= NO_WIFI_LOOKS,
        )


def kiosk_watch(kiosk: Any, state_dir: Path) -> Callable[[], None]:
    """What `find_server` calls once a search while it waits: a kiosk whose
    labwc is killed at every start is switched to cage (compositor.py, #189).

    The adopted agent does this from its reports; a screen from an image has
    not been adopted yet, and with no compositor there is no setup page to be
    adopted from: it would sit on a dark screen for good.
    """
    from hadash_agent.backlight import wayland_compositor
    from hadash_agent.compositor import Fallback

    fallback = Fallback(state_dir)
    fallback.expire()

    def look() -> None:
        try:
            if kiosk.is_alive():
                fallback.note_working(wayland_compositor())
            else:
                fallback.consider(kiosk.crash_loop())
        except Exception as exc:  # noqa: BLE001 - a watch's trouble is not the setup's
            log.debug("setup_kiosk_watch_failed", error=str(exc)[:120])

    return look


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
    watch: Callable[[], None] | None = None,
) -> str | None:
    """The server this screen pairs with: the only one found, or the one
    chosen on the screen. None when stopped. A server in `rejected` (one that
    failed to prove itself, or "Not this Homeframe") is not offered again.
    `watch` is called once a search (`kiosk_watch`).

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
        if watch is not None:
            watch()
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
            if not shown:
                # The browser was not up yet (a Pi 3 takes its time): the page
                # goes on it the second it is, not a whole search later.
                shown = bool(show(page_url(state)))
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


def _address(server: str) -> str:
    return server.split("://", 1)[-1].rstrip("/")[:63]


def page_teller(
    state: SetupState, server: str, *, is_online: Callable[[], bool] | None = None
) -> Callable[[str, bool], None]:
    """What adopt.Adoption tells the page after each call to the server
    (`server_state=`): it answered, it cannot be reached, it refused."""
    address = _address(server)
    is_online = is_online or online

    def tell(reach: str, code_up: bool) -> None:
        if reach == "ok":
            state.update(unreachable=False)
        elif code_up:
            # The code stays: it may still be good when the server is back.
            state.update(unreachable=True, server=address)
        else:
            # No code to show (none yet, or the last one ran out unanswered).
            state.update(
                stage="refused" if reach == "refused" else "unreachable",
                server=address,
                no_network=not is_online(),
                unreachable=False,
                code="",
                setup_key="",
            )

    return tell


def adopt_configured(
    server: str,
    *,
    state: SetupState,
    show: Callable[[str], bool],
    notify: Callable[[str], None],
    stop: Callable[[], bool],
    adoption: Callable[..., Any],
    wifi: WifiDesk | None = None,
) -> dict[str, Any] | None:
    """A screen installed for `server`: the agent's page goes up at once
    ("Connecting to Homeframe at ..."), then the code when the server gives
    one, and plain words whenever it does not answer. With `wifi`, a screen
    with no network at all lists the Wi-Fi networks it sees on the same page,
    as a screen from an image does (#254): the desk is looked at once a
    second, beside the adoption."""
    address = _address(server)
    state.update(stage="connecting", server=address, fixed=True)
    done = threading.Event()

    def desk(wifi: WifiDesk) -> None:
        while not (done.is_set() or stop()):
            try:
                wifi.tick()
            except Exception as exc:  # noqa: BLE001 - the desk's trouble is not the adoption's
                log.debug("setup_wifi_desk_failed", error=str(exc)[:120])
            done.wait(1)

    if wifi is not None:
        threading.Thread(target=desk, args=(wifi,), name="setup-wifi", daemon=True).start()

    def code_page(started: dict[str, Any]) -> str:
        state.update(
            stage="code",
            code=str(started.get("code", ""))[:16],
            setup_key="",
            server_name=address,
            unreachable=False,
            error="",
        )
        return page_url(state)

    try:
        return adoption(
            server,
            show=show,
            notify=notify,
            code_page=code_page,
            waiting_page=lambda: page_url(state),
            server_state=page_teller(state, server),
        ).run(stop=stop)
    finally:
        done.set()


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
    watch: Callable[[], None] | None = None,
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
            extra: dict[str, Any] = {"watch": watch} if watch is not None else {}
            server = find(
                state, show=show, notify=notify, stop=stop, rejected=rejected, wifi=wifi, **extra
            )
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
                unreachable=False,
                error="",
            )
            return page_url(state)

        attempt = adoption(
            server, show=show, notify=notify, code_page=code_page, start_body=start_body,
            server_state=page_teller(state, server),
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
