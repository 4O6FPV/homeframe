"""Features, what each needs, and the help articles (ADMIN-UX-PLAN §16.2).

- GET  /api/features            the catalog: every feature with its tier, its
                                switch, its state and "What you need"; every
                                dependency with its state and the features it
                                serves; what needs attention.
- PUT  /api/features/{id}       {enabled}: switch a feature on or off.
- GET  /api/help                the help articles (title, one-line summary).
- GET  /api/help/search?q=      the articles matching every word.
- GET  /api/help/{name}         one article, as Markdown text.

The data is backend/homeframe/features/registry.yaml; nothing here holds a
second copy of it. Detection only reads (features/detect.py).
"""

from __future__ import annotations

import contextlib
from typing import Any

import anyio.from_thread
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from homeframe.api import status as status_api
from homeframe.auth.deps import get_context, require_admin, require_viewer
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.features import detect, registry
from homeframe.features import help as help_articles
from homeframe.features.gates import (
    FeatureGates,
    NeedState,
    confirmed_failure,
    feature_state,
    need_state,
)
from homeframe.ha.config import CONFIG_COLLECTION, HA_SCHEMA_VERSION

router = APIRouter(tags=["features"])


def gates_of(request: Request, ctx: AppContext) -> FeatureGates:
    gates = getattr(request.app.state, "feature_gates", None)
    if gates is None:
        gates = FeatureGates(
            ctx.store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION)
        )
        request.app.state.feature_gates = gates
    return gates


def _probe(request: Request, ctx: AppContext) -> detect.Probe:
    return detect.Probe(ctx=ctx, request=request, screens=status_api.screens(request, ctx))


def _dep_public(reg: registry.Registry, state: detect.DependencyState) -> dict[str, Any]:
    dep = reg.dependencies[state.id]
    return {
        **state.public(),
        "name": dep.name,
        "name_in_sentence": in_sentence(dep.name),
        "kind": dep.kind,
        "core": dep.core,
        "what_it_is": dep.what_it_is,
        "why": dep.why,
        "setup_link": dep.setup_link,
        "help": dep.help_article,
    }


def _need_public(reg: registry.Registry, ns: NeedState) -> dict[str, Any]:
    need = ns.need
    return {
        "ids": list(need.ids),
        "required": need.required,
        "explanation": need.explanation,
        "adds": need.adds,
        "help": need.help_article or reg.dependencies[ns.best.id].help_article,
        "satisfied": ns.satisfied,
        "dependency": _dep_public(reg, ns.best),
    }


def _board_feature(ctx: AppContext, feature_id: str) -> dict[str, Any] | None:
    board = getattr(ctx, "status", None)
    found = (
        board.get(f"feature.{feature_id}") if board is not None and hasattr(board, "get") else None
    )
    if found is None or found.state in ("ok", "off"):
        return None
    return {"state": found.state, "message": found.message, "fix": found.fix, "help": found.help}


def catalog(request: Request, ctx: AppContext) -> dict[str, Any]:
    reg = registry.load()
    probe = _probe(request, ctx)
    deps = detect.dependency_states(probe, reg)
    per_feature = {
        f.id: [need_state(probe, n, deps) for n in f.needs] for f in reg.features.values()
    }
    gates = gates_of(request, ctx)
    gates.migrate(ctx, reg, per_feature)

    features: list[dict[str, Any]] = []
    broken: dict[str, list[registry.Feature]] = {}
    board_problems: list[dict[str, Any]] = []
    used_by: dict[str, list[str]] = {}
    for f in reg.features.values():
        needs = per_feature[f.id]
        on = gates.enabled(f)
        board = _board_feature(ctx, f.id)
        state = feature_state(needs)
        if board and board["state"] == "needs" and state == "ready":
            state = "unavailable"
        elif board and board["state"] == "degraded" and state == "ready":
            state = "problem"
        features.append(
            {
                "id": f.id,
                "name": f.name,
                "tier": f.tier,
                "maturity": f.maturity,
                "maturity_note": f.maturity_note,
                "standalone": f.standalone,
                "standalone_note": f.standalone_note,
                "summary": f.summary,
                "devices": list(f.devices),
                "where": f.where,
                "help": f.help_article,
                "enabled": on,
                "state": state,
                "builds_on": list(f.builds_on),
                "needs": [_need_public(reg, n) for n in needs],
                **({"problem": board} if board else {}),
            }
        )
        if on:
            for n in needs:
                for dep_id in n.need.ids:
                    used_by.setdefault(dep_id, []).append(f.id)
            for dep_id in _broken_needs(reg, needs):
                broken.setdefault(dep_id, []).append(f)
            if board and board["state"] == "degraded" and not _broken_needs(reg, needs):
                board_problems.append(_board_attention(f, board))
    attention = [_attention(reg, dep_id, fs, deps[dep_id]) for dep_id, fs in broken.items()]
    attention.extend(board_problems)
    return {
        # "standalone": the admin hides what needs Home Assistant (docs/STANDALONE.md).
        "mode": ctx.mode(),
        "migrated": gates.migrated(),
        "features": features,
        "dependencies": [
            {**_dep_public(reg, s), "used_by": used_by.get(s.id, [])} for s in deps.values()
        ],
        "attention": attention,
    }


