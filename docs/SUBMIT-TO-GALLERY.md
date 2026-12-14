# Submit to the gallery

The [Gallery](gallery/index.md) is boards and themes that Homeframe people made and shared. Anyone can add one. This page covers how to export yours, make its preview picture, check it, and send it in.

Every entry is one folder in the repository's `gallery/` folder:

```text
gallery/
  kitchen-counter/
    gallery.json               what it is: title, author, screens, what it needs, license
    kitchen-counter.homeframe  the board or theme, exactly as Homeframe exports it
    preview.webp               one picture of it (PNG, WebP or JPEG)
```

When your entry is merged, the docs site publishes it on its next build. Every Homeframe with the Community gallery switched on then lists it under **Design → Gallery**.

## 1. Export your board or theme

**A board:** open **Design → Templates**, find the template (or a room's board), and choose **Share…**. Fill in the name and description, then choose **Export for the gallery**.

**A theme:** open **Design → Themes**, open your custom theme, and choose **Share…**, then **Export for the gallery**. Built-in themes can't be submitted as they are. Choose **Customize** first and make it your own.

Either way you get a zip with one folder: `<id>/gallery.json`, a stub to finish, and `<id>/<id>.homeframe`. Unzip it into `gallery/` in your fork of the repository.

The file is private by construction. A board holds tile kinds, the roles a household fills with its own devices, scene words and settings. A theme holds colors and choices from closed lists. Neither can hold entity ids, room names, people, addresses or photos. The words you typed (name, description, author) are the only free text, so check them.

## 2. Finish gallery.json

```json
{
  "format": "homeframe-gallery/v1",
  "id": "kitchen-counter",
  "kind": "board",
  "title": "Kitchen counter",
  "author": "your-github-handle",
  "description": "One or two sentences: what it is for and what makes it good.",
  "devices": ["tablet", "wall"],
  "requires": ["home_assistant", "ha_helpers", "media_players"],
  "license": "CC0-1.0",
  "package": "kitchen-counter.homeframe",
  "preview": "preview.webp",
  "preview_alt": "A kitchen tablet: the time, the weather and the next event over timer and light tiles.",
  "demo": {"device": "tablet", "room": "kitchen", "theme": "linen", "phase": "day"},
  "based_on": null
}
```

- **id** is the folder's name: lowercase letters, digits and dashes.
- **author** is your GitHub handle, without the @.
- **devices** are the screens it suits: `wall`, `tablet`, `phone`, `tv`, `eink`.
- **requires** lists what it needs, by the ids in Homeframe's [feature registry](../backend/homeframe/features/registry.yaml) (`dependencies`): `home_assistant`, `media_players`, `covers`, `climate`, `frigate` and so on. Leave it empty when it works without Home Assistant.
- **license** is `CC0-1.0` or `CC-BY-4.0`, and it must be the same as the license inside the `.homeframe` file.
- **preview_alt** describes the picture for people who can't see it.
- **demo** opens the [live demo](DEMO.md) on the screen closest to your entry: `device` (`wall`, `tablet`, `phone`, `tv`), and optionally `room` (`living_room`, `kitchen`, `hall`, `bedroom`, `office`), `theme` (a built-in theme's id), `phase` (`day`, `evening`, `night`) and `solo` (`true`: the house without Home Assistant). Use `null` when the demo has nothing close, as with e-ink.
- **based_on** (themes only) is the built-in theme yours starts from, if any. The demo shows that one, and the Gallery page says so.

Plain text only, everywhere: no web addresses, no markup.

## 3. Make the preview

The preview must show demo data, never your own home: no family names, no photos of your rooms, no calendar of yours.

1. Run the demo house on your computer ([Try the demo](DEMO.md)). It has a family, rooms and devices made up for exactly this.
2. Import your `.homeframe` file there (**Design → Templates → Import a file…**) and put it on a screen, or wear your theme.
3. Take a screenshot of the screen itself, at its own size, without the browser around it.
4. Make it fit the rules (this resizes it and drops all metadata, a photo's location among it):

   ```sh
   cd backend
   python -m homeframe.packages.gallery preview ~/Desktop/screenshot.png ../gallery/<id>/preview.webp
   ```

The rules: PNG, WebP or JPEG; the longest edge 800 to 1600 pixels and the shortest at least 400; at most 400 KB; no metadata.

## 4. Check it

From `backend/`, with its requirements installed (`pip install -r requirements.lock`):

```sh
python -m homeframe.packages.gallery check ../gallery/<id>
```

This runs your file through the same strict reader every Homeframe server uses when it imports a file. It also looks for anything personal (email addresses, phone numbers, network addresses, Home Assistant entity ids, street addresses, keys), checks the preview and the license, and says exactly what to fix. The same check runs on your pull request.

## 5. Send it in

Open a pull request with your folder, using the gallery template: add `?template=gallery.md` to the address of the "Open a pull request" page, or pick it from the list. It asks you to confirm the rules below.

No GitHub fork? Open an issue with the **Submit to the gallery** form instead and attach the zip and the picture. A maintainer opens the pull request for you.

## A custom tile

A [custom tile](CUSTOM-TILES.md) is code that runs on other people's walls, so it goes in a little differently, and a maintainer reads every line before it is published.

```text
gallery/
  porch-glow/
    gallery.json         "kind": "tile", "package": "porch-glow.hftile"
    porch-glow.hftile    the file, as scripts/pack-tile.py makes it
    preview.webp         the tile on a demo board
    source/
      manifest.json      exactly what the .hftile holds
      tile.js
```

- **id** is the tile's own id (its manifest's `id`), and the folder's name.
- **license** is the manifest's license: `MIT`, `Apache-2.0` or `CC0-1.0`.
- **demo** and **based_on** are `null`.
- `source/` holds the same two files the `.hftile` holds, byte for byte, so the review reads the code itself. Pack the file from that folder: `python3 scripts/pack-tile.py gallery/porch-glow/source gallery/porch-glow` and rename it to `porch-glow.hftile`.
- The code is readable: no minified or generated code without what it was made from. The manifest asks for the least the tile needs.

The check says "not signed yet" until a maintainer has reviewed it; that is expected. After review, a maintainer signs it offline (`python -m homeframe.tiles.signing sign KEYFILE gallery/<id>`, which adds `signature.json`) and the check passes. Any change to the tile after that, a new version included, needs a new review and a new signature. Homeframe shows a tile from the gallery only when that signature checks out.

To withdraw a published tile, a maintainer adds a signed withdrawal of its fingerprint to `gallery/revoked-tiles.json` with a reason (`security`, `broken` or `withdrawn`): `python -m homeframe.tiles.signing revoke KEYFILE FINGERPRINT REASON`. Homeframe ignores a withdrawal without a good signature. Every Homeframe that opens its Gallery afterward stops running it.

## The rules

- **No personal data, of any kind.** Not in the words, not in the picture: no names of people, no room or street names from a real home, no addresses, entity ids, network addresses, account names or photos of a real home.
- **Your own work, under a free license.** CC0 1.0 (anyone may use it for anything, no credit needed) or CC BY 4.0 (anyone may use it, with credit to you); for a custom tile, MIT, Apache 2.0 or CC0. Themes and boards that start from Homeframe's own are fine: those are free to remix.
- **Works on a current Homeframe.** The check refuses a file the server would refuse.
- **No imitations.** No brand's name, logo or look passed off as theirs.
- **Useful to others.** A board for a kind of room or screen, a theme with a point of view. Not a copy of a built-in one under a new name.

## Review

A maintainer reviews each submission. They look at the picture and the words for anything personal, try the file in the demo house, check that the title and description say what it is, and that contrast passes for a theme (Homeframe checks every theme's text against its background). They may suggest changes in the pull request.

After the merge the docs site publishes the entry on its next build, usually within minutes. Fixes and new releases of an entry go through the same pull request route; raise the `release` in a board file when you change it.
