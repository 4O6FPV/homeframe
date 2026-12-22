# The Homeframe app on your phone

The Homeframe app has two uses. On a wall tablet it is the room's screen. On your own phone it can be **your personal app**: your own board, your day, your chores and messages to you, opened when you want it.

## Do you need it?

Optional. A phone's browser signed in to your account shows the same board (see [People](people.md)). The app adds notifications for messages to you, a home-screen widget with your next event, and a quick-settings tile such as **Goodnight**.

It is not a replacement for the Home Assistant app: it reads no location and no sensors. Whether you are home still comes from Home Assistant.

## What to install, and where

1. In Homeframe, give the person an account under **Rooms & people → Accounts**, with a home board (and an away board if you like).
2. Install the Homeframe app on the phone. To get it from your own server, open **Screens → Add a screen → Download the app** and scan its QR code with the phone's camera (or open the link on the phone), then install the file. Android asks you to allow installs from the browser the first time. On its first screen, choose **As my personal app** (a phone offers it first).
3. The app finds your server and shows a code. In the Homeframe admin, open **Screens → Add a screen → Enter the code on the screen**, type it, choose **Someone's own app** and whose it is, and pair.
4. Allow notifications if you want messages to you as notifications.

The app is then listed under that person in **Accounts**.

## What it does

- **Your board**: your home board, or your away board while you are out. It opens where you left it.
- **Today and Your chores**: your next events from your own calendars, and the chores still on your list, with **Done**.
- **Messages to you**: a message that comes to your phone (not to the screens of the room you are in, unless it was sent to your phone or to both) shows as a notification. Tapping it opens your board and marks the message seen, so it leaves every screen at once.
- **How quickly**: with the app open, at once. For half an hour after you open or leave the app, it checks every minute or so (every few minutes after the first ten). After that, Android's job scheduler checks about every 15 minutes. There is no Google push service in the app. For notifications in seconds, link Home Assistant's app or ntfy to you under **People** (see [Messages](../MESSAGES.md)): a tap on those opens this app and marks the message seen too. **Send to the phone** there chooses which messages they bring: **Always**, **Only when away** (the default, so a message the room's screen already shows does not buzz your phone too) or **Only for urgent**. A message sent to your phone on purpose always comes.
- **Widgets**: long-press the home screen → Widgets → Homeframe:
  - **Next event**: your next event today.
  - **Your chores**: today's chores. Tap one to tick it off (tap again to undo); it shows ticked at once and on the wall within moments. Below them, **Up for grabs**: a chore for anyone, or one of someone who is away. Tap it to say you did it, and it's yours, with its points. Then **Pets**: each pet, and when and by whom it was last fed ("Fed 7:12 AM · Sam"). Tap a pet that isn't fed yet to mark it fed by you. A pet that is already fed for this meal can't be tapped there; to feed it twice or take a feeding back, use the board.
  - **Household**: who's home, any door, window or garage that's open, and your next event. A Kid's or a Guest's phone isn't told what's open.
- **Quick add**: the **+** at the bottom of your board, or long-press the app icon → **Add to list**, **Add event**, **Add task** or **Add meal**. Type it and tap **Add**. The smart defaults: a list item goes to the shopping list (the one the meal plan shops to), an event to today, the next half hour, on your own calendar (People → the person → their calendars), a task to a to-do list that keeps due dates, due today (tap **Due** for another day or **No due date**), a meal to today's dinner. Tap any of them to change it; the app remembers the list and calendar you chose last. Only what your profile allows is offered: a Kid's phone adds to lists, not to calendars (see [Permissions](../PERMISSIONS.md)). To put any of these on your home screen as an icon of its own, use **Settings → Home screen shortcuts**.
- **Send a message**: the **+** → **Message**, or a home-screen shortcut. Choose who it's for (someone in the household, or a room), write it, and tap **Send**. For a person, choose **Where they are**, **Their phone** or **Both**. **Screens** chooses exactly which screens it appears on (a wall, a tablet, a Frame or a TV) instead of the usual ones: a room's message offers that room's screens, a person's message any screen. On a screen outside the room the person is in, the words stay private until someone taps **Show** (as **Settings → Messages → Who sees the words** says). **Urgent** shows it even on screens in their night. A Kid's phone sends to people, not to rooms, and doesn't choose screens; a Guest's phone doesn't send messages.
- **Share to Homeframe**: in any app's **Share** (Photos, Files, a browser), choose **Share to Homeframe**:
  - **A YouTube or YouTube Music link** opens [Send to a screen](send-to-a-screen.md): play it on a wall screen or your speakers.
  - **Household inbox**: a photo, a PDF (a school flyer, a permission slip) or text (an email, a message, a link) goes to the [household inbox](household-inbox.md). A single link to a photo (an Immich photo, a picture on the web) is kept as a [photo by link](household-inbox.md#photos-by-link) instead of words. When your house has turned reading on, Homeframe reads it and your phone says **3 things from the school flyer**: tap it to approve, edit or reject each event, list item or meal. Nothing is added until someone approves it, and a Kid's phone approves list items but not calendar events. The file stays on your server.
  - **Show on a screen now**: a photo (not a PDF or text) on the wall, Frame or TV you pick, **For a minute** or **Until dismissed** (up to 10 minutes, or a tap on the screen). A screen in its night waits for morning unless you picked it.
- **Show a photo on a screen**: at the bottom of Quick add. Pick one of the house's albums (Pictures in the admin; Immich's albums among them), then a photo, then the screen and how long, as for a shared photo. Nothing is uploaded: the screen shows the house's own copy. It needs a connection to your house ("now" cannot wait), and away from home behind a sign-in page it works once you have signed in: it is not one of the paths the example below lets through. See [Frames](frames.md#show-a-photo-now).
- **No connection**: anything you add, share to the inbox, send as a message or tick with no connection waits on the phone and is sent, in order, when the phone is online again. It's added once, even if the app has to try more than once. If Homeframe refuses it (for example, your profile doesn't allow it), you get a notification saying so.
- **Tile**: pull down quick settings, edit, and add **Goodnight**. Choose the scene or script it runs in the app's [Settings](#settings). It never runs anything that locks a door, opens the garage or sets the alarm.

