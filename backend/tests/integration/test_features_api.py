"""GET/PUT /api/features and the help articles (api/features.py, ADMIN-UX-PLAN §16.2)."""

from __future__ import annotations

import pytest

from homeframe.features import help as help_articles
from homeframe.features import registry
from tests.conftest import AdminClient, without_session


def test_the_catalog_has_every_feature_with_its_needs(admin_client: AdminClient) -> None:
    body = admin_client.get("/api/features").json()
    reg = registry.load()
    assert {f["id"] for f in body["features"]} == set(reg.features)
    assert {d["id"] for d in body["dependencies"]} == set(reg.dependencies)
    music = next(f for f in body["features"] if f["id"] == "music_mode")
    assert music["tier"] == "optional"
    need = next(n for n in music["needs"] if "music_assistant" in n["ids"])
    assert need["required"] is True
    assert need["dependency"]["state"] in {"missing", "found"}
    assert need["explanation"]
    assert need["help"]
    # Maturity passes through: the admin's "Beta" badge and its note.
    assert music["maturity"] == "stable" and music["maturity_note"] == ""
    counts = next(f for f in body["features"] if f["id"] == "tablet_presence")
    assert counts["maturity"] == "beta"
    assert counts["maturity_note"] == reg.features["tablet_presence"].maturity_note


def test_a_fresh_install_is_opt_in(admin_client: AdminClient) -> None:
    body = admin_client.get("/api/features").json()
    assert body["migrated"] == "fresh"
    on = {f["id"] for f in body["features"] if f["enabled"]}
    assert on == {f.id for f in registry.load().features.values() if f.tier == "core"}
    # Nothing is "broken" on a house with nothing set up: only things to add.
    assert body["attention"] == []


def test_switching_a_feature_on_and_off(admin_client: AdminClient) -> None:
    admin_client.get("/api/features")
    assert admin_client.put("/api/features/chores", json={"enabled": True}).status_code == 200
    chores = next(
        f for f in admin_client.get("/api/features").json()["features"] if f["id"] == "chores"
    )
    assert chores["enabled"] is True
    admin_client.put("/api/features/chores", json={"enabled": False})
    chores = next(
        f for f in admin_client.get("/api/features").json()["features"] if f["id"] == "chores"
    )
    assert chores["enabled"] is False


def test_the_core_cannot_be_switched_off(admin_client: AdminClient) -> None:
    response = admin_client.put("/api/features/boards", json={"enabled": False})
    assert response.status_code == 409
    assert "always on" in response.json()["detail"]


def test_an_unknown_feature_is_404(admin_client: AdminClient) -> None:
    assert admin_client.put("/api/features/nope", json={"enabled": True}).status_code == 404


def test_the_catalog_is_for_admins(admin_client: AdminClient) -> None:
    with without_session(admin_client) as anonymous:
        assert anonymous.get("/api/features").status_code == 401
        assert anonymous.get("/api/help").status_code == 401


needs_help = pytest.mark.skipif(
    not help_articles.articles(), reason="no docs/help in this checkout"
)


@needs_help
def test_help_articles_are_listed_read_and_searched(admin_client: AdminClient) -> None:
    listed = admin_client.get("/api/help").json()["articles"]
    assert any(a["name"] == "music-assistant" for a in listed)
    article = admin_client.get("/api/help/music-assistant").json()
    assert article["title"].startswith("What Music Assistant adds")
    assert article["markdown"].startswith("# ")
    results = admin_client.get("/api/help/search", params={"q": "music assistant token"}).json()[
        "results"
    ]
    assert results and results[0]["name"] == "music-assistant"


@needs_help
def test_a_help_name_that_is_not_an_article_is_404(admin_client: AdminClient) -> None:
    assert admin_client.get("/api/help/no-such-article").status_code == 404
    assert admin_client.get("/api/help/..%2Fetc").status_code == 404


@needs_help
def test_every_article_a_feature_or_dependency_links_to_exists() -> None:
    reg = registry.load()
    names = set(help_articles.articles())
    for dep in reg.dependencies.values():
        assert dep.help_article in names, dep.id
    for feature in reg.features.values():
        if feature.help_article:
            assert feature.help_article in names, feature.id
