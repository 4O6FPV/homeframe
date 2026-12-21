"""Paperless-ngx beside the household inbox: file a document there, and bring
new ones here (#138, #52).

The household inbox (panels/inbox.py) holds what the family shared from their
phones: a photo of a school letter, a PDF. Paperless-ngx is where many homes
keep such papers for good. Two directions, both optional:

- **Destination.** An item the admin has looked at is stored in Paperless
  (`store`): uploaded as it was shared, with a title and the household's tags
  (made in Paperless when they do not exist yet), and marked done here.
  Paperless then reads, dates and indexes it as it does any upload.
- **Source.** Documents that carry the household's *inbox tag* in Paperless
  (a scanner that files there, mail it consumed) are copied into the inbox as
  pending items (`pull`), each once, so they are seen on the admin's Home with
  everything else to act on. Nothing is changed in Paperless.

The server is usually on the home network, so requests go through
`ics._fetch` with the household's network allowed: the same guard as CalDAV
(never loopback, link-local or metadata addresses; the token never follows a
redirect to another host). The API token is in the encrypted secret store.

Size (#239): a document is as large as the household inbox takes
(`MAX_DOCUMENT_BYTES`, the inbox's 25 MB; it was the calendar fetch's 8 MB).
Both ways stream: a download is written to a file in the inbox as it comes,
an upload is read from the item's file as it goes, so a large scan never sits
in memory whole. A larger document is refused unread when Paperless says its
size, and cut off at the limit when it does not.
"""

from __future__ import annotations

import asyncio
import json
import secrets
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, BinaryIO
from urllib.parse import quote, urlencode

import httpx

from homeframe.core.logging import get_logger
from homeframe.panels.inbox import MAX_BYTES as MAX_DOCUMENT_BYTES
from homeframe.standalone import ics

log = get_logger(__name__)

#: Documents with the inbox tag are looked for this often.
PULL_SECONDS = 900.0
#: At most this many are copied in one look: a first run over years of
#: documents must not fill the inbox.
PULL_AT_ONCE = 5
#: How many imported document ids are remembered (the newest).
SEEN_KEPT = 500
MAX_TAGS = 10
#: An upload is read from its file in pieces this size.
CHUNK = 256 * 1024


class PaperlessError(ics.FeedError):
    """Paperless-ngx refused or could not be reached; `code`: denied (the
    token), not_found, too_large, unreachable, unreadable."""


def base_url(url: str) -> str:
    return ics.normalise_url(url).strip().rstrip("/")


async def _call(
    method: str,
    base: str,
    path: str,
    token: str,
    *,
    body: dict[str, Any] | None = None,
    content: ics.Body = None,
    content_type: str = "",
    raw: bool = False,
    transport: httpx.AsyncBaseTransport | None = None,
    sink: BinaryIO | None = None,
    length: int | None = None,
) -> Any:
    if not token:
        raise PaperlessError("Paperless-ngx is not connected.", code="denied")
    headers = {
        "User-Agent": "Homeframe",
        "Authorization": f"Token {token}",
        "Accept": "*/*" if raw else "application/json; version=5",
    }
    if body is not None:
        content = json.dumps(body).encode()
        content_type = "application/json"
    if content_type:
        headers["Content-Type"] = content_type
    if length is not None:
        # A streamed upload says its size, so it is not sent chunked.
        headers["Content-Length"] = str(length)
    try:
        answer = await ics._fetch(
            method, base_url(base) + path, lan=True, headers=headers, content=content,
            transport=transport, credentials=True, limit=MAX_DOCUMENT_BYTES, sink=sink,
        )
    except PaperlessError:
        raise
    except ics.FeedError as exc:
        words = str(exc).replace("The calendar is too large to show",
                                 "The document is larger than "
                                 f"{MAX_DOCUMENT_BYTES // (1024 * 1024)} MB").replace(
            "the calendar", "Paperless-ngx").replace("The calendar", "Paperless-ngx")
        raise PaperlessError(words, code=exc.code) from exc
    if answer.status in (401, 403):
        raise PaperlessError(
            "Paperless-ngx refused the token, or the token's user may not do that.",
            code="denied",
        )
    if answer.status == 404:
        raise PaperlessError("Paperless-ngx has nothing at that address.", code="not_found")
    if answer.status == 413:
        raise PaperlessError("Paperless-ngx says the file is too large.", code="too_large")
    if answer.status >= 300:
        raise PaperlessError(f"Paperless-ngx answered {answer.status}.", code="unreachable")
    if raw:
        return answer.body
    if not answer.body:
        return None
    try:
        return json.loads(answer.body)
    except ValueError as exc:
        raise PaperlessError(
            "That address did not answer like Paperless-ngx.", code="unreadable"
        ) from exc


