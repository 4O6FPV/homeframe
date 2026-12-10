"""The UI regression gate: crawl every fixture board at its device's glass and
fail on any check that slipped.

  python3 -m tools.uiqa.crawl.gate HARNESS_DIR OUT [--set fast|full] [--boards a,b]
      [--only kitchen@larger-text,phone@*] [--first kitchen@larger-text]

--only: just those jobs, by the names the report gives them (`kitchen` is the
kitchen by day, `kitchen@*` every state of it, `theme-mono`, `phone-music`): a
fix checked against the exact failing case (scripts/ci.sh --crawl-only).
--first: those jobs first, and the rest only when they are green: what was red
in the last crawl is red again in minutes, not after the whole set
(scripts/ci.sh passes the last red crawl's jobs; docs/CI.md).

HARNESS_DIR is the built crawl page (frontend `vite build --config
vite.crawl.config.mjs`); OUT gets one JSON per board and `gate.json`. Run where
Playwright's Chromium is installed (scripts/uiqa-crawl.sh runs it in the
Playwright image). Exit 1 when a board fails.

What fails a board (docs/UI-STANDARDS.md, the budgets of docs/UI-QUALITY.md):
  FIT   text or a control cut, overlapping, off the glass sideways, sideways scroll
  TCH   a control under the touch floor
  TXT   raw system words on the glass, text under 11 px
  CONTRAST text under WCAG AA contrast (4.5:1, large 3:1), not over a photo, not dim by design
  BACK  a way back that does not land where the press was made
  PRESS a press whose control shows nothing within FEEDBACK_MS (emulation:
        headless Chromium, no throttling; the walls are measured on the glass)
  OPEN  a press that should open something and changes nothing
  LONG  a main-thread task over LONG_MS while a screen opens
  FRAME (full set) a flash, blank or color-flash frame while a screen opens
  LAYER a layer whose DOM did not match its model once a transition window
        ended (frontend core/layer.js, checked strictly in the harness)
  TAIL  a press after which no tail of frames was drawn (core/glass.js
        watchGlass): on a Pi 5 wall the press itself would never reach the
        glass (its last two frames are only shown once two more follow)
  GHOST a way back after which something closed is still drawn: the leaving
        layer drawn past LEAVE_MS, a layer left on (parked, under, closing),
        a second layer over the board, or the glass not drawn again after it
        left (core/glass.js: the Pi walls keep a left layer on the glass)

Timings (PRESS, LONG, GHOST's leave) are taken on a shared host: a press over
budget is pressed again RETRIES more times from where it was made and judged on
the median of all its tries, so a busy moment does not fail a build and a
regression (slow every time) still does. A press that passed only on its retries
is a WARN line with every try's number, never a silent pass. A press the retime
cannot find its way back to ("retime lost" in the log) is judged on its one try,
and its line says so (issue 152: the retime did not scroll to a row under the
fold, so the phone's larger-text house menu was never retimed). A median still over
budget is weighed against the frames the browser actually drew (every frame's
interval from the touch): on a busy host, frames drawn at twice 60 Hz's interval
allow twice the budget, as a WARN with the numbers; a page's own jank (one long
frame, or late frames on a quiet host) excuses nothing (issue 94). The host's
load is recorded with every board.
  INV   an invariant broken once the glass settled after a press or a Back
        (invariants.js: a layer left half-drawn, two layers on top, the board
        inert or covered with nothing in front, an animation still running...)
  SEQ   a scripted rapid sequence (sequences.py: open/close/open at 80 ms, a
        double tap, Back and reopen while it fades) that ends in the wrong place;
        one that failed while the browser drew late is run once more, and a pass
        then is a WARN-SEQ with both tries' frames
  A11Y  (the day, edge and stage variants) an axe-core WCAG 2.1 A/AA violation
        on the top layer: a control with no name, a wrong role, a control in a
        control, contrast where axe is sure (a11y.py)
  FOCUS (the same) the keyboard: Tab leaving a sheet for the board under it,
        a focused control that looks no different, a control Tab never reaches
  MOTION (reduced-motion) an animation or transition still running over 100 ms,
        or looping, with reduced motion asked for
  FRAME-FIT (frame-fit) a portrait Frame on "Only photos that fit" showing a
        photo over the blurred fill (#83)
  CONTRAST (themes) the same contrast check on every shipped theme, by day
        and at night, over a shallow crawl of the set's boards (THEMES)
  SEQ tiles-reach (the 5-inch panel: 800 x 480 with music playing and seven
        people, the bedside face on it, and upright at 480 x 800 under a theme of
        each layout; #206, #208) a tile not whole on the glass, a tile's value
        cut to an ellipsis, a person, the status or the menu off the glass, or a
        tap on a tile, the status, a person, the menu or the Now Playing card's
        own controls that lands on something else
  SEQ camera-fit (the same panel with six cameras, lying down and upright; #245)
        a camera sheet whose picture is cropped or smaller than the glass allows
        (from 640 px up: whose box is not the picture's shape),
        its chips on more than one row lying down, a close or a chip under the
        touch floor or off the glass, or a camera tile mostly its name
  MM-*  music mode on a phone (phone_music.py, with the phone board): now
  LEAK  playing fits one glass, one scroller, the head and the tabs on the
        glass, the queue's rows readable, End behind its menu and confirm; and
        no phone sheet or screen lets a finger scroll the page under it

Each board is crawled in the set's VARIANTS (the states a wall lives in: a
photo behind it, night, music playing, an alert up, after a rest, after the
heavy pages, after many open/close cycles). A failure listed in KNOWN is the
known-failing mark of a bug not fixed yet (its audit id): reported as XFAIL,
not red. A KNOWN entry the fast set no longer sees is XPASS and red, so the fix
that lands removes its mark in the same change (strict, as pytest's xfail).
Entries marked `fast: False` are only seen in the full set or the soak and are
never strict.
"""
from __future__ import annotations

import argparse
import functools
import http.server
import json
import os
import socketserver
import sys
import threading
import time

import re

from . import a11y as A11Y
from . import capacity
from . import phone_music as PM
from . import sequences as SEQ
from .engine import Crawl

FEEDBACK_MS = 100
# Headless on a shared CI host: a task this long is a regression, not noise.
LONG_MS = 200
MIN_TEXT_PX = 11
# A closing sheet fades in 150 ms (window.css), a page goes back in 100 ms:
# anything still drawn well after that is left on the glass.
LEAVE_MS = 400
RETRIES = 4
# A long task judged while the host is this busy (1-minute load per core, taken
# as the press is retimed) is a warning, not a failure, up to LONG_HARD_MS: the
# CI host also builds for other agents, and "House > Music mode: 340 ms task"
# went red at load 68.8 on 8 cores (2026-11-28) where the real kitchen ran the
# same open with no long task at all (6 of 6, uiqa trace). Over LONG_HARD_MS it
# fails at any load: a regression that large is not the host.
LOAD_SOFT_PER_CORE = 2.0
LONG_HARD_MS = 600
# The same for a layer still drawn after a Back (GHOST's leave): measured from
# the touch to the last frame that drew it, so a busy host's late frames add to
# it. Over LEAVE_MS it is gone through again RETRIES times and judged on the
# median; a median over budget on a busy host is a warning up to LEAVE_HARD_MS
# ("Window AC Off (back): still drawn 415.7 ms" at load 14.5 on 8 cores, and
# 482 ms from Send a photo at 15.8, 2026-12-01). A layer left on the glass for
# good (left_on) is never a timing and always fails.
# The retries are the load-awareness, so they have to happen: a control the
# first press had to scroll to (the house menu's People, Chores and Timers on
# the phone in larger text) was not found again by the retime, which was "lost"
# every time, and its one try was judged alone: "Chores (back): still drawn
# 613.2 ms" after one 317 ms frame at load 1.1/core, where the same Back takes
# 165-230 ms on every other try, 4x and 6x CPU throttling included (issue 152).
# The retime now reaches a control as the crawl did (engine.py spot); a retime
# still lost is judged on its one try as before, and its line says so.
LEAVE_HARD_MS = 800
# What the browser achieved (engine.py PROBE: every frame's interval from the
# touch). A timing over its budget is judged against the frames the page was
# actually given: drawn at a median of p50 ms a frame instead of FRAME_MS, the
# renderer was starved by p50 / FRAME_MS, and so was every timing taken on it.
# Over budget but within budget x that factor is a warning, with the numbers;
# over that, red. Only while the host is busy (FRAME_LOAD_PER_CORE): on a quiet
# host, frames drawn late are the page's own jank and excuse nothing. A long
# task stretches one frame, not the median: a page that janks once is judged
# as before (issue 94).
FRAME_MS = 1000 / 60
FRAME_LOAD_PER_CORE = 1.0

