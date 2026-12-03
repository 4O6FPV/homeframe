"""Home Assistant query API — FR-HA-5 (registry), backing the entity picker.

Everything here is admin-only and read-only. The service-call proxy (FR-HA-4)
and the per-panel state fan-out (FR-HA-3/6) arrive in M1; this is the M0
surface: connection status and the registry the builder searches.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status

from homeframe.auth.deps import entity_scope, get_context, require_admin, require_viewer
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.core.timezone import start_of_day
from homeframe.ha.errors import HAError, HANotConnected
from homeframe.models.dashboard import ENTITY_ID_RE

log = get_logger(__name__)

router = APIRouter(prefix="/api/ha", tags=["home-assistant"])

# What a panel is told when Home Assistant refuses one of the reads below (no
# recorder, no energy dashboard, an HA too old for the command). HA's own words
# go to the log: an answer carries a fixed sentence, never an exception's text.
HISTORY_UNAVAILABLE = "Home Assistant has no history for this (is its recorder on?)"
LOGBOOK_UNAVAILABLE = "Home Assistant's logbook is not available"
ENERGY_UNAVAILABLE = "Home Assistant's energy dashboard is not available"

# The picker paginates; an unbounded limit would let one request serialize all
# 2,199 entities repeatedly (resource exhaustion).
MAX_SEARCH_LIMIT = 500


@router.get("/status")
def ha_status(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    info = ctx.ha.info()
    return {
        "configured": ctx.ha_config.is_configured,
        "connected": info.connected,
        "state": info.state.value,
        "ha_version": info.ha_version,
        "last_error": info.last_error,
        "reconnect_attempts": info.reconnect_attempts,
        "registry_synced": ctx.registry.is_synced,
        "entity_count": len(ctx.registry.snapshot.entities),
    }


@router.get("/entities")
def search_entities(
    q: str = Query(default="", max_length=256),
    domain: list[str] | None = Query(default=None),
    area_id: str | None = Query(default=None, max_length=128),
    device_id: str | None = Query(default=None, max_length=128),
    device_class: str | None = Query(default=None, max_length=64),
    include_hidden: bool = Query(default=False),
    include_disabled: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=MAX_SEARCH_LIMIT),
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    results = ctx.registry.search(
        q,
        domains=domain,
        area_id=area_id,
        device_id=device_id,
        device_class=device_class,
        include_hidden=include_hidden,
        include_disabled=include_disabled,
        # A picker offers Homeframe's own calendars, weather and lists too.
        include_local=True,
    )
    return {
        "total": len(results),
        "limit": limit,
        "entities": [entity.to_dict() for entity in results[:limit]],
    }


def group_members(states: Any) -> dict[str, list[str]]:
    """Each Home Assistant group's own members, in its order.

    A group is anything whose state lists entities under `entity_id`: the old
    `group.*`, and the light, switch, cover, fan and media player groups made in
    the helpers screen. Direct members only — a member that is a group has its
    own entry, so the picker can open it a level at a time and a group that
    (mis)contains itself cannot send it round in circles.
    """
    groups: dict[str, list[str]] = {}
    for state in states if isinstance(states, list) else []:
        if not isinstance(state, dict):
            continue
        entity_id = state.get("entity_id")
        members = (state.get("attributes") or {}).get("entity_id")
        if not isinstance(entity_id, str) or not isinstance(members, list):
            continue
        listed = [m for m in members if isinstance(m, str) and m != entity_id]
        if listed:
            groups[entity_id] = list(dict.fromkeys(listed))
    return groups


@router.get("/groups")
async def list_groups(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    """Group → members, for the entity picker to show a group's insides.

    Members are live state, not registry data, so this is one `get_states`;
    the picker asks once and keeps the answer as long as its entity list.
    """
    try:
        states = await ctx.ha.send_command("get_states")
    except HAError as exc:
        # No members to show is not a broken picker: it still lists the groups.
        log.warning("group_members_unavailable", error=str(exc))
        return {"groups": {}}
    return {"groups": group_members(states)}


@router.get("/areas")
def list_areas(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    return {"areas": [area.to_dict() for area in ctx.registry.list_areas()]}


@router.get("/devices")
def list_devices(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    return {"devices": [device.to_dict() for device in ctx.registry.list_devices()]}


@router.get("/domains")
def list_domains(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    return {"domains": ctx.registry.domains()}


# --- more-info data (FR-W-4) ----------------------------------------------
#
# A shallow more-info dialog is one of only two
# things that would make this feel *worse* than Lovelace. History and logbook
# are what give it depth, so they are first-class endpoints, not an afterthought.

# A window wide enough for "what happened today" without asking HA's recorder
# to serialize a month of sensor readings to a Pi.
MAX_HISTORY_HOURS = 168  # one week

# How many points a history response may carry. A sparkline is ~300 CSS pixels
# wide; 96 points is one every 15 minutes over a day and already more than one
# per drawn pixel. The recorder answers with *every* state change — a chatty
# power sensor produces tens of thousands over a week — and downsampling here
# means a Pi never parses that, whatever a widget asks for.
DEFAULT_HISTORY_POINTS = 96
MAX_HISTORY_POINTS = 500


def _validated_entity(entity_id: str, scope: set[str] | None = None) -> str:
    """Well-formed, and — for a scoped caller — on that caller's own boards.

    `scope` is what `entity_scope` resolved: `None` for a session, the panel's
    boards for a device token. A panel asking about an entity off its boards
    gets 403, not an empty answer: an empty history for a real entity would
    read as "nothing happened", which is a lie about the house (security-5).
    """
    if not ENTITY_ID_RE.match(entity_id):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Invalid entity_id: {entity_id!r}",
        )
    if scope is not None and entity_id not in scope:
        log.warning("entity_read_not_allowed", entity_id=entity_id)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"{entity_id} is not on this panel's board",
        )
    return entity_id


def _window(hours: int) -> tuple[str, str]:
    end = datetime.now(UTC)
    return (end - timedelta(hours=hours)).isoformat(), end.isoformat()


def _is_numeric(value: Any) -> bool:
    try:
        float(value)
    except (TypeError, ValueError):
        return False
    return True


def downsample_history(points: list[Any], target: int) -> list[dict]:
    """At most `target` points that still draw the same picture.

    Two series shapes, two strategies — the same split the more-info graph
    makes when it draws them:

    - **Numeric** (a temperature, a power reading): per-bucket min *and* max,
      first and last kept exactly. Extremes are the one thing a sparkline is
      for — an even stride would sample away the spike that made the graph
      worth glancing at, and a bucket mean would flatten it into plausibility.
    - **State** (on/off, open/closed): consecutive duplicates collapse first,
      which is lossless for a timeline of bands; only if the entity genuinely
      changed more than `target` times does an even stride cut it down.
    """
    cleaned = [
        point
        for point in points
        if isinstance(point, dict) and point.get("s") is not None and point.get("lu") is not None
    ]
    if len(cleaned) <= target:
        return cleaned

    # unknown/unavailable gaps do not survive downsampling a numeric series:
    # keeping them would make the series non-numeric and stride away real
    # readings to preserve the outage markers instead.
    numeric = [p for p in cleaned if _is_numeric(p["s"])]
    if len(numeric) >= max(2, len(cleaned) // 2):
        return _downsample_numeric(numeric, target)

    collapsed = [
        point
        for index, point in enumerate(cleaned)
        if index == 0 or point["s"] != cleaned[index - 1]["s"]
    ]
    if len(collapsed) <= target:
        return collapsed
    stride = (len(collapsed) - 1) / (target - 1)
    return [collapsed[round(index * stride)] for index in range(target)]


def _downsample_numeric(points: list[dict], target: int) -> list[dict]:
    if len(points) <= target:
        return points
    first, last = points[0], points[-1]
    interior = points[1:-1]
    buckets = max(1, (target - 2) // 2)
    size = len(interior) / buckets

    out = [first]
    for bucket in range(buckets):
        chunk = interior[int(bucket * size) : int((bucket + 1) * size)]
        if not chunk:
            continue
        low = min(chunk, key=lambda p: float(p["s"]))
        high = max(chunk, key=lambda p: float(p["s"]))
        picked = [low] if low is high else sorted((low, high), key=lambda p: p["lu"])
        out.extend(picked)
    out.append(last)
    return out


@router.get("/history")
async def entity_history(
    entity_id: str = Query(..., max_length=255),
    hours: int = Query(default=24, ge=1, le=MAX_HISTORY_HOURS),
    points: int = Query(default=DEFAULT_HISTORY_POINTS, ge=2, le=MAX_HISTORY_POINTS),
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
    scope: set[str] | None = Depends(entity_scope),
) -> dict:
    """Recorder history for the more-info graph and the tile sparklines,
    downsampled server-side — see `downsample_history`."""
    _validated_entity(entity_id, scope)
    start, end = _window(hours)
    try:
        result = await ctx.ha.send_command(
            "history/history_during_period",
            start_time=start,
            end_time=end,
            entity_ids=[entity_id],
            # The graph plots state over time; full attributes on every point
            # would be a large payload for a Pi to parse for no benefit.
            minimal_response=True,
            no_attributes=True,
            significant_changes_only=False,
        )
    except HANotConnected as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Home Assistant is not connected",
        ) from exc
    except HAError as exc:
        # A missing recorder is a configuration state, not a server fault:
        # report it so the dialog can say so instead of showing a broken graph.
        log.info("history_unavailable", entity_id=entity_id, error=str(exc))
        return {"entity_id": entity_id, "history": [], "error": HISTORY_UNAVAILABLE}

    raw = result.get(entity_id, []) if isinstance(result, dict) else []
    history = downsample_history(raw, points)
    return {
        "entity_id": entity_id,
        "hours": hours,
        "history": history,
        # Honesty marker: a graph drawn from a reduced series can say so, and a
        # test can prove the reduction happened without counting to 500.
        "downsampled": len(history) < len(raw),
    }


# What a graph can ask for. `mean` is the shape of a temperature; `sum` is the
# shape of energy, where the interesting number is the increase over a period
# rather than the reading. Asking for the wrong one gives a flat line or a
# staircase, both of which look like a broken sensor rather than a bad choice.
STATISTIC_TYPES = ("mean", "min", "max", "sum", "state", "change")
STATISTIC_PERIODS = ("5minute", "hour", "day", "week", "month")


@router.get("/statistics")
async def entity_statistics(
    entity_id: str = Query(..., max_length=255),
    hours: int = Query(default=24, ge=1, le=MAX_HISTORY_HOURS),
    period: str = Query(default="hour"),
    types: str = Query(default="mean"),
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
    scope: set[str] | None = Depends(entity_scope),
) -> dict:
    """Long-term statistics — FR-W-14.

    Distinct from `/history`, and not a nicer version of it. The recorder keeps
    raw state for a few days and *statistics* for years, downsampled to one row
    an hour. A week of a temperature sensor is tens of thousands of state rows
    and 168 statistics rows, so a panel asking history for anything beyond a
    day or so is asking a Pi to parse megabytes to draw a line 300px wide.

    An entity with no statistics — most of them; HA only records those with a
    `state_class` — comes back empty rather than as an error, so the widget can
    fall back to history and say which one it drew.
    """
    _validated_entity(entity_id, scope)
    if period not in STATISTIC_PERIODS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Unsupported period: {period!r}",
        )
    wanted = [kind for kind in types.split(",") if kind in STATISTIC_TYPES]
    if not wanted:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Unsupported statistic types: {types!r}",
        )

    start, end = _window(hours)
    try:
        result = await ctx.ha.send_command(
            "recorder/statistics_during_period",
            start_time=start,
            end_time=end,
            statistic_ids=[entity_id],
            period=period,
            types=wanted,
        )
    except HANotConnected as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Home Assistant is not connected",
        ) from exc
    except HAError as exc:
        # No recorder, or an HA too old for the command. Both are configuration
        # states rather than server faults, and the widget can still draw
        # history instead of an error box.
        log.info("statistics_unavailable", entity_id=entity_id, error=str(exc))
        return {"entity_id": entity_id, "statistics": [], "error": HISTORY_UNAVAILABLE}

    rows = result.get(entity_id, []) if isinstance(result, dict) else []
    return {
        "entity_id": entity_id,
        "hours": hours,
        "period": period,
        "types": wanted,
        "statistics": rows,
    }


# --- energy ("Energy widget (if energy sensors exist)") ---------------------
#
# HA's energy dashboard is configuration, not entities: which statistics are
# the grid, which are solar, and what power costs live behind the
# `energy/get_prefs` WS command. The panel-facing summary is computed here so a
# Pi gets four numbers and two dozen bars rather than the raw statistics of
# every source — and so the "no energy config" case is one honest field
# instead of a guess distributed across widgets.

# A pathological config must not turn one panel request into an unbounded
# statistics query.
MAX_ENERGY_SOURCES = 25

# HA statistic ids are entity ids or `source:identifier` external statistics.
STATISTIC_ID_RE = re.compile(r"^[a-z][a-z0-9_]*:[a-z0-9_]+$")


def _valid_statistic_id(value: Any) -> bool:
    """Entity-shaped, or an external statistic (`source:id`) — HA allows both."""
    if not isinstance(value, str):
        return False
    return bool(ENTITY_ID_RE.match(value) or STATISTIC_ID_RE.match(value))


def _grid_flows(prefs: dict) -> list[dict]:
    flows = []
    for source in (prefs or {}).get("energy_sources", []) or []:
        if isinstance(source, dict) and source.get("type") == "grid":
            flows.extend(f for f in source.get("flow_from", []) or [] if isinstance(f, dict))
    return flows


def _solar_ids(prefs: dict) -> list[str]:
    return [
        source.get("stat_energy_from")
        for source in (prefs or {}).get("energy_sources", []) or []
        if isinstance(source, dict)
        and source.get("type") == "solar"
        and _valid_statistic_id(source.get("stat_energy_from"))
    ]


def _total_change(rows: list[Any] | None) -> float | None:
    """The window's consumption from its statistics rows.

    `change` is what HA calls the per-period increase of a total; older cores
    do not send it, so it is derived from consecutive sums — the same number,
    and the same fallback the graph widget already makes client-side.
    """
    total = 0.0
    seen = False
    previous_sum: float | None = None
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        change = row.get("change")
        row_sum = row.get("sum")
        if change is None and row_sum is not None:
            change = 0.0 if previous_sum is None else float(row_sum) - previous_sum
        if row_sum is not None:
            previous_sum = float(row_sum)
        if change is None:
            continue
        total += float(change)
        seen = True
    return total if seen else None


def _sum_totals(ids: list[str], per_id: dict[str, float | None]) -> float | None:
    values = [per_id[i] for i in ids if per_id.get(i) is not None]
    return round(sum(values), 3) if values else None


async def _statistics_for(
    ctx: AppContext, ids: list[str], start: datetime, period: str
) -> dict[str, list]:
    result = await ctx.ha.send_command(
        "recorder/statistics_during_period",
        start_time=start.isoformat(),
        end_time=datetime.now(UTC).isoformat(),
        statistic_ids=ids,
        period=period,
        types=["change", "sum"],
    )
    return result if isinstance(result, dict) else {}


@router.get("/energy/summary")
async def energy_summary(
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    """Today / this-week consumption and cost, for the energy card.

    Cost is only ever reported where it is derivable: HA's own cost statistics
    when the config names them, else a configured price times the consumption.
    A house with neither gets `cost: null` — the card says "no price data"
    rather than inventing a number, which is the whole contract of the view.
    """
    try:
        prefs = await ctx.ha.send_command("energy/get_prefs")
    except HANotConnected as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Home Assistant is not connected",
        ) from exc
    except HAError as exc:
        # HA without an energy dashboard answers this command with an error.
        # That is a configuration state, and the one the card's empty state is
        # for — not a fault.
        log.info("energy_prefs_unavailable", error=str(exc))
        return {"configured": False, "reason": ENERGY_UNAVAILABLE}

    flows = [
        flow for flow in _grid_flows(prefs) if _valid_statistic_id(flow.get("stat_energy_from"))
    ][:MAX_ENERGY_SOURCES]
    if not flows:
        return {"configured": False, "reason": "No grid consumption is configured"}

    consumption_ids = [flow["stat_energy_from"] for flow in flows]
    cost_ids = [
        flow["stat_cost"] for flow in flows if _valid_statistic_id(flow.get("stat_cost"))
    ][:MAX_ENERGY_SOURCES]
    solar_ids = _solar_ids(prefs)[:MAX_ENERGY_SOURCES]

    # Local midnight and the local start of the week: the recorder buckets days
    # in HA's own timezone, and "today" on a kitchen panel means this kitchen's.
    now = datetime.now(UTC).astimezone()
    today_start = start_of_day(now)
    week_start = today_start - timedelta(days=now.weekday())

    all_ids = [*consumption_ids, *cost_ids, *solar_ids]
    try:
        week_rows = await _statistics_for(ctx, all_ids, week_start, "day")
        hour_rows = await _statistics_for(ctx, all_ids, today_start, "hour")
    except HANotConnected as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Home Assistant is not connected",
        ) from exc
    except HAError as exc:
        log.info("energy_statistics_unavailable", error=str(exc))
        return {"configured": True, "reason": ENERGY_UNAVAILABLE, "consumption": None, "cost": None,
                "solar": None, "today_hours": []}

    week_totals = {sid: _total_change(week_rows.get(sid)) for sid in all_ids}
    today_totals = {sid: _total_change(hour_rows.get(sid)) for sid in all_ids}

    consumption = {
        "today": _sum_totals(consumption_ids, today_totals),
        "week": _sum_totals(consumption_ids, week_totals),
        # The energy dashboard only admits energy sensors, which HA normalizes
        # to kWh in statistics.
        "unit": "kWh",
    }

    currency = None
    try:
        config = await ctx.ha.send_command("get_config")
        if isinstance(config, dict):
            currency = config.get("currency")
    except HAError:
        currency = None

    cost = _derive_cost(flows, cost_ids, today_totals, week_totals, currency)
    solar = (
        {
            "today": _sum_totals(solar_ids, today_totals),
            "week": _sum_totals(solar_ids, week_totals),
            "unit": "kWh",
        }
        if solar_ids
        else None
    )

    # Hourly bars for today, summed across sources — the card's shape-of-the-day.
    by_start: dict[Any, float] = {}
    for sid in consumption_ids:
        previous_sum = None
        for row in hour_rows.get(sid) or []:
            if not isinstance(row, dict):
                continue
            change = row.get("change")
            if change is None and row.get("sum") is not None:
                change = 0.0 if previous_sum is None else float(row["sum"]) - previous_sum
            if row.get("sum") is not None:
                previous_sum = float(row["sum"])
            if change is None:
                continue
            by_start[row.get("start")] = by_start.get(row.get("start"), 0.0) + float(change)
    today_hours = [
        {"start": start, "value": round(value, 3)}
        for start, value in sorted(by_start.items(), key=lambda item: str(item[0]))
    ][:26]

    return {
        "configured": True,
        "consumption": consumption,
        "cost": cost,
        "solar": solar,
        "today_hours": today_hours,
    }


def _derive_cost(
    flows: list[dict],
    cost_ids: list[str],
    today_totals: dict[str, float | None],
    week_totals: dict[str, float | None],
    currency: str | None,
) -> dict | None:
    """Cost, only where it is honest — else None and the card says so.

    Ladder: HA's own cost statistics (it computed them; they are the truth),
    then a static or entity price applied per flow. A config where only *some*
    flows can be priced yields no number at all: a partial cost displayed as
    "today's cost" is a lie with a currency symbol.
    """
    if cost_ids:
        if len(cost_ids) < len(flows):
            return None
        today = _sum_totals(cost_ids, today_totals)
        week = _sum_totals(cost_ids, week_totals)
        if today is None and week is None:
            return None
        return {"today": today, "week": week, "currency": currency, "source": "cost_sensors"}

    priced_today = 0.0
    priced_week = 0.0
    have_week = False
    have_today = False
    for flow in flows:
        price = flow.get("number_energy_price")
        if price is None or not _is_numeric(price):
            # An entity-tracked price is deliberately *not* read here: the
            # state store only streams entities panels are showing, so a live
            # read would usually be absent and sometimes stale — and a stale
            # price times real consumption is a confident wrong number. HA
            # materializes a cost statistic (`stat_cost`) for priced flows
            # anyway, so the honest branch above is also the real-world one.
            # One unpriceable flow poisons the total; see the docstring.
            return None
        sid = flow["stat_energy_from"]
        if today_totals.get(sid) is not None:
            priced_today += today_totals[sid] * float(price)
            have_today = True
        if week_totals.get(sid) is not None:
            priced_week += week_totals[sid] * float(price)
            have_week = True
    if not (have_today or have_week):
        return None
    return {
        "today": round(priced_today, 2) if have_today else None,
        "week": round(priced_week, 2) if have_week else None,
        "currency": currency,
        "source": "static_price",
    }


@router.get("/logbook")
async def entity_logbook(
    entity_id: str = Query(..., max_length=255),
    hours: int = Query(default=24, ge=1, le=MAX_HISTORY_HOURS),
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
    scope: set[str] | None = Depends(entity_scope),
) -> dict:
    """Recent state changes in human terms, for the more-info timeline."""
    _validated_entity(entity_id, scope)
    start, end = _window(hours)
    try:
        result = await ctx.ha.send_command(
            "logbook/get_events",
            start_time=start,
            end_time=end,
            entity_ids=[entity_id],
        )
    except HANotConnected as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Home Assistant is not connected",
        ) from exc
    except HAError as exc:
        log.info("logbook_unavailable", entity_id=entity_id, error=str(exc))
        return {"entity_id": entity_id, "entries": [], "error": LOGBOOK_UNAVAILABLE}

    entries = result if isinstance(result, list) else []
    # Home Assistant leaves `name` off a state change's entry (its own frontend
    # names the line from the entity), so the timeline read " changed to on".
    # Found by the live contract test against a real Home Assistant
    # (tests/integration/test_ha_live_contract.py, 2026-12-02).
    name = _entity_name(ctx, entity_id)
    for entry in entries:
        if isinstance(entry, dict) and not entry.get("name") \
                and entry.get("entity_id", entity_id) == entity_id:
            entry["name"] = name
    return {"entity_id": entity_id, "hours": hours, "entries": entries}


def _entity_name(ctx: AppContext, entity_id: str) -> str:
    """What a person calls the entity: its friendly name, else the registry's
    name, else its id."""
    state = ctx.states.get(entity_id) or {}
    friendly = (state.get("attributes") or {}).get("friendly_name")
    if isinstance(friendly, str) and friendly:
        return friendly
    info = ctx.registry.get_entity(entity_id)
    return info.name if info and info.name else entity_id


@router.get("/state")
def entity_state(
    entity_id: str = Query(..., max_length=255),
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
    scope: set[str] | None = Depends(entity_scope),
) -> dict:
    """Current state + attributes + registry metadata for one entity.

    Backs the attribute list in more-info. Registry data is merged in so the
    dialog can show the area and device a Lovelace dialog links to.
    """
    _validated_entity(entity_id, scope)
    state = ctx.states.get(entity_id)
    info = ctx.registry.get_entity(entity_id)
    if state is None and info is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Unknown entity"
        )
    return {
        "entity_id": entity_id,
        "state": state,
        "registry": info.to_dict() if info else None,
    }
