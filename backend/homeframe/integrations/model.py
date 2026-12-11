"""One service's health, in a shape every service can answer (docs/INTEGRATIONS.md).

Each connected service (Home Assistant, Immich, Plex, a calendar...) already
keeps some state of its own: a socket's `connected`, the status board's last
re-probe (core/dependency_status.py), a calendar feed's last read. An
`IntegrationStatus` is that state said the same way for all of them, so the
Integrations page can list them side by side:

- `state`: ``ok``, ``problem``, ``unknown`` (set up, nothing has said yet) or
  ``off`` (not set up);
- `since`: when that state began, when it is known (never invented);
- `problem`: what went wrong, as a code the admin turns into words
  ("Immich rejected the API key", "Plex didn't answer at 192.0.2.10:32400");
- `version`: what the service says it runs, when it says.

Nothing here talks to a service. The words a person reads are the admin's
(frontend/src/i18n/en/admin/integrations.json `admin.integrations.problem.*`); the
English `detail` is only for a problem no code fits, and is cleaned first:
no address but the host, nothing that looks like a key.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field, replace
from typing import Any
from urllib.parse import urlsplit

STATES = ("ok", "problem", "unknown", "off")

# What a problem can be, worst understood last. The admin has a sentence for each.
PROBLEMS = (
    "refused",  # the key, token or password was turned down
    "signed_out",  # a sign-in (Google, Microsoft) ran out: sign in again
    "not_admin",  # Home Assistant's token is not an administrator's
    "no_answer",  # nothing answered at the address
    "timeout",  # something answered, too slowly
    "not_found",  # something answered, but not this service (a wrong address or path)
    "error",  # the service answered with an error of its own
    "fell_back",  # a chosen weather service failed; Open-Meteo stands in
    "other",  # none of these: `detail` says it
)

# Longest English detail kept: a sentence, not a stack trace.
DETAIL_MAX = 160


@dataclass(frozen=True)
class Problem:
    code: str
    detail: str = ""

    def public(self) -> dict[str, Any]:
        out: dict[str, Any] = {"code": self.code}
        if self.detail:
            out["detail"] = self.detail
        return out


@dataclass(frozen=True)
class IntegrationStatus:
    """What `integration_status()` answers for one service."""

    state: str
    problem: Problem | None = None
    since: float | None = None
    version: str = ""
    # The host (and port) it is reached at, as the admin typed it: for "didn't
    # answer at ...". Never a path, a query or a login.
    host: str = ""
    # How many of something are in trouble (two of five calendars), when it says.
    failing: int = 0
    total: int = 0
    # When a live check (Test) last ran, if one has since this server started.
    checked_at: float | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def with_(self, **changes: Any) -> IntegrationStatus:
        return replace(self, **changes)


def off() -> IntegrationStatus:
    return IntegrationStatus("off")


def host_of(url: str | None) -> str:
    """`http://user:pw@192.0.2.10:2283/api?k=x` -> `192.0.2.10:2283`."""
    if not url:
        return ""
    try:
        parts = urlsplit(url if "//" in url else f"//{url}")
        host = parts.hostname or ""
        port = parts.port
    except ValueError:
        return ""
    if not host or any(ch.isspace() for ch in host):
        return ""
    if ":" in host:
        host = f"[{host}]"
    return f"{host}:{port}" if port else host


_URL = re.compile(r"[a-z][a-z0-9+.-]*://\S+", re.IGNORECASE)
# Long runs of key-like characters: tokens, API keys, JWTs.
_KEYISH = re.compile(r"\b[A-Za-z0-9_\-.=+/]{24,}\b")


def clean(text: str, secrets: tuple[str, ...] = ()) -> str:
    """An error's words, safe to show: every address cut to its host, each
    known secret and anything shaped like a key removed, one line, short."""
    out = str(text or "")
    for secret in secrets:
        if secret and len(secret) >= 4:
            out = out.replace(secret, "…")
    out = _URL.sub(lambda m: host_of(m.group(0)) or "…", out)
    out = _KEYISH.sub("…", out)
    out = " ".join(out.split())
    return out[:DETAIL_MAX].rstrip()


# A service's own error words -> a problem code. Most specific first.
_WORDS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern, re.IGNORECASE), code)
    for pattern, code in (
        (r"signed[_ ]out|sign in again|refresh token", "signed_out"),
        (r"not an? admin|administrator", "not_admin"),
        (r"refused the|rejected the|invalid[_ ]token|auth[_ ]?(failed|required)|"
         r"\b401\b|\b403\b|unauthori[sz]ed|forbidden|credentials|needs a token", "refused"),
        (r"could not reach|not answering|unreachable|connect(ion)?[_ ]?(error|refused)|"
         r"not[_ ]connected|no answer|name or service|disconnected|"
         r"connecterror|connecttimeout|nodename", "no_answer"),
        (r"timed? ?out|timeout|took too long", "timeout"),
        (r"\b404\b|not found|not_found|not a calendar|did not answer in json|"
         r"not json|bad_response", "not_found"),
        (r"answered \d{3}|returned \d{3}|\b5\d\d\b|upstream|server error", "error"),
    )
)

_NOT_ANSWERING = re.compile(r"^[\w .'-]{1,40} is not answering:\s*")

# The codes services already use (Plex, Music Assistant, calendars, weather).
_CODES = {
    "invalid_token": "refused", "auth_required": "refused", "denied": "refused",
    "provider_auth": "refused", "bad_key": "refused", "invalid_key": "refused",
    "signed_out": "signed_out", "expired": "signed_out",
    "unreachable": "no_answer", "not_connected": "no_answer", "upstream": "error",
    "timeout": "timeout", "not_found": "not_found", "not_a_calendar": "not_found",
    "bad_response": "not_found", "unreadable": "error",
}


def problem_of(error: str = "", code: str = "", secrets: tuple[str, ...] = ()) -> Problem:
    """A service's error (its words, and its own code when it has one) as a Problem."""
    mapped = _CODES.get(code or "")
    # "Frigate is not answering: <why>" (core/reprobe.py): the why says more.
    error = _NOT_ANSWERING.sub("", str(error or ""), count=1) or str(error or "")
    if mapped is None:
        mapped = next((c for pattern, c in _WORDS if pattern.search(error)), "other")
    return Problem(mapped, clean(error, secrets) if mapped == "other" else "")


