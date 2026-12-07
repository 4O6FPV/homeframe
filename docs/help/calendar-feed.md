# Calendar on your phone

Homeframe's calendar in your phone's own calendar app: a private link that Apple Calendar, Google Calendar, Outlook and others subscribe to. One link for the whole household, or one for each person. It is read-only: the phone shows the events and cannot change them.

## Do you need it?

Optional, and off until you turn it on. It is for seeing the family's plans in the calendar app you already use, without opening Homeframe.

## Turn it on

In the admin: **People** → **Calendar on your phone**.

1. Turn on **Calendar links**.
2. Press **Make a link** beside **Whole household** or beside a person.
3. Press **Copy link**. The link is shown only once. If you lose it, press **Reset link** for a new one.

## What is in it

- **Whole household**: the calendars your boards show (on the resting screen, the window and calendar tiles), and those of anyone whose morning brief shows on every screen. It is what the screens in the house already show. A calendar that is one person's own and only on a calendar tile is left out until you choose it.
- **Choosing them yourself**: under **Calendars on the whole household's link**, tick the calendars the household link should have. A calendar that is someone's own says whose, so you do not share it by accident. **Use what the screens show** goes back to the list above. The change is on the link at once.
- **A person**: the household's calendars and that person's own (People → their calendars). Nobody else's own calendar is in it. A child's link works the same way.
- Events with words you chose to hide (Look → Calendar) are left out, as on the screens.
- Each day's dinner from the [meal plan](mealie.md), as an all-day event, when you plan meals.
- Shift rotations (People → a person → Shift rotation), as all-day events: "Nights" for four days, then "Off". The whole household's link has the rotation of anyone whose own calendar is one the household sees, as the family calendar does, with their name in front ("Alex: Nights"). A person's link has those and their own.
- Chores, as all-day events on the day they are due, for the next two weeks, when Chores is turned on. The whole household's link has everyone's, with whose each one is ("Chore for Sam: Feed the cat"). A person's link has only their own. For a chore that takes turns, only the next turn is anyone's yet, so later days show the chore without a name, on the links of everyone it goes round. Chores started by a sensor have no day and are not in it.
- Events from the past week to about 12 weeks ahead. All-day events, such as birthdays, holidays and trips, reach about 13 months ahead, so a yearly birthday shows next year too. A repeating event shows each time it happens in that window; the link does not carry "repeats every year" itself, because the calendars do not tell Homeframe the rule.

The words Homeframe adds ("Dinner:", "Chore:") and the household calendar's name are in the household's language. Event titles, chore names and shift names stay as you wrote them.

A calendar app does not show the same chore or shift twice when it reads the link again, and it cannot tick a chore off: do that on a screen or in Homeframe on your phone.

## Add it in Apple Calendar

**iPhone or iPad**

1. Open **Calendar** and tap **Calendars** at the bottom.
2. Tap **Add Calendar** → **Add Subscription Calendar**.
3. Paste the link and tap **Subscribe**, then **Add**.

**Mac**

1. In Calendar, choose **File** → **New Calendar Subscription…**.
2. Paste the link and click **Subscribe**.
3. Set **Auto-refresh** to **Every hour** or less, and click **OK**.

## Add it in Google Calendar

On a computer (the phone app cannot add a link, but shows the calendar once it is added):

1. Open calendar.google.com.
2. Beside **Other calendars**, press **+** → **From URL**.
3. Paste the link and press **Add calendar**.

Google reads the link from its own servers, so Homeframe has to be reachable from the internet at the address in the link ([Remote access](remote-access.md)). Make the link while you have the admin open at that address, so the link starts with it. Google reads a link only every several hours, sometimes once a day; Homeframe cannot make it read sooner.

## Keep the link private

Anyone who has the link can read that calendar, without signing in. Treat it like a password: send it only to the person it is for.

- **Reset link** makes a new link. The old one stops working at once, on every phone that uses it, and those phones need the new link.
- **Remove** takes a link away without making a new one.
- Turning **Calendar links** off stops every link until you turn it on again.

## Common problems

- **The phone says the calendar cannot be found**: the link was reset or removed, or Calendar links is off. Make a new link and add it again.
- **It works at home but not away**: the link starts with your home network's address. Open the admin at the address you use away from home, reset the link there, and add the new one.
- **A new event is not on the phone yet**: the calendar app decides how often it reads the link. Apple Calendar can be set to every 5 minutes; Google takes hours. Homeframe itself reads your calendars again every 5 minutes (every 6 hours for all-day events more than 12 weeks away).
- **An event is missing**: it is on a calendar that is not in this link (see "What is in it"), it has a hidden word in its title, or it is more than 12 weeks away (13 months for an all-day event). An all-day event more than 12 weeks away that you just added can take up to 6 hours to show.
- **A calendar was deleted**: a calendar that no longer exists is left out of the link, and the rest of the link keeps working. Under **Calendars on the whole household's link** it says "no longer exists"; untick it. A calendar that still exists but cannot be read just now is different: the phone is told to try again later, so it keeps the events it has.
- **A chore is missing**: Chores is off under Features, the chore is paused or started by a sensor, it is more than two weeks away, or it belongs to someone else and this is a person's link.
- **Events vanished from the phone for a while**: if Homeframe cannot read your calendars, it tells the phone to try again later and does not send an empty calendar. Some calendar apps hide a calendar they cannot refresh until the next try works.
