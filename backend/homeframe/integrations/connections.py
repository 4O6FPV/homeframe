"""Bring your own services (#138, #239) as integrations: Todoist, Microsoft
To Do, the CalDAV accounts (Apple iCloud, Nextcloud, any CalDAV server) and
Paperless-ngx.

Each is a connection standalone/health.py already reports (the lists, the
calendars and the documents it keeps, and how their last reads went); here
that is said in the Integrations page's own shape, so a new connection shows
up there with the rest. Test reads its lists (or calendars, or its tags) now.
"""

from __future__ import annotations

import contextlib
from typing import Any

from homeframe.integrations.model import IntegrationStatus, Memory, problem_of
from homeframe.integrations.services import Integration


def _local(ctx: Any) -> Any:
    return getattr(ctx, "local", None)


class Connected(Integration):
    """One kind of connection (standalone/health.py `Connection.kind`)."""

    kind = ""
    fix = "#/settings/sources/standalone-lists"

    def _mine(self, ctx: Any) -> list[Any]:
        from homeframe.standalone import health  # noqa: PLC0415 - only when asked

        if _local(ctx) is None:
            return []
        return [c for c in health.connections(ctx) if c.kind == self.kind]

    def set_up(self, ctx: Any) -> bool:
        return bool(self._mine(ctx))

    def kept(self, ctx: Any, memory: Memory) -> IntegrationStatus:
        mine = self._mine(ctx)
        many = len(mine) if len(mine) > 1 else 0
        failing = [c for c in mine if c.state == "degraded"]
        if failing:
            return IntegrationStatus(
                "problem", problem_of(failing[0].message), failing=len(failing), total=many
            )
        # Connected with nothing linked yet is working; a list not read yet is not known.
        if any(c.state == "needs" or c.checked_at for c in mine):
            return IntegrationStatus("ok", total=many)
        return IntegrationStatus("unknown", total=many)

    def _lists(self, ctx: Any) -> list[Any]:
        return [item for item in _local(ctx).config().lists if item.source == self.kind]

    async def probe(self, ctx: Any) -> IntegrationStatus | None:
        from homeframe.standalone import tasks  # noqa: PLC0415

        local = _local(ctx)
        lists = self._lists(ctx)
        for item in lists:
            await tasks.sync(local, item.id)
        if not lists and self.kind == "todoist":
            # Nothing linked: the token is checked by reading its projects.
            try:
                await tasks.backend(local, "todoist").lists()
            except tasks.TaskError as exc:
                return IntegrationStatus("problem", problem_of(str(exc), exc.code))
            local.service_errors.pop("todoist", None)
            local.service_checked["todoist"] = local._now()
        return None


class Todoist(Connected):
    id, name, credential, help, kind = "todoist", "Todoist", "token", "todoist", "todoist"


class MicrosoftToDo(Connected):
    id, name, credential, help = "microsoft_todo", "Microsoft To Do", "sign_in", "microsoft-to-do"
    kind = "microsoft_todo"


class DavAccounts(Connected):
    """iCloud, Nextcloud or another CalDAV server: calendars and task lists."""

    credential = "login"
    fix = "#/settings/sources/standalone-calendars"

    def _lists(self, ctx: Any) -> list[Any]:
        ids = {a.id for a in _local(ctx).config().dav_accounts if a.provider == self.kind}
        return [item for item in _local(ctx).config().lists
                if item.source == "caldav" and item.account in ids]

    async def probe(self, ctx: Any) -> IntegrationStatus | None:
        local = _local(ctx)
        config = local.config()
        for account in [a for a in config.dav_accounts if a.provider == self.kind]:
            # A refusal is kept in dav_errors, which the status reads.
            with contextlib.suppress(Exception):
                await local.dav_collections(account, fresh=True)
            for calendar in [c for c in config.calendars if c.account == account.id]:
                local.read_again(calendar.id)
                await local.refresh_calendar(calendar)
        return await super().probe(ctx)


class ICloud(DavAccounts):
    id, name, help, kind = "icloud", "Apple iCloud", "icloud-calendar", "icloud"


class Nextcloud(DavAccounts):
    id, name, help, kind = "nextcloud", "Nextcloud", "nextcloud", "nextcloud"


class CalDav(DavAccounts):
    id, name, help, kind = "caldav", "CalDAV", "caldav", "caldav"


class Paperless(Connected):
    id, name, credential, help = "paperless", "Paperless-ngx", "token", "paperless"
    kind = "paperless"
    fix ="#/settings/sources/standalone-documents"

    def address(self, ctx: Any) -> str:
        link = _local(ctx).config().paperless
        return link.url if link is not None else ""

    def secrets(self, ctx: Any) -> tuple[str, ...]:
        return (_local(ctx).store.service_token("paperless") or "",)

    def kept(self, ctx: Any, memory: Memory) -> IntegrationStatus:
        error = _local(ctx).service_errors.get("paperless", "")
        if error:
            return IntegrationStatus("problem", problem_of(error, secrets=self.secrets(ctx)))
        checked = _local(ctx).service_checked.get("paperless")
        return IntegrationStatus("ok" if checked else "unknown")

    async def probe(self, ctx: Any) -> IntegrationStatus | None:
        from homeframe.standalone import ics, paperless  # noqa: PLC0415

        local = _local(ctx)
        try:
            await paperless.check(paperless.base_url(self.address(ctx)),
                                  self.secrets(ctx)[0], transport=local._transport)
        except ics.FeedError as exc:
            paperless._note(local, exc)
            return IntegrationStatus("problem", problem_of(str(exc), exc.code, self.secrets(ctx)))
        paperless._note(local, None)
        return None
