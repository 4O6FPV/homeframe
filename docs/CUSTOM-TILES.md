# Custom tiles

A **custom tile** is a tile somebody else wrote: a small package (a manifest and one script) that an admin adds from a file and places on a board like any other tile. It is for the thing Homeframe does not have a tile for: one big number, a pool's readings, a switch drawn your way.

It is also other people's code on your family's wall. So the whole design starts from one rule: **a custom tile is treated as hostile.** Its code runs in a worker, with no page and no network. It describes its card as a small tree of plain data and Homeframe draws it. It is shown only the things an admin chose for it, it can do only what an admin approved, and through Homeframe it can never reach a lock, a garage door or the alarm. Arbitrary scripts with full access to the house are not what this is, and never will be.

Custom tiles are **off until you switch them on** (Features → Custom tiles), and beta.

This page is three things: [the design](#design) (what was decided and why), [the developer guide](#writing-a-tile) (the manifest, the API, testing), and [the threat model](#threat-model) (what is defended, and what is not).

## Using one

1. **Features → Custom tiles**: switch it on.
2. **Design → Custom tiles → Add a tile from a file…** Choose a `.hftile` file. Homeframe reads it and shows what it is and everything it asks for (the kinds of things it reads, what it wants to do, its fingerprint) before anything is kept. **Add this tile** keeps it. Adding gives it nothing yet.

   Or, with **Community gallery** on too: **Design → Gallery**, a tile marked **Reviewed and signed**, **Install…**. The same review, with the maintainers' signature checked first ([Sharing a tile](#sharing-a-tile)).
3. **Boards → a board → Arrange tiles → Custom tiles → Add a custom tile.** Choose the thing for each entity the tile asks for, and tick what it may do. Every action starts unticked.
4. The tile is now a row in the Arrange list: order it, size it, pin it, hide it, give it "only show when…", like any tile. Save and publish.

Two examples come with Homeframe, in [`examples/custom-tiles/`](../examples/custom-tiles): **Big number** (reads one sensor) and **Light switch** (reads one light or plug and asks to toggle it).

A screen that stops a tile (it did not start, stopped answering, flooded, or kept sending what cannot be drawn) shows a plain card in its place and tells the admin: **Design → Custom tiles → Stopped on a screen**.

## Design

Grounded in how the built-in tiles work today:

- A room's board is one `window` widget whose `config.tiles` are **generated** from the room ([BOARDS.md](BOARDS.md), `backend/homeframe/api/window.py`). What the household adds on top lives **beside** the pages, never in them, so a regeneration keeps it: the arrangement is `Dashboard.arrange`.
- The runtime draws tiles in `frontend/src/pages/window-tiles.js`, from the states the panel socket sends. A screen's socket is **scoped to its board**: it is subscribed to exactly the board's entities (`collect_entity_ids`) and may command only those (`control_scope`), then every call passes the screen's or person's profile ([PERMISSIONS.md](PERMISSIONS.md)).
- Screens authenticate with a cookie (a paired screen's device token, or a person's session). Any script running in the board's page can use them.

### The decisions

1. **Where the tile lives: beside the board, like the arrangement.** A placement is `Dashboard.custom_tiles[]` (`backend/homeframe/models/dashboard.py`), not an entry in the generated `config.tiles`. Republishing a room's tiles keeps it. The runtime appends the board's custom tiles to the room's (`withCustomTiles`, `frontend/src/core/custom-tiles.js`) and then applies the arrangement, so a custom tile has a key (`custom:<placement id>`) and Arrange works on it unchanged: order, size, pin, hide, rules, copies, one arrangement per shape.

2. **The tile declares slots, the admin binds them.** A tile cannot name entities: it does not know your house, and a shared tile must work in any house. Its manifest declares **slots** ("a light", "a temperature sensor"): which kinds of entity fit, which attributes it reads, which actions it wants. The admin binds each slot to one real entity when placing the tile and ticks the actions. The tile only ever knows its entities by its own slot names; it is never told an entity id.

3. **The sandbox: a worker with no page, inside a frame with an opaque origin and no network.** Giving hostile code a page of its own, even a sandboxed one, was not enough: a page can hold resource hints (`<link rel="dns-prefetch">`, `preconnect`, `prerender`) that Chromium acts on whatever the page's policy says, and a page's script runs on a thread it can freeze. So a tile has no page at all. There are four layers, outermost first:

   - **The frame.** The board makes `<iframe sandbox="allow-scripts">` (nothing else: no `allow-same-origin`, forms, popups or top navigation). The document it loads (`GET /api/custom-tiles/frame/{id}/{hash}`, `backend/homeframe/tiles/frame.py`) carries its own `Content-Security-Policy`:

     ```text
     default-src 'none'; script-src 'sha256-…' 'sha256-…' 'sha256-…'; worker-src blob:; style-src 'sha256-…' 'sha256-…';
     frame-src 'none'; form-action 'none'; base-uri 'none'; webrtc 'block'; sandbox allow-scripts
     ```

     `sandbox allow-scripts` in the **response** as well as on the frame: an opaque origin even when someone opens the address by hand. No cookies, no storage, no same-origin anything. `default-src 'none'`: no fetch, XHR, WebSocket, image, font, script or stylesheet from anywhere, and there is no setting to give a tile a network. Scripts and styles by hash: exactly Homeframe's own three scripts and two style sheets, the same for every tile. **The tile's script is in no hash**: it is never a script of any page. The response also switches the device's features off by name (`Permissions-Policy`), is never cached as unchanging, and Homeframe's API refuses any request that says it is a prefetch (`Sec-Purpose`).
   - **Two documents.** A frame can always navigate *itself*, and only its **parent's** `frame-src` can stop that. So the response is an outer document holding Homeframe's small relay (`assets/relay.js`) and an inner `srcdoc` frame. `frame-src 'none'` on the outer one means the inner frame can load nothing else, ever. The inner document is Homeframe's too: the renderer (`assets/host.js`) and the tree's rules (`assets/tree.js`). No tile code runs in either document. Both are kept from version 1 as the second line: what a tile would still face if the renderer were ever subverted.
   - **The keeper.** The inner document starts a worker of Homeframe's own (`assets/keeper.js`), and the keeper starts the tile's worker. Every message a tile posts lands on the keeper's thread, where it is counted and checked. A flood, however fast, queues there; the page and the board never see it. The keeper asks the tile's worker for a beat, and terminates one that does not answer (a loop that never yields), floods, or keeps sending what is not the protocol.
   - **The tile's worker.** The tile's script runs here, after the API (`assets/worker.js`): a thread of its own with **no document, no window, no parent, no DOM**. It inherits the frame's policy (`worker-src blob:` allows exactly the two workers Homeframe starts): no network of any kind, no imported script, no `eval`. The API also removes what a tile has no use for (`fetch`, `WebSocket`, `importScripts`, `Worker`, …), as a courtesy on top of the policy, not as the boundary.

   **The card is a tree, drawn by Homeframe.** A tile cannot touch a page, so it describes its card: `homeframe.render({ type: 'column', children: [...] })`. The tree is plain data from a closed list: nine node types (`text`, `row`, `column`, `icon`, `bar`, `gauge`, `button`, `toggle`, `slider`), each with a fixed list of fields, every field a number, a true/false, one of a few named tokens (sizes, tones, gaps, the built-in icons), or text that is only ever shown as text. **There is no field for markup, an address, a style or a script**: no `href`, `src`, `style`, `class`, `html`; no `link`, `a`, `img`, `meta`, `form`, `iframe`. A tree with anything unknown in it is refused whole (`HomeframeTree.check`), on the keeper's thread and again in the page before `host.js` builds elements from it by type, with `textContent` for every string. So a resource hint, a link, an image, a form or a style is not something a tile is stopped from making: it is something a tile has no way to say.

   The board never puts anything the tile wrote into its own page and never evaluates it. The board draws the card and its label (the admin's words); Homeframe's renderer draws inside the frame.

4. **One port, a small versioned protocol, checked at every step.** The board and the frame talk over a `MessageChannel` port; the frame's page and the keeper, and the keeper and the tile, over the workers' own messages ([the protocol](#the-protocol)). The keeper lets through `hello` and `call` (a few fields, each a plain value) and checked trees. The board's bridge (`createBridge`) checks every message against the protocol and the placement before acting, drops unknown fields, and builds everything it sends from the placement, never from what the tile asked.

5. **Enforcement is on the server.** A tile's call reaches the server as an ordinary `call_service` frame marked `custom_tile: <placement id>`. Before anything else the server checks it against the placement and the installed manifest (`backend/homeframe/tiles/grants.py`): exactly one entity, through `target.entity_id`, which this placement binds, with this action approved, and only the data keys the action takes. Then it goes through **every check any press on that screen goes through**: the board's control scope, then the screen's or person's profile, the house's hard limits. So a tile can never do more than the screen it runs on, and never what Kid or Guest forbids.

   - **Never, in v1:** locks, alarm panels, covers that are garage doors, gates or doors, anything the house's hard rule names ([PERMISSIONS.md](PERMISSIONS.md), `is_sensitive`), scripts, scenes, automations, and generic services (`homeassistant.toggle` would reach a lock). No manifest can ask for them, no placement with them publishes (a board published with "publish anyway" is still refused at the call), and no call for them passes. The exceptions a household can make for a *person* (a temporary grant) do not apply to a tile. A tile can never supply a PIN.
   - **A group is every one of its members.** "All covers" has no device class and no telling name, and opens the garage. A group of covers, lights or switches lists its members in its state; the check follows them, however deep, when the board is validated and again on every call against the live state, and refuses the group if one member is a lock, an alarm, a garage door, a gate or a door.
   - **The screen's token is worth the tile's grant, no more.** An entity that is on a board only because a tile was given an action on it can be commanded from a paired screen only by a call marked as that tile's (and so held to the grant). The screen's own page, or anyone holding its device token, cannot switch it another way; with the feature off, not at all.
   - **Reading is not commanding.** An entity a tile only reads is added to the board's subscription and kept **out** of its control scope: placing a tile that shows the porch light must not make the porch light switchable from that wall.
   - **What a tile can read:** lights, switches, fans, covers, climate, media players, helpers, timers, counters, sensors, binary sensors, weather, the sun. Not cameras, people, device trackers, calendars or locks in v1. Some attributes are withheld whatever a manifest lists, because they name other entities of the house, hold an address with a key in it, or say where someone is: `entity_id`, `group_members`, `device_trackers`, `persons`, `user_id`, `entity_picture`, `entity_picture_local`, `access_token`, `latitude`, `longitude`, `gps_accuracy`, `location`. A manifest that lists one is refused.

6. **A performance budget per tile.**

   | Budget | Limit | When it is broken |
   | --- | --- | --- |
   | Package | `tile.js` 128 KB, file 256 KB, manifest 16 KB | refused at install |
   | Tiles | 3 on a board | the board does not save |
   | Start | `hello` within 6 s of the frame being on the glass | stopped (`load`) |
   | Liveness of the tile's worker | a beat from the keeper, one at a time, ten a second; one unanswered for 3 s | terminated, stopped (`unresponsive`) |
   | Busy time of the tile's worker | the time its beats wait for an answer: 2.5 s in any 5 s | terminated, stopped (`unresponsive`) |
   | Liveness of the frame | a ping from the board every 5 s; two missed | stopped (`unresponsive`) |
   | Messages from the tile | 120 in 10 s at the keeper | terminated, stopped (`flood`) |
   | Messages to the board | 40 in 10 s | stopped (`flood`) |
   | Calls | 10 in 10 s (the screen, and again the server) | refused (`rate_limited`), not queued |
   | The card | 64 nodes, 6 levels deep, 12 children, 160 characters of text | that tree is not drawn (a strike) |
   | Redraws | the latest tree, at most every 100 ms | coalesced |
   | States | at most one message per entity every 250 ms, the latest | coalesced |
   | Not the protocol, or a tree that is not one | 3 | terminated, stopped (`protocol`) |
   | A message to the board's window instead of the port | once | stopped (`protocol`) |
   | The frame leaving its document | once | blocked and stopped (`navigation`) |

   A stopped tile's workers are terminated and its frame removed, a plain card takes its place ("This tile stopped working"), and the screen reports it once (`POST /api/custom-tiles/report`); the admin sees it under Design → Custom tiles. A tile stopped for not answering stays off that screen for an hour.

   **A loop that never yields cannot freeze the board.** A tile's code runs on its own thread, and so does the keeper that watches it. A tile stuck in a loop leaves a beat unanswered and is terminated from outside within about three seconds; the board's thread, the frame's page and the other tiles never wait for it. A tile that posts messages as fast as it can fills the keeper's queue, not a page's, and is terminated at the 121st. Both are tested in a browser with a counter on the board's own thread.

   **The busy budget.** A page cannot read a worker's processor time or memory. What the keeper can see is how long each beat waits for its answer: an idle tile answers in a millisecond or two, and a tile whose thread is busy (computing, or filling memory) answers when its turn ends. The keeper adds up that waiting, and a tile that kept its beats waiting for more than half of any five seconds is terminated like one that never answers, a few seconds after it started, and stays off that screen for an hour. So a tile that is busy for a second at a time, with or without taking memory as it goes, is ended in about five seconds; before this budget it ran for as long as it was on a board, and a tile filling memory ran until the browser ended the page. Tested in a browser with both kinds of tile, a press on the board itself before and after, and the tile beside it still drawing. Time the keeper's own thread was kept waiting (a device under load, a page that was frozen) is not held against a tile. What this does not see is a tile busy in turns of a few hundredths of a second: see [What is not covered](#threat-model).

   A mark in the screen's storage ("loading", cleared at the tile's first answer or when the page leaves normally) is kept from version 1: if a page ever dies with a tile unproven, the tile stays off that screen for an hour and the admin is told (`crash`). A second mark ("running") is kept for as long as a tile runs and cleared when it is stopped or the page leaves normally. One left behind is not held against a tile (a power cut, a browser that was ended). Two within ten minutes is a page that keeps dying with that tile on it, which is what a tile that takes memory without end does: the same verdict, so a screen that reloads after a crash has its board back at the second reload.

7. **Where custom tiles do not run.** They run on wall screens, tablets and browsers showing a board, on the standard and high tiers. Everywhere else a custom tile shows a plain card with its name and "Not shown on this screen", or is left out:

   | Screen | Custom tiles |
   | --- | --- |
   | Wall, tablet, browser (standard or high tier) | run |
   | Low tier (a Pi 3, an old tablet), a board made for a TV | plain card (the server says so in the hello: `runs: false`) |
   | A browser with no frame sandbox, `MessageChannel` or workers | plain card |
   | A browser whose workers cannot start a worker (Chromium before 69, Safari before 15.5) | plain card ("This tile stopped working", reported as `load`) |
   | The phone face, the house's tiles off the dock | left out |
   | Homeframe for TV, the basic face, e-ink | left out (those are drawn without the runtime: `config.tiles` never holds a custom tile) |

8. **A versioned API with a compatibility check.** The manifest names the tile API it was written for (`"api": 2`). A server that does not speak it refuses the file at install, with a sentence that says which side to update. The board checks again at `hello`. **Version 1 is gone.** It gave a tile a page of its own (`homeframe.root`, a `tile.css`); the security review found that a page was the hole, and no screen runs it. It never shipped in a release. A tile written for it is refused at install; moving it to version 2 means replacing its DOM code with one `homeframe.render` call. From here on a version is frozen once released: anything added later is a new version, and a screen keeps speaking the ones it lists (`API_VERSIONS`).

9. **Updates: by hand, pinned by content hash.** A tile only ever arrives as a file an admin chose, or as a gallery tile an admin chose to install (the server downloads that one file then, and only then). There is **no auto-update**. Each installed version is kept under its **content hash** (sha256 over the three files), and a placement pins that hash: the board runs exactly the code that was reviewed. Installing a newer version changes no board. The board's Arrange page offers "Review and use version X": the things already chosen are kept where the new version still asks for them, and **every action is ticked again by hand** against what the new version asks for. Removing a version a board still uses is refused. If the files on disk no longer match their hash, the tile is not served.

10. **Sharing: by file, or through the gallery, reviewed and signed.** See [Sharing a tile](#sharing-a-tile).

### What it does not change

- A board without custom tiles is stored, served and drawn exactly as before: the field is left out of the record while empty, and `withCustomTiles` hands back the very config it got.
- A shared board (`.homeframe` file, the gallery) never carries custom tiles: the export is built from tile kinds and roles, and a placement names this house's entities.
- With the feature off, the server hands screens no custom tiles, serves no frame, and refuses any call marked as a tile's.

## Writing a tile

A tile is a folder with two files:

```text
big-number/
  manifest.json   what it is and everything it asks for
  tile.js         the tile
```

There is no stylesheet and no HTML: a tile describes its card and Homeframe draws it ([the API](#the-api-version-2)). A file with a `tile.css` is refused.

### The manifest

```json
{
  "schema": "homeframe-tile/v1",
  "id": "light-switch",
  "name": "Light switch",
  "version": "1.0.0",
  "api": 2,
  "description": "A large on/off switch for one light or plug, with its brightness.",
  "author": "Your name",
  "license": "MIT",
  "entities": [
    {
      "slot": "lamp",
      "label": "The light or plug to switch",
      "domains": ["light", "switch", "input_boolean"],
      "attributes": ["brightness"],
      "actions": ["light.toggle", "switch.toggle", "input_boolean.toggle"],
      "optional": false
    }
  ]
}
```

| Field | Rule |
| --- | --- |
| `schema` | `homeframe-tile/v1` |
| `id` | lowercase letters, digits and dashes, 3 to 40 characters; the tile's identity across versions |
| `name` | up to 40 characters; what the admin sees |
| `version` | `major.minor.patch` |
| `api` | the tile API version: `2` |
| `description`, `author`, `license` | optional plain text |
| `entities` | up to 8 slots |
| `entities[].slot` | the name your code uses: lowercase letters, digits, underscores |
| `entities[].label` | what the admin is asked for |
| `entities[].domains` | the kinds of entity that fit, from: `light`, `switch`, `input_boolean`, `fan`, `cover`, `climate`, `media_player`, `input_number`, `number`, `input_select`, `select`, `input_button`, `button`, `timer`, `counter`, `sensor`, `binary_sensor`, `weather`, `sun`, `input_text`, `input_datetime` |
| `entities[].attributes` | the attributes you read, by name (up to 12). You always get the state, the name, the unit and when it last changed; nothing else unless it is listed |
| `entities[].actions` | what you want to do (up to 6), from the table below; each must be a service of one of the slot's `domains` |
| `entities[].optional` | `true` when the tile works without it |
| `translations` | optional: the manifest's words in other languages, by language tag (`ar`, `pt-BR`; up to 40): `name`, `description` and `labels` (slot → label), each optional and held to the same rules as the English. The admin shows the whole tag's words, then its language's (`pt-BR`, then `pt`), and the manifest's own for anything missing |

Unknown fields are refused: a typo is an error, not a silent nothing.

**Words on the card** are the tile's own: `context.locale` (from `ready` and `onContext`) is the board's language tag, and the tile picks its words by it. The light switch example keeps a small table (`WORDS`, English and Arabic) and falls back to English. Both examples speak every language the admin ships.

**Actions** and the data each takes (anything else in `data` is refused):

| Kind | Actions |
| --- | --- |
| `light` | `turn_on` (`brightness_pct`, `color_temp_kelvin`: numbers), `turn_off`, `toggle` |
| `switch`, `input_boolean` | `turn_on`, `turn_off`, `toggle` |
| `fan` | `turn_on`, `turn_off`, `toggle`, `set_percentage` (`percentage`) |
| `cover` | `open_cover`, `close_cover`, `stop_cover`, `set_cover_position` (`position`). Never a garage door, a gate or a door |
| `climate` | `set_temperature` (`temperature`), `set_hvac_mode` (`hvac_mode`: text) |
| `media_player` | `media_play`, `media_pause`, `media_play_pause`, `media_next_track`, `media_previous_track`, `volume_set` (`volume_level`), `volume_mute` (`is_volume_muted`: true or false) |
| `input_number`, `number` | `set_value` (`value`) |
| `input_select`, `select` | `select_option` (`option`: text) |
| `input_button`, `button` | `press` |
| `timer` | `start` (`duration`: text), `pause`, `cancel`, `finish` |
| `counter` | `increment`, `decrement`, `reset` |

Ask for the least you need. The admin sees every line, and a tile that asks to switch things it only needs to read will not be trusted.

### The API (version 2)

Your script runs in a **worker**, after Homeframe's API, with one global: `homeframe`. A worker has no page: there is no `document`, no `window`, no element to touch. You describe your card as a tree of plain objects, Homeframe draws it, and a press comes back to you by the control's `id`.

> **Changed from version 1.** Version 1 gave a tile a page (`homeframe.root`) and a `tile.css`. Both are gone, with everything else a page has. Replace your DOM code with one `draw()` that calls `homeframe.render(tree)`, and your click handlers with `homeframe.on(id, fn)`. `ready`, `entity`, `onChange`, `onContext` and `call` are as they were.

```js
function draw() {
  var lamp = homeframe.entity('lamp');
  var on = Boolean(lamp) && lamp.state === 'on';
  homeframe.render({
    type: 'button', id: 'switch', grow: true, pressed: on,
    children: [
      { type: 'row', gap: 'm', children: [
        { type: 'icon', name: 'bulb', size: 'l', tone: on ? 'accent' : 'muted' },
        { type: 'text', text: on ? 'On' : 'Off', size: 'xl', weight: 'bold' }
      ] },
      { type: 'text', text: lamp ? lamp.name.slice(0, 60) : '', size: 's', tone: 'muted' }
    ]
  });
}

homeframe.on('switch', function () {
  homeframe.call('lamp', 'light.toggle')
    .then(function () { /* the house took it; the new state arrives by onChange */ })
    .catch(function (error) { /* error.code, error.message */ });
});

homeframe.ready(draw);      // context: { api, tile: { id, version }, size: 's' | 'm' | 'l', locale, dark, entities }
homeframe.onChange(draw);   // (slot, entity)
```

| | |
| --- | --- |
| `homeframe.api` | `2` |
| `homeframe.ready(fn)` | run `fn(context)` once the board has answered; at once if it already has |
| `homeframe.entity(slot)` | the latest state of one of your entities, or `null` (not bound, or not known yet) |
| `homeframe.onChange(fn)` | run `fn(slot, entity)` when one of your entities changes |
| `homeframe.onContext(fn)` | run `fn(context)` when the tile's size or the theme changes |
| `homeframe.render(tree)` | draw the card: the whole tree, each time |
| `homeframe.on(id, fn)` | run `fn(value, id)` when the control with that `id` is pressed or changed |
| `homeframe.call(slot, action, data)` | ask for an approved action; a Promise |

**An entity** as you see it:

```js
{
  domain: 'light',            // the kind of thing the admin chose
  state: 'on',                // always text, or null
  name: 'Desk lamp',
  unit: '',                   // for a sensor: '°C'
  changed: '2026-01-01T08:00:00Z',
  attributes: { brightness: 128 }   // only the ones your manifest lists
}
```

There is no entity id: use your slot names.

#### The tree

A node is a plain object with a `type` and that type's fields. **Anything else in it (an unknown type, an unknown field, a value of the wrong kind) and the whole tree is not drawn**; the reason is written to the frame's console. Three such trees and the tile is stopped. All text is shown as text: `<b>` is four characters.

| `type` | Fields (bold: required) |
| --- | --- |
| `text` | **`text`** (up to 160 characters), `size`, `tone`, `weight` (`regular`, `bold`), `align` (`start`, `center`, `end`), `wrap` (default: one line, cut with an ellipsis), `grow` |
| `row`, `column` | **`children`** (up to 12 nodes), `gap` (`none`, `xs`, `s`, `m`, `l`), `align` (`start`, `center`, `end`, `stretch`, `baseline`), `justify` (`start`, `center`, `end`, `between`), `pad` (`none`, `s`, `m`), `grow` |
| `icon` | **`name`**, `size` (`s`, `m`, `l`, `xl`), `tone` |
| `bar` | **`value`**, `min` (0), `max` (100), `tone`, `label` |
| `gauge` | **`value`**, `min` (0), `max` (100), `tone`, `label`, `text` (up to 12 characters, shown in the middle) |
| `button` | **`id`**, `label` (up to 60 characters) or `children` (text, icons, rows, columns; no controls), `variant` (`plain`, `outline`, `filled`), `tone`, `pressed`, `disabled`, `grow` |
| `toggle` | **`id`**, **`on`**, `label`, `disabled` |
| `slider` | **`id`**, **`value`**, `min` (0), `max` (100), `step` (1), `label`, `disabled` |

- **Sizes** (`text`): `xs`, `s`, `m`, `l`, `xl`, `hero`. They scale with the tile's own size on the board.
- **Tones**: `text`, `muted`, `accent` (the board's theme), `good`, `warn`, `bad`. There are no other colors.
- **Icons**: `alert`, `bolt`, `bulb`, `check`, `clock`, `down`, `droplet`, `fan`, `flame`, `home`, `leaf`, `minus`, `moon`, `music`, `pause`, `play`, `plug`, `plus`, `power`, `snow`, `sun`, `thermometer`, `up`, `wind`.
- **Ids**: lowercase letters, digits, `-` and `_`, starting with a letter, up to 32 characters, each used once in a tree.
- **Limits**: 64 nodes, 6 levels deep. Cut your own text to length (`name.slice(0, 60)`): a string that is too long refuses the tree.
- **Events**: a `button` calls your handler with no value; a `toggle` with the value it was asked to become (`true`/`false`); a `slider` with its number, at most every 150 ms while it is dragged. A control shows what your last tree said: after a toggle's press, render again with the new `on` (or with the entity's new state when it arrives).
- `label` on a control is what a screen reader says. Give every `toggle`, `slider` and icon-only `button` one.

**A call** resolves with `{ ok: true }` when the house took it and rejects with an `Error` whose `code` says why:

| `code` | Meaning |
| --- | --- |
| `not_allowed` | the admin did not give this tile that action on that entity, or the data is not what the action takes |
| `not_permitted` | this screen's or person's profile does not allow it (a Kid screen, a Guest); `message` is what the screen would say |
| `rate_limited` | too many calls at once |
| `not_connected`, `timeout`, `ha_error`, `failed` | the house did not answer or refused |

**What you cannot do**, by design: touch a page (there is none: no `document`, `window`, `parent`), reach the network in any way (`fetch`, `XMLHttpRequest`, `WebSocket`, `importScripts` and the rest are removed, and the policy would refuse them anyway), load an image or a font, use storage, use `eval` or `new Function`, or start a worker. Bundle what you need into `tile.js`, within 128 KB. Timers, `Promise`, `Intl`, `Date`, `Math`, `JSON` and typed arrays are all there.

**Staying alive.** Homeframe asks your worker for a beat ten times a second and the API answers for you, as long as your code yields. A beat left unanswered for three seconds (a loop that long) and the worker is terminated; so is a tile whose beats waited more than 2.5 seconds in any five, which is a tile that spends more than half its time computing. Do long work in short turns (`setTimeout` between them), and little of it. Send nothing you do not need to: redraw when something changed, not on a timer faster than a few times a second. 120 messages in 10 seconds stops the tile.

### The protocol

For the curious, and for anyone writing a second API layer. Every message is an object with `v: 2` and a `type`. The tile's worker talks to the keeper; what the keeper lets through reaches the frame's page and, for `hello` and `call`, the board, over one `MessagePort`.

| From | `type` | Fields | Reaches |
| --- | --- | --- | --- |
| tile | `hello` | `api` | the board |
| board | `init` | `api`, `tile`, `size`, `locale`, `theme`, `entities` (slot → entity) | the tile (the theme's colors stay in the frame) |
| board | `state` | `slot`, `state` (an entity, or `null`) | the tile |
| board | `context` | `size`, `theme` | the tile |
| tile | `render` | `tree` | the keeper, then the frame's page |
| frame | `event` | `id`, `value` | the tile |
| tile | `call` | `id` (a positive integer), `slot`, `action`, `data` | the board |
| board | `result` | `id`, `ok`, and on a refusal `code`, `error` | the tile |
| keeper | `beat` | `n` | the tile, which answers with the same |
| board | `ping` | `n` | the frame's page, which answers `pong` |
| keeper, frame | `stop` | `reason` (`load`, `unresponsive`, `flood`, `protocol`) | the board |

Before the port exists, three one-word window messages set it up: the relay tells the board `{hf:'frame', type:'boot'}`, the board gives the relay the port (`{hf:'board', type:'port'}`), and the frame's page tells the relay `{hf:'tile', type:'ready'}`. The board listens only to its own frame's window; the relay listens only to its parent and to the inner frame.

### Testing a tile

1. Start the demo as [DEMO.md](DEMO.md) says (one `docker run`), and sign in at `/admin` as `demo`.
2. **Features → Custom tiles**: switch it on.
3. Pack your folder: `python3 scripts/pack-tile.py examples/custom-tiles/big-number` writes `big-number-2.1.0.hftile` and prints its fingerprint. (Any zip with the two files at its top level works.)
4. **Design → Custom tiles → Add a tile from a file…**, then place it on the Kitchen board under **Boards → Kitchen → Arrange tiles**, save the draft and look at the preview, or publish and open the Kitchen wall.
5. Open the browser's developer tools on the board: the tile's frame is the inner of two under the card. Its console says why a tree was not drawn and what your script threw, and the tile's worker is listed under the frame for breakpoints.

A changed file is a new fingerprint: add it again, then on the board choose "Review and use version X" (bump `version`), or take the tile off and place the new one.

To check the sandbox yourself: `frontend/e2e/custom-tiles-sandbox.spec.mjs` runs hostile tiles in Chromium against the real frame document, its real response headers, the real keeper and renderer, and the real bridge (`cd frontend && npx playwright test e2e/custom-tiles-sandbox.spec.mjs`; it needs Python for the frame). Homeframe's CI runs it as the step `tiles-sandbox` (`scripts/tiles-sandbox.sh`, [CI.md](CI.md)) whenever a part of the sandbox changes. A leak is measured where it would arrive (a second server, a UDP port, the browser's own net log), each with a control that proves it would have been seen. Tests named "behind the renderer" run a page's worth of attempts inside the frame's own document, where no tile can run anything: they hold the second line.

## Sharing a tile

Two ways: a file, or the community gallery. Either way the admin sees everything the tile asks for, and its fingerprint, before anything is kept, and adding it gives it nothing until it is placed on a board.

### By file

- **Design → Custom tiles → Export…** downloads the installed tile as `<id>-<version>.hftile`: the same two files, so the same fingerprint on any Homeframe.
- The fingerprint is shown when a file is added and on every installed tile. A tile's author can publish it next to the file; the person installing compares.
- A tile added from a file is never "reviewed": the admin page marks it **From a file**, and its review says nobody reviewed it for Homeframe.

### Through the gallery: reviewed and signed

- **Submission** follows boards and themes ([SUBMIT-TO-GALLERY.md](SUBMIT-TO-GALLERY.md#a-custom-tile)): a folder in `gallery/` with `gallery.json` (`"kind": "tile"`), the `.hftile`, a preview picture from the demo, and the unpacked source beside it in `source/` (byte for byte what the file holds; the check refuses anything else) so a reviewer reads a diff, not a zip.
- **Review** is by a maintainer, against a checklist: the manifest asks for the least it needs; the code is readable (no minified or generated source without the source it came from); nothing tries to leave the sandbox; names from the house are handled as text; it stays inside the budget on a low-end tablet. The automated check (`python -m homeframe.packages.gallery check`, on every pull request) reads the file with the importer's own reader, holds the source to the file, and looks for personal data.
- **Signing.** After review a maintainer signs the tile offline with the project's tile-signing key (Ed25519; the private key never in the repository or CI): `python -m homeframe.tiles.signing sign KEYFILE gallery/<id>` writes `gallery/<id>/signature.json`. What is signed is the tile's id, version and fingerprint (`homeframe-tile-signature/v1\n<id>\n<version>\n<fingerprint>\n`), not the zip, so a signature vouches for exactly one version of one tile and for nothing else. The public keys Homeframe trusts are in its source (`backend/homeframe/tiles/signing.py`, `TRUSTED_KEYS`); there is no setting that adds one. An entry without a signature that verifies fails the check and is not published (`tools/gallery/gallery_index.py` refuses to build with one). The index lists `tile: {version, fingerprint, key, signature}` for each tile entry.
- **Installing.** A Homeframe reads the index only when an admin opens **Design → Gallery**. A tile entry is listed only if its signature verifies against this release's keys for exactly the id, version and fingerprint it claims; the others are counted ("N custom tiles in the list aren't shown") and never shown or downloadable. **Install…** downloads the file on the server, checks its size and checksum against the list, reads it with the importer's own reader, computes the fingerprint itself and holds it, the id and the version to the signed claim, and verifies the signature again, before the admin sees anything. Then the admin reviews what it asks for exactly as for a file, with **Reviewed and signed** on it, and **Add this tile** sends back the fingerprint the admin saw: the server checks everything again and refuses if the file is any other. Custom tiles must be switched on before anything is downloaded.
- **Reviewed, kept honest.** The signature is kept beside the installed version and checked again each time the admin page lists it: a version shows **Reviewed** only while its signature verifies for exactly its id, version and fingerprint against this release's keys. A file edited on disk is not served at all (its hash no longer matches); a key a later release stops trusting turns its tiles back into **From a file**.
- **A signature says "this is the file a maintainer reviewed", not "this is safe"**: the sandbox and the grant stay the defense, and the review says so. Nothing about the sandbox, the grant or the server's checks is different for a reviewed tile.
- **Withdrawal.** `gallery/revoked-tiles.json` lists withdrawn fingerprints with a reason from a closed list (`security`, `broken`, `withdrawn`), each signed by a maintainer like a tile (`python -m homeframe.tiles.signing revoke KEYFILE FINGERPRINT REASON`; the signature covers `homeframe-tile-revocation/v1\n<fingerprint>\n<reason>\n`); the index carries it as `revoked_tiles`. A Homeframe honors only withdrawals whose signature verifies against this release's keys: whoever could change the list on its way to a house cannot switch that house's tiles off. At each read of the index (when an admin opens Design → Gallery), Homeframe keeps every withdrawn fingerprint for good: a withdrawn tile is not served to any screen (the frame answers 404; the card says "This tile was withdrawn"; its calls are refused; a board with it does not publish), not exported, and not added again, from the gallery or from a file. The admin sees it marked **Withdrawn**, with why, under Design → Custom tiles, and can remove it. The gallery dropping a fingerprint from its list later does not bring the tile back.
- **Updates** stay by hand: the gallery says when a newer reviewed version exists ("Version 1.2.0 is installed; this one is newer"); installing it and moving a board to it is the same two steps as for a file.

**Decisions made stricter than the first design:** the signature covers id and version as well as the fingerprint; unsigned tile entries are not published, not listed and not downloadable, rather than shown marked; install needs the fingerprint the admin reviewed; withdrawals must be signed too, and a signed one is kept for good; there is no setting to trust another key; reviewed is re-verified on every listing rather than stored as a flag.

## Threat model

**The attacker** is the author of a tile (or whoever altered its file), whose code an admin installed and placed. The attacker wants to read the house (who is home, what the cameras see, the session), control it (locks, the garage, the alarm, anything), take over the admin, send what it learns somewhere, or break the screens.

**What stands in the way:**

| Attack | Defense |
| --- | --- |
| Read the board's page, the admin, another tile | A tile's code has no window to name: it runs in a worker (`document`, `window`, `parent`, `top` do not exist). Behind that, the frame's opaque origin (frame `sandbox`, and `sandbox` in the response's policy). Both tested in a browser. |
| Read cookies, tokens, storage | A worker has no `document.cookie`; its origin is opaque, so IndexedDB, caches and the origin's file system are refused. Session and device cookies are `HttpOnly` besides. Tested. |
| Call the server's API as the screen | The worker inherits `default-src 'none'`: fetch, XHR, WebSocket, EventSource, WebTransport, fonts, imported scripts and modules, and workers from an address never leave. Tested with the API's own removals switched off, so the policy alone is what is measured. |
| Send what it was shown to a server | No request (above). No page, so nothing a page can do: no resource hint, link, form, image, style, frame, window or navigation, because the tree a tile draws with has no way to say one. Tested three ways: every such thing written as a tree is refused (some eighty cases against the tree's rules); written as text it is drawn as text and the frame's document holds no element but the renderer's own; and in Chromium with an ordinary profile, where a page's hints do get out, the browser's own record shows not one name a tile chose was looked up and no request was made. |
| Read entities it was not given | The bridge builds every message from the placement: only bound slots, only declared attributes, no entity ids. The tile cannot ask for more: there is no message for it. Attributes that name other entities, hold a key or a place are withheld by name. Tested in a browser and in unit tests. |
| Read or steer another tile | Each tile is in its own worker under its own keeper in its own frame, each frame an opaque origin of its own. A worker has no handle on any other. Tested with two tiles on one board. |
| Call a service it was not given | Refused by the bridge, and again by the server on every call (`tiles/grants.py`), then the screen's own scope and profile. Tested at both, on a paired screen's token and on a Kid and a Guest screen. |
| Reach a lock, the garage, the alarm through Homeframe | Not expressible in a manifest; refused when the board is validated; refused at the call, by the house's own `is_sensitive` rule, for the entity and for every member of a group. Scripts, scenes and generic services are excluded because they could reach one. Tested. |
| Reach a device on the network that is not in Homeframe | No request leaves a worker, and a tile has no page to put a `prerender` hint in. Tested (above). |
| Use a screen's token for more than the tile was given | An entity that is on the board only for a tile takes that tile's marked calls and no others from a paired screen. Tested. |
| Smuggle a target through a call's data | Only the keys an action takes, each a plain number, text or true/false. Checked by the keeper, the bridge and the server. Tested. |
| Inject markup into the frame, the board or the admin | The frame's renderer builds elements by type from a checked tree and sets every string as text; it has no code path that parses markup. The board renders nothing a tile sends. The manifest's words are shown as text in the admin (React, no HTML), and may hold no character that reorders or breaks the text an admin reviews. The tile's script is carried in the frame's document as base64 in an element no browser runs. Tested. |
| Run code in a page | The policy names Homeframe's own scripts and styles by hash; the tile's script is not among them and only ever reaches a worker. No `eval`, no `new Function`, no string timers, in the worker or the page. Tested. |
| Confuse the keeper or the bridge (prototype names, odd types, deep or cyclic data, the frame's own words, ports, buffers or a canvas riding along, messages of many megabytes) | Every message is checked field by field on the keeper's thread; only own, known keys are copied; a tree is copied node by node into a new one, so nothing a tile attached goes further than the keeper. Tested in a browser. |
| Pass off a tile as reviewed (an edited gallery file, a list that names another file, a signature lifted from another tile or version) | The server lists a gallery tile only when the maintainers' signature verifies for exactly its id, version and fingerprint, computes the fingerprint of the file it downloads itself and holds it to that claim, and installs only the fingerprint the admin reviewed. "Reviewed" is re-checked against the signature at every listing. Tested. |
| Keep a withdrawn tile running | Signed withdrawals are kept for good at each read of the list; a withdrawn fingerprint is not served, called, published, exported or installed again. Tested. |
| Switch a house's tiles off by changing the list on its way | A withdrawal counts only with the maintainers' signature on its fingerprint and reason; an unsigned or forged one is ignored. Tested. |
| Swap the code after approval | A placement pins the content hash; the store serves a version only if its files still hash to its name. No auto-update. The frame is asked for again at every load, never cached as unchanging. Tested. |
| A malicious file (paths, links, a bomb, a password, a damaged or oddly packed member, a manifest nested thousands deep) | Known names read by exact name, nothing extracted to disk by name, sizes capped on what is actually read, and every way the reader can fail is a refusal with a sentence. Tested. |
| Flood a screen | Every message a tile posts lands on the keeper's thread, not a page's. The keeper terminates the tile at the 121st in ten seconds; the board hears only that it stopped. Tested with a tile that redraws without end and one that posts in a loop that never yields, with a counter on the board's own thread. |
| Freeze a screen | A tile's code runs on a thread of its own. A loop that never yields leaves a beat unanswered and the keeper terminates the worker, within about three seconds; a tile that is busy more than half the time is terminated within about five; the board's thread never waits. Tested (a loop after the first draw, a loop from the first line, a loop that also floods), with the tile beside it still running. |
| Use the device (camera, microphone, location, clipboard, full screen) | A worker has none of them; behind that they are refused to an opaque origin inside the board and switched off by name in the frame's response. Tested with a camera present and every permission granted to the board. |
| Fake reports to the admin | A report names an installed tile's hash, a board that has it and a reason from a fixed list; nothing a screen types is stored as text. |

**What is not covered. Read this before you trust a tile.**

- **A tile can lie on its own card.** It chooses the words, numbers and controls on its card: a wrong temperature, "Door locked" when it is not, a row of buttons made to look like a keypad. It has no text field, cannot send what you press anywhere and cannot use a PIN, but it can mislead. The label above the card is the board's; everything under it is the tile's.
- **A tile can misuse what it was given.** If you approve "turn it on" for the heater, the tile can turn the heater on at 3 am, up to the rate limit, whenever a screen showing it is on. Approve actions as you would hand someone a switch.
- **What you approve can reach further than it looks.** Homeframe refuses locks, alarms, garage doors, gates and doors by their kind, their class, their name, and as members of a group. It cannot see that a plain switch, button or helper starts an automation that unlocks the door, or that a relay named "Relay 2" is wired to the gate. If something you let a tile switch can open the house by way of Home Assistant, the tile can.
- **A tile can waste a screen's processor and memory.** A loop that never yields is ended after about three seconds, a tile that is busy more than half the time within about five, and the tile then stays off that screen for an hour. A tile written to stay under the busy budget is not ended: one that is busy in turns of a few hundredths of a second, yielding between them, keeps its beats waiting almost not at all (tested: turns of 20 ms), and keeps one processor core busy for as long as it is on a board, which a small tablet feels as heat and slowness, though the board's own thread keeps running. Where the browser offers a worker the graphics processor (WebGPU), a tile can load that too. **A tile can also take memory until the browser ends the board's page**: measured in Chromium, a worker that allocates as fast as it can crashes the page within seconds, sooner than any budget counted in seconds ends it, and the screen shows the browser's error page until something reloads it. A tile that takes memory more slowly is ended by the busy budget when filling it keeps its thread busy, and is not when it takes a little at a time in short turns. After the second such death within ten minutes the tile is kept off that screen for an hour and the admin is told; a screen that nothing reloads stays on the error page until someone does. There is no true cap to set: a browser gives a page no way to limit, or even measure, a worker's processor time or memory, and a tile that yields often enough looks from outside like one that is idle. The busy budget is the part of it that can be seen from outside. The sizes of what crosses to a page are capped (the tree, the calls; a message of any size is dropped on the keeper's thread). None of this reaches anything of the house; all of it is damage a hostile tile can do to a screen until it is taken off the board.
- **Timing.** A tile has no network and no other tile's handle, but two tiles written to cooperate, or a tile and another page on the same device, could signal each other through how busy the processor is. A few bits a second, between parties that are both already hostile.
- **Behind the renderer, Chromium still acts on resource hints.** If the frame's own document were ever made to hold a `<link rel="dns-prefetch">`, `preconnect` or `prerender`, Chromium with an ordinary profile would act on it whatever the policy says (a lookup, a connection, a blind `GET`), and it opens a connection for a frame's blocked navigation. No tile can put anything in that document: the renderer is Homeframe's, it builds from a closed list, and the tests above measure that nothing gets out. But it means the frame's policy is not a complete second line against exfiltration, so a bug in the renderer (`assets/host.js`, `assets/tree.js`: about 400 lines, with no markup parsing in them) would matter. The browser test keeps this on record ("behind the renderer").
- **A worker that starts a worker.** The keeper needs it (Chromium 69, Firefox 44, Safari 15.5 and later). An older browser shows the plain card instead of the tile. The policy allows workers from a blob (that is how Homeframe's two start), so a tile whose API removals were bypassed could start one of its own: it would be under the same policy, with no network, and would end with its parent. Tested.
- **Any signed-in screen can fetch an installed tile's code** if it knows the tile's id and fingerprint. A tile's code is not a secret; do not put one in it.
- **Browser bugs.** The worker, the sandbox and the policy are the browser's. A screen on an old, unpatched WebView has the ones that WebView has. This is the main reason low-tier screens do not run tiles; "standard tier" is not a guarantee of a patched browser.
- **The marker is cooperative.** The server knows a call is a tile's because the board's page says so. The boundary between the tile and the board's page is the worker and the frame; if both fell, the tile would have what the screen has (its board's scope and profile, never more), not what the admin has.
- **Not in Safari or WebKit.** Custom tiles don't run in WebKit (Safari, and every browser and web view on an iPad or iPhone), because WebKit opens a connection to any server a `<link rel="preconnect">` in a page names, whatever that page's policy says (#269). Found by running each of the escape test's attempts on its own, each against a fresh attacker's server, and then in plain pages outside the tile system:
  - The trigger is a `preconnect` hint, and nothing else in the escape test: that one alone opens the connection (about 90 ms after it is added, no bytes sent on it), and the whole list without it (and without the three WebKit attempts already run on their own, below) opens none (three runs out of three).
  - WebKit does it with the page's policy at `default-src 'none'`, with `prefetch-src 'none'` added, with the `sandbox` directive, in a sandboxed frame with scripts or with none (the hint written in the frame's markup), with `X-DNS-Prefetch-Control: off` as a header and as a `<meta>`. A `Link:` response header with `rel=preconnect`, `dns-prefetch`, `prefetch`, `preload` and hovering a link open nothing. Chromium and Firefox as Playwright runs them open nothing for any of these.
  - Safari 26.2 on a Mac does the same as Playwright's WebKit: a bare connection for a `preconnect` hint in a page whose policy is `default-src 'none'`.
  - WebKit's preconnect is not under the page's policy, and no policy, sandbox flag or header turns it off, so the frame cannot close it. No tile can add a hint (a tile has no page, and no tree carries one), but a bug in the renderer could, and then the connection itself is enough to send a few bytes out in a host name. The same is true of a link to a new window, below.

  There the card says "Custom tiles don't run in this browser yet", and nothing of the tile is fetched or started (tested in WebKit: no frame, no request, no connection). WebKit is told by its user agent: no feature marks every WebKit build. The trigger is held in all three engines by the browser test (the tests named "where tiles are off, behind the renderer"): if WebKit stops opening that connection, the test fails in WebKit and tiles can be switched on there.
- **Not in Android's WebView.** Custom tiles don't run in Android's WebView either: the tablet app, and any other Android app that shows a board in a web view (FreeKiosk, Fully Kiosk), for the same reason as WebKit (#269). Found by running this sandbox's own browser test inside the tablet app's WebView on an emulator (`scripts/tiles-webview.sh`, below):
  - Android System WebView 113.0.5672.136 (Android 14, the emulator image's own, never updated) opens a bare connection to the server a `<link rel="preconnect">` in the tile frame's page names, under the frame's real policy (`default-src 'none'`), and the same for a link to a new window the sandbox then refuses: the two tests named "where tiles are off, behind the renderer" fail there exactly as they do in WebKit (a connection, nothing sent on it). With tiles forced on, the test that tries every way out of a frame at once sees the same bare connection. Chromium as Playwright ships it opens neither.
  - No tile can add a hint or a link (a tile has no page, and no tree carries either); it is the second layer, behind the renderer, that leaks, as in WebKit, and that is enough to keep tiles off.
  - With tiles forced on there (`HF_TILES_ANDROID_ALL=1`), the rest mostly holds: a hostile tile, the worker's network, markup in a tile's text, unknown nodes, trees with hints and a flooding tile are stopped as in Chromium, and the frames get nothing from the board. Two more findings, both kept off by tiles being off:
    - In a personal tablet the app's own bridge to the page (`HomeframeApp`) was in every frame, the relay frame and the tile's included: Android hands an object added with `addJavascriptInterface` to all frames, whatever their origin. Fixed: the bridge is now a web message listener (`WebViewCompat.addWebMessageListener`) that the WebView puts only in frames of the server's own origin, and the app takes its one message only from the board's page itself, never from a frame in it. Tested in the same run: the board has it, the relay and tile frames (an opaque origin) do not. A WebView too old for the listener (before about 2020) gets no bridge at all; the app's Settings stay on the launcher icon's long press and the tile.
    - In one of two runs the tests that make a tile spin or redraw for a long time could not finish: the app's own hang watch replaced the WebView first (they passed in the other). The cache test timed out waiting for its report in both. Neither is a finding about the sandbox, and neither is proven either way there.
  - Which WebView versions do it is not known: only 113 was run (an emulator without Google Play cannot update it). If a newer WebView stops, the two tests fail there and tiles can come back for it.

  There the card says "Custom tiles don't run in this browser yet" and nothing of the tile is fetched (`tilesOffHere` in `core/custom-tiles.js`; told by the user agent's `; wv)`, or the `Version/4.0 Chrome/` of an older WebView). Chrome on Android is not a WebView and keeps tiles.
- **In other browsers.** The browser test runs in Chromium and Firefox as Playwright builds them (headless), every test in each, and in WebKit the test above. What WebKit did differently before tiles were switched off there is kept below. Four things differ, each held by a test that says so:
  - *WebKit hands a worker of an opaque origin a cache* (`caches`), where Chromium and Firefox refuse. The tile API removes it from a tile's reach in every engine (tested); with that removal bypassed, the cache is empty at every load and holds nothing from the tile beside it (tested): storage for as long as one frame lives, which a tile has in its own variables anyway.
  - *WebKit, behind the renderer: a link to a new window opens a connection.* If the frame's own document were made to hold a link with `target="_blank"` and it were pressed, WebKit opens a connection to the server the link names before it refuses the window. No request is sent on it (tested: nothing arrives but the connection). Like Chromium's resource hints above, no tile can do this: a tile has no page, and no tree carries a link.
  - *WebKit, behind the renderer:* a sandboxed page reads an empty `document.cookie` and what it writes there is dropped, where the others throw; a download link makes the frame load again, and the tile is stopped for it (`navigation`).
  - *Firefox, behind the renderer:* a frame refused a navigation loads nothing, so the board is not told and the tile keeps drawing its own card; in Chromium and WebKit the frame loads again and the tile is stopped.

  The two tests that read the browser's own record of name lookups run in Chromium only: Firefox and WebKit keep no such record a test can read. The whole test also runs by hand in the tablet app's WebView on an Android emulator (`scripts/tiles-webview.sh`, on the CI runner: the app set up over ADB to show the test's server, the WebView reached through its DevTools socket, and held to Chromium's answers); `HF_TILES_ANDROID_ALL=1` starts tiles there anyway to see what else differs. **Not checked:** a real Android tablet, newer WebViews, Safari on a real iPad or iPhone (Playwright's WebKit is the same engine, not the same browser), and any engine older than the ones Playwright ships.
- **Review is a person reading code.** A tile from a file is "a file from someone": the fingerprint tells you it is the file its author published, nothing about what it does. A gallery tile was read by a maintainer, who can miss things. A signature tells you the file is the one that was reviewed; the sandbox and the grant are what hold it.
- **A withdrawal reaches a house when its admin opens the gallery.** Homeframe reads the gallery's list only then, never in the background, so a house that never opens Design → Gallery again keeps running a tile the gallery has since withdrawn. Withdrawals are kept from the first read that carries them.
- **The signing key.** Whoever holds the project's private key can make any tile show as reviewed. It is kept offline; a leaked key is replaced by a release that trusts a new one, and every tile signed with the old one then shows as "From a file".
- **The admin's judgment.** Homeframe shows what a tile asks for in plain words. It cannot decide for you whether a stranger's tile should read your front door's state.

Found a way through? Please report it privately: [Security](security.md).

## Where the code is

| What | Where |
| --- | --- |
| The manifest, the actions and their data | `backend/homeframe/tiles/manifest.py` |
| A package, its hash, the zip | `backend/homeframe/tiles/package.py` |
| The maintainers' signature, the trusted keys | `backend/homeframe/tiles/signing.py` |
| A gallery tile: listing, review, install | `backend/homeframe/api/gallery.py`; the entry's check `backend/homeframe/packages/gallery.py`; the index `tools/gallery/gallery_index.py` |
| Installed tiles on disk, their kept signatures, the withdrawn fingerprints, the watchdogs' reports | `backend/homeframe/tiles/store.py` |
| What a placement may read and do | `backend/homeframe/tiles/grants.py` |
| The frame document, its policy and its response headers | `backend/homeframe/tiles/frame.py` |
| The relay, the renderer, the tree's rules, the keeper, the tile API | `backend/homeframe/tiles/assets/` (`relay.js`, `host.js` and `host.css`, `tree.js`, `keeper.js`, `worker.js`) |
| The API's refusal of a prefetch | `backend/homeframe/core/security_headers.py` |
| The routes | `backend/homeframe/api/custom_tiles.py` |
| A tile's call on the panel socket; the hello | `backend/homeframe/api/panel_ws/services.py`, `hello.py` |
| The placement on a board, the scope | `backend/homeframe/models/dashboard.py` |
| The board's bridge, the budget | `frontend/src/core/custom-tiles.js` |
| The card and the frame | `frontend/src/pages/window-custom.js` |
| The admin | `frontend/admin/components/tiles/` |
| Tests | `backend/tests/unit/test_custom_tiles.py`, `backend/tests/unit/test_tile_signing.py`, `backend/tests/integration/test_custom_tiles_api.py`, `backend/tests/integration/test_gallery_tiles_api.py`, `frontend/src/core/custom-tiles.test.js`, `frontend/e2e/custom-tiles-sandbox.spec.mjs` (CI step `tiles-sandbox`, `scripts/tiles-sandbox.sh`) |
