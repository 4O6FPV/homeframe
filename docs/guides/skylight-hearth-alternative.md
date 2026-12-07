# A self-hosted alternative to Skylight or Hearth

Homeframe is a free, self-hosted family calendar, chore chart, list and photo display that runs on a server in your home and on screens you already own. It has no subscription and no cloud account. It is a different kind of product from Skylight or Hearth, though: you bring the hardware and set it up yourself. If you want to buy one box, plug it in and be done, buy the box.

![The kitchen wall screen from the demo house: the day's events, a family note, weather and the room's controls](../images/hero-wall.png)

## What Skylight and Hearth are

Skylight and Hearth are commercial wall displays for family calendars, chores and lists. They come with their own screen and a companion app, they run on the maker's cloud, and some features sit behind a paid plan. Check their sites for what costs what today. They are the reference point for families who do not want to think about technology, and they do that job well.

## What Homeframe gives you instead

- **A family calendar.** A color for each person. It reads Google, Microsoft 365, iCloud, Nextcloud and other CalDAV calendars. See [Calendars](../help/calendars.md) and [Without Home Assistant](../help/without-home-assistant.md).
- **Chores and rewards.** Kids' profiles, chores that take turns, and an adult approves points. See [Chores the house knows about](../help/chores.md).
- **Lists, notes and countdowns.** A shopping list and a to-do list, a family note on every screen, and birthdays and trips as countdowns. See [Shopping and to-do lists](../help/todo-lists.md).
- **Meals.** A meal plan and recipes, if you run [Mealie](../help/mealie.md). Homeframe has no meal planner of its own.
- **Photos when nobody is using the screen.** Uploads, shared iCloud albums or [Immich](../help/immich.md).
- **A morning brief** with the weather, events, countdowns and notes.
- **Flyers and emails to events, with a review step.** Share a photo or forward an email to the [household inbox](../help/household-inbox.md), and Homeframe proposes events and list items. Nothing is added until someone approves it. It needs an AI service that you provide: Home Assistant's AI Task, or an AI server of your own.
- **Kid, guest and simple screens**, so a child's tablet only does what you allow. See [Who may do what](../PERMISSIONS.md).

Everything is off until you connect it. There is no Homeframe account.

## Where Skylight or Hearth is the better choice

- **You want it finished on day one.** You buy a display, plug it in and sign in. With Homeframe you install a server and set up each screen.
- **You want one number to call for support.** Homeframe is open source and community supported.
- **Someone in the house needs an iPhone app.** Homeframe has an Android app. On an iPhone you can open Homeframe in the browser. An iPhone app is on the [roadmap](../ROADMAP.md).
- **You have no always-on computer.** Homeframe needs a small server at home, such as a Raspberry Pi, a mini PC, a NAS or the machine that runs Home Assistant.

## Other open-source projects

Homeframe is not the only free option. [Competitors](../COMPETITORS.md) compares it with other open-source family boards and wall displays, with each project's license. Some well-known ones are free to read but not free for every use, so check the license before you build on one.

## Your first working screen

You need a server, one screen and about ten minutes. You do not need Home Assistant.

1. **Look first, if you like.** Run the demo with `docker run --rm -p 8080:8080 ghcr.io/homeframe/homeframe-demo`, then open `http://localhost:8080/admin` and sign in as `demo` with the password `homeframe-demo`. It is the real server with a made-up family. See [Try the demo](../DEMO.md).
2. **Install the server** on an always-on machine with Docker, as in [Install the server](../INSTALL.md), then open `http://<server>:8080/admin` and make your account.
3. **Answer "No, not yet"** when the guided setup asks whether you use Home Assistant. Add your weather town and your calendars' links. The steps are in [Without Home Assistant](../STANDALONE.md).
4. **Add a screen.** On any tablet, phone or laptop, open `http://<server>:8080/pair` in its browser. It shows a code. In the admin, go to Screens, then Add a screen, type the code and press **Pair**. The screen shows its board straight away. See [Add a screen](../ADD-A-SCREEN.md).

For a screen worth hanging on the wall, see [Hardware guide](../help/hardware-guide.md) and [Raspberry Pi wall screens](../help/raspberry-pi.md).

## What Homeframe does not do

- It does not sell or ship hardware.
- It has no iPhone app yet.
- Without Home Assistant, there are no lights, locks, sensors or alerts. Those need Home Assistant. See [Without Home Assistant](../STANDALONE.md).
- Its meal plan needs Mealie, and reading flyers needs an AI service you provide.

If you installed the add-on, use port 8095 (or the one the admin's home page shows) instead of 8080 in the addresses above.
