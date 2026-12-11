"""The house's language and units, as the server reads them.

The screens resolve these in the browser (frontend/src/core/i18n.js
`resolveLocale`), where "auto" can ask the device. The server has no device to
ask, so "auto" is US English here: what it draws itself (an e-ink face) and the
units it picks itself (its own weather) follow the house's choice, and fall
back to US conventions.

Home Assistant's values are never converted: a thermostat in °C stays in °C.
These answer only where Homeframe chooses the unit.
"""

from __future__ import annotations

from typing import Any, Literal

from homeframe.core.languages import CATALOGS, direction, is_supported, screen_choice
from homeframe.models.appearance import Appearance

#: A language tag with a catalog (homeframe.core.languages).
Locale = str

SUPPORTED: tuple[str, ...] = CATALOGS

# Where Fahrenheit is the everyday unit (and miles the road unit, the UK aside).
_FAHRENHEIT_REGIONS = frozenset(
    {"US", "LR", "MM", "BS", "BZ", "KY", "PW", "FM", "MH", "PR", "GU", "VI", "AS"}
)
# Where a clock left to the language is 12-hour.
_TWELVE_HOUR_REGIONS = frozenset(
    {"US", "CA", "AU", "NZ", "PH", "IN", "EG", "SA", "PK", "BD", "MX", "CO"}
)
_MILES_REGIONS = frozenset({"US", "GB", "LR", "MM", "PR", "GU", "VI", "AS"})
# A language with no region whose clock Intl writes in 12 hours ("2:05 م").
_TWELVE_HOUR_LANGUAGES = frozenset({"ar"})


# The money of a language's region, for what Homeframe counts itself (an
# allowance wallet, #136). A region not here, and a language with no region,
# reads as US dollars until the house names its currency.
_EURO_REGIONS = frozenset(
    {"AT", "BE", "CY", "DE", "EE", "ES", "FI", "FR", "GR", "HR", "IE", "IT", "LT", "LU", "LV",
     "MT", "NL", "PT", "SI", "SK"}
)
_REGION_CURRENCY = {
    "US": "USD", "GB": "GBP", "CA": "CAD", "AU": "AUD", "NZ": "NZD", "IN": "INR", "JP": "JPY",
    "CH": "CHF", "SE": "SEK", "NO": "NOK", "DK": "DKK", "PL": "PLN", "MX": "MXN", "BR": "BRL",
    "ZA": "ZAR", "SA": "SAR", "AE": "AED", "EG": "EGP", "IL": "ILS", "SG": "SGD",
}


def currency(appearance: Appearance | None, chosen: str | None = None) -> str:
    """The ISO 4217 code money is written in: the house's own choice when it
    made one, else its language's region (British English: pounds), else US
    dollars."""
    if chosen:
        return chosen
    region = _region(house_locale(appearance)) if appearance is not None else None
    if region in _EURO_REGIONS:
        return "EUR"
    return _REGION_CURRENCY.get(region or "US", "USD")


def house_locale(
    appearance: Appearance, person: str | None = None, screen: str | None = None
) -> Locale:
    """The language words are said in: a person's own choice, then the
    screen's, then the house's (core/languages.py `screen_choice`); US
    English where that is "auto", since the server has no device to ask."""
    choice = screen_choice(appearance.locale, screen, person)
    return choice if choice != "auto" and is_supported(choice) else "en-US"


def _region(tag: str) -> str | None:
    """The tag's region; None for a bare "en" (read as the US), "XX" for another bare language."""
    parts = tag.replace("_", "-").split("-")
    for part in parts[1:]:
        if len(part) == 1:
            break  # an extension ("-u-nu-arab"): its "nu" is no region
        if len(part) == 2 and part.isalpha():
            return part.upper()
    return None if parts[0].lower() == "en" else "XX"


