"""Asking Seerr for a movie or a show by name (scope `media`): Home Assistant's
`homeframe.request_media` and its voice sentences ("request Dune Part Two",
"download the new season of Severance"), and the same for the HTTP API,
webhooks and assistants.

The words are ranked by overseerr/finder.py and one clear match is requested
(overseerr/requesting.py); anything less is a question to speak back, with the
candidates as data. A known Kid or Guest speaker (`person`) is never requested
for, and neither is a voice satellite (`satellite`) in a room with a Kid or
Guest screen (#103). The answer is always a sentence to say (`speech`), not an error, so a
voice satellite has something to speak; the trail records what happened.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from homeframe.automation.core import ActionError, Caller, action
from homeframe.automation.scopes import MEDIA
from homeframe.core.logging import get_logger
from homeframe.overseerr.client import OverseerrError

log = get_logger(__name__)


class RequestMediaBody(BaseModel):
    """A title in the words someone used, with optional hints."""

    title: str = Field(min_length=1, max_length=200,
                       description="What to request, as said: \"Dune Part Two\", \"the Up "
                       "series\", \"the new season of Severance\".")
    type: Literal["movie", "show", "tv"] | None = Field(
        default=None, description="A movie or a show, when known.")
    year: int | None = Field(default=None, ge=1888, le=2100,
                             description="The year it came out, to tell remakes apart.")
    seasons: Literal["all", "latest"] | list[int] | None = Field(
        default=None, description="For a show: \"all\", \"latest\" or season numbers. "
        "Unset: every season not in Plex yet.")
    person: str | None = Field(default=None, max_length=128,
                               description="Who is asking (a person.* entity or a name), "
                               "when known: a Kid or Guest is never requested for.")
    satellite: str | None = Field(default=None, max_length=255,
                                  description="The voice satellite that heard it (its "
                                  "assist_satellite entity or device id), when known: "
                                  "nothing is requested when a screen in its room is a "
                                  "Kid or Guest screen.")

    @field_validator("seasons")
    @classmethod
    def _seasons(cls, value: Any) -> Any:
        if isinstance(value, list):
            if not value or len(value) > 100 or any(n < 1 or n > 200 for n in value):
                raise ValueError("season numbers are 1 to 200")
            return sorted(set(value))
        return value


@action(
    "request_media", scope=MEDIA, model=RequestMediaBody, title="Request a movie or show",
    description="""Ask the house's Seerr (Overseerr or Jellyseerr) for a movie or a show
    by name, which starts its download. Pass the title as it was said, with hints such as
    "series", "documentary" or "the new season of"; add the year or the type when known.
    It requests only one clear match. When it is unsure it requests nothing and returns
    `outcome: ambiguous` with a question to ask and the `candidates` (title, year, kind):
    ask the person, then call again with the year or type. It also says when a title is
    already in Plex or already requested. Never requests for a Kid or Guest `person`,
    or for a `satellite` in a room with a Kid or Guest screen.""",
    said="asked Seerr for a title", target=lambda b: b.title,
    outcome=lambda r: str(r.get("outcome") or "ok"),
)
async def request_media(ctx: Any, body: RequestMediaBody, caller: Caller) -> dict[str, Any]:
    from homeframe.overseerr.requesting import requests_of

    kind = {"show": "tv", "tv": "tv", "movie": "movie"}.get(body.type or "")
    try:
        result = await requests_of(ctx).by_voice(
            body.title, media_type=kind, year=body.year, seasons=body.seasons,
            person=body.person, satellite=body.satellite, via=caller.via,
        )
    except OverseerrError as exc:
        log.warning("automation_request_media_failed", code=exc.code, error=str(exc))
        if exc.code in ("unreachable", "upstream", "invalid_key", "bad_response"):
            return {"ok": False, "outcome": "unavailable",
                    "speech": "I couldn't reach Seerr right now.", "match": None,
                    "candidates": [], "error": str(exc)}
        raise ActionError(f"Seerr refused: {exc}", status=502) from exc
    log.info("automation_request_media", outcome=result["outcome"])
    return result
