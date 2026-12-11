# Trash day

Pick the weekday your trash goes out, and the screens remind the house: from the evening before, and all of the day itself. It works with or without Home Assistant.

It is off until you pick a day. An update never turns it on.

## Set it up

1. In the admin, open **Household**, then **Countdowns**, and find **Trash day**.
   If there is no **Countdowns** tab, turn on **Countdowns** under **Features** first.
2. Under **Trash goes out on**, pick the weekday.
3. Under **Recycling**, pick one:
   - **Not collected**: the screens only mention trash.
   - **Every week**: the screens say "Trash and recycling".
   - **Every other week**: pick any date in a week when recycling does go out. Homeframe counts the weeks from there.
4. Under **Start reminding the evening before at**, keep 5:00 PM or pick another time.
5. Choose **Save**. The page says when the next pickup is and whether recycling goes with it.

## What the screens show

A line on the screen's glance, with the weather and the calendar:

- The evening before: "Trash goes out tomorrow", or "Trash and recycling go out tomorrow".
- On the day: "Trash day today", or "Trash and recycling day today".

Nothing shows on other days.

## Turn it off

Under **Trash goes out on**, pick **No trash day** and choose **Save**. You can also turn off **Trash day** under **Features**: the day you picked is kept for when you turn it back on.

## What it does not do yet

- It does not know about holidays. If a holiday moves your pickup by a day, the reminder still shows on the usual day.
- It does not make a chore. To give points for taking the bins out, add a chore under **Household**, then **Chores**, set to repeat on the same weekday. You can make it [for anyone](chores.md#a-chore-for-anyone).
