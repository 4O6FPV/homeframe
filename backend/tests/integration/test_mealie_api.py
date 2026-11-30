"""The recipe endpoints.

Three things worth protecting:

  - the Mealie token never comes back out, and never reaches the panel. A wall
    in a kitchen is the device in this house most likely to be read over
    somebody's shoulder, which is why the picture is proxied rather than
    linked.
  - a panel can read recipes. Panels authenticate as viewers, and a Recipes tab
    that 403s is indistinguishable on glass from a Mealie that is down.
  - the two failures stay apart. "Not configured" sends somebody to the
    settings page; "not answering" sends them to check a container.
"""

from __future__ import annotations

import pytest

from homeframe.mealie.client import MealieError
from tests.conftest import AdminClient, without_session

TOKEN = "eyJhbGciOi.not-a-real-one.signature"  # noqa: S105 - a fake, on purpose


class FakeMealie:
    """Stands in for the client, without an HTTP call."""

    def __init__(self) -> None:
        self.searched: list[tuple] = []
        self.opened: list[str] = []
        self.raises: MealieError | None = None

    async def about(self):
        if self.raises:
            raise self.raises
        return {"version": "3.7.0"}

    async def search(self, query="", *, limit=20):
        if self.raises:
            raise self.raises
        self.searched.append((query, limit))
        return [{"slug": "zuppa", "name": "Zuppa Toscana",
                 "image": "/api/mealie/image/uuid-1", "time": "45 min", "servings": "6"}]

    async def recipe(self, slug):
        if self.raises:
            raise self.raises
        self.opened.append(slug)
        return {"slug": slug, "name": "Zuppa Toscana",
                "ingredients": ["1 lb sausage"], "steps": [{"title": "", "text": "Cook it."}]}

    async def image(self, recipe_id):
        if self.raises:
            raise self.raises
        return b"\x89PNG-ish", "image/webp"


@pytest.fixture
def mealie(app):
    fake = FakeMealie()
    app.state.ctx.mealie = fake
    return fake


def configure(client: AdminClient) -> None:
    client.put("/api/mealie/config",
               json={"base_url": "https://recipes.example", "token": TOKEN})


# --- the token --------------------------------------------------------------

def test_the_token_never_comes_back_out(admin_client: AdminClient, mealie) -> None:
    configure(admin_client)
    body = admin_client.get("/api/mealie/config").json()
    assert body["has_token"] is True
    assert TOKEN not in str(body)


def test_saving_only_the_url_keeps_the_token(admin_client: AdminClient, mealie) -> None:
    configure(admin_client)
    admin_client.put("/api/mealie/config", json={"base_url": "https://recipes.example:9925"})
    body = admin_client.get("/api/mealie/config").json()
    assert body["has_token"] is True
    assert body["base_url"] == "https://recipes.example:9925"


def test_configuration_is_admin_only(admin_client: AdminClient, mealie) -> None:
    with without_session(admin_client) as anon:
        assert anon.get("/api/mealie/config").status_code in (401, 403)


def test_a_recipe_picture_carries_no_credential(admin_client: AdminClient, mealie) -> None:
    """Proxied, not redirected. A 302 to Mealie would have to put the token
    somewhere the browser can see it."""
    configure(admin_client)
    response = admin_client.get("/api/mealie/image/uuid-1")
    assert response.status_code == 200
    assert response.content == b"\x89PNG-ish"
    assert TOKEN not in str(response.headers)
    assert "location" not in {key.lower() for key in response.headers}


def test_the_picture_is_cached_so_a_pi_does_not_refetch_thirty_thumbnails(
    admin_client: AdminClient, mealie,
) -> None:
    configure(admin_client)
    headers = admin_client.get("/api/mealie/image/uuid-1").headers
    assert "max-age" in headers.get("cache-control", "")


# --- what a panel can do ----------------------------------------------------

def test_a_panel_can_search(admin_client: AdminClient, mealie) -> None:
    configure(admin_client)
    body = admin_client.get("/api/mealie/recipes", params={"q": "zuppa"}).json()
    assert [item["name"] for item in body["items"]] == ["Zuppa Toscana"]
    assert mealie.searched == [("zuppa", 20)]