async def check(base: str, token: str, *, transport: httpx.AsyncBaseTransport | None = None
                ) -> None:
    """The address is a Paperless-ngx and the token works: its tags answer."""
    if not ics.valid_url(base):
        raise PaperlessError("That is not a web address.", code="bad_url")
    answer = await _call("GET", base, "/api/tags/?page_size=1", token, transport=transport)
    if not isinstance(answer, dict) or "results" not in answer:
        raise PaperlessError("That address did not answer like Paperless-ngx.", code="unreadable")


async def tag_id(
    base: str, token: str, name: str, *, create: bool,
    transport: httpx.AsyncBaseTransport | None = None,
) -> int | None:
    """The tag's id by its name (any case); made when `create` and missing."""
    query = urlencode({"name__iexact": name, "page_size": "5"})
    answer = await _call("GET", base, f"/api/tags/?{query}", token, transport=transport)
    for found in (answer or {}).get("results") or []:
        if str(found.get("name") or "").lower() == name.lower():
            return int(found["id"])
    if not create:
        return None
    made = await _call("POST", base, "/api/tags/", token, body={"name": name},
                       transport=transport)
    try:
        return int((made or {})["id"])
    except (KeyError, TypeError, ValueError) as exc:
        raise PaperlessError("Paperless-ngx would not make the tag.", code="unreadable") from exc


def _multipart(
    fields: list[tuple[str, str]], *, filename: str, content_type: str, data: bytes | Path
) -> tuple[ics.Body, str, int]:
    """The upload's body (streamed from `data` when it is a file), its
    content type and its length."""
    boundary = "homeframe" + secrets.token_hex(12)
    parts: list[bytes] = []
    for name, value in fields:
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'.encode()
            + value.encode() + b"\r\n"
        )
    safe = "".join(ch for ch in filename if ch.isalnum() or ch in "._- ") or "document"
    parts.append(
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="document"; '
            f'filename="{safe}"\r\nContent-Type: {content_type}\r\n\r\n'
        ).encode()
    )
    head = b"".join(parts)
    tail = f"\r\n--{boundary}--\r\n".encode()
    kind = f"multipart/form-data; boundary={boundary}"
    if isinstance(data, bytes):
        return head + data + tail, kind, len(head) + len(data) + len(tail)
    path = data

    async def body() -> AsyncIterator[bytes]:
        yield head
        with path.open("rb") as handle:
            while chunk := await asyncio.to_thread(handle.read, CHUNK):
                yield chunk
        yield tail

    return body, kind, len(head) + path.stat().st_size + len(tail)


