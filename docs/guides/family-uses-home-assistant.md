# Get your family to use Home Assistant

Put the house where people already look, and give each person only what they need. Most families do not open an app or a dashboard to turn on a light. A screen in the kitchen with the room's controls, the calendar and the day's chores gets used. Homeframe puts Home Assistant on those screens and on each person's phone. It cannot make anyone want it, so start with one small thing the family asked for.

![The living room wall screen in the demo house: the clock, weather, today's events, a family note and the room's lights, blinds, TV and heating](../media/living.webp)

## What works

- **Show the room you are in.** A screen's board comes from its room's Home Assistant area: lights and scenes, blinds, thermostat, speaker or TV. There is nothing to find. See [Getting started](../help/getting-started.md).
- **Lead with the day, not the devices.** Boards show the calendar, weather, a family note and who is home. People look for those first, and the controls are there when they do.
- **Give kids and guests their own screens.** A Kid, Guest or Simple profile limits what a screen or a person can do. Kid and Guest can never control locks, the alarm, garage doors or doors. See [Who may do what](../PERMISSIONS.md).
- **Make large text easy.** Each screen and each person can have larger text, and a high-contrast theme is available.
- **Give everyone a phone view.** A phone signed in to its person shows the home board, or an away board when that person is out. The Homeframe app adds messages, widgets and quick add. See [The Homeframe app on your phone](../help/phone-app.md).
- **Let chores do the work.** A sensor can create a chore, such as emptying the dishwasher, and finishing the day's chores can switch something on, such as screen time. See [Chores the house knows about](../help/chores.md).
- **Send messages to people, not devices.** Homeframe shows a message in the room the person is in. See [Messages for people](../MESSAGES.md).

## Where something else is the better choice

- **One person does everything.** If you are the only user, Home Assistant's own dashboards may be enough. Its Home dashboard is built from your areas.
- **You need location and notifications.** Homeframe's phone app reads no location or sensors. Keep the Home Assistant app for that.

## Your first working screen

1. **Install Homeframe** as a Home Assistant add-on or with Docker: see [Install the server](../INSTALL.md).
2. **Check your rooms.** Homeframe makes one for each area. If none appear, add areas in Home Assistant first: see [Rooms and areas](../help/rooms-and-areas.md).
3. **Add the screen where the family already stands**, usually the kitchen. Open `http://<server>:8080/pair` on a tablet, type its code under Screens, then Add a screen, and pick the room. Homeframe offers the room's starter board: press **Use this board**.
4. **Give each person an account** under Rooms & people, then Accounts, so their phone shows their own board.

Then add one thing at a time: chores, a family note, the morning brief. You can see all of it first in the [live demo](https://homeframe.github.io/homeframe/demo/).

If you installed the add-on, use port 8095 (or the one the admin's home page shows) instead of 8080 in the addresses above.
