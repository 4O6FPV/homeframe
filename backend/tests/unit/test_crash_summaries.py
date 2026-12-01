"""The optional crash-summary hook (system/crashes.py): nothing without a
DSN and the owner's yes; what leaves is a redacted summary with no device id
or name; at most a few an hour.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from homeframe.storage.json_store import JsonStore
from homeframe.system import crashes


@pytest.fixture
def ctx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    monkeypatch.delenv("HOMEFRAME_CRASH_REPORT_DSN", raising=False)
    monkeypatch.setattr("homeframe.system.report.house_words", lambda _ctx: ["Den TV"])
    crashes._sent.clear()  # noqa: SLF001
    crashes._said.clear()  # noqa: SLF001
    return SimpleNamespace(
        store=JsonStore(tmp_path / "store"),
        settings=SimpleNamespace(data_dir=tmp_path),
        audit=SimpleNamespace(record=lambda **kw: None),
    )


ENTRY = {
    "kind": "tv",
    "device": "den",
    "name": "Den TV",
    "app_version": "0.4.0",
    "detail": "java.lang.NullPointerException at Den TV 10.0.0.7\n  at app.homeframe.tv.Main",
}


@pytest.mark.parametrize(
    "dsn", ["", "http://k@h/1", "https://h/1", "https://k@h/notanumber", "nonsense"]
)
def test_a_dsn_must_be_one(monkeypatch: pytest.MonkeyPatch, dsn: str) -> None:
    monkeypatch.setenv("HOMEFRAME_CRASH_REPORT_DSN", dsn)
    assert crashes.dsn() is None


def test_nothing_is_sent_without_a_dsn_and_a_yes(ctx, monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[httpx.Request] = []
    transport = httpx.MockTransport(lambda r: sent.append(r) or httpx.Response(200))
    assert asyncio.run(crashes.send_summary(ctx, ENTRY, transport=transport)) is False
    monkeypatch.setenv("HOMEFRAME_CRASH_REPORT_DSN", "https://pubkey@sentry.example/42")
    assert (
        asyncio.run(crashes.send_summary(ctx, ENTRY, transport=transport)) is False
    )  # not switched on
    crashes.save_settings(ctx, crashes.ReportSettings(send_crash_summaries=True))
    assert asyncio.run(crashes.send_summary(ctx, ENTRY, transport=transport)) is True
    (request,) = sent
    assert str(request.url) == "https://sentry.example/api/42/envelope/"
    assert "sentry_key=pubkey" in request.headers["x-sentry-auth"]
    body = request.content.decode()
    for leaked in ("Den TV", "10.0.0.7", '"den"'):
        assert leaked not in body
    event = json.loads(body.splitlines()[2])
    assert event["tags"]["device_kind"] == "tv"
    assert "NullPointerException" in event["extra"]["trace"]


def test_at_most_a_few_an_hour(ctx, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOMEFRAME_CRASH_REPORT_DSN", "https://pubkey@sentry.example/42")
    crashes.save_settings(ctx, crashes.ReportSettings(send_crash_summaries=True))
    transport = httpx.MockTransport(lambda r: httpx.Response(200))
    results = [
        asyncio.run(crashes.send_summary(ctx, ENTRY, transport=transport)) for _ in range(15)
    ]
    assert results.count(True) == crashes.SEND_PER_HOUR


def test_crashes_are_kept_newest_first(ctx) -> None:
    crashes.note(ctx, kind="tv", device_id="den", name="Den TV", detail="one")
    crashes.note(ctx, kind="tablet", device_id="hall", name="Hall", detail="two")
    assert [c["detail"] for c in crashes.recent(ctx)] == ["two", "one"]


def test_a_count_going_up_is_a_crash_and_the_first_is_a_baseline(ctx) -> None:
    assert crashes.counted(ctx, "hall", 4) is False
    assert crashes.counted(ctx, "hall", 4) is False
    assert crashes.counted(ctx, "hall", 5) is True
    assert crashes.counted(ctx, "hall", 0) is False  # reinstalled
    assert crashes.counted(ctx, "hall", 1) is True
    assert crashes.counted(ctx, "hall", None) is False


def test_a_crash_loop_is_kept_but_said_a_few_times_an_hour(ctx) -> None:
    said: list[dict] = []
    ctx.audit = SimpleNamespace(record=lambda **kw: said.append(kw))
    for n in range(12):
        crashes.note(ctx, kind="tablet", device_id="hall", name="Hall", detail=str(n))
    assert len(crashes.recent(ctx, 50)) == 12
    assert len(said) == crashes.SAY_PER_DEVICE_HOUR
