"""Pairing a screen by code, end to end (api/pairing.py).

The screen asks for a code, the admin types it, the screen is handed its key
over its waiting request: a browser as its panel cookie, an app in the body.
"""

from __future__ import annotations

import json

from fastapi import FastAPI

from homeframe.api.panels import PANEL_TOKEN_COOKIE
from homeframe.models.panel import Room
from homeframe.panels import pairing
from tests.conftest import AdminClient, without_session
from tests.doubles.boards import window_board


def _start(client, kind: str = "browser", label: str | None = "Chromium on Linux") -> dict:
    response = client.post("/api/pair/start", json={"kind": kind, "label": label})
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["code"]) == 7 and body["code"][3] == "-"
    assert body["expires_in"] == pairing.CODE_TTL_SECONDS
    return body


def _board(admin: AdminClient, board_id: str = "kitchen") -> None:
    admin.put(f"/api/dashboards/{board_id}", json=window_board(board_id))
    admin.post(f"/api/dashboards/{board_id}/publish")


def test_the_page_is_public_and_never_cached(admin_client: AdminClient) -> None:
    with without_session(admin_client) as raw:
        page = raw.get("/pair")
    assert page.status_code == 200
    assert "Enter the code on the screen" in page.text
    assert "no-store" in page.headers["cache-control"]
    with without_session(admin_client) as raw:
        assert raw.get("/pages/pair.js").status_code == 200


def test_the_pairing_page_and_the_too_old_page_are_said_in_the_houses_language(
    admin_client: AdminClient,
) -> None:
    """A screen that is not paired has no language of its own: the house's."""
    look = admin_client.get("/api/appearance").json()
    look["locale"] = "ar"
    assert admin_client.put("/api/appearance", json=look).status_code == 200
    with without_session(admin_client) as raw:
        page = raw.get("/pair")
        old = raw.get("/pages/unsupported.html")
    assert page.status_code == 200 and old.status_code == 200
    assert '<html lang="ar" dir="rtl"' in page.text
    assert "شاشة جديدة" in page.text and "new screen" not in page.text
    assert "Enter the code on the screen" not in page.text
    assert "data-words=" in page.text and "في انتظار المسؤول" in page.text
    assert '<html lang="ar" dir="rtl"' in old.text
    assert "Safari 15.4" in old.text and "هذا المتصفح قديم جدًا" in old.text
    assert "This browser is too old" not in old.text
    assert 'href="../pair"' in old.text
    assert "no-store" in old.headers["cache-control"]
    # English again: the files as they are.
    look["locale"] = "en-GB"
    assert admin_client.put("/api/appearance", json=look).status_code == 200
    with without_session(admin_client) as raw:
        assert "Enter the code on the screen" in raw.get("/pair").text
        assert "This browser is too old to show" in raw.get("/pages/unsupported.html").text


def test_a_browser_is_paired_by_its_code_and_gets_its_key_as_a_cookie(
    app: FastAPI, admin_client: AdminClient
) -> None:
    _board(admin_client)
    with without_session(admin_client) as raw:
        started = _start(raw)

    looked = admin_client.post("/api/pair/lookup", json={"code": started["code"].lower()})
    assert looked.status_code == 200, looked.text
    assert looked.json()["kind"] == "browser"
    assert looked.json()["label"] == "Chromium on Linux"
    assert "code" not in looked.json() and "secret" not in looked.json()

    claimed = admin_client.post(
        "/api/pair/claim",
        json={"code": started["code"], "id": "hall", "name": "Hall", "dashboard_id": "kitchen"},
    )
    assert claimed.status_code == 200, claimed.text
    assert claimed.json() == {
        "ok": True,
        "kind": "browser",
        "id": "hall",
        "name": "Hall",
        "new": True,
    }
    assert "token" not in claimed.text

    with without_session(admin_client) as raw:
        waited = raw.post(
            "/api/pair/wait", json={"pair_id": started["pair_id"], "secret": started["secret"]}
        )
        assert waited.status_code == 200
        assert waited.json() == {"status": "paired", "panel_id": "hall", "next": "/panel"}
        cookie = waited.cookies.get(PANEL_TOKEN_COOKIE)
        assert cookie, "the key arrives as the panel cookie"
        assert cookie not in waited.text, "and never in the body"
        assert "no-store" in waited.headers["cache-control"]
        # The cookie is the wall's key: /panel sends it to its board.
        shown = raw.get("/panel", cookies={PANEL_TOKEN_COOKIE: cookie}, follow_redirects=False)
        assert shown.status_code == 303 and shown.headers["location"] == "/dashboards/kitchen"
        # Single use: the pairing is gone.
        again = raw.post(
            "/api/pair/wait", json={"pair_id": started["pair_id"], "secret": started["secret"]}
        )
        assert again.json() == {"status": "expired"}

    assert admin_client.post("/api/pair/lookup", json={"code": started["code"]}).status_code == 404

    audit = (app.state.ctx.settings.data_dir / "audit.jsonl").read_text()
    assert '"pair.claim"' in audit and '"hall"' in audit
    assert cookie not in audit and started["secret"] not in audit


