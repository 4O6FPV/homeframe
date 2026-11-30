"""The panels' services: what the panel routes (api/panels.py) do, without HTTP.

    auth.py      device-token authentication and the kiosk URL a token goes in
    registry.py  register, edit, re-token and remove panels; their heartbeat
    remote.py    the admin's reach onto the glass: screenshot, tap, safe mode,
                 and the panel's own on-screen keyboard
    rooms.py     the rooms and the board each one shows
    android.py   the Homeframe tablet app over ADB: its APK store, install,
                 provision, lockdown and update when idle
    battery.py   battery care for wall tablets: the charge band on a smart
                 plug, and the battery alerts
    charge_limit.py  the tablet's own charge limit, switched on over ADB

Records live in storage/panels.py; this layer holds the rules around them —
the checks, the announcements and the directives that follow a change.
"""
