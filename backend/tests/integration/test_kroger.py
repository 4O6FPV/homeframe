"""Send the shopping list to a Kroger cart (#136; groceries/kroger.py, api/kroger.py).

Against a fake Kroger API only (an httpx mock transport) in the shapes Kroger
documents (OAuth2 token, `/v1/locations`, `/v1/products`, `PUT /v1/cart/add`).
It has not run against Kroger's real API: no account was available.

Pinned down here: off until set up; the secret and the tokens never come back;
signing in checks its state and keeps a refresh token; a store is picked from
Kroger's list; matching offers products per item and the remembered choice
first; adding to the cart sends the chosen UPCs with the household's pickup or
delivery choice and remembers them; a refresh that Kroger refuses signs out.
"""

from __future__ import annotations

import base64
import json
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from homeframe.groceries import kroger as kroger_mod
from tests.conftest import AdminClient, without_session

CLIENT_ID = "homeframe-test-1a2b3c"
SECRET = "kroger-secret-value-xyz"  # noqa: S105 - a fake, on purpose
CALLBACK = "http://homeframe.example.test:8080/api/kroger/callback"


def product(upc: str, description: str, size: str, price: float) -> dict[str, Any]:
    return {"productId": upc, "upc": upc, "brand": "Kroger", "description": description,
            "images": [{"perspective": "front", "featured": True, "sizes": [
                {"size": "thumbnail", "url": f"https://www.kroger.com/product/images/thumbnail/front/{upc}"}]}],
            "items": [{"itemId": upc, "size": size, "price": {"regular": price, "promo": 0}}]}


CATALOG = {
    "milk": [product("0001111041700", "Kroger 2% Reduced Fat Milk", "1 gal", 3.49),
             product("0001111041600", "Kroger Whole Milk", "1 gal", 3.59)],
    "onion": [product("0000000004665", "Yellow Onion", "1 each", 0.99)],
}


class FakeKroger:
    def __init__(self) -> None:
        self.carts: list[dict[str, Any]] = []
        self.searches: list[dict[str, str]] = []
        self.refuse_refresh = False
        self.codes = {"good-code"}

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.kroger.com"
        path = request.url.path
        if path == "/v1/connect/oauth2/token":
            basic = base64.b64decode(request.headers["authorization"].split()[1]).decode()
            if basic != f"{CLIENT_ID}:{SECRET}":
                return httpx.Response(401, json={"error": "invalid_client",
                                                 "error_description": "Unauthorized"})
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            grant = form["grant_type"]
            if grant == "client_credentials":
                assert form["scope"] == "product.compact"
                return httpx.Response(200, json={"access_token": "app-token",
                                                 "expires_in": 1800, "token_type": "bearer"})
            if grant == "authorization_code":
                if form["code"] not in self.codes or form["redirect_uri"] != CALLBACK:
                    return httpx.Response(400, json={"error": "invalid_grant",
                                                     "error_description": "bad code"})
                return httpx.Response(200, json={"access_token": "user-token-1",
                                                 "refresh_token": "refresh-1",
                                                 "expires_in": 1800})
            if grant == "refresh_token":
                if self.refuse_refresh:
                    return httpx.Response(400, json={"error": "invalid_grant"})
                return httpx.Response(200, json={"access_token": "user-token-2",
                                                 "refresh_token": "refresh-2",
                                                 "expires_in": 1800})
        auth = request.headers.get("authorization", "")
        if path == "/v1/locations":
            assert auth == "Bearer app-token"
            return httpx.Response(200, json={"data": [
                {"locationId": "01400943", "chain": "KROGER", "name": "Kroger Main St",
                 "address": {"addressLine1": "1 Main St", "city": "Springfield",
                             "state": "OH", "zipCode": "45502"}}], "meta": {}})
        if path == "/v1/products":
            assert auth == "Bearer app-token"
            params = dict(request.url.params)
            self.searches.append(params)
            return httpx.Response(200, json={"data": CATALOG.get(params["filter.term"], []),
                                             "meta": {"pagination": {"total": 2}}})
        if path == "/v1/cart/add" and request.method == "PUT":
            if not auth.startswith("Bearer user-token"):
                return httpx.Response(401, json={"errors": {"reason": "Unauthorized"}})
            self.carts.append(json.loads(request.content))
            return httpx.Response(204)
        return httpx.Response(404)


