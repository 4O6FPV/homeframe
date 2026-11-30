"""The trip countdown: the household's next trip, on every screen.

- `model.py` — pure: calendar events into trips (grouped, named) and the line
  said about the next one ("Vietnam in 4 days", "Vietnam · day 3 of 15").
- `service.py` — the provider (`trips_of(ctx)`): reads the travel calendars
  (`Appearance.trip_calendars`), keeps the last read, tells the TVs when the
  line changes.

Read by the wall's glance (api/trips.py), the TVs' bundle (tv/tv_api.py), the
morning brief (brief/service.py) and the e-ink face (eink/data.py).
"""
