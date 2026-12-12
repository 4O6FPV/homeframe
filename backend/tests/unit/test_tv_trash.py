"""Trash day on the TVs (#136, tv/trash.py): the line, opt-in per TV, and a new
config only when the line changes."""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest

from homeframe.features import gates
from homeframe.standalone.model import TrashDay
from homeframe.tv import tv_api
from homeframe.tv.trash import TvTrash


class Clock:
    def __init__(self, at: datetime) -> None:
        self.at = at

    def __call__(self) -> datetime:
        return self.at


def rig(monkeypatch, at: datetime, day: TrashDay):
    monkeypatch.setattr(gates, "feature_on", lambda ctx, feature: True)
    ctx = SimpleNamespace(local=SimpleNamespace(config=lambda: SimpleNamespace(trash=day)))
    pushed: list[int] = []

    async def push_all() -> None:
        pushed.append(1)

    clock = Clock(at)
    return TvTrash(ctx, push_all, clock=clock), clock, pushed


@pytest.mark.asyncio
async def test_the_tvs_are_told_when_the_line_changes_and_only_then(monkeypatch) -> None:
    # Tuesday pickups; 14 December 2026 is a Monday.
    trash, clock, pushed = rig(monkeypatch, datetime(2026, 12, 14, 12, 0), TrashDay(weekday=1))
    await trash.tick()  # the baseline
    await trash.tick()
    assert pushed == []
    clock.at = datetime(2026, 12, 14, 17, 0)
    await trash.tick()
    assert pushed == [1]
    assert trash.now("en-US") == {"when": "tomorrow", "date": "2026-12-15", "recycling": False,
                                  "moved": False, "text": "Trash goes out tomorrow"}
    await trash.tick()
    assert pushed == [1]
    clock.at = datetime(2026, 12, 15, 0, 1)
    await trash.tick()
    assert pushed == [1, 1]


def test_only_a_tv_that_shows_it_gets_the_line(monkeypatch) -> None:
    trash, _clock, _pushed = rig(monkeypatch, datetime(2026, 12, 15, 9, 0), TrashDay(weekday=1))
    monkeypatch.setattr(tv_api, "trash_now", trash.now)
    assert tv_api.trash_for({"info_panel": ["alerts"]}, "en-US") is None
    assert tv_api.trash_for({"info_panel": ["trash"]}, "en-US")["text"] == "Trash day today"
    monkeypatch.setattr(tv_api, "trash_now", None)
    assert tv_api.trash_for({"info_panel": ["trash"]}, "en-US") is None
