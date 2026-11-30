"""Whether the Home Assistant things a setting names exist: checked on save, kept as a status.

A setting that names an entity or an action (a phone's notify action, an
announcement script, a shopping list, LLM Vision's provider) used to be
stored as typed and only found wrong when it was used: the phone push failed
in a log line, the shopping run answered a raw 502. Saving now asks Home
Assistant, and a name it does not have is refused with a sentence that says
so. Without a Home Assistant connection nothing can be checked, so nothing is
refused: the status board (core/degraded_checks.py `picked_entities`) says
what is missing once it is connected.
"""

from __future__ import annotations

from typing import Any

from homeframe.core.logging import get_logger

log = get_logger(__name__)

#: Actions (services) that are checked as actions, not entities.
ACTION_DOMAINS = ("notify",)


class Missing(ValueError):
    """Names Home Assistant does not have; `str()` is the admin's sentence."""

    def __init__(self, names: list[str]) -> None:
        self.names = names
        listed = ", ".join(names)
        super().__init__(
            f"Home Assistant has no {listed}. Pick one it has, or create it in Home "
            "Assistant first.")


def known_entity(ctx: Any, entity_id: str) -> bool | None:
    """True or False from what this server already holds; None when it cannot say
    (Home Assistant's registry not loaded). Scripts without a unique id are in no
    registry, so a script also counts when its state is known."""
    registry = getattr(ctx, "registry", None)
    if registry is None or not getattr(registry, "is_synced", False):
        return None
    if registry.get_entity(entity_id) is not None:
        return True
    states = getattr(ctx, "states", None)
    return bool(states is not None and states.get(entity_id) is not None)


async def missing(ctx: Any, names: list[str | None]) -> list[str]:
    """The names among `names` Home Assistant does not have ([] when it cannot be asked).

    Actions such as notify.<phone> are looked up in Home Assistant's services.
    Entities in the registry first; one the registry does not hold (a YAML entity
    without a unique id) in Home Assistant's states, asked once; a script also
    as a service (a YAML script is one even without an entity). Anything that
    cannot be asked is not refused."""
    wanted = [n for n in dict.fromkeys(names) if n]
    if not wanted or not getattr(getattr(ctx, "ha", None), "is_connected", False):
        return []
    cache: dict[str, Any] = {}

    async def ask(command: str) -> Any:
        if command not in cache:
            try:
                cache[command] = await ctx.ha.send_command(command)
            except Exception as exc:  # noqa: BLE001 - cannot ask: cannot refuse
                log.info("picked_lookup_unavailable", command=command, error=str(exc))
                cache[command] = None
        return cache[command]

    async def has_service(domain: str, name: str) -> bool | None:
        services = await ask("get_services")
        if not isinstance(services, dict) or not services:
            return None
        return name in (services.get(domain) or {})

    async def has_state(entity_id: str) -> bool | None:
        states = await ask("get_states")
        if not isinstance(states, list):
            return None
        return any(isinstance(s, dict) and s.get("entity_id") == entity_id for s in states)

    out: list[str] = []
    for name in wanted:
        domain, _, rest = name.partition(".")
        if domain in ACTION_DOMAINS:
            found = await has_service(domain, rest)
        elif known_entity(ctx, name):
            found = True
        elif domain == "script" and await has_service("script", rest):
            found = True
        else:
            found = await has_state(name)
        if found is False:
            out.append(name)
    return out


async def require(ctx: Any, names: list[str | None]) -> None:
    """Raise Missing for the names Home Assistant does not have."""
    gone = await missing(ctx, names)
    if gone:
        raise Missing(gone)


async def llm_vision_provider_missing(ctx: Any, provider: str | None) -> bool:
    """Whether LLM Vision has no provider (config entry) with this id. False when
    it cannot be asked."""
    if not provider or not getattr(getattr(ctx, "ha", None), "is_connected", False):
        return False
    try:
        entries = await ctx.ha.send_command("config_entries/get", domain="llmvision")
    except Exception as exc:  # noqa: BLE001 - cannot ask: cannot refuse
        log.info("picked_llmvision_unavailable", error=str(exc))
        return False
    if not isinstance(entries, list):
        return False
    return provider not in {e.get("entry_id") for e in entries if isinstance(e, dict)}