# The glass each board is served to: CSS viewport, pixel ratio, touch floor,
# phone (mobile + scrolls). The real devices' sizes (docs/UI-QUALITY.md).
PROFILES = {
    "kitchen": {"w": 1920, "h": 1080, "dpr": 1, "touch": 52},
    "bedroom": {"w": 1920, "h": 1080, "dpr": 1, "touch": 52},
    "desk": {"w": 1280, "h": 720, "dpr": 1, "touch": 74, "low": True},
    "bedside": {"w": 1006, "h": 601, "dpr": 1.333, "touch": 48},
    "livingtab": {"w": 1280, "h": 800, "dpr": 1.5, "touch": 48},
    "phone": {"w": 390, "h": 844, "dpr": 3, "touch": 44, "mobile": True},
    "phone-away": {"w": 390, "h": 844, "dpr": 3, "touch": 44, "mobile": True},
    # A house without Home Assistant (docs/STANDALONE.md) on a wall tablet.
    "standalone": {"w": 1280, "h": 800, "dpr": 1.5, "touch": 48},
    # A Frame (pages/frame.js) on a portrait HDMI monitor: nothing to press, so
    # the crawl checks what it draws (contrast, overlap, layers) and moves on.
    "frame": {"w": 1080, "h": 1920, "dpr": 1, "touch": 52},
    # The same Frame on "Only photos that fit" (#83, frontend/src/harness/frame-fit.json):
    # no photo may be shown over the blurred fill (FRAME-FIT, `fit_check`).
    "frame-fit": {"w": 1080, "h": 1920, "dpr": 1, "touch": 52, "fit_check": True},
    # A room's board on a phone (#89, pages/window-pocket.js): the tablet app on a
    # 1080 x 1920 phone at 2.625 (412 x 915 CSS px), upright and on its side; the
    # bedside clock and a house without Home Assistant's family calendar upright.
    # `cut`: text cut by the box it sits in (audit.js) fails here; elsewhere it is
    # a warning until the walls are judged by it too.
    "pocket": {"w": 412, "h": 915, "dpr": 2.625, "touch": 48, "mobile": True, "cut": True},
    "pocket-land": {"w": 915, "h": 412, "dpr": 2.625, "touch": 48, "mobile": True, "cut": True},
    "pocket-bedside": {"w": 412, "h": 915, "dpr": 2.625, "touch": 48, "mobile": True, "cut": True},
    "pocket-family": {"w": 412, "h": 915, "dpr": 2.625, "touch": 48, "mobile": True, "cut": True},
    # A 5-inch 800 x 480 DSI touch panel on a Pi (#206), the smallest wall glass:
    # 9 mm is 66 px there. Its board is judged for its tiles (PANEL5), not crawled.
    "panel5": {"w": 800, "h": 480, "dpr": 1, "touch": 66},
    # The same panel held upright (480 x 800), for the theme layouts' tile values (#208),
    # and with the bedside face on it (#208).
    "panel5-crowd": {"w": 800, "h": 480, "dpr": 1, "touch": 66},
    "panel5-tall": {"w": 480, "h": 800, "dpr": 1, "touch": 66},
    "panel5-bedside": {"w": 800, "h": 480, "dpr": 1, "touch": 66},
    # The same panel with six cameras behind its camera tile (#245), lying down and
    # upright: judged for the camera's sheet and tile (PANEL5_CAMS), not crawled.
    "panel5-cams": {"w": 800, "h": 480, "dpr": 1, "touch": 66},
    "panel5-cams-tall": {"w": 480, "h": 800, "dpr": 1, "touch": 66},
    # The same six cameras on the bigger glasses (#250): a desk's 1280 x 720, a kitchen's
    # 1920 x 1080 and a tablet upright, where the sheet is a card with a picture whole in a
    # box of its own shape.
    "desk-cams": {"w": 1280, "h": 720, "dpr": 1, "touch": 74},
    "kitchen-cams": {"w": 1920, "h": 1080, "dpr": 1, "touch": 52},
    "tablet-cams-tall": {"w": 768, "h": 1024, "dpr": 1, "touch": 48},
}
# The fast set runs in scripts/ci.sh on every UI change; the full set on demand
# (scripts/ci.sh --full: before a release or after a big UI change). Screens are
# crawled when code changes, never on a schedule.
# A variant: harness query (crawl-harness.js: photo, night, music, alert) and a
# prelude run before the crawl (Crawl.prelude: wake, heavy:K, cycles:N).
PHONE_UA = ("Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/131.0.0.0 Mobile Safari/537.36")
BASE = {"name": "day-photo", "query": "photo=1"}
# The edge house (crawl-fixtures.js edgeBoard/edgeStates/edgeApi): long, emoji,
# CJK and right-to-left names, gone devices (unknown, unavailable, None), thirty
# lights in a room, six people, broken pictures, a full list and calendar.
EDGE = {"name": "edge-data", "query": "photo=1&data=edge"}
# Nothing built ahead (the heavy pages' first-ever opens) and thirty doors (a
# Doors sheet taller than the glass): sequences only, no crawl.
COLD = {"name": "cold", "query": "photo=1&cold=1&locks=30", "crawl": False, "sequences": list(SEQ.COLD_SEQUENCES)}
# The room's TV on in an app: the board is its media stage (now playing, the
# TV's remote, the rooms' levels), crawled first, then "Back to the room".
# The living room tablet as it is: its own keyboard, not the on-screen keys.
# An Android user agent: the tablet's own keyboard, not the on-screen keys
# (core/keyboard.js hasNativeKeyboard), so Back with a field typing is judged
# as it is on the tablet.
STAGE = {"name": "stage", "query": "photo=1&stage=1", "android": True, "sequences": list(SEQ.NATIVE_SEQUENCES)}
ANDROID_UA = ("Mozilla/5.0 (Linux; Android 16; SM-X210) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/131.0.0.0 Safari/537.36")
# Larger text (runtime/text-size.js) at the biggest step: the house as it is
# (fast and full) and the edge house's longest names (full and `large`), so the
# FIT, overflow and text checks run with the type at 1.4x (fit.js sheds by its
# tiers; nothing may be cut or run sideways).
LARGE_TEXT = {"name": "larger-text", "query": "photo=1&text=larger"}
LARGE_EDGE = {"name": "larger-edge", "query": "photo=1&data=edge&text=larger"}
# The pseudo-locale (core/i18n.js, docs/TRANSLATING.md): every catalog
# sentence accented and a third longer, so FIT finds what a longer language
# would cut, and plain English on the glass is what no catalog holds yet.
PSEUDO = {"name": "pseudo-locale", "query": "photo=1&locale=en-XA"}
# Right to left (core/i18n.js, docs/TRANSLATING.md "Right to left"): the board
# in Arabic, its root dir="rtl", every layout mirrored. The same checks as the
# house in English (FIT finds what a mirrored row cuts or pushes off the glass,
# CONTRAST, A11Y and the keyboard walk), and DIR: every surface the crawl
# reaches is laid out right to left. Its words are the Arabic catalog's where
# it has them and English where it does not yet, which is what a house that
# chooses Arabic sees.
RTL = {"name": "rtl", "query": "photo=1&locale=ar", "dir": "rtl"}
# A screen's own language chosen while it runs (runtime/screen-language.js):
# the board drawn in English, then switched to Arabic in place, no reload. The
# same checks as `rtl`: what the live switch leaves behind (a surface still
# left to right, English the catalog holds, a row the remount cut) fails here.
SCREEN_LANGUAGE = {"name": "screen-language", "query": "photo=1&relocale=ar", "dir": "rtl"}
# A browser screen's Rotation fallback (runtime/rotation.js): the page turned a
# quarter and mirrored in CSS, so the glass is laid out portrait inside the
# landscape window and every tap is hit-tested through the transform. The
# Frame in the fast set (the photo frame on a wall it was made for), the
# kitchen's board in the full one.
ROTATED = {"name": "rotated", "query": "photo=1&rotate=flipped-90"}
# Reduced motion asked for (the browser's own setting, as a person sets it):
# nothing may still move (a11y.py MOTION_WATCH), and the crawl's checks hold.
REDUCED = {"name": "reduced-motion", "query": "photo=1", "reduced": True}
# A kid's screen (docs/PERMISSIONS.md): the board as the server serves it to the
# Kid profile (the doors status only, with "Ask an adult" under them; no tile
# for a lock, the alarm, a script or the thermostat), and every press it may
# not make answered by that calm line, so PRESS/OPEN still find feedback.
KID = {"name": "kid", "query": "photo=1&access=kid"}
# A guest's screen with music playing (#67, "queue only"): music mode and the
# music sheet as a guest sees them (what plays, the queue to read, search to add
# a song; no transport, volume, rooms, reordering or removing), each press
# answered ("Added · 3rd in line"), and the board as Guest is served it.
GUEST_MUSIC = {"name": "guest-music", "query": "photo=1&access=guest&mm=two"}
# The chore chart of a house that knows itself (#145, `?chores=house`,
# crawl-fixtures.js houseChores): a chore the dishwasher made, an away person's
# chore up for grabs, the line that says what finishing unlocks, and a pet's
# "fed" row, each person's chart opened and audited.
CHORES_HOUSE = {"name": "chores-house", "query": "photo=1&chores=house"}
# The accessibility audit (a11y.py: axe's WCAG A/AA rules, the keyboard walk) on
# every surface of these: the house as it is, the edge house, the media stage.
# The family calendar (#57) side by side (`?calendar=side`, window-house.js
# setCalendarMode), on the house that maps calendars to people (crawl-fixtures.js
# standalone): its legend, toggles and a column a person, crawled and audited.
# The standalone board's own variant crawls it as a list.
FAMILY_CALENDAR = {"name": "family-calendar", "query": "photo=1&calendar=side"}
# The same house's calendar as a month (#81, `?calendar=month`): a day a
# button the height of its week, the bars over them, the months either side.
FAMILY_MONTH = {"name": "family-month", "query": "photo=1&calendar=month"}
# The family calendar side by side in Arabic and in larger text (#129): the
# all-day band, a school feed's lane, the day's meal, the repeat mark and the
# event editor's repeat, mirrored and grown.
FAMILY_RTL = {"name": "family-rtl", "query": "photo=1&calendar=side&locale=ar", "dir": "rtl"}
# In larger text the clock is pinned to the morning (`clock`, clock_script): the
# fixture's events are set from the hour the crawl runs at, and from 05:00 the
# morning brief's longer lines no longer all fit beside the status row, so one
# is given up (audit.js `dropped`). A run at 05:13 UTC was the first to see it
# (2026-12-09); runs at other hours never did. The fullest glance, every run.
FAMILY_LARGE = {"name": "family-larger", "query": "photo=1&calendar=side&text=larger", "clock": "05:15"}
# A board its household arranged (#121, `?arrange=1`, crawl-harness.js
# arrangedLayer): tiles reordered, one pinned and small, one large, one shown
# by a rule that cannot say and one hidden by its hours. The sized row's
# presses, fit and audit, on a wall, a phone-sized glass and the tablet upright.
ARRANGED = {"name": "arranged", "query": "photo=1&arrange=1"}
ARRANGED_RTL = {"name": "arranged-rtl", "query": "photo=1&arrange=1&locale=ar", "dir": "rtl"}
# The smallest wall glass (#206, the `panel5` board: 800 x 480, a day with more
# lines than it has room for) with music playing, so the Now Playing card is
# up: every tile whole on the glass and under a finger, the top row and the
# card's own controls too (sequences.py `tiles-reach`). In the stylesheet's own
# look and under a theme of each window layout that places the card itself:
# a header strip (Clear) and a hero column (Paper). No crawl: its sheets are
# the walls' own, and a glass this short is not yet judged for them.
PANEL5 = [{"name": name, "query": f"photo=1&music=1{theme}", "crawl": False, "sequences": list(SEQ.SMALL_SEQUENCES)}
          for name, theme in (("music", ""), ("music-clear", "&theme=clear"), ("music-paper", "&theme=paper"))]
