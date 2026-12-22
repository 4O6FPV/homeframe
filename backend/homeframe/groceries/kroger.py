"""Send the shopping list to a Kroger cart (#136), off by default.

Kroger has a public API (developer.kroger.com) any household can register an
app for, free: the household brings its own client id and secret (the project
cannot ship a shared one). Instacart is not offered: its developer platform is
for business partners only, with nothing a household can sign up for
(docs/help/grocery-cart.md says so).

What happens:

1. The admin saves the client id and secret, signs in to their Kroger account
   once (OAuth's authorization code flow, scope `cart.basic:write
   product.compact`), and picks their store from Kroger's list near a ZIP code
   (prices and what is in stock are per store).
2. "Match" reads what is still to buy on a list (the same list "Share the
   list" reads) and, for each item, offers Kroger's products for its words at
   that store (`GET /v1/products`), with the product the household chose for
   it before first. Nothing is sent yet.
3. The household confirms or changes each match (or skips the item); what it
   chose is remembered by the item's key (groceries/aisles.item_key: "2 cups
   flour" and "flour" are one thing), and the products go into the cart
   (`PUT /v1/cart/add`, pickup or delivery as chosen). Checking out happens in
   Kroger's own app or site: Homeframe never orders or pays.

What is kept: the client id, store and choices in the config record; the
client secret and the refresh token in the encrypted secret store, never
returned; access tokens only in memory. Disconnecting forgets the token.

Proven against recorded-shape fakes only (tests/integration/test_kroger.py):
it has not run against Kroger's real API.
"""

from __future__ import annotations

import base64
import secrets
import time
from typing import Any, Literal
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
from pydantic import BaseModel, Field, field_validator

from homeframe.core.errors import Invalid
from homeframe.core.logging import get_logger
from homeframe.ha.config import CONFIG_COLLECTION, HA_SCHEMA_VERSION
from homeframe.storage.json_store import RecordNotFound

log = get_logger(__name__)

API = "https://api.kroger.com"
RECORD_ID = "kroger"
CLIENT_SECRET = "groceries.kroger_client_secret"  # noqa: S105 - key name, not a credential
REFRESH_TOKEN = "groceries.kroger_refresh_token"  # noqa: S105 - key name, not a credential
SCOPES = "cart.basic:write product.compact"
STATE_TTL = 10 * 60
CANDIDATES = 5
MATCHES_MAX = 2000
CART_MAX = 100
#: Items matched at once: one product search each.
MATCH_MAX = 60
UPC_PATTERN = r"^[0-9]{8,14}$"


class KrogerSettings(BaseModel):
    enabled: bool = False
    client_id: str = Field(default="", max_length=200, pattern=r"^[A-Za-z0-9._-]*$")
    #: Where Kroger sends the sign-in back: Homeframe's own callback, as
    #: registered in the household's Kroger app.
    redirect_uri: str = Field(default="", max_length=500)
    location_id: str = Field(default="", max_length=20, pattern=r"^[0-9A-Za-z]*$")
    location_name: str = Field(default="", max_length=200)
    modality: Literal["PICKUP", "DELIVERY"] = "PICKUP"

    @field_validator("redirect_uri")
    @classmethod
    def _redirect(cls, value: str) -> str:
        value = value.strip()
        if value and (not value.startswith(("http://", "https://"))
                      or any(ch.isspace() for ch in value)):
            raise ValueError("The return address starts with http:// or https://")
        return value


class KrogerError(Exception):
    """Kroger said no, or did not answer; `status` is its HTTP status (0: none)."""

    def __init__(self, message: str, status: int = 0) -> None:
        super().__init__(message)
        self.status = status


