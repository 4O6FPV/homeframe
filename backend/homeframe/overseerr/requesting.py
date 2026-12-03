"""Asking Seerr for a title: from a TV's search, and by voice (docs/help/seerr.md).

Two ways in, one set of rules:

- **A TV's Search** (tv/tv_api.py `/api/tv/seerr/*`): "Not in your library ·
  Request it". The TV shows Seerr's results with their status and, on OK,
  asks "Request <title>?"; for a show, which seasons. The TV never talks to
  Seerr: it asks this server, which only requests a title that one of its
  searches showed a TV (not any id a caller names), as the seasonal rows do.
- **Voice** (automation/media.py, Home Assistant's `homeframe.request_media`):
  the words are ranked by overseerr/finder.py; one clear match is requested,
  anything less is a spoken question.

Who may request (docs/PERMISSIONS.md): a Kid or Guest screen, or a Kid or Guest
person, may look but not request, and is told why in the profile's words. The
check reads the permissions service when the server has one (`ctx.permissions`),
and a person's own `kid` flag (the chores' kid profiles) either way. Adult,
Admin and Simple may request. Every request and every refusal is written to the
audit trail. The walls' and tablets' media tile (`/api/media/request`) is
refused by the permissions themselves (permissions/http.py, `media_request`).

By voice, a known speaker is checked as a person. A satellite does not say who
is speaking, so an unknown voice is an adult's, unless the call names the
satellite that heard it (#103) and a screen in that satellite's room is a Kid
or Guest screen: then nothing is requested. Deliberately simple: the room, not
the voice.
"""

from __future__ import annotations

import asyncio
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.models.person import person_id_for
from homeframe.overseerr import finder
from homeframe.overseerr.client import OverseerrClient, OverseerrError
from homeframe.permissions.policy import NO_REQUEST_PROFILES

log = get_logger(__name__)

# Seerr's media status (MediaStatus) -> what a tile says.
REQUESTABLE, REQUESTED, COMING_SOON = "requestable", "requested", "coming_soon"
PARTIAL, AVAILABLE = "partial", "available"
_STATE = {None: REQUESTABLE, 1: REQUESTABLE, 2: REQUESTED, 3: COMING_SOON, 4: PARTIAL,
          5: AVAILABLE}

#: How long a title a TV was shown may be requested by a TV.
OFFERED_SECONDS = 3600.0
OFFERED_MAX = 600
#: Results a TV is sent per search.
TV_RESULTS = 20
#: Reworded searches tried when the first one doesn't fit the words.
MAX_REWORDINGS = 3

# What a refusal says (the permissions' own words, docs/PERMISSIONS.md).
WORDS = {
    "ask_adult": "Ask an adult",
    "not_here": "Not available on this screen",
    "ended": "Guest access has ended",
}
AUDIT_ACTION = "media.request"


@dataclass(frozen=True)
class Refusal:
    profile: str
    reason: str  # ask_adult | not_here | ended

    @property
    def words(self) -> str:
        return WORDS[self.reason]


def state_of(media_info: Any) -> str:
    status = media_info.get("status") if isinstance(media_info, dict) else None
    return _STATE.get(status, REQUESTABLE)


def _refusal(profile: str, ended: bool = False) -> Refusal | None:
    if ended:
        return Refusal(profile=profile, reason="ended")
    if profile in NO_REQUEST_PROFILES:
        return Refusal(profile=profile, reason="ask_adult" if profile == "kid" else "not_here")
    return None


def refusal_for_screen(ctx: Any, key: str) -> Refusal | None:
    """A screen's (`tv:<id>`, `panel:<id>`) refusal to request, or None."""
    permissions = getattr(ctx, "permissions", None)
    if permissions is None:
        return None
    try:
        policies = permissions.policies_for(key)
    except Exception:  # noqa: BLE001 - an unreadable record: refused, not waved through
        log.exception("seerr_permissions_unreadable", screen=key)
        return Refusal(profile="unknown", reason="not_here")
    for policy in policies or []:
        profile = str(getattr(policy, "profile", ""))
        refusal = _refusal(profile, bool(getattr(policy, "ended", False)))
        if refusal is not None:
            return refusal
    return None


