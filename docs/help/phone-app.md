# The Homeframe app on your phone

The Homeframe app has two uses. On a wall tablet it is the room's screen. On your own phone it can be **your personal app**: your own board, your day, your chores and messages to you, opened when you want it.

## Do you need it?

Optional. A phone's browser signed in to your account shows the same board (see [People](people.md)). The app adds notifications for messages to you, a home-screen widget with your next event, and a quick-settings tile such as **Goodnight**.

It is not a replacement for the Home Assistant app: it reads no location and no sensors. Whether you are home still comes from Home Assistant.

## What to install, and where

1. In Homeframe, give the person an account under **Rooms & people → Accounts**, with a home board (and an away board if you like).
2. Install the Homeframe app on the phone. On its first screen, choose **As my personal app** (a phone offers it first).
3. The app finds your server and shows a code. In the Homeframe admin, open **Screens → Add a screen → Enter the code on the screen**, type it, choose **Someone's own app** and whose it is, and pair.
4. Allow notifications if you want messages to you as notifications.

The app is then listed under that person in **Accounts**.

## What it does

- **Your board**: your home board, or your away board while you are out. It opens where you left it.
- **Today and Your chores**: your next events from your own calendars, and the chores still on your list, with **Done**.
- **Messages to you**: a message that comes to your phone (not to the screens of the room you are in) shows as a notification. With the app closed, it checks about every 15 minutes.
- **Widget**: long-press the home screen → Widgets → Homeframe → **Next event**.
- **Tile**: pull down quick settings, edit, and add **Goodnight**. Choose the scene or script it runs in the app's settings (long-press the app icon → **Settings**). It never runs anything that locks a door, opens the garage or sets the alarm.

No camera, microphone, kiosk lock or always-on screen: those are for a room's screen.

The person's permissions profile follows them onto their phone: a Kid's app can do what a Kid may, and no more.

## Switching

- **A phone or tablet on a wall instead**: the app's **Settings → Use as a screen for a room instead**, or in the admin, the screen's **Used as**. Then pick its room.
- **A wall screen as someone's own**: in the admin, the screen's **Used as** → that person's own app. On the tablet: the hidden exit's PIN → **Use as my personal app**.

Nothing pairs again.

## Common problems

- **"Choose whose app this is"**: becoming someone's own needs an account. Pick the person in the admin (the screen's **Used as**).
- **A message came late**: with the app closed, Android may wait longer than 15 minutes when the phone is idle. Opening the app shows everything at once.
- **The app says it can't reach the server**: the phone must be on your home network, or reach Homeframe through [Remote access](remote-access.md).
