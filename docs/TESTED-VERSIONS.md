# Tested versions

The versions of each connected service that Homeframe is tested with. The
admin's **Settings → Integrations** compares the version a service reports
with this table and says **Tested**, **Newer than tested**, **Older than
supported** or **Known problem** ([INTEGRATIONS.md](INTEGRATIONS.md)).

| Service | ID | Oldest supported | Newest tested | Notes |
| --- | --- | --- | --- | --- |
| Home Assistant | `home_assistant` | 2024.4 | 2026.12 | The beta and dev releases are tested every night. |
| MQTT broker | `mqtt` | any | not reported | Any MQTT 3.1.1 broker, such as Mosquitto. A broker does not tell clients its version. |
| Frigate | `frigate` | any | 0.18 |  |
| Seerr (or Overseerr) | `overseerr` | any | 3.5 | Overseerr 1.33 and Seerr 3 both work. |
| Plex | `plex` | any | 1.43 | Plex Media Server. |
| Immich | `immich` | any | 3.4 | Immich 3 and the releases before it both work. |
| Mealie | `mealie` | 1.0 | 3.32 |  |
| Music Assistant | `music_assistant` | any | 2.11 | The 2.x releases, with a token. |

- **Oldest supported** is the oldest release the code is written for. "any"
  means no lower limit is known.
- **Newest tested** is the newest release a test or a real home has run
  Homeframe with. A newer release usually works; nobody has checked it yet.
- Services not listed (calendars, weather, shared albums, ntfy) report no
  version.

## Known problems

None right now. When a release of a service is found to break something, it is
listed here and the Integrations page warns everyone who runs it.

## Where this comes from

The table is a copy of `backend/homeframe/integrations/tested.yaml`, which is
what the server reads. A test
(`backend/tests/unit/test_integrations_tested.py`) fails when this page and
that file disagree, so change both together. To report a version that works or
breaks, open an issue with the service, its version and what you saw.
