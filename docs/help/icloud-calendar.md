# Apple iCloud calendars

Your iCloud calendars on the screens and phones, read and write: an event added on the wall or in the Homeframe app lands in the iCloud calendar it was added to, and shows up on every iPhone, iPad and Mac. Works with or without Home Assistant.

## Do you need it?

Only if your family keeps its calendar in iCloud. For a calendar you only want to look at, a public link is quicker ([Calendar links](calendar-links.md)); this is for calendars you also want to add to. If Home Assistant already has your iCloud calendars through its CalDAV integration, they work as they are ([Calendars](calendars.md)): add them one way, not both, or every event shows twice.

## What you need

- Your Apple Account email.
- An **app-specific password**. Apple makes these for apps that are not Apple's own; Homeframe never sees your Apple password.

To make one:

1. Open [account.apple.com](https://account.apple.com/) and sign in.
2. Choose **Sign-In and Security** → **App-Specific Passwords**.
3. Press **+**, name it "Homeframe", and copy the password (it looks like `abcd-efgh-ijkl-mnop`).

Apple only offers this with two-factor authentication on, which most accounts have.

## In Homeframe

1. Settings → **Calendars & weather** → **Calendars** → **Connect iCloud or CalDAV**.
2. Choose **Apple iCloud**, and enter the email and the app-specific password.
3. Homeframe lists the account's calendars. Press **Add** beside each one to show.

Leave **Add and change events from Homeframe** ticked for calendars the screens may add to; untick it for one you only want to look at. Calendars iCloud itself marks read-only (holidays, a calendar someone shared as view-only) are always read-only.

Each family member can connect their own account, and each calendar can be given to a person under its **Edit** button, for their color and their morning brief.

## Adding and changing events

- **Phones** (the Homeframe app, signed in): add, change and delete on any calendar with changes allowed.
- **Wall screens**: only when the board allows it (Boards → the board → **Allow calendar edits**), so a guest at the kitchen wall cannot move your dentist appointment by accident.
- **Repeating events**: a change or a delete applies to **that day only**, never the whole series. Change the series in the Calendar app.

A change shows on the screen at once. Changes made on a phone's Calendar app reach Homeframe when it next reads the calendar: every 15 minutes unless you chose otherwise, or at once with **Read now**.

If you and Homeframe change the same event at the same moment, Homeframe does not overwrite yours: it says the event was changed somewhere else, and you try again.

## Privacy

The app-specific password is stored encrypted on your Homeframe server and is never shown again. Homeframe talks to `caldav.icloud.com` and the iCloud server that holds your calendars, and to nothing else at Apple: not your photos, mail or contacts. To end its access at any time, delete the app-specific password at account.apple.com.

## Common problems

- **"The server refused the user name or app password"**: use the app-specific password, not your Apple password, and the email of the Apple Account itself. Changing your Apple password ends every app-specific password: make a new one and enter it under the account's **New app password**.
- **A calendar is missing**: calendars you subscribed to by link (a sports schedule) live on each device, not in iCloud, unless you ticked **iCloud** as their location. Add those by their own link.
- **Reminders are not here**: Apple's Reminders moved off CalDAV when they were upgraded, so they cannot be read this way.
- **An event shows twice**: the calendar is added both here and through Home Assistant. Remove one.
