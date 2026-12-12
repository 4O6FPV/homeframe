"""Pairing a screen by code: the screen shows six letters, the admin types them.

A new screen — a browser opened at `/pair`, a Pi's kiosk on its first boot, the
tablet app's or the TV app's first screen — asks for a code and then waits on
the same connection. Somebody at the admin types the code it shows under
**Screens → Add a screen → Enter the code on the screen**, chooses what it is
(a new screen in a room, or an existing one to replace), and the server hands
the device its key over that waiting connection. Nobody types an address, and
the key never appears on a screen, in a URL or in a log.

What keeps it safe:

- **The code proves somebody can see the screen.** It is short so a person
  can read it across a room, which makes it guessable in principle: six
  characters from an alphabet without look-alikes (no 0/O/Q, 1/I/L, 2/Z, 5/S,
  8/B) is 24^6, about 191 million, and the admin's attempts are limited per
  person and in total, so guessing a live code is out of reach.
- **The code is not the credential.** Starting a pairing also mints a long
  random secret that only the device holds; waiting needs it, so a code read
  off a wall cannot be used to collect the key somewhere else.
- **Single use, short life.** A code is claimed once and lives ten minutes;
  the key is handed over once and the pairing is forgotten.
- **Bounded.** Starts are limited per address and in number pending, so a
  flood cannot fill memory or exhaust the code space.
- **Listed for the admin, side by side (#108).** The admin's "Found on your
  network" lists a browser, the Homeframe app or the TV app showing a code,
  with the code, so the admin checks it against the device in their hand
  rather than typing it. A Pi's code is never listed: a Pi is set up
  unattended, so its code is still read off its screen.
- **The admin's QR code** carries the server's address and a one-time invite;
  an app that scans it starts with the invite, and the admin's page knows that
  device was looking at it. Unknown, used or expired invites are ignored.

In memory on purpose: a pairing that a restart forgets costs a screen one new
code (the page asks again by itself), and nothing about a half-made pairing is
worth a write to disk. Single process, as the rate limiter is (core/ratelimit.py).
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import re
import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Literal

from homeframe.core.logging import get_logger
from homeframe.core.ratelimit import RateLimiter
from homeframe.panels import setupkey

log = get_logger(__name__)

#: No 0/O, 1/I/L, 2/Z, 5/S, 8/B: every character survives being read aloud,
#: from across a room, off a 7" screen at an angle.
ALPHABET = "ACDEFGHJKMNPRTUVWXY34679"
CODE_LENGTH = 6
CODE_TTL_SECONDS = 10 * 60
#: How long one wait request is held before the device asks again.
WAIT_SECONDS = 25.0
#: After the claim, how long the device has to collect its key.
COLLECT_SECONDS = 2 * 60
MAX_PENDING = 64
PENDING_PER_ADDRESS = 3
#: Per address: a page that renews its code at expiry uses six an hour.
STARTS_PER_WINDOW = 10
START_WINDOW_SECONDS = 10 * 60
#: Wrong codes: per admin and address, and for the whole server.
CLAIM_FAILURES_PER_WINDOW = 10
CLAIM_FAILURES_TOTAL = 30
CLAIM_WINDOW_SECONDS = 10 * 60

PairKind = Literal["browser", "agent", "tablet", "tv"]
KINDS: tuple[str, ...] = ("browser", "agent", "tablet", "tv")
KIND_LABELS = {
    "browser": "A browser",
    "agent": "A wall screen (Raspberry Pi or mini PC)",
    "tablet": "The Homeframe app (Android phone or tablet)",
    "tv": "The Homeframe TV app",
}

#: What the Homeframe app can be for (#90, panels/personal.py).
USES: tuple[str, ...] = ("room", "personal")
#: What the Homeframe app runs on, as it says: the admin names it "Sam's phone"
#: or "Sam's tablet" from this.
FORMS: tuple[str, ...] = ("phone", "tablet")
#: What the Homeframe app runs as, when it says ("ios": the iPhone and iPad app, ios-app/).
#: An app that says nothing is the Android one, as every app was before.
APP_PLATFORMS: tuple[str, ...] = ("android", "ios")

#: Devices whose code the admin's waiting list carries (#108): someone holds
#: them while setting them up, so the admin sees the code on the card and on
#: the device side by side. A Pi is set up unattended from its image: its code
#: is never listed and has to be read off its screen (Waiting to be set up).
CODE_LISTED_KINDS: tuple[str, ...] = ("browser", "tablet", "tv")

#: A QR code on the admin's Add a screen (#108): the server's address and a
#: one-time invite the app scans. It lives as long as a code does.
INVITE_TTL_SECONDS = CODE_TTL_SECONDS
MAX_INVITES = 16


class PairingError(Exception):
    """Said to the person, as is."""

    def __init__(self, message: str, *, status: int = 400, retry_after: int = 0) -> None:
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


def new_code() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))


def normalise(typed: str) -> str:
    """What was typed, as a code: case, spaces and the dash do not matter."""
    return re.sub(r"[^A-Z0-9]", "", (typed or "").upper())


def shown(code: str) -> str:
    """`ACD3FG` → `ACD-3FG`: two halves are easier to read and to type."""
    return f"{code[:3]}-{code[3:]}"


def _digest(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def clean_label(text: str | None) -> str:
    """What the device says it is, kept short and printable: it is untrusted."""
    text = re.sub(r"[\x00-\x1f\x7f]", "", text or "").strip()
    return text[:64]


@dataclass
class Pending:
    id: str
    code: str
    secret_hash: str
    kind: str
    label: str
    ip: str
    created: float
    expires: float
    claimed: bool = False
    #: Set while the admin's claim is being made, so a second claim of the
    #: same code in the meantime is refused rather than made twice.
    claiming: bool = False
    #: What the device is handed, once. Never logged, never in a response
    #: other than the device's own wait.
    delivery: dict[str, Any] | None = None
    #: Who it became, for the admin's answer and the audit trail.
    bound: dict[str, Any] = field(default_factory=dict)
    #: A Pi says on each wait whether its kiosk is showing the code yet; None
    #: until it says (and for devices that draw the code themselves).
    shown: bool | None = None
    #: ...and when it is not, though its browser has it: the agent's short
    #: reason (a desktop has the display, seatd is not running; #189).
    why_not: str | None = None
    #: A screen from an image: its setup key's nonce and commitment
    #: (panels/setupkey.py). Adopting it needs the key typed from its screen.
    setup_nonce: str | None = None
    setup_commit: str | None = None
    #: The address the screen dialed (bound into the commitment).
    setup_url: str | None = None
    #: The screen's own address on that route, as it said (committed).
    setup_src: str | None = None
    #: The Homeframe app: what it was chosen for on its first screen, "room"
    #: or "personal" (#90); the admin's claim decides. None for anything else.
    use: str | None = None
    #: The Homeframe app: "phone" or "tablet", as it says (None for anything else).
    form: str | None = None
    #: The Homeframe app: "android" or "ios", as it says (None: it did not).
    #: A TV: "tvos" for the Apple TV app (#93), None for an Android TV.
    platform: str | None = None
    #: The invite it came with: the app scanned this admin's QR code (#108).
    invite: str | None = None
    event: asyncio.Event = field(default_factory=asyncio.Event)

    def public(self, now: float) -> dict[str, Any]:
        """What the admin sees about the waiting device: never the secret."""
        return {
            "kind": self.kind,
            "kind_label": (
                f"The Homeframe app ({'iPhone' if self.form == 'phone' else 'iPad'})"
                if self.platform == "ios"
                else "The Homeframe app (Apple TV)"
                if self.platform == "tvos"
                else KIND_LABELS.get(self.kind, self.kind)
            ),
            "label": self.label,
            "address": self.ip,
            "expires_in": max(0, round(self.expires - now)),
            "setup_key": self.setup_commit is not None,
            **({"use": self.use} if self.use else {}),
            **({"form": self.form} if self.form else {}),
            **({"platform": self.platform} if self.platform else {}),
            **({"invite": self.invite} if self.invite else {}),
            **(
                {
                    "screen_url": self.setup_url,
                    # Came from another address than the screen's own: through
                    # another machine. Adopt warns and asks to confirm.
                    "relayed": self.setup_src != self.ip,
                }
                if self.setup_url
                else {}
            ),
        }


@dataclass
class Invite:
    """What the admin's QR code carries besides the address: proof that whoever
    scanned it was looking at this admin's page. Only its hash is kept."""

    id: str
    token_hash: str
    expires: float
    used: bool = False


