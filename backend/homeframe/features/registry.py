"""The feature registry, loaded (registry.yaml, schema `homeframe-features/v1`).

Loaded once per process with `yaml.safe_load` (the file ships inside the
package, so nothing user-supplied is ever parsed as YAML) and turned into
frozen dataclasses, so the rest of the server reads attributes, not dicts.
A registry that does not hold together (a feature needing a dependency that
is not declared, an unknown tier) fails loudly at load: it is shipped data,
and the tests in tests/unit/test_feature_registry.py keep it whole.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from importlib import resources
from typing import Any

import yaml

SCHEMA = "homeframe-features/v1"
TIERS = ("core", "recommended", "optional")
# How far a feature has been proved: stable = runs in a real home every day;
# beta = built and unit-tested, not yet run on a real device. A beta feature
# carries a plain-language maturity_note the admin shows beside its "Beta" badge.
MATURITIES = ("stable", "beta")
# How much of a feature works with no Home Assistant at all (docs/STANDALONE.md):
# the admin hides "no" ones in a standalone house and badges "limited" ones.
STANDALONE = ("full", "limited", "no")


@dataclass(frozen=True)
class Dependency:
    id: str
    name: str
    kind: str
    core: bool
    what_it_is: str
    why: str
    setup_link: str
    help_article: str
    # Stage -> check spec ({method, ...params}); a stage left out passes when
    # the one before it passes (the registry's rule).
    detect: dict[str, dict[str, Any]]


@dataclass(frozen=True)
class Need:
    """One line of a feature's "What you need": a dependency (or any of several)."""

    ids: tuple[str, ...]
    required: bool
    explanation: str
    adds: str = ""
    help_article: str = ""
    detect: dict[str, dict[str, Any]] | None = None

    @property
    def any_of(self) -> bool:
        return len(self.ids) > 1


@dataclass(frozen=True)
class Feature:
    id: str
    name: str
    tier: str
    summary: str
    devices: tuple[str, ...]
    where: str
    help_article: str
    needs: tuple[Need, ...]
    builds_on: tuple[str, ...] = ()
    settings: tuple[str, ...] = field(default=())
    # An older way of doing something (Fully Kiosk): off unless the house uses it.
    legacy: bool = False
    maturity: str = "stable"
    # For beta: what is built and tested, what has not run on a real device,
    # what to expect and how to report. Empty for stable.
    maturity_note: str = ""
    standalone: str = "no"
    # For limited: what is left without Home Assistant. Empty otherwise.
    standalone_note: str = ""
    # Only ever switched on by a person in Features: never by the upgrade
    # migration, the setup guide or anything else (AI assistants).
    opt_in: bool = False

    @property
    def beta(self) -> bool:
        return self.maturity == "beta"


@dataclass(frozen=True)
class Registry:
    dependencies: dict[str, Dependency]
    features: dict[str, Feature]

    def feature(self, feature_id: str) -> Feature | None:
        return self.features.get(feature_id)


def _need(raw: dict[str, Any]) -> Need:
    ids = tuple(raw["any_of"]) if "any_of" in raw else (raw["id"],)
    return Need(
        ids=ids,
        required=bool(raw.get("required", True)),
        explanation=str(raw.get("user_explanation", "")).strip(),
        adds=str(raw.get("adds", "")).strip(),
        help_article=str(raw.get("help_article", "")),
        detect=raw.get("detect"),
    )


def parse(data: dict[str, Any]) -> Registry:
    if data.get("schema") != SCHEMA:
        raise ValueError(f"feature registry: schema {data.get('schema')!r}, expected {SCHEMA}")
    deps = {
        d["id"]: Dependency(
            id=d["id"],
            name=d["name"],
            kind=d["kind"],
            core=bool(d.get("core", False)),
            what_it_is=str(d.get("what_it_is", "")).strip(),
            why=str(d.get("why_you_might_want_it", "")).strip(),
            setup_link=str(d.get("setup_link", "")),
            help_article=str(d.get("help_article", "")),
            detect=dict(d.get("detect") or {}),
        )
        for d in data["dependencies"]
    }
    features: dict[str, Feature] = {}
    for f in data["features"]:
        if f["tier"] not in TIERS:
            raise ValueError(f"feature registry: {f['id']} has tier {f['tier']!r}")
        needs = tuple(_need(raw) for raw in f.get("depends_on") or [])
        for need in needs:
            for dep_id in need.ids:
                if dep_id not in deps:
                    raise ValueError(f"feature registry: {f['id']} needs unknown {dep_id!r}")
        maturity = str(f.get("maturity", "stable"))
        if maturity not in MATURITIES:
            raise ValueError(f"feature registry: {f['id']} has maturity {maturity!r}")
        maturity_note = " ".join(str(f.get("maturity_note") or "").split())
        if maturity == "beta" and not maturity_note:
            raise ValueError(f"feature registry: {f['id']} is beta with no maturity_note")
        standalone = str(f.get("standalone", "no"))
        if standalone not in STANDALONE:
            raise ValueError(f"feature registry: {f['id']} has standalone {standalone!r}")
        standalone_note = " ".join(str(f.get("standalone_note") or "").split())
        if standalone == "limited" and not standalone_note:
            raise ValueError(f"feature registry: {f['id']} is limited standalone with no note")
        opt_in = bool(f.get("opt_in", False))
        if opt_in and f["tier"] != "optional":
            raise ValueError(f"feature registry: {f['id']} is opt_in but not optional")
        enable = f.get("enable") or {}
        features[f["id"]] = Feature(
            id=f["id"],
            name=f["name"],
            tier=f["tier"],
            summary=str(f.get("summary", "")).strip(),
            devices=tuple(f.get("devices") or ()),
            where=str(enable.get("admin", "")),
            help_article=str(f.get("help_article", "")),
            needs=needs,
            builds_on=tuple(f.get("builds_on") or ()),
            settings=tuple(enable.get("settings") or ()),
            legacy=bool(f.get("legacy", False)),
            maturity=maturity,
            maturity_note=maturity_note,
            standalone=standalone,
            standalone_note=standalone_note,
            opt_in=opt_in,
        )
    return Registry(dependencies=deps, features=features)


@lru_cache(maxsize=1)
def load() -> Registry:
    text = resources.files("homeframe.features").joinpath("registry.yaml").read_text("utf-8")
    return parse(yaml.safe_load(text))