def temperature_unit(appearance: Appearance, locale: str | None = None) -> Literal["F", "C"]:
    """°F or °C for a temperature Homeframe reports itself.

    The house's setting when it has one; else by the language's region, with
    Fahrenheit where the region is the US or unknown.
    """
    if appearance.temperature_unit in ("F", "C"):
        return appearance.temperature_unit
    region = _region(locale or house_locale(appearance))
    return "F" if region is None or region in _FAHRENHEIT_REGIONS else "C"


def weather_units(
    appearance: Appearance, chosen: str | None = None, locale: str | None = None
) -> Literal["metric", "imperial"]:
    """The units of Homeframe's own weather (standalone/weather.py, Open-Meteo).

    The place's own choice when it has one (Content → Sources → Weather); else the
    house's: imperial (°F, mph) where its temperatures are Fahrenheit, so in US
    English and where the region is unknown, metric in British English and the rest.
    With `locale` (a screen's language, #95), the units that language implies
    when the house left them to the language.
    """
    if chosen in ("metric", "imperial"):
        return chosen  # type: ignore[return-value]
    return "imperial" if temperature_unit(appearance, locale) == "F" else "metric"


def weather_units_follow_language(appearance: Appearance, chosen: str | None = None) -> bool:
    """Whether the weather's units are the language's to choose (#95): neither
    the weather's place nor the house chose them, so each screen's language does."""
    return chosen not in ("metric", "imperial") and appearance.temperature_unit not in ("F", "C")


def distance_unit(appearance: Appearance, locale: str | None = None) -> Literal["mi", "km"]:
    """Miles or kilometers for a distance Homeframe writes itself.

    British English reads kilometers by default (a choice of the house's, not
    the road signs'); the setting changes it.
    """
    if appearance.distance_unit in ("mi", "km"):
        return appearance.distance_unit
    tag = locale or house_locale(appearance)
    region = _region(tag)
    if region == "GB":
        return "km"
    return "mi" if region is None or region in _MILES_REGIONS else "km"


def hour12(appearance: Appearance, locale: str | None = None) -> bool:
    """12-hour clocks: the house's setting, else the language's (US yes, British no)."""
    if appearance.hour12 is not None:
        return appearance.hour12
    tag = locale or house_locale(appearance)
    region = _region(tag)
    if region == "XX":
        return tag.replace("_", "-").split("-")[0].lower() in _TWELVE_HOUR_LANGUAGES
    return region is None or region in _TWELVE_HOUR_REGIONS


def screen_language(appearance: Appearance, screen: str | None = None) -> dict[str, Any]:
    """What a screen that sets its own language (a TV, #95) is told: the
    language it says its words in (core/languages.py `screen_choice`), which
    way it is written, and the units and clock that language gives where the
    house leaves them to it.

    `locale` may be "auto": the device's own language, which only the device
    knows. The units here are then US English's, and each `*_follows_language`
    says which of them the device works out again from its own language.
    """
    choice = screen_choice(appearance.locale, screen)
    resolved = house_locale(appearance, screen=screen)
    return {
        "locale": choice,
        # The screen's own choice; None: it uses the house's.
        "own": screen if is_supported(screen) else None,
        # None for "auto": the device's own language says.
        "direction": None if choice == "auto" else direction(resolved),
        "temperature_unit": temperature_unit(appearance, resolved),
        "distance_unit": distance_unit(appearance, resolved),
        "hour12": hour12(appearance, resolved),
        "weather_units": weather_units(appearance, locale=resolved),
        "units_follow_language": weather_units_follow_language(appearance),
        "distance_follows_language": appearance.distance_unit not in ("mi", "km"),
        "hour12_follows_language": appearance.hour12 is None,
    }


def celsius_to(unit: str, celsius: float) -> float:
    """A Celsius reading in `unit` ("F" or "C")."""
    return celsius * 9 / 5 + 32 if unit == "F" else celsius


def km_to(unit: str, km: float) -> float:
    """A distance in kilometers in `unit` ("mi" or "km")."""
    return km / 1.609344 if unit == "mi" else km
