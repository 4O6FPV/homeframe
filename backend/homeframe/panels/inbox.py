"""The household inbox's store (#127, #52).

A photo or a PDF shared to Homeframe from someone's phone (the app's share
sheet), dropped on the admin, or forwarded by email, and a piece of text pasted
in, lands here as a **pending** item: kept as it was sent, with who sent it.

- one record per item in the `household_inbox` collection, `status` pending,
  done or dismissed, and `kind` (photo, pdf or text) for what reads it;
- the file itself beside the records, under the data directory, never served
  except to an admin, and only as the type it was checked to be; a text item
  keeps its words in the record;
- a photo by its link (inbox/links.py) keeps only `link`: the picture is
  fetched when it is read or opened, and never kept here;
- `reading`, where the inbox's reader (inbox/service.py) says how far it got,
  and `proposals`, what it suggests (inbox/proposals.py), each waiting for a
  person to approve, edit or reject it (inbox/decide.py);
- `history`, every reading and decision, oldest first, as the audit trail
  has them too.

The file stays on this server. Only the reader the household chose sees it,
and only once someone turned reading on (inbox/settings.py).
"""

from __future__ import annotations

import secrets
import threading
import time
from pathlib import Path
from typing import Any

from homeframe.core.errors import Invalid
from homeframe.core.logging import get_logger
from homeframe.storage.json_store import RecordNotFound

log = get_logger(__name__)

COLLECTION = "household_inbox"
#: A phone photo or a scanned flyer; larger is not something to read.
MAX_BYTES = 25 * 1024 * 1024
#: Pending items kept at most; the oldest finished ones go first.
KEEP = 200
NOTE_MAX = 300
NAME_MAX = 120
#: A pasted or forwarded text: a long email is still one email.
TEXT_MAX = 20_000
#: Decisions and readings kept on an item (the audit trail keeps them all).
HISTORY_KEEP = 60
STATUSES = ("pending", "done", "dismissed")

#: What the file's first bytes must say, by kind, and the type it is served as.
_SIGNATURES: tuple[tuple[bytes, int, str, str, str], ...] = (
    # (bytes, at offset, kind, content type, extension)
    (b"%PDF-", 0, "pdf", "application/pdf", "pdf"),
    (b"\xff\xd8\xff", 0, "photo", "image/jpeg", "jpg"),
    (b"\x89PNG\r\n\x1a\n", 0, "photo", "image/png", "png"),
    (b"WEBP", 8, "photo", "image/webp", "webp"),
    (b"GIF8", 0, "photo", "image/gif", "gif"),
    (b"ftypheic", 4, "photo", "image/heic", "heic"),
    (b"ftypheix", 4, "photo", "image/heic", "heic"),
    (b"ftypmif1", 4, "photo", "image/heif", "heif"),
    (b"ftypavif", 4, "photo", "image/avif", "avif"),
)


def sniff(data: bytes) -> tuple[str, str, str] | None:
    """(kind, content type, extension) from the file's own bytes, or None."""
    for magic, at, kind, content_type, ext in _SIGNATURES:
        if data[at:at + len(magic)] == magic:
            if ext == "webp" and data[:4] != b"RIFF":
                continue
            return kind, content_type, ext
    return None


#: Enough of a file's start for `sniff`.
SNIFF_BYTES = 64


def _checked(head: bytes, size: int) -> tuple[str, str, str]:
    if size <= 0:
        raise Invalid("That file is empty.")
    if size > MAX_BYTES:
        raise Invalid(f"That file is larger than {MAX_BYTES // (1024 * 1024)} MB.")
    found = sniff(head)
    if found is None:
        raise Invalid("Only a photo or a PDF can go to the household inbox.")
    return found


