# Boards

A **board** is what a screen shows: a room's window, with the time and the day at the top and the room's tiles at the foot, over the household's photos. Every wall, tablet and phone runs one; a TV runs Homeframe for TV, and an e-ink display draws a picture of its room's board.

This page is how a board is made, how it is laid out on each kind of screen, how a household arranges it, and how a change reaches the screens.

## Made from the room

A board is generated, never drawn by hand from nothing:

- **Starter boards** (`backend/homeframe/core/starter.py`). A room with no board gets the board its kind of room wants, from what Home Assistant has in its area: a kitchen leads with timers, a bedroom is a bedside clock, a living room turns into what is playing. Every board carries the house: the weather, the next events, who is home, the doors (shown, never commanded).
- **Tiles & scenes** (Rooms → a room, `backend/homeframe/api/window.py`). Up to six tiles picked from the room's candidates (lights, blinds, speaker or TV, climate, fans, timers, cameras), named and ordered, plus the room's scenes.

Both build the same thing, through `compose_board`: one page, one `window` widget, whose `config.tiles` are the room's tiles. A republish keeps what the generator cannot know (the board's theme, its idle screen, its night, a tile's hand-chosen lights), and a starter board is made again only while nobody has changed it.

## Laid out by the screen

The runtime (`frontend/src/pages/window.js`, `window-tiles.js`, styles in `frontend/runtime/css/pages/window.css`) lays the tiles out for the glass it is on. Nothing is positioned by hand:

