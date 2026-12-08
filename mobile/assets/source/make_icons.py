"""Draws the AgriVoice app icon, Android adaptive icon, splash mark and favicon.

The mark: a leaf (farming) whose pointed tip reads as a speech bubble, with three voice bars inside.
Colors are the day-theme tokens in src/theme.ts. Run from mobile/:  python assets/source/make_icons.py
(needs Pillow). Each image is drawn at 4x and scaled down for smooth edges.
"""
import math
from pathlib import Path

from PIL import Image, ImageDraw

LEAF = "#2F6B3A"    # theme primary
PAPER = "#F7F9F4"   # theme card
FIELD = "#E8EDE3"   # theme background (splash backgroundColor in app.json)
OUT = Path(__file__).resolve().parents[1]
SS = 4              # supersampling


def leaf_points(cx, cy, length, width, angle_deg, steps=200, taper=1.3):
    """Outline of a leaf: half-width ~ sin(pi*t)**taper, so both tips come to a fine point; tip at angle_deg."""
    points = []
    for side in (1, -1):
        for i in range(steps + 1):
            t = i / steps if side == 1 else 1 - i / steps
            points.append(((t - 0.5) * length, side * width / 2 * math.sin(math.pi * t) ** taper))
    a = math.radians(angle_deg)
    return [(cx + x * math.cos(a) - y * math.sin(a), cy - (x * math.sin(a) + y * math.cos(a))) for x, y in points]


def draw_mark(draw, cx, cy, size, leaf_color, bar_color):
    """The mark, `size` = leaf length, centered at (cx, cy)."""
    length, width = size, size * 0.6
    draw.polygon(leaf_points(cx, cy, length, width, 45), fill=leaf_color)
    # Voice bars, upright, centered in the leaf
    bar, gap = size * 0.085, size * 0.07
    for i, height in enumerate((0.24, 0.40, 0.28)):
        x = cx + (i - 1) * (bar + gap)
        h = size * height
        draw.rounded_rectangle([x - bar / 2, cy - h / 2, x + bar / 2, cy + h / 2], radius=bar / 2, fill=bar_color)


def render(px, background, mark_scale, leaf_color, bar_color, name):
    big = px * SS
    image = Image.new("RGBA", (big, big), background)
    draw_mark(ImageDraw.Draw(image), big / 2, big / 2, big * mark_scale, leaf_color, bar_color)
    image = image.resize((px, px), Image.LANCZOS)
    if isinstance(background, str):   # opaque: no alpha channel needed
        image = image.convert("RGB")
    image.save(OUT / name, optimize=True)
    return image


if __name__ == "__main__":
    clear = (0, 0, 0, 0)
    render(1024, LEAF, 0.74, PAPER, LEAF, "icon.png")                 # full-bleed square; stores crop it
    render(1024, clear, 0.56, PAPER, LEAF, "adaptive-icon.png")       # inside Android's 66% safe circle
    render(1024, clear, 0.86, LEAF, PAPER, "splash.png")              # on FIELD, shown 200dp wide
    render(48, LEAF, 0.80, PAPER, LEAF, "favicon.png")
    print("wrote icon.png, adaptive-icon.png, splash.png, favicon.png")
