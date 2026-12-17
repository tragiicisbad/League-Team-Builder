"""Local, aggregate-only proposal graphics."""
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

FONTS = Path(__file__).parent / "assets" / "wrapped"


@lru_cache(maxsize=32)
def render(items):
    image = Image.new("RGB", (1440, len(items) * 340), "#24252b")
    pen = ImageDraw.Draw(image)
    bold = str(FONTS / "DejaVuSans-Bold.ttf")
    title_font = ImageFont.truetype(bold, 42)
    label = ImageFont.truetype(bold, 36)
    small = ImageFont.truetype(bold, 28)
    muted, green, red = "#b3b7c5", "#54dfb4", "#ff828e"
    for i, (number, title, time, yes, no, left, right, lead) in enumerate(items):
        y = i * 340
        if i:
            pen.line((60, y, 1380, y), "#41434c", 2)
        pen.text((60, y+55), number, "#aab9ff", small, anchor="lm")
        pen.text((1380, y+55), time, muted, small, anchor="rm")
        title = " ".join(title.split())
        if title_font.getlength(title) > 1320:
            while title_font.getlength(title + "…") > 1320:
                title = title[:-1]
            title += "…"
        pen.text((60, y+121), title, "#f5f6fa", title_font, anchor="lm")
        bar = (60, y+177, 1380, y+209)
        pen.rounded_rectangle(bar, 16, green if yes else red if no else "#464954")
        if yes and no:
            split = max(67, min(1373, 60 + round(1320 * yes / (yes + no))))
            mask = Image.new("L", (1321, 33))
            draw = ImageDraw.Draw(mask)
            draw.rounded_rectangle((0, 0, 1320, 32), 16, 255)
            draw.rectangle((0, 0, split-60, 32), 0)
            image.paste(red, (60, y+177, 1381, y+210), mask)
            pen.rectangle((split-2, y+177, split+2, y+209), "#24252b")
        pen.text((60, y+267), left, green, label, anchor="lm")
        pen.text((720, y+267), lead, muted, small, anchor="mm")
        pen.text((1380, y+267), right, red, label, anchor="rm")
    buf = BytesIO()
    image.save(buf, "PNG")
    return buf.getvalue()
