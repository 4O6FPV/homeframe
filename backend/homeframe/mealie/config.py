"""Mealie connection config.

Same split as Home Assistant, Frigate and Music Assistant, and for the same
reason: the base URL is ordinary config in the JSON store, the token lives only
in the encrypted secret store, and `to_public()` is the one shape allowed to
cross the API boundary — `has_token: true` and never the token itself.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.storage.json_store import JsonCollection, RecordNotFound
from homeframe.storage.secrets import SecretStore

log = get_logger(__name__)

MEALIE_RECORD_ID = "mealie"
MEALIE_SCHEMA_VERSION = 1

MEALIE_TOKEN = "mealie.api_token"  # noqa: S105 - key name, not a credential

#: Where the meal plan's shopping goes (`meal_settings`).
MEAL_SETTINGS_ID = "mealie-meals"
SHOPPING_TARGETS = ("home_assistant", "mealie")
#: Cook mode's "start fresh after" (cook/service.py): progress on a recipe
#: nobody has touched for this long reads as none, so tomorrow's cook starts at
#: step 1. Long enough to span an afternoon's slow cook, short enough that last
#: night's dinner is not half-done this evening.
DEFAULT_COOK_STALE_HOURS = 12
COOK_STALE_HOURS_RANGE = (1, 168)


@dataclass(frozen=True)
class MealieConnection:
    base_url: str
    token: str = ""


class MealieConfigStore:
    def __init__(self, collection: JsonCollection, secrets: SecretStore) -> None:
        self._col = collection
        self._secrets = secrets

    def _base_url(self) -> str:
        try:
            record = self._col.get(MEALIE_RECORD_ID)
        except RecordNotFound:
            return ""
        return str(record.get("base_url") or "").rstrip("/")

    def get_token(self) -> str | None:
        return self._secrets.get(MEALIE_TOKEN)

    def credentials(self) -> MealieConnection:
        """Shaped for the client, which calls this per request so a
        reconfiguration takes effect without a restart."""
        return MealieConnection(base_url=self._base_url(), token=self.get_token() or "")

    @property
    def is_configured(self) -> bool:
        return bool(self._base_url() and self.get_token())

    def save(self, base_url: str, *, token: str | None = None) -> MealieConnection:
        """`token=None` keeps whatever is stored — the admin form shows
        "token stored" rather than the token, so saving a corrected URL sends
        no token, and treating that as "clear it" would break the tab every
        time somebody fixed a port number."""
        if token:
            self._secrets.set(MEALIE_TOKEN, token)
        self._col.put(
            MEALIE_RECORD_ID,
            {
                "id": MEALIE_RECORD_ID,
                "base_url": base_url.rstrip("/"),
                "schema_version": MEALIE_SCHEMA_VERSION,
            },
        )
        return self.credentials()

    def clear(self) -> None:
        self._secrets.delete(MEALIE_TOKEN)
        try:
            self._col.delete(MEALIE_RECORD_ID)
        except RecordNotFound:
            pass

    # --- where the week's ingredients go --------------------------------------

    def meal_settings(self) -> dict[str, Any]:
        """The shopping list the meal plan feeds.

        `target` is `home_assistant` (a `todo.*` list — the one a board's
        Shopping list shows) or `mealie` (one of Mealie's own lists, for a
        house that shops from Mealie's app). `entity` empty means "the list
        the screen's board uses, else `todo.shopping_list`"; `list_id` empty
        on the Mealie side means Mealie's first list.
        """
        try:
            record = self._col.get(MEAL_SETTINGS_ID)
        except RecordNotFound:
            record = {}
        target = str(record.get("target") or "home_assistant")
        return {
            "target": target if target in SHOPPING_TARGETS else "home_assistant",
            "entity": str(record.get("entity") or ""),
            "list_id": str(record.get("list_id") or ""),
            "cook_stale_hours": _stale_hours(record.get("cook_stale_hours")),
        }

    def save_meal_settings(
        self, *, target: str, entity: str = "", list_id: str = "",
        cook_stale_hours: int | None = None,
    ) -> dict[str, Any]:
        """`cook_stale_hours=None` keeps what is stored, so a client that only
        knows about the shopping list does not reset it."""
        if target not in SHOPPING_TARGETS:
            raise ValueError(f"Unknown shopping target {target!r}")
        if cook_stale_hours is None:
            cook_stale_hours = self.meal_settings()["cook_stale_hours"]
        # A separate record: `save()` rewrites the connection's record whole,
        # and fixing a port number must not forget where the shopping goes.
        self._col.put(MEAL_SETTINGS_ID, {
            "id": MEAL_SETTINGS_ID,
            "target": target,
            "entity": entity.strip(),
            "list_id": list_id.strip(),
            "cook_stale_hours": _stale_hours(cook_stale_hours),
            "schema_version": MEALIE_SCHEMA_VERSION,
        })
        return self.meal_settings()

    def to_public(self) -> dict[str, Any]:
        """What the admin is allowed to see. Never the token itself."""
        return {
            "configured": bool(self._base_url()),
            "base_url": self._base_url(),
            "has_token": bool(self.get_token()),
        }


def _stale_hours(value: Any) -> int:
    """Whole hours in range; anything else is the default."""
    try:
        hours = int(value)
    except (TypeError, ValueError):
        return DEFAULT_COOK_STALE_HOURS
    low, high = COOK_STALE_HOURS_RANGE
    return hours if low <= hours <= high else DEFAULT_COOK_STALE_HOURS