#: States that say something. "unknown" (nothing has said yet) is not one: a
#: service still starting after a restart has not changed state.
KNOWN = ("ok", "problem")
MEMORY_COLLECTION = "integrations_memory"
MEMORY_RECORD = "state"


class Memory:
    """What the page has seen, per service: when its state last changed (for a
    service that keeps no time of its own), the last version it was heard to
    run, and a live check's answer.

    With a `collection` the first two are kept on disk, so a restart of
    Homeframe does not forget when a service started working or what version
    it runs. A service that comes back in the state it was last seen in keeps
    its "since"; one that comes back changed, changed at a moment nobody saw,
    and says no time. The live checks' answers stay in memory: after a restart
    nothing has been asked yet. Nothing polls to fill any of it, and nothing
    is written unless something changed."""

    def __init__(self, clock: Any = time.time, collection: Any = None) -> None:
        self._clock = clock
        self._col = collection
        self._seen: dict[str, tuple[str, float | None]] = {}
        #: From before the last restart: service -> (state, since).
        self._kept: dict[str, tuple[str, float | None]] = {}
        #: Services seen in a known state since this server started.
        self._known: set[str] = set()
        self.versions: dict[str, str] = {}
        self.checks: dict[str, IntegrationStatus] = {}
        self._load()

    # --- disk ----------------------------------------------------------------

    def _load(self) -> None:
        if self._col is None:
            return
        try:
            record = self._col.get(MEMORY_RECORD)
            for key, item in (record.get("seen") or {}).items():
                state, since = item.get("state"), item.get("since")
                if state in KNOWN and (since is None or isinstance(since, (int, float))):
                    self._kept[str(key)] = (state, None if since is None else float(since))
            for key, version in (record.get("versions") or {}).items():
                if isinstance(version, str) and version:
                    self.versions[str(key)] = version[:40]
        except Exception:  # noqa: BLE001 - none yet, or unreadable: start empty
            return

    def _save(self) -> None:
        if self._col is None:
            return
        try:
            self._col.put(MEMORY_RECORD, {
                "id": MEMORY_RECORD,
                "seen": {key: {"state": state, "since": since}
                         for key, (state, since) in self._kept.items()},
                "versions": dict(self.versions),
            })
        except Exception:  # noqa: BLE001 - the page still answers from memory
            return

    # --- what it remembers -----------------------------------------------------

    def since(self, key: str, state: str) -> float | None:
        """When `key` came to be in `state`, as far as this page has watched:
        None the first time (it was already so; when it began is not known),
        unless it was last seen in that same state before a restart."""
        before = self._seen.get(key)
        if state in KNOWN and key not in self._known:
            self._known.add(key)
            kept = self._kept.get(key)
            if kept is not None and kept[0] == state and kept[1] is not None:
                self._seen[key] = kept
                return kept[1]
        if before is None:
            self._seen[key] = (state, None)
        elif before[0] != state:
            self._seen[key] = (state, self._clock())
        if state in KNOWN and self._kept.get(key) != self._seen[key]:
            self._kept[key] = self._seen[key]
            self._save()
        return self._seen[key][1]

    def heard(self, key: str, version: str) -> None:
        """A version the service was heard to run (kept across restarts)."""
        version = (version or "")[:40]
        if version and self.versions.get(key) != version:
            self.versions[key] = version
            self._save()

    def checked(self, key: str, status: IntegrationStatus) -> IntegrationStatus:
        stamped = status.with_(checked_at=self._clock())
        self.checks[key] = stamped
        if stamped.version:
            self.heard(key, stamped.version)
        return stamped
