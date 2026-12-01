# Choosing your features

Homeframe does a lot, but nothing beyond the core is switched on until you ask for it. The guided setup's **What do you have?** asks about a handful of things (cameras, Plex, Music Assistant, calendars, photos, TVs, tablets, wall screens, recipes), with what Home Assistant already shows ticked, and turns on a starter set from your answers. It never turns anything off. Open **Features** in the admin to see every feature, whether it is on, and what it needs.

Plex is the media server Homeframe works with today; Jellyfin and Emby are not supported yet.

## The three tiers

- **Core** features are always on and need only Home Assistant: boards, rooms, alerts, photos, notes, night mode, the PIN and backups.
- **Recommended** features are offered under Home → Finish setting up, because most households want them and most already have what they need: weather, calendar, the shopping list, the morning brief, rules, alarms, TVs, tablets and Raspberry Pi screens.
- **Optional** features need something extra in your homelab, such as a camera recorder, a music server or a photo library. Turn them on when you have, or want, that piece.

## What each badge means

Every feature lists what it needs, with a state for each:

- **Working**: found, set up and answering.
- **Set up, not working**: Homeframe has the details but the check fails, with the reason.
- **Found, not set up**: it is in Home Assistant or on your network, but Homeframe has not been connected to it.
- **Missing**: you do not have it yet. The help link says what it is and where to get it.

A feature is **ready** when everything it needs is working, **limited** when something that improves it is missing (the badge says what you lose), and **unavailable** when something it needs is missing.

## How to choose

Start from what you want, not from the list of systems. [Install paths](install-paths.md) walks through common goals, such as "music in every room" or "camera popups on my TV", with exactly what each needs.

A few rules of thumb:

- If you already run a system (Frigate, Music Assistant, Plex, Immich, Mealie), turn on its features: Homeframe connects to it in a minute.
- An **MQTT broker** is the piece the most features need: screens in Home Assistant, camera popups, face greetings, room presence sensors. If you run Home Assistant OS, the Mosquitto add-on is a two-minute install. See [MQTT](mqtt.md).
- Turning a feature off hides it everywhere. Its tiles and settings are kept, so turning it back on restores them.
