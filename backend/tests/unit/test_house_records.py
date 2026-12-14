"""Household records' store and warranty reminders (house_records/): each end
date is told once, to each adult's phone, within the appliance's own window;
a new end date is told again; with nobody to tell, it waits."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from homeframe.core.errors import Invalid
from homeframe.house_records import remind
from homeframe.house_records.store import ApplianceFields, HouseRecords, RecordsError
from homeframe.storage.json_store import JsonStore

TODAY = date(2026, 12, 14)


class FakeMessages:
    def __init__(self, refuse: set[str] | None = None) -> None:
        self.sent: list[dict] = []
        self.refuse = refuse or set()

    def send(self, **kwargs):
        if kwargs["person"] in self.refuse:
            raise Invalid("no phone")
        self.sent.append(kwargs)


@pytest.fixture
def house(tmp_path, monkeypatch):
    store = HouseRecords(JsonStore(tmp_path / "store").collection("house_records"),
                         tmp_path / "manuals")
    messages = FakeMessages()
    ctx = SimpleNamespace(_house_records=store, _messages=messages)
    monkeypatch.setattr(remind, "adults_with_phones", lambda _ctx: ["person.alex", "person.jo"])
    return SimpleNamespace(ctx=ctx, store=store, messages=messages)


def add(store: HouseRecords, name: str, ends: str = "", days: int = 30) -> str:
    return store.add(ApplianceFields(name=name, warranty_ends=ends, remind_days=days)).id


def test_a_warranty_in_its_window_is_told_once_to_each_adult(house) -> None:
    add(house.store, "the dishwasher", "2027-01-13")
    add(house.store, "the dryer", "2027-06-01")       # not yet
    add(house.store, "the old fridge", "2026-12-01")  # already over
    add(house.store, "the kettle", "2026-12-20", days=0)  # never reminded
    add(house.store, "the lamp")                      # no warranty
    assert remind.look(house.ctx, TODAY) == 1
    assert [(m["person"], m["deliver"]) for m in house.messages.sent] == [
        ("person.alex", "phone"), ("person.jo", "phone")]
    assert house.messages.sent[0]["text"] == (
        "The warranty on the dishwasher ends in 30 days, on January 13.")
    assert remind.look(house.ctx, TODAY) == 0
    assert len(house.messages.sent) == 2


def test_a_new_end_date_is_told_again(house) -> None:
    record_id = add(house.store, "the washer", "2026-12-15")
    remind.look(house.ctx, TODAY)
    assert house.messages.sent[-1]["text"] == (
        "The warranty on the washer ends tomorrow, December 15.")
    house.store.change(record_id, ApplianceFields(name="the washer", warranty_ends="2026-12-30"))
    assert remind.look(house.ctx, TODAY) == 1


def test_with_nobody_to_tell_it_waits(house, monkeypatch) -> None:
    add(house.store, "the oven", "2026-12-14")
    monkeypatch.setattr(remind, "adults_with_phones", lambda _ctx: [])
    assert remind.look(house.ctx, TODAY) == 0
    monkeypatch.setattr(remind, "adults_with_phones", lambda _ctx: ["person.alex"])
    assert remind.look(house.ctx, TODAY) == 1
    assert house.messages.sent[0]["text"] == "The warranty on the oven ends today."


def test_one_refused_phone_does_not_stop_the_others(house) -> None:
    house.messages.refuse = {"person.alex"}
    add(house.store, "the boiler", "2026-12-24")
    assert remind.look(house.ctx, TODAY) == 1
    assert [m["person"] for m in house.messages.sent] == ["person.jo"]


def test_a_manual_must_be_a_pdf_and_goes_with_its_record(house, tmp_path) -> None:
    record_id = add(house.store, "the fridge")
    with pytest.raises(RecordsError) as refused:
        house.store.save_manual(record_id, b"GIF89a", "manual.pdf")
    assert refused.value.status == 415
    saved = house.store.save_manual(record_id, b"%PDF-1.7 x", "../../Fridge guide")
    assert saved.manual_file == {"name": "Fridge guide.pdf", "size": 10}
    path, _name = house.store.manual_path(record_id)
    assert path == tmp_path / "manuals" / f"{record_id}.pdf"
    house.store.remove(record_id)
    assert not path.exists()