No camera, microphone, kiosk lock or always-on screen: those are for a room's screen. Quick add, the share sheet and the widgets work only on someone's own app; on a room's screen the Quick add shortcuts are turned off.

## Settings

The app's own settings: whose app it is, home screen shortcuts, the tile's scene, notifications, app updates, using the device for a room instead, and unpairing.

**Home screen shortcuts** → **Add a shortcut** puts **Add event**, **Add task**, **Add to list**, **Add meal** or **Send a message** on your home screen as an icon of its own (your launcher asks where). If you unpair the app, those icons stay but are grayed out.

- **From your board**: tap **⋮** (More), then **App settings**, the last entry.
- **From the home screen**: long-press the app icon → **Settings**.

The arrow at the top of Settings goes back to your board; so does your phone's back gesture.

**App settings** is only in someone's own app. A room's screen doesn't have it: its menu is the house's, and the way out stays the hidden exit and its PIN.

## Updates

The app updates itself from your Homeframe server. Every few hours it asks the server whether it has a newer version of the app. When it does, you get one quiet notification, and the app's [Settings](#settings) show **Update available** under **App updates**. Nothing installs until you tap **Install update** there. The app downloads the update from your server, checks that it is signed with the same key as the app you have, and hands it to Android, which asks you to confirm.

The first time, Android asks you to allow installs from Homeframe ("Install unknown apps"). Settings tells you first, then opens the right page. Turn on **Allow from this source** and come back: the update carries on.

The server offers the newest Homeframe app it holds, the one a room's tablets get. An app installed from Google Play is updated by Play instead and never asks your server.

The person's permissions profile follows them onto their phone: a Kid's app can do what a Kid may, and no more.

## Away from home

The app pairs on your home network, then follows you out. When the home address does not answer, it uses your house's public address: the first domain name under **Settings → Network → Names this server answers to** (for example `home.example.com`), always over https. It goes back to the home address when it answers again: each time you open the app, and when the phone changes network. Both use the app's own key; nothing else is stored on the phone.

The public address needs [Remote access](remote-access.md) set up: a tunnel, Tailscale, or a reverse proxy with your own domain.

**Behind a sign-in page** (single sign-on such as Authelia in front of Homeframe): the first time away, the app shows your proxy's sign-in page in the board. Sign in once there. The app's checks then use the same sign-in for as long as your proxy keeps it. When it ends, the app says "Away from home: sign in to your house once here", and you sign in again.

For checks that never need that sign-in, let the proxy pass the app's two background calls (and the **Got it** link of a Home Assistant app or ntfy notification). They are useless without the app's key. With Authelia, add this rule **above** the rule for your Homeframe name:

```yaml
access_control:
  rules:
    - domain: "home.example.com"
      resources:
        - "^/api/agent/personal$"
        - "^/api/messages/[a-f0-9]{12}/seen$"
        - "^/api/messages/[a-f0-9]{12}/opened"
        - "^/api/agent/app-update(/apk)?$"
        - "^/api/agent/personal/(quick|do|share)$"
      policy: "bypass"
    # ... then your existing rules for home.example.com (two_factor)
```

The `app-update` line lets the app check for and download its own updates away from home (see Updates); leave it out to update only at home or while signed in. The last line lets Quick add, messages, Share to Homeframe and the chores widget's ticks go out away from home without the sign-in; leave it out and they wait on the phone until you're home or signed in. All of them need the app's key, sent in a header no browser sends by itself.

Trade-off: anyone on the internet can reach those addresses (as on your home network today). Without the app's key they get "not signed in" and learn nothing. The board itself stays behind your sign-in. Details: [Proxy sign-in](../PROXY-SIGN-IN.md#the-phone-app-away-from-home).

## Switching

- **A phone or tablet on a wall instead**: the app's [Settings](#settings) **→ Use as a screen for a room instead**, or in the admin, the screen's **Used as**. Then pick its room.
- **A wall screen as someone's own**: in the admin, the screen's **Used as** → that person's own app. On the tablet: the hidden exit's PIN → **Use as my personal app**.

Nothing pairs again.

## Common problems

- **"Choose whose app this is"**: becoming someone's own needs an account. Pick the person in the admin (the screen's **Used as**).
- **A message came late**: long after you last used the app, Android may wait longer than 15 minutes when the phone is idle (battery saver, Doze). Opening the app shows everything at once. For instant notifications, use Home Assistant's app or ntfy (see [Messages](../MESSAGES.md)).
- **The app says it can't reach the server**: on your home network, check the server is up. Away from home, it needs a public address under **Settings → Network → Names this server answers to** and [Remote access](remote-access.md) to it. Open the app once on your home network after adding the name, so it learns it.
- **"Away from home: sign in to your house once here"**: your proxy's sign-in has ended. Sign in on the page the board shows, or add the bypass rule above.
- **Tapping a notification opens the board but the message stays**: the app could not reach the server at that moment. Tap **Got it** on the board.
- **"Your Homeframe server has no app update to offer"**: nobody has uploaded the tablet app to the server yet (the tablet guide under **Add a screen → Tablet** has the upload).
- **"This update is not signed with the same key as the app installed now"**: the app on the phone came from somewhere else (for example a build of your own). Uninstall it and install the server's from **Download the app**, then pair again.
