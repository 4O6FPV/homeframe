"""How each connected service is doing, in one shape (#138).

One list for the admin (`GET /api/connections`) and, as dependency statuses
keyed `connection.<id>`, for everything that already reads the status board
(core/dependency_status.py): `GET /api/status/dependencies` and `/healthz`.

The states are the board's own: `ok`, `degraded` (set up and failing now: the
last good copy is still shown), `needs` (something to finish) and never `off`
(a service that is not connected is simply not listed). A message says what
is wrong in words for the admin and never carries a password, a token or a
calendar's address.

When the integrations page gets its common interface (#132), each connection
here becomes one of its entries: `Connection.public()` is already the status
half of that.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from homeframe.core.dependency_status import DependencyStatus, status

#: The help article (docs/help/<name>.md) for each kind of connection.
HELP = {
    "icloud": "icloud-calendar",
    "nextcloud": "nextcloud",
    "caldav": "caldav",
    "todoist": "todoist",
    "microsoft_todo": "microsoft-to-do",
    "paperless": "paperless",
}
NAMES = {
    "icloud": "Apple iCloud",
    "nextcloud": "Nextcloud",
    "caldav": "CalDAV",
    "todoist": "Todoist",
    "microsoft_todo": "Microsoft To Do",
    "paperless": "Paperless-ngx",
}


@dataclass(frozen=True)
class Connection:
    id: str
    kind: str
    name: str
    #: Whose it is: the account's user name or address ("" when there is none).
    label: str = ""
    state: str = "ok"
    message: str = ""
    fix: str = ""
    help: str = ""
    #: When it last answered (a Unix time), or None before the first read.
    checked_at: float | None = None

    def public(self) -> dict[str, Any]:
        return asdict(self)

    def status(self) -> DependencyStatus:
        return status(
            f"connection.{self.id}", self.state, self.message, fix=self.fix, help=self.help
        )


def _worst(states: list[dict[str, Any]]) -> tuple[str, str, float | None]:
    """(state, message, last good read) over the feeds or lists of one account."""
    read = [s["fetched_at"] for s in states if s.get("fetched_at")]
    failing = [s for s in states if s.get("state") in ("failed", "stale")]
    if failing:
        return "degraded", str(failing[0].get("error") or ""), max(read) if read else None
    return "ok", "", max(read) if read else None


def connections(ctx: Any) -> list[Connection]:
    local = ctx.local
    config = local.config()
    out: list[Connection] = []

    for account in config.dav_accounts:
        calendars = [c for c in config.calendars if c.account == account.id]
        lists = [
            item for item in config.lists
            if item.source == "caldav" and item.account == account.id
        ]
        state, message, at = _worst(
            [local.feed_status(c.id) for c in calendars]
            + [local.list_status(item.id) for item in lists]
        )
        fix = ""
        if local.dav_errors.get(account.id):
            state, message = "degraded", local.dav_errors[account.id]
        if state == "degraded":
            fix = "Check the app password under Settings, Calendars & weather."
        elif not calendars and not lists:
            state = "needs"
            message = "Connected, with no calendar or list added yet."
            fix = "Add one of its calendars under Settings, Calendars & weather."
        out.append(
            Connection(
                id=account.id, kind=account.provider, name=NAMES[account.provider],
                label=account.label, state=state, message=message, fix=fix,
                help=HELP[account.provider], checked_at=at,
            )
        )

    for source in ("todoist", "microsoft_todo"):
        lists = [item for item in config.lists if item.source == source]
        connected = config.todoist is not None if source == "todoist" else bool(lists) or any(
            a.provider == "microsoft" and a.tasks for a in config.accounts
        )
        if not connected:
            continue
        state, message, at = _worst([local.list_status(item.id) for item in lists])
        fix = ""
        error = local.service_errors.get(source, "")
        if error:
            state, message = "degraded", error
        if state == "degraded":
            fix = "Check the connection under Settings, Calendars & weather."
        elif not lists:
            state, message = "needs", "Connected, with no list linked yet."
            fix = "Link a list under Settings, Calendars & weather."
        label = config.todoist.label if source == "todoist" and config.todoist else ""
        out.append(
            Connection(
                id=source, kind=source, name=NAMES[source], label=label, state=state,
                message=message, fix=fix, help=HELP[source], checked_at=at,
            )
        )

    if config.paperless is not None:
        error = local.service_errors.get("paperless", "")
        out.append(
            Connection(
                id="paperless", kind="paperless", name=NAMES["paperless"],
                label=_host(config.paperless.url),
                state="degraded" if error else "ok", message=error,
                fix="Check the address and the token under Settings, Calendars & weather."
                if error else "",
                help=HELP["paperless"],
                checked_at=local.service_checked.get("paperless"),
            )
        )
    return out


def _host(url: str) -> str:
    from homeframe.standalone import ics  # noqa: PLC0415 - only for a label

    return ics.redact_url(url)


def statuses(ctx: Any) -> list[DependencyStatus]:
    """The same, for the status board (`ctx.status.check`)."""
    return [item.status() for item in connections(ctx)]
