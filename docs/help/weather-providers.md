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
- **Turning alerts off:** clear **Show official alerts on the weather tile and in its sheet** in the same place.

Homeframe asks for alerts at most every 5 minutes, so a new alert can take that long to appear. If the service does not answer, the alerts already showing stay until their own end time, and the admin says why under **Official alerts**. Homeframe is not a replacement for a weather radio or your phone's emergency alerts.

Other services have no official alerts in Homeframe yet. With another service, or outside the United States, nothing is asked and nothing is shown.

## When a service does not answer

Homeframe shows Open-Meteo's forecast instead and keeps trying your service at each refresh. The admin shows a note under **Weather** ("showing Open-Meteo's forecast until it answers") with the reason. When your service answers again, the note goes away.

## How often each service is asked

Homeframe keeps to each service's terms. It asks no more often than your refresh interval, and never more often than:

- Open-Meteo and OpenWeatherMap: every 15 minutes.
- NWS: every 30 minutes. Your town's forecast grid is looked up once a day. Its official alerts: every 5 minutes.
- MET Norway: every 30 minutes, and never before the time MET Norway gives in its answer. Repeat requests ask "only if it changed".
- DWD (Bright Sky): every 30 minutes.

NWS and MET Norway ask apps to say who they are. Homeframe sends its name and the project's web address. It never sends anything about you or your household.

## Privacy

The service you choose gets your town's coordinates, rounded to about 10 meters. OpenWeatherMap also gets your key. Nothing else is sent. If Open-Meteo stands in, it gets the same coordinates.

## Common problems

- **"has no forecast for this place"**: the service does not cover your town. NWS covers only the United States, and DWD only places near a German weather station. Choose another service.
- **"refused the key"**: check the key in your OpenWeatherMap account. A brand-new key needs an hour or two.
- **The note says Open-Meteo is standing in**: the service is down or slow. Nothing to do; Homeframe switches back on its own.