async def store(
    base: str,
    token: str,
    data: bytes | Path,
    *,
    filename: str,
    content_type: str,
    title: str = "",
    tags: list[str] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> str:
    """Upload a document (its bytes, or a file streamed as it is sent) with a
    title and tags; answers Paperless's task id (it reads the document in the
    background)."""
    names: list[str] = []
    for tag in tags or []:
        text = str(tag).strip()[:60]
        if text and text.lower() not in {n.lower() for n in names}:
            names.append(text)
    fields: list[tuple[str, str]] = []
    if title.strip():
        fields.append(("title", title.strip()[:120]))
    for name in names[:MAX_TAGS]:
        found = await tag_id(base, token, name, create=True, transport=transport)
        if found is not None:
            fields.append(("tags", str(found)))
    body, kind, length = _multipart(fields, filename=filename, content_type=content_type,
                                    data=data)
    answer = await _call(
        "POST", base, "/api/documents/post_document/", token, content=body, content_type=kind,
        transport=transport, length=length,
    )
    return str(answer or "")


async def tagged(
    base: str, token: str, tag: str, *, transport: httpx.AsyncBaseTransport | None = None
) -> list[dict[str, Any]]:
    """The newest documents carrying `tag`: [{"id", "title"}] ([] when the tag
    does not exist yet)."""
    found = await tag_id(base, token, tag, create=False, transport=transport)
    if found is None:
        return []
    query = urlencode({"tags__id__all": str(found), "ordering": "-added", "page_size": "25"})
    answer = await _call("GET", base, f"/api/documents/?{query}", token, transport=transport)
    out = []
    for item in (answer or {}).get("results") or []:
        try:
            out.append({"id": int(item["id"]), "title": str(item.get("title") or "")[:120]})
        except (KeyError, TypeError, ValueError):
            continue
    return out


async def download(
    base: str, token: str, document_id: int, path: Path, *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> int:
    """A document written to `path` as it streams in, at most
    `MAX_DOCUMENT_BYTES`; how many bytes it was. Too large: PaperlessError
    `too_large`, with what came so far left in `path` for the caller to
    remove."""
    with path.open("wb") as sink:
        await _call(
            "GET", base, f"/api/documents/{quote(str(int(document_id)))}/download/", token,
            raw=True, transport=transport, sink=sink,
        )
    return path.stat().st_size


# --- the household inbox ------------------------------------------------------------------


def _note(hub: Any, exc: ics.FeedError | None) -> None:
    if exc is None:
        hub.service_errors.pop("paperless", None)
        hub.service_checked["paperless"] = hub._now()
    else:
        hub.service_errors["paperless"] = str(exc)
        log.info("paperless_failed", code=exc.code)


async def store_item(ctx: Any, item_id: str, *, title: str = "",
                     tags: list[str] | None = None, by: str = "") -> dict[str, Any]:
    """Store one inbox item in Paperless and mark it done; the item."""
    from homeframe.panels.inbox import inbox_of  # noqa: PLC0415 - only when used

    hub = ctx.local
    link = hub.config().paperless
    if link is None:
        raise PaperlessError("Paperless-ngx is not connected.", code="denied")
    inbox = inbox_of(ctx)
    path, record = inbox.file(item_id)
    if path is None or not path.exists():
        from homeframe.core.errors import Invalid  # noqa: PLC0415

        # A pasted text, or an original the retention setting deleted.
        raise Invalid("That item has no file to store.")
    wanted = [*link.tags, *(tags or [])]
    name = str(record.get("name") or "") or f"inbox-{record['id']}"
    if not name.lower().endswith(f".{record['ext']}"):
        name = f"{name}.{record['ext']}"
    try:
        task = await store(
            link.url, hub.store.service_token("paperless"), path, filename=name,
            content_type=str(record["content_type"]),
            title=title or str(record.get("name") or record.get("note") or ""),
            tags=wanted, transport=hub._transport,
        )
    except ics.FeedError as exc:
        _note(hub, exc)
        raise
    _note(hub, None)
    return inbox.filed(item_id, {"service": "paperless", "at": hub._now(), "task": task}, by=by)


def _read_soon(ctx: Any, record: dict[str, Any]) -> None:
    """A document brought in is read like anything else shared to the inbox
    (when the household turned reading on), so it can propose events too."""
    try:
        from homeframe.inbox.service import service_of  # noqa: PLC0415

        service_of(ctx).added(record)
    except Exception:  # noqa: BLE001 - reading is optional; the item is in
        log.exception("paperless_read_failed", item=record.get("id"))


async def pull(ctx: Any, *, force: bool = False) -> int:
    """Copy documents with the inbox tag into the household inbox, each once;
    how many came in. Quiet when Paperless is not connected or no tag is set."""
    from homeframe.core.errors import Invalid  # noqa: PLC0415
    from homeframe.panels.inbox import inbox_of  # noqa: PLC0415

    hub = ctx.local
    link = hub.config().paperless
    if link is None or not link.inbox_tag:
        return 0
    now = hub._now()
    if not force and now - hub.service_pulled.get("paperless", 0.0) < PULL_SECONDS:
        return 0
    hub.service_pulled["paperless"] = now
    # One look at a time: the loop's and the admin's "look now" must not both
    # copy the same document.
    async with hub._list_locks.setdefault("paperless inbox", asyncio.Lock()):
        return await _pull(ctx, inbox_of(ctx), Invalid)


async def _pull(ctx: Any, inbox: Any, invalid: type[Exception]) -> int:
    hub = ctx.local
    link = hub.config().paperless
    if link is None or not link.inbox_tag:
        return 0
    token = hub.store.service_token("paperless")
    seen = set(link.seen)
    #: Dealt with in this look (copied in, or passed over for good), and how
    #: many of them were copied in.
    handled: list[int] = []
    brought = 0
    try:
        found = await tagged(link.url, token, link.inbox_tag, transport=hub._transport)
        for document in found:
            if document["id"] in seen or len(handled) >= PULL_AT_ONCE:
                continue
            incoming = inbox.incoming()
            try:
                await download(link.url, token, document["id"], incoming,
                               transport=hub._transport)
                record = inbox.add_path(
                    incoming, name=document["title"], note="", by="paperless",
                    by_name="Paperless-ngx", via="paperless",
                )
                _read_soon(ctx, record)
                brought += 1
            except invalid:
                # Not a photo or a PDF (an office file with no archive copy):
                # passed over for good, not asked for again every time.
                log.info("paperless_document_skipped", document=document["id"])
            except ics.FeedError as exc:
                if exc.code != "too_large":
                    raise
                # Larger than a fetch may be: passed over for good as well.
                log.info("paperless_document_too_large", document=document["id"])
            finally:
                incoming.unlink(missing_ok=True)
            handled.append(document["id"])
    except ics.FeedError as exc:
        _note(hub, exc)
    else:
        _note(hub, None)
    if handled:
        def apply(config: Any) -> None:
            if config.paperless is not None:
                config.paperless.seen = [*config.paperless.seen, *handled][-SEEN_KEPT:]

        hub.store.update(apply)
    return brought
