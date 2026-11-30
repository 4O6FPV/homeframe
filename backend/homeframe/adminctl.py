"""Recovering an account you can no longer log into.

A password is an Argon2id hash and is not reversible, so "I have forgotten it"
has exactly two answers: a reset, or a reinstall. Without this the answer was
the second one, which on a system holding a house's dashboards, panels and
credentials is an absurd price for a forgotten password.

**Why a command and not an endpoint.** Anything reachable over HTTP that can
reset an admin password is a way in for whoever reaches it. This requires
shell access to the machine the data is on, which is the same thing as
already having won — so it grants nothing that was not already available, and
that is the whole test for a recovery path.

**Why the new password is marked as issued.** It is typed by whoever runs this
and it is printed to a terminal, so it is a password somebody other than the
owner has seen. `must_change_password` makes the admin insist on a fresh one
at the next login rather than trusting that they will get round to it.

**Why viewer creation is here too.** The Users screen in the admin SPA is
deliberately deferred (see api/users.py), so until it exists the only way to
enroll a phone was a hand-built curl with a session cookie and a CSRF header —
a price that meant nobody enrolled anybody. Creation passes the same test as
recovery: it needs shell access, and shell access already owns the store the
account lands in. The HTTP API stays the door for the eventual UI; this is the
door for the house's operator.

    docker exec -it homeframe python -m homeframe.adminctl list
    docker exec -it homeframe python -m homeframe.adminctl reset alex
    docker exec -it homeframe python -m homeframe.adminctl \
        create-viewer sam --name Sam --person person.sam --dashboard phone
    docker exec -it homeframe python -m homeframe.adminctl \
        assign alex --person person.alex --dashboard phone
    docker exec -it homeframe python -m homeframe.adminctl discovery-secret
    docker exec -it homeframe python -m homeframe.adminctl boards

**Why the boards listing is here.** Grid boards are retired (models/dashboard.py)
but their records stay on disk until somebody deletes them. `boards` reads the
store and says which are window boards, which are retired grid boards, and
what still points at each — a panel, a phone account, the guest board, a
presence rule, a context rule — so nothing is deleted or reassigned blind. It
writes nothing.

**Why the discovery secret is here.** The three panels already installed
predate the secret, and `install.sh` — the only other thing that writes it —
also rotates the device token and runs apt. Printing it is how an operator
gets `server.discovery_secret` into an existing `/etc/hadash-agent.toml`
without re-provisioning the panel; until it is there, that agent never
adopts a server found over mDNS (it fails closed).
"""

from __future__ import annotations

import argparse
import secrets
import sys
from dataclasses import replace

from homeframe.auth.passwords import MIN_LENGTH
from homeframe.core.context import AppContext
from homeframe.core.discovery import discovery_secret
from homeframe.core.settings import Settings
from homeframe.models.dashboard import GRID_RETIRED, is_window_board


def _context() -> AppContext:
    return AppContext.build(Settings())


def _list(ctx: AppContext) -> int:
    users = [ctx.users.get(user_id) for user_id in ctx.users.list_ids()]
    if not users:
        print("No accounts. The setup wizard has not been run.")
        return 0
    for user in users:
        if user is None:
            continue
        flag = "  (must change password)" if user.must_change_password else ""
        print(f"{user.id}\t{user.role}\t{user.name}{flag}")
    return 0


def _boards(ctx: AppContext) -> int:
    """Every board with its kind and whatever points at it. Read-only."""
    users = [u for u in (ctx.users.get(i) for i in ctx.users.list_ids()) if u is not None]
    guest = ctx.access.get().guest_dashboard_id
    published = {board.id: board for board in ctx.dashboards.list_published()}
    for draft in ctx.dashboards.list_drafts():
        board = published.get(draft.id, draft)
        uses = [f"panel {p.id}" for p in ctx.panels.list() if p.dashboard_id == draft.id]
        uses += [f"room {r.id}" for r in ctx.panels.list_rooms() if r.board_id == draft.id]
        uses += [f"user {u.id}" for u in users if u.dashboard_id == draft.id]
        uses += ["guest board"] if guest == draft.id else []
        uses += [f"presence rule on {b.id}" for b in published.values()
                 if any(r.enabled and r.dashboard_id == draft.id for r in b.presence_rules)]
        uses += [f"rule {r.id}" for r in ctx.rules.list()
                 if r.action.type == "switch_dashboard" and r.action.dashboard_id == draft.id]
        kind = "window" if is_window_board(board) else "grid (retired)"
        state = f"v{published[draft.id].version}" if draft.id in published else "draft"
        print(f"{draft.id}\t{kind}\t{state}\t{', '.join(uses) or 'unused'}")
    return 0


