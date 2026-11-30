"""Anonymous viewer access — the one record behind the IP fallback (#75).

A phone that is not signed in has exactly one honest signal: whether it is on
the trusted LAN (`Settings.trusted_local_cidrs`). This record says what such a
phone gets. It is household policy — which board greets a guest — so it lives
in the store where an admin can change it, not in the environment.

`None` (the default) means anonymous requests are refused exactly as they
always were. The feature is opt-in twice over: a CIDR must be configured *and*
a guest board named before any unauthenticated request is served anything.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from homeframe.models.dashboard import ID_PATTERN

ACCESS_RECORD_ID = "access"
ACCESS_SCHEMA_VERSION = 1


class ViewerAccess(BaseModel):
    id: str = ACCESS_RECORD_ID
    # Served (through its own presence rules) to an anonymous request from the
    # trusted local network. Anonymous *remote* requests are always refused —
    # the internet does not get a dashboard because nobody configured a rule.
    guest_dashboard_id: str | None = Field(default=None, max_length=64, pattern=ID_PATTERN)
    schema_version: int = ACCESS_SCHEMA_VERSION
