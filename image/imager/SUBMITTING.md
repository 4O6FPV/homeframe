# Getting Homeframe into Raspberry Pi Imager's own list

Nothing has been submitted. This says what Raspberry Pi asks for, what we
already meet and what is missing. Checked 2026-12-01 and 2026-12-21 against:

- `doc/schema-notes.md` in [rpi-imager](https://github.com/raspberrypi/rpi-imager)
  (last changed 2026-10-29, Imager v2.0.12), section "Requesting an addition
  to the official Raspberry Pi Imager OS List", and
  `doc/json-schema/os-list-schema.json`
- the request form itself, https://forms.gle/U6JkxVfhHkn5ok2X7 ("Request an
  addition to the Raspberry Pi Imager OS List"), open on 2026-12-01
- Raspberry Pi's article [How to add your own images to Imager](https://www.raspberrypi.com/news/how-to-add-your-own-images-to-imager/) (11 December 2025)

There is no pull request route: the list is Raspberry Pi's own, and the form
is the only way in. Raspberry Pi review each request and decide; they have
historically added few outside OSes, so a listing is not guaranteed.

## How a listing works

Raspberry Pi's list does not hold third-party images. A listed OS is an entry
in a category whose `subitems_url` points to a **sublist JSON** that we host
and update with each release (a minimal OS list: only `os_list`, no `imager`
block; trees can be at most 4 levels deep). `fill_os_list.py` writes ours as
`os_sublist_homeframe.json`, and the images workflow attaches it to every
release, so the stable address is:

    https://github.com/homeframe/homeframe/releases/latest/download/os_sublist_homeframe.json

Each release's sublist points at that release's own image (`releases/download/<tag>/`).

## What the form asks

1. Email (a contact). The form's preface: "You must include a named point of
   contact (ideally two) for your OS" and "correct device annotations".
2. Name: `Homeframe` (UTF-8, shown in bold).
3. Category: **Other specific-purpose OS > Home assistants and Home
   automation**.
4. Website (optional): `https://homeframe.github.io/homeframe/`.
5. Icon URL: "a 40x40px PNG or SVG". Ours:
   `https://github.com/homeframe/homeframe/releases/latest/download/homeframe-icon.svg`
   (square SVG, so it scales to 40x40).
6. Description: the entry's `description` (below).
7. Sublist URL: the address above.

## What schema-notes asks

Principles: follow the schema strictly, test with several Imager versions,
accurate metadata, sensible compression, reliable hosting, small icons. Each
entry needs `name`, `description`, `icon`, `url`, `extract_size`,
`extract_sha256`, `image_download_size`, `release_date` and `devices`.

## Already met

- All required fields, filled per release by `fill_os_list.py` (also
  `image_download_sha256`, `init_format`, `website`); a sublist without
  `imager`. The filled entry validates against `os-list-schema.json`
  (checked by hand with `jsonschema`, 2026-12-01).
- `.img.xz` compression, hosted on GitHub Releases; the sublist and the icon
  are release assets.
- `"init_format": "cloudinit-rpi"`: built on Raspberry Pi OS with pi-gen, so
  cloud-init (NoCloud on the boot partition), netplan network config and
  `rpi-cloud-init-mods` are there unchanged. Not `user_required`: the image
  is usable without an Imager-made account.
- `devices`: pi5-64bit, pi4-64bit, pi3-64bit.
- A public project page (the docs site) and a public repository.

- **Releases with the images**: every release since v0.1.0 has them, nine by
  v0.3.6, and the sublist address above always answers with the newest.
- Checked on 2026-12-21, against v0.3.6: the live sublist validates against
  the current `os-list-schema.json`; the image downloads, and its SHA-256
  (compressed and extracted) and extracted size match the sublist; Imager
  **2.1.0** and **2.0.12** both open the list and show Homeframe with its
  icon, size and date for a Pi 5.
- The description says **Raspberry Pi Imager 2.0 or newer**: Imager 1.x cannot
  apply `cloudinit-rpi` (from the release after v0.3.6).

## Missing

- **A card written by Imager and started on a real Pi**, with its
  customization (Wi-Fi, hostname, user, SSH): a Pi 5, a Pi 4 and a Pi 3. For
  each: the code shows, it pairs, and the hostname, user and Wi-Fi are the
  ones typed in Imager.
- **Named contacts**: one, ideally two, people Raspberry Pi can reach about
  the OS (the maintainer's choice, given in the form and nowhere else).

## Until then

- Double-click `homeframe.rpi-imager-manifest` from the release: Imager opens
  with Homeframe listed, and customization works.
- Or Imager, **App Options**, **Content Repository**, **Use custom URL** with
  the release's `os_list_homeframe.json`, or an `rpi-imager://?repo=<that URL>`
  link.
- Choosing the `.img.xz` with **Use custom** writes the card but offers no
  customization (Imager 2.x treats a bare file as `init_format: none`).
