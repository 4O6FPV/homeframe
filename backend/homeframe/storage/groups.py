"""Group persistence, and the suggestions that mean a fresh install already
has "Kitchen lights" before anybody opens the builder.

The suggestion pass is the part worth care. Home Assistant's area registry
already describes the house — this room has these lights, that room has those
blinds — and turning that into a group per (area × domain) is a mechanical
transform. Doing it means the first time somebody opens this dashboard the
groups they would have built by hand are already there and already named.

Two rules keep it from being annoying:

  - **Suggestions never overwrite.** A group whose `source` is `area` and which
    the user has not edited can be refreshed from HA. One they *have* edited is
    theirs, and a later sync leaves it alone. Getting this wrong means somebody
    carefully removes the hallway lamp from "kitchen lights" and finds it back
    the next morning.
  - **A group of one is not a group.** An area with a single light does not need
    a group card; it needs a light card. Suggesting one anyway fills the builder
    with noise that has to be deleted before the real work starts.
"""

from __future__ import annotations

import re

from homeframe.core.logging import get_logger
from homeframe.models.group import (
    GROUP_COLLECTION,
    GROUP_SCHEMA_VERSION,
    Group,
    infer_domain,
    resolve_members,
)
from homeframe.storage.json_store import JsonStore, RecordNotFound, StorageError

log = get_logger(__name__)

# Domains where "operate all of them at once" is a thing anybody wants. A group
# of thermostats or media players is a list, not a control, and suggesting one
# implies a bulk action that does not exist.
SUGGESTIBLE_DOMAINS = ("light", "cover", "switch", "fan")

# What each suggested group is called. "Kitchen lights", not "light.kitchen".
DOMAIN_NOUNS = {
    "light": "lights",
    "cover": "blinds",
    "switch": "switches",
    "fan": "fans",
}

MIN_MEMBERS = 2


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")
    return slug or "group"


class GroupStore:
    def __init__(self, store: JsonStore) -> None:
        self._records = store.collection(
            GROUP_COLLECTION, current_version=GROUP_SCHEMA_VERSION
        )

    def list(self) -> list[Group]:
        groups = [Group.model_validate(record) for record in self._records.list_all()]
        groups.sort(key=lambda group: group.name.lower())
        return groups

    def by_id(self) -> dict[str, Group]:
        return {group.id: group for group in self.list()}

    def get(self, group_id: str) -> Group | None:
        try:
            return Group.model_validate(self._records.get(group_id))
        except (RecordNotFound, StorageError):
            return None

    def save(self, group: Group) -> Group:
        self._records.put(group.id, group.model_dump(mode="json"))
        return group

    def delete(self, group_id: str) -> None:
        try:
            self._records.delete(group_id)
        except (RecordNotFound, StorageError):
            pass
        # A deleted group may still be referenced by its parents. Leaving the
        # dangling reference is safe — resolution skips a member it cannot find
        # — but leaving it *visible* means an editor showing a member that is
        # not there, so parents are tidied here.
        prefix = f"group:{group_id}"
        for parent in self.list():
            if prefix in parent.members:
                parent.members = [m for m in parent.members if m != prefix]
                self.save(parent)

    def resolve(self, group_id: str) -> list[str]:
        return resolve_members(group_id, self.by_id())

    # --- suggestions -------------------------------------------------------

    def suggest(self, areas: list[dict], entities: list[dict]) -> list[Group]:
        """Groups HA's own layout implies, which do not exist here yet.

        Takes plain dicts rather than registry objects so this is testable
        without a Home Assistant, which is the difference between this being
        covered and being hoped about.
        """
        existing = {group.id for group in self.list()}
        by_area: dict[str, dict[str, list[str]]] = {}

        for entity in entities:
            area_id = entity.get("area_id")
            entity_id = entity.get("entity_id") or ""
            if not area_id or "." not in entity_id:
                continue
            domain = entity_id.split(".", 1)[0]
            if domain not in SUGGESTIBLE_DOMAINS:
                continue
            if entity.get("disabled") or entity.get("hidden"):
                continue
            by_area.setdefault(area_id, {}).setdefault(domain, []).append(entity_id)

        area_names = {area.get("area_id"): area.get("name") for area in areas}

        suggestions: list[Group] = []
        for area_id, domains in by_area.items():
            area_name = area_names.get(area_id) or area_id
            for domain, entity_ids in domains.items():
                if len(entity_ids) < MIN_MEMBERS:
                    continue
                group_id = f"{slugify(area_name)}_{domain}"
                if group_id in existing:
                    continue
                suggestions.append(
                    Group(
                        id=group_id,
                        name=f"{area_name} {DOMAIN_NOUNS.get(domain, domain)}",
                        members=sorted(entity_ids),
                        domain=domain,
                        source="area",
                        area_id=area_id,
                    )
                )

        suggestions.sort(key=lambda group: group.name.lower())
        return suggestions

    def accept(self, suggestions: list[Group]) -> list[Group]:
        """Store suggestions, skipping any id that now exists.

        Re-checked at write time rather than trusting the list the client sent
        back: between rendering the suggestions and accepting them, somebody may
        have created a group by hand with the same name, and overwriting it
        would silently discard their work.
        """
        saved: list[Group] = []
        existing = {group.id for group in self.list()}
        for suggestion in suggestions:
            if suggestion.id in existing:
                continue
            saved.append(self.save(suggestion))
        if saved:
            log.info("groups_suggested_accepted", count=len(saved))
        return saved

    # --- what a group is, resolved ----------------------------------------

    def describe(self, group: Group) -> dict:
        entity_ids = self.resolve(group.id)
        return {
            **group.model_dump(mode="json"),
            "entity_ids": entity_ids,
            "member_count": len(entity_ids),
            "resolved_domain": group.domain or infer_domain(entity_ids),
        }

    # --- expanding a dashboard --------------------------------------------

    def expand_dashboard(self, dashboard):
        """Replace every `group_id` reference with the entities it resolves to.

        Done here, on the way out to a panel, rather than in the runtime. Two
        reasons, and both matter:

        The subscription scope (FR-HA-6 — a dashboard with 12 entities produces
        a subscription of exactly those 12) is computed by walking widget
        config. A widget that says only `group_id` names no entities, so the
        panel would subscribe to nothing and the tile would never update.

        And it means renaming a group, or changing who is in it, takes effect on
        every panel showing it without republishing a single dashboard — the
        expansion happens each time a panel connects, so the membership a panel
        holds is the membership as of its last connect.

        Returns a copy. Mutating the stored dashboard would persist the
        expansion, which is exactly the drift that keeping groups as references
        exists to prevent.
        """
        if dashboard is None:
            return None

        lookup = self.by_id()
        if not lookup:
            return dashboard

        record = dashboard.model_copy(deep=True)
        for page in record.pages:
            for widget in page.widgets:
                group_id = (widget.config or {}).get("group_id")
                if not group_id:
                    continue
                group = lookup.get(group_id)
                if group is None:
                    # A dashboard pointing at a group somebody deleted. Left
                    # empty rather than dropped, so the tile renders its own
                    # "nothing here" state instead of vanishing from a wall
                    # with no explanation.
                    widget.config["entity_ids"] = []
                    continue
                widget.config["entity_ids"] = resolve_members(group_id, lookup)
                widget.config.setdefault("name", group.name)
                if group.icon:
                    widget.config.setdefault("icon", group.icon)
                domain = group.domain or infer_domain(widget.config["entity_ids"])
                if domain:
                    widget.config.setdefault("group_domain", domain)
        return record
