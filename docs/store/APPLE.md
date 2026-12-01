# iPhone and iPad

There is no iOS app. Two ways to cover Apple devices:

## A. The web app, added to the Home Screen (today)

Open the panel in Safari, **Share → Add to Home Screen**. It runs full screen
as a web app; Homeframe's panel is already a web page, and pairing by code
(`/pair`) needs no typing on the iPad.

- **Kiosk:** iPadOS *Guided Access* (Settings → Accessibility) locks the iPad to
  it, with a passcode to leave; *Auto-Lock: Never* keeps it awake.
- **Works:** the whole panel, touch, themes, the screensaver, alerts while it
  is open, the Screen Wake Lock API.
- **Doesn't:** anything in the background (iOS suspends web apps), waking the
  screen from the server, face wake and occupancy (no camera in the background),
  the voice satellite, alarms that ring with the app closed, battery care.
- **Cost:** nothing; no review, no account fees, no build.

## B. A thin iPad kiosk app (later)

A SwiftUI shell around `WKWebView` on `/panel`, with the native parts the
web cannot do: pairing by code, local-network permission, screen brightness,
idle timer off, and later face wake (Vision) and an alarm (local
notifications).

- **Review risk:** App Store guideline 4.2 (minimum functionality) rejects
  apps that are only a website; the native parts above are what get it
  through. Reviewers need a demo (the same "Try a demo house" the Android
  apps need).
- **Real kiosk** (Single App Mode, no Home button) needs the iPad
  **supervised** through Apple Configurator or an MDM: fine for enthusiasts,
  not for the non-technical install base.
- **Cost:** a Swift codebase to keep, an Apple review on every update,
  TestFlight for betas; about two to three weeks for a first version.

## Recommendation

**A now, B only when there is demand.** The web app already gives an iPad
everything a wall panel shows; what it cannot do (background wake, camera,
voice) is what the Android app and the Pi exist for, and the docs can say so
plainly ("For a wall panel that wakes itself, use an Android tablet or a Pi;
an iPad works as a panel you open"). Revisit B after the Android apps are on
Play, if GitHub discussions show iPad owners asking for wake-on-approach or
alarms. Nothing to build now; the one useful step is a help article for A
(Add to Home Screen + Guided Access).