def _reset(ctx: AppContext, user_id: str, password: str | None) -> int:
    user = ctx.users.get(user_id)
    if user is None:
        print(f"No such account: {user_id!r}", file=sys.stderr)
        print("Run `list` to see what exists.", file=sys.stderr)
        return 1

    # A generated password is long and random rather than memorable: it is
    # meant to be used once, immediately, and replaced. Only that one is ever
    # printed (to the terminal of whoever ran this); one typed on the command
    # line is never echoed back.
    generated = secrets.token_urlsafe(18) if password is None else None
    new_password = password or generated or ""
    if len(new_password) < MIN_LENGTH:
        print(
            f"Too short — {MIN_LENGTH} characters minimum.",
            file=sys.stderr,
        )
        return 1

    # Marked as issued, and every existing session is revoked by `set_password`
    # — a reset is usually somebody locked out, and leaving the sessions of
    # whoever else was logged in would defeat the point.
    ctx.users.set_password(user, new_password, must_change=True)

    print(f"Password reset for {user_id!r}. Every session has been signed out.")
    if generated:
        print(f"\n    username: {user_id}\n    password: {generated}\n")
        print("Use it once — the admin will ask for a new one straight away.")
    return 0


def _require_published(ctx: AppContext, dashboard_id: str) -> bool:
    """Same rule as the HTTP API: an entry board that has never been published
    would make `/panel` a blank refusal, so it is refused here instead."""
    if ctx.dashboards.get_published(dashboard_id) is None:
        print(
            f"Dashboard {dashboard_id!r} has never been published. "
            "Publish it first, or pick one from the admin's Dashboards list.",
            file=sys.stderr,
        )
        return False
    if not is_window_board(ctx.dashboards.get_published(dashboard_id)):
        print(GRID_RETIRED, file=sys.stderr)
        return False
    return True


def _create_viewer(
    ctx: AppContext,
    user_id: str,
    name: str | None,
    person: str | None,
    dashboard: str | None,
    password: str | None,
) -> int:
    if ctx.users.get(user_id) is not None:
        print(f"Account {user_id!r} already exists.", file=sys.stderr)
        print("Use `assign` to change what it is linked to.", file=sys.stderr)
        return 1
    if person is not None and not person.startswith("person."):
        # The API enforces the full entity pattern; the mistake this catches
        # from a terminal is passing a bare name where an entity id belongs.
        print(
            f"--person wants a Home Assistant person entity (person.sam), got {person!r}.",
            file=sys.stderr,
        )
        return 1
    if dashboard is not None and not _require_published(ctx, dashboard):
        return 1

    generated = secrets.token_urlsafe(18) if password is None else None
    new_password = password or generated or ""
    if len(new_password) < MIN_LENGTH:
        print(f"Too short — {MIN_LENGTH} characters minimum.", file=sys.stderr)
        return 1

    # Always `role: viewer`, same as the HTTP API: a second admin is a
    # decision for a person at this terminal to make some other, louder way.
    user = ctx.users.create(
        user_id,
        name or user_id,
        new_password,
        role="viewer",
        person_entity_id=person,
        dashboard_id=dashboard,
        # Typed here and printed below, so its owner is asked for a new one
        # once a viewer-reachable password page exists to ask with.
        must_change_password=True,
    )

    linked = f" as {person}" if person else ""
    board = f", entry board {dashboard!r}" if dashboard else ""
    print(f"Viewer {user.id!r} created{linked}{board}.")
    if generated:
        print(f"\n    username: {user_id}\n    password: {generated}\n")
    print("On the phone: sign in at /login and it lands on /panel.")
    return 0


def _assign(
    ctx: AppContext,
    user_id: str,
    person: str | None,
    dashboard: str | None,
    clear_person: bool,
    clear_dashboard: bool,
) -> int:
    user = ctx.users.get(user_id)
    if user is None:
        print(f"No such account: {user_id!r}", file=sys.stderr)
        print("Run `list` to see what exists.", file=sys.stderr)
        return 1

    patch: dict[str, str | None] = {}
    if clear_person:
        patch["person_entity_id"] = None
    elif person is not None:
        if not person.startswith("person."):
            print(
                f"--person wants a Home Assistant person entity (person.alex), got {person!r}.",
                file=sys.stderr,
            )
            return 1
        patch["person_entity_id"] = person
    if clear_dashboard:
        patch["dashboard_id"] = None
    elif dashboard is not None:
        if not _require_published(ctx, dashboard):
            return 1
        patch["dashboard_id"] = dashboard

    if not patch:
        print("Nothing to change — pass --person/--dashboard or a --clear flag.", file=sys.stderr)
        return 1

    ctx.users.save(replace(user, **patch))
    said = ", ".join(f"{k}={v!r}" for k, v in patch.items())
    print(f"{user_id!r} updated: {said}")
    return 0


