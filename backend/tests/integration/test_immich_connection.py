"""Immich is set up in Connections (pictures/immich.py), not the environment."""

from __future__ import annotations

from homeframe.pictures import library


def test_the_key_is_stored_never_shown_and_kept_when_only_the_url_changes(admin_client, app):
    assert admin_client.get("/api/pictures/immich").json() == {
        "configured": False,
        "base_url": "",
        "verified": False,
        "has_api_key": False,
    }
    saved = admin_client.post(
        "/api/pictures/immich",
        json={"base_url": "http://immich.local:2283", "api_key": "secret-key"},
    ).json()
    assert saved["ok"] is False  # nothing answers in a test: saved, not verified
    public = admin_client.get("/api/pictures/immich").json()
    assert public == {
        "configured": True,
        "base_url": "http://immich.local:2283",
        "verified": False,
        "has_api_key": True,
    }
    assert "secret-key" not in str(public)
    admin_client.post("/api/pictures/immich", json={"base_url": "http://immich.local:2284"})
    assert app.state.ctx.immich_config.api_key() == "secret-key"
    assert library.immich_url() == "http://immich.local:2284"   # the library reads the connection
    admin_client.delete("/api/pictures/immich")
    assert library.immich_url() == ""


def test_an_existing_environment_setup_is_adopted_once(app, tmp_path, monkeypatch):
    key = tmp_path / "immich-api-key"
    key.write_text("from-file\n")
    monkeypatch.setenv("IMMICH_URL", "http://old-immich")
    config = app.state.ctx.immich_config
    assert config.adopt_environment(str(key)) is True
    assert config.url() == "http://old-immich" and config.api_key() == "from-file"
    monkeypatch.setenv("IMMICH_URL", "http://changed")
    assert config.adopt_environment(str(key)) is False  # once: the admin's setting wins after
    assert config.url() == "http://old-immich"


def test_the_status_is_immich_answering_now_not_the_last_save(admin_client, app, monkeypatch):
    # An Immich adopted from the environment was never "verified" (only the
    # form's Save set it), so the badge said not connected while the TVs
    # showed its memories. Looking at the page asks Immich.
    config = app.state.ctx.immich_config
    config.save("http://immich.local:2283", api_key="k", verified=False)
    answers = {"ok": True}

    async def fake_test():
        return dict(answers)

    monkeypatch.setattr(config, "test", fake_test)
    assert admin_client.get("/api/pictures/immich").json()["verified"] is True
    answers["ok"] = False
    assert admin_client.get("/api/pictures/immich").json()["verified"] is False
