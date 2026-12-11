"""What the provider has ended: the memory behind back-channel logout.

Sessions are stateless signed cookies (auth/sessions.py), so there is no row
to delete when the provider says "this session is over". Instead a session
made by a provider sign-in remembers who it is at the provider (`iss` + `sub`)
and the provider's session id (`sid`), and this store remembers what was ended:

- a **session** (`sid`): every Homeframe session with that issuer and `sid`;
- a **person** (`sub`, no `sid`): every provider session of theirs signed
  before the logout arrived.

`SessionManager.verify` asks `ended()` on every request, so an ended session
is refused wherever a session is read. Entries are dropped once no cookie they
could match can still be alive (the session lifetime).

It also holds the replay guard: the `jti` of every logout token accepted,
until the token would be refused for its age anyway. Only a hash of the `jti`
is kept, and never a token.

One record in its own collection. An install that has never had a logout has
no record, and sessions made before this existed carry no provider identity:
they are left alone, exactly as before (see `end_sessions` in api/oidc.py for
the one case that still reaches them).
"""

from __future__ import annotations

import hashlib
import threading
import time
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.storage.json_store import JsonCollection, RecordNotFound, StorageError

log = get_logger(__name__)

COLLECTION = "oidc_logout"
RECORD_ID = "state"
#: Far more than a house produces; a bound on what a misbehaving provider
#: could make this file grow to. The oldest entries go first.
MAX_ENTRIES = 2000


def _issuer_of(identity_key: str) -> str:
    return identity_key.split(" ", 1)[0]


class OidcLogoutStore:
    def __init__(self, collection: JsonCollection, session_max_age_seconds: int) -> None:
        self._col = collection
        self._keep = float(session_max_age_seconds) + 3600.0
        self._lock = threading.Lock()
        #: (issuer without trailing slash, sid) -> when it was ended
        self._sids: dict[tuple[str, str], float] = {}
        #: identity key ("iss sub") -> the latest moment their sessions were ended
        self._subjects: dict[str, float] = {}
        #: sha256(issuer, jti) -> when it may be forgotten
        self._seen: dict[str, float] = {}
        self._load()

    # --- disk ----------------------------------------------------------------

    def _load(self) -> None:
        try:
            record = self._col.get(RECORD_ID)
        except (RecordNotFound, StorageError):
            return
        now = time.time()
        try:
            for item in record.get("sids", []):
                self._sids[(str(item["iss"]), str(item["sid"]))] = float(item["at"])
            for item in record.get("subjects", []):
                self._subjects[str(item["key"])] = float(item["at"])
            for item in record.get("seen", []):
                self._seen[str(item["h"])] = float(item["until"])
        except (KeyError, TypeError, ValueError):
            # A hand-edited record: what could be read stands, the rest is lost.
            log.warning("oidc_logout_record_invalid")
        self._prune(now)

    def _prune(self, now: float) -> None:
        horizon = now - self._keep
        self._sids = {k: at for k, at in self._sids.items() if at > horizon}
        self._subjects = {k: at for k, at in self._subjects.items() if at > horizon}
        self._seen = {k: until for k, until in self._seen.items() if until > now}
        for table in (self._sids, self._subjects, self._seen):
            while len(table) > MAX_ENTRIES:
                table.pop(next(iter(table)))  # type: ignore[call-overload]

    def _save(self) -> None:
        record: dict[str, Any] = {
            "id": RECORD_ID,
            "sids": [{"iss": iss, "sid": sid, "at": at} for (iss, sid), at in self._sids.items()],
            "subjects": [{"key": key, "at": at} for key, at in self._subjects.items()],
            "seen": [{"h": h, "until": until} for h, until in self._seen.items()],
        }
        self._col.put(RECORD_ID, record)

    # --- the replay guard ------------------------------------------------------

    def first_use(self, issuer: str, jti: str, forget_after: float) -> bool:
        """Remember this token id. False when it was already used: a replay."""
        digest = hashlib.sha256(f"{issuer.rstrip('/')}\n{jti}".encode()).hexdigest()
        now = time.time()
        with self._lock:
            self._prune(now)
            if digest in self._seen:
                return False
            self._seen[digest] = max(forget_after, now + 1.0)
            self._save()
            return True

    # --- what was ended --------------------------------------------------------

    def end_session(self, issuer: str, sid: str) -> None:
        with self._lock:
            self._sids[(issuer.rstrip("/"), sid)] = time.time()
            self._prune(time.time())
            self._save()

    def end_subject(self, identity_key: str) -> None:
        with self._lock:
            self._subjects[identity_key] = time.time()
            self._prune(time.time())
            self._save()

    def ended(self, identity_key: str, sid: str | None, issued_at: float) -> bool:
        """Whether the provider has ended the session a cookie stands for."""
        with self._lock:
            at = self._subjects.get(identity_key)
            # Signed at or before the logout arrived. Cookie timestamps are
            # whole seconds, so the same second counts as before: a sign-in
            # that close to a logout is asked to sign in again.
            if at is not None and issued_at <= at:
                return True
            return sid is not None and (_issuer_of(identity_key), sid) in self._sids
