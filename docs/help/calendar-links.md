# Calendar links

Your family's calendars on the screens without Home Assistant: paste a calendar's own link into Homeframe, and it reads the calendar on a timer you choose. Works with Google, iCloud, Outlook, and anything else that gives an iCal (`.ics`) link. CalDAV with an app password works too. For Google and Microsoft 365 you can also sign in instead of finding the link ([Calendars by signing in](calendar-sign-in.md)).

## Do you need it?

Only without Home Assistant, or for a calendar Home Assistant does not have. With Home Assistant, its calendars work as they are ([Calendars](calendars.md)); links you add here sit beside them.

## Where to find the link

**Google Calendar** (on a computer; the phone app cannot do this)

1. Open calendar.google.com.
2. Press the gear → **Settings**.
3. On the left, under **Settings for my calendars**, choose the calendar.
4. Scroll to **Integrate calendar** and copy **Secret address in iCal format**.

Treat this link like a password: anyone who has it can read the calendar. If it leaks, press **Reset** there and paste the new one into Homeframe. A work or school account's administrator can switch this off; then there is no secret address to copy.

**iCloud** (iPhone, iPad or Mac)

1. In the Calendar app, tap **Calendars**, then the **ⓘ** beside the calendar.
2. Turn on **Public Calendar** and tap **Share Link…** → **Copy**.

On a Mac: right-click the calendar → **Share Calendar…** → tick **Public Calendar** → copy the address. The link starts with `webcal://`; paste it as it is. "Public" means anyone with the link can read it, not that it is listed anywhere.

**Outlook.com and Microsoft 365**

1. In Outlook on the web: **Settings** → **Calendar** → **Shared calendars**.
2. Under **Publish a calendar**, choose the calendar and **Can view all details**, then **Publish**.
3. Copy the **ICS** link (not the HTML one).

**Other calendars** (school, sports clubs, Fastmail, Proton, Nextcloud): look for "subscribe", "iCal", "ICS" or "export link".

**CalDAV** (optional): for one calendar that only offers CalDAV. To sign in to a whole account instead, have Homeframe find its calendars and add events from the screens, see [Apple iCloud calendars](icloud-calendar.md), [Nextcloud](nextcloud.md) or [CalDAV accounts](caldav.md). Choose **CalDAV** in Homeframe and enter the calendar's address, your user name and an *app password* (made in your account's security settings: Fastmail, Nextcloud and iCloud all have them). Use the calendar's own address, for example Nextcloud's `…/remote.php/dav/calendars/<you>/<calendar>/`. For iCloud the public link above is much easier.

## In Homeframe

Settings → **Calendars & weather** → **Calendars** → **Add a calendar**. Paste the link, press **Try it**: Homeframe reads the calendar once and shows the next few events. Give it a name and a color, and say whose it is: a person's, everyone's (under **Family** on the screens), or **Its own (a school or team calendar)**, which is shown in the legend in its own name and color. Choose how often to read it again: every 30 minutes suits most families. Then pick it on a board's calendar tile and in people's morning brief, like any other calendar.

Repeating events, moved and canceled occurrences, all-day events and time zones are all handled. A calendar from an iCal link is read-only: add and change events in the calendar's own app. A CalDAV calendar can take events from Homeframe when you allow it (its **Edit** button → **Add and change events from Homeframe**).

## Privacy

The link is stored encrypted on your Homeframe server and is never shown again in the admin (only its website). Homeframe sends nothing to the calendar's server except the request for the calendar.

## Common problems

- **"That link did not return a calendar"**: it is a web page, not the calendar. For Google, copy the *secret address in iCal format*, not the public URL or the embed code.
- **"The calendar asked for a password"**: the link is private. Use the secret (Google), public (iCloud) or published (Outlook) link.
- **"That link points at this server or a private network"**: a calendar link (ICS) is read only from the internet. A calendar on your own network (Nextcloud, Radicale) can be added as **CalDAV**, which may be at a home address (192.168.x.x, 10.x.x.x and the like). Neither kind is ever read from this machine's own address (localhost) or from link-local and cloud metadata addresses. A link with a user name and password in it (`https://name:password@…`) is refused: use CalDAV with an app password.
- **"… could not be read just now; showing what it said at 7:10 AM"** on a screen: the feed did not answer when last asked. Homeframe keeps showing its last good copy and tries again in a minute or two; nothing needs doing unless it lasts (then press **Read now** in Settings to see why).
- **A change takes a while to appear**: Homeframe reads the link on its timer, and some providers update the link's copy only every few minutes (Google) or hours (Outlook). Press **Read now** to read it at once.
- **Events at the wrong time**: check the server's time zone. Without Home Assistant, Homeframe takes it from the weather town ([Weather without Home Assistant](weather-open-meteo.md)).