class Inbox:
    def __init__(self, ctx: Any) -> None:
        self._col = ctx.store.collection(COLLECTION, revisions=False)
        self._dir = Path(ctx.settings.data_dir) / "inbox"
        self._lock = threading.Lock()

    def _file(self, record: dict[str, Any]) -> Path | None:
        if not record.get("ext"):
            return None  # a text item: its words are in the record
        return self._dir / f"{record['id']}.{record['ext']}"

    def add(self, data: bytes, *, name: str, note: str, by: str, by_name: str,
            via: str, text: str = "") -> dict[str, Any]:
        """Keep a shared file as a pending item. Invalid for anything that is
        not a photo or a PDF, an empty file, or one that is too large."""
        found = _checked(data, len(data))
        return self._keep(found, len(data), lambda path: path.write_bytes(data), name=name,
                          note=note, by=by, by_name=by_name, via=via, text=text)

    def incoming(self) -> Path:
        """A fresh file beside the items for a download to stream into, then
        `add_path`. The caller removes it if it is never added."""
        self._dir.mkdir(parents=True, exist_ok=True)
        return self._dir / f".incoming-{secrets.token_hex(8)}"

    def add_path(self, source: Path, *, name: str, note: str, by: str, by_name: str,
                 via: str, text: str = "") -> dict[str, Any]:
        """`add` for a file already on disk (from `incoming`): checked by its
        size and first bytes, and moved into place, never read whole."""
        size = source.stat().st_size
        with source.open("rb") as handle:
            head = handle.read(SNIFF_BYTES)
        found = _checked(head, size)
        return self._keep(found, size, lambda path: source.replace(path), name=name,
                          note=note, by=by, by_name=by_name, via=via, text=text)

    def _keep(self, found: tuple[str, str, str], size: int, place, **fields: str
              ) -> dict[str, Any]:
        kind, content_type, ext = found
        record = _new(kind=kind, content_type=content_type, ext=ext, size=size, **fields)
        with self._lock:
            self._dir.mkdir(parents=True, exist_ok=True)
            path = self._file(record)
            assert path is not None
            place(path)
            path.chmod(0o600)
            self._col.put(record["id"], record)
            self._prune()
        log.info("inbox_added", item=record["id"], kind=kind, by=fields["by"],
                 via=fields["via"])
        return record

    def add_text(self, text: str, *, name: str, note: str, by: str, by_name: str,
                 via: str) -> dict[str, Any]:
        """Keep words (pasted in the admin, or an email's body) as a pending item."""
        words = "".join(ch for ch in (text or "") if ch.isprintable() or ch in "\n\t").strip()
        if not words:
            raise Invalid("Write or paste something first.")
        record = _new(kind="text", content_type="text/plain", ext="", size=len(words.encode()),
                      name=name, note=note, by=by, by_name=by_name, via=via,
                      text=words[:TEXT_MAX])
        with self._lock:
            self._col.put(record["id"], record)
            self._prune()
        log.info("inbox_added", item=record["id"], kind="text", by=by, via=via)
        return record

    def add_link(self, url: str, content_type: str, *, name: str, note: str, by: str,
                 by_name: str, via: str) -> dict[str, Any]:
        """Keep a photo's link (inbox/links.py, which checked it) as a pending item."""
        record = _new(kind="photo", content_type=content_type, ext="", size=0, name=name,
                      note=note, by=by, by_name=by_name, via=via, text="")
        record["link"] = url
        with self._lock:
            self._col.put(record["id"], record)
            self._prune()
        log.info("inbox_added", item=record["id"], kind="photo", by=by, via=via, link=True)
        return record

    def update(self, item_id: str, change: Any) -> dict[str, Any]:
        """Read, change (`change(record)` edits it in place) and write, as one."""
        with self._lock:
            record = self.get(item_id)
            change(record)
            history = record.get("history") or []
            record["history"] = history[-HISTORY_KEEP:]
            self._col.put(item_id, record)
        return record

    def forget_file(self, item_id: str) -> dict[str, Any]:
        """Delete the original file and keep the record (the retention setting)."""
        with self._lock:
            record = self.get(item_id)
            path = self._file(record)
            if path is not None:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    log.exception("inbox_file_unlink_failed", item=item_id)
            record["file_gone"] = time.time()
            record["text"] = ""
            if record.get("link"):
                record["link"] = ""
            self._col.put(item_id, record)
        return record

    def _prune(self) -> None:
        records = self.items()
        if len(records) <= KEEP:
            return
        # Finished ones first, oldest first; a pending one only past the cap.
        order = sorted(records, key=lambda r: (r["status"] == "pending", r["at"]))
        for record in order[: len(records) - KEEP]:
            self._remove(record)

    def _remove(self, record: dict[str, Any]) -> None:
        path = self._file(record)
        try:
            if path is not None:
                path.unlink(missing_ok=True)
        except OSError:
            log.exception("inbox_file_unlink_failed", item=record.get("id"))
        try:
            self._col.delete(record["id"])
        except RecordNotFound:
            pass

    def items(self) -> list[dict[str, Any]]:
        out = []
        for record in self._col.list_all():
            if isinstance(record, dict) and record.get("id") and record.get("kind"):
                out.append(record)
        return sorted(out, key=lambda r: float(r.get("at") or 0), reverse=True)

    def pending(self) -> list[dict[str, Any]]:
        return [r for r in self.items() if r.get("status") == "pending"]

    def get(self, item_id: str) -> dict[str, Any]:
        if not item_id.isalnum() or len(item_id) > 32:
            raise RecordNotFound(item_id)
        return self._col.get(item_id)

    def file(self, item_id: str) -> tuple[Path | None, dict[str, Any]]:
        record = self.get(item_id)
        if record.get("file_gone"):
            return None, record
        return self._file(record), record

    def mark(self, item_id: str, status: str) -> dict[str, Any]:
        if status not in STATUSES:
            raise Invalid("Pending, done or dismissed.")
        with self._lock:
            record = {**self.get(item_id), "status": status}
            self._col.put(item_id, record)
        return record

    def filed(self, item_id: str, where: dict[str, Any], by: str = "") -> dict[str, Any]:
        """The item was stored in a document service (Paperless-ngx, a
        Nextcloud folder): remembered on it and in its history, and it is done
        unless a proposal from it still waits to be decided."""

        def change(record: dict[str, Any]) -> None:
            record["filed"] = where
            record.setdefault("history", []).append({
                "at": float(where.get("at") or time.time()), "by": by[:64],
                "what": "filed", "service": where.get("service"),
            })
            waiting = any(p.get("status") in ("proposed", "writing")
                          for p in record.get("proposals") or [])
            if record.get("status") == "pending" and not waiting:
                record["status"] = "done"

        return self.update(item_id, change)

    def delete(self, item_id: str) -> None:
        with self._lock:
            self._remove(self.get(item_id))