def test_an_empty_query_asks_for_the_library(admin_client: AdminClient, mealie) -> None:
    configure(admin_client)
    admin_client.get("/api/mealie/recipes")
    assert mealie.searched == [("", 20)]


def test_a_panel_can_open_one(admin_client: AdminClient, mealie) -> None:
    configure(admin_client)
    body = admin_client.get("/api/mealie/recipes/zuppa").json()
    assert body["steps"] == [{"title": "", "text": "Cook it."}]
    assert mealie.opened == ["zuppa"]


def test_the_limit_is_bounded_so_a_pi_cannot_be_asked_for_the_whole_library(
    admin_client: AdminClient, mealie,
) -> None:
    configure(admin_client)
    assert admin_client.get("/api/mealie/recipes", params={"limit": 500}).status_code == 422


def test_reading_recipes_needs_a_session(admin_client: AdminClient, mealie) -> None:
    configure(admin_client)
    with without_session(admin_client) as anon:
        assert anon.get("/api/mealie/recipes").status_code in (401, 403)


# --- telling the two failures apart -----------------------------------------

def test_a_house_with_no_mealie_says_the_tab_is_unavailable(
    admin_client: AdminClient, mealie,
) -> None:
    """Rather than an empty list, which on glass is indistinguishable from an
    empty recipe book."""
    body = admin_client.get("/api/mealie/status").json()
    assert body == {"available": False, "version": ""}


def test_a_configured_and_reachable_mealie_reports_its_version(
    admin_client: AdminClient, mealie,
) -> None:
    configure(admin_client)
    assert admin_client.get("/api/mealie/status").json() == {"available": True,
                                                             "version": "3.7.0"}


def test_a_configured_but_unreachable_mealie_is_not_available(
    admin_client: AdminClient, mealie,
) -> None:
    configure(admin_client)
    mealie.raises = MealieError("Could not reach Mealie: timed out")
    assert admin_client.get("/api/mealie/status").json()["available"] is False


def test_not_configured_is_a_503_and_says_so(admin_client: AdminClient, mealie) -> None:
    mealie.raises = MealieError("Mealie is not configured")
    response = admin_client.get("/api/mealie/recipes")
    assert response.status_code == 503
    assert "not configured" in response.json()["detail"]


def test_a_mealie_that_will_not_answer_is_a_502(admin_client: AdminClient, mealie) -> None:
    configure(admin_client)
    mealie.raises = MealieError("Could not reach Mealie: connection refused")
    response = admin_client.get("/api/mealie/recipes")
    assert response.status_code == 502
    assert "reach Mealie" in response.json()["detail"]


def test_a_rejected_token_reads_as_a_settings_problem(
    admin_client: AdminClient, mealie,
) -> None:
    configure(admin_client)
    mealie.raises = MealieError("Mealie rejected the API token")
    assert "token" in admin_client.get("/api/mealie/recipes").json()["detail"]


def test_a_picture_asked_at_a_width_is_shrunk_once_and_kept(
    admin_client: AdminClient, mealie, monkeypatch,
) -> None:
    """Pictures arrive at import size (1200x1800 seen) and a card draws ~400 px:
    decoding forty full-size ones held the kitchen wall's first frame 100 ms."""
    import io

    from PIL import Image

    big = io.BytesIO()
    Image.new("RGB", (1200, 1800), (200, 80, 40)).save(big, "JPEG")
    calls = []

    async def image(recipe_id):
        calls.append(recipe_id)
        return big.getvalue(), "image/jpeg"

    monkeypatch.setattr(mealie, "image", image)
    configure(admin_client)
    first = admin_client.get("/api/mealie/image/uuid-1", params={"w": 400, "v": "t1"})
    assert first.status_code == 200 and first.headers["content-type"] == "image/jpeg"
    assert max(Image.open(io.BytesIO(first.content)).size) == 512
    assert "immutable" in first.headers["cache-control"]
    again = admin_client.get("/api/mealie/image/uuid-1", params={"w": 400, "v": "t1"})
    assert again.content == first.content and calls == ["uuid-1"]
    admin_client.get("/api/mealie/image/uuid-1", params={"w": 400, "v": "t2"})
    assert calls == ["uuid-1", "uuid-1"]          # a new picture is fetched again