def test_an_app_gets_its_key_and_the_discovery_secret_in_its_own_wait(
    admin_client: AdminClient,
) -> None:
    with without_session(admin_client) as raw:
        started = _start(raw, kind="tablet", label="SM-T220")
    claimed = admin_client.post(
        "/api/pair/claim", json={"code": started["code"], "id": "tab", "name": "Tablet"}
    )
    assert claimed.status_code == 200, claimed.text
    with without_session(admin_client) as raw:
        body = raw.post(
            "/api/pair/wait", json={"pair_id": started["pair_id"], "secret": started["secret"]}
        ).json()
        assert body["status"] == "paired" and body["kind"] == "tablet" and body["panel_id"] == "tab"
        assert body["token"] and body["discovery_secret"]
        assert raw.get(
            "/panel", headers={"X-Panel-Token": body["token"]}, follow_redirects=False
        ).status_code in (303, 409)


def test_pairing_onto_an_existing_screen_replaces_its_key(admin_client: AdminClient) -> None:
    _board(admin_client)
    old = admin_client.post(
        "/api/panels", json={"id": "wall", "name": "Wall", "dashboard_id": "kitchen"}
    ).json()["token"]
    with without_session(admin_client) as raw:
        started = _start(raw)
    claimed = admin_client.post(
        "/api/pair/claim", json={"code": started["code"], "existing": "wall"}
    )
    assert claimed.status_code == 200, claimed.text
    assert claimed.json()["new"] is False
    with without_session(admin_client) as raw:
        cookie = raw.post(
            "/api/pair/wait", json={"pair_id": started["pair_id"], "secret": started["secret"]}
        ).cookies.get(PANEL_TOKEN_COOKIE)
        raw.cookies.clear()
        assert (
            raw.get("/panel", headers={"X-Panel-Token": old}, follow_redirects=False).status_code
            == 401
        )
        assert (
            raw.get(
                "/panel", cookies={PANEL_TOKEN_COOKIE: cookie}, follow_redirects=False
            ).status_code
            == 303
        )


def test_a_failed_claim_leaves_the_code_live(admin_client: AdminClient) -> None:
    admin_client.post("/api/panels", json={"id": "wall", "name": "Wall"})
    with without_session(admin_client) as raw:
        started = _start(raw)
    taken = admin_client.post(
        "/api/pair/claim", json={"code": started["code"], "id": "wall", "name": "Wall"}
    )
    assert taken.status_code == 409
    assert admin_client.post("/api/pair/lookup", json={"code": started["code"]}).status_code == 200
    missing = admin_client.post("/api/pair/claim", json={"code": started["code"]})
    assert missing.status_code == 422
    ok = admin_client.post(
        "/api/pair/claim", json={"code": started["code"], "id": "wall2", "name": "Wall 2"}
    )
    assert ok.status_code == 200


def test_claiming_needs_an_admin(admin_client: AdminClient) -> None:
    with without_session(admin_client) as raw:
        started = _start(raw)
        assert raw.post(
            "/api/pair/claim", json={"code": started["code"], "id": "x", "name": "X"}
        ).status_code in (401, 403)
        assert raw.post("/api/pair/lookup", json={"code": started["code"]}).status_code in (
            401,
            403,
        )