def satellite_room(ctx: Any, satellite: str | None) -> str | None:
    """The room (Home Assistant area) of a voice satellite, named by its entity
    (`assist_satellite.playroom`) or its device id. None when unknown."""
    name = (satellite or "").strip()
    snapshot = getattr(getattr(ctx, "registry", None), "snapshot", None)
    if not name or snapshot is None:
        return None
    entities = getattr(snapshot, "entities", None) or {}
    devices = getattr(snapshot, "devices", None) or {}
    entity = entities.get(name)
    if entity is not None:
        if getattr(entity, "area_id", None):
            return str(entity.area_id)
        name = str(getattr(entity, "device_id", None) or "")
    device = devices.get(name)
    area = getattr(device, "area_id", None) if device is not None else None
    return str(area) if area else None


def room_screens(ctx: Any, room: str) -> list[str]:
    """The screens in a room: its walls and tablets (`panel:<id>`) and TVs (`tv:<id>`)."""
    keys: list[str] = []
    panels = getattr(ctx, "panels", None)
    try:
        keys += [f"panel:{p.id}" for p in (panels.list() if panels is not None else [])
                 if getattr(p, "room_id", None) == room]
    except Exception:  # noqa: BLE001 - no screens listed: nothing to hold it to
        log.exception("seerr_room_screens_unreadable", room=room)
    watch = getattr(ctx, "watch", None)
    try:
        keys += [f"tv:{tv['id']}" for tv in (watch.tv_list() if watch is not None else [])
                 if tv.get("room") == room]
    except Exception:  # noqa: BLE001
        log.exception("seerr_room_tvs_unreadable", room=room)
    return keys


def refusal_for_satellite(ctx: Any, satellite: str | None) -> Refusal | None:
    """A satellite's refusal (#103): a Kid or Guest screen in its room. None for
    a satellite Homeframe can't place, or a room without such a screen."""
    if getattr(ctx, "permissions", None) is None:
        return None
    room = satellite_room(ctx, satellite)
    if room is None:
        return None
    for key in room_screens(ctx, room):
        refusal = refusal_for_screen(ctx, key)
        if refusal is not None:
            return refusal
    return None


def person_key(value: str | None) -> str | None:
    """`person.sam`, `person_sam` or a name -> a person record id (or None)."""
    text = (value or "").strip()
    if not text:
        return None
    if text.startswith("person."):
        return person_id_for(text)
    return text.lower()


def refusal_for_person(ctx: Any, person: str | None) -> Refusal | None:
    """A known speaker's refusal to request: a Kid or Guest person (the
    permissions' assignment), or a chores kid. None for an unknown speaker."""
    key = person_key(person)
    if key is None:
        return None
    people = getattr(ctx, "people", None)
    record = None
    if people is not None:
        try:
            record = people.get(key)
            if record is None:
                wanted = (person or "").strip().casefold()
                record = next(
                    (p for p in people.list()
                     if wanted in (p.display_name.casefold(), p.id, p.entity_id.casefold())),
                    None,
                )
        except Exception:  # noqa: BLE001 - no people store: only the permissions say
            record = None
    if record is not None:
        key = record.id
        if getattr(record, "kid", False):
            return Refusal(profile="kid", reason="ask_adult")
    permissions = getattr(ctx, "permissions", None)
    if permissions is None:
        return None
    try:
        assignment = permissions.person_assignment(key)
    except Exception:  # noqa: BLE001
        log.exception("seerr_permissions_unreadable", person=key)
        return Refusal(profile="unknown", reason="not_here")
    profile = str(getattr(assignment, "profile", "adult"))
    expires = getattr(assignment, "expires", None)
    ended = False
    if expires is not None:
        from datetime import date

        ended = expires < date.today()
    return _refusal(profile, ended)


def _year(item: dict[str, Any]) -> int | None:
    date = str(item.get("releaseDate") or item.get("firstAirDate") or "")
    return int(date[:4]) if len(date) >= 4 and date[:4].isdigit() else None


def poster_path(poster: Any) -> str:
    """Where a TV loads a poster: relayed by the TVs' listener (tv_api.py)."""
    text = str(poster or "")
    return f"/seerr/poster{text}" if text.startswith("/") else ""


def _plex_key(media_info: Any) -> str:
    if not isinstance(media_info, dict):
        return ""
    key = media_info.get("ratingKey")
    return str(key) if key else ""


