"""Cached local graphics from aggregate values. No network or user identifiers."""

from functools import lru_cache
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONTS = Path(__file__).parent / "assets" / "wrapped"


@lru_cache(maxsize=48)
def draw(title, rows):
    if len(rows) < 2 or not any(n for _, n in rows):
        return None
    vertical = len(rows) > 13
    im = Image.new("RGB", (920, 408 if vertical else 100 + len(rows) * 48), "#101627")
    pen = ImageDraw.Draw(im)
    font = ImageFont.truetype(str(FONTS / "DejaVuSans.ttf"), 20)
    bold = ImageFont.truetype(str(FONTS / "DejaVuSans-Bold.ttf"), 25)
    pen.text((32, 25), title, font=bold, fill="#F3F7FF")
    pen.text((884, 25), "PCL", anchor="ra", font=bold, fill="#42DFCB")
    top = max(n for _, n in rows)
    for i, (key, value) in enumerate(rows):
        color = "#FFC766" if value == top else "#48DCC8" if i % 2 == 0 else "#A392FF"
        if vertical:
            step = 856 / len(rows)
            x = int(32 + i * step)
            height = int(240 * value / top)
            if height:
                pen.rounded_rectangle((x, 340 - height, x + step - 5, 340), 4, color)
            if i % max(1, (len(rows) + 7) // 8) == 0:
                pen.text((x, 354), key[:6], font=font, fill="#DBDEF5")
            if value == top and i == next(
                j for j, (_, n) in enumerate(rows) if n == top
            ):
                pen.text((x, 70), str(value), font=font, fill=color)
        else:
            y = 84 + 48 * i
            label = key
            while font.getlength(label) > 205:
                label = label[:-1]
            pen.text((32, y), label, font=font, fill="#DBDEF5")
            pen.rounded_rectangle((256, y, 780, y + 24), 8, "#242D48")
            if value:
                pen.rounded_rectangle(
                    (256, y, 256 + max(3, 524 * value / top), y + 24), 7, color
                )
            pen.text((888, y), f"{value:,}", font=font, fill="#FFFFFF", anchor="ra")
    buf = BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()