# Five tiles and no music, in Clear (#250): its tiles' values were cut at their foot on this glass.
PANEL5 += [{"name": "clear", "query": "photo=1&theme=clear", "crawl": False, "sequences": list(SEQ.SMALL_SEQUENCES)}]
# The same panel upright, one theme of each layout that cuts values (#208): a header
# strip in 2 columns (Clear, roomy; Mono, dense; Linen, grid) and a hero column (Paper).
# Every tile's value whole, not an ellipsis (tiles-reach). Four tiles (#216): the second
# row whole on the glass in every look.
PANEL5_TALL = [{"name": name, "query": f"photo=1{theme}", "crawl": False, "sequences": list(SEQ.SMALL_SEQUENCES)}
               for name, theme in (("plain", ""), ("clear", "&theme=clear"), ("mono", "&theme=mono"),
                                   ("linen", "&theme=linen"), ("paper", "&theme=paper"))]
# The bedside face on the 5-inch panel (#208): the stylesheet's own look and a theme of each
# strip layout, its alarm row and tiles judged like the wall's.
PANEL5_BEDSIDE = [{"name": name, "query": f"photo=1{theme}", "crawl": False, "sequences": list(SEQ.SMALL_SEQUENCES)}
                  for name, theme in (("plain", ""), ("clear", "&theme=clear"), ("paper", "&theme=paper"))]
# The small-glass boards and what each is judged on, in every set that names them.
PANEL5_CROWD = [{"name": "music", "query": "photo=1&music=1", "crawl": False, "sequences": list(SEQ.SMALL_SEQUENCES)}]
# A camera on that glass (#245, sequences.py `camera-fit`): the sheet's picture whole and as
# large as the glass allows, six cameras' chips on one row, the close and the chips under a
# finger, the board's camera tile mostly its picture. In the stylesheet's own look and under
# a theme whose sheets are its own (Clear); upright, where the glass is a pocket's.
PANEL5_CAMS = [{"name": name, "query": f"photo=1{theme}", "crawl": False, "sequences": list(SEQ.CAMERA_SEQUENCES)}
               for name, theme in (("plain", ""), ("clear", "&theme=clear"), ("larger", "&text=larger"), ("larger-clear", "&text=larger&theme=clear"))]
PANEL5_CAMS_TALL = [{"name": "plain", "query": "photo=1", "crawl": False, "sequences": list(SEQ.CAMERA_SEQUENCES)}]
# And on the bigger glasses (#250): the picture's box has the picture's shape (sequences.py `camera-fit`).
BIG_CAMS = [{"name": name, "query": f"photo=1{theme}", "crawl": False, "sequences": list(SEQ.CAMERA_SEQUENCES)}
            for name, theme in (("plain", ""), ("clear", "&theme=clear"))]
PANELS = {"panel5": PANEL5, "panel5-crowd": PANEL5_CROWD, "panel5-tall": PANEL5_TALL, "panel5-bedside": PANEL5_BEDSIDE,
          "panel5-cams": PANEL5_CAMS, "panel5-cams-tall": PANEL5_CAMS_TALL,
          "desk-cams": BIG_CAMS, "kitchen-cams": BIG_CAMS, "tablet-cams-tall": PANEL5_CAMS_TALL}
A11Y_VARIANTS = ("day-photo", "edge-data", "stage", "rtl", "family-calendar", "family-month", "arranged")
MATRIX = [
    BASE,
    {"name": "night", "query": "night=1"},
    {"name": "music", "query": "photo=1&music=1"},
    {"name": "alert", "query": "photo=1&alert=1"},
    {"name": "after-wake", "query": "photo=1", "prelude": "wake"},
    {"name": "after-heavy", "query": "photo=1", "prelude": "heavy:5"},
    {"name": "after-cycles", "query": "photo=1", "prelude": "cycles:50"},
]
SETS = {
    "fast": {"boards": ["kitchen", "phone", "livingtab", "standalone", "frame", "frame-fit", "pocket", *PANELS], "depth": 2, "steps": 45, "trace": False,
             "variants": {"*": [BASE], "kitchen": [BASE, COLD, LARGE_TEXT, PSEUDO, RTL, SCREEN_LANGUAGE, KID, GUEST_MUSIC, CHORES_HOUSE, ARRANGED, ARRANGED_RTL],
                          "phone": [BASE, LARGE_TEXT, RTL],
                          "livingtab": [STAGE, REDUCED, RTL], "standalone": [BASE, FAMILY_CALENDAR, FAMILY_MONTH, FAMILY_RTL, FAMILY_LARGE],
                          "frame": [BASE, ROTATED], "pocket": [BASE, ARRANGED], **PANELS},
             "sequences": {"kitchen": SEQ.FAST, "phone": SEQ.PHONE_FAST}},
    # Every board in the day with a photo, the kitchen in every state of the matrix.
    "full": {"boards": list(PROFILES), "depth": 5, "steps": 400, "trace": True,
             # A phone has no media stage (window-playing.js): its board, day and edge.
             "variants": {"*": [BASE, EDGE, STAGE, LARGE_TEXT, LARGE_EDGE, PSEUDO, REDUCED, RTL],
                          "kitchen": [*MATRIX, EDGE, COLD, STAGE, LARGE_TEXT, LARGE_EDGE, REDUCED, RTL,
                                      SCREEN_LANGUAGE, ROTATED, KID, GUEST_MUSIC, CHORES_HOUSE, ARRANGED, ARRANGED_RTL],
                          "phone": [BASE, EDGE, LARGE_TEXT, LARGE_EDGE, REDUCED, RTL, GUEST_MUSIC],
                          "phone-away": [BASE, EDGE, LARGE_TEXT, LARGE_EDGE, RTL],
                          "frame": [BASE, LARGE_TEXT, REDUCED, RTL, ROTATED],
                          "pocket": [BASE, EDGE, LARGE_TEXT, LARGE_EDGE, REDUCED, RTL, ARRANGED],
                          "pocket-land": [BASE, EDGE, LARGE_TEXT, RTL],
                          "pocket-bedside": [BASE, LARGE_TEXT, RTL],
                          "pocket-family": [BASE, FAMILY_CALENDAR, FAMILY_MONTH, LARGE_TEXT, RTL],
                          **PANELS,
                          "standalone": [BASE, EDGE, STAGE, LARGE_TEXT, LARGE_EDGE, PSEUDO, REDUCED, RTL, FAMILY_CALENDAR, FAMILY_MONTH,
                                         FAMILY_RTL, FAMILY_LARGE]},
             "sequences": {"kitchen": [k for k in SEQ.SEQUENCES if k not in SEQ.PHONE_SEQUENCES and k not in SEQ.COLD_SEQUENCES
                                       and k not in SEQ.NATIVE_SEQUENCES],
                           "phone": SEQ.PHONE_FAST}},
    # Just the edge house, every board (on demand: scripts/uiqa-crawl.sh edge).
    "edge": {"boards": list(PROFILES), "depth": 3, "steps": 150, "trace": False,
             "variants": {"*": [EDGE], **PANELS}, "sequences": {}},
    # Just right to left, every board (on demand: scripts/uiqa-crawl.sh rtl).
    "rtl": {"boards": list(PROFILES), "depth": 3, "steps": 150, "trace": False,
            "variants": {"*": [RTL], **PANELS}, "sequences": {}},
    # Just Larger text, every board (on demand: scripts/uiqa-crawl.sh large).
    "large": {"boards": list(PROFILES), "depth": 3, "steps": 150, "trace": False,
              "variants": {"*": [LARGE_TEXT, LARGE_EDGE], **PANELS}, "sequences": {}},
}