class Kroger:
    def __init__(self, ctx: Any) -> None:
        self._ctx = ctx
        self._config = ctx.store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION)
        self._col = ctx.store.collection("kroger", revisions=False)
        self._secrets = ctx.secrets
        self._app_token: tuple[str, float] = ("", 0.0)
        self._user_token: tuple[str, float] = ("", 0.0)

    # --- settings -------------------------------------------------------------

    def settings(self) -> KrogerSettings:
        try:
            record = self._config.get(RECORD_ID)
        except RecordNotFound:
            return KrogerSettings()
        try:
            return KrogerSettings.model_validate(
                {k: v for k, v in record.items() if k in KrogerSettings.model_fields})
        except ValueError:
            return KrogerSettings()

    def save(self, settings: KrogerSettings, client_secret: str | None) -> KrogerSettings:
        before = self.settings()
        if client_secret is not None:
            if client_secret:
                self._secrets.set(CLIENT_SECRET, client_secret)
            elif self._secrets.has(CLIENT_SECRET):
                self._secrets.delete(CLIENT_SECRET)
        if client_secret is not None or settings.client_id != before.client_id:
            self.disconnect()  # another app: the old sign-in is not its
            self._app_token = ("", 0.0)
        self._config.put(RECORD_ID, settings.model_dump())
        return settings

    def public(self) -> dict[str, Any]:
        return {**self.settings().model_dump(),
                "has_client_secret": self._secrets.has(CLIENT_SECRET),
                "connected": self._secrets.has(REFRESH_TOKEN)}

    def disconnect(self) -> None:
        if self._secrets.has(REFRESH_TOKEN):
            self._secrets.delete(REFRESH_TOKEN)
        self._user_token = ("", 0.0)

    def _get(self, key: str) -> dict[str, Any]:
        try:
            record = self._col.get(key)
        except RecordNotFound:
            return {}
        return record if isinstance(record, dict) else {}

    # --- talking to Kroger ----------------------------------------------------

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=API, timeout=20.0, follow_redirects=False,
                                 trust_env=False,
                                 transport=getattr(self._ctx, "kroger_transport", None),
                                 headers={"User-Agent": "Homeframe groceries",
                                          "Accept": "application/json"})

    def _basic(self) -> str:
        settings = self.settings()
        secret = self._secrets.get(CLIENT_SECRET) or ""
        if not (settings.enabled and settings.client_id and secret):
            raise Invalid("Turn on Kroger and save its client ID and secret first.")
        pair = f"{settings.client_id}:{secret}".encode()
        return "Basic " + base64.b64encode(pair).decode()

    async def _token(self, form: dict[str, str]) -> dict[str, Any]:
        async with self._client() as client:
            try:
                got = await client.post("/v1/connect/oauth2/token", data=form,
                                        headers={"Authorization": self._basic()})
            except httpx.HTTPError as exc:
                raise KrogerError(f"Kroger did not answer ({type(exc).__name__}).") from None
        if got.status_code != 200:
            raise KrogerError(_said(got) or f"Kroger answered {got.status_code}.",
                              got.status_code)
        body = got.json()
        if not isinstance(body, dict) or not body.get("access_token"):
            raise KrogerError("Kroger gave no token.")
        return body

    async def _call(self, method: str, path: str, token: str, **kwargs: Any) -> httpx.Response:
        async with self._client() as client:
            try:
                got = await client.request(method, path,
                                           headers={"Authorization": f"Bearer {token}"},
                                           **kwargs)
            except httpx.HTTPError as exc:
                raise KrogerError(f"Kroger did not answer ({type(exc).__name__}).") from None
        if got.status_code >= 400:
            raise KrogerError(_said(got) or f"Kroger answered {got.status_code}.",
                              got.status_code)
        return got

    async def app_token(self) -> str:
        """For product and store search: the app's own token (client credentials)."""
        token, until = self._app_token
        if token and until > time.time() + 30:
            return token
        body = await self._token({"grant_type": "client_credentials",
                                  "scope": "product.compact"})
        self._app_token = (str(body["access_token"]),
                           time.time() + float(body.get("expires_in") or 1800))
        return self._app_token[0]

    async def user_token(self) -> str:
        """For the cart: the household's own sign-in, renewed from its refresh token."""
        token, until = self._user_token
        if token and until > time.time() + 30:
            return token
        refresh = self._secrets.get(REFRESH_TOKEN) or ""
        if not refresh:
            raise Invalid("Sign in to your Kroger account first.")
        try:
            body = await self._token({"grant_type": "refresh_token",
                                      "refresh_token": refresh})
        except KrogerError as exc:
            if exc.status in (400, 401):
                self.disconnect()
                raise Invalid("Kroger signed Homeframe out. Sign in to Kroger again.") from None
            raise
        self._keep(body)
        return self._user_token[0]

    def _keep(self, body: dict[str, Any]) -> None:
        if body.get("refresh_token"):
            self._secrets.set(REFRESH_TOKEN, str(body["refresh_token"]))
        self._user_token = (str(body["access_token"]),
                            time.time() + float(body.get("expires_in") or 1800))

    # --- signing in -------------------------------------------------------------

    def sign_in_link(self) -> str:
        settings = self.settings()
        self._basic()
        if not settings.redirect_uri:
            raise Invalid("Save the return address first.")
        state = secrets.token_urlsafe(24)
        now = time.time()
        states = {s: at for s, at in (self._get("oauth").get("states") or {}).items()
                  if float(at) > now - STATE_TTL}
        states[state] = now
        self._col.put("oauth", {"states": dict(sorted(states.items(), key=lambda kv: kv[1])[-20:])})
        query = urlencode({"scope": SCOPES, "response_type": "code",
                           "client_id": settings.client_id,
                           "redirect_uri": settings.redirect_uri, "state": state})
        return f"{API}/v1/connect/oauth2/authorize?{query}"

    async def finish(self, code: str, state: str) -> None:
        states = dict(self._get("oauth").get("states") or {})
        at = states.pop(state, None) if state else None
        self._col.put("oauth", {"states": states})
        if at is None or float(at) <= time.time() - STATE_TTL:
            raise Invalid("That sign-in is too old or not from here. Start it again.")
        if not code or len(code) > 2000:
            raise Invalid("Kroger didn't send a sign-in code back.")
        try:
            body = await self._token({"grant_type": "authorization_code", "code": code,
                                      "redirect_uri": self.settings().redirect_uri})
        except KrogerError as exc:
            raise Invalid(f"Kroger refused the sign-in: {exc}") from None
        if not body.get("refresh_token"):
            raise Invalid("Kroger signed in without a refresh token. Try again.")
        self._keep(body)
        log.info("kroger_connected")

    async def finish_from(self, address: str) -> None:
        """The address the browser landed on, pasted back: its code and state."""
        query = parse_qs(urlsplit(address.strip()).query)
        if query.get("error"):
            raise Invalid("Kroger said the sign-in was not allowed.")
        await self.finish((query.get("code") or [""])[0], (query.get("state") or [""])[0])

    # --- stores and products ----------------------------------------------------

    async def stores(self, zip_code: str) -> list[dict[str, str]]:
        if not zip_code.isdigit() or len(zip_code) != 5:
            raise Invalid("A ZIP code is five digits.")
        got = await self._call("GET", "/v1/locations", await self.app_token(),
                               params={"filter.zipCode.near": zip_code, "filter.limit": 10})
        out = []
        for store in (got.json() or {}).get("data") or []:
            if not isinstance(store, dict) or not store.get("locationId"):
                continue
            where = store.get("address") or {}
            line = ", ".join(str(p) for p in (where.get("addressLine1"), where.get("city"))
                             if p)
            out.append({"id": str(store["locationId"]),
                        "name": " · ".join(p for p in (str(store.get("name") or ""), line) if p)})
        return out

    async def products(self, words: str) -> list[dict[str, Any]]:
        settings = self.settings()
        if not settings.location_id:
            raise Invalid("Choose your Kroger store first.")
        got = await self._call("GET", "/v1/products", await self.app_token(), params={
            "filter.term": words[:100], "filter.locationId": settings.location_id,
            "filter.limit": CANDIDATES})
        return [p for p in (_product(raw) for raw in (got.json() or {}).get("data") or [])
                if p is not None]

    def matches(self) -> dict[str, dict[str, Any]]:
        return dict(self._get("matches").get("matches") or {})

    async def match(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Each item with Kroger's products for it, the remembered one first."""
        from homeframe.groceries.aisles import item_key

        chosen = self.matches()
        out: list[dict[str, Any]] = []
        for item in items[:MATCH_MAX]:
            text = str(item.get("text") or "").strip()
            if not text:
                continue
            key = item_key(text) or text.casefold()
            found = await self.products(key)
            remembered = chosen.get(key)
            if remembered:
                found = [remembered, *[p for p in found if p["upc"] != remembered["upc"]]]
            out.append({"text": text, "key": key, "products": found[:CANDIDATES + 1],
                        "chosen": remembered["upc"] if remembered else "",
                        "remembered": bool(remembered)})
        return out

    async def add_to_cart(self, picks: list[dict[str, Any]]) -> int:
        """Remember each pick for its item, then put them in the cart; how many."""
        settings = self.settings()
        if not picks:
            raise Invalid("Choose at least one product.")
        token = await self.user_token()
        chosen = self.matches()
        for pick in picks:
            chosen[pick["key"]] = {"upc": pick["upc"], "description": pick["description"],
                                   "size": pick.get("size", ""), "at": time.time()}
        if len(chosen) > MATCHES_MAX:
            chosen = dict(sorted(chosen.items(), key=lambda kv: kv[1].get("at", 0))[-MATCHES_MAX:])
        self._col.put("matches", {"matches": chosen})
        await self._call("PUT", "/v1/cart/add", token, json={"items": [
            {"upc": p["upc"], "quantity": p["quantity"], "modality": settings.modality}
            for p in picks]})
        log.info("kroger_cart_added", count=len(picks))
        return len(picks)

    def forget(self, key: str) -> bool:
        chosen = self.matches()
        if chosen.pop(key, None) is None:
            return False
        self._col.put("matches", {"matches": chosen})
        return True


def _said(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return ""
    if not isinstance(body, dict):
        return ""
    words = body.get("error_description") or body.get("reason") or body.get("message") or ""
    if not words and isinstance(body.get("errors"), dict):
        words = body["errors"].get("reason") or ""
    return str(words)[:200]


def _product(raw: Any) -> dict[str, Any] | None:
    import re

    if not isinstance(raw, dict):
        return None
    upc = str(raw.get("upc") or raw.get("productId") or "")
    if not re.fullmatch(UPC_PATTERN, upc):
        return None
    item = next((i for i in raw.get("items") or [] if isinstance(i, dict)), {})
    price = item.get("price") or {}
    image = ""
    for picture in raw.get("images") or []:
        if isinstance(picture, dict) and picture.get("featured", picture.get("perspective")
                                                     == "front"):
            image = next((str(s.get("url") or "") for s in picture.get("sizes") or []
                          if isinstance(s, dict) and s.get("size") == "thumbnail"), "")
            break
    return {
        "upc": upc,
        "description": str(raw.get("description") or "")[:200],
        "brand": str(raw.get("brand") or "")[:100],
        "size": str(item.get("size") or "")[:60],
        "price": price.get("promo") or price.get("regular") or None,
        "image": image if image.startswith("https://") else "",
    }


def kroger_of(ctx: Any) -> Kroger:
    held = getattr(ctx, "_kroger", None)
    if held is None:
        held = Kroger(ctx)
        ctx._kroger = held  # noqa: SLF001
    return held
