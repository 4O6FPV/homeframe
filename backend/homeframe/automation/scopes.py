"""What an API key may do: its scopes (docs/AUTOMATION-API.md, "Keys and scopes").

A scope is a promise to the person who made the key, in their words: the admin
shows each one with `label` and `hint`, and an action names the one scope it
needs (automation/core.py). `default` is whether a new key has it ticked:
`delete` never is, so nothing an assistant or a script can do to the
household's own things (a board, a countdown) is possible unless somebody
chose that for this key. `boards` never is either: it lets a key propose a
change to a board (automation/board_drafts.py), which a person then publishes
or discards; no scope lets a key publish.
"""

from __future__ import annotations

from dataclasses import dataclass

READ = "read"
SCREENS = "screens"
LISTS = "lists"
TV = "tv"
MEDIA = "media"
DELETE = "delete"
BOARDS = "boards"
RULES = "rules"
#: An action every automation key may call, whatever its scopes: asking what
#: it holds, and asking an adult for more (automation/access.py). Never a
#: scope a key holds, and never one that does anything by itself.
ANYONE = ""
# An alert's buttons that call a Home Assistant service: Home Assistant's own
# integration only. Never offered for an API key (its automations are the
# house's own configuration; a script's buttons are not).
SERVICE_BUTTONS = "service_buttons"


@dataclass(frozen=True)
class Scope:
    id: str
    label: str
    hint: str
    default: bool


#: The scopes an API key can be given, in the order the admin lists them.
SCOPES: tuple[Scope, ...] = (
    Scope(READ, "Read",
          "See the screens, rooms, boards, lists, notes, timers and countdowns.", True),
    Scope(SCREENS, "Screens",
          "Show messages, cameras, pages and boards; raise alerts; announce; "
          "the next photo.", True),
    Scope(LISTS, "Lists and notes",
          "Add, tick off and remove list items; notes, timers and countdowns.", True),
    Scope(TV, "TVs and music", "Send the TVs commands; music mode's volume and tracks.", False),
    Scope(MEDIA, "Media requests",
          "Ask Seerr (Overseerr or Jellyseerr) for movies and shows: starts downloads.",
          False),
    Scope(BOARDS, "Propose board changes",
          "Read what a board's tiles could be, and propose adding, moving, resizing or "
          "removing tiles. Nothing changes on a screen until a person publishes it.", False),
    Scope(RULES, "Propose rules",
          "Propose a new rule (when something happens, show a message, switch a board...). "
          "Nothing runs until a person approves it.", False),
    Scope(DELETE, "Delete",
          "Delete boards and lists (kept in Activity for 30 days) and countdowns. "
          "Only for a key you trust with that.", False),
)

KEY_SCOPES = frozenset(scope.id for scope in SCOPES)
DEFAULT_SCOPES = tuple(scope.id for scope in SCOPES if scope.default)
#: Home Assistant's integration token: what its services have always done.
INTEGRATION_SCOPES = frozenset({READ, SCREENS, LISTS, TV, MEDIA, SERVICE_BUTTONS})


def clean(scopes: list[str] | None) -> list[str]:
    """The known scopes asked for, in the catalog's order. Unknown ones are an
    error, not silently dropped: a key must hold exactly what was asked."""
    wanted = set(scopes or [])
    unknown = wanted - KEY_SCOPES
    if unknown:
        raise ValueError(f"Not a scope: {', '.join(sorted(unknown))}")
    return [scope.id for scope in SCOPES if scope.id in wanted]


def catalog() -> list[dict[str, object]]:
    return [
        {"id": s.id, "label": s.label, "hint": s.hint, "default": s.default} for s in SCOPES
    ]
