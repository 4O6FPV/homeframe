"""Every service Homeframe connects to, each with its health, its version and
what it powers (the admin's Settings -> Integrations, docs/INTEGRATIONS.md).

`ALL` is the list, in the order the page shows them. Each answers the common
`integration_status()` (services.py `Integration`).
"""

from __future__ import annotations

from homeframe.integrations.connections import (
    CalDav,
    ICloud,
    MicrosoftToDo,
    Nextcloud,
    Paperless,
    Todoist,
)
from homeframe.integrations.services import (
    Frigate,
    HomeAssistant,
    Immich,
    Integration,
    Mealie,
    Mqtt,
    MusicAssistant,
    Plex,
    Seerr,
)
from homeframe.integrations.sources import (
    CalendarLinks,
    GoogleCalendar,
    MicrosoftCalendar,
    Ntfy,
    SharedAlbums,
    Weather,
)

ALL: tuple[Integration, ...] = (
    HomeAssistant(),
    Immich(),
    MusicAssistant(),
    Plex(),
    Frigate(),
    Seerr(),
    Mealie(),
    GoogleCalendar(),
    MicrosoftCalendar(),
    CalendarLinks(),
    ICloud(),
    Nextcloud(),
    CalDav(),
    Todoist(),
    MicrosoftToDo(),
    Paperless(),
    Weather(),
    SharedAlbums(),
    Mqtt(),
    Ntfy(),
)
BY_ID: dict[str, Integration] = {i.id: i for i in ALL}
