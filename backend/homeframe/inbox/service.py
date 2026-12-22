"""The household inbox's reading, retention and email clock.

An item that arrives (a phone's share, a drop on the admin, a pasted text, a
forwarded email) is read straight away when the household turned reading on
(inbox/settings.py), one at a time; otherwise it waits as a to-do, and Read on
it reads it later. Reading again keeps what was already approved or rejected
and replaces only what was still waiting.

Once an hour the clock deletes originals older than the retention setting, and
every few minutes it reads the email mailbox when one is set up. The Telegram
bot (inbox/telegram.py) and the Signal number (inbox/signal_bot.py) run beside
it while the household has them.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from homeframe.core.errors import Invalid
from homeframe.core.logging import get_logger
from homeframe.inbox import prompt, proposals
from homeframe.inbox.household import gather
from homeframe.inbox.readers import (
    Document,
    HomeAssistantReader,
    OpenAICompatibleReader,
    Reader,
    ReadFailed,
    pdf_text,
    prepare_image,
)
from homeframe.inbox.settings import settings_of
from homeframe.panels.inbox import TEXT_MAX, inbox_of

log = get_logger(__name__)

RETENTION_EVERY_S = 3600.0
TICK_S = 60.0


def reader_for(ctx: Any) -> Reader | None:
    """The reader the household chose, or None while reading is off."""
    override = getattr(ctx, "inbox_reader", None)  # the tests' fake
    if override is not None:
        return override
    store = settings_of(ctx)
    chosen = store.get()
    if chosen.provider == "ha":
        return HomeAssistantReader(ctx, chosen.ha_entity)
    if chosen.provider == "openai":
        return OpenAICompatibleReader(chosen.openai_url, chosen.openai_model,
                                      store.openai_key())
    return None


class InboxService:
    def __init__(self, ctx: Any) -> None:
        self._ctx = ctx
        self._one = asyncio.Lock()
        self._tasks: set[asyncio.Task] = set()
        self._clock: asyncio.Task | None = None
        self._last_purge = 0.0
        self._last_mail = 0.0

    # --- reading ------------------------------------------------------------

    def submit(self, item_id: str) -> bool:
        """Read an item in the background; False when reading is off."""
        if reader_for(self._ctx) is None:
            return False
        inbox_of(self._ctx).update(item_id, lambda r: r.update(reading={
            "state": "queued", "at": time.time()}))
        task = asyncio.get_running_loop().create_task(self.read(item_id))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return True

    def added(self, record: dict[str, Any]) -> None:
        """A new item: read now if the household asked for that."""
        if settings_of(self._ctx).get().auto_read:
            try:
                self.submit(record["id"])
            except RuntimeError:  # no running loop (a sync caller): read on demand
                pass

    async def read(self, item_id: str, by: str = "the inbox") -> dict[str, Any]:
        """Read one item and keep its proposals. Never raises for a reader's
        failure: the item says what went wrong (`reading.error`)."""
        reader = reader_for(self._ctx)
        if reader is None:
            raise Invalid("Reading is off. Choose who reads the inbox under Inbox settings.")
        store = inbox_of(self._ctx)
        async with self._one:
            store.update(item_id, lambda r: r.update(reading={
                "state": "reading", "at": time.time(), "provider": reader.name}))
            record = store.get(item_id)
            try:
                house = await gather(self._ctx, settings_of(self._ctx).get().default_calendar)
                document = await self._document(record, house)
                answer = await reader.read(document)
                title, found = proposals.build(answer, house)
            except (ReadFailed, ValueError) as exc:
                return self._failed(item_id, reader.name, str(exc))
            except Exception:  # noqa: BLE001 - said on the item, logged here
                log.exception("inbox_read_failed", item=item_id)
                return self._failed(item_id, reader.name, "Reading failed. Try Read again.")

        def keep(r: dict[str, Any]) -> None:
            decided = [p for p in r.get("proposals") or [] if p.get("status") != "proposed"]
            r["proposals"] = decided + found
            r["title"] = title
            r["reading"] = {"state": "read", "at": time.time(), "provider": reader.name,
                            "count": len(found)}
            r.setdefault("history", []).append({
                "at": time.time(), "by": by, "what": "read", "count": len(found),
                "provider": reader.name})

        record = store.update(item_id, keep)
        self._ctx.audit.record(actor="inbox", action="inbox.read", target=item_id,
                               detail={"provider": reader.name, "proposals": len(found)})
        log.info("inbox_read", item=item_id, provider=reader.name, proposals=len(found))
        return record

    def _failed(self, item_id: str, provider: str, words: str) -> dict[str, Any]:
        def change(r: dict[str, Any]) -> None:
            r["reading"] = {"state": "failed", "at": time.time(), "provider": provider,
                            "error": words[:300]}
            r.setdefault("history", []).append({
                "at": time.time(), "by": "the inbox", "what": "read failed",
                "error": words[:300], "provider": provider})

        self._ctx.audit.record(actor="inbox", action="inbox.read", target=item_id,
                               detail={"provider": provider}, outcome="failed")
        return inbox_of(self._ctx).update(item_id, change)

    async def _document(self, record: dict[str, Any], house: Any) -> Document:
        note = str(record.get("note") or "")
        kind = record.get("kind")
        if kind == "text":
            text = str(record.get("text") or "")
            if not text:
                raise ReadFailed("Its words were deleted (the retention setting).")
            return Document(prompt.instructions(house, note=note, text=text))
        if record.get("link") or (record.get("file_gone") and not record.get("ext")):
            if not record.get("link"):
                raise ReadFailed("Its link was deleted (the retention setting).")
            from homeframe.inbox.links import fetch

            try:
                photo = await fetch(self._ctx, str(record["link"]))
            except Invalid as exc:
                raise ReadFailed(str(exc)) from None
            image, content_type = await asyncio.to_thread(prepare_image, photo.data)
            return Document(prompt.instructions(house, note=note), image=image,
                            image_type=content_type)
        path, _ = inbox_of(self._ctx).file(record["id"])
        if path is None or not path.exists():
            raise ReadFailed("Its file was deleted (the retention setting).")
        data = await asyncio.to_thread(path.read_bytes)
        if kind == "pdf":
            text = await asyncio.to_thread(pdf_text, data, TEXT_MAX)
            if not text:
                raise ReadFailed("That PDF is a scan with no text in it. Share a photo of it.")
            return Document(prompt.instructions(house, note=note, text=text))
        image, content_type = await asyncio.to_thread(prepare_image, data)
        return Document(prompt.instructions(house, note=note), image=image,
                        image_type=content_type)

    # --- the clock ------------------------------------------------------------

    async def start(self) -> None:
        if self._clock is None:
            self._clock = asyncio.create_task(self._run())
        from homeframe.inbox import signal_bot
        from homeframe.inbox.telegram import bot_of

        await bot_of(self._ctx).start()
        await signal_bot.bot_of(self._ctx).start()

    async def stop(self) -> None:
        from homeframe.inbox import signal_bot
        from homeframe.inbox.telegram import bot_of

        await bot_of(self._ctx).stop()
        await signal_bot.bot_of(self._ctx).stop()
        if self._clock is not None:
            self._clock.cancel()
            try:
                await self._clock
            except asyncio.CancelledError:
                pass
            self._clock = None
        for task in list(self._tasks):
            task.cancel()

    async def _run(self) -> None:
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - the next tick tries again
                log.exception("inbox_tick_failed")
            await asyncio.sleep(TICK_S)

    async def tick(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        if now - self._last_purge >= RETENTION_EVERY_S:
            self._last_purge = now
            await asyncio.to_thread(self.purge, now)
        mail = settings_of(self._ctx).get().email
        if mail.enabled and now - self._last_mail >= mail.every_minutes * 60:
            self._last_mail = now
            from homeframe.inbox.email import poll

            for record in await poll(self._ctx):
                self.added(record)

    def purge(self, now: float | None = None) -> int:
        """Delete originals past the retention setting; how many."""
        days = settings_of(self._ctx).get().retention_days
        if days <= 0:
            return 0
        cutoff = (time.time() if now is None else now) - days * 86400
        store = inbox_of(self._ctx)
        gone = 0
        for record in store.items():
            if record.get("file_gone") or float(record.get("at") or 0) > cutoff:
                continue
            if not record.get("ext") and not record.get("text") and not record.get("link"):
                continue
            store.forget_file(record["id"])
            gone += 1
        if gone:
            self._ctx.audit.record(actor="inbox", action="inbox.retention",
                                   detail={"originals": gone, "days": days})
            log.info("inbox_originals_deleted", count=gone, days=days)
        return gone


def waiting_for(ctx: Any, only_by: str | None) -> list[dict[str, Any]]:
    """Items with proposals still to decide, for a phone's notification:
    "3 things from the school flyer"."""
    out = []
    for record in inbox_of(ctx).pending():
        if only_by is not None and record.get("by") != only_by:
            continue
        count = sum(1 for p in record.get("proposals") or [] if p.get("status") == "proposed")
        if not count:
            continue
        fallback = record.get("note") or record.get("name") or (
            "your PDF" if record.get("kind") == "pdf" else
            "your note" if record.get("kind") == "text" else "your photo")
        out.append({
            "id": record["id"],
            "count": count,
            "headline": proposals.headline(count, str(record.get("title") or ""), fallback),
            "at": (record.get("reading") or {}).get("at") or record.get("at"),
        })
    return out


def service_of(ctx: Any) -> InboxService:
    held = getattr(ctx, "_inbox_service", None)
    if held is None:
        held = InboxService(ctx)
        ctx._inbox_service = held  # noqa: SLF001
    return held