def season_states(details: dict[str, Any]) -> list[dict[str, Any]]:
    """A show's seasons (not specials) and where each stands."""
    info = details.get("mediaInfo") if isinstance(details.get("mediaInfo"), dict) else {}
    have: dict[int, str] = {}
    for season in info.get("seasons") or []:
        if isinstance(season, dict) and isinstance(season.get("seasonNumber"), int):
            have[season["seasonNumber"]] = state_of(season)
    for request in info.get("requests") or []:
        if not isinstance(request, dict) or request.get("status") not in (1, 2):
            continue  # 1 pending approval, 2 approved; 3 declined
        for season in request.get("seasons") or []:
            number = season.get("seasonNumber") if isinstance(season, dict) else None
            if isinstance(number, int) and have.get(number, REQUESTABLE) == REQUESTABLE:
                have[number] = REQUESTED if request.get("status") == 1 else COMING_SOON
    out = []
    for season in details.get("seasons") or []:
        if not isinstance(season, dict):
            continue
        number = season.get("seasonNumber")
        if not isinstance(number, int) or number < 1:
            continue
        out.append({
            "number": number,
            "name": str(season.get("name") or f"Season {number}"),
            "episodes": int(season.get("episodeCount") or 0),
            "state": have.get(number, REQUESTABLE),
        })
    return sorted(out, key=lambda s: s["number"])


def latest_season(seasons: list[dict[str, Any]]) -> int | None:
    aired = [s["number"] for s in seasons if s["episodes"] > 0]
    every = [s["number"] for s in seasons]
    return max(aired or every) if every else None


def _seasons_words(numbers: list[int]) -> str:
    if len(numbers) == 1:
        return f"season {numbers[0]}"
    listed = [str(n) for n in numbers]
    return "seasons " + (", ".join(listed[:-1]) + f" and {listed[-1]}")


