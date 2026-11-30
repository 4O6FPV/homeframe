# Getting Homeframe into Raspberry Pi Imager's own list

Nothing has been submitted. This says what Raspberry Pi asks for, what we
already meet and what is missing. Checked 2026-11-29 against:

- `doc/schema-notes.md` in [rpi-imager](https://github.com/raspberrypi/rpi-imager),
  section "Requesting an addition to the official Raspberry Pi Imager OS List"
  (re-read on 2026-11-29), and `doc/os_customisation_formats.md` there
- Raspberry Pi's article [How to add your own images to Imager](https://www.raspberrypi.com/news/how-to-add-your-own-images-to-imager/) (11 December 2025)

## How a listing works

Raspberry Pi's list does not hold third-party images. A listed OS is an entry
in a community category whose `subitems_url` points to a **sublist JSON** that
we host and update with each release. A sublist has only `os_list`: the
`imager` block belongs in the top-level list only. `fill_os_list.py` writes
ours as `os_sublist_homeframe.json`.

## What they ask for

Principles: follow the schema strictly (`doc/json-schema/os-list-schema.json`),
test with several Imager versions, accurate metadata, sensible compression,
reliable hosting, small icons (40x40 recommended). Each entry needs `name`,
`description`, `icon`, `url`, `extract_size`, `extract_sha256`,
`image_download_size`, `release_date` and `devices`.

Their testing checklist: validates against the schema, works in Imager, the
URLs download, the SHA-256 sums match, customisation works when `init_format`
is set, the icon shows.

## Already met

- All required fields, filled per release by `fill_os_list.py` (also
  `image_download_sha256`, `init_format`); a sublist without `imager`.
- `.img.xz` compression, hosted on GitHub Releases.
- `"init_format": "cloudinit-rpi"`: built on Raspberry Pi OS with pi-gen, so
  cloud-init (NoCloud on the boot partition), netplan network config and
  `rpi-cloud-init-mods` are there unchanged.
- `devices`: pi5-64bit, pi4-64bit, pi3-64bit.

## Missing

- **A 40x40 PNG icon.** Ours is `homeframe-icon.svg`; render a 40x40 PNG and
  point `icon` at it.
- **Schema validation** of the filled sublist against
  `os-list-schema.json` (a test or a release step).
- **Testing**: several releases, each written with Imager 2.x and its
  customisation (Wi-Fi, hostname, user, SSH) on a Pi 5, a Pi 4 and a Pi 3;
  also older Imager versions. Imager 1.x cannot apply `cloudinit-rpi` (it
  writes its older firstrun method, which the image ignores): say "Raspberry
  Pi Imager 2.0 or newer" in the description and the help.
- **A stable sublist URL**, e.g.
  `https://github.com/<owner>/<repo>/releases/latest/download/os_sublist_homeframe.json`
  (needs the public repository).
- **A public project page** (the entry's `website`).

## Where to submit

The form linked from schema-notes: https://forms.gle/U6JkxVfhHkn5ok2X7 (the
article links https://forms.gle/khSteUmzGCb49wrr6; use the one current then).
Raspberry Pi review each request and decide; there is no published checklist
beyond the above.

## Until then

- Double-click `homeframe.rpi-imager-manifest` from the release: Imager opens
  with Homeframe listed, and customisation works.
- Or Imager, **App Options**, **Content Repository**, **Use custom URL** with
  the release's `os_list_homeframe.json`, or an `rpi-imager://?repo=<that URL>`
  link.
- Choosing the `.img.xz` with **Use custom** writes the card but offers no
  customisation (Imager 2.x treats a bare file as `init_format: none`).
