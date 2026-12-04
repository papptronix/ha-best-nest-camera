#!/usr/bin/env python3
"""label.py live|recorded <frame width in px, or a picture of the frame> <out.png> [text]

The alert view's label as a transparent PNG to lay over the video (cgi-bin/alertview), drawn like the Cameras
dashboard's (dashboard.py): "● LIVE" in small semibold white with a red dot and a soft shadow, or "Recorded · <time>"
in the dark rounded pill the dashboard uses for "Snapshot · <time>". Sizes are the dashboard's CSS pixels, scaled to
how wide the iPhone shows the frame in a notification (about 375 points), so it looks the same size as on the
dashboard. The dashboard's font is Apple's system font (San Francisco); Inter SemiBold is the closest open font.
Prints the x and y to put the PNG at: 10 px from the top left, like the dashboard's header.
"""
import os
import sys

from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONT = os.environ.get("LABEL_FONT", "/usr/share/fonts/inter/Inter-SemiBold.otf")
PHONE_WIDTH = 375


def advance(text, font, spacing):
    return sum(font.getlength(c) for c in text) + spacing * max(len(text) - 1, 0)


def spaced(draw, x, y, text, font, spacing, fill):
    """Text with CSS-style letter-spacing (one character at a time)."""
    for c in text:
        draw.text((x, y), c, font=font, fill=fill)
        x += font.getlength(c) + spacing


def main():
    kind, frame, out = sys.argv[1], sys.argv[2], sys.argv[3]
    width = Image.open(frame).size[0] if os.path.isfile(frame) else int(frame)
    k = width / PHONE_WIDTH  # one dashboard CSS pixel, in frame pixels
    if kind == "live":
        text = sys.argv[4] if len(sys.argv) > 4 else "LIVE"
        # font-size: 11px; font-weight: 600; letter-spacing: .06em; padding: 1px 0 1px 12px; red dot 3.5px at 4px;
        # text-shadow: 0 1px 3px rgba(0,0,0,.7)
        font = ImageFont.truetype(FONT, max(8, round(11 * k)))
        spacing = 0.06 * 11 * k
        ascent, descent = font.getmetrics()
        margin = round(4 * k)  # room for the shadow's blur
        box_h = ascent + descent + 2 * k
        img = Image.new("RGBA", (round(12 * k + advance(text, font, spacing)) + 2 * margin, round(box_h) + 2 * margin), (0, 0, 0, 0))
        shadow = Image.new("RGBA", img.size, (0, 0, 0, 0))
        spaced(ImageDraw.Draw(shadow), margin + 12 * k, margin + 2 * k, text, font, spacing, (0, 0, 0, 178))
        img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(1.5 * k)))
        draw = ImageDraw.Draw(img)
        cx, cy, r = margin + 4 * k, margin + box_h / 2, 3.5 * k
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(229, 57, 53, 255))
        spaced(draw, margin + 12 * k, margin + 1 * k, text, font, spacing, (255, 255, 255, 255))
        x = y = round(10 * k) - margin
    else:
        text = sys.argv[4]
        # font-size: 12px; font-weight: 600; letter-spacing: .03em; padding: 5px 10px; border-radius: 999px;
        # background: rgba(0,0,0,.55)
        font = ImageFont.truetype(FONT, max(8, round(12 * k)))
        spacing = 0.03 * 12 * k
        ascent, descent = font.getmetrics()
        w, h = round(advance(text, font, spacing) + 20 * k), round(ascent + descent + 10 * k)
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.rounded_rectangle((0, 0, w - 1, h - 1), radius=h / 2, fill=(0, 0, 0, 140))
        spaced(draw, 10 * k, 5 * k, text, font, spacing, (255, 255, 255, 255))
        x = y = round(10 * k)
    img.save(out)
    print(x, y)


main()
