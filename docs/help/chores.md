# Chores the house knows about

Chores, routines and rewards are set up under **Household → Chores** and ticked off on any screen from the house menu. Because Homeframe knows your home, four things go further than a paper chart: a sensor can create a chore, finishing the day's chores can switch something on, an away person's chore is offered to whoever is home, and pets get a "fed" row. A chore can also be [for anyone](#a-chore-for-anyone).

Rewards go further too: [a goal to save for](#a-goal-to-save-for), [streaks](#streaks), [chores that take turns](#whose-turn-it-is) on a schedule, and optional [allowance wallets](#allowance-wallets). Each is off or invisible until you set it up.

![A child's chore chart on a wall screen: today's chores, a bedtime routine, and what they unlock](../images/chores-kid.png)

## Do you need it?

No. Chores work without any of this. Sensor chores, unlocks and "away" need Home Assistant. Rotations, pets, goals, streaks and allowance wallets work without it.

## A routine in pictures, one step at a time

A routine is a checklist in order for one person: getting ready, bedtime. For a child who cannot read yet, each step can carry a picture, and the chart can show one step at a time.

1. Household → Chores → **Add a routine** (or **Edit** on one you have), and write its steps, one a line.
2. Under **A picture for each step**, choose a picture for the steps that should have one: a built-in drawing (a toothbrush, clothes, a backpack, a book, a bed and others), or **A photo from your library**. The photos come from the albums you already have under Pictures, so a photo of your child's own toothbrush or shoes works well. Nothing is uploaded from this form.
3. To walk through it, check **Show one step at a time**.

On the chart, a step's picture shows small on its row. A routine set to one step at a time gets a **Start** button: the chart then shows one step with its picture large, the step's words and one big **Done** button. Each press of Done ticks that step and moves to the next. After the last one the chart comes back, and the routine's points are added as usual. **See every step** goes back to the list at any time, and a routine left halfway picks up at the step it was on.

Both are off until you choose them: a routine with no pictures and the box clear looks as it always has.

## Homework

Homework is a routine for one child whose steps are the subjects. It's on their chart on the days it's due, and a grown-up can check it before it counts.

1. Household → Chores → **Add homework**. It starts on **Weekdays** (Monday to Friday), after school until 7 PM, checked by a grown-up. Change any of it.
2. Under **Subjects**, write one a line: Math, Reading, Spelling. Each one is a row the child ticks off.
3. Under **How often**, pick the days it's due (**Some days** and which ones, for homework on some days only).

On the child's chart the subjects show like a routine's steps. With **A grown-up checks it before it counts** on, ticking the last subject leaves the homework **Waiting for a grown-up to check**, with a **Checked** button. On a grown-up's own phone the tap is the check; on a wall it asks for a grown-up's PIN, the same one that approves a reward. Only then is it done, and the points are added. A grown-up who ticks the last subject on their own phone has checked it. Unticking a subject later takes the points back, and it waits again.

After its end time it shows as late, through the evening, until it's done or the day ends.

## A sensor creates the chore

The dishwasher finishes, and "Empty the dishwasher" appears for whoever's turn it is.

1. Household → Chores → **Add a chore**.
2. Under **Made by**, choose **A sensor**.
3. Under **Found in your home**, pick the appliance. Homeframe looks for a dishwasher, washer, dryer, litter box or trash day by name and fills in the state that means "finished". If yours isn't listed, pick any entity and type the state (for example `clean`, `done`, or `on` for a calendar or a schedule).
4. Choose how long the person has (**Due within**). A chore that would fall due after 9:00 PM is due at 8:00 the next morning instead.

The chore appears when the entity *changes to* that state. One is open at a time: the dishwasher reporting "clean" twice makes one chore, and so does a restart of Home Assistant or Homeframe. An open chore stays on the list, marked late, until somebody does it. It is never counted as missed.

For trash day, use a calendar or a schedule helper that is `on` that day, or use an ordinary weekly chore with **Takes turns**.

## Whose turn it is

In a chore's form, tick two or more people under **Takes turns**. The chore goes round them in the order you tick them, and is on the chart of whoever has the turn. Its row says who is next. This works for sensor chores and scheduled chores.

Under **Moves on**, choose when the turn passes to the next person:

- **Each time it is done** (the default): a missed turn stays that person's turn.
- **Every day it is on**: each day the chore is scheduled belongs to the next person, done or not. A missed turn isn't owed.
- **Every week**: the same person has it all week, and it moves on each Monday.

**Swap this turn** (the chore's **More** menu) gives one turn to somebody else in the rotation. With **They trade turns** ticked, the person relieved takes the other's next turn, once, and then the usual order carries on. Without it, nobody owes a turn. **Back to the usual order** undoes a swap that hasn't happened yet.

Two people can also swap a turn on a wall or a phone: on the chart of whoever has the turn, choose **Swap turn**, then who takes it. Whoever had it takes the other's next turn. A grown-up approves it the way they approve spending points: a second tap on their own phone, or their PIN on a wall.

Tick **Pass it to the next person** to skip somebody who is away. They keep their place in the order: the turn after theirs still goes to the next person, and when they are back they come up where they always did. Away comes from the person in Home Assistant, so a kid profile is never away. Left unticked, an away person's turn stays theirs and can be offered as up for grabs (below).

### Away days

When you know ahead that someone will be away (a trip, a weekend at the other parent's), mark the days: Household → Chores, **Away days** on their row, then **From** and **To** and **Mark away**. This works for kid profiles too.

- On those days every chore that takes turns passes them over to the next person, whether or not **Pass it to the next person** is ticked. They keep their place in the order.
- A chore that goes round by the week stays its holder's week: somebody covering the day they are away does not lose their own week.
- Their own chores can be offered as up for grabs, as when Home Assistant says they are away.
- Their streak neither breaks nor grows on those days, as with a day off.

The calendar feed and the chart's "next" already count the marked days and any swap, so what they say is who will really have the turn.

## Who did it, and when

Every tick is kept as a line of history: who did the chore, when, and whose turn or chore it was if somebody else stood in. A turn that came by a swap says "swapped with" whom, and a turn somebody had because the usual person was away says who was away.

- **One chore's history**: Household → Chores, the chore's **More** menu, **History**.
- **One person's history**: **History** on their row under Household → Chores, or **Chores done** on their row under **People**.

The newest come first. Taking a tick back takes its line away too. Chores with no points have a history as well. The history keeps the last 3,000 ticks; the first time it is opened, it starts from the two weeks of days Homeframe already holds.

## Finishing chores unlocks something

Under **Finishing chores unlocks**, choose **Add a reward switch**: pick a person, the switch to turn on, and optionally a time to turn it off.

- When every chore and routine on that person's chart for the day is ticked, Homeframe turns the switch on. It shows on their chart: "Screen time is unlocked until 8:00 PM".
- At the off time, Homeframe turns it off. Chores finished after the off time unlock nothing that day.
- Taking a tick back turns the switch off again. A chore the house adds later in the day (the dishwasher finishing at 7:00 PM) doesn't take the reward away.
- If Home Assistant isn't answering, Homeframe tries again every minute.

Only a switch or a helper (an `input_boolean`) can be an unlock. A lock, the alarm, a garage door, a gate or a door is never allowed, whether by its type or by its name, and Homeframe checks again each time before it switches. Each switch is recorded in Activity.

What the switch does is up to you: a smart plug behind the console, or a helper your own automation reads to allow the TV or Wi-Fi.

## Away means up for grabs

When Home Assistant says a person is away, their chores that need doing soon are offered to everyone at home, under **Up for grabs** on the chart. Whoever taps one gets its points.

A chore is offered when it is late, due within two hours, made by a sensor, or (with no deadline) still open at 5:00 PM. Kids' profiles have no location, so they are never away. Turn this off under Household → Chores → **When somebody is away**.

## A chore for anyone

Some chores belong to nobody: take out the trash, water the plants. In a chore's form, under **For**, choose **Anyone (up for grabs)**.

- The chore is on everybody's chart, under **Up for grabs**, on the days it is scheduled.
- Whoever taps it, on a wall or on their phone, gets its points. It then shows as done on their chart.
- Taking the tick back puts it up for grabs again.
- If nobody does it by midnight, nobody missed it: no streak ends.

A chore for anyone does not take turns. While you have one, every person in the household is on the chart, so anybody can claim it.

## Pets

Add your pets under **Pets**, here or under **People** ([Pets](pets.md): meal times and the Pets fed tile are there). Each pet gets a row on the chart: tap it when you feed them, and it says "Fed at 7:12 AM by Sam". Tapping again within two hours asks first, so nobody feeds the dog twice.

To take turns, add a chore, choose the pet under **For a pet**, tick **Doing this chore feeds them**, and tick the people under **Takes turns**. Ticking the chore and tapping the pet's row do the same thing.

## A goal to save for

A person can save for one reward at a time. Their chart shows the goal under their points: a progress bar, "5 of 8", and "3 more to go".

- **A parent sets it**: Household → Chores, **Set goal** on the person's row, and pick a reward.
- **A child picks it**: tick **Let people choose their own goal on the chart** under Rewards. Each chart then has **Choose a goal**, and **Change goal** once one is set. Setting a goal for anybody also turns this on for the house.
- Changing the goal is always allowed, and nothing is spent by it.
- When the points reach the cost, the bar turns green and the chart says "Goal reached". The reward then waits like any other: a grown-up approves it on their phone, or with their PIN on a wall. Spending it clears the goal, ready for the next one. Home Assistant also gets a `homeframe_goal_reached` event ([below](#in-home-assistant)), so an automation can flash a light or send a notification.

A chart with no goals looks as it always did. With an [MQTT broker](mqtt.md), `sensor.homeframe_<person>_chores_due` gains the attributes `goal`, `goal_cost` and `goal_to_go` while a goal is set.

## Streaks

A streak is the number of days in a row a person finished everything due that day: their chores and their routines. Streaks are off until you turn them on: Household → Chores → **Streaks** → **Show streaks on the chart**. Then, from the second day, a streak shows small under the person's name on the chart: "4 days in a row".

- A day with nothing due counts neither way. A weekend with no chores doesn't break a streak or add to it.
- A one-off chore or a sensor's chore that is still open is late, not missed, so it doesn't break a streak either.
- A missed day starts the streak again, quietly. Nothing is announced, no points are taken away, and the chart never says a streak was lost. It is simply not shown until the next two days in a row.
- **A day off**: Household → Chores, **Streak** on the person's row, then **Give today off** (or tomorrow). That day neither breaks the streak nor adds to it. If they were ill yesterday and nobody said, **Give yesterday off** puts back the streak that ended yesterday.
- **Bonus points** are optional and there are none by default. Under **Streaks**, add a bonus such as 5 points at 7 days in a row. It is added once that day is over, so a tick taken back in the evening can't earn it. A streak that starts again can earn it again.
- **Set it by hand** in the same form when moving over from a paper chart.
- Untick **Show streaks on the chart** to hide them again. They are counted either way, so turning them on shows what was already done.

Homeframe counts the days it still holds from before streaks existed (up to two weeks), so a streak starts from what was already done. No bonus is paid for those days. With an [MQTT broker](mqtt.md), `sensor.homeframe_<person>_chores_due` has a `streak` attribute while a streak shows.

## Allowance wallets

A wallet keeps track of what a child is owed. It is **record keeping only**: Homeframe moves no money and connects to no bank, card or payment service. You hand the money over yourself, then mark it paid out.

Wallets are optional and per child. There are none until you add one: Household → Chores → **Allowance wallets** → **Add a wallet**. Each part of a wallet is optional too:

- **A point is worth**: what you add to the wallet for each point you trade. Points are never traded by themselves. When you and your child agree, choose **Trade points for money** in the wallet's **More** menu and type how many. Those points leave their balance and their worth is added to the wallet. It can be done at the chore chart too: see [Trading points on a wall](#trading-points-on-a-wall).
- **Allowance**: an amount added by itself every week (on the weekday you pick) or every month (on a day from 1 to 28).
- **Only if this share of chores was done**: the allowance is added only if at least that percentage of the chores and routines due since the last allowance were done. At 0 it is always added, and a period with nothing due always counts. An allowance that wasn't earned is noted in the wallet's ledger for you, as an amount of nothing with the count. The child's chart says nothing about it.

**Paid out** records that you handed over everything owed and sets the balance to zero. **Adjust** adds or takes away an amount and always needs a note ("Birthday money", "Lost library book"). The ledger under the table shows every line: earned, allowance, paid out and adjustments. Removing a wallet keeps its ledger, and anything still owed can still be paid out.

**Currency** follows the house language (US dollars for US English, pounds for British English). To choose another, pick it from the **Currency** list (by name, such as "Euro (EUR)") and press **Save currency**. Every amount in the wallets is shown in that currency, in the admin and on screens. Amounts are not converted, so choose it before you start.

**Who sees a balance**: a grown-up's phone shows every wallet, and a child signed in on their own phone sees only theirs, as "In the wallet: $4.50" on their chart. A wall can't tell who is looking at it, so walls show no balances unless you tick **Show wallet balances on wall screens**. Only an admin can change a wallet, adjust or mark a payout. Points are traded by an admin, or at the chart with a grown-up's approval (below). Each of those is recorded in Activity. Home Assistant is told nothing about wallets.

### Trading points on a wall

A child whose wallet gives points a worth (**A point is worth** above 0) gets **Trade points for money** beside their rewards on the chore chart, once they have a point to trade.

1. Tap **Trade points for money**, then type how many on the keypad (or tap **All**). The chart says what they're worth, such as "5 points = $0.50".
2. Tap **Next**. A grown-up types their PIN, the same one that approves a reward, and taps **Trade**. On a grown-up's own phone there's no PIN: the tap on **Trade** is the approval.

The points leave the balance and their worth is added to the wallet, as "Points traded" in its ledger, with the screen it was done on and the grown-up who approved it. It's also recorded in Activity. A trade can never take points below zero: asking for more than they have is refused. A child's own PIN isn't a grown-up's, so a child can't approve their own trade, and on a child's own phone they can trade only their own points. After five wrong PINs a screen waits a few minutes before it takes another. The chart shows what points are worth, never what a wallet holds, unless you tick **Show wallet balances on wall screens**.

A new wallet starts counting the day you add it: its first allowance is added on the next pay day. If Homeframe was off on a pay day, the allowance is added when it next starts, for pay days up to two weeks back.

## In Home Assistant

Homeframe fires these events, for your own automations (a phone notification when the dishwasher chore appears, for example):

| Event | When | Data |
| --- | --- | --- |
| `homeframe_chore_created` | A sensor created a chore | `chore_id`, `chore`, `person`, `entity_id`, `due` |
| `homeframe_chore_completed` | A chore was ticked | `chore_id`, `chore`, `person`, `person_name`, `points`, `balance`, `due`, `by` |
| `homeframe_routine_completed` | A routine's last step was ticked | `routine_id`, `routine`, `person`, `points`, `by` |
| `homeframe_reward_redeemed` | Points were spent | `reward_id`, `reward`, `person`, `cost`, `approved_by`, `points` |
| `homeframe_goal_reached` | A person's points reached the reward they're saving for (once; again only after it dropped back below) | `person`, `person_name`, `reward_id`, `reward`, `cost`, `points` |
| `homeframe_chores_unlocked` | An unlock switched on or off | `unlock_id`, `entity_id`, `person`, `on` |
| `homeframe_pet_fed` | A pet's row was tapped | `pet_id`, `pet`, `person`, `by` |

Each person also has `sensor.homeframe_<person>_points` and `sensor.homeframe_<person>_chores_due` when an [MQTT broker](mqtt.md) is connected.

## Common problems

- **The chore never appears**: the state you typed doesn't match what the entity reports. Open the entity in Home Assistant, run the appliance, and copy the state it shows when finished. Upper and lower case don't matter.
- **The chore appeared for the wrong person**: it goes to whoever is next in **Takes turns**; with nobody ticked, to the person under **For**.
- **Nothing is offered when someone leaves**: the person needs a device that tracks home and away. See [People](people.md).
- **The allowance wasn't added**: check the wallet's ledger. A line that says "Allowance not added" gives the count of chores done against the share you asked for.
- **A wall doesn't show a wallet**: walls show balances only when **Show wallet balances on wall screens** is ticked.
- **The switch I want isn't listed**: it is not a switch or a helper, or its name says it is a lock, an alarm, a garage, a gate or a door.
