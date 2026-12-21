# OK-to-wake clock

For a child's room. A screen by the bed (a tablet, a small wall screen, a
Frame) shows a picture a child can read before they can read a clock:

- **A moon and stars**, dark and dim: it is still night. Stay in bed.
- **A sun coming up**, amber: almost time. This picture is optional.
- **A whole smiling sun**, green: it is OK to get up.

Each stage has its own shape as well as its own color, so a child who cannot
tell the colors apart reads it just the same. There are no words and no sound,
and nothing moves except one slow fade from a picture to the next.

It is off for every screen until you turn it on.

## Turn it on

In the admin, open the screen's page, then **Night and resting → OK-to-wake
clock → Show an OK-to-wake clock on this screen**, and save.

| Setting | What it does |
| --- | --- |
| **School days (Mon to Fri)** | The wake time on Monday to Friday mornings. |
| **Weekends (Sat, Sun)** | The wake time on Saturday and Sunday mornings. |
| **Moon from** | When the moon comes up in the evening. Leave it empty to start with the screen's own night (**Night from**). A screen with no night of its own needs a time here. |
| **Almost time, minutes before** | How long before the wake time the rising sun shows. 0 for none. |
| **Sun stays, minutes** | How long the sun stays up. After that the screen goes back to what it does by day. |
| **Moon brightness %** | How bright the screen is under the moon and the rising sun. It is never brighter than the screen's night brightness: the lower of the two is used. |
| **Light** | Optional: a Home Assistant light that follows the pictures. See below. |

The wake time is the morning's: Friday night ends at the weekend's time on
Saturday morning, Sunday night at the school day's time on Monday.

## On the child instead of a screen

A clock can belong to the child rather than to one screen. Under **People**, on
the child's row (tick **Kid** first for a person from Home Assistant), choose
**OK-to-wake clock → Set up**, pick **The room they sleep in** from the list,
and set the times. Then:

- Every screen in that room shows the child's clock while it rests, with no
  setting on the screen itself. A screen moved to another room stops showing it.
- A screen with its own clock turned on keeps its own.
- The moon's brightness is the screen's own (**Moon brightness %**, at most
  its night brightness). A light that follows the pictures needs a screen's own
  clock: the child's clock turns no light.
- If two children share a room, the screens show the first one's clock.
- E-ink displays and the basic view in that room say it too (below).

## E-ink displays and the basic view

They have no picture that changes by itself, so they say the clock in words,
with a moon, a rising sun or a sun beside them: "Still sleep time · up at
7 am", "Almost time to get up · 7 am", "OK to get up". On an e-ink display it is
the first line under the date (on a small display, the one line it shows); on
the basic view it sits under the date, and stays at night when the rest of the
page dims.

An e-ink display only changes when it wakes, so it wakes for the clock: just
after the moon comes on, the sun starts coming up, the sun is out and the clock
is done, even inside its night or on a low battery. That is at most four extra
wakes a night, and none when the display would have woken by then anyway. Its
**Next in** line in the admin says why ("ok-to-wake: the sun coming up at
06:45"). The times follow the clock in the hall, on the nights the clocks
change too.

The room's clock is the child's whose room it is, else the clock of a screen in
the same room.

## What the screen does

From **Moon from** until the sun's time ends, the screen rests on the clock's
picture instead of its usual resting or night face. It stays lit, dimly, even
on a screen whose night is set to **Off**.

A tap still opens the board, as on any resting screen. The picture comes back
after the screen's night idle time (a minute, unless you changed it). Turning
the screen off from Home Assistant or the admin turns it off, clock or not.

The screen works the picture out by itself from the times you set, on the
house's clock. If the server cannot be reached at the wake time, the sun still
comes up on time.

## Tied to sleep

A screen that follows a sleep signal (**Night and resting → Night follows**,
see [Bed and sleep sensors](sleep-sensors.md)) shows the moon as soon as the
signal says the room is asleep, even before **Moon from**. Getting up early
does not bring the sun early: the moon stays until the wake time. That is the
point of it.

## A light that follows

Pick a light under **Light** and it changes with the pictures: a deep amber at
night, amber when it is almost time, green when it is OK to get up. Set how
bright it is at each stage; **0 turns the light off** for that stage (the
default at night). When the sun's time ends, the light turns off.

- A light with no color takes the brightness alone.
- The light is set once, when a stage begins. If somebody changes it by hand
  afterward, it is left alone until the next stage.
- If the Homeframe server restarts in the night, the light is not touched until
  the next stage begins.
- No light is ever touched unless you pick one. This needs Home Assistant.

## Good to know

- An alarm that rings on the same screen, and its sunrise, show over the
  clock's picture.
- In Home Assistant, the screen's **Screen mode** sensor reads `black` while
  the clock has the screen, with the reason `ok_to_wake:night`,
  `ok_to_wake:almost` or `ok_to_wake:ok` in its attributes, if you want an
  automation of your own to follow the stages.
