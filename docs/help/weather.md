# Weather

The weather now and the forecast, on screens, TVs, e-ink displays and in the morning brief.

## Do you need it?

Most households want it. A new Home Assistant install already has one (Met.no, as "Forecast Home").

## What to install, and where

In Home Assistant, any weather integration: [Met.no](https://www.home-assistant.io/integrations/met/) (free, no account), OpenWeatherMap, Pirate Weather, AccuWeather and others. Then in Homeframe: Look → Weather, and pick it.

## How Homeframe finds it

Any `weather` entity in Home Assistant. Homeframe asks Home Assistant for the forecast (daily and hourly).

## Official alerts

Without Home Assistant, and with the US National Weather Service chosen for the forecast, the weather tile also shows its official alerts for your town ([Weather services](weather-providers.md#official-alerts-united-states)). A weather entity from Home Assistant has no alerts in Homeframe.

## Common problems

- **No forecast, only the current temperature**: the integration does not provide forecasts. Try Met.no.
- **The wrong place**: Met.no uses your home's location from Home Assistant (Settings → System → General).