def test_wrong_codes_run_out(admin_client: AdminClient) -> None:
    for _ in range(pairing.CLAIM_FAILURES_PER_WINDOW):
        assert admin_client.post("/api/pair/lookup", json={"code": "AAA-AAA"}).status_code == 404
    limited = admin_client.post("/api/pair/lookup", json={"code": "AAA-AAA"})
    assert limited.status_code == 429
    assert int(limited.headers["retry-after"]) > 0


def test_starting_is_rate_limited_per_address(admin_client: AdminClient) -> None:
    with without_session(admin_client) as raw:
        for _ in range(pairing.STARTS_PER_WINDOW):
            _start(raw)
        assert raw.post("/api/pair/start", json={"kind": "browser"}).status_code == 429
        assert raw.post("/api/pair/start", json={"kind": "toaster"}).status_code in (422, 429)


def test_a_screen_on_the_internet_cannot_ask_for_a_code(
    admin_client: AdminClient, monkeypatch
) -> None:
    from homeframe.api import pairing as pairing_api

    monkeypatch.setattr(pairing_api, "classify_network", lambda ip, networks: "remote")
    with without_session(admin_client) as raw:
        assert raw.post("/api/pair/start", json={"kind": "browser"}).status_code == 403


def test_a_tv_is_paired_into_its_room(admin_client: AdminClient, app: FastAPI) -> None:
    app.state.ctx.panels.save_room(Room(id="den", name="Den"))
    with without_session(admin_client) as raw:
        started = _start(raw, kind="tv", label="Google TV")
    claimed = admin_client.post(
        "/api/pair/claim",
        json={"code": started["code"], "id": "den-tv", "name": "Den TV", "room_id": "den"},
    )
    assert claimed.status_code == 200, claimed.text
    with without_session(admin_client) as raw:
        body = raw.post(
            "/api/pair/wait", json={"pair_id": started["pair_id"], "secret": started["secret"]}
        ).json()
    assert body["status"] == "paired" and body["kind"] == "tv"
    assert body["tv_id"] == "den-tv" and body["room"] == "den" and body["token"]
    # Everything the ADB deploy would have handed the app, so a TV set up by its
    # code needs no ADB at all (tv/adb.py provision).
    assert {"hub_url", "ha_url", "ha_token", "discovery_secret"} <= body.keys()
    assert body["discovery_secret"]


def _offer(key: str = "K7PQ4XM2") -> tuple[dict, bytes]:
    from homeframe.panels import setupkey

    nonce = "000102030405060708090a0b0c0d0e0f"
    derived = setupkey.derive(key, nonce)
    url, src = "http://192.0.2.7:8080", "192.0.2.50"
    commit = setupkey.commitment(derived, url, src)
    return {"nonce": nonce, "url": url, "src": src, "commit": commit}, derived


def _start_image(client) -> tuple[dict, bytes]:
    offer, derived = _offer()
    response = client.post(
        "/api/pair/start", json={"kind": "agent", "label": "Mini PC", "setup": offer}
    )
    assert response.status_code == 200, response.text
    return response.json(), derived


