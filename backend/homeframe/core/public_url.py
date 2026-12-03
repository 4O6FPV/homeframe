"""The house's public address, for something away from home (the personal app).

Homeframe has no separate "public URL" setting: the outside name is already
under Settings → Network → **Names this server answers to** (a proxy or a
tunnel forwards it, docs/help/remote-access.md). The first real domain name
there (not an address, `localhost`, `.local`, `.lan` or `.home.arpa`; a
wildcard is no single address) is it, always over https: a public address
reached over plain http is not one a phone should send its token to.
"""

from __future__ import annotations

from typing import Any

_LOCAL_SUFFIXES = (".local", ".lan", ".home.arpa", ".internal")


def is_public_name(host: str) -> bool:
    host = host.strip().lower()
    if not host or host.startswith("*") or host == "localhost" or host.endswith(_LOCAL_SUFFIXES):
        return False
    name = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    if ":" in name or name.replace(".", "").isdigit():
        return False  # an IPv6 or IPv4 address
    return "." in name


def public_url(settings: Any) -> str | None:
    """`https://<the first public name>`, or None when there is none."""
    hosts = getattr(settings, "allowed_hosts_list", None) or []
    if callable(hosts):
        hosts = hosts()
    for host in hosts:
        if is_public_name(str(host)):
            return f"https://{str(host).strip().lower()}"
    return None