| Screen | The tiles |
| --- | --- |
| A wall, landscape | One row across the foot, equal widths |
| A tablet or wall upright | Two to a row under the time |
| A tablet off its dock | A house remote: its own tiles, two to a row |
| A phone-sized glass (the tablet app on a phone, #89) | Two to a row in a page that scrolls; an odd one out takes the row |
| A person's phone | The phone face: sections (rooms, climate, Quick tiles, cameras), the tiles that have no section of their own in Quick |
| A theme with its own layout (hero, grid, dense, roomy) | The theme's grid |

So one board works on a phone and on a wall.

## Arranged by the household (#121)

Arrange mode (Boards → a board → **Arrange tiles**, `frontend/admin/components/BoardArrange.tsx`) lets a household reorder, size (S, M, L), pin and hide tiles, give a tile a rule for when it shows, and duplicate a tile (the copy is the same tile drawn again under its own key, `arrange.copies`, with its own size, pin, place and rule). The help article is [Arranging a board](help/arranging-boards.md).

### The layer

The arrangement is `Dashboard.arrange` (`backend/homeframe/models/dashboard.py`), stored beside the board's pages, never inside the generated tiles:

```json
"arrange": {
  "order": ["camera:front_door", "light", "media:media_player.kitchen"],
  "tiles": {
    "camera:front_door": {"size": "l", "pinned": true, "when": {"after": "18:00", "before": "06:00"}},
    "timer:timer.oven": {"hidden": true},
    "light": {"size": "s", "when": {"presence": "room", "room": "kitchen", "sensors": ["binary_sensor.kitchen_occupancy"]}}
  }
}
```

- **Keys, not places.** A tile is named by what it is (`backend/homeframe/core/arrange.py` and `frontend/src/core/arrange.js`, `tile_keys` / `tileKeys`): `light` for the room's lights tile, `camera:<camera>`, `cover:group` for the room's blinds together, otherwise `<kind>:<entity>`; a second tile with the same key gets `#2`. A regeneration that reorders, relabels or adds tiles keeps the arrangement on the right ones. A key the board no longer has is kept and applies again if its tile comes back.
- **Applying it.** Pinned tiles first, then the rest, each group in `order`; a tile `order` does not name follows, in the generated order (a new light in the room appears at the end); hidden tiles are left out. Each tile then carries its `size` and `when`.
- **No layer, no change.** `arrange` is `null` on every board made before it, and `arrangeConfig` hands the runtime the very config it had: such a board is drawn exactly as before. No schema bump was needed: the field is optional and a server from before it ignores it.
- **Surviving regeneration.** `compose_board` starts a board from its own settings, `arrange` among them, so republishing Tiles & scenes keeps it. A starter board's ledger fingerprint leaves `arrange` out, so an arranged starter board still counts as a starter: it can be brought up to date, and its arrangement stays.

### One arrangement per shape (#149)

`arrange.shapes` holds a whole layer (`order`, `tiles`, `copies`) for a screen shape, `phone`, `tablet` (#240) or `tv`:

```json
"arrange": {
  "order": ["camera:front_door", "light"],
  "tiles": {"camera:front_door": {"size": "l", "pinned": true}},
  "shapes": {
    "phone": {"order": ["light", "camera:front_door"], "tiles": {"timer:timer.oven": {"hidden": true}}}
  }
}
```

- **In place of, not merged.** `resolve(arrange, shape)` (`resolveArrange` on the frontend) gives the one layer a shape draws: the shape's own where there is one, else the board's. Nothing is merged, so removing a rule or showing a hidden tile on one shape never needs a way to "undo" the board's. A shape's layer that says nothing means the tiles as generated on that shape.
- **Which shape a screen is.** `shape_of(form, device_class, glass)`: `phone` when the Homeframe app paired as a phone (`Panel.form`), the board's screen size has device class `phone`, or a browser says its glass is phone-sized; `tv` when the board's screen size has device class `tv`; `tablet` when the app paired as a tablet or the board's screen size has device class `tablet`; otherwise none, and the screen draws the board's layer. E-ink displays always draw the board's.
- **A wall's board in a phone's browser (#240).** The page adds `glass=phone` to its socket's address while its glass is phone-sized (`glassOf`, the same media query as the pocket layout, `PHONE_GLASS`), so the board is laid out for the pocket and arranged for phones. Only a browser is believed: a paired screen (a device token) is what it paired as, so a small upright wall panel keeps the board's layer.
- **The server resolves.** The panel socket's hello (`backend/homeframe/api/panel_ws/hello.py`) hands a screen `dashboard.arrange` already resolved, without `shapes`, so the runtime draws one layer as it always did. The admin resolves the same way for its preview. Both sides are tested against the `resolve` and `shape_of` cases in `backend/tests/fixtures/arrange_cases.json`.
- **Stored as before.** `shapes` is left out of the record while empty, and a record without it resolves to the very same layer for every shape: boards saved before this load, store and draw unchanged.
- **One subscription.** The rules of every shape's layer are in the board's subscription.
- **In Arrange mode.** "Arrange for" picks all screens or a shape. A shape starts as a copy of the board's layer and is removed whole; "Restore to generated" resets the layer being arranged (the board's, or one shape's, which stays its own and empty); "Restore every screen" clears everything.

### Sizes

Still a flow, not a free grid. With any size set, the row is `is-sized`:

- across: a small tile is half a medium one, a large one twice (1, 2 and 4 columns of a row of implicit tracks);
- upright, off the dock and on a phone-sized glass: two to a row, a large tile the whole row, a small one shorter;
- on a phone-sized glass, a tile left alone at the end of the two-to-a-row flow takes the whole row. The tiles mark it (`is-odd-out`, `markOdd` in `frontend/src/pages/window-tiles.js`) counting only the tiles that show now, so a tile a rule hides leaves no hole and a large tile counts as a row of its own;
- in a theme's own grid: a large tile takes two of its cells.

A row with no sizes has no `is-sized` and keeps its equal tiles.

### Rules ("only show when…")

`when` holds any of: a time window (`after`, `before`, HH:MM in the screen's own time; `after` past `before` runs through midnight), presence (`home`: one of `people` is home; `room`: one of `sensors` says someone is in `room`, an occupancy `binary_sensor` on or a person's `sensor.homeframe_<person>_room` naming the room by name or `room_id`), and an entity's state (`entity`, `state`, any case; `invert` for "is not"). Every gate set must hold.

A gate that cannot say (its entity missing, `unavailable` or `unknown`) makes the rule **undecided** unless another gate already says no. The same function decides on the screens (`decide` in `frontend/src/core/arrange.js`) and on the server for the e-ink pictures (`decide` in `backend/homeframe/core/arrange.py`), and both are tested against one set of cases, `backend/tests/fixtures/arrange_cases.json`.

On a screen (`installTiles`):

- the rules are decided before the first paint, from the states the face mounts with, so a tile a rule hides is never drawn and then taken away;
- showing is at once; hiding waits `HIDE_HOLD_MS` (a minute) of "no", so a blinking sensor does not make the row jump; a closed time window hides at once, re-decided on the minute;
- undecided keeps what the tile showed (no flicker while Home Assistant restarts); with nothing shown yet, the tile shows;
- a tile is hidden with `hidden` on its node, which stays in place: nothing is re-inserted under a finger.

The rules' entities are in the board's subscription (`collect_entity_ids`), so a screen hears about them, and a dead one is flagged by **Validate** like any other.

### The preview

Arrange mode's preview is the real runtime in a device frame (`DevicePreview`) at the shape chosen: the board's own screen, an upright tablet (800 x 1280), a TV (1920 x 1080), a phone-sized glass (412 x 915), or a person's phone face at home or away (`?face=phone`, `?face=phone-away`: the window mounted with its phone context set to away, `awayBoard`, never written to the board). It loads the board's saved draft with `?draft=1&arrange=draft`, and the admin posts the unsaved arrangement to it as it changes (`frontend/src/runtime/preview-arrange.js`): the board is drawn again with it at once. The admin posts the layer the previewed shape draws (`resolveArrange`): "This screen" is the shape the board's screen size says. The pin is honored only on a draft load, which needs an admin's session, and only from the same-origin page that framed it; a wall never listens.

A rule added in the editor decides before the draft is saved (#149): the preview asks the server, over its draft socket, for the entities the posted rules read (`{"type": "preview_watch", "entity_ids": [...]}`), their states come back as a `state_changed`, and the board is drawn again so the rule is decided before the paint. Only a draft preview's socket is answered (an admin's session); on any other socket the message is ignored, so a wall's subscription is always exactly its published board's.

## Custom tiles (#42)

A board can also hold tiles other people wrote ([CUSTOM-TILES.md](CUSTOM-TILES.md)): `Dashboard.custom_tiles`, beside the pages like the arrangement, so regenerating the room's tiles keeps them. The runtime appends them to the room's tiles (`withCustomTiles`, `frontend/src/core/custom-tiles.js`) before the arrangement is applied, under the key `custom:<placement id>`, so Arrange mode orders, sizes, pins, hides and rules them like any tile. Each one runs in a sandboxed frame and is handed only the entities an admin bound to it. They are drawn by the runtime only: the e-ink pictures, the basic face and Homeframe for TV never have one.

## Saving, publishing and history

A board has a draft and a published copy (`backend/homeframe/storage/dashboards.py`). The runtime reads only the published one; the admin's preview may read the draft (`?draft=1`, admins only). Publishing validates the draft, copies it to the published collection, keeps a version snapshot and tells every screen showing the board to reload. **History** lists the versions, and a rollback is a publish of an older one. The arrangement is part of the board, so all of this applies to it unchanged: undo and redo in the editor, save, publish, history and rollback.

**Duplicate board** (`POST /api/dashboards/{id}/duplicate`) copies the draft, arrangement and all, to `<id>-copy` as a new unpublished board.

## Where the code is

| What | Where |
| --- | --- |
| The board model, the arrangement's schema | `backend/homeframe/models/dashboard.py` |
| The arrangement's keys and rules (server, e-ink) | `backend/homeframe/core/arrange.py`, `backend/homeframe/eink/data.py` |
| Arrange mode's helpers | `backend/homeframe/api/arrange.py` |
| Generating a room's board | `backend/homeframe/api/window.py`, `backend/homeframe/core/window_plan.py`, `backend/homeframe/core/starter.py` |
| The arrangement on the screens | `frontend/src/core/arrange.js`, `frontend/src/pages/window-tiles.js`, `frontend/src/pages/window-phone.js` |
| Arrange mode | `frontend/admin/components/BoardArrange.tsx`, `BoardEditor.tsx` |
| The crawl's arranged board | `tools/uiqa/crawl/gate.py` (`arranged`, `arranged-rtl`), `frontend/src/harness/crawl-harness.js` (`?arrange=1`) |
