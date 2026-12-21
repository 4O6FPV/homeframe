# Weather

The weather now and the forecast, on screens, TVs, e-ink displays and in the morning brief.

## Do you need it?

Most households want it. A new Home Assistant install already has one (Met.no, as "Forecast Home").

## What to install, and where

In Home Assistant, any weather integration: [Met.no](https://www.home-assistant.io/integrations/met/) (free, no account), OpenWeatherMap, Pirate Weather, AccuWeather and others. Then in Homeframe: Look → Weather, and pick it.

## How Homeframe finds it

Any `weather` entity in Home Assistant. Homeframe asks Home Assistant for the forecast (daily and hourly).

## Official alerts

Homeframe shows official alerts (watches and warnings) on the weather tile, in the weather sheet and on the other screens, from these places:

- **An alerts integration in Home Assistant:** NWS Alerts (United States), MeteoAlarm (Europe) or Deutscher Wetterdienst weather warnings (Germany). Pick its entities under Settings → **Calendars & weather** → **Weather** → **Official alerts from Home Assistant** ([how](weather-providers.md#official-alerts-from-home-assistant)). They then show on any weather entity, Home Assistant's included.
- **The US National Weather Service chosen for Homeframe's own forecast:** its alerts for your town come with it ([Weather services](weather-providers.md#official-alerts-united-states)).
- **In Europe, DWD and MeteoAlarm read directly:** turn them on under Settings → **Calendars & weather** → **Weather** → **Official alerts** ([how](weather-providers.md#official-warnings-in-europe-dwd-and-meteoalarm)). With DWD, its UV index and heat stress also show in the weather sheet.

The warnings Homeframe reads itself (the National Weather Service, DWD, MeteoAlarm) also reach Home Assistant through the Homeframe integration, for your automations: a **Weather warnings** sensor and one **weather warning** binary sensor per severity ([what it adds](../HOME-ASSISTANT.md#what-it-adds)).

A weather entity from Home Assistant carries no alerts by itself, so with none of these nothing is shown. Severe and Extreme alerts can also be raised on the attention card, and a screen or a TV can be woken for them; both are off until you turn them on. A TV says the alert on its home and weather screens once you turn that on for it. On a phone, tap the alert's line to read it in full. The details are under [Weather services](weather-providers.md#official-alerts-united-states).

## Common problems

- **No forecast, only the current temperature**: the integration does not provide forecasts. Try Met.no.
- **The wrong place**: Met.no uses your home's location from Home Assistant (Settings → System → General).
