# Integrations and their health

Homeframe brings the services you already run onto every screen in the
house: Home Assistant, your photos, music, cameras, recipes, calendars and the
weather. When one of them stops working, a screen goes quiet or shows stale
pictures, and the first question is which one and why. **Settings →
Integrations** in the admin answers that on one page.

## What the page shows

Every service Homeframe can connect to has a row. Problems come first, then
what works, then what is not set up yet.

| Service | Where it is set up |
| --- | --- |
| Home Assistant | Settings → Connections → Home Assistant |
| Immich | Settings → Connections → Immich |
| Music Assistant | Settings → Connections → Music Assistant |
| Plex | Settings → Connections → Plex |
| Frigate | Settings → Connections → Frigate |
| Seerr (or Overseerr) | Settings → Connections → Seerr |
| Mealie | Settings → Connections → Mealie |
| Google Calendar, Microsoft 365 calendar | Settings → Calendars & weather (by signing in) |
| Calendar links (iCal links and CalDAV) | Settings → Calendars & weather |
| Apple iCloud, Nextcloud, CalDAV accounts | Settings → Calendars & weather |
| Todoist, Microsoft To Do | Settings → Calendars & weather → Lists |
| Paperless-ngx | Settings → Calendars & weather → Documents |
| Weather (Open-Meteo, or the service you chose) | Settings → Calendars & weather |
| Shared albums (iCloud shared albums, picture links) | Design → Pictures |
| MQTT broker | Settings → Connections → MQTT |
| ntfy notifications | People → a person → Phone notifications |

For each one that is set up:

- **Working or not, and since when.** "Working since Dec 3, 9:40 AM", or "Not
  working since ...". The time is shown only when Homeframe knows it: when the
  connection last changed, or when the five-minute check last found a
  change. A service Homeframe has not heard from since it started says **Not
  checked yet**. The time is kept across a restart of Homeframe: a service
  that comes back in the state it was in keeps its time. One that changed
  while Homeframe was not running shows no time, because nobody saw when.
- **What is wrong, in plain words**, such as "Immich rejected the API key",
  "Plex didn't answer at 192.0.2.10:32400" or "The sign-in to Google
  Calendar ran out. Sign in again." **Fix it** opens the settings where it is
  fixed.
- **Its version**, when the service reports one (the last one heard is kept
  across a restart, so Immich and Mealie show theirs without a Test), and whether it is a version
  Homeframe is tested with: **Tested**, **Newer than tested** (usually fine,
  but nobody has checked it yet), **Older than supported**, or a **Known
  problem** with a release that breaks something.
- **What it powers in your house**, such as "Photos on 3 screens", "Music in 4
  rooms", "5 cameras · Doorbell camera" or "2 calendars on the screens".
- **Test** asks the service now, and shows what it found. Nothing else on the
  page asks a service anything: the page shows what Homeframe already knows.

When something the screens rely on is broken (Home Assistant, the photos a
screen rests on, the calendars on the screens), **Home** shows a banner with a
link to this page.

## How Homeframe knows

Nothing new runs in the background for this page. It reads what each part of
Homeframe already keeps:

- Home Assistant and the MQTT broker: the connection Homeframe keeps open.
- Frigate, Seerr, Immich and Music Assistant: the check Homeframe already runs
  every five minutes. **Test** runs that same check now.
- Plex: how the last reading of the library went (once a day, or when you
  press Read the library now).
- Calendars and weather: how each calendar's and the forecast's last reading
  went.
- Mealie: nothing is kept, so it says **Not checked yet** until you press
  **Test**.
- Apple iCloud, Nextcloud, CalDAV accounts, Todoist and Microsoft To Do: how
  the last reading of each linked list (and each of the account's calendars)
  went. **Test** reads them again now; a Todoist with no list linked yet
  checks its token by reading its projects. While a list's changes are
  waiting for the service to answer again, the row is not working and says
  why.
- Paperless-ngx: how the last request to it went. **Test** reads its tags.

**Test** on the MQTT broker signs in to the broker once, on a connection of
its own with the saved user name and password, and leaves. It publishes and
subscribes to nothing and does not disturb the connection the screens use. If
the broker turns the Test down while that connection is still up (a password
changed at the broker only takes effect at the next sign-in), the row says so
until the next Test or reconnect.

**Test** on shared albums reads every album again now. An iCloud shared album
is asked for its list of pictures. A set of picture links has no list to ask
for, so its first link is asked whether it still answers.

**ntfy notifications** has no request to make: a Test that sent something
would buzz somebody's phone. The row shows when a notification last reached
the ntfy server and when one last did not, and why ("rejected the token",
"didn't answer at ntfy.example.com"). It is working when the latest one got
through and nobody's are failing: while one person's are not arriving, the
row is not working either, and says for how many people ("Not arriving for
1 person"). Homeframe keeps the server's name, the two times and the reason,
never the topic, the token or the message. ntfy accepting a notification is
not proof that the phone showed it.

Under it, **each person's notifications**: everyone with ntfy set up in
People, by name, with "Arriving" (when their last one got through, and when
one last failed and why, so a token that keeps lapsing shows before it
lapses for good), "Not arriving" (since when, why: "The ntfy server rejected
their token", and when one last got through) or "Nothing sent yet". So when one person's token or address is wrong, the page
says whose, while everyone else's keep arriving. Each person is kept by their
record, with the same two times and reason; their topic and token are never
on the page or in its answers.

No key, token or password is ever on the page or in its answers. An error is
shown in Homeframe's own words; the address in it is only the host and port
you typed.

## Tested versions

The versions Homeframe is tested with are kept with the code, in
`backend/homeframe/integrations/tested.yaml`: for each service, the oldest
release the code is written for (when there is one), the newest release a
test or a real home has run it on, and any release known to break something.

CI checks the table against the code
(`backend/tests/unit/test_integrations_tested.py`):

- every entry names an integration, and its versions are in order;
- Home Assistant's oldest is the minimum the feature registry
  (`backend/homeframe/features/registry.yaml`) asks for;
- every version the test doubles answer with (`backend/tests/doubles/`) is
  inside its service's range.

Home Assistant's beta and dev releases are tested every night
([CI.md](CI.md), "Home Assistant beta and dev"). Those results are
kept on GitHub (the `ha-compat` issue and the README badge), not in the
repository, so the table is updated by hand, together with its page for
people, [TESTED-VERSIONS.md](TESTED-VERSIONS.md) (a test fails when the two
disagree): when a newer release is verified,
raise its `newest`. When a release is found to break something, add it under
`breaks` with a sentence saying what, and the page warns everyone who runs it.

## Not on the page yet

- **Jellyfin**: Homeframe does not connect to Jellyfin.
- The community gallery and the update check reach GitHub, but they are
  Homeframe's own, not a service you set up.

## For developers

Each integration is a class in `backend/homeframe/integrations/services.py`,
`sources.py` or `connections.py` with the common `integration_status()`: it answers from the
state the service's own code keeps, never with a request. `probe()` is the
live check that **Test** runs. What it powers is in `powers.py`; the words
are the admin's (`frontend/src/i18n/en/admin/integrations.json`,
`admin.integrations.*`), so the server sends codes, not sentences. The API
is `GET /api/integrations` and `POST /api/integrations/{id}/test` (admin
only).
