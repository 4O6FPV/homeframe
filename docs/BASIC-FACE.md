# The basic view for old iPads

An iPad that stops at iOS 12 (iPad Air 1st generation, iPad mini 2 and 3), or one
still on iOS 15.3 or older, cannot run Homeframe's boards. Paired as a screen, it
shows the **basic view** instead: a small page with the time, the weather and the
room's lights. It was a page that said "this browser is too old" before.

## What it shows

- the time and date, large, kept from the server's clock (an old iPad's own clock
  is often wrong);
- the weather now, with today's high and low;
- the room's OK-to-wake clock while it has its say, under the date, with a moon,
  a rising sun or a sun ([ok-to-wake](help/ok-to-wake.md)), kept at night when
  the rest dims, and trash day from the evening before and on the day;
- the next three events on the board's calendars;
- the tiles of the screen's board that have a plain version: lights, fans and
  switches (tap to switch, where the screen may), blinds, garage doors and the
  thermostat (shown, never switched);
- sensor tiles as readings: a temperature, a humidity, a battery level, and whether
  a door or a window is open (never a button);
- the board's scenes as a row of buttons under the tiles: its scene tiles and the
  room's own scenes, up to six, where the screen may run them;
- a dark, quiet page at night: the screen's own night hours, or when the house's
  sleep entity says asleep;
- the screen's theme, as its ground, ink and accent colors.

Tiles with no plain version (a camera, a speaker, a TV, a timer, a sensor of any
other kind) are left out. The
screen's page in the admin says the screen shows the basic view and how many tiles
it leaves out; the iPad never shows a gap.

A tile or a scene the board guards with a PIN asks for a PIN on a pad of digits
first: any adult's own PIN, and the one typed is written down as theirs. The server checks it; the iPad never keeps it. Five wrong PINs in ten
minutes (or twenty in a day) lock that screen's pad until they age out. A PIN with
letters in it cannot be typed there, and with no adult's PIN set in the house a
guarded tile is shown and cannot be switched.

There is no menu, music, intercom, messages, alarms, photos or voice on it.

## Setting one up

1. On the iPad, open `http://<your server>:8080/pair` in Safari. It shows a code,
   and says the screen will show the basic view.
2. In the admin, **Screens → Add a screen → Enter the code on the screen**, and
   give it a room or a board as for any screen.
3. Set Auto-Lock to Never while it is plugged in, and turn on **Guided Access**
   (Settings → Accessibility) to keep it on the page.
4. To fill the display, use Safari's **Share → Add to Home Screen** once the basic
   view is showing, and open it from the new icon. Its first opening pairs the
   icon with a key of its own; from then on it opens the basic view straight
   away, and again after the iPad restarts, with nothing to pair a second time
   (see "The Home Screen icon" below). (Not yet checked on a real iPad.)

An iPad that is later updated to iPadOS 15.4 or newer goes to its full board by
itself the next time the page loads.

## Which browser gets it

Nothing is decided from the browser's name. Each page checks what the browser can
do, as the "too old" message did:

| Browser | Opens its board (`/panel`, `/dashboards/…`) | Opens `/pair` |
|---|---|---|
| Safari 15.4+, Chrome 93+ | The full board. Nothing changed. | Pairs, then the full board. |
| Older, paired as a screen (Safari on iOS 12 to 15.3; Chrome before 93) | Sent to `/basic`: the basic view. | Pairs, then the basic view. |
| Older, not a screen (a person signed in on an old phone, a guest) | The "too old" page, which now also says an old iPad can be paired as a screen. | |
| Too old even for the basic view (no flexbox, `XMLHttpRequest` or `classList`; pairing needs `fetch`, so before iOS 10.3) | The "too old" page. | The message, and no code. |

The basic view is tested for iOS 12 and later. It is written to run on older
WebKit too, but nothing older is checked.

## How it works

For people changing it. The page is three files the server sends as they are
(`backend/homeframe/pages/basic.html`, `basic.css`, `basic.js`): no bundle, no
modules, no dependencies, about 31 KB together.

