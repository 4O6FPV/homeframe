"""A board change an assistant proposed, waiting for a person (#71).

An API key (an AI assistant over MCP, or a script) can never change a board:
not the published copy the screens show, and not the draft a person is working
on. What it can do, when its key holds the `boards` scope, is leave a
proposal: the board's tiles and their arrangement as it would like them, with
who asked and why. The admin's board editor shows it; a person puts it in the
board's draft (Review), publishes it through the board's own publish, or
discards it (core/board_proposals.py, api/board_proposals.py).

One open proposal per board, stored under the board's id. It holds the only
two things an assistant may propose about a board, never the whole record:
everything else about the board stays the person's.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from homeframe.models.dashboard import ID_PATTERN, Arrange, utcnow_iso

PROPOSAL_COLLECTION = "dashboard_proposals"
PROPOSAL_SCHEMA_VERSION = 1

#: Tiles on one board: the room window's own limit (api/window.py `WindowPick`).
MAX_TILES = 6
#: The reasons kept, newest last: one per call that amended the proposal.
MAX_REASONS = 5
REASON_LENGTH = 200


class ProposedBy(BaseModel):
    """Which key asked, and the way it came in."""

    key_id: str = Field(max_length=64)
    key: str = Field(default="", max_length=128)
    via: str = Field(default="", max_length=16)
    #: The client's own name for itself (its User-Agent), when it gave one.
    client: str = Field(default="", max_length=80)


class Content(BaseModel):
    """What a proposal is about: a window's tiles and the board's arrangement."""

    tiles: list[dict[str, Any]] = Field(default_factory=list, max_length=MAX_TILES)
    arrange: Arrange | None = None


class BoardProposal(Content):
    id: str = Field(pattern=ID_PATTERN)
    #: The draft's tiles and arrangement when this was proposed: a draft that
    #: has moved on since makes the proposal out of date.
    base: Content = Field(default_factory=Content)
    reasons: list[str] = Field(default_factory=list, max_length=MAX_REASONS)
    #: How many calls it was built from.
    calls: int = Field(default=1, ge=1)
    by: ProposedBy
    created_at: str = Field(default_factory=utcnow_iso)
    updated_at: str = Field(default_factory=utcnow_iso)
    schema_version: int = PROPOSAL_SCHEMA_VERSION

    def to_record(self) -> dict[str, Any]:
        return self.model_dump(mode="json")