@pytest.fixture
def fake(app) -> FakeKroger:
    kroger = FakeKroger()
    app.state.ctx.kroger_transport = httpx.MockTransport(kroger.handler)
    return kroger


@pytest.fixture
def shopping(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The list "Share the list" reads, without a Home Assistant."""
    from homeframe.api import groceries

    items = ["2 cups milk", "Onions", "Birthday candles"]

    async def picked(ctx, list_id, entity_id, scope):
        return "home_assistant", [{"id": "todo.shopping_list", "name": "Shopping"}], \
            "todo.shopping_list", "Shopping"

    async def open_items(ctx, target, chosen):
        return [{"text": text, "label": "", "uid": "", "raw": None} for text in items]

    monkeypatch.setattr(groceries, "_picked", picked)
    monkeypatch.setattr(groceries, "_open_items", open_items)
    return items


def _set_up(admin: AdminClient, **change: Any) -> dict[str, Any]:
    body = {"enabled": True, "client_id": CLIENT_ID, "redirect_uri": CALLBACK,
            "client_secret": SECRET, **change}
    saved = admin.put("/api/kroger", json=body)
    assert saved.status_code == 200, saved.text
    return saved.json()


def _sign_in(admin: AdminClient) -> None:
    url = admin.post("/api/kroger/sign-in").json()["url"]
    query = parse_qs(urlsplit(url).query)
    assert url.startswith("https://api.kroger.com/v1/connect/oauth2/authorize?")
    assert query["scope"] == ["cart.basic:write product.compact"]
    assert query["client_id"] == [CLIENT_ID] and query["redirect_uri"] == [CALLBACK]
    back = admin.get("/api/kroger/callback", params={"code": "good-code",
                                                     "state": query["state"][0]},
                     follow_redirects=False)
    assert back.status_code == 303
    assert back.headers["location"] == "/admin?kroger=connected#/settings/connection-kroger"


def test_off_until_set_up_and_the_secret_never_comes_back(admin_client: AdminClient,
                                                          fake: FakeKroger) -> None:
    said = admin_client.get("/api/kroger").json()
    assert said["enabled"] is False and said["connected"] is False
    refused = admin_client.post("/api/kroger/sign-in")
    assert refused.status_code == 422
    said = _set_up(admin_client)
    assert said["has_client_secret"] is True and SECRET not in json.dumps(said)
    bad = admin_client.put("/api/kroger", json={"enabled": True, "redirect_uri": "nope"})
    assert bad.status_code == 422
    with without_session(admin_client) as anon:
        assert anon.get("/api/kroger").status_code in (401, 403)


def test_signing_in_checks_its_state_and_keeps_a_refresh_token(admin_client: AdminClient,
                                                              app, fake: FakeKroger) -> None:
    _set_up(admin_client)
    forged = admin_client.get("/api/kroger/callback", params={"code": "good-code",
                                                              "state": "made-up"},
                              follow_redirects=False)
    assert "kroger=failed" in forged.headers["location"]
    assert admin_client.get("/api/kroger").json()["connected"] is False
    _sign_in(admin_client)
    said = admin_client.get("/api/kroger").json()
    assert said["connected"] is True and "refresh-1" not in json.dumps(said)
    assert app.state.ctx.secrets.get(kroger_mod.REFRESH_TOKEN) == "refresh-1"
    # The pasted-back way, for a return address that does not reach Homeframe.
    url = admin_client.post("/api/kroger/sign-in").json()["url"]
    state = parse_qs(urlsplit(url).query)["state"][0]
    pasted = admin_client.post("/api/kroger/finish", json={
        "address": f"{CALLBACK}?code=good-code&state={state}"})
    assert pasted.status_code == 200 and pasted.json()["connected"] is True
    again = admin_client.post("/api/kroger/finish", json={
        "address": f"{CALLBACK}?code=good-code&state={state}"})
    assert again.status_code == 422, "a state works once"
    out = admin_client.delete("/api/kroger/sign-in")
    assert out.json()["connected"] is False


def test_a_store_is_picked_from_krogers_list(admin_client: AdminClient, fake: FakeKroger) -> None:
    _set_up(admin_client)
    assert admin_client.get("/api/kroger/stores", params={"zip": "4550"}).status_code == 422
    found = admin_client.get("/api/kroger/stores", params={"zip": "45502"}).json()["stores"]
    assert found == [{"id": "01400943", "name": "Kroger Main St · 1 Main St, Springfield"}]
    _set_up(admin_client, client_secret=None, location_id="01400943",
            location_name=found[0]["name"])
    assert admin_client.get("/api/kroger").json()["location_id"] == "01400943"


def test_matching_then_the_cart_remembers_the_households_choices(
    admin_client: AdminClient, fake: FakeKroger, shopping: list[str]
) -> None:
    _set_up(admin_client, location_id="01400943", modality="DELIVERY")
    no_store = admin_client.post("/api/kroger/cart", json={"items": [
        {"key": "milk", "upc": "0001111041600", "description": "Kroger Whole Milk"}]})
    assert no_store.status_code == 422 and "Sign in" in no_store.text
    _sign_in(admin_client)

    matched = admin_client.post("/api/kroger/match", json={}).json()
    assert matched["name"] == "Shopping"
    rows = {row["key"]: row for row in matched["items"]}
    assert set(rows) == {"milk", "onion", "birthday candle"}
    assert [p["upc"] for p in rows["milk"]["products"]] == ["0001111041700", "0001111041600"]
    assert rows["milk"]["products"][0]["price"] == 3.49 and rows["milk"]["chosen"] == ""
    assert rows["birthday candle"]["products"] == []
    assert {s["filter.locationId"] for s in fake.searches} == {"01400943"}
    assert fake.carts == [], "matching sends nothing"

    sent = admin_client.post("/api/kroger/cart", json={"items": [
        {"key": "milk", "upc": "0001111041600", "description": "Kroger Whole Milk",
         "size": "1 gal", "quantity": 2},
        {"key": "onion", "upc": "0000000004665", "description": "Yellow Onion"}]})
    assert sent.status_code == 200 and sent.json() == {"added": 2}
    assert fake.carts == [{"items": [
        {"upc": "0001111041600", "quantity": 2, "modality": "DELIVERY"},
        {"upc": "0000000004665", "quantity": 1, "modality": "DELIVERY"}]}]

    again = {row["key"]: row for row in
             admin_client.post("/api/kroger/match", json={}).json()["items"]}
    assert again["milk"]["chosen"] == "0001111041600" and again["milk"]["remembered"]
    assert again["milk"]["products"][0]["upc"] == "0001111041600", "the remembered one first"
    assert admin_client.delete("/api/kroger/matches/milk").json() == {"ok": True}
    assert admin_client.post("/api/kroger/match", json={}).json()["items"][0]["chosen"] == ""

    bad = admin_client.post("/api/kroger/cart", json={"items": [
        {"key": "milk", "upc": "not-a-upc"}]})
    assert bad.status_code == 422


def test_a_refused_refresh_signs_out_and_says_so(admin_client: AdminClient, app,
                                                 fake: FakeKroger) -> None:
    _set_up(admin_client, location_id="01400943")
    _sign_in(admin_client)
    kroger_mod.kroger_of(app.state.ctx)._user_token = ("", 0.0)  # noqa: SLF001 - ran out
    fake.refuse_refresh = True
    sent = admin_client.post("/api/kroger/cart", json={"items": [
        {"key": "onion", "upc": "0000000004665", "description": "Yellow Onion"}]})
    assert sent.status_code == 422 and "Sign in to Kroger again" in sent.text
    assert admin_client.get("/api/kroger").json()["connected"] is False
