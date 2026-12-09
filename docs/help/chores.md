# Chores the house knows about

Chores, routines and rewards are set up under **Household → Chores** and ticked off on any screen from the house menu. Because Homeframe knows your home, four things go further than a paper chart: a sensor can create a chore, finishing the day's chores can switch something on, an away person's chore is offered to whoever is home, and pets get a "fed" row.

![A child's chore chart on a wall screen: today's chores, a bedtime routine, and what they unlock](../images/chores-kid.png)

## Do you need it?

No. Chores work without any of this. Sensor chores, unlocks and "away" need Home Assistant. Rotations and pets work without it.

## A sensor creates the chore

The dishwasher finishes, and "Empty the dishwasher" appears for whoever's turn it is.

1. Household → Chores → **Add a chore**.
2. Under **Made by**, choose **A sensor**.
3. Under **Found in your home**, pick the appliance. Homeframe looks for a dishwasher, washer, dryer, litter box or trash day by name and fills in the state that means "finished". If yours isn't listed, pick any entity and type the state (for example `clean`, `done`, or `on` for a calendar or a schedule).
4. Choose how long the person has (**Due within**). A chore that would fall due after 9:00 PM is due at 8:00 the next morning instead.

The chore appears when the entity *changes to* that state. One is open at a time: the dishwasher reporting "clean" twice makes one chore, and so does a restart of Home Assistant or Homeframe. An open chore stays on the list, marked late, until somebody does it. It is never counted as missed.

For trash day, use a calendar or a schedule helper that is `on` that day, or use an ordinary weekly chore with **Takes turns**.

## Whose turn it is

In a chore's form, tick two or more people under **Takes turns**. The chore goes round them in that order and moves on each time it is done. A missed turn stays that person's turn. This works for sensor chores and scheduled chores.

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

## Pets

Add your pets under **Pets**. Each pet gets a row on the chart: tap it when you feed them, and it says "Fed at 7:12 AM by Sam". Tapping again within two hours asks first, so nobody feeds the dog twice.

To take turns, add a chore, choose the pet under **For a pet**, tick **Doing this chore feeds them**, and tick the people under **Takes turns**. Ticking the chore and tapping the pet's row do the same thing.

## In Home Assistant

Homeframe fires these events, for your own automations (a phone notification when the dishwasher chore appears, for example):

| Event | When | Data |
| --- | --- | --- |
| `homeframe_chore_created` | A sensor created a chore | `chore_id`, `chore`, `person`, `entity_id`, `due` |
| `homeframe_chore_completed` | A chore was ticked | `chore_id`, `chore`, `person`, `person_name`, `points`, `balance`, `due`, `by` |
| `homeframe_routine_completed` | A routine's last step was ticked | `routine_id`, `routine`, `person`, `points`, `by` |
| `homeframe_reward_redeemed` | Points were spent | `reward_id`, `reward`, `person`, `cost`, `approved_by`, `points` |
| `homeframe_chores_unlocked` | An unlock switched on or off | `unlock_id`, `entity_id`, `person`, `on` |
| `homeframe_pet_fed` | A pet's row was tapped | `pet_id`, `pet`, `person`, `by` |

Each person also has `sensor.homeframe_<person>_points` and `sensor.homeframe_<person>_chores_due` when an [MQTT broker](mqtt.md) is connected.

## Common problems

- **The chore never appears**: the state you typed doesn't match what the entity reports. Open the entity in Home Assistant, run the appliance, and copy the state it shows when finished. Upper and lower case don't matter.
- **The chore appeared for the wrong person**: it goes to whoever is next in **Takes turns**; with nobody ticked, to the person under **For**.
- **Nothing is offered when someone leaves**: the person needs a device that tracks home and away. See [People](people.md).
- **The switch I want isn't listed**: it is not a switch or a helper, or its name says it is a lock, an alarm, a garage, a gate or a door.
