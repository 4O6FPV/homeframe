"""Render the Homeframe wordmark for the boot splash (run by lib/quietboot.sh:
inside the image build, and by install.sh on a Pi that is already running).

    python3 render-wordmark.py OUT.png
    python3 render-wordmark.py --check     # 0 when Pillow and the font are here

Plain: the word "Homeframe" in DejaVu Sans, light on transparent, with a thin
rule under it. The splash script centers and scales it; no outside artwork.
"""

import sys

from PIL import Image, ImageDraw, ImageFont

TEXT = "Homeframe"
INK = (242, 239, 232, 255)
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
SIZE = 112

font = ImageFont.truetype(FONT, SIZE)
if sys.argv[1] == "--check":
    sys.exit(0)
left, top, right, bottom = font.getbbox(TEXT)
pad = SIZE // 4
width, height = right - left + 2 * pad, bottom - top + 2 * pad + SIZE // 5
img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
draw = ImageDraw.Draw(img)
draw.text((pad - left, pad - top), TEXT, font=font, fill=INK)
rule_y = height - pad // 2 - 3
draw.rectangle((pad, rule_y, pad + (right - left) // 5, rule_y + 5), fill=INK)
img.save(sys.argv[1], optimize=True)