- **Routing.** `pages/wall-boot.js` runs first in every board's page. A browser
  without `Array.prototype.at` and `Object.hasOwn` is sent to `/basic`; `pages/pair.js`
  does the same after pairing. `/basic` serves the page only to a screen's own key
  (the pairing's cookie); anyone else is sent to `pages/unsupported.html`. A browser
  that can run the boards and lands on `/basic` is sent on to `/panel` (add
  `?keep=1` to look at the basic view from a current browser).
- **The model.** `GET /api/basic/face` (`api/basic.py`, made by
  `panels/basic_face.py`) answers with everything the page draws, already in the
  screen's language: the words are the server's (`eink/words.py`, the `basic_*`
  entries and the e-ink face's), so the page has no catalog and no i18n code. The
  first model is in the page itself, so it paints without a request.
- **Updates.** The page asks again every 20 seconds over `XMLHttpRequest`, not the
  boards' WebSocket. When the server is away it doubles the wait each time, up to
  five minutes, keeps what it last drew, and says "Reconnecting…" after the second
  miss. A page that hears a different build reloads itself, so a deploy reaches it.
- **A tap.** `POST /api/basic/tile` with the tile's key and on or off. The page
  never names an entity. The server finds the tile on the screen's own published
  board and applies what the boards' socket applies, in the same order: the board
  as the screen's profile is served it (`permissions.board_for`), the board's own
  scope (`control_scope`), then the service funnel with the
  screen as the caller (`services.call`: the profile's gate, the rate limit, the
  PIN, the audit). The cookie is the screen's key, so the call carries the CSRF header as
  every other screen call does.
- **A scene.** `POST /api/basic/scene` with the scene's key (`scene:` and its
  entity id, as the model gave it). The server runs it only when it is one of the
  board's scenes as this screen is served them (a scene tile shown now, or the
  window's `scenes`), and then by a tile tap's checks and funnel, as
  `scene.turn_on`. A scene the screen may not run is not in the model.
- **The PIN.** A tile or a scene whose entity the board guards (`control_scope`'s
  second set) carries `pin` in the model, and the page raises its pad before it
  sends. The digits are held in one script variable while the pad is up, go in the
  request's body (`pin`), and are written nowhere: no input element, cookie or
  storage; the pad puts itself away after 30 seconds untouched. The server passes
  them to `services.call` with `pin_owner` (chores/household.py), which checks
  them against each adult's stored hash, off the event loop, as it does for the
  socket (FR-SEC-5) and writes down whose PIN it was, and answers `pin_required` (none, or wrong) or
  `pin_locked`. Wrong PINs are counted for each screen (`PIN_TRIES` in
  `panels/basic_face.py`), in memory; a right one clears the count.
- **Reads.** The same sources the board uses, and no new ones: the screen's board
  (`presence.choose_for_panel`), the state store for exactly the entities shown,
  `weather.get_forecasts` (kept 15 minutes) and `calendar.get_events` (kept 5
  minutes) for the board's own weather and calendars.
- **The admin.** While a screen's basic page is asking, the screens list carries
  `basic_face` for it (when, tiles shown, tiles left out) and counts it as
  connected. It goes away when the screen opens the full boards.

### The Home Screen icon

A Home Screen page on iOS runs in a browser of its own: it has none of Safari's
cookies, so the pairing's cookie is not there, and iOS has been known to empty a
Home Screen page's own storage. An icon made from `/basic` used to open the "too
old" page until the screen was paired a second time.

So the icon is paired by itself the first time it is opened, and from then on
keeps its pairing the way every other screen does (#148, #271,
`panels/home_link.py`):

- **The pass, in Safari's address.** Safari's basic page (paired, with the
  screen's key as its cookie) writes a **Home Screen pass** into its own address
  (`history.replaceState` in `basic.js`; the server puts it in the page as
  `data-home`). iOS makes the icon for the address the page has when **Add to
  Home Screen** is tapped, so the icon opens `/basic?home=<pass>`. The pass is
  not the screen's key: it is the screen's id, a fingerprint of its key's hash
  and a count, signed by the server.
- **Spent once, for a key of the icon's own.** The first browser that opens the
  pass without the screen's key (the icon, the first time it is opened) gets a
  key of its own as a cookie (`hadash_basic_home`, `HttpOnly`, `SameSite=Lax`)
  and is sent on to `/basic` without the pass. The count moves on, so the same
  pass opens nothing after that: not a second opening, not a copy from Safari's
  history, a screenshot or a proxy's log. Of two openings at once, one wins.
  Safari opening its own address spends nothing (it has the screen's key), and
  once an icon has spent the pass, Safari's page shows the next one within a poll,
  so a new icon can still be made from Safari.
- **The icon's key is kept like the screen's.** Only its digest is stored, beside
  the screen's own. It has no date, as the screen's key has none (a wall iPad is
  restarted months apart). It opens the basic view's four routes and nothing else
  (not the boards, not the agent's routes), and a pass opens none of them: only
  the page spends one.
- **It ends as the screen's pairing ends**: a new token for the screen, a revoked
  token, pairing it again, or deleting it ends the icon's key too. One icon a
  screen, as one key a screen: an icon made from a later pass replaces the one
  before. The admin shows it on the screen's page (Diagnostics: "Home Screen
  icon: paired …, last opened … ago") with **Sign out the Home Screen icon**, which
  ends its key and any pass not spent yet; the screen keeps its own key. Its
  requests count for the screen's "browser seen" and basic view report as
  Safari's did.
- **An icon that lost its cookie is paired again.** If iOS empties the icon's
  cookies, or the admin signed it out, the spent pass in its address opens the
  pairing page, in the icon: pair it there with a code, as any screen that lost
  its key. An icon made before #271 (its pass had no count) is let in once more
  and paired the new way.
- The page and its redirects say `Referrer-Policy: no-referrer` (a header, and
  a `<meta name="referrer">` for a proxy that drops headers), and are never
  cached (`no-store`). Homeframe writes no access log (tested: the pass is never
  in the server's output).
- What is left: a pass nobody has spent yet sits in Safari's address and history
  on that iPad, like the screen's key in Safari's cookies beside it, until an
  icon spends it, the admin signs the icon out, or the screen is paired again.

Checked in tests: a browser with no cookies opens `/basic?home=<pass>` once and
gets a key that polls and taps; the same pass then opens the pairing page, from
anywhere; Safari's own opening spends nothing and its page shows the next pass;
a second icon replaces the first; a pass made before #271 pairs once; a new
token, a revoke, a deleted screen and the admin's sign out end the key; a
changed or made-up pass is refused; the page follows the poll's pass in its
address (jsdom). **Only a real old iPad can show** that iOS makes the icon for
the rewritten address, opens it full screen after a restart, and keeps the
icon's cookie (on iOS 12 a Home Screen page keeps cookies of its own, apart from
Safari's).

An iPad updated to iPadOS 15.4 or newer leaves the basic view for the full board,
which needs the pairing's cookie: an icon made before the update is then paired
once more.

### Languages

The basic view says its words in the screen's language (its own, else the
house's), in every language Homeframe ships: US and British English and Arabic,
laid out right to left. Its words are the `basic_*` entries of
`backend/homeframe/eink/words.py`, the same table and translation flow as the
e-ink faces ([TRANSLATING.md](TRANSLATING.md)), counted with them under "E-ink"
in the coverage. A test holds every language in `WORDS` to all of them, so a new
language cannot arrive with a half-English basic view; a language Homeframe has
no words for falls back to English. The pairing page (`/pair`) and the "too old"
page (`/pages/unsupported.html`) are said in the house's language, from the same
table (a screen has no language of its own before it is paired): the files are
the English pages, and `api/pages.py` (`said`) puts the language's words in place
of the English ones as it serves them, with `lang` and `dir` on `<html>`. A test
holds the English in the table to the files, character for character.

### The old-WebKit guard

No browser in CI is as old as iOS 12, so the rules are held from the files
(`frontend/tools/old-webkit.js`, run by `frontend/tools/old-webkit.test.js`; `node
tools/old-webkit.js` in `frontend/` prints what it finds):

- `basic.js` parses as ES5, names no global an old WebKit lacks (`fetch`,
  `Promise`, `Map`, the observers) and calls none of the newer methods ES5's
  grammar cannot rule out (`.includes(`, `.closest(`, `Object.assign(`). No Pointer
  Events: taps are `click`.
- `basic.css` uses none of: `gap`, `clamp()`/`min()`/`max()`, `:is()`/`:where()`/
  `:has()`, `:focus-visible`, logical properties, `inset`, `aspect-ratio`,
  `color-mix()` and the newer color functions, dynamic viewport units. Sizes are
  a `px` value with a `vmin` one after it; every color from a custom property has
  a plain one before it.
- `basic.html` loads no module and has no inline script or style.

`frontend/src/core/basic-face-page.test.js` runs the page's script in jsdom with
`fetch`, `Promise`, the observers, `Array.prototype.at` and `Object.hasOwn` taken
away, against a fake `XMLHttpRequest`: the clock, the polling and its back-off, a
tap and its refusal, and which browser is sent where.

`scripts/ci.sh` runs both whenever one of the three files changes
(`scripts/ci_select.py`, `SERVED_PAGES`), and in every full run.

### Not checked on a real device yet

The guard and the tests cannot stand in for an iPad. On a real one (iOS 12, and
one on iOS 15.0 to 15.3), check: pairing at `/pair` ends on the basic view; both
orientations fit with nothing cut off; a tap switches a light and the tile settles
within a few seconds; the clock is right when the iPad's own is wrong; the page
recovers by itself after Wi-Fi drops for ten minutes and after the iPad sleeps; the
Home Screen icon (step 4 above) opens the basic view, full screen and with no
second pairing, and again after a restart of the iPad (the address of the page
before the icon is made ends in `?home=…`); the night colors arrive on time. A
report is welcome.
