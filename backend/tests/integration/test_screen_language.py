"""A language per screen (core/languages.py `screen_choice`): a screen's own
language, saved through the admin, sent with `hello`, switched live on a
running screen, and drawn on an e-ink face. Made-up screens and people."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from homeframe.api.panel_ws.hello import HelloMixin
from homeframe.core.directives import DirectiveBus
from homeframe.core.languages import screen_choice
from homeframe.core.locale import hour12, house_locale, temperature_unit
from homeframe.eink.models import EinkDisplay
from homeframe.models.appearance import Appearance
from tests.conftest import AdminClient


@pytest.mark.parametrize(
    ("house", "screen", "person", "said"),
    [
        # Nothing of its own: the house's, "auto" included (the device decides).
        ("en-US", None, None, "en-US"),
        ("auto", None, None, "auto"),
        # The screen's own wins over the house's, "auto" or not.
        ("en-US", "ar", None, "ar"),
        ("auto", "en-GB", None, "en-GB"),
        ("en-GB", "ar-u-nu-arab", None, "ar-u-nu-arab"),
        # A signed-in person's own wins on their screen, over the screen's too.
        ("en-US", "ar", "en-GB", "en-GB"),
        ("ar", None, "en-US", "en-US"),
        # A choice with no catalog any more is passed over, never sent.
        ("en-US", "xx-YY", None, "en-US"),
        ("en-US", "ar", "fr-FR", "ar"),
        ("de-DE", None, None, "en-US"),
    ],
)
def test_who_chooses_the_words(house, screen, person, said) -> None:
    assert screen_choice(house, screen, person) == said


def test_the_server_reads_the_screens_language_for_what_it_draws() -> None:
    house = Appearance(locale="en-US")
    assert house_locale(house) == "en-US"
    assert house_locale(house, screen="en-GB") == "en-GB"
    assert house_locale(house, person="ar", screen="en-GB") == "ar"
    # "auto" with nothing of the screen's is US English on the server.
    assert house_locale(Appearance(locale="auto")) == "en-US"
    # Units and the clock follow the screen's language where the house leaves them to it.
    assert temperature_unit(house, house_locale(house, screen="en-GB")) == "C"
    assert hour12(house, house_locale(house, screen="en-GB")) is False
    assert hour12(house, house_locale(house, screen="en-US")) is True


def test_a_screen_saves_its_language_and_switches_live(
    admin_client: AdminClient, app, monkeypatch
) -> None:
    admin_client.post("/api/panels", json={"id": "guest", "name": "Guest room"})
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(
        app.state.ctx.directives, "language",
        lambda panel_id, locale: sent.append((panel_id, locale)) or 0,
    )
    assert admin_client.get("/api/panels/guest").json()["locale"] is None

    saved = admin_client.patch("/api/panels/guest", json={"locale": "AR"})
    assert saved.status_code == 200, saved.text
    assert saved.json()["locale"] == "ar"
    assert sent == [("guest", "ar")]
    # The same language again changes nothing, so nothing is sent.
    admin_client.patch("/api/panels/guest", json={"locale": "ar"})
    assert sent == [("guest", "ar")]

    digits = admin_client.patch("/api/panels/guest", json={"locale": "ar-u-nu-arab"})
    assert digits.status_code == 200, digits.text
    # Back to the house's (null or ""): the screen is told the house's language.
    cleared = admin_client.patch("/api/panels/guest", json={"locale": None})
    assert cleared.json()["locale"] is None
    house = app.state.ctx.appearance.get().locale
    assert sent[-1] == ("guest", house)
    admin_client.patch("/api/panels/guest", json={"locale": "en-GB"})
    assert admin_client.patch("/api/panels/guest", json={"locale": ""}).json()["locale"] is None

    # A language with no catalog, or no tag at all, is refused and changes nothing.
    for bad in ("de-DE", "he", "ar-<b>", "x" * 40):
        refused = admin_client.patch("/api/panels/guest", json={"locale": bad})
        assert refused.status_code in (400, 422), bad
    assert admin_client.get("/api/panels/guest").json()["locale"] is None


class _Hello(HelloMixin):
    def __init__(self, ctx, panel_id=None, viewer_user=None) -> None:
        self._ctx = ctx
        self._panel_id = panel_id
        self._viewer_user = viewer_user


def _ctx(*, house="en-US", screen=None, person=None):
    panel = SimpleNamespace(locale=screen)
    account = SimpleNamespace(id="robin", locale=person, person_entity_id=None)
    return SimpleNamespace(
        appearance=SimpleNamespace(get=lambda: Appearance(locale=house)),
        panels=SimpleNamespace(get=lambda pid: panel if pid == "guest" else None),
        users=SimpleNamespace(get=lambda uid: account if uid == "robin" else None),
    )


def _said(panel_id="guest", viewer_user=None, **ctx) -> str:
    return _Hello(_ctx(**ctx), panel_id=panel_id, viewer_user=viewer_user)._appearance()["locale"]


def test_hello_carries_the_language_the_screen_says_its_words_in() -> None:
    assert _said() == "en-US"
    assert _said(screen="ar") == "ar"
    assert _said(house="auto") == "auto"
    assert _said(house="auto", screen="en-GB") == "en-GB"
    # A signed-in person's phone: their own language.
    assert _said(panel_id=None, viewer_user="robin", person="en-GB") == "en-GB"
    # Theirs wins even where a screen has its own.
    assert _said(viewer_user="robin", screen="ar", person="en-GB") == "en-GB"
    # A person who has not chosen: the screen's, then the house's.
    assert _said(viewer_user="robin", screen="ar") == "ar"


def test_the_language_directive() -> None:
    bus = DirectiveBus()
    got: list[dict] = []
    bus.subscribe("guest", got.append, kind="browser")
    bus.language("guest", "ar-u-nu-arab")
    assert got == [{"type": "language", "locale": "ar-u-nu-arab"}]


def test_an_eink_display_keeps_its_own_language() -> None:
    base = {"id": "fridge", "name": "Fridge", "protocol": "esphome", "model": "m", "width": 800,
            "height": 480}
    assert EinkDisplay(**base).locale is None
    assert EinkDisplay(**base, locale="AR-eg").locale == "ar-EG"
    assert EinkDisplay(**base, locale="").locale is None
    with pytest.raises(ValueError):
        EinkDisplay(**base, locale="de-DE")


def test_an_eink_display_saves_its_language(admin_client: AdminClient, app) -> None:
    app.state.eink.store.save(EinkDisplay(
        id="fridge", name="Fridge", protocol="esphome", model="m", width=800, height=480))
    saved = admin_client.patch("/api/eink/displays/fridge", json={"locale": "en-GB"})
    assert saved.status_code == 200, saved.text
    assert saved.json()["display"]["locale"] == "en-GB"
    cleared = admin_client.patch("/api/eink/displays/fridge", json={"locale": ""})
    assert cleared.json()["display"]["locale"] is None
    refused = admin_client.patch("/api/eink/displays/fridge", json={"locale": "de-DE"})
    assert refused.status_code == 422


async def test_an_eink_face_is_drawn_in_its_displays_language(app, monkeypatch) -> None:
    from homeframe.eink import data

    async def unreachable(*_args, **_kwargs):
        raise RuntimeError("no house in this test")

    ctx = app.state.ctx
    monkeypatch.setattr(ctx.ha, "send_command", unreachable)
    base = {"id": "fridge", "name": "Fridge", "protocol": "esphome", "model": "m",
            "width": 800, "height": 480}
    house = await data.gather(ctx, EinkDisplay(**base))
    assert house.face.locale == ctx.appearance.get().locale or house.face.locale == "en-US"
    own = await data.gather(ctx, EinkDisplay(**base, locale="ar"))
    assert own.face.locale == "ar"
    # Its words are the display's language's: the problem line is not the English one.
    assert own.face.problem != house.face.problem
