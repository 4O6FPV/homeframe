"""A person's own language (PUT /api/auth/me/locale)."""

from __future__ import annotations


def test_a_person_sets_their_own_language(admin_client) -> None:
    response = admin_client.put("/api/auth/me/locale", json={"locale": "en-GB"})
    assert response.status_code == 200, response.text
    assert response.json()["user"]["locale"] == "en-GB"
    assert admin_client.get("/api/auth/me").json()["user"]["locale"] == "en-GB"
    cleared = admin_client.put("/api/auth/me/locale", json={"locale": None})
    assert cleared.json()["user"]["locale"] is None
    assert admin_client.put("/api/auth/me/locale", json={"locale": "fr-FR"}).status_code == 422
