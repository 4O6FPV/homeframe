"""Board templates installed from `.homeframe` files, beside the built-in ones.

One record per installed template in the `board_packages` collection: the
checked document exactly as it will be shared again, its re-encoded preview
pictures, where it came from (the file's sha256, its release, when and by
whom) and the boards its install made. Uninstalling goes through the trash
(storage/trash.py), so Activity can put it back.
"""

from __future__ import annotations

import base64
from typing import Any

from homeframe.core.board_templates import BoardTemplate
from homeframe.packages import schema
from homeframe.storage.json_store import JsonStore, RecordNotFound, StorageError

PACKAGE_COLLECTION = "board_packages"


def to_template(doc: schema.BoardDoc) -> BoardTemplate:
    """The installed board as a template the room window can start from."""
    return BoardTemplate(
        id=doc.id,
        name=doc.name,
        description=doc.description,
        tiles=tuple(tile.widget for tile in doc.layout.tiles),
        scenes=tuple(doc.layout.scenes),
        settings=doc.layout.settings.as_window(),
        night_states=tuple(doc.layout.night_states) or None,
        arrange=(
            doc.layout.arrange.model_dump(mode="json", exclude_defaults=True)
            if doc.layout.arrange is not None
            else None
        ),
        roles=tuple(tile.bind for tile in doc.layout.tiles),
    )


class Installed:
    def __init__(self, store: JsonStore) -> None:
        self._col = store.collection(PACKAGE_COLLECTION)

    def records(self) -> list[dict[str, Any]]:
        out = []
        for record in self._col.list_all():
            try:
                record["_doc"] = schema.BoardDoc.model_validate(record["document"])
            except Exception:  # noqa: BLE001, S112 - a record that no longer reads is not offered
                continue
            out.append(record)
        out.sort(key=lambda r: str((r.get("origin") or {}).get("installed_at") or ""))
        return out

    def get(self, template_id: str) -> dict[str, Any] | None:
        try:
            record = self._col.get(template_id)
        except (RecordNotFound, StorageError):
            return None
        try:
            record["_doc"] = schema.BoardDoc.model_validate(record["document"])
        except Exception:  # noqa: BLE001
            return None
        return record

    def doc(self, template_id: str) -> schema.BoardDoc | None:
        record = self.get(template_id)
        return record["_doc"] if record else None

    def template(self, template_id: str) -> BoardTemplate | None:
        doc = self.doc(template_id)
        return to_template(doc) if doc else None

    def templates(self) -> list[BoardTemplate]:
        return [to_template(record["_doc"]) for record in self.records()]

    def exists(self, template_id: str) -> bool:
        return self._col.exists(template_id)

    def put(
        self,
        doc: schema.BoardDoc,
        *,
        assets: dict[str, bytes],
        credits: dict[str, dict[str, str]],
        origin: dict[str, Any],
        boards: list[str],
    ) -> dict[str, Any]:
        record = {
            "id": doc.id,
            "document": doc.model_dump(mode="json", by_alias=True),
            "assets": {name: base64.b64encode(blob).decode() for name, blob in assets.items()},
            "credits": credits,
            "origin": origin,
            "boards": boards,
        }
        self._col.put(doc.id, record)
        return record

    def asset(self, template_id: str, name: str) -> bytes | None:
        record = self.get(template_id)
        encoded = (record or {}).get("assets", {}).get(name)
        return base64.b64decode(encoded) if isinstance(encoded, str) else None

    def delete(self, template_id: str) -> None:
        self._col.delete(template_id)


def installed_of(ctx: Any) -> Installed:
    installed = getattr(ctx, "_installed_packages", None)
    if installed is None:
        installed = Installed(ctx.store)
        ctx._installed_packages = installed  # noqa: SLF001
    return installed
