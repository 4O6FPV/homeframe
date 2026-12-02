"""Calendars by signing in to Google or Microsoft 365 (standalone/accounts.py). No network.

The answers are in the shape the providers document (fixtures/standalone/
*_calendar_answers.json); nothing was recorded from a real account. Every
request goes through the calendar SSRF guard, so the tests resolve names here.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs
from zoneinfo import ZoneInfo

import httpx
import pytest

from homeframe.standalone import accounts, ics
from homeframe.standalone.hub import LocalSources
from homeframe.standalone.model import CalendarAccount, CalendarSource
from homeframe.standalone.store import StandaloneStore
from homeframe.storage.json_store import JsonStore
from homeframe.storage.secrets import SecretStore

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "standalone"
GOOGLE = json.loads((FIXTURES / "google_calendar_answers.json").read_text())
MICROSOFT = json.loads((FIXTURES / "microsoft_calendar_answers.json").read_text())
NY = ZoneInfo("America/New_York")
PUBLIC = "93.184.215.14"
HOSTS = {
    "oauth2.googleapis.com": [PUBLIC],
    "www.googleapis.com": [PUBLIC],
    "login.microsoftonline.com": [PUBLIC],
    "graph.microsoft.com": [PUBLIC],
    "evil.example.test": ["169.254.169.254"],
    "other.example.test": ["93.184.215.15"],
}


@pytest.fixture(autouse=True)
def _no_dns(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    asked: list[str] = []

    async def resolve(host: str, port: int) -> list[str]:
        asked.append(host)
        if host not in HOSTS:
            raise OSError("no such name")
        return list(HOSTS[host])

    monkeypatch.setattr(ics, "_resolve", resolve)
    return asked


def _form(request: httpx.Request) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(request.content.decode()).items()}


class Answers:
    def __init__(self, routes: list[tuple[str, Any]]) -> None:
        self.routes = routes
        self.seen: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        target = f"{request.headers['host']}{request.url.path}?{request.url.query.decode()}"
        for needle, answer in self.routes:
            if needle in target:
                if callable(answer):
                    return answer(request)
                return answer if isinstance(answer, httpx.Response) else httpx.Response(
                    200, json=answer)
        return httpx.Response(404, json={"error": "not_found"})

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)


# --- signing in ------------------------------------------------------------------------------


async def test_google_device_sign_in_asks_read_only_and_goes_to_the_checked_address() -> None:
    answers = Answers([("/device/code", GOOGLE["device_code"])])
    code = await accounts.start_device("google", "123-abc.apps.googleusercontent.com",
                                       transport=answers.transport)
    assert (code.user_code, code.verification_url) == ("GQVQ-JKEC", "https://www.google.com/device")
    assert code.interval == 5
    sent = answers.seen[0]
    assert _form(sent)["scope"] == "https://www.googleapis.com/auth/calendar.readonly"
    # Pinned to the checked address, under the service's own name.
    assert sent.url.host == PUBLIC and sent.headers["host"] == "oauth2.googleapis.com"


async def test_microsoft_device_sign_in_uses_the_tenant_and_read_scope() -> None:
    answers = Answers([("/consumers/oauth2/v2.0/devicecode", MICROSOFT["device_code"])])
    code = await accounts.start_device("microsoft", "00000000-aaaa-bbbb-cccc-000000000000",
                                       tenant="consumers", transport=answers.transport)
    assert code.verification_url == "https://microsoft.com/devicelogin"
    scope = _form(answers.seen[0])["scope"]
    assert "Calendars.Read" in scope and "offline_access" in scope
    assert "ReadWrite" not in scope
    with pytest.raises(accounts.AccountError):
        await accounts.start_device("microsoft", "00000000-aaaa", tenant="../x",
                                    transport=answers.transport)


async def test_google_refusing_the_scope_offers_the_other_way() -> None:
    answers = Answers([("/device/code", httpx.Response(400, json={"error": "invalid_scope"}))])
    with pytest.raises(accounts.AccountError) as caught:
        await accounts.start_device("google", "123-abc.apps.googleusercontent.com",
                                    transport=answers.transport)
    assert caught.value.code == "scope_refused"


@pytest.mark.parametrize(
    ("answer", "code"),
    [
        (httpx.Response(428, json=GOOGLE["pending"]), "pending"),
        (httpx.Response(403, json=GOOGLE["slow_down"]), "slow_down"),
        (httpx.Response(403, json=GOOGLE["denied"]), "denied"),
        (httpx.Response(400, json=MICROSOFT["expired"]), "expired"),
        (httpx.Response(400, json=MICROSOFT["declined"]), "denied"),
    ],
)
async def test_polling_says_what_the_person_has_done(answer: httpx.Response, code: str) -> None:
    answers = Answers([("/token", answer)])
    with pytest.raises(accounts.AccountError) as caught:
        await accounts.poll_device("google", "123-abc.apps.googleusercontent.com", "dc",
                                   client_secret="s", transport=answers.transport)
    assert caught.value.code == code


async def test_a_finished_google_sign_in_gives_lasting_access() -> None:
    answers = Answers([("/token", GOOGLE["token"])])
    tokens = await accounts.poll_device("google", "123-abc.apps.googleusercontent.com", "dc",
                                        client_secret="the-secret", transport=answers.transport)
    assert tokens.refresh_token == "1//example-refresh-token"
    form = _form(answers.seen[0])
    assert form["grant_type"] == accounts.DEVICE_GRANT
    assert form["client_secret"] == "the-secret" and form["device_code"] == "dc"


async def test_a_secret_never_follows_a_redirect_to_another_host() -> None:
    answers = Answers([
        ("/token", httpx.Response(307, headers={"location": "https://other.example.test/t"})),
    ])
    with pytest.raises(ics.FeedError) as caught:
        await accounts.poll_device("google", "123-abc.apps.googleusercontent.com", "dc",
                                   client_secret="s", transport=answers.transport)
    assert caught.value.code == "redirected"
    assert len(answers.seen) == 1


async def test_the_paste_way_uses_pkce_and_reads_the_pasted_address() -> None:
    link, verifier, state = accounts.paste_start("123-abc.apps.googleusercontent.com")
    query = parse_qs(httpx.URL(link).query.decode())
    assert query["code_challenge_method"] == ["S256"]
    assert query["scope"] == [accounts.GOOGLE_SCOPE]
    assert query["redirect_uri"] == [accounts.PASTE_REDIRECT]
    pasted = f"{accounts.PASTE_REDIRECT}?state={state}&code=4/abc&scope=x"
    assert accounts.code_from_pasted(pasted, state) == "4/abc"
    with pytest.raises(accounts.AccountError):
        accounts.code_from_pasted(f"{accounts.PASTE_REDIRECT}?state=other&code=1", state)
    answers = Answers([("/token", GOOGLE["token"])])
    tokens = await accounts.paste_finish("123-abc.apps.googleusercontent.com", "s", "4/abc",
                                         verifier, transport=answers.transport)
    assert tokens.access_token == "ya29.example-access-token"
    assert _form(answers.seen[0])["code_verifier"] == verifier


# --- reading ----------------------------------------------------------------------------------


async def test_google_calendars_and_events_read_in_home_assistant_shape() -> None:
    answers = Answers([
        ("/users/me/calendarList", GOOGLE["calendar_list"]),
        ("pageToken=page2", GOOGLE["events_page2"]),
        ("/events", GOOGLE["events"]),
    ])
    found = await accounts.list_calendars("google", "tok", transport=answers.transport)
    assert [c["name"] for c in found] == ["someone@example.com", "Family",
                                          "Holidays in United States"]
    assert accounts.account_label(found, "google") == "someone@example.com"
    assert answers.seen[0].headers["authorization"] == "Bearer tok"
    events = await accounts.fetch_events(
        "google", "tok", "family0example@group.calendar.google.com",
        datetime(2026, 12, 1, tzinfo=UTC), datetime(2026, 12, 31, tzinfo=UTC), NY,
        transport=answers.transport,
    )
    assert [e["summary"] for e in events] == ["Swim practice", "Grandma visits", "Book club"]
    grandma = events[1]
    assert (grandma["start"], grandma["end"]) == ("2026-12-05", "2026-12-07")
    assert events[0]["start"] == "2026-12-03T17:30:00-05:00"
    assert events[0]["location"] == "Community pool"
    # The calendar id is quoted whole into the path; single events, in order.
    events_request = answers.seen[1]
    assert "family0example%40group.calendar.google.com" in str(events_request.url)
    assert events_request.url.params["singleEvents"] == "true"


async def test_microsoft_calendars_and_events_read_in_home_assistant_shape() -> None:
    answers = Answers([
        ("/me/calendars?", MICROSOFT["calendars"]),
        ("skiptoken=page2", MICROSOFT["calendar_view_page2"]),
        ("/calendarView", MICROSOFT["calendar_view"]),
    ])
    found = await accounts.list_calendars("microsoft", "tok", transport=answers.transport)
    assert [(c["name"], c["colour"]) for c in found] == [("Calendar", ""), ("Kids", "#87d28e")]
    events = await accounts.fetch_events(
        "microsoft", "tok", "AAMkAGI2TGuLBBB=",
        datetime(2026, 12, 1, tzinfo=UTC), datetime(2026, 12, 31, tzinfo=UTC), NY,
        transport=answers.transport,
    )
    assert [e["summary"] for e in events] == ["Parent-teacher meeting", "Soccer", "Winter break"]
    assert events[0]["start"] == "2026-12-03T11:00:00-05:00"  # UTC asked for, shown in NY
    assert (events[2]["start"], events[2]["end"]) == ("2026-12-21", "2026-12-23")
    view = next(r for r in answers.seen if "/calendarView" in r.url.path)
    assert view.headers["prefer"] == 'outlook.timezone="UTC"'


async def test_a_next_page_off_the_api_is_not_followed() -> None:
    page = dict(MICROSOFT["calendars"])
    page["@odata.nextLink"] = "https://evil.example.test/steal"
    answers = Answers([("/me/calendars", page)])
    await accounts.list_calendars("microsoft", "tok", transport=answers.transport)
    assert len(answers.seen) == 1


async def test_revoke_is_google_only() -> None:
    answers = Answers([("/revoke", httpx.Response(200))])
    assert await accounts.revoke("google", "rt", transport=answers.transport)
    assert _form(answers.seen[0]) == {"token": "rt"}
    assert not await accounts.revoke("microsoft", "rt", transport=answers.transport)
    assert len(answers.seen) == 1


# --- the hub: tokens renewed, events served as calendar.homeframe_* --------------------------


def _hub(tmp_path: Path, answers: Answers) -> LocalSources:
    store = StandaloneStore(
        JsonStore(tmp_path / "store").collection("config"),
        SecretStore(tmp_path / "secrets.enc", tmp_path / "secret.key"),
    )

    def setup(config) -> None:  # noqa: ANN001
        config.accounts.append(CalendarAccount(
            id="microsoft_account", provider="microsoft", label="Microsoft 365",
            client_id="00000000-aaaa-bbbb-cccc-000000000000"))
        config.calendars.append(CalendarSource(
            id="kids", name="Kids", kind="microsoft", account="microsoft_account",
            remote_id="AAMkAGI2TGuLBBB="))

    store.update(setup)
    store.set_account_secret("microsoft_account", "refresh_token", "M.C5_example-refresh-token")
    return LocalSources(store, transport=answers.transport)


async def test_the_hub_renews_the_token_keeps_the_new_one_and_serves_events(
    tmp_path: Path,
) -> None:
    answers = Answers([
        ("/oauth2/v2.0/token", MICROSOFT["refreshed"]),
        ("skiptoken=page2", MICROSOFT["calendar_view_page2"]),
        ("/calendarView", MICROSOFT["calendar_view"]),
    ])
    local = _hub(tmp_path, answers)
    local.rebuild_states()
    events = await local.events(
        "calendar.homeframe_kids",
        datetime(2026, 12, 3, tzinfo=UTC), datetime(2026, 12, 6, tzinfo=UTC),
    )
    assert [e["summary"] for e in events] == ["Parent-teacher meeting", "Soccer"]
    # Microsoft's new refresh token replaces the old one.
    assert local.store.account_secret("microsoft_account", "refresh_token") == (
        "M.C5_example-refresh-token-2")
    refresh = _form(answers.seen[0])
    assert refresh["grant_type"] == "refresh_token" and "client_secret" not in refresh
    # Read once for a wide window: a second page of dates asks nothing new.
    before = len(answers.seen)
    await local.events("calendar.homeframe_kids",
                       datetime(2026, 12, 20, tzinfo=UTC), datetime(2026, 12, 24, tzinfo=UTC))
    assert len(answers.seen) == before


async def test_an_ended_sign_in_is_said_and_keeps_nothing_stale(tmp_path: Path) -> None:
    answers = Answers([
        ("/oauth2/v2.0/token", httpx.Response(400, json={"error": "invalid_grant"})),
    ])
    local = _hub(tmp_path, answers)
    local.rebuild_states()
    events = await local.events(
        "calendar.homeframe_kids",
        datetime(2026, 12, 3, tzinfo=UTC), datetime(2026, 12, 6, tzinfo=UTC),
    )
    assert events == []
    assert local.feed_status("kids")["code"] == "signed_out"
    assert local.account_errors["microsoft_account"] == "signed_out"
