#!/usr/bin/env python3
"""Fill the Raspberry Pi Imager list for a built Homeframe image.

    image/imager/fill_os_list.py --image out/homeframe-pi-arm64.img.xz \
        [--base-url URL] [--release-date YYYY-MM-DD] [--out out/os_list_homeframe.json]

Reads the template (os_list_homeframe.json next to this script), puts in the
download address and the sizes and SHA-256 sums Imager checks (of the .img.xz
as downloaded, and of the image inside it), and writes two identical files:

  os_list_homeframe.json          for Imager's "Use custom URL" repository
  homeframe.rpi-imager-manifest   double-clicked, it opens Imager on this list
  os_sublist_homeframe.json       the same entry without the "imager" block: the
                                  form a listing in Imager's own OS list asks
                                  for (image/imager/SUBMITTING.md)

The list is what lets Imager apply its OS customization (Wi-Fi, name, user,
SSH): a file picked with "Use custom" carries no init_format, and Imager 2.x
then offers no customization at all.

The address: --base-url, else $HOMEFRAME_IMAGES_URL, else the placeholder the
repository uses until it is published (scripts/set-owner.sh fills it).
Standard library only, so it runs anywhere the build does.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import lzma
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_BASE = "https://github.com/homeframe/homeframe/releases/latest/download"
# The entry's "website" (the docs site). Left out of the list while it is
# still the placeholder, so an unpublished tree never ships a dead link.
DEFAULT_WEBSITE = "https://homeframe.github.io/homeframe/"
CHUNK = 1 << 20
# Spelled in two parts so scripts/set-owner.sh fills DEFAULT_BASE but leaves
# this sentinel alone.
UNFILLED = "REPLACE_" "OWNER"


def measure(image: Path) -> dict:
    """Download size and sha256 of the .xz, extract size and sha256 of what it holds."""
    outer, inner = hashlib.sha256(), hashlib.sha256()
    extracted = 0
    unxz = lzma.LZMADecompressor(format=lzma.FORMAT_XZ)
    with image.open("rb") as f:
        while chunk := f.read(CHUNK):
            outer.update(chunk)
            data = unxz.decompress(chunk)
            while True:
                inner.update(data)
                extracted += len(data)
                if unxz.eof or unxz.needs_input:
                    break
                data = unxz.decompress(b"", CHUNK)
    if not unxz.eof:
        raise SystemExit(f"{image}: the xz stream ends early")
    return {
        "image_download_size": image.stat().st_size,
        "image_download_sha256": outer.hexdigest(),
        "extract_size": extracted,
        "extract_sha256": inner.hexdigest(),
    }


def fill(template: dict, image: Path, base_url: str, release_date: str,
         website: str = DEFAULT_WEBSITE) -> dict:
    base = base_url.rstrip("/")
    doc = json.loads(json.dumps(template))
    for entry in doc["os_list"]:
        if "replace_" in website.lower():
            entry.pop("website", None)
        else:
            entry["website"] = website
        for key in ("url", "icon"):
            entry[key] = entry[key].replace("@@BASE_URL@@", base)
        entry["url"] = f"{base}/{image.name}"
        entry.update(measure(image))
        entry["release_date"] = release_date
    return doc


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--image", type=Path, required=True, help="the built homeframe-pi-arm64.img.xz")
    ap.add_argument("--template", type=Path, default=HERE / "os_list_homeframe.json")
    ap.add_argument("--base-url", default=os.environ.get("HOMEFRAME_IMAGES_URL") or DEFAULT_BASE)
    ap.add_argument("--website", default=os.environ.get("HOMEFRAME_WEBSITE") or DEFAULT_WEBSITE,
                    help="the entry's website (default: the docs site)")
    ap.add_argument("--release-date", default=datetime.date.today().isoformat())
    ap.add_argument("--out", type=Path, help="default: os_list_homeframe.json next to the image")
    args = ap.parse_args(argv)

    datetime.date.fromisoformat(args.release_date)
    if not args.base_url.startswith(("https://", "http://")):
        ap.error("--base-url must be an http(s) address")
    out = args.out or args.image.with_name("os_list_homeframe.json")
    if not args.website.startswith("https://"):
        ap.error("--website must be an https address")
    doc = fill(json.loads(args.template.read_text()), args.image, args.base_url, args.release_date,
               args.website)
    text = json.dumps(doc, indent=2) + "\n"
    out.write_text(text)
    out.with_name("homeframe.rpi-imager-manifest").write_text(text)
    sublist = {"os_list": doc["os_list"]}
    out.with_name("os_sublist_homeframe.json").write_text(json.dumps(sublist, indent=2) + "\n")
    entry = doc["os_list"][0]
    print(f"{out}: {entry['url']} ({entry['image_download_size']} bytes, "
          f"{entry['extract_size']} unpacked)")
    if UNFILLED in entry["url"]:
        print("note: the address is still the placeholder; pass --base-url or set HOMEFRAME_IMAGES_URL",
              file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
