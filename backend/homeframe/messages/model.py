"""A message for a person or a room, as it is kept (messages/service.py)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from homeframe.messages.route import Deliver, Privacy

TEXT_MAX = 300
DEFAULT_HOURS = 24.0
MAX_HOURS = 7 * 24.0
# Finished messages kept for the history (Settings → Activity), newest first.
HISTORY = 30
# Screens named in one message's "shown on", at most.
SHOWN_ON_MAX = 8
# Screens one message can be sent to by choice (#127), at most.
SCREENS_MAX = 12

Status = Literal["waiting", "showing", "seen", "expired", "canceled"]
LIVE: frozenset[str] = frozenset({"waiting", "showing"})


class Message(BaseModel):
    id: str = Field(pattern=r"^[a-f0-9]{12}$")
    to_kind: Literal["person", "room"]
    # A `person.*` entity id, or a room id.
    to: str = Field(min_length=1, max_length=128)
    # The person's or room's name when it was sent: the history still reads
    # right after a rename.
    to_name: str = Field(min_length=1, max_length=128)
    text: str = Field(min_length=1, max_length=TEXT_MAX)
    urgent: bool = False
    # How it is delivered (route.py): "auto", "phone" or "both"; None is the
    # person's own default (People → the person).
    deliver: Deliver | None = None
    # No chime where it shows (docs/MESSAGES.md, "A chime").
    silent: bool = False
    # The screens it appears on, chosen when it was sent (#127, route.py
    # "Chosen screens"): panel ids and TV ids; empty is where the rules say.
    screens: list[str] = Field(default_factory=list, max_length=SCREENS_MAX)
    # The notification services it was sent to (push.py): "ha", "ntfy".
    pushed: list[str] = Field(default_factory=list, max_length=4)
    # Who sent it, in words: an admin's name, or an integration token's name.
    sender: str = Field(default="", max_length=128)
    sent_at: float
    expires_at: float
    status: Status = "waiting"
    # Where it is now, or why it waits (route.py's words).
    reason: str = Field(default="", max_length=300)
    shown_on: list[str] = Field(default_factory=list, max_length=SHOWN_ON_MAX)
    finished_at: float | None = None
    # The screen it was seen on.
    seen_on: str = Field(default="", max_length=128)

    @property
    def live(self) -> bool:
        return self.status in LIVE

    def for_screen(self, *, masked: bool) -> dict[str, Any]:
        """What a screen is sent. A masked message carries no words at all:
        they come from `POST /api/messages/{id}/show` when somebody taps Show,
        so a shared screen cannot leak them, even from its page's code."""
        return {
            "id": self.id,
            "to_kind": self.to_kind,
            "for": self.to_name,
            "text": None if masked else self.text,
            "masked": masked,
            "urgent": self.urgent,
            "from": self.sender,
            "sent_at": self.sent_at,
        }

    def for_admin(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


class MessageSettings(BaseModel):
    privacy: Privacy = "away"
    # A chime when a message arrives on a room's screen (the house's default).
    chime: bool = True