class MediaRequests:
    """Searching and requesting through the server's Seerr connection."""

    def __init__(self, ctx: Any, client: OverseerrClient | None = None) -> None:
        self._ctx = ctx
        self.client = client or ctx.overseerr
        # (media type, tmdb id) -> when a TV was shown it.
        self._offered: OrderedDict[tuple[str, int], float] = OrderedDict()

    @property
    def configured(self) -> bool:
        config = getattr(self._ctx, "overseerr_config", None)
        try:
            return bool(config is not None and config.is_configured)
        except Exception:  # noqa: BLE001
            return False

    def _audit(self, actor: str, target: str, outcome: str, detail: dict[str, Any]) -> None:
        audit = getattr(self._ctx, "audit", None)
        if audit is None:
            return
        try:
            audit.record(actor=actor, action=AUDIT_ACTION, target=target, detail=detail,
                         outcome=outcome)
        except Exception:  # noqa: BLE001 - a trail line is never worth a failed request
            log.exception("seerr_audit_failed")

    # --- a TV's search ---------------------------------------------------------------

    def for_tv(self, tv_id: str) -> dict[str, Any]:
        """What a TV's Search is told: whether to show the section, and whether
        this TV may request (and if not, the words it says)."""
        if not self.configured:
            return {"search": False, "request": False, "why": ""}
        refusal = refusal_for_screen(self._ctx, f"tv:{tv_id}")
        return {"search": True, "request": refusal is None,
                "why": refusal.words if refusal else ""}

    def _offer(self, kind: str, tmdb_id: int) -> None:
        self._offered[(kind, tmdb_id)] = time.monotonic()
        self._offered.move_to_end((kind, tmdb_id))
        while len(self._offered) > OFFERED_MAX:
            self._offered.popitem(last=False)

    def offered(self, kind: str, tmdb_id: int) -> bool:
        at = self._offered.get((kind, tmdb_id))
        return at is not None and time.monotonic() - at < OFFERED_SECONDS

    @staticmethod
    def tile(item: dict[str, Any]) -> dict[str, Any]:
        info = item.get("mediaInfo")
        kind = item.get("mediaType")
        state = state_of(info)
        if kind == "movie" and state == PARTIAL:
            state = AVAILABLE  # a movie is in Plex or not; Seerr's 4 means "one version"
        return {
            "media_type": kind,
            "type": "movie" if kind == "movie" else "show",
            "tmdb_id": int(item["id"]),
            "title": finder.title_of(item),
            "year": _year(item),
            "poster": poster_path(item.get("posterPath")),
            "status": state,
            "plex_key": _plex_key(info),
        }

    async def tv_search(self, query: str) -> list[dict[str, Any]]:
        raw = await self.client.search_raw(query)
        out = []
        for item in raw:
            if item.get("mediaType") not in ("movie", "tv") or not item.get("id"):
                continue
            tile = self.tile(item)
            self._offer(tile["media_type"], tile["tmdb_id"])
            out.append(tile)
            if len(out) >= TV_RESULTS:
                break
        return out

    async def tv_seasons(self, tmdb_id: int) -> list[dict[str, Any]]:
        if not self.offered("tv", tmdb_id):
            raise OverseerrError("Not a show a TV was shown", code="not_offered")
        return season_states(await self.client.details("tv", tmdb_id))

    async def tv_request(
        self, tv_id: str, kind: str, tmdb_id: int, seasons: list[int] | None
    ) -> dict[str, Any]:
        """A TV's OK on "Request <title>?". `seasons` None for a show: every season
        not in Plex or asked for already."""
        actor = f"tv:{tv_id}"
        target = f"{kind}:{tmdb_id}"
        refusal = refusal_for_screen(self._ctx, actor)
        if refusal is not None:
            self._audit(actor, target, "refused", {"profile": refusal.profile,
                                                    "reason": refusal.reason, "via": "tv"})
            return {"ok": False, "refused": True, "why": refusal.words}
        if not self.offered(kind, tmdb_id):
            raise OverseerrError("Not a title a TV was shown", code="not_offered")
        chosen = await self._request(kind, tmdb_id, seasons)
        self._audit(actor, target, chosen["outcome"], {"via": "tv", "seasons": chosen["seasons"]})
        state = AVAILABLE if chosen["outcome"] == "in_plex" else REQUESTED
        return {"ok": True, "request": state, **chosen}

    async def _request(
        self, kind: str, tmdb_id: int, seasons: list[int] | str | None
    ) -> dict[str, Any]:
        """Request a movie, or a show's seasons. The outcome: requested,
        already_requested, in_plex (nothing left to ask for)."""
        wanted: list[int] | None = None
        skipped_available = False
        if kind == "tv":
            states = season_states(await self.client.details("tv", tmdb_id))
            open_ = [s["number"] for s in states if s["state"] in (REQUESTABLE, PARTIAL)]
            if seasons == "latest":
                latest = latest_season(states)
                asked = [latest] if latest is not None else []
            elif isinstance(seasons, list) and seasons:
                asked = sorted({n for n in seasons if n >= 1})
            else:
                asked = [s["number"] for s in states]
            by_number = {s["number"]: s["state"] for s in states}
            wanted = [n for n in asked if n in open_ or n not in by_number]
            skipped_available = any(by_number.get(n) == AVAILABLE for n in asked)
            if not wanted:
                there = all(by_number.get(n) == AVAILABLE for n in asked) and asked
                return {"outcome": "in_plex" if there else "already_requested",
                        "seasons": asked}
        try:
            await self.client.request_media(kind, tmdb_id, seasons=wanted)
        except OverseerrError as exc:
            if exc.code != "duplicate":
                raise
            return {"outcome": "already_requested", "seasons": wanted or []}
        return {"outcome": "requested", "seasons": wanted or [],
                "partly_in_plex": skipped_available}

    # --- by voice ----------------------------------------------------------------------

    async def _search_all(self, hints: finder.Hints) -> list[dict[str, Any]]:
        queries = [q for q in (hints.title, hints.whole) if q]
        found = await asyncio.gather(*(self.client.search_raw(q) for q in queries))
        return [item for batch in found for item in batch]

    async def by_voice(
        self,
        text: str,
        *,
        media_type: str | None = None,
        year: int | None = None,
        seasons: str | list[int] | None = None,
        person: str | None = None,
        satellite: str | None = None,
        via: str = "integration",
    ) -> dict[str, Any]:
        """Find what the words mean and request it when it is clear. Always an
        answer to speak (`speech`), never an exception for a missing title."""
        hints = finder.parse(text, media_type=media_type, year=year, seasons=seasons)
        said = hints.title or hints.person or text.strip()

        def answer(outcome: str, speech: str, **more: Any) -> dict[str, Any]:
            return {"ok": outcome in ("requested", "already_requested", "in_plex",
                                       "coming_soon"),
                    "outcome": outcome, "speech": speech, "heard": hints.public(),
                    "match": more.pop("match", None), "candidates": more.pop("candidates", []),
                    **more}

        if not self.configured:
            return answer("not_configured", "Seerr isn't set up in Homeframe yet.")
        refusal = refusal_for_person(self._ctx, person) or refusal_for_satellite(
            self._ctx, satellite)
        if refusal is not None:
            log.info("seerr_request_refused", profile=refusal.profile, via=via,
                     person=person_key(person), satellite=satellite or None)
            words = ("Guest access has ended, so I didn't request anything."
                     if refusal.reason == "ended" else
                     f"Requests need an adult, so I didn't request {said}. "
                     "Ask an adult to request it.")
            return answer("not_permitted", words, why=refusal.words)

        results = await self._search_all(hints)
        known = None
        if hints.person:
            people = await self.client.search_raw(hints.person)
            known = finder.known_for(people, hints.person)
            results += [r for r in people if r.get("mediaType") in ("movie", "tv")]
            for item in people:
                for title in item.get("knownFor") or []:
                    if isinstance(title, dict) and title.get("mediaType") in ("movie", "tv"):
                        results.append(title)
        ranked = finder.rank(results, hints, known_for=known)
        if finder.needs_another_search(ranked):
            for query in finder.rewordings(hints)[:MAX_REWORDINGS]:
                try:
                    results += await self.client.search_raw(query)
                except OverseerrError as exc:
                    if exc.code in ("unreachable", "invalid_key", "not_configured"):
                        raise
                    continue
                ranked = finder.rank(results, hints, known_for=known)
                if not finder.needs_another_search(ranked):
                    break
        decision = finder.decide(ranked)
        candidates = [finder.candidate_public(c) for c in decision.candidates]
        if decision.pick is None and not decision.ambiguous:
            return answer("not_found", f"I couldn't find {said} in Seerr.")
        if decision.pick is None:
            return answer("ambiguous", finder.question(said, decision.candidates),
                          candidates=candidates)

        pick = decision.pick
        kind = str(pick["mediaType"])
        tmdb_id = int(pick["id"])
        name = finder.label(pick)
        title = finder.title_of(pick)
        match = finder.candidate_public(pick)
        state = state_of(pick.get("mediaInfo"))
        if kind == "movie" and state in (AVAILABLE, PARTIAL):
            return answer("in_plex", f"{title} is already in Plex.", match=match,
                          candidates=candidates)
        if kind == "movie" and state in (REQUESTED, COMING_SOON):
            words = (f"{title} is already requested and waiting for approval."
                     if state == REQUESTED else f"{title} is already on its way.")
            return answer("already_requested", words, match=match, candidates=candidates)

        done = await self._request(kind, tmdb_id, hints.seasons)
        numbers = done["seasons"]
        if done["outcome"] == "in_plex":
            what = f"{_seasons_words(numbers)} of {title} is" if (
                kind == "tv" and hints.seasons and len(numbers) == 1) else f"{title} is"
            if kind == "tv" and hints.seasons and len(numbers) > 1:
                what = f"{_seasons_words(numbers)} of {title} are"
            return answer("in_plex", f"{what[:1].upper()}{what[1:]} already in Plex.",
                          match=match, candidates=candidates)
        if done["outcome"] == "already_requested":
            return answer("already_requested", f"{title} is already requested.", match=match,
                          candidates=candidates)
        if kind == "tv" and hints.seasons:
            words = f"Requested {_seasons_words(numbers)} of {title}."
        elif kind == "tv" and done.get("partly_in_plex"):
            words = f"Requested the rest of {name}; the other seasons are already in Plex."
        else:
            words = f"Requested {name}."
        return answer("requested", words, match=match, candidates=candidates,
                      seasons=numbers)


def requests_of(ctx: Any) -> MediaRequests:
    """The one per context, made on first use (it remembers what the TVs were shown)."""
    found = getattr(ctx, "_media_requests", None)
    if found is None:
        found = MediaRequests(ctx)
        ctx._media_requests = found  # noqa: SLF001
    return found
