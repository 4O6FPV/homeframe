"""E-ink displays (roadmap section 5): server-drawn pictures for e-paper panels,
TRMNL's device API, ESPHome configs and battery-aware refresh.

  face.py      what a display shows, as data
  data.py      a face from the house (the window board, HA, alerts, notes)
  render.py    a face drawn at a panel's size and grays (dither.py)
  refresh.py   how long it sleeps before the next picture
  models.py    the display record and the known display models
  store.py     the records and their keys
  service.py   drawing, holding the picture for its download, firmware logs
  trmnl.py     /api/setup, /api/display, /api/log for TRMNL firmware
  esphome.py   the ESPHome config and the endpoints it calls
  admin.py     the admin's E-ink page

docs/E-INK.md says how to add a display.
"""

from __future__ import annotations

from fastapi import FastAPI


def install(app: FastAPI) -> None:
    """Hang the e-ink service off the app and add its routes."""
    from homeframe.eink import admin, esphome, trmnl
    from homeframe.eink.service import EinkService

    app.state.eink = EinkService(app.state.ctx)
    app.include_router(trmnl.router)
    app.include_router(esphome.router)
    app.include_router(admin.router)
