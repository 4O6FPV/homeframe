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
5. Under **Holidays with no pickup**, add the days your hauler takes off (see below).
6. Choose **Save**. The page says when the next pickup is and whether recycling goes with it.

## What the screens show

A line on the screen's glance, with the weather and the calendar:

- The evening before: "Trash goes out tomorrow", or "Trash and recycling go out tomorrow".
- On the day: "Trash day today", or "Trash and recycling day today".

Nothing shows on other days.

The same line shows on [e-ink displays](eink-displays.md), under the date, and on the basic view for very old tablets. On a TV it is a line on the info card, for a TV whose editor ticked **Trash day** under **Info panel** (Screens → TVs → the TV). It is off on TVs until you tick it.

## Holidays

Most haulers run a day late in a week with a holiday. Add each holiday with no pickup under **Holidays with no pickup** (pick the date, then **Add holiday**), and choose **Save**.

- A holiday on or before your trash day, in the same week (Monday to your trash day), moves that week's pickup a day later. A Monday holiday moves a Thursday pickup to Friday.
- A holiday after your trash day, or in another week, moves nothing.
- The screens then say, for example, "Trash goes out tomorrow, moved for a holiday", and the admin says "Moved a day for a holiday." under the next pickup.
- Recycling stays with the week it belongs to, even when the holiday pushes a Sunday pickup into Monday.
- Add the day the hauler actually takes off: if a holiday falls on a weekend and is observed on Friday or Monday, add that Friday or Monday.
- Holidays more than 30 days past are let go when you next save.

Homeframe does not look holidays up anywhere: it moves the pickup only for the days you list.

## Turn it off

Under **Trash goes out on**, pick **No trash day** and choose **Save**. You can also turn off **Trash day** under **Features**: the day you picked is kept for when you turn it back on.

## What it does not do yet

- It does not look up holidays from a calendar. List them yourself (above).
- It does not make a chore. To give points for taking the bins out, add a chore under **Household**, then **Chores**, set to repeat on the same weekday. You can make it [for anyone](chores.md#a-chore-for-anyone).