# Screens are their own rows on Home ("Kitchen isn't responding, last seen
# 9:40"), from the one status source; a hardware dependency built from them
# would say the same thing again, worse.
_SCREEN_DEPENDENCIES = frozenset({"raspberry_pi", "android_tablet", "android_tv", "eink_device"})
# The first words of dependency names that are ordinary words, not names:
# lower-cased inside a sentence ("How to set up a smart plug", not "A smart
# plug"). "Home Assistant", "Frigate", "MQTT" keep their capitals.
_COMMON_FIRST_WORDS = frozenset({
    "A", "An", "The", "Your", "Blinds,", "Calendars", "Developer", "Discovery", "Energy",
    "People", "Room", "Rooms", "Single", "Speakers", "Speech", "Timers", "To-do", "Voice",
})


def in_sentence(name: str) -> str:
    """A dependency's name inside a sentence: "a smart plug", not "A smart plug"."""
    first, _, rest = name.partition(" ")
    if first in _COMMON_FIRST_WORDS:
        return f"{first.lower()} {rest}".strip()
    return name


def _names(features: list[registry.Feature]) -> str:
    names = [f.name for f in features]
    if len(names) <= 2:
        return " and ".join(names)
    return f"{names[0]}, {names[1]} and {len(names) - 2} more"


def _broken_needs(reg: registry.Registry, needs: list[NeedState]) -> list[str]:
    """The dependencies a feature needs that are set up and confirmed not
    working. Never one that could not be checked, never an optional extra, and
    never a screen (its own row says it)."""
    return [
        n.best.id
        for n in needs
        if n.need.required and confirmed_failure(n) and n.best.id not in _SCREEN_DEPENDENCIES
    ]


def _attention(
    reg: registry.Registry,
    dep_id: str,
    features: list[registry.Feature],
    state: detect.DependencyState,
) -> dict[str, Any]:
    """One row per broken thing, naming what it stops, what is wrong, and
    what to do: "Camera popups can't work right now" / "The broker refused
    the sign-in. Check the password in Connections." A dependency never set up
    is not an alarm: that is the Features page's "What you need"."""
    dep = reg.dependencies[dep_id]
    wrong = state.message or f"{dep.name} isn't answering."
    action = state.fix or "Check that it's running. Homeframe checks again by itself."
    return {
        "feature": features[0].id,
        "features": [f.id for f in features],
        "dependency": dep.id,
        "text": f"{_names(features)} can't work right now",
        "detail": f"{wrong} {action}",
        "fix": action,
        "help": dep.help_article,
    }


def _board_attention(f: registry.Feature, board: dict[str, Any]) -> dict[str, Any]:
    """A feature whose own part says it cannot do its job."""
    action = board["fix"] or "Open it to see what to do."
    return {
        "feature": f.id,
        "features": [f.id],
        "dependency": None,
        "text": f"{f.name} can't work right now",
        "detail": f"{board['message']} {action}".strip() if board["message"] else action,
        "fix": action,
        "help": board["help"] or f.help_article,
    }


@router.get("/api/features")
def list_features(
    request: Request,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    return catalog(request, ctx)


class SwitchBody(BaseModel):
    enabled: bool


@router.put("/api/features/{feature_id}")
def switch_feature(
    feature_id: str,
    body: SwitchBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    feature = registry.load().feature(feature_id)
    if feature is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "There is no such feature.")
    gates = gates_of(request, ctx)
    gates.migrate(ctx, registry.load())
    try:
        gates.set(feature, body.enabled)
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    ctx.audit.record(
        actor=admin.id,
        action="feature.switched",
        target=feature_id,
        detail={"enabled": body.enabled},
        request=request,
    )
    _switched(ctx, feature_id)
    return {"id": feature_id, "enabled": body.enabled}


def _switched(ctx: AppContext, feature_id: str) -> None:
    """A switch whose feature holds something running hears of it at once. A
    screen's sound in rooms (music/screen_sound.py): the stream stops and the
    screens stop offering it now, not at the screen's next report."""
    if feature_id != "screen_sound":
        return

    def tell() -> None:
        # The switch is saved whatever happens here; the rest catches up by
        # itself (the screen's next report, the session's next push).
        with contextlib.suppress(Exception):
            from homeframe.music.mode_link import screen_sound_switched

            screen_sound_switched(ctx)

    try:
        # This route runs on a worker thread, and the music session's push
        # is the event loop's: told there.
        anyio.from_thread.run_sync(tell)
    except RuntimeError:  # not on a worker thread (called directly)
        tell()


def enabled_ids(request: Request, ctx: AppContext) -> list[str]:
    """The features that are on: what the admin nav and the screens gate on."""
    gates = gates_of(request, ctx)
    return [f.id for f in registry.load().features.values() if gates.enabled(f)]


# --- help ------------------------------------------------------------------------


@router.get("/api/help")
def list_help(_user: User = Depends(require_viewer)) -> dict[str, Any]:
    return {
        "articles": [
            {"name": a.name, "title": a.title, "summary": a.summary()}
            for a in sorted(help_articles.articles().values(), key=lambda a: a.title)
        ]
    }


@router.get("/api/help/search")
def search_help(q: str = "", _user: User = Depends(require_viewer)) -> dict[str, Any]:
    return {
        "results": [
            {"name": a.name, "title": a.title, "line": line}
            for a, line in help_articles.search(q[:200])
        ]
    }


@router.get("/api/help/{name}")
def read_help(name: str, _user: User = Depends(require_viewer)) -> dict[str, Any]:
    article = help_articles.get(name)
    if article is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "There is no help article by that name.")
    return {"name": article.name, "title": article.title, "markdown": article.body}
