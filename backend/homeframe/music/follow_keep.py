"""Follow me across a server restart: the little that is kept, and when it is
dropped (music/follow.py `restore`).

Kept while following is on, in the music mode collection beside the session
it belongs to: who is followed, who turned it on, which rooms are theirs
and which somebody chose by hand, and when this was last true. Removed when
following or the session ends. Never a move, a note or a volume: those are
read afresh.

Dropped rather than restored (`stale`) when anything suggests it is no longer
what the house wants: the session is not the one it was kept for, the server
was away longer than `RESTORE_WINDOW`, the music is not playing, the
household switch is off, or the person can no longer be placed in a room.
Dropping only forgets; restoring only watches. Neither starts music.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from homeframe.music.follow import FollowHouse
    from homeframe.music.mode import MusicMode

# A restart (an update, a reboot) is back within minutes. Longer than this
# (seconds) and the person has long moved on: following is not picked up.
RESTORE_WINDOW = 600.0
# While nothing changes the kept record is stamped this often (seconds), so a
# server that died without saying goodbye is still dated to within this.
STAMP_EVERY = 60.0
# A clock set back across the restart by more than this is not trusted.
CLOCK_SLACK = 60.0


def record(person: dict[str, str] | None, rooms: dict[str, Any], session: float | None,
           now: float) -> dict[str, Any] | None:
    """What a restart needs of this following; None while it is off. `rooms`
    is `Follow.rooms_kept()`, `session` the session's start (which session
    this belongs to)."""
    if person is None:
        return None
    return {"person": dict(person), "session": session, **rooms, "saved_at": now}


def same(a: dict[str, Any] | None, b: dict[str, Any] | None) -> bool:
    """Whether two records say the same thing, their stamps aside."""
    if a is None or b is None:
        return a is b
    return {k: v for k, v in a.items() if k != "saved_at"} == {
        k: v for k, v in b.items() if k != "saved_at"}


def stale(kept: dict[str, Any], now: float, mode: MusicMode, house: FollowHouse) -> str | None:
    """Why this record is not picked up again; None when it is."""
    person = kept.get("person")
    saved_at = kept.get("saved_at")
    if not isinstance(person, dict) or not isinstance(person.get("id"), str) \
            or not isinstance(saved_at, int | float):
        return "unreadable"
    if not house.enabled():
        return "switched_off"
    if not mode.active or kept.get("session") != mode.started_at:
        return "another_session"
    age = now - saved_at
    if age > RESTORE_WINDOW or age < -CLOCK_SLACK:
        return "too_long_ago"
    if not mode.playing:
        return "not_playing"
    found = next((p for p in house.people() if p.get("id") == person["id"]), None)
    if found is None or not found.get("signal"):
        return "no_signal"
    return None


def put_back(kept: dict[str, Any], rooms_in: list[str],
             people: list[dict[str, Any]]) -> dict[str, Any]:
    """A kept record as `Follow.put_back` takes it. Only rooms still in the
    session count, and a room it is not sure was its own is treated as chosen
    by hand, so it is never dropped."""
    person_id = kept["person"]["id"]
    name = next((p["name"] for p in people if p.get("id") == person_id), None)
    mine = {r for r in kept.get("mine") or [] if r in rooms_in}
    home = kept.get("home") if kept.get("home") in rooms_in else None
    at = kept.get("at") if home is not None and isinstance(kept.get("at"), str) else None
    return {
        "person": {"id": person_id, "name": name or str(kept["person"].get("name") or "")},
        "by": str(kept.get("by") or ""), "home": home, "at": at, "mine": mine,
        "pinned": set(rooms_in) - mine,
    }
