"""Chores, routines and rewards — the family hub's job chart (ROADMAP §3).

Skylight and Hearth sell this behind a subscription. Here it is a few records
on the server the house already runs: chores with an assignee, a schedule, a
due window and points; routines (morning, bedtime) as ordered checklists;
rewards that cost points; and a ledger of every point earned and spent, with
who approved it.

- `model.py` — the records and the one question every part asks: is this
  due on this day?
- `store.py` — where they live (three records in the config collection, so
  the backup carries them with no section of their own).
- `service.py` — the day: what is due, done, late or missed; completing,
  undoing, redeeming; the midnight rollover.
- `publish.py` — Home Assistant: `sensor.homeframe_<person>_points` and
  `sensor.homeframe_<person>_chores_due` over MQTT discovery, and an event on
  the bus when a chore is done.
"""
