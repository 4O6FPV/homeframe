# Alerts on phones (Home Assistant app)

The Home Assistant app on a phone gets Homeframe's alerts when you are away from the screens, and tells Home Assistant whether you are home.

## Do you need it?

Recommended for anyone who wants alerts away from the screens. Homeframe does not send phone notifications itself; it asks Home Assistant to.

## What to install, and where

Install the [Home Assistant app](https://companion.home-assistant.io/) on each phone and sign in to your Home Assistant. It adds a notification action called `notify.mobile_app_<phone name>`.

Then in Homeframe pick that phone wherever a feature offers one: an alert rule's **Also notify**, or a camera rule's phone. With the [Homeframe integration](homeframe-integration.md), automations can raise an alert with `notify:` and the phone notification is removed when someone dismisses the alert on a screen.

## How Homeframe finds it

Homeframe lists the `notify.mobile_app_*` actions Home Assistant has.

## Common problems

- **Nothing arrives**: test from Home Assistant first (Developer tools → Actions → `notify.mobile_app_…`). If that fails, check the app's notification permission.
- **A phone was renamed**: its action name changed. Pick it again in Homeframe; an old name fails without a message today.
