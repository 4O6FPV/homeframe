# Weather without Home Assistant

The weather now, the next hours and the week on the screens, from [Open-Meteo](https://open-meteo.com): free, no account, no key. You can choose your national weather service or OpenWeatherMap instead ([Weather services](weather-providers.md)); Open-Meteo then stands in whenever that service does not answer.

## Do you need it?

Only without Home Assistant. With Home Assistant, its weather entity works as it is ([Weather](weather.md)); this one can sit beside it.

## In Homeframe

Settings → **Calendars & weather** → **Weather**. Type your town, pick it from the list, and choose °C or °F if you want (until you do, it follows the house's language and units: °F in US English, °C in British English, and a screen or e-ink display given a language of its own reads the units of that language). That is all. The weather appears wherever a board shows weather, in the morning brief, on e-ink and on the TVs.

Picking the town also sets the server's time zone when nobody set one (`TZ`), so clocks and calendars are right without Home Assistant.

## What you get

- Now: the condition, temperature, feels-like, wind, humidity and UV.
- The next 48 hours and the next 7 days, with the chance of rain.
- **Rain soon**: when rain is likely in the next few hours.
- **From the forecast**: a notice when the forecast shows thunderstorms, damaging gusts, heavy rain or snow, or extreme heat or cold. These are read from the forecast numbers, not official warnings: Open-Meteo (and the other services Homeframe can use) does not carry your national weather service's warnings, so check those for anything serious.

## Privacy

Homeframe asks Open-Meteo for the forecast at your town's coordinates (rounded to about 10 meters) every 30 minutes, and searches its place list when you type a town. Nothing else is sent: no account, no identifier, no address. Open-Meteo is free for non-commercial use.

## Common problems

- **The town is not in the list**: try a nearby larger town, or add the region ("Springfield, Illinois").
- **"Weather is not answering"**: the server cannot reach `api.open-meteo.com`. Check the server's internet access; the screens keep the last forecast meanwhile.
