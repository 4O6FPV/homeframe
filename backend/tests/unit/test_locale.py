"""The house's language and units (core/locale.py, docs/TRANSLATING.md)."""

from __future__ import annotations

from datetime import datetime

from homeframe.core.locale import (
    distance_unit,
    hour12,
    house_locale,
    screen_language,
    temperature_unit,
    weather_units,
    weather_units_follow_language,
)
from homeframe.eink.face import Face
from homeframe.eink.render import _date_words
from homeframe.models.appearance import Appearance
from homeframe.storage.appearance import AppearanceStore


def test_a_new_house_is_us_english_with_us_units() -> None:
    house = Appearance()
    assert house.locale == "en-US"
    assert house_locale(house) == "en-US"
    assert temperature_unit(house) == "F"
    assert distance_unit(house) == "mi"
    assert hour12(house) is True


def test_british_english_has_british_defaults() -> None:
    house = Appearance(locale="en-GB")
    assert temperature_unit(house) == "C"
    assert distance_unit(house) == "km"
    assert hour12(house) is False


def test_the_house_settings_win_over_the_language() -> None:
    house = Appearance(locale="en-GB", temperature_unit="F", distance_unit="mi", hour12=True)
    assert (temperature_unit(house), distance_unit(house), hour12(house)) == ("F", "mi", True)


def test_a_person_choice_wins_over_the_house() -> None:
    assert house_locale(Appearance(locale="en-US"), "en-GB") == "en-GB"
    assert house_locale(Appearance(locale="en-GB"), None) == "en-GB"
    assert house_locale(Appearance(locale="en-GB"), "fr-FR") == "en-GB"


def test_another_region_gets_its_own_units() -> None:
    house = Appearance()
    assert temperature_unit(house, "de-DE") == "C"
    assert distance_unit(house, "de-DE") == "km"
    assert temperature_unit(house, "en") == "F"  # unknown region: US


class _Collection:
    def __init__(self, record):
        self.record = record

    def get(self, _id):
        return self.record

    def put(self, _id, record, edit=None):
        self.record = {**record, "revision": 1}
        return self.record


def test_a_house_saved_before_it_had_a_language_stays_us_english() -> None:
    store = AppearanceStore(_Collection({"id": "appearance", "revision": 3, "hour12": True}))
    assert store.get().locale == "en-US"


def test_a_house_that_chose_auto_keeps_it() -> None:
    store = AppearanceStore(_Collection({"id": "appearance", "revision": 3, "locale": "auto"}))
    assert store.get().locale == "auto"


def test_the_e_ink_date_is_said_the_house_way() -> None:
    at = datetime(2026, 12, 1, 9, 0)
    assert _date_words(Face(title="Home", drawn_at=at)) == ("Tuesday", "December 1")
    assert _date_words(Face(title="Home", drawn_at=at, locale="en-GB")) == ("Tuesday", "1 December")


def test_the_weather_units_follow_the_house() -> None:
    # US English, and a house whose region is unknown: imperial.
    assert weather_units(Appearance()) == "imperial"
    assert weather_units(Appearance(locale="auto")) == "imperial"
    # British English: metric.
    assert weather_units(Appearance(locale="en-GB")) == "metric"
    # The house's own temperature unit says it before the language does.
    assert weather_units(Appearance(locale="en-GB", temperature_unit="F")) == "imperial"
    assert weather_units(Appearance(temperature_unit="C")) == "metric"


def test_a_chosen_weather_unit_wins() -> None:
    assert weather_units(Appearance(), "metric") == "metric"
    assert weather_units(Appearance(locale="en-GB"), "imperial") == "imperial"
    # Anything else is no choice.
    assert weather_units(Appearance(locale="en-GB"), "kelvin") == "metric"


def test_the_weather_units_follow_a_screens_language_when_left_to_it() -> None:
    """#95: an en-GB screen in a US house gets metric; a chosen unit still wins."""
    assert weather_units(Appearance(), locale="en-GB") == "metric"
    assert weather_units(Appearance(locale="en-GB"), locale="en-US") == "imperial"
    assert weather_units(Appearance(temperature_unit="F"), locale="en-GB") == "imperial"
    assert weather_units(Appearance(), "imperial", locale="en-GB") == "imperial"
    assert weather_units_follow_language(Appearance()) is True
    assert weather_units_follow_language(Appearance(temperature_unit="C")) is False
    assert weather_units_follow_language(Appearance(), "metric") is False


def test_a_tv_is_told_its_language_and_the_units_it_gives() -> None:
    """#95: a TV sets its language itself; it is told the choice and the units
    that choice gives where the house leaves them to the language."""
    house = Appearance()
    assert screen_language(house) == {
        "locale": "en-US", "own": None, "direction": "ltr",
        "temperature_unit": "F", "distance_unit": "mi", "hour12": True,
        "weather_units": "imperial", "units_follow_language": True,
        "distance_follows_language": True, "hour12_follows_language": True,
    }
    arabic = screen_language(house, "ar")
    assert arabic["locale"] == "ar" and arabic["own"] == "ar" and arabic["direction"] == "rtl"
    assert arabic["weather_units"] == "metric" and arabic["temperature_unit"] == "C"
    assert arabic["hour12"] is True  # Arabic's clock is 12-hour, as Intl writes it
    british = screen_language(house, "en-GB")
    assert british["weather_units"] == "metric" and british["distance_unit"] == "km"
    assert british["hour12"] is False


def test_a_tvs_units_the_house_chose_stay_and_auto_is_the_devices() -> None:
    chosen = Appearance(temperature_unit="F", hour12=False, distance_unit="mi")
    british = screen_language(chosen, "en-GB")
    assert british["weather_units"] == "imperial" and british["hour12"] is False
    assert british["distance_unit"] == "mi"
    assert british["units_follow_language"] is False
    assert british["hour12_follows_language"] is False
    assert british["distance_follows_language"] is False
    # "auto": the device's own language, so no direction here; US units until it says.
    auto = screen_language(Appearance(locale="auto"))
    assert auto["locale"] == "auto" and auto["direction"] is None and auto["own"] is None
    assert auto["weather_units"] == "imperial" and auto["units_follow_language"] is True
    # A choice with no catalog any more is passed over.
    assert screen_language(Appearance(locale="en-GB"), "xx")["locale"] == "en-GB"