class PairingBook:
    def __init__(self, *, clock=time.monotonic) -> None:
        self._clock = clock
        self._by_id: dict[str, Pending] = {}
        self._by_code: dict[str, str] = {}
        self._invites: dict[str, Invite] = {}
        self.start_limiter = RateLimiter(STARTS_PER_WINDOW, START_WINDOW_SECONDS)
        self.claim_limiter = RateLimiter(CLAIM_FAILURES_PER_WINDOW, CLAIM_WINDOW_SECONDS)
        self.claim_total = RateLimiter(CLAIM_FAILURES_TOTAL, CLAIM_WINDOW_SECONDS)

    # --- the device's side ----------------------------------------------------

    def start(
        self,
        kind: str,
        label: str | None,
        ip: str,
        *,
        setup: tuple[str, str, str, str] | None = None,
        use: str | None = None,
        form: str | None = None,
        invite: str | None = None,
        platform: str | None = None,
    ) -> tuple[Pending, str]:
        """A new code for a device, and the secret only it will hold.
        `setup` is a screen's setup-key offer (nonce, commitment, address);
        `use` what the Homeframe app was chosen for on its first screen (#90),
        `form` whether it is a phone or a tablet, `platform` whether it is the
        Android app or the iOS one (a word not known is dropped); `invite` the
        token from the
        admin's QR code (#108), used up here. One that is unknown, used or
        expired is ignored: the device still gets its code."""
        if kind not in KINDS:
            raise PairingError(f"Unknown kind of screen {kind!r}", status=422)
        if setup is not None and (kind != "agent" or not setupkey.valid_offer(*setup)):
            raise PairingError("That setup key offer is not one.", status=422)
        now = self._clock()
        if not self.start_limiter.check(ip, now=now):
            raise PairingError(
                "Too many codes from this screen. Wait a few minutes and try again.",
                status=429,
                retry_after=self.start_limiter.retry_after(ip, now=now),
            )
        self._sweep(now)
        # One address holds a few codes at most: its oldest unclaimed one goes,
        # so a handful of hosts cannot fill the book for everyone.
        mine = sorted(
            (p for p in self._by_id.values() if p.ip == ip and not p.claimed and not p.claiming),
            key=lambda p: p.created,
        )
        for old in mine[: max(0, len(mine) - (PENDING_PER_ADDRESS - 1))]:
            self._forget(old)
        if len(self._by_id) >= MAX_PENDING:
            raise PairingError(
                "Too many screens are waiting to be paired. Try again shortly.", status=503
            )
        code = new_code()
        while code in self._by_code:
            code = new_code()
        secret = secrets.token_urlsafe(32)
        pending = Pending(
            id=secrets.token_urlsafe(12),
            code=code,
            secret_hash=_digest(secret),
            kind=kind,
            label=clean_label(label),
            ip=ip,
            created=now,
            expires=now + CODE_TTL_SECONDS,
            setup_nonce=setup[0] if setup else None,
            setup_commit=setup[1] if setup else None,
            setup_url=setup[2] if setup else None,
            setup_src=setup[3] if setup else None,
            use=use if kind == "tablet" and use in USES else None,
            form=form if kind == "tablet" and form in FORMS else None,
            platform=platform
            if (kind == "tablet" and platform in APP_PLATFORMS)
            or (kind == "tv" and platform == "tvos")
            else None,
            invite=self._use_invite(invite, now),
        )
        self._by_id[pending.id] = pending
        self._by_code[code] = pending.id
        log.info("pair_started", kind=kind, ip=ip)
        return pending, secret

    def _live_invite(self, token: str | None, now: float) -> Invite | None:
        if not token:
            return None
        self._sweep_invites(now)
        digest = _digest(token)
        for invite in self._invites.values():
            if not invite.used and hmac.compare_digest(invite.token_hash, digest):
                return invite
        return None

    def invited(self, token: str | None) -> bool:
        """Whether `token` is a live invite: the device scanned this admin's QR code."""
        return self._live_invite(token, self._clock()) is not None

    def _use_invite(self, token: str | None, now: float) -> str | None:
        invite = self._live_invite(token, now)
        if invite is None:
            return None
        invite.used = True
        return invite.id

    def _own(self, pair_id: str, secret: str) -> Pending | None:
        pending = self._by_id.get(pair_id or "")
        if pending is None or not hmac.compare_digest(pending.secret_hash, _digest(secret or "")):
            return None
        return pending

    async def wait(
        self,
        pair_id: str,
        secret: str,
        timeout: float = WAIT_SECONDS,
        *,
        shown: bool | None = None,
        why_not: str | None = None,
    ) -> dict[str, Any]:
        """Hold the device's request until it is paired, its code expires, or a while passes.

        `{"status": "waiting"}` means ask again; `expired` means start again;
        `paired` carries the delivery, exactly once.
        """
        pending = self._own(pair_id, secret)
        if pending is None:
            return {"status": "expired"}
        if shown is not None:
            pending.shown = shown
            reason = (why_not or None) if not shown else None
            if reason and reason != pending.why_not:
                log.warning(
                    "pair_code_not_on_screen", label=pending.label, reason=reason,
                    hint="the Pi's browser has the code and its screen cannot show it; "
                         "on the Pi: sudo hadash-doctor",
                )
            pending.why_not = reason
        if not pending.claimed:
            remaining = pending.expires - self._clock()
            if remaining <= 0:
                self._forget(pending)
                return {"status": "expired"}
            try:
                await asyncio.wait_for(pending.event.wait(), min(timeout, remaining))
            except TimeoutError:
                pass
        if pending.claimed and pending.delivery is not None:
            delivery = pending.delivery
            pending.delivery = None
            self._forget(pending)
            log.info("pair_delivered", kind=pending.kind, target=pending.bound.get("id"))
            return {"status": "paired", **delivery}
        if self._clock() >= pending.expires:
            self._forget(pending)
            return {"status": "expired"}
        return {"status": "waiting", "expires_in": max(0, round(pending.expires - self._clock()))}

    def cancel(self, pair_id: str, secret: str) -> None:
        pending = self._own(pair_id, secret)
        if pending is not None:
            self._forget(pending)

    # --- the admin's side -----------------------------------------------------

    def find(self, typed: str, who: str) -> Pending:
        """The device showing this code; a wrong one counts against `who`.

        Every miss says the same thing — no such code, an expired one and one
        already used are not told apart, so the answer leaks nothing.
        """
        now = self._clock()
        if not (
            self.claim_limiter.allows(who, now=now) and self.claim_total.allows("all", now=now)
        ):
            raise self._slow_down(who, now)
        self._sweep(now)
        code = normalise(typed)
        pending = self._by_id.get(self._by_code.get(code, ""))
        if pending is None or pending.claimed or pending.claiming:
            self._count_failure(who, now)
            raise PairingError(
                "No screen is showing that code. Check it, or ask the screen for a new one.",
                status=404,
            )
        return pending

    def begin_claim(self, typed: str, who: str) -> Pending:
        pending = self.find(typed, who)
        pending.claiming = True
        return pending

    def abandon_claim(self, pending: Pending) -> None:
        pending.claiming = False

    def wrong_setup_key(self, pending: Pending, who: str) -> PairingError:
        """A setup key that does not match: nothing is bound, the code stays
        live, and the miss counts like a wrong code (the same limits)."""
        pending.claiming = False
        try:
            self._count_failure(who, self._clock())
        except PairingError as slow_down:
            return slow_down
        return PairingError(
            "That setup key does not match the screen. Check it on the screen and type it again.",
            status=400,
        )

    def complete(
        self, pending: Pending, *, delivery: dict[str, Any], bound: dict[str, Any]
    ) -> None:
        """Bind the code: single use from here on, and the device is told."""
        pending.claiming = False
        pending.claimed = True
        pending.delivery = delivery
        pending.bound = bound
        self._by_code.pop(pending.code, None)
        # The device has a little while to collect; the code is already gone.
        pending.expires = self._clock() + COLLECT_SECONDS
        pending.event.set()
        log.info("pair_claimed", kind=pending.kind, target=bound.get("id"))

    def now(self) -> float:
        return self._clock()

    def invite(self) -> tuple[Invite, str]:
        """A one-time invite for the admin's QR code, and its token (#108).
        The oldest goes when too many are live, so open pages cannot pile up."""
        now = self._clock()
        self._sweep_invites(now)
        while len(self._invites) >= MAX_INVITES:
            oldest = min(self._invites.values(), key=lambda i: i.expires)
            self._invites.pop(oldest.id, None)
        token = secrets.token_urlsafe(24)
        invite = Invite(
            id=secrets.token_urlsafe(9), token_hash=_digest(token), expires=now + INVITE_TTL_SECONDS
        )
        self._invites[invite.id] = invite
        return invite, token

    def waiting(self, kinds: tuple[str, ...] = KINDS) -> list[dict[str, Any]]:
        """Devices showing a code now, newest first, one per address and label:
        what they say they are and where, never the secret. The code is there
        for a device somebody holds while setting it up (CODE_LISTED_KINDS),
        never for a Pi, whose code is read off its screen."""
        now = self._clock()
        self._sweep(now)
        out: dict[tuple[str, str, str], dict[str, Any]] = {}
        for pending in sorted(self._by_id.values(), key=lambda p: p.created, reverse=True):
            if pending.kind not in kinds or pending.claimed or pending.claiming:
                continue
            out.setdefault(
                (pending.kind, pending.ip, pending.label),
                {
                    **pending.public(now),
                    "waiting_s": max(0, round(now - pending.created)),
                    "shown": pending.shown,
                    **({"why_not": pending.why_not} if pending.why_not else {}),
                    **(
                        {"code": shown(pending.code)}
                        if pending.kind in CODE_LISTED_KINDS
                        else {}
                    ),
                },
            )
        return list(out.values())

    def pending_count(self) -> int:
        self._sweep(self._clock())
        return sum(1 for p in self._by_id.values() if not p.claimed)

    # --- housekeeping -----------------------------------------------------------

    def _count_failure(self, who: str, now: float) -> None:
        over_mine = not self.claim_limiter.check(who, now=now)
        over_all = not self.claim_total.check("all", now=now)
        if over_mine or over_all:
            log.warning("pair_claim_rate_limited", who=who)
            raise self._slow_down(who, now)

    def _slow_down(self, who: str, now: float) -> PairingError:
        wait = max(
            self.claim_limiter.retry_after(who, now=now),
            self.claim_total.retry_after("all", now=now),
            1,
        )
        return PairingError(
            "Too many wrong codes. Wait a few minutes, then try again.",
            status=429,
            retry_after=wait,
        )

    def _forget(self, pending: Pending) -> None:
        self._by_id.pop(pending.id, None)
        if self._by_code.get(pending.code) == pending.id:
            self._by_code.pop(pending.code, None)

    def _sweep(self, now: float) -> None:
        for pending in [p for p in self._by_id.values() if p.expires <= now]:
            self._forget(pending)

    def _sweep_invites(self, now: float) -> None:
        for invite in [i for i in self._invites.values() if i.expires <= now]:
            self._invites.pop(invite.id, None)