def _new(*, kind: str, content_type: str, ext: str, size: int, name: str, note: str,
         by: str, by_name: str, via: str, text: str) -> dict[str, Any]:
    return {
        "id": secrets.token_hex(6),
        "kind": kind,
        "content_type": content_type,
        "ext": ext,
        "bytes": size,
        "name": "".join(ch for ch in (name or "").strip() if ch.isprintable())[:NAME_MAX],
        "note": (note or "").strip()[:NOTE_MAX],
        "text": (text or "")[:TEXT_MAX],
        "by": by,
        "by_name": by_name[:128],
        "via": via,
        "at": time.time(),
        "status": "pending",
        # How far the reader got (inbox/service.py): none until reading is on.
        "reading": {"state": "none"},
        # What the reader proposes from it, each to approve, edit or reject.
        "proposals": [],
        "history": [],
    }


def public(record: dict[str, Any]) -> dict[str, Any]:
    """What the admin is told about an item."""
    out = {k: record.get(k) for k in (
        "id", "kind", "content_type", "bytes", "name", "note", "by_name", "via", "at",
        "status", "proposals", "title",
    )}
    out["text"] = (record.get("text") or "")[:2000]
    out["reading"] = record.get("reading") or {"state": "none"}
    out["proposals"] = record.get("proposals") or []
    out["history"] = (record.get("history") or [])[-20:]
    out["file"] = bool(record.get("ext") or record.get("link")) and not record.get("file_gone")
    if record.get("link"):
        # Where it points, by host: the whole link can carry a shared album's key.
        from urllib.parse import urlsplit

        out["link_host"] = (urlsplit(str(record["link"])).hostname or "")[:255]
    if isinstance(record.get("filed"), dict):
        out["filed"] = {k: record["filed"].get(k) for k in ("service", "at")}
    return out


def inbox_of(ctx: Any) -> Inbox:
    held = getattr(ctx, "_household_inbox", None)
    if held is None:
        held = Inbox(ctx)
        ctx._household_inbox = held  # noqa: SLF001
    return held
