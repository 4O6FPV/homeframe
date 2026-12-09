"""Report a problem: a diagnostic bundle with the house taken out.

Built on request in the admin (api/problem_report.py), never sent anywhere
by the server. The owner sees exactly the text that a download contains, and
can open a GitHub issue with a short summary in its body; the full report is
a file they drag in themselves.

What it holds: the version and how Homeframe was installed, the features
switched on, which connections work, each screen's and TV's health and
recent crashes (as "screen-3", never by name), and the server's recent
warnings and errors. Every string goes through one Redactor (system/redact.py)
that knows the house's own names, so the same address or name is the same
placeholder everywhere in one report.
"""

from __future__ import annotations

import ipaddress
import json
import platform
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

from homeframe import __version__
from homeframe.core.logging import get_logger
from homeframe.system import crashes, recent_errors
from homeframe.system.redact import Redactor
from homeframe.system.server_update import (
    helper_status,
    install_path,
    repository,
    updates_of,
)

log = get_logger(__name__)

#: A URL longer than this is refused by GitHub or the browser; the body is cut to fit.
ISSUE_URL_MAX = 7500
_HEALTH_KEYS = (
    "agent_version",
    "memory_mb",
    "fps",
    "cdp_ok",
    "power_ok",
    "page_painting",
    "safe_mode",
    "display_recoveries",
    "restarts",
    "last_restart",
    "restarts_asked",
    "last_restart_asked",
    "disk_free_mb",
)
_TV_STATE_KEYS = ("android", "model", "crashes", "safe_mode", "ha_connected", "awake")


def _plain(value: Any) -> Any:
    """A health value as JSON can carry it: `last_restart` is a model."""
    dump = getattr(value, "model_dump", None)
    return dump() if callable(dump) else value


def _safe(fn: Any, default: Any) -> Any:
    try:
        return fn()
    except Exception:  # noqa: BLE001 - a report shows what it can read
        return default


def house_words(ctx: Any) -> list[str]:
    """The house's own names: people, accounts, rooms, screens, TVs, the
    address of every service it is connected to, and the owner's extra words."""
    words: list[str] = []
    names: list[str] = []

    def person_name(name: str) -> None:
        # A person's whole name, and each part of it: "Kim" alone is them too.
        # Two letters is a name here (Al, Jo); elsewhere three is the floor.
        name = (name or "").strip()
        if name:
            names.append(name)
            names.extend(part for part in re.split(r"[\s_.-]+", name) if len(part) >= 2)

    def people() -> None:
        for person in ctx.people.list():
            person_name(person.display_name or "")
            person_name(person.frigate_face or "")
            words.append(person.id)
            if person.entity_id and "." in person.entity_id:
                person_name(person.entity_id.split(".", 1)[1])

    def users() -> None:
        for uid in ctx.users.list_ids():
            words.append(uid)
            person_name(getattr(ctx.users.get(uid), "name", "") or "")

    def rooms() -> None:
        for room in ctx.panels.list_rooms():
            words.extend([room.name, room.id])

    def panels() -> None:
        for panel in ctx.panels.list():
            words.extend([panel.name, panel.id])

    def tvs() -> None:
        from homeframe.tv import tvs as tv_list

        for tv in tv_list.listing():
            words.extend(str(tv.get(k) or "") for k in ("name", "id", "room"))

    def ha_host() -> None:
        url = getattr(ctx.ha_config.get(), "base_url", None) or ""
        host = urlsplit(str(url)).hostname
        if host:
            words.append(host)

    for part in (people, users, rooms, panels, tvs, ha_host):
        _safe(part, None)
    words.extend(_safe(lambda: configured_hosts(ctx), []))
    words.extend(crashes.settings(ctx).extra_words)
    # A word of one letter or a bare number would hide half the report.
    kept = {w.strip() for w in words if w and len(w.strip()) >= 3 and not w.strip().isdigit()}
    kept |= {n.strip() for n in names if len(n.strip()) >= 2 and not n.strip().isdigit()}
    return sorted(kept)