# Every shipped theme (frontend/src/harness/themes.json, the catalog the server
# compiles; test_a11y holds the two the same), each by day and at night: the
# boards' text judged for contrast (CONTRAST, audit.js) on every surface a
# shallow crawl reaches. A theme is crawled in its own job, so the themes fill
# the jobs the boards leave free.
THEMES = ["artifact", "bloom", "cinema", "clear", "instrument", "linen", "mono", "night-hotel", "paper",
          "playroom", "seasons"]
PHASES = ("day", "night")
# The fast set: the kitchen's board and first sheets (about +4 min of CI on the
# runner's four jobs); the full set adds the phone, the tablet, the bedside and the desk.
THEME_CONTRAST = {"fast": {"boards": ["kitchen"], "depth": 1, "steps": 30, "rtl": True},
                  "full": {"boards": ["kitchen", "phone", "livingtab", "bedside", "desk"], "depth": 2, "steps": 60, "rtl": True},
                  "rtl": {"boards": ["kitchen", "phone", "livingtab"], "depth": 2, "steps": 60, "rtl": True, "phases": ()}}
# With "rtl", each theme is crawled once more by day in Arabic (RTL): a theme's
# variants move things (a tile's bar, a gauge's corner, the dial), so each is
# judged mirrored too, for FIT, CONTRAST and DIR (THEME_RTL_CHECKS).
THEME_RTL_CHECKS = ("FIT", "CONTRAST", "DIR", "TXT")

# Known failing: bugs found by the 2026-11-27 audit, not fixed yet. A failure
# line matching `match` (a regex) is XFAIL under `bug`. `fast`: the fast set
# sees it every run, so its absence there is XPASS (red: take the mark out).
# Take each one out with the change that fixes it.
KNOWN = [
]


def triage(fails: list[str], strict_set: bool) -> tuple[list[str], list[str], list[str]]:
    """(red, xfail, xpass): KNOWN failures set aside; strict marks not seen are XPASS."""
    red, xfail, seen = [], [], set()
    for f in fails:
        # Printed with the known ones, never red (a long task on a busy host).
        if f.startswith("WARN-"):
            xfail.append(f)
            continue
        k = next((k for k in KNOWN if re.search(k["match"], f)), None)
        if k:
            seen.add(k["bug"])
            xfail.append(f"XFAIL [{k['bug']}] {f}")
        else:
            red.append(f)
    xpass = [f"XPASS [{k['bug']}] no longer seen ({k['why']}): take its KNOWN mark out"
             for k in KNOWN if strict_set and k["fast"] and k["bug"] not in seen]
    return red, xfail, xpass

STILL = ('<svg xmlns="http://www.w3.org/2000/svg" width="640" height="360">'
         '<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#4a5d6e"/>'
         '<stop offset="1" stop-color="#1d2a33"/></linearGradient></defs><rect width="640" height="360" fill="url(#g)"/>'
         '<circle cx="{x}" cy="150" r="60" fill="#c9b37e" opacity=".6"/></svg>')


