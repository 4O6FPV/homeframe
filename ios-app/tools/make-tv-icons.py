#!/usr/bin/env python3
"""Draw the Apple TV app's icon layers and Top Shelf pictures.

tvOS wants an icon in layers (it tilts them apart under the remote) and wide
pictures for the Top Shelf. They are Homeframe's mark, the one on the iPhone
and iPad icon (Homeframe/Assets.xcassets/AppIcon.appiconset), drawn here so
the files in HomeframeTV/Assets.xcassets can be made again. Needs Pillow.

    python3 ios-app/tools/make-tv-icons.py
"""

import json
from pathlib import Path

from PIL import Image, ImageDraw

PAPER = (17, 23, 31, 255)
INK = (237, 239, 243, 255)
AMBER = (237, 166, 63, 255)
ASSETS = Path(__file__).resolve().parent.parent / "HomeframeTV" / "Assets.xcassets"
BRAND = ASSETS / "App Icon & Top Shelf Image.brandassets"
INFO = {"author": "xcode", "version": 1}


def mark(size, height):
    """The two bars on a clear ground, `height` of the picture's height tall."""
    width, tall = size
    scale = 4
    image = Image.new("RGBA", (width * scale, tall * scale), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    unit = tall * scale * height / 640  # the mark is 640 units tall on the 1024 icon
    left = (width * scale - 640 * unit) / 2
    top = (tall * scale - 640 * unit) / 2
    draw.rounded_rectangle(
        (left, top, left + 256 * unit, top + 640 * unit), radius=48 * unit, fill=INK)
    draw.rounded_rectangle(
        (left + 304 * unit, top + 256 * unit, left + 640 * unit, top + 640 * unit),
        radius=48 * unit, fill=AMBER)
    return image.resize(size, Image.LANCZOS)


def ground(size):
    return Image.new("RGBA", size, PAPER)


def write(folder, contents, images=None):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "Contents.json").write_text(json.dumps(contents, indent=2) + "\n")
    for name, image in (images or {}).items():
        image.save(folder / name, optimize=True)


def stack(name, sizes):
    """An icon in two layers: the ground, and the mark in front of it."""
    folder = BRAND / f"{name}.imagestack"
    write(folder, {"info": INFO, "layers": [
        {"filename": "Front.imagestacklayer"}, {"filename": "Back.imagestacklayer"}]})
    for layer, draw in (("Front", lambda s: mark(s, 0.5)), ("Back", ground)):
        write(folder / f"{layer}.imagestacklayer", {"info": INFO})
        entries, images = [], {}
        for scale, size in sizes.items():
            file = f"{layer.lower()}-{size[0]}x{size[1]}.png"
            images[file] = draw(size)
            entry = {"idiom": "tv", "filename": file}
            if scale:
                entry["scale"] = scale
            entries.append(entry)
        write(folder / f"{layer}.imagestacklayer" / "Content.imageset",
              {"info": INFO, "images": entries}, images)


def shelf(name, sizes):
    entries, images = [], {}
    for scale, size in sizes.items():
        image = ground(size)
        image.alpha_composite(mark(size, 0.42))
        file = f"shelf-{size[0]}x{size[1]}.png"
        images[file] = image.convert("RGB")
        entries.append({"idiom": "tv", "filename": file, "scale": scale})
    write(BRAND / f"{name}.imageset", {"info": INFO, "images": entries}, images)


def main():
    write(ASSETS, {"info": INFO})
    write(BRAND, {"info": INFO, "assets": [
        {"filename": "App Icon - App Store.imagestack", "idiom": "tv", "role": "primary-app-icon",
         "size": "1280x768"},
        {"filename": "App Icon.imagestack", "idiom": "tv", "role": "primary-app-icon",
         "size": "400x240"},
        {"filename": "Top Shelf Image Wide.imageset", "idiom": "tv", "role": "top-shelf-image-wide",
         "size": "2320x720"},
        {"filename": "Top Shelf Image.imageset", "idiom": "tv", "role": "top-shelf-image",
         "size": "1920x720"},
    ]})
    stack("App Icon", {"1x": (400, 240), "2x": (800, 480)})
    stack("App Icon - App Store", {"": (1280, 768)})
    shelf("Top Shelf Image", {"1x": (1920, 720), "2x": (3840, 1440)})
    shelf("Top Shelf Image Wide", {"1x": (2320, 720), "2x": (4640, 1440)})
    write(ASSETS / "AccentColor.colorset", {"info": INFO, "colors": [{
        "idiom": "universal",
        "color": {"color-space": "srgb",
                  "components": {"alpha": "1.000", "blue": "0x3F", "green": "0xA6", "red": "0xED"}},
    }]})


if __name__ == "__main__":
    main()
