# The setup screens' interface

The setup screens (`index.html`) draw what the computer reports and send it
what the person chose. They hold no state worth keeping: reload the page at any
moment and it shows the right screen again within a second.

There are two ways to be the other side. Pick one.

- **HTTP (the default).** Serve this folder and the eight routes below from the
  same origin on localhost. The page asks `GET /api/state` once a second.
- **JavaScript.** Define `window.hfSetup` before `js/app.js` runs, with the
  eight methods below, each returning a Promise. The page then makes no
  `/api` request at all. `mock.js` is such an object.

| HTTP | `window.hfSetup` | Body or argument | Does |
| --- | --- | --- | --- |
| `GET /api/state` | `getState()` | | Returns the state (below). Cheap: it is asked every second. |
| `POST /api/locale` | `setLocale(request)` | `{"language": "<id>"}`, `{"keyboard": "<id>"}` or both | Chooses the screens' language and the layout of a keyboard plugged into the computer. Refuse (4xx) an id that is not in `locale.languages` or `locale.keyboards`. The page then follows `locale.language`. |
| `POST /api/wifi/scan` | `scanWifi()` | `{}` | Looks for Wi-Fi networks again. Returns at once; `wifi.scanning` says when it is over. |
| `POST /api/wifi/connect` | `connectWifi(request)` | `{"ssid": "...", "password": "...", "hidden": false}` | Starts joining. Returns at once; `wifi.connecting`, then `wifi.connected` or `wifi.error`, say how it went. `password` is `""` for an open network. |
| `POST /api/install` | `install(request)` | `{"disk": "<id>", "erase": true}` | Erases that disk and installs. Refuse (4xx) unless `erase` is `true` and the id is in `disks`. Then `phase` is `installing`. |
| `POST /api/retry` | `retry()` | `{}` | After a failure: back to `phase: "setup"`. The page returns to the disk step. |
| `POST /api/restart` | `restart()` | `{}` | Restarts now (the Done screen's button). |
| `POST /api/poweroff` | `powerOff()` | `{}` | Switches the computer off. |

A `POST` answers `204`, or `200` with any JSON (ignored). Any other status, or
a rejected Promise, shows "That did not work. Try again." and changes nothing.
After five `GET /api/state` in a row with no answer the page says setup
stopped answering.

If the page's address has a `#token`, every request carries it as
`X-Setup-Token`, the way the screen agent's own setup page does. Use it if
anything else on the computer could reach the port.

## The state

```json
{
  "phase": "setup",
  "network": {
    "cable": false,
    "wifi": {
      "available": true,
      "scanning": false,
      "networks": [{ "ssid": "Example Home", "signal": 88, "secure": true }],
      "connecting": null,
      "connected": null,
      "error": null
    }
  },
  "disks": [
    { "id": "disk-a", "name": "Example SSD", "size_bytes": 256060514304, "holds": ["windows", "files"] }
  ],
  "disks_seen": [
    { "name": "Example Flash Drive", "size_bytes": 30943995904, "why": "medium" }
  ],
  "install": { "steps": ["erase", "copy", "settings", "finish"], "step": "copy", "percent": 42 },
  "done": { "restart_in": 10 },
  "failure": { "step": "copy", "disk_changed": true, "log": ["copy: write error on the disk"] },
  "locale": {
    "language": "en",
    "languages": [{ "id": "en", "name": "English" }, { "id": "ar", "name": "العربية" }],
    "keyboard": "us",
    "keyboards": [{ "id": "us", "name": "English (US)" }, { "id": "de", "name": "Deutsch" }]
  }
}
```

| Field | Meaning |
| --- | --- |
| `phase` | `setup` (the person is choosing), `installing`, `done` or `failed`. The last three take over the screen whatever was on it. |
| `network.cable` | A network cable is plugged in and the network answers on it. |
| `wifi.available` | The computer has a Wi-Fi radio that works. `false` and no cable shows "Plug in a network cable". |
| `wifi.scanning` | A look for networks is under way. |
| `wifi.networks` | What was found. `signal` is 0 to 100; `secure: false` is a network with no password. The page drops repeats of a name and sorts them. |
| `wifi.connecting` | The name being joined, else `null`. Shows the Connecting screen. |
| `wifi.connected` | The name joined, else `null`. |
| `wifi.error` | `null`, or `{"ssid": "...", "reason": "wrong_password"}` or `"failed"` for the last attempt. Clear it when the next attempt starts. |
| `disks` | Only disks Homeframe may be installed on: not the USB stick it started from, nothing too small. None: "No disk to install on". One: asked about. Several: a choice. |
| `disks[].name` | What the maker calls it (the model), as a person would recognize it. |
| `disks[].holds` | What is on it, any of `windows`, `macos`, `linux`, `files`, `empty`, `unknown`. The erase screen lists what is lost from this. Leave it out and the page says "May have files on it". |
| `disks_seen` | Only looked at when `disks` is empty: the disks the computer does show, each with `why` it is not offered: `usb`, `medium` (the stick it started from), `mounted`, `removable`, `raid_lvm`, `unreadable` (its size) or `small`; any other word reads "Cannot be used". The "No disk to install on" screen lists them (the first eight). Leave it out or empty and the screen says the computer shows no disk at all, and where to look. |
| `install.steps` | The named steps in order. `erase`, `copy`, `settings` and `finish` have words; any other id reads "Working". |
| `install.step` | The step under way. Those before it get a check mark. |
| `install.percent` | 0 to 100 for the whole install, measured, not guessed from time. |
| `done.restart_in` | Seconds until the computer restarts by itself, counted down by the computer; `null` to wait for the button. |
| `failure.log` | A few plain lines saying what went wrong. The last eight are shown. |
| `locale.languages` | The languages the screens can speak: the `id` of a `strings.<id>.json` in this folder, and its name in that language. Two or more and the first screen offers the choice. |
| `locale.language` | The one chosen. The page loads its catalog and speaks it, whatever the browser's own language. |
| `locale.keyboards` | Layouts for a keyboard plugged into the computer, each named in its own language. Two or more and the first screen offers the choice. The keyboard on the screen is the same in all of them. |
| `locale.keyboard` | The one chosen. A language brings its usual layout until the person picks one. |
| `failure.disk_changed` | `false` only when it is certain nothing on the disk was touched; the page then says so. Anything else and it warns the disk may be erased. |

Only `phase` is required in every answer; a missing part reads as empty.

## What the page keeps to itself

Which step the person is on (welcome, the language or keyboard list, network,
disk, the erase confirmation),
the network and disk they picked, and what they typed. A password leaves the
page only in `POST /api/wifi/connect`. "Skip for now" on the network step sends
nothing: the install just goes ahead with whatever network there is.

## Seeing every screen

Serve the folder with anything (`python3 -m http.server` in `setup-ui/`) and
open `index.html?mock=flow` for the whole flow with made-up timing, or one
state held still:

`welcome`, `language`, `keyboard-layout`, `network-cable`, `wifi-list`, `wifi-scanning`, `wifi-empty`,
`wifi-failed`, `wifi-password`, `wifi-password-shown`, `wifi-wrong-password`,
`wifi-hidden`, `wifi-hidden-password`, `wifi-connecting`, `wifi-connected`,
`no-network`, `disk-one`, `disk-many`, `disk-none`, `disk-none-empty`, `confirm-erase`,
`confirm-erase-agreed`, `installing`, `installing-start`, `done`,
`done-waiting`, `failed`, `failed-early`, `lost-contact`.

Add `&dir=rtl` for right-to-left, `&long=1` for longer words, `&lang=xx` for
another catalog. In the flow the password `wrongpass` is refused.

## Another language

Copy `strings.en.json` to `strings.<lang>.json` (`strings.de.json`,
`strings.pt-BR.json`) and translate the values. Keep the `{name}` slots, and
set `"_name"` to the language's own name for itself (`"Deutsch"`): that is
what the first screen's list shows, and a catalog without one is not offered. A
value may be a plural table (`{"one": "...", "other": "..."}`), chosen by
`count`. A key left out falls back to English. A right-to-left language is
known by its code (`ar`, `fa`, `he`, `ur`); any other can say `"_dir": "rtl"`.
The page speaks the language the computer reports (`locale.language`, chosen on
the first screen); until it has heard, the browser's. `?lang=` holds one
language whatever is chosen.

Arabic letters are drawn with Noto Sans Arabic (`fonts/`), fetched only when
one is on the glass. A language in another script needs its face added the
same way: the stick carries no system fonts for it.
