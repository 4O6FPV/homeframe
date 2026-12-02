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


def test_a_person_chooses_arabic_and_its_digits(admin_client) -> None:
    for tag in ("ar", "ar-EG", "ar-u-nu-arab", "ar-u-nu-latn"):
        response = admin_client.put("/api/auth/me/locale", json={"locale": tag})
        assert response.status_code == 200, (tag, response.text)
        assert response.json()["user"]["locale"] == tag
    # Written the long way round, kept the usual way.
    response = admin_client.put("/api/auth/me/locale", json={"locale": "AR_eg"})
    assert response.json()["user"]["locale"] == "ar-EG"
    # A language with no catalog, or a tag that is not one, is refused.
    for bad in ("he", "de-DE", "ar-<script>", "x" * 40):
        assert admin_client.put("/api/auth/me/locale", json={"locale": bad}).status_code == 422, bad
