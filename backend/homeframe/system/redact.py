"""The redactor: what a problem report must never carry, swapped for placeholders.

A problem report (system/report.py) is built from the server's own log lines,
its screens' crash traces and their health, and an owner downloads it or
pastes it into a public GitHub issue. Everything that identifies the house is
replaced before anybody sees the preview, so the preview is exactly what
leaves:

- the house's own words: the names of its people, accounts, rooms, screens and
  TVs, and any word the owner adds (one per line, the same format as the
  project's private-words deny-list, `parse_word_list`);
- secrets: `token=…`, `password: …`, `Authorization: Bearer …`, JWTs, long
  hex or base64 strings;
- addresses: URLs, e-mail addresses, host names, IPv4 and IPv6 addresses,
  MAC addresses, home directories, map coordinates, phone numbers;
- Home Assistant entity ids (`light.kitchen_ceiling` → `light.<entity-1>`:
  the domain says what kind of thing failed, the rest is the house's);
- UUIDs.

The same value always becomes the same placeholder within one report
(`<ip-1>` is the same address every time it appears), so a reader can still
follow "it lost <ip-2>, then found it again".

Order matters, and is fixed: secrets, whole URLs, e-mails, host names and
entity ids first (a name inside them is hidden with them), then the house's
words, then the rest. A
placeholder is never looked at again, so a later pass cannot unpick it.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

#: What a placeholder looks like. Nothing a pass matches can contain `<` or `>`.
PLACEHOLDER = re.compile(r"<[a-z]+-\d+>")
# Placeholders, and the JSON escapes `\n` `\r` `\t` a log line's detail may
# carry as text: no pattern looks across them, and each counts as an edge, so
# "x\nKim left" still finds "Kim".
_SPLIT = re.compile(r"(<[a-z]+-\d+>|\\[nrt])")

#: Keys whose values are dropped whole, wherever they appear in a structure.
SENSITIVE_KEYS = frozenset(
    {
        "token",
        "access_token",
        "refresh_token",
        "long_lived_token",
        "device_token",
        "password",
        "password_hash",
        "passwd",
        "secret",
        "client_secret",
        "pin",
        "pin_hash",
        "api_key",
        "apikey",
        "authorization",
        "cookie",
        "set_cookie",
        "session",
        "csrf_token",
        "dsn",
        "signature",
        "private_key",
        "latitude",
        "longitude",
        "lat",
        "lon",
        "lng",
        "gps",
        "ssid",
        "psk",
    }
)
_SECRET = "<secret>"  # noqa: S105 - the placeholder, not a password

# A label, its `:` or `=` (or URL-encoded `%3D`), quotes around either, plain
# or JSON-escaped.
_SEP = r"((?:\\?[\"'])?\s*(?:[:=]|%3[Dd])\s*(?:\\?[\"'])?)"
# key: value / key=value (the label is kept, the value goes).
_KV = re.compile(
    r"(?i)(?<![A-Za-z0-9])"
    r"((?:x-)?(?:access[_-]?token|refresh[_-]?token|device[_-]?token|auth[_-]?token|token|"
    r"api[_-]?key|apikey|session(?:id)?|csrf[_-]?token|signature|pin|ssid|"
    r"lat|lng|lon|latitude|longitude|dsn))" + _SEP + r"(?!<[a-z]+-\d+>)([^\s\"',;&}\]\\]+)"
)
# A password or a cookie can hold spaces, commas and `;`: to the end of the
# line (or its closing quote).
_KV_PHRASE = re.compile(
    r"(?i)(?<![A-Za-z0-9])((?:set-)?cookie|password|passwd|pwd|secret|client[_-]?secret|psk)"
    + _SEP + r"(?!<[a-z]+-\d+>)([^\n\"'\\]+)"
)
# Authorization: [scheme] value, the scheme kept.
_AUTH = re.compile(
    r"(?i)(?<![A-Za-z0-9])(authorization)" + _SEP
    + r"((?:bearer|basic|token|digest)\s+)?(?!<[a-z]+-\d+>)([^\s\"',;\\]+)"
)
_BEARER = re.compile(r"(?i)\b((?:bearer|basic)\s+)([A-Za-z0-9._~+/=-]{6,})")
_URL = re.compile(r"\b([a-zA-Z][a-zA-Z0-9+.-]{1,15})://[^\s\"'<>)\]}`\\]+")
_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]*")
_LOCAL = "A-Za-z0-9._%+-"
_EMAIL_BODY = (
    "[" + _LOCAL + r"]+(?:@|%40)[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}"
)
# A search starts a match only where a run of local-part characters starts:
# without the lookbehind every position of a long run (`%%%%…` in a client's
# report) was a new start that read the rest of the run, quadratic in its
# length. `_Emails` gives back the one start this loses (right after another
# address, `a@b.com.c@d.com`) with `_EMAIL_HERE`, only ever used anchored.
_EMAIL = re.compile("(?<![" + _LOCAL + "])" + _EMAIL_BODY)
_EMAIL_HERE = re.compile(_EMAIL_BODY)
_LOCAL_CHARS = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._%+-"
)


class _Emails:
    """Email addresses, `.sub` as a compiled pattern's, linear in the text.

    The same matches as the plain pattern searched from left to right: a run
    of local-part characters can start a match at its first character or not
    at all (a later start's address is one the first start also reaches), so
    only run starts are searched. The exception is a run that begins inside
    the previous match's run, right where that match ended; there the plain
    pattern is tried once, anchored."""

    @staticmethod
    def sub(repl: Any, text: str) -> str:
        out: list[str] = []
        at = 0
        after_match = False
        while True:
            found = None
            if (
                after_match
                and at < len(text)
                and text[at] in _LOCAL_CHARS
                and text[at - 1] in _LOCAL_CHARS
            ):
                found = _EMAIL_HERE.match(text, at)
            if found is None:
                found = _EMAIL.search(text, at)
            if found is None:
                break
            out.append(text[at : found.start()])
            out.append(repl(found))
            at = found.end()
            after_match = True
        out.append(text[at:])
        return "".join(out)


EMAILS = _Emails()
_TLDS = (
    "local|lan|home|arpa|internal|localdomain|intranet|corp|box|casa|house|"
    "com|net|org|io|space|dev|app|cloud|me|info|xyz|site|online|tech|link|ai|cc|tv|biz|"
    "uk|de|nl|fr|ca|au|nz|be|ch|at|se|no|dk|fi|es|it|pl|eu|us|co|ie|pt|cz|jp|in|br|ru|"
    "mx|za|ar|cl|kr|cn|tw|hk|sg|il|gr|hu|ro|sk|si|lt|lv|ee|is|lu"
)
_HOST = re.compile(
    r"(?<![\w.@/-])((?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+(?:" + _TLDS + r"))"
    # Not a call: `log.info(` is code in a traceback, not a host.
    r"(?![\w-]|\.[A-Za-z0-9]|\()",
    re.IGNORECASE,
)
#: Hosts that say nothing about the house: kept, so a report still reads.
_PUBLIC_HOSTS = (
    "github.com",
    "githubusercontent.com",
    "ghcr.io",
    "home-assistant.io",
    "sigstore.dev",
    # The apps' own package names (app.homeframe.tv), not a host at all.
    "homeframe.tv",
    "homeframe.tablet",
)
_MAC = re.compile(
    r"(?<![0-9A-Fa-f:-])[0-9A-Fa-f]{2}([:-])(?:[0-9A-Fa-f]{2}\1){4}[0-9A-Fa-f]{2}(?![0-9A-Fa-f:-])"
    r"|(?<![0-9A-Fa-f.])[0-9A-Fa-f]{4}\.[0-9A-Fa-f]{4}\.[0-9A-Fa-f]{4}(?![0-9A-Fa-f.])"
    # A Zigbee or Thread device's IEEE address.
    r"|(?<![\w])0x[0-9A-Fa-f]{16}(?![\w])"
)
#: Twelve hex digits standing alone: a MAC written without separators.
_MAC_BARE = re.compile(r"(?<![\w.:-])[0-9A-Fa-f]{12}(?![\w.:-])")
_OCTET = r"(?:25[0-5]|2[0-4]\d|1\d\d|[01]?\d?\d)"
_IPV4 = re.compile(r"(?<![\d.])(?:" + _OCTET + r"\.){3}" + _OCTET + r"(?!\d|\.\d)")
_H = r"[0-9A-Fa-f]{1,4}"
_IPV6 = re.compile(
    r"(?<![\w:])(?:"
    r"(?:" + _H + r":){7}" + _H + r"|(?:" + _H + r":){1,7}:(?:" + _H + r"(?::" + _H + r"){0,6})?"
    r"|::" + _H + r"(?::" + _H + r"){0,6}"
    r")(?![\w:])"
)
_UUID = re.compile(
    r"(?<![0-9A-Fa-f-])[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}"
    r"(?![0-9A-Fa-f-])"
)
_HEX = re.compile(r"(?<![A-Za-z0-9])[0-9A-Fa-f]{24,}(?![A-Za-z0-9])")
_LONG = re.compile(r"(?<![A-Za-z0-9_+=-])[A-Za-z0-9_+=-]{32,}(?![A-Za-z0-9_+=-])")
#: Shorter keys (a Plex token is 20): upper, lower and digits mixed, no separator.
_MIXED = re.compile(r"(?<![A-Za-z0-9_+=/-])[A-Za-z0-9]{16,31}(?![A-Za-z0-9_+=/-])")
#: Home Assistant's entity domains: `domain.object_id`.
_DOMAINS = (
    "ai_task|air_quality|alarm_control_panel|alert|assist_satellite|automation|binary_sensor|"
    "button|calendar|camera|climate|conversation|counter|cover|date|datetime|device_tracker|"
    "event|fan|geo_location|group|humidifier|image|image_processing|input_boolean|input_button|"
    "input_datetime|input_number|input_select|input_text|lawn_mower|light|lock|mailbox|"
    "media_player|notify|number|persistent_notification|person|plant|proximity|remote|scene|"
    "schedule|script|select|sensor|siren|stt|sun|switch|tag|text|time|timer|todo|tts|update|"
    "vacuum|valve|wake_word|water_heater|weather|zone"
)
# Also inside a template (`states.sensor.x.state`, `sensor.x.attributes.y`):
# the match ends with the object id.
_ENTITY = re.compile(
    r"(?:(?<![\w.])|(?<=states\.))(" + _DOMAINS + r")\.([a-z0-9][a-z0-9_]*)(?![\w(])"
)
#: An entity-shaped word that is really a file (`sensor.py`), or a service
#: (`light.turn_on`), which says what failed and nothing about the house.
_NOT_ENTITIES = frozenset(
    {
        "py", "js", "ts", "tsx", "json", "yaml", "yml", "txt", "md", "log", "kt",
        "turn_on", "turn_off", "toggle", "reload", "press", "trigger", "select_option",
        "set_value", "open_cover", "close_cover", "stop_cover", "set_cover_position",
        "lock", "unlock", "open", "play_media", "media_play", "media_pause", "media_stop",
        "media_next_track", "media_previous_track", "volume_set", "volume_mute",
        "set_temperature", "set_hvac_mode", "set_preset_mode", "set_percentage",
        "start", "pause", "return_to_base", "send_command", "speak", "now", "today",
    }
)
_HOME_DIR = re.compile(r"(?<![\w])(/home/|/Users/|/var/home/|[A-Za-z]:\\Users\\)([^/\\\s\"']+)")
# Between the two numbers: a comma with any spaces around it, or spaces alone.
# (Not `\s*(?:,\s*|\s+)`: two runs of spaces one after the other split a long
# gap every possible way before failing, quadratic in its length.)
_COORDS = re.compile(
    r"(?<![\d.])-?\d{1,3}\.\d{3,}(?:\s*,\s*|\s+)-?\d{1,3}\.\d{3,}(?![\d])"
)
_PHONE = re.compile(
    r"(?<![\w+])\+\d[\d ().-]{7,}\d(?!\d)"
    r"|(?<![\w(])\(\d{3}\)\s?\d{3}[-. ]\d{4}(?!\d)"
)

_KEEP_IPS = frozenset({"127.0.0.1", "0.0.0.0", "::1", "::"})  # noqa: S104 - a value kept, not bound


def cut(text: str, limit: int) -> str:
    """`text` shortened to `limit` before it is redacted, at a space or line
    break, with the cut-off fragment dropped: half a name, three octets or
    most of a token would no longer match a pattern, and would leak."""
    if len(text) <= limit:
        return text
    head = text[:limit]
    at = max(head.rfind(" "), head.rfind("\n"), head.rfind("\t"))
    return (head[:at] if at > 0 else "") + " …"


def parse_word_list(text: str) -> list[str]:
    """The private-words format (scripts/check-private.sh): one term per
    line; blank lines and lines starting with # are skipped."""
    out = []
    for raw in (text or "").splitlines():
        term = raw.strip()
        if term and not term.startswith("#"):
            out.append(term)
    return out


def _edge(term: str) -> str:
    # As check-private: a term matches whole, never inside a longer word or
    # number, but `_`, `.` and `-` are edges, so "alex" is found in
    # `person.alex_doe`.
    # The parts of a name match with any separator between them, or none:
    # "Kitchen Wall", kitchen_wall, kitchen-wall, KitchenWall, Kitchen%20Wall,
    # Kitchen+Wall.
    body = r"(?:[\s_.+-]|%20)*".join(re.escape(part) for part in term.split())
    return r"(?<![A-Za-z0-9])" + body + r"(?![A-Za-z0-9])"


class Redactor:
    """One report's redaction: the house's words plus the fixed patterns, and
    the placeholders handed out so far (the same value, the same placeholder)."""

    def __init__(self, words: Iterable[str] = ()) -> None:
        terms = sorted(
            {w.strip() for w in words if isinstance(w, str) and len(w.strip()) >= 2},
            key=lambda w: (-len(w), w.lower()),
        )
        self._words = (
            re.compile("|".join(_edge(t) for t in terms), re.IGNORECASE) if terms else None
        )
        self._given: dict[tuple[str, str], str] = {}
        self._counts: dict[str, int] = {}

    # --- placeholders -------------------------------------------------------

    def _ph(self, kind: str, original: str) -> str:
        norm = original.lower()
        if kind == "name":
            # kitchen-wall, Kitchen Wall and KitchenWall are one name.
            norm = re.sub(r"(?:[\s_.+-]|%20)+", "", norm)
        key = (kind, norm)
        found = self._given.get(key)
        if found is None:
            self._counts[kind] = self._counts.get(kind, 0) + 1
            found = f"<{kind}-{self._counts[kind]}>"
            self._given[key] = found
        return found

    def counts(self) -> dict[str, int]:
        """How many different values of each kind were hidden."""
        return dict(sorted(self._counts.items()))

    # --- text ---------------------------------------------------------------

    @staticmethod
    def _outside(text: str, pattern: re.Pattern[str] | _Emails, repl: Any) -> str:
        """`pattern.sub` everywhere but inside placeholders already given."""
        parts = _SPLIT.split(text)
        for i in range(0, len(parts), 2):
            if parts[i]:
                parts[i] = pattern.sub(repl, parts[i])
        return "".join(parts)

    def text(self, value: str) -> str:
        if not value:
            return value
        s = str(value)
        s = self._outside(
            s, _AUTH,
            lambda m: m.group(1) + m.group(2) + (m.group(3) or "") + self._ph("secret", m.group(4)),
        )
        s = self._outside(s, _BEARER, lambda m: m.group(1) + self._ph("secret", m.group(2)))
        s = self._outside(
            s, _KV_PHRASE,
            lambda m: m.group(1) + m.group(2) + self._ph("secret", m.group(3).rstrip()),
        )
        s = self._outside(
            s, _KV, lambda m: m.group(1) + m.group(2) + self._ph("secret", m.group(3))
        )
        s = self._outside(s, _URL, lambda m: f"{m.group(1)}://{self._ph('url', m.group(0))}")
        s = self._outside(s, _JWT, lambda m: self._ph("token", m.group(0)))
        s = self._outside(s, EMAILS, lambda m: self._ph("email", m.group(0)))
        s = self._outside(s, _HOST, self._host)
        # Before the words: `light.kim_bedroom` goes whole, not as
        # `light.<name-1>_bedroom` with the rest of the room left showing.
        s = self._outside(s, _ENTITY, self._entity)
        if self._words is not None:
            s = self._outside(s, self._words, lambda m: self._ph("name", m.group(0)))
        s = self._outside(s, _MAC, lambda m: self._ph("mac", m.group(0)))
        s = self._outside(s, _MAC_BARE, self._mac_bare)
        s = self._outside(s, _UUID, lambda m: self._ph("id", m.group(0)))
        s = self._outside(s, _IPV4, self._ip)
        s = self._outside(s, _IPV6, self._ip)
        s = self._outside(s, _HEX, lambda m: self._ph("token", m.group(0)))
        s = self._outside(s, _LONG, self._long)
        s = self._outside(s, _MIXED, self._mixed)
        s = self._outside(s, _HOME_DIR, lambda m: m.group(1) + self._ph("user", m.group(2)))
        s = self._outside(s, _COORDS, lambda m: self._ph("place", m.group(0)))
        s = self._outside(s, _PHONE, lambda m: self._ph("phone", m.group(0)))
        return s

    def _host(self, m: re.Match[str]) -> str:
        host = m.group(0)
        lowered = host.lower()
        if any(lowered == h or lowered.endswith("." + h) for h in _PUBLIC_HOSTS):
            return host
        return self._ph("host", host)

    def _ip(self, m: re.Match[str]) -> str:
        found = m.group(0)
        return found if found in _KEEP_IPS else self._ph("ip", found)

    def _long(self, m: re.Match[str]) -> str:
        found = m.group(0)
        if any(c.isdigit() for c in found) and any(c.isalpha() for c in found):
            return self._ph("token", found)
        return found

    def _mac_bare(self, m: re.Match[str]) -> str:
        found = m.group(0)
        # Not twelve digits (a number); any hex letter makes it an address.
        return self._ph("mac", found) if any(c.isalpha() for c in found) else found

    def _mixed(self, m: re.Match[str]) -> str:
        found = m.group(0)
        if (
            any(c.isdigit() for c in found)
            and any(c.isupper() for c in found)
            and any(c.islower() for c in found)
        ):
            return self._ph("token", found)
        return found

    def _entity(self, m: re.Match[str]) -> str:
        if m.group(2) in _NOT_ENTITIES or m.group(2) == m.group(1):
            return m.group(0)
        return f"{m.group(1)}.{self._ph('entity', m.group(0))}"

    # --- structures ---------------------------------------------------------

    def value(self, value: Any, depth: int = 0) -> Any:
        """A JSON-shaped value with every string redacted, and the values of
        sensitive keys dropped whole. Keys are redacted too: an id can be a name."""
        if depth > 12:
            return "<deep>"
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, dict):
            out: dict[str, Any] = {}
            for key, item in value.items():
                name = str(key)
                if name.lower().replace("-", "_") in SENSITIVE_KEYS:
                    out[self.text(name)] = _SECRET if item not in (None, "", [], {}) else item
                else:
                    out[self.text(name)] = self.value(item, depth + 1)
            return out
        if isinstance(value, (list, tuple)):
            return [self.value(item, depth + 1) for item in value]
        return value