def test_a_screen_from_an_image_is_adopted_with_its_setup_key(admin_client: AdminClient) -> None:
    """The admin types the code and the setup key; the screen is handed the
    update key with a tag only a server that saw the setup key can make."""
    import hashlib
    import hmac

    from homeframe.panels import setupkey

    with without_session(admin_client) as raw:
        started, derived = _start_image(raw)
    # Nothing to pin before the adoption, and no shown-only check any more.
    assert "update_key" not in started and "key_check" not in started
    assert started["server_name"]
    looked = admin_client.post("/api/pair/lookup", json={"code": started["code"]}).json()
    assert looked["setup_key"] is True and "key_check" not in looked
    assert looked["screen_url"] == "http://192.0.2.7:8080"
    # The test client's start does not come from 192.0.2.50: as through a relay.
    assert looked["relayed"] is True

    claim = {
        "code": started["code"], "id": "kitchen-pc", "name": "Kitchen", "confirm_address": True
    }
    missing = admin_client.post("/api/pair/claim", json=claim)
    assert missing.status_code == 400 and "setup key" in missing.json()["detail"]
    wrong = admin_client.post("/api/pair/claim", json={**claim, "setup_key": "K7PQ-4XM3"})
    assert wrong.status_code == 400
    # Typed loosely: lower case, a dash, O for 0 does not matter here.
    unconfirmed = admin_client.post(
        "/api/pair/claim", json={**claim, "setup_key": "k7pq-4xm2", "confirm_address": False}
    )
    assert unconfirmed.status_code == 409 and "another address" in unconfirmed.json()["detail"]
    ok = admin_client.post("/api/pair/claim", json={**claim, "setup_key": "k7pq-4xm2"})
    assert ok.status_code == 200, ok.text

    with without_session(admin_client) as raw:
        body = raw.post(
            "/api/pair/wait", json={"pair_id": started["pair_id"], "secret": started["secret"]}
        ).json()
    assert body["status"] == "paired"
    # The token and discovery secret only sealed under the setup key.
    assert "token" not in body and "discovery_secret" not in body
    sealed = body["sealed"]
    enc = hmac.new(derived, b"deliver-enc", hashlib.sha256).digest()
    iv, ct = bytes.fromhex(sealed["iv"]), bytes.fromhex(sealed["ct"])
    stream = b"".join(
        hmac.new(enc, iv + i.to_bytes(4, "big"), hashlib.sha256).digest() for i in range(8)
    )
    opened = json.loads(bytes(a ^ b for a, b in zip(ct, stream, strict=False)))
    assert opened["token"] and opened["discovery_secret"]
    pem = body["update_key"]
    expected = hmac.new(
        derived,
        b"pin\x00" + setupkey.raw_public_key(pem) + b"http://192.0.2.7:8080",
        hashlib.sha256,
    ).hexdigest()
    assert body["pin_tag"] == expected


def test_wrong_setup_keys_count_as_wrong_codes(admin_client: AdminClient) -> None:
    with without_session(admin_client) as raw:
        started, _ = _start_image(raw)
    claim = {"code": started["code"], "id": "s", "name": "S", "setup_key": "00000000",
             "confirm_address": True}
    answers = [admin_client.post("/api/pair/claim", json=claim).status_code for _ in range(12)]
    assert answers[0] == 400 and answers[-1] == 429


def test_a_setup_offer_must_be_well_formed(admin_client: AdminClient) -> None:
    bad = {"nonce": "zz" * 16, "commit": "00" * 32, "url": "http://192.0.2.7:8080"}
    for wrong in (bad, {**_offer()[0], "url": "http://x/;rm"}):
        assert admin_client.post(
            "/api/pair/start", json={"kind": "agent", "label": "x", "setup": wrong}
        ).status_code == 422
    response = admin_client.post(
        "/api/pair/start", json={"kind": "agent", "label": "x", "setup": bad}
    )
    assert response.status_code == 422
    browser = admin_client.post(
        "/api/pair/start", json={"kind": "browser", "setup": _offer()[0]}
    )
    assert browser.status_code == 422


def test_a_browser_is_not_given_the_update_key(admin_client: AdminClient) -> None:
    started = _start(admin_client, kind="browser")
    assert "update_key" not in started and "key_check" not in started


def test_a_tvs_secrets_go_only_to_the_device_that_started_the_pairing(
    admin_client: AdminClient, app: FastAPI
) -> None:
    """The TV's answer carries Home Assistant's token and the discovery secret: only the
    holder of the start's secret gets it, only after an admin's claim, and only once."""
    app.state.ctx.panels.save_room(Room(id="den", name="Den"))
    with without_session(admin_client) as raw:
        started = _start(raw, kind="tv", label="Google TV")
        # Somebody who saw the code on the screen (or the pair id) but not the secret
        for wrong in ("", "x" * 43, started["code"]):
            body = raw.post(
                "/api/pair/wait", json={"pair_id": started["pair_id"], "secret": wrong}
            )
            assert body.status_code in (200, 422)
            if body.status_code == 200:
                assert body.json() == {"status": "expired"}
    claimed = admin_client.post(
        "/api/pair/claim",
        json={"code": started["code"], "id": "den-tv", "name": "Den TV", "room_id": "den"},
    )
    assert claimed.status_code == 200, claimed.text
    assert "ha_token" not in claimed.json() and "token" not in claimed.json(), (
        "the admin's answer never carries the TV's secrets"
    )
    with without_session(admin_client) as raw:
        stolen = raw.post(
            "/api/pair/wait", json={"pair_id": started["pair_id"], "secret": "x" * 43}
        ).json()
        assert stolen == {"status": "expired"}
        first = raw.post(
            "/api/pair/wait", json={"pair_id": started["pair_id"], "secret": started["secret"]}
        ).json()
        again = raw.post(
            "/api/pair/wait", json={"pair_id": started["pair_id"], "secret": started["secret"]}
        ).json()
    assert first["status"] == "paired" and "ha_token" in first and first["discovery_secret"]
    assert again == {"status": "expired"}, "handed over once"


