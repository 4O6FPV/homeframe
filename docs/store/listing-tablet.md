# Play listing: Homeframe for tablets

Package `app.homeframe.tablet` · Form factors **phone and tablet** (made for
tablets on a wall or a bedside; it runs on phones too) · Free, no ads, no
in-app purchases.

| Field | Value | Limit |
| --- | --- | --- |
| App name | **Homeframe Wall Panel** | 30 (20) |
| Short description | **Turn a tablet into a calm wall panel for your home, run by your own server.** | 80 (75) |
| Category | House & Home | |
| Tags (up to 5) | Home automation, Smart home, Wall panel, Kiosk, Alarm clock | |
| Contact email | the project's public address | |
| Website | `https://homeframe.github.io/homeframe/` | |
| Privacy policy | `https://homeframe.github.io/homeframe/PRIVACY/` | |

## Full description (2,182 characters; limit 4,000)

```text
Homeframe Wall Panel turns an Android tablet into a wall screen for your house: the lights, blinds, music and cameras of the room it is in, the family calendar, chores and meals, photos when nobody is using it, and a really dark screen at night.

It is run by your own Homeframe server and Home Assistant, on your own network. No account, no cloud, no subscription.

What it does
• Shows the board you designed in the Homeframe admin, full screen, and keeps it there
• Wakes when someone walks up (optional, using the front camera, on the tablet itself)
• Follows the room's light, and moves the picture a pixel now and then to protect the screen
• Rings alarms on time, even if the server is away
• Can be a Home Assistant voice assistant in the room (optional, microphone)
• Can call the other screens in the house as an intercom (optional)
• Can count whether the room is occupied, for your automations (optional)
• Takes care of the battery of a tablet that lives on its charger

Setting up
1. Install the Homeframe server (see the website).
2. Open this app on the tablet. It finds your server by itself and shows a six-letter code.
3. In the Homeframe admin, open Screens → Add a screen and type the code.
4. Choose what the tablet may use: camera, microphone, notifications and a few settings. Every one is optional, and the app says what each is for before Android asks.

Everything is optional
The camera and microphone are off until you turn their features on in the admin. Pictures for wake-up and room counting are looked at on the tablet and never kept. Voice goes to your own Home Assistant. Nothing is ever sent to the people who make Homeframe.

Open source
Homeframe is open source (Apache-2.0). Walls, tablets, phones, TVs and e-ink displays all follow the same server, rooms, people and themes.

No server yet? Choose "Try a demo house" on the first screen: the whole app on a made-up house, with nothing to set up and nothing sent anywhere.

You need
• A Homeframe server on your home network (a Home Assistant add-on or a Docker container)
• Home Assistant for the house features
• Android 11 or later

Homeframe is not affiliated with Home Assistant or Google.
```

## What's new (first release)

```text
First release on Google Play. Set the tablet up with a code from the Homeframe admin.
```

## Graphics

| Asset | File | Size |
| --- | --- | --- |
| App icon | `graphics/icon-512.png` | 512×512 |
| Feature graphic | `graphics/feature-graphic-1024x500.png` | 1024×500 |
| Phone screenshots | `graphics/screenshots/phone-*.png` | 1080×1920 (9:16), 2–8 |
| 7-inch tablet screenshots | `graphics/screenshots/tablet7-*.png` | 1920×1200 |
| 10-inch tablet screenshots | `graphics/screenshots/tablet10-*.png` | 2560×1600 |
