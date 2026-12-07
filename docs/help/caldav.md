# CalDAV accounts

Calendars from any server that speaks CalDAV (Fastmail, Radicale, Baikal, Synology Calendar, mailbox.org, a work calendar server), read and write, with or without Home Assistant. Apple iCloud and Nextcloud have their own pages: [Apple iCloud calendars](icloud-calendar.md), [Nextcloud](nextcloud.md).

## Do you need it?

Only if your calendar lives on such a server and you want to add events from Homeframe, or want Homeframe to find the account's calendars for you. To only look at one calendar, its iCal link is enough ([Calendar links](calendar-links.md)).

## What you need

- The server's address. The service's own address is often enough (`https://caldav.fastmail.com`); Homeframe asks the server where the calendars are. If that finds nothing, use the CalDAV address from the service's help pages.
- Your user name, and an **app password** when the service has them (Fastmail: Settings → Privacy & Security → App passwords). Use one whenever you can: it can be revoked without changing your real password.

## In Homeframe

1. Settings → **Calendars & weather** → **Calendars** → **Connect iCloud or CalDAV**.
2. Choose **Other CalDAV**, and enter the address, user name and app password.
3. Homeframe lists the account's calendars. Press **Add** beside each one to show.

Leave **Add and change events from Homeframe** ticked for calendars the screens may add to. A calendar the server says you may only read is always read-only.

A server on your own network (a home address such as `http://radicale.local:5232`) works too. Over plain `http` the password crosses your network unencrypted: fine at home, not across the internet.

## Adding and changing events

- Phones (the Homeframe app) can add, change and delete on any calendar with changes allowed. Wall screens can once their board allows it (Boards → the board → **Allow calendar edits**).
- A change or delete on a repeating event applies to that day only, never the whole series.
- Homeframe never overwrites a change made elsewhere a moment earlier: it says so, and you try again.
- Homeframe reads each calendar every 15 minutes unless you chose otherwise, and at once after a change made from Homeframe. **Read now** reads it at once.

## Privacy

The app password is stored encrypted on your Homeframe server and is never shown again. It is sent only to the server you typed: if that server points Homeframe at a different one for the calendars, Homeframe stops and tells you, rather than send the password there.

## Common problems

- **"No CalDAV server answers at that address"**: use the service's CalDAV address rather than its website.
- **"The server keeps its calendars at another address"**: enter that address instead (the service's help names it).
- **"The account is not allowed to change that"**: the server allows reading only. Untick changes for that calendar.
- **An older single calendar, added by its own address**, keeps working: Calendars → **Add a calendar** → **CalDAV**. Its **Edit** button now has the same **Add and change events from Homeframe**.