def test_a_browser_paired_as_a_frame_shows_photos(app: FastAPI, admin_client: AdminClient) -> None:
    """Any display-only browser becomes a Frame by its code: no board needed."""
    with without_session(admin_client) as raw:
        started = _start(raw)
    claimed = admin_client.post(
        "/api/pair/claim",
        json={"code": started["code"], "id": "lobby", "name": "Lobby", "frame": True},
    )
    assert claimed.status_code == 200, claimed.text
    assert claimed.json()["frame"] is True and "starter" not in claimed.json()
    assert app.state.ctx.panels.get("lobby").frame is not None
    with without_session(admin_client) as raw:
        waited = raw.post(
            "/api/pair/wait", json={"pair_id": started["pair_id"], "secret": started["secret"]}
        )
        cookie = waited.cookies.get(PANEL_TOKEN_COOKIE)
        shown = raw.get("/panel", cookies={PANEL_TOKEN_COOKIE: cookie}, follow_redirects=False)
        assert shown.status_code == 303 and shown.headers["location"] == "/dashboards/frame"


# --- found on the network, and the admin's QR code (#108) ----------------------------


def test_the_app_waiting_is_listed_with_its_code_and_a_pi_without(
    admin_client: AdminClient,
) -> None:
    """Root cause of #108: the waiting list carried Pis only, so a phone showing
    a code never reached "Found on your network"."""
    with without_session(admin_client) as raw:
        phone = raw.post(
            "/api/pair/start",
            json={"kind": "tablet", "label": "moto g play - 2024", "use": "personal",
                  "form": "phone"},
        ).json()
        pi = raw.post("/api/pair/start", json={"kind": "agent", "label": "Raspberry Pi 5"}).json()
    rows = {row["kind"]: row for row in admin_client.get("/api/pair/waiting").json()["waiting"]}
    assert rows["tablet"]["code"] == phone["code"]
    assert rows["tablet"]["label"] == "moto g play - 2024"
    assert rows["tablet"]["use"] == "personal" and rows["tablet"]["form"] == "phone"
    assert "code" not in rows["agent"]
    assert pi["code"].replace("-", "") not in str(rows["agent"]).replace("-", "")
    for row in rows.values():
        assert phone["secret"] not in str(row) and pi["secret"] not in str(row)
    # Claimed: off the list at once.
    admin_client.post(
        "/api/pair/claim", json={"code": phone["code"], "id": "phone", "name": "Phone"}
    )
    kinds = [row["kind"] for row in admin_client.get("/api/pair/waiting").json()["waiting"]]
    assert kinds == ["agent"]


def test_an_unknown_form_is_not_kept(admin_client: AdminClient) -> None:
    with without_session(admin_client) as raw:
        raw.post("/api/pair/start", json={"kind": "tablet", "label": "X", "form": "toaster"})
        raw.post("/api/pair/start", json={"kind": "browser", "label": "Y", "form": "phone"})
    for row in admin_client.get("/api/pair/waiting").json()["waiting"]:
        assert "form" not in row


def test_an_invite_is_for_admins(admin_client: AdminClient) -> None:
    with without_session(admin_client) as raw:
        assert raw.post("/api/pair/invite").status_code in (401, 403)


