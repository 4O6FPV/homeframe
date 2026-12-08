# Parity checklist: what people ask of screens around the home

What households keep asking for from wall tablets, Pi kiosks, family boards,
TV overlays, photo frames and e-ink, set against what Homeframe does today.
It complements the [roadmap](ROADMAP.md): the roadmap says what we plan, this
page says what the community asks for and where each ask stands.

**Sources (December 2026):** the Home Assistant community forum (the Month of
"What the heck?!" 2026 listing and long-running dashboard, kiosk and family
board threads), and the most-reacted issues of Magic Frame, Panel Assistant,
Kiosk Satellite, TouchKio, FreeKiosk, kiosk-mode, browser_mod, LaraPaper
(TRMNL), Tesserae and ImmichFrame. Reddit could not be read for this sweep.
"How often" is a signal, not a survey: views, posts and reactions where the
page shows them, otherwise how many separate threads or projects raise it.

**Status:** **Has it** means it ships today; **Partly** names what is missing;
**Missing** means not started. An issue number means the gap is tracked.

## Family and everyday use

| Ask | How often | Homeframe | Issue |
|---|---|---|---|
| A photo frame when nobody is using the screen, with the clock and weather | Very often: the WallPanel thread, 192k views and 519 posts ([forum](https://community.home-assistant.io/t/449857)); Album Slideshow, 4.5k views ([forum](https://community.home-assistant.io/t/996986)); [Magic Frame #121](https://github.com/jeremiaa/magic-frame/issues/121) | Has it: resting screens with Immich albums and memories, on walls, tablets and TVs | — |
| Photo frame controls: videos, two portraits side by side, leave people out, landscape/portrait only, shuffle or date order | Often: ImmichFrame's top requests, [#183](https://github.com/immichFrame/ImmichFrame/issues/183) (20 reactions), [#46](https://github.com/immichFrame/ImmichFrame/issues/46) (19), [#438](https://github.com/immichFrame/ImmichFrame/issues/438) (16), [#248](https://github.com/immichFrame/ImmichFrame/issues/248) (10), [#142](https://github.com/immichFrame/ImmichFrame/issues/142) (8) | Partly: every photo shows once per round, but in the same order each round; no videos, pairing, people filter or orientation filter | [#55](https://github.com/homeframe/homeframe/issues/55) |
| A Skylight-style family calendar: a color per person, add events from the wall | Very often: DIY Family Calendar, 158k views and 415 posts ([forum](https://community.home-assistant.io/t/844830)); Skylight Calendar Card, 16k views ([forum](https://community.home-assistant.io/t/981221)) | Has it: agenda, day, week and month views, a color per calendar, adding and editing events on the wall, repeating events (this one or this and following), school and team feeds in their own color, all-day events in a band, the day's dinner | [#43](https://github.com/homeframe/homeframe/issues/43) (sign-in calendars), [#129](https://github.com/homeframe/homeframe/issues/129) |
| Calendar gaps on the wall: a legend, people side by side, calendar toggles, bars in the month view | Often: at least six Month of WTH 2026 threads ([1](https://community.home-assistant.io/t/1030910), [2](https://community.home-assistant.io/t/1034754), [3](https://community.home-assistant.io/t/1033105)); [Magic Frame #122](https://github.com/jeremiaa/magic-frame/issues/122) | Has it: a legend, people side by side and a filter by person on the wall, remembered per screen; a month of bars in each person's color, an event of several days one bar, a shared event once | [#57](https://github.com/homeframe/homeframe/issues/57), [#81](https://github.com/homeframe/homeframe/issues/81) |
| A kids' chore and reward board, with grown-up approval | Often: KidsChores, 18.6k views and 143 posts ([forum](https://community.home-assistant.io/t/849869)); five more 2025–2026 family-board projects | Has it: chores, routines, rewards, kids' profiles, approvals | — |
| Chores and reminders every other week, or every few weeks (bin day) | Sometimes: Month of WTH 2026 "repeat every N weeks" ([forum](https://community.home-assistant.io/t/wth-cant-a-time-trigger-repeat-every-other-week-every-n-weeks/1037265)) | Has it: a weekly chore or routine can repeat every 2, 3 or 4 weeks (added in this sweep) | — |
| Meal plan and recipes | Sometimes: [Magic Frame #143](https://github.com/jeremiaa/magic-frame/issues/143); HA Family Hub asks for Grocy | Has it: Mealie meal plan, recipes and cook mode | — |
| Quick add to the shopping or to-do list from the wall | Sometimes: three Month of WTH 2026 threads ([forum](https://community.home-assistant.io/t/1037431), [forum](https://community.home-assistant.io/t/1036426)) | Has it: lists on every screen, with an on-screen keyboard on Pi touchscreens | — |
| Visible timers on kitchen screens: several, named, pause and cancel | Often: "can't we see timers set by voice", all seven repliers agree ([forum](https://community.home-assistant.io/t/1031095)); one-off timers, 698 views ([forum](https://community.home-assistant.io/t/1030887)) | Has it: kitchen timers from any screen, and Home Assistant timers as tiles | — |
| Music and Now Playing on the kitchen tablet | Sometimes: HOMEii Flow, 203 posts ([forum](https://community.home-assistant.io/t/1008729)); [Magic Frame #57](https://github.com/jeremiaa/magic-frame/issues/57) | Has it: Music Assistant on every screen, whole-home music | — |
| Free "paper to calendar" import (photo of a flyer becomes events) | Sometimes: the headline of Skylight's and Hearth's paid tiers | Missing | [#52](https://github.com/homeframe/homeframe/issues/52) |

## People, permissions and notifications

| Ask | How often | Homeframe | Issue |
|---|---|---|---|
| Kid, guest and grandparent permissions; a locked-down family view | Very often: the WTH 2026 RBAC thread, 4,348 views and about 217 votes ([forum](https://community.home-assistant.io/t/wth-cant-i-control-what-other-users-can-access-rbac/1030886)) | Has it: Kid, Guest and Simple profiles per screen and per person, enforced on the server; never locks, garage or alarm for Kid or Guest ([PERMISSIONS.md](PERMISSIONS.md)) | [#50](https://github.com/homeframe/homeframe/issues/50) |
| A different default board and theme per device | Often: WTH 2026, 18 likes ([forum](https://community.home-assistant.io/t/1033505)); custom-sidebar, 310 posts; HA frontend [#18626](https://github.com/home-assistant/frontend/issues/18626) (96 comments) | Has it: each screen shows its room's board, with a theme per house, room or screen | — |
| Notify people, not devices; a display and TV channel | Very often: "Notifying people is hard", 85 replies and 3,414 views ([forum](https://community.home-assistant.io/t/wth-notifying-people-is-hard/1030879)) | Partly: alerts reach the occupied rooms and TVs; no person-addressed notify target yet | [#48](https://github.com/homeframe/homeframe/issues/48) |
| Doorbell camera full screen on the panel, closing by itself | Often: at least five threads ([forum](https://community.home-assistant.io/t/401331), [forum](https://community.home-assistant.io/t/763369)); [Magic Frame #41](https://github.com/jeremiaa/magic-frame/issues/41) | Has it: camera popups in the occupied rooms, on walls, tablets and TVs | — |
| Two-way intercom on the panel | Often: SIP client card, 788 posts ([forum](https://community.home-assistant.io/t/346151)) | Has it: intercom between screens and phones | — |
| The panel as a voice assistant | Often: Voice Satellite Card, DashVoice, Dashie, WallDock; Android app's wake-word request, 136 reactions ([#4201](https://github.com/home-assistant/android/issues/4201)) | Has it: wake word and Assist on the tablet app | — |
| Large text and a simple mode for older relatives | Sometimes: [forum](https://community.home-assistant.io/t/has-anyone-created-a-dashboard-for-wallmount-with-large-text-and-icons/857648) | Has it: text size per screen and per person, a high-contrast theme | — |

## Screens that look after themselves

| Ask | How often | Homeframe | Issue |
|---|---|---|---|
| Keep working after a Home Assistant update | Very often: kiosk-mode broke in 2025.10, 2026.2, 2026.3 and 2026.6 ([#557](https://github.com/NemesisRE/kiosk-mode/issues/557), 66 comments; [#552](https://github.com/NemesisRE/kiosk-mode/issues/552), 12 reactions); browser_mod's top issues ([#566](https://github.com/thomasloven/hass-browser_mod/issues/566), 29 reactions) | Has it: Homeframe draws its own screens and does not use Home Assistant's frontend | [#49](https://github.com/homeframe/homeframe/issues/49) (a public promise) |
| Screen off at night or on a schedule, wake on motion or presence | Very often: asked in every kiosk project ([forum](https://community.home-assistant.io/t/1024478), [forum](https://community.home-assistant.io/t/1011749)); [Panel Assistant #6](https://github.com/panel-assistant/ha-integration/issues/6); [TouchKio #177](https://github.com/leukipp/touchkio/issues/177) | Has it: night, resting and wake rules per screen; real backlight off on Pi and tablets | — |
| Go back to the home board after a few minutes without a touch | Often: WTH 2026 ([forum](https://community.home-assistant.io/t/1036022)); Magic Frame users ([forum](https://community.home-assistant.io/t/1011749)); [Panel Assistant #16](https://github.com/panel-assistant/ha-integration/issues/16) | Partly: pages close when the screen rests; an awake screen stays where it was left | [#56](https://github.com/homeframe/homeframe/issues/56) |
| Recover by itself after a Wi-Fi drop or a freeze | Often: Magic Frame users ([forum](https://community.home-assistant.io/t/1011749)); [Tesserae #270](https://github.com/dmellok/tesserae/issues/270); WallPanel's open requests | Has it: offline page retries, the tablet app's hang watch, the Pi agent finds the server again | — |
| Reload or restart one screen from far away | Sometimes: [FreeKiosk #223](https://github.com/RushB-fr/freekiosk/issues/223); TouchKio threads | Has it: **Reload page** in the screen's menu (added in this sweep), restart over USB power, reload from Home Assistant | — |
| Drive a screen from automations: show a board, brightness, screensaver | Often: WTH 2026 ([forum](https://community.home-assistant.io/t/1034546)); browser_mod, 2,766 posts; [Panel Assistant #16](https://github.com/panel-assistant/ha-integration/issues/16), [#17](https://github.com/panel-assistant/ha-integration/issues/17) | Has it: MQTT entities (navigate, reload, brightness, screen and screensaver switches) and the `homeframe.display` service | [#21](https://github.com/homeframe/homeframe/issues/21) (a screen device type) |
| A swollen battery from a tablet that is always plugged in | Often: [forum](https://community.home-assistant.io/t/ha-dashboard-on-android-tablet-battery-bloated-use-capacitor-and-a-diode-to-trick-a-tablet-into-booting-off-usb-with-no-battery/828984) | Has it: battery care between about 40 and 80 percent | — |
| Brightness for HDMI monitors on a Pi, and brightness that follows the room | Sometimes: [TouchKio #101](https://github.com/leukipp/touchkio/issues/101) (11 comments), [#126](https://github.com/leukipp/touchkio/issues/126); [FreeKiosk #92](https://github.com/RushB-fr/freekiosk/issues/92) | Partly: tablets follow their light sensor (beta, #29), and a tablet or a Pi screen with a backlight can follow a Home Assistant light sensor, number or light instead (#85); Pi HDMI monitors use the display driver only | [#59](https://github.com/homeframe/homeframe/issues/59) |
| Fast on cheap, old tablets | Often: [forum](https://community.home-assistant.io/t/1033571); [Kiosk Satellite #8](https://github.com/jxlarrea/kiosk-satellite/issues/8); HA frontend [#54524](https://github.com/home-assistant/frontend/issues/54524) | Has it: Homeframe's own light renderer, with performance tiers per device | — |
| Icons and fonts that work with no internet | Sometimes: [Magic Frame #148](https://github.com/jeremiaa/magic-frame/issues/148) | Has it: fonts and icons are bundled | — |
| A dark start-up screen (no white flash at night) | Sometimes: HA frontend [#5394](https://github.com/home-assistant/frontend/issues/5394), 49 reactions | Mostly: walls, tablets and TVs start dark; the Pi's browser launch frame is not checked yet | — |

## Devices and setup

| Ask | How often | Homeframe | Issue |
|---|---|---|---|
| A real kiosk without third-party apps (lock the tablet to the board) | Often: two WTH 2026 threads ([forum](https://community.home-assistant.io/t/1035099)); about ten new Fully Kiosk alternatives in 2026; [Kiosk Satellite #219](https://github.com/jxlarrea/kiosk-satellite/issues/219) | Has it: the tablet app is the home app, installed from the admin | [#16](https://github.com/homeframe/homeframe/issues/16) (Play Store) |
| Plug a screen into a Pi and boot straight into the board | Often: HAOS minimal desktop, 461 views ([forum](https://community.home-assistant.io/t/1035589)); Pi touch-display kiosk, 168 posts ([forum](https://community.home-assistant.io/t/821196)) | Has it: the Pi image and the screen agent | [#33](https://github.com/homeframe/homeframe/issues/33) (Pi Imager listing) |
| Use the screens and phones you already have, including iPads | Often: hardware threads, for example ThinkSmart View, 1,400+ replies ([forum](https://community.home-assistant.io/t/is-this-the-perfect-standalone-tablet-for-ha/658422)) | Has it: iPads and any browser as screens (no screen-off); the FAQ now answers iPad and Fire tablet questions | [#27](https://github.com/homeframe/homeframe/issues/27) |
| Keep the screens they already run another kiosk app on | Often: the 2026 kiosk-app sprawl; ha-panel-fleet exists only for this | Has it: Fully Kiosk, FreeKiosk, Kiosk Satellite, Panel Assistant, TouchKio and WallPanel screens are adopted as they are ([ADOPT-KIOSKS.md](ADOPT-KIOSKS.md)); Panel Assistant cannot show a board, WallPanel cannot turn its screen off, Kiosk Satellite needs its remote admin password to be sent a board (or the board set by hand) and keeps its own voice and speaker | [#51](https://github.com/homeframe/homeframe/issues/51), [#84](https://github.com/homeframe/homeframe/issues/84) |
| Cheap small ESP32 or in-wall touchscreens per room | Often: GUITION 4-inch, 1,165 posts ([forum](https://community.home-assistant.io/t/729271)); ESP Screens, 114 posts ([forum](https://community.home-assistant.io/t/1025191)) | Missing: ESPHome is used for e-ink only | [#58](https://github.com/homeframe/homeframe/issues/58) |
| HA controls and notifications over any TV app | Often: QuickBars, 19.9k views and 218 posts ([forum](https://community.home-assistant.io/t/920989)) | Has it: the TV app's home screen, camera picture-in-picture and announcements | — |
| E-ink status displays, including Kindle and color panels | Sometimes: two 2026 threads ([forum](https://community.home-assistant.io/t/1009373), [forum](https://community.home-assistant.io/t/1023913)); [LaraPaper #47](https://github.com/usetrmnl/larapaper/issues/47) (38 reactions) | Partly: TRMNL and ESPHome panels in grayscale (beta); no Kindle or color | [#24](https://github.com/homeframe/homeframe/issues/24) |
| Install it from inside Home Assistant | Sometimes: [Magic Frame #25](https://github.com/jeremiaa/magic-frame/issues/25) (8 reactions, its most-reacted) | Has it: the add-on and the integration | [#32](https://github.com/homeframe/homeframe/issues/32) (Marketplace listing) |
| Single sign-on (OIDC) for the admin and phones | Rarely in this sweep: [Magic Frame #55](https://github.com/jeremiaa/magic-frame/issues/55) | Partly: sign-in through a proxy header (Authelia, Authentik) | — |

## Language and look

| Ask | How often | Homeframe | Issue |
|---|---|---|---|
| Other languages, and docs in them | Sometimes: WTH 2026, docs only in English, 192 views ([forum](https://community.home-assistant.io/t/wth-why-is-the-documentation-only-available-in-english/1035075)); [Magic Frame #7](https://github.com/jeremiaa/magic-frame/issues/7); [Tesserae #279](https://github.com/dmellok/tesserae/issues/279) | Partly: US and British English, some Arabic | [#25](https://github.com/homeframe/homeframe/issues/25), [#54](https://github.com/homeframe/homeframe/issues/54) |
| A language per screen in bilingual homes | Sometimes: WTH 2026 ([forum](https://community.home-assistant.io/t/1035068)); Magic Frame users ([forum](https://community.home-assistant.io/t/1011749)) | Partly: per house, per person (admin and phone) or the device's own; not per wall | [#60](https://github.com/homeframe/homeframe/issues/60) |
| Text that fits small panels; long names on more than one line | Sometimes: [Magic Frame #8](https://github.com/jeremiaa/magic-frame/issues/8); WTH 2026 ([forum](https://community.home-assistant.io/t/1036689)) | Has it: text size per screen; tiles sized by the board | [#53](https://github.com/homeframe/homeframe/issues/53) (typography) |
| Calm, glanceable boards instead of a "settings page" | Often: "Are we thinking about wall tablets the wrong way?" ([forum](https://community.home-assistant.io/t/are-we-thinking-about-wall-tablets-the-wrong-way/1019690)); Dashboard Studio ([forum](https://community.home-assistant.io/t/i-got-tired-of-my-wall-tablets-looking-like-a-settings-page-so-i-built-my-own-dashboard/1034832)) | Has it: room boards with a few controls, the ambient resting screen, alerts only when they matter | — |
| Your own tiles, shared with others | Often: Bubble Card modules, 300+ LaraPaper recipes, [Magic Frame #149](https://github.com/jeremiaa/magic-frame/issues/149) | Partly: board and theme gallery; no tile SDK | [#42](https://github.com/homeframe/homeframe/issues/42) |

## Asked for, not tracked yet

These came up, but too rarely in this sweep to file on their own. They are
here so the next sweep can count them again.

- **Weather radar tile.** Not seen in the forum sample; a web page tile can show a radar site today.
- **Alarm keypad with a code.** Boards arm and disarm; a panel that needs a code shows Home Assistant's error.
- **Bin day on the board.** The morning brief has a bins line, but nothing fills it yet (for example from Waste Collection Schedule).
- **Import from Lovelace dashboards or Magic Frame views.**
- **A one-click remote access tunnel.** Remote access is documented (reverse proxy, Tailscale, Cloudflare Tunnel), not guided.
- **The morning brief as text** (a notification or message), as Magic Frame's Digests do.
- **Several web pages rotating on one screen** ([TouchKio #45](https://github.com/leukipp/touchkio/issues/45)); a single web page tile exists.
- **Pi screen rotation changed after setup**, and from Home Assistant ([TouchKio #6](https://github.com/leukipp/touchkio/issues/6)); today it is chosen at install.