def _discovery_secret(ctx: AppContext) -> int:
    """Print the install's discovery secret, minting it on first use.

    The value is the last line of stdout (a first-use mint logs one line
    above it), so `... | tail -1` captures it for pasting into the toml.
    """
    print(discovery_secret(ctx.secrets))
    return 0


def _rebase_origin(ctx: AppContext, origin: str) -> int:
    """Point every tablet's stored kiosk URL at a new server origin.

    The server moved (Phase 3: .71 -> 192.0.2.10) and the Fully bridge
    re-asserts each tablet's stored startURL — so until the stored URL names
    the new server, the new server would keep sending its own tablets back to
    the old one. Only scheme, host and port change; the path and the device
    token in the query are kept. The URLs are never printed: they carry the
    token.
    """
    from urllib.parse import urlsplit, urlunsplit

    from homeframe.fully.bridge import start_url_key

    target = urlsplit(origin.rstrip("/"))
    if target.scheme not in ("http", "https") or not target.netloc or target.path:
        print(f"Give an origin like http://192.0.2.10:8080, not {origin!r}.", file=sys.stderr)
        return 1
    changed = 0
    for panel in ctx.panels.list():
        key = start_url_key(panel.id)
        url = ctx.secrets.get(key)
        if not url:
            continue
        parts = urlsplit(url)
        if (parts.scheme, parts.netloc) == (target.scheme, target.netloc):
            print(f"{panel.id}: already on {origin}")
            continue
        moved = (target.scheme, target.netloc, parts.path, parts.query, parts.fragment)
        ctx.secrets.set(key, urlunsplit(moved))
        changed += 1
        print(f"{panel.id}: kiosk URL now on {origin}")
    print(f"{changed} tablet(s) re-pointed. Restart the server now: it holds the secret store in "
          "memory, and until it re-reads it, it keeps pushing the old URL.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="homeframe.adminctl",
        description="Account recovery and enrollment. Needs shell access to the server.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="show the accounts that exist")
    sub.add_parser(
        "boards", help="show every board, window or retired grid, and what points at it"
    )

    reset = sub.add_parser("reset", help="set a new password for an account")
    reset.add_argument("user_id")
    reset.add_argument(
        "--password",
        help="the new password; omit to have one generated and printed",
    )

    create = sub.add_parser(
        "create-viewer",
        help="create a phone account (the admin's Users screen is still deferred)",
    )
    create.add_argument("user_id")
    create.add_argument("--name", help="display name; defaults to the id")
    create.add_argument("--person", help="HA person entity this account IS, e.g. person.sam")
    create.add_argument("--dashboard", help="entry board `/panel` serves this account")
    create.add_argument(
        "--password",
        help="the password; omit to have one generated and printed",
    )

    assign = sub.add_parser(
        "assign", help="link an existing account to a person and/or entry board"
    )
    assign.add_argument("user_id")
    assign.add_argument("--person", help="HA person entity, e.g. person.alex")
    assign.add_argument("--dashboard", help="entry board `/panel` serves this account")
    assign.add_argument("--clear-person", action="store_true")
    assign.add_argument("--clear-dashboard", action="store_true")

    sub.add_parser(
        "discovery-secret",
        help="print the shared secret an agent needs before it adopts a server "
        "found over mDNS (server.discovery_secret in /etc/hadash-agent.toml)",
    )

    rebase = sub.add_parser(
        "rebase-origin",
        help="after moving the server: point every tablet's stored kiosk URL at the new origin",
    )
    rebase.add_argument("origin", help="e.g. http://192.0.2.10:8080")

    args = parser.parse_args(argv)
    ctx = _context()

    if args.command == "list":
        return _list(ctx)
    if args.command == "boards":
        return _boards(ctx)
    if args.command == "reset":
        return _reset(ctx, args.user_id, args.password)
    if args.command == "create-viewer":
        return _create_viewer(
            ctx, args.user_id, args.name, args.person, args.dashboard, args.password
        )
    if args.command == "assign":
        return _assign(
            ctx,
            args.user_id,
            args.person,
            args.dashboard,
            args.clear_person,
            args.clear_dashboard,
        )
    if args.command == "discovery-secret":
        return _discovery_secret(ctx)
    if args.command == "rebase-origin":
        return _rebase_origin(ctx, args.origin)
    return 1


if __name__ == "__main__":  # pragma: no cover - entry point
    raise SystemExit(main())