def test_an_app_that_scanned_the_qr_code_is_marked_with_its_invite(
    admin_client: AdminClient,
) -> None:
    made = admin_client.post("/api/pair/invite")
    assert made.status_code == 200, made.text
    invite = made.json()
    assert invite["expires_in"] == pairing.INVITE_TTL_SECONDS
    assert len(invite["token"]) >= 24 and invite["invite_id"] not in invite["token"]
    assert "no-store" in made.headers["cache-control"]
    with without_session(admin_client) as raw:
        started = raw.post(
            "/api/pair/start",
            json={"kind": "tablet", "label": "moto g play - 2024", "invite": invite["token"]},
        ).json()
        assert started["invited"] is True
        # One time: a second start with the same token is an ordinary one.
        again = raw.post(
            "/api/pair/start", json={"kind": "tablet", "label": "Other", "invite": invite["token"]}
        ).json()
        assert again["invited"] is False
        assert raw.post(
            "/api/pair/start", json={"kind": "tablet", "label": "Z", "invite": "made-up"}
        ).json()["invited"] is False
    rows = {row["label"]: row for row in admin_client.get("/api/pair/waiting").json()["waiting"]}
    assert rows["moto g play - 2024"]["invite"] == invite["invite_id"]
    assert "invite" not in rows["Other"]
    assert invite["token"] not in str(rows)


def test_an_invite_lets_an_app_start_from_outside_the_home_network(
    admin_client: AdminClient, monkeypatch
) -> None:
    from homeframe.api import pairing as pairing_api

    token = admin_client.post("/api/pair/invite").json()["token"]
    monkeypatch.setattr(pairing_api, "classify_network", lambda ip, networks: "remote")
    with without_session(admin_client) as raw:
        assert raw.post("/api/pair/start", json={"kind": "tablet"}).status_code == 403
        assert raw.post(
            "/api/pair/start", json={"kind": "tablet", "invite": "made-up"}
        ).status_code == 403
        ok = raw.post("/api/pair/start", json={"kind": "tablet", "invite": token})
        assert ok.status_code == 200 and ok.json()["invited"] is True
        # Used up.
        assert raw.post(
            "/api/pair/start", json={"kind": "tablet", "invite": token}
        ).status_code == 403


def test_invites_expire_and_are_bounded() -> None:
    now = [1000.0]
    book = pairing.PairingBook(clock=lambda: now[0])
    _, token = book.invite()
    assert book.invited(token)
    now[0] += pairing.INVITE_TTL_SECONDS + 1
    assert not book.invited(token)
    tokens = [book.invite()[1] for _ in range(pairing.MAX_INVITES + 3)]
    assert len(book._invites) == pairing.MAX_INVITES
    assert not book.invited(tokens[0]) and book.invited(tokens[-1])


def test_an_apple_tv_is_paired_without_a_home_assistant_token(
    admin_client: AdminClient, app: FastAPI
) -> None:
    """The Apple TV app (#93) pairs by the same code as an Android TV. It only
    ever reaches Home Assistant through this server, so it is handed no token,
    and the server knows what it is before its first hello (tv/platform.py)."""
    from homeframe.tv import platform as tv_platform
    from homeframe.tv import store as tv_db

    app.state.ctx.panels.save_room(Room(id="den", name="Den"))
    with without_session(admin_client) as raw:
        started = raw.post(
            "/api/pair/start", json={"kind": "tv", "label": "Apple TV", "platform": "tvos"}
        ).json()
    row = next(
        r for r in admin_client.get("/api/pair/waiting").json()["waiting"] if r["kind"] == "tv"
    )
    assert row["platform"] == "tvos" and row["kind_label"] == "The Homeframe app (Apple TV)"
    claimed = admin_client.post(
        "/api/pair/claim",
        json={"code": started["code"], "id": "den-tv", "name": "Den TV", "room_id": "den"},
    )
    assert claimed.status_code == 200, claimed.text
    with without_session(admin_client) as raw:
        body = raw.post(
            "/api/pair/wait", json={"pair_id": started["pair_id"], "secret": started["secret"]}
        ).json()
    assert body["status"] == "paired" and body["kind"] == "tv"
    assert body["tv_id"] == "den-tv" and body["room"] == "den" and body["token"]
    assert body["ha_token"] == "" and body["ha_url"] == ""
    assert body["discovery_secret"]
    assert tv_platform.is_apple(tv_db.q("select * from tvs where id = ?", "den-tv")[0])


def test_only_a_tv_can_say_it_is_an_apple_tv(admin_client: AdminClient) -> None:
    with without_session(admin_client) as raw:
        raw.post("/api/pair/start", json={"kind": "tablet", "label": "x", "platform": "tvos"})
        raw.post("/api/pair/start", json={"kind": "tv", "label": "y", "platform": "ios"})
    rows = admin_client.get("/api/pair/waiting").json()["waiting"]
    assert rows and all("platform" not in row for row in rows)
