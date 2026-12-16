# Weather services

Without Home Assistant, Homeframe gets the forecast from [Open-Meteo](weather-open-meteo.md) unless you pick another service. A national weather service is often closer to its own country's forecasters; OpenWeatherMap suits people who already have a key.

## Do you need it?

No. Open-Meteo works everywhere, needs nothing, and stays the fallback. Choose another service only if you prefer its forecast. With Home Assistant, any weather entity works as it is ([Weather](weather.md)).

## The services

| Service | Where | Key | Notes |
|---|---|---|---|
| **Open-Meteo** (the default) | Everywhere | No | Every country's national models, blended. |
| **National Weather Service** | United States only | No | The forecast from your local NWS office. It gives chances of rain, not amounts. Also its [official alerts](#official-alerts-united-states). |
| **MET Norway** (yr.no) | Everywhere, best in the Nordic countries | No | Free under CC BY 4.0. |
| **DWD** (Deutscher Wetterdienst, through Bright Sky) | Germany and nearby | No | The German weather service's station forecasts. Far from a station, it has no forecast. |
| **OpenWeatherMap** | Everywhere | Your own | The free plan's forecast comes in 3-hour steps. |

Every service fills the same tiles: now, the next 48 hours, the week, rain soon, and the forecast notices. Your units setting (°F or °C) applies to all of them.

## In Homeframe

1. Settings → **Calendars & weather** → **Weather**. Pick your town first.
2. Under **Forecast from**, choose the service.
3. For OpenWeatherMap, paste your key and press **Use**.

Homeframe tries the service once before saving. If it refuses the key, or has no forecast for your town (NWS outside the United States, for example), it says so and keeps the service you had.

### An OpenWeatherMap key

1. Make a free account at openweathermap.org.
2. Open your profile menu (top right) → **My API keys**. A key called "Default" is already there.
3. Copy it into Homeframe. A new key can take an hour or two to start working; until then OpenWeatherMap refuses it, and Homeframe says so.

The free plan is enough: Homeframe reads it at most every 15 minutes. The key is stored encrypted on your Homeframe server and is never shown again.

## Official alerts (United States)

With the **National Weather Service** chosen, Homeframe also reads its official alerts for your town: watches, warnings and advisories such as a winter storm warning, a heat advisory or a flood watch.

- **On the screens:** a line under the weather on the window, and a banner on the weather tile: what the alert is, how severe (Extreme, Severe, Moderate or Minor), and until when. With several alerts, the most severe comes first and the line says how many more there are.
- **The full text:** open the weather sheet (House → Weather, or press and hold the weather tile). Each alert is there as the National Weather Service wrote it, with what to do. Long alerts scroll.
- **The attention card:** off until you turn it on. Settings → **Calendars & weather** → **Weather** → **Official alerts** → **Also raise Severe and Extreme alerts on the attention card**. Each alert is raised once. An update raises it again only if it became more severe. A Severe alert waits while a room is in its quiet hours (the room is asleep, or its screen is in its night) and shows when the room wakes. An Extreme alert, such as a tornado warning, shows at once on every screen. The card goes when the alert ends or is canceled, or when someone dismisses it.
- **Other screens:** a phone's status card, a Frame's corner (under its weather line) and the resting wall screen say the alert in one line. On a phone, tap that line to read every alert in full. An e-ink display shows it in its alert band. The Homeframe TV app shows the attention card's chip when that is turned on.
- **On a TV:** off for every TV until you turn it on. Open the TV in the admin → **Severe weather** → **Show official weather alerts on this TV**. The alert in effect is then said in the home screen's **Weather and house alerts** line and under the conditions on the TV's weather screen: what it is, how severe, until when, and how many more. On the weather screen the alert's line is a button: press **OK** to read the alert in full (who sent it, what it says and what to do), in large type. **Up** and **Down** scroll it, **Left** and **Right** go to the next alert when there are more, and **Back** closes it.
- **Waking a TV:** off for every TV until you turn it on, in the same place: **Wake this TV for a Severe or Extreme alert**. The TV turns on when the attention card is raised for its room, so the attention card must be on too. There is no sound and nothing is opened. In its quiet hours the TV stays off, unless you also tick **Also in its quiet hours, for Extreme alerts only**. A TV's quiet hours are its bedtime hours (22:00 to 06:00 unless you changed them, whether or not it dims for bedtime), while its room is asleep, and while a wall screen in its room is in its night. Waking uses the same connection the admin uses to set the TV up (ADB), so the TV must have been set up from this server.
- **Waking a screen:** off for every screen until you turn it on. Open the screen in the admin, then its screen settings (where its night is set) → **Severe weather** → **Wake this screen for a Severe or Extreme alert**. The screen turns on when the attention card is raised for its room, so the attention card must be on too. There is no sound and the brightness is not changed. The screen rests again after its usual idle time. In its quiet hours (its night, or its room asleep) the screen stays dark, unless you also tick **Also at night or while the room is asleep, for Extreme alerts only**. Leave that off for a bedroom you want left alone. At night the screen stays on for its night idle time (1 minute unless you changed it).
- **After a restart:** Homeframe remembers which alerts it already raised. An alert that is still in effect after the server restarts is not raised again: its card comes back on the wall screens if nobody dismissed it, with no new chip on the TVs and no screen woken.
- **Turning alerts off:** clear **Show official alerts on the weather tile and in its sheet** in the same place.

Homeframe asks for alerts at most every 5 minutes, so a new alert can take that long to appear. If the service does not answer, the alerts already showing stay until their own end time, and the admin says why under **Official alerts**. Homeframe is not a replacement for a weather radio or your phone's emergency alerts.

Other services have no official alerts of their own in Homeframe yet. With another service, or outside the United States and Europe, nothing is asked and nothing is shown, unless you have an alerts integration in Home Assistant (below).

## Official warnings in Europe (DWD and MeteoAlarm)

In Europe, Homeframe can read the official warnings for your town itself, with any weather service and without Home Assistant. Neither needs a key or an account. Both are off until you turn them on: Settings → **Calendars & weather** → **Weather** → **Official alerts**. Each choice shows only where it covers your town.

- **Deutscher Wetterdienst (DWD)**, for a town in Germany: **Show warnings from Deutscher Wetterdienst (DWD), with its UV and heat levels**. Homeframe reads the warnings DWD issues for the municipality your town's location is in, including its heat warnings (strong and extreme heat) and its UV warnings. It also reads DWD's daily UV index and heat stress forecasts for the nearest of its stations (within 80 km; mountain summits are not used) and shows them in the weather sheet under **UV and heat**: today's and tomorrow's UV index with its band (low, moderate, high, very high, extreme), and the heat stress (none, low, moderate, strong, extreme). The admin says today's values under the choice.
- **MeteoAlarm**, for a town in one of its member countries (most of Europe, Israel and the United Kingdom): **Show warnings from MeteoAlarm**. Homeframe reads your country's MeteoAlarm feed and keeps the warnings for the region your town is in. It works out that region once from your town's location, using the region map MeteoAlarm publishes, and the admin names it. If it found the wrong region, or none, pick yours under **MeteoAlarm region** (it lists your country's regions by name; **Found from your town** goes back to the automatic one). For a country whose regions are not in the map, the list has the regions its feed has named since Homeframe started. A new town goes back to the automatic region. Some countries draw each warning's area instead; there Homeframe keeps the warnings whose area contains your town. A green warning (no particular awareness needed) is not shown. In Germany, MeteoAlarm's warnings come from DWD, so with DWD also on only DWD is asked.

The warnings then show like the National Weather Service's alerts above: on the weather line and tile, in full in the weather sheet, on the other screens and the TVs, and on the attention card if you tick **Also raise Severe and Extreme alerts on the attention card** (one setting for every source Homeframe reads itself). DWD's levels map to severity as DWD gives them: a weather warning is Minor, a notable one Moderate, a severe one Severe and an extreme one Extreme.

- **Language:** the words are the service's. DWD writes in German. MeteoAlarm gives each warning in the languages the country's weather service wrote; Homeframe takes your house's language when it is there, else English, else the first.
- **Also from Home Assistant:** if you also read the same warnings through Home Assistant's DWD or MeteoAlarm integration (below), each warning shows once.
- **How often:** DWD's warnings at most every 5 minutes, MeteoAlarm's feed at most every 15 (a country's feed can be large: Germany's is several megabytes), and the UV and heat forecasts once a day, after DWD's next update. When a service does not answer, Homeframe waits 2 minutes, then twice as long after each failure in a row, up to an hour, and longer if the service asks. Warnings already showing stay until their own end time, and the admin says why under the choice.
- **What is sent:** only your town's coordinates (to DWD) or your country (to MeteoAlarm), with Homeframe's name. Nothing that identifies your household.
- **Unproven:** the region map is simplified to about a kilometer, so a town right on a region's border may be placed in its neighbor. DWD's heat and UV warnings are tested with sample answers in DWD's format, not with a live summer warning.

Sources and licenses: warnings, UV index and heat stress forecasts: Source: Deutscher Wetterdienst ([DWD Open Data](https://opendata.dwd.de), CC BY 4.0). Warnings and the region map: [MeteoAlarm](https://meteoalarm.org), data provided by EUMETNET members (CC BY 4.0); the map is simplified by Homeframe. Homeframe is not a replacement for a weather radio or your phone's emergency alerts.

## Official alerts from Home Assistant

If Home Assistant already has your official alerts, Homeframe can read them from there. This works with any weather source, including a weather entity from Home Assistant. Settings → **Calendars & weather** → **Weather** → **Official alerts from Home Assistant**, then pick the integration's entities:

| Integration | Where | Pick |
| --- | --- | --- |
| [NWS Alerts](https://github.com/finity69x2/nws_alerts) (a custom integration, from HACS) | United States | Its sensor (`sensor.nws_alerts` unless you renamed it). Every alert in it is read. |
| [MeteoAlarm](https://www.home-assistant.io/integrations/meteoalarm/) | Europe | Its binary sensor. It carries one warning at a time: the most severe for your region. |
| [Deutscher Wetterdienst (DWD) Weather Warnings](https://www.home-assistant.io/integrations/dwd_weather_warnings/) | Germany | Its current warning level sensor, and the advance warning level sensor if you want those too. Level 1 shows as Minor, 2 as Moderate, 3 as Severe and 4 as Extreme. |

The alerts then show like the National Weather Service's: on the weather tile and line of any weather entity, in the weather sheet in full, on the other screens, and on the attention card if you tick **Also raise Severe and Extreme alerts on the attention card** there. Waking a screen works the same way. The words are the integration's, in the language it gives them.

Nothing is read until you pick an entity. An entity of any other kind is ignored. If Home Assistant or the entity is unavailable for a while, the alerts already showing stay until their own end time. Homeframe looks once a minute, so a new alert can take that long to appear.

## When a service does not answer

Homeframe shows Open-Meteo's forecast instead and keeps trying your service at each refresh. The admin shows a note under **Weather** ("showing Open-Meteo's forecast until it answers") with the reason. When your service answers again, the note goes away.

## How often each service is asked

Homeframe keeps to each service's terms. It asks no more often than your refresh interval, and never more often than:

- Open-Meteo and OpenWeatherMap: every 15 minutes.
- NWS: every 30 minutes. Your town's forecast grid is looked up once a day. Its official alerts: every 5 minutes.
- MET Norway: every 30 minutes, and never before the time MET Norway gives in its answer. Repeat requests ask "only if it changed".
- DWD (Bright Sky): every 30 minutes.
- DWD's warnings (if turned on): every 5 minutes; its UV and heat forecasts once a day. MeteoAlarm's warnings (if turned on): every 15 minutes.

NWS and MET Norway ask apps to say who they are. Homeframe sends its name and the project's web address. It never sends anything about you or your household.

## Privacy

The service you choose gets your town's coordinates, rounded to about 10 meters. OpenWeatherMap also gets your key. Nothing else is sent. If Open-Meteo stands in, it gets the same coordinates.

## Common problems

- **"has no forecast for this place"**: the service does not cover your town. NWS covers only the United States, and DWD only places near a German weather station. Choose another service.
- **"refused the key"**: check the key in your OpenWeatherMap account. A brand-new key needs an hour or two.
- **The note says Open-Meteo is standing in**: the service is down or slow. Nothing to do; Homeframe switches back on its own.
