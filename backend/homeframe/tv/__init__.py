"""The TVs: Homeframe's hub, folded into the screens backend (plan Phase 3).

Ported from homeframe/hub (backend/app) with the TV-facing API kept
byte-compatible, so a TV built against the hub cannot tell it moved:

    tv_api.py   the LAN listener's routes (port 8520): the TV's socket, its
                config, images, icons, clips, and the HA/voice bridge
    admin.py    the admin's TV routes, behind Homeframe's own admin login; what
                they do is in tvs.py (records, config, commands, pickers,
                health), devices.py (ADB setup, the remote), deploy.py
                (builds, deploys, tokens, the idle-update queue) and
                pictures.py (albums, pictures, icons)
    store.py    the hub's SQLite store, unchanged (hub.db is copied across)
    pubsub.py   the TVs' live connections
    images.py   uploads, Immich albums and memories, bundled wallpapers
    health.py   the TV event log, the 07:45 check-in, the morning-screen off check
    adb.py      discovery / deploy / make-default / rollback / remote / screencap
    config.py   per-TV defaults

What changed in the move: paths resolve under Homeframe's data dir at call time
(not import time), and Home Assistant is reached through Homeframe's own
connection instead of a token file — see `bind()`.
"""