def _is_ip(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return False
    return True


_ADDRESS_KEYS = frozenset({"url", "base_url", "host", "hostname", "address", "server", "broker"})


def configured_hosts(ctx: Any, limit: int = 3000) -> list[str]:
    """The host of every address the owner configured (Frigate, Plex, MQTT,
    Immich…), read from the store's records: a bare host name with no known
    ending (`nas`, `frigate`) is still the house's."""
    root = getattr(ctx.store, "_root", None)
    if root is None:
        return []
    found: set[str] = set()

    def walk(value: Any, depth: int = 0) -> None:
        if depth > 6:
            return
        if isinstance(value, dict):
            for key, item in value.items():
                if str(key).lower() in _ADDRESS_KEYS and isinstance(item, str) and item:
                    host = _safe(
                        lambda i=item: urlsplit(i if "//" in i else f"//{i}").hostname, None
                    )
                    # A plain word (`frigate`, `nas`) would hide that word
                    # everywhere, service names included: only names with a
                    # dot, a dash or a digit, which say whose they are.
                    if host and not _is_ip(host) and re.search(r"[.\-0-9]", host):
                        found.add(host)
                else:
                    walk(item, depth + 1)
        elif isinstance(value, list):
            for item in value[:200]:
                walk(item, depth + 1)

    for count, path in enumerate(Path(root).rglob("*.json")):
        if count >= limit:
            break
        try:
            if path.stat().st_size <= 256 * 1024:
                walk(json.loads(path.read_text("utf-8")))
        except (OSError, ValueError):
            continue
    return sorted(found)


def _features(ctx: Any, request: Any) -> list[str]:
    from homeframe.api.features import gates_of
    from homeframe.features import registry

    gates = gates_of(request, ctx)
    reg = registry.load()
    return sorted(f.id for f in reg.features.values() if gates.enabled(f))


def _connections(ctx: Any) -> dict[str, Any]:
    out: dict[str, Any] = {
        "home_assistant": {
            "configured": _safe(lambda: bool(ctx.ha_config.is_configured), None),
            "connected": _safe(lambda: bool(ctx.ha.is_connected), None),
        },
    }
    states = _safe(lambda: dict(ctx.status.states()), {})
    out["services"] = {key: state for key, state in sorted(states.items())}
    return out


def _devices(ctx: Any, request: Any, refs: dict[str, str]) -> list[dict[str, Any]]:
    from homeframe.api.status import screens

    def ref(kind: str, device_id: str) -> str:
        key = f"{kind}:{device_id}"
        if key not in refs:
            refs[key] = f"{kind}-{sum(1 for k in refs if k.startswith(kind + ':')) + 1}"
        return refs[key]

    out = []
    tvs = {str(t.get("id")): t for t in _safe(_tv_rows, [])}
    for entry in _safe(lambda: screens(request, ctx), []):
        kind = "tv" if entry.get("source") == "tv" else "screen"
        row: dict[str, Any] = {
            "ref": ref(kind, str(entry.get("id"))),
            "kind": entry.get("kind"),
            "state": (entry.get("status") or {}).get("state"),
            "detail": (entry.get("status") or {}).get("detail"),
            "seen": (entry.get("status") or {}).get("seen"),
        }
        if entry.get("source") == "panel":
            panel = _safe(lambda e=entry: ctx.panels.get(e["id"]), None)
            health = getattr(panel, "health", None)
            if health is not None:
                row["platform"] = getattr(panel, "platform", None)
                row["health"] = {k: _plain(getattr(health, k, None)) for k in _HEALTH_KEYS}
        elif kind == "tv":
            tv = tvs.get(str(entry.get("id"))) or {}
            state = tv.get("state") if isinstance(tv.get("state"), dict) else {}
            row["app_version"] = tv.get("app_version")
            row["health"] = {k: state.get(k) for k in _TV_STATE_KEYS}
        out.append(row)
    return out


def _tv_rows() -> list[dict[str, Any]]:
    from homeframe.tv import tvs

    rows = tvs.listing()
    for row in rows:
        if isinstance(row.get("state"), str):
            row["state"] = _safe(lambda r=row: json.loads(r["state"] or "{}"), {})
    return rows


def _updates(ctx: Any) -> dict[str, Any]:
    service = updates_of(ctx)
    last = service.last_check() or {}
    helper = helper_status()
    return {
        "policy": service.settings().policy,
        "latest_known": (last.get("latest") or {}).get("version"),
        "last_check_ok": last.get("ok"),
        "helper": {"present": helper is not None, "state": (helper or {}).get("state")},
    }


def build(ctx: Any, request: Any, *, what: str = "") -> dict[str, Any]:
    """The report, redacted, and the forms it leaves in."""
    from homeframe.api.runtime import build_id

    redactor = Redactor(house_words(ctx))
    refs: dict[str, str] = {}
    devices = _devices(ctx, request, refs)
    crash_rows = []
    for entry in crashes.recent(ctx, 30):
        kind = "tv" if entry.get("kind") == "tv" else "screen"
        key = f"{kind}:{entry.get('device')}"
        crash_rows.append(
            {
                "at": entry.get("at"),
                "kind": entry.get("kind"),
                "device": refs.get(key) or "a device no longer listed",
                "app_version": entry.get("app_version"),
                "detail": entry.get("detail"),
            }
        )
    report = {
        "homeframe_problem_report": 1,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "what_happened": what.strip()[:2000],
        "about": {
            "version": __version__,
            "build": _safe(lambda: build_id(ctx.settings), None),
            "install": install_path(),
            "python": sys.version.split()[0],
            "machine": platform.machine(),
        },
        "updates": _safe(lambda: _updates(ctx), {}),
        "features": _safe(lambda: _features(ctx, request), []),
        "connections": _safe(lambda: _connections(ctx), {}),
        "devices": devices,
        "crashes": crash_rows,
        "recent_errors": recent_errors.recent(),
    }
    clean = redactor.value(report)
    clean["redacted"] = redactor.counts()
    text = json.dumps(clean, indent=2, ensure_ascii=False) + "\n"
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M")
    body = issue_body(clean)
    return {
        "report": clean,
        "file_name": f"homeframe-report-{stamp}.json",
        "file_text": text,
        "issue_title": issue_title(clean),
        "issue_body": body,
        "issue_url": issue_url(issue_title(clean), body),
    }


def issue_title(report: dict[str, Any]) -> str:
    what = (report.get("what_happened") or "").strip().splitlines()
    first = what[0][:80] if what else "A problem with Homeframe"
    return f"{first} ({report['about']['version']}, {report['about']['install']})"


def issue_body(report: dict[str, Any]) -> str:
    about = report.get("about") or {}
    devices = report.get("devices") or []
    trouble = [d for d in devices if d.get("state") in ("offline", "attention")]
    errors = report.get("recent_errors") or []
    events: dict[str, int] = {}
    for line in errors:
        events[line.get("event") or "?"] = events.get(line.get("event") or "?", 0) + 1
    ha = (report.get("connections") or {}).get("home_assistant") or {}
    lines = [
        "### What happened",
        "",
        report.get("what_happened") or "_(say what you saw, and what you expected)_",
        "",
        "### About this Homeframe",
        "",
        f"- Version: {about.get('version')} (build {about.get('build')})",
        f"- Installed as: {about.get('install')}, {about.get('machine')}, "
        f"Python {about.get('python')}",
        f"- Home Assistant: {'connected' if ha.get('connected') else 'not connected'}",
        f"- Features on: {len(report.get('features') or [])}",
        f"- Screens and TVs: {len(devices)}, {len(trouble)} offline or needing attention",
        f"- Crashes kept: {len(report.get('crashes') or [])}",
        "",
        "### Recent warnings and errors (by kind)",
        "",
    ]
    lines += [
        f"- `{name}` × {count}" for name, count in sorted(events.items(), key=lambda x: -x[1])[:15]
    ]
    if not events:
        lines.append("- none")
    lines += [
        "",
        "### The full report",
        "",
        "_Drag the downloaded `homeframe-report-….json` into this box. It was redacted on the "
        "server: names, addresses, tokens and entity ids are placeholders._",
        "",
    ]
    return "\n".join(lines)


def issue_url(title: str, body: str) -> str | None:
    repo = repository()
    if repo is None:
        return None
    base = f"https://github.com/{repo}/issues/new?title={quote(title, safe='')}&body="
    room = ISSUE_URL_MAX - len(base)
    encoded = quote(body, safe="")
    while len(encoded) > room and body:
        body = body[: int(len(body) * 0.9)]
        encoded = quote(body + "\n…", safe="")
    return base + encoded
