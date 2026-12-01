"""The marker a local source returns for a command that is not its own.

`HAClient.send_command` offers every command to its local sources first
(standalone/hub.py); `NOT_LOCAL` means "send it to Home Assistant".
"""

NOT_LOCAL: object = object()

#: The entity ids the local sources answer for (standalone/model.py).
LOCAL_PREFIXES: tuple[str, ...] = ("calendar.homeframe_", "todo.homeframe_")
LOCAL_WEATHER = "weather.homeframe"
#: The shopping list every install has (standalone/model.py `default_lists`).
LOCAL_SHOPPING = "todo.homeframe_shopping"


def is_local(entity_id: object) -> bool:
    return isinstance(entity_id, str) and (
        entity_id == LOCAL_WEATHER or entity_id.startswith(LOCAL_PREFIXES)
    )
