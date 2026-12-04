"""Builds _assets/styles-showcase.jpg: 12 style examples with direct-route prices.
Source: the style example images of the ClipCloud site. Run: python3 scripts/make_showcase.py <folder with examples>"""
import os
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clipcloud_client import STYLES, usd  # noqa: E402

SRC = Path(sys.argv[1])
OUT = ROOT / "_assets" / "styles-showcase.jpg"
B = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 22)
R = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 18)
PICK = {"photo-portrait": 1, "anime": 3, "HD-HQ": 2, "graffiti": 1, "pixel-art": 2, "aquarelle": 2, "tilt-shift": 7,
        "neon-lines": 1, "pop-art": 1, "oldphoto": 3, "baroque": 1, "illustration": 2}
HERO = list(PICK)


def src(st):
    for name in (f"{st}-{PICK[st]}-full.webp", f"{st}-{PICK[st]}.webp"):
        if (SRC / name).exists():
            return Image.open(SRC / name).convert("RGB")
    raise FileNotFoundError(st)


def tile(st, size):
    im = ImageOps.fit(src(st), (size, size), Image.LANCZOS, centering=(0.5, 0.45))
    d = ImageDraw.Draw(im, "RGBA")
    d.rectangle((0, size - 58, size, size), fill=(0, 0, 0, 165))
    d.text((12, size - 54), st, font=B, fill="white")
    d.text((12, size - 28), "%s per image" % usd(STYLES[st][0]), font=R, fill=(230, 230, 230))
    return im


cols, size, g = 4, 300, 8
rows = (len(HERO) + cols - 1) // cols
img = Image.new("RGB", (cols * size + (cols + 1) * g, rows * size + (rows + 1) * g), (18, 18, 22))
for i, st in enumerate(HERO):
    img.paste(tile(st, size), (g + (i % cols) * (size + g), g + (i // cols) * (size + g)))
img.save(OUT, "JPEG", quality=85, optimize=True)
print(OUT.name, img.size, os.path.getsize(OUT) // 1024, "KB")