def serve(root: str) -> tuple[socketserver.TCPServer, int]:
    os.makedirs(os.path.join(root, "__still"), exist_ok=True)
    for i, cam in enumerate(("front", "yard", "garden", "hall", "side", "garage")):
        with open(os.path.join(root, "__still", f"{cam}.svg"), "w") as f:
            f.write(STILL.replace("{x}", str(120 + i * 120)))
    # Portrait stills for a portrait Frame's photos (frame-fit.json): 9:16, 3:4, 9:16.
    for name, (w, h) in {"tall-a": (360, 640), "tall-b": (480, 640), "tall-c": (360, 640)}.items():
        with open(os.path.join(root, "__still", f"{name}.svg"), "w") as f:
            f.write(STILL.replace('width="640" height="360"', f'width="{w}" height="{h}"')
                    .replace('<rect width="640" height="360"', f'<rect width="{w}" height="{h}"')
                    .replace("{x}", str(w // 2)))
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):  # the page's own 404s (/api/...) are expected: no server here
            pass

        def do_GET(self):
            # A picture over a slow link (/__slow/<ms>/<path>): the fixtures'
            # pictures arrive late, so one drawn before it loaded pops in
            # where the crawl sees it (glitches.js IMG-POP), not by luck.
            m = re.match(r"^/__slow/(\d+)(/.*)$", self.path)
            if m:
                time.sleep(min(int(m.group(1)), 3000) / 1000)
                self.path = m.group(2)
            return super().do_GET()
    handler = functools.partial(Quiet, directory=root)
    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


def frame_factor(p50) -> float:
    """How far behind 60 Hz the browser drew: 1 when on time or unknown."""
    try:
        return max(1.0, float(p50) / FRAME_MS)
    except (TypeError, ValueError):
        return 1.0


def timing(check: str, where: str, value: float, budget: float, hard: float | None, p50, load,
           tries: list | None, say=lambda v: f"{v} ms", lost: bool = False) -> list[str]:
    """One timing judged: [] within budget at the first try; a WARN line with the
    numbers when it was over and the retries brought it in, or when it is within
    the budget the browser's frames allowed (frame_factor, on a busy host), or
    within `hard` on a busy host (LOAD_SOFT_PER_CORE); else the red line.
    `lost`: it could not be gone through again (retime), so this is its one
    try, and the line says so: a red line on one try names why it is one."""
    big = 10 ** 6
    retried = bool(tries) and len(tries) > 1 and (tries[0] is None or tries[0] > budget)
    seen = f" (tries {[None if t is None or t >= big else t for t in tries]})" if retried else ""
    if lost and not retried:
        seen = " (one try: the way to it was lost, not timed again)"
    frames = f", frames at {p50} ms" if p50 is not None else ""
    if value <= budget:
        if retried:
            return [f"WARN-{check} {where}: over {budget:g} ms at the first try, {say(value)} on the median{seen}{frames}"]
        return []
    busy = load is not None and load >= FRAME_LOAD_PER_CORE
    factor = frame_factor(p50) if busy else 1.0
    if factor > 1 and value <= budget * factor:
        return [f"WARN-{check} {where}: {say(value)}, over {budget:g} ms but within {budget * factor:.0f} for frames drawn "
                f"at {p50} ms (x{factor:.1f}) at host load {load}/core{seen}"]
    if hard is not None and (load or 0) > LOAD_SOFT_PER_CORE and value <= hard:
        return [f"WARN-{check} {where}: {say(value)} at host load {load}/core (not judged){frames}{seen}"]
    return [f"{check} {where}: {say(value)}{frames}{seen}"]


def clock_script(hhmm: str) -> str:
    """The page's clock started at `hhmm` today (the context's zone is UTC) and running on.

    Only Date is moved, by a fixed offset: timers, frames and performance.now
    are the browser's own, so what the crawl times is untouched. The fixture
    house reads the same clock (crawl-fixtures.js `at`), so "in an hour" stays
    an hour from what the board shows.
    """
    h, m = (int(x) for x in hhmm.split(":"))
    return """(() => {
  const Real = Date, start = new Real();
  const off = Real.UTC(start.getUTCFullYear(), start.getUTCMonth(), start.getUTCDate(), %d, %d) - start.getTime();
  class Shifted extends Real {
    constructor(...a) { if (a.length) super(...a); else super(Real.now() + off); }
    static now() { return Real.now() + off; }
  }
  window.Date = Shifted;
})();""" % (h, m)


def edge_p50(e: dict, back: bool = False):
    """The median frame interval of an edge's tries (or its one try): what the browser achieved."""
    key = "back_frame_p50" if back else "frame_p50"
    if e.get(key) is not None:
        return e[key]
    return ((e.get("back_frames" if back else "frames")) or {}).get("p50")


def judge(board: str, result: dict) -> list[str]:
    """The board's failures, each one line naming the screen and the check."""
    fails = []
    # A portrait Frame on "Only photos that fit": every photo cropped to the
    # glass, none over the blurred fill (#83).
    if PROFILES.get(board, {}).get("fit_check"):
        seen = result.get("frame_fit") or []
        filled = [x for x in seen if x.endswith(":fill")]
        if not seen:
            fails.append(f"FRAME-FIT {board}: no photo was shown")
        elif filled:
            fails.append(f"FRAME-FIT {board}: shown over the blurred fill {json.dumps(filled)[:160]}")
    for key, s in result["surfaces"].items():
        a = s["audit"]
        side = [o for o in a.get("offscreen", []) if o[2] < -1 or o[3] > a["vw"] + 1]
        for what in ("sideways", "hardCut", "overlap"):
            if a.get(what):
                fails.append(f"FIT {key}: {what} {json.dumps(a[what])[:160]}")
        if side:
            fails.append(f"FIT {key}: off the glass {json.dumps(side)[:160]}")
        # Below the foot of the glass with nothing that scrolls to it: on a phone the
        # bottom row of tiles ran off the screen (#89). Walls fit by design (their checks above).
        below = [o for o in a.get("offscreen", []) if a.get("vh") and o[4] > a["vh"] + 1 and o not in side]
        if below and PROFILES.get(board, {}).get("cut"):
            fails.append(f"FIT {key}: below the glass, out of reach {json.dumps(below)[:160]}")
        # Sideways inside a sheet: the page scrolls up and down, never across
        # (the phone's recipe book was 480 px in a 372 px sheet, cards and the
        # search's keyboard button cut, unseen because the sheet scrolls).
        across = [x for x in a.get("scrolls", []) if str(x[0]).startswith("X hd-win__sheet") and x[2] - x[1] > 24]
        if across:
            fails.append(f"FIT {key}: the sheet scrolls sideways {json.dumps(across)[:160]}")
        # A line of the day the glance had no room for, clipped away whole (#206):
        # by design, and said, so a house's lines going missing is seen.
        if a.get("dropped"):
            fails.append(f"WARN-DROPPED {board} {key}: no room for {json.dumps(a['dropped'])[:160]}")
        if a.get("cut"):
            cut = f"{key}: cut by its box {json.dumps(a['cut'])[:160]}"
            fails.append(f"FIT {cut}" if PROFILES.get(board, {}).get("cut") else f"WARN-CUT {board} {cut}")
        if a.get("covered") and "keyboard" not in key:
            fails.append(f"FIT {key}: covered {json.dumps(a['covered'])[:160]}")
        if a.get("small"):
            fails.append(f"TCH {key}: {json.dumps(a['small'])[:160]}")
        if a.get("raw"):
            fails.append(f"TXT {key}: raw words {json.dumps(a['raw'])[:160]}")
        # A field a person types into under 16 px: iOS Safari zooms the page on
        # focus and does not zoom back (phones only: a wall has no such zoom).
        if PROFILES.get(board, {}).get("mobile"):
            zoom = [i for i in a.get("inputs", []) if i[2] < 16]
            if zoom:
                fails.append(f"ZOOM {key}: field under 16px {json.dumps(zoom)[:160]}")
        # WCAG 1.4.3: 4.5:1, 3:1 for large text (audit.js; over a photo is not judged,
        # dim by design is listed apart for a person).
        if a.get("lowContrast"):
            fails.append(f"CONTRAST {key}: {json.dumps(a['lowContrast'])[:160]}")
        # A right-to-left name not isolated from the text around it (audit.js bidi).
        if a.get("bidi"):
            fails.append(f"BIDI {key}: not isolated {json.dumps(a['bidi'], ensure_ascii=False)[:160]}")
        # Right to left asked for (the rtl variant): every surface is laid out so.
        if result.get("expect_dir") and a.get("dir") != result["expect_dir"]:
            fails.append(f"DIR {key}: laid out {a.get('dir')}, not {result['expect_dir']}")
        tiny = [t for t in a.get("tinyText", []) if t[2] < MIN_TEXT_PX]
        if tiny:
            fails.append(f"TXT {key}: under {MIN_TEXT_PX}px {json.dumps(tiny)[:160]}")
        # A11Y (axe's WCAG A/AA), FOCUS (the keyboard walk), MOTION (reduced motion): a11y.py.
        fails += A11Y.judge(key, s.get("a11y"))
    if result.get("axe_missing"):
        fails.append("A11Y: axe-core not found (UIQA_AXE, /axe/axe.min.js or frontend/node_modules): nothing audited")
    for e in result["edges"]:
        where = f"{e['from']} > {e['control'] or e['cls']}"
        if e["feedback_ms"] is None:
            fails.append(f"PRESS {where}: {e['feedback_ms']} ms")
        else:
            fails += timing("PRESS", where, e["feedback_ms"], FEEDBACK_MS, None, edge_p50(e),
                            e.get("load_per_core"), (e.get("samples") or {}).get("feedback_ms"),
                            lost=bool(e.get("retime_lost")))
        if e["kind"] == "nav" and not e["changed"]:
            fails.append(f"OPEN {where}: nothing changed")
        # The low tier composites in software: no frames are held back there, no tail asked.
        if e.get("repainted") is False and not PROFILES.get(board, {}).get("low"):
            fails.append(f"TAIL {where}: no frames drawn after the press (core/glass.js watchGlass)")
        if e.get("long_ms") is not None:
            fails += timing("LONG", where, e["long_ms"], LONG_MS, LONG_HARD_MS, edge_p50(e),
                            e.get("load_per_core"), (e.get("samples") or {}).get("long_ms"), say=lambda v: f"{v} ms task",
                            lost=bool(e.get("retime_lost")))
        if "back_lands" in e and not e["back_lands"]:
            fails.append(f"BACK {where}: landed on {e.get('back_landed_on')}")
        if e.get("back"):
            if e.get("back_leave_ms") is not None:
                fails += timing("GHOST", f"{where} (back)", e["back_leave_ms"], LEAVE_MS, LEAVE_HARD_MS,
                                edge_p50(e, back=True), e.get("back_load_per_core"), e.get("back_samples"),
                                say=lambda v: f"still drawn {v} ms after the touch",
                                lost=bool(e.get("back_retime_lost")))
            if e.get("back_left_on"):
                fails.append(f"GHOST {where} (back): left on {json.dumps(e['back_left_on'])[:120]}")
            if e.get("back_to_board") and (e.get("back_open_layers") or 0) > 0:
                fails.append(f"GHOST {where} (back): {e['back_open_layers']} layer(s) still over the board")
            # The low tier composites in software: no buffers to converge, no repaint asked.
            if e.get("back_lands") and e.get("back_repainted") is False and not PROFILES.get(board, {}).get("low"):
                fails.append(f"GHOST {where} (back): the glass was not drawn again after it left")
        if e.get("back_feedback_ms") is not None:
            fails += timing("PRESS", f"{where} (back)", e["back_feedback_ms"], FEEDBACK_MS, None,
                            edge_p50(e, back=True), e.get("back_load_per_core"), e.get("back_feedback_samples"),
                            lost=bool(e.get("back_retime_lost")))
        for bad in (e.get("layer_bad") or []) + (e.get("back_layer_bad") or []):
            fails.append(f"LAYER {where}: {bad[:160]}")
        for v in (e.get("inv") or []):
            fails.append(f"INV {where}: {v[0]} {v[1]}")
        for v in (e.get("back_inv") or []):
            fails.append(f"INV {where} (back): {v[0]} {v[1]}")
        for f in e.get("flags") or []:
            if f in ("flash", "blank", "colour_flash"):
                fails.append(f"FRAME {where}: {f}")
    return fails


def _median(xs):
    xs = sorted(xs)
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def host_load_per_core() -> float:
    """The host's 1-minute load per core, now (patched in tests)."""
    return round(os.getloadavg()[0] / (os.cpu_count() or 1), 2)


def retime(crawl, result: dict, log) -> None:
    """Presses over a timing budget, pressed again: judged on their median."""
    for e in result["edges"]:
        slow_press = e["feedback_ms"] is not None and e["feedback_ms"] > FEEDBACK_MS
        slow_task = (e.get("long_ms") or 0) > LONG_MS
        if not (slow_press or slow_task):
            continue
        samples = crawl.retime(e, RETRIES)
        if not samples:
            # Judged on its one try, but with the host's load beside it: a lost
            # retime at load 28 on 8 cores left a 214 ms task red with no load
            # recorded, where its retimed twin would have been a warning (2026-12-02).
            e["load_per_core"] = host_load_per_core()
            e["retime_lost"] = True
            log(f"  retime lost: {e['from']} > {e['control']} (host load {e['load_per_core']}/core)")
            continue
        longs = [e.get("long_ms") or 0] + [s["long_ms"] or 0 for s in samples]
        feeds = [e["feedback_ms"]] + [s["feedback_ms"] for s in samples]
        p50s = [p for p in [(e.get("frames") or {}).get("p50")] + [(s.get("frames") or {}).get("p50") for s in samples]
                if p is not None]
        if p50s:
            e["frame_p50"] = round(_median(p50s), 1)
        e["first"] = {"long_ms": e.get("long_ms"), "feedback_ms": e["feedback_ms"]}
        e["samples"] = {"long_ms": longs, "feedback_ms": feeds}
        e["long_ms"] = round(_median(longs), 1)
        # How busy the host was while it was pressed again (judge: WARN-LONG).
        e["load_per_core"] = host_load_per_core()
        # No feedback at all on a try counts as over budget.
        e["feedback_ms"] = round(_median([f if f is not None else 10 ** 6 for f in feeds]), 1)
        if e["feedback_ms"] >= 10 ** 6:
            e["feedback_ms"] = None
        log(f"  retimed {e['from']} > {e['control']}: long {longs} feedback {feeds}")
    for e in result["edges"]:
        slow_leave = (e.get("back_leave_ms") or 0) > LEAVE_MS
        # The Back press's own feedback is a timing like a press's: one slow try
        # on a busy host is gone through again, not judged alone ("PRESS House >
        # Recipes (back): 168.9 ms" at load 16 on 8 cores, 2026-12-02).
        slow_back_press = (e.get("back_feedback_ms") or 0) > FEEDBACK_MS
        if not (slow_leave or slow_back_press):
            continue
        samples = crawl.retime_back(e, RETRIES)
        if not samples:
            e["back_load_per_core"] = host_load_per_core()
            e["back_retime_lost"] = True
            log(f"  retime lost: {e['from']} > {e['control']} (back, host load {e['back_load_per_core']}/core)")
            continue
        e["back_load_per_core"] = host_load_per_core()
        p50s = [p for p in [(e.get("back_frames") or {}).get("p50")]
                + [(f or {}).get("p50") for f in getattr(crawl, "back_frames", None) or []] if p is not None]
        if p50s:
            e["back_frame_p50"] = round(_median(p50s), 1)
        if slow_leave:
            # A try that lost its way back measured nothing: counted as over budget.
            leaves = [e["back_leave_ms"]] + [s if s is not None else 10 ** 6 for s in samples]
            e["back_first"] = e["back_leave_ms"]
            e["back_samples"] = leaves
            e["back_leave_ms"] = round(_median(leaves), 1)
            log(f"  retimed {e['from']} > {e['control']} (back): leave {leaves}")
        feeds = getattr(crawl, "back_feedbacks", None)
        if slow_back_press and feeds:
            # No feedback at all on a try counts as over budget.
            tries = [e["back_feedback_ms"]] + [f if f is not None else 10 ** 6 for f in feeds]
            e["back_feedback_first"] = e["back_feedback_ms"]
            e["back_feedback_samples"] = tries
            e["back_feedback_ms"] = round(_median(tries), 1)
            log(f"  retimed {e['from']} > {e['control']} (back): feedback {tries}")


# A Frame's photos, one change after another: how each was laid on the glass
# (pages/frame.js: data-fit "crop" or "fill", data-pair for two portraits).
FRAME_FIT_JS = """async () => {
  const face = document.querySelector('.hd-frame')?._face;
  const seen = [];
  for (let i = 0; i < 5; i += 1) {
    const shown = document.querySelector('.hd-frame__slide.is-shown');
    if (shown) seen.push(`${shown.querySelector('.hd-frame__photo')?.getAttribute('src')}:${shown.dataset.fit}`);
    await face?.next();
    await new Promise((resolve) => setTimeout(resolve, 2200));
  }
  return seen;
}"""


def crawl_board(pw, port: int, board: str, cfg: dict, out: str, log, variant: dict | None = None,
                seqs: list[str] | None = None, cdp: int | None = None) -> dict:
    prof = PROFILES[board]
    variant = variant or BASE
    # A browser's DevTools port: its own per job when jobs run at once.
    cdp = cdp or 9400 + list(PROFILES).index(board)
    browser = pw.chromium.launch(args=[f"--remote-debugging-port={cdp}", "--remote-debugging-address=127.0.0.1"])
    try:
        # A phone says it is one: the page brings its own on-screen keyboard to
        # a browser that does not (core/keyboard.js hasNativeKeyboard), and a
        # phone crawled with a desktop agent was judged with the wall's keys up.
        ua = {"user_agent": PHONE_UA} if prof.get("mobile") else {}
        # The living room tablet's own keyboard, likewise (the stage variant).
        if variant.get("android"):
            ua = {"user_agent": ANDROID_UA}
        ctx = browser.new_context(viewport={"width": prof["w"], "height": prof["h"]}, device_scale_factor=prof["dpr"],
                                  has_touch=True, is_mobile=bool(prof.get("mobile")), timezone_id="UTC",
                                  reduced_motion="reduce" if variant.get("reduced") else "no-preference", **ua)
        if variant.get("clock"):
            ctx.add_init_script(clock_script(variant["clock"]))
        page = ctx.new_page()
        q = f"&{variant['query']}" if variant.get("query") else ""
        page.goto(f"http://127.0.0.1:{port}/crawl/index.html?board={board}&touch={prof['touch']}{q}")
        page.wait_for_function("window.__crawlReady === true", timeout=30000)
        # The heavy pages are built ahead after the board settles (5 s, window-open.js).
        time.sleep(9)
        crawl = Crawl({"host": "127.0.0.1", "port": cdp, "page_match": "/crawl/"}, out,
                      max_depth=cfg["depth"], max_steps=cfg["steps"], trace=cfg["trace"],
                      scroll=bool(prof.get("mobile")), a11y=variant["name"] in A11Y_VARIANTS,
                      motion=bool(variant.get("reduced")), log=log)
        if variant.get("prelude"):
            crawl.prelude(variant["prelude"])
        if cfg.get("sequences_only") or variant.get("crawl") is False:
            result = {"surfaces": {}, "edges": []}
        else:
            result = crawl.run()
            retime(crawl, result, log)
        result["sequences"] = SEQ.run(crawl, seqs or [])
        result["axe_missing"] = bool(crawl.a11y and not crawl.axe)
        if variant.get("dir"):
            result["expect_dir"] = variant["dir"]
        if prof.get("fit_check"):
            result["frame_fit"] = page.evaluate(FRAME_FIT_JS)
        calls = page.evaluate("window.__crawlCalls")
        result["service_calls"] = calls
        return result
    finally:
        browser.close()


def variant_name(board: str, variant: dict) -> str:
    """The report's name for a board state: the board alone for its day with a photo."""
    return board if variant["name"] == BASE["name"] else f"{board}@{variant['name']}"


def variant_sequences(board: str, cfg: dict, variant: dict) -> list[str]:
    """The sequences a board state runs: its own, else the board's set ones on the base
    state. By name, never by identity: a job's arguments are copies (a pool pickles
    them), and `variant is BASE` was False in every job, so the parallel crawl ran
    the kitchen's and the phone's base without their sequences (2026-12-02)."""
    if variant.get("sequences"):
        return list(variant["sequences"])
    return list(cfg["sequences"].get(board) or []) if variant["name"] == BASE["name"] else []


def _crawl_variant(port: int, board: str, cfg: dict, out: str, variant: dict, cdp: int | None = None) -> list[dict]:
    """One board state in its own Playwright and browser: [(name, result, fails)]."""
    from playwright.sync_api import sync_playwright
    name = variant_name(board, variant)
    with sync_playwright() as pw:
        t0 = time.time()
        result = crawl_board(pw, port, board, cfg, os.path.join(out, name),
                             log=lambda s, n=name: print(f"[{n}] {s}", flush=True), variant=variant,
                             seqs=variant_sequences(board, cfg, variant), cdp=cdp)
        fails = judge(board, result) + SEQ.judge(result.get("sequences") or [])
        # Nothing the crawl presses may reach the house.
        if result.get("service_calls"):
            fails.append(f"SAFETY service calls made: {json.dumps(result['service_calls'])[:200]}")
        json.dump(result, open(os.path.join(out, f"{name}.json"), "w"), indent=1, default=str)
        return [{"name": name, "fails": fails, "surfaces": len(result["surfaces"]),
                 "presses": len(result["edges"]), "sequences": len(result.get("sequences") or []),
                 "seconds": round(time.time() - t0), "load": [round(x, 1) for x in os.getloadavg()]}]


def _crawl_board_variants(port: int, board: str, cfg: dict, out: str) -> list[dict]:
    """Every state of one board, in order (the serial crawl)."""
    return [x for variant in cfg["variants"].get(board, cfg["variants"]["*"])
            for x in _crawl_variant(port, board, cfg, out, variant)]


def _theme_contrast(port: int, theme: str, cfg: dict, out: str, cdp: int) -> list[dict]:
    """One theme on the set's boards, by day and at night: every surface a
    shallow crawl reaches, its text judged for contrast (audit.js)."""
    from playwright.sync_api import sync_playwright
    t0 = time.time()
    fails, surfaces = [], 0
    with sync_playwright() as pw:
        for board in cfg["boards"]:
            prof = PROFILES[board]
            passes = [(phase, "") for phase in cfg.get("phases", PHASES)]
            if cfg.get("rtl"):
                passes.append(("day", "&locale=ar"))
            for phase, extra in passes:
                rtl = bool(extra)
                name = f"{board}@{theme}-{phase}" + ("-rtl" if rtl else "")
                browser = pw.chromium.launch(args=[f"--remote-debugging-port={cdp}", "--remote-debugging-address=127.0.0.1"])
                try:
                    ua = {"user_agent": PHONE_UA} if prof.get("mobile") else {}
                    ctx = browser.new_context(viewport={"width": prof["w"], "height": prof["h"]}, device_scale_factor=prof["dpr"],
                                              has_touch=True, is_mobile=bool(prof.get("mobile")), timezone_id="UTC", **ua)
                    page = ctx.new_page()
                    page.goto(f"http://127.0.0.1:{port}/crawl/index.html?board={board}&touch={prof['touch']}"
                              f"&theme={theme}&phase={phase}{extra}")
                    page.wait_for_function("window.__crawlReady === true", timeout=30000)
                    time.sleep(4)
                    crawl = Crawl({"host": "127.0.0.1", "port": cdp, "page_match": "/crawl/"}, os.path.join(out, name),
                                  max_depth=cfg["depth"], max_steps=cfg["steps"], scroll=bool(prof.get("mobile")),
                                  invariants=False, log=lambda _s: None)
                    result = crawl.run()
                finally:
                    browser.close()
                surfaces += len(result["surfaces"])
                if rtl:
                    result["expect_dir"] = "rtl"
                    fails += [f"{f.split(' ', 1)[0]} {name} {f.split(' ', 1)[1]}" for f in judge(board, result)
                              if f.split(" ", 1)[0] in THEME_RTL_CHECKS]
                    continue
                for key, sf in result["surfaces"].items():
                    if sf["audit"].get("lowContrast"):
                        fails.append(f"CONTRAST {name} {key}: {json.dumps(sf['audit']['lowContrast'])[:200]}")
    return [{"name": f"theme-{theme}", "fails": fails, "surfaces": surfaces, "seconds": round(time.time() - t0)}]


def _phone_music(port: int, which: str, devices: list[str] | None = None, part: str = "all") -> list[dict]:
    """The music probe: every part, or a phone's `states` or `sheets` alone."""
    from playwright.sync_api import sync_playwright
    t0 = time.time()
    with sync_playwright() as pw:
        fails = PM.run(pw, port, which, log=lambda s: print(s, flush=True), devices=devices,
                       states=part != "sheets", sheets=part != "states")
    return [{"name": "phone-music", "fails": fails, "seconds": round(time.time() - t0)}]


# A board state's rough seconds on the runner (fast set), when no timings file
# says better: only the order jobs start in depends on it.
BOARD_SECONDS = {"kitchen": 155, "phone": 225, "livingtab": 160, "standalone": 60, "pocket": 170}


def estimate(board: str, cfg: dict, variant: dict) -> float:
    if variant.get("crawl") is False:
        return 30
    base = BOARD_SECONDS.get(board, 150) * (1 if cfg["steps"] <= 60 else 4)
    return base + 5 * len(variant_sequences(board, cfg, variant))


def default_max_jobs() -> int:
    """The most browsers one crawl runs (--jobs auto) when UIQA_MAX_JOBS does not
    say: one and a half per core. On the idle 8-core runner 12 at once held
    3.5 cores busy and the timings were as clean as one at a time (PRESS p95
    18 ms, no retimes, 2026-12-02); capacity.py keeps it lower while the host
    is busy."""
    return max(1, capacity.ncpu() * 3 // 2)


def default_host_slots() -> int:
    """Browsers at once across every crawl on the host (UIQA_HOST_SLOTS): two
    per core, so lanes share them and capacity.py's CPU rule is the one that bites."""
    return max(1, capacity.ncpu() * 2)


def load_timings(path: str | None) -> dict:
    try:
        with open(path) as f:
            got = json.load(f)
        return {k: float(v) for k, v in got.items()} if isinstance(got, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def save_timings(path: str | None, past: dict, results: list) -> None:
    if not path:
        return
    now = dict(past)
    for label, seconds in getattr(results, "seconds", {}).items():
        now[label] = seconds
    try:
        tmp = f"{path}.{os.getpid()}"
        with open(tmp, "w") as f:
            json.dump(now, f, indent=1, sort_keys=True)
        os.replace(tmp, path)
    except OSError:
        pass


class _Results(list):
    seconds: dict


def _job(conn, fn, args) -> None:
    capacity.close_inherited()
    try:
        out = ("ok", fn(*args))
    except BaseException:  # noqa: BLE001 - the parent reports it as the job's failure
        import traceback
        out = ("crash", traceback.format_exc())
    try:
        conn.send(out)
    finally:
        conn.close()


def run_pool(work: list, order: list[int], adm, poll: float = 1.5, log=None) -> list:
    """Run work [(label, fn, args)] in forked processes, starting them in `order`
    as `adm` (capacity.Admission) allows; the results come back in work's order.
    fork: the jobs reach the page server this process runs (a thread here). A job
    that dies is a red line in the report, never a lost one."""
    import multiprocessing
    import multiprocessing.connection
    log = log or (lambda s: print(s, flush=True))
    ctx = multiprocessing.get_context("fork")
    pending, running = list(order), {}
    results = _Results([None] * len(work))
    results.seconds = {}
    said, said_at = "", 0.0
    while pending or running:
        adm.tick(len(running))
        while pending and adm.may_start(len(running), pending[0]):
            i = pending.pop(0)
            r, w = ctx.Pipe(duplex=False)
            proc = ctx.Process(target=_job, args=(w, work[i][1], work[i][2]), daemon=False)
            proc.start()
            w.close()
            running[i] = (proc, r, time.time())
            log(f"uiqa: start {work[i][0]} ({len(running)} running)")
        if pending and adm.why and (adm.why.split(":")[0] != said or time.time() - said_at > 60):
            said, said_at = adm.why.split(":")[0], time.time()
            log(f"uiqa: {len(running)} running, {len(pending)} waiting: {adm.why}")
        ready = multiprocessing.connection.wait([r for _, r, _ in running.values()], timeout=poll)
        for i, (proc, r, started) in list(running.items()):
            if r not in ready:
                continue
            try:
                status, val = r.recv()
            except EOFError:
                proc.join()
                status, val = "crash", f"the job ended with exit status {proc.exitcode} and no result"
            proc.join()
            r.close()
            adm.done(i)
            del running[i]
            label = work[i][0]
            results.seconds[label] = round(time.time() - started)
            if status == "ok":
                results[i] = val
            else:
                log(f"uiqa: {label} crashed:\n{val}")
                last = val.strip().splitlines()[-1][:200] if val.strip() else "?"
                results[i] = [{"name": label, "fails": [f"CRASH {label}: {last}"], "surfaces": 0, "presses": 0,
                               "sequences": 0, "seconds": results.seconds[label], "load": [0, 0, 0]}]
    return results


def picked(label: str, picks: list[str]) -> bool:
    """Is a job named by --only/--first? By its report name; `board@*` is every
    state of a board; `phone-music` is each of the phones' parts."""
    for p in picks:
        if p == label or (p.endswith("@*") and (label == p[:-2] or label.startswith(p[:-1]))):
            return True
        if p == "phone-music" and label.startswith("phone-music:"):
            return True
    return False


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("harness")
    ap.add_argument("out")
    ap.add_argument("--set", default="fast", choices=list(SETS))
    ap.add_argument("--boards", default=None)
    ap.add_argument("--sequences-only", action="store_true", help="skip the crawl: the set's sequences alone (never strict)")
    # Jobs at once, one browser each: a number (that many, whatever the host is
    # doing), or `auto` (capacity.py: another browser only while the host has
    # the cores and memory for it, up to --max-jobs, within the runner-wide
    # slots of --slots). 1, the default, is the serial crawl, in this process.
    # Timings stay judged on the median of RETRIES tries, and every board records
    # the host load it saw.
    ap.add_argument("--jobs", default=os.environ.get("UIQA_JOBS") or "1")
    ap.add_argument("--max-jobs", type=int, default=int(os.environ.get("UIQA_MAX_JOBS") or 0) or None)
    ap.add_argument("--slots", default=os.environ.get("UIQA_SLOTS_DIR") or None,
                    help="a directory shared by every crawl on this host: its browser slots")
    ap.add_argument("--host-slots", type=int, default=int(os.environ.get("UIQA_HOST_SLOTS") or 0) or None)
    ap.add_argument("--timings", default=os.environ.get("UIQA_TIMINGS") or None,
                    help="a JSON file of each job's last seconds: the longest start first")
    ap.add_argument("--only", default=os.environ.get("UIQA_ONLY") or None,
                    help="only these jobs, by their report names (kitchen@larger-text, phone@*, theme-mono)")
    ap.add_argument("--first", default=os.environ.get("UIQA_FIRST") or None,
                    help="these jobs first; the rest only when they are green")
    args = ap.parse_args(argv)
    auto = args.jobs == "auto"
    jobs = (args.max_jobs or default_max_jobs()) if auto else max(1, int(args.jobs))
    cfg = {**SETS[args.set], "sequences_only": args.sequences_only}
    boards = args.boards.split(",") if args.boards else cfg["boards"]
    only = [x for x in (args.only or "").split(",") if x]
    first = [x for x in (args.first or "").split(",") if x]
    # A job per board state when jobs are picked by name, as when they run at once.
    apart = jobs > 1 or bool(only or first)
    os.makedirs(args.out, exist_ok=True)
    srv, port = serve(args.harness)
    # The work, in the order a serial crawl does it; the report keeps that order
    # whatever order the jobs end in. (label, fn, args, estimated seconds)
    work = []
    for board in boards:
        if apart:
            # A job per board state, each its own browser and DevTools port.
            for variant in cfg["variants"].get(board, cfg["variants"]["*"]):
                work.append((variant_name(board, variant), _crawl_variant,
                             (port, board, cfg, args.out, variant, 9500 + len(work)),
                             estimate(board, cfg, variant)))
        else:
            work.append((board, _crawl_board_variants, (port, board, cfg, args.out), 0))
    # Music mode on a phone, at the phones' glasses, and the page under every phone sheet.
    # Only for the sets the probe has (fast, full): the edge set crashed here on a KeyError.
    if "phone" in boards and not args.sequences_only and args.set in PM.SETS:
        if apart:
            # A job per phone, and its sheets apart (each opens its own state):
            # the probe's devices are independent, each its own browser.
            for d, states in PM.SETS[args.set].items():
                if states:
                    work.append((f"phone-music:{d}", _phone_music, (port, args.set, [d], "states"), 15 + 45 * len(states)))
                if d in PM.SHEET_DEVICES:
                    work.append((f"phone-music:{d}:sheets", _phone_music, (port, args.set, [d], "sheets"), 180))
        else:
            work.append(("phone-music", _phone_music, (port, args.set), 0))
    # Every theme, by day and at night (not with --boards: a board alone is a quick look).
    if args.set in THEME_CONTRAST and not args.boards and not args.sequences_only \
            and (not only or any(p.startswith("theme-") for p in only)):
        tc = THEME_CONTRAST[args.set]
        work += [(f"theme-{theme}", _theme_contrast, (port, theme, tc, os.path.join(args.out, "themes"), 9450 + i),
                  30 * len(tc["boards"]) * len(PHASES) * (2 if tc["depth"] > 1 else 1))
                 for i, theme in enumerate(THEMES)]
    if only:
        missing = [p for p in only if not any(picked(w[0], [p]) for w in work)]
        if missing:
            print(f"uiqa: --only names no job of the {args.set} set: {', '.join(missing)}. Its jobs: "
                  + " ".join(w[0] for w in work), flush=True)
            return 2
        work = [w for w in work if picked(w[0], only)]
        print(f"uiqa: only {len(work)} job(s): {' '.join(w[0] for w in work)}", flush=True)
    t0 = time.time()
    peak = 1

    def run(part: list) -> list:
        """The jobs of `part` (indexes into work): each one's items, in part's order."""
        nonlocal peak
        if jobs > 1 and len(part) > 1:
            past = load_timings(args.timings)
            # The longest first, so the last to end is a short one (the report keeps
            # the serial order).
            order = sorted(range(len(part)), key=lambda i: -past.get(work[part[i]][0], work[part[i]][3]))
            slots = capacity.Slots(args.slots, args.host_slots or default_host_slots()) if args.slots else None
            adm = capacity.Admission(min(jobs, len(part)), slots, adaptive=auto)
            print(f"uiqa: {len(part)} jobs, " + (f"up to {adm.max_jobs} at once as the host has room"
                  + (f" (runner-wide slots: {slots.size})" if slots else "") if auto else f"{adm.max_jobs} at once"),
                  flush=True)
            t1 = time.time()
            got = run_pool([(work[i][0], work[i][1], work[i][2]) for i in part], order, adm)
            print(f"uiqa: {round(time.time() - t1)} s, at most {adm.peak} jobs at once", flush=True)
            save_timings(args.timings, past, got)
            peak = max(peak, adm.peak)
            return list(got)
        return [work[i][1](*work[i][2]) for i in part]

    def is_red(done: list) -> bool:
        return any(triage(x["fails"], strict_set=False)[0] for x in done)

    # The jobs red in the last crawl first (--first); the rest only when they
    # are green: a fix that did not work is red in minutes, with every other
    # job named as not run.
    head = [i for i, w in enumerate(work) if first and picked(w[0], first)]
    rest = [i for i in range(len(work)) if i not in head]
    not_run: list[str] = []
    results: list = [None] * len(work)
    if head and rest:
        print(f"uiqa: phase 1 of 2: the {len(head)} job(s) red in the last crawl: {' '.join(work[i][0] for i in head)}",
              flush=True)
        for i, done in zip(head, run(head)):
            results[i] = done
        if any(is_red(results[i]) for i in head):
            not_run = [work[i][0] for i in rest]
            print(f"uiqa: phase 1 is red: the other {len(rest)} job(s) were not run: {' '.join(not_run)}", flush=True)
        else:
            print(f"uiqa: phase 1 is green: phase 2 of 2, the other {len(rest)} job(s)", flush=True)
            for i, done in zip(rest, run(rest)):
                results[i] = done
    else:
        for i, done in zip(range(len(work)), run(list(range(len(work))))):
            results[i] = done
    results = [done for done in results if done is not None]

    items = [x for done in results for x in done]
    # The phones' parts, run apart, are one report line as in a serial crawl.
    music = [x for x in items if x["name"] == "phone-music"]
    if len(music) > 1:
        merged = {"name": "phone-music", "fails": [f for x in music for f in x["fails"]],
                  "seconds": max(x["seconds"] for x in music)}
        items = [x for x in items if x["name"] != "phone-music"] + [merged]
    summary, failed, seen_all = {}, False, []
    for item in items:
        name, fails = item["name"], item["fails"]
        red, xfail, _ = triage(fails, strict_set=False)
        seen_all.extend(fails)
        failed = failed or bool(red)
        if name == "phone-music":
            summary[name] = {"seconds": item["seconds"], "fails": red, "xfail": xfail}
            print(f"== phone-music: {len(red)} failures, {len(xfail)} known, {item['seconds']} s", flush=True)
        elif name.startswith("theme-"):
            summary[name] = {"surfaces": item["surfaces"], "seconds": item["seconds"], "fails": red, "xfail": xfail}
            print(f"== {name} (day and night): {item['surfaces']} surfaces, {len(red)} failures, "
                  f"{len(xfail)} known, {item['seconds']} s", flush=True)
        else:
            summary[name] = {"surfaces": item["surfaces"], "presses": item["presses"],
                             "sequences": item["sequences"], "seconds": item["seconds"],
                             "load": item["load"], "fails": red, "xfail": xfail}
            print(f"== {name}: {item['surfaces']} surfaces, {item['presses']} presses, "
                  f"{item['sequences']} sequences, {len(red)} failures, {len(xfail)} known, "
                  f"{item['seconds']} s, host load {item['load'][0]}", flush=True)
        for f in red + xfail:
            print(f"   {f}", flush=True)
    # Strict marks: only where the whole fast set ran (one board alone may not reach them).
    _, _, xpass = triage(seen_all, strict_set=args.set == "fast" and not args.boards and not args.sequences_only
                         and not only and not not_run)
    for f in xpass:
        print(f"   {f}", flush=True)
    summary["xpass"] = xpass
    summary["jobs"] = args.jobs
    summary["peak_jobs"] = peak
    summary["first"] = [work[i][0] for i in head] if head and rest else []
    summary["not_run"] = not_run
    summary["only"] = only
    summary["seconds"] = round(time.time() - t0)
    failed = failed or bool(xpass)
    srv.shutdown()
    with open(os.path.join(args.out, "gate.json"), "w") as fh:
        json.dump(summary, fh, indent=1)
    # The words after RED are read by scripts/ci_flaky.py: a crawl stopped after
    # its first phase is never retried into green (the rest never ran).
    print("UIQA-CRAWL " + ((f"RED (stopped after the jobs red in the last crawl: {len(not_run)} job(s) not run)" if not_run
                            else "RED") if failed else "GREEN"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
