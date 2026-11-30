"""The house's own Home Assistant scripts, where it wants them: optional hooks.

Everything Homeframe does in Home Assistant it does itself, through its one
connection (a light, a timer, a speaker group) or through the Homeframe
integration (alerts, cameras, announcements). A few things are a household's
own business, though — what "Goodnight" means, which voice satellite listens
for a TV search, how the bedroom TV really turns off. For those a house can
name one of its scripts here, and Homeframe calls that script instead of (or,
where it has nothing of its own, as) the built-in. Every hook is empty on a
new install, and an empty hook means the built-in behaviour, or no button.

| Hook | Called with | Without it |
| --- | --- | --- |
| `tv_action` | `room`, `action` | the one-press buttons Homeframe knows (tv/actions.py) |
| `tv_music_group` | `action` (join/unjoin), `leader`, `speaker` | `media_player.join` / `unjoin` |
| `tv_music_here` | `source`, `target` | Music Assistant's `transfer_queue` |
| `tv_sleep` | `room`, `minutes` (0 cancels) | the server's own sleep timer, then the TV off |
| `tv_listen` | `room` | older TV builds only; "Ask the speaker" is now api/voice.py |
| `tv_plex_search` | `query`, `id` | no Plex results in a TV's search |
| `tv_plex_action` | `rating_key`, `action` | no watched / hide menu on Plex posters |
| `alert_dismissed` | `key`, `clear: true` | the `homeframe_alert_dismissed` event only |
| `cook_timer_done` | `recipe`, `step`, `label`, `timer_id`, `message` | the screens' alert only |
| `alarm_ringing` | `alarm_id`, `label`, `person` | the `homeframe_alarm` event only |
| `alarm_dismissed` | `alarm_id`, `label`, `person` | the `homeframe_alarm` event only |
| `wake_routine_started` | `alarm_id`, `label`, `person` | its own light ramp and covers only |

Before the hooks existed, the TV app called scripts by fixed names
(`script.homeframe_action`, ...) that only a house with the matching YAML had.
`adopt_legacy` copies those names in once, so an install that has them keeps
working without anybody touching Home Assistant (docs/HOME-ASSISTANT.md).
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator

from homeframe.core.logging import get_logger
from homeframe.ha.entity_ids import valid_entity_id
from homeframe.storage.json_store import Edit, JsonCollection, RecordNotFound, StorageError

log = get_logger(__name__)

RECORD_ID = "ha_hooks"
SCHEMA_VERSION = 1

#: hook -> what the admin says it is for.
HOOKS: dict[str, str] = {
    "tv_action": "TV one-press buttons and turning a TV off",
    "tv_music_group": "TV music card: add or remove a speaker",
    "tv_music_here": "TV music card: move the music to this room",
    "tv_sleep": "TV sleep timer",
    "tv_listen": "TV search: ask this room's voice assistant",
    "tv_plex_search": "TV search: Plex results",
    "tv_plex_action": "TV Plex posters: watched, unwatched, hide",
    "alert_dismissed": "An alert dismissed on a screen",
    "cook_timer_done": "A recipe's cooking timer finished (to announce it)",
    "alarm_ringing": "An alarm started ringing (or rang again after a snooze)",
    "alarm_dismissed": "A ringing alarm was dismissed",
    "wake_routine_started": "An alarm's wake routine began (lights ramping, covers opening)",
}

#: The script each hook replaced, which a house that had Homeframe's old YAML
#: still has (adopt_legacy). A hook born after the old YAML (`cook_timer_done`, the alarm
#: hooks) replaced nothing and is not here.
LEGACY_SCRIPTS: dict[str, str] = {
    "tv_action": "script.homeframe_action",
    "tv_music_group": "script.homeframe_music_group",
    "tv_music_here": "script.homeframe_music_here",
    "tv_sleep": "script.homeframe_sleep",
    "tv_listen": "script.homeframe_listen",
    "tv_plex_search": "script.homeframe_search",
    "tv_plex_action": "script.homeframe_plex",
    "alert_dismissed": "script.house_alert",
}


class HaHooks(BaseModel):
    id: str = RECORD_ID
    schema_version: int = SCHEMA_VERSION
    revision: int = Field(default=0, ge=0)
    #: hook -> `script.<name>`; a hook that is not here is not set.
    scripts: dict[str, str] = Field(default_factory=dict)

    @field_validator("scripts")
    @classmethod
    def _scripts(cls, value: dict[str, str]) -> dict[str, str]:
        out: dict[str, str] = {}
        for hook, script in value.items():
            if hook not in HOOKS:
                raise ValueError(f"{hook!r} is not a Homeframe hook")
            script = (script or "").strip()
            if not script:
                continue
            if not (script.startswith("script.") and valid_entity_id(script)):
                raise ValueError(f"{hook}: {script!r} is not a script entity id")
            out[hook] = script
        return out

    def script(self, hook: str) -> str:
        """The hook's script entity id, or "" when the house has none."""
        return self.scripts.get(hook, "")


class HaHookStore:
    def __init__(self, collection: JsonCollection) -> None:
        self._col = collection

    def exists(self) -> bool:
        try:
            self._col.get(RECORD_ID)
        except (RecordNotFound, StorageError):
            return False
        return True

    def get(self) -> HaHooks:
        try:
            return HaHooks.model_validate(self._col.get(RECORD_ID))
        except (RecordNotFound, StorageError, ValueError):
            return HaHooks()

    def script(self, hook: str) -> str:
        return self.get().script(hook)

    def save(self, hooks: HaHooks, *, edit: Edit | None = None) -> HaHooks:
        hooks.id = RECORD_ID
        hooks.schema_version = SCHEMA_VERSION
        record = self._col.put(RECORD_ID, hooks.model_dump(mode="json"), edit=edit)
        hooks.revision = record["revision"]
        log.info("ha_hooks_saved", hooks=sorted(hooks.scripts))
        return hooks

    def adopt_legacy(self, scripts: set[str], renames: dict[str, str] | None = None) -> bool:
        """Once, the first time Home Assistant's registry is known: every hook
        whose old script (`LEGACY_SCRIPTS`, or a TV's rename of it in
        `renames`, old object id -> script entity id) exists in `scripts`.

        Saved even when nothing matched, so it never runs again and a hook an
        admin clears later stays cleared. A new install has none of the old
        scripts, and its hooks start empty.
        """
        if self.exists():
            return False
        found: dict[str, str] = {}
        for hook, legacy in LEGACY_SCRIPTS.items():
            renamed = (renames or {}).get(legacy.removeprefix("script."), "")
            for candidate in (renamed, legacy):
                if candidate and candidate in scripts:
                    found[hook] = candidate
                    break
        self.save(HaHooks(scripts=found))
        log.info("ha_hooks_adopted", hooks=sorted(found))
        return True


def legacy_renames(tv_configs: list[dict[str, Any]]) -> dict[str, str]:
    """The TVs' own names for the old scripts (their `entities.scripts` role)."""
    out: dict[str, str] = {}
    for cfg in tv_configs:
        scripts = ((cfg or {}).get("entities") or {}).get("scripts") or {}
        if not isinstance(scripts, dict):
            continue
        for old, new in scripts.items():
            new = str(new or "").strip()
            if not new:
                continue
            out.setdefault(str(old), new if new.startswith("script.") else f"script.{new}")
    return out
