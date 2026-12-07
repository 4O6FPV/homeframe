# The best self-hosted family hub

It depends on what you already run and what you want on the wall. If you run Home Assistant and want walls, tablets, TVs and phones to share rooms, people and alerts, Homeframe is built for that, and it is our answer. If you want only a calendar on one screen, a simpler project or a commercial display may suit you better. This page says how to choose.

![The Homeframe admin in the demo house: what needs attention, at a glance](../images/admin-home.png)

## What to compare

- **Hardware.** Does it sell a screen, or run on screens you own?
- **Money.** A purchase, a subscription, or free?
- **Where your data lives.** In the maker's cloud, or on your server?
- **License.** Open source, or free to read but limited in use?
- **Family features.** Calendar, chores, lists, meals, photos.
- **Smart home.** Does it control your house, or only show a calendar?
- **Many screens.** Can it set up and update more than one?
- **Who runs it.** A company with support, or a few volunteers?

## Where each kind of product fits

| You want | Look at |
| --- | --- |
| Buy a screen and a family calendar, with support | A commercial display such as Skylight or Hearth. See [the guide](skylight-hearth-alternative.md). |
| Your Home Assistant dashboards on a tablet | A kiosk app such as Fully Kiosk Browser, Kiosk Satellite or WallPanel, with Home Assistant's own dashboards |
| A calendar and photo wall in a browser, with no Home Assistant | One of the open-source family boards, or Homeframe's [no-Home-Assistant mode](../STANDALONE.md) |
| Walls, tablets, TVs, phones and e-ink in one system, next to Home Assistant | Homeframe |

[Competitors](../COMPETITORS.md) compares Homeframe with these and other projects, with a date, a link for each claim and each project's license. Read the license: some projects are free to read but not for every use.

## What Homeframe is

- Open source under the Apache License 2.0, with no subscription and no cloud account.
- One small server that you run at home, and one admin page for everything.
- Screens that are Raspberry Pi walls, Android tablets, phones, Android TVs and e-ink displays.
- A family hub (calendar, chores and rewards, lists, meals with Mealie, photos, a morning brief) beside your smart home.
- Works with Home Assistant, or on its own as a calendar, weather and photo display. See [Without Home Assistant](../STANDALONE.md).

## What Homeframe is not

- It is a young project. [Competitors](../COMPETITORS.md) says where other projects are ahead.
- It does not sell hardware, and it has no iPhone app yet.
- The full product needs Home Assistant. The standalone mode has no lights, locks, sensors or alerts.
- It is set up by you. If you want no setup at all, buy a finished product.

## Your first working screen

1. **Look first.** Try the [live demo](https://homeframe.github.io/homeframe/demo/) in your browser, or run `docker run --rm -p 8080:8080 ghcr.io/homeframe/homeframe-demo` and open `http://localhost:8080/admin` (user `demo`, password `homeframe-demo`).
2. **Install the server**: [Install the server](../INSTALL.md), or the Home Assistant add-on.
3. **Add a screen** by opening `http://<server>:8080/pair` on any tablet or laptop and typing its code under Screens, then Add a screen. See [Getting started](../help/getting-started.md).

If you installed the add-on, use port 8095 (or the one the admin's home page shows) instead of 8080 in the addresses above.
